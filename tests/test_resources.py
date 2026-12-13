import pytest

from scheduler.models import Pool
from scheduler.resources import ResourceTracker


@pytest.mark.parametrize("pool, cap", [(Pool.DB, 3), (Pool.ETL, 4), (Pool.REPORT, 2)])
def test_br02_pool_cap(make_run, pool, cap):
    tracker = ResourceTracker()
    for n in range(cap):
        tracker.allocate(make_run(f"J{n}", pool=pool))
    extra = make_run("J99", pool=pool)
    assert not tracker.can_start(extra.job)
    with pytest.raises(ValueError, match="no free slot"):
        tracker.allocate(extra)


def test_br02_global_cap_blocks_even_when_pool_has_room(make_run):
    tracker = ResourceTracker()
    pools = [Pool.DB] * 3 + [Pool.ETL] * 4 + [Pool.REPORT]
    for n, pool in enumerate(pools):
        tracker.allocate(make_run(f"J{n}", pool=pool))
    assert tracker.running_in_pool(Pool.REPORT) == 1
    assert not tracker.can_start(make_run("J99", pool=Pool.REPORT).job)


def test_br02_release_frees_both_slots(make_run):
    tracker = ResourceTracker()
    runs = [make_run(f"J{n}", pool=Pool.REPORT) for n in range(2)]
    for run in runs:
        tracker.allocate(run)
    tracker.release(runs[0])
    assert tracker.can_start(runs[0].job)


def test_br02_slot_misuse_is_rejected(make_run):
    tracker = ResourceTracker()
    run = make_run("J01")
    with pytest.raises(ValueError, match="holds no slot"):
        tracker.release(run)
    tracker.allocate(run)
    with pytest.raises(ValueError, match="already holds"):
        tracker.allocate(run)
