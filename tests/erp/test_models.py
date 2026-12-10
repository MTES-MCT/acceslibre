from contextlib import nullcontext as does_not_raise
from datetime import datetime, timedelta, timezone

import pytest
import reversion
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.utils import IntegrityError
from django.test.utils import CaptureQueriesContext

from erp import schema
from erp.exceptions import MergeException
from erp.models import ACTIVITY_GROUPS, Accessibilite, Activite, ActivitiesGroup, ActivitySuggestion, Erp
from tests.factories import (
    AccessibiliteFactory,
    ActiviteFactory,
    ActivitiesGroupFactory,
    CommuneFactory,
    ErpFactory,
    UserFactory,
)


@pytest.mark.django_db
class TestAccessibility:
    @pytest.mark.parametrize(
        "other, expected",
        (
            pytest.param(
                {
                    "sanitaires_presence": True,
                    "sanitaires_adaptes": False,
                    "commentaire": "foo",
                    "entree_porte_presence": True,
                    "entree_reperage": True,
                },
                True,
                id="same",
            ),
            pytest.param(
                {
                    "sanitaires_presence": True,
                    "sanitaires_adaptes": True,
                    "commentaire": "foo",
                    "entree_porte_presence": True,
                    "entree_reperage": True,
                },
                False,
                id="not_the_same",
            ),
            pytest.param(
                {
                    "sanitaires_presence": True,
                    "sanitaires_adaptes": True,
                    "commentaire": "foo",
                    "entree_porte_presence": True,
                    "entree_reperage": True,
                    "stationnement_presence": True,
                },
                False,
                id="more_attrs",
            ),
            pytest.param({"sanitaires_adaptes": False}, False, id="less_attrs"),
        ),
    )
    def test_equals(self, other, expected):
        access = AccessibiliteFactory(
            sanitaires_presence=True,
            sanitaires_adaptes=False,
            commentaire="foo",
            entree_porte_presence=True,
            entree_reperage=True,
        )
        other = Accessibilite(**other)
        assert (access == other) is expected

    def test_has_data(self):
        erp = ErpFactory(
            accessibilite__sanitaires_presence=True,
            accessibilite__sanitaires_adaptes=False,
            accessibilite__commentaire="foo",
            accessibilite__entree_porte_presence=True,
            accessibilite__entree_reperage=True,
        )

        acc = Accessibilite(id=1337, erp=erp)
        assert acc.has_data() is False

        acc = Accessibilite(id=1337, erp=erp, stationnement_presence=True)
        assert acc.has_data() is True

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "transport_station_presence": False,
                    "transport_information": "A côté de l'arrêt de bus",
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "transport_station_presence": None,
                    "transport_information": "A côté de l'arrêt de bus",
                },
                True,
                id="invalid_none",
            ),
            pytest.param(
                {
                    "transport_station_presence": False,
                    "transport_information": "",
                },
                False,
                id="empty_valid",
            ),
            pytest.param(
                {
                    "transport_station_presence": False,
                    "transport_information": None,
                },
                False,
                id="null_valid",
            ),
            pytest.param(
                {
                    "transport_station_presence": True,
                    "transport_information": None,
                },
                False,
                id="nominal",
            ),
        ),
    )
    def test_constraint_transport(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "stationnement_presence": False,
                    "stationnement_pmr": True,
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "stationnement_presence": False,
                    "stationnement_pmr": True,
                },
                True,
                id="invalid_none",
            ),
            pytest.param(
                {
                    "stationnement_presence": False,
                    "stationnement_pmr": None,
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "stationnement_presence": True,
                    "stationnement_pmr": True,
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "stationnement_ext_presence": False,
                    "stationnement_ext_pmr": True,
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "stationnement_ext_presence": None,
                    "stationnement_ext_pmr": True,
                },
                True,
                id="invalid_none",
            ),
            pytest.param(
                {
                    "stationnement_ext_presence": False,
                    "stationnement_ext_pmr": None,
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "stationnement_ext_presence": True,
                    "stationnement_ext_pmr": True,
                },
                False,
                id="nominal",
            ),
        ),
    )
    def test_constraint_stationnement_and_ext(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "cheminement_ext_presence": True,
                    "cheminement_ext_plain_pied": False,
                    "cheminement_ext_nombre_marches": 2,
                    "cheminement_ext_reperage_marches": True,
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": True,
                    "cheminement_ext_plain_pied": True,
                    "cheminement_ext_nombre_marches": 0,
                },
                True,
                id="valid_0",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": True,
                    "cheminement_ext_plain_pied": True,
                    "cheminement_ext_nombre_marches": 2,
                    "cheminement_ext_reperage_marches": True,
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": True,
                    "cheminement_ext_plain_pied": None,
                    "cheminement_ext_nombre_marches": 2,
                    "cheminement_ext_reperage_marches": True,
                },
                True,
                id="invalid_none",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": True,
                    "cheminement_ext_pente_presence": True,
                    "cheminement_ext_pente_longueur": 2,
                },
                False,
                id="nominal_pente",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": True,
                    "cheminement_ext_pente_presence": True,
                    "cheminement_ext_pente_longueur": None,
                },
                False,
                id="nominal_pente_none",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": True,
                    "cheminement_ext_pente_presence": False,
                    "cheminement_ext_pente_longueur": 2,
                },
                True,
                id="invalid_pente",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": True,
                    "cheminement_ext_pente_presence": None,
                    "cheminement_ext_pente_longueur": 2,
                },
                True,
                id="invalid_pente_none",
            ),
        ),
    )
    def test_constraint_cheminement_ext_plain_pied_and_pente(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "cheminement_ext_presence": True,
                    "cheminement_ext_terrain_stable": True,
                    "cheminement_ext_plain_pied": True,
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": False,
                    "cheminement_ext_terrain_stable": True,
                    "cheminement_ext_plain_pied": True,
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": None,
                    "cheminement_ext_terrain_stable": True,
                    "cheminement_ext_plain_pied": True,
                },
                True,
                id="invalid_none",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": True,
                    "cheminement_ext_signaletique_exterieure": True,
                },
                False,
                id="nominal_signaletique",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": False,
                    "cheminement_ext_signaletique_exterieure": True,
                },
                True,
                id="invalid_signaletique",
            ),
            pytest.param(
                {
                    "cheminement_ext_presence": None,
                    "cheminement_ext_signaletique_exterieure": True,
                },
                True,
                id="invalid_signaletique_none",
            ),
        ),
    )
    def test_constraint_cheminement_ext_presence(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "accueil_soignant": True,
                    "accueil_soignant_experience": ["visuel"],
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "accueil_soignant": True,
                    "accueil_soignant_experience": [],
                },
                False,
                id="nominal_empty",
            ),
            pytest.param(
                {
                    "accueil_soignant": False,
                    "accueil_soignant_experience": [],
                },
                False,
                id="nominal_false_empty",
            ),
            pytest.param(
                {
                    "accueil_soignant": None,
                    "accueil_soignant_experience": [],
                },
                False,
                id="nominal_none_empty",
            ),
            pytest.param(
                {
                    "accueil_soignant": False,
                    "accueil_soignant_experience": ["visuel"],
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "accueil_soignant": None,
                    "accueil_soignant_experience": ["visuel"],
                },
                True,
                id="invalid_none",
            ),
        ),
    )
    def test_constraint_accueil_soignant(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "entree_porte_presence": True,
                    "entree_vitree": True,
                    "entree_vitree_vitrophanie": None,
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "entree_porte_presence": True,
                    "entree_vitree": None,
                    "entree_vitree_vitrophanie": None,
                },
                False,
                id="nominal_none",
            ),
            pytest.param(
                {
                    "entree_porte_presence": True,
                    "entree_vitree": False,
                    "entree_vitree_vitrophanie": True,
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "entree_porte_presence": True,
                    "entree_vitree": False,
                    "entree_vitree_vitrophanie": False,
                },
                True,
                id="invalid_all_false",
            ),
            pytest.param(
                {
                    "entree_porte_presence": True,
                    "entree_vitree": None,
                    "entree_vitree_vitrophanie": True,
                },
                True,
                id="invalid_none",
            ),
        ),
    )
    def test_constraint_entree_vitree(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "entree_porte_presence": True,
                    "entree_porte_type": "automatique",
                    "entree_vitree": True,
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "entree_porte_presence": False,
                    "entree_porte_type": "automatique",
                    "entree_vitree": True,
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "entree_porte_presence": None,
                    "entree_porte_type": "automatique",
                    "entree_vitree": True,
                },
                True,
                id="invalid_none",
            ),
        ),
    )
    def test_constraint_entree_porte_presence(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "entree_plain_pied": False,
                    "entree_ascenseur": True,
                    "entree_marches": 1,
                    "entree_marches_main_courante": True,
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "entree_plain_pied": False,
                    "entree_marches": 0,
                },
                False,
                id="nominal_zero",
            ),
            pytest.param(
                {
                    "entree_plain_pied": True,
                    "entree_marches": 0,
                },
                False,
                id="nominal_zero",
            ),
            pytest.param(
                {
                    "entree_plain_pied": True,
                    "entree_ascenseur": True,
                    "entree_marches": 1,
                    "entree_marches_main_courante": True,
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "entree_plain_pied": None,
                    "entree_ascenseur": True,
                    "entree_marches": 1,
                    "entree_marches_main_courante": True,
                },
                True,
                id="invalid_none",
            ),
        ),
    )
    def test_constraint_entree_plain_pied(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "entree_dispositif_appel": True,
                    "entree_dispositif_appel_type": ["visiophone"],
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "entree_dispositif_appel": False,
                    "entree_dispositif_appel_type": ["visiophone"],
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "entree_dispositif_appel": None,
                    "entree_dispositif_appel_type": ["visiophone"],
                },
                True,
                id="invalid_none",
            ),
            pytest.param(
                {
                    "entree_dispositif_appel": False,
                    "entree_dispositif_appel_type": None,
                },
                False,
                id="valid_none",
            ),
            pytest.param(
                {
                    "entree_dispositif_appel": False,
                    "entree_dispositif_appel_type": [],
                },
                False,
                id="valid_empty",
            ),
        ),
    )
    def test_constraint_entree_dispositif_appel(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "entree_pmr": True,
                    "entree_pmr_informations": "entrée spécifique",
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "entree_pmr": False,
                    "entree_pmr_informations": "entrée spécifique",
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "entree_pmr": None,
                    "entree_pmr_informations": "entrée spécifique",
                },
                True,
                id="invalid_none",
            ),
            pytest.param(
                {
                    "entree_pmr": False,
                    "entree_pmr_informations": None,
                },
                False,
                id="valid_none",
            ),
            pytest.param(
                {
                    "entree_pmr": False,
                    "entree_pmr_informations": "",
                },
                False,
                id="valid_empty",
            ),
        ),
    )
    def test_constraint_entree_pmr(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "accueil_cheminement_plain_pied": False,
                    "accueil_cheminement_ascenseur": True,
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "accueil_cheminement_plain_pied": None,
                    "accueil_cheminement_ascenseur": True,
                },
                False,
                id="invalid_none",
            ),
            pytest.param(
                {
                    "accueil_cheminement_plain_pied": True,
                    "accueil_cheminement_ascenseur": True,
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "accueil_cheminement_plain_pied": True,
                    "accueil_cheminement_ascenseur": None,
                },
                False,
                id="valid_none",
            ),
        ),
    )
    def test_constraint_accueil_cheminement_plain_pied(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "accueil_audiodescription_presence": True,
                    "accueil_audiodescription": ["visiophone"],
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "accueil_audiodescription_presence": False,
                    "accueil_audiodescription": ["visiophone"],
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "accueil_audiodescription_presence": None,
                    "accueil_audiodescription": ["visiophone"],
                },
                True,
                id="invalid_none",
            ),
            pytest.param(
                {
                    "accueil_audiodescription_presence": False,
                    "accueil_audiodescription": None,
                },
                False,
                id="valid_none",
            ),
            pytest.param(
                {
                    "accueil_audiodescription_presence": False,
                    "accueil_audiodescription": [],
                },
                False,
                id="valid_empty",
            ),
        ),
    )
    def test_constraint_accueil_audiodescription(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "accueil_equipements_malentendants_presence": True,
                    "accueil_equipements_malentendants": ["visiophone"],
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "accueil_equipements_malentendants_presence": False,
                    "accueil_equipements_malentendants": ["visiophone"],
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "accueil_equipements_malentendants_presence": None,
                    "accueil_equipements_malentendants": ["visiophone"],
                },
                True,
                id="invalid_none",
            ),
            pytest.param(
                {
                    "accueil_equipements_malentendants_presence": False,
                    "accueil_equipements_malentendants": None,
                },
                False,
                id="valid_none",
            ),
            pytest.param(
                {
                    "accueil_equipements_malentendants_presence": False,
                    "accueil_equipements_malentendants": [],
                },
                False,
                id="valid_empty",
            ),
        ),
    )
    def test_constraint_accueil_equipements_malentendants(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "sanitaires_presence": True,
                    "sanitaires_adaptes": None,
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "sanitaires_presence": False,
                    "sanitaires_adaptes": None,
                },
                False,
                id="nominal_false",
            ),
            pytest.param(
                {
                    "sanitaires_presence": False,
                    "sanitaires_adaptes": True,
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "sanitaires_presence": None,
                    "sanitaires_adaptes": True,
                },
                True,
                id="invalid_none",
            ),
        ),
    )
    def test_constraint_sanitaires_presence(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "labels": ["th"],
                    "labels_familles_handicap": ["auditif", "mental"],
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {"labels": ["th"], "labels_familles_handicap": ["auditif", "mental"], "labels_autre": "autre"},
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "labels": ["th"],
                    "labels_familles_handicap": [],
                },
                False,
                id="nominal_empty",
            ),
            pytest.param(
                {
                    "labels": [],
                    "labels_familles_handicap": [],
                    "labels_autre": None,
                },
                False,
                id="nominal_empty",
            ),
            pytest.param(
                {
                    "labels": ["th"],
                    "labels_familles_handicap": None,
                },
                False,
                id="nominal_none",
            ),
            pytest.param(
                {
                    "labels": [],
                    "labels_familles_handicap": ["auditif", "mental"],
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "labels": [],
                    "labels_autre": "autre chose",
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "labels": None,
                    "labels_familles_handicap": ["auditif", "mental"],
                },
                True,
                id="invalid_none",
            ),
        ),
    )
    def test_constraint_labels(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    @pytest.mark.parametrize(
        "attrs, should_raise",
        (
            pytest.param(
                {
                    "accueil_chambre_nombre_accessibles": 1,
                    "accueil_chambre_douche_plain_pied": True,
                },
                False,
                id="nominal",
            ),
            pytest.param(
                {
                    "accueil_chambre_nombre_accessibles": 2,
                    "accueil_chambre_douche_plain_pied": False,
                },
                False,
                id="nominal_false",
            ),
            pytest.param(
                {
                    "accueil_chambre_nombre_accessibles": 2,
                    "accueil_chambre_douche_plain_pied": None,
                },
                False,
                id="nominal_none",
            ),
            pytest.param(
                {
                    "accueil_chambre_nombre_accessibles": 0,
                    "accueil_chambre_douche_plain_pied": True,
                },
                True,
                id="invalid",
            ),
            pytest.param(
                {
                    "accueil_chambre_nombre_accessibles": None,
                    "accueil_chambre_douche_siege": True,
                },
                True,
                id="invalid_none",
            ),
        ),
    )
    def test_constraint_chambres(self, attrs, should_raise):
        raiser = pytest.raises(IntegrityError) if should_raise else does_not_raise()

        with raiser:
            AccessibiliteFactory(**attrs).save()

    @pytest.mark.django_db
    def test_constraint_scenario(self):
        access = AccessibiliteFactory()
        access.labels = ["th"]
        access.labels_familles_handicap = ["auditif"]
        access.save()

        access.labels_familles_handicap = []
        access.save()

        access.labels_autre = "autre"
        access.save()

        with pytest.raises(IntegrityError):
            access.labels = []
            access.save()

    @pytest.mark.django_db
    def test_constraint_asp_id(self):
        with pytest.raises(IntegrityError):
            ErpFactory(asp_id="0000774e-c649-4f14-855f-5fc83429b778")
            ErpFactory(asp_id="0000774e-c649-4f14-855f-5fc83429b778")

        assert Erp.objects.count() == 1

        ErpFactory(asp_id="0000774e-c649-4f14-855f-5fc83429b778", published=False)
        ErpFactory(asp_id="0000774e-c649-4f14-855f-5fc83429b778", published=False)

        assert Erp.objects.count() == 3

        ErpFactory(asp_id="", published=True)
        ErpFactory(asp_id="", published=True)

        assert Erp.objects.count() == 5

    @pytest.mark.django_db
    def test_get_nb_exposed_filled_in_fields(self):
        erp = ErpFactory(activite=ActiviteFactory(slug="boulangerie"))
        access = AccessibiliteFactory(erp=erp, sanitaires_presence=True)

        assert access.cheminement_ext_plain_pied is None

        assert access.get_nb_exposed_fields() == 20
        assert access.get_filled_in_fields() == ["sanitaires_presence"]
        assert access.get_nb_filled_in_fields() == 1

        access.sanitaires_presence = False
        access.save()

        assert access.get_nb_exposed_fields() == 19
        assert access.get_filled_in_fields() == ["sanitaires_presence"]
        assert access.get_nb_filled_in_fields() == 1

        access.sanitaires_presence = None
        access.save()

        assert access.get_nb_exposed_fields() == 19
        assert access.get_filled_in_fields() == []
        assert access.get_nb_filled_in_fields() == 0

        access.cheminement_ext_presence = False

        access.save()
        assert access.cheminement_ext_ascenseur is None

        assert access.get_nb_exposed_fields() == 19
        assert access.get_filled_in_fields() == [
            "cheminement_ext_presence",
        ]
        assert access.get_exposed_fields() == {
            "accueil_audiodescription_presence",
            "accueil_cheminement_plain_pied",
            "accueil_equipements_malentendants_presence",
            "accueil_personnels",
            "accueil_retrecissement",
            "accueil_visibilite",
            "cheminement_ext_presence",
            "entree_aide_humaine",
            "entree_balise_sonore",
            "entree_dispositif_appel",
            "entree_largeur_mini",
            "entree_plain_pied",
            "entree_pmr",
            "entree_porte_presence",
            "entree_reperage",
            "sanitaires_presence",
            "stationnement_ext_presence",
            "stationnement_presence",
            "transport_station_presence",
        }
        assert access.get_nb_filled_in_fields() == 1

        access.cheminement_ext_presence = True
        access.save()
        assert access.cheminement_ext_ascenseur is None

        assert access.get_nb_exposed_fields() == 24
        assert access.get_filled_in_fields() == [
            "cheminement_ext_presence",
        ]
        assert access.get_exposed_fields() == {
            "accueil_audiodescription_presence",
            "accueil_cheminement_plain_pied",
            "accueil_equipements_malentendants_presence",
            "accueil_personnels",
            "accueil_retrecissement",
            "accueil_visibilite",
            "cheminement_ext_bande_guidage",
            "cheminement_ext_devers",
            "cheminement_ext_plain_pied",
            "cheminement_ext_presence",
            "cheminement_ext_retrecissement",
            "cheminement_ext_terrain_stable",
            "entree_aide_humaine",
            "entree_balise_sonore",
            "entree_dispositif_appel",
            "entree_largeur_mini",
            "entree_plain_pied",
            "entree_pmr",
            "entree_porte_presence",
            "entree_reperage",
            "sanitaires_presence",
            "stationnement_ext_presence",
            "stationnement_presence",
            "transport_station_presence",
        }
        assert access.get_nb_filled_in_fields() == 1

        access.transport_station_presence = True
        access.save()

        assert "transport_information" not in access.get_exposed_fields(), (
            "transport_information should be ignored from completion rate calculation"
        )

    @pytest.mark.django_db
    def test_school_exposes_whitelisted_large_establishments_fields(self):
        # Context, the school form is using fields from two conditionals "school" and "large_establishments",
        # but we only take two out of four fields from "large_establishments" macro activity
        # Only two fields are picked from "large_establishments" macro activity (accueil_ascenseur_etage, accueil_ascenseur_etage_pmr)
        # The two other fields are excluded (cheminement_ext_signaletique_exterieure, accueil_signaletique_interieure)
        activity = ActiviteFactory(slug="ecole", nom="École")
        ActivitiesGroupFactory(activities=[activity], name="Etablissements scolaires")
        erp = ErpFactory(activite=activity)
        access = AccessibiliteFactory(
            erp=erp, accueil_ascenseur_etage=schema.ACCUEIL_ASCENSEUR_ETAGE_OUI, accueil_ascenseur_etage_pmr=True
        )

        exposed = access.get_exposed_fields()

        # Whitelisted fields
        assert "accueil_ascenseur_etage" in exposed
        # Exposed only because parent "accueil_ascenseur_etage" is set to True in the factory above
        assert "accueil_ascenseur_etage_pmr" in exposed

        # Fields from "large_establishments" macro activity but should be excluded
        assert "cheminement_ext_signaletique_exterieure" not in exposed
        assert "accueil_signaletique_interieure" not in exposed

        # Other arbitrarily excluded fields
        assert "accueil_audiodescription_presence" not in exposed
        assert "accueil_audiodescription" not in exposed
        assert "labels" not in exposed
        assert "labels_familles_handicap" not in exposed
        assert "labels_autre" not in exposed

    @pytest.mark.django_db
    def test_school_ascenseur_etage_pmr_only_exposed_when_parent_true(self):
        activity = ActiviteFactory(slug="ecole", nom="École")
        ActivitiesGroupFactory(activities=[activity], name="Etablissements scolaires")
        erp = ErpFactory(activite=activity)
        access = AccessibiliteFactory(erp=erp, accueil_ascenseur_etage=schema.ACCUEIL_ASCENSEUR_ETAGE_NON)

        exposed = access.get_exposed_fields()
        assert "accueil_ascenseur_etage" in exposed
        assert "accueil_ascenseur_etage_pmr" not in exposed

        access.accueil_ascenseur_etage = schema.ACCUEIL_ASCENSEUR_ETAGE_OUI
        access.save()
        exposed = access.get_exposed_fields()
        assert "accueil_ascenseur_etage_pmr" in exposed


@pytest.mark.django_db
class TestErp:
    def test_clean_validates_code_postal(self):
        erp = Erp.objects.create(nom="x", code_postal="1234")
        with pytest.raises(ValidationError) as excinfo:
            erp.clean()
        assert "code_postal" in excinfo.value.error_dict

    def test_clean_validates_commune_ext(self):
        commune = CommuneFactory(nom="Jacou", code_postaux=["34830"], code_insee="34120", departement="34")
        erp = Erp.objects.create(nom="x", code_postal="12345", voie="y", commune="missing")
        with pytest.raises(ValidationError) as excinfo:
            erp.clean()
        assert "commune" in excinfo.value.error_dict

        erp = Erp.objects.create(nom="x", code_postal="34830", voie="y", commune="jacou")
        erp.clean()
        assert erp.commune_ext == commune

    def test_clean_validates_siret(self):
        CommuneFactory(nom="Jacou", code_postaux=["34830"], code_insee="34120", departement="34")
        erp = ErpFactory(siret="invalid siret", commune="Jacou")
        with pytest.raises(ValidationError) as excinfo:
            erp.clean()
        assert "siret" in excinfo.value.error_dict

        erp.siret = "88076068100010"
        erp.clean()
        assert erp.siret == "88076068100010"

        erp.siret = "880 760 681 00010"
        erp.clean()
        assert erp.siret == "88076068100010"

    def test_clean_validates_voie(self):
        erp = Erp.objects.create(nom="x", code_postal="12345")
        with pytest.raises(ValidationError) as excinfo:
            erp.clean()
        assert "voie" in excinfo.value.error_dict
        assert "lieu_dit" in excinfo.value.error_dict

    def test_editable_by(self):
        owner = UserFactory()
        other_user = UserFactory()
        erp = ErpFactory(user=owner)
        assert erp.editable_by(owner) is True
        assert erp.editable_by(other_user) is False

    def test_metadata_tags_update_key(self):
        erp = Erp.objects.create(nom="erp1", metadata={"keepme": 42, "tags": ["foo", "bar"]})

        erp.metadata["tags"].append("plop")
        erp.save()

        erp = Erp.objects.get(metadata__tags__contains=["plop"])  # raises if not found
        assert erp.metadata["keepme"] == 42

    def test_metadata_tags_delete_key(self):
        erp = Erp.objects.create(nom="erp1", metadata={"keepme": 42, "tags": ["foo", "bar"]})

        del erp.metadata["keepme"]
        erp.save()

        erp = Erp.objects.get(metadata__tags__contains=["foo"])  # raises if not found
        assert "keepme" not in erp.metadata

    def test_metadata_tags_filter(self):
        Erp.objects.create(nom="erp1", metadata={"tags": ["foo", "bar"]})
        Erp.objects.create(nom="erp2", metadata={"tags": ["bar", "baz"]})

        assert Erp.objects.filter(metadata__tags__contains=["foo"]).count() == 1
        assert Erp.objects.filter(metadata__tags__contains=["baz"]).count() == 1
        assert Erp.objects.filter(metadata__tags__contains=["bar"]).count() == 2

    def test_metadata_update_nested_key(self):
        erp = Erp.objects.create(nom="erp1", metadata={"foo": {"bar": 42}})

        erp.metadata["foo"]["bar"] = 43
        erp.save()

        Erp.objects.get(metadata__foo__bar=43)  # raises if not found

    def test_save(self, activite):
        # test activity change, should wipe answers to conditional questions if we change the activity group
        hotel = Activite.objects.get(nom="Hôtel")
        erp = ErpFactory(activite=hotel, accessibilite__accueil_chambre_nombre_accessibles=1)
        assert erp.activite.groups.first().name == "Hébergement", "Conditions for test not met"

        access = erp.accessibilite
        access.accueil_chambre_numero_visible = True
        access.save()

        erp = Erp.objects.get(pk=erp.pk)
        erp.activite = Activite.objects.get(nom="Hôtel restaurant")
        erp.save()

        erp = Erp.objects.get(pk=erp.pk)
        access = erp.accessibilite
        assert access.accueil_chambre_numero_visible is True, (
            "should not wipe conditional questions' answers, same group"
        )
        assert erp.activite.nom == "Hôtel restaurant"

        erp.activite = Activite.objects.get(nom="Accessoires")
        erp.save()

        erp = Erp.objects.get(pk=erp.pk)

        access = erp.accessibilite
        assert access.accueil_chambre_numero_visible is None, "should wipe conditional questions' answers"
        assert erp.activite.nom == "Accessoires"

        assert erp.published
        erp.permanently_closed = True
        erp.save()

        erp.refresh_from_db()
        assert erp.published is False, "ERP should have been unpublished as it is flagged permanently closed"

    def test_save_clears_accessibility_fields_absent_from_new_activity_form(self):
        school = ActiviteFactory(slug="ecole-test", nom="École test")
        ActivitiesGroupFactory(activities=[school], name=ACTIVITY_GROUPS["SCHOOL"])
        sports = ActiviteFactory(slug="gymnase-test", nom="Gymnase test")
        ActivitiesGroupFactory(activities=[sports], name=ACTIVITY_GROUPS["SPORTS_EQUIPMENT"])

        erp = ErpFactory(
            activite=school,
            accessibilite__accueil_classes_accessibilite="partielle",
            accessibilite__labels=["mobalib"],
            accessibilite__accueil_tribunes_presence=True,
            accessibilite__accueil_tribunes=True,
            accessibilite__entree_porte_presence=True,
            accessibilite__entree_reperage=True,
        )

        erp = Erp.objects.get(pk=erp.pk)
        erp.activite = sports
        erp.save()

        access = Accessibilite.objects.get(erp=erp)
        assert access.accueil_classes_accessibilite is None
        assert access.labels is None
        assert access.accueil_tribunes_presence is True
        assert access.accueil_tribunes is True
        assert access.entree_porte_presence is True
        assert access.entree_reperage is True

    @pytest.mark.django_db
    def test_get_absolute_url(self):
        commune = CommuneFactory(departement="974", nom="Saint Paul")
        erp = ErpFactory(commune_ext=commune)
        assert "974-saint-paul" in erp.get_absolute_url()

        commune = CommuneFactory(departement="2B", nom="Calenzana")
        erp = ErpFactory(commune_ext=commune)
        assert "2b-calenzana" in erp.get_absolute_url()

    def test_rpa(self):
        erp = ErpFactory(
            user_type=Erp.USER_ROLE_GESTIONNAIRE,
            checked_up_to_date_at=datetime.now(timezone.utc),
            rpa_exemption=True,
            with_accessibility=True,
        )
        assert erp.rpa is False

        erp.accessibilite.completion_rate = 100
        erp.accessibilite.save()

        assert erp.rpa is True


@pytest.mark.django_db
class TestActivitySuggestion:
    def test_save(self, mocker):
        mock_mail = mocker.patch("core.mailer.BrevoMailer.send_email", return_value=True)
        mock_mail_admins = mocker.patch("core.mailer.BrevoMailer.mail_admins", return_value=True)

        niko = UserFactory()
        sophie = UserFactory()

        ActiviteFactory(slug="autre", nom="Autre")
        boulangerie = ActiviteFactory(nom="Boulangerie")
        erp = ErpFactory(activite=boulangerie)
        activity_suggest = ActivitySuggestion.objects.create(name="Vendeur de rêves", erp=erp)
        activity_suggest.mapped_activity = Activite.objects.create(nom="Bisounours")
        activity_suggest.save()

        erp.refresh_from_db()
        erp.activite.refresh_from_db()

        assert erp.activite.nom == "Boulangerie", "ERP should not be affected as it was not in Other activity."

        erp.activite = Activite.objects.get(slug="autre")
        erp.save()
        activity_suggest = ActivitySuggestion.objects.create(name="Vendeur de rêves2", erp=erp)

        erp.refresh_from_db()
        erp.activite.refresh_from_db()
        assert erp.activite.nom == "Autre", "ERP should not be affected as there is not new mapped activity."

        activity_suggest.mapped_activity = Activite.objects.create(nom="Bisounours2")
        activity_suggest.save()
        assert erp.activite.nom == "Bisounours2", (
            "ERP should be impacted as it was in Other activity with a new mapped activity"
        )

        mock_mail.assert_not_called()

        # spamming suggestions
        ActivitySuggestion.objects.create(name="Vendeur de rêves", erp=erp, user=niko)
        ActivitySuggestion.objects.create(name="Vendeur de rêves", erp=erp, user=niko)
        ActivitySuggestion.objects.create(name="Vendeur de rêves", erp=erp, user=sophie)
        mock_mail.assert_not_called()

        ActivitySuggestion.objects.create(name="Vendeur de rêves", erp=erp, user=niko)
        mock_mail.assert_called_once_with(
            to_list=niko.email, template="spam_activities_suggestion", context={"nb_times": 3}
        )
        mock_mail_admins.assert_called_once_with(
            template="spam_activities_suggestion_admin",
            context={"nb_times": 3, "username": niko.username, "email": niko.email},
        )
        ActivitySuggestion.objects.create(name="Vendeur de rêves", erp=erp, user=niko)
        assert mock_mail.call_count == 2
        assert mock_mail_admins.call_count == 2


@pytest.mark.django_db
def test_get_global_timestamps_no_history():
    erp = ErpFactory()
    global_timestamps = erp.get_global_timestamps()
    assert global_timestamps["created_at"] == global_timestamps["updated_at"]


@pytest.mark.django_db
def test_get_global_timestamps_with_history(django_assert_num_queries):
    erp = ErpFactory(with_accessibility=True)
    user = UserFactory()

    with reversion.create_revision():
        reversion.set_user(user)
        accessibilite = erp.accessibilite
        accessibilite.sanitaires_presence = False
        accessibilite.sanitaires_adaptes = None
        accessibilite.transport_station_presence = True
        accessibilite.save()

    with reversion.create_revision():
        reversion.set_user(user)
        accessibilite = erp.accessibilite
        accessibilite.sanitaires_presence = True
        accessibilite.sanitaires_adaptes = None
        accessibilite.transport_station_presence = False
        accessibilite.save()

    with django_assert_num_queries(1):
        global_timestamps = erp.get_global_timestamps()
    assert global_timestamps["updated_at"] > global_timestamps["created_at"]


@pytest.mark.django_db
def test_merge_take_value_from_b_object():
    a_access = AccessibiliteFactory(stationnement_presence=None)
    b_access = AccessibiliteFactory(stationnement_presence=True)

    a_erp = a_access.erp
    b_erp = b_access.erp
    a_erp.merge_accessibility_with(b_erp)

    a_erp.refresh_from_db()
    assert a_erp.accessibilite.stationnement_presence is True


@pytest.mark.django_db
def test_merge_does_not_take_nullable_value_from_b_object():
    a_access = AccessibiliteFactory(stationnement_presence=True)
    b_access = AccessibiliteFactory(stationnement_presence=None)

    a_erp = a_access.erp
    b_erp = b_access.erp
    a_erp.merge_accessibility_with(b_erp)

    a_erp.refresh_from_db()
    assert a_erp.accessibilite.stationnement_presence is True


@pytest.mark.django_db
def test_merge_respects_parent_child_consistency():
    a_access = AccessibiliteFactory(stationnement_presence=None, stationnement_pmr=None)
    b_access = AccessibiliteFactory(stationnement_presence=True, stationnement_pmr=True)

    a_erp = a_access.erp
    b_erp = b_access.erp
    with pytest.raises(IntegrityError):
        a_erp.merge_accessibility_with(b_erp, fields=["stationnement_pmr"])


@pytest.mark.django_db
def test_merge_respects_fields():
    a_access = AccessibiliteFactory(stationnement_presence=True, stationnement_pmr=None)
    b_access = AccessibiliteFactory(stationnement_presence=True, stationnement_pmr=True)

    a_erp = a_access.erp
    b_erp = b_access.erp
    a_erp.merge_accessibility_with(b_erp, fields=["stationnement_pmr"])

    a_erp.refresh_from_db()
    assert a_erp.accessibilite.stationnement_presence is True
    assert a_erp.accessibilite.stationnement_pmr is True


@pytest.mark.django_db
def test_merge_cant_handle_conflicting_values():
    a_access = AccessibiliteFactory(stationnement_presence=False)
    b_access = AccessibiliteFactory(stationnement_presence=True)

    a_erp = a_access.erp
    b_erp = b_access.erp
    with pytest.raises(MergeException):
        a_erp.merge_accessibility_with(b_erp)

    a_erp.refresh_from_db()
    assert a_erp.accessibilite.stationnement_presence is False


@pytest.mark.django_db
def test_get_outside_steps_direction_text():
    access = AccessibiliteFactory(
        cheminement_ext_presence=True,
        cheminement_ext_plain_pied=False,
        cheminement_ext_nombre_marches=10,
        cheminement_ext_sens_marches="montant",
    )

    assert access.get_outside_steps_direction_text() == "montantes"

    access.cheminement_ext_nombre_marches = 1
    access.save()
    assert access.get_outside_steps_direction_text() == "montante"

    access.cheminement_ext_nombre_marches = None
    access.save()
    assert access.get_outside_steps_direction_text() == "montantes"

    access.cheminement_ext_nombre_marches = 0
    access.save()
    assert access.get_outside_steps_direction_text() == "montantes"


@pytest.mark.django_db
class TestRpaProperty:
    def make_instance(
        self,
        user_type=None,
        checked_up_to_date_at=None,
        completion_rate=100,
        rpa_exemption=True,
    ):
        obj = ErpFactory(with_accessibility=True)
        obj.user_type = user_type or Erp.USER_ROLE_GESTIONNAIRE
        obj.checked_up_to_date_at = checked_up_to_date_at
        obj.accessibilite.completion_rate = completion_rate
        obj.rpa_exemption = rpa_exemption

        return obj

    def test_rpa_true_when_all_conditions_met(self):
        recent_date = datetime.now(timezone.utc) - timedelta(days=100)
        obj = self.make_instance(checked_up_to_date_at=recent_date)
        assert obj.rpa is True

    def test_rpa_false_when_wrong_user_type(self):
        recent_date = datetime.now(timezone.utc) - timedelta(days=100)
        obj = self.make_instance(user_type=Erp.USER_ROLE_ADMIN, checked_up_to_date_at=recent_date)
        assert obj.rpa is False

    def test_rpa_false_when_checked_up_to_date_at_is_none(self):
        obj = self.make_instance(checked_up_to_date_at=None)
        assert obj.rpa is False

    def test_rpa_false_when_checked_up_to_date_at_older_than_one_year(self):
        old_date = datetime.now(timezone.utc) - timedelta(days=366)
        obj = self.make_instance(checked_up_to_date_at=old_date)
        assert obj.rpa is False

    def test_rpa_false_when_completion_rate_not_100(self):
        recent_date = datetime.now(timezone.utc) - timedelta(days=100)
        obj = self.make_instance(checked_up_to_date_at=recent_date, completion_rate=99)
        assert obj.rpa is False

    def test_rpa_false_when_rpa_exemption_is_none(self):
        recent_date = datetime.now(timezone.utc) - timedelta(days=100)
        obj = self.make_instance(checked_up_to_date_at=recent_date, rpa_exemption=None)
        assert obj.rpa is False

    def test_rpa_false_when_checked_up_to_date_at_just_over_one_year(self):
        just_over = datetime.now(timezone.utc) - timedelta(days=365, seconds=1)
        obj = self.make_instance(checked_up_to_date_at=just_over)
        assert obj.rpa is False


@pytest.mark.django_db
class TestCanBeModifiedByProperty:
    def make_erp_rpa(self):
        erp_rpa = ErpFactory(with_accessibility=True)
        erp_rpa.accessibilite.completion_rate = 100
        erp_rpa.rpa_exemption = True
        erp_rpa.checked_up_to_date_at = datetime.now(timezone.utc)
        erp_rpa.user_type = Erp.USER_ROLE_GESTIONNAIRE
        erp_rpa.user = UserFactory()
        erp_rpa.save()
        assert erp_rpa.rpa is True
        return erp_rpa

    def make_erp_non_rpa(self):
        erp_non_rpa = ErpFactory(with_accessibility=False)
        erp_non_rpa.checked_up_to_date_at = datetime.now(timezone.utc) - timedelta(days=370)
        erp_non_rpa.user_type = Erp.USER_ROLE_PUBLIC
        erp_non_rpa.user = UserFactory()
        erp_non_rpa.save()
        assert erp_non_rpa.rpa is False
        return erp_non_rpa

    def test_no_user_rpa_false_returns_true(self):
        erp_non_rpa = self.make_erp_non_rpa()
        assert erp_non_rpa.can_be_modified_by() is True

    def test_no_user_rpa_true_returns_false(self):
        erp_rpa = self.make_erp_rpa()
        assert erp_rpa.can_be_modified_by() is False

    def test_with_user_rpa_true_same_user_returns_true(self):
        erp_rpa = self.make_erp_rpa()
        assert erp_rpa.can_be_modified_by(erp_rpa.user) is True

    def test_with_user_rpa_true_different_user_returns_none(self):
        other = UserFactory()
        erp_rpa = self.make_erp_rpa()
        assert erp_rpa.can_be_modified_by(other) is False

    def test_with_user_rpa_false_returns_none(self):
        user = UserFactory()
        erp_non_rpa = self.make_erp_non_rpa()
        assert erp_non_rpa.can_be_modified_by(user) is True


@pytest.mark.django_db
@pytest.mark.parametrize(
    "attrs, expected",
    (
        pytest.param(
            {"accueil_vestiaires": True, "accueil_vestiaires_largeur_passage": "entre_90_et_110"},
            "Vestiaires accessibles par un passage d'une largeur entre 90 et 110 cm",
            id="largeur_entre_90_et_110",
        ),
        pytest.param(
            {"accueil_vestiaires": True, "accueil_vestiaires_largeur_passage": "superieur_a_110"},
            "Vestiaires accessibles par un passage d'une largeur supérieure à 110 cm",
            id="largeur_superieure_a_110",
        ),
        pytest.param(
            {"accueil_vestiaires": True, "accueil_vestiaires_largeur_passage": None},
            "Vestiaires accessibles",
            id="largeur_inconnue",
        ),
        pytest.param(
            {"accueil_vestiaires": False},
            "Les vestiaires ne sont pas accessibles aux personnes en fauteuil roulant",
            id="vestiaires_non_accessibles",
        ),
        pytest.param({"accueil_vestiaires": None}, None, id="vestiaires_inconnus"),
    ),
)
def test_get_accueil_vestiaires(attrs, expected):
    access = AccessibiliteFactory(**attrs)

    assert access.get_accueil_vestiaires() == expected


@pytest.mark.django_db
@pytest.mark.parametrize(
    "attrs, expected",
    (
        pytest.param(
            {"accueil_casiers": True, "accueil_casiers_adaptes": True},
            "Casiers à disposition du public facilement repérables par les personnes malvoyantes (contraste visuel, repères tactiles en relief)",
            id="casiers_adaptes",
        ),
        pytest.param(
            {"accueil_casiers": True, "accueil_casiers_adaptes": False},
            "Casiers à disposition du public non conçus pour être facilement repérables par les personnes malvoyantes",
            id="casiers_non_adaptes",
        ),
        pytest.param(
            {"accueil_casiers": True, "accueil_casiers_adaptes": None},
            "Casiers à disposition du public",
            id="casiers_accessibilite_inconnue",
        ),
        pytest.param(
            {"accueil_casiers": False},
            "Pas de casiers à disposition du public",
            id="casiers_absents",
        ),
        pytest.param({"accueil_casiers": None}, None, id="casiers_inconnus"),
    ),
)
def test_get_accueil_casiers(attrs, expected):
    access = AccessibiliteFactory(**attrs)

    assert access.get_accueil_casiers() == expected


@pytest.mark.django_db
@pytest.mark.parametrize(
    "attrs, expected",
    (
        pytest.param(
            {"accueil_douches_collectives": True, "accueil_douches_collectives_adaptees": True},
            "Présence de cabines de douche collectives accessibles",
            id="collectives_adaptees",
        ),
        pytest.param(
            {"accueil_douches_collectives": True, "accueil_douches_collectives_adaptees": False},
            "Présence de cabines de douche collectives non accessibles",
            id="collectives_non_adaptees",
        ),
        pytest.param(
            {"accueil_douches_collectives": True, "accueil_douches_collectives_adaptees": None},
            "Présence de cabines de douche collectives",
            id="collectives_accessibilite_inconnue",
        ),
        pytest.param(
            {"accueil_douches_collectives": False},
            "Pas de cabines de douche collectives",
            id="collectives_absentes",
        ),
        pytest.param({"accueil_douches_collectives": None}, None, id="collectives_inconnues"),
    ),
)
def test_get_accueil_douches_collectives(attrs, expected):
    access = AccessibiliteFactory(**attrs)

    assert access.get_accueil_douches_collectives() == expected


@pytest.mark.django_db
@pytest.mark.parametrize(
    "attrs, expected",
    (
        pytest.param(
            {"accueil_douches_individuelles": True, "accueil_douches_individuelles_adaptees": True},
            "Présence de cabines de douche individuelles accessibles",
            id="individuelles_adaptees",
        ),
        pytest.param(
            {"accueil_douches_individuelles": True, "accueil_douches_individuelles_adaptees": False},
            "Présence de cabines de douche individuelles non accessibles",
            id="individuelles_non_adaptees",
        ),
        pytest.param(
            {"accueil_douches_individuelles": True, "accueil_douches_individuelles_adaptees": None},
            "Présence de cabines de douche individuelles",
            id="individuelles_accessibilite_inconnue",
        ),
        pytest.param(
            {"accueil_douches_individuelles": False},
            "Pas de cabines de douche individuelles",
            id="individuelles_absentes",
        ),
        pytest.param({"accueil_douches_individuelles": None}, None, id="individuelles_inconnues"),
    ),
)
def test_get_accueil_douches_individuelles(attrs, expected):
    access = AccessibiliteFactory(**attrs)

    assert access.get_accueil_douches_individuelles() == expected


@pytest.mark.django_db
class TestActivityGroupConditions:
    def _erp_in_group(self, group_name=None):
        activite = ActiviteFactory(nom="Musée")
        if group_name is not None:
            ActivitiesGroupFactory(name=group_name, activities=[activite])
        return ErpFactory(nom="Musée du coin", with_accessibility=True, activite=activite)

    def test_is_cultural_place(self):
        erp = self._erp_in_group("Lieux culturels")

        assert erp.is_cultural_place is True
        assert erp.is_accommodation is False

    def test_is_accommodation(self):
        erp = self._erp_in_group("Hébergement")

        assert erp.is_accommodation is True
        assert erp.is_cultural_place is False

    def test_is_cultural_place_without_matching_group(self):
        erp = self._erp_in_group("Boulangerie")

        assert erp.is_cultural_place is False
        assert erp.is_accommodation is False

    def test_is_cultural_place_without_activite(self):
        erp = ErpFactory(nom="Sans activité", with_accessibility=True, activite=None)

        assert erp.is_cultural_place is False
        assert erp.is_accommodation is False

    def test_groups_are_fetched_once_per_instance(self):
        erp = self._erp_in_group("Lieux culturels")
        through_table = ActivitiesGroup._meta.get_field("activities").remote_field.through._meta.db_table

        with CaptureQueriesContext(connection) as first_eval:
            assert erp.is_cultural_place is True
        assert len([q for q in first_eval.captured_queries if through_table in q["sql"]]) == 1

        with CaptureQueriesContext(connection) as second_eval:
            assert erp.is_cultural_place is True
        assert len([q for q in second_eval.captured_queries if through_table in q["sql"]]) == 0
