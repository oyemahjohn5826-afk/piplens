# HYDRA HF replay engine and parity harness (two windows)

Status: **EXACT parity on the original smoke window (2025-05-01 → 2025-05-08, HF /
InpTradingMode=0, base preset)** — trade-level and EA-event-level (95/95 trades,
731/731 recorder events). A fresh second window (2025-05-08 → 2025-05-22) is now
**181/181 entries, 179/181 strict, verdict INCOMPLETE** after the parity3 fixes
(see "Generalization check" and "parity3 fixes" below). The two strict misses are an
oracle-report reconstruction swap (GR-DPV/GR-MAJ); the oracle recorder trace itself
matches the replay 1418/1418 events. The -$0.80 net gap is now closed by modelled XAUUSD swap accrual (see "Swap accrual" below; engine version hydra-gr-hf-slice-2).

| | MT5 oracle report | Python replay |
|---|---:|---:|
| trades | 95 | 95 |
| net profit | +$69.37 | +$69.37 |
| gross profit / loss | 286.77 / −217.40 | 286.77 / −217.40 |
| profit factor | 1.32 | 1.32 |
| win rate | 49.47 % | 49.47 % |
| final balance (from $500) | $569.37 | $569.37 |
| open positions at end | 0 | 0 |
| entries matched (side, open time, open price, volume) | — | **95 / 95 (100 %)** |
| strict trades matched (above + close time, close price) | — | **95 / 95 (100 %)** |
| first divergence | — | **none** |

Verdict recorded in the evidence JSON: `EXACT_PARITY`.

This is **one window, one mode, one preset**. It is not a general proof about HYDRA,
other periods, other brokers/spreads, or the newer EA source. Do not present it as more.

## Generalization check: fresh second MT5 window (2025-05-08 → 2025-05-22)

Same preset (sha256 `5bd52286…`), same pinned oracle expert build (sha256 `16440e9f…`, commit
`13f9f68`) and same settings as the original smoke run (XAUUSD M30, deposit 500, leverage 500,
seed 20261226, model 1, execution 239, timeout 600). This is a **new real MT5 base run** made with
`proof.run_proof --limit 1` (only base ran; the other 48 configs remain pending) in
`proof/results/parity-window-2025-05-08_2025-05-22/` (gitignored). Report `reports/base.htm`,
sha256 `58b5a22f1dbadab116649132a7e4edc308f18d9947d2327b3b9d3a6819f94d03`; manifest
`proof/results/parity-window-2025-05-08_2025-05-22/manifest.json`. No MT5 is needed to re-run
parity: the report and manifest are on disk.

| 2025-05-08 → 2025-05-22 | MT5 oracle report | Python replay (after parity3 fixes + swap) |
|---|---:|---:|
| trades | 181 | 181 |
| net profit | +$422.40 | +$422.40 |
| gross profit / loss | 797.58 / −375.18 | 797.58 / −375.18 |
| profit factor | 2.13 | 2.13 |
| win rate | 62.43 % | 62.43 % |
| final balance (from $500; report summary) | $922.40 | $922.40 |
| open positions at end | 0 | 0 |
| entries matched (side, open time, open price, volume) | — | **181 / 181 (100 %)** |
| strict trades matched (above + close time, close price) | — | **179 / 181 (98.90 %)** |
| recorder events matched (window-2 trace, 1418) | — | **1418 / 1418** |
| verdict | — | **INCOMPLETE** |

First divergence in the strict sort (index 100): the GR-DPV / GR-MAJ same-price sell pair
(2025-05-14 12:36:40 / 12:37:40 @ 3203.36): the HTML-report reconstruction attributes the
12:38:40 @ 3203.17 exit to GR-MAJ and 12:39:59 @ 3201.16 to GR-DPV; the replay gives
GR-DPV 12:38:40 @ 3203.17 and GR-MAJ 12:39:59 @ 3201.16. The oracle's own recorder trace
(HYDRAW2.csv EXIT events, tickets 159/324) agrees with the replay — the strict misses are
a report-reconstruction ambiguity, not a replay difference. The −$0.80 net gap is closed by
the modelled swap (see "Swap accrual" below).

`exits_matched_among_entries` in the parity JSON counts close (time, price) pairs only among
entry-matched trades (174 here; not a separate 100 % claim). The harness
`metrics.oracle.final_balance` is the `balance_after` of the last row after sorting by close
time; when several trades share a close timestamp that is not the report's final balance
(903.40 here). Use the report summary balance quoted above.

### Fix found from window 2: trailing modify / virtual close during the broker-closed session

Before the fix the same window was 175 entries / 169 strict, simulated net +$444.64, and the
first divergence was GR-INB BUY 0.02 opened 2025-05-08 20:27:40 @ 3311.17: oracle closed
23:05:00 @ **3318.57** (+$14.80); the replay closed 23:05:00 @ 3322.68 (+$23.02).

* 3318.57 is exactly the 23:05:00 reopen tick bid (M1 open 3318.58 − 0.01), not a stop level.
* `ManageTrailing()` updates `logicalSL` and calls `PositionModify`. While the broker session is
  closed (server hour 22 and 23:00–23:04; see `_market_closed`) that modify is rejected
  ("market closed"). The EA then sets `s.virt = true` and keeps the old broker SL. Its
  virtual-close branch calls `PositionClose`, which also fails while closed, and succeeds at the
  first reopen tick (23:05:00) at that tick's bid. The replay had assumed every modify succeeded,
  so its broker SL was hit at 3322.68 instead.
* Fix in `proof/hydra_engine.py::_manage_trailing`: while `_market_closed(now)`, a would-be SL
  modify sets `s.virt` (logs `TRAIL_VIRT` once per failure episode) and leaves `pos["sl"]` / `s.sl`
  unchanged; the virtual-close branch runs only when `not _market_closed(now)`. After the fix the
  GR-INB trade matches exactly (close 3318.57, +14.80), window 2 moves 175→179 entries and
  169→174 strict, simulated net 444.64→424.44, and the original week stays EXACT_PARITY 95/95.
* Regression tests: `tests/proof/test_hydra_engine.py` →
  `test_trailing_modify_failure_while_market_closed_falls_back_to_virtual_stop` and
  `test_trailing_modify_works_in_open_session`.

### parity3 fixes (window 2: same-tick fills and a frozen trailing modify)

* **Same-tick fill → SL/TP ordering (fixed).** The tester checks stops of a position only from
  the tick AFTER its pending order fills. `proof/hydra_engine.py::_pre_tick` now skips
  `pos["open_time"] == now` in the SL/TP loop. Effects in window 2: SWB 2025-05-14 04:01:20
  closes at 04:01:40 (not 04:01:20), which lets the slot re-arm at 04:01:40 and produces the
  previously missing SWB SELL 0.03 at 04:04:40 (closes 04:04:59); SWB 12:18:59 closes 12:19:00;
  LDN BUY 2025-05-18 23:10:00 closes 23:10:20; the delayed closes lower equity by $0.80 at
  2025-05-20 08:52:40 so GR-ASR BUY sizes 0.03 (was 0.04). Window 1 stays 95/95 trades and
  731/731 events.
* **Frozen PositionModify after a fill tick (fixed).** When a position filled on this tick
  already has its TP reached at the quote, the EA's same-tick trailing modify is rejected
  (`rc=10029`) and falls back to `virt` with the broker SL unchanged.
  `proof/hydra_engine.py::_stops_already_hit` + the `TRAIL_VIRT` branch in `_manage_trailing`
  reproduce it: GR-LDN 2025-05-18 23:10:00 trail to 3241.19 rejected (SL stays 3205.34), TP
  closes 23:10:20. The previous rule only modelled closed-session modify failures (`rc=10018`).
* New unit tests in `tests/proof/test_hydra_engine.py`: sell fill through SL and buy fill
  through TP close on the next tick (not the fill tick), an earlier-fill position still closes
  on the current tick, and the frozen trailing modify leaves logicalSL moved but broker SL old.
* **Window-2 recorder trace (new evidence).** Terminal-dev2 was run `/portable
  /config:...\mt5trace\w2_trace.ini` (13 s, exited 0, only that terminal) with the pinned
  13f9f68 build, InpRecordData=true, InpRecordFile=HYDRAW2. Artifacts (gitignored):
  `proof/results/hydra-parity/mt5trace/HYDRAW2.csv` (1418 rows, sha256 `c35df5a3c11b2cb0…`)
  and `w2_trace_report.htm` (181 trades, same report summary, strict-key trade multiset equal
  to the oracle report; sha256 `6d37891c0acfd48c…`). After the fixes the replay event stream
  matches all 1418 rows (times, events, strategies, sides, prices, SL/TP, volumes; ticket
  numbers/random comment codes are excluded) via `proof/results/hydra-parity/w2_cmp_events.py`.
  Window-1 events were re-checked after the fixes: 731/731, 0 diffs.

### Remaining window-2 divergence (parity3, not fixed)

* **DPV/MAJ exit attribution (oracle-report reconstruction artifact, not a replay difference).**
  The HTML report has no position ids. `ingest_mt5.reconstruct_trades` pairs each out deal to
  the equal profit-implied in deal nearest in time, which swaps the two same-price/same-volume
  sells: report says GR-MAJ closes 12:38:40 @ 3203.17 and GR-DPV 12:39:59 @ 3201.16. The oracle
  recorder trace shows `EXIT GR-DPV 12:38:40` (ticket 159, entry 12:36:40) and `EXIT GR-MAJ
  12:39:59` (ticket 324, entry 12:37:40) — exactly the replay. The raw oracle deals at those
  closes also match the replay (12:38:40 @ 3203.17, 12:39:59 @ 3201.16). The harness was left
  comparing report-reconstructed trades unchanged, so strict trades stay 179/181 and the
  suite stays INCOMPLETE (all_exact=false).
* Strict coverage is measured against report-reconstructed trades; across the two windows
  only the 2 DPV/MAJ trades above are strict misses. Entry coverage is 181/181.

### Swap accrual (added 2026-12-26, engine version hydra-gr-hf-slice-2)

**Actual tester symbol spec.** Read back from terminal-dev2 by a read-only probe EA
(`proof/results/terminal-dev2/MQL5/Experts/HydraSwapProbe/SwapProbe.mq5`, compiled with
terminal-dev2 `MetaEditor64.exe`; run 13.7 s on the tester 2025.05.19..20, build 6410).
Output `proof/results/hydra-parity/swap_probe/swap_spec_xauusd.txt`; cleaned committed copy
`proof/hydra_xauusd_swap.json`; probe runner/logs in `proof/results/hydra-parity/swap_probe/`.

| property | value |
|---|---|
| symbol / server / company / build | XAUUSD / DerivBVI-Server-02 / Deriv (BVI) Ltd. / 6410 (tester) |
| digits / point / tick_size | 2 / 0.01 / 0.01 |
| tick_value / tick_value_profit / contract_size | $1.00 per lot-point / $1.00 / 100 oz |
| swap_mode | **1 = SYMBOL_SWAP_MODE_POINTS** |
| swap_rollover3days | **3 = Wednesday** (ENUM_DAY_OF_WEEK) |
| swap_long / swap_short | **−45 points / +20 points per lot per night** |

**Formula** (only mode 1 is implemented; mode 0 = off; any other mode raises a ValueError):
`swap = rate_points × tick_value × (point / tick_size) × lots × rollover_multiplier`.
For this symbol point == tick_size, so one point = $1 per lot: SELL 0.04 →
`+20 × $1 × 0.04 = +$0.80` per night; BUY 0.01 → `−45 × $1 × 0.01 = −$0.45`.
`rollover_multiplier` is 3 for the rollover whose start day equals `swap_rollover3days`
(Wednesday→Thursday, per the MQL5 docs: "rolled over from Wednesday to Thursday"), else 1.

**Timing and accounting** (the model, documented assumptions):
- swap accrues at each server-day boundary (00:00) crossed by the tick stream; a position
  open before the boundary is charged once per boundary, including each midnight of a
  multi-day tick gap. A position opened at/after the boundary is not charged that night.
- accrual is stored on the open position and included in equity (floating swap) before close;
  the closing deal carries `profit` (price P/L), `swap` and `net_profit = profit + swap`;
  balance is credited with net. Commission stays 0.
- In both oracle windows the only overnight trade is the GR-MOM SELL 0.04 above (window 1
  has none). So the oracle validates the formula for a 1-night SELL only. The long-side sign
  (−45), the buy-charged side and the Wednesday ×3 multiplier come from the captured symbol
  spec + MQL5 documentation, not from an observed oracle swap. A same-day open→close is never
  charged. Treat these as assumptions beyond the single observed point (one swap, one night).
- **Observed oracle validation.** Raw deals in both reports have exactly one nonzero swap:
  w2 deal 301, 2025-05-20 00:20:40, GR-MOM SELL 0.04, profit 0.44 + swap 0.80, balance
  806.22; commission is 0 in both windows. Replay now matches that trade: price profit 0.44,
  swap 0.80, net 1.24, balance_after 806.22. Window-2 totals: net 422.40 (oracle 422.40),
  gross profit/loss 797.58 / −375.18, PF 2.13, win rate 62.43%, final balance 922.40;
  entries 181/181 (volumes unchanged → equity-based sizing unaffected), strict 179/181 (tie).
  Window 1: 95/95, net 69.37, no swap trades (EXACT_PARITY unchanged).
- **Opt-in design.** Bare engine default is still price-only: `run_backtest(cfg, bars)` and
  `HydraEngine(cfg, bars)` return the old numbers (window 2: 421.60). A spec is passed via
  `run_backtest(..., swap=spec)`/`HydraEngine(..., swap=spec)` or `config["swap"]`.
  `python -m proof.hydra_parity` and `proof.hydra_parity_suite` default to the captured spec
  (`--no-swap` or `run_parity(..., swap_spec=None)` gives the old price-only run).
  `proof.altered_history` and `proof.late_fill` CLIs attach the spec by default (`--no-swap`
  disables) and record it as `swap_spec` in their evidence; library calls with a plain config
  stay price-only. Engine CLI: `python -m proof.hydra_engine ... --swap-spec proof/hydra_xauusd_swap.json`.
- Tests: `tests/proof/test_hydra_swap.py` (13 tests: spec values, per-night points cash,
  long/short signs, midnight accrual + equity inclusion, Wednesday×3, gap midnights, window-1
  unaffected, window-2 +0.80 → 422.40, parity harness default). TDD logs:
  `proof/results/hydra-parity/swap_red.log`, `swap_green1..3.log`.

## Important: the oracle was produced by an older EA build than `src` HEAD

`proof/results/smoke-2025-05-01_2025-05-08/manifest.json` records the expert sha256
`16440e9f…` (155,262 B, 2026-12-23 12:10). The current
`hydra-breakout-scalper/src/HydraBreakoutScalperRebuild.mq5` compiles to a different
binary (181,350 B, 2026-12-24) and differs by 389+/76− lines (L2 scan gating, step
gate on trailing, candidate lifetime, session/overfill changes, etc.).

Git history identifies `13f9f68` as the 12-23 build: its only diff to the next commit
(`ca30c5d`) is the later reverted L3 experiment. I extracted
`13f9f68:src/HydraBreakoutScalperRebuild.mq5`, compiled it with the tester's
MetaEditor (0 errors), and ran the same week with the EA recorder enabled: its
731-event trace is **identical** to the oracle build's trace (same times, events,
prices, SL/TP, volumes — only random `MakeCode()` comment codes and ticket numbers
differ). So the port targets `13f9f68`, not `src` HEAD.

The pinned oracle-build source is at the (gitignored)
`proof/results/hydra-parity/ea_build/HydraBreakoutScalperRebuild.mq5`; recover it
anywhere with `git -C ../../hydra-breakout-scalper show 13f9f68:src/HydraBreakoutScalperRebuild.mq5`.
If the `src` HEAD should be the reference instead, a fresh MT5 oracle run + re-port of
the changed rules is a separate task (the two builds are not expected to match).

## Files

| file | purpose |
|---|---|
| `proof/hydra_engine.py` | deterministic, pure-Python replay of the HF (GR) EA path. `build_config*`, `load_bars`, `run_backtest(config, bars)`, CLI. |
| `proof/hydra_parity.py` | loads the oracle report through `ingest_mt5.parse_html_report` + `reconstruct_trades`, compares trades, writes `parity.json`. CLI `python -m proof.hydra_parity`. |
| `proof/hydra_parity_suite.py` | runs every saved oracle window through `run_parity`, writes aggregate evidence; no MT5 launched. CLI `python -m proof.hydra_parity_suite`; exits 1 if any window is not `EXACT_PARITY`. |
| `tests/proof/test_hydra_engine.py` | tick path / quote convention, preset geometry, sizing, session rules, short-replay determinism, window-2 virtual-trail regressions. |
| `tests/proof/test_hydra_parity.py` | metric formulas, match/mismatch/missing-trade reporting, real report parse (95 trades), **end-to-end exact-parity regression**. |
| `tests/proof/test_hydra_parity_suite.py` | aggregate pass/fail logic (a non-exact window is never hidden). |
| `proof/hydra_xauusd_swap.json` | captured terminal-dev2 XAUUSD symbol swap spec (DerivBVI-Server-02, build 6410, points mode −45/+20, rollover Wednesday). |
| `proof/results/hydra-parity/swap_probe/` | read-only probe EA run: `swap_spec_xauusd.txt`, runner/logs (gitignored). |
| `tests/proof/test_hydra_swap.py` | swap tests: spec, points cash, midnight accrual/triple Wednesday, window-1 unchanged, window-2 +0.80 → 422.40. |
| `proof/results/hydra-parity/parity.json` | evidence (gitignored), regenerated by the command below. |
| `proof/results/hydra-parity/suite/parity_suite.json` | two-window aggregate evidence (gitignored); per-window payloads in `suite/<id>/parity.json`. |

## Commands

```powershell
# full parity run (replays the week in ~7 s and rewrites the evidence JSON)
cd C:\Users\HP\Documents\deepseek-harness\default-workspace\thai-ninja-master\fxblue-app
python -m proof.hydra_parity

# engine only (wrapper-friendly trade dicts; events excluded from the output file)
python -m proof.hydra_engine --preset tests/proof/fixtures/HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set `
  --bars-dir ..\..\hydra-breakout-scalper\_data --from 2025-05-01 --to 2025-05-08 --out proof\results\hydra-parity\engine.json

# both saved windows (original exact + window 2: entries/events exact, net exact, strict 179/181 tie); no MT5 needed
python -X utf8 -m proof.hydra_parity_suite
# price-only old behaviour:
python -X utf8 -m proof.hydra_parity_suite --no-swap
# engine CLI with the captured symbol swap spec:
python -X utf8 -m proof.hydra_engine --preset tests/proof/fixtures/HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set --bars-dir ..\..\hydra-breakout-scalper\_data --from 2025-05-08 --to 2025-05-22 --swap-spec proof\hydra_xauusd_swap.json --out proof\results\hydra-parity\engine_swap.json

# tests
python -X utf8 -m unittest tests.proof.test_hydra_engine tests.proof.test_hydra_parity -v
python -X utf8 -m unittest discover -s tests/proof -p "test_*.py" -v
```

Measured on 2026-12-26 after the parity3 fixes + swap accrual (engine `hydra-gr-hf-slice-2`):
`tests.proof.test_hydra_swap` **13/13 OK** (`swap_green3.log`); full `tests/proof` suite
**153/153 OK** in 308.9 s (run alongside the 4-worker altered-history rerun;
`swap_all_proof_tests.log`). `python -X utf8 -m proof.hydra_parity_suite` exits **1**:
window 1 EXACT_PARITY 95/95 strict; window 2 INCOMPLETE 181 trades, 181/181 entries,
179/181 strict, all summary metrics equal to the oracle including net **422.40**
(`swap_suite.log`; suite JSON under `proof/results/hydra-parity/suite/`). Dependent evidence
rerun with the captured swap spec: altered-history 100 paths, seed 20261226, workers 4 →
**92/100 profitable** (price-only was 93), worst −130.51, median 144.20, best 886.49
(`proof/results/hydra-altered-history/altered_evidence.json`, `altered_run.log`); late-fill →
PASS, numbers identical to price-only (43.42 / 46.02 / 41.47; base 69.37)
(`proof/results/hydra-late-fill/late_fill_evidence.json`). Bar benchmark untouched (does not
use this engine).

Default paths in `hydra_parity.py`: report
`proof/results/smoke-2025-05-01_2025-05-08/reports/base.htm`, preset
`tests/proof/fixtures/HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set`
(sha256 `5bd52286…`, the config the manifest records), bars
`../../hydra-breakout-scalper/_data` (M1/M15/H1/H4/D1 `.npy`).

## What the engine implements (from 13f9f68)

* 12 GR ghosts (`InitCfg` geometry: label, kind, fixed TF, L/R, offsets, SL/TP, trail
  a/t, caps, re-arm flags); label/magic/lot inputs from the preset (all 12 enabled in
  HF; all use lotMode 2).
* Closed-bar pivots for the 6 H1/M15/H4/D1 pivot strategies: `InitPivots` over 1800
  bars, `ScanPivots` at TF bar change with the EA's catch-up `missed` count; pivot
  array append order and `BestPivot` reverse scan kept as in MQL. PDB/ASR/LDN/WKL/INB
  range candidates with the EA's inside-bar / session-range / prior-day / prior-6-day
  definitions.
* Pending-order lifecycle: slot caps (SWB 6 buy / 7 sell, everything else 1/1),
  placement and broker rejection, fill detection, `ProcessSlots` order, exit
  re-arm for SWB/MOM/MAJ (same code/price, `rearmKind=2`), queued pull re-arms,
  closer-new-pivot replacement for single-slot pivot strategies (SWB excluded in
  this build), SWB staircase (`FillSwbGrid`, 240 h confirmation horizon, 30-lot
  side cap, priority OPEN checks), pending-lot budget, `MarkCode` is only a cosmetic
  seeded random code.
* Trailing as the old build: no step gate in an open session, update `logicalSL` on any
  1-cent improvement and modify the broker SL. While `_market_closed(now)` a modify is
  rejected: logicalSL still moves, `s.virt` is set, the broker SL is unchanged, and a
  virtual close succeeds only after the reopen tick. This branch is never reached in
  window 1 but fires in window 2 (the GR-INB 2025-05-08 fix). ATR break-even is off in
  the base preset.
* Sizing `equity / BalanceRef * FixedLot` floored to 0.01 lots, equity = balance +
  floating P&L at the current bid/ask, contract 100.
* Time/session rules: blackout h22/h00 and 00:00–01:14; daily 01:15 block; Friday
  15:00 pending pull to 16:00; Mon–Thu 23:05 / Sunday 23:10 rollover pulls with QBO
  re-arm at next 01:15; Sunday 23:10 SELL re-arm +40 s; PDB expiry 12:00; NFP
  15:00–16:00 news shield (pull pendings, close open trades), Friday pull;
  broker "market closed" rejections.
* `TradingAllowed` and `SpreadOK` gates (spread 0.50 ≤ 80).
* Optional XAUUSD swap accrual from a captured symbol-spec JSON (swap_mode points,
  swap_long −45 / swap_short +20 per lot-night, Wednesday ×3 rollover; default off = old
  price-only parity behaviour; see "Swap accrual").

### MT5 execution details that had to be derived from the trace (worth knowing)

These are **empirical** facts about this tester run, found by comparing the EA
recorder trace (`InpRecordData=true` copy of the base INI; CSV saved at
`proof/results/hydra-parity/mt5trace/HYDRATRACE.csv`, gitignored) with the replay:

1. **1-minute OHLC ticks**: per M1 bar four ticks at :00/:20/:40/:59. Up bar
   (`close > open`): open→low→high→close. Down bar **and doji** (`close == open`):
   open→high→low→close. (Doji was verified on 2025-05-06 11:00.)
2. **Quotes**: bid = bar value − 0.01, ask = bar value + 0.50 (effective spread 51
   points on these XAUUSD bars; ask is the nominal +0.50). Without this the first
   trailing diverges by 1 cent at 2025-05-01 18:36:40.
3. **Stop orders fill at their trigger price** (not at the overshooting tick);
   SL/TP exit at the stop/take level. Pending stop placement needs ≥ 0.20 USD
   between order price and the relevant quote (the only three `10015 invalid price`
   failures are gaps 0.17/0.18; accepted smallest gaps 0.22 buy / 0.33 sell).
   Orders whose trailed SL is within 0.20 of the new entry are rejected
   (`10016 invalid stops`, silent in the oracle because its 20-message fail log was
   already used) — this is what makes only one of two SWB slots re-arm at
   2025-05-05 14:07:40.
4. **Broker session**: "market closed" for order operations in hour 22 and
   23:00–23:04 and on Sunday before 23:10; during closed periods pending orders /
   SL/TP are not triggered either. (Evidence: the only hour-22 event all week is
   `CANCEL_FAIL INB … rc=10018` at 22:01:00; Sunday PDB `market closed` failures
   23:00–23:02; a pending fills at the 23:05 reopen; cancels/placements succeed at
   23:05 and 23:10.)
5. A cancel of a ticket already filled in the same tick's server phase returns
   `10013` (`CANCEL_FAIL INB SELL` at 2025-05-06 23:05:00).
6. The single news-driven market close is stamped 15:00:05 in the report although
   the EA request tick was 15:00:00 (price/P&L identical). That 5 s is applied to
   EA market closes only; SL/TP exits use the tick time.
7. Commission is 0 in both windows. Window 1 has no swap; window 2's GR-MOM
   2025-05-19 23:31:40 → 2025-05-20 00:20:40 deal carries swap +0.80 (modelled; see
   "Swap accrual").
8. Trailing `PositionModify` / virtual `PositionClose` calls during the closed session
   (hour 22, 23:00–23:04) are rejected; the EA keeps the old broker SL, keeps updating
   `logicalSL`, retries the close each tick, and closes at the first reopen tick's market
   price (window 2: GR-INB close 23:05:00 @ 3318.57 = reopen bid, not its 3322.68 SL).

After these rules the replay's event stream matches all **731** oracle recorder
events (PLACE 212, CANCEL 97, FILL 95, TRAIL 150, EXIT 95, REARM 55, PLACE_FAIL 20,
CANCEL_FAIL 3, NEWS_START/END 1 each, NEWS_CLOSE 1, WEEKEND_PULL 1) ignoring ticket
numbers and random comment codes. Comparison script: `proof/results/hydra-parity/cmp_events.py`
(inputs `engine_events.json`, `mt5trace/HYDRATRACE.csv`).

## Not implemented / explicitly out of scope for this slice

* **SONIC engines**: the source returns from `SonicTick` for `now >= 2025-04-01`; the
  window is May 2025, so they cannot fire. Not ported.
* **DYNAMIC mode 2** (bursts, lot factor, DynMaxPerSide) and **LOW FREQUENCY mode 1**:
  `build_config` raises `UnsupportedMode` for non-zero mode. Not ported.
* Risk shields that are off in the base preset (ZoneRisk, prop guard, daily-loss,
  shock guard, ATR break-even) are not ported; `SpreadOK`, news, sessions are.
* Generalisation is still narrow: only these two May-2025 windows were checked and
  window 2 is not trade-level exact (see remaining divergences); its recorder events are
  exact (1418/1418) after parity3. No claim for other periods/presets,
  the newer `src` HEAD rules, other spreads, brokers or tick models; live trading;
  forward tests.
* Performance: ~7 s for the week (27.5k OHLC ticks) in plain Python — right for one
  week/neighbour checks, not optimised with numba for multi-year altered-history
  reruns.

## Next steps if this is extended

1. Pin whatever reference build is wanted (oracle `13f9f68` or current `src`) before
   any further parity work; do not silently mix them.
2. Run the harness against a second, independent MT5 window/preset before trusting
   it generally; the execution-rule constants (stops level 0.20, session hours,
   5 s market-close stamp, doji path, 51-point effective spread) were inferred from
   this one week and may be broker/tester-profile specific.
3. Port SONIC / mode 1 / mode 2 only if those windows matter; re-verify rules that
   were changed after 13f9f68 before targeting current `src`.

Evidence: `proof/results/hydra-parity/parity.json` (oracle report sha256
`d241c2c4cb15c2c8…`; preset sha `5bd52286…`), `parity-2025-05-08_2025-05-22.json`,
`suite/parity_suite.json`, `proof/results/parity-window-2025-05-08_2025-05-22/manifest.json`
(report sha256 `58b5a22f…`), `hf-tests-postfix.log`, `all-proof-tests-postfix.log`,
`simulated_trades.json`, `tests_all.log`, `trace_compare.log` (all under
`proof/results/hydra-parity/` unless noted).
