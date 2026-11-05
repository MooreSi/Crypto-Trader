# 002: A research-only 5m scalper

Asked by the owner on 2026-11-04.

## What changes

A fourth signal generator, **Scalp**, watches 5-minute candles on the same
markets as the other engines. It looks for a violent one-bar flush on heavy
volume that sweeps a recent low or high and closes back off the extreme, and
records a signal to fade it. Every signal is tracked to its outcome, net of
fees and slippage, and capped at a 2-hour hold. It appears on the Engines page
with no live switch. It answers one question: do quick trades have an edge
after their real costs?

## What must not change

- **No orders.** Scalp is not in the list the live toggle or `/api/engines`
  uses, `set_live` refuses it, and `live()` is false even if the setting is
  written straight into the database.
- The three existing engines: their intervals, costs, labels and live hand-off.
- Every risk default. `min_stop_pct` and the rest are not touched; Scalp keeps
  its own stop floor because it never reaches the gates.
- The close path, order service, sizing and gates: no edits.
- FOREX Trader isolation.

## Touches money?

**No.** No file under `services/trading/`, `services/positions/` or
`services/exchange/` changes, and `risk/` is untouched. No testnet session is
needed. Letting Scalp trade would be a separate change with its own sign-off:
it needs a tighter freshness gate, a time stop on live trades, a 5m trail and
its own `min_stop_pct`.

Indirect effect: about 100 candle weight a minute (20 coins x 25 weight per
5 minutes) from the 600 budget that is shared with the other engines.

## How we will know it worked

Failing tests first:

- the generator fires on a flush and stays quiet without volume, without the
  sweep, or when the stop is under the cost floor;
- a Scalp cycle stores a signal and places nothing, including with
  `engine_live:scalp` forced on and trading enabled;
- `POST /api/engines/scalp/live` is 404, and the existing route test passes
  unmodified;
- tracking charges taker fee plus slippage and expires at 24 bars; the existing
  engines still pay the taker fee alone and expire at 192 bars;
- the Lab replays Scalp at those same costs;
- the Engines page shows Scalp with no live switch.

On the dashboard: a Scalp card with signals, win rate and average R.

## Change on 2026-11-04: looser rules

The first version gave about 5 signals a day. The owner chose looser rules so
research data arrives faster: flush 1.25 ATR (was 2), volume z 0.5 (was 2), wick
0.3 (was 0.5), sweep 10 bars (was 20), with the stop limits unchanged. That is
about 24 signals a day, so 300 take about 12 days instead of two months.

Every rule set tried lost in both halves of the replay, before costs too, so
this is not an improvement in results (engines README). "No orders" above is
unchanged.

## Open questions for the owner

| Question | Provisional default | If the answer differs |
|---|---|---|
| Cost per side | 0.095%: taker fee plus the paper exchange's 0.05% slippage | Change `COST_RATE`; only Scalp's labels move |
| Maximum hold | 24 bars (2 hours) | Change `MAX_HOLD_BARS` |
| Exit plan | The owner's live ladder, as every engine uses | A scalp-specific ladder needs an engine-level plan |
| What counts as an edge | Positive average R after costs over a few hundred signals, in both halves of the sample | Owner's call before any live change |
