"""Replay the passenger event log in a two-dimensional GIF."""

from __future__ import annotations

import math
from collections import Counter, deque
from pathlib import Path
from tempfile import TemporaryDirectory

from .model import (EVENT_NAMES, EV_ARRIVAL, EV_DEPARTURE, EV_END_CHECKIN,
                    EV_START_CHECKIN, EV_START_SECURITY, RunResult)

MAX_DOTS = 40
_BACKGROUND = "#f0f4f8"
_INK = "#172b40"
_MUTED = "#4b6278"
_BORDER = "#ccd8e4"
_TEAL = "#08756a"
_AMBER = "#93561c"


class _Replayer:
    """Applies event_log events in time order up to a given time."""

    def __init__(self, run: RunResult):
        if not run.event_log and (run.records or run.system_times):
            raise ValueError("missing passenger events; run the model with LOG_EVENTS = True")
        # sorted() is stable: events at the same time keep their log order,
        # which is the order SimPy executed them in.
        self.events = sorted(run.event_log, key=lambda e: e[0])
        self.pos = 0
        self.queue_checkin: deque[int] = deque()
        self.queue_security: deque[int] = deque()
        self.desks: list[int | None] = [None] * run.config.N_DESKS
        self.scanners: list[int | None] = [None] * run.config.N_SCANNERS
        self.arrived = 0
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

    @staticmethod
    def _leave_queue(queue: deque[int], pid: int) -> None:
        if not queue or queue[0] != pid:
            raise ValueError(f"passenger {pid} is not at the head of the FIFO queue")
        queue.popleft()

    def advance(self, t: float) -> Counter[str]:
        """Apply new events through t and return the counts for this interval."""
        changes: Counter[str] = Counter()
        while self.pos < len(self.events) and self.events[self.pos][0] <= t:
            _, pid, name = self.events[self.pos]
            self.pos += 1
            if name == EV_ARRIVAL:
                self.queue_checkin.append(pid)
                self.arrived += 1
            elif name == EV_START_CHECKIN:
                self._leave_queue(self.queue_checkin, pid)
                self._take_slot(self.desks, pid, "desk")
            elif name == EV_END_CHECKIN:
                self._free_slot(self.desks, pid)
                self.queue_security.append(pid)
            elif name == EV_START_SECURITY:
                self._leave_queue(self.queue_security, pid)
                self._take_slot(self.scanners, pid, "scanner")
            elif name == EV_DEPARTURE:
                self._free_slot(self.scanners, pid)
                self.departed += 1
            else:
                raise ValueError(f"unknown event name {name!r}")
            changes[name] += 1
        return changes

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


def _box(ax, x, y, width, height, *, color="white", border=_BORDER, radius=12):
    from matplotlib.patches import FancyBboxPatch

    patch = FancyBboxPatch(
        (x, y), width, height, boxstyle=f"round,pad=0,rounding_size={radius}",
        facecolor=color, edgecolor=border, linewidth=0.8,
    )
    ax.add_patch(patch)
    return patch


def _total_panel(ax, x, top, label):
    count = ax.text(x, top - 99, "", fontsize=31, weight="bold", color=_INK)
    ax.text(x, top - 127, label, fontsize=9, color=_MUTED)
    return count


def _queue_panel(ax, x, top):
    count = ax.text(x + 15, top - 81, "", fontsize=22, weight="bold", color=_INK)
    dots, = ax.plot([], [], "o", color=_TEAL, markersize=4.3)
    head, = ax.plot([], [], "o", color=_TEAL, markeredgecolor=_INK, markersize=5.7)
    overflow = ax.text(x + 15, top - 217, "", fontsize=9, color=_MUTED)
    # Fill each row from the right, so the head is closest to the station.
    positions = [
        (x + 152 - 17 * (i % 8), top - 106 - 19 * (i // 8))
        for i in range(MAX_DOTS)
    ]

    def draw(length):
        count.set_text(f"{length:,}")
        shown = positions[:length]
        x_coords, y_coords = zip(*shown) if shown else ((), ())
        dots.set_data(x_coords, y_coords)
        head.set_data(x_coords[:1], y_coords[:1])
        extra = length - len(shown)
        overflow.set_text(f"+{extra:,} more waiting" if extra else "FIFO queue")

    return draw


def _resource_panel(ax, x, top, capacity, prefix):
    count = ax.text(x + 15, top - 74, "", fontsize=18, weight="bold", color=_INK)
    slots = []
    for index in range(capacity):
        left = x + 15 + 75 * (index % 2)
        bottom = top - 134 - 41 * (index // 2)
        tile = _box(ax, left, bottom, 70, 35, radius=5)
        label = ax.text(left + 5, bottom + 22, f"{prefix}{index + 1}",
                        color=_MUTED, fontsize=7, weight="bold")
        passenger = ax.text(left + 5, bottom + 8, "", color=_INK, fontsize=8)
        slots.append((tile, label, passenger))

    def draw(occupants):
        busy = 0
        for (tile, label, passenger), pid in zip(slots, occupants):
            active = pid is not None
            busy += active
            tile.set_facecolor(_TEAL if active else _BACKGROUND)
            label.set_color("#e2fffa" if active else _MUTED)
            passenger.set_color("white" if active else _INK)
            passenger.set_text(f"P{pid}" if active else "Idle")
        count.set_text(f"{busy}/{capacity} busy")

    return draw


def _replay_figure(run: RunResult):
    """Build the Matplotlib artists once and return the timed frame renderer."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.patches import FancyArrowPatch

    rep = _Replayer(run)
    cfg = run.config
    resource_rows = (max(cfg.N_DESKS, cfg.N_SCANNERS) + 1) // 2
    extra_height = max(0, resource_rows - 3) * 41
    top = 325 + extra_height
    height = 425 + extra_height
    fig = Figure(figsize=(10.8, height * 0.009), dpi=100, facecolor=_BACKGROUND)
    FigureCanvasAgg(fig)
    ax = fig.add_axes((0, 0, 1, 1), xlim=(0, 1200), ylim=(0, height))
    ax.axis("off")

    ax.text(30, top + 56, "Airport passenger flow", fontsize=23, weight="bold", color=_INK)
    ax.text(30, top + 25, f"{cfg.N_DESKS} desks  /  {cfg.N_SCANNERS} scanners  /  seed {run.seed}",
            fontsize=10, color=_MUTED)
    ax.text(1170, top + 67, "SIMULATION TIME", ha="right", fontsize=8,
            color=_MUTED, weight="bold")
    clock = ax.text(1170, top + 27, "", ha="right", fontsize=24, color=_INK, weight="bold")
    terminal = ax.text(600, top + 36, "", ha="center", fontsize=11, color=_INK, weight="bold")
    locations = [
        (30, 160, "Arrivals"), (214, 175, "Check-in queue"), (413, 175, "Check-in desks"),
        (612, 175, "Security queue"), (811, 175, "Security scanners"), (1010, 160, "Departures"),
    ]
    for left, width, title in locations:
        _box(ax, left, 85, width, top - 85)
        ax.text(left + 15, top - 35, title, color=_INK, fontsize=10, weight="bold")

    arrived = _total_panel(ax, 45, top, "admitted")
    departed = _total_panel(ax, 1025, top, "departed")
    gate = ax.text(45, top - 162, "", fontsize=9, color=_TEAL, weight="bold")
    checkin_queue = _queue_panel(ax, 214, top)
    desk_bank = _resource_panel(ax, 413, top, cfg.N_DESKS, "D")
    security_queue = _queue_panel(ax, 612, top)
    scanner_bank = _resource_panel(ax, 811, top, cfg.N_SCANNERS, "S")

    connectors = []
    arrow_y = top - 125
    for (left, width, _), (right, _, _) in zip(locations, locations[1:]):
        arrow_start = left + width + 2
        arrow_end = right - 2
        arrow = FancyArrowPatch(
            (arrow_start, arrow_y), (arrow_end, arrow_y), arrowstyle="-|>",
            mutation_scale=11, linewidth=1.3, shrinkA=0, shrinkB=0,
        )
        ax.add_patch(arrow)
        count = ax.text((arrow_start + arrow_end) / 2, arrow_y + 14, "",
                        ha="center", fontsize=7, weight="bold", color=_TEAL)
        connectors.append((arrow, count))
    legend = "Dots show waiting passengers  •  Teal slots show passengers in service"
    ax.text(30, 52, legend, fontsize=9, color=_MUTED)
    ax.text(1170, 52, "Arrows show transfers since the previous frame",
            ha="right", fontsize=9, color=_MUTED)

    def render(t):
        changes = rep.advance(t)
        for event, (arrow, count) in zip(EVENT_NAMES, connectors):
            transfers = changes[event]
            arrow.set_color(_TEAL if transfers else "#91a4b7")
            count.set_text(f"+{transfers}" if transfers else "")

        arrived.set_text(f"{rep.arrived:,}")
        departed.set_text(f"{rep.departed:,}")
        checkin_queue(len(rep.queue_checkin))
        security_queue(len(rep.queue_security))
        desk_bank(rep.desks)
        scanner_bank(rep.scanners)
        in_system = rep.arrived - rep.departed
        clock.set_text(f"{t:,.2f} min")
        terminal.set_text(f"{in_system:,} in terminal")
        if t < cfg.OPEN_TIME:
            label, color = "Admissions open", _TEAL
        elif in_system:
            label, color = "Closed · draining", _AMBER
        else:
            label, color = "Terminal empty", _MUTED
        gate.set_text(label)
        gate.set_color(color)

    return fig, render


def animate(run: RunResult, out_path: str = "results/animation.gif",
            step: float = 1.0, fps: int = 15, max_time: float | None = None):
    """Save a GIF of event_log, changing frames every step simulation minutes.

    fps controls playback speed. max_time optionally clips the replay. The
    exact end time is always drawn. A full replay holds its last frame for
    about one second. Returns out_path.
    """
    import numpy as np
    from matplotlib import rc_context
    from matplotlib.animation import PillowWriter

    for name, value in (("step", step), ("fps", fps)):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")
    for name, value in (("sim_end_time", run.sim_end_time), ("max_time", max_time)):
        if value is not None and (not math.isfinite(value) or value < 0):
            raise ValueError(f"{name} must be finite and non-negative")
    target = Path(out_path)
    if target.suffix.lower() != ".gif":
        raise ValueError("out_path must have a .gif extension")
    end = run.sim_end_time if max_time is None else min(max_time, run.sim_end_time)
    frame_times = np.arange(0.0, end, step)
    frame_times = np.append(frame_times[frame_times < end], end)
    fig, render = _replay_figure(run)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as stage, rc_context({"savefig.bbox": None}):
        draft = Path(stage) / target.name
        writer = PillowWriter(fps=fps)
        writer.setup(fig, draft, dpi=fig.dpi)
        for t in frame_times:
            render(t)
            writer.grab_frame()
        if end == run.sim_end_time:
            for _ in range(round(fps) - 1):
                writer.grab_frame()
        writer.finish()
        draft.replace(target)
    return out_path
