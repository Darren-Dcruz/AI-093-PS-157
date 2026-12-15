import pytest

from scheduler.models import Event, EventType, JobDefinition, JobRun, JobState, Pool
from scheduler.sla import SlaMonitor, hhmm


def run(job_id="J01", deadline=390, duration=20, state=JobState.READY, **fields):
    job = JobDefinition(job_id, duration, 5, 2, (), Pool.ETL, deadline, "FINANCE")
    return JobRun(job, state=state, **fields)


def kinds(events):
    return [(event.action.value, event.job_id) for event in events]


@pytest.mark.parametrize(
    "minutes, text", [(0, "00:00"), (390, "06:30"), (1439, "23:59"), (1445, "24:05")]
)
def test_hhmm(minutes, text):
    assert hhmm(minutes) == text


def test_br08_predicted_finish_per_state():
    monitor = SlaMonitor()
    assert monitor.predicted_finish(run(), now=300) == 320
    running = run(state=JobState.RUNNING, started_at=290)
    assert monitor.predicted_finish(running, now=300) == 310
    overdue = run(state=JobState.RUNNING, started_at=200)
    assert monitor.predicted_finish(overdue, now=300) == 300  # remaining is at least 0
    waiting = run(state=JobState.RETRY_WAIT, retry_at=305)
    assert monitor.predicted_finish(waiting, now=300) == 325


def test_br08_at_risk_when_predicted_after_deadline_minus_15():
    monitor = SlaMonitor()
    on_edge = run(deadline=390)  # predicted 375 = deadline - 15: not at risk
    assert monitor.evaluate(355, [on_edge]) == []
    assert monitor.evaluate(356, [on_edge]) == [
        Event(356, EventType.SLA_AT_RISK, "J01", 1, "predicted=06:16 deadline=06:30")
    ]
    assert on_edge.at_risk_raised


def test_br08_each_alert_raised_once():
    monitor = SlaMonitor()
    job = run(deadline=390)
    assert kinds(monitor.evaluate(380, [job])) == [("SLA_AT_RISK", "J01")]
    assert monitor.evaluate(381, [job]) == []
    assert kinds(monitor.evaluate(391, [job])) == [("SLA_MISSED", "J01")]
    assert monitor.evaluate(392, [job]) == []


def test_br08_missed_only_after_deadline_passes():
    monitor = SlaMonitor()
    job = run(deadline=390, at_risk_raised=True)
    assert monitor.evaluate(390, [job]) == []
    assert monitor.evaluate(391, [job]) == [
        Event(391, EventType.SLA_MISSED, "J01", 1, "deadline=06:30 now=06:31")
    ]


def test_br08_missed_wins_when_both_hold_in_same_tick():
    events = SlaMonitor().evaluate(400, [run(deadline=390)])
    assert kinds(events) == [("SLA_MISSED", "J01")]


def test_br08_no_at_risk_after_missed():
    job = run(deadline=390, missed_raised=True)
    assert SlaMonitor().evaluate(380, [job]) == []


def test_br08_success_jobs_are_never_alerted():
    assert SlaMonitor().evaluate(500, [run(state=JobState.SUCCESS)]) == []


def test_br08_terminal_failures_get_missed_but_not_at_risk():
    monitor = SlaMonitor()
    failed = run("J01", state=JobState.FAILED_FINAL)
    skipped = run("J02", state=JobState.SKIPPED_UPSTREAM)
    assert monitor.evaluate(380, [failed, skipped]) == []
    assert kinds(monitor.evaluate(391, [skipped, failed])) == [
        ("SLA_MISSED", "J01"),
        ("SLA_MISSED", "J02"),
    ]


def test_br08_missed_helper_for_cut_off():
    monitor = SlaMonitor()
    job = run(deadline=1430, state=JobState.DEFERRED_NEXT_DAY)
    assert kinds([monitor.missed(job, 1410)]) == [("SLA_MISSED", "J01")]
    assert monitor.missed(job, 1411) is None
