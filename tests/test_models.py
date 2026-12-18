from scheduler.loader import Catalogue
from scheduler.models import (
    Event,
    EventType,
    Catalogue as ModelCatalogue,
    JobDefinition,
    JobRun,
    JobState,
    OutcomeBook,
    Outcome,
    Pool,
)


def job(job_id, *dependencies):
    return JobDefinition(job_id, 10, 5, 1, dependencies, Pool.ETL, 600, "Q")


def test_catalogue_orders_jobs_children_and_transitive_descendants():
    catalogue = ModelCatalogue.from_jobs(
        [job("D", "B", "C"), job("C", "A"), job("B", "A"), job("A")]
    )
    assert list(catalogue.jobs) == ["A", "B", "C", "D"]
    assert catalogue.children == {"A": ["B", "C"], "B": ["D"], "C": ["D"], "D": []}
    assert catalogue.descendants("A") == ["B", "C", "D"]


def test_outcome_book_missing_row_defaults_to_success_and_warns(capsys):
    book = OutcomeBook({})
    assert book.result_for("J01", 1) is Outcome.SUCCESS
    assert book.result_for("J01", 1) is Outcome.SUCCESS
    assert [issue.code for issue in book.warnings] == ["V-17"]
    assert capsys.readouterr().err.count("WARNING V-17") == 1


def test_job_run_terminal_states():
    run = JobRun(job("J01"))
    assert not run.is_terminal()
    for state in (
        JobState.SUCCESS,
        JobState.FAILED_FINAL,
        JobState.SKIPPED_UPSTREAM,
        JobState.DEFERRED_NEXT_DAY,
    ):
        run.state = state
        assert run.is_terminal()
    run.state = JobState.RETRY_WAIT
    assert not run.is_terminal()


def test_event_is_frozen():
    event = Event(0, EventType.START, "J01", 1)
    try:
        event.reason = "changed"
    except AttributeError:
        pass
    else:
        raise AssertionError("Event should be immutable")
