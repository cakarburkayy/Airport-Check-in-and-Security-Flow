"""Unit tests for validation.py (Erlang-C and run-length study, fake model).

Run (from the repo root):  python -m pytest -q
"""

import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from airport_sim import validation  # noqa: E402
from airport_sim.config import Config  # noqa: E402
from airport_sim.model import RunResult  # noqa: E402


def test_mm1_closed_form():
    # M/M/1: P(wait) = rho, Wq = rho / (mu - lambda)
    lam, es = 0.5, 1.5          # mu = 2/3, rho = 0.75
    r = validation.erlang_c(lam, es, 1)
    assert r["rho"] == pytest.approx(0.75)
    assert r["p_wait"] == pytest.approx(0.75)
    assert r["Wq"] == pytest.approx(0.75 / (1 / es - lam))
    assert r["L"] == pytest.approx(r["rho"] / (1 - r["rho"]))  # M/M/1: L = rho / (1 - rho)


def test_mm2_closed_form():
    # M/M/2: Wq = rho^2 / (mu * (1 - rho^2)) with rho = lambda / (2 mu)
    lam, mu = 1.0, 0.8
    rho = lam / (2 * mu)
    r = validation.erlang_c(lam, 1 / mu, 2)
    assert r["Wq"] == pytest.approx(rho ** 2 / (mu * (1 - rho ** 2)))
    assert r["Lq"] == pytest.approx(lam * r["Wq"])  # Little's law


def test_plan_values():
    # PLAN Section 2: check-in with 3 desks ~ 9.6 min, security with 4 scanners ~ 4.9 min
    cfg = Config(N_DESKS=3, N_SCANNERS=4)
    t = validation.theory_table(cfg)
    assert t.loc["checkin", "Wq"] == pytest.approx(9.6, abs=0.05)
    assert t.loc["security", "Wq"] == pytest.approx(4.9, abs=0.05)
    assert t.loc["checkin", "rho"] == pytest.approx(cfg.rho_checkin)


def test_unstable_baseline_security():
    t = validation.theory_table(Config())  # 3 scanners, rho = 1.11
    assert not t.loc["security", "stable"]
    assert math.isinf(t.loc["security", "Wq"])
    assert t.loc["checkin", "stable"]


def test_run_length_study_with_fake_model():
    calls = []

    def fake_sim(cfg, seed):
        calls.append((cfg.OPEN_TIME, seed))
        return RunResult(config=cfg, seed=seed)

    def fake_summarize(run):
        # delay grows with run length, as in an unstable queue
        return {"avg_delay_checkin": 1.0,
                "avg_delay_security": run.config.OPEN_TIME / 100 + run.seed % 2}

    base = Config(NUM_REPLICATIONS=4)
    df = validation.run_length_study(base, [480, 1440], sim_fn=fake_sim,
                                     summarize_fn=fake_summarize)
    assert list(df["OPEN_TIME"]) == [480, 1440]
    assert calls == [(480, 42), (480, 43), (480, 44), (480, 45),
                     (1440, 42), (1440, 43), (1440, 44), (1440, 45)]
    assert df["avg_delay_security"].tolist() == pytest.approx([4.8 + 0.5, 14.4 + 0.5])
    assert (df["n"] == 4).all()


def _fake(delays):
    """Fake model: summarize returns the delays given per seed offset."""
    def sim(cfg, seed):
        return RunResult(config=cfg, seed=seed)

    def summ(run):
        d = delays[run.seed - run.config.RANDOM_SEED]
        return {"avg_delay_checkin": d[0], "avg_delay_security": d[1]}
    return sim, summ


def test_compare_with_theory_stable_config():
    cfg = Config(N_DESKS=3, N_SCANNERS=4, NUM_REPLICATIONS=4)
    sim, summ = _fake([(9.0, 4.5), (10.0, 5.0), (9.5, 4.8), (10.5, 5.2)])
    df = validation.compare_with_theory(cfg, sim_fn=sim, summarize_fn=summ)
    assert list(df["station"]) == ["checkin", "security"]
    row = df.set_index("metric").loc["avg_delay_checkin"]
    assert row["theory"] == pytest.approx(9.6, abs=0.05)
    assert row["sim_mean"] == pytest.approx(9.75)
    assert row["theory_in_ci"]
    assert row["rel_diff"] == pytest.approx((9.75 - row["theory"]) / row["theory"])


def test_compare_with_theory_skips_unstable():
    cfg = Config(NUM_REPLICATIONS=3)  # 3 scanners: security unstable
    sim, summ = _fake([(1.0, 90.0), (1.2, 95.0), (0.9, 88.0)])
    df = validation.compare_with_theory(cfg, sim_fn=sim, summarize_fn=summ)
    assert list(df["station"]) == ["checkin"]
    assert list(df["metric"]) == ["avg_delay_checkin"]  # other keys absent -> skipped


def test_plot_run_length(tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    import pandas as pd

    df = pd.DataFrame({"OPEN_TIME": [480, 1440], "n": [5, 5],
                       "avg_delay_checkin": [7.7, 8.5], "avg_delay_security": [33, 91]})
    out = tmp_path / "rl.png"
    ax = validation.plot_run_length(df, theory={"avg_delay_checkin": 9.6,
                                                "avg_delay_security": math.inf},
                                    out_path=str(out))
    assert out.exists()
    assert len(ax.lines) == 3  # two data lines + one finite theory line
