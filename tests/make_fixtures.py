"""Create CSV/XML deal fixtures from the stored winner payload and verify parsers."""
from pathlib import Path
import csv, json, sys
from xml.etree import ElementTree as ET

APP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(APP))
from ingest_mt5 import parse_csv_report, parse_xml_report, reconstruct_trades, build_analytics

payload=json.loads((APP/'data/backtests/tn-master-rebuild-v1-11-sample-mt5-report-5e4449.json').read_text(encoding='utf-8'))
tr=payload['trades']; orders=payload['orders']
FX=APP/'tests/fixtures'; FX.mkdir(parents=True,exist_ok=True)

# CSV report: Orders section + Deals section, matching MT5's two-section layout.
with (FX/'roundtrip_trades.csv').open('w',newline='',encoding='utf-8') as fh:
    w=csv.writer(fh)
    w.writerow(['Orders']); w.writerow(['open_time','ticket','symbol','type','volume','price','sl','tp','close_time','state','comment'])
    for o in orders:
        w.writerow([o.get('open_time') or '',o.get('ticket') or '',o.get('symbol') or '',o.get('type') or '',o.get('volume') or '',o.get('price') or '',o.get('sl') or '',o.get('tp') or '',o.get('close_time') or '',o.get('state') or '',o.get('comment') or ''])
    w.writerow([]); w.writerow(['Deals']); w.writerow(['time','deal','symbol','type','direction','volume','price','order','commission','swap','profit','balance','comment'])
    for t in tr:
        parts_open=str(t['open_deal']).split(',')
        # report has one in deal per trade in this dataset
        deal_in=parts_open[0]
        net=float(t['net_profit']); prev=round(float(t['balance_after'])-net,2)
        w.writerow([t['open_time'],deal_in,t['symbol'],t['side'],'in',t['volume'],t['open_price'],t['ticket'],t['commission'],0,0,prev,f"TN {t.get('model') or ''}".strip()])
        w.writerow([t['close_time'],t['close_deal'],t['symbol'],'sell' if t['side']=='buy' else 'buy','out',t['volume'],t['close_price'],900000+int(t['seq']),0,t['swap'],t['profit'],t['balance_after'],t['comment']])

# XML report with explicit position_id (supports hedging/netting aggregation).
root=ET.Element('report',{'strategy':'TN_Master_Rebuild_v1_11','symbol':'XAUUSD','timeframe':'M1','initial_deposit':'10000','currency':'USD','from_date':'2023-01-01','to_date':'2026-12-01'})
els=ET.SubElement(root,'orders')
for o in orders:
    ET.SubElement(els,'order',{k:(str(v) if v is not None else '') for k,v in {'ticket':o.get('ticket'),'open_time':o.get('open_time'),'symbol':o.get('symbol'),'type':o.get('type'),'volume':o.get('volume'),'price':o.get('price'),'sl':o.get('sl'),'tp':o.get('tp'),'state':o.get('state'),'comment':o.get('comment')}.items()})
eds=ET.SubElement(root,'deals')
for t in tr:
    pid=str(t['seq'])
    part=t['open_deal'].split(',')[0]
    ET.SubElement(eds,'deal',{'time':t['open_time'],'deal':part,'symbol':t['symbol'],'type':t['side'],'direction':'in','volume':str(t['volume']),'price':str(t['open_price']),'order':str(t['ticket']),'commission':str(t['commission']),'swap':'0','profit':'0','balance':str(round(float(t['balance_after'])-float(t['net_profit']),2)),'comment':f"TN {t.get('model') or ''}".strip(),'position_id':pid})
    ET.SubElement(eds,'deal',{'time':t['close_time'],'deal':t['close_deal'],'symbol':t['symbol'],'type':'sell' if t['side']=='buy' else 'buy','direction':'out','volume':str(t['volume']),'price':str(t['close_price']),'order':str(900000+int(t['seq'])),'commission':'0','swap':str(t['swap']),'profit':str(t['profit']),'balance':str(t['balance_after']),'comment':t['comment'],'position_id':pid})
ET.ElementTree(root).write(FX/'roundtrip_positionid.xml',encoding='utf-8',xml_declaration=True)

for name,parser in [('roundtrip_trades.csv',parse_csv_report),('roundtrip_positionid.xml',parse_xml_report)]:
    r=parser(FX/name); trades,diag=reconstruct_trades(r['deals_df'],r['orders_df'])
    net=sum(t['net_profit'] for t in trades)
    print(name,'orders',len(r['orders_df']),'deals',len(r['deals_df']),'trades',len(trades),'net',round(net,2),'method',diag['method'])
    assert len(trades)==len(tr) and abs(net-float(payload['analytics']['metrics']['net_profit']))<1.0
print('format round trips PASS')
