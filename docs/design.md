# PS-157 · Dependency-Aware Job Scheduler — Design Document

| Item | Detail |
|---|---|
| **Team** | AI-093 · Section 6BTCSDS |
| **Members** | Ayan Lamba (2462321) · Ciena Sunil (2462322) · Darren Samuel Dcruz (2462323) |
| **Problem statement** | PS-157 — Dependency-Aware Job Scheduler with Retries, Priority Ageing and SLA Alerts |
| **Domain** | Enterprise IT — Batch Operations |
| **Language** | Python 3.10+ (standard library only; `pytest` for tests) |
| **Document status** | Week 1 design — v0.1 (draft for mentor review) |

---

## 1. Purpose and scope

We are building the simulation engine of an enterprise batch scheduler. The engine:

1. loads a **job catalogue** (JSON; jobs with DAG dependencies, priorities, retry limits, resource pool, SLA deadline, queue),
2. **validates** it (field checks, cycles, missing dependencies, self-loops) before any scheduling,
3. advances a **simulated clock** in 1-minute ticks and decides which READY jobs to START within the global and per-pool concurrency limits,
4. reads an **outcome file** (`job, attempt, SUCCESS | FAIL | TIMEOUT`) that decides how each attempt ends, and from that drives retries, backoff and downstream unblocking,
5. predicts finish times and raises **SLA_AT_RISK** / **SLA_MISSED** alerts,
6. prints a **tick-by-tick timeline** and an **end-of-day summary per queue**.

It is a command-file driven program with no UI, no framework and no ML model.

**Correctness target.** For a given catalogue and outcome file, the timeline (including the order of events inside one tick) and the summary must match the expected output file **exactly**. The engine is therefore fully deterministic: no wall-clock time, no randomness, no iteration over unordered collections. Every place where two things could happen "at the same time" has a fixed, documented order (§8).

**Out of scope:** real job execution, persistence across days, UI. Stretch goals (cron-style recurring jobs, memory-GB resources) only after every BR is implemented and tested.

---

## 2. Glossary

| Term | Meaning in this system |
|---|---|
| **Job** | A unit of batch work defined in the catalogue. Immutable definition. |
| **Job run** | The runtime state of one job during the simulation (state, attempt, timers, counters). |
| **Attempt** | One execution of a job. Attempt 1 is the first run; each retry increments the attempt. A job with `max_retries = R` has at most `R + 1` attempts. |
| **Tick** | One simulated minute. Times are stored as minutes since 00:00 and printed as `HH:MM`. |
| **Catalogue** | The JSON file of job definitions (the DAG). |
| **Outcome file** | The run log: for each `(job, attempt)`, whether that attempt ends in SUCCESS, FAIL or TIMEOUT. |
| **Command file** | The text file that tells the program what to load and run (§10.1). |
| **Dependency / parent** | Job B depends on A when A must be SUCCESS before B can be READY. A is a parent of B; B is a child (descendant) of A. |
| **DAG** | Directed acyclic graph of dependencies. Cycles, self-loops and missing dependencies are invalid. |
| **Pool** | A resource class with its own concurrency cap: `DB = 3`, `ETL = 4`, `REPORT = 2`. |
| **Global cap** | At most 8 jobs RUNNING at once, across all pools. |
| **Slot** | One unit of capacity. A running job holds one global slot and one slot in its pool. |
| **Queue** | A business grouping of jobs (e.g. per team or system). Used for fairness and for the summary. Independent of pool. |
| **Base priority** | Priority 1–9 from the catalogue (9 = most important). |
| **Effective priority** | Base priority plus ageing, capped at 9 (BR-04). Used for dispatch order and pre-emption. |
| **Ageing** | +1 effective priority for every full 15 minutes a job has been waiting in READY. |
| **Critical job** | A job with base priority 9. Only critical jobs may pre-empt (BR-09). |
| **Pre-emption** | Stopping a running job to free its slots for a critical job. The victim goes back to READY. |
| **Backoff** | The wait between a failed attempt and the next attempt (BR-05). |
| **SLA deadline** | Time of day (`HH:MM`) by which the job should be SUCCESS. |
| **SLA_AT_RISK** | Alert: the predicted finish is later than 15 minutes before the deadline. |
| **SLA_MISSED** | Alert: the clock has passed the deadline and the job is not SUCCESS. |
| **Cut-off** | 23:30. From this tick on, no new job may start (BR-12). |
| **Terminal state** | SUCCESS, FAILED_FINAL, SKIPPED_UPSTREAM or DEFERRED_NEXT_DAY. Nothing changes after this. |

---

## 3. Inputs (provisional until the sample data arrives in Week 2)

### 3.1 Job catalogue (JSON)

```json
{
  "jobs": [
    {
      "id": "J01",
      "duration": 20,
      "priority": 6,
      "max_retries": 2,
      "dependencies": [],
      "pool": "ETL",
      "sla_deadline": "06:30",
      "queue": "FINANCE"
    }
  ]
}
```

### 3.2 Outcome file

One row per attempt, e.g. CSV `job_id,attempt,result`:

```
J01,1,FAIL
J01,2,SUCCESS
```

### 3.3 Format adapter

The real field names and file layout are not published yet. All parsing is isolated in `loader.py`, which turns the files into domain objects. When the sample files arrive, only the loader (and the output formatter, §10.2) should need changes.

---

## 4. Business rule register

Each rule has an ID, the rule as given, **our interpretation** (the exact behaviour we will code) and the module that owns it. Where the brief is ambiguous, the interpretation links to a decision in §12.

| ID | Rule (from the brief) | Our interpretation | Module |
|---|---|---|---|
| **BR-01** | **Readiness.** A job is READY only when all dependencies are SUCCESS. A dependency that is FAILED_FINAL marks all descendants SKIPPED_UPSTREAM immediately. | A PENDING job becomes READY in the same tick its last parent becomes SUCCESS (so it can start that tick). FAIL followed by a scheduled retry is **not** final, so it does not skip anything. Only FAILED_FINAL propagates: in that same tick, every non-terminal transitive descendant becomes SKIPPED_UPSTREAM, in job-id order. A job with no dependencies is READY at the start tick. | `dag.py` |
| **BR-02** | **Concurrency.** Global cap 8 running jobs; pool caps DB=3, ETL=4, REPORT=2. A job needs one global slot AND one pool slot. | `can_start(job) = running_total < 8 AND running_in_pool[job.pool] < cap[job.pool]`. Slots are released in phase 1 of a tick (completions, timeouts) and in pre-emption, so they can be reused by a dispatch in the same tick. Caps are configuration constants. | `resources.py` |
| **BR-03** | **Dispatch order.** Effective priority descending, then earliest SLA deadline, then job id ascending. | READY jobs are sorted once per tick by the key `(-effective_priority, sla_deadline_minutes, job_id)`. Job ids are compared as strings (D-11). The sorted list is walked in order. If a job cannot start, we move on to the next one (no head-of-line blocking, D-06). | `dispatcher.py` |
| **BR-04** | **Priority ageing.** Effective priority = base + floor(wait minutes / 15), capped at 9. Waiting starts at READY time, not submission time. | `eff = min(9, base + (now - ready_since) // 15)`. `ready_since` is set whenever the job **enters** READY: unblocked by its parents, backoff over, or pre-empted (D-04). Ageing only applies while READY. A RUNNING job keeps the effective priority it had when it started (D-05). | `dispatcher.py` |
| **BR-05** | **Retry policy.** On FAIL, retry up to max retries with backoff 2^(attempt-1) × 5 min (5, 10, 20, 40…), capped at 60. TIMEOUT counts as a failure but its backoff is doubled. | When attempt *n* ends in FAIL: `backoff = min(5 × 2^(n-1), 60)`. TIMEOUT: `backoff = min(2 × 5 × 2^(n-1), 60)`, so the cap applies after doubling (D-03). The job enters RETRY_WAIT with `retry_at = now + backoff` and `attempt = n + 1`. At `retry_at` it becomes READY. | `retry.py` |
| **BR-06** | **Retry exhaustion.** After max retries the job is FAILED_FINAL; a job with max retries 0 fails on first failure. | Attempt *n* failed or timed out. If `n - 1 >= max_retries` (no retries left), the job becomes FAILED_FINAL and BR-01 skip propagation runs at once. Doubled TIMEOUT backoff is never computed in this case. | `retry.py` |
| **BR-07** | **Timeout.** A running job exceeding 3 × its declared duration is TIMEOUT at that tick and its slot is freed. | Normally an attempt started at tick `s` with duration `d` ends at `s + d`, with the result from the outcome file. If the outcome file says TIMEOUT, the attempt keeps running and fails with TIMEOUT at the first tick where elapsed time exceeds `3d`, i.e. tick `s + 3d + 1` (D-02). Its slots are freed in that tick's phase 1. | `engine.py` |
| **BR-08** | **SLA at risk / missed.** If (now + remaining duration + backoff pending) > deadline − 15 min, raise SLA_AT_RISK once. If now > deadline and job not SUCCESS, raise SLA_MISSED once. SLA_MISSED supersedes a later AT_RISK. | Checked at the end of every tick (phase 6), in job-id order, for every job that is not SUCCESS. `remaining` = `start + d − now` (minimum 0) for RUNNING, `d` otherwise. `backoff pending` = `retry_at − now` in RETRY_WAIT, else 0. Each alert is raised at most once per job. Once SLA_MISSED is raised, SLA_AT_RISK is never raised. If both conditions are true in the same tick, only SLA_MISSED is printed. AT_RISK is checked for non-terminal jobs only. MISSED is checked for every job not SUCCESS, including FAILED_FINAL / SKIPPED (D-08). | `sla.py` |
| **BR-09** | **Critical jobs (priority 9).** May pre-empt the lowest effective-priority running job in the same pool if no slot is free. The pre-empted job returns to READY with its attempt counter unchanged and no backoff. | Only jobs with **base** priority 9 may pre-empt (D-07). This applies when the job passes the fairness check but `can_start` is false. Victims are RUNNING jobs in the **same pool**, not marked non-preemptible, with effective priority **strictly lower** than 9. We choose the lowest effective priority, then the latest start tick (least work lost), then the highest job id (D-09). The victim is PREEMPTED back to READY: same attempt, `ready_since = now`, `preempt_count += 1`, and its progress is lost. A pre-empted job is not dispatched again in the same tick (D-10). | `dispatcher.py` |
| **BR-10** | **Pre-emption cap.** A job may be pre-empted at most twice. On the third attempt to pre-empt it, it becomes non-preemptible. | If the chosen victim already has `preempt_count == 2`, it is marked `non_preemptible = True` and is **not** pre-empted. Victim selection then repeats over the remaining candidates. | `dispatcher.py` |
| **BR-11** | **Queue fairness.** No single queue may hold more than 5 of the 8 global slots when another queue has READY jobs. The sixth dispatch from that queue is deferred. | Before starting (or pre-empting for) job J: if `running_in_queue[J.queue] >= 5` **and** some other queue has at least one READY job at that moment, J is skipped for this tick and stays READY. Following the rule text, we count READY jobs in the other queue even if they cannot start right now (D-01). This check comes **before** the slot and pre-emption checks. | `dispatcher.py` |
| **BR-12** | **Daily cut-off.** At tick 23:30 no new START is permitted; running jobs finish; all remaining READY jobs are marked DEFERRED_NEXT_DAY and count as SLA_MISSED if their deadline was today. | At tick 23:30 (phase 4) every READY job becomes DEFERRED_NEXT_DAY, and SLA_MISSED is raised for it if not already raised. Every deadline is "today", since it is given as HH:MM. After the cut-off, a job that would become READY (parent finished, backoff over) is deferred instead. A retry whose `retry_at` is at or after 23:30 is deferred at the moment it is scheduled (D-12). RUNNING jobs continue; their completions, failures and timeouts are still processed, but nothing new starts. | `engine.py` |

### 4.1 Input validation rules (beyond the BR list)

All errors are collected and reported together, never just the first one. **Any catalogue error stops the program before scheduling starts** (exit code 2). Warnings are printed to stderr; the run continues.

| ID | Check | Severity |
|---|---|---|
| V-01 | Duplicate job id | Error |
| V-02 | Required field missing or wrong type | Error |
| V-03 | `duration` is not a positive integer | Error |
| V-04 | `priority` not an integer in 1–9 | Error |
| V-05 | `max_retries` not an integer ≥ 0 | Error |
| V-06 | `pool` not one of DB, ETL, REPORT | Error |
| V-07 | `sla_deadline` not a valid `HH:MM` (00:00–23:59) | Error |
| V-08 | `queue` missing or empty | Error |
| V-09 | Self-loop (job lists itself as a dependency) | Error |
| V-10 | Dependency on a job id that does not exist | Error |
| V-11 | Cycle in the DAG, any depth. The full cycle path is printed, e.g. `J04 → J09 → J12 → J04` | Error |
| V-12 | Same dependency listed twice | Warning (de-duplicated) |
| V-13 | Outcome row for an unknown job id | Error |
| V-14 | Outcome result not SUCCESS / FAIL / TIMEOUT | Error |
| V-15 | Duplicate `(job, attempt)` outcome row | Error |
| V-16 | Attempt number < 1 or > `max_retries + 1` | Warning (row ignored) |
| V-17 | An attempt ends but has no outcome row | Warning; treated as SUCCESS (D-13) |
| V-18 | Malformed command-file line or unreadable file path | Error |

Cycle detection uses an iterative depth-first search with three colours (white / grey / black), visiting jobs in id order. A cycle three levels deep is caught the same way as a direct one: hitting a grey node means a back edge, and the path from that node is reported.

---

## 5. Edge case register

| ID | Edge case (from the brief) | Expected handling | Rules |
|---|---|---|---|
| EC-01 | Two priority-9 jobs arrive when the pool is full of priority-9 jobs | Running jobs have effective priority 9, and a victim must be strictly lower. So there is no candidate: nothing is pre-empted, both new jobs wait in READY. | BR-09 |
| EC-02 | A dependency FAILs, is retried and SUCCEEDs | FAIL with retries left → RETRY_WAIT, which is not terminal, so children stay PENDING. When the retry succeeds, the children become READY that tick. No SKIP is ever printed. | BR-01, BR-05 |
| EC-03 | Backoff would push the retry start past 23:30 | If `retry_at ≥ 23:30`, RETRY_SCHEDULED is printed (with that time) and the job immediately becomes DEFERRED_NEXT_DAY. It also gets SLA_MISSED if not already raised. | BR-05, BR-12 |
| EC-04 | Ageing lifts a priority-3 job to equal a priority-6 job in the same tick | Both have effective priority 6, so the earlier SLA deadline wins, then the lower job id. This falls out of the BR-03 sort key; there is no special code. | BR-03, BR-04 |
| EC-05 | Diamond dependency where both parents finish in the same tick | Phase 1 processes both completions. Phase 3 then checks the child once and makes it READY once, with `ready_since = now`. It can start that same tick. | BR-01 |
| EC-06 | TIMEOUT on the last permitted attempt | No retries left, so FAILED_FINAL; the doubled backoff is never computed. Descendants are SKIPPED_UPSTREAM in the same tick. | BR-06, BR-07 |
| EC-07 | A queue holds exactly 5 slots while the other queue's only READY job needs a full pool | The other queue *has* a READY job, so the first queue's 6th dispatch is deferred, even though the other job also cannot start. A global slot stays idle for that tick. This follows the rule text; flagged for confirmation (D-01, Q-1). | BR-02, BR-11 |
| EC-08 | Cycle hidden three levels deep in the DAG | Caught by validation (V-11) before tick 0; the cycle path is printed and the program exits with code 2. | Req. 2 |

---

## 6. Domain model

### 6.1 Class diagram

```mermaid
classDiagram
    direction LR

    class JobDefinition {
        <<frozen dataclass>>
        +str id
        +int duration
        +int priority
        +int max_retries
        +tuple~str~ dependencies
        +Pool pool
        +int sla_deadline
        +str queue
    }

    class JobRun {
        +JobDefinition job
        +JobState state
        +int attempt
        +int? ready_since
        +int? started_at
        +int? frozen_priority
        +int? retry_at
        +int preempt_count
        +bool non_preemptible
        +bool at_risk_raised
        +bool missed_raised
        +is_terminal() bool
    }

    class JobState {
        <<enumeration>>
        PENDING
        READY
        RUNNING
        RETRY_WAIT
        SUCCESS
        FAILED_FINAL
        SKIPPED_UPSTREAM
        DEFERRED_NEXT_DAY
    }

    class Outcome {
        <<enumeration>>
        SUCCESS
        FAIL
        TIMEOUT
    }

    class Pool {
        <<enumeration>>
        DB
        ETL
        REPORT
    }

    class Catalogue {
        +dict~str, JobDefinition~ jobs
        +dict~str, list~ children
        +descendants(job_id) list~str~
    }

    class OutcomeBook {
        +result_for(job_id, attempt) Outcome
    }

    class Validator {
        +validate_catalogue(raw) list~Issue~
        +validate_outcomes(raw, catalogue) list~Issue~
        -find_cycle() list~str~?
    }

    class SimClock {
        +int now
        +advance()
        +fmt(minutes) str
    }

    class ResourceTracker {
        +int global_cap
        +dict pool_caps
        +can_start(job) bool
        +allocate(run)
        +release(run)
        +running_in_queue(queue) int
    }

    class RetryPolicy {
        +backoff(attempt, outcome) int
        +has_retry_left(run) bool
    }

    class Dispatcher {
        +effective_priority(run, now) int
        +order(ready, now) list~JobRun~
        +dispatch(now, runs, tracker) list~Event~
        -fairness_blocks(run, runs, tracker) bool
        -pick_victim(run, tracker) JobRun?
    }

    class SlaMonitor {
        +predicted_finish(run, now) int
        +evaluate(now, runs) list~Event~
    }

    class SchedulerEngine {
        +run() Timeline
        -process_completions()
        -release_retries()
        -unblock_children()
        -apply_cutoff()
    }

    class Event {
        <<frozen dataclass>>
        +int tick
        +EventType action
        +str job_id
        +int attempt
        +str reason
    }

    class Timeline {
        +list~Event~ events
        +render() str
    }

    class RunSummary {
        +per_queue() dict
        +render() str
    }

    JobRun --> JobDefinition
    JobRun --> JobState
    JobDefinition --> Pool
    Catalogue "1" o-- "*" JobDefinition
    OutcomeBook ..> Outcome
    Validator ..> Catalogue
    SchedulerEngine --> Catalogue
    SchedulerEngine --> OutcomeBook
    SchedulerEngine --> SimClock
    SchedulerEngine --> ResourceTracker
    SchedulerEngine --> RetryPolicy
    SchedulerEngine --> Dispatcher
    SchedulerEngine --> SlaMonitor
    SchedulerEngine "1" o-- "*" JobRun
    SchedulerEngine --> Timeline
    Timeline "1" o-- "*" Event
    RunSummary ..> JobRun
    Dispatcher ..> ResourceTracker
```

**Design notes**

- **Definition vs. runtime state.** `JobDefinition` is immutable and comes straight from the catalogue. Everything that changes lives in `JobRun`, so a job's inputs can never be changed by accident during the run.
- **Policies are small, separate, testable objects.** `RetryPolicy`, `Dispatcher`, `SlaMonitor` and `ResourceTracker` each own one group of rules and take `now` as an argument. Each can be unit-tested with a few hand-built jobs, without running the whole engine.
- **The engine owns the order, not the rules.** `SchedulerEngine` only decides *in which order* the phases run (§8) and calls the policies. Tie-break behaviour is therefore readable in one place.
- **Events, not prints.** Every state change appends an `Event`. Formatting happens only in `Timeline.render()`, so the output format can be changed to match the expected file without touching any rule logic.
- **Time is an integer.** All times are minutes since 00:00. `SimClock.fmt` converts to `HH:MM` only when printing.

---

## 7. Job lifecycle — state diagram

```mermaid
stateDiagram-v2
    [*] --> PENDING : loaded with dependencies
    [*] --> READY : loaded without dependencies

    PENDING --> READY : all parents SUCCESS
    PENDING --> SKIPPED_UPSTREAM : ancestor FAILED_FINAL
    PENDING --> DEFERRED_NEXT_DAY : unblocked after cut-off

    READY --> RUNNING : START
    READY --> DEFERRED_NEXT_DAY : cut-off 23.30

    RUNNING --> SUCCESS : outcome SUCCESS
    RUNNING --> READY : PREEMPT, same attempt, no backoff
    RUNNING --> RETRY_WAIT : FAIL or TIMEOUT, retries left
    RUNNING --> FAILED_FINAL : FAIL or TIMEOUT, no retries left

    RETRY_WAIT --> READY : backoff elapsed, next attempt
    RETRY_WAIT --> DEFERRED_NEXT_DAY : retry time after cut-off

    SUCCESS --> [*]
    FAILED_FINAL --> [*]
    SKIPPED_UPSTREAM --> [*]
    DEFERRED_NEXT_DAY --> [*]
```

| From | To | Trigger | Side effects | Event printed |
|---|---|---|---|---|
| — | PENDING / READY | Catalogue loaded | `ready_since = start` if READY | — |
| PENDING | READY | Last parent SUCCESS | `ready_since = now` | — |
| PENDING | SKIPPED_UPSTREAM | Ancestor FAILED_FINAL | — | `SKIP` |
| READY | RUNNING | Dispatcher | allocate slots; `started_at = now`; freeze effective priority | `START` |
| RUNNING | SUCCESS | Attempt ends, outcome SUCCESS | release slots | `FINISH` |
| RUNNING | RETRY_WAIT | FAIL/TIMEOUT with retries left | release slots; `retry_at`; `attempt += 1` | `FAIL`, `RETRY_SCHEDULED` |
| RUNNING | FAILED_FINAL | FAIL/TIMEOUT, no retries left | release slots; skip descendants | `FAIL` (reason marks final) |
| RUNNING | READY | Pre-empted | release slots; `preempt_count += 1`; `ready_since = now` | `PREEMPT` |
| RETRY_WAIT | READY | `now == retry_at` | `ready_since = now` | — |
| READY / RETRY_WAIT / PENDING | DEFERRED_NEXT_DAY | Cut-off (BR-12, D-12) | SLA_MISSED if not yet raised | `DEFERRED` |

Only PENDING jobs can be skipped: a job in READY, RUNNING or RETRY_WAIT already has every parent SUCCESS, and SUCCESS is terminal.

---

## 8. Tick processing order

Getting the timeline to match exactly depends on doing the same things in the same order every minute. At every tick `t`, the engine runs these six phases **in this order**. Inside a phase, jobs are handled in **ascending job id**, unless the phase says otherwise.

```mermaid
flowchart TD
    A([tick t]) --> P1["<b>1. Completions</b><br/>attempts ending at t: FINISH / FAIL / TIMEOUT<br/>→ retry or FAILED_FINAL + SKIP descendants<br/>(slots released)"]
    P1 --> P2["<b>2. Retry release</b><br/>RETRY_WAIT jobs with retry_at = t → READY"]
    P2 --> P3["<b>3. Unblock</b><br/>PENDING jobs whose parents are all SUCCESS → READY"]
    P3 --> C{t ≥ 23:30?}
    C -- yes --> P4["<b>4. Cut-off</b><br/>READY → DEFERRED_NEXT_DAY<br/>(+ SLA_MISSED)"]
    C -- no --> P5["<b>5. Dispatch</b><br/>ageing → sort → fairness → slots → pre-emption"]
    P4 --> P6["<b>6. SLA check</b><br/>SLA_MISSED / SLA_AT_RISK"]
    P5 --> P6
    P6 --> E{work left?}
    E -- yes --> A2([t + 1])
    E -- no --> S([print summary])
```

1. **Completions.** For every RUNNING job whose attempt ends at `t` (SUCCESS/FAIL at `start + d`, TIMEOUT at `start + 3d + 1`): print FINISH or FAIL, release its slots, then apply the retry policy (RETRY_SCHEDULED, or FAILED_FINAL followed by a SKIP for each non-terminal descendant in id order). Doing completions first means freed slots can be reused in this tick's dispatch.
2. **Retry release.** RETRY_WAIT jobs with `retry_at == t` become READY (`ready_since = t`).
3. **Unblock.** PENDING jobs whose parents are all SUCCESS become READY (`ready_since = t`). Because this runs after phase 1, a child can start in the same tick its last parent finishes.
4. **Cut-off** (only if `t ≥ 23:30`). Every READY job becomes DEFERRED_NEXT_DAY and gets SLA_MISSED if not already raised. Phase 5 is skipped.
5. **Dispatch** (only if `t < 23:30`) — see §9.
6. **SLA check.** For every job not SUCCESS: SLA_MISSED, else SLA_AT_RISK (BR-08). This runs after dispatch, so a job that just started is predicted from its start time.

**End of run.** The simulation stops after a tick when no job is RUNNING, and no job can still change state on its own: nothing in READY or RETRY_WAIT before the cut-off, and nothing PENDING whose parents could still finish. At that point, any job still PENDING (its parents were deferred) is marked DEFERRED_NEXT_DAY (D-12). The clock may run past 23:59 while jobs started before the cut-off finish; those times print as `24:05` etc. (D-14).

---

## 9. The dispatch decision — how ageing, fairness and pre-emption interact

This is the question the panel will ask, so the order is fixed and explained here.

```
for each READY job, in order (-effective_priority, sla_deadline, job_id):
    1. FAIRNESS   if its queue already holds 5 running slots and another
                  queue has a READY job        -> defer (stays READY), next job
    2. SLOTS      if a global slot AND a pool slot are free -> START, next job
    3. PRE-EMPT   if base priority == 9:
                     victims = running, same pool, preemptible,
                               effective priority < 9
                     pick lowest eff. priority, then latest start, then highest id
                     if victim.preempt_count == 2 -> mark non-preemptible, re-pick
                     if a victim is found -> PREEMPT victim, START job
    4. otherwise  stay READY, try the next job (lower jobs may fit other pools)
```

**How the three rules fit together:**

- **Ageing only decides the order.** It is computed once at the start of phase 5 and moves long-waiting jobs up the list. It never gives a job pre-emption rights: an aged job that reaches 9 still has base priority below 9, so it cannot pre-empt (D-07). But while running, the effective priority it started with protects it from being chosen as a victim.
- **Fairness is checked first, even for critical jobs.** Pre-emption is just another way of starting a job, so a queue that already holds 5 slots cannot pre-empt to reach 6 while another queue is waiting. Checking fairness first also means a pre-emption is never wasted on a job that would then be blocked anyway.
- **Pre-emption only happens when slots are full.** It is the fallback after step 2. It is limited to the critical job's own pool, needs a victim that is strictly lower in effective priority (so a 9 never pre-empts a 9 — EC-01), and is capped at two times per victim (BR-10).
- **No head-of-line blocking.** If the top job cannot start because its pool is full, lower jobs in other pools may still start. This keeps capacity busy without breaking the order: a lower job never takes a slot the higher job could have used.

**Worked example (one tick).** Global: 7 of 8 running. ETL pool full (4 of 4). Queue FIN holds 5 slots. READY jobs:

| Job | Base | Waiting | Eff. | Queue | Pool | Deadline |
|---|---|---|---|---|---|---|
| J20 | 9 | 0 min | 9 | OPS | ETL | 08:00 |
| J07 | 6 | 10 min | 6 | FIN | DB | 07:00 |
| J31 | 3 | 45 min | 6 | OPS | DB | 07:30 |

Sorted order: J20 (9), J07 (6, deadline 07:00), J31 (6, deadline 07:30).

1. **J20.** OPS holds fewer than 5 slots, so fairness passes. There is a global slot free, but ETL is full, so it cannot simply start. It is critical, so we look for an ETL victim: the running ETL job with the lowest effective priority below 9. Say that is J12 at priority 4, never pre-empted. J12 is PREEMPTED back to READY, and J20 STARTs. The global count stays at 7.
2. **J07.** FIN already holds 5 slots and OPS has a READY job (J31), so fairness defers J07.
3. **J31.** OPS passes fairness; one global slot and a DB slot are free → START. Global is now 8 of 8.

J12 (just pre-empted) is not considered again until the next tick (D-10).

---

## 10. Interfaces

### 10.1 Command file and CLI (provisional)

```
# commands.txt
LOAD_CATALOGUE data/jobs.json
LOAD_OUTCOMES  data/outcomes_run1.csv
START_TIME     00:00
RUN
SUMMARY
```

```
python -m scheduler commands.txt
```

Exit codes: `0` run completed · `2` validation failed (nothing scheduled) · `1` unexpected error.

### 10.2 Timeline output (provisional — the format will be matched to the expected file)

```
TICK   ACTION           JOB   ATTEMPT  REASON
06:00  START            J01   1        eff=6 pool=ETL queue=FINANCE
06:20  FAIL             J01   1        FAIL
06:20  RETRY_SCHEDULED  J01   2        backoff=5m retry_at=06:25
06:25  START            J01   2        eff=6 pool=ETL queue=FINANCE
06:31  SLA_AT_RISK      J01   2        predicted=06:45 deadline=06:30
06:45  FINISH           J01   2        SUCCESS
```

Event types: `START`, `FINISH`, `FAIL` (reason `FAIL`, `TIMEOUT`, with `FINAL` when retries are exhausted), `RETRY_SCHEDULED`, `PREEMPT`, `SKIP`, `DEFERRED`, `SLA_AT_RISK`, `SLA_MISSED`.

### 10.3 End-of-day summary (per queue, queues in name order)

Jobs total · SUCCESS · FAILED_FINAL · SKIPPED_UPSTREAM · DEFERRED_NEXT_DAY · total attempts · retries · pre-emptions · SLA_AT_RISK raised · SLA_MISSED raised · last finish time. Plus one overall line.

---

## 11. Module structure and ownership

> **Proposed split — to be confirmed by the team.** Each member owns complete rules end to end (code + tests), so each person can explain and change their own BRs live in the viva.

```
AI-093-PS-157/
├── scheduler/
│   ├── __main__.py      entry point                         Ayan
│   ├── cli.py           command file, exit codes            Ayan
│   ├── loader.py        catalogue + outcome parsing         Ayan
│   ├── validation.py    V-01..V-18, cycle detection         Ayan
│   ├── dag.py           readiness, skip propagation         Ayan     BR-01
│   ├── sla.py           predicted finish, alerts            Ayan     BR-08
│   ├── models.py        JobDefinition, JobRun, enums, Event shared (Ciena lead)
│   ├── clock.py         ticks <-> HH:MM                     Ciena
│   ├── engine.py        tick phases, timeout, cut-off       Ciena    BR-07, BR-12
│   ├── retry.py         backoff, exhaustion                 Ciena    BR-05, BR-06
│   ├── timeline.py      event formatting                    Ciena
│   ├── summary.py       per-queue summary                   Ciena
│   ├── resources.py     global + pool slot tracking         Darren   BR-02
│   └── dispatcher.py    ordering, ageing, fairness,         Darren   BR-03, BR-04,
│                        pre-emption                                  BR-09, BR-10, BR-11
├── tests/               one test file per module (owner writes it) + scenarios/
├── data/                sample catalogue, outcome files, expected output
├── docs/                design.md / design.pdf, decision-log.md
└── README.md
```

| Member | Modules | Business rules | Edge cases |
|---|---|---|---|
| **Ayan Lamba** | cli, loader, validation, dag, sla | BR-01, BR-08, V-01..V-18 | EC-02, EC-05, EC-08 |
| **Ciena Sunil** | models, clock, engine, retry, timeline, summary | BR-05, BR-06, BR-07, BR-12 | EC-03, EC-06 |
| **Darren Samuel Dcruz** | resources, dispatcher | BR-02, BR-03, BR-04, BR-09, BR-10, BR-11 | EC-01, EC-04, EC-07 |

Dependency direction (no cycles between modules): `cli → loader/validation → engine → {dag, retry, dispatcher, sla} → resources/clock/models`. `timeline` and `summary` only read events and job runs.

---

## 12. Decisions and open questions

These are the places where the brief can be read more than one way. Each has a default we will code (so work is not blocked) and is written so it is easy to change. Items marked **Q** will be asked on the team email thread; the expected output file in Week 2 will also settle several of them. These entries seed `docs/decision-log.md`.

| ID | Topic | Our default | Alternative | Ask? |
|---|---|---|---|---|
| D-01 | Fairness when the other queue's READY job cannot start (EC-07) | Defer anyway (rule text: "has READY jobs") | Only count READY jobs that could actually start | **Q-1** |
| D-02 | Exact TIMEOUT tick | `start + 3d + 1` (first tick where elapsed > 3d) | `start + 3d` | **Q-2** |
| D-03 | Cap on doubled TIMEOUT backoff | `min(2 × base, 60)` — cap applies after doubling | `2 × min(base, 60)`, up to 120 | **Q-3** |
| D-04 | Ageing clock after pre-emption | Resets: `ready_since = pre-emption tick` | Keep the original READY time | **Q-4** |
| D-05 | Effective priority of a running job | Frozen at its value when it started | Keep ageing while running | — |
| D-06 | Blocked top job | Skip it and try lower jobs (no head-of-line blocking) | Stop dispatching for the tick | — |
| D-07 | Who counts as "critical" | Base priority 9 only | Effective priority 9 (aged jobs too) | **Q-5** |
| D-08 | SLA_MISSED for FAILED_FINAL / SKIPPED jobs | Raised when the clock passes the deadline (they are "not SUCCESS") | Never raised for terminal failures | **Q-6** |
| D-09 | Tie between equal-priority victims | Latest start first, then highest job id | Earliest start / lowest id | — |
| D-10 | Can a pre-empted job restart in the same tick? | No, from the next tick | Yes | — |
| D-11 | Job-id ordering | Plain string comparison (`J02 < J10` only works with zero-padded ids) | Natural sort | confirm with sample data |
| D-12 | Retry after 23:30; PENDING jobs at end of day | Deferred at the moment the retry is scheduled; leftover PENDING jobs → DEFERRED_NEXT_DAY | Leave them PENDING in the summary | **Q-7** |
| D-13 | Missing outcome row | Treat as SUCCESS + warning | Validation error | **Q-8** |
| D-14 | Times after midnight | Print `24:05` | Print `00:05 (+1)` | — |
| D-15 | Simulation start time / submission times | 00:00, set with `START_TIME`; if the catalogue has a per-job submit time, the job enters the run then | — | confirm with sample data |
| D-16 | SLA_AT_RISK "remaining duration" for PENDING jobs | Own duration only (formula taken literally) | Include upstream critical path | **Q-9** |

---

## 13. Test strategy

- **Runner:** `pytest` from the repo root, as a single command. No other third-party packages.
- **Unit tests per rule:** every BR and V rule has at least one test whose name starts with its ID, e.g. `test_br05_timeout_backoff_doubled_and_capped`. The traceability table in the README maps each rule ID to its tests.
- **Scenario tests per edge case:** `tests/scenarios/test_ec01_*.py` … `test_ec08_*.py`. Each builds a tiny catalogue (2–6 jobs) and outcome list, runs the engine and checks the exact timeline lines.
- **Golden-file test:** the run on the sample data is compared line by line with the provided expected timeline. A mismatch prints a diff.
- **Determinism test:** run the same input twice and assert identical output.
- **Validation tests:** each invalid catalogue (self-loop, missing dependency, cycle at depth 1 and depth 3, bad fields) exits with code 2 and prints the expected messages without scheduling anything.

---

## 14. Delivery plan

| Week | Deliverable |
|---|---|
| 1 | This design document; BR register; module ownership; repo `AI-093-PS-157` created |
| 2 | Loader, validation, clock, resources, basic engine loop (START/FINISH, dependencies, BR-01..03); unit tests; sample data wired in |
| 3 | Retries, timeout, ageing, pre-emption, fairness, SLA, cut-off; all EC scenario tests; golden-file match |
| 4 | README, updated design PDF, decision log, 5-minute demo video, viva preparation (practise a live rule change per member) |
