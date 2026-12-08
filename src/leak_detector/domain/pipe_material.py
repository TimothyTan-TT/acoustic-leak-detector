from enum import StrEnum


class PipeMaterial(StrEnum):
    """Pipe material: sound fades along plastic pipe about three times faster than along copper."""

    COPPER = "copper"
    UPVC = "upvc"

    @property
    def attenuation_per_m(self) -> float:
        """Amplitude decay per metre (simplified model; values are demo assumptions)."""
        return 0.03 if self is PipeMaterial.COPPER else 0.09
