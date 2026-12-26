// Pure proof-manifest validation, storage and gate derivation. No React, no network.
// A worker manifest is untrusted JSON: everything rendered is normalised string/number data.
export const PROOF_SCHEMA = 'piplens.proof.manifest/1'
// A complete 49-run worker manifest is roughly 300 KB (attempts repeat run fields). 2 MB accepts
// that while still bounding what one pasted file / localStorage entry can consume.
export const MAX_PROOF_CHARS = 2_000_000

export type GateStatusName = 'pass' | 'fail' | 'insufficient'
export type ProofChange = { input: string; from: string; to: string; delta_pct: number | null }
export type ProofRow = {
  id: string
  role: string
  status: 'valid' | 'failed' | 'pending'
  changed: ProofChange[]
  net: number | null
  profit_factor: number | null
  trades: number | null
  elapsed_sec: number | null
  report_sha256: string | null
  report_file: string
  error: string
}
export type ProofHoldout = {
  requested: boolean
  status: string
  attestation: string
  reason: string
  oos_from: string | null
  oos_to: string | null
  report_sha256: string | null
}
export type ProofSummary = {
  planned_is: number
  valid: number
  failed: number
  pending: number
  profitable: number
  profitable_pct: number | null
  gate_status: string
  gate_reason: string
  metrics_missing: number | null
}
export type ProofManifest = {
  schema: string
  created_utc: string
  updated_utc: string
  seed: number | null
  count: number | null
  expertBasename: string
  expertSha256: string
  terminalBasename: string
  terminalSha256: string
  symbol: string
  period: string
  from_date: string
  to_date: string
  deposit: number | null
  leverage: number | null
  summary: ProofSummary
  holdout: ProofHoldout
  rows: ProofRow[]
}
export type ProofGateMetric = { label: string; value: number | string | null; unit: string; format: 'money' | 'percent' | 'ratio' | 'integer' | 'number' | 'text' | 'date' }
export type ProofGateCounts = { planned: number; valid: number; failed: number; pending: number; profitable: number; profitablePct: number | null }
export type ProofGateView = {
  status: GateStatusName
  counts: ProofGateCounts
  requiredGrid: number
  requiredPct: number
  summary: string
  limitation: string
  method: string
  subtitle: string
  metrics: ProofGateMetric[]
  rows: ProofRow[]
  windowMismatch: boolean
  mismatchMessage: string
}
export type HoldoutAssessment = { attested: boolean; label: string }
export type ProofStorage = {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
function text(value: unknown): string | null {
  return typeof value === 'string' ? value : null
}
function finite(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}
function nonNegativeInt(value: unknown): number | null {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : null
}
function clip(value: string, max: number): string {
  return value.length > max ? `${value.slice(0, max)}…` : value
}
function displayValue(value: unknown): string {
  if (typeof value === 'string') return value
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return ''
}
export function basename(value: unknown): string {
  const parts = (text(value) ?? '').split(/[\\/]+/).filter(Boolean)
  return parts.length ? clip(parts[parts.length - 1], 160) : ''
}
function errorText(error: unknown): string {
  return clip(error instanceof Error ? error.message : String(error), 180)
}

/**
 * Parse + validate a manifest produced by proof/run_proof.py. Throws a readable Error.
 * Counts are recomputed from runs and must agree with summary; config ids and record hashes must agree.
 */
export function parseProofManifest(input: string): ProofManifest {
  if (typeof input !== 'string') throw new Error('Proof manifest must be JSON text.')
  if (input.length > MAX_PROOF_CHARS) {
    throw new Error(`Proof manifest is too large (${Math.ceil(input.length / 1024)} KB). The limit is ${Math.round(MAX_PROOF_CHARS / 1024)} KB.`)
  }
  let raw: unknown
  try {
    raw = JSON.parse(input)
  } catch {
    throw new Error('This file is not valid JSON. Choose the manifest.json produced by the MT5 proof worker.')
  }
  if (!isRecord(raw)) throw new Error('Proof manifest must be a JSON object produced by the MT5 proof worker.')
  if (raw.schema !== undefined && raw.schema !== PROOF_SCHEMA) {
    throw new Error(`Unsupported proof manifest schema ${clip(JSON.stringify(raw.schema) ?? String(raw.schema), 80)}. Expected ${PROOF_SCHEMA}.`)
  }
  const schema = PROOF_SCHEMA

  if (!isRecord(raw.provenance)) throw new Error('Proof manifest is missing its provenance metadata.')
  const prov = raw.provenance
  const fromDate = text(prov.from_date)
  const toDate = text(prov.to_date)
  if (!fromDate || !toDate) throw new Error('Proof manifest provenance is missing its data window (from_date / to_date).')

  if (!Array.isArray(raw.configs) || raw.configs.length === 0) throw new Error('Proof manifest is missing its configs list.')
  if (raw.configs.length > 1000) throw new Error('Proof manifest has too many configs to read safely.')
  const configs: Array<{ id: string; role: string; sha256: string; changed: ProofChange[] }> = []
  const configIds = new Set<string>()
  raw.configs.forEach((item: unknown, index: number) => {
    if (!isRecord(item)) throw new Error(`Config #${index + 1} in the proof manifest is not an object.`)
    const id = text(item.id)
    if (!id) throw new Error(`Config #${index + 1} in the proof manifest has no id.`)
    if (id.length > 120) throw new Error('A config id in the proof manifest is too long.')
    if (configIds.has(id)) throw new Error(`Proof manifest has a duplicate config id: ${id}.`)
    configIds.add(id)
    const changedRaw = item.changed === undefined || item.changed === null ? [] : item.changed
    if (!Array.isArray(changedRaw)) throw new Error(`Config ${id} has an invalid changed-input list.`)
    const changed: ProofChange[] = []
    for (const entry of changedRaw.slice(0, 50)) {
      if (!isRecord(entry)) throw new Error(`Config ${id} has an invalid changed-input entry.`)
      const input = text(entry.input)
      if (!input) throw new Error(`Config ${id} has a changed-input entry without an input name.`)
      changed.push({
        input: clip(input, 160),
        from: clip(displayValue(entry.from), 80),
        to: clip(displayValue(entry.to), 80),
        delta_pct: finite(entry.delta_pct),
      })
    }
    configs.push({
      id, role: clip(text(item.role) ?? '', 40), sha256: text(item.sha256) ?? '', changed,
    })
  })

  const runEntries: Array<{ key: string; run: Record<string, unknown> }> = []
  const runsAreObject = isRecord(raw.runs)
  if (Array.isArray(raw.runs)) {
    raw.runs.forEach((item: unknown, index: number) => {
      if (!isRecord(item)) throw new Error(`Run record #${index + 1} in the proof manifest is not an object.`)
      runEntries.push({ key: text(item.id) ?? '', run: item })
    })
  } else if (runsAreObject) {
    for (const [key, item] of Object.entries(raw.runs as Record<string, unknown>)) {
      if (!isRecord(item)) throw new Error(`Run record ${key || '(no id)'} in the proof manifest is not an object.`)
      runEntries.push({ key, run: item })
    }
  } else {
    throw new Error('Proof manifest is missing its runs records.')
  }

  const isRuns = new Map<string, Record<string, unknown>>()
  for (const { key, run } of runEntries) {
    const phase = run.phase === undefined ? 'is' : run.phase
    if (phase === 'oos') continue // the holdout run is reported by manifest.holdout, not in IS counts
    if (phase !== 'is') throw new Error(`Run ${key || '(no id)'} has an unrecognized phase in the proof manifest.`)
    const id = text(run.id) ?? key
    const configId = text(run.config_id) ?? id
    const status = text(run.status)
    if (!id || !configIds.has(configId)) throw new Error(`Run ${id || '(no id)'} refers to an unknown config id ${configId || '(missing)'}.`)
    if (runsAreObject && key !== id) throw new Error(`Run key ${key || '(no id)'} does not match its id ${id}.`)
    if (id !== configId) throw new Error(`Run ${id} config_id ${configId} does not match its id.`)
    if (status !== 'valid' && status !== 'failed' && status !== 'pending') {
      throw new Error(`Run ${id} has an unrecognized status ${clip(JSON.stringify(status) ?? String(status), 40)}.`)
    }
    if (isRuns.has(configId)) throw new Error(`Proof manifest has more than one IS run record for config ${configId}.`)
    isRuns.set(configId, run)
  }

  const rows: ProofRow[] = []
  let valid = 0
  let failed = 0
  let pending = 0
  let profitable = 0
  for (const cfg of configs) {
    const run = isRuns.get(cfg.id)
    if (!run) {
      pending += 1
      rows.push({ id: cfg.id, role: cfg.role, status: 'pending', changed: cfg.changed, net: null, profit_factor: null, trades: null, elapsed_sec: null, report_sha256: null, report_file: '', error: '' })
      continue
    }
    const status = text(run.status) as 'valid' | 'failed' | 'pending'
    const runConfigHash = text(run.config_sha256)
    if (runConfigHash !== null && cfg.sha256 && runConfigHash !== cfg.sha256) {
      throw new Error(`Run ${cfg.id} config hash does not match its config entry in the proof manifest.`)
    }
    const attempts = Array.isArray(run.attempts) ? run.attempts.filter(isRecord) : []
    const lastAttempt = attempts.length ? attempts[attempts.length - 1] : null
    const topMetrics = isRecord(run.metrics) ? run.metrics : null
    const attemptMetrics = lastAttempt && isRecord(lastAttempt.metrics) ? lastAttempt.metrics : null
    const metrics = topMetrics ?? attemptMetrics
    const net = metrics ? finite(metrics.net_profit) : null
    const profitFactor = metrics ? finite(metrics.profit_factor) : null
    const trades = metrics ? finite(metrics.trades) : null
    if (status === 'valid') {
      valid += 1
      if (net !== null && net > 0) profitable += 1
    } else if (status === 'failed') failed += 1
    else pending += 1
    const elapsed = finite(run.elapsed_sec) ?? (lastAttempt ? finite(lastAttempt.elapsed_sec) : null)
    const sha = text(run.report_sha256) ?? (lastAttempt ? text(lastAttempt.report_sha256) : null)
    const runError = text(run.error) ?? (lastAttempt ? text(lastAttempt.error) : null) ?? (run.timed_out === true ? 'timed out' : '')
    rows.push({
      id: cfg.id, role: cfg.role, status, changed: cfg.changed, net, profit_factor: profitFactor, trades,
      elapsed_sec: elapsed, report_sha256: sha,
      report_file: basename(text(run.report_path) ?? (lastAttempt ? text(lastAttempt.report_path) : null)),
      error: clip(runError, 240),
    })
  }

  if (!isRecord(raw.summary)) throw new Error('Proof manifest is missing its summary.')
  const s = raw.summary
  const planned = nonNegativeInt(s.planned_is)
  const sValid = nonNegativeInt(s.valid)
  const sFailed = nonNegativeInt(s.failed)
  const sPending = nonNegativeInt(s.pending)
  const sProfitable = nonNegativeInt(s.profitable)
  if (planned === null || sValid === null || sFailed === null || sPending === null || sProfitable === null) {
    throw new Error('Proof manifest summary counts are missing or not whole numbers.')
  }
  if (planned !== configs.length) throw new Error(`Proof manifest summary planned_is (${planned}) does not match its ${configs.length} configs.`)
  if (raw.count !== undefined && raw.count !== planned) throw new Error(`Proof manifest top-level count (${String(raw.count)}) does not match planned IS runs (${planned}).`)
  if (sValid !== valid || sFailed !== failed || sPending !== pending) {
    throw new Error(`Proof manifest summary counts are inconsistent with its run records (summary valid/failed/pending ${sValid}/${sFailed}/${sPending}; runs ${valid}/${failed}/${pending}).`)
  }
  if (sProfitable !== profitable) {
    throw new Error(`Proof manifest summary profitable count (${sProfitable}) is inconsistent with valid run metrics (${profitable}).`)
  }
  const computedPct = valid ? Math.round((profitable / valid) * 10000) / 100 : null
  const sPct = s.profitable_pct
  let pctOk: boolean
  if (computedPct === null) pctOk = sPct === null || sPct === undefined || sPct === 0
  else pctOk = typeof sPct === 'number' && Number.isFinite(sPct) && Math.abs(sPct - computedPct) <= 0.011
  if (!pctOk) throw new Error(`Proof manifest summary profitable_pct (${String(sPct)}) is inconsistent with valid run metrics (${computedPct ?? '—'}).`)
  if (s.attempted !== undefined && nonNegativeInt(s.attempted) !== valid + failed) {
    throw new Error('Proof manifest summary attempted count is inconsistent with its run records.')
  }
  if (s.passed !== undefined && nonNegativeInt(s.passed) !== valid) {
    throw new Error('Proof manifest summary passed count is inconsistent with its run records.')
  }
  const summary: ProofSummary = {
    planned_is: planned, valid: sValid, failed: sFailed, pending: sPending, profitable: sProfitable,
    profitable_pct: computedPct,
    gate_status: clip(text(s.gate_status) ?? 'not_recorded', 40),
    gate_reason: clip(text(s.gate_reason) ?? '', 300),
    metrics_missing: nonNegativeInt(s.metrics_missing),
  }

  const holdoutRaw = isRecord(raw.holdout) ? raw.holdout : {}
  const oos = isRecord(holdoutRaw.oos) ? holdoutRaw.oos : null
  const holdout: ProofHoldout = {
    requested: holdoutRaw.requested === true,
    status: clip(text(holdoutRaw.status) ?? text(s.holdout_status) ?? 'not_recorded', 60),
    attestation: clip(text(holdoutRaw.attestation) ?? text(s.holdout_attestation) ?? 'not_recorded', 60),
    reason: clip(text(holdoutRaw.reason) ?? '', 300),
    oos_from: text(oos?.from_date),
    oos_to: text(oos?.to_date),
    report_sha256: text(holdoutRaw.report_sha256),
  }

  return {
    schema,
    created_utc: clip(text(raw.created_utc) ?? '', 60),
    updated_utc: clip(text(raw.updated_utc) ?? '', 60),
    seed: finite(raw.seed),
    count: planned,
    expertBasename: basename(prov.expert) || basename(prov.expert_path) || 'unknown EA',
    expertSha256: text(prov.expert_sha256) ?? '',
    terminalBasename: basename(prov.terminal_exe) || basename(prov.terminal) || '',
    terminalSha256: text(prov.terminal_exe_sha256) ?? '',
    symbol: clip(text(prov.symbol) ?? '—', 40),
    period: clip(text(prov.period) ?? '—', 20),
    from_date: fromDate,
    to_date: toDate,
    deposit: finite(prov.deposit),
    leverage: finite(prov.leverage),
    summary, holdout, rows,
  }
}

/** Is the manifest's holdout actually executed AND marked attested untouched (a user assertion)? */
export function assessHoldout(holdout: { status?: unknown; attestation?: unknown } | null | undefined): HoldoutAssessment {
  const status = text(holdout?.status) ?? 'unknown'
  const attestation = text(holdout?.attestation) ?? 'unknown'
  const executed = status === 'executed_once' || status === 'reused' || status === 'attested_untouched'
  const attested = executed && attestation === 'attested_untouched'
  if (attested) {
    return {
      attested: true,
      label: `Holdout executed (${status}) and marked attested_untouched — a user assertion, not independently verified; it is not a 1:1 untouched holdout guarantee.`,
    }
  }
  return {
    attested: false,
    label: `Holdout not certified untouched (status: ${status}; attestation: ${attestation}). Historical holdout evidence is not a certified out-of-sample result.`,
  }
}

function dateKey(value: unknown): string {
  return (text(value) ?? '').trim().slice(0, 10)
}
function two(n: number): string {
  return n.toFixed(2)
}

/**
 * The parameter_grid gate derived from real IS proof runs. It deliberately ignores the worker's
 * execution-integrity gate_status: profitability against the report's own threshold is required too.
 */
export function deriveProofGate(
  manifest: ProofManifest,
  config?: { required_grid_size?: number | null; required_profitable_pct?: number | null } | null,
  run?: { from_date?: string | null; to_date?: string | null } | null,
): ProofGateView {
  const gridValue = finite(config?.required_grid_size)
  const requiredGrid = gridValue !== null && gridValue >= 1 ? Math.floor(gridValue) : 49
  const pctValue = finite(config?.required_profitable_pct)
  const requiredPct = pctValue !== null && pctValue >= 0 ? pctValue : 100
  const s = manifest.summary
  const planned = s.planned_is
  const valid = s.valid
  const failed = s.failed
  const pending = s.pending
  const profitable = s.profitable
  const profitablePct = s.profitable_pct
  const pctPass = profitablePct !== null && profitablePct >= requiredPct
  const windowLabel = `${manifest.from_date}→${manifest.to_date}`
  const rFromRaw = text(run?.from_date) ?? ''
  const rToRaw = text(run?.to_date) ?? ''
  const reportWindowLabel = rFromRaw || rToRaw ? `${rFromRaw || '—'}→${rToRaw || '—'}` : ''
  const windowMismatch = !!reportWindowLabel && (dateKey(manifest.from_date) !== dateKey(rFromRaw) || dateKey(manifest.to_date) !== dateKey(rToRaw))
  const mismatchMessage = windowMismatch
    ? `Proof window ${windowLabel} differs from this run’s report period ${reportWindowLabel}; evidence is not for the full report period.`
    : ''

  let status: GateStatusName
  if (failed > 0) status = 'fail'
  else if (valid >= requiredGrid && !pctPass) status = 'fail'
  else if (valid === planned && valid >= requiredGrid && failed === 0 && pctPass) status = 'pass'
  else status = 'insufficient'

  const pctText = profitablePct === null ? '—' : `${two(profitablePct)}%`
  const attached = `Real-execution proof attached for ${windowLabel}.`
  let summary: string
  if (status === 'pass') {
    summary = `${valid}/${planned} real MT5 neighbour runs valid; ${profitable}/${valid} profitable (${pctText}). ${attached}`
  } else if (failed > 0) {
    summary = `${valid}/${planned} real MT5 neighbour runs valid; ${failed} failed; ${profitable}/${valid} profitable (${pctText}). A failed run prevents this parameter-neighbourhood gate from passing. ${attached}`
  } else if (valid >= requiredGrid && !pctPass) {
    summary = `${valid}/${planned} real MT5 neighbour runs valid; ${profitable}/${valid} profitable (${pctText}), below the required ${requiredPct}%. ${attached}`
  } else if (valid === 0) {
    summary = `0/${planned} real MT5 neighbour runs valid yet; ${failed} failed, ${pending} pending. ${attached.replace(/\.$/, '')}; INCOMPLETE — the gate is not upgraded.`
  } else {
    summary = `${valid}/${planned} real MT5 neighbour runs valid so far (${requiredGrid} required); ${pending} pending, ${failed} failed; ${profitable}/${valid} profitable (${pctText}). ${attached.replace(/\.$/, '')}; INCOMPLETE — the gate is not upgraded.`
  }
  if (mismatchMessage) summary += ` ${mismatchMessage}`

  const limitation = (
    'Real MT5 Strategy Tester reruns were used for these parameter-neighbourhood results rather than stored-report counting. ' +
    `Scope remains limited to parameter variability across the tested in-sample configurations and proof window (${windowLabel}): ` +
    'this is not proof of tunability, a profitable parameter plateau, or untouched out-of-sample performance. ' +
    'Existing bar/tick, random-entry, late-fill and forward-validation limits remain.' +
    (windowMismatch ? ' The proof window differs from this run’s full report period, so this gate does not cover the full report period.' : '')
  )
  const method = (
    'Derived from the attached proof manifest IS runs: valid = runs with status valid; profitable = valid runs whose parsed ' +
    'net_profit is a finite number > 0; failed and pending runs are excluded from the profitability percentage. ' +
    `Pass iff valid == planned_is, valid >= required_grid_size (report.config, default 49; here ${requiredGrid}), failed == 0, ` +
    `and profitable_pct >= required_profitable_pct (report.config, default 100; here ${requiredPct}%). ` +
    'The worker gate_status is execution-integrity only and is not used as the trading gate. Rows come from manifest configs + runs.'
  )
  const metrics: ProofGateMetric[] = [
    { label: 'Available settings', value: `${valid} / ${planned}`, unit: 'settings', format: 'text' },
    { label: 'Required settings', value: requiredGrid, unit: 'settings', format: 'integer' },
    { label: 'Profitable settings', value: `${profitable} / ${valid}`, unit: 'settings', format: 'text' },
    { label: 'Profitable %', value: profitablePct, unit: '%', format: 'percent' },
    { label: 'Required profitable %', value: requiredPct, unit: '%', format: 'percent' },
    { label: 'Failed runs', value: failed, unit: 'runs', format: 'integer' },
    { label: 'Pending runs', value: pending, unit: 'runs', format: 'integer' },
  ]
  return {
    status,
    counts: { planned, valid, failed, pending, profitable, profitablePct },
    requiredGrid, requiredPct,
    summary, limitation, method,
    subtitle: `Real MT5 proof attached — ${valid}/${planned} valid IS runs, ${requiredGrid} required, window ${windowLabel}`,
    metrics, rows: manifest.rows, windowMismatch, mismatchMessage,
  }
}

/**
 * Render-time override: replaces only parameter_grid, recomputes the verdict counts and returns a new
 * report. Other gates are passed through untouched. The input report is never mutated.
 */
export function applyProofGate<T extends {
  gates: any[]
  passed: number
  failed: number
  insufficient: number
  verdict: string
  config?: any
  run?: any
}>(report: T, manifest: ProofManifest): T {
  if (!report || !Array.isArray(report.gates)) return report
  const view = deriveProofGate(manifest, report.config, report.run)
  let touched = false
  const gates = report.gates.map(gate => {
    if (!gate || gate.id !== 'parameter_grid') return gate
    touched = true
    return {
      ...gate,
      status: view.status,
      summary: view.summary,
      limitation: view.limitation,
      method: view.method,
      subtitle: view.subtitle,
      metrics: view.metrics,
      rows: view.rows,
      base: undefined,
      available_count: view.counts.valid,
      required_grid_size: view.requiredGrid,
      profitable_count: view.counts.profitable,
      profitable_pct: view.counts.profitablePct,
      required_profitable_pct: view.requiredPct,
      proof_mode: true,
      proof_rows: view.rows,
      proof_window_mismatch: view.windowMismatch,
      proof_mismatch_message: view.mismatchMessage,
    }
  })
  if (!touched) return report
  const passed = gates.filter(g => g && g.status === 'pass').length
  const failed = gates.filter(g => g && g.status === 'fail').length
  const insufficient = gates.filter(g => g && g.status === 'insufficient').length
  const verdict = failed > 0 ? 'REJECT' : insufficient > 0 ? 'HOLD' : 'ADVANCE'
  return { ...report, gates, passed, failed, insufficient, verdict } as T
}

export function proofStorageKey(runId: string): string {
  return `piplens.proof.${runId}`
}

function getStorage(storage?: ProofStorage): ProofStorage {
  if (storage) return storage
  try {
    if (typeof window === 'undefined' || !window.localStorage) throw new Error('unavailable')
    return window.localStorage
  } catch {
    throw new Error('Browser local storage is unavailable, so proof evidence cannot be saved on this device.')
  }
}

/** Load this run's stored proof. Invalid/corrupt storage is reported, never silently trusted. */
export function loadStoredProof(runId: string, storage?: ProofStorage): { manifest: ProofManifest | null; error: string } {
  let raw: string | null
  try {
    raw = getStorage(storage).getItem(proofStorageKey(runId))
  } catch (error) {
    return { manifest: null, error: `Stored proof evidence could not be read: ${errorText(error)}` }
  }
  if (!raw) return { manifest: null, error: '' }
  try {
    return { manifest: parseProofManifest(raw), error: '' }
  } catch (error) {
    return { manifest: null, error: `Stored proof evidence could not be loaded: ${errorText(error)}` }
  }
}

/** Validate and persist a worker manifest for one run. Throws a readable Error on validation/quota failure. */
export function storeProofText(runId: string, input: string, storage?: ProofStorage): void {
  const manifest = parseProofManifest(input)
  let payload = input
  try {
    const raw = JSON.parse(input)
    if (isRecord(raw) && raw.schema === undefined) {
      raw.schema = manifest.schema
      payload = JSON.stringify(raw)
    }
  } catch {
    // parseProofManifest above already rejected invalid JSON
  }
  try {
    getStorage(storage).setItem(proofStorageKey(runId), payload)
  } catch (error) {
    throw new Error(`Could not save the proof manifest to this browser’s local storage (quota exceeded or storage unavailable): ${errorText(error)}`)
  }
}

export function removeStoredProof(runId: string, storage?: ProofStorage): void {
  try {
    getStorage(storage).removeItem(proofStorageKey(runId))
  } catch (error) {
    throw new Error(`Could not remove the stored proof manifest: ${errorText(error)}`)
  }
}

// ---------------------------------------------------------------------------
// Bar-history random-entry benchmark evidence (proof/bar_tests.py). Untrusted
// JSON again: validate everything, recompute the comparison from path_totals,
// and keep only basenames/short-safe data for rendering.
// ---------------------------------------------------------------------------
export const BAR_BENCHMARK_SCHEMA = 'piplens.proof.bar_benchmark/1'
// The real evidence is ~35 KB (1000 path totals). 500 KB leaves room for larger path budgets
// while bounding what one attached file / localStorage entry can consume.
export const MAX_BAR_PROOF_CHARS = 500_000

export type BarDistribution = {
  mean: number
  std: number
  min: number
  p05: number
  p50: number
  p95: number
  p99: number
  max: number
}
export type BarBenchmark = {
  schema: string
  generated_at: string
  window: { from_date: string; to_date: string; start: string; end: string; applies_to: string }
  sources: {
    run_report: { basename: string; sha256: string }
    bars: { basename: string; sha256: string }
  }
  bars: { count_loaded: number; count_in_window: number; eligible_entry_bars: number }
  trades: { total_in_report: number; used: number; long: number; short: number }
  parameters: { paths: number; seed: number; spread_usd: number; contract_size: number; prng: string }
  costs: {
    contract_size: number
    spread_usd_per_oz_round_trip: number
    commission_swap_rate_mean: number
    commission_swap_rate_notional_weighted: number
    actual_total_commission_usd: number
    actual_total_swap_usd: number
    mean_spread_fraction_over_actual_entry_prices: number
  }
  actual: {
    n: number
    total_return: number
    avg_return: number
    wins: number
    losses: number
    min_trade_return: number
    max_trade_return: number
    total_notional_usd: number
    total_net_profit_usd: number
  }
  random: {
    paths_requested: number
    paths_valid: number
    paths_invalid: number
    invalid_trade_count: number
    distribution: BarDistribution
    path_totals: number[]
  }
  comparison: {
    distribution: BarDistribution
    p95: number
    percentile_rank: number
    pass: boolean
    verdict: 'pass' | 'fail'
    pass_rule: string
  }
  methodology: Record<string, string>
  limitations: string[]
  elapsed_seconds: number
}
export type BarGateView = {
  status: 'pass' | 'fail'
  title: string
  subtitle: string
  summary: string
  limitation: string
  method: string
  metrics: ProofGateMetric[]
  actual: number
  p95: number
  p50: number
  p99: number
  percentileRank: number
  pathsValid: number
  pathsRequested: number
  tradesUsed: number
  barsUsed: number
  seed: number
  spreadUsd: number
  elapsedSeconds: number
  windowMismatch: boolean
  mismatchMessage: string
  caveat: string
}

const BAR_DISTRIBUTION_KEYS: Array<keyof BarDistribution> = ['mean', 'std', 'min', 'p05', 'p50', 'p95', 'p99', 'max']
const BAR_METHOD_KEYS = [
  'hypothesis', 'sampling', 'directions', 'holding_time', 'entry', 'exit', 'aggregation',
  'actual_return', 'random_return', 'commission_swap_rate', 'pass_rule', 'percentile_rank', 'determinism',
] as const

function barRecord(value: unknown, label: string): Record<string, unknown> {
  if (!isRecord(value)) throw new Error(`Bar benchmark is missing its ${label} object.`)
  return value
}
function barNumber(value: unknown, label: string): number {
  const n = finite(value)
  if (n === null) throw new Error(`Bar benchmark ${label} must be a finite number.`)
  return n
}
function barPositive(value: unknown, label: string): number {
  const n = barNumber(value, label)
  if (n < 0) throw new Error(`Bar benchmark ${label} cannot be negative.`)
  return n
}
function barInteger(value: unknown, label: string): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value)) {
    throw new Error(`Bar benchmark ${label} must be a whole number.`)
  }
  return value
}
function barCount(value: unknown, label: string, min = 0): number {
  const n = barInteger(value, label)
  if (n < min) throw new Error(`Bar benchmark ${label} must be a whole number ≥ ${min}.`)
  return n
}
function barText(value: unknown, label: string, max: number): string {
  if (typeof value !== 'string' || !value.trim()) throw new Error(`Bar benchmark is missing its ${label} text.`)
  return clip(value.trim(), max)
}
function barDate(value: unknown, label: string): string {
  const v = barText(value, label, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(v) || !Number.isFinite(Date.parse(`${v}T00:00:00Z`))) {
    throw new Error(`Bar benchmark ${label} must be a YYYY-MM-DD date.`)
  }
  return v
}
function barClose(a: number, b: number, tolerance = 1e-9): boolean {
  return Math.abs(a - b) <= Math.max(1e-12, tolerance * Math.max(1, Math.abs(a), Math.abs(b)))
}
function barFixed(value: number, digits = 4): string {
  return value.toFixed(digits)
}
function barCountText(value: number): string {
  return value.toLocaleString('en-US', { maximumFractionDigits: 0 })
}
function barQuantile(sorted: number[], q: number): number {
  const pos = (sorted.length - 1) * q
  const lo = Math.floor(pos)
  const hi = Math.ceil(pos)
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo)
}
function barComputedDistribution(sorted: number[]): BarDistribution {
  const mean = sorted.reduce((sum, value) => sum + value, 0) / sorted.length
  const variance = sorted.reduce((sum, value) => sum + (value - mean) ** 2, 0) / sorted.length
  return {
    mean,
    std: Math.sqrt(variance),
    min: sorted[0],
    p05: barQuantile(sorted, 0.05),
    p50: barQuantile(sorted, 0.5),
    p95: barQuantile(sorted, 0.95),
    p99: barQuantile(sorted, 0.99),
    max: sorted[sorted.length - 1],
  }
}
function barReadDistribution(value: unknown, label: string): BarDistribution {
  const raw = barRecord(value, label)
  const out = {} as BarDistribution
  for (const key of BAR_DISTRIBUTION_KEYS) out[key] = barNumber(raw[key], `${label}.${key}`)
  return out
}
function barReadSource(value: unknown, label: string): { basename: string; sha256: string } {
  const raw = barRecord(value, label)
  const path = barText(raw.path, `${label}.path`, 2000)
  const sha = barText(raw.sha256, `${label}.sha256`, 64)
  if (!/^[0-9a-fA-F]{64}$/.test(sha)) throw new Error(`Bar benchmark ${label}.sha256 must be a 64-character hex hash.`)
  return { basename: basename(path) || '—', sha256: sha.toLowerCase() }
}

/**
 * Parse + strictly validate bar_evidence.json from proof/bar_tests.py. Throws a readable Error.
 * The comparison is recomputed from path_totals: stated p95/percentile/distribution/pass/verdict
 * must agree with the numbers, so a hand-edited "pass" cannot attach. Local source paths are
 * reduced to basenames; all rendered text is plain data.
 */
export function parseBarBenchmark(input: string): BarBenchmark {
  if (typeof input !== 'string') throw new Error('Bar benchmark evidence must be JSON text.')
  if (input.length > MAX_BAR_PROOF_CHARS) {
    throw new Error(`Bar benchmark file is too large (${Math.ceil(input.length / 1024)} KB). The limit is ${Math.round(MAX_BAR_PROOF_CHARS / 1024)} KB.`)
  }
  let raw: unknown
  try {
    raw = JSON.parse(input)
  } catch {
    throw new Error('This file is not valid JSON. Choose the bar_evidence.json produced by the Python bar benchmark.')
  }
  if (!isRecord(raw)) throw new Error('Bar benchmark evidence must be a JSON object produced by the Python bar benchmark.')
  if (raw.schema !== BAR_BENCHMARK_SCHEMA) {
    const shown = typeof raw.schema === 'string' ? JSON.stringify(clip(raw.schema, 80)) : raw.schema === undefined ? '(missing)' : typeof raw.schema
    throw new Error(`Unsupported bar benchmark schema ${shown}. Expected ${BAR_BENCHMARK_SCHEMA}.`)
  }

  const generatedAt = barText(raw.generated_at, 'generated_at', 80)
  const windowRaw = barRecord(raw.window, 'window')
  const fromDate = barDate(windowRaw.from_date, 'window.from_date')
  const toDate = barDate(windowRaw.to_date, 'window.to_date')
  if (!(fromDate < toDate)) throw new Error('Bar benchmark window.from_date must be earlier than window.to_date.')
  const window = {
    from_date: fromDate,
    to_date: toDate,
    start: text(windowRaw.start) ? clip(text(windowRaw.start)!, 40) : '',
    end: text(windowRaw.end) ? clip(text(windowRaw.end)!, 40) : '',
    applies_to: text(windowRaw.applies_to) ? clip(text(windowRaw.applies_to)!, 240) : '',
  }

  const sourcesRaw = barRecord(raw.sources, 'sources')
  const sources = {
    run_report: barReadSource(sourcesRaw.run_report, 'sources.run_report'),
    bars: barReadSource(sourcesRaw.bars, 'sources.bars'),
  }

  const barsRaw = barRecord(raw.bars, 'bars')
  const countLoaded = barCount(barsRaw.count_loaded, 'bars.count_loaded', 1)
  const countInWindow = barCount(barsRaw.count_in_window, 'bars.count_in_window', 1)
  const eligibleEntryBars = barCount(barsRaw.eligible_entry_bars, 'bars.eligible_entry_bars', 0)
  if (countInWindow > countLoaded) throw new Error('Bar benchmark bars.count_in_window cannot exceed bars.count_loaded.')
  if (eligibleEntryBars > countInWindow) throw new Error('Bar benchmark bars.eligible_entry_bars cannot exceed bars.count_in_window.')
  const bars = { count_loaded: countLoaded, count_in_window: countInWindow, eligible_entry_bars: eligibleEntryBars }

  const tradesRaw = barRecord(raw.trades, 'trades')
  const totalInReport = barCount(tradesRaw.total_in_report, 'trades.total_in_report', 0)
  const beforeRange = barCount(tradesRaw.before_range, 'trades.before_range', 0)
  const afterRange = barCount(tradesRaw.after_range, 'trades.after_range', 0)
  const unknownTime = barCount(tradesRaw.unknown_time, 'trades.unknown_time', 0)
  const inWindow = barCount(tradesRaw.in_window, 'trades.in_window', 0)
  const used = barCount(tradesRaw.used, 'trades.used', 1)
  const excluded = barCount(tradesRaw.excluded, 'trades.excluded', 0)
  const longTrades = barCount(tradesRaw.long, 'trades.long', 0)
  const shortTrades = barCount(tradesRaw.short, 'trades.short', 0)
  const entryBarMatched = barCount(tradesRaw.entry_bar_matched, 'trades.entry_bar_matched', 0)
  const entryBarMissing = barCount(tradesRaw.entry_bar_missing, 'trades.entry_bar_missing', 0)
  const excludedReasonsRaw = barRecord(tradesRaw.excluded_reasons, 'trades.excluded_reasons')
  let excludedReasonSum = 0
  for (const [reason, count] of Object.entries(excludedReasonsRaw)) {
    excludedReasonSum += barCount(count, `trades.excluded_reasons.${clip(reason, 40)}`, 0)
  }
  if (totalInReport !== beforeRange + afterRange + unknownTime + inWindow) {
    throw new Error('Bar benchmark trades.total_in_report is inconsistent with before/after/unknown/in-window counts.')
  }
  if (used + excluded !== inWindow) throw new Error('Bar benchmark trades.used + trades.excluded must equal trades.in_window.')
  if (longTrades + shortTrades !== used) throw new Error('Bar benchmark trades.long + trades.short must equal trades.used.')
  if (excludedReasonSum !== excluded) throw new Error('Bar benchmark trades.excluded_reasons counts must sum to trades.excluded.')
  if (entryBarMatched !== used) throw new Error('Bar benchmark trades.entry_bar_matched must equal trades.used.')
  if (entryBarMissing !== (excludedReasonsRaw.missing_entry_bar ?? 0)) {
    throw new Error('Bar benchmark trades.entry_bar_missing is inconsistent with trades.excluded_reasons.missing_entry_bar.')
  }
  const trades = { total_in_report: totalInReport, used, long: longTrades, short: shortTrades }

  const paramsRaw = barRecord(raw.parameters, 'parameters')
  const paths = barCount(paramsRaw.paths, 'parameters.paths', 1)
  const seed = barInteger(paramsRaw.seed, 'parameters.seed')
  const spreadUsd = barPositive(paramsRaw.spread_usd, 'parameters.spread_usd')
  const contractSize = barNumber(paramsRaw.contract_size, 'parameters.contract_size')
  if (contractSize <= 0) throw new Error('Bar benchmark parameters.contract_size must be positive.')
  const parameters = {
    paths, seed, spread_usd: spreadUsd, contract_size: contractSize,
    prng: typeof paramsRaw.prng === 'string' ? clip(paramsRaw.prng, 120) : '',
  }

  const costsRaw = barRecord(raw.costs, 'costs')
  const costContract = barNumber(costsRaw.contract_size, 'costs.contract_size')
  const costSpread = barPositive(costsRaw.spread_usd_per_oz_round_trip, 'costs.spread_usd_per_oz_round_trip')
  if (costContract <= 0) throw new Error('Bar benchmark costs.contract_size must be positive.')
  if (costContract !== contractSize) throw new Error('Bar benchmark costs.contract_size does not match parameters.contract_size.')
  if (costSpread !== spreadUsd) throw new Error('Bar benchmark costs.spread_usd_per_oz_round_trip does not match parameters.spread_usd.')
  const costs = {
    contract_size: costContract,
    spread_usd_per_oz_round_trip: costSpread,
    commission_swap_rate_mean: barNumber(costsRaw.commission_swap_rate_mean, 'costs.commission_swap_rate_mean'),
    commission_swap_rate_notional_weighted: barNumber(costsRaw.commission_swap_rate_notional_weighted, 'costs.commission_swap_rate_notional_weighted'),
    actual_total_commission_usd: barNumber(costsRaw.actual_total_commission_usd, 'costs.actual_total_commission_usd'),
    actual_total_swap_usd: barNumber(costsRaw.actual_total_swap_usd, 'costs.actual_total_swap_usd'),
    mean_spread_fraction_over_actual_entry_prices: barPositive(costsRaw.mean_spread_fraction_over_actual_entry_prices, 'costs.mean_spread_fraction_over_actual_entry_prices'),
  }

  const actualRaw = barRecord(raw.actual, 'actual')
  const actualN = barCount(actualRaw.n, 'actual.n', 1)
  if (actualN !== used) throw new Error(`Bar benchmark actual.n (${actualN}) does not match trades.used (${used}).`)
  const actualTotal = barNumber(actualRaw.total_return, 'actual.total_return')
  const actualAvg = barNumber(actualRaw.avg_return, 'actual.avg_return')
  if (!barClose(actualAvg, actualTotal / actualN)) {
    throw new Error('Bar benchmark actual.avg_return is inconsistent with actual.total_return / actual.n (average return).')
  }
  const wins = barCount(actualRaw.wins, 'actual.wins', 0)
  const losses = barCount(actualRaw.losses, 'actual.losses', 0)
  if (wins + losses > actualN) throw new Error('Bar benchmark actual wins + losses cannot exceed actual.n.')
  const minTrade = barNumber(actualRaw.min_trade_return, 'actual.min_trade_return')
  const maxTrade = barNumber(actualRaw.max_trade_return, 'actual.max_trade_return')
  if (minTrade > maxTrade) throw new Error('Bar benchmark actual.min_trade_return cannot exceed actual.max_trade_return.')
  const totalNotional = barNumber(actualRaw.total_notional_usd, 'actual.total_notional_usd')
  if (totalNotional <= 0) throw new Error('Bar benchmark actual.total_notional_usd must be positive.')
  const actual = {
    n: actualN, total_return: actualTotal, avg_return: actualTotal / actualN, wins, losses,
    min_trade_return: minTrade, max_trade_return: maxTrade,
    total_notional_usd: totalNotional,
    total_net_profit_usd: barNumber(actualRaw.total_net_profit_usd, 'actual.total_net_profit_usd'),
  }

  const randomRaw = barRecord(raw.random, 'random')
  const pathsRequested = barCount(randomRaw.paths_requested, 'random.paths_requested', 1)
  const pathsValid = barCount(randomRaw.paths_valid, 'random.paths_valid', 1)
  const pathsInvalid = barCount(randomRaw.paths_invalid, 'random.paths_invalid', 0)
  const invalidTradeCount = barCount(randomRaw.invalid_trade_count, 'random.invalid_trade_count', 0)
  if (pathsRequested !== pathsValid + pathsInvalid) {
    throw new Error('Bar benchmark random.paths_requested must equal random.paths_valid + random.paths_invalid.')
  }
  if (pathsRequested !== paths) {
    throw new Error(`Bar benchmark random.paths_requested (${pathsRequested}) does not match parameters.paths (${paths}).`)
  }
  if (pathsInvalid === 0 && invalidTradeCount !== 0) {
    throw new Error('Bar benchmark random.invalid_trade_count must be 0 when random.paths_invalid is 0.')
  }
  if (invalidTradeCount < pathsInvalid) {
    throw new Error('Bar benchmark random.invalid_trade_count cannot be smaller than random.paths_invalid.')
  }
  const totalsRaw = randomRaw.path_totals
  if (!Array.isArray(totalsRaw)) throw new Error('Bar benchmark is missing its random.path_totals list.')
  if (totalsRaw.length !== pathsValid) {
    throw new Error(`Bar benchmark random.path_totals has ${totalsRaw.length} totals but random.paths_valid is ${pathsValid}.`)
  }
  const pathTotals: number[] = []
  totalsRaw.forEach((value: unknown, index: number) => {
    const n = finite(value)
    if (n === null) throw new Error(`Bar benchmark random.path_totals[${index}] must be a finite number.`)
    pathTotals.push(n)
  })
  const sortedTotals = [...pathTotals].sort((a, b) => a - b)
  const computedDistribution = barComputedDistribution(sortedTotals)
  const statedRandomDistribution = barReadDistribution(randomRaw.distribution, 'random.distribution')
  for (const key of BAR_DISTRIBUTION_KEYS) {
    if (!barClose(statedRandomDistribution[key], computedDistribution[key])) {
      throw new Error(`Bar benchmark random.distribution.${key} does not match the distribution of random.path_totals.`)
    }
  }
  const random = {
    paths_requested: pathsRequested, paths_valid: pathsValid, paths_invalid: pathsInvalid,
    invalid_trade_count: invalidTradeCount, distribution: computedDistribution, path_totals: pathTotals,
  }

  const comparisonRaw = barRecord(raw.comparison, 'comparison')
  const statedComparisonDistribution = barReadDistribution(comparisonRaw.distribution, 'comparison.distribution')
  for (const key of BAR_DISTRIBUTION_KEYS) {
    if (!barClose(statedComparisonDistribution[key], computedDistribution[key])) {
      throw new Error(`Bar benchmark comparison.distribution.${key} does not match the distribution of random.path_totals.`)
    }
  }
  const statedP95 = barNumber(comparisonRaw.p95, 'comparison.p95')
  if (!barClose(statedP95, computedDistribution.p95)) {
    throw new Error('Bar benchmark comparison.p95 does not match the random.path_totals distribution.')
  }
  const statedRank = barNumber(comparisonRaw.percentile_rank, 'comparison.percentile_rank')
  if (statedRank < 0 || statedRank > 100) throw new Error('Bar benchmark comparison.percentile_rank must be between 0 and 100.')
  const below = sortedTotals.filter(value => value < actualTotal).length
  const equal = sortedTotals.filter(value => value === actualTotal).length
  const computedRank = 100 * (below + 0.5 * equal) / sortedTotals.length
  if (!barClose(statedRank, computedRank)) {
    throw new Error('Bar benchmark comparison.percentile_rank does not match actual and random.path_totals.')
  }
  if (typeof comparisonRaw.pass !== 'boolean') throw new Error('Bar benchmark comparison.pass must be true or false.')
  const pass = actualTotal > computedDistribution.p95
  if (comparisonRaw.pass !== pass) {
    throw new Error(`Bar benchmark comparison.pass flag is inconsistent with actual > p95 (actual ${barFixed(actualTotal, 6)}, p95 ${barFixed(computedDistribution.p95, 6)}).`)
  }
  const expectedVerdict = pass ? 'pass' : 'fail'
  if (comparisonRaw.verdict !== expectedVerdict) {
    throw new Error('Bar benchmark comparison.verdict is inconsistent with the pass flag; expected "pass" or "fail".')
  }
  const comparison = {
    distribution: computedDistribution,
    p95: computedDistribution.p95,
    percentile_rank: computedRank,
    pass,
    verdict: expectedVerdict as 'pass' | 'fail',
    pass_rule: barText(comparisonRaw.pass_rule, 'comparison.pass_rule', 400),
  }

  const methodologyRaw = barRecord(raw.methodology, 'methodology')
  const methodology: Record<string, string> = {}
  for (const key of BAR_METHOD_KEYS) {
    methodology[key] = barText(methodologyRaw[key], `methodology.${key}`, 900)
  }
  if (!Array.isArray(raw.limitations) || raw.limitations.length === 0) {
    throw new Error('Bar benchmark is missing its limitations list.')
  }
  if (raw.limitations.length > 50) throw new Error('Bar benchmark limitations list is too long to read safely.')
  const limitations = raw.limitations.map((item: unknown, index: number) => {
    if (typeof item !== 'string' || !item.trim()) throw new Error(`Bar benchmark limitations[${index}] must be non-empty text.`)
    return clip(item.trim(), 700)
  })
  const elapsedSeconds = barPositive(raw.elapsed_seconds, 'elapsed_seconds')

  return {
    schema: BAR_BENCHMARK_SCHEMA,
    generated_at: generatedAt,
    window,
    sources,
    bars,
    trades,
    parameters,
    costs,
    actual,
    random,
    comparison,
    methodology,
    limitations,
    elapsed_seconds: elapsedSeconds,
  }
}

/** The bar-evidence-derived random gate. Describes a bar-level null, never an EA/tick replay. */
export function deriveBarGate(
  benchmark: BarBenchmark,
  run?: { from_date?: string | null; to_date?: string | null } | null,
): BarGateView {
  const actual = benchmark.actual.total_return
  const p95 = benchmark.comparison.p95
  const p50 = benchmark.random.distribution.p50
  const p99 = benchmark.random.distribution.p99
  const percentileRank = benchmark.comparison.percentile_rank
  const pass = benchmark.comparison.pass
  const status: 'pass' | 'fail' = pass ? 'pass' : 'fail'
  const pathsValid = benchmark.random.paths_valid
  const pathsRequested = benchmark.random.paths_requested
  const tradesUsed = benchmark.trades.used
  const barsUsed = benchmark.bars.count_in_window
  const windowLabel = `${benchmark.window.from_date}→${benchmark.window.to_date}`
  const rFromRaw = text(run?.from_date) ?? ''
  const rToRaw = text(run?.to_date) ?? ''
  const reportWindowLabel = rFromRaw || rToRaw ? `${rFromRaw || '—'}→${rToRaw || '—'}` : ''
  const windowMismatch = !!reportWindowLabel && (
    dateKey(benchmark.window.from_date) !== dateKey(rFromRaw) ||
    dateKey(benchmark.window.to_date) !== dateKey(rToRaw)
  )
  const mismatchMessage = windowMismatch
    ? `Bar-benchmark window ${windowLabel} differs from this run’s report period ${reportWindowLabel}; the bar evidence does not cover the full report period.`
    : ''
  const counts = `${barCountText(pathsValid)} valid paths, ${barCountText(tradesUsed)} trades, ${barCountText(barsUsed)} M1 bars`
  const summary = (
    (pass
      ? `Bar-history random-entry null PASSED: actual normalized total ${barFixed(actual)} is above the random-entry p95 threshold ${barFixed(p95)}`
      : `Bar-history random-entry null FAILED: actual normalized total ${barFixed(actual)} is not above the random-entry p95 threshold ${barFixed(p95)}`) +
    ` (percentile rank ${barFixed(percentileRank, 2)}%; ${counts}). Bar-level null only — not an EA/tick replay.` +
    (mismatchMessage ? ` ${mismatchMessage}` : '')
  )
  const caveat = `Actual normalized total ${barFixed(actual)} ${pass ? 'is above' : 'is not above'} the p95 threshold ${barFixed(p95)} (percentile rank ${barFixed(percentileRank, 2)}%; ${counts}). This is a bar-based null, not EA/tick replay.`
  const limitation = (
    'Bar-level entry-timing null on the supplied M1 bars only — not an EA/tick replay, tick simulation or execution-quality audit. ' +
    'Random entries use M1 bar opens and exits at the first bar close at/after the holding time with an assumed flat spread plus the mean actual commission/swap rate. ' +
    'The bar feed may differ from the broker feed, and sub-minute fills, slippage, intra-bar path and latency are not modelled. ' +
    'Cost assumptions, gaps and feed differences limit this comparison; results cover one bar feed, seed and window, not live or forward performance.' +
    (windowMismatch ? ' The evidence window differs from this run’s full report period, so it does not cover the full report period.' : '')
  )
  const m = benchmark.methodology
  const method = (
    `From the attached bar benchmark evidence. Sampling — ${m.sampling} Directions — ${m.directions} ` +
    `Holding time — ${m.holding_time} Entry — ${m.entry} Exit — ${m.exit} Aggregation — ${m.aggregation} ` +
    `Pass rule — ${m.pass_rule}`
  )
  const metrics: ProofGateMetric[] = [
    { label: 'Actual normalized total', value: barFixed(actual), unit: 'return', format: 'text' },
    { label: 'Random p95', value: barFixed(p95), unit: 'return', format: 'text' },
    { label: 'Random p50', value: barFixed(p50), unit: 'return', format: 'text' },
    { label: 'Random p99', value: barFixed(p99), unit: 'return', format: 'text' },
    { label: 'Percentile rank', value: percentileRank, unit: '%', format: 'percent' },
    { label: 'Valid random paths', value: pathsValid, unit: 'paths', format: 'integer' },
    { label: 'Trades used', value: tradesUsed, unit: 'trades', format: 'integer' },
    { label: 'M1 bars in window', value: barsUsed, unit: 'bars', format: 'integer' },
  ]
  return {
    status,
    title: 'Bar-history random-entry null',
    subtitle: `Bar-level random-entry null — ${barCountText(pathsValid)} valid paths · ${barCountText(tradesUsed)} trades · ${barCountText(barsUsed)} M1 bars · not an EA/tick replay`,
    summary,
    limitation,
    method,
    metrics,
    actual,
    p95,
    p50,
    p99,
    percentileRank,
    pathsValid,
    pathsRequested,
    tradesUsed,
    barsUsed,
    seed: benchmark.parameters.seed,
    spreadUsd: benchmark.parameters.spread_usd,
    elapsedSeconds: benchmark.elapsed_seconds,
    windowMismatch,
    mismatchMessage,
    caveat,
  }
}

/**
 * Render-time override: replaces only the random gate (bar-history null), recomputes verdict
 * counts from the final seven gates and returns a new report. Never mutates the input.
 */
export function applyBarGate<T extends {
  gates: any[]
  passed: number
  failed: number
  insufficient: number
  verdict: string
}>(report: T, benchmark: BarBenchmark): T {
  if (!report || !Array.isArray(report.gates)) return report
  const view = deriveBarGate(benchmark, (report as { run?: any }).run)
  let touched = false
  const gates = report.gates.map(gate => {
    if (!gate || gate.id !== 'random') return gate
    touched = true
    return {
      ...gate,
      title: view.title,
      status: view.status,
      subtitle: view.subtitle,
      summary: view.summary,
      limitation: view.limitation,
      method: view.method,
      metrics: view.metrics,
      base: undefined,
      samples: benchmark.random.path_totals,
      paths: view.pathsValid,
      actual: view.actual,
      p95: view.p95,
      percentile_rank: view.percentileRank,
      above_threshold: benchmark.comparison.pass,
      beat_pct: 95,
      bar_proof_mode: true,
      bar_proof_window_mismatch: view.windowMismatch,
      bar_proof_mismatch_message: view.mismatchMessage,
    }
  })
  if (!touched) return report
  const passed = gates.filter(g => g && g.status === 'pass').length
  const failed = gates.filter(g => g && g.status === 'fail').length
  const insufficient = gates.filter(g => g && g.status === 'insufficient').length
  const verdict = failed > 0 ? 'REJECT' : insufficient > 0 ? 'HOLD' : 'ADVANCE'
  return { ...report, gates, passed, failed, insufficient, verdict } as T
}

export function barProofStorageKey(runId: string): string {
  return `piplens.barproof.${runId}`
}

/** Load this run's stored bar evidence. Invalid/corrupt storage is reported, never silently trusted. */
export function loadStoredBarProof(
  runId: string,
  storage?: ProofStorage,
): { evidence: BarBenchmark | null; error: string } {
  let raw: string | null
  try {
    raw = getStorage(storage).getItem(barProofStorageKey(runId))
  } catch (error) {
    return { evidence: null, error: `Stored bar benchmark evidence could not be read: ${errorText(error)}` }
  }
  if (!raw) return { evidence: null, error: '' }
  try {
    return { evidence: parseBarBenchmark(raw), error: '' }
  } catch (error) {
    return { evidence: null, error: `Stored bar benchmark evidence could not be loaded: ${errorText(error)}` }
  }
}

/** Validate and persist bar benchmark evidence for one run. Throws a readable Error on validation/quota failure. */
export function storeBarProofText(runId: string, input: string, storage?: ProofStorage): void {
  parseBarBenchmark(input)
  try {
    getStorage(storage).setItem(barProofStorageKey(runId), input)
  } catch (error) {
    throw new Error(`Could not save the bar benchmark evidence to this browser’s local storage (quota exceeded or storage unavailable): ${errorText(error)}`)
  }
}

export function removeStoredBarProof(runId: string, storage?: ProofStorage): void {
  try {
    getStorage(storage).removeItem(barProofStorageKey(runId))
  } catch (error) {
    throw new Error(`Could not remove the stored bar benchmark evidence: ${errorText(error)}`)
  }
}
