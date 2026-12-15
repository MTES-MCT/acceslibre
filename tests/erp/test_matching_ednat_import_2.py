import csv

import pytest
from django.contrib.gis.geos import Point
from django.core.management import call_command

from erp.models import Erp, ExternalSource
from tests.factories import ActiviteFactory, CommuneFactory, ErpFactory


HEADER = ["uai", "appellation_officielle", "Adresse", "commune", "nature", "identitiants_rnb"]
UAI = "0751234A"
RNB_ID = "MFF1FWCEJ36Y"

GEO = {
    "geom": Point(5.0, 45.0, srid=4326),
    "numero": "15",
    "voie": "avenue Saint-Exupery",
    "lieu_dit": None,
    "code_postal": "01000",
    "commune": "Ville",
    "code_insee": "01000",
    "provider": "ban",
    "ban_id": "ban-id",
}


def write_csv(path, rows, header=HEADER):
    with path.open("w", newline="", encoding="utf-8") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(header)
        writer.writerows(rows)
    return path


def mock_geocode(mocker, return_value=GEO):
    return mocker.patch(
        "erp.management.commands.matching_ednat_import_2.geocode",
        return_value=return_value,
    )


@pytest.mark.django_db
def test_creates_erp_with_ed_nat_and_rnb_sources(mocker, tmp_path):
    activite = ActiviteFactory(nom="Lycée")
    CommuneFactory(nom="Ville", departement="01", code_postaux=["01000"])
    mock_geocode(mocker)
    path = write_csv(
        tmp_path / "ednat_2.csv",
        [[UAI, "Lycée Jean Moulin", "15 avenue Saint-Exupery", "Ville", "Lycée", f"['{RNB_ID}']"]],
    )

    call_command("matching_ednat_import_2", str(path))

    erp = Erp.objects.get(nom="Lycée Jean Moulin")
    assert erp.activite == activite
    assert erp.commune == "Ville"
    assert erp.numero == "15"
    assert erp.voie == "avenue Saint-Exupery"
    assert erp.code_postal == "01000"
    assert erp.code_insee == "01000"
    assert erp.ban_id == "ban-id"
    assert erp.source == ExternalSource.SOURCE_ED_NAT
    assert erp.source_id == UAI
    assert erp.sources.get(source=ExternalSource.SOURCE_ED_NAT).source_id == UAI
    assert erp.sources.get(source=ExternalSource.SOURCE_RNB).source_id == RNB_ID
    assert erp.accessibilite.entree_porte_presence is True


@pytest.mark.django_db
def test_updates_existing_erp_matched_by_uai(mocker, tmp_path):
    activite = ActiviteFactory(nom="Lycée")
    CommuneFactory(nom="Ville", departement="01", code_postaux=["01000"])
    erp = ErpFactory(
        nom="Ancien nom",
        commune="Ville",
        code_postal="01000",
        voie="Rue",
        numero="1",
        activite=activite,
    )
    ExternalSource.objects.create(erp=erp, source=ExternalSource.SOURCE_ED_NAT, source_id=UAI)
    mock_geocode(mocker)
    path = write_csv(
        tmp_path / "ednat_2.csv",
        [[UAI, "Nouveau nom", "15 avenue Saint-Exupery", "Ville", "Lycée", f"['{RNB_ID}']"]],
    )

    call_command("matching_ednat_import_2", str(path))

    erp.refresh_from_db()
    assert Erp.objects.count() == 1
    assert erp.nom == "Nouveau nom"
    assert erp.numero == "15"
    assert erp.voie == "avenue Saint-Exupery"
    assert erp.source == ExternalSource.SOURCE_ED_NAT
    assert erp.source_id == UAI
    assert erp.sources.get(source=ExternalSource.SOURCE_RNB).source_id == RNB_ID


@pytest.mark.django_db
def test_skips_new_erp_when_address_is_not_geocodable(mocker, tmp_path):
    ActiviteFactory(nom="Lycée")
    mock_geocode(mocker, return_value={})
    path = write_csv(
        tmp_path / "ednat_2.csv",
        [[UAI, "Lycée Jean Moulin", "15 avenue Saint-Exupery", "Ville", "Lycée", "[]"]],
    )

    call_command("matching_ednat_import_2", str(path))

    assert Erp.objects.count() == 0


@pytest.mark.django_db
def test_is_idempotent_on_uai(mocker, tmp_path):
    ActiviteFactory(nom="Lycée")
    CommuneFactory(nom="Ville", departement="01", code_postaux=["01000"])
    mock_geocode(mocker)
    path = write_csv(
        tmp_path / "ednat_2.csv",
        [[UAI, "Lycée Jean Moulin", "15 avenue Saint-Exupery", "Ville", "Lycée", f"['{RNB_ID}']"]],
    )

    call_command("matching_ednat_import_2", str(path))
    call_command("matching_ednat_import_2", str(path))

    assert Erp.objects.count() == 1
    erp = Erp.objects.get()
    assert ExternalSource.objects.filter(erp=erp).count() == 2


@pytest.mark.django_db
def test_does_not_apply_same_address_duplicate_check(mocker, tmp_path):
    ActiviteFactory(nom="Lycée")
    CommuneFactory(nom="Ville", departement="01", code_postaux=["01000"])
    mock_geocode(mocker)
    path = write_csv(
        tmp_path / "ednat_2.csv",
        [
            [UAI, "Lycée Jean Moulin", "15 avenue Saint-Exupery", "Ville", "Lycée", "[]"],
            ["0751234B", "Lycée Victor Hugo", "15 avenue Saint-Exupery", "Ville", "Lycée", "[]"],
        ],
    )

    call_command("matching_ednat_import_2", str(path))

    assert Erp.objects.count() == 2


@pytest.mark.django_db
def test_keeps_only_first_rnb_id(mocker, tmp_path):
    ActiviteFactory(nom="Lycée")
    CommuneFactory(nom="Ville", departement="01", code_postaux=["01000"])
    mock_geocode(mocker)
    path = write_csv(
        tmp_path / "ednat_2.csv",
        [[UAI, "Lycée Jean Moulin", "15 avenue Saint-Exupery", "Ville", "Lycée", "['FIRST', 'SECOND']"]],
    )

    call_command("matching_ednat_import_2", str(path))

    erp = Erp.objects.get(nom="Lycée Jean Moulin")
    assert erp.sources.get(source=ExternalSource.SOURCE_RNB).source_id == "FIRST"


@pytest.mark.django_db
def test_limit_and_dry_run(mocker, tmp_path):
    ActiviteFactory(nom="Lycée")
    CommuneFactory(nom="Ville", departement="01", code_postaux=["01000"])
    geocode_mock = mock_geocode(mocker)
    path = write_csv(
        tmp_path / "ednat_2.csv",
        [
            [UAI, "Lycée Jean Moulin", "15 avenue Saint-Exupery", "Ville", "Lycée", "[]"],
            ["0751234B", "Lycée Victor Hugo", "1 rue Victor Hugo", "Ville", "Lycée", "[]"],
        ],
    )

    call_command("matching_ednat_import_2", str(path), limit=1, dry_run=True)

    assert geocode_mock.call_count == 1
    assert Erp.objects.count() == 0
