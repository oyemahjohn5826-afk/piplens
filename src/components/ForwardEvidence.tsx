import { useRef, useState, type ChangeEvent } from 'react'
import { AlertTriangle, ClipboardList, Trash2, Upload } from 'lucide-react'
import { fmt, money } from '../lib'
import {
  FORWARD_PLAN_SCHEMA, MAX_FORWARD_PLAN_CHARS, MAX_FORWARD_RESULT_CHARS,
  deriveForwardStatus, removeStoredForwardProof, removeStoredForwardResult,
  storeForwardPlanText, storeForwardResultText,
  type ForwardEvidence as ForwardEvidenceModel, type ForwardResult, type ForwardStats,
  type ForwardStatusName, type ForwardThresholds,
} from '../proofModel'

function errorMessage(error: unknown): string {
  return String((error as { message?: unknown } | null)?.message ?? error)
}
function pf(value: number | null): string {
  return value === null ? 'n/a (gross loss is zero)' : `${fmt(value, 2)}×`
}
function thresholdsLabel(thresholds: ForwardThresholds): string {
  return `${fmt(thresholds.min_days, 0)} days / ${fmt(thresholds.min_trades, 0)} trades / PF ≥ ${fmt(thresholds.min_profit_factor, 2)}`
}
const STATUS_CLASS: Record<ForwardStatusName, string> = {
  PENDING: 'vet-status vet-status-insufficient',
  PASSED: 'vet-status vet-status-pass',
  FAILED: 'vet-status vet-status-fail',
}

function StatsFacts({ stats }: { stats: ForwardStats }) {
  return <div className="proof-facts mt-2" data-testid="forward-stats">
    <div className="proof-fact"><span className="k">Closed forward trades</span><b className="v" data-testid="forward-stats-trades">{fmt(stats.trades, 0)}</b></div>
    <div className="proof-fact"><span className="k">Net profit</span><b className="v" data-testid="forward-stats-net">{money(stats.net_profit, 2, true)}</b></div>
    <div className="proof-fact"><span className="k">Profit factor</span><b className="v" data-testid="forward-stats-pf">{pf(stats.profit_factor)}</b></div>
    <div className="proof-fact"><span className="k">Win rate</span><b className="v" data-testid="forward-stats-win-rate">{fmt(stats.win_rate_pct, 2)}%</b></div>
    <div className="proof-fact"><span className="k">Wins / losses / zero P&amp;L</span><b className="v" data-testid="forward-stats-wins">{fmt(stats.wins, 0)} / {fmt(stats.losses, 0)} / {fmt(stats.zero_pnl_trades, 0)}</b></div>
    <div className="proof-fact"><span className="k">Gross profit</span><b className="v" data-testid="forward-stats-gross-profit">{money(stats.gross_profit, 2, true)}</b></div>
    <div className="proof-fact"><span className="k">Gross loss</span><b className="v" data-testid="forward-stats-gross-loss">{money(stats.gross_loss, 2)}</b></div>
    <div className="proof-fact"><span className="k">Max drawdown (closed-trade curve)</span><b className="v" data-testid="forward-stats-max-dd">{money(stats.max_drawdown, 2)} ({stats.max_drawdown_pct === null ? 'n/a' : `${fmt(stats.max_drawdown_pct, 2)}%`})</b></div>
  </div>
}

function criteriaRows(result: ForwardResult) {
  const c = result.criteria
  return [
    { id: 'min_days', label: 'Minimum elapsed days', required: `≥ ${fmt(c.min_days.required, 0)} days`, actual: `${fmt(c.min_days.actual, 0)} days`, met: c.min_days.met },
    { id: 'min_trades', label: 'Minimum forward trades', required: `≥ ${fmt(c.min_trades.required, 0)}`, actual: fmt(c.min_trades.actual, 0), met: c.min_trades.met },
    {
      id: 'data_coverage', label: 'Data coverage through as_of', required: `through ${c.data_coverage.required_through}`,
      actual: `${c.data_coverage.data_through ?? 'unknown'} (declared ${c.data_coverage.declared_to_date ?? '—'}, last close ${c.data_coverage.last_trade_close_date ?? '—'})`,
      met: c.data_coverage.met,
    },
    { id: 'net_profit_positive', label: 'Net profit positive', required: c.net_profit_positive.requirement, actual: money(c.net_profit_positive.actual, 2, true), met: c.net_profit_positive.met },
    {
      id: 'profit_factor_at_least', label: 'Profit factor at least threshold', required: `≥ ${fmt(c.profit_factor_at_least.required, 2)}`,
      actual: c.profit_factor_at_least.actual === null ? 'undefined (not a pass)' : fmt(c.profit_factor_at_least.actual, 2),
      met: c.profit_factor_at_least.met,
    },
  ]
}

/**
 * Forward-validation evidence for one run: a registered plan (canonical plan_id verified in the
 * browser) and an optional evaluation result validated against it. Separate from the seven gates.
 * Every rendered value comes from the validated model; local paths in the input are never rendered.
 */
export default function ForwardEvidence({ runId, evidence, storedError, onEvidenceChange }: {
  runId: string
  evidence: ForwardEvidenceModel | null
  storedError: string
  onEvidenceChange: (evidence: ForwardEvidenceModel | null) => void
}) {
  const planInput = useRef<HTMLInputElement>(null)
  const resultInput = useRef<HTMLInputElement>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const message = error || storedError
  const plan = evidence?.plan ?? null
  const result = evidence?.result ?? null
  const status = plan ? deriveForwardStatus(plan, result) : null

  async function onPlanFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (!file) return
    setError('')
    setBusy(true)
    try {
      if (file.size > MAX_FORWARD_PLAN_CHARS) {
        throw new Error(`Forward plan file is too large (${Math.ceil(file.size / 1024)} KB). The limit is ${Math.round(MAX_FORWARD_PLAN_CHARS / 1024)} KB.`)
      }
      const next = await storeForwardPlanText(runId, await file.text(), evidence)
      onEvidenceChange(next)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function onResultFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (!file) return
    setError('')
    setBusy(true)
    try {
      if (!evidence) throw new Error('Attach the forward plan first — a forward result is only validated against its plan.')
      if (file.size > MAX_FORWARD_RESULT_CHARS) {
        throw new Error(`Forward result file is too large (${Math.ceil(file.size / 1024)} KB). The limit is ${Math.round(MAX_FORWARD_RESULT_CHARS / 1024)} KB.`)
      }
      const next = storeForwardResultText(runId, await file.text(), evidence.plan)
      onEvidenceChange(next)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  function onRemovePlan() {
    setError('')
    try {
      removeStoredForwardProof(runId)
      onEvidenceChange(null)
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  function onRemoveResult() {
    if (!evidence) return
    setError('')
    try {
      removeStoredForwardResult(runId, evidence.plan)
      onEvidenceChange({ plan: evidence.plan, result: null })
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return <section className="card proof-panel p-4 md:p-5" data-testid="forwardproof-panel" aria-labelledby="forwardproof-title">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="flex items-start gap-2.5 min-w-0">
        <div className="rounded-lg bg-[#edf7fa] text-[#147497] p-1.5"><ClipboardList size={15} aria-hidden="true" /></div>
        <div className="min-w-0">
          <div className="section-kicker">Forward-validation evidence · separate from the seven gates</div>
          <h3 id="forwardproof-title" className="font-bold text-[14px] text-slate-800">Forward validation plan &amp; result</h3>
          <p className="text-[10.5px] text-slate-500 mt-0.5 leading-relaxed">A pre-registered plan freezes the candidate, forward start, baseline and thresholds; the optional evaluation result is attached separately. Validated in this browser and stored for this run only.</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="vet-btn-secondary" onClick={() => planInput.current?.click()} disabled={busy}>
          <Upload size={13} aria-hidden="true" />Attach forward plan (.json)
        </button>
        <input
          ref={planInput} type="file" accept=".json,application/json" className="sr-only"
          data-testid="forwardplan-file-input" aria-label="Attach forward plan (.json)" onChange={onPlanFile}
        />
        <button type="button" className="vet-btn-secondary" onClick={() => resultInput.current?.click()} disabled={busy}>
          <Upload size={13} aria-hidden="true" />Attach forward result (.json)
        </button>
        <input
          ref={resultInput} type="file" accept=".json,application/json" className="sr-only"
          data-testid="forwardresult-file-input" aria-label="Attach forward result (.json)" onChange={onResultFile}
        />
        {evidence && <button type="button" className="vet-btn-secondary" onClick={onRemovePlan} disabled={busy}>
          <Trash2 size={13} aria-hidden="true" />Remove forward plan
        </button>}
        {evidence?.result && <button type="button" className="vet-btn-secondary" onClick={onRemoveResult} disabled={busy}>
          <Trash2 size={13} aria-hidden="true" />Remove forward result
        </button>}
      </div>
    </div>

    {message && <div className="vet-alert mt-3" role="alert" data-testid="forwardproof-error">{message}</div>}

    {!evidence && <div className="mt-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-3 text-[10.5px] text-slate-500 leading-relaxed">
      Attach the <b>forward_plan.json</b> written by <b>proof.forward_validation register</b> (schema <span className="mono">{FORWARD_PLAN_SCHEMA}</span>). The browser checks its frozen fields and recomputes the canonical-JSON SHA-256 <b>plan_id</b>. Then optionally attach the result JSON from <b>evaluate</b>. A plan alone is <b>PENDING</b> — never a pass. <b>Attach forward result (.json)</b> needs a plan first.
    </div>}

    {evidence && plan && status && <>
      <div className="mt-3" data-testid="forward-summary">
        <div className="flex flex-wrap items-center gap-2">
          <span className={STATUS_CLASS[status]} data-testid="forward-status">{status}</span>
          <span className="text-[10.5px] text-slate-500">Forward validation · evidence on the submitted statement, not a guarantee or live approval</span>
        </div>
        {status === 'PENDING' && <div className="proof-warn mt-2" data-testid="forward-pending-note" role="status">
          <AlertTriangle size={14} aria-hidden="true" />
          <span>{result ? 'Pending is not a pass. Provisional statistics are not forward-validation evidence.' : 'No evaluation result attached. A registered plan is not a pass.'}</span>
        </div>}

        <div className="proof-facts mt-2">
          <div className="proof-fact"><span className="k">Candidate run id</span><b className="v mono" data-testid="forward-candidate-run">{plan.candidate.run_id}</b></div>
          <div className="proof-fact"><span className="k">Strategy</span><b className="v" data-testid="forward-candidate-strategy">{plan.candidate.strategy ?? '—'}</b></div>
          <div className="proof-fact"><span className="k">Symbol</span><b className="v" data-testid="forward-candidate-symbol">{plan.candidate.symbol ?? '—'}</b></div>
          <div className="proof-fact"><span className="k">Timeframe</span><b className="v" data-testid="forward-candidate-timeframe">{plan.candidate.timeframe ?? '—'}</b></div>
          <div className="proof-fact"><span className="k">Plan ID (short)</span><b className="v mono" data-testid="forward-plan-id-short">{plan.plan_id.slice(0, 12)}…</b></div>
          <div className="proof-fact"><span className="k">Plan ID (full SHA-256)</span><b className="v mono" data-testid="forward-plan-id">{plan.plan_id}</b></div>
          <div className="proof-fact"><span className="k">Forward start</span><b className="v" data-testid="forward-start">{plan.window.forward_start}</b></div>
          <div className="proof-fact"><span className="k">Registered at</span><b className="v" data-testid="forward-registered-at">{plan.registered_at}</b></div>
          <div className="proof-fact"><span className="k">Frozen thresholds</span><b className="v" data-testid="forward-thresholds">{thresholdsLabel(plan.thresholds)}</b></div>
          <div className="proof-fact"><span className="k">Minimum elapsed days</span><b className="v" data-testid="forward-threshold-days">{fmt(plan.thresholds.min_days, 0)} days</b></div>
          <div className="proof-fact"><span className="k">Minimum forward trades</span><b className="v" data-testid="forward-threshold-trades">{fmt(plan.thresholds.min_trades, 0)}</b></div>
          <div className="proof-fact"><span className="k">Minimum profit factor</span><b className="v" data-testid="forward-threshold-pf">{fmt(plan.thresholds.min_profit_factor, 2)}</b></div>
          <div className="proof-fact"><span className="k">Baseline trades (closed before forward start)</span><b className="v" data-testid="forward-baseline-trades">{fmt(plan.candidate.baseline.trades, 0)}</b></div>
          <div className="proof-fact"><span className="k">Baseline net profit</span><b className="v" data-testid="forward-baseline-net">{money(plan.candidate.baseline.net_profit, 2, true)}</b></div>
          <div className="proof-fact"><span className="k">Baseline profit factor</span><b className="v" data-testid="forward-baseline-pf">{plan.candidate.baseline.profit_factor === null ? 'n/a' : `${fmt(plan.candidate.baseline.profit_factor, 2)}×`}</b></div>
        </div>

        <div className="proof-holdout" data-testid="forward-provenance">
          <b>Plan provenance (as supplied — not independently authenticated).</b>{' '}
          EA sha256: <span className="mono" data-testid="forward-provenance-ea">{plan.provenance.ea_sha256 ?? 'not supplied'}</span> ·{' '}
          config sha256: <span className="mono" data-testid="forward-provenance-config">{plan.provenance.config_sha256 ?? 'not supplied'}</span> ·{' '}
          manifest sha256: <span className="mono" data-testid="forward-provenance-manifest">{plan.provenance.manifest_sha256 ?? 'not supplied'}</span>{' '}
          · candidate source sha256: <span className="mono" data-testid="forward-source-hash">{plan.candidate.source_sha256}</span>{' '}
          · declared source sha256: <span className="mono" data-testid="forward-declared-source-hash">{plan.candidate.declared_source_sha256 ?? 'not declared'}</span>
          {plan.provenance.ea_sha256_source && <span> · EA hash from {plan.provenance.ea_sha256_source}</span>}
          {plan.provenance.config_sha256_source && <span> · config hash from {plan.provenance.config_sha256_source}</span>}
        </div>
      </div>

      {result && <div className="mt-3" data-testid="forward-result-summary">
        <div className="proof-facts mt-2">
          <div className="proof-fact"><span className="k">Evaluated at</span><b className="v" data-testid="forward-evaluated-at">{result.evaluated_at}</b></div>
          <div className="proof-fact"><span className="k">As of</span><b className="v" data-testid="forward-as-of">{result.as_of}</b></div>
          <div className="proof-fact"><span className="k">Elapsed days</span><b className="v" data-testid="forward-elapsed-days">{fmt(result.elapsed_days, 0)}</b></div>
          <div className="proof-fact"><span className="k">Result source SHA-256</span><b className="v mono" data-testid="forward-result-source-hash">{result.provenance.source_sha256}</b></div>
          <div className="proof-fact"><span className="k">Result source format</span><b className="v" data-testid="forward-result-source-format">{result.provenance.source_format}</b></div>
        </div>

        <div className="proof-holdout" data-testid="forward-accounting">
          <b>Accounting.</b> Included forward trades {fmt(result.accounting.included_trades, 0)} of {fmt(result.accounting.input_trades, 0)} input · pre-window leakage excluded {fmt(result.accounting.pre_window_leakage, 0)} (by close {fmt(result.accounting.pre_window_leakage_by_close_time, 0)}, by open {fmt(result.accounting.pre_window_leakage_by_open_time, 0)}) · post-window excluded {fmt(result.accounting.post_window_excluded, 0)}. Only closed trades closing inside the forward window are scored.
        </div>

        <div className="text-[11px] font-bold text-slate-700 mt-3" data-testid="forward-stats-title">
          {result.status === 'pending' ? 'Provisional statistics — pending, NOT validation evidence' : `Evaluated forward statistics — result ${result.status.toUpperCase()}`}
        </div>
        <StatsFacts stats={(result.stats ?? result.provisional_stats) as ForwardStats} />

        <div className="vet-mini-table-wrap">
          <table className="vet-mini-table" data-testid="forward-criteria-table">
            <thead><tr><th scope="col">Criterion</th><th scope="col">Required</th><th scope="col">Actual</th><th scope="col">Result</th></tr></thead>
            <tbody>{criteriaRows(result).map(row => <tr key={row.id} data-criterion={row.id} data-met={row.met ? 'true' : 'false'}>
              <td className="wrap">{row.label}</td>
              <td>{row.required}</td>
              <td className="wrap">{row.actual}</td>
              <td className={row.met ? 'positive font-semibold' : 'negative font-semibold'}>{row.met ? 'Met' : 'Not met'}</td>
            </tr>)}</tbody>
          </table>
        </div>

        {result.pending_reasons.length > 0 && <div className="proof-warn mt-2" data-testid="forward-pending-reasons" role="status">
          <AlertTriangle size={14} aria-hidden="true" /><span><b>Pending reasons:</b> {result.pending_reasons.join('; ')}</span>
        </div>}
        {result.failure_reasons.length > 0 && <div className="proof-warn mt-2" data-testid="forward-failure-reasons" role="status">
          <AlertTriangle size={14} aria-hidden="true" /><span><b>Failure reasons:</b> {result.failure_reasons.join('; ')}</span>
        </div>}
      </div>}

      <div className="proof-proves mt-3" data-testid="forward-prose">
        <div>
          <h4>What this evidence is</h4>
          <p><b>Evidence on the submitted statement — not a guarantee or live-trading approval.</b> Forward validation is evidence that the candidate survived a pre-registered period on data supplied after the plan was frozen. It is separate evidence: it does not replace any of the seven backtest gates or change their verdict counts.</p>
          <p><b>The evaluator cannot verify that the registered EA or config actually ran</b> unless reliable source provenance (EA and config hashes bound to this statement) is provided. Hashes recorded in the plan are taken from the supplied plan/manifest and are not independently authenticated. A pending result is not a pass; provisional statistics are not forward-validation evidence.</p>
        </div>
        <div>
          <h4>Limits recorded in the plan</h4>
          <ul data-testid="forward-limits">
            {plan.provenance_limits.map((limit, index) => <li key={index}>{limit}</li>)}
          </ul>
        </div>
      </div>
    </>}
  </section>
}
