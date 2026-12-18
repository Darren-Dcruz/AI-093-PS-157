"""Deterministic simulated time helpers."""
from __future__ import annotations

import re

CUTOFF_TICK = 23 * 60 + 30
_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class SimClock:
    def __init__(self, start_time: int = 0) -> None:
        self.now = start_time

    def advance(self) -> int:
        self.now += 1
        return self.now

    @staticmethod
    def fmt(minutes: int) -> str:
        return f"{minutes // 60:02d}:{minutes % 60:02d}"

    @staticmethod
    def parse(hhmm: str) -> int:
        if not isinstance(hhmm, str):
            raise ValueError(f"invalid time: {hhmm!r}")
        match = _TIME_PATTERN.fullmatch(hhmm)
        if match is None:
            raise ValueError(f"invalid time: {hhmm!r}")
        return int(match.group(1)) * 60 + int(match.group(2))
