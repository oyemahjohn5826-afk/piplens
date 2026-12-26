// Unit tests for the pure proof-manifest model used by the Vetting proof panel.
// Run: node --test tests/proof_model.test.mjs   (Node 26 strips the TypeScript types natively)
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  MAX_PROOF_CHARS, PROOF_SCHEMA, applyProofGate, assessHoldout, deriveProofGate, loadStoredProof,
  parseProofManifest, proofStorageKey, removeStoredProof, storeProofText,
} from '../src/proofModel.ts'

const REAL_PATH = new URL('../proof/results/smoke-2025-05-01_2025-05-08/manifest.json', import.meta.url)
const sha = (i) => String(i).padStart(64, '0')

function buildRaw({ states, nets = [], window = ['2025-01-01', '2025-01-31'], holdout } = {}) {
  const labels = states || ['valid', 'valid', 'valid', 'valid']
  const n = labels.length
  const configs = labels.map((_, i) => ({
    id: i === 0 ? 'base' : `v${String(i).padStart(3, '0')}`,
    role: i === 0 ? 'base' : 'neighbour',
    file: `configs/${i === 0 ? 'base' : `v${String(i).padStart(3, '0')}`}.set`,
    sha256: sha(i + 1),
    changed: i === 0 ? [] : [{ input: `InpParam${i}`, from: '200.0', to: '171.16', delta_pct: -14.42 }, { input: 'InpMaxPositionsPerSide', from: 6, to: 5, delta_pct: -16.67 }],
  }))
  const runs = {}
  let valid = 0, failed = 0, profitable = 0
  configs.forEach((cfg, i) => {
    const status = labels[i]
    const run = { id: cfg.id, phase: 'is', config_id: cfg.id, role: cfg.role, config_sha256: cfg.sha256, status, attempts: [] }
    if (status === 'valid') {
      valid += 1
      const net = nets[i] ?? (i + 1) * 10
      if (net > 0) profitable += 1
      const metrics = { net_profit: net, profit_factor: net > 0 ? 1.4 : 0.8, trades: 20 + i, parse_error: null }
      run.metrics = metrics
      run.report_sha256 = sha(1000 + i)
      run.report_path = 'reports/' + cfg.id + '.htm'
      run.elapsed_sec = 12.5 + i
      run.attempts = [{ attempt: 1, status: 'valid', elapsed_sec: 12.5 + i, report_sha256: run.report_sha256, metrics }]
    } else if (status === 'failed') {
      failed += 1
      run.error = 'timed out'
      run.attempts = [{ attempt: 1, status: 'failed', elapsed_sec: 600, error: 'timed out', metrics: null }]
    }
    runs[cfg.id] = run
  })
  const summary = {
    planned_is: n, attempted: valid + failed, passed: valid, valid, failed, pending: n - valid - failed,
    profitable, profitable_pct: valid ? Math.round(profitable / valid * 10000) / 100 : null,
    outlier_failures: [], gate_status: 'incomplete', gate_reason: 'test',
    gate_scope: 'execution integrity only', summary_basis: 'latest attempt per IS run',
    holdout_status: 'not_certified', holdout_attestation: 'historical_not_certified', metrics_missing: 0,
  }
  return {
    schema: PROOF_SCHEMA, created_utc: '2026-12-26T06:00:00+00:00', updated_utc: '2026-12-26T07:00:00+00:00',
    seed: 20261226, count: n, base_set: { path: 'C:\\Users\\someone\\presets\\HYDRA.set', sha256: sha(1) },
    tunables: [], configs, runs,
    provenance: {
      platform: 'win32', runner: 'proof.run_proof/1',
      terminal: 'C:\\Users\\someone\\proof\\terminal-dev2',
      terminal_exe: 'C:\\Users\\someone\\proof\\terminal-dev2\\terminal64.exe',
      terminal_exe_sha256: sha(77), expert: 'HYDRA Rebuild\\HydraBreakoutScalperRebuild.ex5',
      expert_path: 'C:\\Users\\someone\\terminal-dev2\\MQL5\\Experts\\HYDRA Rebuild\\HydraBreakoutScalperRebuild.ex5',
      expert_sha256: '16440e9f903f3e4241eb3c8fdbdfca506c1c7e3dbb2114a4ce19596a2f65bf3c',
      symbol: 'XAUUSD', period: 'M30', from_date: window[0], to_date: window[1], deposit: 500, leverage: 500,
    },
    holdout: holdout || { requested: false, status: 'not_certified', attestation: 'historical_not_certified', attested_by_user: false, oos: null },
    summary,
  }
}

const textOf = (raw) => JSON.stringify(raw)
const reportWith = (gridStatus = 'insufficient') => {
  const ids = ['baseline', 'holdout', 'noise', 'random', 'delay', 'monte_carlo', 'parameter_grid']
  const statuses = { parameter_grid: gridStatus }
  return {
    version: 'test', generated_at: '2026-12-26T00:00:00+00:00', verdict: gridStatus === 'pass' ? 'ADVANCE' : 'HOLD',
    passed: 0, failed: 0, insufficient: 0, total: 7,
    config: { required_grid_size: 3, required_profitable_pct: 100 },
    run: { id: 'hydra-run', name: 'Hydra', strategy: 'HydraBreakoutScalperRebuild', symbol: 'XAUUSD', timeframe: 'M30', from_date: '2023-11-01', to_date: '2026-12-01' },
    gates: ids.map((id, i) => ({
      id, number: i + 1, title: id, subtitle: 'old subtitle', status: statuses[id] || 'pass',
      summary: 'old summary', limitation: 'old limitation', method: 'old method',
      metrics: [{ label: 'Old metric', value: 1, unit: '', format: 'integer' }],
      rows: [{ id: 'old-peer', name: 'Old peer', net: 123, profit_factor: 1.1, trades: 9 }],
      available_count: 1, required_grid_size: 49, profitable_count: 1, profitable_pct: 100,
    })),
    evidence_level: 'report-only', disclaimer: 'old', next_steps: [],
  }
}

function withCounts(report) {
  const copy = structuredClone(report)
  copy.passed = copy.gates.filter(g => g.status === 'pass').length
  copy.failed = copy.gates.filter(g => g.status === 'fail').length
  copy.insufficient = copy.gates.filter(g => g.status === 'insufficient').length
  copy.verdict = copy.failed ? 'REJECT' : copy.insufficient ? 'HOLD' : 'ADVANCE'
  return copy
}

test('real worker manifest parses into 49 normalised rows with manifest counts and no absolute paths', () => {
  const rawText = readFileSync(REAL_PATH, 'utf8')
  const raw = JSON.parse(rawText)
  const m = parseProofManifest(rawText)
  assert.equal(m.schema, PROOF_SCHEMA)
  assert.equal(m.rows.length, raw.summary.planned_is)
  assert.equal(m.summary.valid, raw.summary.valid)
  assert.equal(m.summary.failed, raw.summary.failed)
  assert.equal(m.summary.pending, raw.summary.pending)
  assert.equal(m.summary.profitable, raw.summary.profitable)
  assert.equal(m.rows.filter(r => r.status === 'valid').length, raw.summary.valid)
  assert.equal(m.rows.filter(r => r.status === 'pending').length, raw.summary.pending)
  assert.equal(m.rows[0].id, 'base')
  assert.equal(m.rows[0].status, raw.runs.base.status)
  assert.equal(m.rows[0].net, raw.runs.base.metrics ? raw.runs.base.metrics.net_profit : null)
  assert.ok(m.expertBasename.endsWith('.ex5') && !m.expertBasename.includes('\\'))
  assert.ok(m.expertSha256.startsWith(raw.provenance.expert_sha256.slice(0, 12)))
  const serialized = JSON.stringify(m)
  assert.ok(!serialized.includes('C:\\\\') && !serialized.includes('Users\\\\'), 'normalised model must not carry local filesystem paths')
})

test('real manifest status matches the independent gate rule and reports real progress', () => {
  const rawText = readFileSync(REAL_PATH, 'utf8')
  const raw = JSON.parse(rawText)
  const m = parseProofManifest(rawText)
  const required = 49, requiredPct = 100
  const valid = raw.summary.valid, planned = raw.summary.planned_is, failed = raw.summary.failed
  const pct = raw.summary.profitable_pct
  const expected = failed > 0 ? 'fail'
    : valid >= required && (pct ?? 0) < requiredPct ? 'fail'
      : valid === planned && valid >= required && pct >= requiredPct ? 'pass'
        : 'insufficient'
  const view = deriveProofGate(m, { required_grid_size: required, required_profitable_pct: requiredPct }, { from_date: raw.provenance.from_date, to_date: raw.provenance.to_date })
  assert.equal(view.status, expected)
  assert.equal(view.windowMismatch, false)
  assert.ok(view.summary.includes(`${valid}/${planned} real MT5`), view.summary)
  assert.ok(view.summary.includes(`${raw.summary.profitable}/${valid} profitable`), view.summary)
  assert.ok(view.summary.includes(`Real-execution proof attached for ${raw.provenance.from_date}→${raw.provenance.to_date}`), view.summary)
  assert.match(view.limitation, /Real MT5 Strategy Tester reruns were used/i)
  assert.match(view.limitation, /tunability|plateau/i)
  assert.match(view.limitation, /out-of-sample/i)
  assert.equal(view.metrics.find(x => x.label === 'Available settings').value, `${valid} / ${planned}`)
  assert.equal(view.metrics.find(x => x.label === 'Profitable settings').value, `${raw.summary.profitable} / ${valid}`)
  assert.equal(view.metrics.find(x => x.label === 'Required settings').value, 49)
})

test('pass requires all planned valid runs, the required count, zero failures and the profitability threshold', () => {
  const raw = buildRaw({ states: ['valid', 'valid', 'valid', 'valid'], nets: [10, 20, 30, 40] })
  const m = parseProofManifest(textOf(raw))
  const view = deriveProofGate(m, { required_grid_size: 3, required_profitable_pct: 75 }, { from_date: '2025-01-01', to_date: '2025-01-31' })
  assert.equal(view.status, 'pass')
  assert.match(view.summary, /^4\/4 real MT5 neighbour runs valid; 4\/4 profitable \(100\.00%\)\. Real-execution proof attached for 2025-01-01→2025-01-31\./)
  assert.equal(view.counts.profitablePct, 100)
  assert.equal(view.rows.length, 4)
  assert.equal(view.rows[1].status, 'valid')
  assert.equal(view.rows[1].changed.length, 2)
})

test('fail when valid runs are below the profitability threshold', () => {
  const raw = buildRaw({ states: ['valid', 'valid', 'valid', 'valid', 'valid'], nets: [10, 20, -5, 30, 40] })
  const m = parseProofManifest(textOf(raw))
  const view = deriveProofGate(m, { required_grid_size: 4, required_profitable_pct: 90 })
  assert.equal(view.status, 'fail')
  assert.match(view.summary, /4\/5 profitable \(80\.00%\), below the required 90%/)
  assert.equal(view.counts.profitable, 4)
  assert.equal(view.counts.profitablePct, 80)
})

test('fail when any run failed, even if enough valid runs are profitable', () => {
  const raw = buildRaw({ states: ['valid', 'valid', 'valid', 'failed', 'pending'], nets: [10, 20, 30] })
  const m = parseProofManifest(textOf(raw))
  const view = deriveProofGate(m, { required_grid_size: 3, required_profitable_pct: 100 })
  assert.equal(view.status, 'fail')
  assert.ok(view.counts.failed === 1 && view.summary.includes('1 failed'))
  assert.ok(view.rows.some(r => r.id === 'v003' && r.status === 'failed' && r.error.length > 0))
})

test('insufficient while valid runs are short of the required count, with real progress in the summary', () => {
  const raw = buildRaw({ states: ['valid', 'valid', 'pending', 'pending'], nets: [10, 20] })
  const m = parseProofManifest(textOf(raw))
  const view = deriveProofGate(m, { required_grid_size: 3, required_profitable_pct: 100 })
  assert.equal(view.status, 'insufficient')
  assert.ok(view.summary.includes('2/4 real MT5'))
  assert.ok(view.summary.includes('2 pending'))
  assert.ok(view.summary.includes('2/2 profitable (100.00%)'))
  assert.ok(!/gate passed/i.test(view.summary))
})

test('insufficient when the required count is met but planned runs are still pending', () => {
  const raw = buildRaw({ states: ['valid', 'valid', 'valid', 'pending', 'pending'], nets: [10, 20, 30] })
  const m = parseProofManifest(textOf(raw))
  const view = deriveProofGate(m, { required_grid_size: 3, required_profitable_pct: 100 })
  assert.equal(view.status, 'insufficient')
  assert.ok(view.summary.includes('3/5 real MT5'))
  assert.ok(view.summary.includes('2 pending'))
})

test('enough valid runs below threshold fails even while other runs are pending (fail condition wins)', () => {
  const raw = buildRaw({ states: ['valid', 'valid', 'valid', 'pending', 'pending'], nets: [10, 20, -30] })
  const m = parseProofManifest(textOf(raw))
  const view = deriveProofGate(m, { required_grid_size: 3, required_profitable_pct: 100 })
  assert.equal(view.status, 'fail')
})

test('missing config falls back to 49 required and 100% profitable; unprofitable valid run fails', () => {
  const raw = buildRaw({ states: Array(49).fill('valid'), nets: Array.from({ length: 49 }, (_, i) => i === 1 ? -1 : 10) })
  const m = parseProofManifest(textOf(raw))
  const view = deriveProofGate(m, undefined)
  assert.equal(view.requiredGrid, 49)
  assert.equal(view.requiredPct, 100)
  assert.equal(view.status, 'fail')
  const allGood = parseProofManifest(textOf(buildRaw({ states: Array(49).fill('valid') })))
  assert.equal(deriveProofGate(allGood, {}).status, 'pass')
})

test('proof window mismatch is always labelled and does not hide the derived status', () => {
  const raw = buildRaw({ states: ['valid', 'valid', 'valid'], nets: [10, 20, 30] })
  const m = parseProofManifest(textOf(raw))
  const view = deriveProofGate(m, { required_grid_size: 3, required_profitable_pct: 100 }, { from_date: '2023-11-01', to_date: '2026-12-01' })
  assert.equal(view.status, 'pass')
  assert.equal(view.windowMismatch, true)
  assert.ok(view.summary.includes('Proof window 2025-01-01→2025-01-31 differs from this run’s report period 2023-11-01→2026-12-01; evidence is not for the full report period.'), view.summary)
  const same = deriveProofGate(m, { required_grid_size: 3, required_profitable_pct: 100 }, { from_date: '2025-01-01', to_date: '2025-01-31' })
  assert.equal(same.windowMismatch, false)
  assert.ok(!same.summary.includes('differs from this run'))
})

test('applyProofGate replaces only parameter_grid and recomputes counts and verdict', () => {
  const m = parseProofManifest(textOf(buildRaw({ states: ['valid', 'valid', 'valid'], nets: [10, 20, 30] })))
  const original = withCounts(reportWith('insufficient'))
  assert.equal(original.verdict, 'HOLD')
  const out = applyProofGate(original, m)
  assert.notEqual(out, original)
  assert.deepEqual(out.gates.filter(g => g.id !== 'parameter_grid'), original.gates.filter(g => g.id !== 'parameter_grid'))
  assert.equal(out.gates.length, 7)
  const pg = out.gates.find(g => g.id === 'parameter_grid')
  assert.equal(pg.status, 'pass')
  assert.equal(pg.proof_mode, true)
  assert.equal(pg.available_count, 3)
  assert.equal(pg.required_grid_size, 3)
  assert.equal(pg.profitable_count, 3)
  assert.equal(pg.profitable_pct, 100)
  assert.equal(pg.rows.length, 3)
  assert.equal(pg.rows[0].id, 'base')
  assert.ok(pg.rows.every(r => r.id !== 'old-peer'))
  assert.ok(pg.summary.includes('real MT5'))
  assert.equal(out.passed, 7)
  assert.equal(out.failed, 0)
  assert.equal(out.insufficient, 0)
  assert.equal(out.verdict, 'ADVANCE')
  assert.deepEqual(original, withCounts(reportWith('insufficient')), 'input report is not mutated')
})

test('applyProofGate marks HOLD when the proof is incomplete and REJECT when any other gate fails', () => {
  const partial = parseProofManifest(textOf(buildRaw({ states: ['valid', 'valid', 'pending', 'pending'] })))
  const hold = applyProofGate(withCounts(reportWith('insufficient')), partial)
  assert.equal(hold.verdict, 'HOLD')
  assert.equal(hold.passed, 6)
  assert.equal(hold.insufficient, 1)
  const failedReport = withCounts(reportWith('insufficient'))
  failedReport.gates[0].status = 'fail'
  const failing = withCounts(failedReport)
  const stillReject = applyProofGate(failing, partial)
  assert.equal(stillReject.verdict, 'REJECT')
  assert.equal(stillReject.gates[0].status, 'fail')
})

test('holdout is only attested when executed and attestation is attested_untouched; it stays a user assertion', () => {
  assert.equal(assessHoldout({ status: 'not_certified', attestation: 'historical_not_certified' }).attested, false)
  assert.equal(assessHoldout({ status: 'executed_once', attestation: 'historical_not_certified' }).attested, false)
  assert.equal(assessHoldout({ status: 'failed', attestation: 'attested_untouched' }).attested, false)
  const once = assessHoldout({ status: 'executed_once', attestation: 'attested_untouched' })
  assert.equal(once.attested, true)
  assert.match(once.label, /user assertion/i)
  assert.match(once.label, /not independently verified/i)
  assert.match(once.label, /1:1 untouched holdout/i)
  assert.equal(assessHoldout({ status: 'reused', attestation: 'attested_untouched' }).attested, true)
  assert.equal(assessHoldout({ status: 'attested_untouched', attestation: 'attested_untouched' }).attested, true)
  const none = assessHoldout({ status: 'not_certified', attestation: 'historical_not_certified' })
  assert.match(none.label, /not certified/i)
})

test('malformed JSON, wrong shape, bad schema and oversized input are rejected with readable errors', () => {
  assert.throws(() => parseProofManifest('{not json'), /not valid JSON/i)
  assert.throws(() => parseProofManifest('[]'), /JSON object/i)
  assert.throws(() => parseProofManifest('null'), /JSON object/i)
  const wrong = buildRaw(); wrong.schema = 'someone.else/9'
  assert.throws(() => parseProofManifest(textOf(wrong)), /Unsupported proof manifest schema/i)
  assert.throws(() => parseProofManifest('x'.repeat(MAX_PROOF_CHARS + 1)), /too large/i)
  assert.throws(() => parseProofManifest(''), /not valid JSON/i)
})

test('inconsistent summary counts, duplicate config ids, unknown run configs and hash mismatches are rejected', () => {
  const badValid = buildRaw({ states: ['valid', 'pending'] }); badValid.summary.valid = 2; badValid.summary.pending = 0
  assert.throws(() => parseProofManifest(textOf(badValid)), /inconsistent|does not match/i)
  const badProfit = buildRaw({ states: ['valid', 'valid'], nets: [10, -5] }); badProfit.summary.profitable = 2; badProfit.summary.profitable_pct = 100
  assert.throws(() => parseProofManifest(textOf(badProfit)), /profitable/i)
  const badPending = buildRaw({ states: ['valid', 'pending'] }); badPending.summary.pending = 5
  assert.throws(() => parseProofManifest(textOf(badPending)), /inconsistent|does not match/i)
  const badPlan = buildRaw({ states: ['valid', 'pending'] }); badPlan.summary.planned_is = 7
  assert.throws(() => parseProofManifest(textOf(badPlan)), /planned|inconsistent/i)
  const dup = buildRaw(); dup.configs[1].id = 'base'
  assert.throws(() => parseProofManifest(textOf(dup)), /duplicate/i)
  const unknown = buildRaw(); unknown.runs.v001.id = 'ghost'; unknown.runs.v001.config_id = 'ghost'; unknown.runs.ghost = unknown.runs.v001; delete unknown.runs.v001
  assert.throws(() => parseProofManifest(textOf(unknown)), /unknown|not.*config/i)
  const hash = buildRaw(); hash.runs.base.config_sha256 = 'deadbeef'
  assert.throws(() => parseProofManifest(textOf(hash)), /hash/i)
  const status = buildRaw(); status.runs.v001.status = 'weird'
  assert.throws(() => parseProofManifest(textOf(status)), /status/i)
  const noProv = buildRaw(); delete noProv.provenance
  assert.throws(() => parseProofManifest(textOf(noProv)), /provenance/i)
  const noRun = buildRaw({ states: ['valid', 'pending', 'valid', 'valid'] }); delete noRun.runs.v001
  noRun.summary.valid = 3
  noRun.summary.pending = 1
  noRun.summary.profitable = 3
  noRun.summary.attempted = 3
  noRun.summary.passed = 3
  const omitted = parseProofManifest(textOf(noRun))
  assert.equal(omitted.rows.find(r => r.id === 'v001').status, 'pending', 'an omitted run record means pending, not valid')
})

test('local storage round-trips per run, survives bad stored data and reports quota errors without throwing raw', () => {
  const data = new Map()
  const storage = { getItem: k => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: k => data.delete(k) }
  const text = textOf(buildRaw({ states: ['valid', 'pending'] }))
  assert.equal(proofStorageKey('hydra/run'), 'piplens.proof.hydra/run')
  storeProofText('hydra-run', text, storage)
  assert.equal(JSON.parse(data.get('piplens.proof.hydra-run')).schema, PROOF_SCHEMA)
  const loaded = loadStoredProof('hydra-run', storage)
  assert.equal(loaded.error, '')
  assert.equal(loaded.manifest.summary.valid, 1)
  assert.equal(loadStoredProof('other-run', storage).manifest, null)
  data.set('piplens.proof.broken', '{oops')
  const broken = loadStoredProof('broken', storage)
  assert.equal(broken.manifest, null)
  assert.match(broken.error, /stored proof/i)
  assert.throws(() => storeProofText('run', text, { ...storage, setItem: () => { const e = new Error('quota'); e.name = 'QuotaExceededError'; throw e } }), /Could not save the proof manifest/i)
  removeStoredProof('hydra-run', storage)
  assert.equal(loadStoredProof('hydra-run', storage).manifest, null)
  assert.equal(loadStoredProof('hydra-run', storage).error, '')
})

test('untrusted ids and changed-input strings stay plain data (no prototype lookup or HTML evaluation)', () => {
  const raw = buildRaw({ states: ['valid', 'valid'] })
  raw.configs[1].id = '<img src=x onerror=alert(1)>'
  raw.configs[1].changed = [{ input: '<script>alert(1)</script>', from: '<b>200</b>', to: '171.16', delta_pct: -14.42 }]
  raw.runs[raw.configs[1].id] = raw.runs.v001
  delete raw.runs.v001
  raw.runs[raw.configs[1].id].id = raw.configs[1].id
  raw.runs[raw.configs[1].id].config_id = raw.configs[1].id
  raw.runs[raw.configs[1].id].role = 'neighbour'
  const m = parseProofManifest(textOf(raw))
  assert.equal(m.rows[1].id, '<img src=x onerror=alert(1)>')
  assert.equal(m.rows[1].changed[0].input, '<script>alert(1)</script>')
  assert.equal({}.polluted, undefined)
})
