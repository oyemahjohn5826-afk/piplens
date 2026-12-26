import { useRef, useState, type ChangeEvent } from 'react'
import { AlertTriangle, ShieldCheck, Trash2, Upload } from 'lucide-react'
import { fmt, money } from '../lib'
import {
  MAX_PROOF_CHARS, assessHoldout, deriveProofGate, parseProofManifest, removeStoredProof,
  storeProofText, type ProofManifest, type ProofRow,
} from '../proofModel'

type ProofEvidenceReport = {
  config: Record<string, number>
  run: { strategy: string | null; from_date: string | null; to_date: string | null }
}

function utcLabel(value: string): string {
  return value ? `${value.replace('T', ' ').slice(0, 19)} UTC` : '—'
}
function errorMessage(error: unknown): string {
  return String((error as { message?: unknown } | null)?.message ?? error)
}
function shortHash(hash: string | null | undefined): string {
  return hash ? hash.slice(0, 12) : '—'
}

/** Base + neighbour IS rows from manifest configs + runs. Untrusted values are React text nodes. */
export function ProofRowsTable({ rows, compactRows = false, testId = 'proof-table' }: {
  rows: ProofRow[]; compactRows?: boolean; testId?: string
}) {
  return <div className={`proof-table-wrap${compactRows ? ' compact' : ''}`} data-testid={testId}>
    <table className="vet-mini-table proof-table">
      <thead><tr>
        <th scope="col">Config</th>
        <th scope="col">Changed input(s)</th>
        <th scope="col">Status</th>
        <th scope="col">Net</th>
        <th scope="col">PF</th>
        <th scope="col">Trades</th>
        <th scope="col">Elapsed</th>
        <th scope="col">Report SHA-256</th>
      </tr></thead>
      <tbody>
        {rows.map(row => {
          const isBase = row.role === 'base' || row.id === 'base'
          return <tr key={row.id} data-config-id={row.id} data-status={row.status}>
            <td className="wrap">
              <span className="font-semibold text-slate-700">{row.id}</span>
              <div className="text-[9px] text-slate-400">{isBase ? 'base' : (row.role || 'config')}</div>
            </td>
            <td className="wrap proof-changes">
              {row.changed.length === 0
                ? <span className="text-slate-400">{isBase ? 'Base — no changes' : 'No input change recorded'}</span>
                : row.changed.map((change, index) => <div key={`${change.input}-${index}`}>
                  <span className="font-semibold text-slate-600">{change.input}</span>{' '}
                  {change.from || '—'}→{change.to || '—'}
                  {change.delta_pct !== null && <span className="text-slate-400">
                    {` (${change.delta_pct > 0 ? '+' : ''}${fmt(change.delta_pct, 2)}%)`}
                  </span>}
                </div>)}
            </td>
            <td className="proof-status-cell">
              <span className={`proof-status proof-status-${row.status}`}>{row.status}</span>
              {row.error && <div className="text-[9px] text-[#9d3229] mt-1 max-w-[180px]">{row.error}</div>}
            </td>
            <td>{money(row.net, 2, true)}</td>
            <td>{row.profit_factor === null ? '—' : fmt(row.profit_factor, 2)}</td>
            <td>{row.trades === null ? '—' : fmt(row.trades, 0)}</td>
            <td>{row.elapsed_sec === null ? '—' : `${fmt(row.elapsed_sec, 2)} s`}</td>
            <td className="mono" title={row.report_sha256 ?? undefined}>{shortHash(row.report_sha256)}</td>
          </tr>
        })}
      </tbody>
    </table>
  </div>
}

export default function ProofEvidence({ runId, report, proof, storedError, onProofChange }: {
  runId: string
  report: ProofEvidenceReport
  proof: ProofManifest | null
  storedError: string
  onProofChange: (manifest: ProofManifest | null) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const message = error || storedError
  const view = proof ? deriveProofGate(proof, report.config, report.run) : null
  const holdout = proof ? assessHoldout(proof.holdout) : null

  async function onFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (!file) return
    setError('')
    setBusy(true)
    try {
      if (file.size > MAX_PROOF_CHARS) {
        throw new Error(`Proof manifest is too large (${Math.ceil(file.size / 1024)} KB). The limit is ${Math.round(MAX_PROOF_CHARS / 1024)} KB.`)
      }
      const text = await file.text()
      const manifest = parseProofManifest(text)
      // Throws a readable error on quota/unavailable storage; only then is the proof attached in the UI.
      storeProofText(runId, text)
      onProofChange(manifest)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  function onRemove() {
    setError('')
    try {
      removeStoredProof(runId)
      onProofChange(null)
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  const provesText = proof
    ? (proof.summary.valid === 0
      ? 'No valid IS run is recorded yet, so this manifest currently proves no tested configuration outcome.'
      : `For the ${proof.summary.valid} valid IS runs shown above, the manifest records real MT5 Strategy Tester executions with hashed EA/report artefacts and parsed outcomes from ${proof.from_date}→${proof.to_date}. Those runs were actually executed, and the profitable ones really closed above zero in that backtest — actual backtest outcomes for the tested in-sample configurations, not stored-report counting.${proof.summary.pending > 0 || proof.summary.failed > 0 ? ` Coverage is incomplete: ${proof.summary.pending} pending and ${proof.summary.failed} failed of ${proof.summary.planned_is} planned.` : ''}`)
    : ''

  return <section className="card proof-panel p-4 md:p-5" data-testid="proof-panel" aria-labelledby="proof-title">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="flex items-start gap-2.5 min-w-0">
        <div className="rounded-lg bg-[#edf7fa] text-[#147497] p-1.5"><ShieldCheck size={15} aria-hidden="true" /></div>
        <div className="min-w-0">
          <div className="section-kicker">Real execution evidence</div>
          <h3 id="proof-title" className="font-bold text-[14px] text-slate-800">Real-execution proof</h3>
          <p className="text-[10.5px] text-slate-500 mt-0.5 leading-relaxed">Upload the manifest produced by the MT5 proof worker. It attaches only to this run on this device.</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="vet-btn-secondary" onClick={() => inputRef.current?.click()} disabled={busy}>
          <Upload size={13} aria-hidden="true" />{busy ? 'Reading proof manifest…' : 'Attach proof manifest (.json)'}
        </button>
        <input
          ref={inputRef} type="file" accept=".json,application/json" className="sr-only"
          data-testid="proof-file-input" aria-label="Attach proof manifest (.json)" onChange={onFile}
        />
        {proof && <button type="button" className="vet-btn-secondary" onClick={onRemove} disabled={busy}>
          <Trash2 size={13} aria-hidden="true" />Remove proof
        </button>}
      </div>
    </div>

    {message && <div className="vet-alert mt-3" role="alert" data-testid="proof-error">{message}</div>}

    {!proof && <div className="mt-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-3 text-[10.5px] text-slate-500 leading-relaxed">
      Validated in this browser and kept in local storage for this run only. Nothing is uploaded and no server is contacted. A manifest attaches to the selected run, not to every run.
    </div>}

    {proof && view && holdout && <>
      {view.windowMismatch && <div className="proof-warn mt-3" data-testid="proof-window-warning" role="status">
        <AlertTriangle size={14} aria-hidden="true" /><span>{view.mismatchMessage}</span>
      </div>}

      <div className="mt-3" data-testid="proof-summary">
        <div className="proof-facts">
          <div className="proof-fact"><span className="k">Strategy</span><b className="v" data-testid="proof-strategy">{report.run.strategy || '—'}</b></div>
          <div className="proof-fact"><span className="k">EA fingerprint</span><b className="v" data-testid="proof-expert">
            {proof.expertBasename}{proof.expertSha256 ? ` · ${proof.expertSha256.slice(0, 12)}` : ''}
          </b></div>
          <div className="proof-fact"><span className="k">Dataset window</span><b className="v" data-testid="proof-window">
            {proof.from_date}→{proof.to_date} · {proof.symbol} · {proof.period}
          </b></div>
          <div className="proof-fact"><span className="k">Seed</span><b className="v" data-testid="proof-seed">{proof.seed ?? '—'}</b></div>
          <div className="proof-fact"><span className="k">Manifest created</span><b className="v" data-testid="proof-created">{utcLabel(proof.created_utc)}</b></div>
          <div className="proof-fact"><span className="k">Manifest updated</span><b className="v" data-testid="proof-updated">{utcLabel(proof.updated_utc)}</b></div>
          <div className="proof-fact"><span className="k">Worker gate_status (integrity only)</span><b className="v" data-testid="proof-worker-gate">{proof.summary.gate_status}</b></div>
          <div className="proof-fact"><span className="k">Holdout status</span><b className="v" data-testid="proof-holdout-status">{proof.holdout.status}</b></div>
          <div className="proof-fact"><span className="k">Holdout attestation</span><b className="v" data-testid="proof-holdout-attestation">{proof.holdout.attestation}</b></div>
        </div>

        <div className="proof-stats">
          <div className="proof-stat"><span>Planned IS runs</span><b data-testid="proof-stat-planned">{fmt(proof.summary.planned_is, 0)}</b></div>
          <div className="proof-stat"><span>Valid</span><b data-testid="proof-stat-valid">{fmt(proof.summary.valid, 0)}</b></div>
          <div className="proof-stat"><span>Failed</span><b data-testid="proof-stat-failed">{fmt(proof.summary.failed, 0)}</b></div>
          <div className="proof-stat"><span>Pending</span><b data-testid="proof-stat-pending">{fmt(proof.summary.pending, 0)}</b></div>
          <div className="proof-stat"><span>Profitable runs</span><b data-testid="proof-stat-profitable">{fmt(proof.summary.profitable, 0)} / {fmt(proof.summary.valid, 0)}</b></div>
          <div className="proof-stat"><span>Profitable %</span><b data-testid="proof-stat-profitable-pct">{proof.summary.profitable_pct === null ? '—' : `${fmt(proof.summary.profitable_pct, 2)}%`}</b></div>
        </div>

        <div className="proof-holdout" data-testid="proof-holdout-verdict">
          {holdout.label}{holdout.attested ? '' : ' Only an executed holdout with attestation "attested_untouched" qualifies — and that too remains a user assertion, not independent proof.'}
        </div>
        <div className="text-[10px] text-slate-400 mt-2 leading-relaxed">
          Counts are the validated manifest summary and match the per-run records below. The worker gate_status is execution-integrity only, not the PipLens parameter-neighbourhood gate.
        </div>
      </div>

      <div className="proof-proves mt-4" data-testid="proof-prose">
        <div>
          <h4>What this evidence proves</h4>
          <p>{provesText}</p>
        </div>
        <div>
          <h4>What this evidence does not prove</h4>
          <ul>
            <li><b>No tunability or plateau claim.</b> The gate checks the tested in-sample parameter neighbourhood only; it does not show a stable or profitable parameter plateau.</li>
            <li><b>No untouched holdout claimed.</b> {holdout.label} Only an executed holdout with attestation &quot;attested_untouched&quot; is treated as attested, and that remains a user assertion — not a 1:1 untouched holdout guarantee.</li>
            <li><b>No bar/tick replay, true random-entry benchmark or realistic late-fill validation.</b> These existing report-only limitations remain; the manifest does not supply replayed ticks or forward trades.</li>
            <li><b>No forward validation or live approval.</b> Passing the parameter-neighbourhood gate on this window does not establish future profitability; an independent forward/demo test is still required.</li>
          </ul>
        </div>
      </div>

      <div className="mt-4">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h4 className="font-bold text-[12px] text-slate-800">Base + neighbours — {proof.rows.length} planned IS configs</h4>
            <div className="text-[10px] text-slate-500 mt-0.5">From manifest configs + runs. Scroll for all rows; “—” means no parsed metric (not zero).</div>
          </div>
          <span className="tag-chip">Manifest rows</span>
        </div>
        <ProofRowsTable rows={proof.rows} />
      </div>
    </>}
  </section>
}
