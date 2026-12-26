// Unit tests for forward-validation plan/result evidence: strict parsing, Python-compatible
// canonical plan_id hashing, result consistency, per-run storage and the keyed Vetting caveat.
// Run: node --test tests/forward_proof_model.test.mjs   (Node 26 strips TypeScript types)
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import {
  FORWARD_PLAN_SCHEMA, FORWARD_RESULT_SCHEMA, MAX_FORWARD_PLAN_CHARS, MAX_FORWARD_RESULT_CHARS,
  canonicalForwardPlanContent, computeForwardPlanId, parseForwardPlan, parseForwardResult,
  deriveForwardStatus, deriveForwardCaveat, deriveVettingCaveats,
  forwardProofStorageKey, loadStoredForwardProof, storeForwardPlanText, storeForwardResultText,
  removeStoredForwardResult, removeStoredForwardProof,
} from '../src/proofModel.ts'

const PLAN_PATH = new URL('../proof/results/forward-validation/hydra/forward_plan.json', import.meta.url)
const PLAN_TEXT = readFileSync(PLAN_PATH, 'utf8')
const REAL_PLAN = JSON.parse(PLAN_TEXT)
const plan = () => JSON.parse(PLAN_TEXT)
const textOf = (value) => JSON.stringify(value)
const sha256 = (text) => createHash('sha256').update(text, 'utf8').digest('hex')
const withoutId = (raw) => { const copy = { ...raw }; delete copy.plan_id; return copy }
const sourceSha = 'b'.repeat(64)

test('the real registered HYDRA forward plan parses and keeps its frozen values', async () => {
  const p = await parseForwardPlan(PLAN_TEXT)
  assert.equal(p.schema, FORWARD_PLAN_SCHEMA)
  assert.equal(p.plan_id, '1fe6942487810d475ad8f0ffac1c0271952f48ff042efd4b592d1ce10800e7a9')
  assert.equal(p.status, 'pending')
  assert.equal(p.label, null)
  assert.equal(p.registered_at, '2026-12-26T08:50:12+00:00')
  assert.equal(p.window.forward_start, '2026-12-26')
  assert.deepEqual(p.thresholds, { min_days: 30, min_trades: 30, min_profit_factor: 1.2 })
  assert.equal(p.candidate.run_id, 'hydrabreakoutscalperrebuild-final-hf-full-postsplit-momsellafter')
  assert.equal(p.candidate.strategy, 'HydraBreakoutScalperRebuild')
  assert.equal(p.candidate.symbol, 'XAUUSD')
  assert.equal(p.candidate.timeframe, 'M30')
  assert.equal(p.candidate.source_format, 'run-json')
  assert.equal(p.candidate.source_sha256, '22cd148a6528e68c5f5973ec52a5dc1b2b13a4c4927e843f5e854647e6920a96')
  assert.equal(p.candidate.declared_source_sha256, '36ccf3cbdd356b17afd2fe2830cd401b9d9d87fc9f92ecf23515b629f6027135')
  assert.deepEqual(p.candidate.baseline, { trades: 4541, net_profit: 2518885.04, profit_factor: 4.0075 })
  assert.deepEqual(p.provenance, {
    manifest_sha256: null, ea_sha256: null, config_sha256: null,
    ea_sha256_source: null, config_sha256_source: null,
  })
  assert.equal(p.provenance_limits.length, 7)
  assert.match(p.provenance_limits[1], /cannot verify that the registered EA or config actually ran/i)
  assert.ok(!textOf(p).includes('C:\\\\') && !textOf(p).includes('Users\\\\'), 'no local filesystem paths carried')
})

test('canonical plan_id is the sorted-key Python JSON SHA-256 and matches the real plan', async () => {
  const canonical = canonicalForwardPlanContent(withoutId(REAL_PLAN))
  assert.equal(sha256(canonical), REAL_PLAN.plan_id)
  assert.equal(await computeForwardPlanId(withoutId(REAL_PLAN)), REAL_PLAN.plan_id)
  assert.match(canonical, /^\{"candidate":\{.*\}\}$/)
  assert.ok(canonical.includes('"min_days":30,"min_trades":30') || canonical.includes('"min_days":30,"min_profit_factor":1.2,"min_trades":30'))
  assert.ok(canonical.includes('{"candidate":{"baseline":{"net_profit":2518885.04,"profit_factor":4.0075,"trades":4541}'))
  assert.ok(canonical.includes('"provenance":{'), 'compact object separators, keys sorted')
  const p = await parseForwardPlan(PLAN_TEXT)
  assert.equal(p.plan_id, REAL_PLAN.plan_id)
})

test('Python float repr is mirrored for integral floats and exponent thresholds in canonical JSON', async () => {
  const content = withoutId(REAL_PLAN)
  content.thresholds = { min_days: 30, min_trades: 30, min_profit_factor: 1 }
  content.candidate = { ...content.candidate, baseline: { trades: 4541, net_profit: 100, profit_factor: null } }
  const canonical = canonicalForwardPlanContent(content)
  assert.ok(canonical.includes('"min_profit_factor":1.0'), canonical.slice(0, 400))
  assert.ok(canonical.includes('"net_profit":100.0'), canonical.slice(0, 800))
  assert.ok(canonical.includes('"trades":4541') && canonical.includes('"profit_factor":null'))
  const id = sha256(canonical)
  const p = await parseForwardPlan(textOf({ plan_id: id, ...content }))
  assert.equal(p.plan_id, id)

  const exp = withoutId(REAL_PLAN)
  exp.candidate = { ...exp.candidate, baseline: { trades: 0, net_profit: 1e16, profit_factor: 0.00001 } }
  exp.thresholds = { min_days: 0, min_trades: 0, min_profit_factor: 1e-5 }
  const expCanonical = canonicalForwardPlanContent(exp)
  assert.ok(expCanonical.includes('"net_profit":1e+16'), expCanonical.slice(0, 800))
  assert.ok(expCanonical.includes('"profit_factor":1e-05'), expCanonical.slice(0, 800))
  assert.ok(expCanonical.includes('"min_profit_factor":1e-05'))
  const expId = sha256(expCanonical)
  assert.equal((await parseForwardPlan(textOf({ plan_id: expId, ...exp }))).plan_id, expId)
})

test('tampered plan thresholds, window, registration time or plan_id are rejected by the integrity check', async () => {
  for (const mutate of [
    (raw) => { raw.thresholds.min_days = 14 },
    (raw) => { raw.thresholds.min_trades = 1 },
    (raw) => { raw.thresholds.min_profit_factor = 1.1 },
    (raw) => { raw.window.forward_start = '2026-12-25' },
    (raw) => { raw.registered_at = '2026-12-25T08:50:12+00:00' },
    (raw) => { raw.candidate.baseline.net_profit = 1 },
    (raw) => { raw.candidate.symbol = 'EURUSD' },
    (raw) => { raw.plan_id = raw.plan_id.slice(0, 63) + (raw.plan_id.endsWith('0') ? '1' : '0') },
  ]) {
    const raw = plan()
    mutate(raw)
    await assert.rejects(parseForwardPlan(textOf(raw)), /integrity|plan_id/i)
  }
})

test('plan schema, status, types, finite numbers, dates and oversized input are rejected', async () => {
  const badSchema = plan(); badSchema.schema = 'piplens.forward_validation.plan/2'
  await assert.rejects(parseForwardPlan(textOf(badSchema)), /schema/i)
  await assert.rejects(parseForwardPlan('{"plan_id":'), /not valid JSON/i)
  await assert.rejects(parseForwardPlan('[]'), /JSON object/i)
  await assert.rejects(parseForwardPlan('null'), /JSON object/i)
  await assert.rejects(parseForwardPlan('x'.repeat(MAX_FORWARD_PLAN_CHARS + 1)), /too large/i)

  const status = plan(); status.status = 'passed'
  await assert.rejects(parseForwardPlan(textOf(status)), /status.*pending/i)

  const noId = plan(); delete noId.plan_id
  await assert.rejects(parseForwardPlan(textOf(noId)), /plan_id/i)
  const upperId = plan(); upperId.plan_id = upperId.plan_id.toUpperCase()
  await assert.rejects(parseForwardPlan(textOf(upperId)), /plan_id/i)

  for (const mutate of [
    (raw) => { raw.thresholds.min_days = 30.5 },
    (raw) => { raw.thresholds.min_days = -1 },
    (raw) => { raw.thresholds.min_trades = '30' },
    (raw) => { raw.thresholds.min_profit_factor = true },
    (raw) => { raw.thresholds.min_profit_factor = -0.1 },
    (raw) => { raw.window.forward_start = '2026-02-30' },
    (raw) => { raw.window.forward_start = '26-12-2026' },
    (raw) => { raw.registered_at = '2026-12-26T08:50:12' },
    (raw) => { raw.registered_at = 'not a timestamp' },
    (raw) => { raw.candidate = [] },
    (raw) => { raw.candidate.run_id = '' },
    (raw) => { raw.candidate.baseline.trades = '4541' },
    (raw) => { raw.candidate.baseline.trades = 4541.5 },
    (raw) => { raw.candidate.baseline.net_profit = null },
    (raw) => { raw.candidate.baseline.profit_factor = '4.0' },
    (raw) => { raw.candidate.source_sha256 = 'xyz' },
    (raw) => { raw.provenance.ea_sha256 = 'xyz' },
    (raw) => { raw.provenance = [] },
    (raw) => { raw.provenance_limits = 'limits' },
    (raw) => { raw.provenance_limits = [1] },
    (raw) => { raw.label = 5 },
    (raw) => { raw.extra = true },
  ]) {
    const raw = plan()
    mutate(raw)
    await assert.rejects(parseForwardPlan(textOf(raw)), Error, 'expected rejection for ' + mutate.toString())
  }

  const nonFinite = PLAN_TEXT.replace('"min_days": 30', '"min_days": 1e999')
  assert.notEqual(nonFinite, PLAN_TEXT)
  await assert.rejects(parseForwardPlan(nonFinite), /finite|min_days/i)
  const nanLiteral = PLAN_TEXT.replace('"min_days": 30', '"min_days": NaN')
  await assert.rejects(parseForwardPlan(nanLiteral), /not valid JSON/i)

  // A recomputed plan_id only makes the new content self-consistent; a non-pending plan is still invalid.
  const content = withoutId(plan())
  content.status = 'passed'
  const id = sha256(canonicalForwardPlanContent(content))
  await assert.rejects(parseForwardPlan(textOf({ plan_id: id, ...content })), /status.*pending/i)
})

// ---------------------------------------------------------------------------
// Result fixtures. These mirror the exact shape produced by proof.forward_validation.evaluate.
// They are synthetic unit-test inputs, not evidence about any strategy.
// ---------------------------------------------------------------------------
const round2 = (n) => Math.round(n * 100) / 100
function makeStats({ trades, net, gp, gl, pf, wins, losses }) {
  return {
    trades, net_profit: net, gross_profit: gp, gross_loss: gl, profit_factor: pf,
    wins, losses, zero_pnl_trades: trades - wins - losses,
    win_rate_pct: round2(wins / trades * 100), max_drawdown: 12.34, max_drawdown_pct: 4.56,
  }
}
const STATS_PENDING = makeStats({ trades: 5, net: 20, gp: 30, gl: -10, pf: 3, wins: 3, losses: 2 })
const STATS_PASSED = makeStats({ trades: 35, net: 275, gp: 375, gl: -100, pf: 3.75, wins: 25, losses: 10 })
const STATS_FAILED = makeStats({ trades: 35, net: -90, gp: 150, gl: -240, pf: 0.625, wins: 15, losses: 20 })

function makeResult({ status, asOf, elapsed, stats, provisional, criteria, pendingReasons = [], failureReasons = [] }) {
  const counts = stats ?? provisional
  return {
    schema: FORWARD_RESULT_SCHEMA, status, plan_id: REAL_PLAN.plan_id, label: null,
    evaluated_at: `${asOf}T12:00:00+00:00`, forward_start: '2026-12-26', as_of: asOf, elapsed_days: elapsed,
    thresholds: { ...REAL_PLAN.thresholds }, criteria,
    stats: stats ? { ...stats } : null, provisional_stats: provisional ? { ...provisional } : null,
    pending_reasons: pendingReasons, failure_reasons: failureReasons,
    accounting: {
      input_trades: counts.trades, included_trades: counts.trades,
      pre_window_leakage: 0, pre_window_leakage_by_close_time: 0, pre_window_leakage_by_open_time: 0,
      post_window_excluded: 0,
    },
    candidate: structuredClone(REAL_PLAN.candidate),
    provenance: {
      source_sha256: sourceSha, source_format: 'run-json', declared_source_sha256: null,
      manifest_sha256: null, ea_sha256: null, config_sha256: null,
    },
    provenance_limits: [...REAL_PLAN.provenance_limits],
  }
}

function coverage(day, met = true) {
  return {
    required_through: day, declared_to_date: day, last_trade_close_date: day, data_through: day, met,
  }
}

function pendingResult() {
  return makeResult({
    status: 'pending', asOf: '2027-01-05', elapsed: 10, stats: null, provisional: STATS_PENDING,
    criteria: {
      min_days: { required: 30, actual: 10, met: false },
      min_trades: { required: 30, actual: 5, met: false },
      data_coverage: coverage('2027-01-05'),
      net_profit_positive: { requirement: '> 0', actual: 20, met: true },
      profit_factor_at_least: { required: 1.2, actual: 3, met: true },
    },
    pendingReasons: ['elapsed days 10 < min_days 30', 'forward trades 5 < min_trades 30'],
  })
}
function passedResult() {
  return makeResult({
    status: 'passed', asOf: '2027-01-26', elapsed: 31, stats: STATS_PASSED, provisional: null,
    criteria: {
      min_days: { required: 30, actual: 31, met: true },
      min_trades: { required: 30, actual: 35, met: true },
      data_coverage: coverage('2027-01-26'),
      net_profit_positive: { requirement: '> 0', actual: 275, met: true },
      profit_factor_at_least: { required: 1.2, actual: 3.75, met: true },
    },
  })
}
function failedResult() {
  return makeResult({
    status: 'failed', asOf: '2027-01-26', elapsed: 31, stats: STATS_FAILED, provisional: null,
    criteria: {
      min_days: { required: 30, actual: 31, met: true },
      min_trades: { required: 30, actual: 35, met: true },
      data_coverage: coverage('2027-01-26'),
      net_profit_positive: { requirement: '> 0', actual: -90, met: false },
      profit_factor_at_least: { required: 1.2, actual: 0.625, met: false },
    },
    failureReasons: ['net profit -90 is not > 0', 'profit factor 0.625 is below the required 1.2'],
  })
}

test('pending, passed and failed results validate against the real plan and derive the matching status', async () => {
  const p = await parseForwardPlan(PLAN_TEXT)
  for (const [raw, expected] of [[pendingResult(), 'PENDING'], [passedResult(), 'PASSED'], [failedResult(), 'FAILED']]) {
    const r = parseForwardResult(textOf(raw), p)
    assert.equal(r.status, raw.status)
    assert.equal(deriveForwardStatus(p, r), expected)
    const caveat = deriveForwardCaveat(p, r)
    assert.ok(caveat.startsWith(`plan ${p.plan_id.slice(0, 12)} registered 2026-12-26;`), caveat)
    assert.match(caveat, /This is evidence from submitted forward data, not a guarantee or live-trading approval\.$/)
    assert.ok(!textOf(r).includes('C:\\\\') && !textOf(r).includes('Users\\\\'))
  }
  const pending = deriveForwardCaveat(p, pendingResult())
  assert.match(pending, /elapsed days 10 < min_days 30/)
  const passed = deriveForwardCaveat(p, passedResult())
  assert.match(passed, /31 elapsed days/)
  assert.match(passed, /35 forward trades/)
  assert.match(passed, /PF 3\.75/)
  const failed = deriveForwardCaveat(p, failedResult())
  assert.match(failed, /FAILED/)
  assert.match(failed, /net profit -90 is not > 0/)
  const noResult = deriveForwardCaveat(p, null)
  assert.match(noResult, /^plan 1fe694248781 registered 2026-12-26; no evaluation result attached/)
  assert.match(noResult, /forward window starts 2026-12-26/)
  assert.equal(deriveForwardStatus(p, null), 'PENDING')
  assert.equal(deriveForwardStatus(p, { ...passedResult(), plan_id: 'f'.repeat(64) }), 'PENDING')
})

test('a result for a different plan_id is rejected and can never derive PASSED', async () => {
  const p = await parseForwardPlan(PLAN_TEXT)
  const otherPlan = { ...p, plan_id: 'f'.repeat(64) }
  assert.throws(() => parseForwardResult(textOf(passedResult()), otherPlan), /plan_id.*does not match/i)
  const raw = passedResult(); raw.plan_id = 'f'.repeat(64)
  assert.throws(() => parseForwardResult(textOf(raw), p), /plan_id.*does not match/i)
  assert.equal(deriveForwardStatus(p, raw), 'PENDING')
})

test('result schemas, statuses, non-finite numbers and oversized/malformed input are rejected', async () => {
  const p = await parseForwardPlan(PLAN_TEXT)
  const badSchema = passedResult(); badSchema.schema = 'piplens.forward_validation.result/2'
  assert.throws(() => parseForwardResult(textOf(badSchema), p), /schema/i)
  const badStatus = passedResult(); badStatus.status = 'approved'
  assert.throws(() => parseForwardResult(textOf(badStatus), p), /status/i)
  assert.throws(() => parseForwardResult('{"schema":', p), /not valid JSON/i)
  assert.throws(() => parseForwardResult('[]', p), /JSON object/i)
  assert.throws(() => parseForwardResult('x'.repeat(MAX_FORWARD_RESULT_CHARS + 1), p), /too large/i)

  const text = textOf(passedResult()).replace(/"net_profit":275/g, '"net_profit":1e999')
  assert.notEqual(text, textOf(passedResult()))
  assert.throws(() => parseForwardResult(text, p), /finite/i)
  const nan = textOf(passedResult()).replace('"elapsed_days":31', '"elapsed_days":NaN')
  assert.throws(() => parseForwardResult(nan, p), /not valid JSON/i)

  const missingCriteria = passedResult(); delete missingCriteria.criteria.min_trades
  assert.throws(() => parseForwardResult(textOf(missingCriteria), p), /criteria|min_trades/i)
  const missingStats = passedResult(); missingStats.stats = null
  assert.throws(() => parseForwardResult(textOf(missingStats), p), /stats/i)
  const extraStats = passedResult(); extraStats.provisional_stats = STATS_PENDING
  assert.throws(() => parseForwardResult(textOf(extraStats), p), /provisional_stats|stats/i)
  const pendingWithStats = pendingResult(); pendingWithStats.stats = STATS_PASSED; pendingWithStats.provisional_stats = null
  assert.throws(() => parseForwardResult(textOf(pendingWithStats), p), /stats/i)
})

test('result status must agree with criteria and reasons: no forged pass/fail/pending', async () => {
  const p = await parseForwardPlan(PLAN_TEXT)
  const cases = [
    [() => ({ ...failedResult(), status: 'passed', failure_reasons: [] }), /inconsistent/i],
    [() => ({ ...pendingResult(), status: 'passed', pending_reasons: [] }), /inconsistent/i],
    [() => ({ ...passedResult(), status: 'failed' }), /inconsistent/i],
    [() => ({ ...passedResult(), status: 'pending' }), /inconsistent/i],
    [() => { const r = passedResult(); r.criteria.min_days.met = false; return r }, /inconsistent/i],
    [() => { const r = passedResult(); r.failure_reasons = ['forged']; return r }, /inconsistent/i],
    [() => { const r = pendingResult(); r.pending_reasons = []; return r }, /inconsistent/i],
    [() => { const r = pendingResult(); r.pending_reasons = ['one reason']; return r }, /inconsistent/i],
    [() => { const r = failedResult(); r.failure_reasons = ['one reason']; return r }, /inconsistent/i],
    [() => { const r = failedResult(); r.pending_reasons = ['still pending']; return r }, /inconsistent/i],
    [() => { const r = pendingResult(); r.provisional_stats.net_profit = 1e999; return r }, /finite/i],
  ]
  for (const [build, pattern] of cases) {
    assert.throws(() => parseForwardResult(textOf(build()), p), pattern)
  }
})

test('result must stay consistent with the attached plan, criteria actuals, dates, stats and accounting', async () => {
  const p = await parseForwardPlan(PLAN_TEXT)
  const reject = (build, pattern) => assert.throws(() => parseForwardResult(textOf(build()), p), pattern)
  reject(() => { const r = passedResult(); r.thresholds.min_days = 14; return r }, /threshold/i)
  reject(() => { const r = passedResult(); r.forward_start = '2026-12-25'; return r }, /forward_start/i)
  reject(() => { const r = passedResult(); r.candidate.symbol = 'EURUSD'; return r }, /candidate/i)
  reject(() => { const r = passedResult(); r.label = 'other'; return r }, /label/i)
  reject(() => { const r = passedResult(); r.provenance.manifest_sha256 = 'c'.repeat(64); return r }, /provenance/i)
  reject(() => { const r = passedResult(); r.provenance_limits = ['changed']; return r }, /provenance_limits/i)
  reject(() => { const r = passedResult(); r.provenance.source_sha256 = 'xyz'; return r }, /source_sha256/i)
  reject(() => { const r = passedResult(); r.elapsed_days = 30; return r }, /elapsed_days/i)
  reject(() => { const r = passedResult(); r.as_of = '2026-12-25'; return r }, /as_of/i)
  reject(() => { const r = passedResult(); r.evaluated_at = '2027-01-26T12:00:00'; return r }, /evaluated_at/i)
  reject(() => { const r = passedResult(); r.criteria.min_trades.actual = 34; return r }, /min_trades|actual/i)
  reject(() => { const r = passedResult(); r.criteria.min_days.actual = 30; return r }, /min_days|actual/i)
  reject(() => { const r = passedResult(); r.criteria.data_coverage.met = false; return r }, /data_coverage/i)
  reject(() => { const r = passedResult(); r.criteria.data_coverage.data_through = '2027-01-01'; r.criteria.data_coverage.last_trade_close_date = '2027-01-01'; return r }, /data_coverage/i)
  reject(() => { const r = passedResult(); r.criteria.data_coverage.required_through = '2027-01-25'; return r }, /data_coverage/i)
  reject(() => { const r = passedResult(); r.criteria.net_profit_positive.actual = 276; return r }, /net_profit_positive|actual/i)
  reject(() => { const r = passedResult(); r.criteria.net_profit_positive.met = false; return r }, /net_profit_positive|status/i)
  reject(() => { const r = passedResult(); r.criteria.profit_factor_at_least.actual = 3.7; return r }, /profit_factor_at_least|actual/i)
  reject(() => { const r = passedResult(); r.criteria.profit_factor_at_least.met = false; return r }, /profit_factor_at_least|status/i)
  reject(() => { const r = passedResult(); r.acct = 1; return r }, /unexpected/i)
  reject(() => { const r = passedResult(); r.accounting.included_trades = 34; return r }, /accounting|included_trades/i)
  reject(() => { const r = passedResult(); r.accounting.pre_window_leakage = 3; return r }, /accounting|pre_window_leakage/i)
  reject(() => { const r = passedResult(); r.accounting.input_trades = 99; return r }, /accounting|input_trades/i)
  reject(() => { const r = passedResult(); r.stats.trades = 34; return r }, /stats.*trades|trades/i)
  reject(() => { const r = passedResult(); r.stats.wins = 24; return r }, /wins|win_rate/i)
  reject(() => { const r = passedResult(); r.stats.net_profit = 276; return r }, /net_profit|gross/i)
  reject(() => { const r = passedResult(); r.stats.profit_factor = 3.0; r.criteria.profit_factor_at_least.actual = 3.0; return r }, /profit_factor/i)
  reject(() => { const r = passedResult(); r.stats.profit_factor = null; r.criteria.profit_factor_at_least.actual = null; r.criteria.profit_factor_at_least.met = false; r.status = 'failed'; r.failure_reasons = ['x']; return r }, /profit_factor/i)
})

test('keyed Vetting caveats: original five bullets unchanged; forward evidence appends its own bullet', async () => {
  const base = deriveVettingCaveats({})
  assert.deepEqual(base.map(c => c.id), [
    'retrospective-holdout', 'no-bar-tick-replay', 'no-true-random-benchmark', 'late-fill-proxy', 'no-live-approval',
  ])
  assert.equal(base.length, 5)
  assert.equal(base[4].title, 'No live approval.')
  assert.equal(base[4].text, 'Even a full pass only earns independent forward/demo testing; it does not prove future profitability or remove overfitting risk.')
  assert.equal(base[4].testId, 'caveat-no-live-approval')

  const p = await parseForwardPlan(PLAN_TEXT)
  for (const [raw, expected] of [[null, 'PENDING'], [pendingResult(), 'PENDING'], [passedResult(), 'PASSED'], [failedResult(), 'FAILED']]) {
    const forward = { status: expected, caveat: deriveForwardCaveat(p, raw) }
    const caveats = deriveVettingCaveats({ forward })
    assert.equal(caveats.length, 6)
    assert.deepEqual(caveats.slice(0, 5), base, 'the original five bullets must stay identical')
    assert.ok(caveats.some(c => c.id === 'no-live-approval'), 'truthful no-live-approval bullet remains')
    const bullet = caveats[5]
    assert.equal(bullet.id, 'forward-validation-caveat')
    assert.equal(bullet.testId, 'forward-validation-caveat')
    assert.equal(bullet.title, `Forward validation ${expected}:`)
    assert.ok(bullet.text.startsWith(`plan ${p.plan_id.slice(0, 12)} registered 2026-12-26;`), bullet.text)
    assert.match(bullet.text, /This is evidence from submitted forward data, not a guarantee or live-trading approval\.$/)
    assert.equal(caveats[0].id, 'retrospective-holdout')
  }
  assert.deepEqual(deriveVettingCaveats({ forward: null }), base)
})

const memStorage = () => {
  const data = new Map()
  return { data, getItem: k => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: k => data.delete(k) }
}

test('forward evidence is stored per run as {plan, result?} with validation, reload and quota handling', async () => {
  const p = await parseForwardPlan(PLAN_TEXT)
  const storage = memStorage()
  assert.equal(forwardProofStorageKey('run-a'), 'piplens.forwardproof.run-a')
  assert.deepEqual(await loadStoredForwardProof('run-a', storage), { evidence: null, error: '' })

  const withPlan = await storeForwardPlanText('run-a', PLAN_TEXT, null, storage)
  assert.equal(withPlan.plan.plan_id, p.plan_id)
  assert.equal(withPlan.result, null)
  assert.equal(storage.getItem('piplens.forwardproof.run-a'), textOf({ plan: p }))
  assert.equal(storage.getItem('piplens.forwardproof.run-b'), null)

  const loadedPlan = await loadStoredForwardProof('run-a', storage)
  assert.equal(loadedPlan.error, '')
  assert.equal(loadedPlan.evidence.plan.plan_id, p.plan_id)
  assert.equal(loadedPlan.evidence.result, null)
  assert.equal((await loadStoredForwardProof('run-b', storage)).evidence, null)

  const passedText = textOf(passedResult())
  const withResult = storeForwardResultText('run-a', passedText, withPlan.plan, storage)
  assert.equal(withResult.result.status, 'passed')
  assert.deepEqual(JSON.parse(storage.getItem('piplens.forwardproof.run-a')).result, passedResult())
  const loadedResult = await loadStoredForwardProof('run-a', storage)
  assert.equal(loadedResult.evidence.result.status, 'passed')
  assert.equal(deriveForwardStatus(loadedResult.evidence.plan, loadedResult.evidence.result), 'PASSED')

  // Re-attaching the same plan keeps its result; attaching a different (validly hashed) plan drops it.
  const sameAgain = await storeForwardPlanText('run-a', PLAN_TEXT, withResult, storage)
  assert.equal(sameAgain.result.status, 'passed')
  const otherContent = withoutId(plan()); otherContent.thresholds.min_days = 20
  const otherId = sha256(canonicalForwardPlanContent(otherContent))
  const otherPlan = { plan_id: otherId, ...otherContent }
  assert.notEqual(otherId, p.plan_id)
  const replaced = await storeForwardPlanText('run-a', textOf(otherPlan), withResult, storage)
  assert.equal(replaced.plan.plan_id, otherId)
  assert.equal(replaced.result, null)
  assert.equal(JSON.parse(storage.getItem('piplens.forwardproof.run-a')).result, undefined)
  assert.throws(() => storeForwardResultText('run-a', passedText, replaced.plan, storage), /plan_id.*does not match/i)
  assert.equal(JSON.parse(storage.getItem('piplens.forwardproof.run-a')).result, undefined, 'mismatch wrote nothing')

  // A failed attach leaves the current evidence untouched.
  const before = storage.getItem('piplens.forwardproof.run-a')
  await assert.rejects(storeForwardPlanText('run-a', textOf({ ...otherPlan, thresholds: { ...otherPlan.thresholds, min_days: 5 } }), replaced, storage), /integrity|plan_id/i)
  assert.equal(storage.getItem('piplens.forwardproof.run-a'), before)

  // Back to the real plan, then remove result (plan stays) and remove plan (key gone).
  const realAgain = await storeForwardPlanText('run-a', PLAN_TEXT, replaced, storage)
  const passedAgain = storeForwardResultText('run-a', passedText, realAgain.plan, storage)
  assert.equal(passedAgain.result.status, 'passed')
  removeStoredForwardResult('run-a', realAgain.plan, storage)
  const noResult = JSON.parse(storage.getItem('piplens.forwardproof.run-a'))
  assert.deepEqual(noResult, { plan: p })
  removeStoredForwardProof('run-a', storage)
  assert.equal(storage.getItem('piplens.forwardproof.run-a'), null)
})

test('corrupt stored forward evidence and storage quota/unavailable errors are reported, not trusted', async () => {
  const p = await parseForwardPlan(PLAN_TEXT)
  const storage = memStorage()
  await storeForwardPlanText('run-a', PLAN_TEXT, null, storage)
  const key = 'piplens.forwardproof.run-a'
  const good = storage.getItem(key)

  storage.setItem(key, '{"plan":')
  let loaded = await loadStoredForwardProof('run-a', storage)
  assert.equal(loaded.evidence, null)
  assert.match(loaded.error, /could not be loaded/i)

  const tampered = JSON.parse(good); tampered.plan.thresholds.min_days = 5
  storage.setItem(key, textOf(tampered))
  loaded = await loadStoredForwardProof('run-a', storage)
  assert.equal(loaded.evidence, null)
  assert.match(loaded.error, /integrity|plan_id/i)

  const badResult = JSON.parse(good); badResult.result = { ...passedResult(), status: 'passed', plan_id: 'f'.repeat(64) }
  storage.setItem(key, textOf(badResult))
  loaded = await loadStoredForwardProof('run-a', storage)
  assert.equal(loaded.evidence, null)
  assert.match(loaded.error, /plan_id.*does not match/i)

  const quota = {
    getItem: () => null,
    setItem: () => { throw new Error('QuotaExceededError') },
    removeItem: () => { throw new Error('denied') },
  }
  await assert.rejects(storeForwardPlanText('run-a', PLAN_TEXT, null, quota), /Could not save.*local storage/i)
  assert.throws(() => storeForwardResultText('run-a', textOf(passedResult()), p, quota), /Could not save.*local storage/i)
  assert.throws(() => removeStoredForwardResult('run-a', p, quota), /Could not (save|remove)/i)
  assert.throws(() => removeStoredForwardProof('run-a', quota), /Could not remove/i)

  loaded = await loadStoredForwardProof('run-a', { ...memStorage(), getItem: () => { throw new Error('blocked') } })
  assert.equal(loaded.evidence, null)
  assert.match(loaded.error, /could not be read/i)
})
