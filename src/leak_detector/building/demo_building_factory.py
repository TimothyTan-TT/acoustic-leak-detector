from leak_detector.domain.pipe import Pipe
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.sensor import Sensor


class DemoBuildingFactory:
    """Builds a small residential block: a vertical riser with east and west branches per floor.

    Pipe lengths are plausible guesses for a demo, not taken from a real building.
    """

    FLOORS = 4
    RISER_STOREY_M = 12.0
    WEST_BRANCH_M = 15.0
    EAST_BRANCH_M = (18.0, 22.0)

    # Schematic drawing grid (SVG user units).
    _RISER_X = 420.0
    _BASE_Y = 560.0
    _STOREY_DY = 120.0

    def create(self) -> PipeNetwork:
        sensors: list[Sensor] = [Sensor("PUMP", "Pump room", self._RISER_X, self._BASE_Y)]
        pipes: list[Pipe] = []
        below = "PUMP"
        for floor in range(1, self.FLOORS + 1):
            y = self._BASE_Y - floor * self._STOREY_DY
            riser = f"L{floor}-R"
            west = f"L{floor}-W"
            east_1 = f"L{floor}-E1"
            east_2 = f"L{floor}-E2"
            sensors += [
                Sensor(riser, f"Level {floor} riser", self._RISER_X, y),
                Sensor(west, f"Level {floor} west", self._RISER_X - 300.0, y),
                Sensor(east_1, f"Level {floor} east 1", self._RISER_X + 220.0, y),
                Sensor(east_2, f"Level {floor} east 2", self._RISER_X + 470.0, y),
            ]
            pipes += [
                Pipe(f"P-RISER-{floor}", f"Riser, below level {floor}", below, riser, self.RISER_STOREY_M),
                Pipe(f"P-L{floor}-W", f"Level {floor} west branch", riser, west, self.WEST_BRANCH_M),
                Pipe(f"P-L{floor}-E1", f"Level {floor} east branch (inner)", riser, east_1, self.EAST_BRANCH_M[0]),
                Pipe(f"P-L{floor}-E2", f"Level {floor} east branch (outer)", east_1, east_2, self.EAST_BRANCH_M[1]),
            ]
            below = riser
        return PipeNetwork(sensors, pipes)
