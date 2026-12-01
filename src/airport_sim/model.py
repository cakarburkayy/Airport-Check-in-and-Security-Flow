"""SimPy model: two-stage tandem queue (check-in -> security).

Owner: Lane A

System:
    Arrivals (exponential, mean ARRIVAL_MEAN)
      -> Check-in queue -> N_DESKS desks (exponential, mean CHECKIN_MEAN)
      -> Security queue -> N_SCANNERS scanners (exponential, mean SECURITY_MEAN)
      -> Exit

Terminating simulation: arrivals stop at OPEN_TIME, and the run ends when the system is empty.

INTERFACE CONTRACT (other team members rely on this; tell them before changing it):
    run_simulation(config, seed) -> RunResult
    The RunResult fields are defined below; monitor.summarize, plots and animation
    use only these fields.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from numbers import Integral

import simpy

from .config import Config

# --- event names for event_log (the animation uses these constants) ---
EV_ARRIVAL = "ARRIVAL"                # passenger arrived, joined the check-in queue
EV_START_CHECKIN = "START_CHECKIN"    # taken to a desk (left the queue)
EV_END_CHECKIN = "END_CHECKIN"        # check-in done, joined the security queue
EV_START_SECURITY = "START_SECURITY"  # taken to a scanner
EV_DEPARTURE = "DEPARTURE"            # security done, left the system
EVENT_NAMES = (EV_ARRIVAL, EV_START_CHECKIN, EV_END_CHECKIN,
               EV_START_SECURITY, EV_DEPARTURE)


@dataclass
class PassengerRecord:
    """Timestamps of a single passenger (minutes)."""
    pid: int
    arrival: float
    start_checkin: float | None = None
    end_checkin: float | None = None
    start_security: float | None = None
    departure: float | None = None

    @property
    def checkin_delay(self) -> float:
        """Wait in the check-in queue = start_checkin - arrival."""
        return self.start_checkin - self.arrival

    @property
    def security_delay(self) -> float:
        """Wait in the security queue = start_security - end_checkin."""
        return self.start_security - self.end_checkin

    @property
    def time_in_system(self) -> float:
        """Total time spent in the system = departure - arrival."""
        return self.departure - self.arrival


@dataclass
class RunResult:
    """Raw outputs of a single replication (FULLY DEFINED - do not change).

    Records are in admission order, including any unfinished passengers when
    SIM_TIME is set. Delay and system-time lists contain completed passengers
    in departure order.
    """
    config: Config
    seed: int
    records: list[PassengerRecord] = field(default_factory=list)  # every passenger
    checkin_delays: list[float] = field(default_factory=list)     # D_c,i
    security_delays: list[float] = field(default_factory=list)    # D_s,i
    system_times: list[float] = field(default_factory=list)       # W_i

    # Monitor traces: one sample every DT (lists of equal length)
    t: list[float] = field(default_factory=list)    # sampling times
    Qc: list[int] = field(default_factory=list)     # len(desks.queue)
    Qs: list[int] = field(default_factory=list)     # len(scanners.queue)
    Bc: list[int] = field(default_factory=list)     # len(desks.users) (busy desks)
    Bs: list[int] = field(default_factory=list)     # len(scanners.users)

    # Event log for the animation: (time, pid, event_name) ; event_name from EVENT_NAMES
    event_log: list[tuple[float, int, str]] = field(default_factory=list)

    sim_end_time: float = 0.0  # closure and drainage, or an explicit SIM_TIME cap

    @property
    def num_served(self) -> int:
        return len(self.system_times)


class AirportSystem:
    """Airport check-in + security system (SimPy)."""

    def __init__(self, config: Config, seed: int):
        """Set up the environment, resources and independent random streams."""
        for name in ("N_DESKS", "N_SCANNERS"):
            value = getattr(config, name)
            if isinstance(value, bool) or not isinstance(value, Integral) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        for name in ("ARRIVAL_MEAN", "CHECKIN_MEAN", "SECURITY_MEAN", "DT"):
            value = getattr(config, name)
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        for name in ("OPEN_TIME", "SIM_TIME"):
            value = getattr(config, name)
            if name == "SIM_TIME" and value is None:
                continue
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")

        self.config = config
        self.seed = seed
        seed_source = random.Random(seed)
        self.arrival_rng = random.Random(seed_source.getrandbits(128))
        self.checkin_rng = random.Random(seed_source.getrandbits(128))
        self.security_rng = random.Random(seed_source.getrandbits(128))
        self.env = simpy.Environment()
        self.desks = simpy.Resource(self.env, capacity=config.N_DESKS)
        self.scanners = simpy.Resource(self.env, capacity=config.N_SCANNERS)
        self.result = RunResult(config=config, seed=seed)
        self.in_system = 0
        self.arrivals_done = False
        self.empty_event = self.env.event()

    def log(self, pid: int, event_name: str) -> None:
        """Record or print a passenger event as configured."""
        if self.config.LOG_EVENTS:
            self.result.event_log.append((self.env.now, pid, event_name))
        if self.config.VERBOSE:
            print(f"{self.env.now:10.3f}  passenger {pid:5d}  {event_name}")

    def _finish_if_empty(self) -> None:
        if self.arrivals_done and self.in_system == 0:
            self.empty_event.succeed()

    def arrival_process(self):
        """Admit passengers in [0, OPEN_TIME) and close at OPEN_TIME exactly."""
        closed = self.env.timeout(self.config.OPEN_TIME)
        pid = 0
        while True:
            gap = self.arrival_rng.expovariate(self.config.arrival_rate)
            if self.env.now + gap >= self.config.OPEN_TIME:
                break
            yield self.env.timeout(gap)
            pid += 1
            self.in_system += 1
            self.env.process(self.passenger(pid))
        yield closed
        self.arrivals_done = True
        self._finish_if_empty()

    def passenger(self, pid: int):
        """Process one passenger through both FIFO resources."""
        record = PassengerRecord(pid, arrival=self.env.now)
        self.result.records.append(record)
        self.log(pid, EV_ARRIVAL)
        # Draw both service needs on admission so a passenger keeps the same
        # draws across capacity scenarios even if check-in completion order changes.
        checkin_time = self.checkin_rng.expovariate(1 / self.config.CHECKIN_MEAN)
        security_time = self.security_rng.expovariate(1 / self.config.SECURITY_MEAN)

        with self.desks.request() as request:
            yield request
            record.start_checkin = self.env.now
            self.log(pid, EV_START_CHECKIN)
            yield self.env.timeout(checkin_time)
        record.end_checkin = self.env.now
        self.log(pid, EV_END_CHECKIN)

        with self.scanners.request() as request:
            yield request
            record.start_security = self.env.now
            self.log(pid, EV_START_SECURITY)
            yield self.env.timeout(security_time)
        record.departure = self.env.now
        self.log(pid, EV_DEPARTURE)

        self.result.checkin_delays.append(record.checkin_delay)
        self.result.security_delays.append(record.security_delay)
        self.result.system_times.append(record.time_in_system)
        self.in_system -= 1
        self._finish_if_empty()

    def run(self) -> RunResult:
        """Run until closure and drainage, subject to the optional time cap."""
        from .monitor import Monitor

        stop = self.empty_event
        if self.config.SIM_TIME is not None:
            stop = stop | self.env.timeout(self.config.SIM_TIME)
        self.env.process(self.arrival_process())
        Monitor(self.env, self.desks, self.scanners, self.config.DT,
                self.result, stop_event=stop)
        self.env.run(until=stop)
        # Finish any events tied with the stop time before returning the state.
        while self.env.peek() == self.env.now:
            self.env.step()
        self.result.sim_end_time = self.env.now
        return self.result


def run_simulation(config: Config, seed: int) -> RunResult:
    """Runs a single replication. analysis.replicate calls this.

    Call for replication r: run_simulation(cfg, cfg.RANDOM_SEED + r)
    """
    return AirportSystem(config, seed).run()
