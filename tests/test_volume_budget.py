import pytest

from api.volume_budget import (VolumeBudgetError, chapter_estimate, normalize_ratio,
                               parse_ratio, split_budget, volume_budget)


def test_parse_ratio_accepts_compact_and_separated_forms():
    assert parse_ratio("343") == [3, 4, 3]
    assert parse_ratio("3:4:3") == [3, 4, 3]
    assert parse_ratio("3-2-2-3") == [3, 2, 2, 3]
    assert parse_ratio("") == []
    assert normalize_ratio("3:4:3") == "343"


@pytest.mark.parametrize("value", ["0", "3420", "3", "3:0:3", "abc", "3..4"])
def test_parse_ratio_rejects_invalid_forms(value):
    with pytest.raises(VolumeBudgetError):
        parse_ratio(value)


def test_split_budget_343_on_one_million():
    budgets = split_budget(1_000_000, [3, 4, 3])
    assert budgets == [300_000, 400_000, 300_000]
    assert sum(budgets) == 1_000_000


def test_split_budget_3223_on_one_million():
    budgets = split_budget(1_000_000, [3, 2, 2, 3])
    assert budgets == [300_000, 200_000, 200_000, 300_000]
    assert sum(budgets) == 1_000_000


def test_split_budget_rounding_is_absorbed_by_largest_volume():
    budgets = split_budget(999_999, [3, 2, 2, 3])
    assert sum(budgets) == 999_999
    assert budgets[0] == 300_000
    assert budgets[3] == 299_999


def test_split_budget_rejects_too_small_total():
    with pytest.raises(VolumeBudgetError):
        split_budget(2_999, [3, 4, 3])


def test_volume_budget_343_first_volume():
    item = volume_budget(1_000_000, 1, "343")
    assert item["budget"] == 300_000
    assert item["min"] == 285_000
    assert item["max"] == 315_000
    assert item["chapter_target"] == 100
    assert item["chapter_min"] == 82
    assert item["chapter_max"] == 126


def test_volume_budget_352_second_volume():
    item = volume_budget(1_000_000, 2, "352")
    assert item["budget"] == 500_000
    assert item["chapter_target"] == 167


def test_volume_budget_equal_split_without_ratio():
    item = volume_budget(600_000, 2, "", volume_count=3)
    assert item["budget"] == 200_000
    assert item["volume_count"] == 3
    assert item["weights"] == [1, 1, 1]


def test_volume_budget_rejects_out_of_range_number():
    with pytest.raises(VolumeBudgetError):
        volume_budget(1_000_000, 4, "343")


def test_chapter_estimate_matches_planning_range():
    assert chapter_estimate(300_000, 300_000) == {"min": 86, "max": 120, "target": 100}
