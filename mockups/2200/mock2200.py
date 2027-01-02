"""Stage 4 mock-up of #2200's study: the diesel sheet card in the panel's Console view, every
state, 320/400/480, light and dark, through tools/panel_harness.py.
Usage: python mock2200.py <worktree> <out> [state ...]"""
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

HAS_LINK = "Found in the add-in's config sheet 2 Jan, 13:04."
HAD_LINK = "Found in the add-in's config sheet 1 Jan, 12:41."
NOW = dict(WRITTEN, facts=("168", "30,135", "2 Jan, 12:59"),
           detail="Diesel prices checked 2 Jan, 12:59", hint=HAS_LINK,
           result="Link checked 2 Jan, 13:04: it shows every row.")
DONE = ("positive", "Excel can load this sheet",
        "Rows written 2 Jan, 12:59. Start Excel, or press Data in the add-in")
NOT_YET, NOT_TOLD = "Excel is not told yet", "Excel is not told"
WAITS = "Excel waits for Google"
LOOKS = "Checked every 5 minutes while Chrome is open"
ROW = "Paste it in the add-in's config sheet, in the SRC_Diesel row."
CHOOSE = "In Console, press Open the Console and choose the add-in's config sheet"
TICK = ("Publish to web dialog, check that “Automatically republish when changes are made” is "
        "ticked, then press Update now")
NO_ROW = ("The add-in's config sheet does not have this link. In its 3.DataSource tab, paste it "
          "in the {} row, under SOURCE_URI, then press Update now")
FX = dict(card="fx", tone="positive", title="Sheet up to date", detail="Rates checked 2 Jan, 13:02",
          facts=("30,412 rows", "172 rows", "2 Jan, 13:02"), update=True, sheet=True, link=TSV,
          hint=HAS_LINK, result="Link checked 2 Jan, 13:07: it shows the newest rows.", auto=True)
STATES = {
    "01-done": dict(NOW, excel=DONE),
    "02-telling": dict(NOW, excel=("loading", "Telling Excel", "Writing the add-in's config sheet")),
    "03-waiting-sheet": dict(
        NOW, result="Link checked 2 Jan, 13:04: Google still shows the previous rows.",
        excel=("loading", WAITS, f"Google has not republished this sheet yet. {LOOKS}")),
    "04-waiting-config": dict(NOW, excel=(
        "loading", WAITS, f"Google has not republished the add-in's config sheet yet. {LOOKS}")),
    "05-sheet-not-republished": dict(
        NOW, tone="error", title="The add-in's link needs attention",
        detail="Sheet written 2 Jan, 12:59", result="Link checked 2 Jan, 13:59: Google still shows the previous rows.", bad=True,
        excel=("error", NOT_TOLD,
               f"Google still shows the previous rows after 12 checks. In this sheet's {TICK}")),
    "06-config-not-republished": dict(NOW, excel=(
        "error", NOT_TOLD,
        f"Google still shows the old config sheet after 12 checks. In the config sheet's {TICK}")),
    "07-no-config-sheet": dict(NOW, hint=ROW, excel=("neutral", NOT_YET, CHOOSE)),
    "08-no-link": dict(NOW, link="", result="No link saved for the add-in.", hint=PUBLISH, excel=(
        "neutral", NOT_YET, "Save the link for the add-in below")),
    "09-no-row-for-the-link": dict(NOW, hint=ROW, excel=(
        "error", NOT_TOLD, NO_ROW.format("SRC_Diesel"))),
    "10-two-rows": dict(NOW, excel=(
        "error", NOT_TOLD, "Two rows of the config sheet's 3.DataSource tab have this link. Keep "
        "one, then press Update now")),
    "11-row-switched-off": dict(NOW, excel=(
        "error", "Excel does not load this sheet", "Its row in the config sheet is switched off. "
        "Set IS_ACTIVE to TRUE, then press Update now")),
    "12-change-not-kept": dict(NOW, excel=(
        "error", NOT_TOLD, "The config sheet did not keep the change. Press Update now")),
    "13-config-refused": dict(NOW, hint=ROW, excel=(
        "error", NOT_TOLD, "Google returned 404 for the add-in's config sheet as "
        "owner@example.com. Check the account, or choose the sheet again from Open the Console")),
    "14-sign-in-again": dict(NOW, hint=HAD_LINK, excel=(
        "error", NOT_TOLD, "Google returned 401: authError. Sign in again from the Account "
        "button, then press Update now")),
    "15-google-busy": dict(NOW, hint=HAD_LINK, excel=(
        "error", NOT_TOLD,
        "Google returned 429: rateLimitExceeded. Press Update now in a few minutes")),
    "16-no-answer": dict(NOW, hint=HAD_LINK, excel=(
        "error", NOT_TOLD, "Could not reach Google. Press Update now")),
    "17-writing": dict(NOW, tone="loading", title="Writing the sheet",
                       detail="10,000 of 30,135 rows", update="busy", excel=(
                           "neutral", "Excel waits for the sheet",
                           "It is told after the new rows are written")),
    "18-write-failed-part-way": dict(
        NOW, tone="error", title="Google returned 429: rateLimitExceeded",
        detail="The next daily check tries again",
        result="The last write did not finish, so the link was not checked.",
        excel=("neutral", "Excel is not told about this update",
               "The sheet may hold part of it until the next write finishes")),
    "19-engine-down": dict(NOW, tone="error", title="The engine is not running",
                           detail="Start it from Engines", update=False, excel=DONE),
    "20-not-created": dict(tone="neutral", title="30,135 rows from 168 countries are ready",
                           detail="Newest change 1 Jan 2027", create="on"),
    "21-rates-done": dict(FX, excel=(
        "positive", DONE[1], "Rows written 2 Jan, 13:02. Start Excel, or press Data in the add-in")),
    "22-rates-waiting": dict(
        FX, result="Link checked 2 Jan, 13:07: Google still shows the previous rows.",
        excel=("loading", WAITS, f"Google has not republished this sheet yet. {LOOKS}")),
    "23-rates-no-config-sheet": dict(FX, hint="Paste it in the add-in's config sheet.",
                                     excel=("neutral", NOT_YET, CHOOSE)),
    "24-rates-no-row": dict(FX, hint="Paste it in the add-in's config sheet.", excel=(
        "error", NOT_TOLD, NO_ROW.format("mbiLab_EXCHANGE_RATES"))),
    "25-without-the-second-check": dict(NOW, excel=(
        "neutral", "Update noted for Excel", "Noted 2 Jan, 13:04. Google usually publishes it "
        "within minutes, and this card cannot check. Then start Excel, or press Data in the "
        "add-in")),
}

APPLY = """(s) => {
  const K = s.card || 'ds';
  const $ = (id) => document.getElementById(id);
  const show = (id, on) => $(id).classList.toggle('hidden', !on);
  $(K + '-sheet-state').dataset.tone = s.tone;
  $(K + '-sheet-state-title').textContent = s.title;
  $(K + '-sheet-state-detail').textContent = s.detail;
  show(K + '-sheet-excel', !!s.excel);
  if (s.excel) { $(K + '-sheet-excel').dataset.tone = s.excel[0];
                 $(K + '-sheet-excel-title').textContent = s.excel[1];
                 $(K + '-sheet-excel-detail').textContent = s.excel[2]; }
  show(K + '-sheet-facts', !!s.facts);
  if (s.facts) { $(K === 'ds' ? 'ds-sheet-countries' : 'fx-sheet-history').textContent = s.facts[0];
                 $(K === 'ds' ? 'ds-sheet-rows' : 'fx-sheet-latest').textContent = s.facts[1];
                 $(K + '-sheet-written').textContent = s.facts[2]; }
  if (K === 'fx') { show('fx-sheet-create', false); show('fx-sheet-restore', false); }
  if (K === 'ds') for (const [key, id, busy] of [['create', 'ds-sheet-create', 'Creating…'],
                                 ['restore', 'ds-sheet-restore', 'Restoring…']]) {
    show(id, !!s[key]);
    const b = $(id);
    b.disabled = s[key] === 'off';
    if (s[key] === 'busy') { b.setAttribute('aria-disabled', 'true'); b.textContent = busy; }
  }
  show(K + '-sheet-update', s.update !== undefined && s.update !== null);
  const u = $(K + '-sheet-update');
  u.disabled = s.update === false;
  if (s.update === 'busy') { u.setAttribute('aria-disabled', 'true');
                             u.querySelector('span').textContent = 'Updating…'; }
  show(K + '-sheet-open', !!s.sheet);
  show(K + '-sheet-link', s.link !== undefined && s.link !== null);
  if (s.link !== undefined && s.link !== null) $(K + '-sheet-tsv').value = s.link;
  if (s.hint) $(K + '-sheet-link-hint').textContent = s.hint;
  const r = ($(K + '-sheet-save-result') || $('fx-sheet-copy-result'));
  r.textContent = s.result || '\\u00a0';
  r.classList.toggle('err', !!s.bad);
  if (s.invalid) $(K + '-sheet-tsv').setAttribute('aria-invalid', 'true');
  if (s.focus) $(s.focus).focus();
  if (K === 'ds') show('ds-sheet-note', !!s.note);
  if (s.note) $('ds-sheet-note-text').textContent = s.note;
  const row = document.querySelector('#' + K + '-sheet .fx-sheet-auto-row');
  row.classList.toggle('hidden', s.auto === undefined || s.auto === null);
  $(K + '-sheet-auto').checked = !!s.auto;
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
    view = "finance" if state.get("card") == "fx" else "console"
    page.click(f'nav.side-rail button[data-view="{view}"]')
    page.wait_for_timeout(500)
    page.evaluate(APPLY, state)
    return page, errors


def shoot(browser, name, state, scheme, tmp):
    shots = []
    for width in WIDTHS:
        page, errors = open_console(browser, tmp, state, scheme, width)
        card = state.get("card", "ds") + "-sheet"
        page.evaluate("id => document.getElementById(id).scrollIntoView({block:'start'})", card)
        page.wait_for_timeout(300)
        overflow = page.evaluate("id => { const c = document.getElementById(id);"
                                 " return c.scrollWidth > c.clientWidth"
                                 " || document.documentElement.scrollWidth > innerWidth"
                                 " || document.documentElement.scrollHeight > innerHeight; }", card)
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
FORCED = (("01-done", False), ("09-no-row-for-the-link", False))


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
            compose(shots, f"27-forced-colours {tag} · {scheme} · 320 / 400 / 480 px",
                    OUT / f"27-forced-colours-{tag}-{scheme}.png")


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
                    page, _ = open_console(browser, tmp, STATES["09-no-row-for-the-link"], scheme, width, 320)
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
                compose(shots, f"26-height-320 · {scheme} · 320 / 400 / 480 px",
                        OUT / f"26-height-320-{scheme}.png")
            forced_images(browser, tmp)
        browser.close()


if __name__ == "__main__":
    main()
