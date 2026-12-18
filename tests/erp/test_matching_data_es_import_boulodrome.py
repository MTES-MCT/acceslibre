import zipfile
from xml.sax.saxutils import escape

import pytest
from django.core.management import call_command

from erp.management.commands.matching_data_es_import_boulodrome import (
    DELETE_SHEET,
    EXTRA_MATCHING_SHEET,
    MATCHING_SHEET,
)
from erp.models import Erp, ExternalSource
from tests.factories import ErpFactory


SHEET1_HEADER = [
    "equip_numero",
    "uuid_acceslibre",
    "inst_trans_type",
    "equip_pmr_chem",
    "equip_pshs_sign",
    "equip_trib_nb",
    "equip_pmr_trib",
    "equip_pmr_vest",
    "equip_douche",
    "equip_pmr_douche",
    "equip_pmr_aire",
    "equip_sanit",
    "equip_pmr_sanit",
    "equip_loc_type",
    "equip_pmr_acc",
]


def write_ods(path, sheets):
    tables = []
    for name, rows in sheets.items():
        xml_rows = []
        for row in rows:
            cells = "".join(
                '<table:table-cell office:value-type="string"><text:p>{}</text:p></table:table-cell>'.format(
                    escape(str(value))
                )
                for value in row
            )
            xml_rows.append("<table:table-row>{}</table:table-row>".format(cells))
        tables.append('<table:table table:name="{}">{}</table:table>'.format(escape(name), "".join(xml_rows)))
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<office:document-content "
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        "<office:body><office:spreadsheet>{}</office:spreadsheet></office:body>"
        "</office:document-content>"
    ).format("".join(tables))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("content.xml", content)
    return path


def sheet1_row(equip, uuid, **overrides):
    values = {
        "equip_numero": equip,
        "uuid_acceslibre": uuid,
        "inst_trans_type": '["Bus"]',
        "equip_pmr_chem": "false",
        "equip_pshs_sign": "false",
        "equip_trib_nb": "0",
        "equip_pmr_trib": "false",
        "equip_pmr_vest": "false",
        "equip_douche": "false",
        "equip_pmr_douche": "false",
        "equip_pmr_aire": "false",
        "equip_sanit": "false",
        "equip_pmr_sanit": "false",
        "equip_loc_type": "",
        "equip_pmr_acc": "false",
    }
    values.update(overrides)
    return [values[column] for column in SHEET1_HEADER]


@pytest.mark.django_db
def test_enriches_confirmed_match_without_overwriting_and_adds_data_es_source(tmp_path):
    erp = ErpFactory(
        with_accessibility=True,
        accessibilite__accueil_aire_de_jeux=True,
    )
    path = write_ods(
        tmp_path / "matching.ods",
        {
            MATCHING_SHEET: [
                SHEET1_HEADER,
                sheet1_row(
                    "E123",
                    str(erp.uuid),
                    equip_pmr_chem="true",
                    equip_pshs_sign="true",
                    equip_trib_nb="10",
                    equip_pmr_trib="true",
                    equip_pmr_vest="true",
                    equip_douche="true",
                    equip_pmr_douche="false",
                    equip_pmr_aire="false",
                    equip_sanit="false",
                    equip_pmr_sanit="false",
                    equip_loc_type='["Réception / Accueil", "Buvette"]',
                    equip_pmr_acc="false",
                ),
            ],
            EXTRA_MATCHING_SHEET: [["ID AL", "N° Equipement data es", "uuid"]],
            DELETE_SHEET: [],
        },
    )

    call_command("matching_data_es_import_boulodrome", str(path))

    erp.accessibilite.refresh_from_db()
    acc = erp.accessibilite
    assert acc.transport_station_presence is True
    assert acc.cheminement_ext_presence is True
    assert acc.cheminement_ext_terrain_stable is True
    assert acc.cheminement_ext_plain_pied is True
    assert acc.entree_plain_pied is True
    assert acc.accueil_signaletique_interieure is True
    assert acc.accueil_tribunes_presence is True
    assert acc.accueil_tribunes_places == 1
    assert acc.accueil_vestiaires is True
    assert acc.accueil_douches_collectives is True
    assert acc.accueil_douches_collectives_adaptees is False
    assert acc.accueil_aire_de_jeux is True  # existing value is not overwritten
    assert acc.accueil_cheminement_plain_pied is True
    assert acc.accueil_retrecissement is False
    assert acc.sanitaires_presence is False
    assert acc.sanitaires_adaptes is None  # child is not filled when mother is False
    source = ExternalSource.objects.get(erp=erp, source=ExternalSource.SOURCE_DATA_ES)
    assert source.source_id == "E123"


@pytest.mark.django_db
def test_respects_existing_false_mother_and_does_not_fill_child(tmp_path):
    erp = ErpFactory(with_accessibility=True, accessibilite__sanitaires_presence=False)
    path = write_ods(
        tmp_path / "matching.ods",
        {
            MATCHING_SHEET: [
                SHEET1_HEADER,
                sheet1_row(
                    "E123",
                    str(erp.uuid),
                    equip_sanit="true",
                    equip_pmr_sanit="true",
                    equip_douche="true",
                    equip_pmr_douche="true",
                ),
            ],
            EXTRA_MATCHING_SHEET: [["ID AL", "N° Equipement data es", "uuid"]],
            DELETE_SHEET: [],
        },
    )

    call_command("matching_data_es_import_boulodrome", str(path))

    erp.accessibilite.refresh_from_db()
    assert erp.accessibilite.sanitaires_presence is False  # existing value is kept
    assert erp.accessibilite.sanitaires_adaptes is None  # mother is False
    assert erp.accessibilite.accueil_douches_collectives is True
    assert erp.accessibilite.accueil_douches_collectives_adaptees is True


@pytest.mark.django_db
def test_duplicate_uuid_merges_true_values_and_keeps_first_source_id(tmp_path):
    erp = ErpFactory(with_accessibility=True)
    path = write_ods(
        tmp_path / "matching.ods",
        {
            MATCHING_SHEET: [
                SHEET1_HEADER,
                sheet1_row("E1", str(erp.uuid), equip_sanit="true", equip_pmr_sanit="false"),
                sheet1_row("E2", str(erp.uuid), equip_sanit="true", equip_pmr_sanit="true"),
            ],
            EXTRA_MATCHING_SHEET: [["ID AL", "N° Equipement data es", "uuid"]],
            DELETE_SHEET: [],
        },
    )

    call_command("matching_data_es_import_boulodrome", str(path))

    erp.accessibilite.refresh_from_db()
    assert erp.accessibilite.sanitaires_presence is True
    assert erp.accessibilite.sanitaires_adaptes is True
    source = ExternalSource.objects.get(erp=erp, source=ExternalSource.SOURCE_DATA_ES)
    assert source.source_id == "E1"


@pytest.mark.django_db
def test_additional_match_uses_data_es_file_when_row_is_not_in_sheet1(tmp_path):
    erp = ErpFactory(with_accessibility=True)
    data_es_file = tmp_path / "data_es.csv"
    data_es_file.write_text(
        "equip_numero;inst_trans_type;equip_pmr_chem;equip_pshs_sign;equip_trib_nb;"
        "equip_pmr_trib;equip_pmr_vest;equip_douche;equip_pmr_douche;equip_pmr_aire;"
        "equip_sanit;equip_pmr_sanit;equip_loc_type;equip_pmr_acc\n"
        'E999;["Bus"];false;false;0;false;true;false;false;false;true;true;;false\n',
        encoding="utf-8",
    )
    path = write_ods(
        tmp_path / "matching.ods",
        {
            MATCHING_SHEET: [SHEET1_HEADER],
            EXTRA_MATCHING_SHEET: [
                ["ID AL", "N° Equipement data es", "uuid"],
                ["123", "E999 ", str(erp.uuid)],
            ],
            DELETE_SHEET: [],
        },
    )

    call_command("matching_data_es_import_boulodrome", str(path), data_es_file=str(data_es_file))

    erp.accessibilite.refresh_from_db()
    assert erp.accessibilite.transport_station_presence is True
    assert erp.accessibilite.accueil_vestiaires is True
    assert erp.accessibilite.sanitaires_presence is True
    assert erp.accessibilite.sanitaires_adaptes is True
    source = ExternalSource.objects.get(erp=erp, source=ExternalSource.SOURCE_DATA_ES)
    assert source.source_id == "E999"


@pytest.mark.django_db
def test_dry_run_does_not_write_to_database(tmp_path):
    erp = ErpFactory(with_accessibility=True)
    path = write_ods(
        tmp_path / "matching.ods",
        {
            MATCHING_SHEET: [
                SHEET1_HEADER,
                sheet1_row("E123", str(erp.uuid), equip_pmr_vest="true"),
            ],
            EXTRA_MATCHING_SHEET: [["ID AL", "N° Equipement data es", "uuid"]],
            DELETE_SHEET: [[str(erp.id)]],
        },
    )

    call_command("matching_data_es_import_boulodrome", str(path), dry_run=True)

    erp.refresh_from_db()
    erp.accessibilite.refresh_from_db()
    assert erp.accessibilite.accueil_vestiaires is None
    assert not ExternalSource.objects.filter(erp=erp, source=ExternalSource.SOURCE_DATA_ES).exists()
    assert Erp.objects.filter(pk=erp.pk).exists()


@pytest.mark.django_db
def test_deletes_erp_ids_from_delete_sheet(tmp_path):
    erp_to_delete = ErpFactory()
    erp_to_keep = ErpFactory()
    path = write_ods(
        tmp_path / "matching.ods",
        {
            MATCHING_SHEET: [SHEET1_HEADER],
            EXTRA_MATCHING_SHEET: [["ID AL", "N° Equipement data es", "uuid"]],
            DELETE_SHEET: [[str(erp_to_delete.id)]],
        },
    )

    call_command("matching_data_es_import_boulodrome", str(path))

    assert not Erp.objects.filter(pk=erp_to_delete.pk).exists()
    assert Erp.objects.filter(pk=erp_to_keep.pk).exists()
