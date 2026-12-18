"""Card-only pictures of the #2186 mock-up, for the owner's decision page.

python cards.py <worktree> <out-dir> <tag>
Imports the worktree's own panel_harness and the worktree's mockups/2186/mock2186.py
(STATES, APPLY, WRITTEN), renders #fx-sheet alone at 400 px (and the written state at 320
and 480), device scale 2, light and dark, and writes measures.json: per state and theme,
the status title's colour, its background, and their contrast ratio, read from the page.
"""
import importlib.util
import json
import sys
from pathlib import Path

WT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
TAG = sys.argv[3]
sys.path.insert(0, str(WT / "tools"))
import panel_harness  # noqa: E402

assert panel_harness.ROOT == WT, panel_harness.ROOT
spec = importlib.util.spec_from_file_location("mock", WT / "mockups/2186/mock2186.py")
mock = importlib.util.module_from_spec(spec)
sys.argv = [sys.argv[0], str(WT), str(OUT)]  # mock reads argv at import
spec.loader.exec_module(mock)

from playwright.sync_api import sync_playwright  # noqa: E402

MEASURE = """() => {
  const lum = (c) => { const [r,g,b] = c.match(/\\d+(\\.\\d+)?/g).slice(0,3).map(Number)
      .map(v => { v /= 255; return v <= 0.03928 ? v/12.92 : ((v+0.055)/1.055) ** 2.4; });
      return 0.2126*r + 0.7152*g + 0.0722*b; };
  const t = document.getElementById('fx-sheet-state-title');
  const fg = getComputedStyle(t).color;
  let el = t, bg = 'rgba(0, 0, 0, 0)';
  while (el && /rgba\\(0, 0, 0, 0\\)|transparent/.test(bg)) { bg = getComputedStyle(el).backgroundColor; el = el.parentElement; }
  const [a, b] = [lum(fg), lum(bg)].sort((x, y) => y - x);
  return {fg, bg, ratio: Math.round(((a + 0.05) / (b + 0.05)) * 100) / 100};
}"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / "_tmp"
    tmp.mkdir(exist_ok=True)
    measures = {}
    plan = [(name, 400) for name in mock.STATES] + [("__written", 320), ("__written", 480)]
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        pages = {}
        for signed in (True, False):
            for up in (True, False):
                stub = panel_harness.stub(engine_up=up, signed_in={"email": "owner@example.com"}
                                          if signed else None)
                pages[(signed, up)] = panel_harness.build_page(tmp, stub,
                                                               name=f"p{int(signed)}{int(up)}.html")
        for name, width in plan:
            state = mock.WRITTEN if name == "__written" else mock.STATES[name]
            key = (state.get("signed_in") is not False, state.get("engine_up", True))
            for scheme in ("light", "dark"):
                page = browser.new_page(viewport={"width": width, "height": 1400},
                                        device_scale_factor=2, color_scheme=scheme,
                                        timezone_id="Asia/Riyadh")
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(pages[key].as_uri())
                page.wait_for_timeout(500)
                page.click('nav.side-rail button[data-view="finance"]')
                page.wait_for_timeout(400)
                page.evaluate(mock.APPLY, state)
                page.add_style_tag(content="*{transition:none!important;animation:none!important}")
                page.wait_for_timeout(150)
                assert not errors, (name, errors)
                label = name if name != "__written" else f"written-{width}"
                page.locator("#fx-sheet").screenshot(path=str(OUT / f"{TAG}-{label}-{scheme}.png"))
                measures[f"{label}|{scheme}"] = page.evaluate(MEASURE)
                page.close()
        browser.close()
    (OUT / f"{TAG}-measures.json").write_text(json.dumps(measures, indent=1), encoding="utf-8")
    print(len(measures), "pictures")


if __name__ == "__main__":
    main()
