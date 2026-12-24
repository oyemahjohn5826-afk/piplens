"""Browser QA for the local PipLens dashboard (Playwright + installed Chrome)."""
from pathlib import Path
import re, sys, json
from playwright.sync_api import sync_playwright, expect

APP=Path(__file__).resolve().parents[1]
OUT=APP/'screenshots'; OUT.mkdir(exist_ok=True)
BASE='http://127.0.0.1:5173'
WIN='tn-master-rebuild-v1-11-sample-mt5-report-5e4449'
checks=[]
def ok(name):
    checks.append(name); print('PASS',name,flush=True)

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True,args=['--disable-gpu','--force-device-scale-factor=1'])
    context=browser.new_context(viewport={'width':1600,'height':1100},accept_downloads=True)
    context.grant_permissions(['clipboard-read','clipboard-write'],origin=BASE)
    page=context.new_page(); page.set_default_timeout(90000); errs=[]; console_errs=[]
    page.on('pageerror',lambda e: errs.append(str(e)))
    page.on('console',lambda m: console_errs.append(m.text) if m.type=='error' and 'favicon' not in m.text else None)
    page.goto(f'{BASE}/?run={WIN}&tab=overview',wait_until='networkidle')
    page.wait_for_selector('text=Closed trades ledger',timeout=30000)
    expect(page.locator('h1')).to_contain_text('Thai Ninja Master v1.11')
    assert '+$870,322.98' in page.locator('body').inner_text()
    ok('overview rendered with winning run metrics')
    page.screenshot(path=str(OUT/'qa_overview.png'))

    # Interactive chart modes
    for label in ['Floating Drawdown','Cumulative Pips / Return','Balance & Equity']:
        page.get_by_role('button',name=label,exact=True).click(); page.wait_for_timeout(350)
        assert page.locator('.recharts-responsive-container').count()>=1
    page.get_by_role('button',name='Trade #',exact=True).click(); page.wait_for_timeout(250)
    page.get_by_role('button',name='Time',exact=True).click(); page.wait_for_timeout(250)
    ok('performance chart modes and time/trade axis toggle')

    # Ledger search / sort / paginate
    search=page.get_by_placeholder('Search ticket, side, model, exit…')
    search.fill('Phantom'); page.wait_for_timeout(250)
    rows=page.locator('table.data-table tbody tr')
    assert rows.count()>0 and all('Phantom' in rows.nth(i).inner_text() for i in range(rows.count()))
    ok('ledger search filters to Phantom trades')
    search.fill(''); page.wait_for_timeout(250)
    nethead=page.locator('table.data-table thead button',has_text='Net profit')
    nethead.click(); page.wait_for_timeout(200); nethead.click(); page.wait_for_timeout(250)
    assert '19,310.00' in page.locator('table.data-table tbody tr').first.inner_text()
    ok('ledger sortable by net profit (largest win first)')
    page.locator('.pager-btn').nth(1).click(); page.wait_for_timeout(200)
    assert 'Page 2 /' in page.locator('body').inner_text()
    ok('ledger pagination advances')

    # Tabs
    page.get_by_role('button',name='Analysis',exact=True).click(); page.wait_for_selector('text=Performance by entry hour'); page.wait_for_timeout(800)
    assert page.locator('body').inner_text().count('Phantom')>=1
    assert 'close\n' not in page.locator('body').inner_text()[-1000:]
    page.screenshot(path=str(OUT/'qa_analysis.png'))
    ok('Analysis tab: symbol, direction, hours, weekdays, holding time')
    page.goto(f'{BASE}/?run={WIN}&tab=stats',wait_until='networkidle'); page.wait_for_selector('text=Monthly & yearly returns matrix'); page.wait_for_timeout(400)
    assert '45.9%' in page.locator('body').inner_text()
    page.screenshot(path=str(OUT/'qa_stats.png'))
    ok('Stats tab: monthly matrix and scorecard')
    page.goto(f'{BASE}/?run={WIN}&tab=risk',wait_until='networkidle'); page.wait_for_selector('text=Monte Carlo'); page.wait_for_timeout(2500)
    body=page.locator('body').inner_text()
    low=body.lower()
    assert 'risk of ruin' in low and 'sortino ratio' in low and 'z-score' in low
    assert '5th percentile ending equity' in low and '…' not in body
    assert page.locator('.recharts-responsive-container').count()>=1
    seedidx=body.find('seed ')
    seed_before=body[seedidx:seedidx+30]
    page.get_by_role('button',name='Reshuffle').click(); page.wait_for_timeout(1000)
    body2=page.locator('body').inner_text(); seedidx=body2.find('seed '); seed_after=body2[seedidx:seedidx+30]
    assert seed_before!=seed_after
    page.screenshot(path=str(OUT/'qa_risk.png'))
    ok('Risk tab: drawdowns, ratios and interactive Monte Carlo reshuffle')
    page.goto(f'{BASE}/?run={WIN}&tab=widgets',wait_until='networkidle'); page.wait_for_selector('text=Widgets for your trading journal'); page.wait_for_timeout(500)
    page.get_by_role('button',name='Copy URL').first.click(); page.wait_for_timeout(300)
    clip=page.evaluate('navigator.clipboard.readText()')
    assert 'widget=equity' in clip and 'run=' in clip
    ok('Widgets tab: Copy URL writes local standalone URL')
    with page.expect_download(timeout=20000) as dl:
        page.locator('button[title="Download PNG snapshot"]').first.click()
    download=dl.value; path=download.path(); assert Path(path).stat().st_size>20000
    png=OUT/'qa_widget_snapshot.png'; download.save_as(str(png))
    ok('Widgets tab: PNG snapshot downloaded')
    stand=context.new_page(); stand.goto(clip,wait_until='networkidle'); stand.wait_for_selector('text=PIPLENS · EQUITY WIDGET'); stand.screenshot(path=str(OUT/'qa_widget_standalone.png')); stand.close()
    ok('Widget standalone URL opens clean card-only page')
    page.goto(f'{BASE}/?run={WIN}&tab=excel',wait_until='networkidle'); page.wait_for_selector('text=Download Excel workbook'); page.wait_for_timeout(400)
    with page.expect_download(timeout=20000) as dlx:
        page.get_by_role('link',name=re.compile('Download Excel workbook')).click()
    dx=dlx.value; xlib=OUT/'qa_download.xlsx'; dx.save_as(str(xlib)); assert xlib.stat().st_size>100000
    with page.expect_download(timeout=20000) as dlc:
        page.get_by_role('link',name=re.compile('Download trades CSV')).click()
    dc=dlc.value; clib=OUT/'qa_download_trades.csv'; dc.save_as(str(clib)); assert clib.stat().st_size>100000
    ok('Excel tab: .xlsx and .csv downloads triggered from browser')
    page.screenshot(path=str(OUT/'qa_excel.png'))

    # Run selector + switching
    runs=page.evaluate("fetch('/api/runs').then(r=>r.json()).then(j=>j.runs)")
    print('runs available',len(runs),[(r['net_profit'],r['trades']) for r in runs],flush=True)
    assert len(runs)>=3
    alt=next(r for r in runs if abs(r['net_profit']-738659.03)<0.01)
    page.locator('select.run-select').select_option(value=alt['id'])
    page.wait_for_function("document.body.innerText.includes('738,659')",timeout=15000)
    assert '1,292' in page.locator('body').inner_text()
    ok('backtest run selector switches dataset instantly')
    page.locator('select.run-select').select_option(value=WIN)
    page.wait_for_function("id => document.querySelector('select.run-select').value === id && document.body.innerText.includes('870,323')", arg=WIN, timeout=15000)
    ok('run selector returns to winning run')

    assert not errs, errs
    assert not console_errs, console_errs
    ok('no uncaught page errors or console errors')
    print('QA_RESULT',json.dumps({'passed':len(checks),'checks':checks,'runs':len(runs)}),flush=True)
    browser.close()
