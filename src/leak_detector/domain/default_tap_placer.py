from collections.abc import Sequence

from leak_detector.domain.pipe_spec import PipeSpec
from leak_detector.domain.sensor_spec import SensorSpec
from leak_detector.domain.tap_spec import TapSpec


class DefaultTapPlacer:
    """Puts two taps on every horizontal (branch) pipe, a third and two thirds of the way along.

    Used for generated buildings and for layouts saved before taps could be edited.
    """

    FRACTIONS = (1 / 3, 2 / 3)

    def place(self, sensors: Sequence[SensorSpec], pipes: Sequence[PipeSpec]) -> list[TapSpec]:
        at = {s.sensor_id: s for s in sensors}
        taps: list[TapSpec] = []
        taken: set[str] = set()
        for pipe in pipes:
            a, b = at.get(pipe.start_sensor_id), at.get(pipe.end_sensor_id)
            if a is None or b is None or abs(a.x - b.x) < abs(a.y - b.y):
                continue  # risers and other vertical pipes have no taps
            for number, fraction in enumerate(self.FRACTIONS, start=1):
                tap_id = self._unique(f"T-{pipe.pipe_id.removeprefix('P-')}-{number}"[:24], taken)
                taps.append(
                    TapSpec(
                        tap_id=tap_id,
                        label=f"{pipe.label} tap {number}"[:60],
                        pipe_id=pipe.pipe_id,
                        position_fraction=round(fraction, 3),
                    )
                )
        return taps

    @staticmethod
    def _unique(tap_id: str, taken: set[str]) -> str:
        candidate, n = tap_id, 2
        while candidate in taken:
            suffix = f"-{n}"
            candidate = tap_id[: 24 - len(suffix)] + suffix
            n += 1
        taken.add(candidate)
        return candidate
