from pydantic import BaseModel, ConfigDict

from leak_detector.service.active_leak import ActiveLeak


class LeakLedgerView(BaseModel):
    """Active leaks and the running cost of the water they have lost."""

    model_config = ConfigDict(frozen=True)

    active: list[ActiveLeak]
    leak_flow_lpm: float
    water_lost_l: float
    cost_sgd: float
    demo_minutes_per_second: float
    price_sgd_per_m3: float
    leak_counts: dict[str, int] = {}
    """How many simulated leaks each pipe has had (repaired ones included), for the history heatmap."""
