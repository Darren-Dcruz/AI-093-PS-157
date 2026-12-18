from scheduler.engine import SchedulerEngine
from scheduler.loader import Catalogue, OutcomeBook
from scheduler.models import EventType, JobDefinition, JobState, Outcome, Pool


def test_ec03_retry_at_cutoff_is_deferred_without_waiting():
    job = JobDefinition("J01", 1, 5, 1, (), Pool.ETL, 2000, "Q")
    engine = SchedulerEngine(
        Catalogue.from_jobs([job]),
        OutcomeBook({("J01", 1): Outcome.FAIL}),
        1404,
    )
    timeline = engine.run()
    actions = [(event.action, event.tick) for event in timeline.events]
    assert (EventType.RETRY_SCHEDULED, 1405) in actions
    assert (EventType.DEFERRED, 1405) in actions
    assert engine.runs["J01"].state is JobState.DEFERRED_NEXT_DAY
    assert engine.runs["J01"].retry_at is None
