"""Screenshots of the real app pages (console redesign), desktop 1440x900 and phone 390x844."""
import sys
from playwright.sync_api import sync_playwright
out = sys.argv[1]
pages = [("dashboard", "/"), ("dashboard-nvda", "/?s=NVDA"), ("analysis-nvda", "/analiza/NVDA"), ("ticker-mu", "/ticker/MU"),
         ("status", "/admin/status"), ("performance", "/performance"), ("watchlist", "/watchlist")]
with sync_playwright() as p:
    b = p.chromium.launch()
    for vw, vh, tag in ((1440, 900, "d"), (390, 844, "m")):
        ctx = b.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=1)
        ctx.add_cookies([{"name": "lang", "value": "ro", "url": "http://127.0.0.1:8000"}])
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        for name, path in pages:
            if tag == "m" and name not in ("dashboard", "dashboard-nvda", "analysis-nvda"):
                continue
            pg.goto("http://127.0.0.1:8000" + path, wait_until="networkidle")
            pg.wait_for_timeout(2500)
            pg.screenshot(path=f"{out}/{tag}-{name}.png")
        if tag == "m":
            pg.goto("http://127.0.0.1:8000/", wait_until="networkidle")
            pg.click(".item[data-s='NVDA']")
            pg.wait_for_timeout(2500)
            pg.screenshot(path=f"{out}/m-dashboard-open.png")
        print(tag, "errors:", errors)
        ctx.close()
    b.close()
