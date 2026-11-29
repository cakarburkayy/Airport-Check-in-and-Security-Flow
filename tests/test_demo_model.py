"""Tests for the TEMPORARY notebooks/drafts/_demo_model.py (delete with it).

pick_model must use the real model only when the needed functions work, and
must say so loudly otherwise. The real model is replaced by fakes here, so
all four cases can be tested before Lane A's model exists.

Run (from the repo root):  python -m pytest -q
"""

import os
import sys

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, os.path.join(HERE, "..", "notebooks", "drafts"))

import _demo_model  # noqa: E402
from airport_sim import model, monitor  # noqa: E402
from airport_sim.config import Config  # noqa: E402
from airport_sim.model import RunResult  # noqa: E402


def _ready_sim(cfg, seed):
    return RunResult(config=cfg, seed=seed)


def _ready_summarize(run):
    return {"avg_delay_checkin": 0.0, "avg_delay_security": 0.0}


def _partial_summarize(run):
    return {"avg_delay_checkin": 0.0}  # security delay not implemented yet


def _not_ready(*args):
    raise NotImplementedError("summarize - Lane A")


def _not_ready_sim(*args):
    raise NotImplementedError("AirportSystem.__init__ - Lane A")


def test_real_model_when_both_ready(monkeypatch, capsys):
    monkeypatch.setattr(model, "run_simulation", _ready_sim)
    monkeypatch.setattr(monitor, "summarize", _ready_summarize)
    sim_fn, summarize_fn, source = _demo_model.pick_model(need_summarize=True)
    assert (sim_fn, summarize_fn, source) == (_ready_sim, _ready_summarize, "real model")
    assert "WARNING" not in capsys.readouterr().out


def test_demo_when_summarize_missing_but_needed(monkeypatch, capsys):
    monkeypatch.setattr(model, "run_simulation", _ready_sim)
    monkeypatch.setattr(monitor, "summarize", _not_ready)
    sim_fn, summarize_fn, source = _demo_model.pick_model(need_summarize=True)
    assert sim_fn is _demo_model.demo_run
    assert summarize_fn is _demo_model.demo_summarize
    assert source == "TEMPORARY demo model"
    out = capsys.readouterr().out
    assert "WARNING" in out and "summarize - Lane A" in out


def test_real_model_when_summarize_missing_but_not_needed(monkeypatch, capsys):
    # the animation only needs run_simulation
    monkeypatch.setattr(model, "run_simulation", _ready_sim)
    monkeypatch.setattr(monitor, "summarize", _not_ready)
    sim_fn, _, source = _demo_model.pick_model(need_summarize=False)
    assert sim_fn is _ready_sim and source == "real model"
    assert "WARNING" not in capsys.readouterr().out


def test_demo_when_model_missing(monkeypatch, capsys):
    monkeypatch.setattr(model, "run_simulation", _not_ready_sim)
    sim_fn, _, source = _demo_model.pick_model(need_summarize=False)
    assert sim_fn is _demo_model.demo_run and source == "TEMPORARY demo model"
    assert "AirportSystem.__init__ - Lane A" in capsys.readouterr().out


def test_demo_when_summarize_lacks_required_metrics(monkeypatch, capsys):
    monkeypatch.setattr(model, "run_simulation", _ready_sim)
    monkeypatch.setattr(monitor, "summarize", _partial_summarize)
    sim_fn, summarize_fn, source = _demo_model.pick_model(need_summarize=True)
    assert sim_fn is _demo_model.demo_run and source == "TEMPORARY demo model"
    out = capsys.readouterr().out
    assert "WARNING" in out and "avg_delay_security" in out


def test_partial_summarize_is_fine_when_not_needed(monkeypatch):
    monkeypatch.setattr(model, "run_simulation", _ready_sim)
    monkeypatch.setattr(monitor, "summarize", _partial_summarize)
    assert _demo_model.pick_model(need_summarize=False)[2] == "real model"


def test_demo_summarize_has_required_metrics():
    run = _demo_model.demo_run(Config(OPEN_TIME=60), seed=2)
    assert set(_demo_model.REQUIRED_METRICS) <= set(_demo_model.demo_summarize(run))


def test_other_errors_are_not_hidden(monkeypatch):
    # a real bug in the model must surface, not fall back to the demo
    def broken(cfg, seed):
        raise ZeroDivisionError("bug in the model")
    monkeypatch.setattr(model, "run_simulation", broken)
    with pytest.raises(ZeroDivisionError):
        _demo_model.pick_model()


def test_demo_run_end_time_is_last_departure():
    run = _demo_model.demo_run(Config(OPEN_TIME=120), seed=5)
    assert run.sim_end_time == max(r.departure for r in run.records)
    assert len(run.event_log) == 5 * run.num_served
