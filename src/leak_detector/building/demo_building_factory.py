from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.building_layout import BuildingLayout
from leak_detector.domain.default_tap_placer import DefaultTapPlacer
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.pipe_spec import PipeSpec
from leak_detector.domain.sensor_kind import SensorKind
from leak_detector.domain.sensor_spec import SensorSpec


class DemoBuildingFactory:
    """Generates a residential block: pumps in a pump room feeding one or more risers, with branches on each floor.

    One riser and one pump give the original layout (pump PUMP, riser L1-R ... with west and two east
    branches). Several risers become wings A, B, C side by side, fed from a pump header (HDR); extra pumps
    sit beside the duty pump on standby, as in a duty/standby pair.
    """

    _RISER_X = 420.0
    _TOP_Y = 80.0
    _STOREY_DY = 120.0
    _WING_DX = 460.0
    _FIRST_WING_X = 290.0
    _PUMP_DY = 80.0
    _HEADER_M = 6.0
    _PUMP_PIPE_M = 2.0

    def create(self, parameters: LayoutParameters | None = None) -> PipeNetwork:
        """A ready-to-use network for the generated building."""
        return PipeNetwork.from_layout(self.create_layout(parameters))

    def create_layout(self, parameters: LayoutParameters | None = None) -> BuildingLayout:
        """Generate a riser-and-branches block (with pumps and taps) from the parameters, or the default building."""
        p = parameters or LayoutParameters()
        if p.risers == 1:
            sensors, pipes = self._single_riser(p)
        else:
            sensors, pipes = self._wings(p)
        pipes = [
            pipe.model_copy(update={"material": p.riser_material if self._is_riser(pipe) else p.branch_material})
            for pipe in pipes
        ]
        taps = DefaultTapPlacer().place(sensors, pipes)
        return BuildingLayout(name=self._name(p), sensors=sensors, pipes=pipes, taps=taps)

    @staticmethod
    def _name(p: LayoutParameters) -> str:
        """Human-readable building name, e.g. "4-storey block, 2 risers"."""
        risers = "" if p.risers == 1 else f", {p.risers} risers"
        pumps = "" if p.pumps == 1 else f", {p.pumps} pumps"
        return f"{p.floors}-storey block{risers}{pumps}"

    @staticmethod
    def _is_riser(pipe: PipeSpec) -> bool:
        """True for vertical supply pipes (risers, pump connections, headers), which get the riser material."""
        return "RISER" in pipe.pipe_id or "PUMP" in pipe.pipe_id or "HDR" in pipe.pipe_id

    def _single_riser(self, p: LayoutParameters) -> tuple[list[SensorSpec], list[PipeSpec]]:
        """Sensors and pipes for a block with one riser fed straight from the pump room."""
        base_y = self._TOP_Y + p.floors * self._STOREY_DY
        sensors = [SensorSpec(sensor_id="PUMP", label="Pump room", x=self._RISER_X, y=base_y, kind=SensorKind.PUMP)]
        pipes: list[PipeSpec] = []
        for n in range(2, p.pumps + 1):
            sensors.append(self._pump(f"PUMP-{n}", f"Standby pump {n}", self._RISER_X + 70.0 * (n - 1), base_y))
            pipes.append(self._pipe(f"P-PUMP-{n}", f"Standby pump {n} connection", ("PUMP", f"PUMP-{n}"), 2.0))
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
        return sensors, pipes

    def _wings(self, p: LayoutParameters) -> tuple[list[SensorSpec], list[PipeSpec]]:
        """Sensors and pipes for a block with several risers (wings) fed from a shared pump header."""
        base_y = self._TOP_Y + p.floors * self._STOREY_DY
        wing_xs = [self._FIRST_WING_X + i * self._WING_DX for i in range(p.risers)]
        header_x = (wing_xs[0] + wing_xs[-1]) / 2
        sensors = [SensorSpec(sensor_id="HDR", label="Pump header", x=header_x, y=base_y)]
        pipes: list[PipeSpec] = []
        pump_y = base_y + self._PUMP_DY
        for n in range(1, p.pumps + 1):
            x = header_x + (n - (p.pumps + 1) / 2) * 90.0
            label = "Duty pump 1" if n == 1 else f"Standby pump {n}"
            sensors.append(self._pump(f"PUMP-{n}", label, x, pump_y, standby=n > 1))
            pipes.append(self._pipe(f"P-PUMP-{n}", f"Pump {n} to header", (f"PUMP-{n}", "HDR"), self._PUMP_PIPE_M))
        for i, x in enumerate(wing_xs):
            wing = "ABC"[i]
            base = f"BASE-{wing}"
            sensors.append(SensorSpec(sensor_id=base, label=f"Riser {wing} base", x=x, y=base_y))
            pipes.append(self._pipe(f"P-HDR-{wing}", f"Header to riser {wing}", ("HDR", base), self._HEADER_M))
            below = base
            for floor in range(1, p.floors + 1):
                y = base_y - floor * self._STOREY_DY
                riser, west, east = f"L{floor}-{wing}", f"L{floor}-{wing}W", f"L{floor}-{wing}E"
                sensors += [
                    SensorSpec(sensor_id=riser, label=f"Level {floor} riser {wing}", x=x, y=y),
                    SensorSpec(sensor_id=west, label=f"Level {floor} {wing} west", x=x - 190.0, y=y),
                    SensorSpec(sensor_id=east, label=f"Level {floor} {wing} east", x=x + 170.0, y=y),
                ]
                pipes += [
                    self._pipe(
                        f"P-RISER-{wing}{floor}", f"Riser {wing}, below level {floor}", (below, riser), p.storey_m
                    ),
                    self._pipe(
                        f"P-L{floor}-{wing}W", f"Level {floor} {wing} west branch", (riser, west), p.west_branch_m
                    ),
                    self._pipe(
                        f"P-L{floor}-{wing}E", f"Level {floor} {wing} east branch", (riser, east), p.east_inner_m
                    ),
                ]
                below = riser
        return sensors, pipes

    @staticmethod
    def _pump(sensor_id: str, label: str, x: float, y: float, *, standby: bool = True) -> SensorSpec:
        """A pump node, on standby unless told otherwise."""
        return SensorSpec(sensor_id=sensor_id, label=label, x=x, y=y, kind=SensorKind.PUMP, standby=standby)

    @staticmethod
    def _pipe(pipe_id: str, label: str, ends: tuple[str, str], length_m: float) -> PipeSpec:
        """A pipe spec joining two sensors."""
        return PipeSpec(pipe_id=pipe_id, label=label, start_sensor_id=ends[0], end_sensor_id=ends[1], length_m=length_m)
