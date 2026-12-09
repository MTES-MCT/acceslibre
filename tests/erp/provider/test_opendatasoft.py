import pytest

from erp.provider import opendatasoft


@pytest.fixture
def sample_response():
    return {
        "recordid": "40764d119d4d8fbdd7e7af20e96a50afaf661d99",
        "fields": {
            "siret": "88076068100010",
            "etatadministratifetablissement": "Actif",
            "geolocetablissement": [43.657028, 3.913557],
            "activiteprincipaleunitelegale": "62.02A",
            "activiteprincipaleetablissement": "62.02A",
            "denominationunitelegale": "AKEI",
            "l1_adressage_unitelegale": "AKEI",
            "adresseetablissement": "4 GRAND RUE",
            "numerovoieetablissement": "4",
            "libellevoieetablissement": "GRAND RUE",
            "codepostaletablissement": "34830",
            "libellecommuneetablissement": "JACOU",
            "codecommuneetablissement": "34120",
        },
    }


def test_build_query_params_std():
    params = opendatasoft.build_query_params("akei", "34120")
    assert params["q"] == "akei"
    assert params["refine.codecommuneetablissement"] == "34120"


def test_build_query_params_district():
    # Paris code_insee
    params = opendatasoft.build_query_params("abc", "75056")
    assert params["q"] == "abc Paris"
    assert "refine.codecommuneetablissement" not in params

    # Marseille code_insee
    params = opendatasoft.build_query_params("abc", "13055")
    assert params["q"] == "abc Marseille"
    assert "refine.codecommuneetablissement" not in params

    # Lyon code_insee
    params = opendatasoft.build_query_params("abc", "69123")
    assert params["q"] == "abc Lyon"
    assert "refine.codecommuneetablissement" not in params


@pytest.mark.parametrize(
    "terms, expected",
    [
        ("akei", "akei"),
        ("  le   bar  ", "le bar"),
        ("Wine not", 'Wine "not"'),
        ("wine NOT", 'wine "NOT"'),
        ("Or noir", '"Or" noir'),
        ("Why not!", 'Why "not"'),
        ("bar, or", 'bar, "or"'),
        ("fish AND chips", "fish chips"),
        ("rock and", "rock"),
        ("Or", '"Or"'),
        ("and", '"and"'),
        ("and AND", '"and" "AND"'),
        ("l'or", "l'or"),
        ("notre dame", "notre dame"),
        ("café (le)", "café le"),
        ("wine (bar", "wine bar"),
        ('wine "not', 'wine "not"'),
        ("wine:bar", "wine bar"),
        ("wine=bar", "wine bar"),
        ("a > b < c", "a b c"),
    ],
)
def test_sanitize_terms(terms, expected):
    assert opendatasoft.sanitize_terms(terms) == expected


def test_build_query_params_sanitized():
    assert opendatasoft.build_query_params("Wine not", "38253")["q"] == 'Wine "not"'
    assert opendatasoft.build_query_params("Why not", "75056")["q"] == 'Why "not" Paris'


def test_parse_etablissement_jacou_data_ok(sample_response):
    assert opendatasoft.parse_etablissement(sample_response) == {
        "source": "opendatasoft",
        "source_id": "40764d119d4d8fbdd7e7af20e96a50afaf661d99",
        "coordonnees": [3.913557, 43.657028],
        "naf": "62.02A",
        "activite": None,
        "nom": "Akei",
        "siret": "88076068100010",
        "numero": "4",
        "voie": "GRAND RUE",
        "lieu_dit": None,
        "code_postal": "34830",
        "commune": "JACOU",
        "code_insee": "34120",
    }


def test_extract_nom():
    assert opendatasoft.extract_nom({}) == ""
    assert "Chuck Norris" == opendatasoft.extract_nom(
        {
            "prenomusuelunitelegale": "Chuck",
            "nomunitelegale": "Norris",
        }
    )
    assert "Chuck Norris" == opendatasoft.extract_nom(
        {
            "prenom1unitelegale": "Chuck",
            "nomunitelegale": "Norris",
        }
    )
    assert "Jane Doe (Birkin)" == opendatasoft.extract_nom(
        {
            "prenomusuelunitelegale": "Jane",
            "nomunitelegale": "Doe",
            "nomusageunitelegale": "Birkin",
        }
    )
    assert "Chuck" == opendatasoft.extract_nom(
        {
            "prenomusuelunitelegale": "Chuck",
        }
    )
    assert "Chucky" == opendatasoft.extract_nom(
        {
            "pseudonymeunitelegale": "chucky",
        }
    )
