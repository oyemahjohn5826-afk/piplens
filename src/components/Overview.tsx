import { useMemo, useState, useEffect } from 'react'
import {
  ResponsiveContainer, ComposedChart, Area, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend,
} from 'recharts'
import {
  ArrowUpDown, ChevronLeft, ChevronRight, Search, TrendingUp, Activity, Percent, Layers, Target, Gauge,
  BarChart3, ShieldAlert, SlidersHorizontal, Table2,
} from 'lucide-react'
import { RunPayload, fmt, money, pct, tone, dateTime, duration, compactMoney, fullDateLabel } from '../lib'

function SummaryCard({ label, value, sub, tclass = '', icon }: { label: string; value: string; sub?: string; tclass?: string; icon?: React.ReactNode }) {
  return <div className="metric-card">
    <div className="metric-label">{icon}{label}</div>
    <div className={`metric-value num ${tclass}`}>{value}</div>
    {sub && <div className="metric-small">{sub}</div>}
  </div>
}

function ChartTip({ active, payload, xmode, series }: any) {
  if (!active || !payload?.length) return null
  const p = payload[0]?.payload
  if (!p) return null
  return <div className="rounded-lg border border-slate-200 bg-white/95 px-3 py-2 shadow-lg text-[11px] min-w-[170px]">
    <div className="font-semibold text-slate-700 mb-1">{xmode === 'time' ? fullDateLabel(p.ts) : `Trade #${p.i}`}</div>
    <div className="text-slate-500 mb-1">{dateTime(p.time)}</div>
    {series !== 'drawdown' && <div className="flex justify-between gap-4"><span>Balance</span><b className="num">{money(p.balance)}</b></div>}
    {series === 'equity' && <div className="flex justify-between gap-4"><span>Equity at close</span><b className="num">{money(p.equity)}</b></div>}
    {series === 'drawdown' && <>
      <div className="flex justify-between gap-4"><span>Drawdown</span><b className="num negative">{money(p.drawdown)}</b></div>
      <div className="flex justify-between gap-4"><span>Drawdown %</span><b className="num negative">{Number(p.drawdown_pct).toFixed(2)}%</b></div>
    </>}
    {series === 'returns' && <>
      <div className="flex justify-between gap-4"><span>Return</span><b className="num positive">{pct(p.return_pct, 2, true)}</b></div>
      <div className="flex justify-between gap-4"><span>Cumulative pips</span><b className="num">{fmt(p.cum_pips, 1)}</b></div>
    </>}
  </div>
}

function PerformanceChart({ run }: { run: RunPayload }) {
  const [mode, setMode] = useState<'equity' | 'drawdown' | 'returns'>('equity')
  const [axis, setAxis] = useState<'time' | 'trade'>('time')
  const [log, setLog] = useState(true)
  const curve = run.analytics.curve as any[]
  const xkey = axis === 'time' ? 'ts' : 'i'
  const spanDays = (new Date(run.metadata.to_date).getTime() - new Date(run.metadata.from_date).getTime()) / 86400000
  const tickFmt = axis === 'time'
    ? (spanDays < 120
      ? (v: any) => new Date(Number(v)).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
      : (v: any) => fullDateLabel(Number(v)).replace(/ [0-9]+, /, ' ’'))
    : undefined
  return <div className="card p-4 md:p-5 chart-wrap">
    <div className="chart-toolbar">
      <div className="flex items-center gap-2.5">
        <div className="rounded-lg bg-[#eaf5fa] text-[#146b9e] p-2"><TrendingUp size={17}/></div>
        <div><div className="font-bold text-[15px] text-slate-800">Performance curve</div><div className="text-[10.5px] text-slate-500">Marked at every closed deal · {curve.length - 1} points</div></div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <div className="segmented">
          <button className={mode==='equity'?'on':''} onClick={()=>setMode('equity')}>Balance &amp; Equity</button>
          <button className={mode==='drawdown'?'on':''} onClick={()=>setMode('drawdown')}>Floating Drawdown</button>
          <button className={mode==='returns'?'on':''} onClick={()=>setMode('returns')}>Cumulative Pips / Return</button>
        </div>
        <div className="segmented">
          <button className={axis==='time'?'on':''} onClick={()=>setAxis('time')}>Time</button>
          <button className={axis==='trade'?'on':''} onClick={()=>setAxis('trade')}>Trade #</button>
        </div>
        {mode === 'equity' && <button onClick={()=>setLog(v=>!v)} className={`text-[10.5px] font-semibold px-2.5 py-1.5 rounded-md border ${log?'bg-[#eaf6f8] border-[#c5e3e8] text-[#137382]':'bg-white border-slate-200 text-slate-500'}`}>{log?'Log Y':'Linear Y'}</button>}
      </div>
    </div>
    <div style={{height: 360}}>
      <ResponsiveContainer width="100%" height="100%">
        {mode === 'equity' ? (
          <ComposedChart data={curve} margin={{top:8,right:12,left:4,bottom:0}}>
            <defs><linearGradient id="eqf" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#1677c8" stopOpacity={.30}/><stop offset="100%" stopColor="#1677c8" stopOpacity={.025}/></linearGradient></defs>
            <CartesianGrid strokeDasharray="2 5" vertical={false}/>
            <XAxis dataKey={xkey} type="number" scale={axis==='time'?'time':undefined} domain={axis==='time'?['dataMin','dataMax']:['dataMin','dataMax']} tickFormatter={tickFmt} minTickGap={35} tickLine={false} axisLine={{stroke:'#d7e2eb'}}/>
            <YAxis scale={log?'log':'auto'} domain={log?['auto','auto']:[0,'auto']} tickFormatter={(v:any)=>compactMoney(Number(v))} width={62} tickLine={false} axisLine={false}/>
            <Tooltip content={<ChartTip xmode={axis} series={mode}/>} labelFormatter={()=>''}/>
            <Legend verticalAlign="top" align="right" height={25} iconType="plainline" wrapperStyle={{fontSize:11, color:'#5c748a'}}/>
            <Area type="monotone" dataKey="equity" name="Equity at close" stroke="none" fill="url(#eqf)" dot={false} isAnimationActive={false} legendType="none"/>
            <Line type="monotone" dataKey="equity" name="Equity at close" stroke="#1668b3" strokeWidth={2.1} dot={false} activeDot={{r:3.5}} isAnimationActive={false}/>
            <Line type="monotone" dataKey="balance" name="Balance" stroke="#00aaa7" strokeWidth={1.35} dot={false} strokeDasharray="2 4" isAnimationActive={false} activeDot={{r:3.5}}/>
          </ComposedChart>
        ) : mode === 'drawdown' ? (
          <ComposedChart data={curve} margin={{top:8,right:10,left:4,bottom:0}}>
            <defs><linearGradient id="ddf" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#da4a40" stopOpacity={.07}/><stop offset="100%" stopColor="#da4a40" stopOpacity={.36}/></linearGradient></defs>
            <CartesianGrid strokeDasharray="2 5" vertical={false}/>
            <XAxis dataKey={xkey} type="number" scale={axis==='time'?'time':undefined} tickFormatter={tickFmt} minTickGap={35} tickLine={false} axisLine={{stroke:'#d7e2eb'}}/>
            <YAxis yAxisId="left" tickFormatter={(v:any)=>compactMoney(Number(v))} width={64} tickLine={false} axisLine={false}/>
            <YAxis yAxisId="right" orientation="right" tickFormatter={(v:any)=>`${Number(v).toFixed(0)}%`} width={43} tickLine={false} axisLine={false}/>
            <Tooltip content={<ChartTip xmode={axis} series={mode}/>} labelFormatter={()=>''}/>
            <Legend verticalAlign="top" align="right" height={25} iconType="plainline" wrapperStyle={{fontSize:11, color:'#5c748a'}}/>
            <Area yAxisId="left" type="monotone" dataKey="drawdown" name="Drawdown $" fill="url(#ddf)" stroke="#c74238" strokeWidth={1.35} dot={false} isAnimationActive={false}/>
            <Line yAxisId="right" type="monotone" dataKey="drawdown_pct" name="Drawdown %" stroke="#e18a2e" strokeWidth={1.25} dot={false} isAnimationActive={false}/>
          </ComposedChart>
        ) : (
          <ComposedChart data={curve} margin={{top:8,right:12,left:4,bottom:0}}>
            <defs><linearGradient id="rtf" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#00a8a8" stopOpacity={.24}/><stop offset="100%" stopColor="#00a8a8" stopOpacity={.02}/></linearGradient></defs>
            <CartesianGrid strokeDasharray="2 5" vertical={false}/>
            <XAxis dataKey={xkey} type="number" scale={axis==='time'?'time':undefined} tickFormatter={tickFmt} minTickGap={35} tickLine={false} axisLine={{stroke:'#d7e2eb'}}/>
            <YAxis yAxisId="left" tickFormatter={(v:any)=>`${Math.round(Number(v))}%`} width={63} tickLine={false} axisLine={false}/>
            <YAxis yAxisId="right" orientation="right" tickFormatter={(v:any)=>`${Math.round(Number(v))}`} width={46} tickLine={false} axisLine={false}/>
            <Tooltip content={<ChartTip xmode={axis} series={mode}/>} labelFormatter={()=>''}/>
            <Legend verticalAlign="top" align="right" height={25} iconType="plainline" wrapperStyle={{fontSize:11, color:'#5c748a'}}/>
            <Area yAxisId="left" type="monotone" dataKey="return_pct" name="Cumulative return %" stroke="#158e9c" strokeWidth={2} fill="url(#rtf)" dot={false} isAnimationActive={false}/>
            <Line yAxisId="right" type="monotone" dataKey="cum_pips" name="Cumulative pips" stroke="#3574c8" strokeWidth={1.4} dot={false} isAnimationActive={false}/>
          </ComposedChart>
        )}
      </ResponsiveContainer>
    </div>
    <div className="text-[10px] text-slate-400 mt-1 pl-1">Equity is reconstructed at closed-deal timestamps (the opening balance proxy); intratrade floating excursions are not present in MT5 HTML. Drawdown is measured from the running balance high-water mark.</div>
  </div>
}

const LEDGER_COLS: { key: string; label: string; kind?: 'num' | 'text'; width?: string }[] = [
  { key: 'seq', label: '#', kind: 'num' }, { key: 'ticket', label: 'Ticket', kind: 'num' },
  { key: 'open_time', label: 'Open time' }, { key: 'close_time', label: 'Close time' },
  { key: 'type', label: 'Side' }, { key: 'volume', label: 'Lots', kind: 'num' },
  { key: 'open_price', label: 'Open', kind: 'num' }, { key: 'close_price', label: 'Close', kind: 'num' },
  { key: 'stop_loss', label: 'SL', kind: 'num' }, { key: 'take_profit', label: 'TP', kind: 'num' },
  { key: 'net_profit', label: 'Net profit', kind: 'num' }, { key: 'profit', label: 'Gross', kind: 'num' },
  { key: 'pips', label: 'Pips', kind: 'num' }, { key: 'duration_minutes', label: 'Duration', kind: 'num' },
  { key: 'commission', label: 'Comm.', kind: 'num' }, { key: 'swap', label: 'Swap', kind: 'num' },
  { key: 'balance_after', label: 'Balance', kind: 'num' },
  { key: 'model', label: 'Model' }, { key: 'exit_reason', label: 'Exit' }, { key: 'comment', label: 'Comment' },
]

function TradeLedger({ run }: { run: RunPayload }) {
  const [q, setQ] = useState(''); const [sortKey, setSortKey] = useState('seq'); const [dir, setDir] = useState<1 | -1>(1)
  const [page, setPage] = useState(1); const [pageSize, setPageSize] = useState(25)
  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase()
    let rows = run.trades as any[]
    if (needle) rows = rows.filter((r: any) => Object.values(r).some((v: any) => v !== null && String(v).toLowerCase().includes(needle)))
    return [...rows].sort((a: any, b: any) => {
      const av = a[sortKey], bv = b[sortKey]
      const an = av === null || av === undefined ? '' : av, bn = bv === null || bv === undefined ? '' : bv
      if (LEDGER_COLS.find(c => c.key === sortKey)?.kind === 'num') return (Number(an) - Number(bn)) * dir
      return String(an).localeCompare(String(bn)) * dir
    })
  }, [run, q, sortKey, dir])
  const pages = Math.max(1, Math.ceil(filtered.length / pageSize))
  useEffect(() => { if (page > pages) setPage(pages) }, [page, pages])
  useEffect(() => { setPage(1) }, [q, pageSize, sortKey, dir])
  const visible = filtered.slice((page - 1) * pageSize, page * pageSize)
  const onSort = (k: string) => { if (k === sortKey) setDir(dir === 1 ? -1 : 1); else { setSortKey(k); setDir(1) } }
  return <div className="card overflow-hidden">
    <div className="px-4 md:px-5 py-4 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200">
      <div><div className="flex items-center gap-2 font-bold text-[15px] text-slate-800"><Table2 size={16} className="text-[#187a9b]"/>Closed trades ledger</div><div className="text-[11px] text-slate-500 mt-1">Every paired round-trip deal with running balance · search, sort and page through {fmt(run.trades.length, 0)} trades</div></div>
      <div className="flex items-center gap-2">
        <div className="relative"><Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400"/><input value={q} onChange={e=>setQ(e.target.value)} placeholder="Search ticket, side, model, exit…" className="pl-8 pr-3 py-1.5 rounded-lg border border-slate-200 bg-slate-50 text-[11.5px] w-[260px] outline-none focus:ring-2 focus:ring-[#b9dfe8] focus:bg-white"/></div>
        <select value={pageSize} onChange={e=>setPageSize(Number(e.target.value))} className="rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-[11.5px] text-slate-600"><option value={10}>10 rows</option><option value={25}>25 rows</option><option value={50}>50 rows</option><option value={100}>100 rows</option></select>
      </div>
    </div>
    <div className="table-wrap max-h-[590px]">
      <table className="data-table">
        <thead><tr>{LEDGER_COLS.map(c => <th key={c.key}><button className="sortbtn" onClick={()=>onSort(c.key)}>{c.label}{sortKey===c.key?<ArrowUpDown size={10} strokeWidth={2.5}/>:null}</button></th>)}</tr></thead>
        <tbody>{visible.map((t:any) => <tr key={t.seq}>
          <td className="muted">{t.seq}</td><td>{t.ticket}</td><td>{dateTime(t.open_time)}</td><td>{dateTime(t.close_time)}</td>
          <td><span className={`pill ${t.type==='BUY'?'pill-buy':'pill-sell'}`}>{t.type}</span></td><td>{fmt(t.volume,2)}</td><td>{fmt(t.open_price,2)}</td><td>{fmt(t.close_price,2)}</td>
          <td>{t.stop_loss==null?'—':fmt(t.stop_loss,2)}</td><td>{t.take_profit==null?'—':fmt(t.take_profit,2)}</td>
          <td className={`font-bold ${tone(t.net_profit)}`}>{money(t.net_profit,2,true)}</td><td>{money(t.profit,2,true)}</td><td className={tone(t.pips)}>{fmt(t.pips,1)}</td><td>{duration(t.duration_minutes)}</td>
          <td>{fmt(t.commission,2)}</td><td>{fmt(t.swap,2)}</td><td>{money(t.balance_after)}</td><td>{t.model || <span className="muted">—</span>}</td><td><span className="pill pill-exit">{t.exit_reason}</span></td><td className="text-left muted max-w-[180px] truncate" title={t.comment}>{t.comment}</td>
        </tr>)}</tbody>
      </table>
      {visible.length===0 && <div className="text-center py-12 text-sm text-slate-400">No trades match “{q}”.</div>}
    </div>
    <div className="px-4 md:px-5 py-2.5 flex items-center justify-between border-t border-slate-200 text-[11px] text-slate-500">
      <span>Showing <b className="text-slate-700">{filtered.length ? (page-1)*pageSize+1 : 0}–{Math.min(page*pageSize, filtered.length)}</b> of <b className="text-slate-700">{fmt(filtered.length,0)}</b> trades</span>
      <div className="flex items-center gap-2"><span>Page {page} / {pages}</span><button className="pager-btn" disabled={page<=1} onClick={()=>setPage(p=>Math.max(1,p-1))}><ChevronLeft size={14}/></button><button className="pager-btn" disabled={page>=pages} onClick={()=>setPage(p=>Math.min(pages,p+1))}><ChevronRight size={14}/></button></div>
    </div>
  </div>
}

export default function Overview({ run }: { run: RunPayload }) {
  const m = run.analytics.metrics
  return <div className="tab-enter space-y-4">
    <div className="summary-grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5">
      <SummaryCard label="Total return" value={pct(m.total_return_pct,2,true)} sub="Since initial deposit" tclass="positive" icon={<TrendingUp size={11}/>}/>
      <SummaryCard label="Monthly return" value={pct(m.monthly_return_pct)} sub="Geometric average" icon={<Percent size={11}/>}/>
      <SummaryCard label="Weekly return" value={pct(m.weekly_return_pct)} sub="Geometric average" icon={<Percent size={11}/>}/>
      <SummaryCard label="Net profit" value={money(m.net_profit,2,true)} sub={`Final balance ${money(m.final_balance)}`} tclass="positive" icon={<Activity size={11}/>}/>
      <SummaryCard label="Total trades" value={fmt(m.total_trades,0)} sub={`${fmt(m.winning_trades,0)} wins · ${fmt(m.losing_trades,0)} losses`} icon={<Layers size={11}/>}/>
      <SummaryCard label="Win rate" value={pct(m.win_rate)} sub={`${m.winning_trades} of ${m.total_trades} closed trades`} icon={<Target size={11}/>}/>
      <SummaryCard label="Profit factor" value={fmt(m.profit_factor)} sub={`Gross ${compactMoney(m.gross_profit)} / ${compactMoney(Math.abs(m.gross_loss))}`} tclass="accent" icon={<Gauge size={11}/>}/>
      <SummaryCard label="Expected payoff" value={money(m.expected_payoff)} sub="Average net result per trade" icon={<BarChart3 size={11}/>}/>
      <SummaryCard label="Max equity drawdown" value={pct(-Math.abs(m.max_equity_drawdown_pct))} sub={`${money(-Math.abs(m.max_equity_drawdown_abs))} floating/equity trough`} tclass="negative" icon={<ShieldAlert size={11}/>}/>
      <SummaryCard label="Max balance drawdown" value={pct(-Math.abs(m.max_balance_drawdown_pct))} sub={`${money(-Math.abs(m.max_balance_drawdown_abs))} · deepest relative ${pct(-Math.abs(m.deepest_relative_balance_drawdown_pct))}`} tclass="negative" icon={<SlidersHorizontal size={11}/>}/>
    </div>
    <PerformanceChart run={run}/>
    <TradeLedger run={run}/>
  </div>
}
