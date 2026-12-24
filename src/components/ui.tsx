import { useMemo, useState } from 'react'
import { Download, Printer, ArrowUpDown, LineChart } from 'lucide-react'
import { csvDownload } from '../analytics'

export function PanelHead({ icon, title, sub }: { icon?: React.ReactNode; title: string; sub?: string }) {
  return <div className="flex items-start gap-2.5 mb-3">{icon && <div className="rounded-lg bg-[#edf7fa] text-[#147497] p-1.5 mt-0.5">{icon}</div>}<div><div className="font-bold text-[14px] text-slate-800">{title}</div>{sub && <div className="text-[10.5px] text-slate-500 mt-0.5">{sub}</div>}</div></div>
}
export type SubTab = { key: string; label: string; hint?: string }
export function SubTabs({ tabs, active, onChange, right }: { tabs: SubTab[]; active: string; onChange: (k: string) => void; right?: React.ReactNode }) {
  return <div className="flex flex-wrap items-center gap-1.5 border-b border-slate-200 pb-2 mb-4"><div className="flex flex-wrap gap-1">{tabs.map(t => <button key={t.key} title={t.hint} onClick={() => onChange(t.key)} className={`subtab ${active === t.key ? 'active' : ''}`}>{t.label}</button>)}</div>{right && <div className="ml-auto flex items-center gap-2">{right}</div>}</div>
}
export function Metric({ label, value, sub, toneClass = '', title }: { label: string; value: React.ReactNode; sub?: React.ReactNode; toneClass?: string; title?: string }) {
  return <div className="metric-tile" title={title}><div className="metric-label">{label}</div><div className={`metric-value ${toneClass}`}>{value}</div>{sub !== undefined && <div className="metric-sub">{sub}</div>}</div>
}
export function Empty({ children }: { children: React.ReactNode }) { return <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-[12px] text-slate-500">{children}</div> }
export function Unavailable({ title, detail }: { title: string; detail: string }) { return <div className="card p-5"><div className="font-bold text-slate-800">{title}</div><div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-[12px] leading-relaxed text-amber-900">{detail}</div></div> }
export type Col = { key: string; label: string; align?: 'left' | 'right' | 'center'; render?: (row: any) => React.ReactNode; csv?: (row: any) => any }
export function DataGrid({ title, sub, cols, rows, filename, onChart, dense = false }: { title: string; sub?: string; cols: Col[]; rows: any[]; filename?: string; onChart?: () => void; dense?: boolean }) {
  const [sort, setSort] = useState(''); const [dir, setDir] = useState(1)
  const ordered = useMemo(() => { if (!sort) return rows; const c = cols.find(x => x.key === sort); return [...rows].sort((a, b) => { const av = c?.csv ? c.csv(a) : a[sort], bv = c?.csv ? c.csv(b) : b[sort]; if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * dir; return String(av ?? '').localeCompare(String(bv ?? '')) * dir }) }, [rows, sort, dir, cols])
  const csvCols = cols.map(c => ({ key: c.key, label: c.label }))
  const csvRows = ordered.map((r: any) => Object.fromEntries(cols.map(c => [c.key, c.csv ? c.csv(r) : r[c.key]])))
  return <div className="card overflow-hidden"><div className="flex flex-wrap items-start gap-3 p-4 pb-3"><div className="min-w-[220px]"><PanelHead title={title} sub={sub}/></div><div className="ml-auto flex flex-wrap gap-1.5 text-[10px]">
    {filename && <button className="grid-tool" onClick={() => csvDownload(filename, csvCols, csvRows)}><Download size={12}/> Download</button>}
    <button className="grid-tool" onClick={() => window.print()}><Printer size={12}/> Print</button>
    {onChart && <button className="grid-tool" onClick={onChart}><LineChart size={12}/> Filtered chart</button>}
  </div></div><div className="overflow-auto max-h-[560px] border-t border-slate-100"><table className="data-table pip-grid"><thead><tr>{cols.map(c => <th key={c.key} className={c.align === 'right' ? 'text-right' : c.align === 'center' ? 'text-center' : ''}><button onClick={() => { if (sort === c.key) setDir(d => -d); else { setSort(c.key); setDir(-1) } }} className="inline-flex items-center gap-1 whitespace-nowrap">{c.label}<ArrowUpDown size={9}/></button></th>)}</tr></thead><tbody>{ordered.map((r: any, i: number) => <tr key={r.id || r.key || r.seq || i} className={dense ? 'compact' : ''}>{cols.map(c => <td key={c.key} className={`${c.align === 'right' ? 'text-right num' : c.align === 'center' ? 'text-center' : ''} whitespace-nowrap`}>{c.render ? c.render(r) : r[c.key]}</td>)}</tr>)}{!ordered.length && <tr><td colSpan={cols.length} className="text-center text-slate-400 py-6">No rows match the current filters.</td></tr>}</tbody></table></div></div>
}
export function ToggleGroup({ options, value, onChange }: { options: { value: string; label: string }[]; value: string; onChange: (v: string) => void }) {
  return <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-[10.5px]">{options.map(o => <button key={o.value} onClick={() => onChange(o.value)} className={`px-2 py-1 rounded-md ${value === o.value ? 'bg-[#123d62] text-white font-semibold' : 'text-slate-500 hover:bg-slate-100'}`}>{o.label}</button>)}</div>
}
