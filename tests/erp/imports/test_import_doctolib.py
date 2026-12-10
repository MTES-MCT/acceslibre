import csv
import io

import pytest
from django.core.management import call_command

from erp.management.commands.import_doctolib import Command
from erp.models import Accessibilite, Activite, Erp, ExternalSource
from tests.factories import ActiviteFactory, CommuneFactory, ErpFactory


def _record(**overrides):
    record = {
        "id docto": "123456",
        "id acceslibre final sans": "",
        "Nom": "Cabinet médical",
        "Activité corrigée": "Médecin généraliste",
        "numero": "1",
        "voie": "Rue de la Paix",
        "code_postal": "75002",
        "commune": "Paris",
        "latitude": "48.86",
        "longitude": "2.34",
        "rpps": "10000000001",
        "wheelchair_route.has_accessible_parking_nearby": "",
        "wheelchair_route.has_accessible_path_to_entrance": "",
        "equipment.has_floor_guiding_strips": "",
        "wheelchair_route.has_automatic_doors": "",
        "wheelchair_route.has_step_free_access": "",
        "elevator.present": "",
        "elevator.has_min_width": "",
        "stairs.handrail": "",
        "intercom.present": "",
        "patient_reception.has_staff_assistance": "",
        "wheelchair_route.has_min_width": "",
        "equipment.has_accessible_restroom": "",
        "patient_reception.has_provider_disability_experience": "",
    }
    record.update(overrides)
    return record


class TestAccessibilityMapping:
    def test_blank_fields_produce_no_accessibility_data(self):
        assert Command._accessibilite(_record()) == {}

    def test_combines_doctolib_fields(self):
        data = Command._accessibilite(
            _record(
                **{
                    "wheelchair_route.has_accessible_parking_nearby": "true",
                    "wheelchair_route.has_accessible_path_to_entrance": "true",
                    "equipment.has_floor_guiding_strips": "true",
                    "wheelchair_route.has_automatic_doors": "true",
                    "wheelchair_route.has_step_free_access": "true",
                    "elevator.present": "true",
                    "elevator.has_min_width": "true",
                    "stairs.handrail": "true",
                    "intercom.present": "true",
                    "patient_reception.has_staff_assistance": "true",
                    "wheelchair_route.has_min_width": "true",
                    "equipment.has_accessible_restroom": "true",
                    "patient_reception.has_provider_disability_experience": "true",
                }
            )
        )

        assert data["stationnement_ext_presence"] is True
        assert data["stationnement_ext_pmr"] is True
        assert data["cheminement_ext_presence"] is True
        assert data["cheminement_ext_plain_pied"] is True
        assert data["cheminement_ext_bande_guidage"] is True
        assert data["entree_porte_presence"] is True
        assert data["entree_porte_type"] == "automatique"
        assert data["entree_plain_pied"] is True
        assert data["accueil_cheminement_plain_pied"] is True
        assert "accueil_cheminement_ascenseur" not in data
        assert "accueil_cheminement_main_courante" not in data
        assert data["entree_dispositif_appel"] is True
        assert data["entree_dispositif_appel_type"] == ["interphone"]
        assert data["entree_aide_humaine"] is True
        assert data["accueil_personnels"] == "formés"
        assert data["entree_largeur_mini"] == 80
        assert data["accueil_retrecissement"] is False
        assert data["sanitaires_presence"] is True
        assert data["sanitaires_adaptes"] is True
        assert data["accueil_soignant"] is True

    def test_false_values_do_not_create_inconsistent_children(self):
        data = Command._accessibilite(
            _record(
                **{
                    "wheelchair_route.has_accessible_parking_nearby": "false",
                    "wheelchair_route.has_accessible_path_to_entrance": "false",
                    "wheelchair_route.has_automatic_doors": "false",
                    "elevator.present": "false",
                    "stairs.handrail": "none",
                    "intercom.present": "false",
                    "patient_reception.has_staff_assistance": "false",
                    "equipment.has_accessible_restroom": "false",
                    "patient_reception.has_provider_disability_experience": "false",
                }
            )
        )

        assert data["stationnement_ext_presence"] is False
        assert "stationnement_ext_pmr" not in data
        assert data["cheminement_ext_presence"] is True
        assert data["cheminement_ext_plain_pied"] is False
        assert data["entree_porte_presence"] is True
        assert data["entree_porte_type"] == "manuelle"
        assert data["accueil_cheminement_ascenseur"] is False
        assert data["accueil_cheminement_main_courante"] is False
        assert data["entree_dispositif_appel"] is False
        assert "entree_dispositif_appel_type" not in data
        assert data["entree_aide_humaine"] is False
        assert "accueil_personnels" not in data
        assert data["sanitaires_presence"] is False
        assert "sanitaires_adaptes" not in data
        assert data["accueil_soignant"] is False

    def test_dry_run_and_sources(self):
        sources = Command._sources(_record())

        assert sources == [
            {"source": ExternalSource.SOURCE_DOCTOLIB, "source_id": "123456"},
            {"source": ExternalSource.SOURCE_ANNUAIRE_SANTE, "source_id": "10000000001"},
        ]


@pytest.mark.django_db
class TestExistingAccessibility:
    def test_build_data_keeps_existing_parent_for_validation(self):
        erp = Erp(
            nom="Cabinet existant",
            commune="Paris",
            code_postal="75002",
            numero="1",
            voie="Rue de la Paix",
            activite=Activite(nom="Médecin généraliste"),
        )
        erp.accessibilite = Accessibilite(entree_porte_presence=True)

        accessibility = Command._filter_existing_accessibility(
            Command._accessibilite(_record(**{"wheelchair_route.has_automatic_doors": "true"})),
            erp,
        )
        data = Command._build_data(_record(**{"wheelchair_route.has_automatic_doors": "true"}), erp, accessibility)

        assert data["accessibilite"]["entree_porte_presence"] is True
        assert data["accessibilite"]["entree_porte_type"] == "automatique"

    def test_does_not_add_a_child_when_existing_parent_is_false(self):
        erp = Erp()
        erp.accessibilite = Accessibilite(entree_porte_presence=False)

        data = Command._filter_existing_accessibility(
            Command._accessibilite(_record(**{"wheelchair_route.has_automatic_doors": "true"})),
            erp,
        )

        assert "entree_porte_presence" not in data
        assert "entree_porte_type" not in data

    def test_fills_an_existing_empty_list(self):
        erp = Erp()
        erp.accessibilite = Accessibilite(entree_dispositif_appel=True, entree_dispositif_appel_type=[])

        data = Command._filter_existing_accessibility(
            Command._accessibilite(_record(**{"intercom.present": "true"})),
            erp,
        )

        assert data["entree_dispositif_appel_type"] == ["interphone"]

    def test_does_not_add_a_child_when_existing_plain_pied_is_true(self):
        erp = Erp()
        erp.accessibilite = Accessibilite(accueil_cheminement_plain_pied=True)

        data = Command._filter_existing_accessibility(
            Command._accessibilite(
                _record(
                    **{
                        "wheelchair_route.has_step_free_access": "false",
                        "elevator.present": "true",
                        "elevator.has_min_width": "true",
                        "stairs.handrail": "true",
                    }
                )
            ),
            erp,
        )

        assert "accueil_cheminement_plain_pied" not in data
        assert "accueil_cheminement_ascenseur" not in data
        assert "accueil_cheminement_ascenseur_pmr" not in data
        assert "accueil_cheminement_main_courante" not in data


@pytest.mark.django_db
def test_command_updates_existing_erp_without_overwriting(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    erp = ErpFactory(
        pk=42,
        nom="Cabinet existant",
        commune="Paris",
        code_postal="75002",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
        accessibilite__entree_porte_type="manuelle",
        accessibilite__entree_aide_humaine=False,
    )

    csv_path = tmp_path / "doctolib.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(_record().keys()))
        writer.writeheader()
        writer.writerow(
            _record(
                **{
                    "id acceslibre final sans": "42",
                    "Nom": "Nom ignoré",
                    "wheelchair_route.has_automatic_doors": "true",
                    "patient_reception.has_staff_assistance": "true",
                    "equipment.has_accessible_restroom": "true",
                }
            )
        )

    call_command("import_doctolib", file=str(csv_path))

    erp.refresh_from_db()
    erp.accessibilite.refresh_from_db()

    assert Erp.objects.count() == 1
    assert erp.nom == "Cabinet existant"
    assert erp.accessibilite.entree_porte_presence is True
    assert erp.accessibilite.entree_porte_type == "manuelle"
    assert erp.accessibilite.entree_aide_humaine is False
    assert erp.accessibilite.accueil_personnels is None
    assert erp.accessibilite.sanitaires_presence is True
    assert erp.accessibilite.sanitaires_adaptes is True
    assert erp.sources.get(source=ExternalSource.SOURCE_DOCTOLIB).source_id == "123456"
    assert erp.sources.get(source=ExternalSource.SOURCE_ANNUAIRE_SANTE).source_id == "10000000001"


@pytest.mark.django_db
def test_command_creates_erp_and_skips_blank_names(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    CommuneFactory(nom="Paris", code_postaux=["75002"])

    csv_path = tmp_path / "doctolib.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(_record().keys()))
        writer.writeheader()
        writer.writerow(
            _record(
                **{
                    "wheelchair_route.has_step_free_access": "true",
                    "intercom.present": "true",
                }
            )
        )
        writer.writerow(_record(**{"id docto": "999999", "Nom": " ", "rpps": ""}))

    call_command("import_doctolib", file=str(csv_path))

    assert Erp.objects.count() == 1
    erp = Erp.objects.get()
    assert erp.nom == "Cabinet médical"
    assert erp.published is True
    assert erp.accessibilite.entree_plain_pied is True
    assert erp.accessibilite.accueil_cheminement_plain_pied is True
    assert erp.accessibilite.entree_dispositif_appel is True
    assert erp.accessibilite.entree_dispositif_appel_type == ["interphone"]
    assert erp.sources.get(source=ExternalSource.SOURCE_DOCTOLIB).source_id == "123456"
    assert erp.sources.get(source=ExternalSource.SOURCE_ANNUAIRE_SANTE).source_id == "10000000001"


def _write_records(tmp_path, *records):
    csv_path = tmp_path / "doctolib.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(_record().keys()))
        writer.writeheader()
        for record in records:
            writer.writerow(record)
    return str(csv_path)


@pytest.mark.django_db
def test_command_enriches_existing_erp_with_empty_name(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    erp = ErpFactory(
        pk=42,
        nom="Cabinet existant",
        commune="Paris",
        code_postal="75002",
        activite__nom="Médecin généraliste",
    )

    path = _write_records(
        tmp_path,
        _record(
            **{
                "id acceslibre final sans": "42",
                "Nom": "",
                "equipment.has_accessible_restroom": "true",
            }
        ),
    )

    call_command("import_doctolib", file=path)

    erp.refresh_from_db()
    assert Erp.objects.count() == 1
    assert erp.nom == "Cabinet existant"
    assert erp.accessibilite.sanitaires_presence is True
    assert erp.sources.get(source=ExternalSource.SOURCE_DOCTOLIB).source_id == "123456"
    assert erp.sources.get(source=ExternalSource.SOURCE_ANNUAIRE_SANTE).source_id == "10000000001"


@pytest.mark.django_db
def test_command_enriches_existing_erp_by_doctolib_id_with_empty_name(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    erp = ErpFactory(
        nom="Cabinet existant",
        commune="Paris",
        code_postal="75002",
        activite__nom="Médecin généraliste",
    )
    ExternalSource.objects.create(erp=erp, source=ExternalSource.SOURCE_DOCTOLIB, source_id="123456")

    path = _write_records(
        tmp_path,
        _record(
            **{
                "id acceslibre final sans": "",
                "Nom": " ",
                "patient_reception.has_provider_disability_experience": "true",
            }
        ),
    )

    call_command("import_doctolib", file=path)

    erp.refresh_from_db()
    assert Erp.objects.count() == 1
    assert erp.nom == "Cabinet existant"
    assert erp.accessibilite.accueil_soignant is True


@pytest.mark.django_db
def test_command_skips_creation_without_accessibility_data(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")

    path = _write_records(tmp_path, _record())

    stdout = io.StringIO()
    call_command("import_doctolib", file=path, stdout=stdout)

    assert Erp.objects.count() == 0
    assert "Import Doctolib : 1 ligne(s) à traiter" in stdout.getvalue()
    assert "Ligne 1/1" in stdout.getvalue()
    assert "Ignorés (accessibilité vide) : 1" in stdout.getvalue()


@pytest.mark.django_db
def test_command_uses_csv_coordinates_without_geocoding(tmp_path, monkeypatch):
    ActiviteFactory(nom="Médecin généraliste")
    CommuneFactory(nom="Paris", code_postaux=["75002"])

    def fail(*args, **kwargs):
        raise AssertionError("geocoder must not be called")

    monkeypatch.setattr("erp.imports.serializers.geocoder.geocode", fail)

    path = _write_records(tmp_path, _record(**{"wheelchair_route.has_step_free_access": "true"}))

    call_command("import_doctolib", file=path)

    erp = Erp.objects.get()
    assert erp.geom.x == pytest.approx(2.34)
    assert erp.geom.y == pytest.approx(48.86)


@pytest.mark.django_db
def test_command_updates_sources_without_accessibility_data(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    erp = ErpFactory(
        pk=42,
        nom="Cabinet existant",
        commune="Paris",
        code_postal="75002",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )

    path = _write_records(
        tmp_path,
        _record(**{"id acceslibre final sans": "42", "rpps": "99999999999"}),
    )

    call_command("import_doctolib", file=path)

    erp.refresh_from_db()
    assert Erp.objects.count() == 1
    assert erp.accessibilite.entree_porte_presence is True
    assert erp.sources.get(source=ExternalSource.SOURCE_DOCTOLIB).source_id == "123456"
    assert erp.sources.get(source=ExternalSource.SOURCE_ANNUAIRE_SANTE).source_id == "99999999999"


@pytest.mark.django_db
def test_command_creates_erp_with_same_address_but_different_name(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    CommuneFactory(nom="Paris", code_postaux=["75002"])
    ErpFactory(
        nom="Autre cabinet",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )

    path = _write_records(tmp_path, _record(**{"wheelchair_route.has_step_free_access": "true"}))

    call_command("import_doctolib", file=path)

    assert Erp.objects.count() == 2
    assert Erp.objects.filter(nom="Cabinet médical").exists()


@pytest.mark.django_db
def test_command_skips_creation_with_same_name_and_address(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    ErpFactory(
        nom="Cabinet médical",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )

    path = _write_records(tmp_path, _record(**{"wheelchair_route.has_step_free_access": "true"}))

    call_command("import_doctolib", file=path)

    assert Erp.objects.count() == 1


@pytest.mark.django_db
def test_command_creates_erp_when_rpps_is_shared_but_name_differs(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    CommuneFactory(nom="Paris", code_postaux=["75002"])
    existing = ErpFactory(
        nom="Autre cabinet",
        commune="Lyon",
        code_postal="69002",
        numero="10",
        voie="Rue de la République",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )
    ExternalSource.objects.create(
        erp=existing,
        source=ExternalSource.SOURCE_ANNUAIRE_SANTE,
        source_id="10000000001",
    )

    path = _write_records(tmp_path, _record(**{"wheelchair_route.has_step_free_access": "true"}))

    call_command("import_doctolib", file=path)

    assert Erp.objects.count() == 2
    assert Erp.objects.filter(nom="Cabinet médical").exists()


@pytest.mark.django_db
def test_command_updates_by_acceslibre_id_without_duplicate_check(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    target = ErpFactory(
        pk=42,
        nom="Cabinet cible",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )
    ErpFactory(
        nom="Autre cabinet",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )

    path = _write_records(
        tmp_path,
        _record(
            **{
                "id acceslibre final sans": "42",
                "equipment.has_accessible_restroom": "true",
            }
        ),
    )

    call_command("import_doctolib", file=path)

    target.refresh_from_db()
    assert Erp.objects.count() == 2
    assert target.accessibilite.sanitaires_presence is True


@pytest.mark.django_db
def test_command_updates_all_erps_for_multi_erp_doctolib_id(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    erp_a = ErpFactory(
        pk=101,
        nom="Cabinet A",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )
    erp_b = ErpFactory(
        pk=102,
        nom="Cabinet B",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )

    path = _write_records(
        tmp_path,
        _record(
            **{
                "id docto": "777777",
                "id acceslibre final sans": "101",
                "Nom": "Cabinet A",
                "rpps": "10000000001",
                "equipment.has_accessible_restroom": "true",
            }
        ),
        _record(
            **{
                "id docto": "777777",
                "id acceslibre final sans": "102",
                "Nom": "Cabinet B",
                "rpps": "10000000002",
                "equipment.has_accessible_restroom": "true",
            }
        ),
    )

    call_command("import_doctolib", file=path)

    assert Erp.objects.count() == 2
    for erp, expected_rpps in ((erp_a, "10000000001"), (erp_b, "10000000002")):
        erp.refresh_from_db()
        erp.accessibilite.refresh_from_db()
        assert erp.accessibilite.sanitaires_presence is True
        assert erp.sources.get(source=ExternalSource.SOURCE_DOCTOLIB).source_id == "777777"
        assert erp.sources.get(source=ExternalSource.SOURCE_ANNUAIRE_SANTE).source_id == expected_rpps


@pytest.mark.django_db
def test_command_updates_only_matched_erp_for_single_doctolib_id(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    target = ErpFactory(
        pk=201,
        nom="Cabinet cible",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )
    other = ErpFactory(
        nom="Autre cabinet",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )

    path = _write_records(
        tmp_path,
        _record(
            **{
                "id docto": "888888",
                "id acceslibre final sans": "201",
                "Nom": "Cabinet cible",
                "equipment.has_accessible_restroom": "true",
            }
        ),
    )

    call_command("import_doctolib", file=path)

    target.refresh_from_db()
    target.accessibilite.refresh_from_db()
    other.refresh_from_db()
    other.accessibilite.refresh_from_db()
    assert Erp.objects.count() == 2
    assert target.accessibilite.sanitaires_presence is True
    assert target.sources.get(source=ExternalSource.SOURCE_DOCTOLIB).source_id == "888888"
    assert not other.sources.filter(source=ExternalSource.SOURCE_DOCTOLIB).exists()
    assert other.accessibilite.sanitaires_presence is None


@pytest.mark.django_db
def test_command_updates_available_erps_when_multi_erp_group_has_missing_erp(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    erp = ErpFactory(
        pk=301,
        nom="Cabinet A",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )

    path = _write_records(
        tmp_path,
        _record(
            **{
                "id docto": "999999",
                "id acceslibre final sans": "301",
                "Nom": "Cabinet A",
                "rpps": "10000000001",
                "equipment.has_accessible_restroom": "true",
            }
        ),
        _record(
            **{
                "id docto": "999999",
                "id acceslibre final sans": "999999",
                "Nom": "Cabinet B",
                "rpps": "10000000002",
                "equipment.has_accessible_restroom": "true",
            }
        ),
    )

    stdout = io.StringIO()
    call_command("import_doctolib", file=path, stdout=stdout)

    erp.refresh_from_db()
    erp.accessibilite.refresh_from_db()
    assert Erp.objects.count() == 1
    assert erp.accessibilite.sanitaires_presence is True
    assert "Groupes multi-ERP : 1 id(s) docto, 2 ERP à mettre à jour" in stdout.getvalue()
    assert "Ignorés (ERP introuvable) : 1" in stdout.getvalue()


@pytest.mark.django_db
def test_command_dry_run_updates_erp_without_accessibility_without_writing(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    erp = ErpFactory(
        pk=42,
        nom="Cabinet existant",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
    )

    path = _write_records(
        tmp_path,
        _record(
            **{
                "id acceslibre final sans": "42",
                "equipment.has_accessible_restroom": "true",
            }
        ),
    )

    stdout = io.StringIO()
    call_command("import_doctolib", file=path, dry_run=True, stdout=stdout)

    erp.refresh_from_db()
    assert not erp.has_accessibilite()
    assert "Mis à jour : 1" in stdout.getvalue()


@pytest.mark.django_db
def test_command_writes_per_line_report(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    CommuneFactory(nom="Paris", code_postaux=["75002"])
    ErpFactory(
        pk=42,
        nom="Cabinet existant",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )

    path = _write_records(
        tmp_path,
        _record(
            **{
                "id docto": "111",
                "id acceslibre final sans": "42",
                "Nom": "Cabinet existant",
                "equipment.has_accessible_restroom": "true",
            }
        ),
        _record(
            **{
                "id docto": "222",
                "Nom": "Nouveau cabinet",
                "equipment.has_accessible_restroom": "true",
            }
        ),
        _record(
            **{
                "id docto": "333",
                "Nom": "",
                "equipment.has_accessible_restroom": "true",
            }
        ),
    )
    report_path = tmp_path / "report.csv"

    call_command("import_doctolib", file=path, report_file=str(report_path))

    with report_path.open(encoding="utf-8", newline="") as report_file:
        rows = list(csv.DictReader(report_file))

    assert len(rows) == 3
    assert rows[0]["action"] == "updated"
    assert rows[0]["erp_id"] == "42"
    assert rows[1]["action"] == "created"
    assert rows[1]["erp_id"]
    assert rows[2]["action"] == "skipped_no_name"
    assert rows[0]["dry_run"] == "non"


@pytest.mark.django_db
def test_command_report_lists_every_erp_of_multi_erp_group(tmp_path):
    ActiviteFactory(nom="Médecin généraliste")
    ErpFactory(
        pk=101,
        nom="Cabinet A",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )
    ErpFactory(
        pk=102,
        nom="Cabinet B",
        commune="Paris",
        code_postal="75002",
        numero="1",
        voie="Rue de la Paix",
        activite__nom="Médecin généraliste",
        with_accessibility=True,
        accessibilite__entree_porte_presence=True,
    )

    path = _write_records(
        tmp_path,
        _record(
            **{
                "id docto": "777777",
                "id acceslibre final sans": "101",
                "Nom": "Cabinet A",
                "equipment.has_accessible_restroom": "true",
            }
        ),
        _record(
            **{
                "id docto": "777777",
                "id acceslibre final sans": "102",
                "Nom": "Cabinet B",
                "equipment.has_accessible_restroom": "true",
            }
        ),
        _record(
            **{
                "id docto": "777777",
                "id acceslibre final sans": "101",
                "Nom": "Cabinet A",
                "equipment.has_accessible_restroom": "true",
            }
        ),
    )
    report_path = tmp_path / "report.csv"

    call_command("import_doctolib", file=path, report_file=str(report_path))

    with report_path.open(encoding="utf-8", newline="") as report_file:
        rows = list(csv.DictReader(report_file))

    assert [(row["action"], row["erp_id"]) for row in rows] == [
        ("updated", "101"),
        ("updated", "102"),
        ("skipped_multi_duplicate", ""),
    ]
