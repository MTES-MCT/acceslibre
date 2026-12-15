"""
Import EdNat establishments (``ednat_2.csv``) as Acceslibre ERPs.

The import relies on :class:`erp.imports.serializers.ErpImportSerializer` to
create new ERPs and on a direct update for ERPs already linked to a UAI.

The serializer's usual duplicate detection (activity/address, name/75m) is
disabled because duplicates were handled upstream. Only the UAI lookup makes
the command idempotent/replayable.

For each row:
- the ERP is looked up by its ``uai`` (source ``ed_nat``); if found, it is
  updated (name, address, activity, sources);
- otherwise a new ERP is created through the import serializer (without the
  usual duplicate check);
- the address is geocoded from ``Adresse`` + ``commune`` (BAN) to obtain the
  postal code, INSEE code, number/street and geometry (the number/street split
  comes from the BAN result);
- the ``uai`` is stored as an ``ed_nat`` source and the first RNB id (if any)
  as an ``rnb`` source.
"""

import ast
import csv
import re
from pathlib import Path

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from rest_framework.exceptions import ValidationError

from erp.imports.serializers import ErpImportSerializer
from erp.models import Accessibilite, Activite, Erp, ExternalSource
from erp.provider.geocoder import geocode


SOURCE_ED_NAT = ExternalSource.SOURCE_ED_NAT
SOURCE_RNB = ExternalSource.SOURCE_RNB
MINIMAL_ACCESSIBILITE = {"entree_porte_presence": True}

REQUIRED_COLUMNS = (
    ("uai", "uai"),
    ("appellation_officielle", "appellation_officielle"),
    ("adresse", "Adresse"),
    ("commune", "commune"),
    ("nature", "nature"),
)


def normalize_header(value):
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def clean(value):
    return " ".join(str(value or "").replace("\n", " ").split())


def parse_rnb_ids(value):
    if not value or not value.strip():
        return []

    try:
        ids = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return []

    if not isinstance(ids, (list, tuple)):
        return []

    return [str(rnb_id).strip() for rnb_id in ids if str(rnb_id).strip()]


class Command(BaseCommand):
    help = (
        "Import des établissements Éducation nationale (ednat_2.csv) via le "
        "serializer d'import : source ed_nat (UAI), source rnb, nom officiel et adresse BAN."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "input_file",
            nargs="?",
            default="ednat_2.csv",
            help="Chemin du fichier CSV (par défaut : ednat_2.csv)",
        )
        parser.add_argument(
            "--delimiter",
            default=None,
            help="Séparateur CSV. Détecté automatiquement s'il n'est pas fourni.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Ne traiter que les N premières lignes (utile pour tester).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Géocode et valide sans écrire en base.",
        )

    def _detect_delimiter(self, first_line):
        return ";" if first_line.count(";") > first_line.count(",") else ","

    def _read_rows(self, path, delimiter, limit=None):
        with path.open("r", encoding="utf-8-sig", newline="") as csvfile:
            if delimiter is None:
                delimiter = self._detect_delimiter(csvfile.readline())
                csvfile.seek(0)

            reader = csv.DictReader(csvfile, delimiter=delimiter)
            rows = []
            for index, row in enumerate(reader):
                if limit is not None and index >= limit:
                    break
                rows.append({normalize_header(key): clean(value) for key, value in row.items() if key is not None})
        return rows

    def _check_columns(self, rows):
        available = set(rows[0].keys())
        for column, label in REQUIRED_COLUMNS:
            if column not in available:
                raise CommandError(f"Colonne manquante dans le fichier : {label}")

    def _geocode(self, adresse, commune):
        address = ", ".join(part for part in (adresse, commune) if part)
        try:
            geo = geocode(address)
        except Exception as err:
            self.stderr.write(self.style.WARNING(f"Géocodage impossible : {address} ({err})"))
            return None
        if not geo or not geo.get("code_postal") or not geo.get("geom"):
            return None
        return geo

    def _resolve_activite(self, nature):
        return Activite.objects.filter(nom__iexact=nature).first()

    def _build_address_data(self, geo, commune, adresse):
        voie = geo.get("voie")
        lieu_dit = geo.get("lieu_dit")
        if not voie and not lieu_dit:
            voie = adresse

        return {
            "commune": commune,
            "numero": geo.get("numero"),
            "voie": voie,
            "lieu_dit": lieu_dit,
            "code_postal": geo["code_postal"],
            "code_insee": geo.get("code_insee"),
            "geoloc_provider": geo.get("provider"),
            "ban_id": geo.get("ban_id"),
        }

    def _update_existing(self, erp, nom, uai, activite, geo, commune, adresse, rnb_id):
        erp.source = SOURCE_ED_NAT
        erp.source_id = uai
        erp.activite = activite
        if nom:
            erp.nom = nom

        if geo:
            for field, value in self._build_address_data(geo, commune, adresse).items():
                setattr(erp, field, value)
            erp.geom = geo.get("geom")

        erp.save()

        if not erp.has_accessibilite():
            Accessibilite.objects.create(erp=erp, **MINIMAL_ACCESSIBILITE)

        if rnb_id:
            ExternalSource.objects.update_or_create(
                erp=erp,
                source=SOURCE_RNB,
                defaults={"source_id": rnb_id},
            )

    def _create_erp(self, nom, uai, activite, geo, commune, adresse, rnb_id):
        geom = geo["geom"]
        data = {
            "nom": nom,
            "activite": activite.nom,
            "latitude": geom.y,
            "longitude": geom.x,
            "source": SOURCE_ED_NAT,
            "source_id": uai,
            "sources": [{"source": SOURCE_ED_NAT, "source_id": uai}],
            "accessibilite": dict(MINIMAL_ACCESSIBILITE),
            **self._build_address_data(geo, commune, adresse),
        }
        if rnb_id:
            data["sources"].append({"source": SOURCE_RNB, "source_id": rnb_id})

        serializer = ErpImportSerializer(
            data=data,
            ensure_no_duplicate=False,
            skip_geocoding=True,
        )
        serializer.is_valid(raise_exception=True)
        return serializer.save()

    def handle(self, *args, **options):
        path = Path(options["input_file"])
        if not path.exists():
            raise CommandError(f"Fichier introuvable : {path}")

        dry_run = options["dry_run"]
        rows = self._read_rows(path, options["delimiter"], options["limit"])
        if not rows:
            self.stdout.write(self.style.WARNING("Aucune ligne à traiter."))
            return

        self._check_columns(rows)

        total = len(rows)
        created = 0
        updated = 0
        skipped = 0
        errors = 0
        ignored_rnb = 0

        self.stdout.write(f"{total} ligne(s) lue(s) depuis {path}")

        for index, row in enumerate(rows, start=1):
            if index % 100 == 0:
                self.stdout.write(f"{index}/{total} lignes traitées")
                self.stdout.flush()

            uai = row["uai"]
            nom = row["appellation_officielle"]
            adresse = row["adresse"]
            commune = row["commune"]
            nature = row["nature"]

            if not uai or not adresse or not commune or not nature:
                skipped += 1
                continue

            activite = self._resolve_activite(nature)
            if not activite:
                self.stderr.write(self.style.WARNING(f"Activité inconnue : {nature!r} (UAI {uai})"))
                errors += 1
                continue

            existing = Erp.objects.find_by_source_id(SOURCE_ED_NAT, uai).first()
            if not existing and not nom:
                skipped += 1
                continue

            rnb_ids = parse_rnb_ids(row.get("identitiants_rnb"))
            if len(rnb_ids) > 1:
                ignored_rnb += len(rnb_ids) - 1
            rnb_id = rnb_ids[0] if rnb_ids else None

            geo = self._geocode(adresse, commune)

            if existing:
                if dry_run:
                    updated += 1
                    continue
                try:
                    with transaction.atomic():
                        self._update_existing(existing, nom, uai, activite, geo, commune, adresse, rnb_id)
                    updated += 1
                except (IntegrityError, ValidationError, DjangoValidationError) as err:
                    self.stderr.write(self.style.ERROR(f"Erreur mise à jour UAI {uai} : {err}"))
                    errors += 1
                continue

            if not geo or not geo.get("code_postal"):
                self.stderr.write(
                    self.style.WARNING(f"Adresse non localisable, ligne ignorée (UAI {uai}) : {adresse}, {commune}")
                )
                skipped += 1
                continue

            if dry_run:
                created += 1
                continue

            try:
                with transaction.atomic():
                    self._create_erp(nom, uai, activite, geo, commune, adresse, rnb_id)
                created += 1
            except (IntegrityError, ValidationError, DjangoValidationError) as err:
                self.stderr.write(self.style.ERROR(f"Erreur création UAI {uai} : {err}"))
                errors += 1

        prefix = "Simulation : " if dry_run else ""
        self.stdout.write(
            self.style.SUCCESS(
                f"{prefix}{created} créé(s), {updated} mis à jour, {skipped} ignoré(s), {errors} erreur(s)."
            )
        )
        if ignored_rnb:
            self.stdout.write(
                self.style.WARNING(
                    f"{ignored_rnb} identifiant(s) RNB supplémentaire(s) non stocké(s) (une seule source rnb par ERP)."
                )
            )
