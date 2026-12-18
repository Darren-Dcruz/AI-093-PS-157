import pytest

from scheduler.models import JobDefinition, JobRun, Outcome, Pool
from scheduler.retry import RetryPolicy


@pytest.mark.parametrize(
    "attempt, expected",
    [(1, 5), (2, 10), (3, 20), (4, 40), (5, 60), (8, 60)],
)
def test_br05_fail_exponential_backoff_capped_at_60(attempt, expected):
    assert RetryPolicy.backoff(attempt, Outcome.FAIL) == expected


@pytest.mark.parametrize(
    "attempt, expected",
    [(1, 10), (2, 20), (3, 40), (4, 60), (7, 60)],
)
def test_br05_timeout_backoff_doubled_and_capped(attempt, expected):
    assert RetryPolicy.backoff(attempt, Outcome.TIMEOUT) == expected


def test_br06_retry_exhaustion_zero_retries():
    job = JobDefinition("J", 1, 1, 0, (), Pool.DB, 100, "Q")
    assert not RetryPolicy.has_retry_left(JobRun(job))


def test_br06_retry_exhaustion_multiple_retries():
    job = JobDefinition("J", 1, 1, 2, (), Pool.DB, 100, "Q")
    run = JobRun(job)
    assert RetryPolicy.has_retry_left(run)
    run.attempt = 2
    assert RetryPolicy.has_retry_left(run)
    run.attempt = 3
    assert not RetryPolicy.has_retry_left(run)
