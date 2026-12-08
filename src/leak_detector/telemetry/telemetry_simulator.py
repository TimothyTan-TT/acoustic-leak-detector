import math
import random
import zlib
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.sensor_status import SensorStatus
from leak_detector.domain.tap_state import TapState
from leak_detector.service.active_leak import ActiveLeak
from leak_detector.telemetry.flow_sample import FlowSample
from leak_detector.telemetry.night_flow_check import NightFlowCheck
from leak_detector.telemetry.sensor_reading import SensorHealth, SensorReading
from leak_detector.telemetry.telemetry_view import TelemetryView


@dataclass
class _SensorState:
    battery_pct: float
    signal_dbm: float
    last_heard: datetime


class TelemetrySimulator:
    """Makes up a plausible live feed: sensor readings, battery and signal, and building water flow.

    There is no hardware behind it. Leak band levels rise on the two sensors that bracket each
    active leak, fading with distance, so the feed agrees with the map. Supply flow is metered
    use plus every active leak, so the gap between the two lines is the water being lost.
    """

    DEMO_MINUTES_PER_SECOND = 1.0
    HISTORY_MINUTES = 180
    MAX_CATCH_UP_MINUTES = 30
    ATTENUATION_PER_M = 0.03
    LOW_BATTERY_PCT = 20.0
    WEAK_SIGNAL_DBM = -85.0
    LEAK_PROBABILITY_MIDPOINT_DB = 6.0
    MINUTES_PER_DAY = 24 * 60
    TAP_LPM = 6.0  # one fully open tap, a demo guess
    CLOCK_NOW_AT_START = 21 * 60  # opens at 21:00: evening use is visible, and the 2 to 4 AM check comes in 5 minutes
    # Typical metered demand (L/min) by hour: near zero overnight, peaks morning and evening.
    DEMAND_BY_HOUR = (0.2,) * 5 + (4.0,) + (22.0,) * 3 + (10.0,) * 8 + (14.0,) + (20.0,) * 4 + (6.0,) * 2

    def __init__(self, rng: random.Random, clock: Callable[[], datetime] | None = None) -> None:
        self._rng = rng
        self._clock = clock or (lambda: datetime.now(UTC))
        self._sensors: dict[str, _SensorState] = {}
        self._flow: deque[FlowSample] = deque(maxlen=self.HISTORY_MINUTES)
        self._minute = 0
        self._started = self._clock()
        self._demand = 6.0
        self._night = NightFlowCheck()
        self._backfill()

    def snapshot(self, network: PipeNetwork, leaks: Iterable[ActiveLeak]) -> TelemetryView:
        leaks = list(leaks)
        now = self._clock()
        leak_flow = sum(leak.flow_lpm for leak in leaks)
        states = [network.tap_state(t.tap_id) for t in network.taps]
        # Taps the operator turned on run flat out; the usual demand only goes to taps left on auto.
        manual_lpm = self.TAP_LPM * states.count(TapState.ON)
        demand_share = 1.0 if not states or TapState.AUTO in states else 0.0
        due = int((now - self._started).total_seconds() * self.DEMO_MINUTES_PER_SECOND) + self.HISTORY_MINUTES
        behind = due - self._minute
        for _ in range(min(behind, self.MAX_CATCH_UP_MINUTES)):
            self._step_flow(leak_flow, manual_lpm, demand_share)
        if behind > self.MAX_CATCH_UP_MINUTES:
            # Nobody watched for a while: skip the gap rather than invent hours of history.
            skipped = behind - self.MAX_CATCH_UP_MINUTES
            self._started += timedelta(seconds=skipped / self.DEMO_MINUTES_PER_SECOND)
        boosts = self._leak_boosts(network, leaks)
        readings = [
            self._read(sensor.sensor_id, sensor.label, network.status(sensor.sensor_id), boosts, now)
            for sensor in network.sensors
        ]
        return TelemetryView(
            readings=readings,
            flow=list(self._flow),
            demo_minutes_per_second=self.DEMO_MINUTES_PER_SECOND,
            clock_minute_of_day=self._flow[-1].minute_of_day,
            night_flow=self._night.report(),
            tap_lpm=self.TAP_LPM,
        )

    @staticmethod
    def baseline_db(sensor_id: str) -> float:
        """Quiet-pipe level each sensor learned 'overnight': 38 to 44 dB, fixed per sensor."""
        return 38.0 + (zlib.crc32(sensor_id.encode()) % 61) / 10

    def _backfill(self) -> None:
        for _ in range(self.HISTORY_MINUTES):
            self._step_flow(0.0)

    def minute_of_day(self, minute: int) -> int:
        return (self.CLOCK_NOW_AT_START - self.HISTORY_MINUTES + 1 + minute) % self.MINUTES_PER_DAY

    def _step_flow(self, leak_flow: float, manual_lpm: float = 0.0, demand_share: float = 1.0) -> None:
        # Demand wanders like a building's taps: a random walk towards the usual level for the hour, plus bursts.
        minute_of_day = self.minute_of_day(self._minute)
        target = self.DEMAND_BY_HOUR[minute_of_day // 60]
        self._demand += self._rng.gauss(0, 0.6 + 0.12 * target) + (target - self._demand) * 0.25
        self._demand = min(max(self._demand, 0.0), 35.0)
        night = target < 1.0
        burst = self._rng.uniform(3, 8) if self._rng.random() < (0.04 if night else 0.25) else 0.0
        metered = round(min(self._demand + burst, 40.0) * demand_share + manual_lpm, 1)
        sample = FlowSample(
            minute=self._minute,
            minute_of_day=minute_of_day,
            supply_lpm=round(metered + leak_flow, 1),
            metered_lpm=metered,
        )
        self._flow.append(sample)
        self._night.observe(sample)
        self._minute += 1

    def _leak_boosts(self, network: PipeNetwork, leaks: list[ActiveLeak]) -> dict[str, float]:
        boosts: dict[str, float] = {}
        for leak in leaks:
            run = network.run_for(leak.location)
            if run is None:
                continue
            position = run.position_of(leak.location)
            loudness = 8.0 + 22.0 * min(leak.flow_lpm / 15.0, 1.0)
            for sensor_id, distance in ((run.start_sensor_id, position), (run.end_sensor_id, run.length_m - position)):
                boost = loudness * math.exp(-self.ATTENUATION_PER_M * distance)
                boosts[sensor_id] = max(boosts.get(sensor_id, 0.0), boost)
        return boosts

    def _read(
        self, sensor_id: str, label: str, status: SensorStatus, boosts: dict[str, float], now: datetime
    ) -> SensorReading:
        state = self._sensors.get(sensor_id)
        if state is None:
            state = _SensorState(
                battery_pct=self._rng.uniform(15, 100), signal_dbm=self._rng.uniform(-80, -55), last_heard=now
            )
            self._sensors[sensor_id] = state
        state.battery_pct = max(state.battery_pct - 0.002, 0.0)
        state.signal_dbm = min(max(state.signal_dbm + self._rng.gauss(0, 0.8), -95.0), -45.0)
        if status is not SensorStatus.OFFLINE:
            state.last_heard = now
        baseline = self.baseline_db(sensor_id)
        level: float | None = None
        probability: float | None = None
        if status is SensorStatus.OK:
            level = round(baseline + self._rng.gauss(0, 1.2) + boosts.get(sensor_id, 0.0), 1)
            excess = level - baseline - self.LEAK_PROBABILITY_MIDPOINT_DB
            probability = round(1 / (1 + math.exp(-excess / 1.5)), 3)
        return SensorReading(
            sensor_id=sensor_id,
            label=label,
            status=status,
            leak_band_db=level,
            baseline_db=round(baseline, 1),
            leak_probability=probability,
            battery_pct=round(state.battery_pct, 1),
            signal_dbm=round(state.signal_dbm, 1),
            last_heard_s=round(max((now - state.last_heard).total_seconds(), 0.0), 1),
            health=self._health(status, state),
        )

    def _health(self, status: SensorStatus, state: _SensorState) -> SensorHealth:
        if status is SensorStatus.OFFLINE:
            return "offline"
        if status is SensorStatus.FAULT:
            return "fault"
        if state.battery_pct < self.LOW_BATTERY_PCT:
            return "low battery"
        if state.signal_dbm < self.WEAK_SIGNAL_DBM:
            return "weak signal"
        return "good"
