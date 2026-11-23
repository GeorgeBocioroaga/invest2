from playwright.sync_api import sync_playwright
out = "design-demos/polish/app/round-4"
with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    ctx.add_cookies([{"name": "lang", "value": "ro", "url": "http://127.0.0.1:8000"}])
    pg = ctx.new_page()
    pg.goto("http://127.0.0.1:8000/analiza/NVDA", wait_until="networkidle"); pg.wait_for_timeout(1500)
    el = pg.query_selector(".an-changes")
    if el:
        el.evaluate("e => e.open = true"); el.scroll_into_view_if_needed(); pg.wait_for_timeout(300)
        el.screenshot(path=f"{out}/d-changes.png")
    pg.goto("http://127.0.0.1:8000/ticker/MU", wait_until="networkidle"); pg.wait_for_timeout(1500)
    pg.screenshot(path=f"{out}/d-ticker.png", clip={"x": 216, "y": 230, "width": 1224, "height": 140})
    m = b.new_context(viewport={"width": 390, "height": 844})
    m.add_cookies([{"name": "lang", "value": "ro", "url": "http://127.0.0.1:8000"}])
    mp = m.new_page()
    mp.goto("http://127.0.0.1:8000/?s=NVDA", wait_until="networkidle"); mp.click(".item[data-s='NVDA']"); mp.wait_for_timeout(2000)
    mp.screenshot(path=f"{out}/m-open.png")
    b.close()
print("ok")
