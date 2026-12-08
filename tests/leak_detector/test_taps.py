import random
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from leak_detector.api.app_factory import AppFactory
from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.building_layout import BuildingLayout
from leak_detector.domain.pipe_network import PipeNetwork
from leak_detector.domain.tap_spec import TapSpec
from leak_detector.domain.tap_state import TapState
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.telemetry.telemetry_simulator import TelemetrySimulator

SINGLE_RISER = LayoutParameters(risers=1, pumps=1)  # the original 17-sensor block these tests were written for


@pytest.fixture
def client(service: MonitoringService) -> TestClient:
    return TestClient(AppFactory(service).create())


def _layout_without_taps() -> dict[str, object]:
    layout = DemoBuildingFactory().create_layout(SINGLE_RISER).model_dump()
    del layout["taps"]
    return layout


def test_generated_building_has_two_taps_per_branch() -> None:
    layout = DemoBuildingFactory().create_layout(SINGLE_RISER)
    assert layout.taps is not None
    assert len(layout.taps) == 4 * 3 * 2  # four floors, three branch pipes, two taps each
    assert all("RISER" not in t.pipe_id for t in layout.taps)
    assert len({t.tap_id for t in layout.taps}) == len(layout.taps)


def test_older_layouts_get_default_taps() -> None:
    layout = BuildingLayout.model_validate(_layout_without_taps())
    assert layout.taps is None
    network = PipeNetwork.from_layout(layout)
    assert len(network.taps) == 24
    assert network.to_layout(layout.name).taps is not None


def test_tap_validation() -> None:
    data = _layout_without_taps()
    tap = {"tap_id": "T1", "label": "Sink", "pipe_id": "P-L1-W", "position_fraction": 0.5}
    BuildingLayout.model_validate({**data, "taps": [tap]})
    with pytest.raises(ValidationError, match="Tap ids must be unique"):
        BuildingLayout.model_validate({**data, "taps": [tap, tap]})
    with pytest.raises(ValidationError, match="unknown pipe"):
        BuildingLayout.model_validate({**data, "taps": [{**tap, "pipe_id": "nope"}]})
    with pytest.raises(ValidationError):
        TapSpec.model_validate({**tap, "position_fraction": 1.5})


def test_tap_state_survives_edit_and_unknown_tap_is_rejected() -> None:
    network = DemoBuildingFactory().create(SINGLE_RISER)
    tap_id = network.taps[0].tap_id
    network.set_tap_state(tap_id, TapState.ON)
    edited = PipeNetwork.from_layout(network.to_layout("x"))
    edited.copy_statuses_from(network)
    assert edited.tap_state(tap_id) is TapState.ON
    with pytest.raises(KeyError):
        network.set_tap_state("missing", TapState.OFF)


def test_manual_taps_drive_metered_flow() -> None:
    network = DemoBuildingFactory().create(SINGLE_RISER)
    for tap in network.taps:
        network.set_tap_state(tap.tap_id, TapState.OFF)
    network.set_tap_state(network.taps[0].tap_id, TapState.ON)
    network.set_tap_state(network.taps[1].tap_id, TapState.ON)
    clock_now = datetime(2026, 1, 1, tzinfo=UTC)
    simulator = TelemetrySimulator(random.Random(1), lambda: clock_now)
    simulator.snapshot(network, [])
    clock_now = clock_now.replace(second=5)
    view = simulator.snapshot(network, [])
    assert view.tap_lpm == TelemetrySimulator.TAP_LPM
    assert [s.metered_lpm for s in view.flow[-5:]] == [12.0] * 5


def test_tap_api(client: TestClient) -> None:
    taps = client.get("/api/network").json()["taps"]
    assert taps
    assert {t["state"] for t in taps} == {"auto"}
    tap_id = taps[0]["tap_id"]
    updated = client.put(f"/api/taps/{tap_id}/state", json={"state": "on"}).json()
    assert next(t for t in updated["taps"] if t["tap_id"] == tap_id)["state"] == "on"
    assert client.put("/api/taps/missing/state", json={"state": "on"}).status_code == 404
    assert client.put(f"/api/taps/{tap_id}/state", json={"state": "maybe"}).status_code == 422
