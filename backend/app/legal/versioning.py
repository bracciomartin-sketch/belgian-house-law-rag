"""Temporal reasoning over legal versions.

Validity periods are half-open: a version applies on every day d with
valid_from <= d < valid_to. `valid_to = None` means "no known end".

`valid_from = None` means the effective start date has NOT been established.
Such a version is never treated as applicable to any date; it is reported as
`UNKNOWN` so callers can tell the user that the applicable version could not
be determined, instead of guessing (a publication date is not an effective date).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.legal.jurisdiction import LifecycleStatus


class TemporalStatus(StrEnum):
    CURRENT = "current"
    HISTORICAL = "historical"
    FUTURE = "future"
    REPEALED = "repealed"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ValidityPeriod:
    valid_from: date | None
    valid_to: date | None = None
    lifecycle: LifecycleStatus = LifecycleStatus.ACTIVE

    def __post_init__(self) -> None:
        if self.valid_from and self.valid_to and self.valid_to <= self.valid_from:
            raise ValueError(f"valid_to ({self.valid_to}) must be after valid_from ({self.valid_from})")

    @property
    def is_dated(self) -> bool:
        return self.valid_from is not None

    def applies_on(self, on: date) -> bool:
        if self.valid_from is None:
            return False
        if on < self.valid_from:
            return False
        return self.valid_to is None or on < self.valid_to


def classify(period: ValidityPeriod, reference_date: date) -> TemporalStatus:
    """Classify a version relative to a reference date (usually today, or the
    date of the event the user is asking about)."""
    if period.valid_from is None:
        return TemporalStatus.UNKNOWN
    if period.applies_on(reference_date):
        return TemporalStatus.CURRENT
    if reference_date < period.valid_from:
        return TemporalStatus.FUTURE
    # reference_date >= valid_to: no longer in force on that date
    if period.lifecycle in (LifecycleStatus.REPEALED, LifecycleStatus.ANNULLED):
        return TemporalStatus.REPEALED
    return TemporalStatus.HISTORICAL


class AmbiguousVersionError(ValueError):
    """More than one version claims to apply on the same date. This indicates
    bad data; the database exclusion constraint should prevent it."""


def select_applicable[T: ValidityPeriod](versions: Sequence[T], on: date) -> T | None:
    """Return the single version applicable on `on`, or None if none is.

    None is a meaningful answer: the system must then say that it cannot
    establish the applicable version, rather than fall back to the latest one.
    """
    matches = [v for v in versions if v.applies_on(on)]
    if len(matches) > 1:
        raise AmbiguousVersionError(f"{len(matches)} versions apply on {on.isoformat()}")
    return matches[0] if matches else None
