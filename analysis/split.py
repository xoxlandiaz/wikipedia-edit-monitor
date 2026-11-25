"""Chronological split, fixed on 2026-11-24 before any test-day label outcome was read.

Approved plan, section 5: training = first 10 days, validation = next 4 days, test = last 4 days.
Days are complete UTC days of `event_ts`; the partial days 22 Oct and 19 Nov are outside the split
(22 Oct is used only as editor history). The plan's two-day gap is too short for 54 h labels
(approval, clarification 2); here validation labels are final by 8 Nov 06:00 UTC, a week before the
test period starts.
"""
from dataclasses import dataclass
from datetime import datetime, timezone

from . import config


def _utc(year, month, day):
    return datetime(year, month, day, tzinfo=timezone.utc).timestamp()


@dataclass(frozen=True)
class Part:
    name: str
    start: float      # inclusive, Unix seconds
    end: float        # exclusive

    @property
    def days(self):
        return round((self.end - self.start) / config.DAY_S)

    def __contains__(self, event_ts):
        return self.start <= event_ts < self.end


TRAIN = Part("train", _utc(2026, 10, 23), _utc(2026, 11, 2))
VALIDATION = Part("validation", _utc(2026, 11, 2), _utc(2026, 11, 6))
GAP = Part("gap", _utc(2026, 11, 6), _utc(2026, 11, 15))
TEST = Part("test", _utc(2026, 11, 15), _utc(2026, 11, 19))

PARTS = {p.name: p for p in (TRAIN, VALIDATION, GAP, TEST)}

if VALIDATION.end + config.LABEL_CLOSE_S > TEST.start:
    raise AssertionError("validation labels must be final before the test period starts")


def part_of(event_ts):
    """Name of the split part, or None for the partial first and last collection days."""
    for part in PARTS.values():
        if event_ts in part:
            return part.name
    return None
