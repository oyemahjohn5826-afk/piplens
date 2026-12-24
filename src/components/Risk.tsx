import { useMemo, useState, useEffect, useRef } from 'react'
import { ResponsiveContainer, ComposedChart, Area, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, BarChart, Bar, Cell, ScatterChart, Scatter } from 'recharts'
import { Activity, Dices, Gauge, LineChart as LineChartIcon, RefreshCw, ShieldAlert, Sigma, Timer } from 'lucide-react'
import { RunPayload, fmt, money, pct, tone, compactMoney } from '../lib'
import { breakdown, returnSpread, ruinProjection, balanceCurve } from '../analytics'
import { Metric, Empty, ToggleGroup, PanelHead as KitHead } from './ui'

function PanelHead({ icon, title, sub }: { icon: React.ReactNode; title: string; sub: string }) {
  return <div className="flex items-start gap-2.5 mb-3"><div className="rounded-lg bg-[#edf7fa] text-[#147497] p-1.5 mt-0.5">{icon}</div><div><div className="font-bold text-[14px] text-slate-800">{title}</div><div className="text-[10.5px] text-slate-500 mt-0.5">{sub}</div></div></div>
}

function Ratio({ label, value, sub, accent=false }: { label: string; value: string; sub: string; accent?: boolean }) {
  return <div className="rounded-xl border border-slate-200 bg-gradient-to-br from-white to-[#f8fbfd] px-4 py-3.5">
    <div className="text-[9.5px] font-bold tracking-[.09em] text-slate-500 uppercase">{label}</div>
    <div className={`num text-[23px] font-bold tracking-tight mt-1 ${accent?'text-[#1675a3]':'text-slate-800'}`}>{value}</div>
    <div className="text-[10px] text-slate-400 mt-0.5">{sub}</div>
  </div>
}

function mulberry32(a: number) {
  return function() {
    let t = a += 0x6D2B79F5
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function quantile(arr: Float64Array | number[], q: number) {
  const a = arr instanceof Float64Array ? arr : Float64Array.from(arr)
  const pos = (a.length - 1) * q, lo = Math.floor(pos), hi = Math.ceil(pos)
  return a[lo] + (a[hi] - a[lo]) * (pos - lo)
}

function percentileSim(returns: number[], paths: number, seed: number) {
  const n = returns.length, rng = mulberry32(seed)
  const sampleCount = Math.min(81, n + 1)
  const sampleIdx = Array.from({length: sampleCount}, (_, j) => Math.round(j * n / (sampleCount - 1)))
  const values = new Float64Array(paths * sampleCount)
  const order = new Uint32Array(n)
  for (let i=0;i<n;i++) order[i]=i
  for (let p=0;p<paths;p++) {
    for (let i=n-1;i>0;i--) { const j=Math.floor(rng()*(i+1)); const t=order[i]; order[i]=order[j]; order[j]=t }
    let balance=1, next=0
    if (sampleIdx[0]===0) { values[p*sampleCount]=1; next=1 }
    for (let i=0;i<n;i++) {
      const r=returns[order[i]]
      balance *= Math.max(0, 1+r)
      if (next<sampleCount && i+1===sampleIdx[next]) { values[p*sampleCount+next]=balance; next++ }
    }
  }
  const out: any[] = []
  for (let s=0;s<sampleCount;s++) {
    const col = new Float64Array(paths)
    for (let p=0;p<paths;p++) col[p]=values[p*sampleCount+s]
    const sorted=col.slice().sort()
    out.push({ trade: sampleIdx[s], p05: quantile(sorted,.05), p25: quantile(sorted,.25), median: quantile(sorted,.5), p75: quantile(sorted,.75), p95: quantile(sorted,.95) })
  }
  values.sort()
  return { rows: out, terminal: { p05: quantile(values,.05), median: quantile(values,.5), p95: quantile(values,.95) } }
}

function ruinSim(returns: number[], paths: number, riskPct: number, baseRiskPct: number, seed: number, ruinLevel=0.5) {
  const n=returns.length, rng=mulberry32(seed+Math.round(riskPct*1000)), scale=riskPct/baseRiskPct, order=new Uint32Array(n); for(let i=0;i<n;i++)order[i]=i
  const finals=new Float64Array(paths); let ruined=0
  for(let p=0;p<paths;p++){
    for(let i=n-1;i>0;i--){const j=Math.floor(rng()*(i+1));const t=order[i];order[i]=order[j];order[j]=t}
    let b=1, hit=false
    for(let i=0;i<n;i++){ b*=Math.max(0,1+returns[order[i]]*scale); if(b<=ruinLevel){hit=true;break} }
    finals[p]=hit?0:b; if(hit) ruined++
  }
  const sorted=finals.slice().sort()
  return { risk:riskPct, ruinPct:ruined/paths*100, median:quantile(sorted,.5), p05:quantile(sorted,.05) }
}

function MonteCarlo({ run }: { run: RunPayload }) {
  const returns = useMemo(() => {
    const out: number[] = []
    for (const t of run.trades) {
      const p = Number(t.net_profit) || 0, after = Number(t.balance_after)
      const before = after - p
      if (before > 0) out.push(p / before)
    }
    return out
  }, [run])
  const baseRisk = Number(run.metadata.inputs?.InpRiskPercent) || 2.0
  const [paths,setPaths]=useState(2000); const [seed,setSeed]=useState(20261121); const [busy,setBusy]=useState(true)
  const [ci,setCi]=useState<any>(null)
  useEffect(() => {
    setBusy(true)
    const id=setTimeout(()=>{ const r=percentileSim(returns,paths,seed); setCi(r); setBusy(false) },20)
    return ()=>clearTimeout(id)
  }, [returns, paths, seed])
  const ruin = useMemo(() => [0.5,1,2,3,5].map(r=>ruinSim(returns,1500,r,baseRisk,seed,0.5)), [returns,seed,baseRisk])
  const fmtBal=(v:number)=>`$${Math.exp(Math.log(Math.max(v,1e-9))).toLocaleString('en-US',{maximumFractionDigits:0})}`
  return <div className="card p-4 md:p-5 chart-wrap">
    <div className="flex flex-wrap justify-between gap-3 items-start">
      <PanelHead icon={<Dices size={16}/>} title="Monte Carlo — trade-order reshuffle" sub={`${fmt(returns.length,0)} trade returns · ${fmt(paths,0)} permutations · seed ${seed} · deterministic locally in your browser`}/>
      <div className="flex flex-wrap items-center gap-2 no-print">
        <select value={paths} onChange={e=>setPaths(Number(e.target.value))} className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] text-slate-600"><option value={1000}>1,000 paths</option><option value={2000}>2,000 paths</option><option value={5000}>5,000 paths</option></select>
        <button onClick={()=>setSeed(s=>s+7919)} className="inline-flex items-center gap-1.5 rounded-lg bg-[#123d62] text-white px-3 py-1.5 text-[11px] font-semibold hover:bg-[#164f7c]"><RefreshCw size={12} className={busy?'spin':''}/>Reshuffle</button>
      </div>
    </div>
    <div className="grid grid-cols-3 gap-2 mb-2">
      <div className="rounded-lg bg-[#edf7f8] border border-[#d1e7e9] px-3 py-2"><div className="text-[9px] uppercase tracking-wider text-slate-500 font-bold">5th percentile ending equity</div><div className="num text-[16px] font-bold text-slate-700">{ci?money(ci.terminal.p05*10000,0):'…'}</div></div>
      <div className="rounded-lg bg-[#edf7f8] border border-[#d1e7e9] px-3 py-2"><div className="text-[9px] uppercase tracking-wider text-slate-500 font-bold">Median ending equity</div><div className="num text-[16px] font-bold text-[#0e7662]">{ci?compactMoney(ci.terminal.median*10000):'…'}</div></div>
      <div className="rounded-lg bg-[#edf7f8] border border-[#d1e7e9] px-3 py-2"><div className="text-[9px] uppercase tracking-wider text-slate-500 font-bold">95th percentile ending equity</div><div className="num text-[16px] font-bold text-[#0e7662]">{ci?compactMoney(ci.terminal.p95*10000):'…'}</div></div>
    </div>
    <div style={{height:320}}>
      {ci && <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={ci.rows} margin={{top:10,right:10,left:3,bottom:0}}>
          <defs><linearGradient id="mc95" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#2b8bc8" stopOpacity={.24}/><stop offset="100%" stopColor="#2b8bc8" stopOpacity={.02}/></linearGradient></defs>
          <CartesianGrid strokeDasharray="2 5" vertical={false}/>
          <XAxis dataKey="trade" type="number" domain={[0,'dataMax']} tickLine={false} axisLine={{stroke:'#d7e2eb'}} label={{value:'Trades (reshuffled order)',position:'insideBottom',offset:-2,style:{fontSize:10,fill:'#8193a4'}}}/>
          <YAxis scale="log" domain={['auto','auto']} tickFormatter={(v:any)=>compactMoney(Number(v)*10000)} width={70} tickLine={false} axisLine={false}/>
          <Tooltip contentStyle={{fontSize:11,borderRadius:8,borderColor:'#d5e0ea'}} formatter={(v:any,name:any)=>{const label:any={p05:'5th percentile',median:'Median',p95:'95th percentile'}; return [money(Number(v)*10000,0),label[name]||name]}} labelFormatter={(v:any)=>`After ${v} trades`}/>
          <Legend verticalAlign="top" align="right" height={24} wrapperStyle={{fontSize:11}}/>
          <Area type="monotone" dataKey="p95" name="p95" stroke="#348cbe" strokeWidth={1.3} fill="url(#mc95)" dot={false} isAnimationActive={false}/>
          <Line type="monotone" dataKey="median" name="median" stroke="#075c82" strokeWidth={2.2} dot={false} isAnimationActive={false}/>
          <Line type="monotone" dataKey="p05" name="p05" stroke="#d37948" strokeWidth={1.5} strokeDasharray="4 3" dot={false} isAnimationActive={false}/>
        </ComposedChart>
      </ResponsiveContainer>}
    </div>
    <div className="text-[10px] text-slate-400 mt-1">Bands are 5th–95th percentile ending balances from reshuffling the realised per-trade percentage returns; compounding starts from $10,000. This is a sequence-risk illustration, not a forecast. Log vertical scale.</div>
    <div className="mt-5">
      <div className="flex items-center gap-2 font-semibold text-[12px] text-slate-700 mb-2"><ShieldAlert size={14} className="text-[#c1362b]"/>Risk of ruin — 1,500 permutations per risk level</div>
      <div className="overflow-auto"><table className="data-table"><thead><tr><th>Risk per trade</th><th>Ruin probability (50% drawdown)</th><th>5th percentile ending equity</th><th>Median ending equity</th><th>Base risk reference</th></tr></thead><tbody>{ruin.map(r=><tr key={r.risk}><td><b>{r.risk.toFixed(1)}%</b></td><td className={r.ruinPct>20?'negative font-bold':r.ruinPct>5?'text-amber-600 font-bold':'positive'}>{r.ruinPct.toFixed(1)}%</td><td>{money(r.p05*10000,0)}</td><td>{money(r.median*10000,0)}</td><td>{r.risk===baseRisk?<span className="pill pill-exit">actual base</span>:'same trade distribution rescaled'}</td></tr>)}</tbody></table></div>
      <div className="text-[10px] text-slate-400 mt-1.5">Ruin is modelled as equity falling to ≤50% of starting capital at any point. Risk levels scale each trade's realised return relative to the EA's base {baseRisk}% risk setting. Order is reshuffled for every path.</div>
    </div>
  </div>
}

function HistoricalRisk({ run }: { run: RunPayload }) {
  const ts=run.trades, m=run.analytics.metrics, initial=Number(m.initial_deposit||10000)
  const [spreadPeriod,setSpreadPeriod]=useState<'day'|'week'>('day')
  const daily=useMemo(()=>breakdown(ts,'day',initial,true).map((r:any)=>({...r,returnPct:r.opening>0?r.net/r.opening*100:0})),[ts,initial])
  const weekly=useMemo(()=>breakdown(ts,'week',initial,true).map((r:any)=>({...r,returnPct:r.opening>0?r.net/r.opening*100:0})),[ts,initial])
  const monthly=useMemo(()=>breakdown(ts,'month',initial,true).map((r:any)=>({...r,returnPct:r.opening>0?r.net/r.opening*100:0})),[ts,initial])
  const curve=useMemo(()=>balanceCurve(ts,initial),[ts,initial]);const valley=useMemo(()=>{let peak=curve[0]?.balance??initial,dd=0;for(const p of curve){peak=Math.max(peak,p.balance);dd=Math.min(dd,(p.balance-peak)/peak*100)}return dd},[curve,initial])
  const lossOutset=Math.min(0,...curve.map(p=>(p.balance/initial-1)*100))
  const ruin=useMemo(()=>ruinProjection(ts),[ts]);const spread=useMemo(()=>returnSpread(ts,spreadPeriod),[ts,spreadPeriod])
  const worstDay=daily.length?Math.min(...daily.map((r:any)=>r.returnPct)):0,worstWeek=weekly.length?Math.min(...weekly.map((r:any)=>r.returnPct)):0,worstMonth=monthly.length?Math.min(...monthly.map((r:any)=>r.returnPct)):0
  const lossRows=['Worse than 10%','10% loss','9% loss','8% loss','7% loss','6% loss','5% loss','4% loss','3% loss','2% loss','1% loss'].map((label,i)=>{const count=(rows:any[])=>{if(i===0)return rows.filter(r=>r.returnPct< -10).length;const th=-10+i;const prev=th+1;return rows.filter(r=>r.returnPct>=th&&r.returnPct<prev).length};return{label,days:count(daily),weeks:count(weekly)}})
  const scatter=ts.filter((t:any)=>Number.isFinite(Number(t.duration_minutes))).map((t:any)=>({duration:Number(t.duration_minutes||0),profit:Number(t.net_profit||0),pips:Number(t.pips||0)}))
  const scatterTip={fontSize:11,borderRadius:8,borderColor:'#d5e0ea'}
  return <>
    <div className="grid grid-cols-2 md:grid-cols-5 gap-2.5"><Metric label="Monthly return" value={pct(m.monthly_return_pct,2,true)}/><Metric label="Average trade length" value={`${fmt((m.avg_duration_hours||0),1)} h`}/><Metric label="Trades per day" value={fmt(m.trades_per_day,2)}/><Metric label="History" value={`${fmt(m.active_days,0)} days`}/><Metric label="Risk / reward ratio" value={fmt(m.sharpe_ratio)} sub="Sharpe-style return per risk"/></div>
    <div className="grid lg:grid-cols-2 gap-4">
      <div className="card p-4 md:p-5"><PanelHead icon={<ShieldAlert size={16}/>} title="Risk of ruin — historical daily-return projection" sub="Probability of ever falling by the stated percentage over a 252-trading-day horizon"/><div className="grid md:grid-cols-[210px_1fr] gap-3 items-center"><div className="overflow-auto rounded-lg border border-slate-100"><table className="data-table"><thead><tr><th>Size of loss</th><th>Probability</th></tr></thead><tbody>{ruin.map(r=><tr key={r.loss}><td>{r.loss} loss</td><td className={r.probability>20?'negative font-bold':r.probability>5?'text-amber-600 font-bold':'positive'}>{fmt(r.probability,1)}%</td></tr>)}</tbody></table></div><div style={{height:245}}><ResponsiveContainer width="100%" height="100%"><ComposedChart data={ruin}><defs><linearGradient id="ruinA" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#d26b57" stopOpacity={.4}/><stop offset="1" stopColor="#d26b57" stopOpacity={.03}/></linearGradient></defs><CartesianGrid strokeDasharray="2 5" vertical={false}/><XAxis dataKey="loss" tick={{fontSize:9}}/><YAxis tick={{fontSize:9}} width={35} unit="%"/><Tooltip contentStyle={scatterTip}/><Area type="monotone" dataKey="probability" stroke="#c55748" strokeWidth={2} fill="url(#ruinA)" isAnimationActive={false}/></ComposedChart></ResponsiveContainer></div></div><div className="text-[10px] text-slate-400 mt-2">PipLens estimate: 3,000 deterministic bootstrap paths from the realised daily returns, fixed PRNG state 3306817. FX Blue describes its own ruin table as a projection; this is our transparent equivalent, not their formula.</div></div>
      <div className="card p-4 md:p-5"><PanelHead icon={<Activity size={16}/>} title="Worst periods, deepest valley and loss from outset" sub="Balance risk vs approximate equity risk measured on closed-trade marks"/><div className="grid sm:grid-cols-2 gap-3"><div><div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-2">Balance</div><div className="grid grid-cols-2 gap-2"><Metric label="Worst day %" value={pct(worstDay,2,true)} toneClass="negative"/><Metric label="Worst week %" value={pct(worstWeek,2,true)} toneClass="negative"/><Metric label="Worst month %" value={pct(worstMonth,2,true)} toneClass="negative"/><Metric label="Deepest valley" value={pct(valley,2,true)} toneClass="negative"/><Metric label="Loss from outset" value={pct(lossOutset,2,true)} toneClass={lossOutset<0?'negative':''}/><Metric label="Final return" value={pct(m.total_return_pct,1,true)} toneClass={tone(m.total_return_pct)}/></div></div><div><div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-2">Equity (closed-deal proxy)</div><div className="grid grid-cols-2 gap-2"><Metric label="Worst day %" value={pct(worstDay,2,true)} toneClass="negative"/><Metric label="Worst week %" value={pct(worstWeek,2,true)} toneClass="negative"/><Metric label="Worst month %" value={pct(worstMonth,2,true)} toneClass="negative"/><Metric label="Deepest valley" value={pct(valley,2,true)} toneClass="negative"/><Metric label="Loss from outset" value={pct(lossOutset,2,true)} toneClass="negative"/><Metric label="Official max equity DD" value={pct(-Math.abs(m.max_equity_drawdown_pct),2)} sub="MT5 report"/></div></div></div><div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-[10px] leading-relaxed text-amber-900">Closed-deal HTML has no intratrade floating equity, so the equity panel is a close-marked proxy. FX Blue's hourly/open-position equity risk needs live tick snapshots.</div></div>
    </div>
    <div className="grid xl:grid-cols-2 gap-4">
      <div className="card p-4 md:p-5"><div className="flex items-start gap-2"><div className="flex-1"><PanelHead icon={<Sigma size={16}/>} title="Spread of historic returns" sub="Frequency of losing days/weeks and shape of the return distribution"/></div><ToggleGroup value={spreadPeriod} onChange={v=>setSpreadPeriod(v as any)} options={[{value:'day',label:'Daily'},{value:'week',label:'Weekly'}]}/></div><div className="grid md:grid-cols-[210px_1fr] gap-3"><div className="overflow-auto max-h-[310px] rounded-lg border border-slate-100"><table className="data-table"><thead><tr><th>Size of loss</th><th>Days</th><th>Weeks</th></tr></thead><tbody>{lossRows.map(r=><tr key={r.label}><td>{r.label}</td><td>{r.days}</td><td>{r.weeks}</td></tr>)}<tr><td><b>Total periods</b></td><td><b>{daily.length}</b></td><td><b>{weekly.length}</b></td></tr></tbody></table></div><div style={{height:300}}><ResponsiveContainer width="100%" height="100%"><BarChart data={spread.histogram}><CartesianGrid strokeDasharray="2 5" vertical={false}/><XAxis dataKey="label" interval={0} angle={-38} textAnchor="end" height={65} tick={{fontSize:8.5}}/><YAxis tick={{fontSize:9}} allowDecimals={false} width={28}/><Tooltip contentStyle={scatterTip}/><Bar dataKey="count" name="Periods" isAnimationActive={false}>{spread.histogram.map((d:any,i:number)=><Cell key={i} fill={String(d.label).startsWith('+')?'#1b9b74':String(d.label).startsWith('-')?'#d26b57':'#839bb0'}/>)}</Bar></BarChart></ResponsiveContainer></div></div></div>
      <div className="card p-4 md:p-5"><PanelHead icon={<Timer size={16}/>} title="Trade outcome versus duration" sub="All closed trades · hours held vs dollar profit and pips · winners and losers share one plot"/><div className="grid sm:grid-cols-2 gap-2"><div><div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 text-center mb-1">Duration vs Profitability ($)</div><div style={{height:300}}><ResponsiveContainer><ScatterChart margin={{top:8,right:10,left:-4,bottom:0}}><CartesianGrid strokeDasharray="2 5"/><XAxis type="number" dataKey="duration" name="Duration (min)" tick={{fontSize:9}}/><YAxis type="number" dataKey="profit" name="Net $" tick={{fontSize:9}} width={58}/><Tooltip contentStyle={scatterTip}/><Scatter data={scatter.filter((x:any)=>x.profit>0)} name="Winners" fill="#1b9b74" fillOpacity={.64} isAnimationActive={false}/><Scatter data={scatter.filter((x:any)=>x.profit<0)} name="Losers" fill="#d26b57" fillOpacity={.64} isAnimationActive={false}/></ScatterChart></ResponsiveContainer></div></div><div><div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 text-center mb-1">Duration vs Pips</div><div style={{height:300}}><ResponsiveContainer><ScatterChart margin={{top:8,right:10,left:-4,bottom:0}}><CartesianGrid strokeDasharray="2 5"/><XAxis type="number" dataKey="duration" name="Duration (min)" tick={{fontSize:9}}/><YAxis type="number" dataKey="pips" name="Pips" tick={{fontSize:9}} width={48}/><Tooltip contentStyle={scatterTip}/><Scatter data={scatter.filter((x:any)=>x.pips>0)} name="Winners" fill="#1b9b74" fillOpacity={.64} isAnimationActive={false}/><Scatter data={scatter.filter((x:any)=>x.pips<0)} name="Losers" fill="#d26b57" fillOpacity={.64} isAnimationActive={false}/></ScatterChart></ResponsiveContainer></div></div></div><div className="mt-2 flex gap-4 text-[10px] text-slate-500"><span><i className="inline-block w-2 h-2 rounded-full bg-[#1b9b74] mr-1"/>Winning trades</span><span><i className="inline-block w-2 h-2 rounded-full bg-[#d26b57] mr-1"/>Losing trades</span><span className="ml-auto">Hover a point for exact duration and outcome.</span></div></div>
    </div>
  </>
}

export default function Risk({ run }: { run: RunPayload }) {
  const a=run.analytics, m=a.metrics
  const dds=a.drawdown_episodes || []
  return <div className="tab-enter space-y-4">
    <div>
      <div className="section-kicker mb-1.5">Risk &amp; drawdown</div>
      <div className="section-title">Capital preservation under the microscope</div>
      <div className="section-sub mt-1">Peak-to-valley behaviour, risk-adjusted ratios and sequence-risk simulation.</div>
    </div>
    <div className="summary-grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5">
      <div className="metric-card"><div className="metric-label"><ShieldAlert size={11}/>Max balance drawdown</div><div className="metric-value num negative">−{pct(Math.abs(m.max_balance_drawdown_pct))}</div><div className="metric-small">{money(-Math.abs(m.max_balance_drawdown_abs))} · largest absolute drop</div></div>
      <div className="metric-card"><div className="metric-label"><Activity size={11}/>Max equity drawdown</div><div className="metric-value num negative">−{pct(Math.abs(m.max_equity_drawdown_pct))}</div><div className="metric-small">{money(-Math.abs(m.max_equity_drawdown_abs))} · MT5 floating-equity max</div></div>
      <div className="metric-card"><div className="metric-label"><Sigma size={11}/>Average drawdown</div><div className="metric-value num">{money(Math.abs(m.average_drawdown_abs))}</div><div className="metric-small">{pct(m.average_drawdown_pct)} average underwater depth</div></div>
      <div className="metric-card"><div className="metric-label"><Timer size={11}/>Longest drawdown recovery</div><div className="metric-value num">{fmt(m.longest_drawdown_days,1)} <span className="text-[14px] font-medium text-slate-400">days</span></div><div className="metric-small">{fmt(m.longest_drawdown_trades,0)} trades from peak to new high</div></div>
      <div className="metric-card"><div className="metric-label"><Gauge size={11}/>Deepest relative decline</div><div className="metric-value num negative">−{pct(Math.abs(m.deepest_relative_balance_drawdown_pct))}</div><div className="metric-small">Lowest balance ÷ prior peak; can exceed MT5's dollar-selected max</div></div>
    </div>
    <div className="card p-4 md:p-5">
      <PanelHead icon={<LineChartIcon size={16}/>} title="Risk & return ratios" sub="Trade-return based ratios calculated from closed-trade P&L and official Strategy Tester Sharpe/recovery figures"/>
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-2.5">
        <Ratio label="Sharpe ratio" value={fmt(m.sharpe_ratio)} sub="Strategy Tester reported" accent/>
        <Ratio label="Sortino ratio" value={fmt(m.sortino_ratio)} sub="Downside-risk adjusted, annualised"/>
        <Ratio label="Calmar / MAR" value={fmt(m.calmar_ratio)} sub="CAGR ÷ max equity drawdown %"/>
        <Ratio label="Std dev of trade returns" value={pct(m.std_dev_returns_pct)} sub="Per-trade return dispersion"/>
        <Ratio label="Recovery factor" value={fmt(m.recovery_factor)} sub="Net profit ÷ max equity drawdown"/>
        <Ratio label="Z-score of streaks" value={fmt(m.zscore,2)} sub={`${m.runs} runs vs ${fmt(m.expected_runs,1)} expected · <0 fewer streaks`} />
        <Ratio label="AHPR" value={`${fmt(m.ahpr_pct,3)}%`} sub="Arithmetic mean holding-period return per trade"/>
        <Ratio label="GHPR" value={`${fmt(m.ghpr_pct,3)}%`} sub="Geometric mean holding-period return per trade"/>
        <Ratio label="CAGR" value={pct(m.annual_return_pct_cagr)} sub="Compound annual growth over test span" accent/>
        <Ratio label="Payoff ratio" value={`${fmt(m.payoff_ratio)} : 1`} sub="Average win ÷ average loss"/>
      </div>
    </div>
    <div className="grid grid-cols-1 xl:grid-cols-[1.08fr_.92fr] gap-4">
      <div className="card p-4 md:p-5">
        <PanelHead icon={<Timer size={16}/>} title="Major drawdown episodes" sub="Peak → trough → recovery, ranked by time under water"/>
        <div className="overflow-auto"><table className="data-table"><thead><tr><th>Peak date</th><th>Trough date</th><th>Recovered</th><th>Duration</th><th>Trades</th><th>Depth</th><th>Depth %</th></tr></thead><tbody>{dds.map((d:any,i:number)=><tr key={i}><td>{d.peak_time?.slice(0,10)}</td><td>{d.trough_time?.slice(0,10)}</td><td>{d.recovery_time?.slice(0,10)||'—'}</td><td><b>{fmt(d.duration_days,1)} d</b></td><td>{d.duration_trades}</td><td className="negative">{money(d.depth_abs)}</td><td className="negative">{pct(d.depth_pct)}</td></tr>)}</tbody></table></div>
      </div>
      <div className="card p-4 md:p-5">
        <PanelHead icon={<Sigma size={16}/>} title="How to read the risk metrics" sub="Local interpretation helpers"/>
        <div className="space-y-3 text-[11.5px] leading-relaxed text-slate-600">
          <p><b className="text-slate-800">Drawdown definitions.</b> Max balance drawdown is the largest peak-to-trough drop in closed-trade balance; MT5 selects its maximum by dollar amount. The deepest relative decline measures the largest percentage drop from a prior high-water mark and can be higher when an early, smaller account falls steeply.</p>
          <p><b className="text-slate-800">Ratios.</b> Sortino uses the root-mean-square of negative trade returns; Calmar uses CAGR divided by max equity drawdown; AHPR/GHPR describe the arithmetic and geometric average return per trade. Z-score compares the actual number of win/loss runs with a random sequence.</p>
          <p><b className="text-slate-800">Caution.</b> These are in-sample backtest statistics with compounding position sizing. They are descriptive diagnostics, not guarantees of future risk. The Monte Carlo simulator below reshuffles the realised trade returns to show sequence sensitivity.</p>
        </div>
      </div>
    </div>
    <HistoricalRisk run={run}/>
    <MonteCarlo run={run}/>
  </div>
}
