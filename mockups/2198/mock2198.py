"""Stage 4 mock-up of #2198's study: the diesel sheet card in the panel's Console view, every
state, 320/400/480, light and dark, through tools/panel_harness.py.
Usage: python mock2198.py <worktree> <out> [state ...]"""
import sys
from pathlib import Path

WT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
sys.path.insert(0, str(WT / "tools"))
import panel_harness  # noqa: E402

assert panel_harness.ROOT == WT, panel_harness.ROOT
assert 'id="ds-sheet"' in (WT / "extension" / "app.html").read_text(encoding="utf-8")

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

TSV = ("https://docs.google.com/spreadsheets/d/e/2PACX-1vQ3kR8sT0uW2xY4zA6bC8dE0fG2hI4jK6lM8"
       "nO0pQ2rS4tU6vW8xY0zA2bC4dE6/pub?gid=0&single=true&output=tsv")
OTHER_ACCOUNT = ("Switch to owner@example.com from the Account button to update it. "
                 "Creating a sheet here would put a second one in this account.")
PUBLISH = ("In the sheet, choose File › Share › Publish to web, pick T_DIESEL and "
           "Tab-separated values (.tsv), keep “Automatically republish when changes are made” "
           "ticked, press Publish, and paste the link it gives you here.")
RECREATED = ("This is a new sheet, so it has a new link. Publish it, paste the link here, "
             "then replace the old link in the SRC_Diesel row of the add-in's config sheet.")

FACTS = ("159", "26,318", "19 Dec, 09:02")
WRITTEN = dict(tone="positive", title="Sheet up to date",
               detail="Diesel prices checked 19 Dec, 10:02", facts=FACTS, update=True,
               sheet=True, link=TSV, result="Link checked 19 Dec, 10:02: it shows every row.",
               auto=True)

STATES = {
    "01-not-signed-in": dict(tone="neutral", title="Not signed in to Google",
                             detail="Sign in from the Account button", create="off",
                             signed_in=False),
    "02-reading-first-open": dict(tone="loading", title="Reading the diesel prices",
                                  detail="The first time only", create="off"),
    "03-engine-down": dict(tone="error", title="The engine is not running",
                           detail="Start it from Engines", create="off"),
    "04-engine-down-sheet-made": dict(WRITTEN, tone="error", title="The engine is not running",
                                      detail="Start it from Engines", update=False),
    "05-no-diesel-yet": dict(tone="neutral", title="No diesel prices collected yet",
                             detail="Run Global Petrol Prices from Run", create="off"),
    "06-not-created": dict(tone="neutral",
                           title="26,318 rows from 159 countries are ready",
                           detail="Newest change 5 Oct 2026", create="on"),
    "07-creating": dict(tone="loading", title="Creating the sheet",
                        detail="In your Google Drive", create="busy"),
    "08-writing": dict(WRITTEN, tone="loading", title="Writing the sheet",
                       detail="10,000 of 26,318 rows", update="busy", link=None,
                       note=None, facts=("159", "26,318", "Not yet")),
    "09-no-link-yet": dict(WRITTEN, link="", result="No link saved for the add-in.",
                           hint=PUBLISH),
    "10-written-auto-on": dict(WRITTEN),
    "11-written-auto-off": dict(WRITTEN, auto=False),
    "12-changes-to-write": dict(WRITTEN, tone="neutral", title="The sheet's rows changed",
                                detail="26,318 written, 26,325 now. The next hourly check "
                                       "writes them"),
    "12b-changes-auto-off": dict(WRITTEN, tone="neutral", title="The sheet's rows changed",
                                 detail="26,318 written, 26,325 now. Press Update now",
                                 auto=False),
    "13-google-429": dict(WRITTEN, tone="error", title="Google returned 429: rateLimitExceeded",
                          detail="The next hourly check tries again"),
    "14-google-403-permission": dict(WRITTEN, tone="error",
                                     title="Google returned 403: insufficientPermissions",
                                     detail="Sign in again from the Account button"),
    "15-background-failed": dict(WRITTEN, tone="error",
                                 title="The 03:00 automatic update failed",
                                 detail="The engine was not running. Press Update now"),
    "16-engine-refused": dict(WRITTEN, tone="error",
                              title="The engine answered 409: the country code 'XK' has no "
                                    "ISO 3166 alpha-3 key.",
                              detail="Nothing was written; the sheet keeps its last rows"),
    "17-in-trash": dict(tone="error", title="The sheet is in your Drive's trash",
                        detail="Restore it to keep its link", restore="on", facts=None),
    "18-not-found": dict(tone="error", title="Google cannot find the sheet",
                         detail="It was deleted, or ScrapeX's access to it was removed",
                         create="on"),
    "19-recreated": dict(WRITTEN, link="", result="No link saved for the add-in.",
                         hint=RECREATED),
    "20-other-account": dict(tone="error", title="Signed in as other@example.com",
                             detail="The sheet belongs to owner@example.com",
                             note=OTHER_ACCOUNT),
    "21-link-behind": dict(WRITTEN, result="Link checked 19 Dec, 10:02: Google has not "
                           "republished the rows written 19 Dec, 09:02 yet. The card checks "
                           "again in an hour."),
    "22-link-late": dict(WRITTEN, tone="error", title="The add-in's link needs attention",
                         detail="Sheet written 19 Dec, 09:02", bad=True,
                         result="Link checked 19 Dec, 10:02: the rows written 19 Dec, 09:02 "
                                "are still missing. In the sheet's Publish to web dialog, "
                                "check that “Automatically republish when changes are made” "
                                "is ticked."),
    "23-save-refused-header": dict(WRITTEN, link="https://docs.google.com/spreadsheets/d/e/"
                                   "2PACX-1vQ9other/pub?gid=0&single=true&output=tsv", bad=True,
                                   invalid=True,
                                   result="Its first row is not the diesel header "
                                          "(CountryKey…). Publish T_DIESEL as .tsv."),
    "24-no-answer": dict(WRITTEN, tone="loading", title="No answer yet",
                         detail="The card shows the result when it arrives", update="busy"),
    "25-draft-kept-across-a-redraw": dict(WRITTEN, tone="neutral",
                                          title="The sheet's rows changed",
                                          detail="26,318 written, 26,325 now. The next hourly "
                                                 "check writes them",
                                          link="https://docs.google.com/spreadsheets/d/e/2PACX-1vQ",
                                          result="\u00a0", focus="ds-sheet-tsv"),
    "26-late-answer-focus-on-update": dict(WRITTEN, focus="ds-sheet-update"),
}

APPLY = """(s) => {
  const $ = (id) => document.getElementById(id);
  const show = (id, on) => $(id).classList.toggle('hidden', !on);
  $('ds-sheet-state').dataset.tone = s.tone;
  $('ds-sheet-state-title').textContent = s.title;
  $('ds-sheet-state-detail').textContent = s.detail;
  show('ds-sheet-facts', !!s.facts);
  if (s.facts) { $('ds-sheet-countries').textContent = s.facts[0];
                 $('ds-sheet-rows').textContent = s.facts[1];
                 $('ds-sheet-written').textContent = s.facts[2]; }
  for (const [key, id, busy] of [['create', 'ds-sheet-create', 'Creating…'],
                                 ['restore', 'ds-sheet-restore', 'Restoring…']]) {
    show(id, !!s[key]);
    const b = $(id);
    b.disabled = s[key] === 'off';
    if (s[key] === 'busy') { b.setAttribute('aria-disabled', 'true'); b.textContent = busy; }
  }
  show('ds-sheet-update', s.update !== undefined && s.update !== null);
  const u = $('ds-sheet-update');
  u.disabled = s.update === false;
  if (s.update === 'busy') { u.setAttribute('aria-disabled', 'true');
                             u.querySelector('span').textContent = 'Updating…'; }
  show('ds-sheet-open', !!s.sheet);
  show('ds-sheet-link', s.link !== undefined && s.link !== null);
  if (s.link !== undefined && s.link !== null) $('ds-sheet-tsv').value = s.link;
  if (s.hint) $('ds-sheet-link-hint').textContent = s.hint;
  const r = $('ds-sheet-save-result');
  r.textContent = s.result || '\\u00a0';
  r.classList.toggle('err', !!s.bad);
  if (s.invalid) $('ds-sheet-tsv').setAttribute('aria-invalid', 'true');
  if (s.focus) $(s.focus).focus();
  show('ds-sheet-note', !!s.note);
  if (s.note) $('ds-sheet-note-text').textContent = s.note;
  const row = document.querySelector('#ds-sheet .fx-sheet-auto-row');
  row.classList.toggle('hidden', s.auto === undefined || s.auto === null);
  $('ds-sheet-auto').checked = !!s.auto;
}"""

WIDTHS = (320, 400, 480)


def open_console(browser, tmp, state, scheme, width, height=900, forced=False):
    stub = panel_harness.stub(engine_up=True,
                              signed_in=None if state.get("signed_in") is False
                              else {"email": "owner@example.com", "name": "Owner"})
    page_file = panel_harness.build_page(tmp, stub)
    page = browser.new_page(viewport={"width": width, "height": height},
                            color_scheme=scheme, timezone_id="Asia/Riyadh",
                            forced_colors="active" if forced else "none")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(page_file.as_uri())
    page.wait_for_timeout(600)
    page.click('nav.side-rail button[data-view="console"]')
    page.wait_for_timeout(500)
    page.evaluate(APPLY, state)
    return page, errors


def shoot(browser, name, state, scheme, tmp):
    shots = []
    for width in WIDTHS:
        page, errors = open_console(browser, tmp, state, scheme, width)
        page.evaluate("document.getElementById('ds-sheet').scrollIntoView({block:'start'})")
        page.wait_for_timeout(300)
        overflow = page.evaluate("() => { const c = document.getElementById('ds-sheet');"
                                 " return c.scrollWidth > c.clientWidth"
                                 " || document.documentElement.scrollWidth > innerWidth"
                                 " || document.documentElement.scrollHeight > innerHeight; }")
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
    for i in imgs:
        sheet.paste(i, (x, head))
        x += i.width + gap
    sheet.save(out)


#: Image 28: forced colours, in both schemes, the switch off and on, at rest and hovered
#: (#2204 round 3: the on switch turned to a theme colour under the pointer).
FORCED = (("10-written-auto-on", False), ("10-written-auto-on", True),
          ("11-written-auto-off", False), ("11-written-auto-off", True), ("22-link-late", False))


def forced_images(browser, tmp):
    for name, hover in FORCED:
        for scheme in ("light", "dark"):
            shots = []
            for width in WIDTHS:
                page, errors = open_console(browser, tmp, STATES[name], scheme, width, forced=True)
                page.evaluate("document.getElementById('ds-sheet').scrollIntoView({block:'start'})")
                if hover:
                    page.hover("#ds-sheet-auto", force=True)
                page.wait_for_timeout(300)
                if errors:
                    print(name, scheme, width, errors[:1])
                path = tmp / f"fc-{name}-{scheme}-{width}{'-hover' if hover else ''}.png"
                page.screenshot(path=str(path))
                shots.append(path)
                page.close()
            tag = f"{name}{'-hover' if hover else ''}"
            compose(shots, f"28-forced-colours {tag} · {scheme} · 320 / 400 / 480 px",
                    OUT / f"28-forced-colours-{tag}-{scheme}.png")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / "_tmp"
    tmp.mkdir(exist_ok=True)
    if sys.argv[3:] == ["forced"]:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            forced_images(browser, tmp)
            browser.close()
        return
    only = sys.argv[3:] or list(STATES)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for name in only:
            for scheme in ("light", "dark"):
                shots = shoot(browser, name, STATES[name], scheme, tmp)
                compose(shots, f"{name} · {scheme} · 320 / 400 / 480 px",
                        OUT / f"{name}-{scheme}.png")
        if not sys.argv[3:]:
            for scheme in ("light", "dark"):
                shots = []
                for width in WIDTHS:
                    page, _ = open_console(browser, tmp, WRITTEN, scheme, width, 320)
                    page.evaluate("document.querySelector('#ds-sheet .fx-sheet-auto-row')"
                                  ".scrollIntoView({block:'end'})")
                    page.wait_for_timeout(300)
                    box = page.evaluate("""() => { const r = document.getElementById('ds-sheet-auto')
                        .getBoundingClientRect(); return [r.top, r.bottom, innerHeight,
                        document.documentElement.scrollHeight]; }""")
                    print("height-320", scheme, width, "switch box, viewport, document", box)
                    path = tmp / f"h320-{scheme}-{width}.png"
                    page.screenshot(path=str(path))
                    shots.append(path)
                    page.close()
                compose(shots, f"27-height-320 · {scheme} · 320 / 400 / 480 px",
                        OUT / f"27-height-320-{scheme}.png")
            forced_images(browser, tmp)
        browser.close()


if __name__ == "__main__":
    main()
