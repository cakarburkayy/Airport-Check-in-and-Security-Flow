"""Periodic monitoring and exact, event-based summary metrics."""

from __future__ import annotations

import math
from itertools import groupby
from operator import itemgetter
from statistics import fmean

import simpy

from .model import (EV_ARRIVAL, EV_DEPARTURE, EV_END_CHECKIN,
                    EV_START_CHECKIN, EV_START_SECURITY, RunResult)

# KEYS of the summarize() output (INTERFACE - do not change; you may add keys)
METRIC_KEYS = (
    "avg_delay_checkin",        # d_c: mean wait in the check-in queue (min)
    "avg_delay_security",       # d_s: mean wait in the security queue (min)
    "avg_time_in_system",       # w : mean time in system (min)
    "avg_num_queue_checkin",    # q_c: time-average number of people in the check-in queue
    "avg_num_queue_security",   # q_s: time-average number of people in the security queue
    "avg_num_in_system",        # L  : time-average number of people in the system
    "util_checkin",             # u_c: mean busy desks / N_DESKS
    "util_security",            # u_s: mean busy scanners / N_SCANNERS
    "max_queue_checkin",        # maximum length of the check-in queue
    "max_queue_security",       # maximum length of the security queue
)


class Monitor:
    """SimPy process that takes one sample every DT.

    Usage (inside model.AirportSystem.run):
        Monitor(env, desks, scanners, config.DT, result, stop_event=empty_event)
    """

    def __init__(self, env: simpy.Environment, desks: simpy.Resource,
                 scanners: simpy.Resource, dt: float, result: RunResult,
                 stop_event: simpy.Event | None = None):
        """Start sampling the SimPy resources on a regular time grid."""
        if not math.isfinite(dt) or dt <= 0:
            raise ValueError("DT must be finite and positive")
        self.env = env
        self.desks = desks
        self.scanners = scanners
        self.dt = dt
        self.result = result
        self.stop_event = stop_event
        env.process(self.run())

    def run(self):
        """Sample until the requested stop event is triggered."""
        start = self.env.now
        while self.stop_event is None or not self.stop_event.triggered:
            self.result.t.append(self.env.now)
            self.result.Qc.append(len(self.desks.queue))
            self.result.Qs.append(len(self.scanners.queue))
            self.result.Bc.append(self.desks.count)
            self.result.Bs.append(self.scanners.count)
            next_time = start + len(self.result.t) * self.dt
            yield self.env.timeout(next_time - self.env.now)


# State deltas in the order (Qc, Qs, Bc, Bs), one per lifecycle event.
_STATE_CHANGES = {
    EV_ARRIVAL: (1, 0, 0, 0),
    EV_START_CHECKIN: (-1, 0, 1, 0),
    EV_END_CHECKIN: (0, 1, -1, 0),
    EV_START_SECURITY: (0, -1, 0, 1),
    EV_DEPARTURE: (0, 0, 0, -1),
}


def _record_events(run: RunResult):
    """Recover lifecycle event times from the records when logging is disabled."""
    for record in run.records:
        for time, event in (
            (record.arrival, EV_ARRIVAL),
            (record.start_checkin, EV_START_CHECKIN),
            (record.end_checkin, EV_END_CHECKIN),
            (record.start_security, EV_START_SECURITY),
            (record.departure, EV_DEPARTURE),
        ):
            if time is not None:
                yield time, record.pid, event


def event_states(run: RunResult):
    """Yield (time, Qc, Qs, Bc, Bs) after all events at each distinct time.

    The trace includes both observation endpoints. Each row applies until the
    next timestamp, so transfers that occur immediately have no queue peak.
    """
    if not run.event_log and not run.records and run.num_served:
        raise ValueError("exact queue states require event_log or passenger records")
    events = sorted(run.event_log or _record_events(run), key=itemgetter(0))
    qc = qs = bc = bs = 0
    last_time = 0.0
    if not events or events[0][0] > 0:
        yield last_time, qc, qs, bc, bs
    for time, group in groupby(events, key=itemgetter(0)):
        for _, _, name in group:
            dqc, dqs, dbc, dbs = _STATE_CHANGES[name]
            qc += dqc
            qs += dqs
            bc += dbc
            bs += dbs
        yield time, qc, qs, bc, bs
        last_time = time
    if last_time < run.sim_end_time:
        yield run.sim_end_time, qc, qs, bc, bs


def summarize(run: RunResult) -> dict:
    """Compute all ten metrics from the lifecycle timestamps and served cohort.

    A manually capped run integrates occupancy up to its cap. Its delays are
    based on completed passengers. An empty cohort has zero reported delays.
    """
    qc_area = qs_area = bc_area = bs_area = 0.0
    max_qc = max_qs = 0
    states = iter(event_states(run))
    previous, qc, qs, bc, bs = next(states)
    for time, next_qc, next_qs, next_bc, next_bs in states:
        duration = time - previous
        qc_area += qc * duration
        qs_area += qs * duration
        bc_area += bc * duration
        bs_area += bs * duration
        max_qc = max(max_qc, qc)
        max_qs = max(max_qs, qs)
        previous, qc, qs, bc, bs = time, next_qc, next_qs, next_bc, next_bs
    # The final post-event state may be nonempty in a capped run.
    max_qc = max(max_qc, qc)
    max_qs = max(max_qs, qs)
    scale = 1.0 / run.sim_end_time if run.sim_end_time else 0.0
    return {
        "avg_delay_checkin": fmean(run.checkin_delays) if run.checkin_delays else 0.0,
        "avg_delay_security": fmean(run.security_delays) if run.security_delays else 0.0,
        "avg_time_in_system": fmean(run.system_times) if run.system_times else 0.0,
        "avg_num_queue_checkin": qc_area * scale,
        "avg_num_queue_security": qs_area * scale,
        "avg_num_in_system": (qc_area + qs_area + bc_area + bs_area) * scale,
        "util_checkin": bc_area * scale / run.config.N_DESKS,
        "util_security": bs_area * scale / run.config.N_SCANNERS,
        "max_queue_checkin": max_qc,
        "max_queue_security": max_qs,
    }
