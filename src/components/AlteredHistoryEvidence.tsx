import { useRef, useState, type ChangeEvent } from 'react'
import { History, Trash2, Upload } from 'lucide-react'
import { fmt, money } from '../lib'
import {
  MAX_ALTERED_PROOF_CHARS, deriveAlteredGate, parseAlteredHistory, removeStoredAlteredProof,
  storeAlteredProofText, type AlteredHistoryEvidence as AlteredHistoryEvidenceModel,
} from '../proofModel'

function errorMessage(error: unknown): string {
  return String((error as { message?: unknown } | null)?.message ?? error)
}
function requiredText(value: number): string {
  return `${Number.isInteger(value) ? fmt(value, 0) : fmt(value, 2)}%`
}

/**
 * Altered-history replay evidence for one run. The parsed model carries only normalised
 * numbers/text (never bars.dir or local absolute paths), so untrusted strings stay React text.
 */
export default function AlteredHistoryEvidence({ runId, evidence, storedError, onEvidenceChange }: {
  runId: string
  evidence: AlteredHistoryEvidenceModel | null
  storedError: string
  onEvidenceChange: (evidence: AlteredHistoryEvidenceModel | null) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const message = error || storedError
  const view = evidence ? deriveAlteredGate(evidence) : null

  async function onFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (!file) return
    setError('')
    setBusy(true)
    try {
      if (file.size > MAX_ALTERED_PROOF_CHARS) {
        throw new Error(`Altered-history evidence file is too large (${Math.ceil(file.size / 1024)} KB). The limit is ${Math.round(MAX_ALTERED_PROOF_CHARS / 1024)} KB.`)
      }
      const text = await file.text()
      const parsed = parseAlteredHistory(text)
      // Throws a readable error on quota/unavailable storage; only then is the evidence attached in the UI.
      storeAlteredProofText(runId, text)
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
      removeStoredAlteredProof(runId)
      onEvidenceChange(null)
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return <section className="card proof-panel p-4 md:p-5" data-testid="alteredproof-panel" aria-labelledby="alteredproof-title">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="flex items-start gap-2.5 min-w-0">
        <div className="rounded-lg bg-[#edf7fa] text-[#147497] p-1.5"><History size={15} aria-hidden="true" /></div>
        <div className="min-w-0">
          <div className="section-kicker">Altered-history evidence</div>
          <h3 id="alteredproof-title" className="font-bold text-[14px] text-slate-800">Altered-history replay</h3>
          <p className="text-[10.5px] text-slate-500 mt-0.5 leading-relaxed">Synthetic M1 history stress test replayed through the parity-tested HYDRA engine. Attaches only to this run on this device.</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="vet-btn-secondary" onClick={() => inputRef.current?.click()} disabled={busy}>
          <Upload size={13} aria-hidden="true" />{busy ? 'Reading altered-history evidence…' : 'Attach altered-history evidence (.json)'}
        </button>
        <input
          ref={inputRef} type="file" accept=".json,application/json" className="sr-only"
          data-testid="alteredproof-file-input" aria-label="Attach altered-history evidence (.json)" onChange={onFile}
        />
        {evidence && <button type="button" className="vet-btn-secondary" onClick={onRemove} disabled={busy}>
          <Trash2 size={13} aria-hidden="true" />Remove altered evidence
        </button>}
      </div>
    </div>

    {message && <div className="vet-alert mt-3" role="alert" data-testid="alteredproof-error">{message}</div>}

    {!evidence && <div className="mt-3 rounded-lg border border-dashed border-slate-300 bg-slate-50 p-3 text-[10.5px] text-slate-500 leading-relaxed">
      Validated in this browser and kept in local storage for this run only. Nothing is uploaded and no server is contacted. Attach the <b>altered_evidence.json</b> produced by <b>proof/altered_history.py</b>; the noise gate uses it only while it is attached.
    </div>}

    {evidence && view && <>
      <div className="mt-3" data-testid="alteredproof-summary">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`vet-status vet-status-${view.status}`} data-testid="altered-status">{view.status === 'pass' ? 'PASS' : 'FAIL'}</span>
          <span className="text-[10.5px] text-slate-500">Synthetic altered M1 replay · {fmt(evidence.paths, 0)} paths · seed {evidence.seed ?? '—'} · {evidence.runtime_seconds === null ? '—' : `${fmt(evidence.runtime_seconds, 1)} s`} runtime</span>
        </div>

        <div className="proof-stats">
          <div className="proof-stat"><span>Profitable histories</span><b data-testid="altered-profitable">{fmt(evidence.profitable_count, 0)} / {fmt(evidence.paths, 0)}</b></div>
          <div className="proof-stat"><span>Profitable %</span><b data-testid="altered-profitable-pct">{fmt(evidence.profitable_pct, 2)}%</b></div>
          <div className="proof-stat"><span>Required profitable %</span><b data-testid="altered-required-pct">{requiredText(evidence.required_profitable_pct)}</b></div>
          <div className="proof-stat"><span>Worst net</span><b data-testid="altered-worst">{money(evidence.worst_net, 2, true)}</b></div>
          <div className="proof-stat"><span>Median net</span><b data-testid="altered-median">{money(evidence.median_net, 2, true)}</b></div>
          <div className="proof-stat"><span>Best net</span><b data-testid="altered-best">{money(evidence.best_net, 2, true)}</b></div>
        </div>

        <div className="proof-facts mt-2">
          <div className="proof-fact"><span className="k">Dataset window</span><b className="v" data-testid="altered-window">{evidence.window.from_date}→{evidence.window.to_date}</b></div>
          <div className="proof-fact"><span className="k">Seed</span><b className="v" data-testid="altered-seed">{evidence.seed ?? '—'}</b></div>
          <div className="proof-fact"><span className="k">Paths</span><b className="v" data-testid="altered-paths">{fmt(evidence.paths, 0)}</b></div>
          <div className="proof-fact"><span className="k">Engine</span><b className="v" data-testid="altered-engine">
            {evidence.engine_version || '—'}{evidence.engine_sha256 ? ` · ${evidence.engine_sha256.slice(0, 12)}` : ''}
          </b></div>
          {evidence.base && <div className="proof-fact"><span className="k">Base metrics (untouched bars)</span><b className="v" data-testid="altered-base">
            {evidence.base.trades === null ? '—' : fmt(evidence.base.trades, 0)} trades · net {money(evidence.base.net_profit, 2, true)} · PF {evidence.base.profit_factor === null ? '—' : fmt(evidence.base.profit_factor, 2)} · win {evidence.base.win_rate_pct === null ? '—' : `${fmt(evidence.base.win_rate_pct, 2)}%`} · max DD {money(evidence.base.max_drawdown, 2)}
          </b></div>}
        </div>

        <div className="proof-holdout" data-testid="altered-method">
          <b>Method.</b> {evidence.alteration.method}
          {evidence.alteration.block_mean_bars !== null ? ` · mean block ${fmt(evidence.alteration.block_mean_bars, 0)} M1 bars` : ''}. {evidence.alteration.description}
        </div>

        <div className="proof-proves mt-3" data-testid="altered-prose">
          <div>
            <h4>What this evidence is</h4>
            <p><b>Synthetic altered-history replay — not out-of-sample data.</b> {fmt(evidence.paths, 0)} resampled M1 histories were replayed through the parity-tested HYDRA engine with the same HF preset. Only {evidence.alteration.altered_timeframes.join(' / ') || 'M1'} was altered; the supplied {evidence.alteration.unaltered_timeframes.join(' / ') || 'M15/H1/H4/D1'} pivot bars stayed original. Pass requires at least {requiredText(evidence.required_profitable_pct)} of paths with net profit &gt; 0; here {fmt(evidence.profitable_pct, 2)}% ({fmt(evidence.profitable_count, 0)}/{fmt(evidence.paths, 0)}) → {view.status === 'pass' ? 'PASS' : 'FAIL'}. Worst {money(evidence.worst_net, 2, true)}, median {money(evidence.median_net, 2, true)}, best {money(evidence.best_net, 2, true)}.</p>
          </div>
          <div>
            <h4>What this evidence does not prove</h4>
            <ul data-testid="altered-limitations">
              {evidence.scope.map((limitation, index) => <li key={index}>{limitation}</li>)}
            </ul>
          </div>
        </div>
      </div>
    </>}
  </section>
}
