"""Chooses which READY jobs start in a tick (BR-03 order, BR-04 ageing)."""
from __future__ import annotations

from collections.abc import Iterable

from scheduler.models import Event, EventType, JobRun, JobState
from scheduler.resources import ResourceTracker

MAX_PRIORITY = 9
AGEING_MINUTES = 15


class Dispatcher:
    def effective_priority(self, run: JobRun, now: int) -> int:
        """BR-04: +1 per full 15 minutes in READY, capped at 9."""
        if run.state is JobState.RUNNING:
            return run.frozen_priority  # ageing stops once the job starts (D-05)
        waited = now - run.ready_since
        return min(MAX_PRIORITY, run.job.priority + waited // AGEING_MINUTES)

    def order(self, ready: Iterable[JobRun], now: int) -> list[JobRun]:
        """BR-03: effective priority (high first), then deadline, then job id."""
        return sorted(
            ready,
            key=lambda run: (
                -self.effective_priority(run, now),
                run.job.sla_deadline,
                run.job.id,
            ),
        )

    def dispatch(
        self, now: int, runs: Iterable[JobRun], tracker: ResourceTracker
    ) -> list[Event]:
        """Start every READY job that fits, in BR-03 order, and return the events.

        The engine must not call this at or after the 23:30 cut-off (BR-12).
        """
        events = []
        ready = [run for run in runs if run.state is JobState.READY]
        for run in self.order(ready, now):
            # Week 3: fairness (BR-11) goes before this check, pre-emption (BR-09) after.
            if not tracker.can_start(run.job):
                continue  # a lower job may still fit another pool (D-06)
            priority = self.effective_priority(run, now)
            tracker.allocate(run)
            run.state = JobState.RUNNING
            run.started_at = now
            run.frozen_priority = priority
            reason = f"eff={priority} pool={run.job.pool.value} queue={run.job.queue}"
            events.append(Event(now, EventType.START, run.job.id, run.attempt, reason))
        return events
