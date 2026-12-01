"""Unit tests for analysis.py (Lane B), using fake data instead of the real model.

The fake sim_fn returns an empty RunResult, and the fake summarize draws each
metric from Normal(mean, sd) with an RNG seeded by run.seed, so results are
reproducible and the true means are known.

Run (from the repo root):  python -m pytest -q
"""

import math
import os
import random
import statistics
import sys

import numpy as np
import pandas as pd
import pytest
from scipy import stats

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from airport_sim import analysis  # noqa: E402
from airport_sim.config import EXPERIMENTS, Config  # noqa: E402
from airport_sim.model import RunResult  # noqa: E402
from airport_sim.monitor import METRIC_KEYS  # noqa: E402

TRUE_MEAN = 7.0
TRUE_SD = 2.0


# --- fakes --------------------------------------------------------------------

class FakeSim:
    """Fake run_simulation: records every (config, seed) call."""

    def __init__(self):
        self.calls = []

    def __call__(self, config, seed):
        self.calls.append((config, seed))
        return RunResult(config=config, seed=seed)


def fake_summarize(run):
    """Every metric ~ Normal(TRUE_MEAN, TRUE_SD), seeded by run.seed."""
    rng = random.Random(run.seed)
    return {k: rng.gauss(TRUE_MEAN, TRUE_SD) for k in METRIC_KEYS}


def fake_summarize_by_config(run):
    """Security delay sd grows as scanners decrease, so n* differs per experiment."""
    rng = random.Random(run.seed)
    sd_security = 4.0 / run.config.N_SCANNERS
    out = {k: rng.gauss(TRUE_MEAN, 0.5) for k in METRIC_KEYS}
    out["avg_delay_security"] = rng.gauss(10.0 * run.config.N_DESKS, sd_security)
    return out


# --- confidence_interval ------------------------------------------------------

def test_ci_hand_example():
    # data 1..5: mean 3, S^2 = 2.5, t(4, 0.975) = 2.776445
    ci = analysis.confidence_interval([1, 2, 3, 4, 5], 0.95)
    assert ci.mean == pytest.approx(3.0)
    assert ci.half_width == pytest.approx(2.776445 * math.sqrt(2.5 / 5), rel=1e-6)
    assert ci.lower == pytest.approx(3.0 - ci.half_width)
    assert ci.upper == pytest.approx(3.0 + ci.half_width)


@pytest.mark.parametrize("n", [2, 10, 50])
@pytest.mark.parametrize("confidence", [0.90, 0.95, 0.99])
def test_ci_matches_scipy(n, confidence):
    data = np.random.default_rng(n).normal(TRUE_MEAN, TRUE_SD, n)
    mean, half_width, lower, upper = analysis.confidence_interval(data, confidence)
    lo, hi = stats.t.interval(confidence, n - 1, loc=np.mean(data),
                              scale=stats.sem(data))
    assert mean == pytest.approx(np.mean(data))
    assert lower == pytest.approx(lo)
    assert upper == pytest.approx(hi)
    assert half_width == pytest.approx((hi - lo) / 2)


def test_ci_default_confidence_from_config():
    data = [4.0, 6.0, 5.5, 7.1, 3.2]
    assert analysis.confidence_interval(data) == \
        analysis.confidence_interval(data, Config().CONFIDENCE_LEVEL)


def test_ci_needs_two_points():
    with pytest.raises(ValueError):
        analysis.confidence_interval([1.0])


def test_nan_is_rejected():
    with pytest.raises(ValueError, match="NaN"):
        analysis.confidence_interval([1.0, float("nan"), 2.0])
    with pytest.raises(ValueError, match="NaN"):
        analysis.required_replications([1.0, float("nan"), 2.0], beta=1.0)


def test_ci_coverage_with_fake_data():
    # ~95% of 95% CIs built from n = 10 fake replications should cover the true mean
    rng = np.random.default_rng(0)
    trials = 2000
    hits = sum(
        lo <= TRUE_MEAN <= hi
        for _, _, lo, hi in (analysis.confidence_interval(
            rng.normal(TRUE_MEAN, TRUE_SD, 10), 0.95) for _ in range(trials)))
    assert 0.93 <= hits / trials <= 0.97


# --- required_replications ----------------------------------------------------

def _data_with_variance(n, s2, center=10.0):
    """n points (n even): half at center + a, half at center - a, with S^2 = s2."""
    a = math.sqrt(s2 * (n - 1) / n)
    return [center + a] * (n // 2) + [center - a] * (n // 2)


def test_required_replications_hand_example():
    # n0 = 10, S^2 = 4, beta = 1, 95%: need t(i-1, 0.975) * 2 / sqrt(i) <= 1
    #   i = 17: t(16) = 2.1199 > sqrt(17)/2 = 2.0616  -> no
    #   i = 18: t(17) = 2.1098 <= sqrt(18)/2 = 2.1213 -> yes  => n* = 18
    data = _data_with_variance(10, 4.0)
    assert statistics.variance(data) == pytest.approx(4.0)
    assert stats.t.ppf(0.975, 16) * 2 / math.sqrt(17) > 1
    assert stats.t.ppf(0.975, 17) * 2 / math.sqrt(18) <= 1
    assert analysis.required_replications(data, beta=1.0, confidence=0.95) == 18


def test_required_replications_already_enough():
    # half-width with n0 = 10 is already below beta -> n* = n0
    data = _data_with_variance(10, 0.25)
    assert analysis.confidence_interval(data).half_width <= 1.0
    assert analysis.required_replications(data, beta=1.0) == 10


def test_required_replications_is_minimal():
    data = np.random.default_rng(3).normal(TRUE_MEAN, 5.0, 10)
    beta, conf = 1.0, 0.95
    n_star = analysis.required_replications(data, beta, conf)
    s2 = np.var(data, ddof=1)

    def hw(i):
        return stats.t.ppf(1 - (1 - conf) / 2, i - 1) * math.sqrt(s2 / i)

    assert hw(n_star) <= beta < hw(n_star - 1)


def test_required_replications_max_n_not_reported_as_n_star():
    # S^2 = 100, beta = 1 -> real n* ~ 100 * 1.96^2 ~ 385 > max_n = 50
    data = _data_with_variance(10, 100.0)
    with pytest.raises(analysis.BetaNotReachedError) as exc:
        analysis.required_replications(data, beta=1.0, max_n=50)
    err = exc.value
    assert err.max_n == 50 and err.s2 == pytest.approx(100.0)
    real = analysis.required_replications(data, beta=1.0, max_n=1000)
    assert 380 <= real <= 400
    assert real <= err.n_estimate <= 1.1 * real  # upper bound, and not far off


def test_required_replications_n0_above_max_n():
    # n0 = 20 > max_n = 15 and beta already met -> n0, not an error
    data = _data_with_variance(20, 0.25)
    assert analysis.required_replications(data, beta=1.0, max_n=15) == 20


def test_zero_variance():
    data = [3.5] * 10
    ci = analysis.confidence_interval(data)
    assert ci == (3.5, 0.0, 3.5, 3.5)
    assert analysis.required_replications(data, beta=1.0) == 10


def test_required_replications_bad_input():
    with pytest.raises(ValueError):
        analysis.required_replications([1.0], beta=1.0)
    with pytest.raises(ValueError):
        analysis.required_replications([1.0, 2.0], beta=0.0)


# --- replicate ----------------------------------------------------------------

def test_replicate_seeds_and_columns():
    cfg = Config()
    sim = FakeSim()
    df = analysis.replicate(cfg, 5, sim_fn=sim, summarize_fn=fake_summarize)
    assert [s for _, s in sim.calls] == [cfg.RANDOM_SEED + r for r in range(5)]
    assert all(c is cfg for c, _ in sim.calls)
    assert list(df["replication"]) == [0, 1, 2, 3, 4]
    assert list(df["seed"]) == [cfg.RANDOM_SEED + r for r in range(5)]
    assert list(df.columns) == ["replication", "seed", *METRIC_KEYS]


def test_replicate_defaults_and_start_from_config():
    cfg = Config(RANDOM_SEED=100, NUM_REPLICATIONS=4)
    sim = FakeSim()
    df = analysis.replicate(cfg, sim_fn=sim, summarize_fn=fake_summarize)
    assert len(df) == 4
    df2 = analysis.replicate(cfg, 3, sim_fn=sim, summarize_fn=fake_summarize, start=4)
    assert list(df2["seed"]) == [104, 105, 106]
    assert list(df2["replication"]) == [4, 5, 6]


def test_replicate_reproducible_and_independent():
    cfg = Config()
    df1 = analysis.replicate(cfg, 10, sim_fn=FakeSim(), summarize_fn=fake_summarize)
    df2 = analysis.replicate(cfg, 10, sim_fn=FakeSim(), summarize_fn=fake_summarize)
    assert df1.equals(df2)  # same seeds -> same numbers
    assert df1["avg_delay_checkin"].nunique() == 10  # different seeds -> different runs


def test_replicate_recovers_known_mean():
    df = analysis.replicate(Config(), 400, sim_fn=FakeSim(),
                            summarize_fn=fake_summarize)
    ci = analysis.confidence_interval(df["avg_delay_security"], 0.99)
    assert ci.lower <= TRUE_MEAN <= ci.upper
    assert ci.half_width < 0.5


def test_ci_table():
    df = analysis.replicate(Config(), 10, sim_fn=FakeSim(), summarize_fn=fake_summarize)
    table = analysis.ci_table(df)
    assert list(table.index) == list(analysis.DELAY_METRICS)
    ci = analysis.confidence_interval(df["avg_delay_checkin"])
    assert table.loc["avg_delay_checkin", "half_width"] == pytest.approx(ci.half_width)
    assert table.loc["avg_delay_checkin", "n"] == 10


# --- run_experiments ----------------------------------------------------------

def test_run_experiments_procedure():
    base = Config()
    sim = FakeSim()
    res = analysis.run_experiments(sim_fn=sim, summarize_fn=fake_summarize_by_config)
    reps, summary = res.replications, res.summary

    assert list(summary["experiment"].unique()) == [e["name"] for e in EXPERIMENTS]
    assert len(summary) == len(EXPERIMENTS) * len(analysis.DELAY_METRICS)
    assert (summary["n0"] == base.NUM_REPLICATIONS).all()

    for exp in EXPERIMENTS:
        rows = summary[summary["experiment"] == exp["name"]]
        exp_reps = reps[reps["experiment"] == exp["name"]]
        n_star = rows["n_star"].iloc[0]

        # factors come from config_for(exp)
        assert (exp_reps["N_DESKS"] == exp["N_DESKS"]).all()
        assert (exp_reps["N_SCANNERS"] == exp["N_SCANNERS"]).all()
        assert (rows["N_DESKS"] == exp["N_DESKS"]).all()

        # n* = max over both queues, total runs = n*, seeds 42 .. 42 + n* - 1
        assert n_star == rows["n_star_metric"].max() >= base.NUM_REPLICATIONS
        assert len(exp_reps) == n_star
        assert list(exp_reps["seed"]) == [base.RANDOM_SEED + r for r in range(n_star)]

        # n0 CI uses the first n0 runs, final CI uses all n* runs
        first = exp_reps[exp_reps["replication"] < base.NUM_REPLICATIONS]
        for _, row in rows.iterrows():
            ci0 = analysis.confidence_interval(first[row["metric"]])
            assert row["half_width_n0"] == pytest.approx(ci0.half_width)
            assert row["n_star_metric"] == analysis.required_replications(
                first[row["metric"]], base.TARGET_ERROR)
            ci = analysis.confidence_interval(exp_reps[row["metric"]])
            assert row["mean_final"] == pytest.approx(ci.mean)
            assert row["half_width_final"] == pytest.approx(ci.half_width)

    # sd of the security delay is 4 / N_SCANNERS -> 2 scanners need more runs
    n_star = summary.groupby("experiment")["n_star"].first()
    assert n_star["D5_S2"] > n_star["D5_S4"]
    assert n_star["D5_S4"] == base.NUM_REPLICATIONS  # sd 1 -> n0 is already enough
    assert len(sim.calls) == len(reps)


def test_run_experiments_uses_config_settings():
    base = Config(NUM_REPLICATIONS=5, TARGET_ERROR=0.25, CONFIDENCE_LEVEL=0.90,
                  RANDOM_SEED=7)
    exps = EXPERIMENTS[:2]
    res = analysis.run_experiments(exps, base=base, sim_fn=FakeSim(),
                                   summarize_fn=fake_summarize)
    s = res.summary
    assert (s["n0"] == 5).all()
    first = res.replications.query("experiment == @exps[0]['name'] and replication < 5")
    assert first["seed"].tolist() == [7, 8, 9, 10, 11]
    expected = analysis.required_replications(first["avg_delay_checkin"], 0.25, 0.90)
    row = s[(s["experiment"] == exps[0]["name"]) & (s["metric"] == "avg_delay_checkin")]
    assert row["n_star_metric"].iloc[0] == expected
    assert row["half_width_n0"].iloc[0] == pytest.approx(
        analysis.confidence_interval(first["avg_delay_checkin"], 0.90).half_width)


def test_run_experiments_beta_not_reached():
    # sd 10 for every metric, beta = 1 -> n* ~ 385 > max_n = 30
    def noisy(run):
        rng = random.Random(run.seed)
        return {k: rng.gauss(TRUE_MEAN, 10.0) for k in METRIC_KEYS}

    sim = FakeSim()
    res = analysis.run_experiments(EXPERIMENTS[:1], max_n=30, sim_fn=sim,
                                   summarize_fn=noisy)
    s = res.summary
    assert (~s["n_star_reached"]).all()
    assert s["n_star_metric"].isna().all() and s["n_star"].isna().all()
    assert (s["n_runs"] == 30).all() and len(res.replications) == 30
    assert (s["n_star_estimate"] > 30).all()
    assert (~s["beta_met"]).all()


def test_run_experiments_summary_columns_when_reached():
    res = analysis.run_experiments(EXPERIMENTS[:1], sim_fn=FakeSim(),
                                   summarize_fn=fake_summarize_by_config)
    s = res.summary
    assert s["n_star_reached"].all()
    assert (s["n_runs"] == s["n_star"]).all()
    assert (s["n_star_estimate"] == s["n_star_metric"]).all()


@pytest.mark.parametrize("confidence", [0, 1, math.nan])
def test_invalid_confidence_is_rejected(confidence):
    with pytest.raises(ValueError, match="confidence"):
        analysis.confidence_interval([1, 2], confidence=confidence)


def test_infinite_observations_and_tolerance_are_rejected():
    with pytest.raises(ValueError, match="infinity"):
        analysis.confidence_interval([1, math.inf])
    with pytest.raises(ValueError, match="finite and positive"):
        analysis.required_replications([1, 2], beta=math.inf)


def _queue_delays(run, spread=10, extra_spread=None):
    r = run.seed - run.config.RANDOM_SEED
    if r >= run.config.NUM_REPLICATIONS and extra_spread is not None:
        spread = extra_spread
    delay = 100 + (-1) ** r * spread
    return {key: delay for key in analysis.DELAY_METRICS}


def test_fallback_only_for_security_when_absolute_target_is_over_cap():
    sim = FakeSim()
    cfg = Config(NUM_REPLICATIONS=4, MAX_REPLICATIONS=30)
    result = analysis.run_experiments(
        [EXPERIMENTS[i] for i in [0, 1, 2]], base=cfg, sim_fn=sim,
        summarize_fn=_queue_delays,
    )
    rows = result.summary
    relative = rows[rows["beta_rule"] == "relative_security"]
    assert list(relative["experiment"]) == ["baseline_D5_S3", "D3_S2"]
    assert (relative["metric"] == "avg_delay_security").all()
    assert (relative["beta"] == 5).all()
    assert relative["absolute_n_star"].isna().all()
    assert (relative["absolute_n_star_estimate"] > cfg.MAX_REPLICATIONS).all()
    assert (relative["n_star_metric"] < cfg.MAX_REPLICATIONS).all()
    assert (~rows.loc[rows["beta_rule"] == "absolute", "n_star_reached"]).all()

    enough = analysis.run_experiments(
        EXPERIMENTS[:1], base=cfg, beta=30, sim_fn=FakeSim(), summarize_fn=_queue_delays,
    ).summary
    assert (enough["beta_rule"] == "absolute").all()
    assert enough["n_star_reached"].all()


def test_relative_target_cap_is_reported_without_fabricating_n_star():
    cfg = Config(NUM_REPLICATIONS=4, MAX_REPLICATIONS=30)
    result = analysis.run_experiments(
        EXPERIMENTS[:1], base=cfg, sim_fn=FakeSim(),
        summarize_fn=lambda run: _queue_delays(run, spread=80),
    )
    row = result.summary.query("metric == 'avg_delay_security'").iloc[0]
    assert row["beta_rule"] == "relative_security" and row["beta"] == 5
    assert not row["n_star_reached"] and not row["beta_met"]
    assert pd.isna(row["n_star_metric"]) and pd.isna(row["n_star"])
    assert row["n_star_estimate"] > row["n_runs"] == 30
    assert len(result.replications) == 30


def test_final_variance_can_miss_beta_after_pilot_count_is_reached():
    cfg = Config(NUM_REPLICATIONS=4, MAX_REPLICATIONS=30)
    result = analysis.run_experiments(
        EXPERIMENTS[:1], base=cfg, sim_fn=FakeSim(), metrics=["avg_delay_security"],
        summarize_fn=lambda run: _queue_delays(run, spread=6, extra_spread=50),
    )
    row = result.summary.iloc[0]
    assert row["n_star_reached"] and not row["beta_met"]
    assert row["n0"] < row["n_runs"] == row["n_star_metric"] < cfg.MAX_REPLICATIONS
    assert row["half_width_final"] > row["beta"]


def _scenario(name, desks, scanners, ids, values):
    return pd.DataFrame({
        "experiment": name, "N_DESKS": desks, "N_SCANNERS": scanners,
        "replication": ids, "seed": [42 + r for r in ids], "metric_x": values,
    })


def test_pairing_uses_shared_ids_and_ignores_row_order_and_extra_runs():
    a = _scenario("A", 3, 2, [2, 0, 1, 4], [12, 10, 11, 14])
    b = _scenario("B", 3, 4, [3, 1, 2], [6, 2, 4])
    paired = analysis.paired_scenario_comparisons(pd.concat([a, b]), ["metric_x"]).iloc[0]
    expected = analysis.confidence_interval([9, 8])
    assert (paired["experiment_a"], paired["experiment_b"], paired["n"]) == ("A", "B", 2)
    assert paired[["mean", "half_width", "lower", "upper"]].tolist() == pytest.approx(expected)
    b.loc[b["replication"] == 1, "seed"] = 100
    with pytest.raises(ValueError, match="matching seeds"):
        analysis.paired_scenario_comparisons(pd.concat([a, b]), ["metric_x"])


def test_pairing_rejects_duplicate_and_insufficient_replications():
    a = _scenario("A", 3, 2, [0, 1], [5, 6])
    b = _scenario("B", 3, 4, [1, 2], [2, 3])
    with pytest.raises(ValueError, match="two shared replications"):
        analysis.paired_scenario_comparisons(pd.concat([a, b]), ["metric_x"])
    with pytest.raises(ValueError, match="duplicate"):
        analysis.paired_scenario_comparisons(pd.concat([a, a.iloc[:1], b]), ["metric_x"])


def test_factorial_contrasts_use_four_way_matches_and_two_level_scale():
    factorial = pd.concat([
        _scenario("D5S4", 5, 4, [2, 0, 1, 3], [14, 12, 12, 98]),
        _scenario("D3S4", 3, 4, [0, 1, 2], [6, 7, 8]),
        _scenario("D5S2", 5, 2, [1, 0, 2, 3], [9, 8, 10, 88]),
        _scenario("D3S2", 3, 2, [0, 1, 2], [2, 3, 4]),
    ])
    effects = analysis.factorial_effects(factorial, ["metric_x"]).set_index("effect")
    expected_contrasts = {
        "desks": [6, 5.5, 6], "scanners": [4, 3.5, 4],
        "desks_x_scanners": [0, -0.5, 0],
    }
    for effect, values in expected_contrasts.items():
        row = effects.loc[effect]
        assert row["n"] == 3
        assert row[["mean", "half_width", "lower", "upper"]].tolist() == pytest.approx(
            analysis.confidence_interval(values)
        )
    with pytest.raises(ValueError, match="complete 2x2"):
        analysis.factorial_effects(factorial[factorial["experiment"] != "D3S2"], ["metric_x"])


def test_real_runs_feed_every_scenario_interval_pair_and_factorial_contrast():
    cfg = Config(OPEN_TIME=180, TARGET_ERROR=100, LOG_EVENTS=False)
    result = analysis.run_experiments(base=cfg)
    replications = result.replications
    assert len(replications) == cfg.NUM_REPLICATIONS * len(EXPERIMENTS)
    baseline = replications[replications["experiment"] == EXPERIMENTS[0]["name"]]
    pd.testing.assert_frame_equal(
        baseline[["replication", "seed", *METRIC_KEYS]].reset_index(drop=True),
        analysis.replicate(cfg),
    )
    for metric in analysis.DELAY_METRICS:
        data = baseline[metric]
        expected = stats.t.interval(0.95, len(data) - 1, loc=data.mean(), scale=stats.sem(data))
        row = result.summary.query("experiment == @EXPERIMENTS[0]['name'] and metric == @metric")
        assert tuple(row.iloc[0][["lower_n0", "upper_n0"]]) == pytest.approx(expected)

    scenarios = analysis.scenario_intervals(replications)
    assert len(scenarios) == 50
    peaks = scenarios[scenarios["observed_max"].notna()]
    assert len(peaks) == 10
    for row in peaks.itertuples():
        data = replications.loc[replications["experiment"] == row.experiment, row.metric]
        assert row.observed_max == data.max()
        assert row.mean == pytest.approx(data.mean())
    assert len(analysis.paired_scenario_comparisons(replications)) == 100
    assert len(analysis.factorial_effects(replications.drop(index=baseline.index))) == 30
