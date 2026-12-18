from scheduler.engine import SchedulerEngine
from scheduler.loader import Catalogue, OutcomeBook
from scheduler.models import EventType, JobDefinition, JobState, Outcome, Pool


def test_ec06_timeout_on_last_attempt_fails_and_skips_descendants():
    jobs = [
        JobDefinition("PARENT", 2, 5, 0, (), Pool.ETL, 2000, "Q"),
        JobDefinition("CHILD", 1, 5, 0, ("PARENT",), Pool.DB, 2000, "Q"),
    ]
    engine = SchedulerEngine(
        Catalogue.from_jobs(jobs),
        OutcomeBook({("PARENT", 1): Outcome.TIMEOUT}),
        0,
    )
    timeline = engine.run()
    assert engine.runs["PARENT"].state is JobState.FAILED_FINAL
    assert engine.runs["CHILD"].state is JobState.SKIPPED_UPSTREAM
    assert not any(event.action is EventType.RETRY_SCHEDULED for event in timeline.events)
    assert any(event.action is EventType.SKIP and event.job_id == "CHILD" for event in timeline.events)
