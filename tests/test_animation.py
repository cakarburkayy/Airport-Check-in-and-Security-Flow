"""Check Lane C replay using a hand-written log and the production SimPy model.

Run (from the repo root):  python -m pytest -q
"""

import os
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from airport_sim import animation, monitor  # noqa: E402
from airport_sim.config import Config  # noqa: E402
from airport_sim.model import (EVENT_NAMES, EV_ARRIVAL, EV_DEPARTURE, EV_END_CHECKIN,  # noqa: E402
                               EV_START_CHECKIN, EV_START_SECURITY, RunResult, run_simulation)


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
    run = run_simulation(cfg, seed=42)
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
    assert final["departed"] == n_arrived == run.num_served


def test_animate_writes_gif(tmp_path):
    out = tmp_path / "sub" / "anim.gif"
    run = run_simulation(Config(N_DESKS=3, N_SCANNERS=2, OPEN_TIME=60), seed=1)
    assert animation.animate(run, str(out), step=2.0, fps=10, max_time=40) == str(out)
    from PIL import Image
    with Image.open(out) as img:
        assert img.n_frames == 21  # t = 0, 2, ..., 38, plus the end time 40


def test_animate_long_queue(tmp_path):
    # unstable security (2 scanners): queue longer than MAX_DOTS -> "+k" label path
    run = run_simulation(Config(N_DESKS=5, N_SCANNERS=2, OPEN_TIME=300), seed=3)
    length = len(animation.state_at(run, 300)["queue_security"])
    assert length > animation.MAX_DOTS
    fig, render = animation._replay_figure(run)
    render(300)
    assert f"+{length - animation.MAX_DOTS} more waiting" in _labels(fig)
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
        img.seek(img.n_frames - 1)
        assert img.info["duration"] >= 900


def test_empty_event_log_with_passengers_is_an_error():
    run = run_simulation(Config(OPEN_TIME=30, LOG_EVENTS=False), seed=1)
    assert run.num_served > 0
    with pytest.raises(ValueError, match="LOG_EVENTS"):
        animation.state_at(run, 10.0)
    with pytest.raises(ValueError, match="LOG_EVENTS"):
        animation.animate(run, "unused.gif")


def _labels(fig):
    return [text.get_text() for text in fig.axes[0].texts]


def test_frame_counts_all_real_events_including_between_samples():
    run = run_simulation(Config(OPEN_TIME=60), seed=42)
    rep = animation._Replayer(run)
    totals = Counter()
    previous = -1.0
    for t in (0, 5, 15, 45, 60, run.sim_end_time):
        changes = rep.advance(t)
        assert changes == Counter(name for time, _, name in run.event_log if previous < time <= t)
        totals.update(changes)
        previous = t
    assert totals == dict.fromkeys(EVENT_NAMES, run.num_served)
    assert rep.arrived == rep.departed == run.num_served


def test_full_baseline_replay_matches_exact_monitor_at_every_event():
    run = run_simulation(Config(), seed=42)
    rep = animation._Replayer(run)
    for t, qc, qs, bc, bs in monitor.event_states(run):
        rep.advance(t)
        state = rep.state()
        assert len(state["queue_checkin"]) == qc
        assert len(state["queue_security"]) == qs
        assert sum(pid is not None for pid in state["desks"]) == bc
        assert sum(pid is not None for pid in state["scanners"]) == bs
        assert rep.arrived - rep.departed == qc + qs + bc + bs
    assert rep.departed == run.num_served


def test_render_shows_strict_closure_and_drained_terminal():
    fig, render = animation._replay_figure(hand_run())
    render(1)
    assert "Admissions open" in _labels(fig)
    assert "2/2 busy" in _labels(fig)
    render(2)
    assert "Closed · draining" in _labels(fig)
    assert "2.00 min" in _labels(fig)
    assert "3 in terminal" in _labels(fig)
    render(10)
    assert "Terminal empty" in _labels(fig)
    assert "0 in terminal" in _labels(fig)
    assert "0/1 busy" in _labels(fig)


@pytest.mark.parametrize(("kwargs", "name"), [
    ({"step": 0}, "step"), ({"fps": float("inf")}, "fps"),
    ({"max_time": -1}, "max_time"), ({"out_path": "unused.mp4"}, "out_path"),
])
def test_invalid_export_parameters(kwargs, name):
    with pytest.raises(ValueError, match=name):
        animation.animate(hand_run(), **kwargs)


def test_export_keeps_previous_output_if_replay_fails(tmp_path):
    filepath = tmp_path / "verified.gif"
    run = hand_run()
    animation.animate(run, filepath, step=5, fps=10)
    verified = filepath.read_bytes()
    run.event_log.insert(0, (0, 1, "TELEPORT"))
    with pytest.raises(ValueError, match="unknown event"):
        animation.animate(run, filepath, step=5, fps=10)
    assert filepath.read_bytes() == verified
    assert list(tmp_path.iterdir()) == [filepath]


def test_event_graph_contains_production_events_and_exclusive_horizon():
    from PIL import Image

    graph_dir = Path(__file__).resolve().parents[1] / "docs" / "event_graph"
    source = (graph_dir / "event_graph.dot").read_text(encoding="utf-8")
    assert all(f">{name}</FONT>" in source for name in EVENT_NAMES)
    assert "Run -> CloseAdmissions" in source
    assert "[tA < H]" in source and "[t + tA < H]" in source
    with Image.open(graph_dir / "event_graph.png") as graph:
        assert graph.format == "PNG"
        graph.verify()
