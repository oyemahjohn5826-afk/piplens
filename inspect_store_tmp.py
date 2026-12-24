import json,glob
p=glob.glob(r'C:\Users\HP\Documents\deepseek-harness\default-workspace\thai-ninja-master\fxblue-app\data\backtests\*.json')[0]
d=json.load(open(p,encoding='utf-8'))
m=d['metadata']
print({k:m.get(k) for k in ['strategy','symbol','timeframe','broker_server','build','initial_deposit','currency','leverage','history_quality','bars','modeling_quality','from_date','to_date']})
print('summary',m.get('report_summary'))
print('m',{k:d['analytics']['metrics'].get(k) for k in ['recovery_factor','sharpe_ratio','max_equity_drawdown_abs','max_equity_drawdown_pct','sortino_ratio','calmar_ratio','long_info','short_info']})
