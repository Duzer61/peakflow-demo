"""Границы одиночного Range без доступа к реальным файлам/сети."""

import pytest

from peakflow.reports.download import Unsatisfied, byte_range


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, (0, 99)),
        ("bytes=0-0", (0, 0)),
        ("bytes=90-", (90, 99)),
        ("bytes=-10", (90, 99)),
        ("bytes=0-1000", (0, 99)),
        ("bytes=-200", (0, 99)),
    ],
)
def test_single_range(value: str | None, expected: tuple[int, int]) -> None:
    assert byte_range(value, 100) == expected


@pytest.mark.parametrize(
    "value",
    [
        "bytes=100-",
        "bytes=50-20",
        "bytes=0-1,4-5",
        "items=0-1",
        "bytes=-0",
        "bytes=-",
        "bytes=+1-2",
        "bytes=１-2",
        "bytes=0- 2",
        "bytes=0-1-2",
    ],
)
def test_invalid_range(value: str) -> None:
    with pytest.raises(Unsatisfied) as error:
        byte_range(value, 100)
    assert error.value.size == 100
