from playwright.sync_api import sync_playwright
import re,time
errs=[]
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True,args=['--disable-gpu']); pg=b.new_page(viewport={'width':1600,'height':1100}); pg.set_default_timeout(30000)
 pg.on('pageerror',lambda e: errs.append(str(e)))
 pg.goto('http://127.0.0.1:5173/?run=tn-master-rebuild-v1-11-sample-mt5-report-5e4449&tab=stats',wait_until='domcontentloaded'); pg.wait_for_selector('button.subtab'); pg.wait_for_timeout(1400); pg.locator('button.subtab').filter(has_text=re.compile('^Charts$')).click(); pg.wait_for_timeout(700)
 aside=pg.locator('aside'); gt=aside.locator('button.text-left.text-\\[10\\.5px\\]'); print('groups',gt.count(),flush=True); tested=0; unavailable=0
 for gi in range(gt.count()):
  title=gt.nth(gi).inner_text(); title=re.sub(r'\s*\(\d+\)$','',title).strip(); gt.nth(gi).click(); pg.wait_for_timeout(250); ob=aside.locator('button.text-\\[10px\\]'); n=ob.count(); print('GROUP',gi,title,n,flush=True)
  assert n>=1,(title,n)
  for oi in range(n):
   label=ob.nth(oi).inner_text(); ob.nth(oi).click(); pg.wait_for_timeout(130); body=pg.locator('body').inner_text(); bad='not been assigned' in body; unav='Requires tick-by-tick floating equity' in body
   if unav: unavailable+=1
   print(' ',oi,label,'UNAVAILABLE' if unav else 'ok',('FALLBACK' if bad else ''),flush=True); tested+=1
   assert not bad,(title,label); assert not errs,errs
 print('TOTAL',tested,'UNAVAILABLE',unavailable,'ERRS',errs,flush=True); b.close()
