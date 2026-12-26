import { useMemo, useRef, useState } from 'react'
import html2canvas from 'html2canvas'
import { Camera, Check, Copy, ExternalLink, LayoutGrid, TrendingUp } from 'lucide-react'
import { RunPayload, fmt, money, pct, tone, compactMoney, STATIC_MODE } from '../lib'

export type WidgetKind = 'equity' | 'stats' | 'monthly' | 'risk'

function Sparkline({ run, width=520, height=150, dark=false }: { run: RunPayload; width?: number; height?: number; dark?: boolean }) {
  const pts = useMemo(() => {
    const c=run.analytics.curve as any[]; const w=width, h=height, pad=4
    const vals=c.map((p:any)=>Math.max(1,Number(p.balance)))
    const lo=Math.log(Math.min(...vals)*0.92), hi=Math.log(Math.max(...vals)*1.03)
    return vals.map((v:number,i:number)=>{const x=pad+(i/(vals.length-1))*(w-pad*2); const y=pad+(hi-Math.log(v))/(hi-lo)*(h-pad*2); return [x,y] as [number,number]})
  }, [run,width,height])
  const line=pts.map((p,i)=>`${i?'L':'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ')
  const area=`${line} L${width-4},${height} L4,${height} Z`
  const stroke=dark?'#4de3da':'#0d91a2'; const fill=dark?'rgba(58,213,211,.18)':'rgba(17,154,164,.13)'
  return <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-auto block" preserveAspectRatio="none"><path d={area} fill={fill}/><path d={line} fill="none" stroke={stroke} strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round"/></svg>
}

export function EquityWidget({ run }: { run: RunPayload }) {
  const m=run.analytics.metrics
  const title=run.name.split(' — ')[0]
  return <div className="w-full overflow-hidden rounded-2xl" style={{background:'linear-gradient(140deg,#071c31 0%,#0c3453 60%,#07515b 100%)'}}>
    <div className="px-5 pt-4 pb-2 flex items-start justify-between"><div><div className="text-[9px] tracking-[.18em] font-bold text-[#6fdedc]">PIPLENS · EQUITY WIDGET</div><div className="text-white font-bold text-[15px] mt-0.5">{title} <span className="text-[#6fdedc]">· {run.metadata.symbol}</span></div></div><TrendingUp size={19} className="text-[#68d9d6]"/></div>
    <div className="px-2 pb-1 -mb-1"><Sparkline run={run} width={540} height={150} dark/></div>
    <div className="px-5 pb-5 flex items-end justify-between"><div><div className="text-[9px] uppercase tracking-wider text-[#8eb4c7] font-bold">Net profit</div><div className="num text-white text-[27px] font-bold tracking-tight">{money(m.net_profit,0,true)}</div><div className="text-[10px] text-[#65dccf]">{pct(m.total_return_pct,1,true)} total return</div></div><div className="text-right"><div className="text-[9px] uppercase tracking-wider text-[#8eb4c7] font-bold">Final balance</div><div className="num text-white text-[17px] font-semibold">{money(m.final_balance,0)}</div><div className="text-[9px] text-[#7c9fb3]">{run.metadata.from_date} → {run.metadata.to_date}</div></div></div>
  </div>
}

export function StatsWidget({ run }: { run: RunPayload }) {
  const m=run.analytics.metrics
  const title=run.name.split(' — ')[0]
  return <div className="w-full rounded-2xl border border-slate-200 bg-white overflow-hidden shadow-sm">
    <div className="px-5 pt-4 flex items-center justify-between"><div><div className="text-[9px] tracking-[.18em] font-bold text-[#158b9b]">PIPLENS · KEY STATS</div><div className="font-bold text-slate-800 text-[15px] mt-0.5">{title}</div></div><div className="rounded-lg bg-[#edf7fa] text-[#146c95] px-2.5 py-1 text-[10px] font-bold">{run.metadata.symbol} · {run.metadata.timeframe}</div></div>
    <div className="px-5 bottom-4 pt-3 pb-5">
      <div className="num text-[31px] font-bold tracking-tight positive leading-none">{money(m.net_profit,0,true)}</div>
      <div className="text-[10px] text-slate-400 mt-1">net profit · {pct(m.total_return_pct,1,true)} return</div>
      <div className="grid grid-cols-4 gap-2 mt-4">
        {[['Profit factor',fmt(m.profit_factor)],['Win rate',pct(m.win_rate,1)],['Trades',fmt(m.total_trades,0)],['Max DD',pct(-Math.abs(m.max_equity_drawdown_pct),1)]].map(([l,v],i)=><div key={l} className="rounded-lg bg-[#f5f9fc] border border-slate-100 px-2 py-2"><div className="text-[8px] uppercase tracking-wider text-slate-400 font-bold">{l}</div><div className={`num text-[15px] font-bold mt-0.5 ${i===3?'negative':'text-slate-700'}`}>{v}</div></div>)}
      </div>
      <div className="mt-3 flex justify-between items-center text-[10px] text-slate-500 border-t border-slate-100 pt-2"><span>Recovery {fmt(m.recovery_factor)} · Sharpe {fmt(m.sharpe_ratio)}</span><span className="font-semibold text-[#178b9d]">PipLens {STATIC_MODE?'browser':'local'}</span></div>
    </div>
  </div>
}

export function MonthlyStripWidget({ run }: { run: RunPayload }) {
  const last=useMemo(()=>(run.analytics.monthly as any[]).slice(-12),[run])
  const mx=Math.max(1,...last.map(m=>Math.abs(m.return_pct)))
  return <div className="w-full rounded-2xl border border-slate-200 bg-white p-5 overflow-hidden">
    <div className="text-[9px] tracking-[.18em] font-bold text-[#158b9b]">PIPLENS · MONTHLY RETURNS</div><div className="font-bold text-slate-800 text-[15px] mt-0.5 mb-3">Trailing 12-month return strip</div>
    <div className="grid grid-cols-6 sm:grid-cols-12 gap-1.5">{last.map((m:any)=>{const t=Math.min(1,Math.abs(m.return_pct)/mx); const bg=m.return_pct>=0?`rgba(19,145,110,${.22+.7*t})`:`rgba(198,66,55,${.22+.7*t})`; return <div key={m.month} title={`${m.month}: ${money(m.net,0,true)} · ${m.trades} trades`} className="rounded-md px-1 py-2 text-center text-white min-w-0" style={{background:bg}}><div className="text-[8px] font-bold uppercase opacity-80">{new Date(`${m.month}-01T00:00:00`).toLocaleString('en-US',{month:'short'})}</div><div className="num text-[11px] font-bold whitespace-nowrap">{pct(m.return_pct,1,true)}</div><div className="num text-[8px] opacity-80 whitespace-nowrap">{money(m.net,0,true)}</div></div>})}</div>
    <div className="flex justify-between items-center text-[10px] text-slate-400 mt-3"><span>{last[0]?.month} → {last[last.length-1]?.month}</span><span>net P&L · month-end close</span></div>
  </div>
}

export function RiskGaugeWidget({ run }: { run: RunPayload }) {
  const m=run.analytics.metrics
  const dd=Math.abs(m.max_equity_drawdown_pct||0); const gauge=Math.max(0,Math.min(100,dd/50*100))
  const angle=Math.PI - gauge/100*Math.PI
  const cx=130,cy=110,r=88; const nx=cx+Math.cos(angle)*67, ny=cy-Math.sin(angle)*67
  const arc=(a0:number,a1:number)=>`M ${cx+Math.cos(a0)*r} ${cy-Math.sin(a0)*r} A ${r} ${r} 0 0 1 ${cx+Math.cos(a1)*r} ${cy-Math.sin(a1)*r}`
  const label=gauge<34?'Controlled':gauge<67?'Elevated':'Aggressive'
  return <div className="w-full rounded-2xl border border-slate-200 bg-white p-5 overflow-hidden">
    <div className="text-[9px] tracking-[.18em] font-bold text-[#158b9b]">PIPLENS · RISK GAUGE</div><div className="font-bold text-slate-800 text-[15px] mt-0.5">Drawdown risk exposure</div>
    <div className="flex items-center gap-2 mt-1"><svg viewBox="0 0 260 142" className="w-[61%] h-auto"><defs><linearGradient id="rg" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stopColor="#14a483"/><stop offset="55%" stopColor="#e7ab3e"/><stop offset="100%" stopColor="#d2574d"/></linearGradient></defs><path d={arc(Math.PI,0)} stroke="#e7edf2" strokeWidth="18" fill="none" strokeLinecap="round"/><path d={arc(Math.PI,Math.PI-gauge/100*Math.PI)} stroke="url(#rg)" strokeWidth="18" fill="none" strokeLinecap="round"/><line x1={cx} y1={cy} x2={nx} y2={ny} stroke="#17334d" strokeWidth="3.2" strokeLinecap="round"/><circle cx={cx} cy={cy} r="6.5" fill="#17334d"/><circle cx={cx} cy={cy} r="2.6" fill="#fff"/><text x={cx} y="92" textAnchor="middle" fontSize="8" fill="#8aa0b2" letterSpacing="1.2">MAX EQUITY DD</text><text x={cx} y="117" textAnchor="middle" fontSize="25" fontWeight="700" fill="#142f48">{pct(dd,2)}</text></svg>
      <div><div className={`text-[18px] font-bold ${gauge<34?'positive':gauge<67?'text-amber-600':'negative'}`}>{label}</div><div className="text-[10px] text-slate-400">relative to 50% DD scale</div><div className="num text-[12px] text-slate-600 mt-2">{money(-Math.abs(m.max_equity_drawdown_abs),0)}</div><div className="text-[9px] text-slate-400">max equity drawdown</div></div></div>
    <div className="flex gap-1 text-[10px] font-semibold border-t border-slate-100 pt-2 mt-1"><span className="positive">Recovery {fmt(m.recovery_factor)}</span><span className="text-slate-300">•</span><span className="text-slate-500">Sharpe {fmt(m.sharpe_ratio)}</span></div>
  </div>
}

const DEFINITIONS: {kind:WidgetKind; title:string; desc:string}[] = [
  {kind:'equity', title:'Mini Equity Curve', desc:'Dark compact balance curve for journals and sidebars.'},
  {kind:'stats', title:'Key Stats Badge', desc:'Net profit, PF, win rate, max DD and period at a glance.'},
  {kind:'monthly', title:'Monthly Return Strip', desc:'Last 12 monthly returns as a colour-coded strip.'},
  {kind:'risk', title:'Risk Gauge', desc:'Max equity drawdown gauge with recovery and Sharpe.'},
]

export function WidgetView({ run, kind }: { run: RunPayload; kind: WidgetKind }) {
  if (kind==='equity') return <EquityWidget run={run}/>
  if (kind==='stats') return <StatsWidget run={run}/>
  if (kind==='monthly') return <MonthlyStripWidget run={run}/>
  return <RiskGaugeWidget run={run}/>
}

async function copyText(text: string) {
  try { await navigator.clipboard.writeText(text); return true } catch {
    const ta=document.createElement('textarea'); ta.value=text; ta.style.position='fixed'; ta.style.opacity='0'; document.body.appendChild(ta); ta.select()
    const ok=document.execCommand('copy'); ta.remove(); return ok
  }
}

export default function Widgets({ run }: { run: RunPayload }) {
  const refs=useRef<Record<string,HTMLDivElement|null>>({})
  const [copied,setCopied]=useState<string|null>(null)
  const urlFor=(kind:WidgetKind)=>`${window.location.origin}${window.location.pathname}?run=${encodeURIComponent(run.id)}&widget=${kind}`
  const onCopy=async(kind:WidgetKind)=>{ const ok=await copyText(urlFor(kind)); if(ok){setCopied(kind);setTimeout(()=>setCopied(null),1800)} }
  const snap=async(kind:WidgetKind)=>{
    const el=refs.current[kind]; if(!el)return
    try { const canvas=await html2canvas(el,{backgroundColor:'#ffffff',scale:2,logging:false,useCORS:true}); const a=document.createElement('a'); a.download=`piplens-${kind}-${run.id.slice(0,28)}.png`; a.href=canvas.toDataURL('image/png'); a.click() } catch(e) { console.error(e); alert('Snapshot failed: '+e) }
  }
  return <div className="tab-enter space-y-4">
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div><div className="section-kicker mb-1.5">Shareable mini views</div><div className="section-title">Widgets for your trading journal</div><div className="section-sub mt-1">{STATIC_MODE?"Clean standalone cards. Copy this browser edition's widget URL to open in a new tab, or save a PNG. No sign-in; uploaded runs stay on this device.":'Clean standalone cards. Copy the local URL to open in a new tab, or snapshot a PNG. No cloud, no auth.'}</div></div>
      <div className="flex items-center gap-1.5 rounded-full border border-[#c7e2e8] bg-[#edf9fa] px-3 py-1.5 text-[10.5px] font-semibold text-[#137b8a]"><LayoutGrid size={13}/>{STATIC_MODE?'4 browser widgets':'4 local widgets'}</div>
    </div>
    <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
      {DEFINITIONS.map(d=><div key={d.kind} className="card p-4 md:p-5">
        <div className="flex justify-between items-start gap-3 mb-3"><div><div className="font-bold text-[14px] text-slate-800">{d.title}</div><div className="text-[10.5px] text-slate-500 mt-0.5">{d.desc}</div></div><div className="flex gap-1.5 no-print"><button onClick={()=>onCopy(d.kind)} title={STATIC_MODE?'Copy browser widget URL':'Copy local widget URL'} className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[10px] font-semibold text-slate-600 hover:bg-slate-50">{copied===d.kind?<Check size={12} className="positive"/>:<Copy size={12}/>} {copied===d.kind?'Copied':'Copy URL'}</button><button onClick={()=>snap(d.kind)} title="Download PNG snapshot" className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-[10px] font-semibold text-slate-600 hover:bg-slate-50"><Camera size={12}/></button><a href={urlFor(d.kind)} target="_blank" rel="noreferrer" title="Open standalone widget" className="inline-flex items-center rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-slate-600 hover:bg-slate-50"><ExternalLink size={12}/></a></div></div>
        <div ref={el=>{refs.current[d.kind]=el}} id={`widget-${d.kind}`}><WidgetView run={run} kind={d.kind}/></div>
      </div>)}
    </div>
    <div className="rounded-xl border border-dashed border-[#cbdce8] bg-[#f7fbfe] px-4 py-3 text-[11px] text-slate-500 flex items-start gap-2"><span className="rounded bg-[#e4f4f6] text-[#167e8c] px-1.5 py-0.5 text-[9px] font-bold">TIP</span><span>Each copied URL includes the exact run id and widget type, e.g. <code className="text-[10px] text-slate-600">?run=…&amp;widget=equity</code>. When a new backtest is selected above, the widget URLs and snapshots follow that run automatically.</span></div>
  </div>
}
