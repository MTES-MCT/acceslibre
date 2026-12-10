import json
import uuid
from datetime import datetime, timedelta
from unittest.mock import ANY, PropertyMock

import pytest
from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_api_key.models import APIKey

from api.authentication import UserAPIKeyAuthentication
from compte.models import UserAPIKey
from erp import schema
from erp.models import Accessibilite, Erp, ExternalSource
from tests.factories import (
    AccessibiliteFactory,
    ActiviteFactory,
    CommuneFactory,
    ErpFactory,
    ExternalSourceFactory,
    UserFactory,
)

User = get_user_model()


@pytest.fixture
def api_client():
    return APIClient()


@pytest.mark.django_db
class TestUserAPIKeyAuthenticationOnRpaErp:
    def _rpa_erp(self, mocker, user=None):
        erp = ErpFactory(with_accessibility=True, user=user)
        mocker.patch("erp.models.Erp.rpa", new_callable=PropertyMock(return_value=True))
        return erp

    def test_create_user_api_key_is_assigned_on_erp(self, api_client):
        owner = User.objects.create_user(username="creator")
        _, key = UserAPIKey.objects.create_key(name="creator-key", user=owner)

        ActiviteFactory(nom="Mairie")
        CommuneFactory(nom="Montreuil", code_postaux=["93100"], code_insee="93048", departement="93")

        payload = {
            "activite": "Mairie",
            "nom": "Mairie de Montreuil",
            "numero": "101",
            "voie": "rue Francis de Pressencé",
            "commune": "Montreuil",
            "code_insee": "93048",
            "code_postal": "93100",
            "accessibilite": {"entree_porte_presence": True},
        }

        response = api_client.post(
            reverse("erp-list"),
            data=payload,
            format="json",
            headers={"Authorization": f"Api-Key {key}"},
        )
        assert response.status_code == 201, response.json()

        erp = Erp.objects.get(nom="Mairie de Montreuil")
        assert erp.user == owner

    def test_user_api_key_is_assigned_on_erp(self, api_client, mocker):
        owner = User.objects.create_user(username="owner")
        erp = ErpFactory(with_accessibility=True, user=None)
        _, key = UserAPIKey.objects.create_key(name="owner-key", user=owner)

        response = api_client.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}),
            data={"accessibilite": {"commentaire": "updated via api key"}},
            format="json",
            headers={"Authorization": f"Api-Key {key}"},
        )
        assert response.status_code == 200

        erp.refresh_from_db()
        assert erp.user == owner

    def test_user_api_key_revoked_cannot_modify_rpa_erp(self, api_client, mocker):
        owner = User.objects.create_user(username="rpa_owner")
        erp = self._rpa_erp(mocker, user=owner)
        _, key = UserAPIKey.objects.create_key(name="owner-key", user=owner)

        api_key_obj, key = UserAPIKey.objects.create_key(name="owner-key", user=owner)
        api_key_obj.revoked = True
        api_key_obj.save()

        response = api_client.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}),
            data={"accessibilite": {"commentaire": "updated via api key"}},
            format="json",
            headers={"Authorization": f"Api-Key {key}"},
        )
        assert response.status_code == 403

    def test_uesr_api_key_expired_cannot_modify_rpa_erp(self, api_client, mocker):
        owner = User.objects.create_user(username="rpa_owner")
        erp = self._rpa_erp(mocker, user=owner)
        _, key = UserAPIKey.objects.create_key(name="owner-key", user=owner)

        api_key_obj, key = UserAPIKey.objects.create_key(name="owner-key", user=owner)
        api_key_obj.revoked = False
        api_key_obj.expiry_date = datetime.now() - timedelta(days=1)
        api_key_obj.save()

        response = api_client.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}),
            data={"accessibilite": {"commentaire": "updated via api key"}},
            format="json",
            headers={"Authorization": f"Api-Key {key}"},
        )
        assert response.status_code == 403

    def test_user_api_key_owner_can_modify_rpa_erp(self, api_client, mocker):
        owner = User.objects.create_user(username="rpa_owner")
        erp = self._rpa_erp(mocker, user=owner)
        _, key = UserAPIKey.objects.create_key(name="owner-key", user=owner)

        response = api_client.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}),
            data={"accessibilite": {"commentaire": "updated via api key"}},
            format="json",
            headers={"Authorization": f"Api-Key {key}"},
        )
        assert response.status_code == 200

    def test_user_api_key_stranger_cannot_modify_rpa_erp(self, api_client, mocker):
        owner = User.objects.create_user(username="rpa_owner2")
        stranger = User.objects.create_user(username="stranger")
        erp = self._rpa_erp(mocker, user=owner)
        _, key = UserAPIKey.objects.create_key(name="stranger-key", user=stranger)

        response = api_client.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}),
            data={"accessibilite": {"commentaire": "nope"}},
            format="json",
            headers={"Authorization": f"Api-Key {key}"},
        )
        assert response.status_code == 403

    def test_no_key_cannot_modify_rpa_erp(self, api_client, mocker):
        owner = User.objects.create_user(username="rpa_owner3")
        erp = self._rpa_erp(mocker, user=owner)

        response = api_client.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}),
            data={"accessibilite": {"commentaire": "nope"}},
            format="json",
        )
        assert response.status_code == 403

    def test_legacy_api_key_does_not_grant_ownership_on_rpa_erp(self, api_client, mocker):
        owner = User.objects.create_user(username="rpa_owner4")
        erp = self._rpa_erp(mocker, user=owner)
        _, key = APIKey.objects.create_key(name="legacy-key")

        response = api_client.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}),
            data={"accessibilite": {"commentaire": "nope"}},
            format="json",
            headers={"Authorization": f"Api-Key {key}"},
        )
        assert response.status_code == 403

    def test_legacy_api_key_still_works_for_non_rpa_erp(self, api_client):
        erp = ErpFactory(with_accessibility=True)
        _, key = APIKey.objects.create_key(name="legacy-key-nominal")

        response = api_client.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}),
            data={"accessibilite": {"commentaire": "still works"}},
            format="json",
            headers={"Authorization": f"Api-Key {key}"},
        )
        assert response.status_code == 200


@pytest.mark.django_db
class TestUserAPIKeyAuthenticationUnit:
    def test_no_header_returns_none(self, rf):
        request = rf.get("/")
        assert UserAPIKeyAuthentication().authenticate(request) is None

    def test_valid_key_returns_user_and_key_instance(self, rf):
        user = User.objects.create_user(username="alice")
        _, key = UserAPIKey.objects.create_key(name="alice-key", user=user)
        request = rf.get("/", HTTP_AUTHORIZATION=f"Api-Key {key}")

        result = UserAPIKeyAuthentication().authenticate(request)

        assert result is not None
        auth_user, auth_key = result
        assert auth_user == user
        assert auth_key.user == user

    def test_unknown_key_returns_none(self, rf):
        request = rf.get("/", HTTP_AUTHORIZATION="Api-Key nonexistent-key")
        assert UserAPIKeyAuthentication().authenticate(request) is None

    def test_revoked_key_returns_none(self, rf):
        user = User.objects.create_user(username="bob")
        api_key_obj, key = UserAPIKey.objects.create_key(name="bob-key", user=user)
        api_key_obj.revoked = True
        api_key_obj.save()

        request = rf.get("/", HTTP_AUTHORIZATION=f"Api-Key {key}")
        assert UserAPIKeyAuthentication().authenticate(request) is None


@pytest.fixture
def initial_erp():
    boulangerie = ActiviteFactory(nom="Boulangerie")
    commune = CommuneFactory(nom="Jacou", departement="34")

    return ErpFactory(
        nom="Aux bons croissants",
        numero="4",
        voie="grand rue",
        code_postal="34830",
        commune="Jacou",
        activite=boulangerie,
        commune_ext=commune,
        siret="52128577500016",
        ban_id="abcd_12345",
        geom=Point((3.9047933, 43.6648217)),
        accessibilite__sanitaires_presence=True,
        accessibilite__sanitaires_adaptes=False,
        accessibilite__commentaire="foo",
        accessibilite__entree_porte_presence=True,
        accessibilite__entree_reperage=True,
    )


@pytest.mark.usefixtures("api_client_authenticated")
class TestApi:
    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "url, status_code",
        [
            (reverse("openapi-schema"), 200),
            (reverse("apidocs"), 200),
            (reverse("api-root"), 200),
            (reverse("accessibilite-list"), 200),
            (reverse("accessibilite-help"), 200),
            (reverse("activite-list"), 200),
            (reverse("activite-list") + "?commune=Foo", 200),
            (reverse("erp-list"), 200),
        ],
    )
    def test_api_urls_ok(self, api_client_authenticated, url, status_code):
        response = api_client_authenticated.get(url)

        assert response.status_code == status_code

    @pytest.mark.django_db
    def test_apidocs_ignores_config_from_query_string(self, client):
        response = client.get(reverse("apidocs") + "?configUrl=https://evil.example/config.json")

        content = response.content.decode()
        assert response.status_code == 200
        assert "evil.example" not in content
        # Swagger-UI 3.x always merges config from the query string (configUrl, url, ...)
        assert "swagger-ui-dist@3" not in content
        assert "queryConfigEnabled: false" in content
        # Swagger-UI assets are self-hosted (version tracked in package.json),
        # no external CDN reference.
        assert "unpkg.com" not in content
        assert "/static/dist/swagger.js" in content
        assert "/static/dist/swagger.css" in content


@pytest.mark.usefixtures("api_client_authenticated")
@pytest.mark.django_db
class TestErpApi:
    def test_list(self, api_client_authenticated, initial_erp):
        response = api_client_authenticated.get(reverse("erp-list"))

        content = json.loads(response.content)
        assert content["count"] == 1
        assert content["page_size"] == 20
        erp_json = content["results"][0]
        assert erp_json["nom"] == "Aux bons croissants"
        assert erp_json["activite"]["nom"] == "Boulangerie"
        assert erp_json["activite"]["slug"] == "boulangerie"
        assert erp_json["code_postal"] == "34830"
        assert erp_json["published"] is True
        assert "user" not in erp_json
        assert erp_json["accessibilite"]["accueil"]["accueil_visibilite"] is None
        assert erp_json["accessibilite"]["transport"]["transport_station_presence"] is None

        # same request with clean
        response = api_client_authenticated.get(reverse("erp-list") + "?clean=true")
        content = json.loads(response.content)
        assert content["count"] == 1
        assert content["page_size"] == 20
        erp_json = content["results"][0]
        assert erp_json["nom"] == "Aux bons croissants"
        assert "transport" not in erp_json["accessibilite"]
        assert "accueil_visibilite" not in erp_json["accessibilite"]["accueil"]
        assert erp_json["accessibilite"]["accueil"]["sanitaires_presence"] is True
        assert erp_json["accessibilite"]["accueil"]["sanitaires_adaptes"] is False

        # same request with readable
        response = api_client_authenticated.get(reverse("erp-list") + "?readable=true")
        content = json.loads(response.content)
        erp_json = content["results"][0]
        assert erp_json["accessibilite"]["datas"]["accueil"]["accueil_visibilite"] is None
        assert (
            erp_json["accessibilite"]["datas"]["accueil"]["sanitaires_presence"]
            == "Des sanitaires sont mis à disposition dans l'établissement"
        )
        assert (
            erp_json["accessibilite"]["datas"]["accueil"]["sanitaires_adaptes"]
            == "Aucun sanitaire adapté mis à disposition dans l'établissement"
        )
        assert erp_json["accessibilite"]["datas"]["transport"]["transport_station_presence"] is None

        # same request with readable & clean
        response = api_client_authenticated.get(reverse("erp-list") + "?readable=true&clean=true")
        content = json.loads(response.content)
        erp_json = content["results"][0]
        assert "accueil_visibilite" not in erp_json["accessibilite"]["datas"]["accueil"]
        assert (
            erp_json["accessibilite"]["datas"]["accueil"]["sanitaires_presence"]
            == "Des sanitaires sont mis à disposition dans l'établissement"
        )
        assert (
            erp_json["accessibilite"]["datas"]["accueil"]["sanitaires_adaptes"]
            == "Aucun sanitaire adapté mis à disposition dans l'établissement"
        )
        assert "transport" not in erp_json["accessibilite"]["datas"]

    def test_list_sports_equipment(self, api_client_authenticated):
        gymnase = ActiviteFactory(nom="Gymnase")
        ErpFactory(
            nom="Gymnase Jean Moulin",
            activite=gymnase,
            accessibilite__stationnement_zone_depose_pmr=True,
            accessibilite__accueil_physique="non_forme",
            accessibilite__accueil_tribunes_presence=True,
            accessibilite__accueil_tribunes=True,
            accessibilite__accueil_tribunes_places=3,
            accessibilite__accueil_tribunes_localisation_places="niveau_aire_de_jeux",
            accessibilite__accueil_tribunes_places_avec_accompagnants=1,
            accessibilite__accueil_vestiaires=True,
            accessibilite__accueil_vestiaires_largeur_passage="superieur_a_110",
            accessibilite__accueil_casiers=True,
            accessibilite__accueil_casiers_adaptes=False,
            accessibilite__accueil_casiers_fermeture=["serrure_avec_cle", "autre"],
            accessibilite__accueil_prestations_complementaires=["score_visible"],
            accessibilite__accueil_presence_espaces_specifiques=["presence_espace_chiens_guides"],
            accessibilite__sanitaires_presence=True,
            accessibilite__sanitaires_adaptes=True,
            accessibilite__sanitaires_largeur_porte="entre_90_et_110",
            accessibilite__sanitaires_sens_transfert="gauche_et_droite",
            accessibilite__sanitaires_urinoirs=True,
        )

        response = api_client_authenticated.get(reverse("erp-list") + "?clean=true")
        access = response.json()["results"][0]["accessibilite"]
        assert access["transport"]["stationnement_zone_depose_pmr"] is True
        assert access["accueil"]["accueil_physique"] == "non_forme"
        assert access["accueil"]["accueil_vestiaires_largeur_passage"] == "superieur_a_110"
        assert access["accueil"]["sanitaires_largeur_porte"] == "entre_90_et_110"
        assert access["accueil"]["sanitaires_sens_transfert"] == "gauche_et_droite"
        assert access["accueil"]["accueil_tribunes_presence"] is True
        assert access["accueil"]["accueil_tribunes"] is True
        assert access["accueil"]["accueil_tribunes_places"] == 3
        assert access["accueil"]["accueil_tribunes_localisation_places"] == "niveau_aire_de_jeux"
        assert access["accueil"]["accueil_tribunes_places_avec_accompagnants"] == 1
        assert access["accueil"]["accueil_vestiaires"] is True
        assert access["accueil"]["accueil_casiers"] is True
        assert access["accueil"]["accueil_casiers_adaptes"] is False
        assert access["accueil"]["accueil_casiers_fermeture"] == ["serrure_avec_cle", "autre"]
        assert access["accueil"]["accueil_prestations_complementaires"] == ["score_visible"]
        assert access["accueil"]["accueil_presence_espaces_specifiques"] == ["presence_espace_chiens_guides"]
        assert access["accueil"]["sanitaires_urinoirs"] is True

        response = api_client_authenticated.get(reverse("erp-list") + "?readable=true&clean=true")
        datas = response.json()["results"][0]["accessibilite"]["datas"]
        assert datas["transport"]["stationnement_zone_depose_pmr"] == "Présence d'une zone de dépose PMR"
        assert (
            datas["accueil"]["accueil_physique"]
            == "Présence de personnel pendant les heures d'ouverture : Personnel non formé"
        )
        assert datas["accueil"]["accueil_tribunes_presence"] == "Présence de tribunes"
        assert datas["accueil"]["accueil_tribunes"] == "Places spectateurs avec dossier"
        assert (
            datas["accueil"]["accueil_tribunes_places"]
            == "Places accessibles pour les personnes en fauteuil roulant : 3"
        )
        assert (
            datas["accueil"]["accueil_tribunes_localisation_places"]
            == "Localisation des places : Places situées au niveau de l'aire de jeux"
        )
        assert datas["accueil"]["accueil_tribunes_places_avec_accompagnants"] == (
            "Places accompagnant à côté des places pour les personnes en fauteuil roulant : 1"
        )
        assert datas["accueil"]["accueil_casiers_fermeture"] == "Système de fermeture : Serrure avec clé, Autre"
        assert datas["accueil"]["sanitaires_urinoirs"] == "Urinoirs à différentes hauteurs"

    def test_list_geojson(self, api_client_authenticated, initial_erp):
        geojson_expected_for_erp = {
            "type": "FeatureCollection",
            "count": 1,
            "next": None,
            "previous": None,
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [3.9047933, 43.6648217]},
                    "properties": {
                        "uuid": str(initial_erp.uuid),
                        "nom": "Aux bons croissants",
                        "completion_rate": 17,
                        "adresse": "4 grand rue 34830 Jacou",
                        "activite": {"nom": "Boulangerie", "vector_icon": "building"},
                        "commune": "Jacou",
                        "web_url": "http://testserver/app/34-jacou/a/boulangerie/erp/aux-bons-croissants/",
                    },
                }
            ],
        }
        geojson_expected_for_no_results = {
            "type": "FeatureCollection",
            "count": 0,
            "next": None,
            "previous": None,
            "features": [],
        }

        response = api_client_authenticated.get(
            reverse("erp-list") + "?zone=3.897168,43.653841,3.929097,43.676100",
            headers={"Accept": "application/geo+json"},
        )
        assert response.json() == geojson_expected_for_erp
        # bbox without results
        response = api_client_authenticated.get(
            reverse("erp-list") + "?zone=4,44,5,45", headers={"Accept": "application/geo+json"}
        )
        assert response.json() == geojson_expected_for_no_results

        # combination of bbox + filter
        response = api_client_authenticated.get(
            reverse("erp-list") + "?zone=3.897168,43.653841,3.929097,43.676100&code_postal=34830",
            headers={"Accept": "application/geo+json"},
        )
        assert response.json() == geojson_expected_for_erp

        response = api_client_authenticated.get(
            reverse("erp-list") + "?zone=3.897168,43.653841,3.929097,43.676100&code_postal=26000",
            headers={"Accept": "application/geo+json"},
        )
        assert response.json() == geojson_expected_for_no_results

    def test_list_xml(self, api_client_authenticated, initial_erp):
        response = api_client_authenticated.get(reverse("erp-list") + "?format=xml")
        assert response.status_code == 200
        assert response["Content-Type"] == "application/xml; charset=utf-8"
        content = response.content.decode("utf-8")
        assert "<erp>" in content

    def test_list_can_show_drafts(self, api_client_authenticated, initial_erp):
        ErpFactory(published=False, user=None)

        response = api_client_authenticated.get(reverse("erp-list"))
        assert response.status_code == 200
        content = json.loads(response.content)
        assert len(content["results"]) == 1

        response = api_client_authenticated.get(reverse("erp-list") + "?with_drafts=false")
        assert response.status_code == 200
        content = json.loads(response.content)
        assert len(content["results"]) == 1

        response = api_client_authenticated.get(reverse("erp-list") + "?with_drafts=true")
        assert response.status_code == 200
        content = json.loads(response.content)
        assert len(content["results"]) == 2
        assert len([erp for erp in content["results"] if erp["published"] is False]) == 1

    def test_list_with_ordering_municipality(self, api_client_authenticated):
        ErpFactory(commune="Foo")
        ErpFactory(commune="Bar")

        response = api_client_authenticated.get(reverse("erp-list") + "?sortType=municipality&where=Foo")
        assert response.status_code == 200
        content = json.loads(response.content)
        assert len(content["results"]) == 2
        assert content["results"][0]["commune"] == "Foo"
        assert content["results"][1]["commune"] == "Bar"

    def test_list_with_ordering_municipality_with_empty_query(self, api_client_authenticated):
        ErpFactory(commune="Bar")
        ErpFactory(commune="Foo")

        response = api_client_authenticated.get(reverse("erp-list") + "?sortType=municipality&where=Foo&q=")
        assert response.status_code == 200
        content = json.loads(response.content)
        assert len(content["results"]) == 2
        assert content["results"][0]["commune"] == "Foo"
        assert content["results"][1]["commune"] == "Bar"

    def test_list_with_ordering_departement(self, api_client_authenticated):
        ErpFactory(code_postal=62000)
        ErpFactory(code_postal=59000)

        response = api_client_authenticated.get(reverse("erp-list") + "?sortType=departement&where=59")
        assert response.status_code == 200
        content = json.loads(response.content)
        assert len(content["results"]) == 2
        assert content["results"][0]["code_postal"] == "59000"
        assert content["results"][1]["code_postal"] == "62000"

    def test_list_page_size(self, api_client_authenticated, initial_erp):
        response = api_client_authenticated.get(reverse("erp-list") + "?page_size=25")
        content = json.loads(response.content)
        assert len(content["results"]) == 1
        assert content["page_size"] == 25

    def test_list_qs(self, api_client_authenticated, initial_erp):
        response = api_client_authenticated.get(reverse("erp-list") + "?q=croissants")
        content = json.loads(response.content)
        assert len(content["results"]) == 1

        response = api_client_authenticated.get(reverse("erp-list") + "?q=nexiste_pas")
        content = json.loads(response.content)
        assert len(content["results"]) == 0

    def test_list_postal_code(self, api_client_authenticated, initial_erp):
        erp2 = initial_erp
        erp2.pk = None
        erp2.uuid = uuid.uuid4()
        erp2.save()
        response = api_client_authenticated.get(reverse("erp-list") + "?code_postal=34830")
        content = json.loads(response.content)
        assert len(content["results"]) == 2
        assert all([e["code_postal"] == "34830" for e in content["results"]])

        erp2.code_postal = 75010
        erp2.save()
        response = api_client_authenticated.get(reverse("erp-list") + "?code_postal=34830")
        content = json.loads(response.content)
        assert len(content["results"]) == 1
        assert all([e["code_postal"] == "34830" for e in content["results"]])

    def test_list_asp_id(self, api_client_authenticated, initial_erp):
        response = api_client_authenticated.get(reverse("erp-list") + "?asp_id_not_null=true")
        content = json.loads(response.content)
        assert len(content["results"]) == 0

        response = api_client_authenticated.get(reverse("erp-list") + "?asp_id_not_null=false")
        content = json.loads(response.content)
        assert len(content["results"]) == 1

    def test_list_filters(self, api_client_authenticated, initial_erp):
        response = api_client_authenticated.get(reverse("erp-list") + "?source=public")
        content = json.loads(response.content)
        assert len(content["results"]) == 1

        response = api_client_authenticated.get(reverse("erp-list") + "?source=rnb")
        content = json.loads(response.content)
        assert len(content["results"]) == 0

        ExternalSource.objects.create(source=ExternalSource.SOURCE_RNB, source_id="abc", erp=initial_erp)

        response = api_client_authenticated.get(reverse("erp-list") + "?source=rnb")
        content = json.loads(response.content)
        assert len(content["results"]) == 1

    def test_list_filter_by_multiple_activities(self, api_client_authenticated):
        mairie = ActiviteFactory(nom="Mairie")
        boulangerie = ActiviteFactory(nom="Boulangerie")
        ErpFactory(nom="Mairie de Jacou", activite=mairie)
        ErpFactory(nom="Boulangerie de Jacou", activite=boulangerie)
        ErpFactory(nom="Pharmacie de Jacou", activite=ActiviteFactory(nom="Pharmacie"))

        response = api_client_authenticated.get(reverse("erp-list") + "?activite=mairie")
        content = json.loads(response.content)
        assert [erp["nom"] for erp in content["results"]] == ["Mairie de Jacou"]

        for query in ("?activite=mairie&activite=boulangerie", "?activite=mairie,boulangerie"):
            response = api_client_authenticated.get(reverse("erp-list") + query)
            content = json.loads(response.content)
            assert {erp["nom"] for erp in content["results"]} == {"Mairie de Jacou", "Boulangerie de Jacou"}

    def test_list_filter_by_completion_rate(self, api_client_authenticated):
        low = ErpFactory(nom="Low", with_accessibility=True)
        mid = ErpFactory(nom="Mid", with_accessibility=True)
        high = ErpFactory(nom="High", with_accessibility=True)
        no_accessibility = ErpFactory(nom="No accessibility")
        for erp, rate in ((low, 10), (mid, 50), (high, 90)):
            Accessibilite.objects.filter(erp=erp).update(completion_rate=rate)

        response = api_client_authenticated.get(reverse("erp-list") + "?completion_rate_min=40&completion_rate_max=80")
        content = json.loads(response.content)
        assert [erp["nom"] for erp in content["results"]] == ["Mid"]

        response = api_client_authenticated.get(reverse("erp-list") + "?completion_rate_min=40")
        content = json.loads(response.content)
        assert [erp["nom"] for erp in content["results"]] == ["High", "Mid"]

        response = api_client_authenticated.get(reverse("erp-list") + "?completion_rate_max=20")
        content = json.loads(response.content)
        assert [erp["nom"] for erp in content["results"]] == ["Low"]

        response = api_client_authenticated.get(reverse("erp-list") + "?completion_rate_min=0")
        content = json.loads(response.content)
        assert {erp["nom"] for erp in content["results"]} == {"Low", "Mid", "High"}
        assert no_accessibility.nom not in {erp["nom"] for erp in content["results"]}

    @pytest.mark.parametrize(
        "query",
        (
            "?completion_rate_min=abc",
            "?completion_rate_min=101",
            "?completion_rate_max=-1",
            "?completion_rate_min=80&completion_rate_max=20",
        ),
    )
    def test_list_filter_by_completion_rate_invalid(self, api_client_authenticated, query):
        response = api_client_authenticated.get(reverse("erp-list") + query)
        assert response.status_code == 400

    def test_list_ordering_by_completion_rate(self, api_client_authenticated):
        first = ErpFactory(nom="First", with_accessibility=True)
        second = ErpFactory(nom="Second", with_accessibility=True)
        third = ErpFactory(nom="Third", with_accessibility=True)
        for erp, rate in ((first, 90), (second, 10), (third, 50)):
            Accessibilite.objects.filter(erp=erp).update(completion_rate=rate)

        response = api_client_authenticated.get(reverse("erp-list") + "?ordering=completion_rate")
        content = json.loads(response.content)
        assert [erp["nom"] for erp in content["results"]] == ["Second", "Third", "First"]

        response = api_client_authenticated.get(reverse("erp-list") + "?ordering=-completion_rate")
        content = json.loads(response.content)
        assert [erp["nom"] for erp in content["results"]] == ["First", "Third", "Second"]

    def test_detail(self, api_client_authenticated, initial_erp):
        response = api_client_authenticated.get(reverse("erp-detail", kwargs={"slug": initial_erp.slug}))
        assert response.json() == {
            "url": "http://testserver/api/erps/aux-bons-croissants/",
            "web_url": "http://testserver/app/34-jacou/a/boulangerie/erp/aux-bons-croissants/",
            "uuid": ANY,
            "activite": {"nom": "Boulangerie", "slug": "boulangerie"},
            "nom": "Aux bons croissants",
            "slug": "aux-bons-croissants",
            "adresse": "4 grand rue 34830 Jacou",
            "commune": "Jacou",
            "code_insee": ANY,
            "code_postal": "34830",
            "geom": {"type": "Point", "coordinates": [3.9047933, 43.6648217]},
            "ban_id": "abcd_12345",
            "siret": "52128577500016",
            "telephone": None,
            "site_internet": None,
            "contact_email": None,
            "contact_url": None,
            "user_type": "system",
            "created_at": ANY,
            "updated_at": ANY,
            "published": True,
            "completion_rate": 17,
            "accessibilite": {
                "url": f"http://testserver/api/accessibilite/{initial_erp.accessibilite.id}/",
                "erp": "http://testserver/api/erps/aux-bons-croissants/",
                "transport": {
                    "transport_station_presence": None,
                    "transport_information": None,
                    "stationnement_presence": None,
                    "stationnement_pmr": None,
                    "stationnement_ext_presence": None,
                    "stationnement_ext_pmr": None,
                    "stationnement_zone_depose_pmr": None,
                    "transport_bureau_de_vote_accessibilite": None,
                },
                "cheminement_ext": {
                    "cheminement_ext_presence": None,
                    "cheminement_ext_signaletique_exterieure": None,
                    "cheminement_ext_terrain_stable": None,
                    "cheminement_ext_plain_pied": None,
                    "cheminement_ext_ascenseur": None,
                    "cheminement_ext_ascenseur_pmr": None,
                    "cheminement_ext_nombre_marches": None,
                    "cheminement_ext_sens_marches": None,
                    "cheminement_ext_reperage_marches": None,
                    "cheminement_ext_main_courante": None,
                    "cheminement_ext_rampe": None,
                    "cheminement_ext_pente_presence": None,
                    "cheminement_ext_pente_degre_difficulte": None,
                    "cheminement_ext_pente_longueur": None,
                    "cheminement_ext_devers": None,
                    "cheminement_ext_bande_guidage": None,
                    "cheminement_ext_retrecissement": None,
                },
                "entree": {
                    "entree_reperage": True,
                    "entree_porte_presence": True,
                    "entree_porte_manoeuvre": None,
                    "entree_porte_type": None,
                    "entree_vitree": None,
                    "entree_vitree_vitrophanie": None,
                    "entree_plain_pied": None,
                    "entree_ascenseur": None,
                    "entree_ascenseur_pmr": None,
                    "entree_marches": None,
                    "entree_marches_sens": None,
                    "entree_marches_reperage": None,
                    "entree_marches_main_courante": None,
                    "entree_marches_rampe": None,
                    "entree_dispositif_appel": None,
                    "entree_dispositif_appel_type": [],
                    "entree_balise_sonore": None,
                    "entree_aide_humaine": None,
                    "entree_largeur_mini": None,
                    "entree_pmr": None,
                    "entree_pmr_informations": None,
                },
                "accueil": {
                    "accueil_visibilite": None,
                    "accueil_signaletique_interieure": None,
                    "accueil_cheminement_plain_pied": None,
                    "accueil_cheminement_ascenseur": None,
                    "accueil_cheminement_ascenseur_pmr": None,
                    "accueil_cheminement_nombre_marches": None,
                    "accueil_cheminement_sens_marches": None,
                    "accueil_cheminement_reperage_marches": None,
                    "accueil_cheminement_main_courante": None,
                    "accueil_cheminement_rampe": None,
                    "accueil_retrecissement": None,
                    "accueil_chambre_nombre_accessibles": None,
                    "accueil_chambre_douche_plain_pied": None,
                    "accueil_chambre_douche_siege": None,
                    "accueil_chambre_douche_barre_appui": None,
                    "accueil_chambre_sanitaires_barre_appui": None,
                    "accueil_chambre_sanitaires_espace_usage": None,
                    "accueil_chambre_numero_visible": None,
                    "accueil_chambre_equipement_alerte": None,
                    "accueil_chambre_accompagnement": None,
                    "accueil_personnels": None,
                    "accueil_audiodescription_presence": None,
                    "accueil_audiodescription": [],
                    "accueil_equipements_malentendants_presence": None,
                    "accueil_equipements_malentendants": [],
                    "sanitaires_presence": True,
                    "sanitaires_adaptes": False,
                    "sanitaires_largeur_porte": None,
                    "sanitaires_sens_transfert": None,
                    "accueil_ascenseur_etage": None,
                    "accueil_ascenseur_etage_pmr": None,
                    "accueil_classes_accessibilite": None,
                    "accueil_espaces_ouverts": [],
                    "accueil_urne_accessibilite": None,
                    "accueil_isoloir_accessibilite": None,
                    "accueil_soignant": None,
                    "accueil_soignant_experience": [],
                    "accueil_salle_consultation_accessible": None,
                    "accueil_consultation_domicile": None,
                    "accueil_prise_en_charge_patients": [],
                    "accueil_physique": None,
                    "accueil_aire_de_jeux": None,
                    "accueil_tribunes_presence": None,
                    "accueil_tribunes": None,
                    "accueil_tribunes_places": None,
                    "accueil_tribunes_localisation_places": None,
                    "accueil_tribunes_places_avec_accompagnants": None,
                    "accueil_vestiaires": None,
                    "accueil_vestiaires_largeur_passage": None,
                    "accueil_douches_collectives": None,
                    "accueil_douches_collectives_adaptees": None,
                    "accueil_douches_individuelles": None,
                    "accueil_douches_individuelles_adaptees": None,
                    "accueil_casiers": None,
                    "accueil_casiers_adaptes": None,
                    "accueil_casiers_fermeture": [],
                    "accueil_prestations_complementaires": [],
                    "accueil_presence_espaces_specifiques": [],
                    "sanitaires_urinoirs": None,
                },
                "registre": {"registre_url": None},
                "conformite": {"conformite": None},
                "commentaire": {
                    "labels": [],
                    "labels_familles_handicap": [],
                    "labels_autre": None,
                    "commentaire": "foo",
                },
            },
            "distance": None,
            "source_id": None,
            "asp_id": None,
            "sources": [],
        }

    def test_post_patch(self, api_client_authenticated, activite):
        CommuneFactory(nom="Montreuil", code_postaux=["93100"], code_insee="93048", departement="93")
        assert not Erp.objects.filter(nom="Mairie de Montreuil").first()
        payload = {
            "activite": "Mairie",
            "nom": "Mairie de Montreuil",
            "numero": "101",
            "voie": "rue Francis de Pressencé",
            "commune": "Montreuil",
            "code_insee": "69100",
            "code_postal": "69100",
            "site_internet": "https://example.com",
            "contact_email": "user@example.com",
            "contact_url": "https://example.com/contact",
            "accessibilite": {
                "transport_station_presence": True,
                "transport_information": "string",
                "stationnement_presence": True,
                "stationnement_pmr": True,
                "stationnement_ext_presence": True,
                "stationnement_ext_pmr": True,
                "cheminement_ext_presence": True,
                "cheminement_ext_plain_pied": False,
                "cheminement_ext_terrain_stable": True,
                "cheminement_ext_nombre_marches": 32767,
                "cheminement_ext_sens_marches": "montant",
                "cheminement_ext_reperage_marches": True,
                "cheminement_ext_main_courante": True,
                "cheminement_ext_rampe": "aucune",
                "cheminement_ext_ascenseur": True,
                "cheminement_ext_pente_presence": True,
                "cheminement_ext_pente_degre_difficulte": "légère",
                "cheminement_ext_pente_longueur": "courte",
                "cheminement_ext_devers": "aucun",
                "cheminement_ext_bande_guidage": True,
                "cheminement_ext_retrecissement": True,
                "entree_reperage": True,
                "entree_porte_presence": True,
                "entree_porte_manoeuvre": "battante",
                "entree_porte_type": "manuelle",
                "entree_vitree": True,
                "entree_vitree_vitrophanie": True,
                "entree_plain_pied": False,
                "entree_marches": 32767,
                "entree_marches_sens": "montant",
                "entree_marches_reperage": True,
                "entree_marches_main_courante": True,
                "entree_marches_rampe": "aucune",
                "entree_balise_sonore": True,
                "entree_dispositif_appel": True,
                "entree_dispositif_appel_type": ["bouton"],
                "entree_aide_humaine": True,
                "entree_ascenseur": True,
                "entree_largeur_mini": 32767,
                "entree_pmr": True,
                "entree_pmr_informations": "string",
                "accueil_visibilite": True,
                "accueil_personnels": "aucun",
                "accueil_audiodescription_presence": True,
                "accueil_audiodescription": ["avec_équipement_permanent"],
                "accueil_equipements_malentendants_presence": True,
                "accueil_equipements_malentendants": ["bim"],
                "accueil_cheminement_plain_pied": False,
                "accueil_cheminement_nombre_marches": 32767,
                "accueil_cheminement_sens_marches": "montant",
                "accueil_cheminement_reperage_marches": True,
                "accueil_cheminement_main_courante": True,
                "accueil_cheminement_rampe": "aucune",
                "accueil_cheminement_ascenseur": True,
                "accueil_retrecissement": True,
                "sanitaires_presence": True,
                "sanitaires_adaptes": True,
                "labels": ["th"],
                "labels_familles_handicap": ["auditif"],
                "labels_autre": "autre_label",
                "commentaire": "string",
                "conformite": True,
            },
            "source": ExternalSource.SOURCE_ACCESLIBRE,
            "source_id": "string",
            "asp_id": "string",
            "sources": [
                {"source": ExternalSource.SOURCE_API, "source_id": "456"},
            ],
        }

        response = api_client_authenticated.post(reverse("erp-list"), data=payload, format="json")
        assert response.status_code == 201, response.json()
        erp_json = response.json()
        assert "slug" in erp_json
        assert erp_json["nom"] == "Mairie de Montreuil"
        assert (erp := Erp.objects.filter(nom="Mairie de Montreuil").first())
        assert erp.published is True
        assert erp.activite.slug == "mairie"
        assert erp.accessibilite.transport_station_presence is True
        assert erp.sources.count() == 2
        assert erp.sources.filter(source=ExternalSource.SOURCE_ACCESLIBRE).first().source_id == "string", (
            "Signal should have maintained the synch between erp.source and erp.sources"
        )
        assert erp.sources.filter(source=ExternalSource.SOURCE_API).first().source_id == "456"

        response = api_client_authenticated.post(reverse("erp-list"), data=payload, format="json")
        assert response.status_code == 400, response.json()
        reason = response.json()["asp_id"][0]
        assert "Un objet Établissement avec ce champ ASP ID existe déjà."

        payload.pop("asp_id")
        response = api_client_authenticated.post(reverse("erp-list"), data=payload, format="json")
        assert response.status_code == 400, response.json()
        reason = response.json()["non_field_errors"][0]
        assert "Potentiel doublon" in reason, "Should raise for duplicated ERP"
        assert erp.slug in reason
        assert str(erp.id) in reason

        payload["activite"] = "Activité inconnue"
        response = api_client_authenticated.post(reverse("erp-list"), data=payload, format="json")
        assert response.status_code == 400
        assert response.json() == {"activite": ["L'objet avec nom=Activité inconnue n'existe pas."]}

        response = api_client_authenticated.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}), data={}, format="json"
        )
        assert response.status_code == 400, "invalid payload should raise a 400 error"

        payload = {
            "accessibilite": {
                "transport_station_presence": False,
                "transport_information": "",
                "commentaire": "New comment",
            }
        }
        response = api_client_authenticated.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}), data=payload, format="json"
        )
        assert response.status_code == 200, response.json()
        erp.accessibilite.refresh_from_db()
        assert erp.accessibilite.transport_station_presence is False, "Should change access info"
        assert erp.accessibilite.commentaire == "New comment"

        payload = {"accessibilite": {"commentaire": "Updated comment"}}
        response = api_client_authenticated.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}), data=payload, format="json"
        )
        assert response.status_code == 200, response.json()
        erp.accessibilite.refresh_from_db()
        assert erp.accessibilite.transport_station_presence is False, "Should have kept access info"
        assert erp.accessibilite.commentaire == "Updated comment"

        payload = {"accessibilite": {"transport_station_presence": None}}
        response = api_client_authenticated.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}), data=payload, format="json"
        )
        assert response.status_code == 200, response.json()
        erp.accessibilite.refresh_from_db()
        assert erp.accessibilite.transport_station_presence is False, "Should not be able to empty things"

        response = api_client_authenticated.delete(
            reverse("erp-detail", kwargs={"slug": erp.slug}), data=payload, format="json"
        )
        assert response.status_code == 405
        erp.refresh_from_db()
        assert erp is not None, "should not be able to delete an ERP via API"

    def test_post_patch_rpa(self, api_client_authenticated, mocker):
        erp = ErpFactory(with_accessibility=True)
        mocker.patch("erp.models.Erp.rpa", new_callable=PropertyMock(return_value=True))
        assert erp.rpa is True

        payload = {
            "accessibilite": {
                "transport_station_presence": False,
                "transport_information": "",
                "commentaire": "New comment",
            }
        }
        response = api_client_authenticated.patch(
            reverse("erp-detail", kwargs={"slug": erp.slug}), data=payload, format="json"
        )
        assert response.status_code == 403

    @pytest.mark.parametrize(
        "names, q, expected",
        (
            (
                ["Musée du Louvre", "Lieu culturel", "Culture", "Cultura"],
                "Cultura",
                ["Cultura", "Culture", "Lieu culturel", "Musée du Louvre"],
            ),
            (
                ["Musée du Louvre", "Lieu culturel", "Culture", "Cultura"],
                "Culture",
                ["Culture", "Cultura", "Lieu culturel", "Musée du Louvre"],
            ),
        ),
    )
    @pytest.mark.django_db
    def test_search_name_ranking(self, api_client_authenticated, names, q, expected):
        activity = ActiviteFactory(nom="Culture", mots_cles=["culture", "musée", "exposition"])
        for name in names:
            ErpFactory(nom=name, activite=activity)

        unrelated_erp = ErpFactory(nom="nothing related")

        response = api_client_authenticated.get(f"{reverse('erp-list')}?q={q}")

        assert response.status_code == 200
        response_names = [erp["nom"] for erp in response.json()["results"]]
        assert response_names == expected
        assert unrelated_erp.nom not in response_names


@pytest.mark.usefixtures("api_client_authenticated")
@pytest.mark.django_db
class TestActiviteApi:
    def test_get(self, api_client_authenticated, initial_erp):
        response = api_client_authenticated.get(reverse("activite-list"))
        assert response.json() == {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [{"nom": "Boulangerie", "slug": "boulangerie", "count": 1}],
        }


@pytest.mark.usefixtures("api_client_authenticated")
@pytest.mark.django_db
class TestAccessibiliteApi:
    def test_get(self, api_client_authenticated, initial_erp):
        response = api_client_authenticated.get(reverse("accessibilite-list"))
        assert response.json() == {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "url": f"http://testserver/api/accessibilite/{initial_erp.accessibilite.id}/",
                    "erp": "http://testserver/api/erps/aux-bons-croissants/",
                    "transport": {
                        "transport_station_presence": None,
                        "transport_information": None,
                        "transport_bureau_de_vote_accessibilite": None,
                        "stationnement_presence": None,
                        "stationnement_pmr": None,
                        "stationnement_ext_presence": None,
                        "stationnement_ext_pmr": None,
                        "stationnement_zone_depose_pmr": None,
                    },
                    "cheminement_ext": {
                        "cheminement_ext_presence": None,
                        "cheminement_ext_sens_marches": None,
                        "cheminement_ext_terrain_stable": None,
                        "cheminement_ext_plain_pied": None,
                        "cheminement_ext_ascenseur": None,
                        "cheminement_ext_ascenseur_pmr": None,
                        "cheminement_ext_nombre_marches": None,
                        "cheminement_ext_signaletique_exterieure": None,
                        "cheminement_ext_reperage_marches": None,
                        "cheminement_ext_main_courante": None,
                        "cheminement_ext_rampe": None,
                        "cheminement_ext_pente_presence": None,
                        "cheminement_ext_pente_degre_difficulte": None,
                        "cheminement_ext_pente_longueur": None,
                        "cheminement_ext_devers": None,
                        "cheminement_ext_bande_guidage": None,
                        "cheminement_ext_retrecissement": None,
                    },
                    "entree": {
                        "entree_reperage": True,
                        "entree_porte_presence": True,
                        "entree_porte_manoeuvre": None,
                        "entree_porte_type": None,
                        "entree_vitree": None,
                        "entree_vitree_vitrophanie": None,
                        "entree_plain_pied": None,
                        "entree_ascenseur": None,
                        "entree_ascenseur_pmr": None,
                        "entree_marches": None,
                        "entree_marches_sens": None,
                        "entree_marches_reperage": None,
                        "entree_marches_main_courante": None,
                        "entree_marches_rampe": None,
                        "entree_dispositif_appel": None,
                        "entree_dispositif_appel_type": [],
                        "entree_balise_sonore": None,
                        "entree_aide_humaine": None,
                        "entree_largeur_mini": None,
                        "entree_pmr": None,
                        "entree_pmr_informations": None,
                    },
                    "accueil": {
                        "accueil_visibilite": None,
                        "accueil_signaletique_interieure": None,
                        "accueil_cheminement_plain_pied": None,
                        "accueil_cheminement_ascenseur": None,
                        "accueil_cheminement_ascenseur_pmr": None,
                        "accueil_cheminement_nombre_marches": None,
                        "accueil_cheminement_sens_marches": None,
                        "accueil_cheminement_reperage_marches": None,
                        "accueil_cheminement_main_courante": None,
                        "accueil_cheminement_rampe": None,
                        "accueil_retrecissement": None,
                        "accueil_chambre_nombre_accessibles": None,
                        "accueil_chambre_douche_plain_pied": None,
                        "accueil_chambre_douche_siege": None,
                        "accueil_chambre_douche_barre_appui": None,
                        "accueil_chambre_sanitaires_barre_appui": None,
                        "accueil_chambre_sanitaires_espace_usage": None,
                        "accueil_chambre_numero_visible": None,
                        "accueil_chambre_equipement_alerte": None,
                        "accueil_chambre_accompagnement": None,
                        "accueil_personnels": None,
                        "accueil_audiodescription_presence": None,
                        "accueil_audiodescription": [],
                        "accueil_equipements_malentendants_presence": None,
                        "accueil_equipements_malentendants": [],
                        "sanitaires_presence": True,
                        "sanitaires_adaptes": False,
                        "sanitaires_largeur_porte": None,
                        "sanitaires_sens_transfert": None,
                        "accueil_ascenseur_etage": None,
                        "accueil_ascenseur_etage_pmr": None,
                        "accueil_classes_accessibilite": None,
                        "accueil_espaces_ouverts": [],
                        "accueil_isoloir_accessibilite": None,
                        "accueil_urne_accessibilite": None,
                        "accueil_soignant": None,
                        "accueil_soignant_experience": [],
                        "accueil_salle_consultation_accessible": None,
                        "accueil_consultation_domicile": None,
                        "accueil_prise_en_charge_patients": [],
                        "accueil_physique": None,
                        "accueil_aire_de_jeux": None,
                        "accueil_tribunes_presence": None,
                        "accueil_tribunes": None,
                        "accueil_tribunes_places": None,
                        "accueil_tribunes_localisation_places": None,
                        "accueil_tribunes_places_avec_accompagnants": None,
                        "accueil_vestiaires": None,
                        "accueil_vestiaires_largeur_passage": None,
                        "accueil_douches_collectives": None,
                        "accueil_douches_collectives_adaptees": None,
                        "accueil_douches_individuelles": None,
                        "accueil_douches_individuelles_adaptees": None,
                        "accueil_casiers": None,
                        "accueil_casiers_adaptes": None,
                        "accueil_casiers_fermeture": [],
                        "accueil_prestations_complementaires": [],
                        "accueil_presence_espaces_specifiques": [],
                        "sanitaires_urinoirs": None,
                    },
                    "registre": {"registre_url": None},
                    "conformite": {"conformite": None},
                    "commentaire": {
                        "labels": [],
                        "labels_familles_handicap": [],
                        "labels_autre": None,
                        "commentaire": "foo",
                    },
                }
            ],
        }


@pytest.mark.django_db
@pytest.mark.usefixtures("api_client_authenticated")
def test_list_can_filter_on_date(api_client_authenticated):
    date = datetime.now() - timedelta(days=10)

    erp = ErpFactory(published=True)
    Erp.objects.update(created_at=date, updated_at=date)
    AccessibiliteFactory(erp=erp, created_at=date, updated_at=date)
    Accessibilite.objects.update(created_at=date, updated_at=date)

    response = api_client_authenticated.get(reverse("erp-list") + "?created_or_updated_in_last_days=2")
    assert response.status_code == 200
    assert len(response.json()["results"]) == 0

    response = api_client_authenticated.get(reverse("erp-list") + "?created_or_updated_in_last_days=15")
    assert response.status_code == 200
    assert len(response.json()["results"]) == 1


@pytest.mark.usefixtures("api_client_authenticated")
class TestWidgetApi:
    @pytest.mark.django_db
    def test_nominal_case(self, api_client_authenticated):
        access_infos = {
            "stationnement_presence": True,
            "stationnement_pmr": True,
            "cheminement_ext_presence": True,
            "cheminement_ext_terrain_stable": False,
            "entree_plain_pied": False,
            "entree_marches_rampe": "amovible",
            "entree_largeur_mini": 79,
            "accueil_personnels": "non-formés",
            "entree_balise_sonore": True,
            "accueil_audiodescription_presence": True,
            "accueil_audiodescription": ["avec_équipement_occasionnel"],
            "accueil_equipements_malentendants_presence": True,
            "accueil_equipements_malentendants": ["bim", "bmp"],
            "sanitaires_presence": True,
            "sanitaires_adaptes": False,
            "accueil_chambre_nombre_accessibles": 2,
            "accueil_ascenseur_etage": schema.ACCUEIL_ASCENSEUR_ETAGE_OUI,
            "accueil_ascenseur_etage_pmr": None,
            "accueil_classes_accessibilite": schema.ACCUEIL_CLASSES_TOUTES_ACCESSIBLES,
            "accueil_aire_de_jeux": False,
            "accueil_tribunes_presence": True,
            "accueil_tribunes_places": 2,
            "accueil_tribunes_places_avec_accompagnants": 1,
            "accueil_vestiaires": True,
            "accueil_douches_individuelles": True,
            "accueil_douches_individuelles_adaptees": False,
            "accueil_douches_collectives": True,
            "accueil_douches_collectives_adaptees": True,
        }

        erp = ErpFactory(published=True)
        AccessibiliteFactory(erp=erp, **access_infos)

        response = api_client_authenticated.get(reverse("erp-widget", kwargs={"slug": erp.slug}))
        assert response.status_code == 200

        expected = {
            "slug": erp.slug,
            "created_at": ANY,
            "updated_at": ANY,
            "sections": [
                {
                    "title": "stationnement",
                    "labels": ["Stationnement adapté dans l'établissement"],
                    "icon": "http://testserver/static/img/car.png",
                },
                {
                    "title": "accès",
                    "labels": ["Difficulté sur le chemin d'accès", "Entrée rendue accessible par rampe mais étroite"],
                    "icon": "http://testserver/static/img/path.png",
                },
                {
                    "title": "personnel",
                    "labels": ["Personnel non formé"],
                    "icon": "http://testserver/static/img/people.png",
                },
                {
                    "title": "balise sonore",
                    "labels": ["Balise sonore"],
                    "icon": "http://testserver/static/img/beacon_widget.png",
                },
                {
                    "title": "audiodescription",
                    "labels": ["avec équipement occasionnel selon la programmation"],
                    "icon": "http://testserver/static/img/audiodescription.png",
                },
                {
                    "title": "équipements sourd et malentendant",
                    "labels": [
                        "boucle à induction magnétique fixe",
                        "boucle à induction magnétique portative",
                    ],
                    "icon": "http://testserver/static/img/assistive-listening-systems.png",
                },
                {
                    "title": "sanitaire",
                    "labels": ["Sanitaire non adapté"],
                    "icon": "http://testserver/static/img/wc.png",
                },
                {
                    "title": "chambres accessibles",
                    "labels": ["2 chambres accessibles"],
                    "icon": "http://testserver/static/img/chambre_accessible.png",
                },
                {
                    "title": "ascenseur étage",
                    "labels": ["Étages desservis par un ascenseur"],
                    "icon": "http://testserver/static/img/ascenseur_etage_pmr.png",
                },
                {
                    "title": "accessibilité salle de classe",
                    "labels": ["Toutes les salles de classes sont accessibles"],
                    "icon": "http://testserver/static/img/accessibilite_salle_de_classe.png",
                },
                {
                    "title": "équipements sportifs",
                    "labels": [
                        "Aire de jeux non accessible",
                        "2 places accessibles avec 1 place accompagnant",
                        "Vestiaires accessibles",
                        "Douches collectives accessibles",
                    ],
                    "icon": "http://testserver/static/img/equipements-sportifs-widget.png",
                },
            ],
        }

        assert response.json() == expected

    @pytest.mark.django_db
    def test_low_completion_case(self, api_client_authenticated):
        access_infos = {
            "entree_plain_pied": False,
            "entree_marches_rampe": "fixe",
            "entree_largeur_mini": 80,
        }

        erp = ErpFactory(published=True)
        AccessibiliteFactory(erp=erp, **access_infos)

        response = api_client_authenticated.get(reverse("erp-widget", kwargs={"slug": erp.slug}))
        assert response.status_code == 200

        expected = {
            "slug": erp.slug,
            "created_at": ANY,
            "updated_at": ANY,
            "sections": [
                {
                    "title": "accès",
                    "labels": ["Accès à l'entrée par une rampe"],
                    "icon": "http://testserver/static/img/path.png",
                },
            ],
        }

        assert response.json() == expected

    @pytest.mark.django_db
    def test_not_found_case(self, api_client_authenticated):
        response = api_client_authenticated.get(reverse("erp-widget", kwargs={"slug": "unknown-slug"}))
        assert response.status_code == 404

    @pytest.mark.django_db
    def test_asp_id(self, api_client_authenticated):
        erp = ErpFactory(published=True, asp_id="123456789")
        AccessibiliteFactory(erp=erp)

        response = api_client_authenticated.get(reverse("erp-widget", kwargs={"slug": erp.asp_id}))
        assert response.status_code == 200
        assert response.json() == {
            "slug": erp.slug,
            "created_at": ANY,
            "updated_at": ANY,
            "sections": [],
        }

    @pytest.mark.django_db
    def test_openapi_schema(self, api_client_authenticated):
        response = api_client_authenticated.get(reverse("openapi-schema"), {"format": "openapi-json"})
        assert response.status_code == 200

        openapi = response.json()
        response_schema = openapi["paths"]["/api/erps/{slug}/widget/"]["get"]["responses"]["200"]["content"][
            "application/json"
        ]["schema"]
        assert response_schema == {"$ref": "#/components/schemas/Widget"}

        widget_schema = openapi["components"]["schemas"]["Widget"]
        assert set(widget_schema["properties"]) == {"slug", "created_at", "updated_at", "sections"}

        sections_schema = widget_schema["properties"]["sections"]
        assert sections_schema["type"] == "array"
        assert sections_schema["items"]["type"] == "object"
        assert sections_schema["items"]["properties"] == {
            "title": {"type": "string"},
            "labels": {"type": "array", "items": {"type": "string"}},
            "icon": {"type": "string"},
        }

    @pytest.mark.django_db
    def test_openapi_accessibilite_schema_is_grouped_by_section(self, api_client_authenticated):
        """The accessibility payload is grouped by section, the schema must describe that shape."""
        response = api_client_authenticated.get(reverse("openapi-schema"), {"format": "openapi-json"})
        assert response.status_code == 200

        openapi = response.json()
        properties = openapi["components"]["schemas"]["Accessibilite"]["properties"]
        expected_sections = set(schema.get_api_fieldsets())

        assert set(properties) == {"url", "erp"} | expected_sections
        # the model fields are not exposed flat anymore
        assert "transport_station_presence" not in properties
        for section_id in expected_sections:
            section = properties[section_id]
            assert section["type"] == "object"
            assert set(section["properties"]) == set(schema.get_api_fieldsets()[section_id]["fields"])
        assert properties["transport"]["properties"]["transport_station_presence"]["type"] == "boolean"
        assert properties["accueil"]["properties"]["accueil_audiodescription"]["type"] == "array"

        # the nested accessibility of an ERP is described the same way
        erp_properties = openapi["components"]["schemas"]["Erp"]["properties"]
        assert set(erp_properties["accessibilite"]["properties"]) == set(properties)


@pytest.mark.django_db
class TestApiIsClosed:
    """The frontend now goes through api.frontend_views, so nothing in the suite
    would otherwise notice if /api/erps/ reopened."""

    def test_erps_list_requires_an_api_key(self, api_client):
        response = api_client.get(reverse("erp-list"))

        assert response.status_code == 403

    def test_erps_list_rejects_a_session_without_a_key(self, api_client):
        api_client.force_login(UserFactory())

        response = api_client.get(reverse("erp-list"))

        assert response.status_code == 403


@pytest.mark.django_db
def test_erps_list_queries_sources_once_for_the_whole_page(api_client):
    _, key = UserAPIKey.objects.create_key(name="list-key", user=User.objects.create_user(username="list-key-owner"))
    for i in range(3):
        ExternalSourceFactory(
            erp=ErpFactory(nom=f"ERP pour sources {i}", published=True, with_accessibility=True),
            source=ExternalSource.SOURCE_RNB,
            source_id=f"rnb-{i}",
        )

    with CaptureQueriesContext(connection) as ctx:
        response = api_client.get(reverse("erp-list"), headers={"Authorization": f"Api-Key {key}"})

    assert response.status_code == 200, response.json()
    assert response.json()["count"] == 3

    source_table = ExternalSource._meta.db_table
    source_queries = [q["sql"] for q in ctx.captured_queries if source_table in q["sql"]]
    assert len(source_queries) == 1, f"expected a single prefetch query on {source_table}, got {len(source_queries)}"
