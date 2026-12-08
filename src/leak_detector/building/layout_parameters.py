from pydantic import BaseModel, ConfigDict, Field

from leak_detector.domain.pipe_material import PipeMaterial


class LayoutParameters(BaseModel):
    """Inputs for generating a riser-and-branches building. Defaults are demo guesses."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    floors: int = Field(default=4, ge=1, le=10)
    risers: int = Field(default=2, ge=1, le=3)
    """Vertical risers, one per wing of the block, each with a west and an east branch per floor."""
    pumps: int = Field(default=2, ge=1, le=3)
    """Booster pumps in the pump room: the first on duty, the rest on standby."""
    storey_m: float = Field(default=12.0, ge=1, le=100)
    west_branch_m: float = Field(default=15.0, ge=1, le=200)
    east_inner_m: float = Field(default=18.0, ge=1, le=200)
    east_outer_m: float = Field(default=22.0, ge=1, le=200)
    riser_material: PipeMaterial = PipeMaterial.COPPER
    branch_material: PipeMaterial = PipeMaterial.UPVC
