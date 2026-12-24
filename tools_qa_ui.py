from playwright.sync_api import sync_playwright
from pathlib import Path
import sys, time, json
APP=Path(r'C:\Users\HP\Documents\deepseek-harness\default-workspace\thai-ninja-master\fxblue-app')
OUT=APP/'screenshots'; OUT.mkdir(exist_ok=True)
url=sys.argv[1] if len(sys.argv)>1 else 'http://127.0.0.1:5173/?tab=overview'
shot=sys.argv[2] if len(sys.argv)>2 else 'overview.png'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe', headless=True, args=['--disable-gpu'])
    pg=b.new_page(viewport={'width':1600,'height':1100}, device_scale_factor=1)
    msgs=[]; errs=[]
    pg.on('console', lambda m: msgs.append((m.type,m.text[:1000])))
    pg.on('pageerror', lambda e: errs.append(str(e)[:2000]))
    try:
        pg.goto(url, wait_until='networkidle', timeout=30000)
    except Exception as e:
        print('goto err',e)
    pg.wait_for_timeout(2500)
    print('title',pg.title())
    print('body text len',len(pg.locator('body').inner_text()))
    print('body first',pg.locator('body').inner_text()[:1000].replace('\n',' | '))
    print('errors',errs)
    print('console',msgs[-20:])
    pg.screenshot(path=str(OUT/shot), full_page=False)
    print('shot',OUT/shot)
    b.close()
