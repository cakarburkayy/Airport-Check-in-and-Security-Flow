"""Model validation: theoretical M/M/c (Erlang-C) values and a run-length study.

Owner: Lane A (Phase 3)

Each station is an M/M/c queue when it is stable:
    * check-in: Poisson arrivals (rate lambda), c = N_DESKS, exponential service
    * security: by Burke's theorem the departure process of a stable M/M/c
      queue in STEADY STATE is Poisson with the same rate, so in the long run
      security also sees Poisson arrivals at rate lambda (c = N_SCANNERS).
If rho = lambda * E[S] / c >= 1 there is no steady state and no theoretical
value (the terminating simulation still works, the queue just keeps growing).

Erlang-C formulas (a = lambda * E[S], rho = a / c):
    P(wait) = (a^c / c!) / (1 - rho) / ( sum_{k<c} a^k / k! + (a^c / c!) / (1 - rho) )
    Wq = P(wait) * E[S] / (c * (1 - rho)),  Lq = lambda * Wq,
    W = Wq + E[S],  L = lambda * W

The Erlang-C values are LONG-RUN (steady-state) references. Our runs are
terminating: they start empty and arrivals stop after OPEN_TIME, so they are
not in steady state. On average the daily mean delay is expected to be
somewhat below the long-run value (PLAN Section 2), but with few replications
random variation can put a single estimate on either side.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Callable, Sequence

from .config import Config

if TYPE_CHECKING:
    import pandas as pd
    from .model import RunResult


def little_law_table(run: "RunResult") -> "pd.DataFrame":
    """Compare exact occupancy areas with passenger totals for a drained run."""
    import pandas as pd

    from .monitor import summarize

    if run.sim_end_time < run.config.OPEN_TIME or any(
        record.departure is None for record in run.records
    ):
        raise ValueError("Little's Law requires a full admission period and complete drainage")

    metrics = summarize(run)
    duration = run.sim_end_time
    throughput = len(run.records) / duration if duration else 0.0
    rows = []
    for scope, count_key, delay_key, record_field in (
        ("Check-in queue", "avg_num_queue_checkin", "avg_delay_checkin", "checkin_delay"),
        ("Security queue", "avg_num_queue_security", "avg_delay_security", "security_delay"),
        ("System", "avg_num_in_system", "avg_time_in_system", "time_in_system"),
    ):
        observed = metrics[count_key]
        area = observed * duration
        passenger_total = math.fsum(getattr(record, record_field) for record in run.records)
        little_count = throughput * metrics[delay_key]
        rows.append({
            "scope": scope,
            "throughput_per_min": throughput,
            "occupancy_area": area,
            "passenger_time_total": passenger_total,
            "mean_occupancy": observed,
            "throughput_times_mean_delay": little_count,
            "consistent": (
                math.isclose(area, passenger_total, rel_tol=1e-10, abs_tol=1e-9)
                and math.isclose(observed, little_count, rel_tol=1e-10, abs_tol=1e-9)
            ),
        })
    return pd.DataFrame(rows).set_index("scope")


def erlang_c(arrival_rate: float, mean_service: float, c: int) -> dict:
    """Steady-state M/M/c values; Wq etc. are math.inf if rho >= 1."""
    a = arrival_rate * mean_service   # offered load
    rho = a / c
    if rho >= 1:
        return {"rho": rho, "stable": False, "p_wait": 1.0,
                "Wq": math.inf, "Lq": math.inf, "W": math.inf, "L": math.inf}
    last = a ** c / math.factorial(c) / (1 - rho)
    p_wait = last / (sum(a ** k / math.factorial(k) for k in range(c)) + last)
    wq = p_wait * mean_service / (c * (1 - rho))
    w = wq + mean_service
    return {"rho": rho, "stable": True, "p_wait": p_wait,
            "Wq": wq, "Lq": arrival_rate * wq, "W": w, "L": arrival_rate * w}


def theory_table(config: Config) -> "pd.DataFrame":
    """Erlang-C values for both stations of a config (one row per station)."""
    import pandas as pd

    lam = config.arrival_rate
    rows = [
        {"station": "checkin", "servers": config.N_DESKS,
         **erlang_c(lam, config.CHECKIN_MEAN, config.N_DESKS)},
        {"station": "security", "servers": config.N_SCANNERS,
         **erlang_c(lam, config.SECURITY_MEAN, config.N_SCANNERS)},
    ]
    return pd.DataFrame(rows).set_index("station")


def run_length_study(base: Config, open_times: Sequence[float], n: int | None = None,
                     sim_fn: Callable | None = None,
                     summarize_fn: Callable | None = None,
                     metrics: Sequence[str] = ("avg_delay_checkin",
                                               "avg_delay_security"),
                     ) -> "pd.DataFrame":
    """Mean delay vs. admission period OPEN_TIME (shows the instability).

    For each value in open_times, runs n replications (seed = RANDOM_SEED + r)
    of base.with_overrides(OPEN_TIME=...) and averages the metrics.
    sim_fn / summarize_fn default to model.run_simulation / monitor.summarize.
    Returns one row per OPEN_TIME with columns OPEN_TIME, n, and the metric means.
    """
    import pandas as pd

    if sim_fn is None:
        from .model import run_simulation as sim_fn
    if summarize_fn is None:
        from .monitor import summarize as summarize_fn
    n = base.NUM_REPLICATIONS if n is None else n

    rows = []
    for open_time in open_times:
        cfg = base.with_overrides(OPEN_TIME=open_time)
        stats = [summarize_fn(sim_fn(cfg, cfg.RANDOM_SEED + r)) for r in range(n)]
        rows.append({"OPEN_TIME": open_time, "n": n,
                     **{m: sum(s[m] for s in stats) / n for m in metrics}})
    return pd.DataFrame(rows)


# Simulation metric -> Erlang-C value it estimates, per station
_THEORY_FOR = {
    "checkin": {"avg_delay_checkin": "Wq", "avg_num_queue_checkin": "Lq",
                "util_checkin": "rho"},
    "security": {"avg_delay_security": "Wq", "avg_num_queue_security": "Lq",
                 "util_security": "rho"},
}


def compare_with_theory(config: Config, n: int | None = None,
                        sim_fn: Callable | None = None,
                        summarize_fn: Callable | None = None,
                        confidence: float | None = None) -> "pd.DataFrame":
    """Simulation CIs next to the Erlang-C values for the stable stations.

    Runs n replications of `config` (seed = RANDOM_SEED + r) and, for each
    stable station, compares the mean delay (and, when summarize returns
    them, the time-average queue length and utilization) with Wq, Lq, rho.
    Unstable stations are skipped. The downstream reference also requires a
    stable upstream station for Burke's theorem to apply.

    Returns one row per (station, metric): theory, sim mean, CI, the relative
    difference (sim - theory) / theory, and theory_in_ci. theory_in_ci is
    information, NOT a pass/fail test of the model: the CI is for the mean of
    a one-day terminating run, the theory is a long-run value, so they need
    not agree even for a correct model. Judge the model by the size of the
    gap and by how it shrinks as OPEN_TIME grows (run_length_study).
    """
    import pandas as pd

    from .analysis import confidence_interval

    if sim_fn is None:
        from .model import run_simulation as sim_fn
    if summarize_fn is None:
        from .monitor import summarize as summarize_fn
    n = config.NUM_REPLICATIONS if n is None else n
    confidence = config.CONFIDENCE_LEVEL if confidence is None else confidence

    stats = [summarize_fn(sim_fn(config, config.RANDOM_SEED + r)) for r in range(n)]
    theory = theory_table(config)
    rows = []
    for station, mapping in _THEORY_FOR.items():
        if not theory.loc[station, "stable"] or (
            station == "security" and not theory.loc["checkin", "stable"]
        ):
            continue
        for metric, key in mapping.items():
            if metric not in stats[0]:
                continue
            ci = confidence_interval([s[metric] for s in stats], confidence)
            value = float(theory.loc[station, key])
            rows.append({
                "station": station, "servers": int(theory.loc[station, "servers"]),
                "metric": metric, "theory": value, "n": n,
                "sim_mean": ci.mean, "half_width": ci.half_width,
                "lower": ci.lower, "upper": ci.upper,
                "rel_diff": (ci.mean - value) / value if value else math.nan,
                "theory_in_ci": ci.lower <= value <= ci.upper,
            })
    return pd.DataFrame(rows)


def plot_run_length(df: "pd.DataFrame", metrics: Sequence[str] = ("avg_delay_checkin",
                                                                  "avg_delay_security"),
                    theory: dict | None = None, out_path: str | None = None, ax=None):
    """Mean delay vs. OPEN_TIME from run_length_study (one line per metric).

    theory: optional {metric: Erlang-C value} drawn as dashed horizontal lines
    (only for stable stations; an unstable station has no limit and its line
    keeps rising). Saves to out_path if given; returns the Axes.
    """
    import matplotlib.pyplot as plt

    if ax is None:
        _, ax = plt.subplots(figsize=(7, 4))
    labels = {"avg_delay_checkin": "Check-in", "avg_delay_security": "Security"}
    for m in metrics:
        label = labels.get(m, m)
        line, = ax.plot(df["OPEN_TIME"], df[m], "o-", label=label)
        if theory and m in theory and math.isfinite(theory[m]):
            ax.axhline(theory[m], ls="--", color=line.get_color(),
                       label=f"{label} (Erlang-C)")
    ax.set_xlabel("Admission period (min)")
    ax.set_ylabel("Mean delay in queue (min)")
    ax.set_title(f"Mean delay vs. run length (n = {int(df['n'].iloc[0])} replications)")
    ax.legend()
    ax.grid(alpha=0.3)
    if out_path:
        ax.figure.savefig(out_path, dpi=150, bbox_inches="tight")
    return ax
