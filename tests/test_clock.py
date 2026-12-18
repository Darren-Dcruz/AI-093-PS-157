import pytest

from scheduler.clock import SimClock


def test_advance_increments_and_returns_current_tick():
    clock = SimClock(59)
    assert clock.advance() == 60
    assert clock.now == 60


@pytest.mark.parametrize(
    "minutes, formatted",
    [(0, "00:00"), (390, "06:30"), (1439, "23:59"), (1445, "24:05")],
)
def test_format_allows_post_midnight_ticks(minutes, formatted):
    assert SimClock.fmt(minutes) == formatted


@pytest.mark.parametrize(
    "text, minutes",
    [("00:00", 0), ("06:30", 390), ("23:59", 1439)],
)
def test_parse_valid_time(text, minutes):
    assert SimClock.parse(text) == minutes


@pytest.mark.parametrize("text", ["24:00", "6:30", "06:60", ""])
def test_parse_rejects_invalid_time(text):
    with pytest.raises(ValueError):
        SimClock.parse(text)
