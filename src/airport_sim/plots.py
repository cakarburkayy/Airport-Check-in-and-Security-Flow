"""Plot busy servers, queue lengths and cumulative queue averages from events."""

from __future__ import annotations

from .model import RunResult
from .monitor import event_states


def _plot_data(run, ax, title, ylabel):
    import matplotlib.pyplot as plt
    import numpy as np

    if not run.config.LOG_EVENTS or (not run.event_log and run.records):
        raise ValueError("run with LOG_EVENTS=True to plot event-based traces")
    if ax is None:
        _, ax = plt.subplots(figsize=(10, 4.5), layout="constrained")
    ax.set(title=title, xlabel="Simulation time (min)", ylabel=ylabel)
    ax.grid(axis="y", alpha=0.25)
    if run.sim_end_time > 0:
        ax.set_xlim(0, run.sim_end_time)
    if run.config.OPEN_TIME <= run.sim_end_time:
        ax.axvline(run.config.OPEN_TIME, color="0.35", linestyle=":", label="Admissions close")
    return ax, np.asarray(list(event_states(run))).T


def plot_Bt(run: RunResult, out_path: str | None = None, ax=None):
    """Plot exact check-in and security occupancy and return the Axes."""
    ax, (times, _, _, busy_checkin, busy_security) = _plot_data(
        run, ax, "Busy servers B(t)", "Number of busy servers"
    )
    for label, busy, capacity, color in (
        ("Check-in", busy_checkin, run.config.N_DESKS, "tab:blue"),
        ("Security", busy_security, run.config.N_SCANNERS, "tab:orange"),
    ):
        ax.step(times, busy, where="post", color=color, alpha=0.85, label=label)
        ax.axhline(capacity, color=color, linestyle="--", alpha=0.6, label=f"{label} capacity")
    ax.set_yticks(range(max(run.config.N_DESKS, run.config.N_SCANNERS) + 1))
    ax.legend(ncols=3, loc="upper left", bbox_to_anchor=(0, -0.15))
    if out_path is not None:
        ax.figure.savefig(out_path, dpi=150, bbox_inches="tight")
    return ax


def _cumulative_queue_average(times, queue):
    import numpy as np

    areas = np.r_[0.0, np.cumsum(queue[:-1] * np.diff(times))]
    # Between events the area is linear, so evaluate the ratio at both the
    # event knots and a display grid to resolve its curvature on long intervals.
    grid = np.union1d(times, np.linspace(times[0], times[-1], 500))
    indices = np.searchsorted(times, grid, side="right") - 1
    integral = areas[indices] + queue[indices] * (grid - times[indices])
    average = np.divide(integral, grid, out=np.zeros_like(grid), where=grid > 0)
    return grid, average


def plot_Qt(run: RunResult, out_path: str | None = None, ax=None):
    """Plot exact queue lengths and event-integrated cumulative averages."""
    ax, (times, checkin, security, _, _) = _plot_data(
        run, ax, "Queue lengths Q(t) and cumulative time averages", "Passengers in queue"
    )
    for label, queue, color in (
        ("Check-in", checkin, "tab:blue"),
        ("Security", security, "tab:orange"),
    ):
        ax.step(times, queue, where="post", color=color, alpha=0.8, label=label)
        grid, average = _cumulative_queue_average(times, queue)
        ax.plot(grid, average, color=color, linestyle="--", label=f"{label} time average")
    ax.legend(ncols=3, loc="upper left", bbox_to_anchor=(0, -0.15))
    if out_path is not None:
        ax.figure.savefig(out_path, dpi=150, bbox_inches="tight")
    return ax
