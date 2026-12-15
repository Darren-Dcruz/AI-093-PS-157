"""EC-05: diamond dependency where both parents finish in the same tick."""
from scheduler.dag import initial_runs, unblock
from scheduler.loader import Catalogue
from scheduler.models import JobDefinition, JobState, Pool


def test_ec05_child_becomes_ready_once_in_the_same_tick():
    def job(job_id, *deps):
        return JobDefinition(job_id, 10, 5, 0, deps, Pool.ETL, 600, "OPS")

    runs = initial_runs(
        Catalogue.from_jobs([job("A"), job("B", "A"), job("C", "A"), job("D", "B", "C")]),
        start=0,
    )
    runs["A"].state = JobState.SUCCESS
    assert unblock(runs, now=10) == ["B", "C"]

    runs["B"].state = JobState.SUCCESS
    runs["C"].state = JobState.SUCCESS
    assert unblock(runs, now=20) == ["D"]
    assert runs["D"].state is JobState.READY
    assert runs["D"].ready_since == 20
    assert unblock(runs, now=20) == []  # never made READY twice
