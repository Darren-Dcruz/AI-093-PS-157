"""Data classes shared by every module. All times are minutes since 00:00."""
from __future__ import annotations

import sys
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from scheduler.validation import Issue


class Pool(Enum):
    DB = "DB"
    ETL = "ETL"
    REPORT = "REPORT"


class JobState(Enum):
    PENDING = "PENDING"
    READY = "READY"
    RUNNING = "RUNNING"
    RETRY_WAIT = "RETRY_WAIT"
    SUCCESS = "SUCCESS"
    FAILED_FINAL = "FAILED_FINAL"
    SKIPPED_UPSTREAM = "SKIPPED_UPSTREAM"
    DEFERRED_NEXT_DAY = "DEFERRED_NEXT_DAY"


TERMINAL_STATES = frozenset(
    {
        JobState.SUCCESS,
        JobState.FAILED_FINAL,
        JobState.SKIPPED_UPSTREAM,
        JobState.DEFERRED_NEXT_DAY,
    }
)


class Outcome(Enum):
    """How one attempt ends, as given by the outcome file."""

    SUCCESS = "SUCCESS"
    FAIL = "FAIL"
    TIMEOUT = "TIMEOUT"


class EventType(Enum):
    START = "START"
    FINISH = "FINISH"
    FAIL = "FAIL"
    RETRY_SCHEDULED = "RETRY_SCHEDULED"
    PREEMPT = "PREEMPT"
    SKIP = "SKIP"
    DEFERRED = "DEFERRED"
    SLA_AT_RISK = "SLA_AT_RISK"
    SLA_MISSED = "SLA_MISSED"


@dataclass(frozen=True)
class JobDefinition:
    """One job as written in the catalogue. Never changes during a run."""

    id: str
    duration: int
    priority: int
    max_retries: int
    dependencies: tuple[str, ...]
    pool: Pool
    sla_deadline: int
    queue: str


@dataclass
class JobRun:
    """The changing state of one job during the simulation."""

    job: JobDefinition
    state: JobState = JobState.PENDING
    attempt: int = 1
    ready_since: int | None = None
    started_at: int | None = None
    frozen_priority: int | None = None
    retry_at: int | None = None
    preempt_count: int = 0
    non_preemptible: bool = False
    at_risk_raised: bool = False
    missed_raised: bool = False

    def is_terminal(self) -> bool:
        return self.state in TERMINAL_STATES


@dataclass
class Catalogue:
    """Validated job graph, stored and traversed in deterministic id order."""

    jobs: dict[str, JobDefinition]
    children: dict[str, list[str]]

    def __post_init__(self) -> None:
        self.jobs = dict(sorted(self.jobs.items()))
        self.children = {
            job_id: sorted(self.children.get(job_id, []))
            for job_id in sorted(self.jobs)
        }

    @classmethod
    def from_jobs(cls, jobs: list[JobDefinition]) -> Catalogue:
        by_id = {job.id: job for job in sorted(jobs, key=lambda job: job.id)}
        children: dict[str, list[str]] = {job_id: [] for job_id in by_id}
        for job in by_id.values():
            for parent in job.dependencies:
                children[parent].append(job.id)
        return cls(by_id, children)

    def descendants(self, job_id: str) -> list[str]:
        seen: set[str] = set()
        pending = deque(self.children[job_id])
        while pending:
            child = pending.popleft()
            if child not in seen:
                seen.add(child)
                pending.extend(self.children[child])
        return sorted(seen)


@dataclass
class OutcomeBook:
    """Per-attempt outcomes; missing rows use the V-17/D-13 success default."""

    outcomes: dict[tuple[str, int], Outcome]
    warnings: list[Issue]

    def __init__(
        self,
        outcomes: dict[tuple[str, int], Outcome],
        warnings: list[Issue] | None = None,
    ) -> None:
        self.outcomes = outcomes
        self.warnings = [] if warnings is None else warnings

    def result_for(self, job_id: str, attempt: int) -> Outcome:
        outcome = self.outcomes.get((job_id, attempt))
        if outcome is not None:
            return outcome

        from scheduler.validation import WARNING, Issue

        issue = Issue(
            "V-17",
            WARNING,
            f"no outcome row for {job_id} attempt {attempt}, treated as SUCCESS",
        )
        if issue not in self.warnings:
            self.warnings.append(issue)
            print(issue, file=sys.stderr)
        return Outcome.SUCCESS


@dataclass(frozen=True)
class Event:
    """One line of the timeline."""

    tick: int
    action: EventType
    job_id: str
    attempt: int
    reason: str = ""
