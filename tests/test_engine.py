from scheduler.loader import Catalogue, OutcomeBook
from scheduler.models import (
    EventType,
    JobDefinition,
    JobState,
    Outcome,
    Pool,
)
from scheduler.engine import SchedulerEngine


def job(job_id, duration=1, retries=0, dependencies=()):
    return JobDefinition(job_id, duration, 5, retries, dependencies, Pool.ETL, 2000, "Q")


def run_engine(jobs, outcomes, start=0):
    return SchedulerEngine(
        Catalogue.from_jobs(jobs),
        OutcomeBook(outcomes),
        start,
    )


def test_br07_timeout_triggers_at_start_plus_3d_plus_1():
    engine = run_engine([job("J01", duration=3)], {("J01", 1): Outcome.TIMEOUT})
    timeline = engine.run()
    fail = next(event for event in timeline.events if event.action is EventType.FAIL)
    assert fail.tick == 10
    assert engine.runs["J01"].state is JobState.FAILED_FINAL


def test_br12_cutoff_allows_running_jobs_past_midnight_and_defers_downstream():
    engine = run_engine(
        [
            job("PARENT", duration=51),
            job("CHILD", duration=1, dependencies=("PARENT",)),
        ],
        {("PARENT", 1): Outcome.SUCCESS},
        start=1409,
    )
    timeline = engine.run()
    finish = next(event for event in timeline.events if event.action is EventType.FINISH)
    child_deferred = next(
        event
        for event in timeline.events
        if event.action is EventType.DEFERRED and event.job_id == "CHILD"
    )
    assert finish.tick == 1460
    assert child_deferred.tick == 1460
    assert engine.runs["CHILD"].state is JobState.DEFERRED_NEXT_DAY


def test_determinism_identical_runs():
    jobs = [
        job("B", duration=2),
        job("A", duration=1),
        job("C", duration=1, dependencies=("A", "B")),
    ]
    outcomes = {
        ("A", 1): Outcome.SUCCESS,
        ("B", 1): Outcome.SUCCESS,
        ("C", 1): Outcome.SUCCESS,
    }
    first = run_engine(jobs, outcomes).run().render()
    second = run_engine(list(reversed(jobs)), outcomes).run().render()
    assert first == second
