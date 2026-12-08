import pytest
from pydantic import ValidationError

from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.building.layout_store import LayoutStore
from leak_detector.domain.building_layout import BuildingLayout
from leak_detector.domain.pipe_material import PipeMaterial
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.pipe_spec import PipeSpec
from leak_detector.domain.sensor_spec import SensorSpec

SINGLE_RISER = LayoutParameters(risers=1, pumps=1)  # the original 17-sensor block these tests were written for


def sensor(sensor_id: str) -> SensorSpec:
    return SensorSpec(sensor_id=sensor_id, label=sensor_id, x=10, y=10)


def pipe(pipe_id: str, start: str, end: str) -> PipeSpec:
    return PipeSpec(pipe_id=pipe_id, label=pipe_id, start_sensor_id=start, end_sensor_id=end, length_m=5)


def test_generator_follows_parameters() -> None:
    layout = DemoBuildingFactory().create_layout(LayoutParameters(risers=1, pumps=1, floors=2, storey_m=4.0))
    assert len(layout.sensors) == 1 + 2 * 4
    assert len(layout.pipes) == 2 * 4
    riser = next(p for p in layout.pipes if p.pipe_id == "P-RISER-2")
    assert riser.length_m == 4.0


def test_generator_sets_materials_and_old_layouts_default_to_copper() -> None:
    layout = DemoBuildingFactory().create_layout(
        LayoutParameters(risers=1, pumps=1, floors=1, branch_material=PipeMaterial.COPPER)
    )
    assert {p.material for p in layout.pipes} == {PipeMaterial.COPPER}
    default = DemoBuildingFactory().create_layout(SINGLE_RISER)
    assert {p.pipe_id: p.material for p in default.pipes}["P-RISER-1"] is PipeMaterial.COPPER
    assert {p.pipe_id: p.material for p in default.pipes}["P-L1-E2"] is PipeMaterial.UPVC
    saved_before_materials = {"pipe_id": "P", "label": "P", "start_sensor_id": "A", "end_sensor_id": "B", "length_m": 5}
    assert PipeSpec.model_validate(saved_before_materials).material is PipeMaterial.COPPER


def test_layout_round_trips_through_network() -> None:
    layout = DemoBuildingFactory().create_layout(SINGLE_RISER)
    assert PipeNetwork.from_layout(layout).to_layout(layout.name) == layout


@pytest.mark.parametrize(
    ("sensors", "pipes", "message"),
    [
        (["A", "A"], [("P", "A", "A")], "Sensor ids must be unique"),
        (["A", "B"], [("P", "A", "B"), ("P", "B", "A")], "Pipe ids must be unique"),
        (["A", "B"], [("P", "A", "C")], "unknown sensor C"),
        (["A", "B"], [("P", "A", "A")], "two different sensors"),
        (["A", "B"], [("P", "A", "B"), ("Q", "B", "A")], "Two pipes join"),
    ],
)
def test_invalid_layouts_are_rejected(sensors: list[str], pipes: list[tuple[str, str, str]], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        BuildingLayout(sensors=[sensor(s) for s in sensors], pipes=[pipe(*p) for p in pipes])


def test_unsafe_ids_are_rejected() -> None:
    with pytest.raises(ValidationError):
        SensorSpec(sensor_id="<b>", label="x", x=0, y=0)


def test_store_round_trip(tmp_path_factory: pytest.TempPathFactory) -> None:
    path = tmp_path_factory.mktemp("layout") / "layout.json"
    store = LayoutStore(path)
    assert store.load() is None
    layout = DemoBuildingFactory().create_layout(LayoutParameters(risers=1, pumps=1, floors=1))
    store.save(layout)
    assert store.load() == layout
    path.write_text("not json", encoding="utf-8")
    assert store.load() is None
    store.clear()
    assert not path.exists()


def test_disabled_store_does_nothing() -> None:
    store = LayoutStore(None)
    store.save(DemoBuildingFactory().create_layout(SINGLE_RISER))
    store.clear()
    assert store.load() is None
