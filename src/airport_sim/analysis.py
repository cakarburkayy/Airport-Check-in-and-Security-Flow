"""Output analysis: replications, confidence intervals, number of replications
for beta, factor experiments.

Owner: Lane B

Formulas used:
    Confidence interval:  X_bar(n) +- t_{n-1, 1-alpha/2} * sqrt(S^2(n) / n)
    Number of replications needed for an absolute error beta:
        n* = min{ i >= n : t_{i-1, 1-alpha/2} * sqrt(S^2(n) / i) <= beta }
    (rough estimate: n ~ S^2 * (t / beta)^2)

Default values of confidence, beta, n0 and max_n come from `Config`; nothing
is hard-coded here.

Note: pandas and scipy are imported inside the functions, so the package
can be imported with lightweight dependencies.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations, product
from typing import TYPE_CHECKING, Callable, NamedTuple, Sequence

from .config import Config, EXPERIMENTS, config_for
from .model import RunResult, run_simulation
from .monitor import METRIC_KEYS, summarize

if TYPE_CHECKING:
    import pandas as pd

# Precision-target metrics. The factorial analysis covers all METRIC_KEYS.
DELAY_METRICS = ("avg_delay_checkin", "avg_delay_security")


class CIResult(NamedTuple):
    """Confidence interval for a mean: mean +- half_width = [lower, upper]."""
    mean: float
    half_width: float
    lower: float
    upper: float


@lru_cache(maxsize=4096)
def _t_quantile(confidence: float, df: int) -> float:
    """t_{df, 1-alpha/2} with alpha = 1 - confidence."""
    from scipy import stats

    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    return float(stats.t.isf((1 - confidence) / 2, df))


def _clean(data: Sequence[float]) -> list[float]:
    """Convert to floats and require at least two finite observations."""
    data = [float(x) for x in data]
    if len(data) < 2:
        raise ValueError(f"need at least 2 observations, got {len(data)}")
    if any(not math.isfinite(x) for x in data):
        raise ValueError("data contains NaN or infinity")
    return data


def confidence_interval(data: Sequence[float],
                        confidence: float = Config.CONFIDENCE_LEVEL) -> CIResult:
    """t-based confidence interval for the mean of independent observations.

    X_bar(n) +- t_{n-1, 1-alpha/2} * sqrt(S^2(n) / n)

    Returns CIResult(mean, half_width, lower, upper); it unpacks like a tuple.
    Needs at least 2 observations (S^2 is undefined for n = 1).
    """
    data = _clean(data)
    n = len(data)
    mean = statistics.mean(data)
    s2 = statistics.variance(data)  # sample variance, divisor n - 1
    half_width = _t_quantile(confidence, n - 1) * math.sqrt(s2 / n)
    return CIResult(mean, half_width, mean - half_width, mean + half_width)


class BetaNotReachedError(RuntimeError):
    """required_replications found no i <= max_n that meets beta.

    Attributes: max_n, s2 (S^2 of the initial runs) and n_estimate =
    ceil(S^2 * (t_{max_n-1, 1-alpha/2} / beta)^2), an upper bound for the real
    n* (t only decreases as i grows past max_n).
    """

    def __init__(self, beta: float, max_n: int, s2: float, n_estimate: int):
        self.beta, self.max_n, self.s2, self.n_estimate = beta, max_n, s2, n_estimate
        super().__init__(f"beta = {beta} is not reached with at most {max_n} "
                         f"replications (S^2 = {s2:.4g}, n* <= {n_estimate})")


def required_replications(data: Sequence[float], beta: float,
                          confidence: float = Config.CONFIDENCE_LEVEL,
                          max_n: int = Config.MAX_REPLICATIONS) -> int:
    """Total number of replications n* needed for an absolute error beta.

    n* = min{ i >= n : t_{i-1, 1-alpha/2} * sqrt(S^2(n) / i) <= beta }

    S^2(n) is the sample variance of the n initial runs in `data` and is kept
    fixed while i grows. If the current n already meets beta, n is returned.
    If no i <= max_n meets beta, BetaNotReachedError is raised, so a capped
    value is never returned as if it were n*.
    """
    data = _clean(data)
    n = len(data)
    if not math.isfinite(beta) or beta <= 0:
        raise ValueError(f"beta must be finite and positive, got {beta}")
    if max_n < 2:
        raise ValueError("max_n must be at least 2")
    s2 = statistics.variance(data)
    for i in range(n, max(n, max_n) + 1):
        if _t_quantile(confidence, i - 1) * math.sqrt(s2 / i) <= beta:
            return i
    t = _t_quantile(confidence, max(n, max_n) - 1)
    raise BetaNotReachedError(beta, max_n, s2, math.ceil(s2 * (t / beta) ** 2))


def replicate(config: Config, n: int | None = None,
              sim_fn: Callable[[Config, int], RunResult] = run_simulation,
              summarize_fn: Callable[[RunResult], dict] = summarize,
              start: int = 0) -> "pd.DataFrame":
    """Runs n independent replications and summarizes each one.

    Replication r uses seed = config.RANDOM_SEED + r, for r = start, ...,
    start + n - 1. `start` lets extra replications continue the seed sequence
    (e.g. start = n0 when extending from n0 to n*), so no seed is reused.

    sim_fn / summarize_fn default to model.run_simulation / monitor.summarize;
    tests pass fakes.

    Returns a DataFrame with one row per replication: columns "replication",
    "seed", then the METRIC_KEYS returned by summarize_fn (in METRIC_KEYS
    order), then any extra keys.
    """
    import pandas as pd

    n = config.NUM_REPLICATIONS if n is None else n
    if n < 0 or start < 0:
        raise ValueError("n and start must be non-negative")
    rows = []
    for r in range(start, start + n):
        seed = config.RANDOM_SEED + r
        row = dict(summarize_fn(sim_fn(config, seed)))
        row["replication"] = r
        row["seed"] = seed
        rows.append(row)

    df = pd.DataFrame(rows)
    metric_cols = [k for k in METRIC_KEYS if k in df.columns]
    extra_cols = [c for c in df.columns
                  if c not in metric_cols and c not in ("replication", "seed")]
    return df.reindex(columns=["replication", "seed"] + metric_cols + extra_cols)


def ci_table(df: "pd.DataFrame", metrics: Sequence[str] = DELAY_METRICS,
             confidence: float = Config.CONFIDENCE_LEVEL) -> "pd.DataFrame":
    """Table with n, mean, half_width, lower, upper for each metric column."""
    import pandas as pd

    rows = []
    for m in metrics:
        ci = confidence_interval(df[m], confidence)
        rows.append({"metric": m, "n": len(df[m]), **ci._asdict()})
    return pd.DataFrame(rows).set_index("metric")


@dataclass
class ExperimentResults:
    """Output of run_experiments.

    replications: long format, one row per (experiment, replication), with
        columns experiment, N_DESKS, N_SCANNERS, replication, seed, metrics...
        Rows with replication < n0 are the initial runs, the rest are extras.
    summary: one row per (experiment, metric) with
        * the CI from the n0 initial runs (*_n0),
        * absolute_beta and its pilot n*, or an estimate if it exceeds the cap,
        * beta and beta_rule for the target actually used,
        * n_star_metric: n* for that metric, or <NA> if beta cannot be reached
          within max_n (then n_star_reached is False and n_star_estimate holds
          an upper bound for the real n*),
        * n_star: n* of the experiment = max over the metrics (<NA> if any
          metric did not reach beta),
        * n_runs: replications actually run (n_star, or max_n if not reached),
        * the CI recomputed from all n_runs runs (*_final) and beta_met.
    """
    replications: "pd.DataFrame"
    summary: "pd.DataFrame"


def _plan_precision(data, mean, metric, cfg, beta, confidence, max_n):
    """Estimate n* for the absolute target and apply the permitted fallback."""
    try:
        absolute_n = required_replications(data, beta, confidence, max_n)
        return {
            "absolute_n_star": absolute_n, "absolute_n_star_estimate": absolute_n,
            "beta": beta, "beta_rule": "absolute", "n_star_metric": absolute_n,
            "n_star_estimate": absolute_n,
        }
    except BetaNotReachedError as err:
        absolute_estimate = err.n_estimate

    plan = {
        "absolute_n_star": None, "absolute_n_star_estimate": absolute_estimate,
        "beta": beta, "beta_rule": "absolute", "n_star_metric": None,
        "n_star_estimate": absolute_estimate,
    }
    fraction = cfg.SECURITY_RELATIVE_ERROR
    if (metric == "avg_delay_security" and cfg.N_SCANNERS in (2, 3)
            and fraction is not None and mean > 0):
        relative_beta = fraction * mean
        plan.update(beta=relative_beta, beta_rule="relative_security")
        try:
            relative_n = required_replications(data, relative_beta, confidence, max_n)
            plan.update(n_star_metric=relative_n, n_star_estimate=relative_n)
        except BetaNotReachedError as err:
            plan["n_star_estimate"] = err.n_estimate
    return plan


def run_experiments(experiments: list[dict] = EXPERIMENTS,
                    base: Config | None = None,
                    n0: int | None = None,
                    beta: float | None = None,
                    confidence: float | None = None,
                    max_n: int | None = None,
                    metrics: Sequence[str] = DELAY_METRICS,
                    sim_fn: Callable[[Config, int], RunResult] = run_simulation,
                    summarize_fn: Callable[[RunResult], dict] = summarize,
                    ) -> ExperimentResults:
    """Runs the replication procedure for every experiment configuration.

    For each experiment (default: config.EXPERIMENTS = baseline + 2x2):
        1. n0 replications -> CI for each metric (default: delay in both queues)
        2. n* per metric with required_replications; the experiment uses
           n_star = max over the metrics
        3. n_star - n0 extra replications (seeds continue from RANDOM_SEED + n0)
        4. CIs recomputed from all n_star replications

    If the absolute target exceeds the cap, only security delay in two- or
    three-scanner scenarios can use SECURITY_RELATIVE_ERROR times its pilot
    mean. If the selected target is still beyond the cap, the cap is reported
    as n_runs and n_star is missing. The final intervals re-estimate variance
    and are checked against beta separately from the pilot-based decision.

    n0, beta, confidence and max_n default to base.NUM_REPLICATIONS,
    base.TARGET_ERROR, base.CONFIDENCE_LEVEL and base.MAX_REPLICATIONS.
    """
    import pandas as pd

    base = base or Config()
    n0 = base.NUM_REPLICATIONS if n0 is None else n0
    beta = base.TARGET_ERROR if beta is None else beta
    confidence = base.CONFIDENCE_LEVEL if confidence is None else confidence
    max_n = base.MAX_REPLICATIONS if max_n is None else max_n
    if n0 < 2 or not experiments or not metrics:
        raise ValueError("need at least two pilot runs, one experiment and one metric")
    if len({exp["name"] for exp in experiments}) != len(experiments):
        raise ValueError("experiment names must be unique")

    all_reps, summary_rows = [], []
    for exp in experiments:
        cfg = config_for(exp, base)
        fraction = cfg.SECURITY_RELATIVE_ERROR
        if fraction is not None and not 0 < fraction < 1:
            raise ValueError("SECURITY_RELATIVE_ERROR must be between 0 and 1, or None")
        df = replicate(cfg, n0, sim_fn=sim_fn, summarize_fn=summarize_fn)

        ci_n0 = {m: confidence_interval(df[m], confidence) for m in metrics}
        plans = {
            metric: _plan_precision(df[metric], ci_n0[metric].mean, metric,
                                    cfg, beta, confidence, max_n)
            for metric in metrics
        }
        counts = [plan["n_star_metric"] for plan in plans.values()]
        n_star = None if None in counts else max(counts)
        n_runs = max(max_n, n0) if n_star is None else n_star

        if n_runs > n0:
            extra = replicate(cfg, n_runs - n0, sim_fn=sim_fn,
                              summarize_fn=summarize_fn, start=n0)
            df = pd.concat([df, extra], ignore_index=True)

        for m in metrics:
            final = confidence_interval(df[m], confidence)
            plan = plans[m]
            summary_rows.append({
                "experiment": exp["name"],
                "N_DESKS": cfg.N_DESKS,
                "N_SCANNERS": cfg.N_SCANNERS,
                "metric": m,
                "n0": n0,
                "mean_n0": ci_n0[m].mean,
                "half_width_n0": ci_n0[m].half_width,
                "lower_n0": ci_n0[m].lower,
                "upper_n0": ci_n0[m].upper,
                "absolute_beta": beta,
                **plan,
                "n_star_reached": plan["n_star_metric"] is not None,
                "n_star": n_star,
                "n_runs": n_runs,
                "mean_final": final.mean,
                "half_width_final": final.half_width,
                "lower_final": final.lower,
                "upper_final": final.upper,
                # S^2 is re-estimated with n_runs runs, so beta may still be
                # missed slightly; this flag makes that visible.
                "beta_met": final.half_width <= plan["beta"],
            })

        df.insert(0, "N_SCANNERS", cfg.N_SCANNERS)
        df.insert(0, "N_DESKS", cfg.N_DESKS)
        df.insert(0, "experiment", exp["name"])
        all_reps.append(df)

    summary = pd.DataFrame(summary_rows)
    for col in ("absolute_n_star", "absolute_n_star_estimate",
                "n_star_metric", "n_star", "n_star_estimate"):
        summary[col] = summary[col].astype("Int64")  # None -> <NA>
    return ExperimentResults(
        replications=pd.concat(all_reps, ignore_index=True),
        summary=summary,
    )


def scenario_intervals(replications: "pd.DataFrame", metrics: Sequence[str] = METRIC_KEYS,
                       confidence: float = Config.CONFIDENCE_LEVEL) -> "pd.DataFrame":
    """Report all scenario means and t intervals, and observed queue records."""
    import pandas as pd

    peak_metrics = {"max_queue_checkin", "max_queue_security"}
    tables = []
    factors = ["experiment", "N_DESKS", "N_SCANNERS"]
    for (experiment, desks, scanners), runs in replications.groupby(factors, sort=False):
        table = ci_table(runs, metrics, confidence)
        table["observed_max"] = [runs[m].max() if m in peak_metrics else None for m in metrics]
        tables.append(table.reset_index().assign(
            experiment=experiment, N_DESKS=desks, N_SCANNERS=scanners,
        ))
    if not tables:
        raise ValueError("at least one scenario is required")
    return pd.concat(tables, ignore_index=True)[
        factors + ["metric", "n", "mean", "half_width", "lower", "upper", "observed_max"]
    ]


def _matched_metrics(scenarios, metrics):
    """Align scenarios on their shared replication IDs and verify equal seeds."""
    frames = [scenario.set_index("replication") for scenario in scenarios]
    common = frames[0].index
    for frame in frames:
        if not frame.index.is_unique:
            raise ValueError("duplicate replication IDs within a scenario")
        if frame.index.hasnans or frame["seed"].isna().any() or not frame["seed"].is_unique:
            raise ValueError("replication IDs and seeds must be present and seeds must be unique")
        common = common.intersection(frame.index)
    if len(common) < 2:
        raise ValueError("at least two shared replications are required for a paired interval")

    ordered = common.sort_values()
    matched = [frame.loc[ordered] for frame in frames]
    seeds = matched[0]["seed"].to_numpy()
    if any((frame["seed"].to_numpy() != seeds).any() for frame in matched[1:]):
        raise ValueError("paired replications must have matching seeds")
    return [frame[list(metrics)] for frame in matched]


def paired_scenario_comparisons(
    replications: "pd.DataFrame",
    metrics: Sequence[str] = METRIC_KEYS,
    confidence: float = Config.CONFIDENCE_LEVEL,
) -> "pd.DataFrame":
    """Report paired t intervals for scenario A minus scenario B for every pair."""
    import pandas as pd

    tables = []
    for (name_a, runs_a), (name_b, runs_b) in combinations(
        replications.groupby("experiment", sort=False), 2
    ):
        matched_a, matched_b = _matched_metrics((runs_a, runs_b), metrics)
        intervals = ci_table(matched_a - matched_b, metrics, confidence).reset_index()
        tables.append(intervals.assign(experiment_a=name_a, experiment_b=name_b))
    if not tables:
        raise ValueError("at least two scenarios are required")
    return pd.concat(tables, ignore_index=True)[
        ["experiment_a", "experiment_b", "metric", "n", "mean", "half_width", "lower", "upper"]
    ]


def factorial_effects(
    replications: "pd.DataFrame",
    metrics: Sequence[str] = METRIC_KEYS,
    confidence: float = Config.CONFIDENCE_LEVEL,
) -> "pd.DataFrame":
    """Report two-level effects and t intervals from four-way matched contrasts.

    Supply only the four factorial cells. Within a shared replication, each
    main effect is high minus low averaged over the other factor. The usual
    two-level interaction effect is half the difference between simple effects.
    """
    import pandas as pd

    cells = {
        cell: runs
        for cell, runs in replications.groupby(["N_DESKS", "N_SCANNERS"], sort=True)
    }
    desks = sorted({desk for desk, _ in cells})
    scanners = sorted({scanner for _, scanner in cells})
    combinations_2x2 = list(product(desks, scanners))
    if len(desks) != 2 or len(scanners) != 2 or set(cells) != set(combinations_2x2):
        raise ValueError("provide the four cells of a complete 2x2 factorial design")
    low_low, low_high, high_low, high_high = _matched_metrics(
        [cells[cell] for cell in combinations_2x2], metrics
    )
    desks_at_low_scanners = high_low - low_low
    desks_at_high_scanners = high_high - low_high
    contrasts = {
        "desks": (desks_at_low_scanners + desks_at_high_scanners) / 2,
        "scanners": ((low_high - low_low) + (high_high - high_low)) / 2,
        "desks_x_scanners": (desks_at_high_scanners - desks_at_low_scanners) / 2,
    }
    tables = [
        ci_table(values, metrics, confidence).reset_index().assign(effect=effect)
        for effect, values in contrasts.items()
    ]
    return pd.concat(tables, ignore_index=True)[
        ["effect", "metric", "n", "mean", "half_width", "lower", "upper"]
    ]
