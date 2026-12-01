"""Own plans (B-30): the 5.1 default times of 13.2 and the PlanWriteError mapping."""

from datetime import time

import pytest

from app.domain.constants import MealType
from app.services.diet_plans import default_times
from app.services.training_plans import PlanWriteError, Rejected, rejected_error

B, L, D, S = MealType.BREAKFAST, MealType.LUNCH, MealType.DINNER, MealType.SNACK


@pytest.mark.parametrize(
    ("meals_per_day", "types", "times"),
    [
        (3, [B, L, D], ["08:00", "13:00", "19:00"]),
        (4, [B, L, S, D], ["08:00", "13:00", "16:00", "19:00"]),
        # the k-th meal of a type gets that type's k-th slot
        (5, [B, S, L, S, D], ["08:00", "10:30", "13:30", "16:30", "19:00"]),
        (5, [S, S], ["10:30", "16:30"]),
        # no snack slot for 3 meals: the 5-meal row's snack slots
        (3, [S, B, S], ["10:30", "08:00", "16:30"]),
        # more meals of a type than slots: its last slot
        (4, [S, S], ["16:00", "16:00"]),
        (3, [B, B], ["08:00", "08:00"]),
        (5, [S, S, S], ["10:30", "16:30", "16:30"]),
    ],
)
def test_default_times_follow_5_1(meals_per_day, types, times):
    assert default_times(meals_per_day, types) == [time.fromisoformat(t) for t in times]


def test_not_found_is_404_without_details():
    error = rejected_error(Rejected(PlanWriteError.NOT_FOUND))
    assert (error.status_code, error.code, error.details) == (404, "not_found", [])


@pytest.mark.parametrize(
    "write_error",
    [PlanWriteError.ARCHIVED, PlanWriteError.LAST_SESSION, PlanWriteError.WEEKDAY_TAKEN],
)
def test_state_conflicts_are_409(write_error):
    error = rejected_error(Rejected(write_error))
    assert (error.status_code, error.code) == (409, "conflict")


def test_taken_weekday_names_the_field():
    error = rejected_error(Rejected(PlanWriteError.WEEKDAY_TAKEN, ("day_of_week",)))
    assert error.details[0]["field"] == "body.day_of_week"


@pytest.mark.parametrize(
    "write_error",
    [
        PlanWriteError.UNKNOWN_EXERCISE,
        PlanWriteError.UNKNOWN_FOOD,
        PlanWriteError.DUPLICATE,
        PlanWriteError.UNKNOWN_ID,
        PlanWriteError.EMPTY_PLAN,
        PlanWriteError.TOO_LARGE,
    ],
)
def test_reference_errors_are_422_on_the_body_path(write_error):
    at = ("sessions", 1, "exercises", 0, "exercise_id")
    error = rejected_error(Rejected(write_error, at))
    assert (error.status_code, error.code) == (422, "validation_error")
    assert error.details == [
        {
            "field": "body.sessions.1.exercises.0.exercise_id",
            "code": write_error.value,
            "message": error.message,
        }
    ]
