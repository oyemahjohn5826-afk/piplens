from pathlib import Path
import sqlite3, json
APP=Path(__file__).resolve().parents[1]
db=APP/'data/backtests.sqlite'
con=sqlite3.connect(db)
rows=con.execute("select id,payload from runs where id like 'watch-roundtrip%'").fetchall()
for rid,payload in rows:
    d=json.loads(payload); d['name']='CSV round-trip import — watcher test (1,101 trades)'
    con.execute('update runs set name=?,payload=? where id=?',(d['name'],json.dumps(d,ensure_ascii=False,default=str),rid))
    p=APP/'data/backtests'/f'{rid}.json'; p.write_text(json.dumps(d,ensure_ascii=False,default=str),encoding='utf-8')
    print('renamed',rid)
con.commit(); con.close()
