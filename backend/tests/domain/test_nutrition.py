"""Test vectors of algorithms.md sections 2 and 13.2 (FR-P4, FR-P5, FR-P12)."""

from decimal import Decimal as D

import pytest

from app.domain.constants import Goal, Sex
from app.domain.nutrition import (
    MacroSplit,
    below_recommended_minimum,
    calculate_targets,
    macros_match,
    recommended_minimum,
    split_targets,
)

# fmt: off
VECTORS = [
    # sex, kg, cm, age, PAL, goal -> bmr, tdee, target, protein, fat, carbs
    (Sex.MALE, "80", "180", 25, "1.55", Goal.MUSCLE_GAIN, "1805.0", 2798, 3078, "144.0", "85.5", "433.1"),
    (Sex.FEMALE, "60", "165", 30, "1.375", Goal.WEIGHT_LOSS, "1320.3", 1815, 1452, "120.0", "48.4", "134.1"),
    # kcal floor applies
    (Sex.FEMALE, "55", "155", 60, "1.2", Goal.WEIGHT_LOSS, "1057.8", 1269, 1200, "105.0", "40.0", "105.0"),
    # 35 % protein cap applies
    (Sex.MALE, "120", "185", 35, "1.375", Goal.WEIGHT_LOSS, "2186.3", 3006, 2405, "210.4", "80.2", "210.4"),
]
# fmt: on


@pytest.mark.parametrize(
    ("sex", "kg", "cm", "age", "pal", "goal", "bmr", "tdee", "target", "protein", "fat", "carbs"),
    VECTORS,
)
def test_targets_match_algorithms_vectors(
    sex, kg, cm, age, pal, goal, bmr, tdee, target, protein, fat, carbs
):
    result = calculate_targets(sex, D(kg), D(cm), age, D(pal), goal)

    assert result.bmr == D(bmr)
    assert result.tdee == tdee
    assert result.target_kcal == target
    assert result.protein_g == D(protein)
    assert result.fat_g == D(fat)
    assert result.carbs_g == D(carbs)


def test_other_sex_uses_average_constant():
    # 10*70 + 6.25*170 - 5*30 - 78 = 1534.5
    result = calculate_targets(Sex.OTHER, D("70"), D("170"), 30, D("1.2"), Goal.MAINTENANCE)
    assert result.bmr == D("1534.5")
    assert result.tdee == 1841  # 1841.4


def test_male_floor_is_1500():
    # BMR 10*40 + 6.25*150 - 5*90 + 5 = 892.5, TDEE 1071, 0.8 * 1071 = 857 -> floor 1500
    result = calculate_targets(Sex.MALE, D("40"), D("150"), 90, D("1.2"), Goal.WEIGHT_LOSS)
    assert result.target_kcal == 1500


# --- algorithms.md 13.2: own targets (FR-P12) ---------------------------------

# fmt: off
OWN_TARGET_VECTORS = [
    # kg, goal, kcal -> protein, fat, carbs
    ("80", Goal.MUSCLE_GAIN, 2500, "144.0", "69.4", "324.8"),
    ("60", Goal.WEIGHT_LOSS, 1400, "120.0", "46.7", "125.0"),
    ("100", Goal.WEIGHT_LOSS, 1800, "157.5", "60.0", "157.5"),  # 35 % protein cap
    ("55", Goal.MAINTENANCE, 1100, "88.0", "36.7", "104.5"),
]
# fmt: on


@pytest.mark.parametrize(("kg", "goal", "kcal", "protein", "fat", "carbs"), OWN_TARGET_VECTORS)
def test_split_targets_match_13_2_vectors(kg, goal, kcal, protein, fat, carbs):
    assert split_targets(D(kg), goal, kcal) == MacroSplit(D(protein), D(fat), D(carbs))


def test_13_2_vector_below_the_minimum_warns_with_1200():
    # female, 55 kg, maintenance, 1100: stored, with the warning minimum 1200
    assert below_recommended_minimum(1100, Sex.FEMALE) == 1200


def test_split_targets_uses_the_kcal_as_given():
    # no goal factor and no floor: 1000 kcal is split as given
    split = split_targets(D("70"), Goal.WEIGHT_LOSS, 1000)
    assert split.protein_g == D("87.5")  # cap 0.35 * 1000 / 4 below 2.0 * 70
    assert split.fat_g == D("33.3")


def test_calculate_targets_still_splits_after_the_factor_and_floor():
    # the shared split must not change section 2: floor 1200 then steps 2-4
    result = calculate_targets(Sex.FEMALE, D("55"), D("155"), 60, D("1.2"), Goal.WEIGHT_LOSS)
    split = split_targets(D("55"), Goal.WEIGHT_LOSS, result.target_kcal)
    assert (result.protein_g, result.fat_g, result.carbs_g) == (
        split.protein_g,
        split.fat_g,
        split.carbs_g,
    )


@pytest.mark.parametrize(
    ("kcal", "protein", "fat", "carbs", "matches"),
    [
        # 2000 kcal: 10 % = 200 kcal allowed
        (2000, "100", "100", "225", True),  # 400 + 900 + 900 = 2200, exactly +10 %
        (2000, "100", "100", "125", True),  # 1800, exactly -10 %
        (2000, "100", "100", "225.1", False),  # 2200.4, just above
        (2000, "100", "100", "124.9", False),  # 1799.6, just below
        (2000, "100", "100", "150", True),  # 1900, inside
        # 400 kcal: 10 % = 40, so the 50 kcal floor applies
        (400, "50", "0", "62.5", True),  # 450, exactly +50
        (400, "50", "0", "62.6", False),  # 450.4
        (400, "50", "0", "37.5", True),  # 350, exactly -50
        (400, "50", "0", "61", True),  # 444: 44 above, over 10 % but within 50 kcal
    ],
)
def test_macros_match_boundaries(kcal, protein, fat, carbs, matches):
    assert macros_match(kcal, D(protein), D(fat), D(carbs)) is matches


@pytest.mark.parametrize(
    ("sex", "minimum"),
    [(Sex.MALE, 1500), (Sex.FEMALE, 1200), (Sex.OTHER, 1200), (None, 1200)],
)
def test_recommended_minimum_by_sex(sex, minimum):
    assert recommended_minimum(sex) == minimum


def test_below_recommended_minimum_is_strict():
    assert below_recommended_minimum(1499, Sex.MALE) == 1500
    assert below_recommended_minimum(1500, Sex.MALE) is None
    assert below_recommended_minimum(1199, None) == 1200
    assert below_recommended_minimum(1200, None) is None
