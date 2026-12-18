"""Deterministic aggregate summary of runs and timeline events."""
from __future__ import annotations

from collections.abc import Mapping

from scheduler.clock import SimClock
from scheduler.models import EventType, JobRun
from scheduler.timeline import Timeline


class RunSummary:
    def __init__(self, runs: Mapping[str, JobRun], timeline: Timeline) -> None:
        self.runs = runs
        self.timeline = timeline

    def per_queue(self) -> dict[str, dict[str, int | str]]:
        grouped: dict[str, list[JobRun]] = {}
        for job_id in sorted(self.runs):
            run = self.runs[job_id]
            grouped.setdefault(run.job.queue, []).append(run)

        results = {
            queue: self._aggregate(group)
            for queue, group in sorted(grouped.items())
        }
        return results

    def overall(self) -> dict[str, int | str]:
        return self._aggregate([self.runs[job_id] for job_id in sorted(self.runs)])

    def _aggregate(self, runs: list[JobRun]) -> dict[str, int | str]:
        job_ids = {run.job.id for run in runs}
        counts: dict[str, int | str] = {
            "jobs": len(runs),
            "SUCCESS": 0,
            "FAILED_FINAL": 0,
            "SKIPPED_UPSTREAM": 0,
            "DEFERRED_NEXT_DAY": 0,
            "attempts": 0,
            "retries": 0,
            "preemptions": 0,
            "SLA_AT_RISK": 0,
            "SLA_MISSED": 0,
            "last_finish": "-",
        }

        for run in runs:
            state = run.state.value
            if state in counts:
                counts[state] = int(counts[state]) + 1
            counts["preemptions"] = int(counts["preemptions"]) + run.preempt_count

        starts: set[tuple[str, int]] = set()
        retry_count = 0
        at_risk_count = 0
        missed_count = 0
        completion_ticks: list[int] = []
        for event in self.timeline.events:
            if event.job_id not in job_ids:
                continue
            if event.action is EventType.START:
                starts.add((event.job_id, event.attempt))
            elif event.action is EventType.RETRY_SCHEDULED:
                retry_count += 1
            elif event.action is EventType.SLA_AT_RISK:
                at_risk_count += 1
            elif event.action is EventType.SLA_MISSED:
                missed_count += 1
            elif event.action in (EventType.FINISH, EventType.FAIL):
                completion_ticks.append(event.tick)

        counts["attempts"] = len(starts)
        counts["retries"] = retry_count
        counts["SLA_AT_RISK"] = at_risk_count
        counts["SLA_MISSED"] = missed_count
        if completion_ticks:
            counts["last_finish"] = SimClock.fmt(max(completion_ticks))
        return counts

    def render(self) -> str:
        columns = (
            "QUEUE",
            "JOBS",
            "SUCCESS",
            "FAILED_FINAL",
            "SKIPPED_UPSTREAM",
            "DEFERRED_NEXT_DAY",
            "ATTEMPTS",
            "RETRIES",
            "PREEMPTIONS",
            "SLA_AT_RISK",
            "SLA_MISSED",
            "LAST_FINISH",
        )
        rows = [" | ".join(columns)]
        for queue, stats in self.per_queue().items():
            rows.append(self._render_row(queue, stats))
        rows.append(self._render_row("TOTAL", self.overall()))
        return "\n".join(rows) + "\n"

    @staticmethod
    def _render_row(queue: str, stats: Mapping[str, int | str]) -> str:
        return " | ".join(
            str(value)
            for value in (
                queue,
                stats["jobs"],
                stats["SUCCESS"],
                stats["FAILED_FINAL"],
                stats["SKIPPED_UPSTREAM"],
                stats["DEFERRED_NEXT_DAY"],
                stats["attempts"],
                stats["retries"],
                stats["preemptions"],
                stats["SLA_AT_RISK"],
                stats["SLA_MISSED"],
                stats["last_finish"],
            )
        )
