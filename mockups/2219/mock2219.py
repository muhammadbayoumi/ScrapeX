"""Stage 4 mock-up of #2219: prices entered by hand, inside the Console's diesel sheet card,
every state, 320/400/480, light and dark, through tools/panel_harness.py. Never merges.
Usage: python mock2219.py <worktree> <out> [state ...]"""
import sys
from pathlib import Path

WT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
sys.path.insert(0, str(WT / "tools"))
import panel_harness  # noqa: E402

assert panel_harness.ROOT == WT, panel_harness.ROOT
assert 'id="hp-sheet"' in (WT / "extension" / "app.html").read_text(encoding="utf-8")

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

# The diesel card as #2204 approved it, written and up to date (its state 10).
CARD = dict(tone="positive", title="Sheet up to date", detail="Diesel prices checked 20 Dec, 10:02",
            facts=("160", "26,320", "20 Dec, 09:02"))

# Real entries: the prices and dates are #2215's. #2215 recorded no article URLs, so each
# link is the reporting site's home page, not an invented path.
STATIONS = dict(country="Iraq", category="Stations", recommended=True, price="400", cur="IQD",
                since="14 Oct 2020", name="OPDC, reported by Mawazin News",
                link="https://www.mawazin.net/")
GOVERNMENT = dict(country="Iraq", category="Government bodies and designated sectors",
                  price="1,000", cur="IQD", since="1 Sep 2026",
                  name="OPDC, reported by Shafaq News", link="https://shafaq.com/")
LONGEST = dict(GOVERNMENT, name="Oil Products Distribution Company (OPDC), southern branch "
               "document, reported by Shafaq News and Kurdistan24")
ARABIC = dict(STATIONS, name="شركة توزيع المنتجات النفطية، نقلاً عن موازين نيوز")
FUTURE = dict(GOVERNMENT, price="1,250", since="1 Jan 2027", future=True)
WITHDRAWN = dict(STATIONS, country="Iran", price="400", withdrawn="Withdrawn 20 Dec",
                 recommended=False)

FILLED = dict(country="IRQ", category="DIESEL", price="400", currency="IQD", taxes="yes",
              date="2020-10-14", link="https://www.mawazin.net/",
              name="OPDC, reported by Mawazin News")

ENGINE_DOWN = "The engine is not running. Start it from Settings, then try again."

STATES = {
    "01-none": dict(entries=[]),
    "02-one": dict(entries=[STATIONS]),
    "03-two": dict(entries=[STATIONS, GOVERNMENT]),
    "04-engine-down": dict(entries=[STATIONS, GOVERNMENT], add="off", reason=ENGINE_DOWN),
    "05-sheet-empty": dict(entries=[STATIONS], sheet=dict(country="", currency="")),
    "06-sheet-filled": dict(entries=[], sheet=FILLED),
    "07-saving": dict(entries=[], sheet=dict(FILLED, save="busy")),
    "08-engine-busy": dict(entries=[], sheet=dict(
        FILLED, foot="Another job is writing to the lab. Try again when it ends.")),
    "09-price-refused": dict(entries=[], sheet=dict(
        FILLED, price="٤٠٠ د.ع للتر", price_error="Not a price the lab can read: "
        "“٤٠٠ د.ع للتر”. Type the number only, such as 400.")),
    "10-no-answer": dict(entries=[], sheet=dict(
        FILLED, save="busy", foot="No answer yet. The card shows the result when it arrives.")),
    "11-in-force": dict(entries=[STATIONS], sheet=dict(
        FILLED, date="2026-08-07",
        foot="400 IQD has been in force since 14 Oct 2020. Nothing changed.")),
    "12-replace-question": dict(entries=[STATIONS], sheet=dict(FILLED, price="450"),
                                confirm=dict(title="Replace Iraq's price for 14 Oct 2020?",
                                             copy="Iraq already has 400 IQD from 14 Oct 2020. "
                                                  "450 IQD replaces it in the sheet. The earlier "
                                                  "entry stays in the record.",
                                             yes="Replace it", no="Keep 400 IQD")),
    "13-future": dict(entries=[STATIONS, FUTURE]),
    "14-no-stored-offer": dict(entries=[], sheet=dict(FILLED, country="COM", currency="",
                                                      price="", link="", name="")),
    "15-longest-and-arabic": dict(entries=[ARABIC, LONGEST]),
    "16-menu-open": dict(entries=[STATIONS, GOVERNMENT], menu=1),
    "17-withdraw-question": dict(entries=[STATIONS, GOVERNMENT],
                                 confirm=dict(title="Withdraw this price?",
                                              copy="Iraq, Government bodies and designated "
                                                   "sectors, 1,000 IQD from 1 Sep 2026. The add-in "
                                                   "stops showing it. The entry stays in the "
                                                   "record, marked withdrawn.",
                                              yes="Withdraw", no="Keep it", danger=True)),
    "18-withdrawn": dict(entries=[STATIONS, WITHDRAWN]),
    "19-collected-now": dict(entries=[STATIONS, GOVERNMENT],
                             note="The global source now has Iraq; the sheet uses its price. "
                                  "Your entries stay in the options tab."),
    "20-added-toast": dict(entries=[STATIONS], toast="Added: Iraq, 400 IQD per litre, "
                           "from 14 Oct 2020.", focus="hp-add"),
}

COUNT = {0: "No prices entered by hand", 1: "1 price entered by hand"}

APPLY = r"""(s) => {
  const $ = (id) => document.getElementById(id);
  const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const c = s.card;
  $('ds-sheet-state').dataset.tone = c.tone;
  $('ds-sheet-state-title').textContent = c.title;
  $('ds-sheet-state-detail').textContent = c.detail;
  $('ds-sheet-countries').textContent = c.facts[0];
  $('ds-sheet-rows').textContent = c.facts[1];
  $('ds-sheet-written').textContent = c.facts[2];
  $('ds-sheet-open').classList.remove('hidden');
  $('ds-sheet-link').classList.remove('hidden');
  $('ds-sheet-tsv').value = 'https://docs.google.com/spreadsheets/d/e/2PACX-1vQ3kR8sT0uW2xY4zA6bC8dE0fG2hI4jK6lM8nO0pQ2rS4tU6vW8xY0zA2bC4dE6/pub?gid=0&single=true&output=tsv';
  $('ds-sheet-save-result').textContent = 'Link checked 20 Dec, 10:02: it shows every row.';
  $('ds-sheet-auto').checked = true;
  const n = s.entries.filter((e) => !e.withdrawn).length;
  $('hp-count').textContent = s.countText;
  const add = $('hp-add');
  add.disabled = s.add === 'off';
  $('hp-reason').classList.toggle('hidden', !s.reason);
  $('hp-reason').textContent = s.reason || '';
  $('hp-note').classList.toggle('hidden', !s.note);
  $('hp-note-text').textContent = s.note || '';
  const list = $('hp-list');
  list.classList.toggle('hidden', !s.entries.length);
  list.innerHTML = s.entries.map((e, i) => `
    <div class="job-row${e.withdrawn ? ' hp-withdrawn' : ''}">
      <div class="job-identity"><strong>${esc(e.country)}</strong> · <span>${esc(e.category)}</span></div>
      <p class="job-line job-status-line"><span class="hp-price">${esc(e.price)} ${esc(e.cur)} per litre</span>
        <span>${e.future ? 'From' : 'from'} ${esc(e.since)}</span>
        ${e.recommended ? '<span class="badge ok">Recommended</span>' : ''}
        ${e.future ? '<span class="badge">Not yet in force</span>' : ''}
        ${e.withdrawn ? `<span class="badge off">${esc(e.withdrawn)}</span>` : ''}</p>
      <p class="job-line job-full"><a class="finance-source-link" href="${esc(e.link)}" target="_blank" rel="noopener noreferrer"><bdi>${esc(e.name)}</bdi><svg class="sx-icon sm" aria-hidden="true"><use href="#material-open-in-new"></use></svg></a></p>
      <div class="job-kebab">
        <button class="ghost icon-button" type="button" aria-haspopup="menu" aria-expanded="${s.menu === i ? 'true' : 'false'}"
                aria-label="More for ${esc(e.country)}, ${esc(e.category)}"${e.withdrawn ? ' hidden' : ''}>
          <svg class="sx-icon sm" aria-hidden="true"><use href="#material-more-vert"></use></svg></button>
        <div class="account-menu job-menu${s.menu === i ? '' : ' hidden'}" role="menu">
          <button class="account-menu-item" role="menuitem" type="button">Open the evidence</button>
          <button class="account-menu-item is-destructive" role="menuitem" type="button">Withdraw</button>
        </div>
      </div>
    </div>`).join('');
  if (s.sheet) {
    const f = s.sheet;
    const country = $('hp-country');
    country.innerHTML = '<option value="">Choose a country</option>'
      + [['COM','Comoros'],['IRQ','Iraq'],['IRN','Iran']].map(([k, v]) => `<option value="${k}">${v}</option>`).join('');
    country.value = f.country || '';
    const cur = $('hp-currency');
    cur.innerHTML = '<option value="">Choose</option>' + ['IQD','KMF','USD'].map((k) => `<option>${k}</option>`).join('');
    cur.value = f.currency || '';
    $('hp-category').value = f.category || 'DIESEL';
    $('hp-price').value = f.price || '';
    $('hp-taxes-yes').checked = f.taxes === 'yes';
    $('hp-taxes-no').checked = f.taxes === 'no';
    $('hp-date').value = f.date || '';
    $('hp-link').value = f.link || '';
    $('hp-name').value = f.name || '';
    const pe = $('hp-price-error');
    pe.classList.toggle('hidden', !f.price_error);
    pe.textContent = f.price_error || '';
    if (f.price_error) $('hp-price').setAttribute('aria-invalid', 'true');
    const foot = $('hp-sheet-reason');
    foot.hidden = !f.foot;
    foot.textContent = f.foot || '';
    const save = $('hp-sheet-save');
    if (f.save === 'busy') { save.setAttribute('aria-disabled', 'true'); save.textContent = 'Adding…'; }
    $('hp-sheet-veil').classList.remove('hidden');
    (f.price_error ? $('hp-price') : $('hp-country')).focus();
  }
  if (s.confirm) {
    const k = s.confirm;
    $('confirm-title').textContent = k.title;
    $('confirm-copy').textContent = k.copy;
    const yes = $('confirm-go');
    const no = $('confirm-keep');
    yes.textContent = k.yes; no.textContent = k.no;
    yes.className = k.danger ? 'danger' : '';
    $('confirm-veil').classList.remove('hidden');
    no.focus();
  }
  if (s.toast) $('toast').textContent = s.toast;
  if (s.focus) $(s.focus).focus();
}"""

WIDTHS = (320, 400, 480)


def prepared(state):
    s = dict(state)
    s["card"] = CARD
    n = len([e for e in s["entries"] if not e.get("withdrawn")])
    s["countText"] = COUNT.get(n, f"{n} prices entered by hand")
    return s


def open_console(browser, tmp, state, scheme, width, height=900, forced=False):
    stub = panel_harness.stub(engine_up=True,
                              signed_in={"email": "owner@example.com", "name": "Owner"})
    page_file = panel_harness.build_page(tmp, stub)
    page = browser.new_page(viewport={"width": width, "height": height},
                            color_scheme=scheme, timezone_id="Asia/Riyadh",
                            forced_colors="active" if forced else "none")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    # The links are real sites: a render fetches nothing from them.
    page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file:", "data:"))
               else r.abort())
    page.goto(page_file.as_uri())
    page.wait_for_timeout(600)
    page.click('nav.side-rail button[data-view="console"]')
    page.wait_for_timeout(500)
    page.evaluate(APPLY, prepared(state))
    page.wait_for_timeout(250)
    return page, errors


def shoot(browser, name, state, scheme, tmp, height=900, forced=False, tag=""):
    shots = []
    for width in WIDTHS:
        page, errors = open_console(browser, tmp, state, scheme, width, height, forced)
        if not state.get("sheet") and not state.get("confirm"):
            page.evaluate("document.getElementById('hp').scrollIntoView({block:'start'})")
        page.wait_for_timeout(250)
        overflow = page.evaluate("""() => document.documentElement.scrollWidth > innerWidth
            || [...document.querySelectorAll('#hp *, #hp-sheet *')].some((e) => {
                 const r = e.getBoundingClientRect(); return r.width && r.right > innerWidth + 0.5; })""")
        if overflow or errors:
            print(name, scheme, width, "OVERFLOW" if overflow else "", errors[:1])
        path = tmp / f"{name}{tag}-{scheme}-{width}.png"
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


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / "_tmp"
    tmp.mkdir(exist_ok=True)
    only = [a for a in sys.argv[3:] if a in STATES] or list(STATES)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for name in only:
            for scheme in ("light", "dark"):
                compose(shoot(browser, name, STATES[name], scheme, tmp),
                        f"{name} · {scheme} · 320 / 400 / 480 px", OUT / f"{name}-{scheme}.png")
        if not sys.argv[3:]:
            # The shortest height: the sheet's footer is reachable at 320 px tall.
            for scheme in ("light", "dark"):
                shots = []
                for width in WIDTHS:
                    page, _ = open_console(browser, tmp, STATES["06-sheet-filled"], scheme,
                                           width, 320)
                    box = page.evaluate("""() => { const r = document.getElementById('hp-sheet-save')
                        .getBoundingClientRect(); return [Math.round(r.top), Math.round(r.bottom), innerHeight]; }""")
                    print("height-320", scheme, width, "save button top, bottom, viewport", box)
                    path = tmp / f"h320-{scheme}-{width}.png"
                    page.screenshot(path=str(path))
                    shots.append(path)
                    page.close()
                compose(shots, f"21-height-320 · {scheme} · 320 / 400 / 480 px",
                        OUT / f"21-height-320-{scheme}.png")
            # Forced colours: the list and the sheet.
            for name in ("03-two", "06-sheet-filled", "18-withdrawn"):
                for scheme in ("light", "dark"):
                    compose(shoot(browser, name, STATES[name], scheme, tmp, forced=True, tag="-fc"),
                            f"22-forced-colours {name} · {scheme} · 320 / 400 / 480 px",
                            OUT / f"22-forced-colours-{name}-{scheme}.png")
        browser.close()


if __name__ == "__main__":
    main()
