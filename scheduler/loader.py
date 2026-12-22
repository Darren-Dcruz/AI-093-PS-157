"""Reads the catalogue and outcome files and turns them into domain objects.

All knowledge of the file layout lives here (design §3.3): when the real sample
files arrive, only this module should need changes.
"""
from __future__ import annotations

import csv
import json
import sys
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from scheduler.models import JobDefinition, Outcome, Pool
from scheduler.validation import (
    ERROR,
    WARNING,
    Issue,
    OutcomeRow,
    has_errors,
    parse_hhmm,
    validate_catalogue,
    validate_outcomes,
)

OUTCOME_HEADER = ("job_id", "attempt", "result")


@dataclass
class Catalogue:
    """The validated job graph."""

    jobs: dict[str, JobDefinition]
    children: dict[str, list[str]]

    @classmethod
    def from_jobs(cls, jobs: list[JobDefinition]) -> Catalogue:
        by_id = {job.id: job for job in sorted(jobs, key=lambda job: job.id)}
        children: dict[str, list[str]] = {job_id: [] for job_id in by_id}
        for job in by_id.values():
            for parent in job.dependencies:
                children[parent].append(job.id)
        return cls(by_id, children)

    def descendants(self, job_id: str) -> list[str]:
        """Every job that depends on `job_id`, directly or not, in job-id order."""
        seen: set[str] = set()
        queue = deque(self.children[job_id])
        while queue:
            child = queue.popleft()
            if child not in seen:
                seen.add(child)
                queue.extend(self.children[child])
        return sorted(seen)


@dataclass
class OutcomeBook:
    """How each (job, attempt) ends. A missing row counts as SUCCESS (V-17, D-13)."""

    outcomes: dict[tuple[str, int], Outcome]
    warnings: list[Issue] = field(default_factory=list)

    def result_for(self, job_id: str, attempt: int) -> Outcome:
        outcome = self.outcomes.get((job_id, attempt))
        if outcome is not None:
            return outcome
        issue = Issue(
            "V-17", WARNING,
            f"no outcome row for {job_id} attempt {attempt}, treated as SUCCESS",
        )
        if issue not in self.warnings:
            self.warnings.append(issue)
            print(issue, file=sys.stderr)
        return Outcome.SUCCESS


def _read_text(path: str | Path, what: str) -> tuple[str | None, list[Issue]]:
    try:
        return Path(path).read_text(encoding="utf-8"), []
    except (OSError, UnicodeDecodeError) as exc:
        return None, [Issue("V-18", ERROR, f"cannot read {what} {path}: {exc}")]


def build_job(raw: dict) -> JobDefinition:
    """Turn one validated catalogue entry into a JobDefinition."""
    deps = tuple(dict.fromkeys(raw.get("dependencies", [])))  # V-12: drop repeats
    return JobDefinition(
        id=raw["id"],
        duration=raw["duration"],
        priority=raw["priority"],
        max_retries=raw["max_retries"],
        dependencies=deps,
        pool=Pool(raw["pool"]),
        sla_deadline=parse_hhmm(raw["sla_deadline"]),
        queue=raw["queue"],
    )


def parse_catalogue(text: str) -> tuple[Catalogue | None, list[Issue]]:
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, [Issue("V-02", ERROR, f"catalogue is not valid JSON: {exc}")]
    issues = validate_catalogue(raw)
    if has_errors(issues):
        return None, issues
    return Catalogue.from_jobs([build_job(job) for job in raw["jobs"]]), issues


def load_catalogue(path: str | Path) -> tuple[Catalogue | None, list[Issue]]:
    """Returns the catalogue, or None when there is any error, plus every issue."""
    text, issues = _read_text(path, "catalogue")
    if text is None:
        return None, issues
    return parse_catalogue(text)


def parse_outcome_rows(text: str) -> tuple[list[OutcomeRow], list[Issue]]:
    """CSV `job_id,attempt,result`. An optional header and blank lines are skipped."""
    rows: list[OutcomeRow] = []
    issues: list[Issue] = []
    for line_no, cells in enumerate(csv.reader(text.splitlines()), start=1):
        cells = [cell.strip() for cell in cells]
        if not any(cells):
            continue
        if line_no == 1 and tuple(c.lower() for c in cells) == OUTCOME_HEADER:
            continue
        if len(cells) != 3:
            issues.append(
                Issue(
                    "V-18", ERROR,
                    f"outcome line {line_no}: expected job_id,attempt,result",
                )
            )
            continue
        rows.append(OutcomeRow(line_no, *cells))
    return rows, issues


def parse_outcomes(text: str, catalogue: Catalogue) -> tuple[OutcomeBook | None, list[Issue]]:
    rows, issues = parse_outcome_rows(text)
    limits = {job_id: job.max_retries for job_id, job in catalogue.jobs.items()}
    row_issues, outcomes = validate_outcomes(rows, limits)
    issues += row_issues
    if has_errors(issues):
        return None, issues
    return OutcomeBook(outcomes), issues


def load_outcomes(
    path: str | Path, catalogue: Catalogue
) -> tuple[OutcomeBook | None, list[Issue]]:
    """Returns the outcome book, or None when there is any error, plus every issue."""
    text, issues = _read_text(path, "outcome file")
    if text is None:
        return None, issues
    return parse_outcomes(text, catalogue)
