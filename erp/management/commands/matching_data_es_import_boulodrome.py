"""
Enrich Acceslibre boulodromes with the "Data ES" sport dataset.

The input is the three-sheet ODS workbook `es_boulodromes_acceslibre_matching.ods`:
  - `es_boulodromes_acceslibre_matching`: automatic matching rows; only rows with a
    `uuid_acceslibre` are used for enrichment;
  - `boulodrome matchés en +`: additional manual matches (`uuid` -> Data ES equipment);
  - `à supprimer`: Acceslibre ids of establishments to remove from the database.

Enrichment is additive only: existing accessibility values are never overwritten and
only the `data_es` `ExternalSource` is added (using `equip_numero` as `source_id`).
The Data ES rows for the additional matches are read from the sheet 1 rows when
available, otherwise from `--data-es-file` or downloaded from the public Data ES API.
"""

import ast
import uuid
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from erp.models import Accessibilite, Erp, ExternalSource
from erp.provider.data_es_sports import CATEGORIES, download_data_es, read_data_es


SOURCE_DATA_ES = ExternalSource.SOURCE_DATA_ES
MATCHING_SHEET = "es_boulodromes_acceslibre_matching"
EXTRA_MATCHING_SHEET = "boulodrome matchés en +"
DELETE_SHEET = "à supprimer"
DATA_ES_BOULODROMES_WHERE = CATEGORIES["boulodromes"]["where"]

ODS_NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
}
TABLE_TAG = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}table"
ROW_TAG = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}table-row"
CELL_TAG = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}table-cell"
COVERED_CELL_TAG = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}covered-table-cell"
TEXT_P_TAG = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}p"
TEXT_S_TAG = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}s"
TEXT_TAB_TAG = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}tab"
TEXT_LINE_BREAK_TAG = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}line-break"
TABLE_NAME_ATTR = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}name"
ROW_REPEAT_ATTR = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}number-rows-repeated"
COL_REPEAT_ATTR = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}number-columns-repeated"
TEXT_C_ATTR = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}c"

TRUE_VALUES = {"true", "1", "vrai", "oui", "yes"}
FALSE_VALUES = {"false", "0", "faux", "non", "no"}

#: Only fill a child field when its parent/mother field is True.
MOTHER_CHILDREN = {
    "cheminement_ext_presence": (
        "cheminement_ext_terrain_stable",
        "cheminement_ext_plain_pied",
        "entree_plain_pied",
    ),
    "accueil_tribunes_presence": ("accueil_tribunes_places",),
    "accueil_douches_collectives": ("accueil_douches_collectives_adaptees",),
    "sanitaires_presence": ("sanitaires_adaptes",),
}


def clean(value):
    return " ".join(str(value or "").split())


def parse_bool(value):
    cleaned = str(value or "").strip().lower()
    if cleaned in TRUE_VALUES:
        return True
    if cleaned in FALSE_VALUES:
        return False
    return None


def _cell_text(cell):
    paragraphs = []
    for paragraph in cell.findall(".//" + TEXT_P_TAG):
        parts = []

        def walk(node):
            if node.text:
                parts.append(node.text)
            for child in node:
                if child.tag == TEXT_S_TAG:
                    parts.append(" " * int(child.attrib.get(TEXT_C_ATTR, "1")))
                elif child.tag == TEXT_TAB_TAG:
                    parts.append("\t")
                elif child.tag == TEXT_LINE_BREAK_TAG:
                    parts.append("\n")
                else:
                    walk(child)
                if child.tail:
                    parts.append(child.tail)

        walk(paragraph)
        paragraphs.append("".join(parts))
    return clean("\n".join(paragraphs))


def _table_rows(table):
    rows = []
    for row in table.findall("table:table-row", ODS_NS):
        row_repeat = min(int(row.attrib.get(ROW_REPEAT_ATTR, "1")), 1000)
        cells = {}
        column = 0
        for cell in list(row):
            if cell.tag not in (CELL_TAG, COVERED_CELL_TAG):
                continue
            column_repeat = int(cell.attrib.get(COL_REPEAT_ATTR, "1"))
            value = "" if cell.tag == COVERED_CELL_TAG else _cell_text(cell)
            if value:
                for offset in range(min(column_repeat, 1000)):
                    cells[column + offset] = value
            column += column_repeat
        if not cells:
            continue
        row_values = [cells.get(index, "") for index in range(max(cells) + 1)]
        for _ in range(row_repeat):
            rows.append(list(row_values))
    return rows


def read_ods_sheets(path):
    """Read an ODS workbook as {sheet_name: [[cell, ...], ...]} using the stdlib."""
    try:
        with zipfile.ZipFile(path) as archive:
            root = ET.fromstring(archive.read("content.xml"))
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as err:
        raise CommandError("Invalid ODS file {}: {}".format(path, err)) from err

    sheets = {}
    for table in root.iter(TABLE_TAG):
        sheets[table.attrib.get(TABLE_NAME_ATTR, "")] = _table_rows(table)
    return sheets


def sheet_dicts(rows):
    if not rows:
        return []
    header = [clean(value) for value in rows[0]]
    indexed = [(index, name) for index, name in enumerate(header) if name]
    result = []
    for row in rows[1:]:
        if not any(clean(value) for value in row):
            continue
        result.append({name: clean(row[index]) if index < len(row) else "" for index, name in indexed})
    return result


def merge_equipment_rows(rows):
    """Merge several Data ES rows describing the same matched ERP (true wins)."""
    merged = {}
    for row in rows:
        for key, value in row.items():
            value = clean(value)
            if not value:
                continue
            if key not in merged or not merged[key] or parse_bool(value) is True:
                merged[key] = value
    return merged


def parse_loc_types(value):
    cleaned = clean(value)
    if not cleaned:
        return []
    for parser in (ast.literal_eval,):
        try:
            parsed = parser(cleaned)
        except (ValueError, SyntaxError):
            continue
        if isinstance(parsed, (list, tuple)):
            return [str(item) for item in parsed]
    return [cleaned]


def has_values(value):
    cleaned = clean(value)
    if not cleaned:
        return False
    try:
        parsed = ast.literal_eval(cleaned)
    except (ValueError, SyntaxError):
        return True
    if isinstance(parsed, (list, tuple, set)):
        return any(clean(item) for item in parsed)
    return bool(parsed)


def build_accessibility_data(row):
    """Map one Data ES row to the Accessibilite fields to enrich (per the mapping)."""
    data = {}

    transport = row.get("inst_trans_type")
    data["transport_station_presence"] = has_values(transport)

    if parse_bool(row.get("equip_pmr_chem")) is True:
        data["cheminement_ext_presence"] = True
        data["cheminement_ext_terrain_stable"] = True
        data["cheminement_ext_plain_pied"] = True
        data["entree_plain_pied"] = True

    if parse_bool(row.get("equip_pshs_sign")) is True:
        data["accueil_signaletique_interieure"] = True

    tribunes_raw = clean(row.get("equip_trib_nb"))
    if tribunes_raw:
        try:
            tribunes_count = int(float(tribunes_raw))
        except (TypeError, ValueError):
            tribunes_count = None
        if tribunes_count is not None:
            presence = tribunes_count > 0
            data["accueil_tribunes_presence"] = presence
            if presence:
                pmr_tribunes = parse_bool(row.get("equip_pmr_trib"))
                if pmr_tribunes is not None:
                    data["accueil_tribunes_places"] = 1 if pmr_tribunes else 0

    vestiaires = parse_bool(row.get("equip_pmr_vest"))
    if vestiaires is not None:
        data["accueil_vestiaires"] = vestiaires

    douches = parse_bool(row.get("equip_douche"))
    if douches is not None:
        data["accueil_douches_collectives"] = douches
        if douches:
            douches_pmr = parse_bool(row.get("equip_pmr_douche"))
            if douches_pmr is not None:
                data["accueil_douches_collectives_adaptees"] = douches_pmr

    aire = parse_bool(row.get("equip_pmr_aire"))
    if aire is not None:
        data["accueil_aire_de_jeux"] = aire

    sanitaires = parse_bool(row.get("equip_sanit"))
    if sanitaires is not None:
        data["sanitaires_presence"] = sanitaires
        if sanitaires:
            sanitaires_pmr = parse_bool(row.get("equip_pmr_sanit"))
            if sanitaires_pmr is not None:
                data["sanitaires_adaptes"] = sanitaires_pmr

    loc_types = parse_loc_types(row.get("equip_loc_type"))
    receptions = {"reception / accueil", "réception / accueil"}
    if any(clean(loc).lower() in receptions for loc in loc_types) and parse_bool(row.get("equip_pmr_acc")) is not None:
        data["accueil_cheminement_plain_pied"] = True
        data["accueil_retrecissement"] = False

    return data


def select_updates(existing_accessibilite, proposed):
    """Keep only empty fields, and drop children whose mother is not True."""
    updates = {}
    for field, value in proposed.items():
        current = getattr(existing_accessibilite, field, None) if existing_accessibilite is not None else None
        if current is None:
            updates[field] = value

    for mother, children in MOTHER_CHILDREN.items():
        if mother in updates:
            effective_mother = updates[mother]
        elif existing_accessibilite is not None:
            effective_mother = getattr(existing_accessibilite, mother, None)
        else:
            effective_mother = None
        if effective_mother is not True:
            for child in children:
                updates.pop(child, None)
    return updates


class Command(BaseCommand):
    help = (
        "Enrichit les boulodromes Acceslibre avec Data ES depuis un ODS à 3 feuilles "
        "(matching, matchés en +, à supprimer)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "input_file",
            nargs="?",
            default="es_boulodromes_acceslibre_matching.ods",
            help="Classeur ODS à 3 feuilles (défaut : es_boulodromes_acceslibre_matching.ods)",
        )
        parser.add_argument(
            "--data-es-file",
            default=None,
            help="Export CSV Data ES (champs API) pour les équipements des matchs manuels absents de la feuille 1",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Ne traiter que les N premiers ERP à enrichir (feuilles 1 et 2 confondues)",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Simule l'enrichissement et les suppressions sans écrire en base",
        )
        parser.add_argument(
            "--skip-delete",
            action="store_true",
            help="Ne pas traiter la feuille « à supprimer »",
        )

    def _load_data_es_file(self, path):
        content = Path(path).read_text(encoding="utf-8-sig")
        if "equip_numero" not in content[:2000]:
            raise CommandError("Fichier Data ES invalide (colonne equip_numero absente) : {}".format(path))
        rows, _ = read_data_es(content)
        return {clean(row.get("equip_numero")): row for row in rows if clean(row.get("equip_numero"))}

    def _missing_data_es_rows(self, equip_numbers, data_es_file):
        missing = [equip for equip in equip_numbers if equip]
        if not missing:
            return {}
        lookup = {}
        if data_es_file:
            lookup.update(self._load_data_es_file(data_es_file))
        else:
            content = download_data_es(DATA_ES_BOULODROMES_WHERE)
            rows, _ = read_data_es(content)
            lookup = {clean(row.get("equip_numero")): row for row in rows if clean(row.get("equip_numero"))}
        return lookup

    def _enrich_erp(self, uuid_value, equipment_row, source_id, dry_run):
        try:
            uuid_obj = uuid.UUID(uuid_value)
        except (ValueError, AttributeError, TypeError):
            return "invalid_uuid", 0, 0

        erp = Erp.objects.filter(uuid=uuid_obj).first()
        if erp is None:
            return "missing_erp", 0, 0

        proposed = build_accessibility_data(equipment_row)
        accessibilite = Accessibilite.objects.filter(erp=erp).first()
        updates = select_updates(accessibilite, proposed)

        created_accessibilite = False
        if updates:
            if accessibilite is None:
                accessibilite = Accessibilite(erp=erp)
                created_accessibilite = True
            for field, value in updates.items():
                setattr(accessibilite, field, value)
            accessibilite.full_clean()
            if not dry_run:
                accessibilite.save()

        source_created = False
        existing_source = ExternalSource.objects.filter(erp=erp, source=SOURCE_DATA_ES).first()
        if existing_source is None and clean(source_id):
            source_created = True
            if not dry_run:
                ExternalSource.objects.create(erp=erp, source=SOURCE_DATA_ES, source_id=clean(source_id))
        elif existing_source is not None and not existing_source.source_id and clean(source_id):
            source_created = True
            if not dry_run:
                existing_source.source_id = clean(source_id)
                existing_source.save(update_fields=["source_id"])

        return ("created_accessibilite" if created_accessibilite else "updated", len(updates), int(source_created))

    def _enrich_jobs(self, sheet1_rows, sheet2_rows, data_es_file):
        grouped = {}
        for row in sheet1_rows:
            uuid_value = clean(row.get("uuid_acceslibre"))
            if not uuid_value:
                continue
            grouped.setdefault(uuid_value, []).append(row)

        lookup = {clean(row.get("equip_numero")): row for row in sheet1_rows if clean(row.get("equip_numero"))}
        jobs = []
        for uuid_value, rows in grouped.items():
            merged = merge_equipment_rows(rows)
            source_id = clean(merged.get("equip_numero")) or clean(rows[0].get("equip_numero"))
            jobs.append((uuid_value, merged, source_id, "sheet1"))

        extra = []
        needed = []
        for row in sheet2_rows:
            uuid_value = clean(row.get("uuid"))
            equip = clean(row.get("N° Equipement data es"))
            if not uuid_value or not equip:
                continue
            extra.append((uuid_value, equip, row.get("ID AL", "")))
            if equip not in lookup:
                needed.append(equip)

        if needed:
            try:
                lookup.update(self._missing_data_es_rows(needed, data_es_file))
            except Exception as err:
                raise CommandError("Impossible de charger les données Data ES manquantes : {}".format(err)) from err

        missing_extra = 0
        for uuid_value, equip, _id_al in extra:
            equipment_row = lookup.get(equip)
            if equipment_row is None:
                missing_extra += 1
                self.stderr.write(
                    self.style.WARNING("Équipement Data ES introuvable : {} (uuid {})".format(equip, uuid_value))
                )
                continue
            jobs.append((uuid_value, equipment_row, equip, "sheet2"))

        return jobs, missing_extra

    def _delete_ids(self, rows, dry_run):
        ids = []
        ignored = 0
        for row in rows:
            raw_value = clean(row[0]) if row else ""
            if not raw_value:
                continue
            try:
                ids.append(int(raw_value))
            except ValueError:
                ignored += 1
        existing_ids = list(Erp.objects.filter(pk__in=ids).values_list("pk", flat=True))
        missing = sorted(set(ids) - set(existing_ids))
        deleted = 0
        if not dry_run and existing_ids:
            Erp.objects.filter(pk__in=existing_ids).delete()
            deleted = len(existing_ids)
        return len(existing_ids), deleted, missing, ignored

    def handle(self, *args, **options):
        path = Path(options["input_file"])
        if not path.exists():
            raise CommandError("Fichier introuvable : {}".format(path))

        sheets = read_ods_sheets(path)
        for sheet_name in (MATCHING_SHEET, EXTRA_MATCHING_SHEET, DELETE_SHEET):
            if sheet_name not in sheets:
                raise CommandError("Feuille manquante dans le classeur : {!r}".format(sheet_name))

        sheet1_rows = sheet_dicts(sheets[MATCHING_SHEET])
        sheet2_rows = sheet_dicts(sheets[EXTRA_MATCHING_SHEET])
        jobs, missing_extra = self._enrich_jobs(sheet1_rows, sheet2_rows, options["data_es_file"])
        if options["limit"] is not None:
            jobs = jobs[: max(options["limit"], 0)]

        dry_run = options["dry_run"]
        created = updated = fields_updated = sources_created = errors = 0
        missing_erp = invalid_uuid = 0
        self.stdout.write(
            "{} ERP à enrichir depuis {} (feuille 1 : {}, feuille 2 : {}, équipements manquants : {})".format(
                len(jobs),
                path,
                sum(1 for job in jobs if job[3] == "sheet1"),
                sum(1 for job in jobs if job[3] == "sheet2"),
                missing_extra,
            )
        )

        for index, (uuid_value, equipment_row, source_id, origin) in enumerate(jobs, start=1):
            try:
                with transaction.atomic():
                    status, updated_fields, source_created = self._enrich_erp(
                        uuid_value, equipment_row, source_id, dry_run
                    )
            except (DjangoValidationError, IntegrityError) as err:
                errors += 1
                self.stderr.write(
                    self.style.ERROR(
                        "Contrainte non respectée pour {} ({} / {}) : {}".format(uuid_value, origin, source_id, err)
                    )
                )
                continue

            if status == "invalid_uuid":
                invalid_uuid += 1
            elif status == "missing_erp":
                missing_erp += 1
            elif status == "created_accessibilite":
                created += 1
                fields_updated += updated_fields
                sources_created += source_created
            else:
                updated += 1
                fields_updated += updated_fields
                sources_created += source_created

            if index % 100 == 0:
                self.stdout.write("{}/{} ERP traités".format(index, len(jobs)))
                self.stdout.flush()

        if missing_erp or invalid_uuid:
            self.stderr.write(
                self.style.WARNING("{} uuid sans ERP en base, {} uuid invalide(s)".format(missing_erp, invalid_uuid))
            )

        delete_requested = 0
        deleted = 0
        if not options["skip_delete"]:
            delete_requested, deleted, missing_delete, ignored_delete = self._delete_ids(sheets[DELETE_SHEET], dry_run)
            if missing_delete:
                self.stderr.write(
                    self.style.WARNING(
                        "IDs à supprimer introuvables : {}".format(", ".join(str(value) for value in missing_delete))
                    )
                )
            if ignored_delete:
                self.stderr.write(
                    self.style.WARNING(
                        "{} valeur(s) non numérique(s) ignorée(s) dans « à supprimer »".format(ignored_delete)
                    )
                )

        action = "Simulation : " if dry_run else ""
        self.stdout.write(
            self.style.SUCCESS(
                "{}terminé — {} ERP enrichis, {} accessibilité(s) créée(s), {} champ(s) renseigné(s), "
                "{} source(s) data_es ajoutée(s), {} erreur(s), {} ERP supprimé(s){}".format(
                    action,
                    updated,
                    created,
                    fields_updated,
                    sources_created,
                    errors,
                    deleted,
                    " ({} à supprimer)".format(delete_requested) if dry_run and delete_requested else "",
                )
            )
        )
