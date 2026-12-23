from datetime import date

import pytest
import requests
from django.core.cache import cache

from erp.provider import locations


def commune(nom, code, departement, population=1000, postal_codes=("00000",)):
    return {
        "nom": nom,
        "code": code,
        "codeDepartement": departement,
        "codesPostaux": list(postal_codes),
        "centre": {"type": "Point", "coordinates": [4.8351, 45.758]},
        "population": population,
    }


COMMUNES = [
    commune("Lyon", "69123", "69", 519127, ["69001", "69002"]),
    commune("Lyons-la-Forêt", "27377", "27", 700),
    commune("Annecy", "74010", "74", 131272),
    commune("L'Haÿ-les-Roses", "94038", "94", 31000),
    commune("Villeneuve-d'Ascq", "59009", "59", 62000),
    commune("Schœlcher", "97229", "972", 19000),
    commune("Beaulieu", "15020", "15", 100),
    commune("Beaulieu-sur-Mer", "06011", "06", 3700),
    commune("Valence", "26362", "26", 64000),
]
DEPARTEMENTS = [
    {"nom": "Val-de-Marne", "code": "94"},
    {"nom": "Val-d'Oise", "code": "95"},
    {"nom": "Paris", "code": "75"},
    {"nom": "Corse-du-Sud", "code": "2A"},
]


@pytest.fixture(autouse=True)
def own_cache(settings):
    """Our keys never expire, and other tests rely on the content of the shared test cache: do not touch it."""
    settings.CACHES = {"default": {**settings.CACHES["default"], "LOCATION": "test-locations"}}
    cache.clear()


@pytest.fixture
def api(mocker):
    """Content of geo.api.gouv.fr, which can be changed by the test."""
    content = {locations.COMMUNES_URL: COMMUNES, locations.DEPARTEMENTS_URL: DEPARTEMENTS}

    def _get(url, timeout):
        return mocker.Mock(json=lambda: list(content[url]), raise_for_status=lambda: None)

    mocker.patch("erp.provider.locations.requests.get", side_effect=_get)
    mocker.patch("erp.provider.locations.MIN_COMMUNES", 5)
    mocker.patch("erp.provider.locations.MIN_DEPARTEMENTS", 2)
    return content


@pytest.fixture
def loaded(api):
    locations.refresh()


def names(q, **kwargs):
    return [result["text"] for result in locations.search(q, **kwargs)]


class TestRefresh:
    def test_load(self, api):
        assert locations.is_loaded() is False

        assert locations.refresh() == (len(COMMUNES), len(DEPARTEMENTS))

        assert locations.is_loaded() is True
        assert names("annecy") == ["Annecy (74)"]

    def test_data_never_expire(self, api, mocker):
        mocked_cache = mocker.patch("erp.provider.locations.cache")

        locations.refresh()

        assert mocked_cache.set_many.call_count == 1, "everything has to be written at once"
        assert mocked_cache.set_many.call_args.kwargs == {"timeout": None}

    def test_new_data_replace_the_previous_copy(self, api, loaded):
        api[locations.COMMUNES_URL] = [c for c in COMMUNES if c["nom"] != "Lyon"]

        locations.refresh()

        assert names("lyon") == ["Lyons-la-Forêt (27)"]

    @pytest.mark.parametrize("url", [locations.COMMUNES_URL, locations.DEPARTEMENTS_URL])
    def test_previous_copy_is_kept_when_a_response_is_truncated(self, api, loaded, url):
        api[url] = api[url][:1]

        with pytest.raises(ValueError, match="Réponse incomplète"):
            locations.refresh()

        assert names("annecy") == ["Annecy (74)"]
        assert names("75", with_departements=True) == ["Paris (75)"]

    def test_previous_copy_is_kept_when_the_api_is_down(self, api, loaded, mocker):
        mocker.patch("erp.provider.locations.requests.get", side_effect=requests.Timeout)

        with pytest.raises(requests.Timeout):
            locations.refresh()

        assert names("annecy") == ["Annecy (74)"]

    def test_commune_without_population_nor_postal_code(self, api):
        bare = commune("Îles Éparses", "98415", "984")
        del bare["population"], bare["codesPostaux"]
        api[locations.COMMUNES_URL] = [*COMMUNES, bare]

        locations.refresh()

        assert locations.search("iles")[0]["postcode"] == ""


@pytest.mark.parametrize(
    "day, expected",
    [
        (date(2026, 12, 1), True),
        (date(2026, 12, 15), True),
        (date(2026, 12, 30), True),
        (date(2026, 12, 31), False),
        (date(2026, 12, 2), False),
        (date(2027, 2, 28), True),
        (date(2028, 2, 28), False),
        (date(2028, 2, 29), True),
    ],
)
def test_is_refresh_day(day, expected):
    assert locations.is_refresh_day(day) is expected


@pytest.mark.usefixtures("loaded")
class TestSearch:
    def test_commune_matches_frontend_contract(self):
        # Guards static/js/ui/SearchWhere.js, which fills the hidden inputs of the form with these values.
        assert locations.search("lyon")[0] == {
            "text": "Lyon (69)",
            "code": "69123",
            "search_type": "municipality",
            "lat": 45.758,
            "lon": 4.8351,
            "postcode": "69001,69002",
            "municipality": "Lyon",
        }

    def test_departement_matches_frontend_contract(self):
        assert locations.search("paris", with_departements=True) == [
            {"text": "Paris (75)", "code": "75", "search_type": "department"}
        ]

    @pytest.mark.parametrize(
        "q, expected",
        [
            ("LYON", ["Lyon (69)", "Lyons-la-Forêt (27)"]),
            ("  annecy ", ["Annecy (74)"]),
            ("foret", ["Lyons-la-Forêt (27)"]),
            ("forêt lyons", ["Lyons-la-Forêt (27)"]),
            ("l'hay", ["L'Haÿ-les-Roses (94)"]),
            ("l’haÿ les", ["L'Haÿ-les-Roses (94)"]),
            ("hay-les-roses", ["L'Haÿ-les-Roses (94)"]),
            ("villeneuve d'ascq", ["Villeneuve-d'Ascq (59)"]),
            ("ascq", ["Villeneuve-d'Ascq (59)"]),
            ("schoelcher", ["Schœlcher (972)"]),
            ("schœl", ["Schœlcher (972)"]),
            ("necy", []),  # in the middle of a word
            ("lyon annecy", []),  # every word has to match
            ("a", []),
            ("", []),
            ("75015", []),
            ("%_*", []),
        ],
    )
    def test_matching(self, q, expected):
        assert names(q) == expected

    def test_populated_communes_then_short_names_come_first(self):
        assert names("ly") == ["Lyon (69)", "Lyons-la-Forêt (27)"]
        assert names("beaulieu") == ["Beaulieu (15)", "Beaulieu-sur-Mer (06)"]

    def test_departements_are_only_returned_on_demand(self):
        assert names("val") == ["Valence (26)"]
        assert names("val", with_departements=True) == ["Val-d'Oise (95)", "Val-de-Marne (94)", "Valence (26)"]

    @pytest.mark.parametrize("q, expected", [("75", ["Paris (75)"]), ("2a", ["Corse-du-Sud (2A)"]), ("75015", [])])
    def test_departement_code(self, q, expected):
        assert names(q, with_departements=True) == expected
        assert names(q) == []


def test_at_most_10_results(api):
    api[locations.COMMUNES_URL] = [commune(f"Saint-{chr(97 + i) * 3}", str(i), "01") for i in range(20)]
    api[locations.DEPARTEMENTS_URL] = [{"nom": f"Sainte-{chr(97 + i) * 3}", "code": str(i)} for i in range(4)]
    locations.refresh()

    assert len(locations.search("saint")) == 10
    results = locations.search("saint", with_departements=True)
    assert [result["search_type"] for result in results] == ["department"] * 4 + ["municipality"] * 6


def test_nothing_is_found_when_the_cache_is_empty():
    assert locations.search("lyon", with_departements=True) == []
    assert locations.search("75", with_departements=True) == []
