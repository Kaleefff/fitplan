"""Accept start_date range of both plan kinds (4.8; questions.md [B-11, B-12]
accept-start-date): outside it 422 at body.start_date, before any store is touched."""

import asyncio
from datetime import UTC, date, datetime

import pytest

from app.core.errors import AppError
from app.services.diet_plans import DietPlanService
from app.services.training_plans import TrainingPlanService, plan_start

# 23:30 UTC is already the next day in Warsaw
NOW = datetime(2026, 12, 5, 23, 30, tzinfo=UTC)
TODAY = date(2026, 12, 6)
ZONE = "Europe/Warsaw"


def _no_store():
    raise AssertionError("the store is not touched for an invalid start")


@pytest.mark.parametrize(
    ("start", "expected"),
    [
        (None, TODAY),
        (date(2026, 10, 11), date(2026, 10, 11)),  # today - 56 days
        (date(2027, 12, 6), date(2027, 12, 6)),  # today + 365 days
    ],
)
def test_a_start_inside_the_range_is_kept(start, expected):
    assert plan_start(start, ZONE, NOW) == expected


@pytest.mark.parametrize("start", [date(2026, 10, 10), date(2027, 12, 7), date(9999, 12, 31)])
@pytest.mark.parametrize("service", [TrainingPlanService, DietPlanService])
def test_accept_outside_the_range_is_422_at_start_date(service, start):
    with pytest.raises(AppError) as error:
        asyncio.run(service(_no_store).accept(1, 1, start, ZONE, NOW))

    assert error.value.status_code == 422
    assert [(d["field"], d["code"]) for d in error.value.details] == [
        ("body.start_date", "invalid_value")
    ]
