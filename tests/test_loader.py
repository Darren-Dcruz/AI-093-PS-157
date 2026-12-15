import json

from scheduler.loader import (
    Catalogue,
    OutcomeBook,
    load_catalogue,
    load_outcomes,
    parse_catalogue,
    parse_outcome_rows,
)
from scheduler.models import JobDefinition, Outcome, Pool

JOBS = {
    "jobs": [
        {
            "id": "J02",
            "duration": 10,
            "priority": 9,
            "max_retries": 0,
            "dependencies": ["J01", "J01"],
            "pool": "DB",
            "sla_deadline": "07:00",
            "queue": "OPS",
        },
        {
            "id": "J01",
            "duration": 20,
            "priority": 6,
            "max_retries": 2,
            "dependencies": [],
            "pool": "ETL",
            "sla_deadline": "06:30",
            "queue": "FINANCE",
        },
    ]
}


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text)
    return path


def test_catalogue_becomes_job_definitions(tmp_path):
    catalogue, issues = load_catalogue(write(tmp_path, "jobs.json", json.dumps(JOBS)))
    assert [issue.code for issue in issues] == ["V-12"]
    assert list(catalogue.jobs) == ["J01", "J02"]
    assert catalogue.jobs["J02"] == JobDefinition(
        "J02", 10, 9, 0, ("J01",), Pool.DB, 420, "OPS"
    )
    assert catalogue.children == {"J01": ["J02"], "J02": []}


def test_invalid_catalogue_gives_no_catalogue():
    bad = json.dumps({"jobs": [{**JOBS["jobs"][1], "dependencies": ["J01"]}]})
    catalogue, issues = parse_catalogue(bad)
    assert catalogue is None
    assert [issue.code for issue in issues] == ["V-09"]


def test_catalogue_not_json():
    catalogue, issues = parse_catalogue("{nope")
    assert catalogue is None
    assert [issue.code for issue in issues] == ["V-02"]


def test_v18_unreadable_catalogue(tmp_path):
    catalogue, issues = load_catalogue(tmp_path / "missing.json")
    assert catalogue is None
    assert [issue.code for issue in issues] == ["V-18"]


def test_descendants_are_transitive_and_sorted():
    def job(job_id, *deps):
        return JobDefinition(job_id, 10, 5, 0, deps, Pool.ETL, 600, "Q")

    catalogue = Catalogue.from_jobs(
        [job("A"), job("C", "A"), job("B", "A"), job("D", "B", "C"), job("E", "D")]
    )
    assert catalogue.descendants("A") == ["B", "C", "D", "E"]
    assert catalogue.descendants("D") == ["E"]
    assert catalogue.descendants("E") == []


def test_outcome_rows_skip_header_and_blank_lines():
    rows, issues = parse_outcome_rows("job_id,attempt,result\n\nJ01, 1 ,FAIL\nJ01,2\n")
    assert [(row.line, row.job_id, row.attempt, row.result) for row in rows] == [
        (3, "J01", "1", "FAIL")
    ]
    assert [issue.code for issue in issues] == ["V-18"]


def test_outcomes_load_into_book(tmp_path):
    catalogue, _ = parse_catalogue(json.dumps(JOBS))
    book, issues = load_outcomes(
        write(tmp_path, "out.csv", "J01,1,FAIL\nJ01,2,SUCCESS\n"), catalogue
    )
    assert issues == []
    assert book.result_for("J01", 1) is Outcome.FAIL
    assert book.result_for("J01", 2) is Outcome.SUCCESS


def test_invalid_outcomes_give_no_book(tmp_path):
    catalogue, _ = parse_catalogue(json.dumps(JOBS))
    book, issues = load_outcomes(write(tmp_path, "out.csv", "J77,1,FAIL\n"), catalogue)
    assert book is None
    assert [issue.code for issue in issues] == ["V-13"]


def test_v17_missing_row_is_success_with_one_warning():
    book = OutcomeBook({})
    assert book.result_for("J01", 1) is Outcome.SUCCESS
    assert book.result_for("J01", 1) is Outcome.SUCCESS
    assert [issue.code for issue in book.warnings] == ["V-17"]
