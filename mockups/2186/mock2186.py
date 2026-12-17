"""Stage 4 mock-up of study #2186: the exchange-rate sheet card, every state, 320/400/480,
light and dark, through tools/panel_harness.py. Usage: python mock2186.py <worktree> <out>"""
import json
import sys
from pathlib import Path

WT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
sys.path.insert(0, str(WT / "tools"))
import panel_harness  # noqa: E402

assert panel_harness.ROOT == WT, panel_harness.ROOT
assert 'id="fx-sheet"' in (WT / "extension" / "app.html").read_text(encoding="utf-8")

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

TSV = ("https://docs.google.com/spreadsheets/d/1kQ3vR8sT0uW2xY4zA6bC8dE0fG2hI4jK6lM8nO0pQ2r"
       "/pub?gid=0&single=true&output=tsv")
PUBLISH_STEP = ("Google did not publish the sheet, so the add-in cannot read it yet. "
                "Open the sheet, choose File › Share › Publish to web, pick "
                "T_EXCHANGE_RATES and Tab-separated values (.tsv), and paste the link "
                "it gives you in the add-in's config sheet.")

WRITTEN = dict(tone="positive", title="Up to date", detail="Written 12 minutes ago",
               facts=("538 rows", "269 rows", "10"), update=True, sheet=True, link=TSV,
               auto=True)

# marker -> state. Each: tone, title, detail, facts (None hides), create (None hides,
# "on", "off", "busy"), update (None hides, True, False), sheet link, tsv, publish note,
# auto switch (None hides).
STATES = {
    "01-not-signed-in": dict(tone="neutral", title="Not signed in to Google",
                             detail="Sign in from the Account button", create="off",
                             signed_in=False),
    "02-engine-down": dict(WRITTEN, tone="error", title="The engine is not running",
                           detail="Start it from Engines", update=False, engine_up=False),
    "03-no-rates-yet": dict(tone="neutral", title="No central-bank rates collected yet",
                            detail="Run the central-bank sources from Run", create="off"),
    "04-not-created": dict(tone="neutral", title="538 rates from 10 banks are ready",
                           detail="16–17 Dec 2026", create="on"),
    "05-creating": dict(tone="loading", title="Creating the sheet in your Drive",
                        detail="Please wait", create="busy"),
    "06-writing-more": dict(WRITTEN, tone="loading",
                            title="Writing the history: 20,000 of 24,210 rows",
                            detail="Please wait", facts=("20,000 rows", "269 rows", "10"),
                            update="busy", link=None),
    "07-written-auto-on": dict(WRITTEN),
    "08-written-auto-off": dict(WRITTEN, auto=False),
    "09-google-refused": dict(WRITTEN, tone="error",
                              title="Google refused the write (429): Quota exceeded. "
                                    "Try again in a minute.",
                              detail="Written 2 hours ago"),
    "10-sheet-deleted": dict(tone="error", title="The sheet is no longer in your Drive",
                             detail="Create it again to go on", create="on"),
    "11-publish-not-possible": dict(WRITTEN, link=None, publish=PUBLISH_STEP),
    "12-copied": dict(WRITTEN, copied=True),
}

APPLY = """(s) => {
  const $ = (id) => document.getElementById(id);
  const show = (id, on) => $(id).classList.toggle('hidden', !on);
  const st = $('fx-sheet-state');
  st.dataset.tone = s.tone; st.setAttribute('aria-busy', String(s.tone === 'loading'));
  $('fx-sheet-state-title').textContent = s.title;
  $('fx-sheet-state-detail').textContent = s.detail;
  show('fx-sheet-facts', !!s.facts);
  if (s.facts) { $('fx-sheet-history').textContent = s.facts[0];
                 $('fx-sheet-latest').textContent = s.facts[1];
                 $('fx-sheet-banks').textContent = s.facts[2]; }
  show('fx-sheet-create', !!s.create);
  const c = $('fx-sheet-create');
  c.disabled = s.create === 'off';
  if (s.create === 'busy') { c.setAttribute('aria-disabled', 'true'); c.textContent = 'Creating…'; }
  show('fx-sheet-update', s.update !== undefined && s.update !== null);
  const u = $('fx-sheet-update');
  u.disabled = s.update === false;
  if (s.update === 'busy') { u.setAttribute('aria-disabled', 'true');
                             u.querySelector('span').textContent = 'Writing…'; }
  show('fx-sheet-open', !!s.sheet);
  show('fx-sheet-link', !!s.link);
  if (s.link) $('fx-sheet-tsv').value = s.link;
  if (s.copied) { $('fx-sheet-copy').querySelector('span').textContent = 'Copied';
                  $('fx-sheet-link-hint').textContent = "Copied. Paste it in the add-in's config sheet."; }
  show('fx-sheet-publish-step', !!s.publish);
  if (s.publish) $('fx-sheet-publish-text').textContent = s.publish;
  const row = document.querySelector('.fx-sheet-auto-row');
  row.classList.toggle('hidden', s.auto === undefined || s.auto === null);
  $('fx-sheet-auto').checked = !!s.auto;
}"""

WIDTHS = (320, 400, 480)


def shoot(pw, browser, name, state, scheme, tmp):
    stub = panel_harness.stub(engine_up=state.get("engine_up", True),
                              signed_in=None if state.get("signed_in") is False
                              else {"email": "owner@example.com", "name": "Owner"})
    page_file = panel_harness.build_page(tmp, stub)
    shots = []
    for width in WIDTHS:
        page = browser.new_page(viewport={"width": width, "height": 900},
                                color_scheme=scheme, timezone_id="Asia/Riyadh")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(page_file.as_uri())
        page.wait_for_timeout(600)
        page.click('nav.side-rail button[data-view="finance"]')
        page.wait_for_timeout(500)
        page.evaluate(APPLY, state)
        page.evaluate("document.getElementById('fx-sheet').scrollIntoView({block:'end'})")
        page.wait_for_timeout(300)
        overflow = page.evaluate("() => document.getElementById('fx-sheet').scrollWidth"
                                 " > document.getElementById('fx-sheet').clientWidth")
        if overflow or errors:
            print(name, scheme, width, "OVERFLOW" if overflow else "", errors[:1])
        path = tmp / f"{name}-{scheme}-{width}.png"
        page.screenshot(path=str(path))
        shots.append(path)
        page.close()
    return shots


def compose(shots, label, out):
    imgs = [Image.open(p) for p in shots]
    gap, head = 24, 36
    w = sum(i.width for i in imgs) + gap * (len(imgs) + 1)
    h = max(i.height for i in imgs) + head + gap
    sheet = Image.new("RGB", (w, h), (235, 235, 235))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("arial.ttf", 18)
    except OSError:
        font = ImageFont.load_default()
    d.text((gap, 8), label, fill=(20, 20, 20), font=font)
    x = gap
    for i, width in zip(imgs, WIDTHS):
        d.text((x, head - 4 + 0), f"{width} px", fill=(80, 80, 80), font=font) if False else None
        sheet.paste(i, (x, head))
        x += i.width + gap
    sheet.save(out)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / "_tmp"
    tmp.mkdir(exist_ok=True)
    only = sys.argv[3:] or list(STATES)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for name in only:
            for scheme in ("light", "dark"):
                shots = shoot(pw, browser, name, STATES[name], scheme, tmp)
                compose(shots, f"{name} · {scheme} · 320 / 400 / 480 px",
                        OUT / f"{name}-{scheme}.png")
        # The shortest height: the written card at 400 x 320, scrolled to its last element.
        for scheme in ("light", "dark"):
            stub = panel_harness.stub(signed_in={"email": "owner@example.com"})
            page_file = panel_harness.build_page(tmp, stub)
            page = browser.new_page(viewport={"width": 400, "height": 320},
                                    color_scheme=scheme, timezone_id="Asia/Riyadh")
            page.goto(page_file.as_uri())
            page.wait_for_timeout(600)
            page.click('nav.side-rail button[data-view="finance"]')
            page.wait_for_timeout(500)
            page.evaluate(APPLY, WRITTEN)
            page.evaluate("document.querySelector('.fx-sheet-auto-row')"
                          ".scrollIntoView({block:'end'})")
            page.wait_for_timeout(300)
            box = page.evaluate("""() => { const r = document.getElementById('fx-sheet-auto')
                .getBoundingClientRect(); return [r.top, r.bottom, innerHeight]; }""")
            print("height-320", scheme, "switch box", box)
            page.screenshot(path=str(OUT / f"13-height-320-{scheme}.png"))
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
