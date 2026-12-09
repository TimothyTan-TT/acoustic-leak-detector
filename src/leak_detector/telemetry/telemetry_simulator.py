import math
import random
import zlib
from collections import deque
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta

from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.sensor_status import SensorStatus
from leak_detector.domain.tap_state import TapState
from leak_detector.service.active_leak import ActiveLeak
from leak_detector.telemetry.day_type import DayType
from leak_detector.telemetry.demand_profile import DemandProfile
from leak_detector.telemetry.demand_settings import DemandSettings
from leak_detector.telemetry.flow_sample import FlowSample
from leak_detector.telemetry.night_flow_check import NightFlowCheck
from leak_detector.telemetry.sensor_health_override import SensorHealthOverride
from leak_detector.telemetry.sensor_reading import SensorHealth, SensorReading
from leak_detector.telemetry.sensor_state import SensorState
from leak_detector.telemetry.tap_reading import TapReading
from leak_detector.telemetry.tap_usage_simulator import TapUsageSimulator
from leak_detector.telemetry.telemetry_view import TelemetryView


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
    NO_SIGNAL_DBM = -120.0
    FIXED_SIGNAL_DBM = -60.0
    """Signal after a technician fixes it: strong, then drifting like any other sensor's."""
    LEAK_PROBABILITY_MIDPOINT_DB = 6.0
    MINUTES_PER_DAY = 24 * 60
    TAP_LPM = TapUsageSimulator.MANUAL_LPM
    VIRTUAL_TAPS = 24  # stand-in households for a building drawn without taps
    CLOCK_NOW_AT_START = 21 * 60  # opens at 21:00: evening use is visible, and the 2 to 4 AM check comes in 5 minutes

    def __init__(self, rng: random.Random, clock: Callable[[], datetime] | None = None) -> None:
        self._rng = rng
        self._clock = clock or (lambda: datetime.now(UTC))
        self._sensors: dict[str, SensorState] = {}
        self._flow: deque[FlowSample] = deque(maxlen=self.HISTORY_MINUTES)
        self._minute = 0
        self._started = self._clock()
        self._clock_start = self.CLOCK_NOW_AT_START
        self._day_type = DayType.WEEKDAY
        self._health_overrides: dict[str, SensorHealthOverride] = {}
        self._profile = DemandProfile(DemandSettings())
        self._tap_usage = TapUsageSimulator(rng)
        self._virtual_taps = [(f"household-{i}", TapState.AUTO) for i in range(self.VIRTUAL_TAPS)]
        self._taps: list[tuple[str, TapState]] = self._virtual_taps
        self._latest_taps: list[TapReading] = []
        self._night = NightFlowCheck()
        self._dry = False  # set by snapshot when every pump has failed
        self._dry_taps: set[str] = set()  # taps in a zone whose pumps have all failed
        self._fresh_batteries: set[str] = set()  # batteries replaced before the sensor was first read
        self._fixed_signals: set[str] = set()  # signals fixed before the sensor was first read
        self._backfill()

    def snapshot(self, network: PipeNetwork, leaks: Iterable[ActiveLeak]) -> TelemetryView:
        """Advance the feed to now and return sensor readings, tap use, flow history and the night-flow check."""
        leaks = list(leaks)
        now = self._clock()
        real_taps = [(t.tap_id, network.tap_state(t.tap_id)) for t in network.taps]
        self._taps = real_taps or self._virtual_taps
        due = int((now - self._started).total_seconds() * self.DEMO_MINUTES_PER_SECOND) + self.HISTORY_MINUTES
        behind = due - self._minute
        self._dry = bool(network.pumps) and network.duty_pump_id is None  # every pump has failed: no water at all
        # A zone whose pumps have all failed gets no water: its taps run dry and its leaks stop.
        dry = network.dry_pipe_ids()
        self._dry_taps = {t.tap_id for t in network.taps if t.pipe_id in dry}
        leak_flow = sum(leak.flow_lpm for leak in leaks if leak.location.pipe_id not in dry)
        for _ in range(min(behind, self.MAX_CATCH_UP_MINUTES)):
            self._step_flow(leak_flow)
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
            day_type=self._day_type,
            night_flow=self._night.report(),
            tap_lpm=self.TAP_LPM,
            taps=self._tap_readings(real_taps),
            demand=self._profile.settings,
            demand_by_hour=self._expected_by_hour(),
        )

    def _tap_readings(self, real_taps: list[tuple[str, TapState]]) -> list[TapReading]:
        """Latest reading for each real tap; taps added since the last minute read as closed."""
        latest = {reading.tap_id: reading for reading in self._latest_taps}
        # Taps added since the last building minute start closed until the next minute.
        return [latest.get(tap_id, TapReading(tap_id=tap_id, open=False, flow_lpm=0.0)) for tap_id, _ in real_taps]

    @property
    def clock_minute_of_day(self) -> int:
        """Building time of the latest flow sample, as minutes after midnight."""
        return self._flow[-1].minute_of_day

    @property
    def day_type(self) -> DayType:
        """Whether the building clock is on a weekday or the weekend."""
        return self._day_type

    @day_type.setter
    def day_type(self, day_type: DayType) -> None:
        """Move the building clock to a weekday or the weekend; the time of day is unchanged."""
        self._day_type = day_type

    @property
    def demand(self) -> DemandSettings:
        """Current water-use settings."""
        return self._profile.settings

    def set_demand(self, settings: DemandSettings) -> None:
        """Switch to a new water-use pattern from the next minute."""
        self._profile = DemandProfile(settings)

    def _expected_by_hour(self) -> list[float]:
        """Average metered use (L/min) for each hour of the day with the current taps and settings."""
        low, high = TapUsageSimulator.FLOW_RANGE_LPM
        mean_flow = (low + high) / 2
        manual = self.TAP_LPM * sum(1 for _, state in self._taps if state is TapState.ON)
        auto = [tap_id for tap_id, state in self._taps if state is TapState.AUTO]
        hourly = []
        for hour in range(24):
            share = self._profile.open_share(hour * 60 + 30)
            expected = sum(min(share * TapUsageSimulator.household_factor(t), 0.95) for t in auto) * mean_flow
            hourly.append(round(expected + manual, 1))
        return hourly

    @staticmethod
    def baseline_db(sensor_id: str) -> float:
        """Quiet-pipe level each sensor learned 'overnight': 38 to 44 dB, fixed per sensor."""
        return 38.0 + (zlib.crc32(sensor_id.encode()) % 61) / 10

    def set_sensor_health(self, sensor_id: str, override: SensorHealthOverride) -> None:
        """Fix a sensor's battery and signal (None values stay automatic)."""
        if override.is_automatic:
            self._health_overrides.pop(sensor_id, None)
        else:
            self._health_overrides[sensor_id] = override

    def replace_battery(self, sensor_id: str) -> None:
        """A fresh battery: 100% and draining on its own again (a hand-set battery level is dropped)."""
        state = self._sensors.get(sensor_id)
        if state is not None:
            state.battery_pct = 100.0
        override = self._health_overrides.get(sensor_id)
        if override is not None:
            self.set_sensor_health(sensor_id, override.model_copy(update={"battery_pct": None}))
        if state is None:
            self._fresh_batteries.add(sensor_id)

    def fix_signal(self, sensor_id: str) -> None:
        """A technician re-seats the antenna or adds a repeater: a strong signal that drifts on its own again
        (a hand-set signal is dropped, a hand-set battery stays)."""
        state = self._sensors.get(sensor_id)
        if state is not None:
            state.signal_dbm = self.FIXED_SIGNAL_DBM
        else:
            self._fixed_signals.add(sensor_id)
        override = self._health_overrides.get(sensor_id)
        if override is not None:
            self.set_sensor_health(sensor_id, override.model_copy(update={"signal_dbm": None}))

    def flat_battery_ids(self) -> set[str]:
        """Sensors whose battery (hand-set or drained) is at 0%."""
        ids = set(self._sensors) | set(self._health_overrides)
        return {sensor_id for sensor_id in ids if self._battery(sensor_id) <= 0.0}

    def _battery(self, sensor_id: str) -> float:
        """A sensor's battery level: the hand-set value if any, else the simulated one (100% before first read)."""
        override = self._health_overrides.get(sensor_id)
        if override is not None and override.battery_pct is not None:
            return override.battery_pct
        state = self._sensors.get(sensor_id)
        return 100.0 if state is None else state.battery_pct

    def clear_sensor_health(self) -> None:
        """Put every sensor's battery and signal back to automatic."""
        self._health_overrides.clear()

    def set_time(self, minute_of_day: int, leak_flow: float = 0.0) -> None:
        """Jump the building clock. The flow history and the night-flow check start again from there,
        filled in as if the building had been running normally, with today's leaks, for the last few hours."""
        self._clock_start = minute_of_day % self.MINUTES_PER_DAY
        self._flow.clear()
        self._minute = 0
        self._started = self._clock()
        self._night = NightFlowCheck()
        self._backfill(leak_flow)

    def _backfill(self, leak_flow: float = 0.0) -> None:
        """Fill the flow history window so the chart is never empty."""
        for _ in range(self.HISTORY_MINUTES):
            self._step_flow(leak_flow)

    def minute_of_day(self, minute: int) -> int:
        """Building time of day for an internal minute counter."""
        return (self._clock_start - self.HISTORY_MINUTES + 1 + minute) % self.MINUTES_PER_DAY

    def _step_flow(self, leak_flow: float) -> None:
        """Advance one building minute: tap use (none where dry), supply = use + leaks, and the night-flow check."""
        # Metered use is simply what every tap in the building is drawing this minute.
        minute_of_day = self.minute_of_day(self._minute)
        self._latest_taps = self._tap_usage.step(self._taps, self._profile, minute_of_day)
        if self._dry:
            self._latest_taps = [TapReading(tap_id=t.tap_id, open=False, flow_lpm=0.0) for t in self._latest_taps]
            leak_flow = 0.0
        elif self._dry_taps:
            self._latest_taps = [
                TapReading(tap_id=t.tap_id, open=False, flow_lpm=0.0) if t.tap_id in self._dry_taps else t
                for t in self._latest_taps
            ]
        metered = round(sum(tap.flow_lpm for tap in self._latest_taps), 1)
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
        """Extra leak-band level (dB) per sensor from every active leak, fading with distance."""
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
        """One sensor's reading: leak-band level and probability, drained battery, drifting signal and health."""
        state = self._sensors.get(sensor_id)
        if state is None:
            battery = 100.0 if sensor_id in self._fresh_batteries else self._rng.uniform(15, 100)
            signal = self.FIXED_SIGNAL_DBM if sensor_id in self._fixed_signals else self._rng.uniform(-80, -55)
            state = SensorState(battery_pct=battery, signal_dbm=signal, last_heard=now)
            self._sensors[sensor_id] = state
        override = self._health_overrides.get(sensor_id, SensorHealthOverride())
        # The automatic values keep drifting underneath a manual setting, so "back to automatic" picks them up again.
        state.battery_pct = max(state.battery_pct - 0.002, 0.0)
        state.signal_dbm = min(max(state.signal_dbm + self._rng.gauss(0, 0.8), -95.0), -45.0)
        battery = override.battery_pct if override.battery_pct is not None else state.battery_pct
        flat = battery <= 0.0
        # A flat battery powers neither the radio nor the microphone: no signal and nothing heard.
        signal = (
            self.NO_SIGNAL_DBM if flat else override.signal_dbm if override.signal_dbm is not None else state.signal_dbm
        )
        if status is not SensorStatus.OFFLINE and not flat:
            state.last_heard = now
        baseline = self.baseline_db(sensor_id)
        level: float | None = None
        probability: float | None = None
        if status is SensorStatus.OK and not flat:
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
            battery_pct=round(battery, 1),
            signal_dbm=round(signal, 1),
            last_heard_s=round(max((now - state.last_heard).total_seconds(), 0.0), 1),
            health=self._health(status, battery, signal),
            health_manual=not override.is_automatic,
        )

    def _health(self, status: SensorStatus, battery_pct: float, signal_dbm: float) -> SensorHealth:
        """The single health label shown for a sensor, most serious problem first."""
        if battery_pct <= 0.0:
            return "flat battery"
        if status is SensorStatus.OFFLINE:
            return "offline"
        if status is SensorStatus.FAULT:
            return "fault"
        if battery_pct < self.LOW_BATTERY_PCT:
            return "low battery"
        if signal_dbm < self.WEAK_SIGNAL_DBM:
            return "weak signal"
        return "good"
