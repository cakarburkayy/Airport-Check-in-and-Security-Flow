# Airport Check-in and Security Flow

Term project (Project 2) for SENG-331 Modelling and Simulation with Python.
We model the flow of passengers through check-in desks and security scanners as a discrete-event simulation with **SimPy**.

**Team:** Ceren Yüksel · Burkay Çakar · Nisa Atım

The work is split into three lanes (A: Model, B: Analysis, C: Design & animation). Who works on which lane in each phase is described in [PLAN.md](PLAN.md).

The [submission notebook](notebooks/Airport_Checkin_Security.ipynb) contains the complete model, Event Graph, experiments, and animation. It can be opened and rerun as a standalone file with the Python dependencies below. See [PLAN.md](PLAN.md) for the academic requirements.

## Model summary

| Parameter | Value |
|---|---|
| Passenger arrivals | Exponential, mean 1.5 min |
| Check-in | 5 desks, exponential service, mean 4 min |
| Security | 3 scanners, exponential service, mean 5 min |
| Experiment factors | Desks {3, 5} × scanners {2, 4} |
| Simulation type | Terminating: passengers accepted for 1440 min (one full day), then run until the system is empty |

## Repository structure

```
├── PLAN.md                     Project plan and task division
├── requirements.txt
├── notebooks/
│   ├── Airport_Checkin_Security.ipynb   Submission notebook
│   └── drafts/                         Lane notebooks
├── src/airport_sim/
│   ├── config.py               Parameters and experiment scenarios
│   ├── model.py                SimPy model (Lane A)
│   ├── monitor.py              Monitoring and metrics (Lane A)
│   ├── plots.py                B(t), Q(t) plots (Lane A)
│   ├── validation.py           Little's Law and Erlang-C checks (Lane A)
│   ├── analysis.py             Replications, confidence intervals, β, experiments (Lane B)
│   └── animation.py            2D animation, 10% bonus (Lane C)
├── docs/event_graph/           Event graph drawing (Lane C)
├── docs/handoff/               Handoff notes between phases
├── results/                    Generated plots and tables
└── tests/                      Unit and integration tests
```

## Run the notebook

Use a Python 3.11 environment. From the repository root, install the dependencies and open the submission notebook.

```bash
python -m pip install -r requirements.txt
python -m notebook notebooks/Airport_Checkin_Security.ipynb
```

Use **Restart Kernel and Run All Cells** in Jupyter. A clean-kernel command-line run and the regression suite can also be launched from the repository root.

```bash
python -m nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=180 notebooks/Airport_Checkin_Security.ipynb
python -m pytest -q
```

## Generated results

The notebook reproduces the following files in `results/`. When the notebook is copied out of the repository, it creates that directory beside the copy.

| Analysis | Files |
|---|---|
| Single-run traces and validation | `Bt_baseline.png`, `Qt_baseline.png`, `run_length.png`, `stage_a_baseline_metrics.csv`, `stage_a_little_law.csv`, `stage_a_erlang_c.csv`, `stage_a_run_length.csv` |
| Repeated runs and factorial analysis | `stage_b_replications.csv`, `stage_b_initial_ci.csv`, `stage_b_beta.csv`, `stage_b_scenario_intervals.csv`, `stage_b_paired_comparisons.csv`, `stage_b_factorial_effects.csv`, `stage_b_runtime.csv`, `stage_b_interaction.png`, `stage_b_effects.png` |
| Animation | `animation.gif` |

The Event Graph is embedded in the notebook and also available as a [PNG](docs/event_graph/event_graph.png). [Graphviz instructions](docs/event_graph/README.md) cover regenerating the PNG from its DOT source.
