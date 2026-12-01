# Technical audit and Stage A verification

The baseline is upstream `main` at `f867df7e525445fc4f55a4e1cabecfe457de57a6`. The local branch `work/full-project-implementation` starts at that commit. The working checkout is in `C:/Users/Public/Airport-Check-in-and-Security-Flow` because file creation in the original Documents workspace failed on this Windows host.

## Repository inventory

```text
.gitignore
PLAN.md
README.md
requirements.txt
docs/
  event_graph/README.md
  handoff/{B-phase1,C-phase2,TEMPLATE}.md
notebooks/
  Airport_Checkin_Security.ipynb
  drafts/{_demo_model.py,lane-a-validation.ipynb,lane-c.ipynb}
results/.gitkeep
src/airport_sim/
  __init__.py  analysis.py  animation.py  config.py  model.py
  monitor.py   plots.py     validation.py
tests/
  test_analysis.py    test_animation.py   test_demo_model.py
  test_smoke.py       test_validation.py
```

No repository `AGENTS.md` was present. Seven upstream branch tips and 31 reachable commits were inspected.

| Upstream branch | Tip | Relevant contents |
|---|---|---|
| `main` | `f867df7` | Starting tree with the merged analysis, animation and validation preparations |
| `fix/pick-model-metrics` | `d7bc149` | Merged draft fallback checks |
| `lane-a/validation-prep` | `fa6835e` | Same file tree as the baseline. Erlang-C and run-length helpers are already on main |
| `lane-b/analysis` | `83da0c0` | Merged statistical helpers and cap reporting |
| `lane-c/design` | `273ff5f` | Additional Graphviz source, PNG, handoff and notebook Sections 2–3 |
| `plan/fill-gaps` | `89c9ecb` | Merged plan decisions on exact metrics, ties, logging, tolerance and paired intervals |
| `plan/project-plan-and-skeleton` | `4a93158` | Original plan and code interfaces |

`Config` supplies model and scenario inputs. `model` supplies the passenger records, event log and monitor traces. `monitor` turns each run into the ten metrics consumed by `analysis` and `validation`. `plots` and `animation` consume the event log. The lane notebooks develop independent sections for the submission notebook.

The baseline had five unimplemented methods in `AirportSystem`, two monitor methods, `summarize`, both trace plots, and the optional `animate_pygame` stub. The main notebook contained outline text and commented examples. The draft helper supplied a simplified model for Lane A validation and Lane C animation. Its clock used last departure even when the period had yet to close. Baseline tests verified statistical routines against fixtures, Erlang-C formulas, animation replay and GIF output, fallback behavior and configuration defaults. The actual model smoke test was skipped. Python 3.11 and the dependencies from `requirements.txt` were installed in `.venv`. The baseline suite finished with 60 passed and one skipped. `pip check` found no broken requirements.

## Requirements matrix at the starting commit

| Stage | Requirement and PLAN.md reference | Baseline status | Evidence or gap |
|---|---|---|---|
| A | Config defaults, scenario factors and traffic intensities (§§1–2, §7) | Implemented and verified | `Config`, `EXPERIMENTS` and smoke tests |
| A | FIFO tandem model, passenger records, event log and stable interfaces (§§1–3, §5 Phase 1) | Partially implemented | Data contracts exist. `AirportSystem` raises `NotImplementedError` |
| A | Admission horizon and complete drainage (§2, §5 Phase 1) | Incorrect | The production model is a stub. The draft end time can precede closure. Its arrival loop schedules a timeout beyond closure |
| A | Independent, reproducible arrival and service draws suitable for pairing (§1, §6) | Missing | The production RNG is unimplemented and the draft uses one stream |
| A | DT monitor and ten exact metrics, including tied-event peaks (§§1, 4, 7 and §5 Phase 2) | Missing | Periodic sampling, state measurement and `summarize` are stubs |
| A | Empty-to-empty Little's Law for both queues and the system (§§1, 4, 7) | Missing | Queue and system occupancy areas are unavailable |
| A | Event-based B(t), Q(t) and cumulative queue averages (§§1, 4, 7 and §5 Phase 2) | Missing | Both plot functions are stubs |
| A | Erlang-C comparison and admission-length study (§§2, 4 and §5 Phase 3) | Partially implemented | Formulas and helpers pass fixture tests. Existing notebook uses the draft fallback |
| A | Real model output, verification tests and notebook Sections 4–5 (§5 and §7) | Blocked | Production stubs prevent real output and cause the smoke test to skip |
| B | t intervals, seed sequencing, initial estimates and absolute-error study (§1, §4 and §5 Phase 1) | Implemented and verified | `analysis.py` passes fixture tests |
| B | Real baseline replications, updated intervals and runtime (§5 Phase 2) | Blocked | Initial tests use fixture data because the production simulator is unavailable |
| B | Scenario- and metric-specific β, relative security fallback and per-metric reporting (§1, §4 and §5 Phase 2) | Partially implemented | Cap flags exist. `run_experiments` applies one absolute β |
| B | All ten metric intervals for the baseline and 2×2 design, paired contrasts, effects and interaction plots (§§1, 4, 7 and §5 Phase 3) | Missing | Scenario inputs exist. Dedicated factorial analysis and Sections 6–8 are absent |
| C | Conceptual model and event graph files and Sections 2–3 (§3, §5 Phase 1, §7) | Implemented but unverified | Assets and draft exist on `origin/lane-c/design`. The baseline graph README lists the first arrival delay as zero |
| C | Real-event replay, usable GIF or MP4 and Section 9 (§1, §5 Phases 2–3, §7) | Partially implemented | Existing replay and GIF code pass fixture tests. The draft uses a fallback and the real-model export is unverified |
| C | Optional pygame preview | Out of scope | Matplotlib playback meets the animation requirement. The pygame stub is unused |
| D | Single self-contained notebook, embedded code and graph, Sections 1 and 10, and English explanations (§§1, 5–7) | Partially implemented | Submission notebook is an outline |
| D | Clean-kernel run, complete result files, documentation and final verification (§5 final phase and §7) | Missing | Integration and full execution are pending |
| — | Presentation, rehearsal and person-specific GitHub handoffs (§5 presentation, §6, §7) | Out of scope | Local development brief excludes these items |

## Stage A verification

Each passenger follows the five documented lifecycle events. Admissions are in `[0, OPEN_TIME)`. With the default `SIM_TIME=None`, termination requires both closure and an empty system. An explicit cap returns the state at that time if the normal end has yet to occur. Delays in a capped run use completed passengers and occupancy uses the full observed interval. The three streams assign service draws in admission order so a passenger keeps the same draws under a capacity change.

The monitor stores periodic preview traces. Exact summaries replay the event log, or the same timestamps from passenger records with logging disabled. Events at a shared time are grouped before a new occupancy state is emitted. The five full-day scenario tests verify FIFO, capacities, passenger conservation, final occupancy, exact metric bounds, Little's Law and compatibility with the existing animation replay. The hand-computed fixture exercises queue areas, busy time, queue peaks between DT samples and simultaneous arrivals and releases.

Notebook Sections 4–5 are in `notebooks/drafts/lane-a-validation.ipynb`. The baseline uses seed 42 and the validation studies use 30 replications per configuration or horizon. The model served all 958 arrivals and the run ended at 1,623.62 min. The largest absolute Little's Law area residual was about `2.91e-10` passenger-minutes. In the five-desk, four-scanner case the check-in and security mean waits were 0.27 and 5.08 min, versus 0.28 and 4.93 min in Erlang-C. The three-desk utilization fell below its equilibrium reference. The finite-run denominator includes the drain period, when desks can become idle while passengers remain at security.

Run the following commands from the checkout root with an installed virtual environment.

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q --basetemp .venv/pytest-stage-a
.\.venv\Scripts\python.exe -m nbconvert --to notebook --execute notebooks/drafts/lane-a-validation.ipynb --output stage-a-executed.ipynb --output-dir results
```

The notebook writes the baseline metrics, Little's Law check, Erlang-C comparison, run-length data and three PNG figures to `results/`. The executed notebook in that directory contains the tables and figures.
