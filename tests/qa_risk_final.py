from playwright.sync_api import sync_playwright
import json
errs=[]
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True,args=['--disable-gpu']); pg=b.new_page(viewport={'width':1600,'height':1100}); pg.set_default_timeout(90000); pg.on('pageerror',lambda e:errs.append(str(e)))
 pg.goto('http://127.0.0.1:5173/?run=tn-master-rebuild-v1-11-sample-mt5-report-5e4449&tab=risk',wait_until='domcontentloaded'); pg.wait_for_selector('text=Risk of ruin — historical daily-return projection',timeout=60000); pg.wait_for_timeout(1500); t=pg.locator('body').inner_text().lower()
 for must in ['risk of ruin — historical daily-return projection','spread of historic returns','trade outcome versus duration','deepest valley','loss from outset','monte carlo','10% loss','100% loss','closed-trade marks']: assert must in t,must
 btns=pg.get_by_role('button',name='Weekly',exact=True); print('weekly buttons',btns.count(),flush=True); btns.evaluate('(el)=>el.click()'); pg.wait_for_timeout(1200); cls=btns.evaluate('(el)=>el.className'); print('weekly class after toggle',cls,flush=True); assert 'bg-[#123d62]' in cls,cls
 assert not errs,errs
 print('RISK_FINAL_PASS',json.dumps({'checks':'historical ruin 10%-100%, worst periods/equity proxy, daily/weekly return histogram, duration-vs-dollar/pips scatters, legacy Monte Carlo, Weekly toggle active','errors':errs}),flush=True)
 b.close()
