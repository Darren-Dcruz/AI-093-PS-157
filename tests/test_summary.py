from scheduler.models import Event, EventType, JobDefinition, JobRun, JobState, Pool
from scheduler.summary import RunSummary
from scheduler.timeline import Timeline


def test_summary_aggregates_queues_attempts_and_events():
    first = JobDefinition("A", 5, 1, 1, (), Pool.DB, 100, "Z")
    second = JobDefinition("B", 5, 1, 0, (), Pool.DB, 100, "A")
    runs = {
        "A": JobRun(first, state=JobState.SUCCESS, attempt=2, preempt_count=1),
        "B": JobRun(second, state=JobState.FAILED_FINAL),
    }
    timeline = Timeline(
        [
            Event(10, EventType.START, "A", 1),
            Event(12, EventType.PREEMPT, "A", 1),
            Event(12, EventType.START, "A", 1),
            Event(15, EventType.RETRY_SCHEDULED, "A", 2),
            Event(16, EventType.START, "A", 2),
            Event(20, EventType.FINISH, "A", 2),
            Event(20, EventType.START, "B", 1),
            Event(21, EventType.FAIL, "B", 1, "FINAL"),
            Event(18, EventType.SLA_AT_RISK, "A", 1),
            Event(19, EventType.SLA_MISSED, "B", 1),
        ]
    )
    summary = RunSummary(runs, timeline)
    assert list(summary.per_queue()) == ["A", "Z"]
    assert summary.per_queue()["Z"] == {
        "jobs": 1,
        "SUCCESS": 1,
        "FAILED_FINAL": 0,
        "SKIPPED_UPSTREAM": 0,
        "DEFERRED_NEXT_DAY": 0,
        "attempts": 2,
        "retries": 1,
        "preemptions": 1,
        "SLA_AT_RISK": 1,
        "SLA_MISSED": 0,
        "last_finish": "00:20",
    }
    assert summary.overall()["FAILED_FINAL"] == 1
    assert summary.overall()["attempts"] == 3
    assert "TOTAL | 2 | 1 | 1" in summary.render()
