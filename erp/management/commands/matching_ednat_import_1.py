"""
Import the EdNat matching CSV (``ed_nat_1.csv``).

For each row:
- find the Acceslibre ERP from the ``ID acceslibre`` column (integer id or uuid),
- set its source to ``ed_nat`` with the ``uai`` column as source id,
- overwrite its name with the ``appellation_officielle`` column.
"""

import csv
import re
import uuid
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from erp.models import Erp, ExternalSource


ID_ALIASES = ("id_acceslibre", "acceslibre_id", "uuid_acceslibre")
UAI_ALIASES = ("uai", "numero_d_uai", "num_uai")
NAME_ALIASES = ("appellation_officielle", "appellation")


def normalize_header(value):
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def first_value(row, aliases):
    for alias in aliases:
        value = row.get(alias)
        if value and value.strip():
            return value.strip()
    return ""


class Command(BaseCommand):
    help = (
        "Import du matching Éducation nationale : positionne la source ed_nat (UAI) "
        "et écrase le nom des ERP Acceslibre appariés."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "input_file",
            nargs="?",
            default="ed_nat_1.csv",
            help="Chemin du fichier CSV (par défaut : ed_nat_1.csv)",
        )
        parser.add_argument(
            "--delimiter",
            default=None,
            help="Séparateur CSV. Détecté automatiquement s'il n'est pas fourni.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Affiche ce qui serait fait sans écrire en base.",
        )

    def _detect_delimiter(self, first_line):
        return ";" if first_line.count(";") > first_line.count(",") else ","

    def _read_rows(self, path, delimiter):
        with path.open("r", encoding="utf-8-sig", newline="") as csvfile:
            if delimiter is None:
                delimiter = self._detect_delimiter(csvfile.readline())
                csvfile.seek(0)

            reader = csv.DictReader(csvfile, delimiter=delimiter)
            rows = [
                {normalize_header(key): (value or "").strip() for key, value in row.items() if key is not None}
                for row in reader
            ]
        return rows

    def _check_columns(self, rows):
        available = set(rows[0].keys())
        required = (
            (ID_ALIASES, "ID acceslibre"),
            (UAI_ALIASES, "uai"),
            (NAME_ALIASES, "appellation_officielle"),
        )
        for aliases, label in required:
            if not available & set(aliases):
                raise CommandError(f"Colonne manquante dans le fichier : {label}")

    def _find_erp(self, raw_id):
        try:
            return Erp.objects.get(pk=int(raw_id))
        except (TypeError, ValueError, Erp.DoesNotExist):
            pass

        try:
            return Erp.objects.get(uuid=uuid.UUID(raw_id))
        except (TypeError, ValueError, Erp.DoesNotExist):
            return None

    def handle(self, *args, **options):
        path = Path(options["input_file"])
        if not path.exists():
            raise CommandError(f"Fichier introuvable : {path}")

        dry_run = options["dry_run"]
        rows = self._read_rows(path, options["delimiter"])
        if not rows:
            self.stdout.write(self.style.WARNING("Aucune ligne à traiter."))
            return

        self._check_columns(rows)

        total = len(rows)
        self.stdout.write(f"{total} ligne(s) lue(s) depuis {path}")

        updated = 0
        not_found = 0
        skipped = 0
        not_found_ids = []

        for index, row in enumerate(rows, start=1):
            if index % 1000 == 0:
                self.stdout.write(f"{index}/{total} lignes traitées")
                self.stdout.flush()

            raw_id = first_value(row, ID_ALIASES)
            uai = first_value(row, UAI_ALIASES)
            if not raw_id or not uai:
                skipped += 1
                continue

            erp = self._find_erp(raw_id)
            if erp is None:
                not_found += 1
                not_found_ids.append(raw_id)
                continue

            nom = first_value(row, NAME_ALIASES)
            if not dry_run:
                erp.source = ExternalSource.SOURCE_ED_NAT
                erp.source_id = uai
                if nom:
                    erp.nom = nom
                erp.save()

            updated += 1

        if not_found_ids:
            shown = ", ".join(not_found_ids[:20])
            more = f" (+{len(not_found_ids) - 20} autres)" if len(not_found_ids) > 20 else ""
            self.stderr.write(self.style.WARNING(f"ERP introuvables : {shown}{more}"))

        prefix = "Simulation : " if dry_run else ""
        self.stdout.write(
            self.style.SUCCESS(
                f"{prefix}{updated} ERP mis à jour, {not_found} introuvable(s), {skipped} ligne(s) ignorée(s)."
            )
        )
