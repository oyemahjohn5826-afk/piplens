# Piplens proof worker (HYDRA)

Real-execution proof worker for the rebuilt HYDRA EA. A run is only counted as
valid when `terminal64.exe` actually ran it and produced an MT5 Strategy Tester
report. No outcome is simulated or filled in by this package; failed and
timed-out runs are recorded as `failed` and excluded from profitability stats.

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
| `tests/proof/test_*.py` | unit tests for parser/writer, generation, hashes, resume, failures, gate, holdout |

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
