"""Builds WAV files in memory for tests."""

import io

import numpy as np
from numpy.typing import NDArray
from scipy.io import wavfile

from leak_analysis.domain.scenario_spec import ScenarioSpec
from leak_analysis.domain.sensor_placement import SensorPlacement
from leak_analysis.simulation.waveform_synthesizer import WaveformSynthesizer


def encode(samples: NDArray[np.generic], rate: int) -> bytes:
    buffer = io.BytesIO()
    wavfile.write(buffer, rate, samples)
    return buffer.getvalue()


def simulated_wav(spec: ScenarioSpec, seed: int = 0, duration_s: float = 3.0) -> bytes:
    """The nearest sensor's signal for ``spec``, as 16-bit mono at 8 kHz."""
    synth = WaveformSynthesizer(seed=seed, duration_s=duration_s)
    sensors = [SensorPlacement(sensor_id="A", position_m=0.0), SensorPlacement(sensor_id="B", position_m=20.0)]
    samples = np.asarray(synth.synthesize(spec, sensors, "e", "p").readings[0].samples)
    return encode(np.round(samples * 32767).astype(np.int16), 8000)
