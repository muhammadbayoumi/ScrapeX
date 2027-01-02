"""Every state of the Library button and the sources table, in the real harness.

usage: render.py <scratchpad> <worktree> [state-prefix ...]
Images land in <scratchpad>/shots; measurements in <scratchpad>/measures.json.
"""
import ctypes
import json
import sys
import tempfile
import time
from pathlib import Path

# THE PC IS SHARED: every child browser inherits this.
ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x40)
S = Path(sys.argv[1])
W = Path(sys.argv[2])
ONLY = sys.argv[3:]
sys.path.insert(0, str(W))
sys.path.insert(0, str(W / "tools"))
import scrapex  # noqa: E402
assert "musing-mccarthy-e9a72b" in scrapex.__file__
import panel_harness as PH  # noqa: E402
import tabpage_harness as TH  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

SHOTS = S / "shots"
SHOTS.mkdir(exist_ok=True)


def load(name):
    return json.loads((S / name).read_text(encoding="utf-8"))


full, today, limit = load("sources-full.json"), load("sources-today.json"), load("sources-limit.json")
schedules, issues = load("schedules.json"), load("issues.json")
before = load("sources-before.json")["sources"]
NARROW = (320, 400, 480)
#: The profile's widths of an extension page; 1280 is drawn apart.
PAGE_WIDTHS = (320, 360)
THEMES = ("light", "dark")
measures = {}

#: The row both long-text states must show: 15 active sources are listed above it.
LONGEST = "a-very-long-domain-name"
STRESS = [dict(full[0], source_key="VERY_LONG_SOURCE_KEY_THAT_STILL_HAS_TO_BE_READ_0123456789",
               source_name="A very long source name that keeps going past any column width a table would give it",
               source_name_ar="اسم عربي طويل جدا لمصدر يستمر إلى ما بعد عرض أي عمود في الجدول دون توقف",
               base_url="https://a-very-long-subdomain.of-a-very-long-domain-name.example-source.com.sa",
               domain="a-very-long-domain-name-that-keeps-going.example-source.com.sa", domain_name="", part_name="", implemented=True, active=True,
               kind="directory", site_key="x", family="generic", observations=13273,
               last_job={"status": "failed", "finished_at": "2026-11-01T05:33:00Z",
                         "error_summary": "503 for page 1 of the listing after about 8 seconds, "
                                          "and the same answer on every one of the three retries"}),
          ] + full

planned = []
for row in full:
    if row["domain"] != "ncpd.gov.sa":
        planned.append(row)
        continue
    planned.append(dict(row, source_key="NCPD_EXPORT_CENTRES", part_name="Export centres", implemented=True,
                        observations=132, products=132, kind="directory", family="generic",
                        last_success={"started_at": "2026-11-01T05:00:00Z"},
                        last_job={"status": "completed", "finished_at": "2026-11-01T05:00:40Z", "error_summary": ""}))
    planned.append(dict(row, source_key="NCPD_FUMIGATION", part_name="Fumigation centres"))

PUBLISHED = {"product": "scrapex-studies", "published_at": "2027-01-02T06:41:00Z", "studies": [
    {"number": one["number"], "title": one["title"],
     "url": f"https://github.com/muhammadbayoumi/ScrapeX/issues/{one['number']}",
     "labels": [label["name"] for label in one["labels"]]} for one in issues]}
(S / "studies.json").write_text(json.dumps(PUBLISHED, ensure_ascii=False), encoding="utf-8")

HOLD = """
(() => { const real = window.fetch; let reads = 0;
  const how = new URLSearchParams(location.search).get("how") || "";
  const PUBLISHED = %s;
  window.__GITHUB_ASKS__ = [];
  window.fetch = async (input, options) => {
    const url = String(input && input.url ? input.url : input);
    if (url.startsWith("https://raw.githubusercontent.com/")) {
      window.__GITHUB_ASKS__.push(url);
      if (how === "nogh") throw new TypeError("failed to fetch");
      if (how === "nolist") return new Response("404: Not Found", {status: 404});
      if (how === "slow") return new Promise((_, no) => options.signal.addEventListener("abort",
        () => no(options.signal.reason)));
      if (how === "html") return new Response("<!doctype html><title>Sign in</title>", {status: 200});
      if (how === "notes") return new Response(JSON.stringify({...PUBLISHED, unlabelled: [2241],
        studies: PUBLISHED.studies.filter((one) => one.number !== 2241).map((one) =>
          one.number === 1928 ? {...one, labels: [...one.labels, "tables-1"]} : one)}), {status: 200});
      if (how === "old") return new Response(JSON.stringify({...PUBLISHED, published_at: "2026-12-12T09:00:00Z"}),
        {status: 200, headers: {"Content-Type": "application/json"}});
      if (how === "empty") return new Response(JSON.stringify({...PUBLISHED, studies: []}), {status: 200});
      if (how === "shape") return new Response("{\\"studies\\": [null]}", {status: 200});
      if (how === "gh500") return new Response("{}", {status: 502});
      const list = how === "planned" ? {...PUBLISHED, studies: PUBLISHED.studies.map((one) =>
        one.number === 1928 ? {...one, labels: [...one.labels, "tables-4"]} : one)} : PUBLISHED;
      return new Response(JSON.stringify(list), {status: 200, headers: {"Content-Type": "application/json"}});
    }
    if (how === "nosched" && url.endsWith("/api/schedules")) throw new TypeError("failed to fetch");
    if (url.endsWith("/api/sources")) {
      reads += 1;
      if (how === "hold" || (how === "hold2" && reads > 1)) await new Promise(() => {});
      if (how === "fail2" && reads > 1) throw new TypeError("failed to fetch");
      if (how === "grow" && reads === 1) {
        const all = await (await real(input, options)).json();
        return new Response(JSON.stringify({...all, sources: all.sources.slice(1)}), {status: 200,
          headers: {"Content-Type": "application/json"}});
      }
    }
    return real(input, options);
  };
})();
""" % json.dumps(PUBLISHED, ensure_ascii=False)

MARK = """(items) => {
  items.forEach(([selector, n]) => {
    const el = selector.startsWith('text=')
      ? [...document.querySelectorAll('#grid [role=gridcell]')].find((e) => e.innerText.trim() === selector.slice(5))
      : document.querySelector(selector);
    if (!el) { console.error('no marker target', selector); return; }
    const r = el.getBoundingClientRect();
    const line = el.matches('#data-summary, #data-blocked');
    const x = line ? r.left - 20 : r.left - 9, y = line ? r.top + 1 : r.top - 9;
    const m = document.createElement('div');
    m.textContent = n;
    m.style.cssText = 'position:fixed;z-index:99999;width:18px;height:18px;border-radius:50%;background:#7c3aed;color:#fff;font:700 11px/18px sans-serif;text-align:center;box-shadow:0 0 0 2px #fff;left:' + Math.max(0, x) + 'px;top:' + Math.max(0, y) + 'px';
    document.body.append(m);
  });
}"""

CONTRAST = """(selectors) => {
  const parse = (c) => { const m = c.match(/[0-9.]+/g).map(Number);
    if (c.startsWith('color(')) return {r:m[0]*255,g:m[1]*255,b:m[2]*255,a:m.length>3?m[3]:1};
    return {r:m[0],g:m[1],b:m[2],a:m.length>3?m[3]:1}; };
  const lin = (v) => { v/=255; return v<=0.03928? v/12.92 : Math.pow((v+0.055)/1.055,2.4); };
  const L = (c) => 0.2126*lin(c.r)+0.7152*lin(c.g)+0.0722*lin(c.b);
  const bgOf = (el) => { let e = el; while (e) { const b = parse(getComputedStyle(e).backgroundColor); if (b.a > 0.99) return b; e = e.parentElement; } return {r:255,g:255,b:255,a:1}; };
  const out = {};
  for (const [name, sel] of selectors) {
    const el = document.querySelector(sel);
    if (!el) { out[name] = null; continue; }
    const fg = parse(getComputedStyle(el).color);
    const a = L(fg), b = L(bgOf(el));
    out[name] = +((Math.max(a,b)+0.05)/(Math.min(a,b)+0.05)).toFixed(2);
  }
  return out;
}"""

SAMPLES = [
    ("source link", "#grid [role=row] [data-field=source] a"),
    ("stage neutral", "#grid [role=gridcell][data-field=stage] .chip:not(.accent):not(.needs-him)"),
    ("stage active", "#grid [role=gridcell][data-field=stage] .chip.accent"),
    ("study link", "#grid [data-field=study] a"),
    ("stored link", "#grid [role=gridcell][data-field=observations] a"),
    ("category", "#grid [role=gridcell][data-field=category]"),
    ("header", "#grid [role=columnheader] .dg-col-content"),
    ("description", ".data-grid-heading > p:not(.hint)"),
    ("summary", "#data-summary"),
    ("legend", ".source-stages summary"),
    ("eyebrow", ".data-grid-eyebrow"),
    ("button", "#data-reload"),
]


# THE GRID PLACES EVERY ROW AT ONE PITCH, so a row taller than it lies over the next one.
# And which columns cut a word, with the longest one cut: the cell's `title` is the only
# other place that word can be read.
ROWS = """() => {
  const rows = [...document.querySelectorAll('#grid .dg-body [role=row]')]
    .map((r) => r.getBoundingClientRect()).sort((x, y) => x.top - y.top);
  let over = 0;
  for (let i = 1; i < rows.length; i += 1) if (rows[i - 1].bottom - rows[i].top > 0.05) over += 1;
  const cut = {};
  document.querySelectorAll('#grid .dg-body [role=gridcell]').forEach((c) => {
    if (c.scrollWidth > c.clientWidth + 1) {
      const k = c.dataset.field, s = c.innerText.trim();
      if (!cut[k] || s.length > cut[k].length) cut[k] = s;
    }
  });
  const titles = [...document.querySelectorAll('#grid [role=columnheader]')].filter((h) =>
    [...h.querySelectorAll('*')].some((e) => !e.children.length && e.textContent.trim()
      && e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0)).map((h) => h.dataset.field);
  return {titles, overlaps: over, heights: [...new Set(rows.map((r) => Math.round(r.height * 10) / 10))], cut};
}"""


def want(state):
    return not ONLY or any(state.startswith(p) for p in ONLY)


def side_by_side(browser, state, theme, files, labels):
    html = "".join(
        f'<figure style="margin:0 12px 0 0"><figcaption style="font:600 13px sans-serif;margin:0 0 6px;color:#333">'
        f'{label}</figcaption><img src="{Path(f).as_uri()}" style="display:block;border:1px solid #bbb"></figure>'
        for f, label in zip(files, labels))
    sheet = SHOTS / f"_{state}-{theme}.html"
    sheet.write_text(f'<!doctype html><body style="margin:12px;background:#fff;display:flex;align-items:flex-start;width:max-content">{html}</body>', encoding="utf-8")
    ctx = browser.new_context(viewport={"width": 1500, "height": 900})
    page = ctx.new_page()
    page.goto(sheet.as_uri())
    page.wait_for_timeout(120)
    page.screenshot(path=str(SHOTS / f"{state}-{theme}.png"), full_page=True)
    ctx.close()
    sheet.unlink()


SCROLLER = """(axis) => { const g = document.getElementById('grid');
  return [...g.querySelectorAll('*')].find((e) => axis === 'y'
    ? e.scrollHeight > e.clientHeight + 4 && ['auto','scroll'].includes(getComputedStyle(e).overflowY)
    : e.scrollWidth > e.clientWidth + 4 && ['auto','scroll'].includes(getComputedStyle(e).overflowX)); }"""


def scroll_y(page, top=None, by=None):
    page.evaluate("""([src, top, by]) => { const s = eval(src)('y'); if (!s) return;
      if (top !== null) s.scrollTop = top; if (by !== null) s.scrollTop += by; }""", [SCROLLER, top, by])


def scroll_to_col(page, key):
    """Bring a column to the left edge, or right after the pinned one: by its name, because
    every change of a width moved the pictures that scrolled by pixels onto other columns."""
    page.evaluate("""(key) => {
      const head = document.querySelector(`#grid [role=columnheader][data-field=${key}]`);
      let box = head.parentElement;
      while (box && box.scrollWidth <= box.clientWidth + 1) box = box.parentElement;
      const first = document.querySelector('#grid [role=columnheader][data-field=source]').getBoundingClientRect();
      const pinned = getComputedStyle(document.querySelector('#grid [role=columnheader][data-field=source]')).position === 'sticky';
      const edge = pinned ? first.width : 0;
      box.scrollLeft += head.getBoundingClientRect().left - box.getBoundingClientRect().left - edge;
    }""", key)
    page.wait_for_timeout(250)


def scroll_x(page, left):
    page.evaluate("""([src, left]) => { const s = eval(src)('x'); if (s) s.scrollLeft = left < 0 ? s.scrollWidth : left; }""",
                  [SCROLLER, left])


def header(page, label):
    return page.locator("#grid [role=columnheader]", has_text=label).first


def open_filter(page, label):
    header(page, label).scroll_into_view_if_needed()
    header(page, label).hover()
    header(page, label).locator("button").nth(0).click()
    page.wait_for_selector(".setfilter", timeout=3000)


def choose_filter(page, label, value):
    """Only this value: untick all, tick it, Apply, as he would."""
    open_filter(page, label)
    page.locator(".setfilter label", has_text="(Select all)").first.click()
    page.wait_for_timeout(80)
    page.locator(".setfilter-list label", has_text=value).first.click()
    page.wait_for_timeout(80)
    page.locator(".setfilter-actions button", has_text="Apply").click()
    page.wait_for_timeout(150)


def scroll_to_row(page, text):
    scroll_y(page, top=0)
    for _ in range(40):
        if page.locator("#grid [role=row]", has_text=text).count():
            page.locator("#grid [role=row]", has_text=text).first.scroll_into_view_if_needed()
            return
        scroll_y(page, by=500)
        page.wait_for_timeout(60)


def act_ncpd(page):
    scroll_to_row(page, "ncpd.gov.sa")
    scroll_y(page, by=160)


def act_parts(page):
    scroll_to_row(page, "tvtc.gov.sa")


def act_stopped(page):
    scroll_to_row(page, "fsc.org.sa")


def act_filtered(page):
    choose_filter(page, "Stage", "In build")


def act_nothing(page):
    choose_filter(page, "Stage", "Active")
    choose_filter(page, "Category", "Tenders")


def act_menu(page):
    header(page, "Stage").hover()
    header(page, "Stage").locator("button").nth(1).click()
    page.wait_for_timeout(120)


def act_sort(page):
    header(page, "Stored").locator("span").first.click()
    page.wait_for_timeout(100)
    header(page, "Stored").locator("span").first.click()


def act_wrap(page):
    page.locator("#grid-features summary").click()
    page.locator("input[data-feature=wrap]").check()
    page.wait_for_timeout(250)
    page.locator("#grid-features summary").click()
    scroll_x(page, 900)


def act_group(page):
    header(page, "Category").hover()
    header(page, "Category").locator("button").nth(1).click()
    page.locator("text=Group by Category").first.click()
    page.wait_for_timeout(250)


def act_export(page):
    page.locator(".split-button-trigger").scroll_into_view_if_needed()
    page.locator(".split-button-trigger").click()


def act_sort_error(page):
    scroll_to_col(page, "last_error")
    for _ in range(2):
        header(page, "Last error").locator("span").first.click()
        page.wait_for_timeout(120)


OLD_GLYPH = ".sources-table #grid .chip.needs-him{background:var(--chip);color:var(--muted);box-shadow:none}.sources-table #grid .chip.needs-him svg{color:inherit}"


def act_plain_count(page):
    page.evaluate("document.getElementById('data-summary').textContent = '508 sources.'")


class Table:
    def __init__(self, browser, base_dir):
        self.browser = browser
        self.base_dir = base_dir

    def shoot(self, state, sources=None, how="", act=None, height=800, wide=True, stub_opts=None, ready=True, mark=None, **look):
        if not want(state):
            return
        sources = full if sources is None else sources
        stub_js = TH.stub(sources=sources, schedules=schedules, **(stub_opts or {})) + HOLD
        name = f"d-{state}.html"
        TH.build_data_page(self.base_dir, stub_js, name=name)
        for theme in THEMES:
            files = [self.one(name, state, theme, w, height, how, act, ready, None, **look) for w in PAGE_WIDTHS]
            side_by_side(self.browser, state, theme, files, [f"{w} px wide · {height} high" for w in PAGE_WIDTHS])
            if wide:
                self.one(name, state, theme, 1280, height, how, act, ready, mark, keep=True, **look)

    def one(self, name, state, theme, width, height, how, act, ready, mark, keep=False, **look):
        ctx = self.browser.new_context(viewport={"width": width, "height": height}, color_scheme=theme,
                                       timezone_id="Asia/Riyadh", accept_downloads=True, **look)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        query = "table=sources" + (f"&how={how}" if how else "")
        page.goto(f"{self.base}/{name}?{query}")
        if ready:
            page.wait_for_selector("#grid [role=row]", timeout=20000)
        page.wait_for_timeout(350)
        if act:
            act(page)
            page.wait_for_timeout(250)
        if mark:
            page.evaluate(MARK, mark)
        path = SHOTS / (f"{state}-wide-{theme}.png" if keep else f"_{state}-{theme}-{width}.png")
        page.screenshot(path=str(path))
        overflow = page.evaluate("document.documentElement.scrollWidth > innerWidth")
        measures.setdefault(state, {})[f"{theme}-{width}"] = {"overflow": overflow, "errors": errors[:3],
                                                              **page.evaluate(ROWS)}
        ctx.close()
        return path


def panel_shots(browser):
    def one(state, width, theme, height, stub_opts, act, look):
        with tempfile.TemporaryDirectory() as tmp:
            page_file = PH.build_page(Path(tmp), PH.stub(sources=full, schedules={"schedules": schedules, "note": ""}, **stub_opts), "panel.html")
            ctx = browser.new_context(viewport={"width": width, "height": height}, color_scheme=theme,
                                      timezone_id="Asia/Riyadh", **look)
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(page_file.as_uri())
            try:
                PH.wait_until_settled(page)
            except Exception as e:  # a loading state never settles
                errors.append("not settled: " + type(e).__name__)
            page.evaluate("document.getElementById('tab-sources').click()")
            page.wait_for_timeout(500)
            if act:
                act(page)
                page.wait_for_timeout(200)
            if state == "l01-normal":
                page.evaluate(MARK, [["#source-manager-table", 1]])
            path = SHOTS / f"_{state}-{theme}-{width}.png"
            page.screenshot(path=str(path))
            box = page.evaluate("""() => { const b = document.getElementById('source-manager-table');
              const r = b.getBoundingClientRect();
              return {hidden: b.hidden, drawn: r.width > 0, w: Math.round(r.width), h: Math.round(r.height),
                      overflow: document.documentElement.scrollWidth > innerWidth}; }""")
            measures.setdefault(state, {})[f"{theme}-{width}"] = {**box, "errors": errors[:3]}
            ctx.close()
            return path

    def search(text):
        return lambda page: page.fill("#source-manager-filter", text)

    def end(page):
        page.locator("#source-manager-table").scroll_into_view_if_needed()

    def focus(page):
        page.locator("#source-manager-filter").focus()
        page.keyboard.press("Tab")

    states = [
        ("l01-normal", 800, {}, None), ("l02-search", 800, {}, search("tvtc")),
        ("l03-no-match", 800, {}, search("nothing matches this")),
        ("l04-older-engine", 800, {"engine_version": "0.4.70", "omit_capabilities": ("source_table",)}, None),
        ("l05-engine-down", 800, {"engine_up": False}, None),
        ("l06-loading", 800, {"route_delays": {"/api/sources": 20000}}, None),
        ("l07-short-panel", 320, {}, end), ("l08-focused", 800, {}, focus),
        ("l09-forced-colours", 800, {}, None), ("l10-more-contrast", 800, {}, None),
    ]
    looks = {"l09-forced-colours": {"forced_colors": "active"}, "l10-more-contrast": {"contrast": "more"}}
    for state, height, opts, act in states:
        if want(state):
            for theme in THEMES:
                files = [one(state, w, theme, height, opts, act, looks.get(state, {})) for w in NARROW]
                side_by_side(browser, state, theme, files, [f"{w} px wide · {height} high" for w in NARROW])


def measure(browser, base, name_full, name_limit):
    """What is not a picture: contrast, keyboard, scale, what survives, what is sent."""
    out = {}
    for theme in THEMES:
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme=theme, timezone_id="Asia/Riyadh")
        page = ctx.new_page()
        page.goto(f"{base}/{name_full}?table=sources")
        page.wait_for_selector("#grid [role=row]")
        page.add_style_tag(content="*{transition:none!important;animation:none!important}")
        page.wait_for_timeout(300)
        out[f"contrast-{theme}"] = page.evaluate(CONTRAST, SAMPLES)
        out[f"stopped-{theme}"] = page.evaluate(CONTRAST, [("glyph", "#grid .chip svg"), ("word", "#grid .chip:has(svg)")])
        ctx.close()
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme="light", timezone_id="Asia/Riyadh", accept_downloads=True)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{base}/{name_full}?table=sources")
    page.wait_for_selector("#grid [role=row]")
    page.wait_for_timeout(300)
    out["summary"] = page.inner_text("#data-summary")
    out["footer"] = page.inner_text(".grid-footer-summary")
    order = []
    for _ in range(6):
        page.keyboard.press("Tab")
        order.append(page.evaluate("""() => { const e = document.activeElement;
          return (e.getAttribute('aria-label') || e.innerText || e.tagName).trim().slice(0, 34); }"""))
    out["tab order"] = order
    # Every value a column holds can be chosen, a table's included.
    open_filter(page, "Last error")
    out["last error filter options"] = page.locator(".setfilter-list label").count()
    page.keyboard.press("Escape")
    open_filter(page, "Source")
    out["source filter offers a table"] = page.locator(".setfilter-list label", has_text="Training plans").count()
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
    # A source that matched keeps its tables.
    choose_filter(page, "Source", "tvtc.gov.sa")
    out["filter on a source keeps its tables"] = page.locator("#grid [role=row]", has_text="Training plans").count()
    page.locator("text=Clear all").first.click()
    page.wait_for_timeout(200)
    # Sort by Stored ranks a source by its largest table.
    header(page, "Stored").locator("span").first.click()
    page.wait_for_timeout(100)
    header(page, "Stored").locator("span").first.click()
    page.wait_for_timeout(200)
    out["sorted by stored, first rows"] = page.evaluate("""() => [...document.querySelectorAll('#grid [role=row][aria-level="1"]')].slice(0, 5)
      .map((r) => r.querySelector('[data-field=source]').innerText.trim())""")
    # What he chose survives Reload.
    choose_filter(page, "Stage", "Built")
    read = """() => ({text: document.querySelector('#grid').innerText.length,
      sort: [...document.querySelectorAll('#grid [role=columnheader]')].map((h) => h.getAttribute('aria-sort')).filter((a) => a && a !== 'none'),
      foot: document.querySelector('.grid-footer-summary')?.innerText})"""
    was = page.evaluate(read)
    page.locator("#data-reload").click()
    page.wait_for_timeout(500)
    out["reload keeps"] = {"before": was, "after": page.evaluate(read)}
    # The export.
    with page.expect_download(timeout=5000) as dl:
        page.locator(".split-button-primary").click()
    target = S / "export-sample.csv"
    dl.value.save_as(target)
    lines = target.read_text(encoding="utf-8").splitlines()
    out["export"] = {"file": dl.value.suggested_filename, "lines": len(lines), "row": lines[1][:170] if len(lines) > 1 else ""}
    # Reset Columns writes nothing.
    page.locator("text=Clear all").first.click()
    page.wait_for_timeout(150)
    header(page, "Stage").hover()
    header(page, "Stage").locator("button").nth(1).click()
    page.locator("text=Reset Columns").first.click()
    page.wait_for_timeout(900)
    out["every request after every press"] = sorted({(r["method"] + " " + r["url"].split("/", 3)[-1]) for r in page.evaluate("window.__REQUESTS__")})
    out["github asks"] = page.evaluate("window.__GITHUB_ASKS__.length")
    out["page errors"] = errors[:3]
    ctx.close()
    # GitHub late, and the page left open while the list changes under it.
    for how in ("slow", "html", "shape", "empty", "old", "nolist", "grow"):
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme="light", timezone_id="Asia/Riyadh")
        page = ctx.new_page()
        faults = []
        page.on("pageerror", lambda e, faults=faults: faults.append(str(e)))
        began = time.monotonic()
        page.goto(f"{base}/{name_full}?table=sources&how={how}")
        page.wait_for_selector("#grid [role=row]", timeout=20000)
        took = round(time.monotonic() - began, 1)
        page.wait_for_timeout(200)
        said = page.inner_text("#data-summary")
        answer = {"drawn after s": took, "says": said[-150:], "errors": faults}
        if how == "grow":
            page.locator("#data-reload").click()
            page.wait_for_timeout(700)
            answer["after Reload"] = page.inner_text("#data-summary")[:240]
        out[f"github {how}"] = answer
        ctx.close()
    # Scale.
    for label, name in ((f"{len(full)} listed rows", name_full), (f"{len(limit)} listed rows", name_limit)):
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme="light", timezone_id="Asia/Riyadh")
        ctx.add_init_script("window.__LONG = []; new PerformanceObserver((l) => l.getEntries().forEach((e) => window.__LONG.push(Math.round(e.duration)))).observe({type: 'longtask', buffered: true});")
        page = ctx.new_page()
        page.goto(f"{base}/{name}?table=sources")
        page.wait_for_selector("#grid [role=row]")
        page.wait_for_timeout(600)
        first = page.evaluate("window.__LONG.splice(0)")
        nodes = page.evaluate("[document.querySelectorAll('#grid *').length, document.querySelectorAll('#grid [role=row]').length]")
        header(page, "Stored").locator("span").first.click()
        page.wait_for_timeout(300)
        sort = page.evaluate("window.__LONG.splice(0)")
        choose_filter(page, "Stage", "Under study")
        page.wait_for_timeout(300)
        filt = page.evaluate("window.__LONG.splice(0)")
        out[f"scale {label}"] = {"summary": page.inner_text("#data-summary")[:60], "load long tasks ms": first,
                                 "grid nodes, rows in DOM": nodes, "sort": sort, "filter": filt}
        ctx.close()
    return out


with sync_playwright() as p:
    browser = p.chromium.launch()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        table = Table(browser, tmp)
        with TH.serve(tmp) as base:
            table.base = base
            table.shoot("t01-normal", mark=[(".data-grid-heading h2", 2), ("#data-summary", 3), ("#grid-features summary", 4), ("#data-reload", 5),
                                            ("#grid [role=columnheader] button", 6), ("#grid [role=row] [role=gridcell][data-field=source] a", 7),
                                            ("#grid [role=gridcell][data-field=category]", 8), ("#grid [role=gridcell][data-field=stage] .chip", 9),
                                            ("#grid [role=gridcell][data-field=tables]", 10), ("#grid [role=gridcell][data-field=observations]", 12),
                                            ("#grid [role=gridcell][data-field=last_crawl]", 13)])
            table.shoot("t02-tables-inside-a-source", act=act_parts, mark=[("text=tvtc.gov.sa", 14), ("#grid [role=row][aria-level='2'] [role=gridcell][data-field=source]", 15)])
            table.shoot("t03-filter-open", act=lambda page: open_filter(page, "Stage"))
            table.shoot("t04-filtered", act=act_filtered, mark=[("#grid [data-field=study] a", 11)])
            table.shoot("t05-filtered-to-nothing", act=act_nothing, mark=[("#grid-chips", 28)])
            table.shoot("t06-column-menu", act=act_menu)
            table.shoot("t07-grid-features", act=lambda page: page.locator("#grid-features summary").click())
            table.shoot("t08-loading", how="hold", ready=False, mark=[("#data-summary", 31)])
            table.shoot("t09-refresh-in-progress", how="hold2", act=lambda page: page.locator("#data-reload").click())
            table.shoot("t10-read-failed", stub_opts={"status": 500}, ready=False, mark=[("#data-blocked", 30)])
            table.shoot("t11-engine-down", stub_opts={"fail": "failed to fetch"}, ready=False)
            table.shoot("t12-reload-failed", how="fail2", act=lambda page: (page.locator("#data-reload").click(), page.wait_for_timeout(400)))
            table.shoot("t13-empty", sources=[], ready=False, mark=[("#data-summary", 29)])
            table.shoot("t14-today-real-rows", sources=today)
            table.shoot("t15-limit-1005-sources-end", sources=limit, act=lambda page: scroll_y(page, top=1000000))
            table.shoot("t16-short-window", height=320, act=lambda page: page.locator(".data-grid-exportbar").scroll_into_view_if_needed(), mark=[("#grid-toolbar", 27)])
            table.shoot("t17-longest-text", sources=STRESS, act=lambda page: scroll_to_row(page, LONGEST))
            table.shoot("t18-wrap-long-text", sources=STRESS, act=lambda page: (act_wrap(page), scroll_to_row(page, LONGEST)))
            table.shoot("t19-grouped", act=act_group)
            table.shoot("t20-export-menu", act=act_export)
            table.shoot("t21-sorted-by-stored", act=act_sort)
            table.shoot("t22-older-engine", sources=before, ready=False, mark=[("#data-blocked", 32)])
            table.shoot("t23-columns-2", act=lambda page: (act_parts(page), scroll_to_col(page, "last_error")),
                        mark=[("#grid [role=columnheader][data-field=last_error]", 16), ("#grid [role=columnheader][data-field=scheduled]", 17), ("#grid [role=columnheader][data-field=study_says]", 18)])
            table.shoot("t24-columns-3", act=lambda page: (act_parts(page), scroll_to_col(page, "last_success")),
                        mark=[("#grid [role=columnheader][data-field=last_success]", 19), ("#grid [role=columnheader][data-field=name]", 20), ("#grid [role=columnheader][data-field=name_ar]", 21)])
            table.shoot("t25-edited-1-of-4-tables", sources=planned, how="planned", act=act_ncpd, mark=[("text=1 of 4", 33)])
            table.shoot("t26-github-did-not-answer", how="nogh")
            table.shoot("t27-not-built-and-stopped", act=act_stopped)
            table.shoot("t31-no-list-published", how="nolist")
            table.shoot("t32-github-refused", how="gh500")
            table.shoot("t33-github-unreadable", how="html")
            table.shoot("t36-list-gone-old", how="old")
            table.shoot("t38-schedules-not-read", how="nosched", act=lambda page: page.locator(".source-stages summary").click())
            table.shoot("t39-sorted-by-last-error", act=act_sort_error)
            table.shoot("t40-studies-to-correct", sources=planned, how="notes")
            table.shoot("t41-two-sites-on-one-domain", act=lambda page: scroll_to_row(page, "rak.ae"))
            table.shoot("t42-one-site-two-tables", act=lambda page: scroll_to_row(page, "tenderboard.gov.om"))
            failed = [dict(r, last_run={"status": "failed", "finished_at": "2027-01-01T09:00:00Z", "error_summary": None})
                      if r["source_key"] == "MADAR" else r for r in full]
            table.shoot("t43-failed-without-a-reason", sources=failed, act=act_sort_error)
            table.shoot("c3-grey-glyph", act=lambda page: page.add_style_tag(content=OLD_GLYPH))
            table.shoot("t34-forced-colours", forced_colors="active")
            table.shoot("t35-more-contrast", contrast="more")
            table.shoot("t28-stage-legend-open", act=lambda page: page.locator(".source-stages summary").click())
            table.shoot("t29-columns-4", act=lambda page: scroll_to_col(page, "address"),
                        mark=[("#grid [role=columnheader][data-field=address]", 22), ("#grid [role=columnheader][data-field=country]", 23), ("#grid [role=columnheader][data-field=connector]", 24)])
            table.shoot("t30-columns-5", act=lambda page: scroll_to_col(page, "products"),
                        mark=[("#grid [role=columnheader][data-field=products]", 25)])
            table.shoot("t37-columns-6", act=lambda page: scroll_x(page, -1), mark=[("#grid [role=columnheader][data-field=robots]", 26)])
            table.shoot("c1-plain-count-instead-of-stages", act=act_plain_count)
            table.shoot("c2-no-glyph", act=lambda page: page.add_style_tag(content=".chip svg{display:none!important}"))
            if not ONLY or "measure" in ONLY:
                TH.build_data_page(tmp, TH.stub(sources=full, schedules=schedules) + HOLD, name="m-full.html")
                TH.build_data_page(tmp, TH.stub(sources=limit, schedules=schedules) + HOLD, name="m-limit.html")
                measures["_measured"] = measure(browser, base, "m-full.html", "m-limit.html")
    panel_shots(browser)
    browser.close()

for f in SHOTS.glob("_*.png"):
    f.unlink()
old = {}
target = S / "measures.json"
if target.exists():
    old = json.loads(target.read_text(encoding="utf-8"))
old.update(measures)
target.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
bad = {k: [w for w, v in d.items() if isinstance(v, dict) and (v.get("overflow") or v.get("errors") or v.get("overlaps") or v.get("titles"))]
       for k, d in measures.items() if k != "_measured"}
print("states", len(measures), "with overflow, page errors, overlapping rows or a cut title:", {k: v for k, v in bad.items() if v})
print(json.dumps(measures.get("_measured", {}), ensure_ascii=False)[:4000])
