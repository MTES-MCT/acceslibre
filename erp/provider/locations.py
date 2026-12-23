"""Search communes and départements in our own copy of the geo.api.gouv.fr referential.

The whole referential is fetched at once by `refresh()` and kept in the cache without expiration: a visitor never waits
for geo.api.gouv.fr, and an outage on their side only means that we keep serving the previous copy.

Communes are stored in one cache key per 2-letter word prefix, so that a search only reads a small part of them.
"""

import calendar
import re
from collections import defaultdict
from itertools import islice

import requests
from django.core.cache import cache

from core.lib.text import remove_accents

COMMUNES_URL = "https://geo.api.gouv.fr/communes?fields=nom,code,codeDepartement,codesPostaux,centre,population"
DEPARTEMENTS_URL = "https://geo.api.gouv.fr/departements?fields=nom,code"
TIMEOUT = 120  # seconds, the API can be very slow

# Below these numbers the response is considered as truncated, and the previous copy is kept.
MIN_COMMUNES = 30_000
MIN_DEPARTEMENTS = 100

DEPARTEMENTS_KEY = "locations:departements"
PREFIX_LENGTH = 2
MAX_RESULTS = 10


def _communes_key(prefix):
    return f"locations:communes:{prefix}"


def _words(value):
    """Split a name into normalized words, the way api-geo does: "L'Haÿ-les-Roses" => ["hay", "les", "roses"]"""
    value = value.lower().replace("’", "'").replace("œ", "oe").replace("æ", "ae")
    words = (re.sub(r"^[ld]'", "", word) for word in re.split(r"[\s-]+", remove_accents(value)))
    return [word for word in (re.sub(r"[^a-z]", "", word) for word in words) if word]


def _index(name):
    """Every word is preceded by a space, so that `" oi" in index` means "a word starts with oi"."""
    return "".join(f" {word}" for word in _words(name))


def _fetch(url, minimum):
    response = requests.get(url, timeout=TIMEOUT)
    response.raise_for_status()
    rows = response.json()
    if len(rows) < minimum:
        raise ValueError(f"Réponse incomplète de {url} : {len(rows)} lignes, au moins {minimum} attendues")
    return rows


def _commune_entry(commune):
    lon, lat = commune["centre"]["coordinates"]
    result = {
        "text": f"{commune['nom']} ({commune['codeDepartement']})",
        "code": commune["code"],
        "search_type": "municipality",
        "lat": lat,
        "lon": lon,
        "postcode": ",".join(commune.get("codesPostaux") or []),
        "municipality": commune["nom"],
    }
    return _index(commune["nom"]), result


def _departement_entry(departement):
    result = {
        "text": f"{departement['nom']} ({departement['code']})",
        "code": departement["code"],
        "search_type": "department",
    }
    return _index(departement["nom"]), result


def _commune_rank(commune):
    """Most relevant first: populated communes, and names close to what has been typed (the shortest ones)."""
    score = (1 + (commune.get("population") or 0) / 20_000) / max(len(_index(commune["nom"])), 1)
    return -score, commune["nom"]


def refresh():
    """Replace our copy of the referential, return the number of communes and départements.

    Nothing is written unless both responses are complete.
    """
    communes = _fetch(COMMUNES_URL, MIN_COMMUNES)
    departements = _fetch(DEPARTEMENTS_URL, MIN_DEPARTEMENTS)

    departements.sort(key=lambda departement: (len(departement["nom"]), departement["nom"]))
    data = {DEPARTEMENTS_KEY: [_departement_entry(departement) for departement in departements]}

    buckets = defaultdict(list)
    for commune in sorted(communes, key=_commune_rank):
        entry = _commune_entry(commune)
        for prefix in {word[:PREFIX_LENGTH] for word in entry[0].split()}:
            buckets[_communes_key(prefix)].append(entry)

    cache.set_many(data | buckets, timeout=None)
    return len(communes), len(departements)


def is_loaded():
    return DEPARTEMENTS_KEY in cache


def is_refresh_day(day):
    """The 1st, the 15th and the 30th, or the last day of February."""
    last_day = calendar.monthrange(day.year, day.month)[1]
    return day.day in (1, 15, min(30, last_day))


def _match(key, words):
    entries = cache.get(key) or []
    return (result for index, result in entries if all(f" {word}" in index for word in words))


def search(q, with_departements=False):
    """Communes (and départements) having, for each typed word, a word starting with it."""
    q = q.strip()

    if with_departements:
        for _, departement in cache.get(DEPARTEMENTS_KEY) or []:
            if departement["code"].lower() == q.lower():
                return [departement]

    words = set(_words(q))
    longest = max(words, key=len, default="")
    if len(longest) < PREFIX_LENGTH:
        return []

    results = []
    if with_departements:
        results += islice(_match(DEPARTEMENTS_KEY, words), MAX_RESULTS)
    results += islice(_match(_communes_key(longest[:PREFIX_LENGTH]), words), MAX_RESULTS - len(results))
    return results
