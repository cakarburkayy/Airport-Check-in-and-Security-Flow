"""Animation (BONUS, 10%).

Owner: Lane C

Replays the RunResult.event_log [(time, pid, event_name), ...] afterwards.
The model is not re-run.

Visual layout (matplotlib):
    [Check-in queue: row of dots] -> [N_DESKS boxes] ->
    [Security queue: row of dots] -> [N_SCANNERS boxes] -> exit
    Clock in the top corner: "t = 123.0 min", plus the number of
    passengers in the system.

How it works:
    1. Frame times: 0, step, 2*step, ... plus the end time itself
    2. State at each frame time: _Replayer applies the events of event_log in
       time order (incrementally between frames, so the log is scanned once).
       Event names: model.EVENT_NAMES.
    3. update(frame) with matplotlib.animation.FuncAnimation: moves the dots
       and colors the boxes (busy/idle).
    4. anim.save(out_path, writer=PillowWriter(fps=...)) -> GIF
       (Display in the notebook: IPython.display.Image(out_path))

Each desk / scanner is a fixed "slot": a passenger keeps the same box from
start to end of service, and takes the lowest free slot.

Optional: a live version with pygame (animate_pygame) that uses the same
state computation (state_at).
"""

from __future__ import annotations

import os

from .model import (EV_ARRIVAL, EV_DEPARTURE, EV_END_CHECKIN,
                    EV_START_CHECKIN, EV_START_SECURITY, RunResult)

# --- drawing settings (visual only, not model parameters) ---
MAX_DOTS = 40              # queue dots drawn per queue; the rest shown as "+k"
COLOR_BUSY = "tab:red"
COLOR_IDLE = "tab:green"
COLOR_PASSENGER = "tab:blue"


class _Replayer:
    """Applies event_log events in time order up to a given time."""

    def __init__(self, run: RunResult):
        if not run.event_log and (run.records or run.system_times):
            raise ValueError(
                f"event_log is empty but {max(len(run.records), len(run.system_times))} "
                f"passengers were served; run the model with LOG_EVENTS = True")
        # sorted() is stable: events at the same time keep their log order,
        # which is the order SimPy executed them in.
        self.events = sorted(run.event_log, key=lambda e: e[0])
        self.pos = 0
        self.queue_checkin: list[int] = []
        self.queue_security: list[int] = []
        self.desks: list[int | None] = [None] * run.config.N_DESKS
        self.scanners: list[int | None] = [None] * run.config.N_SCANNERS
        self.departed = 0

    @staticmethod
    def _take_slot(slots: list[int | None], pid: int, name: str) -> None:
        try:
            slots[slots.index(None)] = pid
        except ValueError:
            raise ValueError(f"no free {name} for pid {pid}; "
                             f"event_log does not match the config") from None

    @staticmethod
    def _free_slot(slots: list[int | None], pid: int) -> None:
        slots[slots.index(pid)] = None

    def advance(self, t: float) -> None:
        """Applies every event with time <= t that is not applied yet."""
        while self.pos < len(self.events) and self.events[self.pos][0] <= t:
            _, pid, name = self.events[self.pos]
            self.pos += 1
            if name == EV_ARRIVAL:
                self.queue_checkin.append(pid)
            elif name == EV_START_CHECKIN:
                self.queue_checkin.remove(pid)
                self._take_slot(self.desks, pid, "desk")
            elif name == EV_END_CHECKIN:
                self._free_slot(self.desks, pid)
                self.queue_security.append(pid)
            elif name == EV_START_SECURITY:
                self.queue_security.remove(pid)
                self._take_slot(self.scanners, pid, "scanner")
            elif name == EV_DEPARTURE:
                self._free_slot(self.scanners, pid)
                self.departed += 1
            else:
                raise ValueError(f"unknown event name {name!r}")

    def state(self) -> dict:
        return {
            "queue_checkin": list(self.queue_checkin),
            "desks": list(self.desks),
            "queue_security": list(self.queue_security),
            "scanners": list(self.scanners),
            "departed": self.departed,
        }


def state_at(run: RunResult, t: float) -> dict:
    """State at time t (all events with time <= t applied).

    Returns: {"queue_checkin": [pid...],          # in queue order (FIFO)
              "desks": [pid or None, ...],        # one entry per desk, None = idle
              "queue_security": [pid...],
              "scanners": [pid or None, ...],     # one entry per scanner
              "departed": int}
    """
    rep = _Replayer(run)
    rep.advance(t)
    return rep.state()


def _queue_xy(n: int, x_right: float, y: float, spacing: float):
    """Positions of the first min(n, MAX_DOTS) queue dots, head of queue on the right."""
    k = min(n, MAX_DOTS)
    return [x_right - i * spacing for i in range(k)], [y] * k


def animate(run: RunResult, out_path: str = "results/animation.gif",
            step: float = 1.0, fps: int = 15, max_time: float | None = None):
    """Replays event_log with FuncAnimation and saves it as a GIF.

    step: simulated time between frames (min)
    max_time: upper time limit to shorten the GIF (None -> sim_end_time)
    Returns: out_path
    """
    import numpy as np
    from matplotlib.animation import FuncAnimation, PillowWriter
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.patches import Rectangle

    cfg = run.config
    end = run.sim_end_time if max_time is None else min(max_time, run.sim_end_time)
    frames = np.arange(0.0, end, step)
    frames = np.append(frames, end)  # always show the state at the end time

    # x layout: [checkin queue 0..4] [desks 5] [security queue 6..10] [scanners 11] exit 12
    spacing = 4.0 / MAX_DOTS
    n_rows = max(cfg.N_DESKS, cfg.N_SCANNERS)
    # A plain Figure (not pyplot) so the notebook's backend and open figures
    # are not touched and no extra empty plot is shown inline.
    fig = Figure(figsize=(10, 1.2 + 0.6 * n_rows))
    FigureCanvasAgg(fig)
    ax = fig.add_subplot()
    ax.set_xlim(-0.5, 13)
    ax.set_ylim(-1.5, n_rows + 1.2)
    ax.axis("off")

    def boxes(x, count, label):
        rects = []
        for i in range(count):
            y = (n_rows - count) / 2 + i
            r = Rectangle((x - 0.35, y - 0.35), 0.7, 0.7, color=COLOR_IDLE)
            ax.add_patch(r)
            rects.append(r)
        ax.text(x, -1.0, label, ha="center", fontsize=9)
        return rects

    desk_boxes = boxes(5.0, cfg.N_DESKS, f"Check-in desks ({cfg.N_DESKS})")
    scanner_boxes = boxes(11.0, cfg.N_SCANNERS, f"Security scanners ({cfg.N_SCANNERS})")
    q_y = (n_rows - 1) / 2
    ax.text(2.2, -1.0, "Check-in queue", ha="center", fontsize=9)
    ax.text(8.2, -1.0, "Security queue", ha="center", fontsize=9)
    ax.text(12.6, q_y, "exit", ha="center", va="center", fontsize=9)
    ax.text(12.9, -1.4, "red = busy, green = idle, dot = waiting passenger",
            ha="right", fontsize=8, color="gray")

    qc_dots, = ax.plot([], [], "o", color=COLOR_PASSENGER, ms=5)
    qs_dots, = ax.plot([], [], "o", color=COLOR_PASSENGER, ms=5)
    qc_more = ax.text(0.0, q_y + 0.45, "", fontsize=8)
    qs_more = ax.text(6.0, q_y + 0.45, "", fontsize=8)
    clock = ax.text(-0.4, n_rows + 0.8, "", fontsize=11, family="monospace")
    counts = ax.text(5.0, n_rows + 0.8, "", fontsize=9)

    rep = _Replayer(run)

    def update(t):
        rep.advance(t)
        qc_dots.set_data(*_queue_xy(len(rep.queue_checkin), 4.4, q_y, spacing))
        qs_dots.set_data(*_queue_xy(len(rep.queue_security), 10.4, q_y, spacing))
        extra_c = len(rep.queue_checkin) - MAX_DOTS
        extra_s = len(rep.queue_security) - MAX_DOTS
        qc_more.set_text(f"+{extra_c}" if extra_c > 0 else "")
        qs_more.set_text(f"+{extra_s}" if extra_s > 0 else "")
        for r, pid in zip(desk_boxes, rep.desks):
            r.set_color(COLOR_IDLE if pid is None else COLOR_BUSY)
        for r, pid in zip(scanner_boxes, rep.scanners):
            r.set_color(COLOR_IDLE if pid is None else COLOR_BUSY)
        in_system = (len(rep.queue_checkin) + len(rep.queue_security)
                     + sum(p is not None for p in rep.desks + rep.scanners))
        gate = "open" if t <= cfg.OPEN_TIME else "closed"
        clock.set_text(f"t = {t:7.1f} min  (arrivals {gate})")
        counts.set_text(f"Qc = {len(rep.queue_checkin)}   Qs = {len(rep.queue_security)}"
                        f"   in system = {in_system}   departed = {rep.departed}")
        return []

    anim = FuncAnimation(fig, update, frames=frames, blit=False)
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    anim.save(out_path, writer=PillowWriter(fps=fps))
    return out_path


def animate_pygame(run: RunResult, speed: float = 10.0):
    """Optional: live playback with pygame (pygame is commented out in requirements)."""
    raise NotImplementedError("animate_pygame - Lane C (optional)")
