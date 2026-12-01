"""Exact and end-to-end checks for the terminating tandem simulation."""

import math
import sys
from collections import defaultdict, deque
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from airport_sim import animation, model, monitor, plots, validation
from airport_sim.config import EXPERIMENTS, Config, config_for


def scripted_system(**overrides):
    config = Config(N_DESKS=1, N_SCANNERS=1, OPEN_TIME=8, DT=0.5).with_overrides(**overrides)
    system = model.AirportSystem(config, seed=42)
    for name, values in (
        ("arrival_rng", [1, 1, 2, 10]),
        ("checkin_rng", [3, 1, 1]),
        ("security_rng", [3, 1, 1]),
    ):
        draws = iter(values)
        setattr(system, name, SimpleNamespace(expovariate=lambda _, draws=draws: next(draws)))
    return system


def test_hand_computed_tandem():
    run = scripted_system().run()
    assert run.sim_end_time == 9
    assert [(p.arrival, p.start_checkin, p.end_checkin, p.start_security, p.departure)
            for p in run.records] == [(1, 1, 4, 4, 7), (2, 4, 5, 7, 8), (4, 5, 6, 8, 9)]
    assert list(monitor.event_states(run)) == [
        (0, 0, 0, 0, 0), (1, 0, 0, 1, 0), (2, 1, 0, 1, 0),
        (4, 1, 0, 1, 1), (5, 0, 1, 1, 1), (6, 0, 2, 0, 1),
        (7, 0, 1, 0, 1), (8, 0, 0, 0, 1), (9, 0, 0, 0, 0),
    ]
    expected = [1, 4 / 3, 17 / 3, 3 / 9, 4 / 9, 17 / 9, 5 / 9, 5 / 9, 1, 2]
    summary = monitor.summarize(run)
    assert tuple(summary) == monitor.METRIC_KEYS
    assert list(summary.values()) == pytest.approx(expected)
    assert validation.little_law_table(run)["consistent"].all()


def test_subsample_peak_and_no_logging():
    sampled = scripted_system(DT=11).run()
    unlogged = scripted_system(DT=0.5, LOG_EVENTS=False).run()
    assert sampled.t == [0] and sampled.Qc == sampled.Qs == [0]
    assert unlogged.event_log == []
    assert monitor.summarize(sampled) == monitor.summarize(unlogged)
    assert monitor.summarize(sampled)["max_queue_security"] == 2
    assert len(unlogged.t) == len(unlogged.Qc) == len(unlogged.Qs) == len(unlogged.Bc) == len(unlogged.Bs)
    assert unlogged.t == [i * 0.5 for i in range(len(unlogged.t))]
    assert validation.little_law_table(unlogged)["consistent"].all()
    for plot in (plots.plot_Bt, plots.plot_Qt):
        with pytest.raises(ValueError, match="LOG_EVENTS"):
            plot(unlogged)


@pytest.mark.parametrize("horizon", [0.0, 1.0])
def test_no_arrivals_and_exclusive_closing_boundary(horizon):
    run = scripted_system(OPEN_TIME=horizon).run()  # first candidate is exactly at t=1
    assert run.sim_end_time == horizon
    assert run.records == run.event_log == []
    assert monitor.summarize(run) == dict.fromkeys(monitor.METRIC_KEYS, 0)
    assert validation.little_law_table(run)["consistent"].all()


def test_early_drain_still_waits_for_closure():
    run = scripted_system(OPEN_TIME=12).run()
    assert run.records[-1].departure == 9
    assert run.sim_end_time == 12
    assert list(monitor.event_states(run))[-1] == (12, 0, 0, 0, 0)
    assert monitor.summarize(run)["avg_num_in_system"] == pytest.approx(17 / 12)


def test_time_cap_integrates_active_passengers():
    run = scripted_system(SIM_TIME=6.5, LOG_EVENTS=False).run()
    assert run.sim_end_time == 6.5
    assert len(run.records) == 3 and run.num_served == 0
    assert list(monitor.event_states(run))[-1] == (6.5, 0, 2, 0, 1)
    metrics = monitor.summarize(run)
    assert metrics["avg_num_queue_security"] == pytest.approx(2 / 6.5)
    assert metrics["max_queue_security"] == 2
    assert metrics["avg_time_in_system"] == 0
    with pytest.raises(ValueError, match="complete drainage"):
        validation.little_law_table(run)
    assert scripted_system(SIM_TIME=50).run().sim_end_time == 9


def test_time_cap_retains_all_events_at_the_cutoff_timestamp():
    run = scripted_system(SIM_TIME=7).run()
    assert run.sim_end_time == 7
    assert run.num_served == 1
    assert run.event_log[-2:] == [
        (7, 1, model.EV_DEPARTURE), (7, 2, model.EV_START_SECURITY),
    ]
    assert list(monitor.event_states(run))[-1] == (7, 0, 1, 0, 1)


@pytest.mark.parametrize("overrides", [
    {"N_DESKS": 0}, {"N_SCANNERS": 1.5}, {"DT": 0},
    {"ARRIVAL_MEAN": math.inf}, {"CHECKIN_MEAN": -1}, {"SECURITY_MEAN": math.nan},
    {"OPEN_TIME": -1}, {"SIM_TIME": math.inf},
])
def test_invalid_model_parameters(overrides):
    with pytest.raises(ValueError, match=next(iter(overrides))):
        model.run_simulation(Config().with_overrides(**overrides), seed=42)


@pytest.mark.parametrize("experiment", EXPERIMENTS, ids=[e["name"] for e in EXPERIMENTS])
def test_full_day_lifecycle_fifo_capacity_and_conservation(experiment):
    config = config_for(experiment)
    run = model.run_simulation(config, seed=config.RANDOM_SEED)
    log = run.event_log
    assert log == sorted(log, key=lambda event: event[0])
    assert len(run.records) == run.num_served > 0
    assert len(log) == 5 * run.num_served
    lifecycle = defaultdict(list)
    checkin_queue, security_queue = deque(), deque()
    desks, scanners = set(), set()
    for time, pid, name in log:
        lifecycle[pid].append((time, name))
        if name == model.EV_ARRIVAL:
            assert 0 <= time < config.OPEN_TIME
            checkin_queue.append(pid)
        elif name == model.EV_START_CHECKIN:
            assert checkin_queue.popleft() == pid
            desks.add(pid)
            assert len(desks) <= config.N_DESKS
        elif name == model.EV_END_CHECKIN:
            desks.remove(pid)
            security_queue.append(pid)
        elif name == model.EV_START_SECURITY:
            assert security_queue.popleft() == pid
            scanners.add(pid)
            assert len(scanners) <= config.N_SCANNERS
        elif name == model.EV_DEPARTURE:
            scanners.remove(pid)
    assert not any((checkin_queue, security_queue, desks, scanners))

    for record in run.records:
        times, names = zip(*lifecycle[record.pid])
        assert names == model.EVENT_NAMES
        assert times == (record.arrival, record.start_checkin, record.end_checkin,
                         record.start_security, record.departure)
        assert times == tuple(sorted(times))
    assert run.sim_end_time == max(config.OPEN_TIME, max(p.departure for p in run.records))
    states = list(monitor.event_states(run))
    assert all(not qc or bc == config.N_DESKS for _, qc, _, bc, _ in states)
    assert all(not qs or bs == config.N_SCANNERS for _, _, qs, _, bs in states)
    summary = monitor.summarize(run)
    assert all(0 <= summary[key] <= 1 for key in ("util_checkin", "util_security"))
    assert summary["max_queue_checkin"] == max(s[1] for s in states)
    assert summary["max_queue_security"] == max(s[2] for s in states)
    assert validation.little_law_table(run)["consistent"].all()
    assert animation.state_at(run, run.sim_end_time) == {
        "queue_checkin": [], "desks": [None] * config.N_DESKS,
        "queue_security": [], "scanners": [None] * config.N_SCANNERS,
        "departed": run.num_served,
    }


def test_reproducibility_and_passenger_level_common_random_numbers():
    config = Config(OPEN_TIME=80)
    base = model.run_simulation(config, seed=42)
    assert base == model.run_simulation(config, seed=42)
    assert base.records != model.run_simulation(config, seed=43).records
    alternative = model.run_simulation(config.with_overrides(N_DESKS=1, N_SCANNERS=4), seed=42)
    assert [p.pid for p in sorted(base.records, key=lambda p: p.end_checkin)] != [
        p.pid for p in sorted(alternative.records, key=lambda p: p.end_checkin)
    ]
    assert len(base.records) == len(alternative.records)
    for first, second in zip(base.records, alternative.records):
        assert (first.pid, first.arrival) == (second.pid, second.arrival)
        assert first.end_checkin - first.start_checkin == pytest.approx(
            second.end_checkin - second.start_checkin, abs=1e-11
        )
        assert first.departure - first.start_security == pytest.approx(
            second.departure - second.start_security, abs=1e-11
        )


def test_plots_group_simultaneous_events_and_integrate_average(tmp_path):
    import matplotlib.pyplot as plt

    run = scripted_system().run()
    fig, axes = plt.subplots(1, 2)
    try:
        assert plots.plot_Bt(run, tmp_path / "busy.png", ax=axes[0]) is axes[0]
        assert plots.plot_Qt(run, tmp_path / "queue.png", ax=axes[1]) is axes[1]
        for ax, expected in zip(axes, ([1, 1], [1, 2])):
            steps = [line for line in ax.lines if line.get_drawstyle() == "steps-post"]
            assert [max(line.get_ydata()) for line in steps] == expected
            assert all(list(line.get_xdata()) == sorted(set(line.get_xdata())) for line in steps)
        averages = [line for line in axes[1].lines if line.get_label().endswith("time average")]
        assert [line.get_ydata()[-1] for line in averages] == pytest.approx([3 / 9, 4 / 9])
        security = averages[1]
        assert security.get_ydata()[list(security.get_xdata()).index(7)] == pytest.approx(3 / 7)
        assert all((tmp_path / name).stat().st_size > 0 for name in ("busy.png", "queue.png"))
    finally:
        plt.close(fig)


def test_stable_and_overloaded_real_run_length_studies():
    baseline = Config(LOG_EVENTS=False)
    stable = baseline.with_overrides(N_SCANNERS=4)
    periods = [180, baseline.OPEN_TIME]
    overloaded = validation.run_length_study(baseline, periods)
    balanced = validation.run_length_study(stable, periods)
    assert overloaded["avg_delay_security"].iloc[1] > 2 * overloaded["avg_delay_security"].iloc[0]
    assert overloaded["avg_delay_security"].iloc[1] > balanced["avg_delay_security"].iloc[1]
    comparisons = validation.compare_with_theory(stable)
    waits = comparisons[comparisons["metric"].str.startswith("avg_delay")]
    assert list(waits["station"]) == ["checkin", "security"]
    assert all(abs(waits["rel_diff"]) < 0.6)
    assert set(validation.compare_with_theory(baseline)["station"]) == {"checkin"}
