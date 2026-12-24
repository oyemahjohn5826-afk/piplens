import { useMemo } from 'react'
import { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Cell } from 'recharts'
import { BarChart3, CalendarRange, CircleDollarSign, Sigma, Trophy } from 'lucide-react'
import { RunPayload, fmt, money, pct, tone, compactMoney, dateTime } from '../lib'

const MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec']

function PanelHead({ icon, title, sub }: { icon: React.ReactNode; title: string; sub: string }) {
  return <div className="flex items-start gap-2.5 mb-3"><div className="rounded-lg bg-[#edf7fa] text-[#147497] p-1.5 mt-0.5">{icon}</div><div><div className="font-bold text-[14px] text-slate-800">{title}</div><div className="text-[10.5px] text-slate-500 mt-0.5">{sub}</div></div></div>
}

function StatRow({ label, value, sub, toneClass='' }: { label: string; value: string; sub?: string; toneClass?: string }) {
  return <div className="stat-row"><div><div className="sl">{label}</div>{sub && <div className="text-[9.5px] text-slate-400 mt-0.5">{sub}</div>}</div><div className={`sv ${toneClass}`}>{value}</div></div>
}

function Distribution({ trades }: { trades: any[] }) {
  const data = useMemo(() => {
    const buckets = [
      { label: '≤ −$2k', min: -Infinity, max: -2000 }, { label: '−$2k…−$1k', min: -2000, max: -1000 }, { label: '−$1k…−$500', min: -1000, max: -500 },
      { label: '−$500…$0', min: -500, max: 0 }, { label: '$0…$500', min: 0, max: 500 }, { label: '$500…$1k', min: 500, max: 1000 },
      { label: '$1k…$2k', min: 1000, max: 2000 }, { label: '$2k…$5k', min: 2000, max: 5000 }, { label: '$5k…$10k', min: 5000, max: 10000 }, { label: '>$10k', min: 10000, max: Infinity },
    ]
    return buckets.map(b => ({...b, count: trades.filter((t:any)=>Number(t.net_profit)>b.min && Number(t.net_profit)<=b.max).length}))
  }, [trades])
  return <div className="card p-4 md:p-5 chart-wrap">
    <PanelHead icon={<BarChart3 size={16}/>} title="Closed-trade P&L distribution" sub="How many trades landed in each net-profit bucket"/>
    <div style={{height:250}}><ResponsiveContainer width="100%" height="100%">
      <BarChart data={data} margin={{top:10,right:8,left:0,bottom:2}}>
        <CartesianGrid strokeDasharray="2 5" vertical={false}/><XAxis dataKey="label" interval={0} tick={{fontSize:9}} tickLine={false} axisLine={{stroke:'#d7e2eb'}}/>
        <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={30}/><Tooltip contentStyle={{fontSize:11,borderRadius:8,borderColor:'#d5e0ea'}} formatter={(v:any)=>[`${v} trades`,'Count']}/>
        <Bar dataKey="count" radius={[4,4,0,0]} isAnimationActive={false}>{data.map((d:any)=><Cell key={d.label} fill={d.count && (d.max<=0)?'#de6a5e':d.count && (d.min>=0)?'#1ca084':'#839bb0'}/>)}</Bar>
      </BarChart>
    </ResponsiveContainer></div>
  </div>
}

export default function Stats({ run }: { run: RunPayload }) {
  const a=run.analytics, m=a.metrics
  const monthMap=useMemo(()=>Object.fromEntries(a.monthly.map((x:any)=>[x.month,x])),[a])
  const yearMap=useMemo(()=>Object.fromEntries(a.yearly.map((x:any)=>[String(x.year),x])),[a])
  const years=Object.keys(yearMap).map(Number).sort((x,y)=>x-y)
  const maxAbs=Math.max(1,...a.monthly.map((x:any)=>Math.abs(x.return_pct)))
  const matColor=(v:number,valid:boolean)=>{ if(!valid)return '#f4f7fa'; const t=Math.min(1,Math.abs(v)/maxAbs); return v>=0?`rgba(20,145,109,${.47+.45*t})`:`rgba(201,67,57,${.42+.46*t})` }
  return <div className="tab-enter space-y-4">
    <div className="card p-4 md:p-5">
      <PanelHead icon={<CalendarRange size={16}/>} title="Monthly & yearly returns matrix" sub="Return on opening balance · hover for net P&L in dollars · YTD compounded monthly return"/>
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-1 min-w-[980px]">
          <thead><tr><th className="text-left text-[9px] uppercase tracking-wider text-slate-400 font-bold px-2">Year</th>{MONTHS.map(m=><th key={m} className="text-center text-[9.5px] text-slate-500 font-semibold pb-1">{m}</th>)}<th className="text-center text-[9px] uppercase tracking-wider text-slate-500 font-bold bg-[#173f6b] text-white rounded px-2">YTD</th></tr></thead>
          <tbody>{years.map(y=><tr key={y}>
            <td className="text-left px-2 font-bold text-slate-700 text-xs">{y}</td>
            {MONTHS.map((mo,idx)=>{ const r=monthMap[`${y}-${String(idx+1).padStart(2,'0')}`] as any; return r ? <td key={mo} title={`${y}-${mo}: ${money(r.net,2,true)} · ${r.trades} trades · start ${money(r.start_balance)}`} className="rounded-[5px] text-center py-1.5 px-1 text-[11px] leading-[1.15] text-white font-bold" style={{background:matColor(r.return_pct,true)}}>{pct(r.return_pct,1,true)}<small className="block font-normal text-[8.5px] opacity-80">{money(r.net,0,true)}</small></td> : <td key={mo} className="rounded bg-[#f4f7fa] text-center text-[11px] text-slate-300 py-2">—</td> })}
            <td className="rounded bg-[#173f6b] text-white text-center font-bold text-[11px] py-1.5 px-1">{pct(yearMap[String(y)]?.return_pct,1,true)}<small className="block font-normal text-[8.5px] opacity-70">{money(yearMap[String(y)]?.net,0,true)}</small></td>
          </tr>)}</tbody>
        </table>
      </div>
      <div className="overflow-auto mt-3"><table className="data-table"><thead><tr><th>Year</th><th>Net profit</th><th>Return</th><th>Trades</th><th>Win rate</th><th>Profit factor</th><th>End balance</th></tr></thead><tbody>{a.yearly.map((r:any)=><tr key={r.year}><td><b>{r.year}</b></td><td className={tone(r.net)}>{money(r.net,2,true)}</td><td>{pct(r.return_pct,2,true)}</td><td>{r.trades}</td><td>{pct(r.win_rate)}</td><td>{fmt(r.profit_factor)}</td><td>{money(r.end_balance)}</td></tr>)}</tbody></table></div>
    </div>

    <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
      <div className="card p-4 md:p-5">
        <PanelHead icon={<CircleDollarSign size={16}/>} title="Profit, loss & trade quality" sub="Granular closed-trade statistics"/>
        <StatRow label="Gross profit" value={money(m.gross_profit)} toneClass="positive"/>
        <StatRow label="Gross loss" value={money(m.gross_loss)} toneClass="negative"/>
        <StatRow label="Net profit" value={money(m.net_profit,2,true)} toneClass="positive"/>
        <StatRow label="Total commissions" value={money(m.total_commissions)}/>
        <StatRow label="Total swaps / rollover" value={money(m.total_swaps)} toneClass={tone(m.total_swaps)}/>
        <StatRow label="Profit factor" value={fmt(m.profit_factor)} sub="Gross profit ÷ gross loss"/>
        <StatRow label="Expected payoff / expectancy" value={money(m.expected_payoff)} sub="Net profit ÷ total trades"/>
        <StatRow label="Average win" value={`${money(m.average_win)} · ${fmt(m.avg_win_pips,1)} pips`}/>
        <StatRow label="Average loss" value={`${money(m.average_loss)} · ${fmt(m.avg_loss_pips,1)} pips`}/>
        <StatRow label="Average risk / reward (payoff ratio)" value={`${fmt(m.payoff_ratio)} : 1`} sub="Average win ÷ average loss (absolute)"/>
      </div>
      <div className="card p-4 md:p-5">
        <PanelHead icon={<Trophy size={16}/>} title="Extremes & streaks" sub="Best, worst and sequence behaviour"/>
        <StatRow label="Best trade" value={`${money(m.largest_win,2,true)} · ${fmt(m.largest_win_pips,1)} pips`} sub={dateTime(m.largest_win_time)} toneClass="positive"/>
        <StatRow label="Worst trade" value={`${money(m.largest_loss)} · ${fmt(m.largest_loss_pips,1)} pips`} sub={dateTime(m.largest_loss_time)} toneClass="negative"/>
        <StatRow label="Max consecutive wins" value={`${m.max_consecutive_wins} trades`} sub={`Max winning streak ${money(m.max_winning_streak_usd,2,true)}`}/>
        <StatRow label="Max consecutive losses" value={`${m.max_consecutive_losses} trades`} sub={`Max losing streak ${money(m.max_losing_streak_usd)}`} toneClass="negative"/>
        <StatRow label="Average trades per day" value={fmt(m.trades_per_day,3)} sub={`${fmt(m.active_days,0)} active calendar days`}/>
        <StatRow label="Average trades per week" value={fmt(m.trades_per_week,2)}/>
        <StatRow label="Average trades per month" value={fmt(m.trades_per_month,2)}/>
        <StatRow label="Average position size" value={`${fmt(m.average_lots,3)} lots`} sub={`Maximum ${fmt(m.max_lots,2)} lots`}/>
        <StatRow label="Average trade duration" value={`${fmt(m.avg_duration_minutes,2)} min · ${fmt(m.avg_duration_hours,2)} h`}/>
        <StatRow label="Total deals / total trades" value={`${fmt(m.report_metrics.total_deals ?? run.deals.length,0)} deals · ${fmt(m.total_trades,0)} trades`} sub={`${fmt(m.long_trades,0)} long · ${fmt(m.short_trades,0)} short`}/>
      </div>
    </div>
    <div className="grid grid-cols-1 xl:grid-cols-[1.2fr_.8fr] gap-4">
      <Distribution trades={run.trades}/>
      <div className="card p-4 md:p-5">
        <PanelHead icon={<Sigma size={16}/>} title="Execution footprint" sub="Model, exit and activity summary"/>
        <div className="text-[11px] font-semibold text-slate-500 mb-2">Exit reasons</div>
        {a.by_exit.map((x:any)=><div key={x.reason} className="flex justify-between items-center py-1.5 border-b border-slate-100 text-[11px]"><span className="text-slate-600">{x.reason}</span><span className="num"><b>{x.trades}</b> <span className="text-slate-400">·</span> <b className={tone(x.net_profit)}>{money(x.net_profit,0,true)}</b></span></div>)}
        <div className="text-[11px] font-semibold text-slate-500 mt-4 mb-2">Trading models</div>
        {a.by_model?.map((x:any)=><div key={x.model} className="flex justify-between items-center py-1.5 border-b border-slate-100 text-[11px]"><span className="text-slate-600">{x.model}</span><span className="num"><b>{x.trades}</b> <span className="text-slate-400">·</span> <b className={tone(x.net_profit)}>{money(x.net_profit,0,true)}</b></span></div>)}
      </div>
    </div>
  </div>
}
