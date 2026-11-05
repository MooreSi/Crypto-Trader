"""A stale account snapshot must not close a live trade.

Defect (2026-11-05, mainnet, trade #45 short ENA 118): the positions pass reads
the account, then the open trades, on its own thread while an engine pass opens
trades on another. A trade saved between those two reads was checked against a
snapshot from before its entry filled, was taken for "closed on exchange", and
its stop and TP were cancelled. The position stayed open with no exits and showed
on the dashboard as "not managed", so nothing would ever close it.
"""
import pytest

from backend.src.runtime import TradingRuntime
from backend.src.services.engines.base import Signal
from backend.src.services.exchange.types import Position
from backend.src.services.positions import manager, trades_repo
from backend.src.services.risk import settings, sizing
from backend.src.services.trading import order_service


def _open(fx, direction="short"):
    stop = 3030.0 if direction == "short" else 2970.0
    sig = Signal(engine="reversal", coin="ETH", direction=direction, entry=3000.0, stop=stop,
                 created_at=0, interval="15m")
    market = next(m for m in fx.markets() if m.coin == "ETH")
    s = settings.defaults()
    d = sizing.compute(market, 10_000, 10_000, 3000.0, stop, s)
    return trades_repo.get(order_service.open_trade(fx, market, sig, d, s, []))


def _exit_oids(trade):
    return {trade["sl_oid"], *[o for o in trade["tp_oids"] if o]}


def test_a_trade_saved_after_the_snapshot_keeps_its_exits(fake_exchange, fixed_clock):
    fx = fake_exchange
    stale = fx.account()
    t = _open(fx)
    assert stale.position("ETH") is None and fx.account().position("ETH") is not None

    summary = manager.manage(fx, stale)

    after = trades_repo.get(t["id"])
    assert after["status"] == "open" and after["size"] == t["size"]
    assert after["close_reason"] is None
    assert _exit_oids(t) <= {o.oid for o in fx.orders}
    assert not [c for c in fx.calls if c[0] == "cancel"]
    assert summary["managed"] == 1


def test_the_race_through_the_real_positions_pass(fake_exchange, fixed_clock, monkeypatch):
    # The account response is built before the entry fills and returns after
    # the trade is saved: what the engine thread did to the positions thread.
    fx = fake_exchange
    real_account = fx.account
    opened = []

    def account_racing_an_entry():
        snapshot = real_account()
        if not opened:
            opened.append(_open(fx))
        return snapshot

    monkeypatch.setattr(fx, "account", account_racing_an_entry)
    TradingRuntime().positions_pass()

    t = opened[0]
    assert trades_repo.get(t["id"])["status"] == "open"
    assert _exit_oids(t) <= {o.oid for o in fx.orders}


def test_a_position_really_gone_is_still_closed(fake_exchange, fixed_clock):
    # Negative control: the recheck must not stop genuine exits being recorded.
    fx = fake_exchange
    t = _open(fx)
    fx.fire(t["sl_oid"], 3030.0, int(fixed_clock.now() * 1000) + 1000)
    snapshot = fx.account()
    assert snapshot.position("ETH") is None

    manager.manage(fx, snapshot)

    closed = trades_repo.get(t["id"])
    assert closed["status"] == "closed" and closed["close_reason"] == "stop loss"
    assert {c[2] for c in fx.calls if c[0] == "cancel"} >= {o for o in t["tp_oids"] if o}


def test_a_failed_recheck_touches_nothing(fake_exchange, fixed_clock, monkeypatch):
    # Exchange says no: unknown is not gone. The exits stay and the next pass retries.
    fx = fake_exchange
    stale = fx.account()
    t = _open(fx)

    def refused():
        raise RuntimeError("exchange unavailable")

    monkeypatch.setattr(fx, "account", refused)
    manager.manage(fx, stale)

    assert trades_repo.get(t["id"])["status"] == "open"
    assert _exit_oids(t) <= {o.oid for o in fx.orders}
    assert not [c for c in fx.calls if c[0] == "cancel"]


def test_the_recheck_result_is_what_gets_managed(fake_exchange, fixed_clock):
    # A TP filled and the snapshot is stale: book the partial, do not close it.
    fx = fake_exchange
    stale = fx.account()
    t = _open(fx)
    fx.fire(t["tp_oids"][0], 2970.0, int(fixed_clock.now() * 1000) + 1000)

    manager.manage(fx, stale)

    after = trades_repo.get(t["id"])
    assert after["status"] == "open" and after["tp_hit"] == 1
    assert after["size"] == pytest.approx(abs(fx.positions["ETH"].size))


def test_an_opposite_position_on_recheck_still_counts_as_gone(fake_exchange, fixed_clock):
    # The trade's short went; the owner then opened a long by hand on the same coin.
    fx = fake_exchange
    t = _open(fx)
    fx.fire(t["sl_oid"], 3030.0, int(fixed_clock.now() * 1000) + 1000)
    fx.positions["ETH"] = Position("ETH", 1.0, 3030.0, 0.0, 1, None, 0.0)

    manager.manage(fx, fx.account())

    assert trades_repo.get(t["id"])["status"] == "closed"
    assert fx.positions["ETH"].size == 1.0
