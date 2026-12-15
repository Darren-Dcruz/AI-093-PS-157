"""SLA alerts (BR-08): SLA_AT_RISK and SLA_MISSED, each raised at most once per job."""
from __future__ import annotations

from collections.abc import Iterable

from scheduler.models import Event, EventType, JobRun, JobState

AT_RISK_MARGIN = 15


def hhmm(minutes: int) -> str:
    """390 -> '06:30'. Times past midnight print as 24:05 (D-14)."""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


class SlaMonitor:
    def predicted_finish(self, run: JobRun, now: int) -> int:
        """now + remaining duration + pending backoff, taken literally from BR-08."""
        duration = run.job.duration
        if run.state is JobState.RUNNING:
            remaining = max(0, run.started_at + duration - now)
        else:
            remaining = duration  # own duration only, not the upstream path (D-16)
        backoff = run.retry_at - now if run.state is JobState.RETRY_WAIT else 0
        return now + remaining + max(0, backoff)

    def missed(self, run: JobRun, now: int) -> Event | None:
        """Raise SLA_MISSED once. Also used by the 23:30 cut-off for deferred jobs."""
        if run.missed_raised or run.state is JobState.SUCCESS:
            return None
        run.missed_raised = True
        reason = f"deadline={hhmm(run.job.sla_deadline)} now={hhmm(now)}"
        return Event(now, EventType.SLA_MISSED, run.job.id, run.attempt, reason)

    def evaluate(self, now: int, runs: Iterable[JobRun]) -> list[Event]:
        """Phase 6: check every job that is not SUCCESS, in job-id order.

        MISSED is checked for every such job, including FAILED_FINAL and SKIPPED
        (D-08). AT_RISK only for non-terminal jobs, and never once MISSED is raised.
        If both hold in the same tick, only SLA_MISSED is printed.
        """
        events = []
        for run in sorted(runs, key=lambda run: run.job.id):
            if run.state is JobState.SUCCESS:
                continue
            deadline = run.job.sla_deadline
            if now > deadline:
                event = self.missed(run, now)
                if event is not None:
                    events.append(event)
                continue
            if run.missed_raised or run.at_risk_raised or run.is_terminal():
                continue
            predicted = self.predicted_finish(run, now)
            if predicted > deadline - AT_RISK_MARGIN:
                run.at_risk_raised = True
                reason = f"predicted={hhmm(predicted)} deadline={hhmm(deadline)}"
                events.append(
                    Event(now, EventType.SLA_AT_RISK, run.job.id, run.attempt, reason)
                )
        return events
