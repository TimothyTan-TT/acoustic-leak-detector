import re
from collections.abc import Sequence

from leak_detector.domain.pipe_spec import PipeSpec
from leak_detector.domain.sensor_spec import SensorSpec
from leak_detector.domain.tap_spec import TapSpec


class DefaultTapPlacer:
    """Puts two taps on every horizontal (branch) pipe, a third and two thirds of the way along.

    Each tap is a household unit, named like an HDB unit number: ``Unit #03-02`` is the second unit
    from the west on level 3. Used for generated buildings and for layouts saved before taps could be edited.
    """

    FRACTIONS = (1 / 3, 2 / 3)

    def place(self, sensors: Sequence[SensorSpec], pipes: Sequence[PipeSpec]) -> list[TapSpec]:
        """Two taps per horizontal branch, named after floor and unit, for layouts saved before taps existed."""
        at = {s.sensor_id: s for s in sensors}
        placed: list[tuple[str, str, float, float, float]] = []  # tap id, pipe id, fraction, x, y
        floor_of: dict[str, int] = {}
        taken: set[str] = set()
        named_floors = any(re.match(r"L\d+-", s.sensor_id) for s in sensors)
        for pipe in pipes:
            a, b = at.get(pipe.start_sensor_id), at.get(pipe.end_sensor_id)
            if a is None or b is None or abs(a.x - b.x) < abs(a.y - b.y):
                continue  # risers and other vertical pipes have no taps
            match = re.match(r"L(\d+)-", a.sensor_id) or re.match(r"L(\d+)-", b.sensor_id)
            if named_floors and not match:
                continue  # pump-room header and other plant pipes serve no units
            for number, fraction in enumerate(self.FRACTIONS, start=1):
                tap_id = self._unique(f"T-{pipe.pipe_id.removeprefix('P-')}-{number}"[:24], taken)
                placed.append((tap_id, pipe.pipe_id, fraction, a.x + (b.x - a.x) * fraction, a.y))
                if match:
                    floor_of[tap_id] = int(match.group(1))
        rows = sorted({round(y) for *_, y in placed}, reverse=True)  # unnamed floors count up from the bottom row
        labels: dict[str, str] = {}
        by_floor: dict[int, list[tuple[float, str]]] = {}
        for tap_id, _, _, x, y in placed:
            by_floor.setdefault(floor_of.get(tap_id, rows.index(round(y)) + 1), []).append((x, tap_id))
        for floor, units in by_floor.items():
            for n, (_, tap_id) in enumerate(sorted(units), start=1):
                labels[tap_id] = f"Unit #{floor:02d}-{n:02d}"
        return [
            TapSpec(tap_id=tap_id, label=labels[tap_id], pipe_id=pipe_id, position_fraction=round(fraction, 3))
            for tap_id, pipe_id, fraction, _, _ in placed
        ]

    @staticmethod
    def _unique(tap_id: str, taken: set[str]) -> str:
        """A tap id not already taken (adds -2, -3 ... within the 24-character limit) and reserve it."""
        candidate, n = tap_id, 2
        while candidate in taken:
            suffix = f"-{n}"
            candidate = tap_id[: 24 - len(suffix)] + suffix
            n += 1
        taken.add(candidate)
        return candidate
