"""Rendering of the ordered simulation event stream."""
from __future__ import annotations

from collections.abc import Iterable

from scheduler.clock import SimClock
from scheduler.models import Event


class Timeline:
    def __init__(self, events: Iterable[Event] | None = None) -> None:
        self.events = list(events or ())

    def append(self, event: Event) -> None:
        self.events.append(event)

    def extend(self, events: Iterable[Event]) -> None:
        self.events.extend(events)

    def render(self) -> str:
        rows = ["TICK | ACTION | JOB | ATTEMPT | REASON"]
        rows.extend(
            f"{SimClock.fmt(event.tick)} | {event.action.value} | {event.job_id} | "
            f"{event.attempt} | {event.reason}"
            for event in self.events
        )
        return "\n".join(rows) + "\n"
