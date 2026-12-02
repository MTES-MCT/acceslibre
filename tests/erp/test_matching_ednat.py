from erp.management.commands.matching_ednat import COLLEGE_LYCEE_ACTIVITIES


def test_college_lycee_activities_exclude_schools():
    assert COLLEGE_LYCEE_ACTIVITIES == ["Collège", "Lycée"]
