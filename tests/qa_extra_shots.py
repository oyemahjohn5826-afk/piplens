"""Extra visual QA: scroll to lower sections and capture full-page screenshots."""
from pathlib import Path
from playwright.sync_api import sync_playwright
APP=Path(__file__).resolve().parents[1]; OUT=APP/'screenshots'
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True,args=['--disable-gpu'])
    pg=b.new_page(viewport={'width':1600,'height':1100})
    pg.goto('http://127.0.0.1:5173/?tab=risk',wait_until='networkidle'); pg.wait_for_timeout(2500)
    pg.get_by_text('Monte Carlo — trade-order reshuffle').scroll_into_view_if_needed(); pg.wait_for_timeout(700)
    pg.screenshot(path=str(OUT/'qa_risk_montecarlo.png'))
    pg.goto('http://127.0.0.1:5173/?tab=overview',wait_until='networkidle'); pg.wait_for_timeout(1000)
    pg.get_by_text('Closed trades ledger').scroll_into_view_if_needed(); pg.wait_for_timeout(500)
    pg.screenshot(path=str(OUT/'qa_ledger.png'))
    pg.goto('http://127.0.0.1:5173/?tab=analysis',wait_until='networkidle'); pg.wait_for_timeout(1200)
    pg.screenshot(path=str(OUT/'qa_analysis_full.png'),full_page=True)
    pg.goto('http://127.0.0.1:5173/?tab=widgets',wait_until='networkidle'); pg.wait_for_timeout(700)
    pg.screenshot(path=str(OUT/'qa_widgets_full.png'),full_page=True)
    b.close()
    print('extra screenshots done')
