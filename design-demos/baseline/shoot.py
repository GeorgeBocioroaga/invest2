import sys
from playwright.sync_api import sync_playwright
pages = {"dashboard": "/", "ticker-mu": "/ticker/MU", "analysis-nvda": "/analiza/NVDA"}
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1440, "height": 900})
    for name, path in pages.items():
        pg.goto("http://127.0.0.1:8000" + path, wait_until="networkidle")
        pg.wait_for_timeout(1500)
        pg.screenshot(path=f"design-demos/baseline/{name}.png")
    b.close()
print("ok")
