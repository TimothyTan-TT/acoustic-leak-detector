from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.building_layout import BuildingLayout
from leak_detector.domain.default_tap_placer import DefaultTapPlacer
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.pipe_spec import PipeSpec
from leak_detector.domain.sensor_spec import SensorSpec


class DemoBuildingFactory:
    """Generates a residential block: a vertical riser with west and east branches on each floor."""

    _RISER_X = 420.0
    _TOP_Y = 80.0
    _STOREY_DY = 120.0

    def create(self, parameters: LayoutParameters | None = None) -> PipeNetwork:
        return PipeNetwork.from_layout(self.create_layout(parameters))

    def create_layout(self, parameters: LayoutParameters | None = None) -> BuildingLayout:
        p = parameters or LayoutParameters()
        base_y = self._TOP_Y + p.floors * self._STOREY_DY
        sensors = [SensorSpec(sensor_id="PUMP", label="Pump room", x=self._RISER_X, y=base_y)]
        pipes: list[PipeSpec] = []
        below = "PUMP"
        for floor in range(1, p.floors + 1):
            y = base_y - floor * self._STOREY_DY
            riser, west, east_1, east_2 = (f"L{floor}-R", f"L{floor}-W", f"L{floor}-E1", f"L{floor}-E2")
            sensors += [
                SensorSpec(sensor_id=riser, label=f"Level {floor} riser", x=self._RISER_X, y=y),
                SensorSpec(sensor_id=west, label=f"Level {floor} west", x=self._RISER_X - 300.0, y=y),
                SensorSpec(sensor_id=east_1, label=f"Level {floor} east 1", x=self._RISER_X + 220.0, y=y),
                SensorSpec(sensor_id=east_2, label=f"Level {floor} east 2", x=self._RISER_X + 470.0, y=y),
            ]
            pipes += [
                self._pipe(f"P-RISER-{floor}", f"Riser, below level {floor}", (below, riser), p.storey_m),
                self._pipe(f"P-L{floor}-W", f"Level {floor} west branch", (riser, west), p.west_branch_m),
                self._pipe(f"P-L{floor}-E1", f"Level {floor} east branch (inner)", (riser, east_1), p.east_inner_m),
                self._pipe(f"P-L{floor}-E2", f"Level {floor} east branch (outer)", (east_1, east_2), p.east_outer_m),
            ]
            below = riser
        pipes = [
            pipe.model_copy(update={"material": p.riser_material if "RISER" in pipe.pipe_id else p.branch_material})
            for pipe in pipes
        ]
        taps = DefaultTapPlacer().place(sensors, pipes)
        return BuildingLayout(name=f"{p.floors}-storey block", sensors=sensors, pipes=pipes, taps=taps)

    @staticmethod
    def _pipe(pipe_id: str, label: str, ends: tuple[str, str], length_m: float) -> PipeSpec:
        return PipeSpec(pipe_id=pipe_id, label=label, start_sensor_id=ends[0], end_sensor_id=ends[1], length_m=length_m)
