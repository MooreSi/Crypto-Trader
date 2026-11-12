"""The scalper: what it fires on, what it costs, and the research-only guard.

Scalp was research-only until 2026-11-12; its live behaviour is in
test_scalp_live.py. The guard that kept it out of trading stays for any future
research engine and is tested here on a research engine built from Scalp's
generator.
"""
import pytest

from backend.src.db import database
from backend.src.services.backtest import catalogue, runner
from backend.src.services.engines import registry, tracker
from backend.src.services.engines.base import Signal
from backend.src.services.engines.service import EngineService
from backend.src.services.exchange.paper_exchange import PAPER_SLIPPAGE, PAPER_TAKER_FEE
from backend.src.services.exchange.types import Candle
from backend.src.services.risk import settings
from backend.src.services.scalp import generator as scalp

STEP = 300_000
T0 = 1_700_000_000_000


def _c(i, o, h, lo, c, v=100.0, t0=T0):
    return Candle(t0 + i * STEP, o, h, lo, c, v)


def _flat(n, wiggle=0.05, pad=0.02, t0=T0, price=100.0):
    out = []
    for i in range(n):
        d = wiggle if i % 2 else -wiggle
        out.append(_c(i, price, price + wiggle + pad, price - wiggle - pad, price + d, t0=t0))
    return out


def _long_flush(n=80, vol=1000.0, t0=T0):
    """Bars of about 0.14 range, then a heavy bar sweeping the lows and closing back up."""
    return _flat(n, t0=t0) + [_c(n, 99.85, 100.0, 99.4, 99.96, vol, t0=t0)]


# ── the generator ────────────────────────────────────────────────────────────

def test_fades_a_heavy_flush_that_sweeps_the_lows_and_closes_back_up():
    setups = scalp.generate(_long_flush(), [])
    assert len(setups) == 1
    s = setups[0]
    assert s.direction == "long" and s.entry == 99.96
    assert s.stop < 99.4                                    # beyond the flush's extreme
    assert set(s.extra) == set(scalp.EXTRA_FEATURES)


def test_fades_a_heavy_spike_that_sweeps_the_highs_and_closes_back_down():
    bars = _flat(80) + [_c(80, 100.15, 100.6, 100.0, 100.04, 1000.0)]
    setups = scalp.generate(bars, [])
    assert len(setups) == 1 and setups[0].direction == "short"
    assert setups[0].stop > 100.6


def test_quiet_without_heavy_volume():
    assert scalp.generate(_long_flush(vol=100.0), []) == []


def test_quiet_when_the_bar_is_not_a_flush():
    bars = _flat(80) + [_c(80, 99.95, 100.0, 99.92, 99.99, 1000.0)]
    assert scalp.generate(bars, []) == []


def test_quiet_when_no_recent_extreme_was_swept():
    bars = _flat(80)
    bars[75] = _c(75, 100.0, 100.07, 99.0, 100.05)          # a lower low inside the lookback
    bars.append(_c(80, 99.85, 100.0, 99.4, 99.96, 1000.0))
    assert scalp.generate(bars, []) == []


def test_quiet_when_the_flush_closes_at_its_extreme():
    bars = _flat(80) + [_c(80, 99.95, 100.0, 99.4, 99.45, 1000.0)]
    assert scalp.generate(bars, []) == []


def test_quiet_when_the_stop_is_too_tight_to_pay_for_its_costs():
    bars = _flat(80, wiggle=0.02, pad=0.01) + [_c(80, 99.95, 100.0, 99.8, 99.98, 1000.0)]
    assert scalp.generate(bars, []) == []


def test_quiet_when_the_stop_is_too_wide_to_be_a_scalp():
    bars = _flat(80, wiggle=0.5, pad=0.2) + [_c(80, 99.0, 100.0, 94.0, 99.8, 1000.0)]
    assert scalp.generate(bars, []) == []


# ── the research thresholds: 1.25 ATR, volume z 0.5, wick 0.3, 10-bar sweep ──

def _wide_flat():
    """Bars of 0.5 range, so a 1.3 ATR flush still clears the 0.4% stop floor."""
    return _flat(80, wiggle=0.2, pad=0.05)


def test_fires_on_a_flush_of_1_3_atr():
    setups = scalp.generate(_wide_flat() + [_c(80, 99.9, 100.05, 99.4, 99.9, 1000.0)], [])
    assert len(setups) == 1
    assert 1.25 <= setups[0].extra["sc_range_atr"] < 2.0


def test_quiet_on_a_flush_of_1_2_atr():
    assert scalp.generate(_wide_flat() + [_c(80, 99.9, 100.05, 99.45, 99.9, 1000.0)], []) == []


def _alternating_volume(last_volume):
    bars = [Candle(b.t, b.open, b.high, b.low, b.close, 100.0 if i % 2 else 120.0)
            for i, b in enumerate(_flat(80))]
    return bars + [_c(80, 99.85, 100.0, 99.4, 99.96, last_volume)]


def test_fires_on_volume_z_between_half_and_two():
    setups = scalp.generate(_alternating_volume(130.0), [])
    assert len(setups) == 1
    assert 0.5 <= setups[0].extra["sc_vol_z"] < 2.0


def test_quiet_on_volume_z_under_half():
    assert scalp.generate(_alternating_volume(112.0), []) == []


def test_fires_on_a_wick_of_a_third_of_the_range():
    setups = scalp.generate(_flat(80) + [_c(80, 99.6, 100.0, 99.4, 99.96, 1000.0)], [])
    assert len(setups) == 1
    assert 0.3 <= setups[0].extra["sc_wick"] < 0.5


def test_quiet_on_a_wick_of_a_quarter_of_the_range():
    assert scalp.generate(_flat(80) + [_c(80, 99.55, 100.0, 99.4, 99.96, 1000.0)], []) == []


def test_a_lower_low_older_than_ten_bars_does_not_block_the_sweep():
    bars = _flat(80)
    bars[65] = _c(65, 100.0, 100.07, 99.0, 100.05)          # 15 bars back: outside the lookback
    bars.append(_c(80, 99.85, 100.0, 99.4, 99.96, 1000.0))
    assert len(scalp.generate(bars, [])) == 1


def test_atr_is_measured_on_the_bars_before_the_flush():
    s = scalp.generate(_long_flush(), [])[0]
    assert s.extra["sc_range_atr"] == pytest.approx(0.6 / 0.14, rel=0.1)


# ── the research-only guard ──────────────────────────────────────────────────

@pytest.fixture
def research(fake_exchange, fixed_clock, monkeypatch, tmp_path):
    from backend.src import config
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setattr(config, "db_path", lambda name: tmp_path / name)
    end = int(fixed_clock.now() * 1000) // STEP * STEP
    bars = _long_flush(t0=end - 81 * STEP)
    fake_exchange.candle_rows[("ETH", "5m")] = bars
    fake_exchange.mid["ETH"] = bars[-1].close
    fake_exchange.market_list = [m for m in fake_exchange.market_list if m.coin == "ETH"]
    registry.close()
    yield registry
    registry.close()


@pytest.fixture
def research_engine(research, tmp_path):
    store, model = research._parts("scalp", scalp)
    return EngineService("scalp", "5m", scalp.generate, scalp.EXTRA_FEATURES, store, model,
                         fee_rate=scalp.COST_RATE, max_bars=scalp.MAX_HOLD_BARS,
                         research_only=True)


def test_there_are_no_research_engines_now_and_every_engine_is_tradable(research):
    assert research.research() == {}
    assert all(not e.research_only for e in research.get().values())


def test_a_research_engine_cycle_stores_the_signal_and_places_nothing(research_engine, fake_exchange):
    assert research_engine.cycle(fake_exchange)["signals"] == 1
    assert research_engine.store.recent(1)[0]["live_status"] is None
    assert not [c for c in fake_exchange.calls if c[0] in ("market", "trigger")]


def test_a_forced_live_setting_with_trading_on_still_places_nothing(research_engine, fake_exchange):
    settings.update({"trading_enabled": True})
    database.set_app_config("engine_live:scalp", "1")
    assert research_engine.live() is False
    assert research_engine.cycle(fake_exchange)["signals"] == 1
    assert research_engine.store.recent(1)[0]["live_status"] is None
    assert not [c for c in fake_exchange.calls if c[0] in ("market", "trigger")]


def test_set_live_refuses_a_research_engine_and_stores_nothing(research_engine):
    with pytest.raises(ValueError):
        research_engine.set_live(True)
    assert database.get_app_config("engine_live:scalp") is None


# ── what it costs ────────────────────────────────────────────────────────────

def test_the_cost_per_side_is_the_taker_fee_plus_the_paper_slippage():
    assert scalp.COST_RATE == pytest.approx(PAPER_TAKER_FEE + PAPER_SLIPPAGE)


def _tracked(eng, fake_exchange, fixed_clock, interval, step, stop_hit):
    """One signal entered at 100 with a stop at 99, then flat bars or a stop-out."""
    end = int(fixed_clock.now() * 1000) // step * step
    n = 30
    start = end - n * step
    bars = [Candle(start + i * step, 100.0, 100.1, 99.9, 100.0, 1.0) for i in range(n)]
    if stop_hit:
        bars[1] = Candle(start + step, 100.0, 100.1, 98.9, 99.0, 1.0)
    fake_exchange.candle_rows[("SOL", interval)] = bars
    sid = eng.store.insert(Signal(engine=eng.name, coin="SOL", direction="long", entry=100.0,
                                  stop=99.0, created_at=start / 1000, interval=interval))
    eng.track(fake_exchange)
    return next(r for r in eng.store.recent(100) if r["id"] == sid)


def _plan():
    settings.update({"tp_ladder": [[3.0, 1.0]], "breakeven_after_tp": 1, "stop_lock_r": 0.0})


def test_scalp_labels_pay_the_taker_fee_and_slippage(research, fake_exchange, fixed_clock):
    _plan()
    row = _tracked(research.get()["scalp"], fake_exchange, fixed_clock, "5m", STEP, True)
    assert row["r_final"] == pytest.approx(-1.0 - 2 * scalp.COST_RATE * 100.0 / 1.0)


def test_the_other_engines_still_pay_the_taker_fee_alone(research, fake_exchange, fixed_clock):
    _plan()
    row = _tracked(research.get()["breakout"], fake_exchange, fixed_clock, "15m", 900_000, True)
    assert row["r_final"] == pytest.approx(-1.0 - 2 * PAPER_TAKER_FEE * 100.0 / 1.0)


def test_scalp_gives_up_after_its_short_hold(research, fake_exchange, fixed_clock):
    _plan()
    row = _tracked(research.get()["scalp"], fake_exchange, fixed_clock, "5m", STEP, False)
    assert row["status"] == "expired"


def test_the_other_engines_keep_their_long_hold(research, fake_exchange, fixed_clock):
    _plan()
    row = _tracked(research.get()["breakout"], fake_exchange, fixed_clock, "15m", 900_000, False)
    assert row["status"] == "tracking"


def test_a_plan_without_max_bars_keeps_the_old_limit():
    bar = Candle(1, 100.0, 100.1, 99.9, 100.0, 1.0)
    sig = {"direction": "long", "entry": 100.0, "stop": 98.0}
    plan = {"tp_ladder": [[3.0, 1.0]], "breakeven_after_tp": 1, "fee_rate": 0.0}
    assert tracker.evaluate(sig, [bar] * (tracker.MAX_BARS - 1), plan)["status"] == "tracking"
    assert tracker.evaluate(sig, [bar] * tracker.MAX_BARS, plan)["status"] == "expired"
    assert tracker.evaluate(sig, [bar] * 3, {**plan, "max_bars": 3})["status"] == "expired"


def test_the_lab_replays_scalp_at_its_own_costs(fake_exchange, fixed_clock):
    _plan()
    end = int(fixed_clock.now() * 1000) // STEP * STEP
    n = 320
    t0 = end - n * STEP
    bars = _flat(300, t0=t0) + [_c(300, 99.85, 100.0, 99.4, 99.96, 1000.0, t0=t0)]
    bars.append(_c(301, 99.9, 99.95, 99.0, 99.1, t0=t0))    # through the stop
    bars += [_c(i, 99.1, 99.2, 99.0, 99.1, t0=t0) for i in range(302, n)]
    fake_exchange.candle_rows[("ETH", "5m")] = bars
    out = runner.backtest(fake_exchange, "scalp", "ETH", 320)
    trade = out["trades"][0]
    risk = trade["entry"] - trade["stop"]
    assert trade["r"] == pytest.approx(-1.0 - 2 * scalp.COST_RATE * trade["entry"] / risk)


def test_the_lab_catalogue_carries_scalp_and_leaves_other_costs_alone():
    strat = catalogue.get("scalp")
    assert (strat.interval, strat.htf) == ("5m", None)
    assert strat.fee_rate == scalp.COST_RATE and strat.max_bars == scalp.MAX_HOLD_BARS
    assert catalogue.get("breakout").fee_rate == PAPER_TAKER_FEE
    assert catalogue.get("breakout").max_bars == tracker.MAX_BARS
