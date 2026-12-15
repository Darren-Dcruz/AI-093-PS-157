from scheduler.dag import initial_runs, skip_descendants, unblock
from scheduler.loader import Catalogue
from scheduler.models import Event, EventType, JobDefinition, JobState, Pool


def catalogue(**deps):
    """catalogue(A=(), B=("A",)) builds jobs A and B, where B depends on A."""
    return Catalogue.from_jobs(
        [
            JobDefinition(job_id, 10, 5, 1, tuple(parents), Pool.ETL, 600, "Q")
            for job_id, parents in deps.items()
        ]
    )


def states(runs):
    return {job_id: run.state.value for job_id, run in runs.items()}


def test_br01_jobs_without_parents_are_ready_at_start():
    runs = initial_runs(catalogue(A=(), B=("A",)), start=60)
    assert states(runs) == {"A": "READY", "B": "PENDING"}
    assert runs["A"].ready_since == 60
    assert runs["B"].ready_since is None


def test_br01_child_becomes_ready_in_tick_last_parent_succeeds():
    runs = initial_runs(catalogue(A=(), B=(), C=("A", "B")), start=0)
    runs["A"].state = JobState.SUCCESS
    assert unblock(runs, now=10) == []
    runs["B"].state = JobState.SUCCESS
    assert unblock(runs, now=25) == ["C"]
    assert runs["C"].state is JobState.READY
    assert runs["C"].ready_since == 25


def test_br01_running_or_failed_parent_keeps_child_pending():
    runs = initial_runs(catalogue(A=(), B=("A",)), start=0)
    for state in (JobState.RUNNING, JobState.RETRY_WAIT, JobState.FAILED_FINAL):
        runs["A"].state = state
        assert unblock(runs, now=5) == []
        assert runs["B"].state is JobState.PENDING


def test_br01_failed_final_skips_all_descendants_in_id_order():
    cat = catalogue(A=(), C=("A",), B=("A",), D=("C",), E=(), F=("E",))
    runs = initial_runs(cat, start=0)
    runs["A"].state = JobState.FAILED_FINAL
    events = skip_descendants("A", cat, runs, now=30)
    assert events == [
        Event(30, EventType.SKIP, "B", 1, "upstream A FAILED_FINAL"),
        Event(30, EventType.SKIP, "C", 1, "upstream A FAILED_FINAL"),
        Event(30, EventType.SKIP, "D", 1, "upstream A FAILED_FINAL"),
    ]
    assert states(runs) == {
        "A": "FAILED_FINAL",
        "B": "SKIPPED_UPSTREAM",
        "C": "SKIPPED_UPSTREAM",
        "D": "SKIPPED_UPSTREAM",
        "E": "READY",
        "F": "PENDING",
    }


def test_br01_terminal_descendants_are_not_skipped_again():
    cat = catalogue(A=(), X=(), B=("A", "X"), C=("B",))
    runs = initial_runs(cat, start=0)
    runs["X"].state = JobState.FAILED_FINAL
    skip_descendants("X", cat, runs, now=10)
    runs["A"].state = JobState.FAILED_FINAL
    assert skip_descendants("A", cat, runs, now=20) == []
