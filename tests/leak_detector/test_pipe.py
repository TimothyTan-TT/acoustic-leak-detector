import pytest

from leak_detector.domain.pipe import Pipe


def test_other_end_and_offsets() -> None:
    pipe = Pipe("P", "pipe", "A", "B", 10.0)
    assert pipe.other_end("A") == "B"
    assert pipe.other_end("B") == "A"
    assert pipe.offset_from("A", 3.0) == 3.0
    assert pipe.offset_from("B", 3.0) == 7.0


@pytest.mark.parametrize(("start", "end", "length"), [("A", "B", 0.0), ("A", "A", 5.0)])
def test_rejects_invalid_pipes(start: str, end: str, length: float) -> None:
    with pytest.raises(ValueError, match="Pipe P"):
        Pipe("P", "pipe", start, end, length)


def test_unknown_sensor_is_rejected() -> None:
    pipe = Pipe("P", "pipe", "A", "B", 10.0)
    with pytest.raises(ValueError, match="not on pipe"):
        pipe.other_end("C")
    with pytest.raises(ValueError, match="not on pipe"):
        pipe.offset_from("C", 1.0)
