import pytest

from scheduler.models import JobDefinition, JobRun, JobState, Pool


@pytest.fixture
def make_run():
    """Build a READY job; a test names only the fields it cares about."""

    def build(job_id, priority=5, pool=Pool.ETL, deadline=600, ready_since=0):
        job = JobDefinition(job_id, 20, priority, 0, (), pool, deadline, "FINANCE")
        return JobRun(job, state=JobState.READY, ready_since=ready_since)

    return build
