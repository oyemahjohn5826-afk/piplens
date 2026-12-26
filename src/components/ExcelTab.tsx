import { useRef, useState, type ReactNode } from 'react'
import { CheckCircle2, Download, FileSpreadsheet, FileText, FolderOpen, UploadCloud } from 'lucide-react'
import { RunPayload, fmt, money, STATIC_MODE } from '../lib'
import type { ExportKind } from '../engine/exports'
import { isUploadedId } from '../engine/uploadStore'

type Info = { report_folder?: string; app_folder?: string; ingest_command?: string; watcher_command?: string; dev_url?: string }

export default function ExcelTab({ run, info, onUploaded }: { run: RunPayload; info: Info | null; onUploaded: (id: string, message?: string) => void }) {
  const fileRef=useRef<HTMLInputElement>(null)
  const [busy,setBusy]=useState(false); const [msg,setMsg]=useState<string|null>(null); const [err,setErr]=useState<string|null>(null)
  // Local mode keeps the server export endpoints; the static build builds downloads in the page.
  const p=(name:string,view?:string)=>{
    if(!STATIC_MODE) return `/api/runs/${encodeURIComponent(run.id)}/${name}${view?`?view=${view}`:''}`
    const file=({'export.xlsx:':'workbook.xlsx','export.csv:':'trades.csv','export.csv:trades':'trades.csv','export.csv:summary':'summary.csv','export.csv:monthly':'monthly.csv','export.csv:symbols':'symbols.csv'} as Record<string,string>)[`${name}:${view||''}`]
    return file?`#${file}`:'#'
  }
  const browserDownload=async(kind:ExportKind)=>{
    if(!STATIC_MODE) return
    setErr(null)
    try { const { downloadExport }=await import('../engine/exports'); downloadExport(run,kind) }
    catch(e:any){ setErr(`Could not build the download in your browser: ${String(e?.message||e)}`) }
  }
  const upload=async(file: File)=>{
    setBusy(true);setErr(null);setMsg(`Parsing ${file.name} ${STATIC_MODE?'in your browser':'locally'}…`)
    try {
      if (STATIC_MODE) {
        const { importReportFile }=await import('../engine/importFlow')
        const imported=await importReportFile(file)
        const m=imported.analytics.metrics
        setMsg(`Imported ${imported.name} · ${fmt(imported.trades.length,0)} closed trades · net ${money(m.net_profit,2,true)} · saved on this device`)
        onUploaded(imported.id, undefined)
      } else {
        const r=await fetch(`/api/import?filename=${encodeURIComponent(file.name)}`,{method:'POST',body:await file.arrayBuffer()})
        if(!r.ok) throw new Error(await r.text())
        const j=await r.json()
        setMsg(`Ingested ${j.result.name||j.result.id} · ${fmt(j.result.trades,0)} closed trades · net ${money(j.result.net_profit,2,true)}`)
        onUploaded(j.result.id, undefined)
      }
    } catch(e:any){setErr(String(e.message||e));setMsg(null)} finally{setBusy(false); if(fileRef.current)fileRef.current.value=''}
  }
  const copies=[
    {label:'Summary Metrics', desc:'50 headline, drawdown, risk and activity fields in a tidy Metric / Value / Unit sheet.', kind:'workbook' as ExportKind, file:()=>p('export.xlsx'), tag:'Sheet 1', color:'#1668b3'},
    {label:'Monthly Returns', desc:'Every month with net P&L, return %, win count, win rate and opening/closing balance.', kind:'monthly' as ExportKind, file:()=>p('export.csv','monthly'), tag:'Sheet 2 + CSV', color:'#0c8b96'},
    {label:'Symbol Breakdown', desc:'Instrument-level trades, long/short counts, win rate, net profit, pips and profit factor.', kind:'symbols' as ExportKind, file:()=>p('export.csv','symbols'), tag:'Sheet 3 + CSV', color:'#11805f'},
    {label:'Full Cleaned Trade List', desc:'All paired MT5 round trips: timing, side, lots, prices, SL/TP, pips, swaps, profit, balance, model and exit.', kind:'trades' as ExportKind, file:()=>p('export.csv','trades'), tag:'Sheet 4 + CSV', color:'#6a58b8'},
  ]
  const DownloadControl=({kind,to,className,children}:{kind:ExportKind;to:string;className:string;children:ReactNode})=>
    STATIC_MODE
      ? <button type="button" onClick={()=>browserDownload(kind)} className={`${className} cursor-pointer`}>{children}</button>
      : <a href={to} className={className}>{children}</a>
  const uploadCard=<div className="card p-5">
    <div className="flex items-center gap-2 font-bold text-[15px] text-slate-800 mb-1"><UploadCloud size={17} className="text-[#16809f]"/>{STATIC_MODE?'Import a report in your browser':'Import a report right now'}</div>
    <div className="text-[11.5px] text-slate-500 mb-3">{STATIC_MODE?'Choose an MT5 Strategy Tester report from your computer. It is parsed in your browser and saved only in this browser — no server upload.':'No terminal needed. Choose an MT5 Strategy Tester HTML report from your computer; it is parsed locally and never uploaded anywhere.'}</div>
    <input ref={fileRef} type="file" accept=".html,.htm,.xml,.csv" className="hidden" data-testid="excel-import-file" onChange={e=>e.target.files?.[0]&&upload(e.target.files[0])}/>
    <button disabled={busy} onClick={()=>fileRef.current?.click()} className="w-full rounded-xl border border-dashed border-[#a9cdd9] bg-[#f4fbfc] hover:bg-[#eaf8fa] py-6 flex flex-col items-center justify-center gap-1.5 text-[#176f84] disabled:opacity-50"><UploadCloud size={25}/><span className="font-semibold text-[12px]">{busy?'Parsing locally…':'Click to choose a report'}</span><span className="text-[10px] text-slate-400">MT5 Strategy Tester .htm / .html · XML · CSV</span></button>
    {msg&&<div className="mt-3 text-[11px] rounded-lg bg-[#eaf8f3] border border-[#c7e7da] text-[#176d59] px-3 py-2 flex items-center gap-2" role="status" data-testid="excel-import-msg"><CheckCircle2 size={13} className="shrink-0"/><span className="min-w-0 break-words">{msg}</span></div>}
    {err&&<div className="mt-3 text-[11px] rounded-lg bg-[#fff0ee] border border-[#f0c5bd] text-[#a34334] px-3 py-2 break-words" role="alert" data-testid="excel-import-err">{err}</div>}
  </div>
  return <div className="tab-enter space-y-4">
    <div className="relative overflow-hidden rounded-2xl border border-[#103958] bg-gradient-to-br from-[#071d32] via-[#0d3354] to-[#0b4a52] p-6 md:p-8 text-white">
      <div className="absolute right-[-50px] top-[-110px] w-[310px] h-[310px] rounded-full border border-white/10 shadow-[0_0_0_40px_rgba(255,255,255,.025),0_0_0_85px_rgba(255,255,255,.018)] pointer-events-none"/>
      <div className="relative flex flex-wrap items-center justify-between gap-5">
        <div><div className="text-[10px] uppercase font-bold tracking-[.18em] text-[#75e4dd]">Excel &amp; CSV export</div><div className="text-[26px] md:text-[30px] font-bold tracking-tight mt-1.5">Take the whole backtest with you.</div><div className="text-[12.5px] text-[#b8d0e2] mt-2 max-w-[600px]">A clean, formatted multi-sheet workbook built directly from the parsed MT5 deals — no copy/paste, no cleanup. Plus ready-to-use CSV files for your own models.</div></div>
        <div className="flex flex-wrap gap-2.5">
          <DownloadControl kind="workbook" to={p('export.xlsx')} className="inline-flex items-center gap-2 rounded-lg bg-[#f2bb4e] hover:bg-[#ffd171] text-[#162d44] font-bold text-[12px] px-4 py-2.5 shadow-lg"><FileSpreadsheet size={16}/>Download Excel workbook <span className="text-[9px] font-semibold opacity-60">.xlsx</span></DownloadControl>
          <DownloadControl kind="trades" to={p('export.csv','trades')} className="inline-flex items-center gap-2 rounded-lg bg-white/10 hover:bg-white/15 border border-white/20 text-white font-semibold text-[12px] px-4 py-2.5"><FileText size={16}/>Download trades CSV</DownloadControl>
        </div>
      </div>
      <div className="relative flex flex-wrap gap-2 mt-6">{['Raw MT5 deals → paired round trips','50 Summary_Metrics fields','Monthly returns • Symbol breakdown','Full cleaned trade list with running balance'].map(x=><span key={x} className="inline-flex items-center gap-1.5 text-[10px] text-[#c2dfe8] border border-white/15 bg-black/10 rounded-md px-2 py-1"><CheckCircle2 size={11} className="text-[#6ee2cf]"/>{x}</span>)}</div>
    </div>

    <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3">
      {copies.map((c,i)=><div key={c.label} className="card p-4 flex flex-col">
        <div className="flex items-center justify-between mb-3"><div className="w-10 h-10 rounded-xl grid place-items-center text-white text-[12px] font-bold" style={{background:c.color}}>{i===0?'XLSX':i===3?'CSV':'CSV'}</div><span className="text-[9px] uppercase font-bold tracking-wider text-slate-400">{c.tag}</span></div>
        <div className="font-bold text-[14px] text-slate-800">{c.label}</div><div className="text-[11px] text-slate-500 leading-relaxed mt-1.5 flex-1">{c.desc}</div>
        <div className="flex gap-2 mt-4 flex-wrap"><DownloadControl kind={c.kind} to={i===0?p('export.xlsx'):c.file()} className="inline-flex items-center gap-1.5 text-[11px] font-semibold rounded-md bg-[#eef6fb] text-[#126c9d] px-2.5 py-1.5 hover:bg-[#e0f0fa]"><Download size={12}/>{i===0?'Excel .xlsx':'CSV'}</DownloadControl>{i===0&&<DownloadControl kind="summary" to={p('export.csv','summary')} className="inline-flex items-center gap-1 text-[11px] font-semibold rounded-md border border-slate-200 text-slate-600 px-2.5 py-1.5"><FileText size={12}/>Summary CSV</DownloadControl>}{i>0&&<DownloadControl kind="workbook" to={p('export.xlsx')} className="inline-flex items-center gap-1 text-[11px] font-semibold rounded-md border border-slate-200 text-slate-600 px-2.5 py-1.5"><FileSpreadsheet size={12}/>in Excel</DownloadControl>}</div>
      </div>)}
    </div>

    {STATIC_MODE?<div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
      <div className="card p-5" data-testid="excel-browser-note">
        <div className="flex items-center gap-2 font-bold text-[15px] text-slate-800 mb-1"><FolderOpen size={17} className="text-[#16809f]"/>Online edition — saved on this device</div>
        <div className="text-[11.5px] text-slate-500 leading-relaxed">Reports are parsed in your browser and saved only in this browser. Nothing is uploaded to a server. Clearing this site&apos;s data removes uploaded reports; the built-in snapshot stays available.</div>
        <div className="text-[11.5px] text-slate-500 leading-relaxed mt-2">Every download button builds the workbook or CSV on this device from the selected run — snapshot or uploaded — so every run gets all five files without a server.</div>
        {isUploadedId(run.id)&&<div className="mt-3 inline-flex rounded-md border border-[#c7e2e8] bg-[#edf9fa] px-2.5 py-1 text-[10px] font-semibold text-[#137b8a]" data-testid="excel-uploaded-label">Uploaded on this device</div>}
      </div>
      {uploadCard}
    </div>:<div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
      <div className="card p-5">
        <div className="flex items-center gap-2 font-bold text-[15px] text-slate-800 mb-1"><FolderOpen size={17} className="text-[#16809f]"/>Drop-folder ingestion</div>
        <div className="text-[11.5px] text-slate-500 mb-4">Save any MT5 Strategy Tester report into the local drop-folder. The watcher parses it, calculates all tabs, stores it in SQLite and adds it to the run selector immediately.</div>
        <div className="rounded-lg bg-[#0b2239] text-[#dcedf4] px-3.5 py-3 font-mono text-[10.5px] overflow-x-auto"><div><span className="text-[#79e1da]">MT5 report folder</span><br/>{info?.report_folder || 'thai-ninja-master/fxblue-app/mt5_reports'}</div></div>
        <div className="mt-2 rounded-lg bg-[#f3f7fb] border border-slate-200 px-3.5 py-2.5 font-mono text-[10.5px] text-slate-600 overflow-x-auto">{info?.ingest_command || 'python ingest_mt5.py "<report path>"'}</div>
        <div className="mt-2 text-[10.5px] text-slate-500">Folder watcher: <code className="text-slate-700">{info?.watcher_command || 'python watch_reports.py'}</code></div>
        <div className="mt-3 text-[10.5px] text-slate-400">Formats accepted: <b className="text-slate-600">.html / .htm</b> (native MT5 tester report), <b className="text-slate-600">.xml</b> and <b className="text-slate-600">.csv</b> deal exports.</div>
      </div>
      {uploadCard}
    </div>}
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-slate-500"><span><b className="text-slate-700">Current run:</b> {run.name} · {fmt(run.trades.length,0)} trades · {fmt(run.analytics.monthly.length,0)} months</span>{STATIC_MODE?<span className="text-slate-400">{isUploadedId(run.id)?'Uploaded on this device':'Built-in snapshot'} · downloads built in your browser</span>:<a href="/api/runs" target="_blank" className="font-semibold text-[#147ba0]">View API run index →</a>}</div>
  </div>
}
