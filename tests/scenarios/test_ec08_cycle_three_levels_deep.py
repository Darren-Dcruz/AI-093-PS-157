"""EC-08: a cycle hidden three levels deep is caught before tick 0 (exit code 2)."""
import io
import json
import sys

from scheduler import cli


def job(job_id, *deps):
    return {
        "id": job_id,
        "duration": 10,
        "priority": 5,
        "max_retries": 0,
        "dependencies": list(deps),
        "pool": "ETL",
        "sla_deadline": "06:00",
        "queue": "OPS",
    }


def test_ec08_deep_cycle_stops_before_scheduling(tmp_path, monkeypatch):
    jobs = [job("J01"), job("J04", "J01", "J12"), job("J09", "J04"), job("J12", "J09")]
    (tmp_path / "jobs.json").write_text(json.dumps({"jobs": jobs}))
    (tmp_path / "out.csv").write_text("")
    command_file = tmp_path / "commands.txt"
    command_file.write_text(
        f"LOAD_CATALOGUE {tmp_path}/jobs.json\nLOAD_OUTCOMES {tmp_path}/out.csv\nRUN\n"
    )
    monkeypatch.setitem(sys.modules, "scheduler.engine", None)  # must never be reached

    out, err = io.StringIO(), io.StringIO()
    assert cli.execute(command_file, out, err) == 2
    assert out.getvalue() == ""
    assert err.getvalue() == "ERROR V-11: cycle J04 → J12 → J09 → J04\n"
