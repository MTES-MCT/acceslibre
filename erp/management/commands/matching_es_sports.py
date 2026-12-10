"""
Management command to match specific sport categories of the "Data ES" dataset with
the Acceslibre sport establishments, using the activity, the address and a geographic
proximity of 100 meters by default.

Categories and filters:
  - piscines: `inst_part_type` contains "Piscine";
  - patinoires: `inst_part_type` contains "Patinoire";
  - boulodromes: `equip_type_famille` = "Boulodrome";
  - centres-equestres: `equip_type_famille` = "Equipement équestre" but
    `equip_type_name` != "Hippodrome";
  - circuits: `equip_type_famille` = "Circuit/piste de sports mécaniques".

Each category is matched separately against the corresponding Acceslibre activity, and
written to its own CSV file (`es_<category>_acceslibre_matching.csv` by default).
Confirmed matches require the candidate to be within `--max-distance-m` meters AND the
addresses to be similar enough (`--min-address-score`). Establishments within the radius
but with a different address are written as proximity candidates for a manual check.

`--no-distance-check` temporarily disables the latitude/longitude proximity check: the
match then relies on the postal code and the address similarity only, which is useful
when the coordinates are missing or unreliable.

As in `matching_es`, the Acceslibre establishments come either from the local database
(default) or from the public geoJSON feed of the Acceslibre website (`--erp-source api`),
which allows the command to run without a database.
"""

import os

from django.core.management.base import BaseCommand, CommandError

from erp.provider.data_es_sports import (
    CATEGORIES,
    DEFAULT_API_BASE_URL,
    METHOD_CANDIDATE,
    METHOD_CONFIRMED,
    build_installations,
    download_data_es,
    fetch_erps_from_api,
    format_postal_code,
    make_candidate,
    match_installations,
    read_data_es,
    row_matches_category,
    write_matching_csv,
)


def format_int(number):
    """Integer with thousand separators, French style."""
    return "{:,}".format(int(number)).replace(",", " ")


def format_percent(count, total):
    """Percentage of a total, with a French decimal comma."""
    if not total:
        return "0,0 %"
    return "{:.1f} %".format(100.0 * count / total).replace(".", ",")


class Command(BaseCommand):
    help = "Match the Data ES sport categories with the Acceslibre establishments (activity, address, 100m)"

    def add_arguments(self, parser):
        parser.add_argument(
            "input_file",
            type=str,
            nargs="?",
            default=None,
            help="Path to a Data ES CSV export with the API field names (downloaded from the API when omitted)",
        )
        parser.add_argument(
            "--category",
            type=str,
            default="all",
            help="Comma separated list of categories to match among: {} (default: all)".format(", ".join(CATEGORIES)),
        )
        parser.add_argument(
            "--output-dir",
            type=str,
            default=".",
            help="Directory of the output CSV files (default: current directory)",
        )
        parser.add_argument(
            "--output-file",
            type=str,
            default=None,
            help="Output CSV file, only allowed when a single category is matched",
        )
        parser.add_argument(
            "--erp-source",
            type=str,
            default="db",
            choices=["db", "api"],
            help="'db' reads the local database, 'api' reads the public geoJSON feed of the Acceslibre website",
        )
        parser.add_argument(
            "--api-base-url",
            type=str,
            default=DEFAULT_API_BASE_URL,
            help="Base URL of the Acceslibre website, when --erp-source is 'api'",
        )
        parser.add_argument(
            "--max-distance-m",
            type=float,
            default=100,
            help="Max distance between the installations for a match (m)",
        )
        parser.add_argument(
            "--min-address-score",
            type=float,
            default=90,
            help="Min similarity score of the addresses for a match (0-100, 100 = strict equality)",
        )
        parser.add_argument(
            "--no-distance-check",
            action="store_true",
            help="Temporarily disable the latitude/longitude proximity check: match on postcode and address only",
        )
        parser.add_argument(
            "--include-not-found",
            action="store_true",
            help="Also write the installations without any match (skipped by default)",
        )
        parser.add_argument(
            "--timeout",
            type=float,
            default=300,
            help="Timeout of the Data ES and Acceslibre downloads (s)",
        )

    # -- Acceslibre ----------------------------------------------------------------

    def fetch_candidates_from_db(self, activity):
        """Read the Acceslibre establishments of an activity from the local database."""
        from erp.models import Erp

        candidates = []
        queryset = Erp.objects.published().filter(activite__nom__iexact=activity)
        for erp in queryset:
            geom = erp.geom
            candidates.append(
                make_candidate(
                    uuid=erp.uuid,
                    nom=erp.nom,
                    adresse=erp.adresse,
                    commune=erp.commune,
                    lon=geom.x if geom else None,
                    lat=geom.y if geom else None,
                    code_postal=format_postal_code(erp.code_postal),
                )
            )
        self.stdout.write("  {} ERP publiés « {} » retenus (base locale)".format(format_int(len(candidates)), activity))
        return candidates

    def fetch_candidates_from_api(self, activity_slug, base_url, timeout):
        self.stdout.write("  récupération des ERP « {} » depuis {}/search/erps/".format(activity_slug, base_url))
        candidates = fetch_erps_from_api(activity_slug, base_url=base_url, timeout=timeout)
        self.stdout.write("  {} ERP retenus (API publique)".format(format_int(len(candidates))))
        return candidates

    # -- Command -------------------------------------------------------------------

    def handle(self, *args, **options):
        # A broken shell line-continuation (`\` followed by spaces) can pass a whitespace-only
        # positional; treat it as "no input file" instead of a non-existent path.
        options["input_file"] = (options["input_file"] or "").strip() or None
        if options["category"].strip().lower() == "all":
            categories = list(CATEGORIES)
        else:
            categories = [category.strip() for category in options["category"].split(",") if category.strip()]
        unknown = [category for category in categories if category not in CATEGORIES]
        if unknown:
            raise CommandError(
                "Unknown category: {}. Expected one of: {}.".format(", ".join(unknown), ", ".join(CATEGORIES))
            )
        if options["output_file"] and len(categories) != 1:
            raise CommandError("--output-file can only be used when a single category is matched.")
        if not 0 <= options["min_address_score"] <= 100:
            raise CommandError("--min-address-score must be between 0 and 100.")

        self.stdout.write("Configuration")
        self.stdout.write("  catégories : {}".format(", ".join(categories)))
        self.stdout.write("  source Acceslibre : {}".format(options["erp_source"]))
        self.stdout.write(
            "  distance max : {} m | score d'adresse minimum : {}".format(
                options["max_distance_m"], options["min_address_score"]
            )
        )
        self.stdout.write(
            "  contrôle distance : {}".format(
                "DÉSACTIVÉ (matching par code postal + adresse uniquement)"
                if options["no_distance_check"]
                else "activé"
            )
        )
        if not options["input_file"]:
            self.stdout.write("  source Data ES : API (téléchargement par catégorie)")
        self.stdout.write("")

        input_content = None
        if options["input_file"]:
            if not os.path.exists(options["input_file"]):
                raise CommandError("Data ES file not found: {}".format(options["input_file"]))
            with open(options["input_file"], "r", encoding="utf-8-sig") as infile:
                input_content = infile.read()
            if "equip_numero" not in input_content[:2000]:
                raise CommandError(
                    "This file does not look like a Data ES export with the API field names "
                    "(no equip_numero column): {}".format(options["input_file"])
                )
            self.stdout.write("  source Data ES : fichier {}".format(os.path.abspath(options["input_file"])))
            self.stdout.write("")

        summaries = []
        for category in categories:
            spec = CATEGORIES[category]
            self.stdout.write("=" * 74)
            self.stdout.write("{} — {}".format(spec["label"], category))
            self.stdout.write("=" * 74)

            self.stdout.write("1. Source Data ES")
            if input_content is not None:
                rows, fieldnames = read_data_es(input_content)
                rows = [row for row in rows if row_matches_category(row, category)]
            else:
                content = download_data_es(spec["where"], timeout=options["timeout"])
                rows, fieldnames = read_data_es(content)
            self.stdout.write("  {} équipements lus pour « {} »".format(format_int(len(rows)), spec["label"]))
            if not rows:
                raise CommandError(
                    "No sport facility found for category « {} » in the Data ES source.".format(spec["label"])
                )
            installations = build_installations(rows, category)
            self.stdout.write("  {} installations distinctes".format(format_int(len(installations))))
            self.stdout.write("")

            self.stdout.write("2. Référentiel Acceslibre")
            if options["erp_source"] == "api":
                candidates = self.fetch_candidates_from_api(
                    spec["activity_slug"], options["api_base_url"], options["timeout"]
                )
            else:
                candidates = self.fetch_candidates_from_db(spec["activity"])
            self.stdout.write("")

            self.stdout.write("3. Matching")
            confirmed, candidate_rows, not_found = match_installations(
                installations,
                candidates,
                max_distance_m=options["max_distance_m"],
                min_address_score=options["min_address_score"],
                check_distance=not options["no_distance_check"],
            )

            if options["output_file"]:
                output_file = options["output_file"]
            else:
                output_file = os.path.join(options["output_dir"], "es_{}_acceslibre_matching.csv".format(category))
            written = write_matching_csv(
                output_file,
                fieldnames,
                confirmed,
                candidate_rows,
                not_found,
                include_not_found=options["include_not_found"],
            )

            total = len(installations)
            self.stdout.write("")
            self.stdout.write("SYNTHÈSE — {}".format(spec["label"]))
            self.stdout.write("Installations analysées ............... {}".format(format_int(total)))
            self.stdout.write(
                "Correspondances confirmées ............. {:>6}  ({})".format(
                    format_int(len(confirmed)), format_percent(len(confirmed), total)
                )
            )
            self.stdout.write(
                "Candidats de proximité (à vérifier) ... {:>6}  ({})".format(
                    format_int(len(candidate_rows)), format_percent(len(candidate_rows), total)
                )
            )
            self.stdout.write(
                "Sans correspondance ................... {:>6}  ({})".format(
                    format_int(len(not_found)), format_percent(len(not_found), total)
                )
            )
            self.stdout.write(
                "Fichier écrit : {} ({} lignes)".format(os.path.abspath(output_file), format_int(written))
            )
            self.stdout.write("")
            summaries.append(
                {
                    "label": spec["label"],
                    "installations": total,
                    "confirmed": len(confirmed),
                    "candidates": len(candidate_rows),
                    "not_found": len(not_found),
                    "file": output_file,
                }
            )

        self.stdout.write("=" * 74)
        self.stdout.write("RÉCAPITULATIF")
        self.stdout.write("=" * 74)
        self.stdout.write(
            "{:<42} {:>7} {:>7} {:>7} {:>7}".format("Catégorie", "Instal.", "Confirm.", "Candid.", "Sans")
        )
        for summary in summaries:
            self.stdout.write(
                "{:<42} {:>7} {:>7} {:>7} {:>7}".format(
                    summary["label"][:42],
                    format_int(summary["installations"]),
                    format_int(summary["confirmed"]),
                    format_int(summary["candidates"]),
                    format_int(summary["not_found"]),
                )
            )
        self.stdout.write("=" * 74)
        self.stdout.write(
            "Méthodes : {} (confirmé), {} (candidat de proximité)".format(METHOD_CONFIRMED, METHOD_CANDIDATE)
        )
