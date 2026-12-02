"""
Management command to match the gymnases of the "Data ES" dataset with the Acceslibre
sport establishments ("Gymnase", "Complexe sportif", "Salle multisports", "Club de
sport", "Equipement sportif" and "Sports et loisirs" by default).

"Data ES" is the "Recensement des équipements sportifs, espaces et sites de pratiques"
dataset published by the Ministère chargé des Sports on data.gouv.fr
(https://www.data.gouv.fr/datasets/recensement-des-equipements-sportifs-espaces-et-sites-de-pratiques).
An "installation" is a place, with an address, holding one or several sport facilities;
the installations attached to a school carry the UAI of that school, which is how the
Education nationale ones are told apart.

The output file keeps the columns of the Data ES source and adds the five columns of
`matching_ednat`: `uuid_acceslibre`, `nom_acceslibre`, `adresse_acceslibre`, `methode`
and `noms_acceslibre_potentiels`. Only the matched rows are written, as in `matching_ednat`.
The `noms_acceslibre_potentiels` column lists "name — address" for the proximity candidates.

The matching methods are the ones of `matching_ednat`:
  1. the name and the postal code, the commune and the distance discarding the false
     positives;
  2. the RNB identifier, when the establishment has a "rnb" source;
  3. the geographic proximity, which only yields candidates to be checked by hand.

The Acceslibre establishments come either from the local database (default) or from the
public geoJSON feed of the Acceslibre website (`--erp-source api`), which allows the
command to run without a database.
"""

import csv
import io
import math
import os
import re
import unicodedata
from collections import defaultdict

from django.core.management.base import BaseCommand, CommandError
from django.utils.text import slugify

DATA_ES_EXPORT_URL = "https://equipements.sports.gouv.fr/api/explore/v2.1/catalog/datasets/data-es/exports/csv"

#: The CNS type of the sport facility covering a "gymnase" (a multisport hall).
DEFAULT_DATA_ES_TYPE = "Salle multisports (gymnase)"

#: Acceslibre activities a Data ES "gymnase" can be filed under. Restricting the
#: matching to the sole "Gymnase" activity kept only about 900 candidate ERPs and
#: made the matches look artificially rare.
DEFAULT_ACTIVITIES = (
    "Gymnase",
    "Complexe sportif",
    "Salle multisports",
    "Club de sport",
    "Equipement sportif",
    "Sports et loisirs",
)

#: Words used by almost every gymnasium: they carry no information to match on.
GENERIC_WORDS = frozenset(
    [
        # usual words
        "a",
        "au",
        "aux",
        "avec",
        "ce",
        "ces",
        "dans",
        "de",
        "des",
        "du",
        "elle",
        "en",
        "et",
        "est",
        "il",
        "je",
        "la",
        "le",
        "les",
        "leur",
        "lui",
        "ma",
        "mais",
        "me",
        "meme",
        "mes",
        "moi",
        "mon",
        "ne",
        "nos",
        "notre",
        "nous",
        "on",
        "ou",
        "par",
        "pas",
        "pour",
        "qu",
        "que",
        "qui",
        "sa",
        "se",
        "ses",
        "son",
        "sur",
        "ta",
        "te",
        "tes",
        "toi",
        "ton",
        "tu",
        "un",
        "une",
        "vos",
        "votre",
        "vous",
        "y",
        # sport facility wording
        "complexe",
        "sportif",
        "sportive",
        "sportifs",
        "sportives",
        "halle",
        "gymnase",
        "gymnases",
        "multisports",
        "multisport",
        "omnisport",
        "omnisports",
        "salle",
        "salles",
        "sport",
        "sports",
        "sporting",
        "municipal",
        "municipale",
        # school wording
        "college",
        "lycee",
        "ecole",
        "maternelle",
        "elementaire",
        "primaire",
        "groupe",
        "scolaire",
        "ensemble",
        "cite",
        "site",
    ]
)

#: Columns added by the matching, the same as the ones of `matching_ednat`.
MATCHING_COLUMNS = [
    "uuid_acceslibre",
    "nom_acceslibre",
    "adresse_acceslibre",
    "methode",
    "noms_acceslibre_potentiels",
]

STATUS_MATCHED = "correspondance"
STATUS_CANDIDATE = "candidat_proximite"
STATUS_NOT_FOUND = "non trouve"

METHOD_NAME = "name_and_postal_code"
METHOD_RNB = "rnb_id"
METHOD_GEO = "activity_and_exact_location"


def normalize(value):
    """Lowercase, strip the accents and the punctuation, so that two names can be compared."""
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def extract_postal_code(address):
    """Postal code of an address, ie. the last 5 digits group of it."""
    codes = re.findall(r"\b(\d{5})\b", str(address or ""))
    return codes[-1] if codes else None


def format_postal_code(value):
    """Postal code on five digits, as some sources drop the leading zero."""
    value = str(value or "").strip()
    if len(value) == 4 and value.isdigit():
        return "0" + value
    return value


def is_distinctive_name(name):
    """Tell whether a name has a word that is not a generic sport facility word."""
    return any(token not in GENERIC_WORDS for token in normalize(name).split())


def matchable_names(installation):
    """Names to compare with an Acceslibre name.

    The installation name is always kept, for backward compatibility. The sport
    facility names are added only when they carry a distinctive word: generic
    ones ("Gymnase", "Salle multisports") would match almost any ERP of the town.
    """
    names = []
    if installation["inst_nom"]:
        names.append(installation["inst_nom"])
    names.extend(name for name in installation["equip_nom"] if name and is_distinctive_name(name))
    return names


def format_candidate(candidate):
    """An Acceslibre candidate with its address, as written in the output CSV."""
    if candidate["adresse"]:
        return "{} — {}".format(candidate["nom"], candidate["adresse"])
    return candidate["nom"]


def commune_key(value):
    """Commune name, without the "arrondissement" wording."""
    value = normalize(value)
    value = re.sub(r"\b(\d+eme?|\w+)\s+arrondissement\b", "", value)
    return value.strip()


def same_commune(name, other_name):
    """Tell whether two commune names designate the same place, None when unknown."""
    name, other_name = commune_key(name), commune_key(other_name)
    if not name or not other_name:
        return None
    if name == other_name:
        return True
    # "Marseille" and "Marseille 9e" designate the same city
    return name.split()[0] == other_name.split()[0]


def format_int(number):
    """Integer with thousand separators, French style."""
    return "{:,}".format(int(number)).replace(",", " ")


def format_percent(count, total):
    """Percentage of a total, with a French decimal comma."""
    if not total:
        return "0,0 %"
    return "{:.1f} %".format(100.0 * count / total).replace(".", ",")


def distance_m(lon1, lat1, lon2, lat2):
    """Great-circle distance between two points, in meters."""
    if None in (lon1, lat1, lon2, lat2):
        return None
    earth_radius_m = 6371000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = phi2 - phi1
    delta_lambda = math.radians(lon2 - lon1)
    a = math.sin(delta_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    return 2 * earth_radius_m * math.asin(math.sqrt(a))


class Command(BaseCommand):
    help = "Match the Data ES gymnases with the Acceslibre Gymnase establishments"

    def add_arguments(self, parser):
        parser.add_argument(
            "input_file",
            type=str,
            nargs="?",
            default=None,
            help="Path to the Data ES CSV export (downloaded from the API when omitted)",
        )
        parser.add_argument(
            "--output-file",
            type=str,
            default="es_acceslibre_matching.csv",
            help="Output CSV file",
        )
        parser.add_argument(
            "--activities",
            type=str,
            default=",".join(DEFAULT_ACTIVITIES),
            help="Comma separated list of the Acceslibre activities to match (default: {})".format(
                ", ".join(DEFAULT_ACTIVITIES)
            ),
        )
        parser.add_argument(
            "--data-es-types",
            type=str,
            default=DEFAULT_DATA_ES_TYPE,
            help="Comma separated list of the Data ES equipment types to match",
        )
        parser.add_argument(
            "--scope",
            type=str,
            default="uai",
            choices=["uai", "all"],
            help="'uai' keeps only the installations attached to a school (Education nationale), "
            "'all' keeps every gymnasium of the dataset",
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
            default="https://acceslibre.info",
            help="Base URL of the Acceslibre website, when --erp-source is 'api'",
        )
        parser.add_argument(
            "--max-radius-km",
            type=float,
            default=0.5,
            help="Max radius for the geographic matching (km)",
        )
        parser.add_argument(
            "--max-match-distance-m",
            type=float,
            default=1000,
            help="Max distance between two establishments for the name matching to be confirmed (m)",
        )
        parser.add_argument(
            "--min-score",
            type=float,
            default=85,
            help="Min similarity score of the names for the matching to be confirmed",
        )
        parser.add_argument(
            "--include-not-found",
            action="store_true",
            help="Also write the rows without any match (as in matching_ednat, they are skipped)",
        )

    # -- Data ES ------------------------------------------------------------------

    def download_data_es(self, data_es_types):
        """Download the Data ES export, keeping only the wanted sport facility types."""
        import requests

        where = " or ".join('equip_type_name = "{}"'.format(type_) for type_ in data_es_types)
        response = requests.get(
            DATA_ES_EXPORT_URL,
            params={"where": where, "delimiter": ";"},
            timeout=300,
        )
        response.raise_for_status()
        content = response.content.decode("utf-8-sig", "replace")
        if "equip_numero" not in content[:2000]:
            raise CommandError(
                "Unexpected Data ES answer ({} bytes, HTTP {}): {}".format(
                    len(response.content), response.status_code, content[:300]
                )
            )
        self.stdout.write(
            "  téléchargement OK : {} (HTTP {})".format(format_int(len(response.content)), response.status_code)
        )
        return content

    def read_data_es(self, input_file, data_es_types):
        """Read the Data ES rows, one row per sport facility."""
        if input_file:
            if not os.path.exists(input_file):
                raise CommandError(
                    "Data ES file not found: {}. Download it, or run the command without any "
                    "argument to fetch it from the API.".format(input_file)
                )
            with open(input_file, "r", encoding="utf-8-sig") as infile:
                content = infile.read()
            if "equip_numero" not in content[:2000]:
                raise CommandError(
                    "This file does not look like a Data ES export (no equip_numero column): {}".format(input_file)
                )
            self.stdout.write("  source : fichier {}".format(os.path.abspath(input_file)))
        else:
            self.stdout.write("  source : API Data ES (téléchargement en cours…)")
            content = self.download_data_es(data_es_types)
        reader = csv.DictReader(io.StringIO(content), delimiter=";")
        fieldnames = list(reader.fieldnames or [])
        rows = [row for row in reader if row.get("equip_type_name") in data_es_types]
        self.stdout.write(
            "  {} équipements « {} » lus dans la source".format(format_int(len(rows)), ", ".join(data_es_types))
        )
        if not rows:
            raise CommandError(
                "No sport facility of type « {} » found in the Data ES source.".format(", ".join(data_es_types))
            )
        return rows, fieldnames

    def build_installations(self, rows, scope):
        """Group the sport facilities by installation, the place that carries the address."""
        installations = {}
        for row in rows:
            number = row.get("inst_numero")
            if not number:
                continue
            installation = installations.setdefault(
                number,
                {
                    "inst_numero": number,
                    "inst_nom": row.get("inst_nom") or "",
                    "inst_adresse": row.get("inst_adresse") or "",
                    "inst_cp": format_postal_code(row.get("inst_cp")),
                    "new_name": row.get("new_name") or "",
                    "new_code": row.get("new_code") or "",
                    "inst_uai": (row.get("inst_uai") or "").strip(),
                    "aca_nom": row.get("aca_nom") or "",
                    "dep_nom": row.get("dep_nom") or "",
                    "reg_nom": row.get("reg_nom") or "",
                    "equip_nom": [],
                    "equip_x": None,
                    "equip_y": None,
                    "equip_rnb": [],
                    "row": row,
                },
            )
            if row.get("equip_nom"):
                installation["equip_nom"].append(row["equip_nom"])
            if installation["equip_x"] is None and row.get("equip_x"):
                installation["equip_x"] = float(row["equip_x"])
            if installation["equip_y"] is None and row.get("equip_y"):
                installation["equip_y"] = float(row["equip_y"])
            if row.get("equip_rnb"):
                installation["equip_rnb"].append(row["equip_rnb"])
        all_installations = len(installations)
        with_uai = len([i for i in installations.values() if i["inst_uai"]])
        if scope == "uai":
            installations = {number: i for number, i in installations.items() if i["inst_uai"]}
        self.stdout.write(
            "  {} installations distinctes retenues (sur {} au total, dont {} avec UAI)".format(
                format_int(len(installations)), format_int(all_installations), format_int(with_uai)
            )
        )
        return installations, all_installations, with_uai

    # -- Acceslibre ----------------------------------------------------------------

    def fetch_erp_candidates_from_db(self, activities):
        """Read the Acceslibre establishments from the local database."""
        from django.db.models import Q

        from erp.models import Erp

        erps = []
        activity_filter = Q()
        for activity in activities:
            activity_filter |= Q(activite__nom__iexact=activity)
        queryset = Erp.objects.published().filter(activity_filter).prefetch_related("sources")
        resolved = sorted(
            {(nom, slug) for nom, slug in queryset.values_list("activite__nom", "activite__slug").distinct()}
        )
        self.stdout.write(
            "  activités demandées : {} → résolues en base : {}".format(
                ", ".join(activities),
                ", ".join("{} (slug: {})".format(nom, slug) for nom, slug in resolved) or "aucune",
            )
        )
        for erp in queryset:
            geom = erp.geom
            erps.append(
                {
                    "uuid": str(erp.uuid),
                    "nom": erp.nom,
                    "adresse": erp.adresse,
                    "code_postal": format_postal_code(erp.code_postal),
                    "commune": erp.commune,
                    "lon": geom.x if geom else None,
                    "lat": geom.y if geom else None,
                    "rnb_ids": set(erp.sources.filter(source="rnb").values_list("source_id", flat=True)),
                }
            )
        self.stdout.write(
            "  {} ERP publiés « {} » retenus (base locale)".format(format_int(len(erps)), ", ".join(activities))
        )
        return erps

    def fetch_erp_candidates_from_api(self, activities, base_url):
        """Read the Acceslibre establishments from the public geoJSON feed of the website."""
        import requests

        erps = []
        for activite in activities:
            url = "{}/search/erps/".format(base_url.rstrip("/"))
            params = {"activite": slugify(activite), "page_size": 100}
            self.stdout.write("  activité : {} → slug utilisé par l'API : {}".format(activite, slugify(activite)))
            while url:
                response = requests.get(url, params=params, timeout=60)
                response.raise_for_status()
                payload = response.json()
                for feature in payload.get("features", []):
                    properties = feature.get("properties", {})
                    coordinates = (feature.get("geometry") or {}).get("coordinates") or [None, None]
                    erps.append(
                        {
                            "uuid": properties.get("uuid"),
                            "nom": properties.get("nom") or "",
                            "adresse": properties.get("adresse") or "",
                            "code_postal": format_postal_code(extract_postal_code(properties.get("adresse"))),
                            "commune": properties.get("commune") or "",
                            "lon": coordinates[0],
                            "lat": coordinates[1],
                            "rnb_ids": set(),
                        }
                    )
                url = payload.get("next")
                params = None
        self.stdout.write(
            "  {} ERP « {} » retenus (API {})".format(format_int(len(erps)), ", ".join(activities), base_url)
        )
        return erps

    # -- Matching -----------------------------------------------------------------

    def name_score(self, name, other_name):
        """Similarity score of two names, between 0 and 100."""
        from fuzzywuzzy_custom import fuzz

        name, other_name = normalize(name), normalize(other_name)
        if not name or not other_name:
            return 0
        return fuzz.token_set_ratio(name, other_name)

    def match_by_name(self, installation, candidates, min_score, max_distance_m):
        """Match an installation on its name and its postal code.

        The candidates sharing the postal code are compared on their names; the commune
        and the distance discard the false positives, eg. two "gymnase" of two different
        towns sharing the same name.
        """
        names = matchable_names(installation)
        if not names:
            return None
        code_postal = installation["inst_cp"]
        best = None
        for candidate in candidates:
            if code_postal and candidate["code_postal"] != code_postal:
                continue
            score = max(self.name_score(name, candidate["nom"]) for name in names)
            if score < min_score:
                continue
            distance = distance_m(
                installation["equip_x"],
                installation["equip_y"],
                candidate["lon"],
                candidate["lat"],
            )
            commune = same_commune(installation["new_name"], candidate["commune"])
            if commune is False and (distance is None or distance > max_distance_m):
                # another city, too far to be the same gymnasium
                continue
            if best is None or score > best["score"]:
                best = {"candidate": candidate, "score": score, "distance": distance}
        return best

    def match_by_rnb(self, installation, candidates):
        """Match an installation on the RNB identifier of its sport facilities."""
        rnb_ids = {rnb_id for rnb_id in installation["equip_rnb"] if rnb_id}
        if not rnb_ids:
            return None
        for candidate in candidates:
            if rnb_ids & candidate["rnb_ids"]:
                return {"candidate": candidate, "score": 100, "distance": None}
        return None

    def match_by_geo(self, installation, candidates, max_radius_km):
        """Closest Acceslibre establishments, when they are close enough to be candidates.

        All the establishments within the radius are returned, sorted by distance, so that
        the ones that did not win the name matching can be checked by hand too.
        """
        nearby = []
        for candidate in candidates:
            distance = distance_m(
                installation["equip_x"],
                installation["equip_y"],
                candidate["lon"],
                candidate["lat"],
            )
            if distance is None or distance > max_radius_km * 1000:
                continue
            nearby.append({"candidate": candidate, "score": None, "distance": distance})
        if not nearby:
            return None
        nearby.sort(key=lambda match: match["distance"])
        return {"candidate": nearby[0]["candidate"], "score": None, "distance": nearby[0]["distance"], "nearby": nearby}

    def handle(self, *args, **options):
        activities = [activity.strip() for activity in options["activities"].split(",") if activity.strip()]
        data_es_types = [type_.strip() for type_ in options["data_es_types"].split(",") if type_.strip()]
        min_score = options["min_score"]
        max_distance_m = options["max_match_distance_m"]
        max_radius_km = options["max_radius_km"]

        self.stdout.write("Configuration")
        self.stdout.write("  activités Acceslibre : {}".format(", ".join(activities)))
        self.stdout.write("  types d'équipement Data ES : {}".format(", ".join(data_es_types)))
        self.stdout.write("  périmètre Data ES : {}".format(options["scope"]))
        self.stdout.write("  source Acceslibre : {}".format(options["erp_source"]))
        self.stdout.write(
            "  score minimum : {} | distance max : {} m | rayon géo : {} km".format(
                min_score, max_distance_m, max_radius_km
            )
        )
        self.stdout.write("")

        self.stdout.write("1. Source Data ES")
        rows, fieldnames = self.read_data_es(options["input_file"], data_es_types)
        installations, all_installations, with_uai = self.build_installations(rows, options["scope"])
        self.stdout.write("")

        self.stdout.write("2. Référentiel Acceslibre")
        if options["erp_source"] == "api":
            candidates = self.fetch_erp_candidates_from_api(activities, options["api_base_url"])
        else:
            candidates = self.fetch_erp_candidates_from_db(activities)
        self.stdout.write("")

        self.stdout.write("3. Matching")
        candidates_by_postal_code = defaultdict(list)
        for candidate in candidates:
            candidates_by_postal_code[candidate["code_postal"]].append(candidate)

        counts = defaultdict(int)
        methods = defaultdict(int)
        candidate_samples = []
        rows_written = 0
        with open(options["output_file"], "w+", newline="", encoding="utf-8") as outfile:
            writer = csv.DictWriter(outfile, fieldnames=fieldnames + MATCHING_COLUMNS, extrasaction="ignore")
            writer.writeheader()
            for index, installation in enumerate(installations.values(), start=1):
                if index % 500 == 0:
                    self.stdout.write(
                        "  {}/{} installations — {} correspondance(s), {} candidat(s), {} non trouvé(s)".format(
                            format_int(index),
                            format_int(len(installations)),
                            format_int(counts[STATUS_MATCHED]),
                            format_int(counts[STATUS_CANDIDATE]),
                            format_int(counts[STATUS_NOT_FOUND]),
                        )
                    )
                # The row of the Data ES source is kept as is, the matching columns are added to it.
                row = dict(installation["row"])

                # Same strategies as the EdNat command, in the same order:
                # name and postal code, then RNB identifier, then geolocation.
                match = self.match_by_name(
                    installation,
                    candidates_by_postal_code.get(installation["inst_cp"], []),
                    min_score,
                    max_distance_m,
                )
                method = METHOD_NAME
                if match is None:
                    match = self.match_by_rnb(installation, candidates)
                    method = METHOD_RNB
                if match is None:
                    match = self.match_by_geo(installation, candidates, max_radius_km)
                    method = METHOD_GEO

                if match is None:
                    counts[STATUS_NOT_FOUND] += 1
                    if options["include_not_found"]:
                        row["methode"] = ""
                        writer.writerow(row)
                        rows_written += 1
                    continue

                candidate = match["candidate"]
                row["methode"] = method
                if method == METHOD_GEO:
                    # Only candidates: the establishment is not confirmed, so no uuid is written,
                    # as in matching_ednat.
                    counts[STATUS_CANDIDATE] += 1
                    methods[method] += 1
                    row["noms_acceslibre_potentiels"] = " / ".join(
                        format_candidate(item["candidate"]) for item in match.get("nearby", [])
                    )
                    candidate_samples.append(
                        {
                            "distance": match["distance"],
                            "inst": "{} — {}".format(installation["inst_nom"], installation["inst_adresse"]),
                            "erp": "{} — {}".format(candidate["nom"], candidate["adresse"]),
                        }
                    )
                    writer.writerow(row)
                    rows_written += 1
                    continue
                row["uuid_acceslibre"] = candidate["uuid"]
                row["nom_acceslibre"] = candidate["nom"]
                row["adresse_acceslibre"] = candidate["adresse"]
                counts[STATUS_MATCHED] += 1
                methods[method] += 1
                writer.writerow(row)
                rows_written += 1

        total = len(installations)
        matched = counts[STATUS_MATCHED]
        candidates_count = counts[STATUS_CANDIDATE]
        not_found = counts[STATUS_NOT_FOUND]

        self.stdout.write("")
        self.stdout.write("=" * 74)
        self.stdout.write("SYNTHÈSE")
        self.stdout.write("=" * 74)
        self.stdout.write("Installations Data ES analysées ........ {}".format(format_int(total)))
        self.stdout.write(
            "  périmètre « {} » — {} installations de gymnases au total, dont {} avec UAI".format(
                options["scope"], format_int(all_installations), format_int(with_uai)
            )
        )
        self.stdout.write("")
        self.stdout.write(
            "CORRESPONDANCES CONFIRMÉES .............. {:>6}  ({})".format(
                format_int(matched), format_percent(matched, total)
            )
        )
        self.stdout.write("  par nom + code postal ................ {:>6}".format(format_int(methods[METHOD_NAME])))
        self.stdout.write("  par identifiant RNB .................. {:>6}".format(format_int(methods[METHOD_RNB])))
        self.stdout.write(
            "CANDIDATS DE PROXIMITÉ (à vérifier) ... {:>6}  ({})".format(
                format_int(candidates_count), format_percent(candidates_count, total)
            )
        )
        self.stdout.write(
            "SANS CORRESPONDANCE .................... {:>6}  ({})".format(
                format_int(not_found), format_percent(not_found, total)
            )
        )
        self.stdout.write("")
        self.stdout.write(
            "Taux de correspondance : {}   |   correspondance + candidats : {}".format(
                format_percent(matched, total), format_percent(matched + candidates_count, total)
            )
        )
        if candidate_samples:
            self.stdout.write("")
            self.stdout.write(
                "Candidats de proximité les plus proches ({} sur {}) :".format(
                    min(10, candidates_count), candidates_count
                )
            )
            for sample in sorted(candidate_samples, key=lambda sample: sample["distance"] or 0)[:10]:
                self.stdout.write(
                    "  {:>5} m | Data ES : {} | Acceslibre : {}".format(
                        int(sample["distance"] or 0), sample["inst"], sample["erp"]
                    )
                )
        self.stdout.write("")
        self.stdout.write(
            "Fichier écrit : {} ({} lignes de données)".format(
                os.path.abspath(options["output_file"]), format_int(rows_written)
            )
        )
        self.stdout.write("  colonnes ajoutées : uuid_acceslibre, nom_acceslibre, adresse_acceslibre,")
        self.stdout.write("                      methode, noms_acceslibre_potentiels")
        self.stdout.write("=" * 74)
