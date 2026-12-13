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

Pre-emption (BR-09, BR-10) and queue fairness (BR-11) join the dispatcher in Week 3.
The command-line entry point arrives with the loader and engine modules.
