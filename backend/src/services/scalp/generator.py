"""Scalp: fade a heavy one-bar flush, on 5m bars. Tradable since 2026-11-12.

The idea comes from the two-year study in `docs/system/domains/engines/README.md`:
breakout and trend entries were faded right after entry, so short-term moves
may revert. It is a hypothesis, untuned, and has no proven edge.

The trigger bar must:

* have a range of at least `FLUSH_ATR` ATRs, on volume at least `MIN_VOL_Z`
  standard deviations above normal;
* sweep the lowest low (or highest high) of the `SWEEP_BARS` before it, and
  close back inside that level;
* leave a wick of at least `MIN_WICK` of its range on the swept side.

Stop: `STOP_PAD_ATR` ATRs beyond the flush's extreme. A setup is dropped, never
widened or tightened, when the stop is under `MIN_STOP_PCT` (costs would take
too much of the risk: 0.4% pays about 0.48R a round trip) or over `MAX_STOP_PCT`
(no longer a scalp).

ATR is measured on the bars BEFORE the trigger, as in Breakout: the flush's own
range would otherwise inflate it and hide the flush.

`COST_RATE` applies to Scalp's tracking and Lab replays. `MAX_HOLD_BARS` does
too, and is also the live time stop (`positions/manager.py`).
"""
from __future__ import annotations

from typing import Sequence

from backend.src.services.engines.service import Setup
from backend.src.services.exchange.paper_exchange import PAPER_SLIPPAGE, PAPER_TAKER_FEE
from backend.src.services.exchange.types import Candle
from backend.src.services.market import indicators as ind

#: Loosened on 2026-11-04 to collect research signals faster (about 5 a day to
#: about 24), NOT because they did better: every set tried lost before costs in
#: both halves of the replay (engines README). The owner chose to trade them
#: anyway on 2026-11-12; that is not evidence of an edge.
FLUSH_ATR = 1.25
MIN_VOL_Z = 0.5
SWEEP_BARS = 10
MIN_WICK = 0.3
STOP_PAD_ATR = 0.25
MIN_STOP_PCT = 0.4
MAX_STOP_PCT = 1.5

#: Charged per side: small stops make slippage matter, so it is not left out.
COST_RATE = PAPER_TAKER_FEE + PAPER_SLIPPAGE
MAX_HOLD_BARS = 24      # 2 hours of 5m bars

EXTRA_FEATURES = ("sc_range_atr", "sc_vol_z", "sc_wick", "sc_stop_pct")


def generate(bars: Sequence[Candle], htf: Sequence[Candle]) -> list[Setup]:
    if len(bars) < SWEEP_BARS + 20:
        return []
    before = bars[:-1]
    atr = ind.atr(before, 14)
    c = bars[-1]
    rng = c.high - c.low
    vol_z = ind.zscore([b.volume for b in bars], 20) or 0.0
    if not atr or rng < FLUSH_ATR * atr or vol_z < MIN_VOL_Z:
        return []
    recent = before[-SWEEP_BARS:]
    swept_low, swept_high = min(b.low for b in recent), max(b.high for b in recent)
    if c.low < swept_low and c.close > swept_low:
        direction, wick, stop = "long", (min(c.open, c.close) - c.low) / rng, c.low - STOP_PAD_ATR * atr
    elif c.high > swept_high and c.close < swept_high:
        direction, wick, stop = "short", (c.high - max(c.open, c.close)) / rng, c.high + STOP_PAD_ATR * atr
    else:
        return []
    stop_pct = abs(c.close - stop) / c.close * 100.0
    if wick < MIN_WICK or not MIN_STOP_PCT <= stop_pct <= MAX_STOP_PCT:
        return []
    return [Setup(direction, c.close, stop,
                  f"faded a {rng / atr:.1f} ATR flush on vol z {vol_z:.1f}",
                  {"sc_range_atr": rng / atr, "sc_vol_z": vol_z, "sc_wick": wick, "sc_stop_pct": stop_pct})]
