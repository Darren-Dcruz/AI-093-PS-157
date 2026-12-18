"""Retry limits and deterministic backoff rules."""
from __future__ import annotations

from scheduler.models import JobRun, Outcome


class RetryPolicy:
    @staticmethod
    def has_retry_left(run: JobRun) -> bool:
        return run.attempt <= run.job.max_retries

    @staticmethod
    def backoff(attempt: int, outcome: Outcome) -> int:
        multiplier = 2 if outcome is Outcome.TIMEOUT else 1
        return min(multiplier * 5 * 2 ** (attempt - 1), 60)
