"""Key price levels. The engines hand `prior_day` CLOSED daily bars only
(`market/candles.closed` drops the forming bar), so yesterday is the LAST bar."""
from backend.src.services.exchange.types import Candle
from backend.src.services.market import levels

DAY = 86_400_000


def _day(i, high, low):
    return Candle(1_795_000_000_000 + i * DAY, (high + low) / 2, high, low, (high + low) / 2, 1e6)


def test_prior_day_is_the_last_closed_daily_bar():
    daily = [_day(0, 61_000.0, 59_000.0), _day(1, 62_500.0, 60_100.0), _day(2, 63_200.0, 61_400.0)]
    assert levels.prior_day(daily) == (63_200.0, 61_400.0)


def test_prior_day_with_a_single_closed_bar_is_that_bar():
    assert levels.prior_day([_day(0, 2.95, 2.81)]) == (2.95, 2.81)


def test_prior_day_without_daily_bars_is_none():
    assert levels.prior_day([]) is None
