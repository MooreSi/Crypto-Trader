"""Scalp as a tradable engine: the live switch, its freshness limit and its exits.

Owner's instruction, 2026-11-12: Scalp may trade. It joins the tradable list
with its live switch OFF by default, and its live trades get what spec 002
said live trading would need: a one-bar freshness limit, the same 2-hour
time stop its tracking uses, and a trail measured on 5m bars.
"""
import pytest

from backend.src.db import database
from backend.src.services.engines import registry
from backend.src.services.engines.base import Signal
from backend.src.services.positions import manager, trades_repo
from backend.src.services.risk import gates, settings, sizing
from backend.src.services.scalp import generator as scalp
from backend.src.services.trading import order_service
from tests.fakes import make_candles
from tests.services.engines.test_scalp import STEP, _long_flush


@pytest.fixture
def engines(fake_exchange, fixed_clock, monkeypatch, tmp_path):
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


# ── the live switch ──────────────────────────────────────────────────────────

def test_scalp_is_a_tradable_engine_with_its_live_switch_off(engines):
    eng = engines.get()["scalp"]
    assert eng.interval == "5m" and eng.research_only is False
    assert eng.live() is False
    assert database.get_app_config("engine_live:scalp") is None


def test_scalp_keeps_its_own_costs_and_hold_when_tradable(engines):
    eng = engines.get()["scalp"]
    assert eng.fee_rate == scalp.COST_RATE and eng.max_bars == scalp.MAX_HOLD_BARS


def test_scalp_with_its_switch_off_places_nothing(engines, fake_exchange):
    settings.update({"trading_enabled": True})
    eng = engines.get()["scalp"]
    assert eng.cycle(fake_exchange)["signals"] == 1
    assert not [c for c in fake_exchange.calls if c[0] in ("market", "trigger")]


def test_scalp_with_its_switch_on_and_trading_on_places_a_protected_trade(engines, fake_exchange):
    settings.update({"trading_enabled": True})
    eng = engines.get()["scalp"]
    eng.set_live(True)
    assert eng.cycle(fake_exchange)["signals"] == 1
    row = eng.store.recent(1)[0]
    assert row["live_status"] == "executed", row["live_status"]
    trade = trades_repo.get(row["trade_id"])
    assert trade["engine"] == "scalp" and trade["status"] == "open"
    assert [c for c in fake_exchange.calls if c[0] == "trigger" and c[5] == "stop"]


def test_scalp_with_its_switch_on_but_the_master_switch_off_places_nothing(engines, fake_exchange):
    eng = engines.get()["scalp"]
    eng.set_live(True)
    eng.cycle(fake_exchange)
    assert eng.store.recent(1)[0]["live_status"].startswith("refused:trading enabled")
    assert not [c for c in fake_exchange.calls if c[0] in ("market", "trigger")]


def test_the_runtime_cycles_scalp_after_the_other_engines(engines, fake_exchange, monkeypatch):
    from backend.src import runtime
    from backend.src.services.exchange import provider
    monkeypatch.setattr(provider, "get", lambda: fake_exchange)
    results = runtime.TradingRuntime().engines_pass()
    assert [r["engine"] for r in results] == ["breakout", "reversal", "trend_pa", "scalp"]


# ── freshness: one bar for 5m, unchanged for the others ──────────────────────

NOW = 1_792_850_000.0


def _ctx(interval_s):
    s = settings.defaults()
    s["trading_enabled"] = True
    return gates.GateContext(now=NOW, settings=s, open_trades=[], interval_seconds=interval_s,
                             funding_rate=0.00001, blackout_event=None, day_start_equity=10_000,
                             equity=10_000, realised_today=0.0, ml_has_model=True)


def _sig(interval, age_s):
    return Signal(engine="scalp" if interval == "5m" else "breakout", coin="ETH", direction="long", entry=3000.0, stop=2970.0,
                  created_at=NOW - age_s, interval=interval, ml_score=0.7)


def test_a_5m_signal_older_than_one_bar_is_refused_as_stale():
    res = gates.evaluate(_sig("5m", 301), _ctx(300))
    assert not res.passed and res.reason.startswith("fresh")


def test_a_5m_signal_inside_one_bar_passes_freshness():
    assert gates.evaluate(_sig("5m", 290), _ctx(300)).passed


def test_a_15m_signal_still_has_one_and_a_half_bars():
    assert gates.evaluate(_sig("15m", 1300), _ctx(900)).passed
    assert not gates.evaluate(_sig("15m", 1360), _ctx(900)).passed


# ── live exits: the time stop and the 5m trail ──────────────────────────────

def _open(fx, engine, interval):
    sig = Signal(engine=engine, coin="ETH", direction="long", entry=3000.0, stop=2970.0,
                 created_at=0, interval=interval)
    market = next(m for m in fx.markets() if m.coin == "ETH")
    s = settings.defaults()
    d = sizing.compute(market, 10_000, 10_000, 3000.0, 2970.0, s)
    return trades_repo.get(order_service.open_trade(fx, market, sig, d, s, []))


def test_a_scalp_trade_is_closed_at_market_after_its_two_hour_hold(fake_exchange, fixed_clock):
    t = _open(fake_exchange, "scalp", "5m")
    fixed_clock.set_fixed(t["opened_at"] + scalp.MAX_HOLD_BARS * 300 + 1)
    manager.manage(fake_exchange)
    after = trades_repo.get(t["id"])
    assert after["status"] == "closed" and after["close_reason"].startswith("time stop")
    assert "ETH" not in fake_exchange.positions
    assert ("market", "ETH", False, t["size"], True) in fake_exchange.calls


def test_a_scalp_trade_inside_its_hold_is_left_open(fake_exchange, fixed_clock):
    t = _open(fake_exchange, "scalp", "5m")
    fixed_clock.set_fixed(t["opened_at"] + scalp.MAX_HOLD_BARS * 300 - 60)
    manager.manage(fake_exchange)
    assert trades_repo.get(t["id"])["status"] == "open"


def test_other_engines_have_no_time_stop(fake_exchange, fixed_clock):
    t = _open(fake_exchange, "trend_pa", "1h")
    fixed_clock.set_fixed(t["opened_at"] + 3 * 86_400)
    manager.manage(fake_exchange)
    assert trades_repo.get(t["id"])["status"] == "open"


def _five_minute_bars(fx, now):
    end = int(now * 1000) // STEP * STEP
    fx.candle_rows[("ETH", "5m")] = make_candles([3000.0] * 70, start_ms=end - 70 * STEP,
                                                 step_ms=STEP)


def test_a_scalp_trade_trails_on_5m_bars(fake_exchange, fixed_clock):
    settings.update({"trail_atr_mult": 1.0})
    t = _open(fake_exchange, "scalp", "5m")
    trades_repo.update(t["id"], {"tp_hit": 1}, "test", {})
    _five_minute_bars(fake_exchange, fixed_clock.now())
    manager.manage(fake_exchange)
    assert trades_repo.get(t["id"])["stop_loss"] > t["stop_loss"]


def test_other_engines_still_trail_on_15m_bars(fake_exchange, fixed_clock):
    settings.update({"trail_atr_mult": 1.0})
    t = _open(fake_exchange, "trend_pa", "1h")
    trades_repo.update(t["id"], {"tp_hit": 1}, "test", {})
    _five_minute_bars(fake_exchange, fixed_clock.now())    # no 15m bars: nothing to trail on
    manager.manage(fake_exchange)
    assert trades_repo.get(t["id"])["stop_loss"] == t["stop_loss"]
