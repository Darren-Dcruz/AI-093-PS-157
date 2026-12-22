"""Data classes shared by every module. All times are minutes since 00:00."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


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


@dataclass(frozen=True)
class Event:
    """One line of the timeline."""

    tick: int
    action: EventType
    job_id: str
    attempt: int
    reason: str = ""
