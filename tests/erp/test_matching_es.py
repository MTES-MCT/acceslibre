from erp.management.commands.matching_es import (
    Command,
    format_candidate,
    format_postal_code,
    matchable_names,
)


def _installation(**overrides):
    installation = {
        "inst_nom": "Complexe sportif",
        "inst_cp": "43000",
        "new_name": "Le Puy-en-Velay",
        "equip_nom": ["Gymnase"],
        "equip_x": 3.88,
        "equip_y": 45.04,
        "equip_rnb": [],
    }
    installation.update(overrides)
    return installation


def _candidate(**overrides):
    candidate = {
        "uuid": "uuid",
        "nom": "Gymnase",
        "adresse": "1 rue X 43000 Le Puy-en-Velay",
        "code_postal": "43000",
        "commune": "Le Puy-en-Velay",
        "lon": 3.88,
        "lat": 45.04,
        "rnb_ids": set(),
    }
    candidate.update(overrides)
    return candidate


def test_format_postal_code_pads_four_digits():
    assert format_postal_code("4300") == "04300"
    assert format_postal_code(" 43000 ") == "43000"


def test_matchable_names_keeps_installation_name_and_distinctive_equipment_names():
    installation = _installation(inst_nom="Complexe sportif", equip_nom=["Gymnase", "Gymnase Armand Morel"])
    assert matchable_names(installation) == ["Complexe sportif", "Gymnase Armand Morel"]


def test_match_by_name_uses_distinctive_equipment_name():
    command = Command()
    installation = _installation(equip_nom=["Gymnase Armand Morel"])
    candidate = _candidate(nom="Gymnase Armand Morel")

    match = command.match_by_name(installation, [candidate], min_score=85, max_distance_m=1000)

    assert match is not None
    assert match["candidate"] is candidate


def test_match_by_name_ignores_generic_equipment_name():
    command = Command()
    installation = _installation(inst_nom="", equip_nom=["Gymnase"])
    candidate = _candidate(nom="Gymnase municipal")

    match = command.match_by_name(installation, [candidate], min_score=85, max_distance_m=1000)

    assert match is None


def test_format_candidate_includes_address():
    assert format_candidate(_candidate()) == "Gymnase — 1 rue X 43000 Le Puy-en-Velay"
    assert format_candidate(_candidate(adresse="")) == "Gymnase"
