import { useEffect, useRef, useState, useCallback } from 'react'
import {
  Activity, BarChart3, FileSpreadsheet, LayoutDashboard, LayoutGrid, RefreshCw, ShieldAlert, ShieldCheck, TableProperties, UploadCloud, TrendingUp, Wifi,
} from 'lucide-react'
import { apiGet, fmt, money, pct, shortDate, STATIC_MODE, TabKey, RunSummary, RunPayload } from './lib'
import Overview from './components/Overview'
import Analysis from './components/Analysis'
import Stats from './components/Stats'
import Risk from './components/Risk'
import Vetting from './components/Vetting'
import Widgets, { WidgetKind, WidgetView } from './components/Widgets'
import ExcelTab from './components/ExcelTab'
import { isUploadedId } from './engine/uploadStore'

type Info = { report_folder?: string; app_folder?: string; ingest_command?: string; watcher_command?: string; dev_url?: string }
const TABS: {key: TabKey; label: string; icon: React.ComponentType<{size?: number; strokeWidth?: number}>}[] = [
  {key:'overview',label:'Overview',icon:LayoutDashboard},
  {key:'analysis',label:'Analysis',icon:BarChart3},
  {key:'stats',label:'Stats',icon:TableProperties},
  {key:'risk',label:'Risk',icon:ShieldAlert},
  {key:'vetting',label:'Vetting',icon:ShieldCheck},
  {key:'widgets',label:'Widgets',icon:LayoutGrid},
  {key:'excel',label:'Excel',icon:FileSpreadsheet},
]
const VALID_TABS=TABS.map(t=>t.key)
const VALID_WIDGETS: WidgetKind[]=['equity','stats','monthly','risk']

function readParams(){ return new URLSearchParams(window.location.search) }
function getInitialTab():TabKey { const h=window.location.hash.replace('#','') as TabKey; if(VALID_TABS.includes(h))return h; const q=readParams().get('tab') as TabKey; return VALID_TABS.includes(q)?q:'overview' }

function Brand(){ return <div className="flex items-center gap-2.5"><div className="brand-mark"><TrendingUp size={20} strokeWidth={2.4} color="#fff"/></div><div><div className="font-bold tracking-[.16em] text-[15px] leading-none text-white">PIPLENS</div><div className="text-[8.5px] tracking-[.19em] uppercase text-[#83cbd3] mt-1">MT5 Backtest Intelligence</div></div></div> }

function LoadingScreen({text=STATIC_MODE?'Loading browser edition…':'Loading local analytics…'}:{text?:string}){return <div className="min-h-screen grid place-items-center bg-[#edf2f7]"><div className="text-center"><div className="w-11 h-11 mx-auto rounded-2xl bg-gradient-to-br from-[#1668b3] to-[#00a8a8] grid place-items-center text-white font-bold">PL</div><div className="mt-3 text-sm font-semibold text-slate-600">{text}</div><div className="mt-1 text-[11px] text-slate-400">{STATIC_MODE?'Browser edition · uploads saved on this device':'SQLite · local-only'}</div></div></div>}
function Failure({message,onRetry}:{message:string;onRetry:()=>void}){return <div className="min-h-screen grid place-items-center bg-[#edf2f7] p-6"><div className="card max-w-lg p-7 text-center"><div className="text-[#b84639] font-bold text-lg">{STATIC_MODE?'Browser edition unavailable':'Local API unavailable'}</div><div className="text-sm text-slate-600 mt-2">{message}</div><div className="text-xs text-slate-400 mt-3">{STATIC_MODE?'Refresh the page. Uploaded reports already saved in this browser stay on this device.':<>Start the backend with <code className="text-slate-700">npm run api</code> (python server.py --port 8000) and keep Vite running.</>}</div><button onClick={onRetry} className="mt-4 rounded-lg bg-[#123d62] text-white px-4 py-2 text-xs font-semibold">Try again</button></div></div>}

function StandaloneWidget({runId,kind}:{runId:string|null;kind:WidgetKind}){
  const [run,setRun]=useState<RunPayload|null>(null); const [err,setErr]=useState('')
  useEffect(()=>{ if(!runId){setErr('Missing run parameter');return} apiGet<RunPayload>(`/api/runs/${runId}`).then(setRun).catch(e=>setErr(String(e))) }, [runId])
  if(err)return <Failure message={err} onRetry={()=>location.reload()}/>
  if(!run)return <LoadingScreen text="Loading standalone widget…"/>
  return <div className="min-h-screen flex items-center justify-center p-5 md:p-10" style={{background:'linear-gradient(145deg,#eef4f8,#e4edf3)'}}>
    <div className="w-full" style={{maxWidth:kind==='equity'?620:kind==='monthly'?900:kind==='stats'?560:500}}><WidgetView run={run} kind={kind}/><div className="text-center text-[9px] tracking-[.12em] uppercase text-slate-400 mt-3">PipLens {STATIC_MODE?'browser':'local'} widget · {kind} · {run.metadata.symbol} · not investment advice</div></div>
  </div>
}

export default function App(){
  const params=readParams(); const widgetParam=params.get('widget') as WidgetKind|null
  if(widgetParam&&VALID_WIDGETS.includes(widgetParam)) return <StandaloneWidget runId={params.get('run')} kind={widgetParam}/>
  const [runs,setRuns]=useState<RunSummary[]>([])
  const [selectedId,setSelectedId]=useState<string>(()=>params.get('run')||localStorage.getItem('piplens.run')||'')
  const [run,setRun]=useState<RunPayload|null>(null); const [tab,setTab]=useState<TabKey>(getInitialTab())
  const [loading,setLoading]=useState(true); const [refreshing,setRefreshing]=useState(false); const [error,setError]=useState<string|null>(null)
  const [info,setInfo]=useState<Info|null>(null); const [uploading,setUploading]=useState(false)
  const [notice,setNotice]=useState<string|null>(null)
  const fileRef=useRef<HTMLInputElement>(null)

  const refreshRuns=useCallback(async(first=false)=>{
    try { setRefreshing(true); const data=await apiGet<{runs:RunSummary[]}>('/api/runs'); const list=data.runs||[]; setRuns(list)
      setSelectedId(prev=>{ if(prev&&list.some(r=>r.id===prev))return prev; const q=readParams().get('run'); if(q&&list.some(r=>r.id===q))return q; const saved=localStorage.getItem('piplens.run'); if(saved&&list.some(r=>r.id===saved))return saved; return (list.find(r=>/winner/i.test(r.name)) || [...list].sort((a,b)=>(b.net_profit||0)-(a.net_profit||0))[0])?.id||'' })
    } catch(e:any){ if(first)setError(String(e.message||e)) } finally{setRefreshing(false)}
  },[ ])
  useEffect(()=>{ refreshRuns(true); if(STATIC_MODE)return; apiGet<Info>('/api/info').then(setInfo).catch(()=>{}); const id=setInterval(()=>refreshRuns(false),6000); return ()=>clearInterval(id) },[refreshRuns])
  useEffect(()=>{
    if(!selectedId){setLoading(false);return} setLoading(true); setError(null)
    apiGet<RunPayload>(`/api/runs/${encodeURIComponent(selectedId)}`).then(d=>{setRun(d);setLoading(false);localStorage.setItem('piplens.run',d.id); const u=new URL(location.href); u.searchParams.set('run',d.id); u.searchParams.set('tab',tab); u.hash=''; history.replaceState(null,'',u)}).catch(e=>{setError(String(e.message||e));setLoading(false)})
  },[selectedId])
  useEffect(()=>{ const u=new URL(location.href); if(selectedId)u.searchParams.set('run',selectedId); u.searchParams.set('tab',tab); u.hash=''; history.replaceState(null,'',u) },[tab,selectedId])
  const onSelect=(id:string)=>{setSelectedId(id)}
  const onUpload=async(file:File)=>{ setUploading(true);setError(null);setNotice(null); try {
      if(STATIC_MODE){
        const { importReportFile }=await import('./engine/importFlow')
        const imported=await importReportFile(file)
        await refreshRuns(false)
        setSelectedId(imported.id); setTab('overview')
        setNotice(`Imported ${imported.name} · ${fmt(imported.trades.length,0)} closed trades saved in this browser`)
        return
      }
      const r=await fetch(`/api/import?filename=${encodeURIComponent(file.name)}`,{method:'POST',body:await file.arrayBuffer()}); if(!r.ok)throw new Error(await r.text()); const j=await r.json(); await refreshRuns(false); if(j.result?.id){setSelectedId(j.result.id);setTab('overview')}
    }catch(e:any){setNotice(null);setError(String(e?.message||e))}finally{setUploading(false)} }
  const onUploaded=(id:string)=>{setSelectedId(id); refreshRuns(false)}

  if(error&&!run&&!STATIC_MODE)return <Failure message={error} onRetry={()=>location.reload()}/>
  if(loading&&!run)return <LoadingScreen/>
  if(!run)return <div className="min-h-screen bg-[#edf2f7] grid place-items-center p-6"><input ref={fileRef} type="file" accept=".html,.htm,.xml,.csv" className="hidden" data-testid="import-file" onChange={e=>{const f=e.target.files?.[0];if(f)onUpload(f);e.currentTarget.value=''}}/><div className="card p-8 text-center max-w-md"><div className="font-bold text-lg text-slate-800">No backtests in {STATIC_MODE?'this browser':'the local store'} yet</div><div className="text-sm text-slate-500 mt-2">{STATIC_MODE?<>Choose <b>Import report</b> to load an MT5 Strategy Tester report. It is parsed in your browser and saved on this device &mdash; nothing is uploaded to a server.</>:<>Run <code>python ingest_mt5.py mt5_reports/sample_mt5_report.html</code> or drop a report into the folder and start <code>watch_reports.py</code>.</>}</div>{STATIC_MODE&&<button onClick={()=>fileRef.current?.click()} disabled={uploading} className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-[#123d62] text-white px-4 py-2 text-xs font-semibold disabled:opacity-50"><UploadCloud size={13}/>{uploading?'Parsing locally…':'Import report'}</button>}{error&&<div role="alert" data-testid="app-error" className="mt-3 rounded-xl border border-[#f0c5bd] bg-[#fff0ee] text-[#a34334] px-4 py-2.5 text-[11.5px] font-semibold break-words">{error}</div>}</div></div>
  const m=run.analytics.metrics, meta=run.metadata
  const spanDays=(new Date(meta.to_date).getTime()-new Date(meta.from_date).getTime())/86400000
  const title=(run.name.split(' — ')[0]||meta.strategy||run.name).replace(/_/g,' ')
  const uploadedCount=runs.filter(r=>r.source==='uploaded').length
  const showUploaded=STATIC_MODE&&isUploadedId(run.id)
  return <div>
    <input ref={fileRef} type="file" accept=".html,.htm,.xml,.csv" className="hidden" data-testid="import-file" onChange={e=>{const f=e.target.files?.[0];if(f)onUpload(f);e.currentTarget.value=''}}/>
    <header className="top-shell no-print">
      <div className="top-inner">
        <div className="flex items-center justify-between gap-4">
          <Brand/>
          <div className="flex items-center gap-2 z-10">
            <span className="local-pill"><Wifi size={10}/>{STATIC_MODE?'Online edition · saved on this device':'Local-only · no sign-in'}</span>
            <button onClick={()=>refreshRuns(false)} title="Refresh run list" className="rounded-lg border border-white/15 bg-white/[.06] hover:bg-white/[.11] p-2 text-[#c7e3ed]"><RefreshCw size={14} className={refreshing?'spin':''}/></button>
            <button onClick={()=>fileRef.current?.click()} disabled={uploading} className="inline-flex items-center gap-1.5 rounded-lg border border-[#69d9d6]/30 bg-[#22b9b7]/15 hover:bg-[#22b9b7]/25 text-[#d4fbf6] px-3 py-2 text-[10.5px] font-semibold disabled:opacity-50"><UploadCloud size={13}/>{uploading?(STATIC_MODE?'Parsing locally…':'Importing…'):'Import report'}</button>
          </div>
        </div>
        <div className="flex flex-wrap items-end justify-between gap-4 pt-5 pb-1">
          <div>
            <div className="flex items-center gap-2 text-[9.5px] tracking-[.18em] uppercase text-[#75d7db] font-bold"><span className="w-5 h-[2px] bg-[#4bd6d4] rounded"/>Strategy performance statement</div>
            <h1 className="text-[28px] md:text-[34px] leading-tight font-bold tracking-[-.035em] mt-1.5">{title} <span className="text-[#7de4df] font-medium">· {meta.symbol}</span></h1>
            <div className="flex flex-wrap gap-1.5 mt-2.5 text-[10px] text-[#c5dce9]">
              <span className="rounded-md border border-white/15 bg-black/10 px-2 py-1"><b className="text-white/60 mr-1">Period</b>{meta.from_date} → {meta.to_date}</span>
              <span className="rounded-md border border-white/15 bg-black/10 px-2 py-1"><b className="text-white/60 mr-1">Timeframe</b>{meta.timeframe}</span>
              <span className="rounded-md border border-white/15 bg-black/10 px-2 py-1"><b className="text-white/60 mr-1">Broker</b>{meta.broker_server||'—'}</span>
              <span className="rounded-md border border-white/15 bg-black/10 px-2 py-1"><b className="text-white/60 mr-1">Modelling</b>{meta.modeling_quality||'—'}</span>
              <span className="rounded-md border border-white/15 bg-black/10 px-2 py-1"><b className="text-white/60 mr-1">History</b>{meta.history_quality||'—'}</span>
              {showUploaded&&<span className="rounded-md border border-[#69d9d6]/30 bg-[#22b9b7]/15 px-2 py-1 font-semibold text-[#d4fbf6]">Uploaded on this device</span>}
            </div>
          </div>
          <div className="flex flex-col gap-1.5 items-start sm:items-end z-10"><div className="text-[9px] uppercase tracking-[.14em] font-bold text-[#8fb6c9]">Backtest run selector</div><select className="run-select" value={selectedId} onChange={e=>onSelect(e.target.value)}>{runs.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select><div className="text-[9.5px] text-[#84a6b9]">{STATIC_MODE?`${runs.length-uploadedCount} snapshot + ${uploadedCount} uploaded`:`${runs.length} local run${runs.length===1?'':'s'}`} · {run.source_name}</div></div>
        </div>
        <div className="hero-kpis">
          <div className="hero-kpi"><div className="k">Initial deposit</div><div className="v num">{money(m.initial_deposit,0)}</div><div className="s">{meta.currency} · starting capital</div></div>
          <div className="hero-kpi"><div className="k">Balance</div><div className="v num">{money(m.final_balance,0)}</div><div className="s">Final closed-trade balance</div></div>
          <div className="hero-kpi"><div className="k">Equity</div><div className="v num">{money(m.final_balance,0)}</div><div className="s">Marked at final close</div></div>
          <div className="hero-kpi"><div className="k">Net profit</div><div className="v num text-[#67ecd4]">{money(m.net_profit,0,true)}</div><div className="s">Gross {money(m.gross_profit,0)} · −{money(Math.abs(m.gross_loss),0)}</div></div>
          <div className="hero-kpi"><div className="k">Total return</div><div className="v num text-[#67ecd4]">{pct(m.total_return_pct,1,true)}</div><div className="s">{spanDays<90?'Short-horizon forward slice':'CAGR '+pct(m.annual_return_pct_cagr,1)}</div></div>
          <div className="hero-kpi"><div className="k">Profit factor</div><div className="v num">{fmt(m.profit_factor)}</div><div className="s">Gross profit ÷ gross loss</div></div>
          <div className="hero-kpi"><div className="k">Max DD (equity)</div><div className="v num text-[#ffb2a7]">−{pct(Math.abs(m.max_equity_drawdown_pct),2)}</div><div className="s">{money(-Math.abs(m.max_equity_drawdown_abs),0)} trough</div></div>
          <div className="hero-kpi"><div className="k">Win rate · trades</div><div className="v num">{pct(m.win_rate,2)} <span className="text-[12px] text-[#8fb6ca] font-medium">/ {fmt(m.total_trades,0)}</span></div><div className="s">Expectancy {money(m.expected_payoff)}</div></div>
        </div>
        <nav className="tabs-row no-print">{TABS.map(t=>{const Icon=t.icon;return <button key={t.key} className={`tab-button ${tab===t.key?'active':''}`} onClick={()=>setTab(t.key)}><Icon size={15}/>{t.label}</button>})}</nav>
      </div>
    </header>
    <main className="page-shell pt-5">
      {error&&<div role="alert" data-testid="app-error" className="mb-4 rounded-xl border border-[#f0c5bd] bg-[#fff0ee] text-[#a34334] px-4 py-2.5 text-[11.5px] font-semibold flex items-start justify-between gap-3 break-words"><span className="min-w-0">{error}</span><button type="button" onClick={()=>setError(null)} aria-label="Dismiss error" className="shrink-0 underline">Dismiss</button></div>}
      {notice&&<div role="status" data-testid="import-notice" className="mb-4 rounded-xl border border-[#c7e7da] bg-[#eaf8f3] text-[#176d59] px-4 py-2.5 text-[11.5px] font-semibold flex items-start justify-between gap-3 break-words"><span className="min-w-0">{notice}</span><button type="button" onClick={()=>setNotice(null)} aria-label="Dismiss message" className="shrink-0 underline">Dismiss</button></div>}
      {loading&&!run?<div className="text-center py-16 text-slate-400">Loading run…</div>:tab==='overview'?<Overview run={run}/>:tab==='analysis'?<Analysis run={run}/>:tab==='stats'?<Stats run={run}/>:tab==='risk'?<Risk run={run}/>:tab==='vetting'?<Vetting run={run}/>:tab==='widgets'?<Widgets run={run}/>:<ExcelTab run={run} info={info} onUploaded={onUploaded}/>}
      <footer className="mt-8 pt-4 border-t border-slate-200 flex flex-wrap justify-between gap-3 text-[10px] text-slate-400">
        <span><b className="text-slate-500">PipLens v0.3.0</b> · {STATIC_MODE?'browser edition · uploads saved on this device · no server required':'local-first MT5 Strategy Tester analytics · SQLite store'}</span>
        <span>Simulated backtest results · in-sample · not investment advice · not affiliated with FX Blue</span>
      </footer>
    </main>
  </div>
}
