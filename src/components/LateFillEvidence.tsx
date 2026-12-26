import { useRef, useState, type ChangeEvent } from 'react'
import { Timer, Trash2, Upload } from 'lucide-react'
import { fmt, money } from '../lib'
import {
  MAX_LATE_FILL_PROOF_CHARS, deriveLateFillGate, parseLateFillEvidence, removeStoredLateFillProof,
  storeLateFillProofText, type LateFillEvidence as LateFillEvidenceModel,
} from '../proofModel'

function errorMessage(error: unknown): string {
  return String((error as { message?: unknown } | null)?.message ?? error)
}
function pf(value: number | null): string {
  return value === null ? '∞*' : fmt(value, 2)
}

/**
 * Entry-fill latency replay evidence for one run. Every rendered value comes from the
 * validated late-fill model (plain numbers/text); local paths in the file are never carried.
 */
export default function LateFillEvidence({ runId, evidence, storedError, onEvidenceChange }: {
  runId: string
  evidence: LateFillEvidenceModel | null
  storedError: string
  onEvidenceChange: (evidence: LateFillEvidenceModel | null) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const message = error || storedError
  const view = evidence ? deriveLateFillGate(evidence) : null

  async function onFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (!file) return
    setError('')
    setBusy(true)
    try {
      if (file.size > MAX_LATE_FILL_PROOF_CHARS) {
        throw new Error(`Late-fill evidence file is too large (${Math.ceil(file.size / 1024)} KB). The limit is ${Math.round(MAX_LATE_FILL_PROOF_CHARS / 1024)} KB.`)
      }
      const text = await file.text()
      const parsed = parseLateFillEvidence(text)
      // Throws a readable error on quota/unavailable storage; only then is the evidence attached in the UI.
      storeLateFillProofText(runId, text)
      onEvidenceChange(parsed)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  function onRemove() {
    setError('')
    try {
      removeStoredLateFillProof(runId)
      onEvidenceChange(null)
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return <section className="card proof-panel p-4 md:p-5" data-testid="latefillproof-panel" aria-labelledby="latefillproof-title">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="flex items-start gap-2.5 min-w-0">
        <div className="rounded-lg bg-[#edf7fa] text-[#147497] p-1.5"><Timer size={15} aria-hidden="true" /></div>
        <div className="min-w-0">
          <div className="section-kicker">Late-fill replay evidence</div>
          <h3 id="latefillproof-title" className="font-bold text-[14px] text-slate-800">Late-fill replay</h3>
          <p className="text-[10.5px] text-slate-500 mt-0.5 leading-relaxed">Entry-fill latency replayed through the parity-tested HYDRA engine on real M1 bars. Attaches only to this run on this device.</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="vet-btn-secondary" onClick={() => inputRef.current?.click()} disabled={busy}>
          <Upload size={13} aria-hidden="true" />{busy ? 'Reading late-fill evidence…' : 'Attach late-fill evidence (.json)'}
        </button>
        <input
          ref={inputRef} type="file" accept=".json,application/json" className="sr-only"
          data-testid="latefillproof-file-input" aria-label="Attach late-fill evidence (.json)" onChange={onFile}
        />
        {evidence && <button type="button" className="vet-btn-secondary" onClick={onRemove} disabled={busy}>
          <Trash2 size={13} aria-hidden="true" />Remove late-fill evidence
        </button>}
      </div>
    </div>

    {message && <div className="vet-alert mt-3" role="alert" data-testid="latefillproof-error">{message}</div>}

    {!evidence && <div className="mt-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-3 text-[10.5px] text-slate-500 leading-relaxed">
      Validated in this browser and kept in local storage for this run only. Nothing is uploaded and no server is contacted. Attach the <b>late_fill_evidence.json</b> produced by <b>proof/late_fill.py</b>; the delay gate uses it only while it is attached.
    </div>}

    {evidence && view && <>
      <div className="mt-3" data-testid="latefillproof-summary">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`vet-status vet-status-${view.status}`} data-testid="latefill-status">{view.status === 'pass' ? 'PASS' : 'FAIL'}</span>
          <span className="text-[10.5px] text-slate-500">Delayed-entry replay · {evidence.delays.join(' / ')} M1-bar delays · {evidence.runtime_seconds === null ? '—' : `${fmt(evidence.runtime_seconds, 1)} s`} runtime</span>
        </div>

        <div className="proof-facts mt-2">
          <div className="proof-fact"><span className="k">Dataset window</span><b className="v" data-testid="latefill-window">{evidence.window.from_date}→{evidence.window.to_date}</b></div>
          <div className="proof-fact"><span className="k">Delays tested</span><b className="v" data-testid="latefill-delays">{evidence.delays.join(' / ')} M1 bars</b></div>
          <div className="proof-fact"><span className="k">Base reference</span><b className="v" data-testid="latefill-reference">{evidence.base_reference.ok ? 'Matched the MT5 oracle reference' : 'Not matched'}</b></div>
          <div className="proof-fact"><span className="k">Engine</span><b className="v" data-testid="latefill-engine">
            {evidence.engine_version || '—'}{evidence.engine_sha256 ? ` · ${evidence.engine_sha256.slice(0, 12)}` : ''}
          </b></div>
        </div>

        <div className="proof-holdout" data-testid="latefill-base">
          <b>Base reference (0 delay).</b> {fmt(evidence.base.trades, 0)} trades · net {money(evidence.base.net_profit, 2, true)} · PF {pf(evidence.base.profit_factor)} · win rate {fmt(evidence.base.win_rate_pct, 2)}% · max DD {money(evidence.base.max_drawdown, 2)} ({fmt(evidence.base.max_drawdown_pct, 2)}%) · final balance {money(evidence.base.final_balance, 2)} · {fmt(evidence.base.open_positions, 0)} open.
          {' '}MT5 oracle reference: <b>{evidence.base_reference.ok ? 'MATCHED' : 'NOT MATCHED'}</b>.
        </div>

        <div className="vet-mini-table-wrap">
          <table className="vet-mini-table" data-testid="latefill-table">
            <thead><tr>
              <th scope="col">Delay</th><th scope="col">Trades</th><th scope="col">Net</th><th scope="col">PF</th>
              <th scope="col">Win rate</th><th scope="col">Max DD</th><th scope="col">Gap fills</th><th scope="col">Trigger-price fills</th>
            </tr></thead>
            <tbody>
              {evidence.results.map(row => <tr key={row.delay_bars}>
                <td>{row.delay_bars} bar{row.delay_bars === 1 ? '' : 's'}</td>
                <td>{fmt(row.trades, 0)}</td>
                <td>{money(row.net_profit, 2, true)}</td>
                <td>{pf(row.profit_factor)}</td>
                <td>{fmt(row.win_rate_pct, 2)}%</td>
                <td>{money(row.max_drawdown, 2)} ({fmt(row.max_drawdown_pct, 2)}%)</td>
                <td>{fmt(row.gap_through_fills, 0)}</td>
                <td>{fmt(row.trigger_price_fills, 0)}</td>
              </tr>)}
            </tbody>
          </table>
        </div>

        <div className="vet-mini-table-wrap">
          <table className="vet-mini-table" data-testid="latefill-counters-table">
            <thead><tr>
              <th scope="col">Delay</th><th scope="col">Pending placed</th><th scope="col">Filled</th>
              <th scope="col">Missed before eligible</th><th scope="col">Canceled after eligible</th><th scope="col">Unfilled at end</th>
              <th scope="col">Rejected at placement</th><th scope="col">Triggered while ineligible</th>
            </tr></thead>
            <tbody>
              {evidence.results.map(row => <tr key={row.delay_bars}>
                <td>{row.delay_bars} bar{row.delay_bars === 1 ? '' : 's'}</td>
                <td>{fmt(row.pending_orders_placed, 0)}</td>
                <td>{fmt(row.filled_orders, 0)}</td>
                <td>{fmt(row.missed_before_eligible, 0)}</td>
                <td>{fmt(row.canceled_after_eligible_unfilled, 0)}</td>
                <td>{fmt(row.unfilled_at_end, 0)}</td>
                <td>{fmt(row.rejected_at_placement, 0)}</td>
                <td>{fmt(row.triggered_while_ineligible, 0)}</td>
              </tr>)}
            </tbody>
          </table>
        </div>

        <div className="proof-holdout" data-testid="latefill-limitation">
          <b>Limitation.</b> {view.limitation}
        </div>
        <div className="proof-holdout" data-testid="latefill-method">
          <b>Method.</b> {view.method}
        </div>

        <div className="proof-proves mt-3" data-testid="latefill-prose">
          <div>
            <h4>What this evidence is</h4>
            <p><b>Real bar-level delayed-entry replay — not live-broker execution.</b> Each accepted pending order becomes fill-eligible N M1 bars after placement. The parity engine fills at the first eligible check&apos;s actual quote when the trigger already holds, otherwise at the pending trigger price on a later tick; exits, trailing and cancellations keep the unchanged EA rules. {view.summary}</p>
          </div>
          <div>
            <h4>What this evidence does not prove</h4>
            <ul data-testid="latefill-limitations">
              {evidence.limitations.map((limitation, index) => <li key={index}>{limitation}</li>)}
            </ul>
          </div>
        </div>
      </div>
    </>}
  </section>
}
