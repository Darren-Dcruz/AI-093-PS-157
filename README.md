# AI-093-PS-157: Dependency-Aware Job Scheduler

Simulation engine for an enterprise batch scheduler: jobs with dependencies,
priorities, retries and SLA deadlines, run against a simulated clock.

Python 3.10+, standard library only (`pytest` for tests).
Rule IDs (BR-01 to BR-12) refer to the business rules in the PS-157 brief.

## Run the tests

```
pip install pytest
pytest
```

## Status

| Module | Rules | Tests | Owner |
|---|---|---|---|
| `scheduler/resources.py` | BR-02 | `tests/test_resources.py` | Darren |
| `scheduler/dispatcher.py` | BR-03, BR-04 | `tests/test_dispatcher.py` | Darren |
| `scheduler/models.py` | shared data classes | used by all tests | shared |
| `scheduler/validation.py` | V-01 to V-17, cycle detection | `tests/test_validation.py` | Ayan |
| `scheduler/loader.py` | catalogue + outcome parsing | `tests/test_loader.py` | Ayan |
| `scheduler/dag.py` | BR-01 | `tests/test_dag.py` | Ayan |
| `scheduler/sla.py` | BR-08 | `tests/test_sla.py` | Ayan |
| `scheduler/cli.py`, `__main__.py` | V-18, exit codes | `tests/test_cli.py` | Ayan |
| `scheduler/clock.py`, `retry.py` | simulated time, BR-05, BR-06 | `tests/test_clock.py`, `tests/test_retry.py` | Ciena Sunil |
| `scheduler/engine.py` | BR-07, BR-12, dependency-aware tick loop | `tests/test_engine.py`, `tests/scenarios/` | Ciena Sunil |
| `scheduler/timeline.py`, `summary.py` | event and run rendering | `tests/test_timeline.py`, `tests/test_summary.py` | Ciena Sunil |
| edge cases | EC-02, EC-05, EC-08 | `tests/scenarios/` | Ayan |

Pre-emption (BR-09, BR-10) and queue fairness (BR-11) join the dispatcher in Week 3.
## Run the scheduler

```
python -m scheduler commands.txt
```

The command file holds `LOAD_CATALOGUE path`, `LOAD_OUTCOMES path`, `START_TIME HH:MM`,
`RUN` and `SUMMARY`, one per line (`#` starts a comment). Exit codes: 0 completed,
2 validation failed (nothing scheduled), 1 unexpected error. Without `RUN` the inputs
are only validated. `RUN` uses `scheduler/engine.py`, which provides
`SchedulerEngine(catalogue, outcomes, start)` with `run()` returning the timeline and
`summary()` returning the summary, both with `render() -> str`.

Loader choices: `dependencies` may be left out (no parents); a malformed outcome line or
non-numeric attempt is reported as V-18; result words are case-insensitive.
