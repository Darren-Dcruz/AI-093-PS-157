"""Six-phase deterministic dependency-aware job scheduler."""
from __future__ import annotations

from collections.abc import Iterable

from scheduler.clock import CUTOFF_TICK, SimClock
from scheduler.dag import initial_runs, skip_descendants, unblock
from scheduler.dispatcher import Dispatcher
from scheduler.loader import Catalogue, OutcomeBook
from scheduler.models import Event, EventType, JobRun, JobState, Outcome
from scheduler.resources import ResourceTracker
from scheduler.retry import RetryPolicy
from scheduler.sla import SlaMonitor
from scheduler.summary import RunSummary
from scheduler.timeline import Timeline


class SchedulerEngine:
    def __init__(
        self,
        catalogue: Catalogue,
        outcomes: OutcomeBook,
        start: int,
        dispatcher: Dispatcher | None = None,
        tracker: ResourceTracker | None = None,
        sla_monitor: SlaMonitor | None = None,
    ) -> None:
        self.catalogue = catalogue
        self.outcomes = outcomes
        self.clock = SimClock(start)
        self.runs = initial_runs(catalogue, start)
        self.dispatcher = dispatcher or Dispatcher()
        self.tracker = tracker or ResourceTracker()
        self.sla_monitor = sla_monitor or SlaMonitor()
        self.timeline = Timeline()
        self._has_run = False

    def run(self) -> Timeline:
        if self._has_run:
            return self.timeline
        self._has_run = True

        while True:
            tick = self.clock.now
            self._complete_jobs(tick)
            self._release_retries(tick)
            unblock(self.runs, tick)

            if tick >= CUTOFF_TICK:
                self._defer_ready(tick)
            else:
                self.timeline.extend(
                    self.dispatcher.dispatch(tick, self._ordered_runs(), self.tracker)
                )

            if self.sla_monitor is not None:
                self.timeline.extend(
                    self.sla_monitor.evaluate(tick, self._ordered_runs())
                )

            if not any(
                run.state in (JobState.RUNNING, JobState.READY, JobState.RETRY_WAIT)
                for run in self._ordered_runs()
            ):
                self._defer_pending(tick)
                break
            self.clock.advance()
        return self.timeline

    def summary(self) -> RunSummary:
        return RunSummary(self.runs, self.timeline)

    def _ordered_runs(self) -> list[JobRun]:
        return [self.runs[job_id] for job_id in sorted(self.runs)]

    def _complete_jobs(self, tick: int) -> None:
        for run in self._ordered_runs():
            if run.state is not JobState.RUNNING:
                continue
            outcome = self.outcomes.result_for(run.job.id, run.attempt)
            elapsed = 3 * run.job.duration + 1 if outcome is Outcome.TIMEOUT else run.job.duration
            if run.started_at + elapsed != tick:
                continue

            self.tracker.release(run)
            if outcome is Outcome.SUCCESS:
                run.state = JobState.SUCCESS
                self.timeline.append(
                    Event(tick, EventType.FINISH, run.job.id, run.attempt, "SUCCESS")
                )
                continue

            if RetryPolicy.has_retry_left(run):
                self.timeline.append(
                    Event(tick, EventType.FAIL, run.job.id, run.attempt, outcome.value)
                )
                retry_at = tick + RetryPolicy.backoff(run.attempt, outcome)
                run.attempt += 1
                run.retry_at = retry_at
                self.timeline.append(
                    Event(
                        tick,
                        EventType.RETRY_SCHEDULED,
                        run.job.id,
                        run.attempt,
                        f"retry_at={SimClock.fmt(retry_at)}",
                    )
                )
                if retry_at >= CUTOFF_TICK:
                    run.state = JobState.DEFERRED_NEXT_DAY
                    run.retry_at = None
                    self.timeline.append(
                        Event(tick, EventType.DEFERRED, run.job.id, run.attempt, "cutoff")
                    )
                    self._raise_missed(run, tick)
                else:
                    run.state = JobState.RETRY_WAIT
                continue

            run.state = JobState.FAILED_FINAL
            self.timeline.append(
                Event(
                    tick,
                    EventType.FAIL,
                    run.job.id,
                    run.attempt,
                    f"{outcome.value} FINAL",
                )
            )
            self.timeline.extend(
                skip_descendants(run.job.id, self.catalogue, self.runs, tick)
            )

    def _release_retries(self, tick: int) -> None:
        for run in self._ordered_runs():
            if run.state is JobState.RETRY_WAIT and run.retry_at == tick:
                run.state = JobState.READY
                run.ready_since = tick
                run.retry_at = None

    def _defer_ready(self, tick: int) -> None:
        for run in self._ordered_runs():
            if run.state is JobState.READY:
                run.state = JobState.DEFERRED_NEXT_DAY
                self.timeline.append(
                    Event(tick, EventType.DEFERRED, run.job.id, run.attempt, "cutoff")
                )
                self._raise_missed(run, tick)

    def _defer_pending(self, tick: int) -> None:
        for run in self._ordered_runs():
            if run.state is JobState.PENDING:
                run.state = JobState.DEFERRED_NEXT_DAY
                self.timeline.append(
                    Event(tick, EventType.DEFERRED, run.job.id, run.attempt, "upstream pending")
                )
                self._raise_missed(run, tick)

    def _raise_missed(self, run: JobRun, tick: int) -> None:
        event = self.sla_monitor.missed(run, tick)
        if event is not None:
            self.timeline.append(event)
