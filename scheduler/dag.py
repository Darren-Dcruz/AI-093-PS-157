"""Dependency readiness and skip propagation (BR-01)."""
from __future__ import annotations

from collections.abc import Mapping

from scheduler.loader import Catalogue
from scheduler.models import Event, EventType, JobRun, JobState


def initial_runs(catalogue: Catalogue, start: int) -> dict[str, JobRun]:
    """One JobRun per job: READY at the start tick if it has no parents, else PENDING."""
    runs = {}
    for job_id, job in catalogue.jobs.items():
        run = JobRun(job)
        if not job.dependencies:
            run.state = JobState.READY
            run.ready_since = start
        runs[job_id] = run
    return runs


def parents_done(run: JobRun, runs: Mapping[str, JobRun]) -> bool:
    return all(runs[parent].state is JobState.SUCCESS for parent in run.job.dependencies)


def unblock(runs: Mapping[str, JobRun], now: int) -> list[str]:
    """Phase 3: every PENDING job whose parents are all SUCCESS becomes READY now.

    A child of a job that finished this tick is unblocked in the same tick and can
    start straight away. A diamond child is made READY once (EC-05). No event is
    printed. Returns the ids that became READY, in job-id order.
    """
    unblocked = []
    for job_id in sorted(runs):
        run = runs[job_id]
        if run.state is JobState.PENDING and parents_done(run, runs):
            run.state = JobState.READY
            run.ready_since = now
            unblocked.append(job_id)
    return unblocked


def skip_descendants(
    failed_id: str, catalogue: Catalogue, runs: Mapping[str, JobRun], now: int
) -> list[Event]:
    """BR-01: after `failed_id` becomes FAILED_FINAL, skip every non-terminal descendant.

    Only FAILED_FINAL propagates; a FAIL with a retry left does not (EC-02).
    Descendants are handled in job-id order, all in the same tick.
    """
    events = []
    for job_id in catalogue.descendants(failed_id):
        run = runs[job_id]
        if run.is_terminal():
            continue
        run.state = JobState.SKIPPED_UPSTREAM
        reason = f"upstream {failed_id} FAILED_FINAL"
        events.append(Event(now, EventType.SKIP, job_id, run.attempt, reason))
    return events
