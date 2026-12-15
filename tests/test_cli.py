import io
import json
import sys
import types

import pytest

from scheduler import cli

JOB = {
    "id": "J01",
    "duration": 20,
    "priority": 6,
    "max_retries": 2,
    "dependencies": [],
    "pool": "ETL",
    "sla_deadline": "06:30",
    "queue": "FINANCE",
}


@pytest.fixture
def files(tmp_path):
    """Write a catalogue, outcomes and a command file; return a runner."""

    def setup(commands, jobs=(JOB,), outcomes="J01,1,SUCCESS\n"):
        (tmp_path / "jobs.json").write_text(json.dumps({"jobs": list(jobs)}))
        (tmp_path / "out.csv").write_text(outcomes)
        text = commands.format(dir=tmp_path)
        command_file = tmp_path / "commands.txt"
        command_file.write_text(text)
        out, err = io.StringIO(), io.StringIO()
        code = cli.execute(command_file, out, err)
        return code, out.getvalue(), err.getvalue()

    return setup


FULL = """# commands
LOAD_CATALOGUE {dir}/jobs.json
LOAD_OUTCOMES  {dir}/out.csv
START_TIME     06:00
RUN
SUMMARY
"""


def test_v18_parse_commands():
    commands, issues = cli.parse_commands(
        "load_catalogue a.json  # comment\n\nLOAD_OUTCOMES b.csv\nSTART_TIME 06:00\nRUN\n"
    )
    assert issues == []
    assert str(commands.catalogue) == "a.json"
    assert commands.start == 360
    assert commands.run and not commands.summary


def test_v18_every_bad_command_line_is_reported():
    _, issues = cli.parse_commands("LOAD_CATALOGUE\nSTART_TIME 25:00\nRUN now\nJUMP\n")
    assert [issue.code for issue in issues] == ["V-18"] * 5  # + no catalogue
    assert "no LOAD_CATALOGUE" in issues[-1].message


def test_v18_run_needs_outcomes():
    _, issues = cli.parse_commands("LOAD_CATALOGUE a.json\nRUN\n")
    assert [issue.message for issue in issues] == ["RUN needs a LOAD_OUTCOMES command"]


def test_validation_only_run_exits_0(files):
    assert files("LOAD_CATALOGUE {dir}/jobs.json\nLOAD_OUTCOMES {dir}/out.csv\n") == (
        0, "", ""
    )


def test_catalogue_error_exits_2_and_prints_every_error(files):
    bad = [{**JOB, "priority": 0, "dependencies": ["J01"]}]
    code, out, err = files(FULL, jobs=bad)
    assert code == 2
    assert out == ""
    assert "V-04" in err and "V-09" in err


def test_outcome_error_exits_2(files):
    code, _, err = files(FULL, outcomes="J01,1,DONE\n")
    assert code == 2
    assert "V-14" in err


def test_warnings_do_not_stop_the_run(files):
    code, _, err = files(
        "LOAD_CATALOGUE {dir}/jobs.json\nLOAD_OUTCOMES {dir}/out.csv\n",
        outcomes="J01,9,FAIL\n",
    )
    assert code == 0
    assert "WARNING V-16" in err


def test_v18_unreadable_paths_exit_2(files, tmp_path):
    code, _, err = files("LOAD_CATALOGUE {dir}/nope.json\n")
    assert code == 2 and "V-18" in err
    assert cli.execute(tmp_path / "none.txt", io.StringIO(), io.StringIO()) == 2


def test_run_without_engine_exits_1(files, monkeypatch):
    monkeypatch.setitem(sys.modules, "scheduler.engine", None)
    code, out, err = files(FULL)
    assert code == 1
    assert "engine is not available" in err


def test_run_hands_inputs_to_engine_and_prints_output(files, monkeypatch):
    seen = {}

    class Text:
        def __init__(self, text):
            self.text = text

        def render(self):
            return self.text

    class FakeEngine:
        def __init__(self, catalogue, outcomes, start):
            seen.update(jobs=list(catalogue.jobs), start=start)
            self.outcomes = outcomes

        def run(self):
            self.outcomes.result_for("J01", 2)  # no row: V-17 warning
            return Text("TIMELINE\n")

        def summary(self):
            return Text("SUMMARY\n")

    monkeypatch.setitem(
        sys.modules, "scheduler.engine", types.SimpleNamespace(SchedulerEngine=FakeEngine)
    )
    code, out, err = files(FULL)
    assert code == 0
    assert seen == {"jobs": ["J01"], "start": 360}
    assert out == "TIMELINE\n\nSUMMARY\n"
    assert "WARNING V-17" in err


def test_main_usage_and_unexpected_error(monkeypatch, capsys):
    assert cli.main([]) == 2
    monkeypatch.setattr(cli, "execute", lambda *args: 1 / 0)
    assert cli.main(["x"]) == 1
    assert "unexpected error" in capsys.readouterr().err
