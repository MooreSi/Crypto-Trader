# Engines

**Living file.** Covers `services/engines/`, `breakout/`, `reversal/`,
`trend_pa/`, `scalp/`, `ml/`.

## What it is

Three research engines ported in spirit from FOREX Trader and rebuilt for any
Hyperliquid perpetual. Each produces `Setup`s from closed candles; the shared
`EngineService` stores, tracks, scores and (only when live) hands them on.

| Engine | Bars | Idea |
|---|---|---|
| Breakout | 15m | tight range (<= 4 ATR, 24 bars) broken on volume (z >= 1), or broken then retested; the trigger closes in its outer 30% |
| Reversal | 15m (+1d) | liquidity sweep of a swing / prior-day level, then market structure shift, with the daily EMA10/20 trend and funding agreeing (`accept`); FVG and "unicorn" as features |
| Trend PA | 1h (+4h) | pullback to EMA20 in an EMA20>50>200 trend with ADX >= 20 and a rejection wick; 4h trend not against it; RSI not stretched (<= 65 long, >= 35 short) |
| Scalp | 5m | fades a one-bar flush of at least 1.25 ATR on volume z >= 0.5 that sweeps the 10-bar extreme and closes back inside, with a wick of at least 0.3 of its range; stop 0.25 ATR beyond the extreme, kept only between 0.4% and 1.5% |

## Constraints

- **Scalp can trade since 2026-11-12** (owner's choice, spec
  [002](../../../specs/002-research-scalper.md)), with its live switch OFF by
  default. It is last in `registry.get()`, so it cycles after the others. Its
  live trades get: a freshness limit of 1 bar (`gates.MAX_SIGNAL_AGE_BARS_BY_INTERVAL`;
  the others keep 1.5 bars), a time stop that closes the trade at market with
  `close_trade` after the same 2 hours its tracking uses
  (`manager.MAX_HOLD_S_BY_ENGINE`), and a trail measured on 5m bars
  (`manager.TRAIL_INTERVAL_BY_ENGINE`; the others keep 15m). Its stop floor is
  still the generator's 0.4%; a global `min_stop_pct` above that refuses its
  signals. **Every rule set it has been replayed with lost money, before costs
  too** (below): it was switched on to trade, not because it showed an edge.
- **Research engines cannot trade** (`registry.research()`, empty since Scalp
  moved). They are absent from `registry.get()`, so `/api/engines` does not
  list them and the live route 404s; `/api/engines/research` lists them.
  `live()` is false even with `engine_live:<name>` written directly, and
  `set_live` raises. They cycle after the tradable engines.
- **Scalp pays more than the others in research**: taker fee plus the paper
  exchange's 0.05% slippage per side, against the taker fee alone, and it
  expires after 24 bars, against 192. Tracking and the Lab use the same values
  (`EngineService.fee_rate` and `max_bars`, `Strategy.fee_rate` and `max_bars`).
  A live Scalp trade has the same 2-hour time stop. Live trades also pay real
  slippage, which can differ from the paper 0.05%.

- **Total isolation**: each engine has its own signal DB and model directory;
  one vocabulary for "traded" (`signal_repo.LIVE_EXECUTED`) shared on purpose,
  after FOREX Trader's engines used two words and a copied query matched zero
  rows for months.
- Research is keyed by **market data source**: paper and mainnet share
  `<engine>_mainnet.db`; testnet is kept apart (its prices are its own market).
- The label is "made money net of fees under the live exit plan"
  (`tracker.py`, `LABEL_VERSION = 2`): the owner's TP ladder, breakeven after
  `breakeven_after_tp` TPs and the round-trip taker fee, replayed by
  `backtest/simulator.py` from the real fill when the signal traded. A bar
  touching both a target and the stop is the stop. Expiry after 192 bars is
  label 0. The plan is read from the risk settings at evaluation time.
- Labels carry `label_v`. Version 1 was "+1R before -1R" from the signal
  price, before fees. On 2026-10-26 three live losers (UNI, LIT, ZEC) were
  labelled wins under it (their TPs were rejected under $10, or never
  placed), and it no longer matched the single 3R take-profit the trades now
  use, nor fees on tight stops. Old labels are re-scored
  while their bars are still held (260 bars) and otherwise kept out of
  training (`SignalStore.stale`, `labelled`).
- Features are **append-only** (`ml/features.py`). The model file name carries
  the width; a narrower model hands over until the next accepted retrain.
- **ML fails open**: no model means `ml_score=None`, which passes the ML gate
  unless `ml_require_model` is on. Kept deliberately so a fresh install can
  trade; never mistake "no model" for a filter that is running.

## Known things and gotchas

- **Strategy Lab** (2026-10-25): `services/strategies/` holds research
  generators (`donchian_trend`, `bb_rsi_revert`, `supertrend_flip`) with the
  same `Setup` interface as the engines. They are listed only in
  `services/backtest/catalogue.py` and are NOT in `registry.py`: no signal DB,
  no model, no live toggle. Promoting one to an engine is an owner decision
  (it also changes the engine list pinned by `tests/api/test_routes.py`).
- **The backtester** (`services/backtest/`) walks closed bars with the
  generator seeing only the last 260 closed bars and closed higher-timeframe
  bars, one trade per coin at a time, entry at the signal bar's close. The
  simulator applies the live exit plan (ladder, breakeven from the next bar),
  scores a bar touching stop and target as the stop, and charges a round-trip
  taker fee in R. It leaves out funding, slippage and the risk gates.
- First Lab results, BTC, 3000 bars each, 2026-10-25, default ladder and no
  ML filter: every strategy negative. Profit factor breakout 0.54, reversal
  0.58, trend_pa 0.53, donchian_trend 0.82 (89 trades on 4h since 2025-06),
  bb_rsi_revert 0.37, supertrend_flip 0.51. The 1R/2R/3R ladder caps trend
  followers' winners, which is what they live on; worth testing a trend
  ladder before judging donchian_trend.
- **Walk-forward tuning** (`backtest/tuning.py`, 2026-10-25): k+1 equal
  segments after the 260-bar warm-up; each fold picks the best candidate by
  profit factor (at least `min_trades` train trades) on segment i and scores
  it on segment i+1 only. Candidates: the strategy's `grid` (Lab strategies
  take an optional `p` dict; `DEFAULTS` equal the old constants) x 4 exit
  ladders x breakeven 0/1. Setups are computed once per parameter set
  (`runner.signals`) and every exit plan is simulated over them
  (`runner.trades_from_signals`, which ignores bars after the window end).
  It writes nothing. Negative control: making the selection score the test
  window fails `test_choice_is_made_on_train_bars_only`.
- First walk-forward runs, BTC, 3000 bars, 4 folds, 2026-10-25: donchian_trend
  tuned -7.2R (45 trades, PF 0.73) vs defaults -12.1R (74, PF 0.72), 25%
  stable; supertrend_flip tuned -5.6R vs -11.3R, 50% stable; bb_rsi_revert
  tuned -11.8R vs defaults -4.2R. Tuning lost less in two of three, but
  nothing was profitable out of sample, and the choices were unstable
  across folds: no edge found on BTC.
 (feature importances of the accepted
  model) so the dashboard can show what each engine learned from.
- Running a second instance (the preview) on the same IP doubles Hyperliquid
  info requests; the preview hit HTTP 429 within a minute of starting. Pause a
  preview's engines when the real app is running.
- **Breakout measures ATR and regime on the bars BEFORE the trigger**
  (2026-10-24). Measured with it, the breakout bar's own range pushed ATR into
  the top decile and every genuine breakout read as "volatile" and was dropped.
  Found by `test_breakout_fires_long_on_a_volume_break_of_a_tight_range`.
- **Model acceptance is a significance test** (2026-10-24): holdout AUC must
  beat 0.5 + 1.645 x SE (Mann-Whitney null). A fixed 0.53 margin was tried
  first; pure noise cleared it about a third of the time on a 60-signal
  holdout. Measured after the change: 1 of 60 noise seeds accepted.
- Firing rates on 2026-10 data (BTC, ETH, SOL, HYPE; ~21 days of 15m, ~62 days
  of 1h): Breakout 34-47, Reversal 54-78, Trend PA 13-24 per coin. That is
  frequency, not edge: no engine has yet shown an edge on crypto.
- Retraining runs once a day per engine; needs 60 labelled signals.

- **Entry filters, 2026-10-27.** Candles for 12 coins (BTC ETH SOL HYPE XRP
  DOGE SUI AVAX LINK NEAR BNB LTC; 5000 x 15m, 5000 x 1h), the live 1.5%
  minimum stop applied, each filter chosen on the first 60% of each coin's
  bars and checked on the last 40%. Total R, in-sample / out-of-sample:

  | Engine, exit plan | before | after | win rate after |
  |---|---|---|---|
  | reversal, 3R (owner's ladder) | -33.1 / -16.4 | -16.0 / -0.9 | 24% / 29% |
  | reversal, 1.5R | -6.9 / +5.8 | +14.0 / +7.2 | 48% / 47% |
  | breakout, 3R | +2.8 / -3.3 | +10.6 / -10.0 | 32% / 22% |
  | breakout, 1.5R | +1.4 / -2.1 | +4.3 / +4.7 | 44% / 46% |
  | trend_pa, 3R | -1.0 / +7.5 | +8.3 / +14.8 | 29% / 33% |
  | trend_pa, 1.5R | -2.4 / -1.6 | +2.8 / +3.3 | 43% / 44% |

  Samples are small (40-100 trades a half) and the 15m history is only ~52
  days, so these are evidence, not proof. Tried and rejected because they
  lost out of sample or in sample: EMA50/200 trend agreement for breakout
  (the most-cited idea online), volume z >= 2, retest-only and go-only,
  daily EMA20/50 for reversal (great in sample, -10.6R out of sample, so the
  daily trend filter is sensitive to its periods), RSI and FVG requirements
  for reversal. Backtests leave out funding, slippage beyond the taker fee
  and the risk gates.
- **The target matters more than the entry.** Across all three engines a
  1.5R single target roughly doubles the win rate of a 3R one (about 45% vs
  25%). For reversal it is also the most profitable plan in both halves.
  The ladder is the owner's setting (`tp_ladder`), not an engine constant.

- **Two-year study, 2026-11-01.** The 2026-10-27 numbers above came from
  ~52 days of 15m bars. Repeated on 2 years (2024-11 to 2026-11) of Binance
  USD-M perp candles for the same 12 coins (Hyperliquid's API only serves
  the last 5000 bars; Binance prices track Hyperliquid's closely and carry
  taker-buy volume and funding), with the current generators, the live
  1% minimum stop and the live plan (TP1 1.3R for 80%, breakeven/lock after
  it; the trail is not modelled). Split at 2025-11-04 (first 60% / last 40%).
  **Every engine loses under every exit plan in both halves:**

  | Engine | trades IS / OOS | avg R live plan IS / OOS | best other plan OOS |
  |---|---|---|---|
  | breakout | 2732 / 2082 | -0.050 / -0.124 | -0.081 (1R) |
  | reversal | 2110 / 1513 | -0.038 / -0.052 | -0.019 (old ladder) |
  | trend_pa | 735 / 552 | -0.125 / -0.098 | -0.010 (3R) |

  So the earlier "+R at a 1.5R target" did not survive more history.
  Signed forward returns before fees are ~0 at 1-16 bars (breakout and
  trend PA are faded right after entry: trend PA's 1-bar return is -0.05R,
  t = -3.9); a gradient-boosted and a logistic model trained on the first
  60% with 26 context features scored OOS AUC 0.48-0.52 for all three. No
  exit plan turns a setup without entry information into an edge.
- **What held, and shipped: funding agreement for reversal** (`accept`):
  long only while funding is at least 0.7 bp per 8h (perps at their
  resting premium), short only while it is at most -0.7 bp. Kept +0.039R a
  trade (1206 trades) vs -0.085R for the 2409 dropped, kept > dropped in
  7 of 8 quarters, in both halves and under every exit plan; 9 of 12 coins
  positive. The kept set on its own is t = 1.1: an improvement, not a proven
  edge. Hyperliquid's funding has the same shape (rests at 1 bp/8h, drops
  below when the premium turns to a discount) but sat at or above 0.7 bp
  more often than Binance's in the same weeks (SOL 62% vs 38%), so expect
  more longs through it live. The backtester has no funding history, so the
  Lab does not apply it.
- **Tried on the two-year data and rejected** (failed in one half, or kept
  set still negative): weekend skip, hour/session blocks (the 22-23h UTC
  effect from Quantpedia did not show), BTC 1h/4h/1d trend agreement, coin
  4h/1d trend, 7-day momentum, low BTC correlation, ATR-percentile caps,
  Bollinger-inside-Keltner squeeze, volume vs 24h, taker-flow imbalance
  (also unavailable live: Hyperliquid candles have no taker split),
  long-only, extreme-funding fades. Stop width looked like the strongest
  correlate (Spearman +0.3 to +0.4) but it is an artefact: fees make every
  -1R loser slightly worse at a tight stop and rank correlation picks that
  up; expectancy by stop-width bucket is flat. Score filters by expectancy
  per trade, never by total R against a losing baseline: dropping 60% of a
  losing engine's trades "improves" total R whatever the filter.

- **First Scalp replay, 2026-11-04.** 12 coins (BTC ETH SOL HYPE XRP DOGE SUI
  AVAX LINK NEAR BNB LTC), 5000 x 5m bars (17.4 days, all Hyperliquid serves),
  live plan (TP1 1.3R for 80%, lock at 1.5R; trail not modelled), rules untuned.
  It loses in both halves, and before costs too:

  | Half | trades | win rate | avg R net | avg R before costs | cost | t |
  |---|---|---|---|---|---|---|
  | first 60% | 26 | 19.2% | -0.550 | -0.263 | 0.287R | -3.69 |
  | last 40% | 23 | 30.4% | -0.460 | -0.170 | 0.290R | -1.97 |

  It fires about 0.24 times per coin per day, roughly 5 signals a day over 20
  coins, which is FEWER than the other engines combined (about 55), so 300
  signals take about two months. Median stop 0.67-0.69%, so the 0.4% floor is
  not what drives the cost. 26 of 49 stopped, 21 expired at 2 hours. Small
  sample from one short period: evidence, not proof. Not tuned on purpose:
  picking thresholds from 49 trades would fit noise.

- **Looser Scalp rules, 2026-11-04.** Same candles and plan, ten rule sets. All
  ten lost in both halves, before costs too. Scalp now uses the 26-a-day row,
  by the owner's choice, to collect research signals faster and for no other
  reason: it is not an edge and is no case for going live.

  | Rules (flush ATR, volume z, wick, sweep, min stop %) | signals a day at 20 coins | avg R net, first / last | avg R before costs, first / last | total R |
  |---|---|---|---|---|
  | 2.0, 2.0, 0.5, 20, 0.4 (first version) | 4.8 | -0.550 / -0.460 | -0.263 / -0.170 | -24.9 |
  | 1.5, 1.0, 0.35, 20, 0.4 | 14.8 | -0.336 / -0.501 | -0.013 / -0.174 | -61.0 |
  | **1.25, 0.5, 0.3, 10, 0.4 (in use)** | 26.2 | -0.354 / -0.461 | -0.033 / -0.130 | -99.7 |
  | 1.25, 0.5, 0.3, 10, 0.25 | 48.0 | -0.492 / -0.520 | -0.039 / -0.067 | -226.7 |

  The replay has no repeat filter. With the live one (`DEDUPE_BARS`) the rule set
  in use gives about 24 a day, so 300 signals take about 12 days. The rate is
  scaled from 12 coins, and the live top 20 includes more volatile ones. Lowering
  the 0.4% stop floor is what took costs from about 0.32R to 0.45R. Total R falls
  as the count rises: looser rules buy data, not profit. Tracking reads the same
  cached series as the scan, so more signals add no candle weight unless a coin
  with an open signal has left the top 20.

- **Two-year review, 2026-11-28.** Live and research data first, then a
  replay. Live (mainnet, 2026-10-24 to 11-28): 104 reversal trades net
  +$1.76, but 7 trades booked "closed on exchange (no fill found)" closed at
  their stop with $0 P&L (positions/README), so the real figure is about
  -$0.9. The 450 tracked reversal signals in the same month averaged -0.148R
  (-0.122R at the live 1% minimum stop); the 993 Scalp signals -0.237R
  (t = -6.6), longs -0.33R. Signals refused by "max positions" averaged
  -0.24R against -0.02R for those executed. A month is too short to choose a
  filter from: splits that looked strong in it (sessions, weekends, ATR)
  were rejected on two years before.
  Replay: Binance USD-M 15m candles and funding for 20 coins (BTC ETH SOL XRP
  DOGE SUI AVAX LINK NEAR BNB LTC AAVE UNI ENA WLD 1000PEPE ZEC ADA HYPE
  TRUMP), 2024-11 to 2026-11-27, through the app's own generator (setups
  matched `generate` 51 of 51 on a check), the live 1% minimum stop, one
  trade per coin and the 8-bar repeat filter, TP 1.3R for all, taker fee,
  no slippage. Periods A to 2025-06, B to 2026-02, C after.

  | Variant | trades | avg R | A / B / C |
  |---|---|---|---|
  | live rules without the funding filter | 8281 | -0.036 | -0.057 / -0.020 / -0.026 |
  | live rules (funding filter) | 3109 | -0.016 | -0.021 / -0.027 / +0.004 |
  | **+ prior-day fix (shipped)** | 3032 | -0.010 | -0.017 / -0.018 / +0.010 |
  | daily-trend filter removed | 5053 | -0.063 | -0.044 / -0.094 / -0.058 |
  | only setups against the daily trend | 2046 | -0.141 | -0.085 / -0.186 / -0.166 |

  The daily trend filter is the one rule clearly paying its way (t = -5.7
  for what it drops, in every period). Exits on the fixed rules: 1.0R
  -0.027, 1.3R -0.010, 1.5R -0.022, 2R -0.005, 3R +0.023 (B -0.030),
  1R/2R ladder -0.020, a 32-bar time stop -0.008, a wider stop (sweep +
  0.5 ATR, at least 1.2 ATR) -0.011; none significant. A limit entry 30% of
  the way to the stop (maker fee in, valid 4 bars) filled 65% and made
  +0.016R; it needs a limit-order entry path (order service) to use.
  Screened on period A, checked on B and C (direction-signed where it
  matters): relative strength vs the market at 4h/1d/3d/7d, market and BTC
  returns, breadth (share of coins above their 20-day mean), market
  volatility rank, the number of coins signalling the same way in the last
  hour, funding level and change, distance from the daily EMA20/50, sweep
  depth and volume, trigger body and volume, FVG, unicorn, prior-day level,
  ADX, weekend. Only the market's 3-day move kept one sign in all three
  periods (setups with a market that has already run 3 days do worse), and
  as a rule it was unstable: kept trades +0.073R at a -2% cut but -0.016R
  at 0%, after a ~35-feature screen. Not shipped. Long funding buckets
  above the 0.7 bp threshold showed nothing either.
  **Trend following looked better than any reversal variant.** A 4h
  Donchian 20-bar close breakout, long and short, only with the 4h
  EMA50/200 trend, stop 2 ATR(20) (at least 1%), a 3 ATR chandelier trail on
  closes and a 10-bar opposite-channel exit, net of taker fees and Binance
  funding: 1595 trades, +0.085R (t = 1.8), A +0.074 / B +0.054 / C +0.124,
  6 of 9 quarters, 11 of 20 coins positive; +0.063R with 0.05% slippage a
  side (median stop 5.2%, so costs weigh little). Without the EMA filter
  +0.041R; 55/20 bars +0.102R but A -0.073. Five configurations were tried,
  so t = 1.8 is not proof. It needs a trailing exit the Lab simulator does
  not model, and an engine is the owner's decision.

## Open questions

- Which engines, if any, have an edge on crypto. On two years of data none
  does as designed (see above). Reversal is live on mainnet; with the
  funding filter its backtest is only marginally positive (+0.039R a trade,
  not significant, before funding and slippage). Whether to keep it live, require a model
  (`ml_require_model`), or move research to slower trend following (the
  published crypto evidence is strongest for daily Donchian-style trend
  following with a trailing exit) is the owner's decision.
