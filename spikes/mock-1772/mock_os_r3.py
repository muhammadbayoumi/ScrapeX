"""#1772 E4b/E4c, round 3: an ILLUSTRATION (Chrome and Windows draw these). python mock_os_r3.py <worktree> <out>"""
import base64, pathlib, sys
WT = pathlib.Path(sys.argv[1]); OUT = pathlib.Path(sys.argv[2]).resolve()
icon = base64.b64encode((WT / "extension/icons/x-mark-original-32.png").read_bytes()).decode()
from playwright.sync_api import sync_playwright
OPTIONS = [("A · one fill, not a Supabase value (departure)", "#b45309", "#ffffff", "4.51:1 on light, 3.21:1 on dark, digit 5.02:1 (WCAG 1.4.3)"),
           ("B · Supabase --amber on both (fails on light)", "#ca8a10", "#080503", "2.64:1 on light (below 3:1), 5.48:1 on dark, digit 6.92:1")]
def bar(fill, digit, toolbar, omni):
    return f'''<div style="background:{toolbar};border-radius:8px;padding:8px 12px;display:flex;gap:14px;align-items:center;width:300px;margin:4px 0">
      <div style="flex:1;background:{omni};border-radius:16px;height:28px"></div>
      <div style="position:relative;width:24px;height:24px"><img style="width:24px;height:24px" src="data:image/png;base64,{icon}">
      <span style="position:absolute;right:-8px;bottom:-6px;background:{fill};color:{digit};font:700 10px system-ui;border-radius:4px;padding:0 4px;line-height:14px">1</span></div></div>'''
rows = "".join(f"<h4 style='margin:14px 0 2px'>{n}</h4>{bar(f,d,'#f1f3f4','#fff')}{bar(f,d,'#202124','#303134')}<p style='margin:2px 0;font-size:12px'>{w}</p>" for n,f,d,w in OPTIONS)
html = OUT / "_os_r3.html"
html.write_text(f"""<!doctype html><meta charset=utf-8><body style="margin:0;padding:16px;background:#e8e8e8;font:13px system-ui;width:460px">
<h3 style="margin:0">E4b · the toolbar badge: two options, on Chrome's light and dark toolbars (illustration)</h3>{rows}
<p style="font-size:12px">The service worker cannot read Chrome's toolbar theme, so one fill must hold on both. No single Supabase value clears 3:1 on both toolbars. Rule: no badge at 0, one per stopped crawl not yet seen, "99+" past 99.</p>
<h3 style="margin:14px 0 4px">E4c · the system notification (illustration)</h3>
<div style="background:#fff;border-radius:8px;box-shadow:0 8px 24px rgba(0,0,0,.35);padding:14px 16px;width:364px">
<div style="font-size:12px;color:#5f6368;margin-bottom:10px">Google Chrome · ScrapeX</div><b>A crawl stopped</b>
<div style="color:#5f6368;margin-top:4px">The crawl of elburoj.com stopped: 5 refusals in a row, last HTTP 429. 212 pages kept; Jobs has Continue.</div>
<div style="display:flex;gap:8px;margin-top:12px"><span style="flex:1;text-align:center;background:#f0f0f0;border-radius:4px;padding:6px 0">Show in Jobs</span><span style="flex:1;text-align:center;background:#f0f0f0;border-radius:4px;padding:6px 0">Dismiss</span></div></div>""", encoding="utf-8")
with sync_playwright() as pw:
    b = pw.chromium.launch(); pg = b.new_page(viewport={"width": 500, "height": 600}); pg.goto(html.as_uri())
    pg.wait_for_timeout(150); pg.screenshot(path=str(OUT / "p4-badge-options-and-notification.png"), full_page=True); b.close()
print("ok")
