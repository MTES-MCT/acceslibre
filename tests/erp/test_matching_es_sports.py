from erp.provider.data_es_sports import (
    address_similarity,
    build_installations,
    distance_m,
    format_postal_code,
    make_candidate,
    match_installations,
    normalize_street,
    row_matches_category,
)


def _row(**overrides):
    row = {
        "inst_numero": "I000000001",
        "inst_nom": "Piscine municipale",
        "inst_adresse": "1 rue du Stade",
        "inst_cp": "43000",
        "new_name": "Le Puy-en-Velay",
        "equip_numero": "E000000001",
        "equip_nom": "Bassin sportif",
        "equip_type_nom": None,
        "equip_type_name": "Bassin sportif de natation",
        "equip_type_famille": "Bassin de natation",
        "inst_part_type": '["Piscine"]',
        "equip_x": "3.88",
        "equip_y": "45.04",
    }
    row.update(overrides)
    return row


def _installation(**overrides):
    installation = {
        "inst_numero": "I000000001",
        "nom": "Piscine municipale",
        "adresse": "1 rue du Stade",
        "code_postal": "43000",
        "commune": "Le Puy-en-Velay",
        "street": "1 rue du stade",
        "lon": 3.88,
        "lat": 45.04,
        "row": _row(),
        "preferred_row": None,
    }
    installation.update(overrides)
    return installation


def test_format_postal_code_pads_four_digits():
    assert format_postal_code("4300") == "04300"
    assert format_postal_code(" 43000 ") == "43000"


def test_normalize_street_strips_postal_code_and_commune_and_expands_abbreviations():
    assert normalize_street("12 Bd Jules Guesde 10000 Troyes", "Troyes") == "12 boulevard jules guesde"
    assert normalize_street("5 rue louis garnier 25000 Besançon", "Besançon") == "5 rue louis garnier"


def test_address_abbreviations_are_expanded():
    assert normalize_street("45 bld Jules Janin") == normalize_street("45 Boulevard Jules Janin")


def test_address_similarity_ignores_missing_addresses():
    assert address_similarity("", "") == 0
    assert address_similarity("", "1 rue du stade") == 0
    assert address_similarity("1 rue du stade", "1 rue du stade") == 100


def test_distance_m():
    assert distance_m(3.88, 45.04, 3.88, 45.04) == 0
    # About 111m for 0.001 degree of latitude
    assert 110 < distance_m(3.88, 45.04, 3.88, 45.041) < 112


def test_row_matches_category_piscine_uses_installation_part_type():
    assert row_matches_category(_row(inst_part_type='["Complexe sportif", "Piscine"]'), "piscines")
    assert not row_matches_category(_row(inst_part_type='["Complexe sportif"]'), "piscines")


def test_row_matches_category_patinoire():
    assert row_matches_category(_row(inst_part_type='["Patinoire"]'), "patinoires")
    assert not row_matches_category(_row(inst_part_type='["Piscine"]'), "patinoires")


def test_row_matches_category_boulodrome():
    assert row_matches_category(_row(equip_type_famille="Boulodrome"), "boulodromes")
    assert not row_matches_category(_row(equip_type_famille="Terrain de grands jeux"), "boulodromes")


def test_row_matches_category_centre_equestre_excludes_hippodrome():
    family = "Equipement équestre"
    assert row_matches_category(_row(equip_type_famille=family, equip_type_name="Manège"), "centres-equestres")
    assert not row_matches_category(_row(equip_type_famille=family, equip_type_name="Hippodrome"), "centres-equestres")


def test_row_matches_category_circuit():
    assert row_matches_category(_row(equip_type_famille="Circuit/piste de sports mécaniques"), "circuits")
    assert not row_matches_category(_row(equip_type_famille="Equipement équestre"), "circuits")


def test_build_installations_groups_by_installation_and_keeps_a_pool_row():
    rows = [
        _row(equip_type_name="Terrain de football", equip_numero="E1"),
        _row(equip_type_name="Bassin sportif de natation", equip_numero="E2"),
    ]
    installations = build_installations(rows, "piscines")

    assert len(installations) == 1
    installation = installations["I000000001"]
    assert installation["row"]["equip_numero"] == "E2"
    assert installation["lon"] == 3.88
    assert installation["lat"] == 45.04


def test_match_installations_confirms_same_address_within_radius():
    installation = _installation()
    candidate = make_candidate(
        "uuid", "Piscine municipale", "1 rue du Stade 43000 Le Puy-en-Velay", "Le Puy-en-Velay", 3.88, 45.04
    )

    confirmed, candidates, not_found = match_installations(
        {installation["inst_numero"]: installation}, [candidate], max_distance_m=100, min_address_score=90
    )

    assert len(confirmed) == 1
    assert confirmed[0]["candidate"] is candidate
    assert not candidates
    assert not not_found


def test_match_installations_rejects_distant_candidate():
    installation = _installation()
    candidate = make_candidate(
        "uuid", "Piscine municipale", "1 rue du Stade 43000 Le Puy-en-Velay", "Le Puy-en-Velay", 3.88, 45.05
    )

    confirmed, candidates, not_found = match_installations(
        {installation["inst_numero"]: installation}, [candidate], max_distance_m=100, min_address_score=90
    )

    assert not confirmed
    assert not candidates
    assert len(not_found) == 1


def test_match_installations_keeps_different_address_as_candidate():
    installation = _installation()
    candidate = make_candidate(
        "uuid", "Piscine voisine", "1 rue de la Gare 43000 Le Puy-en-Velay", "Le Puy-en-Velay", 3.88, 45.04
    )

    confirmed, candidates, not_found = match_installations(
        {installation["inst_numero"]: installation}, [candidate], max_distance_m=100, min_address_score=90
    )

    assert not confirmed
    assert len(candidates) == 1
    assert candidates[0]["nearby"][0]["candidate"] is candidate
    assert not not_found


def test_match_installations_can_skip_distance_check():
    installation = _installation()
    # ~1.1 km away: rejected when the proximity check is enabled.
    candidate = make_candidate(
        "uuid", "Piscine municipale", "1 rue du Stade 43000 Le Puy-en-Velay", "Le Puy-en-Velay", 3.88, 45.05
    )

    confirmed, candidates, not_found = match_installations(
        {installation["inst_numero"]: installation},
        [candidate],
        max_distance_m=100,
        min_address_score=90,
        check_distance=False,
    )

    assert len(confirmed) == 1
    assert confirmed[0]["candidate"] is candidate
    assert not candidates
    assert not not_found


def test_match_installations_without_coordinates_matches_on_address_only():
    installation = _installation(lon=None, lat=None)
    candidate = make_candidate(
        "uuid", "Piscine municipale", "1 rue du Stade 43000 Le Puy-en-Velay", "Le Puy-en-Velay", None, None
    )

    confirmed, candidates, not_found = match_installations(
        {installation["inst_numero"]: installation},
        [candidate],
        min_address_score=90,
        check_distance=False,
    )

    assert len(confirmed) == 1
    assert confirmed[0]["candidate"] is candidate
    assert confirmed[0]["distance"] is None
    assert not candidates
    assert not not_found
