from playwright.sync_api import sync_playwright
import re
with sync_playwright() as p:
 b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True,args=['--disable-gpu']); pg=b.new_page(viewport={'width':1600,'height':1100}); pg.set_default_timeout(30000)
 pg.goto('http://127.0.0.1:5173/?run=tn-master-rebuild-v1-11-sample-mt5-report-5e4449&tab=stats',wait_until='domcontentloaded'); pg.wait_for_selector('button.subtab'); pg.wait_for_timeout(1600)
 print('initial tag',pg.locator('.tag-chip').first.inner_text(),flush=True)
 pg.get_by_label('Filter side').select_option('buy'); pg.wait_for_timeout(1000); t=pg.locator('body').inner_text(); print('buy chips',[pg.locator('.tag-chip').nth(i).inner_text() for i in range(pg.locator('.tag-chip').count())],flush=True)
 pg.get_by_label('Filter symbols').fill('NOSUCHPAIR'); pg.wait_for_timeout(700); t=pg.locator('body').inner_text(); print('none chips',[pg.locator('.tag-chip').nth(i).inner_text() for i in range(pg.locator('.tag-chip').count())],flush=True)
 def sub(n): pg.locator('button.subtab').filter(has_text=re.compile('^'+re.escape(n)+'$')).click(); pg.wait_for_timeout(700)
 sub('Symbol'); print('symbol zero?', 'No rows match' in pg.locator('body').inner_text(),flush=True); sub('Charts'); t=pg.locator('body').inner_text(); print('chart noobs', 'No observations' in t, t[:150].replace('\n','|'),flush=True); pg.get_by_role('button',name='Clear filter',exact=True).click(); pg.wait_for_timeout(900); print('cleared chips',[pg.locator('.tag-chip').nth(i).inner_text() for i in range(pg.locator('.tag-chip').count())],flush=True)
 b.close()
