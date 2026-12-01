"""Energy needs and macro targets (algorithms.md sections 1, 2 and 13.2; FR-P4, FR-P5, FR-P12)."""

from dataclasses import dataclass
from decimal import Decimal

from app.domain.constants import (
    BMR_SEX_CONSTANT,
    GOAL_TARGETS,
    KCAL_FLOOR,
    KCAL_FLOOR_NO_PROFILE,
    KCAL_PER_G_CARBS,
    KCAL_PER_G_FAT,
    KCAL_PER_G_PROTEIN,
    MACROS_MISMATCH_MIN_KCAL,
    MACROS_MISMATCH_SHARE,
    PROTEIN_MAX_KCAL_SHARE,
    Goal,
    Sex,
)
from app.domain.rounding import round_half_up, round_int


@dataclass(frozen=True)
class NutritionTargets:
    bmr: Decimal  # 1 decimal
    tdee: int
    target_kcal: int
    protein_g: Decimal  # 1 decimal
    fat_g: Decimal
    carbs_g: Decimal


@dataclass(frozen=True)
class MacroSplit:
    protein_g: Decimal  # 1 decimal
    fat_g: Decimal
    carbs_g: Decimal


def bmr(sex: Sex, weight_kg: Decimal, height_cm: Decimal, age: int) -> Decimal:
    """Mifflin-St Jeor, unrounded."""
    return (
        Decimal(10) * weight_kg
        + Decimal("6.25") * height_cm
        - Decimal(5) * age
        + BMR_SEX_CONSTANT[sex]
    )


def tdee(bmr_kcal: Decimal, pal: Decimal) -> int:
    return round_int(bmr_kcal * pal)


def calculate_targets(
    sex: Sex,
    weight_kg: Decimal,
    height_cm: Decimal,
    age: int,
    pal: Decimal,
    goal: Goal,
) -> NutritionTargets:
    bmr_kcal = bmr(sex, weight_kg, height_cm, age)
    tdee_kcal = tdee(bmr_kcal, pal)

    kcal_factor = GOAL_TARGETS[goal][0]
    target_kcal = max(round_int(tdee_kcal * kcal_factor), KCAL_FLOOR[sex])
    split = split_targets(weight_kg, goal, target_kcal)

    return NutritionTargets(
        bmr=round_half_up(bmr_kcal, 1),
        tdee=tdee_kcal,
        target_kcal=target_kcal,
        protein_g=split.protein_g,
        fat_g=split.fat_g,
        carbs_g=split.carbs_g,
    )


def split_targets(weight_kg: Decimal, goal: Goal, kcal: int) -> MacroSplit:
    """Section 2 steps 2-4 for a given calorie target: protein g/kg capped at 35 % of the
    kcal, fat as a share of the kcal, carbs the rest. Own targets (13.2) call it with
    `daily_cal_goal` directly: no goal factor and no floor."""
    _, protein_per_kg, fat_share = GOAL_TARGETS[goal]
    target = Decimal(kcal)

    protein = min(protein_per_kg * weight_kg, PROTEIN_MAX_KCAL_SHARE * target / KCAL_PER_G_PROTEIN)
    fat = fat_share * target / KCAL_PER_G_FAT
    carbs = (target - KCAL_PER_G_PROTEIN * protein - KCAL_PER_G_FAT * fat) / KCAL_PER_G_CARBS

    return MacroSplit(
        protein_g=round_half_up(protein, 1),
        fat_g=round_half_up(fat, 1),
        carbs_g=round_half_up(carbs, 1),
    )


def macros_match(kcal: int, protein_g: Decimal, fat_g: Decimal, carbs_g: Decimal) -> bool:
    """13.2: |4P + 4C + 9F - kcal| <= max(10 % of kcal, 50 kcal); else `macros_mismatch`."""
    from_macros = (
        KCAL_PER_G_PROTEIN * protein_g + KCAL_PER_G_CARBS * carbs_g + KCAL_PER_G_FAT * fat_g
    )
    allowed = max(MACROS_MISMATCH_SHARE * kcal, MACROS_MISMATCH_MIN_KCAL)
    return abs(from_macros - kcal) <= allowed


def recommended_minimum(sex: Sex | None) -> int:
    """The section 2 step 1 floor for the sex; 1200 without a profile (13.2)."""
    return KCAL_FLOOR_NO_PROFILE if sex is None else KCAL_FLOOR[sex]


def below_recommended_minimum(kcal: int, sex: Sex | None) -> int | None:
    """The minimum when `kcal` is below it (the 13.2 warning), else None."""
    minimum = recommended_minimum(sex)
    return minimum if kcal < minimum else None
