"""Model validation: theoretical M/M/c (Erlang-C) values and a run-length study.

Owner: Lane A (Phase 3)

Each station is an M/M/c queue when it is stable:
    * check-in: Poisson arrivals (rate lambda), c = N_DESKS, exponential service
    * security: by Burke's theorem the departure process of a stable M/M/c
      queue is Poisson with the same rate, so security also sees Poisson
      arrivals at rate lambda (c = N_SCANNERS).
If rho = lambda * E[S] / c >= 1 there is no steady state and no theoretical
value (the terminating simulation still works, the queue just keeps growing).

Erlang-C formulas (a = lambda * E[S], rho = a / c):
    P(wait) = (a^c / c!) / (1 - rho) / ( sum_{k<c} a^k / k! + (a^c / c!) / (1 - rho) )
    Wq = P(wait) * E[S] / (c * (1 - rho)),  Lq = lambda * Wq,
    W = Wq + E[S],  L = lambda * W

The simulation starts empty and runs OPEN_TIME minutes, so its mean delays
are expected to be somewhat below the long-run Erlang-C values (PLAN Section 2).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Callable, Sequence

from .config import Config

if TYPE_CHECKING:
    import pandas as pd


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
