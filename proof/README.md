# Piplens proof worker (HYDRA)

Real-execution proof worker for the rebuilt HYDRA EA. A run is only counted as
valid when `terminal64.exe` actually ran it and produced an MT5 Strategy Tester
report. No outcome is simulated or filled in by this package; failed and
timed-out runs are recorded as `failed` and excluded from profitability stats.
The separate bar-level null benchmark (`bar_tests.py`) does simulate random
entries on historical bars; it is labelled as such and is not an execution proof.

This package is additive. It does not touch the existing PipLens UI, server,
static snapshot, or database. Local proof artefacts go to `proof/results/`,
which is gitignored.

## Files

| file | purpose |
|---|---|
| `proof/setfile.py` | read/write MT5 `.set` inputs while preserving headers, comments, line endings, encoding, and `||...` suffix |
| `proof/generator.py` | curated HYDRA HF knobs + deterministic base/48-neighbour generator and manifest |
| `proof/run_proof.py` | MT5 runner, per-run atomic state, report metric extraction, resume, holdout protocol, summary/gate |
| `proof/util.py` | sha256, strict JSON, atomic writes |
| `proof/bar_tests.py` | bar-level random-entry null benchmark on M1 bars + run report (not an execution proof) |
| `proof/forward_validation.py` | deterministic pre-registration ledger: freeze a pending forward plan, evaluate only a separately supplied forward statement, never pass early |
| `tests/proof/test_*.py` | unit tests for parser/writer, generation, hashes, resume, failures, gate, holdout, bar benchmark |

Run all commands below from the `fxblue-app` directory.

## Commands

Generator only:

```powershell
python -m proof.generator `
  --base-set ../../../hydra-breakout-scalper/presets/HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set `
  --count 49 --seed 20261226 --out-dir proof/results/generated
```

Add `--dry-run` to print the variant plan without writing anything. The
generator also accepts the UTF-8 `.txt` copy; generated `.set` files are written
as UTF-16 (a `.set` input keeps its original UTF-16 byte layout, including no
BOM in the canonical preset).

Full proof CLI (add `--limit N` for a short smoke, `--dry-run` for configs only):

```powershell
python -m proof.run_proof `
  --preset ../../../hydra-breakout-scalper/presets/HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set `
  --terminal proof/results/terminal-dev2 `
  --expert "HYDRA Rebuild\HydraBreakoutScalperRebuild.ex5" `
  --symbol XAUUSD --period M30 --from 2025-05-01 --to 2025-05-08 `
  --deposit 500 --leverage 500 --seed 20261226 --count 49 `
  --out-dir proof/results/my-proof --limit 2 --timeout-sec 600
```

Resume the same directory with `--resume` (same seed, count, preset hash,
terminal, expert, symbol, period, dates, deposit, leverage, model, execution
mode and OOS windows). Optional tester settings: `--model 1` (1 minute OHLC,
default), `--execution-mode 239` (default), `--timeout-sec 600` (default).
Use a copy of a portable terminal, never a live terminal. The CLI exits `0` when
the invocation itself completed; read `summary.gate_status` for the proof gate
(a failure is still recorded in the manifest).

## Tunable inputs and why they are in the curated set

All 28 fields below exist in the HF preset and are numeric. Neighbours move
1–3 of them by a relative delta of 5–20% (sign chosen per field), then round
to the field's precision and clamp to its safe range. Integer changes are
retried until the value differs.

| group | fields | HF base | safe range | rationale from `src/HydraBreakoutScalperRebuild.mq5` |
|---|---|---|---|---|
| balance reference | `InpBalanceRefGhostA` … `InpBalanceRefGhostL` (12) | 200.0 | 100–400 | In `CalcVolume`, lotMode 2 (the HF default) computes `raw = equity / max(BalanceRef, 0.0001) * FixedLot`. It is a relative risk-sizing denominator for each enabled GR engine. |
| sizing multiplier | `InpFixedLotGhostA` … `InpFixedLotGhostL` (12) | 0.01 | 0.005–0.02 | Same `CalcVolume` formula; in lotMode 2 this is the active multiplier (the `FixedLot` name is historical). |
| position cap | `InpMaxPositionsPerSide` | 6 | 2–12 | `MaxPosPerSide()` returns this at HF/Dynamic mode; active in `FillSwbGrid` (SWB buy cap 6 / sell cap 7) and single-slot placement guards. |
| spread guard | `InpMaxSpreadPoints` | 80 | 20–200 | Live `SpreadOK()` gate. Note: this rebuild compares raw ask−bid to this value; with the documented 0.50 USD fixed-spread profile, generated values 64–96 are non-binding. It is kept as a deliberate negative-control lever; a null outcome does not imply the pipeline failed. |
| news shield starts | `InpNewsMinutesBefore` | 30 | 5–120 | `InitNews` → `AddNews`: starts the built-in NFP/FOMC shield this many minutes before the release. |
| news shield ends | `InpNewsMinutesAfter` | 30 | 5–120 | Same `AddNews` path: end of the shield / pending-pull and optional close window. |

### Excluded from perturbation (and why)

- `InpEnableGhostA..L` — booleans (strategy membership is a structural choice).
- `InpLotModeGhostA..L`, `InpTradingMode`, `InpDyn*` — modes/enums or Dynamic-only
  experiment knobs; `InpDyn*` is not live in HF mode 0.
- `InpRiskGhostA..L` — risk percent is only read when `lotMode == 1`; the HF
  preset is lotMode 2, so changing only this field is inert.
- `InpZoneRiskPct`, `InpDailyLossLimitPct`, `InpShockGuard`, `InpShockPoints`,
  `InpShockPauseMin`, `InpBreakEvenAtr`, `InpBreakEvenLockPts`,
  `InpClusterPoints` — off/zero by default; `BreakEvenLockPts` is only used when
  `BreakEvenAtr > 0`, `ClusterPoints` only when `ZoneRiskPct > 0`. These are
  disabled-by-default risk experiments, not HF baseline behaviour.
- `InpBadFillPoints` (not implemented), `InpMaxLotPerOrder` (not referenced by
  this EA), `InpRolloverPull` (only used in Low Frequency mode 1) — inert.
- `InpFOMCWeekFilter`, `InpCongressElectionFilter`, `InpUSBankHolidayFilter`,
  `InpHolidayPause2026`, `InpUseNewsFilter`, `InpNewsSource`,
  `InpNewsOpenTrades`, `InpNewsWeekRiskMode`, `InpPropFirmMode`,
  `InpPropFirmOverallMode`, `InpPropFirmLimitAction`, news booleans — categorical
  modes/toggles, not small continuous moves. `InpPropFirm*` is disabled by
  `InpPropFirmMode=0` in any case.
- `InpMagic*`, `InpComment*`, `InpPropFirmTrackingId`, `InpWebRequest*`,
  `InpRecordFile` — magic/identity/strings/runtime I/O.
- `InpDashboardMode`, `InpTesterServerUTCWinter/Summer`,
  `InpTesterSlippagePoints`, `InpRecordData` — UI, tester-runtime, or recorder
  fields, not strategy parameters.
- Trailing distances, entry/exit offsets, session rules and per-strategy step
  sizes are compiled constants in `GhostCfg` / `InitCfg`; they are not `.set`
  inputs and cannot be varied through this interface. There are also no
  session-time numeric inputs in the preset.

## Generation algorithm and manifest

- Default `--seed 20261226`, default `--count 49`: exactly one base config plus
  48 neighbours. The base config is byte-identical to the input `.set` (and
  therefore has the same hash) when the input is UTF-16.
- Each neighbour is generated by an independent RNG stream keyed by
  `seed`, variant index, and retry index. It changes 1–3 distinct curated
  fields. A shuffled deck assigns every field as the primary lever of at least
  one neighbour, so all 28 fields are exercised.
- Duplicate full configurations are rejected; each neighbour must change at
  least one value; the base values are never modified. Floating values are
  rounded to the field precision, integer values to integers, and all stay
  inside both the ±20% relative limit and the curated safe bounds.
- `configs/base.set` + `configs/v001.set` … `configs/v048.set` are written.
  `manifest.json` records `seed`, `count`, `base_set.sha256`, the complete
  curated knob table, and for each config its id, role, relative file path,
  SHA-256, and `changed` entries (`input`, `from`, `to`, `delta_pct`).
- For a UTF-8 `.txt` source, generated `.set` files are transcoded to UTF-16
  with BOM; `base_set.sha256` remains the source `.txt` hash and the manifest
  marks `base_set.transcoded: true`.

## Runner behaviour

For each run the runner:

1. Writes a UTF-16 tester INI under `inis/<run-id>.ini` with
   `Optimization=0`, `Model=1`, `Visual=0`, `ForwardMode=0`, `ReplaceReport=1`,
   `ShutdownTerminal=1`, the requested dates/deposit/leverage and all non-empty
   inputs from that config. `Report` is a terminal-relative path under
   `proof_reports/<out-dir-id>/<run-id>` so the proof never writes to the source
   terminal.
2. Launches `terminal64.exe /portable /config:<absolute ini>` in the given
   terminal copy and waits up to `--timeout-sec`.
3. On timeout, stops only the process tree it launched (`taskkill /PID <pid>
   /T /F` on Windows) and records `failed`, `timed_out: true`. A non-zero exit,
   missing report, report smaller than 1000 bytes, or parse error cannot become a
   valid outcome. A parse failure alone does not fabricate metrics or fail the
   real execution: the run stays `valid` with `metrics.parse_error` recorded and
   null metric values, so it cannot count as profitable.
4. On a clean exit, copies the tester report into `reports/<run-id>.htm`, records
   its size and SHA-256, and parses metrics with the existing PipLens ingest
   helpers (`ingest_mt5.parse_html_report`, `reconstruct_trades`,
   `build_analytics`). The recorded metrics include `net_profit`,
   `profit_factor`, `trades`, balance/equity drawdown amount + percent, win rate,
   final balance and total return; missing fields stay `null`, with
   `parse_error` recorded when applicable. `summary.metrics_missing` exposes
   how many valid reports lacked a numeric net profit.
5. After every attempt atomically replaces `manifest.json` and `results.jsonl`
   (temp file + fsync + replace), so an interrupted batch resumes from the last
   completed run. Per-run stdout is in `logs/<run-id>.attempt<n>.log`; the
   runner appends its own status line because the terminal is a GUI executable
   and may emit no console output.

Each run record stores phase (`is`/`oos`), config id/hash, status, every attempt,
UTC start/finish, elapsed seconds, exit code, timeout flag, INI path/hash,
command, log path, report path/size/hash and metrics. The manifest also records
terminal/expert paths and SHA-256 hashes, symbol, period, dates, deposit,
leverage, model, execution mode and tester timeout.

`summary` currently contains: `planned_is`, `attempted`, `passed`, `valid`,
`failed`, `pending`, `profitable`, `profitable_pct`, `outlier_failures`,
`gate_status`, `gate_reason`, `gate_scope`, `summary_basis`,
`holdout_status`, `holdout_attestation`, `metrics_missing`.
`profitable` counts valid IS runs with numeric `net_profit > 0`;
`profitable_pct` divides by valid IS runs. Failed and pending runs are excluded
from both the numerator and denominator.

`gate_status` is an **execution-integrity gate**, not a trading verdict:

- `pass` — all `--count` planned IS runs are `valid`, zero failed, and (if OOS
  was requested) the base holdout is `executed_once` or `reused`.
- `fail` — all planned IS runs are terminal and at least one failed, or the OOS
  base holdout failed.
- `incomplete` — any planned IS run is still pending, or a requested holdout is
  still not_certified.

Profitability is reported alongside, not required for `pass`; zero/negative
neighbours remain valid evidence and show up in `profitable_pct`.

### Resume

- Without `--resume`, an existing manifest directory is refused rather than
  overwritten. With `--resume`, seed/count/preset hash/provenance must match.
- A `valid` IS run is skipped only if its config and report still exist and the
  report's SHA-256 matches the manifest. Missing or modified reports reset that
  run to pending and it is re-executed.
- `--limit N` caps how many new IS runs this invocation starts. Completed valid
  runs do not consume the limit. `failed` runs are retried on resume (attempt
  history is preserved and appended to `results.jsonl`).
- A valid holdout report is reused on resume (`holdout.status = "reused"`) only
  after the same hash check. A failed holdout is retried once the IS suite is
  complete again.

### Locked holdout protocol

Optional `--oos-from YYYY-MM-DD --oos-to YYYY-MM-DD`:

- IS runs use `--from`/`--to`; neighbours never run on OOS. The OOS window must
  be disjoint from IS (half-open tester dates).
- The base candidate is run **once** on OOS only after every planned IS run is
  valid. If `--limit` leaves IS incomplete, the holdout is not opened
  (`holdout.status = "not_certified"`). The OOS run is an extra run, not part of
  the 49 IS counts/profitability stats.
- `holdout.status` is one of `not_certified`, `executed_once`, `reused`, `failed`.
- `holdout.attestation` (and the alias `certification`) is
  `historical_not_certified` by default, even after a valid OOS execution.
  It becomes `attested_untouched` **only** with an explicit
  `--attest-holdout-untouched` flag. That flag is a user assertion, not technical
  proof; HYDRA's data is historical tester history and is never automatically
  described as untouched. No forward/live data is used.

## Verification

Unit tests (real files, generated configs, atomic state, failure accounting,
resume, gate and holdout state machine; the test executor double is confined to
`tests/proof` and is never used by the real CLI):

```powershell
python -X utf8 -m unittest discover -s tests/proof -p "test_*.py" -v
```

Last local run: **27 tests, OK**.

Real MT5 smoke (local, gitignored; exact record is in
`proof/results/smoke-2025-05-01_2025-05-08/manifest.json`): an isolated copy of
the dev2 portable terminal (`proof/results/terminal-dev2`, with a real copy of
its 1.998 GB Bases history) ran the installed rebuilt EA
`HYDRA Rebuild\HydraBreakoutScalperRebuild.ex5`, XAUUSD M30, 2025-05-01 →
2025-05-08, deposit 500 USD, leverage 1:500, Model=1 minute OHLC,
ExecutionMode=239, seed 20261226, count 49. First invocation used `--limit 2`:

| run | change | status | elapsed | net | PF | trades | balance DD | equity DD | report sha256 |
|---|---|---|---|---|---|---|---|---|---|
| base | none | valid | 21.596 s | 69.37 | 1.32 | 95 | 98.18 / 16.00% | 100.48 / 16.27% | `d241c2c4cb15c2c88a6049d65f133c5e5d380a0129ad64497709aeff20b86b0f` |
| v001 | `InpBalanceRefGhostA` 200.0→171.16 (−14.42%) | valid | 17.434 s | 74.14 | 1.32 | 95 | 109.58 / 17.54% | 111.08 / 17.67% | `67bea2696506f7c8fcc3a71c7a8851a754dd0a21684af6a373010bbe311806d8` |

Base started 2026-12-26T06:42:45Z and finished 06:43:06Z; v001 finished
06:43:24Z. Both reports exist at `reports/base.htm` (326,182 bytes) and
`reports/v001.htm` (326,192 bytes); their hashes match the manifest. Summary
after the first invocation: 2 valid / 0 failed / 47 pending, 2 profitable
(100.0% of valid), `gate_status: incomplete`.

A real `--resume --limit 1` on the same directory skipped the intact base/v001
reports, ran only `v002` (valid, 18.78 s, net 55.06, PF 1.24, 95 trades, report
sha256 `6b9b6d783bbe45f7fda4c439718a32c96a33f41a18e3543a74a125b3aee264e5`), and
left the summary at 3 valid / 0 failed / 46 pending, 3 profitable (100.0%),
`gate_status: incomplete`. No `terminal64.exe` or `metatester64.exe` processes
remained afterwards.

The installed dev2 expert hash used for this smoke is
`16440e9f903f3e4241eb3c8fdbdfca506c1c7e3dbb2114a4ce19596a2f65bf3c`; it differs
from the current `hydra-breakout-scalper/src/HydraBreakoutScalperRebuild.ex5`
hash (`3cc162aa04a59002bcfd3448694d661e5a131f909f3b61d1c26c72301eab822b`).
The smoke proves the **installed dev2** binary only; the manifest records the
exact expert hash. This 7-day window is a short slice of the documented
May-2025 HF window, so it is an execution smoke, not a statistical edge claim.

## Genuine vs not built yet

Genuine in this milestone: real generated `.set` inputs, real terminal launches
and MT5 reports with hashes, real parsed metrics, per-run atomic state, resume,
failed-run accounting, and holdout state/attestation plumbing; real smoke above.

Not built/claimed yet: the full 49-run backtest on a full-history window (only
3 IS runs on the 7-day window were executed here); ranking, selection or a
parameter-stability verdict; any OOS execution in the smoke; any certification
that historical data was untouched (the flag is only an attestation); live or
forward trading; PipLens UI/server/database integration; multi-symbol or
multi-period validation; parallel terminal pools; and freshness guarantees for
the tester history cache. The generator guarantees distinct configurations,
not distinct outcomes: lot-step rounding and the non-binding spread lever can
make some neighbours behaviourally neutral. Do not treat this smoke as
investment evidence.

## Bar-level random-entry benchmark (`proof/bar_tests.py`)

A complementary statistical check, **not** an MT5 execution proof. It asks whether
the report's entries earned more than **randomly timed entries** with the same
direction mix and the same holding-time distribution on the same XAUUSD M1 bars.

```powershell
python -m proof.bar_tests `
  --run-json public/static/runs/hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter.json `
  --bars ../../../hydra-breakout-scalper/_data/xauusd_m1.npy `
  --paths 1000 --seed 20261226 --spread 0.5 `
  --out proof/results/hydra-bar-benchmark/bar_evidence.json
```

Window defaults to `metadata.from_date` .. `metadata.to_date` (end exclusive, on the
UTC-labelled broker/server clock; report naive timestamps are treated as UTC and the
M1 `time` column is epoch seconds). Override with
`--from-date YYYY-MM-DD --to-date YYYY-MM-DD`. `--spread` is the sensitivity knob:
round-trip cost in USD per troy ounce charged to random trades (default 0.50).
Contract size is fixed at 100 (XAUUSD: 1 lot = 100 oz). `--paths` is the Monte Carlo
budget and `--seed` seeds `numpy.random.default_rng` (PCG64).

### Method and formulas

- **N** = actual closed trades in the window with valid normalized data and a
  containing M1 entry bar. Evidence reports `before_range`, `after_range`,
  `unknown_time`, `in_window`, `used`, `excluded_reasons` (bad number, non-positive
  volume/price/duration, `inconsistent_net_profit` when `net_profit` differs from
  `side*(close-open)*volume*100 + commission + swap` by more than USD 0.02, or
  `missing_entry_bar`). Unusable trades are excluded and counted, never silently kept.
- **Actual per-trade return** = `net_profit / (volume * 100 * open_price)`.
  `net_profit` is already signed by side and already includes the broker's spread,
  commission and swap, so no cost is added and no sign is applied again.
  **Actual total** = sum of those returns (equal weight per trade, no compounding).
- **Each random path**: sample N entry bars uniformly with replacement from every
  in-window bar that has a later loaded bar (all 1,087,135 window bars here; actual
  entry times are not the pool). Independently permute the actual long/short multiset
  (buy/long = +1, sell/short = -1) and the actual `duration_minutes` multiset. Enter
  at the sampled bar's **open**. Exit at the **close of the first loaded M1 bar whose
  open time is >= entry bar open + duration*60, and at least the next bar**; across
  gaps the first available bar is used. If that bar lies beyond the loaded data the
  whole path is invalid and skipped (not truncated).
- **Random per-trade return** = `side * (exit_close / entry_open - 1) - spread_usd /
  entry_open - commission_swap_rate`. `commission_swap_rate` = mean over used actual
  trades of `-(commission + swap) / (volume * 100 * open_price)` (0.000000405 here;
  notional-weighted 0.000000081 is also recorded). The 0.50 USD spread is an assumed
  round-trip cost, not a measurement.
- **Test**: `actual_total > p95` of valid random path totals passes; equality fails.
  `percentile_rank = 100*(count(random < actual) + 0.5*count(random == actual))/valid_paths`.
  Evidence JSON records schema `piplens.proof.bar_benchmark/1`, source paths and
  SHA-256, parameters (seed, paths, spread, contract), window, bar/trade counts and
  date ranges, cost assumptions, actual statistic, random distribution
  (`p05, p50, p95, p99` plus mean/std/min/max), all valid path totals, percentile,
  verdict, methodology and limitations.

### Real run: HYDRA full report window (local, gitignored artefacts)

Report `hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter.json`
(run-JSON SHA-256 `22cd148a6528e68c5f5973ec52a5dc1b2b13a4c4927e843f5e854647e6920a96`),
M1 bars `xauusd_m1.npy` (SHA-256
`f3a32a20738f2d85c12b0afc41e1f8a41980f5bff13dcf9fdf16d32489e19bc0`), seed 20261226,
1000 paths, spread USD 0.50, window 2023-11-01..2026-12-01:

| quantity | value |
|---|---|
| trades used / excluded | 4541 / 0 (2677 long, 1864 short; all entry bars matched) |
| bars loaded / in window / eligible entry bars | 1,453,848 / 1,087,135 / 1,087,135 |
| actual total return (sum) / average | 0.982406 / 0.00021634 |
| random p50 / p95 | -0.739514 / -0.592691 |
| actual percentile rank | 100.0 |
| verdict | **PASS** (actual > p95), 1000/1000 valid paths |
| runtime | 14.595 s CLI (wall 15.17 s), Python 3.13.12, numpy 2.4.2 |

Spread sensitivity (same seed/paths, 1000/1000 valid each): spread 0 -> p95
0.151540; 1.0 -> -1.335426; 2.0 -> -2.823161; all PASS at percentile 100.0. Seed
20261227 (spread 0.5) -> p95 -0.582390, percentile 100.0, PASS. Repeating the
default seed reproduced the path totals, actual statistic and comparison exactly.

Local evidence (gitignored): `proof/results/hydra-bar-benchmark/bar_evidence.json`;
log `run.log`; `sensitivity.log`; extra evidence
`bar_evidence_spread0.json`, `bar_evidence_spread1.json`, `bar_evidence_spread2.json`,
`bar_evidence_seed2.json`, `bar_evidence_repeat.json`.
Tests: `tests/proof/test_bar_tests.py` (21 tests, all passing).

### What this does and does not prove

It shows that, on this M1 series and window, the reported entries' summed normalized
returns beat 1000 uniformly timed random-entry paths that keep the same long/short
counts and holding-time distribution, after the configured round-trip spread. That
is a bar-level entry-null check only: it is not an EA replay, tick simulation,
execution audit, forward test or proof of a causal edge. It does not model sub-minute
fills, slippage, intra-bar path, overlap/concurrency, volume, ticket order,
compounding or drawdown, and it permutes direction and duration independently.

**Data caveat:** the M1 bars and the report may be different feeds/brokers. All 4541
trade open times fall inside an M1 bar, but the report open price differs from that
bar's open by a median USD 1.37 (max 76.73). Treat this as a coarse bar-level null
on an independent M1 series, not a like-for-like replay of the report's broker feed.
A long-biased engine in drifting gold can also look strong versus uniformly timed
entries; no drift adjustment is applied. Monte Carlo p95 has sampling error; one run,
one seed and one window get no multiple-testing correction. See `limitations` in the
evidence JSON.


## HYDRA HF replay engine + parity harness (2026-12-26, first slice)

`proof/hydra_engine.py` is a pure-Python replay of the HF (InpTradingMode=0) GR
engine path of the HYDRA rebuild build the smoke oracle ran (source commit
`13f9f68`, expert sha256 `16440e9f...` — NOT the newer `src` HEAD).
`proof/hydra_parity.py` compares it with the real MT5 report using the same
`ingest_mt5` parser as the worker: **95/95 trades strict-matched, net +$69.37,
PF 1.32, final $569.37 — EXACT_PARITY** on 2025-05-01..2025-05-08. The EA recorder
trace (731 events) is reproduced exactly as well. The fresh window 2025-05-08..2025-05-22 is
**181/181 entries, 1418/1418 recorder events, 179/181 strict** (the two strict misses are the
known HTML-report reconstruction tie, not a replay difference). With **XAUUSD swap accrual**
added (engine `hydra-gr-hf-slice-2`) its net also matches the oracle: **+$422.40, gross
797.58, PF 2.13, win rate 62.43%, final $922.40** (was 421.60 price-only). Swap comes from the
real terminal-dev2 XAUUSD symbol spec read back by a read-only probe EA: swap_mode=1 (points),
swap_long −45 / swap_short +20 points per lot-night, swap_rollover3days=3 (Wednesday),
point=tick_size=0.01, tick_value=$1.00 per lot-point. The one overnight oracle trade (w2 deal
301, GR-MOM SELL 0.04, profit 0.44 + swap 0.80 = 1.24) is reproduced as `profit=0.44,
swap=0.80, net_profit=1.24, balance_after=806.22`. Spec: `proof/hydra_xauusd_swap.json`;
probe evidence: `proof/results/hydra-parity/swap_probe/`. Default engine behaviour stays
price-only; the parity harness and the altered-history / late-fill CLIs attach the captured
spec (`--no-swap` gives the old price-only run). Only the one-night SELL is oracle-observed;
the long-side sign and Wednesday×3 rollover come from the symbol spec + MQL5 docs. Details,
commands, assumptions and what is NOT implemented (SONIC, LF, DYNAMIC, other windows):
[`HYDRA_ENGINE.md`](HYDRA_ENGINE.md).

Run: `python -m proof.hydra_parity` (gitignored evidence in
`proof/results/hydra-parity/parity.json`); tests in
`tests/proof/test_hydra_engine.py`, `tests/proof/test_hydra_parity.py` and
`tests/proof/test_hydra_swap.py` (13 swap tests). This section only documents the harness;
it does not change the worker/UI.

## Altered-history replay stress (`proof/altered_history.py`, 2026-12-26)

A synthetic-history stress test of the parity-tested HYDRA HF engine: **not OOS data,
not a real future, not a forecast**. One hundred altered M1 paths are replayed through
the unmodified `proof.hydra_engine.run_backtest` with the same HF fixture/config.

**Method.** Within each server/UTC day of the 2025-05-01..2025-05-08 parity window
(6,872 M1 bars across six dates), each bar is reduced to its log open→close return and
its log high/low excursions relative to the open. A stationary block bootstrap draws
geometric-length blocks (mean 30 M1 bars = 30 minutes; uniform circular start within the
same day; blocks never cross days) and rebuilds the day: the first open is anchored to
that day's original first open, every later open equals the previous reconstructed
close, high/low are the open times the source excursion factor, and OHLC are rounded to
cents. That rounding cannot break OHLC validity: for each bar high ≥ max(open, close) ≥
min(open, close) ≥ low > 0. Timestamps, bar count, gaps and the session/news clock are
unchanged; only M1 is altered (the supplied M15/H1/H4/D1 pivot bars stay original).
Paths use independent PCG64 streams from `SeedSequence(seed, spawn_key=(path, attempt))`.
A candidate is retried if its M1 fingerprint equals the base window or an earlier path,
so all 100 are distinct and the base is not one of them (all attempts = 0 here).

**Command** (from `fxblue-app`; defaults are the parity fixture/window, 100 paths, seed
20261226 and up to 4 workers):

```powershell
python -X utf8 -m proof.altered_history `
  --config tests/proof/fixtures/HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set `
  --bars-dir ..\..\hydra-breakout-scalper\_data `
  --paths 100 --seed 20261226 --workers 4 `
  --out proof\results\hydra-altered-history\altered_evidence.json
```

**Real run** (2026-12-26; evidence and log are local/gitignored):
`proof/results/hydra-altered-history/altered_evidence.json`, `altered_run.log`.

| quantity | value |
|---|---|
| window (end exclusive) | 2025-05-01 .. 2025-05-08, 6,872 M1 bars |
| base (untouched bars) | 95 trades, net +$69.37, PF 1.32, win rate 49.47%, final $569.37 |
| altered paths | 100 distinct (base excluded), seed 20261226 |
| profitable paths (net > 0) | **92 / 100 (92.00%)** |
| net worst / median / best | **−$130.51 / +$144.20 / +$886.49** |
| gate at `required_profitable_pct = 100` | **FAIL** (8 losing paths) |
| runtime | 367.4 s (4 workers) |

The eight non-profitable paths are 16, 22, 25, 29, 30, 31, 51 and 75 (nets −106.59,
−106.05, −52.65, −43.80, −110.66, −130.51, −45.03, −1.48). At the default 100% gate the
proof does **not** pass; a 92% threshold would pass (`--required-profitable-pct 92`).
These are the 2026-12-26 **swap-enabled** rerun numbers (same 100 paths, seed 20261226,
workers 4; the CLI now attaches the captured XAUUSD swap spec and the evidence records it
as `swap_spec`; the altered paths can hold positions across 00:00). The previous price-only
run was 93/100 profitable, worst −129.61, median +145.49, best +922.23. The base window
has no overnight trade, so base metrics are unchanged (95 trades, +69.37).

**Evidence (`piplens.proof.altered_history/1`).** Includes engine/preset/bar-file
SHA-256s, window, seed, method details, base metrics, all 100 `path_results` (trades,
net/gross, PF, win rate, max drawdown and pct, final balance, open positions, price
range, M1 fingerprint, elapsed), `profitable_count`/`profitable_pct`,
`worst_net`/`median_net`/`best_net`, `required_profitable_pct`, `pass`, runtime and
scope lines. PF is `null` only when gross loss is zero (not hit here);
`max_drawdown` is derived from the closed-trade balance curve (deposit then each
trade's `balance_after`), not floating/intrabar MT5 equity drawdown. Base max drawdown
on that basis is 98.18 (16.00%). The CLI exits 0 when the run completed and evidence
was written; read `pass` in the JSON. `run_altered_history(config, bars, paths=100,
seed=20261226)` is the library entry point; `workers > 1` uses a spawn pool (a one-day
serial vs 3-worker check gave identical path results).

**Limits.** Synthetic replay tests, not out-of-sample/real-future evidence. Only M1 is
altered; M15/H1/H4/D1 pivot bars stay original, so this is a path-resampling stress on
a partially fixed history, not a fully rebuilt multi-timeframe market. One week, one
preset, one engine slice; no generalization claim. Passing or failing is conditional on
this alteration model (30-bar mean blocks, per-day resampling, day-anchored opens).
Tests: `tests/proof/test_altered_history.py` (19 tests); the full proof suite was 87
tests OK and `python -X utf8 -m proof.hydra_parity` re-confirmed EXACT_PARITY (95
trades, net 69.37, PF 1.32) after the change. Logs: `tests_all.log`, `parity_after.log`,
`tdd_red.log`, `tdd_green_attempt1.log` under `proof/results/hydra-altered-history/`.

## Entry-fill latency replay (`proof/late_fill.py`, 2026-12-26)

A real bar-level delayed-entry replay on the parity-verified HYDRA HF week. It replays the
actual tick path; it does not subtract a cost or shift P&L. `proof/hydra_engine.py` gained
an optional `fill_latency_bars=N` argument on `HydraEngine` / `run_backtest` (default 0).
At 0 the result is identical to the previous engine and parity is unchanged.

**Method.** EA order logic is unchanged: pending stop orders are placed, pulled, cancelled,
re-armed and expired by the same rules. With latency N an accepted pending order becomes
fill-eligible N M1 bars (N*60 s) after its placement tick. Before eligibility it cannot fill
(a trigger touch is only counted); at the first eligible tick, if the trigger condition
already holds, it fills at that tick's actual quote (ask for a buy, bid for a sell) — the
gap/through fill. If the trigger first holds later, it fills at the pending trigger price
(the parity engine's stop-fill convention). SL/TP exits and trailing are **not** delayed;
after the actual fill the unchanged engine manages the position. Spread/cost is the parity
model (bid = bar - 0.01, ask = bar + 0.50, 51-point effective spread); no synthetic slippage
is added; commission was 0 in both oracle windows and the CLI now attaches the captured
XAUUSD swap spec (recorded as `swap_spec`; the window-1 numbers are unchanged because no
trade crosses 00:00). Orders cancelled while still ineligible
are `missed_before_eligible` and excluded from P&L. `rejected_at_placement` counts the
engine's usual price/session rejections (base run: 1363 of them too), not a latency cost.
Every accepted pending order is accounted as filled, cancelled while ineligible, cancelled
after eligibility without fill, or unfilled at end. This is an **entry-fill latency model,
not a full broker simulation**.

**Command** (from `fxblue-app`):

```powershell
python -X utf8 -m proof.late_fill `
  --config tests/proof/fixtures/HYDRA_Rebuild_Mode0_HighFrequency_orig0652.set `
  --bars-dir ..\..\hydra-breakout-scalper\_data --delays 1,2,3 --workers 4 `
  --out proof\results\hydra-late-fill\late_fill_evidence.json
```

**Real run** (2026-12-26; evidence and log are local/gitignored):
`proof/results/hydra-late-fill/late_fill_evidence.json`, `late_fill_run.log`.

| delay (M1 bars) | trades | net | PF | win rate | max DD $ (%) | final balance | filled | gap / trigger fills | triggered while ineligible |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (base, oracle reference) | 95 | +69.37 | 1.32 | 49.47% | 98.18 (16.00) | 569.37 | 95 | — | — |
| 1 | 96 | +43.42 | 1.19 | 47.92% | 104.80 (17.45) | 543.42 | 96 | 12 / 84 | 4 |
| 2 | 95 | +46.02 | 1.22 | 49.47% | 82.64 (14.13) | 546.02 | 95 | 9 / 86 | 11 |
| 3 | 91 | +41.47 | 1.18 | 53.85% | 106.74 (17.36) | 541.47 | 91 | 7 / 84 | 16 |

Accounting for delays 1/2/3 bars: pending orders placed 213/212/208; missed while ineligible
0/0/0; cancelled after eligibility without fill 97/97/97; still unfilled at end 20/20/20;
placement rejections 1363/1364/1364 (base 1363); open positions at end 0/0/0. Gross
profit/loss: 268.44/−225.02, 259.70/−213.68, 268.11/−226.64. Runtime 19.8 s with 4 workers (swap-spec rerun; same numbers as the price-only run).

**Gate outcome: PASS.** The zero-latency base equals the MT5 oracle reference (95 trades,
net 69.37, PF 1.32, 49.47% win, 569.37 final, 0 open) and all three delays net > 0. This is
not "latency is harmless": every delayed net is lower than base (43.42/46.02/41.47 vs 69.37),
PF falls (1.19/1.22/1.18 vs 1.32) and the 1-bar run closes 96 trades vs 95 (EA state diverges
after a latency-altered fill; no original trade is forced). Default `run_backtest` and
`python -X utf8 -m proof.hydra_parity` still give **EXACT_PARITY** 95/95, net 69.37, PF 1.32
after this change.

**Evidence (`piplens.proof.late_fill/1`).** `run_late_fill_suite(config, bars,
delays=(1,2,3), workers=...)` returns engine sha256 (+ config hash), preset sha256, sha256
of all five bar files plus the window's M1 fingerprint, window, delays, `latency_model`,
base row, `base_reference`, `results` / `per_delay` rows (trades, net, gross, PF, win rate,
max drawdown $ and %, final balance, open positions and the latency counters),
`criteria` / `pass`, methods and limitations. `validate_evidence(payload)` rejects
non-finite JSON, wrong schema and gate-inconsistent rows. PF is `null` only when gross loss
is 0. Max drawdown is the closed-trade balance curve (deposit then each trade's
`balance_after`), not floating/intrabar equity. The CLI exits 0 when the run completed and
evidence was written; read `pass` in the JSON.

**Tests.** `tests/proof/test_late_fill.py` (17 tests): handmade future-quote gap fill on both
sides, missed-cancel accounting, stop trigger after eligibility at trigger price, SL exit
not delayed, latency argument validation, zero-latency identical to default, determinism and
no input mutation, spawn workers == in-process, gate on positive/zero/negative net and base
mismatch, evidence schema/tampering, real full-week suite. Full proof suite: **104 tests OK
in 72.2 s** (17 new). Logs: `proof/results/hydra-late-fill/tdd_red.log`,
`tdd_green_attempt2.log`, `tests_all.log`, `parity_after.log`.

**Limits.** Bar-level MT5 "1 minute OHLC" ticks/spread, not live broker: no order queue,
variable latency, requotes, partial fills, broker slippage beyond the gap rule, commission or
swap. Only entry fills are delayed; SL/TP, trailing, news/session closes and cancellations are
not. Every pending order gets the same deterministic N-minute eligibility. Only a trigger
already true at the first eligible check fills at the future actual quote; later triggers use
the pending trigger price. Cancel-while-ineligible counts are not causal attribution (an order
might also have gone unfilled at zero latency); EA state diverges after the first changed fill.
One preset, one week, one engine slice (commit 13f9f68); in-sample replay, not OOS or live
evidence, no generalisation claim. Open positions (none here) would be excluded from
closed-trade P&L.

## Forward-validation ledger (`proof/forward_validation.py`, 2026-12-26)

This is a deterministic pre-registration ledger, not a profit forecast. `register` records what
is being tested before the forward period; `evaluate` scores a separately supplied forward
statement against that frozen plan. It never simulates, fetches, backfills or invents forward
trades, and never passes early.

### Register a candidate before the period

```powershell
python -X utf8 -m proof.forward_validation register `
  --run-json public/static/runs/hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter.json `
  --out-dir proof/results/forward-validation/hydra `
  --forward-start 2026-12-26

# MT5 HTML source instead of a RunPayload JSON:
# python -X utf8 -m proof.forward_validation register --report path\to\statement.htm `
#   --out-dir proof/results/forward-validation/<candidate> --forward-start 2026-12-26 `
#   [--proof-manifest path\to\manifest.json]
```

`register` accepts `--run-json` (PipLens RunPayload JSON) or `--report` (MT5 Strategy Tester
HTML, parsed with `ingest_mt5.parse_html_report` + `reconstruct_trades`; the HTML path needs the
existing pandas/bs4/lxml dependencies, while the JSON path is standard-library only). It writes
`<out-dir>/forward_plan.json` with `status: "pending"`, prints a summary, and refuses to
overwrite an existing plan. Options: `--forward-start YYYY-MM-DD` (default today UTC),
`--min-days` (default 30), `--min-trades` (default 30), `--min-profit-factor` (default 1.20),
`--label`, and optional `--proof-manifest`.

Frozen content: candidate run id/strategy/symbol/timeframe, source format, the submitted file's
`source_sha256` (plus the payload's declared original-report hash when present), the pre-window
baseline (closed trades whose `close_time` date is strictly before `forward_start`: trade count,
rounded sum of `net_profit`, profit factor), thresholds, window, `registered_at` UTC, label,
provenance and `provenance_limits`. `register` parses all trades to classify dates, but only
pre-start closes can enter the baseline; post-start trades are never summarised or stored in
the plan. No forward result exists in a plan.

`plan_id` is SHA-256 over the canonical JSON of every plan field except `plan_id` itself: UTF-8,
sorted keys, separators `,` and `:` with no spaces, `ensure_ascii=False`, `allow_nan=False`.
The same content re-formatted or reordered keeps the same id. Changing a threshold,
`forward_start`, `registered_at`, status or any other field without a coordinated new
registration makes the evaluator reject the file ("plan_id does not match canonical plan
content"); changing thresholds requires a new plan (new out dir, new plan_id). Plan and payload
JSON are strict: `NaN`, `Infinity`, `-Infinity`, numbers that overflow to infinity and duplicate
object keys are rejected. `registered_at` is a self-asserted UTC timestamp covered by the hash;
there is no external timestamp or notary, so the tool cannot prove registration preceded the
period for a party willing to rewrite the plan and recompute its id.

`--proof-manifest` is optional provenance for the EA/config. It accepts `ea_sha256` or
`expert_sha256` (or `provenance.ea_sha256` / `provenance.expert_sha256`) and `config_sha256`
(or `provenance.config_sha256` / `base_set.sha256`). Values must be 64-hex SHA-256; the
manifest's own SHA-256 and the field each hash came from are recorded. If there is no manifest
or no matching field, the value is null; nothing is fabricated. **The evaluator cannot verify
that the registered EA or config actually ran unless source provenance is provided**, and even
then the hashes are only as trustworthy as the supplied manifest; they are not broker or
third-party authentication.

### Evaluate a real forward statement

```powershell
python -X utf8 -m proof.forward_validation evaluate `
  --plan proof/results/forward-validation/hydra/forward_plan.json `
  --forward-file path\to\real-forward-statement.htm `
  --as-of 2027-01-25 `
  --out proof/results/forward-validation/hydra/result.json

# A RunPayload JSON from a real forward statement works the same way:
# python -X utf8 -m proof.forward_validation evaluate --plan forward_plan.json `
#   --forward-file path\to\forward-run.json --as-of 2027-01-25
```

`--forward-file` is a RunPayload JSON or an MT5 HTML report. `--as-of` is the evaluation end
and defaults to today UTC. `--out` is optional: without it the result JSON is printed to
stdout; with it the result is written atomically and a summary is printed. Exit code 0 means
the evaluation completed (read `status`); exit code 2 means an integrity error or bad input
(nothing is written). Before scoring, the plan hash is verified; when both the plan and the
forward file supply strategy, symbol or timeframe, they must match or the evaluation is an
error.

Trade accounting is explicit: a trade is included only when its `close_time` date is within
`[forward_start, as_of]` (inclusive). Trades closing before `forward_start`, or with an
`open_time` before `forward_start`, are excluded and counted as pre-window leakage; trades
closing after `as_of` are excluded and counted as post-window. `input_trades`, `included_trades`,
`pre_window_leakage` (split by close-time and open-time), `post_window_excluded` are recorded.
Aware timestamps are converted to UTC; naive timestamps keep their stated wall-clock date.
Calendar days are used, not trading days.

Status rules:

- **pending** - fewer than `min_days` elapsed calendar days (`as_of - forward_start`), or fewer
  than `min_trades` closed forward trades, or the forward data does not cover through the
  evaluation end. `stats` is null; the numbers are stored only in `provisional_stats`, and
  `pending_reasons` says why. Provisional positive metrics are not a pass.
- **passed** - all gates are met and `net_profit > 0` and `profit_factor >=
  min_profit_factor`.
- **failed** - days, trades and coverage gates are met, but net is not > 0 or PF is below the
  threshold (or undefined). `failure_reasons` says why.

Coverage is `max(declared metadata.to_date, last trade close date) >= as_of`; a statement that
ends before `as_of` stays pending even if its provisional metrics look good. A missing
`to_date` can be covered by a last trade closing on or after `as_of`. Coverage is only what
the submitted file declares or shows; it is not independent broker verification. Do not feed
the baseline RunPayload in as a forward file: this HYDRA run ends 2026-12-01, so it cannot
cover a 2026-12-26 forward window and stays pending.

Statistics: profit factor = gross positive `net_profit` / absolute gross negative
`net_profit` (recorded rounded to 4 dp; null when gross loss is zero, and null is treated as
not meeting the threshold, never as an infinite pass). Win rate = winners / trades, with
zero-P&L trades still in the denominator. Max drawdown is the largest peak-to-trough decline
in cumulative closed-trade `net_profit` starting from 0; `max_drawdown_pct` is relative to a
positive running peak only. It is not floating/intrabar equity drawdown from the deposit.

The result records `plan_id`, `evaluated_at`, `as_of`, `forward_start`, `elapsed_days`,
frozen thresholds, `criteria` (min_days, min_trades, data_coverage, net_profit_positive,
profit_factor_at_least), `stats`/`provisional_stats`, both reasons lists, accounting,
candidate metadata, `provenance` (forward `source_sha256`, format, declared payload hash,
manifest/EA/config hashes from the plan) and `provenance_limits`. Wording is deliberate:
**forward validation on a real forward statement is evidence of surviving a pre-registered
period, not a guarantee of future profit or live-trading approval.**

**Real registration (2026-12-26, local/gitignored).** Command used with default criteria:

```powershell
python -X utf8 -m proof.forward_validation register `
  --run-json public/static/runs/hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter.json `
  --out-dir proof/results/forward-validation/hydra --forward-start 2026-12-26
```

`proof/results/forward-validation/hydra/forward_plan.json`:

| field | value |
|---|---|
| status | `pending` |
| plan_id | `1fe6942487810d475ad8f0ffac1c0271952f48ff042efd4b592d1ce10800e7a9` |
| forward_start | `2026-12-26` |
| registered_at | `2026-12-26T08:50:12+00:00` |
| thresholds | min_days 30, min_trades 30, min_profit_factor 1.20 |
| candidate | HydraBreakoutScalperRebuild, XAUUSD, M30, run_id `hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter` |
| baseline (close_time < forward_start) | 4541 trades, net 2518885.04, PF 4.0075 |
| source_sha256 (submitted run JSON file) | `22cd148a6528e68c5f5973ec52a5dc1b2b13a4c4927e843f5e854647e6920a96` |
| declared_source_sha256 (original report hash inside the payload) | `36ccf3cbdd356b17afd2fe2830cd401b9d9d87fc9f92ecf23515b629f6027135` |
| EA / config provenance | null / null (no `--proof-manifest` supplied) |

No forward result has been produced for this plan and no `result.json` exists for it; status is
pending by registration only. Do not describe it as forward-validated, passed, or live-trading
approved. Log: `proof/results/forward-validation/logs/real_register_hydra.log`.

**Tests.** `tests/proof/test_forward_validation.py` (27 tests): pending plan + canonical
`plan_id`, stable id for same inputs/`now`, formatting-independent hashing, overwrite refusal,
threshold/window/time/status/id tampering rejected, strict finite JSON (NaN/Infinity,
overflow, duplicate keys), pending before min_days despite profitable trades, pending with
too few trades, pass/fail criteria, exact PF boundary, zero-gross-loss PF null -> failed,
pre-open/pre-close/post-window exclusion counts, coverage through evaluation end, UTC date
defaults, aware timestamp conversion and inclusive boundaries, manifest EA/config provenance
and limits, candidate metadata mismatch, HTML register+evaluate through `ingest_mt5`, CLI
round-trip and tamper exit code, no input mutation. Logs (local/gitignored):
`proof/results/forward-validation/logs/tdd_red.log`, `tdd_green.log`,
`full_proof_suite.log`. Full proof suite (after this change): **131 tests OK in 74.175 s**
(27 new); command `python -X utf8 -m unittest discover -s tests/proof -p "test_*.py" -v`.

**Limits.** Evidence only about the submitted statement and its declared period, not a
guarantee and not live-trading approval. The evaluator cannot verify that the EA/config
actually ran unless source provenance is provided; hashes are supplied, not authenticated,
and plan registration time is self-asserted (a rewritten plan with a recomputed id is simply
a new plan). Coverage trusts the file's `to_date`/last trade date, not a broker feed. Pending
metrics are provisional and must not be reported as validation. Closed trades only: open
positions and floating P&L are excluded; naive timestamps are taken at their stated date;
calendar days, not trading days. PF is null and fails when there is no losing trade. Drawdown
is a simple cumulative closed-trade P&L curve, not intrabar/equity drawdown. Registration
retains only baseline aggregates, so later evaluation cannot recover trades the forward file
omits; it does not audit the broker statement's authenticity or completeness.
