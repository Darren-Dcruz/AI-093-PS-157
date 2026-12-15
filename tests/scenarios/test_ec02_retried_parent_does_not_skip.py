"""EC-02: a dependency FAILs, is retried and SUCCEEDs. Children wait, nothing is skipped."""
from scheduler.dag import initial_runs, unblock
from scheduler.loader import Catalogue
from scheduler.models import JobDefinition, JobState, Pool
from scheduler.sla import SlaMonitor


def test_ec02_children_wait_for_retry_then_become_ready():
    jobs = [
        JobDefinition("J01", 20, 6, 2, (), Pool.ETL, 1200, "FINANCE"),
        JobDefinition("J02", 10, 5, 0, ("J01",), Pool.DB, 1200, "FINANCE"),
        JobDefinition("J03", 10, 5, 0, ("J02",), Pool.DB, 1200, "FINANCE"),
    ]
    runs = initial_runs(Catalogue.from_jobs(jobs), start=0)

    # Attempt 1 fails with retries left: RETRY_WAIT is not terminal, so no SKIP.
    runs["J01"].state = JobState.RETRY_WAIT
    runs["J01"].attempt = 2
    runs["J01"].retry_at = 25
    assert unblock(runs, now=20) == []
    assert runs["J02"].state is JobState.PENDING
    assert not any(run.state is JobState.SKIPPED_UPSTREAM for run in runs.values())
    assert SlaMonitor().evaluate(20, runs.values()) == []

    # Attempt 2 succeeds: the child is READY in that same tick, the grandchild waits.
    runs["J01"].state = JobState.SUCCESS
    assert unblock(runs, now=45) == ["J02"]
    assert runs["J02"].ready_since == 45
    assert runs["J03"].state is JobState.PENDING
