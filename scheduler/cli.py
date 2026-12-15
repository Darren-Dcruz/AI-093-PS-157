"""Command-file entry point (design §10.1).

    python -m scheduler commands.txt

Exit codes: 0 run completed, 2 validation failed (nothing scheduled), 1 unexpected error.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from scheduler.loader import Catalogue, OutcomeBook, load_catalogue, load_outcomes
from scheduler.validation import ERROR, Issue, has_errors, parse_hhmm

EXIT_OK = 0
EXIT_UNEXPECTED = 1
EXIT_INVALID = 2

_ONE_ARG = {"LOAD_CATALOGUE", "LOAD_OUTCOMES", "START_TIME"}
_NO_ARG = {"RUN", "SUMMARY"}


@dataclass
class Commands:
    catalogue: Path | None = None
    outcomes: Path | None = None
    start: int = 0
    run: bool = False
    summary: bool = False


def parse_commands(text: str, base_dir: Path = Path(".")) -> tuple[Commands, list[Issue]]:
    """V-18: every malformed line is reported. Blank lines and # comments are skipped.

    Relative file paths are resolved from `base_dir` (the working directory by default).
    """
    commands = Commands()
    issues: list[Issue] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        words = line.split("#", 1)[0].split()
        if not words:
            continue
        name, args = words[0].upper(), words[1:]
        where = f"command line {line_no}"
        if name in _ONE_ARG and len(args) == 1:
            value = args[0]
            if name == "START_TIME":
                start = parse_hhmm(value)
                if start is None:
                    issues.append(Issue("V-18", ERROR, f"{where}: bad time {value!r}"))
                else:
                    commands.start = start
            elif name == "LOAD_CATALOGUE":
                commands.catalogue = base_dir / value
            else:
                commands.outcomes = base_dir / value
        elif name in _NO_ARG and not args:
            setattr(commands, name.lower(), True)
        else:
            issues.append(Issue("V-18", ERROR, f"{where}: cannot understand {line.strip()!r}"))

    if commands.catalogue is None:
        issues.append(Issue("V-18", ERROR, "no LOAD_CATALOGUE command"))
    if commands.run and commands.outcomes is None:
        issues.append(Issue("V-18", ERROR, "RUN needs a LOAD_OUTCOMES command"))
    return commands, issues


def run_simulation(
    catalogue: Catalogue, outcomes: OutcomeBook, commands: Commands
) -> str:
    """Hand the validated inputs to the engine and return the text to print.

    The engine (engine.py, timeline.py, summary.py) is built separately. It is
    expected to expose SchedulerEngine(catalogue, outcomes, start).run() -> Timeline
    and SchedulerEngine.summary() -> RunSummary, both with render() -> str.
    """
    from scheduler.engine import SchedulerEngine

    engine = SchedulerEngine(catalogue, outcomes, commands.start)
    text = engine.run().render()
    if commands.summary:
        text = text.rstrip("\n") + "\n\n" + engine.summary().render()
    return text


def _report(issues: list[Issue], err: TextIO) -> None:
    for issue in issues:
        print(issue, file=err)


def execute(command_file: str | Path, out: TextIO, err: TextIO) -> int:
    path = Path(command_file)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _report([Issue("V-18", ERROR, f"cannot read command file {path}: {exc}")], err)
        return EXIT_INVALID

    commands, issues = parse_commands(text)
    if has_errors(issues):
        _report(issues, err)
        return EXIT_INVALID

    catalogue, issues = load_catalogue(commands.catalogue)
    outcomes = None
    if catalogue is not None and commands.outcomes is not None:
        outcomes, outcome_issues = load_outcomes(commands.outcomes, catalogue)
        issues += outcome_issues
    _report(issues, err)
    if has_errors(issues):
        return EXIT_INVALID

    if commands.run:
        try:
            text = run_simulation(catalogue, outcomes, commands)
        except ModuleNotFoundError as exc:
            if exc.name != "scheduler.engine":
                raise
            print("inputs are valid, but the engine is not available yet", file=err)
            return EXIT_UNEXPECTED
        print(text, file=out, end="")
        _report(outcomes.warnings, err)  # V-17, found while running
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m scheduler COMMAND_FILE", file=sys.stderr)
        return EXIT_INVALID
    try:
        return execute(args[0], sys.stdout, sys.stderr)
    except Exception as exc:  # noqa: BLE001 - any crash maps to exit code 1
        print(f"unexpected error: {exc!r}", file=sys.stderr)
        return EXIT_UNEXPECTED
