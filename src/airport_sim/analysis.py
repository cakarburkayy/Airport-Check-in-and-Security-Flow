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
from typing import TYPE_CHECKING, Callable, NamedTuple, Sequence

from .config import Config, EXPERIMENTS, config_for
from .model import RunResult, run_simulation
from .monitor import METRIC_KEYS, summarize

if TYPE_CHECKING:
    import pandas as pd

# Metrics for which the project asks for confidence intervals and n*
# (mean delay in each queue).
DELAY_METRICS = ("avg_delay_checkin", "avg_delay_security")


class CIResult(NamedTuple):
    """Confidence interval for a mean: mean +- half_width = [lower, upper]."""
    mean: float
    half_width: float
    lower: float
    upper: float


def _t_quantile(confidence: float, df: int) -> float:
    """t_{df, 1-alpha/2} with alpha = 1 - confidence."""
    from scipy import stats

    return float(stats.t.ppf(1 - (1 - confidence) / 2, df))


def _clean(data: Sequence[float]) -> list[float]:
    """Floats of data; at least 2 values and no NaN (a NaN would make every
    statistic NaN without an error)."""
    data = [float(x) for x in data]
    if len(data) < 2:
        raise ValueError(f"need at least 2 observations, got {len(data)}")
    if any(math.isnan(x) for x in data):
        raise ValueError("data contains NaN; check summarize() for empty runs")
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
    if beta <= 0:
        raise ValueError(f"beta must be positive, got {beta}")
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

    If beta cannot be reached within max_n for a metric, max_n replications
    are run and the summary marks it (n_star_reached False, n_star <NA>), so
    the capped count is never reported as n*.

    n0, beta, confidence and max_n default to base.NUM_REPLICATIONS,
    base.TARGET_ERROR, base.CONFIDENCE_LEVEL and base.MAX_REPLICATIONS.
    """
    import pandas as pd

    base = base or Config()
    n0 = base.NUM_REPLICATIONS if n0 is None else n0
    beta = base.TARGET_ERROR if beta is None else beta
    confidence = base.CONFIDENCE_LEVEL if confidence is None else confidence
    max_n = base.MAX_REPLICATIONS if max_n is None else max_n

    all_reps, summary_rows = [], []
    for exp in experiments:
        cfg = config_for(exp, base)
        df = replicate(cfg, n0, sim_fn=sim_fn, summarize_fn=summarize_fn)

        ci_n0 = {m: confidence_interval(df[m], confidence) for m in metrics}
        n_star_by_metric, estimate_by_metric = {}, {}
        for m in metrics:
            try:
                n_star_by_metric[m] = required_replications(df[m], beta, confidence, max_n)
            except BetaNotReachedError as err:
                n_star_by_metric[m] = None
                estimate_by_metric[m] = err.n_estimate
        reached = all(v is not None for v in n_star_by_metric.values())
        n_star = max(n_star_by_metric.values()) if reached else None
        n_runs = n_star if reached else max(max_n, n0)

        if n_runs > n0:
            extra = replicate(cfg, n_runs - n0, sim_fn=sim_fn,
                              summarize_fn=summarize_fn, start=n0)
            df = pd.concat([df, extra], ignore_index=True)

        for m in metrics:
            final = confidence_interval(df[m], confidence)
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
                "n_star_metric": n_star_by_metric[m],
                "n_star_reached": n_star_by_metric[m] is not None,
                "n_star_estimate": estimate_by_metric.get(m, n_star_by_metric[m]),
                "n_star": n_star,
                "n_runs": n_runs,
                "mean_final": final.mean,
                "half_width_final": final.half_width,
                "lower_final": final.lower,
                "upper_final": final.upper,
                # S^2 is re-estimated with n_runs runs, so beta may still be
                # missed slightly; this flag makes that visible.
                "beta_met": final.half_width <= beta,
            })

        df.insert(0, "N_SCANNERS", cfg.N_SCANNERS)
        df.insert(0, "N_DESKS", cfg.N_DESKS)
        df.insert(0, "experiment", exp["name"])
        all_reps.append(df)

    summary = pd.DataFrame(summary_rows)
    for col in ("n_star_metric", "n_star", "n_star_estimate"):
        summary[col] = summary[col].astype("Int64")  # None -> <NA>
    return ExperimentResults(
        replications=pd.concat(all_reps, ignore_index=True),
        summary=summary,
    )
