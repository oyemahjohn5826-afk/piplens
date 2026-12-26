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
