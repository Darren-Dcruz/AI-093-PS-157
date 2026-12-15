"""Input checks V-01 to V-17, run before any scheduling.

Every check runs and every problem is collected, so the user sees all of them at
once. Errors stop the program (exit code 2); warnings are printed and the run goes on.
V-18 (command file) lives in cli.py.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from scheduler.models import Outcome, Pool

ERROR = "ERROR"
WARNING = "WARNING"

_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_POOLS = {pool.value for pool in Pool}
_RESULTS = {outcome.value for outcome in Outcome}


@dataclass(frozen=True)
class Issue:
    code: str
    severity: str
    message: str

    def __str__(self) -> str:
        return f"{self.severity} {self.code}: {self.message}"


def has_errors(issues: Iterable[Issue]) -> bool:
    return any(issue.severity == ERROR for issue in issues)


def parse_hhmm(text: object) -> int | None:
    """'06:30' -> 390. Returns None unless the text is a valid HH:MM (V-07)."""
    if not isinstance(text, str):
        return None
    match = _HHMM.match(text)
    if match is None:
        return None
    return int(match.group(1)) * 60 + int(match.group(2))


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_catalogue(raw: object) -> list[Issue]:
    """Check the parsed catalogue JSON. Fields are checked per job, then the graph."""
    if not isinstance(raw, Mapping) or not isinstance(raw.get("jobs"), list):
        return [Issue("V-02", ERROR, 'catalogue must be an object with a "jobs" list')]

    issues: list[Issue] = []
    graph: dict[str, list[str]] = {}  # job id -> its usable dependencies

    for index, job in enumerate(raw["jobs"]):
        where = f"jobs[{index}]"
        if not isinstance(job, Mapping):
            issues.append(Issue("V-02", ERROR, f"{where} is not an object"))
            continue
        job_id = job.get("id")
        if not isinstance(job_id, str) or not job_id.strip():
            issues.append(Issue("V-02", ERROR, f"{where}: id missing or not a string"))
            continue
        where = job_id
        if job_id in graph:
            issues.append(Issue("V-01", ERROR, f"duplicate job id {job_id}"))
            continue
        issues.extend(_check_fields(job, where))
        graph[job_id] = _check_dependency_list(job, where, issues)

    for job_id, deps in graph.items():
        usable = []
        for dep in deps:
            if dep == job_id:
                issues.append(Issue("V-09", ERROR, f"{job_id} depends on itself"))
            elif dep not in graph:
                issues.append(
                    Issue("V-10", ERROR, f"{job_id} depends on unknown job {dep}")
                )
            else:
                usable.append(dep)
        graph[job_id] = usable

    for cycle in find_cycles(graph):
        issues.append(Issue("V-11", ERROR, "cycle " + " → ".join(cycle)))
    return issues


def _check_fields(job: Mapping, where: str) -> list[Issue]:
    issues = []
    for field in ("duration", "priority", "max_retries", "pool", "sla_deadline"):
        if field not in job:
            issues.append(Issue("V-02", ERROR, f"{where}: {field} missing"))

    duration = job.get("duration")
    if "duration" in job and not (_is_int(duration) and duration > 0):
        issues.append(
            Issue("V-03", ERROR, f"{where}: duration {duration!r} is not a positive integer")
        )
    priority = job.get("priority")
    if "priority" in job and not (_is_int(priority) and 1 <= priority <= 9):
        issues.append(
            Issue("V-04", ERROR, f"{where}: priority {priority!r} is not an integer 1-9")
        )
    retries = job.get("max_retries")
    if "max_retries" in job and not (_is_int(retries) and retries >= 0):
        issues.append(
            Issue("V-05", ERROR, f"{where}: max_retries {retries!r} is not an integer >= 0")
        )
    pool = job.get("pool")
    if "pool" in job and pool not in _POOLS:
        issues.append(
            Issue("V-06", ERROR, f"{where}: pool {pool!r} is not one of DB, ETL, REPORT")
        )
    deadline = job.get("sla_deadline")
    if "sla_deadline" in job and parse_hhmm(deadline) is None:
        issues.append(
            Issue("V-07", ERROR, f"{where}: sla_deadline {deadline!r} is not a valid HH:MM")
        )
    queue = job.get("queue")
    if not isinstance(queue, str) or not queue.strip():
        issues.append(Issue("V-08", ERROR, f"{where}: queue missing or empty"))
    return issues


def _check_dependency_list(job: Mapping, where: str, issues: list[Issue]) -> list[str]:
    """A missing dependencies field means no dependencies. Repeats are dropped (V-12)."""
    deps = job.get("dependencies", [])
    if not isinstance(deps, list) or not all(isinstance(dep, str) for dep in deps):
        issues.append(
            Issue("V-02", ERROR, f"{where}: dependencies must be a list of job ids")
        )
        return []
    unique: list[str] = []
    for dep in deps:
        if dep in unique:
            issues.append(
                Issue("V-12", WARNING, f"{where}: dependency {dep} listed twice, ignored")
            )
        else:
            unique.append(dep)
    return unique


def find_cycles(graph: Mapping[str, Iterable[str]]) -> list[list[str]]:
    """V-11: iterative three-colour DFS over dependency edges, jobs in id order.

    Reaching a grey (in-progress) job is a back edge; the cycle is the stack from
    that job back to itself, e.g. ['J04', 'J09', 'J12', 'J04'].
    """
    white, grey, black = 0, 1, 2
    colour = {job_id: white for job_id in graph}
    cycles: list[list[str]] = []

    for root in sorted(graph):
        if colour[root] != white:
            continue
        colour[root] = grey
        path = [root]
        stack = [iter(sorted(graph[root]))]
        while stack:
            child = next(stack[-1], None)
            if child is None:
                colour[path.pop()] = black
                stack.pop()
            elif colour.get(child) == grey:
                cycles.append(path[path.index(child):] + [child])
            elif colour.get(child) == white:
                colour[child] = grey
                path.append(child)
                stack.append(iter(sorted(graph[child])))
    return cycles


@dataclass(frozen=True)
class OutcomeRow:
    """One raw line of the outcome file, before checking."""

    line: int
    job_id: str
    attempt: str
    result: str


def validate_outcomes(
    rows: Iterable[OutcomeRow], max_retries: Mapping[str, int]
) -> tuple[list[Issue], dict[tuple[str, int], Outcome]]:
    """Check outcome rows (V-13 to V-16) and return the usable ones.

    `max_retries` maps each catalogue job id to its retry limit.
    """
    issues: list[Issue] = []
    outcomes: dict[tuple[str, int], Outcome] = {}
    for row in rows:
        where = f"outcome line {row.line}"
        if row.job_id not in max_retries:
            issues.append(Issue("V-13", ERROR, f"{where}: unknown job id {row.job_id}"))
            continue
        result = row.result.upper()
        if result not in _RESULTS:
            issues.append(
                Issue(
                    "V-14", ERROR,
                    f"{where}: result {row.result!r} is not SUCCESS, FAIL or TIMEOUT",
                )
            )
            continue
        try:
            attempt = int(row.attempt)
        except ValueError:
            issues.append(
                Issue("V-18", ERROR, f"{where}: attempt {row.attempt!r} is not a number")
            )
            continue
        if not 1 <= attempt <= max_retries[row.job_id] + 1:
            issues.append(
                Issue(
                    "V-16", WARNING,
                    f"{where}: {row.job_id} attempt {attempt} is outside "
                    f"1..{max_retries[row.job_id] + 1}, row ignored",
                )
            )
            continue
        key = (row.job_id, attempt)
        if key in outcomes:
            issues.append(
                Issue("V-15", ERROR, f"{where}: second row for {row.job_id} attempt {attempt}")
            )
            continue
        outcomes[key] = Outcome(result)
    return issues, outcomes
