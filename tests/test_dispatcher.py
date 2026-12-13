import pytest

from scheduler.dispatcher import Dispatcher
from scheduler.models import Event, EventType, JobState, Pool
from scheduler.resources import ResourceTracker


def ids(runs):
    return [run.job.id for run in runs]


def test_br03_priority_then_deadline_then_id(make_run):
    runs = [
        make_run("J04", priority=5, deadline=400),
        make_run("J03", priority=5, deadline=400),
        make_run("J02", priority=5, deadline=300),
        make_run("J05", priority=8, deadline=900),
    ]
    assert ids(Dispatcher().order(runs, now=0)) == ["J05", "J02", "J03", "J04"]


@pytest.mark.parametrize(
    "base, waited, expected",
    [(3, 0, 3), (3, 14, 3), (3, 15, 4), (3, 45, 6), (8, 60, 9), (9, 15, 9)],
)
def test_br04_ageing(make_run, base, waited, expected):
    run = make_run("J01", priority=base, ready_since=100)
    assert Dispatcher().effective_priority(run, now=100 + waited) == expected


def test_br04_priority_is_frozen_at_start(make_run):
    run = make_run("J01", priority=3)
    dispatcher = Dispatcher()
    dispatcher.dispatch(15, [run], ResourceTracker())
    assert dispatcher.effective_priority(run, now=300) == 4


@pytest.mark.parametrize(
    "aged_deadline, expected", [(300, ["J09", "J01"]), (400, ["J01", "J09"])]
)
def test_ec04_aged_job_ties_then_deadline_then_id(make_run, aged_deadline, expected):
    aged = make_run("J09", priority=3, deadline=aged_deadline, ready_since=0)
    fresh = make_run("J01", priority=6, deadline=400, ready_since=45)
    assert ids(Dispatcher().order([fresh, aged], now=45)) == expected


def test_br03_dispatch_starts_job_and_reports_it(make_run):
    run = make_run("J01", priority=6)
    tracker = ResourceTracker()
    events = Dispatcher().dispatch(30, [run], tracker)
    assert events == [
        Event(30, EventType.START, "J01", 1, "eff=8 pool=ETL queue=FINANCE")
    ]
    assert run.state is JobState.RUNNING
    assert run.started_at == 30
    assert tracker.running_in_pool(Pool.ETL) == 1


def test_br03_blocked_job_waits_while_lower_job_in_other_pool_starts(make_run):
    reports = [make_run(f"J0{n}", priority=8, pool=Pool.REPORT) for n in range(3)]
    low = make_run("J09", priority=1, pool=Pool.DB)
    events = Dispatcher().dispatch(0, [low, *reports], ResourceTracker())
    assert [event.job_id for event in events] == ["J00", "J01", "J09"]
    assert reports[2].state is JobState.READY


def test_br03_only_ready_jobs_are_dispatched(make_run):
    run = make_run("J01")
    run.state = JobState.PENDING
    assert Dispatcher().dispatch(0, [run], ResourceTracker()) == []
