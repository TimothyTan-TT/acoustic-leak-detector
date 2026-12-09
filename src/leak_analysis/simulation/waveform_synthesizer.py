"""Synthetic sensor waveforms for the demo, standing in for real hardware."""

import numpy as np
from numpy.typing import NDArray
from scipy import signal

from leak_analysis.domain.fault_kind import FaultKind
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.noise_source import NoiseSource
from leak_analysis.domain.scenario_spec import ScenarioSpec
from leak_analysis.domain.sensor_event import SensorEvent
from leak_analysis.domain.sensor_placement import SensorPlacement
from leak_analysis.domain.sensor_reading import SensorReading
from leak_analysis.simulation.building_noise_mixer import BuildingNoiseMixer

FloatArray = NDArray[np.float64]


class WaveformSynthesizer:
    """Generates what each sensor on a pipe run would hear for a scenario.

    The acoustic model is a deliberate simplification (an assumption, not
    measured data): a source emits a band-limited signal that travels along
    the pipe at ``wave_speed_m_s``, arriving later and quieter at sensors
    further away. Every sensor also hears its own ambient noise floor, plus
    any building noise (pump, traffic, aircon) the scenario asks for.
    """

    AMBIENT_NOISE_STD = 0.003
    DETACHED_NOISE_STD = 0.0003
    ATTENUATION_PER_M = 0.03
    FULL_SCALE = 1.0

    def __init__(
        self,
        sample_rate_hz: int = 8000,
        duration_s: float = 1.0,
        wave_speed_m_s: float = 1200.0,
        seed: int | None = None,
        attenuation_per_m: float | None = None,
    ) -> None:
        if sample_rate_hz <= 0 or duration_s <= 0 or wave_speed_m_s <= 0:
            raise ValueError("sample rate, duration and wave speed must be positive")
        if attenuation_per_m is not None and attenuation_per_m < 0:
            raise ValueError("attenuation must not be negative")
        # Plastic pipes damp sound faster than metal ones, so callers can raise this.
        self._attenuation_per_m = self.ATTENUATION_PER_M if attenuation_per_m is None else attenuation_per_m
        self._sample_rate_hz = sample_rate_hz
        self._n_samples = round(sample_rate_hz * duration_s)
        self._wave_speed_m_s = wave_speed_m_s
        self._rng = np.random.default_rng(seed)
        self._building_noise = BuildingNoiseMixer(sample_rate_hz, self._rng)

    @property
    def sample_rate_hz(self) -> int:
        """Sample rate of generated readings."""
        return self._sample_rate_hz

    @property
    def wave_speed_m_s(self) -> float:
        """Speed at which sound travels along the simulated pipe."""
        return self._wave_speed_m_s

    def synthesize(
        self,
        scenario: ScenarioSpec,
        sensors: list[SensorPlacement],
        event_id: str,
        pipe_id: str,
    ) -> SensorEvent:
        """Return a sensor event containing one reading per sensor."""
        if not sensors:
            raise ValueError("at least one sensor is required")
        ids = {sensor.sensor_id for sensor in sensors}
        if scenario.faulty_sensor_id is not None and scenario.faulty_sensor_id not in ids:
            raise ValueError(f"unknown faulty sensor {scenario.faulty_sensor_id!r}")

        structure_borne = scenario.noise_source is not None and scenario.noise_source.is_structure_borne
        max_delay = 0 if structure_borne else self._max_delay_samples(scenario, sensors)
        source = self._source_signal(scenario, self._n_samples + max_delay)
        readings: list[SensorReading] = []
        building_hum = self._building_hum()
        for sensor in sensors:
            # Building noise reaches each sensor by its own path, so it is drawn per sensor.
            building = self._building_noise.noise(
                scenario.building_noise, self._n_samples, scenario.building_noise_level
            )
            samples = self._ambient() + building_hum + building
            if source is not None and structure_borne:
                # Through the building, not along the pipe: no delay and nearly the same level everywhere.
                samples = samples + self._rng.uniform(0.85, 1.15) * source
            elif source is not None and scenario.source_position_m is not None:
                distance = abs(sensor.position_m - scenario.source_position_m)
                samples = samples + self._propagate(source, distance, max_delay)
            if sensor.sensor_id == scenario.faulty_sensor_id and scenario.fault_kind:
                samples = self._apply_fault(samples, scenario.fault_kind)
            samples = np.clip(samples, -self.FULL_SCALE, self.FULL_SCALE)
            readings.append(
                SensorReading(
                    sensor_id=sensor.sensor_id,
                    position_m=sensor.position_m,
                    sample_rate_hz=self._sample_rate_hz,
                    samples=samples.tolist(),
                )
            )
        return SensorEvent(event_id=event_id, pipe_id=pipe_id, readings=readings)

    def _max_delay_samples(self, scenario: ScenarioSpec, sensors: list[SensorPlacement]) -> int:
        """Travel time, in samples, from the source to the furthest sensor (0 when there is no source)."""
        if scenario.source_position_m is None:
            return 0
        furthest = max(abs(s.position_m - scenario.source_position_m) for s in sensors)
        return self._delay_samples(furthest)

    def _delay_samples(self, distance_m: float) -> int:
        """Travel time along the pipe, in samples, for a distance in metres."""
        return round(distance_m / self._wave_speed_m_s * self._sample_rate_hz)

    def _propagate(self, source: FloatArray, distance_m: float, max_delay: int) -> FloatArray:
        """What a sensor ``distance_m`` from the source hears: delayed, attenuated, with random coupling."""
        delay = self._delay_samples(distance_m)
        start = max_delay - delay
        coupling = self._rng.uniform(0.8, 1.2)
        gain = coupling * float(np.exp(-self._attenuation_per_m * distance_m))
        return gain * source[start : start + self._n_samples]

    def _ambient(self) -> FloatArray:
        """Quiet low-frequency background hiss that every sensor hears."""
        white = self._rng.normal(0.0, 1.0, self._n_samples)
        b, a = signal.butter(2, 1500, btype="low", fs=self._sample_rate_hz)
        pinkish = signal.lfilter(b, a, white)
        level = self.AMBIENT_NOISE_STD * self._rng.uniform(0.7, 2.0)
        scale = level / (float(np.std(pinkish)) + 1e-12)
        return np.asarray(pinkish * scale, dtype=np.float64)

    def _building_hum(self) -> FloatArray:
        """Faint mains hum about a third of the time, else silence."""
        # Assumption: about a third of the time, faint plant-room hum is present
        # everywhere, so the model cannot treat any tone as a non-leak cue.
        if self._rng.random() >= 0.3:
            return np.zeros(self._n_samples)
        t = np.arange(self._n_samples) / self._sample_rate_hz
        mains = self._rng.choice([50.0, 100.0, 150.0])
        return self._rng.uniform(0.002, 0.008) * np.sin(2 * np.pi * mains * t)

    def _source_signal(self, scenario: ScenarioSpec, length: int) -> FloatArray | None:
        """The sound at the source for this scenario kind, or None when there is nothing to hear."""
        match scenario.kind:
            case LeakKind.NO_LEAK:
                return None
            case LeakKind.SMALL_LEAK | LeakKind.LARGE_LEAK:
                return self._leak(scenario.kind, scenario.intensity, length)
            case LeakKind.BACKGROUND_NOISE:
                assert scenario.noise_source is not None
                return self._noise(scenario.noise_source, scenario.intensity, length)

    def _band_noise(self, low_hz: float, high_hz: float, length: int) -> FloatArray:
        """Band-limited white noise normalised to unit standard deviation."""
        white = self._rng.normal(0.0, 1.0, length)
        sos = signal.butter(4, [low_hz, high_hz], btype="band", fs=self._sample_rate_hz, output="sos")
        band = signal.sosfilt(sos, white)
        return np.asarray(band / (float(np.std(band)) + 1e-12), dtype=np.float64)

    def _leak(self, kind: LeakKind, intensity: float, length: int) -> FloatArray:
        """Leak sound: a high hiss for a small leak, a broader roar with low rumble for a large one."""
        # Assumption: small leaks are a higher-pitched hiss, large leaks a broader,
        # lower-pitched roar with more turbulent low-frequency energy. Louder with intensity.
        amplitude = 0.02 + 0.15 * intensity
        if kind is LeakKind.SMALL_LEAK:
            centre = self._rng.uniform(1300.0, 2500.0)
            width = self._rng.uniform(400.0, 900.0)
            hiss = self._band_noise(centre - width, min(centre + width, 3800.0), length)
            return amplitude * hiss
        hiss = self._band_noise(self._rng.uniform(250.0, 450.0), self._rng.uniform(1500.0, 2300.0), length)
        rumble = self._band_noise(80.0, 300.0, length)
        return amplitude * (0.8 * hiss + 0.5 * rumble)

    def _noise(self, source: NoiseSource, intensity: float, length: int) -> FloatArray:
        """Sound of a non-leak source (fan, tapping, running water and so on) that could be mistaken for a leak."""
        amplitude = 0.02 + 0.15 * max(intensity, 0.1)
        t = np.arange(length) / self._sample_rate_hz
        match source:
            case NoiseSource.FAN:
                fundamental = self._rng.uniform(45.0, 65.0)
                tone = sum(
                    np.sin(2 * np.pi * fundamental * k * t + self._rng.uniform(0, 2 * np.pi)) / k for k in range(1, 7)
                )
                blade = 0.5 * np.sin(2 * np.pi * self._rng.uniform(200.0, 400.0) * t)
                hum = np.asarray(tone + blade, dtype=np.float64)
                return amplitude * hum / (float(np.std(hum)) + 1e-12)
            case NoiseSource.TAPPING:
                out = np.zeros(length)
                for _ in range(int(self._rng.integers(3, 9))):
                    start = int(self._rng.integers(0, max(length - 400, 1)))
                    ring_t = np.arange(min(400, length - start)) / self._sample_rate_hz
                    freq = self._rng.uniform(800.0, 3000.0)
                    out[start : start + ring_t.size] += np.exp(-ring_t / 0.005) * np.sin(2 * np.pi * freq * ring_t)
                return amplitude * 3.0 * out
            case NoiseSource.RUNNING_WATER:
                # Assumption: running taps fluctuate in level a few times a second,
                # whereas a pressurised leak is a steady hiss.
                flow = self._band_noise(150.0, 1500.0, length)
                rate = self._rng.uniform(1.5, 6.0)
                depth = self._rng.uniform(0.3, 0.8)
                envelope = 1.0 + depth * np.sin(2 * np.pi * rate * t + self._rng.uniform(0, 2 * np.pi))
                return amplitude * flow * envelope
            case _:
                return self._extreme(source, intensity, length)

    def _extreme(self, source: NoiseSource, intensity: float, length: int) -> FloatArray:
        """Loud weather and ground noise. Assumptions, not measured data:

        - thunder is a low rumble (30 to 250 Hz) that rolls in and dies away;
        - lightning nearby is a sharp broadband crack followed by rumble;
        - an earthquake is very low shaking (2 to 15 Hz) with pipes and fittings rattling on top.
        Peaks stay below full scale so they are not mistaken for clipping faults.
        """
        t = np.arange(length) / self._sample_rate_hz
        duration = length / self._sample_rate_hz
        match source:
            case NoiseSource.THUNDERSTORM:
                rumble = self._band_noise(30.0, 250.0, length)
                peak_at = self._rng.uniform(0.2, 0.6) * duration
                envelope = np.exp(-(((t - peak_at) / (0.25 * duration)) ** 2))
                rain = 0.15 * self._band_noise(1000.0, 3500.0, length)
                out = rumble * (0.3 + envelope) + rain
            case NoiseSource.LIGHTNING:
                strike = int(self._rng.uniform(0.1, 0.5) * length)
                crack = np.zeros(length)
                tail = np.arange(length - strike) / self._sample_rate_hz
                crack[strike:] = self._band_noise(200.0, 3800.0, length - strike) * np.exp(-tail / 0.01)
                rumble = self._band_noise(30.0, 200.0, length) * np.where(t >= strike / self._sample_rate_hz, 0.5, 0.05)
                out = 3.0 * crack + rumble
            case _:
                shake = self._band_noise(2.0, 15.0, length)
                rattle = self._band_noise(150.0, 1500.0, length) * (0.3 + np.abs(shake) / 3.0)
                out = shake + 0.4 * rattle
        peak = 0.3 + 0.5 * intensity
        return np.asarray(out / (float(np.max(np.abs(out))) + 1e-12) * peak, dtype=np.float64)

    def _apply_fault(self, samples: FloatArray, fault: FaultKind) -> FloatArray:
        """What a broken sensor sends instead: a flat line, detached-sensor noise, or the signal with spikes."""
        match fault:
            case FaultKind.FLAT_LINE:
                return np.full_like(samples, self._rng.uniform(-0.01, 0.01))
            case FaultKind.DETACHED:
                return self._rng.normal(0.0, self.DETACHED_NOISE_STD, samples.size)
            case FaultKind.SPIKES:
                spiked = samples.copy()
                positions = self._rng.choice(samples.size, size=int(self._rng.integers(5, 20)), replace=False)
                spiked[positions] = self._rng.choice([-1.0, 1.0], size=positions.size) * self.FULL_SCALE
                return spiked
