"""Concurrency slots (BR-02): a running job holds one global and one pool slot."""
from __future__ import annotations

from scheduler.models import JobDefinition, JobRun, Pool

GLOBAL_CAP = 8
POOL_CAPS = {Pool.DB: 3, Pool.ETL: 4, Pool.REPORT: 2}


class ResourceTracker:
    def __init__(self) -> None:
        self._running: dict[str, JobDefinition] = {}

    def running_in_pool(self, pool: Pool) -> int:
        return sum(job.pool is pool for job in self._running.values())

    def can_start(self, job: JobDefinition) -> bool:
        return (
            len(self._running) < GLOBAL_CAP
            and self.running_in_pool(job.pool) < POOL_CAPS[job.pool]
        )

    def allocate(self, run: JobRun) -> None:
        job = run.job
        if job.id in self._running:
            raise ValueError(f"{job.id} already holds a slot")
        if not self.can_start(job):
            raise ValueError(f"no free slot for {job.id} in pool {job.pool.value}")
        self._running[job.id] = job

    def release(self, run: JobRun) -> None:
        if run.job.id not in self._running:
            raise ValueError(f"{run.job.id} holds no slot")
        del self._running[run.job.id]
