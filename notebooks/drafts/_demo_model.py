"""TEMPORARY stand-in for the real model, used only by the draft notebooks.

Delete this file once model.run_simulation and monitor.summarize work
(Lane A). It is NOT the project model: no Monitor traces (t, Qc, Qs, Bc, Bs),
and demo_summarize returns only the delay / time-in-system metrics.

It follows the same interface as the real model, so the draft notebooks only
need to switch `sim_fn` / `summarize_fn`:
    demo_run(config, seed) -> RunResult   (records, delays, event_log, sim_end_time)
    demo_summarize(run)    -> dict with a subset of METRIC_KEYS
    pick_model(...)        -> the real model if it is ready, else the demo (loudly)
"""

from __future__ import annotations

import random
import statistics

import simpy

from airport_sim.config import Config
from airport_sim.model import (EV_ARRIVAL, EV_DEPARTURE, EV_END_CHECKIN,
                               EV_START_CHECKIN, EV_START_SECURITY,
                               PassengerRecord, RunResult)


def demo_run(config: Config, seed: int) -> RunResult:
    """Terminating tandem queue: arrivals until OPEN_TIME, run until empty."""
    rng = random.Random(seed)
    env = simpy.Environment()
    desks = simpy.Resource(env, config.N_DESKS)
    scanners = simpy.Resource(env, config.N_SCANNERS)
    res = RunResult(config=config, seed=seed)

    def log(pid, name):
        res.event_log.append((env.now, pid, name))

    def passenger(pid):
        rec = PassengerRecord(pid, arrival=env.now)
        log(pid, EV_ARRIVAL)
        with desks.request() as req:
            yield req
            rec.start_checkin = env.now
            log(pid, EV_START_CHECKIN)
            yield env.timeout(rng.expovariate(1 / config.CHECKIN_MEAN))
        rec.end_checkin = env.now
        log(pid, EV_END_CHECKIN)
        with scanners.request() as req:
            yield req
            rec.start_security = env.now
            log(pid, EV_START_SECURITY)
            yield env.timeout(rng.expovariate(1 / config.SECURITY_MEAN))
        rec.departure = env.now
        log(pid, EV_DEPARTURE)
        res.records.append(rec)
        res.checkin_delays.append(rec.checkin_delay)
        res.security_delays.append(rec.security_delay)
        res.system_times.append(rec.time_in_system)

    def arrivals():
        pid = 0
        while True:
            yield env.timeout(rng.expovariate(1 / config.ARRIVAL_MEAN))
            if env.now > config.OPEN_TIME:
                return
            pid += 1
            env.process(passenger(pid))

    env.process(arrivals())
    env.run()
    # Event E = departure of the last passenger. env.now can be later: the
    # arrival process's last timeout (past OPEN_TIME) may end after it.
    res.sim_end_time = max((r.departure for r in res.records), default=0.0)
    return res


def demo_summarize(run: RunResult) -> dict:
    """Delay metrics only (the real summarize has all METRIC_KEYS)."""
    return {
        "avg_delay_checkin": statistics.mean(run.checkin_delays),
        "avg_delay_security": statistics.mean(run.security_delays),
        "avg_time_in_system": statistics.mean(run.system_times),
    }


# Metrics the draft notebooks read from summarize() (validation needs both delays)
REQUIRED_METRICS = ("avg_delay_checkin", "avg_delay_security")


def _demo(reason: str):
    print(f"WARNING: using the TEMPORARY demo model, because the real model "
          f"is not ready: {reason}")
    return demo_run, demo_summarize, "TEMPORARY demo model"


def pick_model(need_summarize: bool = True,
               required_metrics=REQUIRED_METRICS):
    """Returns (sim_fn, summarize_fn, source).

    The real model is used only if model.run_simulation works on a short
    test run and, when need_summarize, monitor.summarize works AND returns
    every key in required_metrics. Otherwise the demo is used and a WARNING
    says what is not ready, so a missing piece inside the real model is never
    hidden silently. Other errors (real bugs) are raised, not hidden.
    Always check the printed source before using the results.
    """
    from airport_sim import model, monitor

    try:
        run = model.run_simulation(Config(OPEN_TIME=30), 1)
        if need_summarize:
            stats = monitor.summarize(run)
    except NotImplementedError as err:
        return _demo(f"NotImplementedError({err})")
    if need_summarize:
        missing = [k for k in required_metrics if k not in stats]
        if missing:
            return _demo(f"monitor.summarize does not return {missing} yet")
    return model.run_simulation, monitor.summarize, "real model"
