"""
Helpers to match the "Data ES" sport dataset with Acceslibre sport establishments,
category by category.

Unlike the name based matching of `matching_ednat` / `matching_es`, the matching here
relies on the Acceslibre activity, the geographic proximity and the address:

1. only the Acceslibre establishments of the activity of the category are candidates;
2. the candidate must be within `max_distance_m` meters of the Data ES installation;
3. the normalized addresses must be similar enough (`min_address_score`).

This module only depends on the standard library, so that it can be used by the
`matching_es_sports` management command (database or public API candidates) as well as
by standalone offline scripts.
"""

import csv
import io
import json
import math
import re
import unicodedata
import urllib.parse
import urllib.request
from collections import defaultdict
from difflib import SequenceMatcher

DATA_ES_EXPORT_URL = "https://equipements.sports.gouv.fr/api/explore/v2.1/catalog/datasets/data-es/exports/csv"
DEFAULT_API_BASE_URL = "https://acceslibre.info"

#: One entry per requested category: the Data ES filter and the Acceslibre activity
#: candidates are restricted to.
CATEGORIES = {
    "piscines": {
        "label": "Piscines",
        "activity": "Piscine, centre aquatique",
        "activity_slug": "piscine",
        "where": 'inst_part_type like "%Piscine%"',
    },
    "patinoires": {
        "label": "Patinoires",
        "activity": "Patinoire",
        "activity_slug": "patinoire",
        "where": 'inst_part_type like "%Patinoire%"',
    },
    "boulodromes": {
        "label": "Boulodromes",
        "activity": "Boulodrome",
        "activity_slug": "boulodrome",
        "where": 'equip_type_famille = "Boulodrome"',
    },
    "centres-equestres": {
        "label": "Centres équestres",
        "activity": "Centre équestre",
        "activity_slug": "centre-equestre",
        # "Hippodrome" is also an "Equipement équestre" but is not a riding centre.
        "where": 'equip_type_famille = "Equipement équestre" and equip_type_name != "Hippodrome"',
    },
    "circuits": {
        "label": "Circuits sportifs deux roues / voiture",
        "activity": "Circuit sportif deux roues / voiture",
        "activity_slug": "circuit-sportif-deux-roues-voiture",
        "where": 'equip_type_famille = "Circuit/piste de sports mécaniques"',
    },
}

#: Equipment names worth keeping as the representative row of an installation.
PREFERRED_EQUIPMENT_WORDS = {
    "piscines": ("piscine", "bassin", "natation", "plongeon"),
    "patinoires": ("glace", "patinoire", "curling", "bobsleigh"),
}

MATCHING_COLUMNS = [
    "uuid_acceslibre",
    "nom_acceslibre",
    "adresse_acceslibre",
    "distance_m",
    "methode",
    "noms_acceslibre_potentiels",
]

METHOD_CONFIRMED = "activity_address_proximity"
METHOD_CANDIDATE = "activity_proximity_candidate"

#: Common French address abbreviations, expanded before comparing two addresses.
ADDRESS_ABBREVIATIONS = {
    "av": "avenue",
    "ave": "avenue",
    "bd": "boulevard",
    "bld": "boulevard",
    "blvd": "boulevard",
    "che": "chemin",
    "chem": "chemin",
    "cdt": "commandant",
    "dr": "docteur",
    "fbg": "faubourg",
    "fg": "faubourg",
    "gen": "general",
    "imp": "impasse",
    "mal": "marechal",
    "pl": "place",
    "pres": "president",
    "res": "residence",
    "rte": "route",
    "st": "saint",
    "ste": "sainte",
    "all": "allee",
}


def normalize(value):
    """Lowercase, strip the accents and the punctuation, so that two strings can be compared."""
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def normalize_street(address, commune=None):
    """Street part of an address, without its postal code and its commune."""
    address = str(address or "")
    address = re.sub(r"\b\d{5}\b", " ", address)
    if commune:
        address = re.sub(r"{}\s*$".format(re.escape(str(commune))), " ", address, flags=re.IGNORECASE)
    tokens = normalize(address).split()
    return " ".join(ADDRESS_ABBREVIATIONS.get(token, token) for token in tokens)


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


def _ratio(first, second):
    return int(100 * SequenceMatcher(None, first, second).ratio())


def address_similarity(first, second):
    """Token set ratio of two normalized addresses, between 0 and 100."""
    if not first or not second:
        return 0
    if first == second:
        return 100
    tokens1, tokens2 = set(first.split()), set(second.split())
    intersection = tokens1.intersection(tokens2)
    diff1to2 = tokens1.difference(tokens2)
    diff2to1 = tokens2.difference(tokens1)
    common = " ".join(sorted(intersection))
    combined1 = (common + " " + " ".join(sorted(diff1to2))).strip()
    combined2 = (common + " " + " ".join(sorted(diff2to1))).strip()
    return max(_ratio(common, combined1), _ratio(common, combined2), _ratio(combined1, combined2))


def row_matches_category(row, category):
    """Tell whether a Data ES equipment row belongs to the given category."""
    if category == "piscines":
        return "piscine" in normalize(row.get("inst_part_type"))
    if category == "patinoires":
        return "patinoire" in normalize(row.get("inst_part_type"))
    family = normalize(row.get("equip_type_famille"))
    if category == "boulodromes":
        return family == "boulodrome"
    if category == "centres-equestres":
        return family == "equipement equestre" and normalize(row.get("equip_type_name")) != "hippodrome"
    if category == "circuits":
        return family == "circuit piste de sports mecaniques"
    raise ValueError("Unknown category: {}".format(category))


def download_data_es(where, timeout=300):
    """Download the Data ES export, keeping only the rows matching `where`."""
    url = "{}?{}".format(
        DATA_ES_EXPORT_URL,
        urllib.parse.urlencode({"where": where, "delimiter": ";"}),
    )
    request = urllib.request.Request(url, headers={"User-Agent": "acceslibre-matching/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        content = response.read().decode("utf-8-sig", "replace")
    if "equip_numero" not in content[:2000]:
        raise ValueError("Unexpected Data ES answer ({} bytes): {}".format(len(content), content[:300]))
    return content


def read_data_es(content):
    """Read the Data ES rows, one row per sport facility."""
    reader = csv.DictReader(io.StringIO(content), delimiter=";")
    return list(reader), list(reader.fieldnames or [])


def is_preferred_equipment(category, row):
    words = PREFERRED_EQUIPMENT_WORDS.get(category)
    if not words:
        return False
    name = normalize(row.get("equip_type_name"))
    return any(word in name for word in words)


def build_installations(rows, category=None):
    """Group the sport facilities by installation, the place that carries the address.

    The address is held by the installation (`inst_adresse`, `inst_cp`, `new_name`),
    the coordinates by the equipment (`equip_x`, `equip_y`).
    """
    installations = {}
    for row in rows:
        number = row.get("inst_numero")
        if not number:
            continue
        installation = installations.setdefault(
            number,
            {
                "inst_numero": number,
                "nom": row.get("inst_nom") or "",
                "adresse": row.get("inst_adresse") or "",
                "code_postal": format_postal_code(row.get("inst_cp")),
                "commune": row.get("new_name") or "",
                "street": normalize_street(row.get("inst_adresse"), row.get("new_name")),
                "lon": None,
                "lat": None,
                "row": row,
                "preferred_row": None,
            },
        )
        if installation["lon"] is None and row.get("equip_x"):
            try:
                installation["lon"] = float(row["equip_x"])
            except (TypeError, ValueError):
                pass
        if installation["lat"] is None and row.get("equip_y"):
            try:
                installation["lat"] = float(row["equip_y"])
            except (TypeError, ValueError):
                pass
        if category and is_preferred_equipment(category, row) and installation["preferred_row"] is None:
            installation["preferred_row"] = row
    for installation in installations.values():
        if installation["preferred_row"] is not None:
            installation["row"] = installation["preferred_row"]
    return installations


def make_candidate(uuid, nom, adresse, commune="", lon=None, lat=None, code_postal=None):
    """Normalize an Acceslibre establishment for the matching."""
    return {
        "uuid": str(uuid) if uuid else None,
        "nom": nom or "",
        "adresse": adresse or "",
        "commune": commune or "",
        "code_postal": format_postal_code(code_postal or extract_postal_code(adresse)),
        "street": normalize_street(adresse, commune),
        "lon": lon,
        "lat": lat,
    }


def fetch_erps_from_api(activity_slug, base_url=DEFAULT_API_BASE_URL, timeout=120, page_size=100):
    """Read the Acceslibre establishments of an activity from the public geoJSON feed."""
    url = "{}/search/erps/".format(base_url.rstrip("/"))
    params = {"activite": activity_slug, "page_size": page_size}
    candidates = []
    while url:
        full_url = url + ("?" + urllib.parse.urlencode(params) if params else "")
        request = urllib.request.Request(full_url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
        for feature in payload.get("features", []):
            properties = feature.get("properties", {})
            coordinates = (feature.get("geometry") or {}).get("coordinates") or [None, None]
            candidates.append(
                make_candidate(
                    uuid=properties.get("uuid"),
                    nom=properties.get("nom"),
                    adresse=properties.get("adresse"),
                    commune=properties.get("commune"),
                    lon=coordinates[0],
                    lat=coordinates[1],
                )
            )
        url = payload.get("next")
        params = None
    return candidates


def match_installations(
    installations,
    candidates,
    max_distance_m=100,
    min_address_score=90,
    check_distance=True,
):
    """Match installations and candidates on activity (already filtered), address and proximity.

    Returns three lists: confirmed matches, proximity candidates (within the radius but
    whose address is not similar enough) and installations without any candidate nearby.

    When `check_distance` is False, the latitude/longitude proximity check is skipped and
    only the address similarity is used. The distance, when known, is still reported but
    never used to accept or reject a match.
    """
    candidates_by_postal_code = defaultdict(list)
    for candidate in candidates:
        candidates_by_postal_code[candidate["code_postal"]].append(candidate)

    confirmed = []
    candidate_rows = []
    not_found = []
    for installation in installations.values():
        postal_code = installation["code_postal"]
        # A 100m match almost always shares the postal code; fall back to every candidate
        # when the installation has no postal code.
        pool = candidates_by_postal_code.get(postal_code, []) if postal_code else candidates
        best = None
        best_score = None
        best_distance_rank = None
        nearby = []
        for candidate in pool:
            distance = distance_m(
                installation["lon"],
                installation["lat"],
                candidate["lon"],
                candidate["lat"],
            )
            if check_distance and (distance is None or distance > max_distance_m):
                continue
            score = address_similarity(installation["street"], candidate["street"])
            nearby.append({"candidate": candidate, "distance": distance, "score": score})
            if score < min_address_score:
                continue
            distance_rank = distance if distance is not None else float("inf")
            if best is None or (score, -distance_rank) > (best_score, -best_distance_rank):
                best = {"candidate": candidate, "distance": distance, "score": score}
                best_score = score
                best_distance_rank = distance_rank
        if best is not None:
            confirmed.append({"installation": installation, **best})
        elif nearby:
            nearby.sort(key=lambda item: item["distance"] if item["distance"] is not None else float("inf"))
            candidate_rows.append({"installation": installation, "nearby": nearby})
        else:
            not_found.append(installation)
    return confirmed, candidate_rows, not_found


def format_candidate(item):
    """A proximity candidate with its address and distance, as written in the output CSV."""
    candidate = item["candidate"]
    address = " — {}".format(candidate["adresse"]) if candidate["adresse"] else ""
    if item["distance"] is None:
        return "{} — distance inconnue{}".format(candidate["nom"], address)
    return "{} — {} m{}".format(candidate["nom"], int(round(item["distance"])), address)


def write_matching_csv(
    path,
    fieldnames,
    confirmed,
    candidate_rows,
    not_found,
    include_not_found=False,
):
    """Write the matched rows, keeping the Data ES columns and appending the matching ones."""
    written = 0
    with open(path, "w+", newline="", encoding="utf-8") as outfile:
        writer = csv.DictWriter(outfile, fieldnames=list(fieldnames) + MATCHING_COLUMNS, extrasaction="ignore")
        writer.writeheader()

        for match in confirmed:
            row = dict(match["installation"]["row"])
            candidate = match["candidate"]
            row["uuid_acceslibre"] = candidate["uuid"]
            row["nom_acceslibre"] = candidate["nom"]
            row["adresse_acceslibre"] = candidate["adresse"]
            row["distance_m"] = int(round(match["distance"])) if match["distance"] is not None else ""
            row["methode"] = METHOD_CONFIRMED
            writer.writerow(row)
            written += 1

        for item in candidate_rows:
            row = dict(item["installation"]["row"])
            closest_distance = item["nearby"][0]["distance"]
            row["distance_m"] = int(round(closest_distance)) if closest_distance is not None else ""
            row["methode"] = METHOD_CANDIDATE
            row["noms_acceslibre_potentiels"] = " / ".join(format_candidate(nearby) for nearby in item["nearby"])
            writer.writerow(row)
            written += 1

        if include_not_found:
            for installation in not_found:
                row = dict(installation["row"])
                row["methode"] = ""
                writer.writerow(row)
                written += 1
    return written
