import pytest

from scheduler.validation import (
    ERROR,
    WARNING,
    OutcomeRow,
    find_cycles,
    parse_hhmm,
    validate_catalogue,
    validate_outcomes,
)


def job(job_id, deps=(), **fields):
    raw = {
        "id": job_id,
        "duration": 20,
        "priority": 5,
        "max_retries": 1,
        "dependencies": list(deps),
        "pool": "ETL",
        "sla_deadline": "06:30",
        "queue": "FINANCE",
    }
    raw.update(fields)
    return raw


def codes(issues):
    return [issue.code for issue in issues]


def test_valid_catalogue_has_no_issues():
    assert validate_catalogue({"jobs": [job("J01"), job("J02", ["J01"])]}) == []


def test_v01_duplicate_id():
    assert codes(validate_catalogue({"jobs": [job("J01"), job("J01")]})) == ["V-01"]


@pytest.mark.parametrize("raw", [[], {"jobs": {}}, {"tasks": []}])
def test_v02_bad_top_level(raw):
    assert codes(validate_catalogue(raw)) == ["V-02"]


def test_v02_missing_fields_and_wrong_types():
    broken = job("J01", dependencies="J02")
    del broken["duration"]
    issues = validate_catalogue({"jobs": [broken, "not a job", {"duration": 5}]})
    assert codes(issues) == ["V-02", "V-02", "V-02", "V-02"]
    assert all(issue.severity == ERROR for issue in issues)


def test_v02_dependencies_field_is_optional():
    raw = job("J01")
    del raw["dependencies"]
    assert validate_catalogue({"jobs": [raw]}) == []


@pytest.mark.parametrize(
    "field, value, code",
    [
        ("duration", 0, "V-03"),
        ("duration", "20", "V-03"),
        ("duration", 2.5, "V-03"),
        ("priority", 0, "V-04"),
        ("priority", 10, "V-04"),
        ("priority", True, "V-04"),
        ("max_retries", -1, "V-05"),
        ("pool", "GPU", "V-06"),
        ("sla_deadline", "24:00", "V-07"),
        ("sla_deadline", "6:30", "V-07"),
        ("sla_deadline", 390, "V-07"),
        ("queue", "  ", "V-08"),
    ],
)
def test_v03_to_v08_bad_field_values(field, value, code):
    assert codes(validate_catalogue({"jobs": [job("J01", **{field: value})]})) == [code]


def test_v08_queue_missing():
    raw = job("J01")
    del raw["queue"]
    assert codes(validate_catalogue({"jobs": [raw]})) == ["V-08"]


def test_v09_self_loop():
    assert codes(validate_catalogue({"jobs": [job("J01", ["J01"])]})) == ["V-09"]


def test_v10_unknown_dependency():
    issues = validate_catalogue({"jobs": [job("J01", ["J99"])]})
    assert codes(issues) == ["V-10"]
    assert "J99" in issues[0].message


def test_v11_direct_cycle_printed_with_path():
    issues = validate_catalogue({"jobs": [job("J01", ["J02"]), job("J02", ["J01"])]})
    assert codes(issues) == ["V-11"]
    assert issues[0].message == "cycle J01 → J02 → J01"


def test_v11_cycle_three_levels_deep():
    graph = {"J01": [], "J04": ["J09"], "J09": ["J12"], "J12": ["J04", "J01"]}
    assert find_cycles(graph) == [["J04", "J09", "J12", "J04"]]


def test_v11_diamond_is_not_a_cycle():
    graph = {"A": [], "B": ["A"], "C": ["A"], "D": ["B", "C"]}
    assert find_cycles(graph) == []


def test_v12_repeated_dependency_is_a_warning():
    issues = validate_catalogue({"jobs": [job("J01"), job("J02", ["J01", "J01"])]})
    assert codes(issues) == ["V-12"]
    assert issues[0].severity == WARNING


def test_all_errors_are_reported_together():
    jobs = [job("J01", ["J01"], priority=0), job("J02", ["J99"], pool="X"), job("J01")]
    assert sorted(codes(validate_catalogue({"jobs": jobs}))) == [
        "V-01", "V-04", "V-06", "V-09", "V-10",
    ]


@pytest.mark.parametrize(
    "text, minutes",
    [("00:00", 0), ("06:30", 390), ("23:59", 1439), ("24:00", None), ("06:60", None)],
)
def test_v07_parse_hhmm(text, minutes):
    assert parse_hhmm(text) == minutes


LIMITS = {"J01": 2, "J02": 0}


def rows(*cells):
    return [OutcomeRow(n, *row) for n, row in enumerate(cells, start=1)]


def test_valid_outcomes_are_returned():
    issues, outcomes = validate_outcomes(
        rows(("J01", "1", "FAIL"), ("J01", "2", "timeout"), ("J02", "1", "SUCCESS")),
        LIMITS,
    )
    assert issues == []
    assert {key: value.value for key, value in outcomes.items()} == {
        ("J01", 1): "FAIL",
        ("J01", 2): "TIMEOUT",
        ("J02", 1): "SUCCESS",
    }


def test_v13_unknown_job():
    assert codes(validate_outcomes(rows(("J99", "1", "FAIL")), LIMITS)[0]) == ["V-13"]


def test_v14_bad_result():
    assert codes(validate_outcomes(rows(("J01", "1", "DONE")), LIMITS)[0]) == ["V-14"]


def test_v15_duplicate_row():
    issues, _ = validate_outcomes(
        rows(("J01", "1", "FAIL"), ("J01", "1", "SUCCESS")), LIMITS
    )
    assert codes(issues) == ["V-15"]


@pytest.mark.parametrize("attempt", ["0", "4"])
def test_v16_attempt_out_of_range_is_ignored(attempt):
    issues, outcomes = validate_outcomes(rows(("J01", attempt, "FAIL")), LIMITS)
    assert codes(issues) == ["V-16"]
    assert issues[0].severity == WARNING
    assert outcomes == {}


def test_v18_attempt_not_a_number():
    assert codes(validate_outcomes(rows(("J01", "x", "FAIL")), LIMITS)[0]) == ["V-18"]
