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
                "it gives you in the add-in's config sheet. Update now checks again.")
NEW_LINK = ("This is a new sheet, so its link is new. Copy it and replace the old link "
            "in the add-in's config sheet.")
OTHER_ACCOUNT = ("Switch to owner@example.com from the Account button to update it. "
                 "Creating a sheet here would put a second one in this account.")

WRITTEN = dict(tone="positive", title="Up to date", detail="Checked 5 minutes ago",
               facts=("538 rows", "269 rows · 10 banks", "17 Dec, 09:02"), update=True,
               sheet=True, link=TSV, auto=True)

# Each: tone, title, detail, facts (None hides), create/restore (None hides, "on", "off",
# "busy"), update (None hides, True, False, "busy"), sheet, link, note, auto.
STATES = {
    "01-not-signed-in": dict(tone="neutral", title="Not signed in to Google",
                             detail="Sign in from the Account button", create="off",
                             signed_in=False),
    "02-signed-out-sheet-made": dict(WRITTEN, tone="neutral",
                                     title="Not signed in to Google",
                                     detail="Sign in to update the sheet", update=False,
                                     signed_in=False),
    "03-engine-down-no-sheet": dict(tone="error", title="The engine is not running",
                                    detail="Start it from Engines", create="off",
                                    engine_up=False),
    "04-engine-down-sheet-made": dict(WRITTEN, tone="error",
                                      title="The engine is not running",
                                      detail="Start it from Engines", update=False,
                                      engine_up=False),
    "05-no-rates-yet": dict(tone="neutral", title="No central-bank rates collected yet",
                            detail="Run the central-bank sources from Run", create="off"),
    "06-not-created": dict(tone="neutral", title="538 rows from 10 banks are ready",
                           detail="16–17 Dec 2026", create="on"),
    "07-creating": dict(tone="loading", title="Creating the sheet",
                        detail="In your Google Drive", create="busy"),
    "08-writing-more": dict(WRITTEN, tone="loading", title="Writing the history",
                            detail="20,000 of 24,210 rows", update="busy", link=None,
                            facts=("20,000 rows", "269 rows · 10 banks", "—")),
    "09-written-auto-on": dict(WRITTEN),
    "10-written-auto-off": dict(WRITTEN, detail="Checked 3 hours ago", auto=False),
    "11-updating": dict(WRITTEN, tone="loading", title="Updating the sheet",
                        detail="269 new rows", update="busy"),
    "12-google-429": dict(WRITTEN, tone="error", title="Google returned 429: quota exceeded",
                          detail="The next hourly check tries again"),
    "12b-google-429-auto-off": dict(WRITTEN, tone="error",
                                    title="Google returned 429: quota exceeded",
                                    detail="Press Update now in a few minutes", auto=False),
    "13-google-403": dict(WRITTEN, tone="error",
                          title="Google returned 403: userRateLimitExceeded",
                          detail="Press Update now in a few minutes"),
    "13b-google-403-permission": dict(WRITTEN, tone="error",
                                      title="Google returned 403: insufficientPermissions",
                                      detail="Sign in again from the Account button"),
    "14-background-failed": dict(WRITTEN, tone="error",
                                 title="The 03:00 automatic update failed",
                                 detail="The engine was not running. Press Update now"),
    "15-in-trash": dict(tone="error", title="The sheet is in your Drive's trash",
                        detail="Restore it to keep its link", restore="on",
                        facts=None, sheet=False, link=None, auto=None),
    "16-not-found": dict(tone="error", title="Google cannot find the sheet",
                         detail="It was deleted, or ScrapeX's access to it was removed",
                         create="on"),
    "17-recreated": dict(WRITTEN, note=NEW_LINK),
    "18-other-account": dict(tone="error", title="Signed in as other@example.com",
                             detail="The sheet belongs to owner@example.com",
                             note=OTHER_ACCOUNT),
    "19-publish-not-possible": dict(WRITTEN, link=None, note=PUBLISH_STEP),
    "20-copied": dict(WRITTEN, copy="Link copied."),
    "21-copy-refused": dict(WRITTEN, copy="Could not copy. Select the link and press Ctrl+C."),
}

APPLY = """(s) => {
  const $ = (id) => document.getElementById(id);
  const show = (id, on) => $(id).classList.toggle('hidden', !on);
  const st = $('fx-sheet-state');
  st.dataset.tone = s.tone;
  $('fx-sheet-state-title').textContent = s.title;
  $('fx-sheet-state-detail').textContent = s.detail;
  show('fx-sheet-facts', !!s.facts);
  if (s.facts) { $('fx-sheet-history').textContent = s.facts[0];
                 $('fx-sheet-latest').textContent = s.facts[1];
                 $('fx-sheet-written').textContent = s.facts[2]; }
  for (const [key, id, busy] of [['create', 'fx-sheet-create', 'Creating…'],
                                 ['restore', 'fx-sheet-restore', 'Restoring…']]) {
    show(id, !!s[key]);
    const b = $(id);
    b.disabled = s[key] === 'off';
    if (s[key] === 'busy') { b.setAttribute('aria-disabled', 'true'); b.textContent = busy; }
  }
  show('fx-sheet-update', s.update !== undefined && s.update !== null);
  const u = $('fx-sheet-update');
  u.disabled = s.update === false;
  if (s.update === 'busy') { u.setAttribute('aria-disabled', 'true');
                             u.querySelector('span').textContent = 'Updating…'; }
  show('fx-sheet-open', !!s.sheet);
  show('fx-sheet-link', !!s.link);
  if (s.link) $('fx-sheet-tsv').value = s.link;
  if (s.copy) { $('fx-sheet-copy-result').textContent = s.copy;
                if (s.copy === 'Link copied.')
                  $('fx-sheet-copy').querySelector('span').textContent = 'Copied'; }
  show('fx-sheet-publish-step', !!s.note);
  if (s.note) $('fx-sheet-publish-text').textContent = s.note;
  const row = document.querySelector('.fx-sheet-auto-row');
  row.classList.toggle('hidden', s.auto === undefined || s.auto === null);
  $('fx-sheet-auto').checked = s.auto !== false && !!s.auto;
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
            page.screenshot(path=str(OUT / f"22-height-320-{scheme}.png"))
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
