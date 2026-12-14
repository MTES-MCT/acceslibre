import csv

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from erp.models import Erp, ExternalSource
from tests.factories import ErpFactory


HEADER = ["ID acceslibre", "uai", "appellation_officielle"]


def write_csv(path, rows, delimiter=",", header=HEADER):
    with path.open("w", newline="", encoding="utf-8") as csvfile:
        writer = csv.writer(csvfile, delimiter=delimiter)
        writer.writerow(header)
        writer.writerows(rows)
    return path


@pytest.mark.django_db
def test_updates_name_and_source_from_erp_id(tmp_path):
    erp = ErpFactory(nom="Ancien nom")
    path = write_csv(
        tmp_path / "ed_nat_1.csv",
        [[erp.pk, "0751234A", "Nouvelle appellation"]],
    )

    call_command("matching_ednat_import_1", str(path))

    erp.refresh_from_db()
    assert erp.nom == "Nouvelle appellation"
    assert erp.source == ExternalSource.SOURCE_ED_NAT
    assert erp.source_id == "0751234A"
    source = ExternalSource.objects.get(erp=erp, source=ExternalSource.SOURCE_ED_NAT)
    assert source.source_id == "0751234A"


@pytest.mark.django_db
def test_updates_name_and_source_from_erp_uuid(tmp_path):
    erp = ErpFactory(nom="Ancien nom")
    path = write_csv(
        tmp_path / "ed_nat_1.csv",
        [[str(erp.uuid), "0751234B", "Nom officiel"]],
    )

    call_command("matching_ednat_import_1", str(path))

    erp.refresh_from_db()
    assert erp.nom == "Nom officiel"
    assert erp.source == ExternalSource.SOURCE_ED_NAT
    assert erp.source_id == "0751234B"


@pytest.mark.django_db
def test_unknown_erp_is_ignored_and_others_are_updated(tmp_path):
    erp = ErpFactory(nom="Ancien nom")
    path = write_csv(
        tmp_path / "ed_nat_1.csv",
        [
            [99999999, "0750000X", "Ne doit pas être créé"],
            [erp.pk, "0751234C", "Nom mis à jour"],
        ],
    )

    call_command("matching_ednat_import_1", str(path))

    erp.refresh_from_db()
    assert erp.nom == "Nom mis à jour"
    assert Erp.objects.count() == 1


@pytest.mark.django_db
def test_dry_run_does_not_write(tmp_path):
    erp = ErpFactory(nom="Ancien nom")
    path = write_csv(
        tmp_path / "ed_nat_1.csv",
        [[erp.pk, "0751234D", "Nouveau nom"]],
    )

    call_command("matching_ednat_import_1", str(path), dry_run=True)

    erp.refresh_from_db()
    assert erp.nom == "Ancien nom"
    assert erp.source == ExternalSource.SOURCE_PUBLIC
    assert not ExternalSource.objects.filter(erp=erp, source=ExternalSource.SOURCE_ED_NAT).exists()


@pytest.mark.django_db
def test_semicolon_delimiter_is_detected_and_empty_name_is_kept(tmp_path):
    erp = ErpFactory(nom="Nom conservé")
    path = write_csv(
        tmp_path / "ed_nat_1.csv",
        [[erp.pk, "0751234E", ""]],
        delimiter=";",
    )

    call_command("matching_ednat_import_1", str(path))

    erp.refresh_from_db()
    assert erp.nom == "Nom conservé"
    assert erp.source == ExternalSource.SOURCE_ED_NAT
    assert erp.source_id == "0751234E"


@pytest.mark.django_db
def test_rows_without_id_or_uai_are_skipped(tmp_path):
    erp = ErpFactory(nom="Ancien nom")
    path = write_csv(
        tmp_path / "ed_nat_1.csv",
        [
            ["", "0751234F", "Sans id"],
            [erp.pk, "", "Sans uai"],
        ],
    )

    call_command("matching_ednat_import_1", str(path))

    erp.refresh_from_db()
    assert erp.nom == "Ancien nom"
    assert erp.source == ExternalSource.SOURCE_PUBLIC


@pytest.mark.django_db
def test_missing_required_column_raises(tmp_path):
    path = write_csv(
        tmp_path / "ed_nat_1.csv",
        [[1, "Nom sans uai"]],
        header=["ID acceslibre", "appellation_officielle"],
    )

    with pytest.raises(CommandError, match="uai"):
        call_command("matching_ednat_import_1", str(path))


@pytest.mark.django_db
def test_missing_file_raises(tmp_path):
    with pytest.raises(CommandError, match="introuvable"):
        call_command("matching_ednat_import_1", str(tmp_path / "does_not_exist.csv"))
