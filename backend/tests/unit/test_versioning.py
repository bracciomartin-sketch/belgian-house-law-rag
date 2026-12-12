from datetime import date

import pytest

from app.legal.jurisdiction import LifecycleStatus
from app.legal.versioning import (
    AmbiguousVersionError,
    TemporalStatus,
    ValidityPeriod,
    classify,
    select_applicable,
)

# SYNTHETIC periods for software testing only; they do not describe real legislation.
V1 = ValidityPeriod(date(2019, 1, 1), date(2023, 1, 1))
V2 = ValidityPeriod(date(2023, 1, 1), date(2027, 9, 1))
V3 = ValidityPeriod(date(2027, 9, 1), None)


def test_half_open_boundaries():
    assert V1.applies_on(date(2019, 1, 1))
    assert V1.applies_on(date(2022, 12, 31))
    assert not V1.applies_on(date(2023, 1, 1))  # end date is exclusive
    assert V2.applies_on(date(2023, 1, 1))


@pytest.mark.parametrize(
    ("on", "expected"),
    [(date(2018, 6, 1), None), (date(2022, 6, 1), V1), (date(2026, 12, 12), V2), (date(2030, 1, 1), V3)],
)
def test_select_applicable_by_date(on, expected):
    assert select_applicable([V1, V2, V3], on) is expected


def test_question_about_2022_does_not_get_2026_text():
    assert select_applicable([V1, V2], date(2022, 3, 15)) is V1


def test_classify():
    today = date(2026, 12, 12)
    assert classify(V1, today) is TemporalStatus.HISTORICAL
    assert classify(V2, today) is TemporalStatus.CURRENT
    assert classify(V3, today) is TemporalStatus.FUTURE


def test_repealed_is_distinguished_from_historical():
    repealed = ValidityPeriod(date(2010, 1, 1), date(2019, 1, 1), LifecycleStatus.REPEALED)
    assert classify(repealed, date(2026, 1, 1)) is TemporalStatus.REPEALED


def test_unknown_start_date_is_never_applicable():
    undated = ValidityPeriod(None, None)
    assert classify(undated, date(2026, 1, 1)) is TemporalStatus.UNKNOWN
    assert select_applicable([undated], date(2026, 1, 1)) is None


def test_overlapping_versions_are_an_error():
    with pytest.raises(AmbiguousVersionError):
        select_applicable([V1, ValidityPeriod(date(2020, 1, 1), None)], date(2021, 1, 1))


def test_invalid_period_rejected():
    with pytest.raises(ValueError):
        ValidityPeriod(date(2020, 1, 1), date(2020, 1, 1))
