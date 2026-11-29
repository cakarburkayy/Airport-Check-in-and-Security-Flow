# Handoff: Lane B, Phase 1 (Nisa → Burkay)

File name: `docs/handoff/B-phase1.md`

## Done

All four Lane B functions in `analysis.py` are implemented and unit-tested with fake data (the real model is not ready yet):

- **`confidence_interval(data, confidence)`**: t-based CI, `X̄ ± t(n−1, 1−α/2)·√(S²/n)`. Returns a `CIResult(mean, half_width, lower, upper)` named tuple (it unpacks like a tuple).
- **`required_replications(data, beta, confidence, max_n)`**: iterative `n* = min{i ≥ n : t(i−1, 1−α/2)·√(S²(n)/i) ≤ β}` with S² from the initial n runs. Returns n if n already meets β. If no i ≤ `max_n` meets β it raises `BetaNotReachedError` (with `n_estimate`, an upper bound for the real n*) instead of returning `max_n` as if it were n*.
- **`replicate(config, n, sim_fn, summarize_fn, start)`**: n replications with `seed = RANDOM_SEED + r`, `summarize` applied to each. Returns a DataFrame with columns `replication`, `seed`, then the `METRIC_KEYS`. `start` continues the seed sequence for extra replications (r = n0, n0+1, …), so no seed is reused.
- **`run_experiments(experiments, base, ...)`**: for every config in `config.EXPERIMENTS` (baseline D5_S3 + 2×2 desks {3,5} × scanners {2,4}): n0 runs → 95% CI for `avg_delay_checkin` and `avg_delay_security` → n* per metric → `n_star = max` over the two queues → `n_star − n0` extra runs → CIs recomputed with all n* runs. If β is not reachable within `max_n`, it runs `max_n` replications and the summary says so (`n_star_reached = False`, `n_star = <NA>`, `n_runs = max_n`, `n_star_estimate`). Returns `ExperimentResults(replications, summary)`.
- Extra helper: **`ci_table(df, metrics, confidence)`** → mean / half-width / lower / upper per metric (handy for the notebook).

All defaults (n0, β, confidence level, max n, seed) come from `Config` (`NUM_REPLICATIONS`, `TARGET_ERROR`, `CONFIDENCE_LEVEL`, `MAX_REPLICATIONS`, `RANDOM_SEED`). No fixed interface was changed.

## Where (file / function / notebook section)

- `src/airport_sim/analysis.py`: `confidence_interval`, `required_replications`, `replicate`, `ci_table`, `run_experiments`, `CIResult`, `ExperimentResults`, `DELAY_METRICS`
- `tests/test_analysis.py`: unit tests (fake `sim_fn` / `summarize`)
- Notebook sections 6, 7, 8: not started (they need the real model)

## How to run (command or cell)

```bash
pip install -r requirements.txt
python -m pytest -q
```

Once the model and `summarize` work (notebook cell):

```python
from airport_sim import analysis
from airport_sim.config import Config

df = analysis.replicate(Config())          # n0 = 10 baseline runs
analysis.ci_table(df)                      # Section 6: 95% CIs for both queues
res = analysis.run_experiments()           # Sections 7-8: n*, extended CIs, all 5 configs
res.summary                                # one row per (experiment, metric)
res.replications                           # every run, long format
```

To test without the model, pass `sim_fn=` and `summarize_fn=` (see the fakes at the top of `tests/test_analysis.py`).

## What I checked and results

`pytest`: 32 passed, 1 skipped (`test_single_run`, waits for Lane A).

- CI matches `scipy.stats.t.interval` for n ∈ {2, 10, 50} and confidence ∈ {0.90, 0.95, 0.99}. Hand example: data 1..5 → mean 3, half-width 2.776445·√(2.5/5) ≈ 1.963.
- Coverage: 2000 CIs from n = 10 fake runs cover the true mean between 93% and 97% of the time.
- n* hand example: n0 = 10, S² = 4, β = 1, 95% → i = 17 fails (2.120·2/√17 = 1.028 > 1), i = 18 passes (2.110·2/√18 = 0.995) → **n* = 18**. Also checked: n* is minimal (half-width(n*) ≤ β < half-width(n* − 1)), returns n0 when n0 is already enough (also when n0 > `max_n`), zero variance gives a zero-width CI and n* = n0, `BetaNotReachedError` at `max_n` with an upper-bound estimate.
- `replicate`: seeds are 42, 43, …; same seed gives the same numbers; with 400 fake runs the 99% CI contains the known mean 7.0.
- `run_experiments`: all 5 experiments, factors taken from `config_for`, total runs per experiment = n*, seeds 42 … 42 + n* − 1 with no gaps, n0 CI from the first n0 runs, final CI from all n* runs, settings from a custom `base` Config are used.

## Unfinished / TODO (by priority)

1. Connect to the real model: once `run_simulation` + `summarize` work, run `analysis.replicate(Config())` and `analysis.run_experiments()` with no fakes (the defaults already point to `model.run_simulation` and `monitor.summarize`).
2. Notebook Sections 6–7 (baseline): table with the n0 = 10 CIs for both queues, n*, and the CIs with n* runs (`res.summary` has every column).
3. Section 8 (Phase 3, Ceren): main effects / interaction for the 2×2 design. Not implemented; `res.replications` has `N_DESKS` / `N_SCANNERS` columns ready for a `groupby`.

## Watch out / known issues

- **Unstable configs may need many runs.** With 2–3 scanners the security queue grows all day (PLAN Section 2), so the variance of `avg_delay_security` across days may be large and n* may be big, possibly above `MAX_REPLICATIONS = 1000`. Then `run_experiments` runs 1000 replications and reports `n_star_reached = False` with `n_star_estimate`; report it as "β not reached with 1000 runs", never as n*. Check the run time on the baseline first. If it is too slow, lower `max_n` or `LOG_EVENTS=False` for the replications, and state it in the notebook.
- **β may still be missed after extending.** n* uses S² from the n0 runs. The final CI re-estimates S² from n* runs, so the final half-width can come out slightly above β. The `beta_met` column shows this. Following the plan, we do not iterate again. In the notebook, explain every row with `beta_met = False`: give the final half-width next to β and say whether it comes from the re-estimated S² (`n_star_reached = True`) or from the `max_n` cap (`n_star_reached = False`).
- **n* per experiment is the max over both queues**, so one CI is usually tighter than β. The per-metric value is in `n_star_metric`.
- The skeleton's `confidence_interval` returned `(mean, half_width)`. It now returns 4 values, `(mean, half_width, lower, upper)`. Code that unpacks 2 values must use `ci.mean, ci.half_width` instead. `run_experiments` now returns `ExperimentResults` instead of a single DataFrame. These are Lane B functions, not fixed interfaces.
- `analysis.py` now imports `model` (and so `simpy`) at module level, because `run_simulation` / `summarize` are the defaults for `sim_fn` / `summarize_fn`. pandas and scipy are still imported inside the functions.
- `replicate` does not require all 10 `METRIC_KEYS`. It keeps whatever `summarize` returns (in Phase 1 `summarize` may only have the delays), with `METRIC_KEYS` columns first.
