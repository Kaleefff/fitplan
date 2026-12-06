"""BodyMetricsInput range of fat_percentage: 0-100 as the contract and the column."""

import pytest
from pydantic import ValidationError

from app.api.v1.body_metrics import BodyMetricsBody


def test_a_fat_percentage_of_100_is_accepted():
    body = BodyMetricsBody(measured_on="2026-12-05", weight=75, fat_percentage=100)
    assert body.to_input().fat_percentage == 100


def test_a_fat_percentage_above_100_is_refused():
    with pytest.raises(ValidationError, match="fat_percentage"):
        BodyMetricsBody(measured_on="2026-12-05", weight=75, fat_percentage=100.01)
