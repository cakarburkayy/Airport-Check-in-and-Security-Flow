"""Unit tests for animation.py (Lane C), using fake event logs.

The real model is not ready yet, so the tests use
  * a hand-written event_log with known states, and
  * a small SimPy tandem queue (test fixture only, not the project model)
    that writes an event_log in the same format as model.RunResult.

Run (from the repo root):  python -m pytest -q
"""

import os
import random
import sys

import pytest
import simpy

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from airport_sim import animation  # noqa: E402
from airport_sim.config import Config  # noqa: E402
from airport_sim.model import (EV_ARRIVAL, EV_DEPARTURE, EV_END_CHECKIN,  # noqa: E402
                               EV_START_CHECKIN, EV_START_SECURITY, RunResult)


def hand_run():
    """2 desks, 1 scanner, 3 passengers.

    pid 1: desk 0-4, security queue 4-6, scanner 6-9
    pid 2: desk 1-3, scanner 3-6
    pid 3: check-in queue 2-3, desk 3-7 (slot freed by pid 2), security queue 7-9,
           scanner 9-10
    """
    log = [
        (0.0, 1, EV_ARRIVAL), (0.0, 1, EV_START_CHECKIN),
        (1.0, 2, EV_ARRIVAL), (1.0, 2, EV_START_CHECKIN),
        (2.0, 3, EV_ARRIVAL),                              # both desks busy -> queue
        (3.0, 2, EV_END_CHECKIN), (3.0, 2, EV_START_SECURITY),
        (3.0, 3, EV_START_CHECKIN),                        # pid 3 takes desk freed by pid 2
        (4.0, 1, EV_END_CHECKIN),                          # scanner busy -> security queue
        (6.0, 2, EV_DEPARTURE), (6.0, 1, EV_START_SECURITY),
        (7.0, 3, EV_END_CHECKIN),
        (9.0, 1, EV_DEPARTURE), (9.0, 3, EV_START_SECURITY),
        (10.0, 3, EV_DEPARTURE),
    ]
    cfg = Config(N_DESKS=2, N_SCANNERS=1, OPEN_TIME=2.0)
    return RunResult(config=cfg, seed=0, event_log=log, sim_end_time=10.0)


def simpy_run(cfg: Config, seed: int) -> RunResult:
    """Small tandem queue that fills event_log like the real model will."""
    rng = random.Random(seed)
    env = simpy.Environment()
    desks = simpy.Resource(env, cfg.N_DESKS)
    scanners = simpy.Resource(env, cfg.N_SCANNERS)
    res = RunResult(config=cfg, seed=seed)

    def log(pid, name):
        res.event_log.append((env.now, pid, name))

    def passenger(pid):
        log(pid, EV_ARRIVAL)
        with desks.request() as req:
            yield req
            log(pid, EV_START_CHECKIN)
            yield env.timeout(rng.expovariate(1 / cfg.CHECKIN_MEAN))
        log(pid, EV_END_CHECKIN)
        with scanners.request() as req:
            yield req
            log(pid, EV_START_SECURITY)
            yield env.timeout(rng.expovariate(1 / cfg.SECURITY_MEAN))
        log(pid, EV_DEPARTURE)

    def arrivals():
        pid = 0
        while True:
            yield env.timeout(rng.expovariate(1 / cfg.ARRIVAL_MEAN))
            if env.now > cfg.OPEN_TIME:
                return
            pid += 1
            env.process(passenger(pid))

    env.process(arrivals())
    env.run()
    res.sim_end_time = env.now
    return res


def test_state_at_hand_example():
    run = hand_run()
    s = animation.state_at(run, 2.5)
    assert s == {"queue_checkin": [3], "desks": [1, 2], "queue_security": [],
                 "scanners": [None], "departed": 0}
    s = animation.state_at(run, 3.0)  # events at exactly t are applied
    assert s["queue_checkin"] == [] and s["desks"] == [1, 3]  # pid 3 reuses slot 1
    assert s["scanners"] == [2]
    s = animation.state_at(run, 5.0)
    assert s["desks"] == [None, 3] and s["queue_security"] == [1]
    s = animation.state_at(run, 6.0)
    assert s["scanners"] == [1] and s["queue_security"] == [] and s["departed"] == 1
    s = animation.state_at(run, 100.0)
    assert s == {"queue_checkin": [], "desks": [None, None], "queue_security": [],
                 "scanners": [None], "departed": 3}


def test_state_before_start_is_empty():
    s = animation.state_at(hand_run(), -1.0)
    assert s["desks"] == [None, None] and s["departed"] == 0


def test_unsorted_log_and_bad_events():
    run = hand_run()
    # times in reverse order; events with the same time keep their log order
    reversed_times = RunResult(config=run.config, seed=0,
                               event_log=sorted(run.event_log, key=lambda e: -e[0]))
    for t in (2.5, 3.0, 5.0, 9.0):
        assert animation.state_at(reversed_times, t) == animation.state_at(run, t)

    bad = RunResult(config=run.config, seed=0, event_log=[(0.0, 1, "TELEPORT")])
    with pytest.raises(ValueError):
        animation.state_at(bad, 1.0)
    full = RunResult(config=Config(N_DESKS=1), seed=0, event_log=[
        (0.0, 1, EV_ARRIVAL), (0.0, 1, EV_START_CHECKIN),
        (0.0, 2, EV_ARRIVAL), (0.0, 2, EV_START_CHECKIN)])
    with pytest.raises(ValueError):
        animation.state_at(full, 1.0)


@pytest.mark.parametrize("desks,scanners", [(3, 2), (5, 3), (5, 4)])
def test_state_consistent_with_simpy_log(desks, scanners):
    cfg = Config(N_DESKS=desks, N_SCANNERS=scanners, OPEN_TIME=240)
    run = simpy_run(cfg, seed=42)
    n_arrived = sum(e[2] == EV_ARRIVAL for e in run.event_log)
    rep = animation._Replayer(run)
    t = 0.0
    while t <= run.sim_end_time:
        rep.advance(t)
        s = rep.state()
        busy_d = sum(p is not None for p in s["desks"])
        busy_s = sum(p is not None for p in s["scanners"])
        # FIFO with free servers: nobody waits while a server is idle
        assert not (s["queue_checkin"] and busy_d < desks)
        assert not (s["queue_security"] and busy_s < scanners)
        # incremental replay == replay from scratch
        if int(t) % 37 == 0:
            assert s == animation.state_at(run, t)
        arrived = sum(e[2] == EV_ARRIVAL and e[0] <= t for e in run.event_log)
        in_sys = len(s["queue_checkin"]) + len(s["queue_security"]) + busy_d + busy_s
        assert in_sys + s["departed"] == arrived
        t += 1.0
    final = animation.state_at(run, run.sim_end_time)
    assert final["departed"] == n_arrived


def test_animate_writes_gif(tmp_path):
    out = tmp_path / "sub" / "anim.gif"
    run = simpy_run(Config(N_DESKS=3, N_SCANNERS=2, OPEN_TIME=60), seed=1)
    assert animation.animate(run, str(out), step=2.0, fps=10, max_time=40) == str(out)
    from PIL import Image
    with Image.open(out) as img:
        assert img.n_frames == 21  # t = 0, 2, ..., 38, plus the end time 40


def test_animate_long_queue(tmp_path):
    # unstable security (2 scanners): queue longer than MAX_DOTS -> "+k" label path
    run = simpy_run(Config(N_DESKS=5, N_SCANNERS=2, OPEN_TIME=300), seed=3)
    rep = animation._Replayer(run)
    rep.advance(300)
    assert len(rep.queue_security) > animation.MAX_DOTS
    animation.animate(run, str(tmp_path / "long.gif"), step=50.0, max_time=300)


def test_animate_keeps_backend_and_shows_end(tmp_path):
    import matplotlib
    import matplotlib.pyplot as plt

    backend = matplotlib.get_backend()
    n_figs = len(plt.get_fignums())
    run = hand_run()  # sim_end_time = 10, not a multiple of step = 4
    animation.animate(run, str(tmp_path / "h.gif"), step=4.0)
    assert matplotlib.get_backend() == backend
    assert len(plt.get_fignums()) == n_figs  # no pyplot figure left open
    from PIL import Image
    with Image.open(tmp_path / "h.gif") as img:
        assert img.n_frames == 4  # t = 0, 4, 8, and the end time 10


def test_empty_event_log_with_passengers_is_an_error():
    run = simpy_run(Config(OPEN_TIME=30), seed=1)
    run.system_times = [1.0, 2.0]   # passengers served ...
    run.event_log = []              # ... but LOG_EVENTS was off
    with pytest.raises(ValueError, match="LOG_EVENTS"):
        animation.state_at(run, 10.0)
    with pytest.raises(ValueError, match="LOG_EVENTS"):
        animation.animate(run, "unused.gif")
