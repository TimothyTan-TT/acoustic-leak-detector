import pytest
from pydantic import ValidationError

from leak_analysis.domain.labelled_recording import LabelledRecording
from leak_analysis.domain.leak_kind import LeakKind
from leak_analysis.domain.noise_source import NoiseSource

BASE = {"recording_id": "0" * 32, "sample_rate_hz": 8000, "duration_s": 2.0}


def test_valid_labels() -> None:
    assert LabelledRecording(label=LeakKind.SMALL_LEAK, intensity=0.2, **BASE).intensity == 0.2
    noise = LabelledRecording(label=LeakKind.BACKGROUND_NOISE, noise_source=NoiseSource.FAN, **BASE)
    assert noise.noise_source is NoiseSource.FAN


@pytest.mark.parametrize(
    "fields",
    [
        {"label": LeakKind.SMALL_LEAK, "intensity": 0.8},
        {"label": LeakKind.LARGE_LEAK, "intensity": 0.3},
        {"label": LeakKind.NO_LEAK, "intensity": 0.3},
        {"label": LeakKind.NO_LEAK, "noise_source": NoiseSource.FAN},
        {"label": LeakKind.NO_LEAK, "recording_id": "../etc/passwd"},
    ],
)
def test_rejects_inconsistent_labels(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        LabelledRecording.model_validate(BASE | fields)


def test_default_intensity_fits_label() -> None:
    for kind in LeakKind:
        LabelledRecording(label=kind, intensity=LabelledRecording.default_intensity(kind), **BASE)
