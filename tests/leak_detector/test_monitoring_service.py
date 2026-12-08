import pytest

from leak_detector.building.demo_building_factory import DemoBuildingFactory
from leak_detector.building.layout_parameters import LayoutParameters
from leak_detector.domain.sensor_status import SensorStatus
from leak_detector.service.monitoring_service import MonitoringService
from leak_detector.service.unknown_event_error import UnknownEventError
from leak_detector.simulation.event_type import EventType
from leak_detector.simulation.fault_kind import FaultKind
from leak_detector.simulation.simulation_request import SimulationRequest
from tests.leak_detector.fake_analysis_gateway import FakeAnalysisGateway


def test_leak_is_analysed_and_scored(service: MonitoringService) -> None:
    outcome = service.simulate(
        SimulationRequest(event_type=EventType.LEAK, pipe_id="P-L2-E1", position_fraction=0.2, intensity=0.7)
    )
    assert outcome.analysis is not None
    assert outcome.analysis.is_leak
    assert outcome.listening_sensor_ids == ["L2-R", "L2-E1"]
    assert outcome.analysis.primary_sensor_id == "L2-R"
    assert outcome.location_error_m == pytest.approx(0.5)
    assert service.history()[0] == outcome


def test_faults_mark_the_sensor(service: MonitoringService) -> None:
    service.simulate(
        SimulationRequest(
            event_type=EventType.SENSOR_FAULT, pipe_id="P-L1-W", faulty_sensor_id="L1-W", fault_kind=FaultKind.FLAT_LINE
        )
    )
    assert service.network.status("L1-W") is SensorStatus.FAULT


def test_fault_on_a_sensor_off_the_run_is_rejected(service: MonitoringService) -> None:
    with pytest.raises(ValueError, match="does not listen"):
        service.simulate(SimulationRequest(pipe_id="P-L1-W", faulty_sensor_id="PUMP", fault_kind=FaultKind.SPIKES))


def test_unheard_event_when_no_sensors_bracket_it(service: MonitoringService) -> None:
    service.set_sensor_status("L4-W", SensorStatus.OFFLINE)
    outcome = service.simulate(SimulationRequest(event_type=EventType.LEAK, pipe_id="P-L4-W"))
    assert outcome.analysis is None
    assert outcome.note is not None
    assert service.summarise(outcome.event_id).source == "system"


def test_summary_is_cached(service: MonitoringService, gateway: FakeAnalysisGateway) -> None:
    outcome = service.simulate(SimulationRequest(event_type=EventType.FAN))
    first = service.summarise(outcome.event_id)
    second = service.summarise(outcome.event_id)
    assert first == second
    assert gateway.summary_calls == 1


def test_unknown_event_summary(service: MonitoringService) -> None:
    with pytest.raises(UnknownEventError):
        service.summarise("missing")


def test_history_is_bounded(service: MonitoringService) -> None:
    for _ in range(MonitoringService.HISTORY_SIZE + 5):
        service.simulate(SimulationRequest(event_type=EventType.TAPPING))
    assert len(service.history()) == MonitoringService.HISTORY_SIZE


def test_replacing_the_layout_keeps_matching_statuses(service: MonitoringService) -> None:
    service.set_sensor_status("L1-W", SensorStatus.OFFLINE)
    layout = DemoBuildingFactory().create_layout(LayoutParameters(risers=1, pumps=1, floors=2))
    service.replace_layout(layout)
    assert service.layout().sensors == layout.sensors
    assert service.network.status("L1-W") is SensorStatus.OFFLINE
    outcome = service.simulate(SimulationRequest(event_type=EventType.LEAK, pipe_id="P-L2-E2"))
    assert outcome.analysis is not None
    with pytest.raises(KeyError):
        service.simulate(SimulationRequest(pipe_id="P-L4-E2"))
