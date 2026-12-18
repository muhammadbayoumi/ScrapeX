import importlib.util, sys
from pathlib import Path
WT = Path(sys.argv[1]).resolve(); OUT = Path(sys.argv[2])
sys.path.insert(0, str(WT / "tools")); import panel_harness
spec = importlib.util.spec_from_file_location("mock", WT / "mockups/2186/mock2186.py")
mock = importlib.util.module_from_spec(spec); sys.argv = [sys.argv[0], str(WT), str(OUT)]; spec.loader.exec_module(mock)
from playwright.sync_api import sync_playwright
from PIL import Image
with sync_playwright() as pw:
    b = pw.chromium.launch()
    pf = panel_harness.build_page(OUT / "_tmp", panel_harness.stub(signed_in={"email": "owner@example.com"}))
    for scheme in ("light", "dark"):
        p = b.new_page(viewport={"width": 400, "height": 760}, device_scale_factor=2, color_scheme=scheme, timezone_id="Asia/Riyadh")
        p.goto(pf.as_uri()); p.wait_for_timeout(500)
        p.click('nav.side-rail button[data-view="finance"]'); p.wait_for_timeout(500)
        p.evaluate(mock.APPLY, mock.WRITTEN)
        p.add_style_tag(content="*{transition:none!important;animation:none!important}")
        p.wait_for_timeout(200)
        p.screenshot(path=str(OUT / f"place-top-{scheme}.png"))
        p.evaluate("document.getElementById('fx-sheet').scrollIntoView({block:'end'})"); p.wait_for_timeout(300)
        p.screenshot(path=str(OUT / f"place-bottom-{scheme}.png"))
        p.close()
    b.close()
for f in OUT.glob("place-*.png"):
    Image.open(f).save(OUT.parent / "site" / "img" / (f.stem + ".webp"), "WEBP", quality=88, method=6)
print("ok")
