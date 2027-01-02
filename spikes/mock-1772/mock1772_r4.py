"""Round-4 mock-up for #1772, on 2027-01-02's main. python mock1772_r4.py <worktree> <outdir>

Rendered through tools/panel_harness.py at 320/400/480 px, light and dark. Jobs carry the
engine's own slots (`fetch.sources[key] = {state, kept_pages, stopped_because}`) and the
sources carry `continues_from_job`, exactly as the part-1 engine sends them.
"""
import datetime as dt, json, pathlib, sys

WT = pathlib.Path(sys.argv[1]).resolve()
OUT = pathlib.Path(sys.argv[2]).resolve(); (OUT / "_build").mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(WT / "tools"))
import panel_harness as harness  # noqa: E402
assert pathlib.Path(harness.__file__).resolve().is_relative_to(WT)
from playwright.sync_api import sync_playwright  # noqa: E402

NOW = dt.datetime(2026, 10, 20, 13, 0, 0, tzinfo=dt.timezone.utc)
iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
NOW_MS = int(NOW.timestamp() * 1000)
BLOCKED = "5 refusals in a row, last HTTP 429"   # `HttpFetcher` breaker's own short form


def src(key, url, name, **extra):
    base = {"source_key": key, "base_url": url, "source_name": name, "family": "salla-html",
            "active": True, "implemented": True, "observations": 5120, "products": 1880,
            "kept_pages": 0, "kept_at": None, "continues_from_job": None}
    base.update(extra)
    return base


def sources(**over):
    rows = {s["source_key"]: dict(s) for s in harness.STRESS_SOURCES}
    rows["elburoj"] = src("elburoj", "https://elburoj.com", "البروج")
    rows["muqawil_org"] = src("muqawil_org", "https://muqawil.org", "Saudi Contractors Authority")
    for key, fields in over.items():
        rows[key].update(fields)
    return list(rows.values())


def job(ref, status, keys, done, total, slots=None, **extra):
    base = {"job_ref": ref, "job_kind": "crawl", "status": status, "run_mode": "update",
            "source_keys": keys, "current_source_key": keys[0],
            "stage": "fetching" if status == "running" else None,
            "progress": {"done": 0, "total": len(keys), "unit": "source(s)"},   # the engine counts sources
            "fetch": {"requests": done, "expected": None, "basis": None, "as_of": None,
                      "unknown_sources": [], "sources": slots or {}},
            "queued_behind": None, "counters": {"sources": slots or {}},
            "created_at": "2026-10-20T11:40:00Z", "started_at": "2026-10-20T11:40:02Z",
            "finished_at": None if status == "running" else "2026-10-20T12:58:00Z",
            "last_heartbeat_at": iso(NOW), "error_summary": None, "__now": NOW_MS}
    base.update(extra)
    return base


def stop(kept, why=BLOCKED):
    return {"state": "stopped_by_site", "kept_pages": kept, "stopped_because": why}


def wait(reason, next_in_s, since_min, **more):
    return {"reason": reason, "next_attempt_at": iso(NOW + dt.timedelta(seconds=next_in_s)),
            "refused_since": iso(NOW - dt.timedelta(minutes=since_min)), **more}


SCHED = {"schedules": [{"source_key": "elburoj", "frequency": "daily", "run_at": "09:00",
                        "enabled": True, "next_run_at": "2026-10-21T06:00:00Z"}]}
SCHED_OFF = {"schedules": [{"source_key": "elburoj", "frequency": "daily", "run_at": "09:00",
                            "enabled": False, "next_run_at": "2026-10-21T06:00:00Z"}]}
CONT = {"elburoj": {"kept_pages": 212, "continues_from_job": "job_p1"}}

S = {}
# ---- part 1: a site's stop ----------------------------------------------------------
S["p1-stopped-212"] = dict(jobs=[job("job_p1", "stopped_by_site", ["elburoj"], 212, 640, {"elburoj": stop(212)})],
                           sources=sources(**CONT))
S["p1-stopped-1-page"] = dict(jobs=[job("job_p1", "stopped_by_site", ["elburoj"], 1, 640, {"elburoj": stop(1)})],
                              sources=sources(elburoj={"kept_pages": 1, "continues_from_job": "job_p1"}))
S["p1-stopped-0-robots"] = dict(jobs=[job("job_p1", "stopped_by_site", ["elburoj"], 0, 640, {"elburoj": stop(
    0, "robots.txt at https://elburoj.com/robots.txt could not be reached (HTTP 503), so the whole site is treated as disallowed (RFC 9309 2.3.1.4)")})],
                                sources=sources())
S["p1-scheduled"] = dict(jobs=[job("job_p1", "stopped_by_site", ["elburoj"], 212, 640, {"elburoj": stop(212)})],
                         sources=sources(**CONT), schedules=SCHED)
S["p1-schedule-switched-off"] = dict(jobs=[job("job_p1", "stopped_by_site", ["elburoj"], 212, 640, {"elburoj": stop(212)})],
                                     sources=sources(**CONT), schedules=SCHED_OFF)
S["p1-three-sites-one-stopped"] = dict(jobs=[job("job_p1", "partially_completed", ["elburoj", "muqawil_org", "SHORT"], 1790, 2218,
                                                 {"elburoj": stop(212), "muqawil_org": {"state": "done"}, "SHORT": {"state": "done"}})],
                                       sources=sources(**CONT))
S["p1-two-sites-stopped"] = dict(jobs=[job("job_p1", "stopped_by_site", ["elburoj", "muqawil_org"], 249, 1578,
                                           {"elburoj": stop(212), "muqawil_org": stop(37, "5 refusals in a row, last HTTP 403")})],
                                 sources=sources(elburoj={"kept_pages": 212, "continues_from_job": "job_p1"},
                                                 muqawil_org={"kept_pages": 37, "continues_from_job": "job_p1"}))
S["p1-older-row-past-tense"] = dict(jobs=[job("job_new", "stopped_by_site", ["elburoj"], 300, 640, {"elburoj": stop(300)},
                                              created_at="2026-10-21T06:00:00Z", started_at="2026-10-21T06:00:02Z", finished_at="2026-10-21T07:10:00Z"),
                                          job("job_p1", "stopped_by_site", ["elburoj"], 212, 640, {"elburoj": stop(212)})],
                                    sources=sources(elburoj={"kept_pages": 300, "continues_from_job": "job_new"}))
S["p1-continue-in-flight"] = dict(jobs=S["p1-stopped-212"]["jobs"], sources=sources(**CONT), press="hang")
S["p1-continue-refused"] = dict(jobs=S["p1-stopped-212"]["jobs"], sources=sources(**CONT), press="409")
S["p1-sources-row"] = dict(jobs=[], sources=sources(elburoj={"kept_pages": 212, "kept_at": "2026-10-20T12:58:00Z",
                                                             "continues_from_job": "job_p1"}), view="run")
# ---- part 2: the wait ----------------------------------------------------------------
S["p2-refused-429"] = dict(jobs=[job("job_a1", "running", ["elburoj"], 212, 640, backoff=wait("refused", 150, 3, http_status=429))])
S["p2-refused-429"]["jobs"][0]["fetch"].update(expected=640, basis="estimate", as_of="2026-10-18")   # the others: total not known
S["p2-told-to-wait"] = dict(jobs=[job("job_a2", "running", ["muqawil_org"], 620, 938, backoff=wait("told_to_wait", 552, 1))])
S["p2-bot-check-42min-long-name"] = dict(jobs=[job("job_a3", "running", ["LONG_AR"], 37, 410, backoff=wait("challenged", 1385, 42))])
S["p2-past-an-hour"] = dict(jobs=[job("job_a3", "running", ["elburoj"], 212, 640, backoff=wait("refused", 640, 61, http_status=429))])
S["p2-retrying-soon"] = dict(jobs=[job("job_a4", "running", ["elburoj"], 212, 640, backoff=wait("refused", -40, 5, http_status=503))])
S["p2-told-to-wait-12min"] = dict(jobs=[job("job_a2", "running", ["muqawil_org"], 620, 938, backoff=wait("told_to_wait", 552, 12))])
S["p2-exactly-60min"] = dict(jobs=[job("job_a3", "running", ["elburoj"], 212, 640, backoff=wait("refused", 640, 60, http_status=429))])
S["p2-slowed-at-the-floor"] = dict(jobs=[job("job_a5", "running", ["muqawil_org"], 640, 938, backoff={"reason": "slowed", "in_flight": 1, "from_in_flight": 1})])
S["p2-mini-player-open"] = dict(jobs=S["p2-refused-429"]["jobs"], open_mini=True)
S["p2-slowed"] = dict(jobs=[job("job_a5", "running", ["muqawil_org"], 640, 938, backoff={"reason": "slowed", "in_flight": 1, "from_in_flight": 2})])
S["p2-short-320-high"] = dict(jobs=S["p2-bot-check-42min-long-name"]["jobs"], height=320)
S["p2-engine-down"] = dict(jobs=S["p2-refused-429"]["jobs"], engine_up=False)
S["p2-live-tick-running-to-waiting"] = dict(jobs=[job("job_a1", "running", ["elburoj"], 212, 640)],
                                            then=[job("job_a1", "running", ["elburoj"], 212, 640, backoff=wait("refused", 150, 3, http_status=429))])

# E4a (part 4): the notice where the panel opens, the shared .admonition, Supabase's callout
# (Admonition.tsx@86c813ec), role="alert", its actions named by what they act on.
NOTICE_ONE = ("A crawl stopped", "The crawl of elburoj.com stopped: 5 refusals in a row, last HTTP 429. "
              "212 pages kept; Jobs has Continue.",
              ["Show in Jobs: elburoj.com", "Dismiss: the notice about elburoj.com"])
NOTICE_TWO_SITES = ("A crawl stopped on 2 sites", "Stopped by elburoj.com (212 pages kept) and muqawil.org (37 pages kept). "
                    "Jobs has Continue for each.",
                    ["Show in Jobs: this crawl", "Dismiss: the notice about this crawl"])
NOTICE_MANY = ("3 crawls stopped", "Stopped by elburoj.com, muqawil.org and 1 more site. Pages are kept where any "
               "were fetched; Jobs has Continue for each.",
               ["Show in Jobs: 3 crawls", "Dismiss: the notice about 3 crawls"])
S["p4-notice-one"] = dict(jobs=S["p1-stopped-212"]["jobs"], sources=sources(**CONT), notice=NOTICE_ONE, view="welcome")
S["p4-notice-one-job-two-sites"] = dict(jobs=S["p1-two-sites-stopped"]["jobs"], sources=S["p1-two-sites-stopped"]["sources"], notice=NOTICE_TWO_SITES, view="welcome")
S["p4-notice-three"] = dict(jobs=S["p1-stopped-212"]["jobs"], sources=sources(**CONT), notice=NOTICE_MANY, view="welcome")
# E5 (part 3): in the governor's own unit, pages at a time; and nothing learned yet
S["p3-pace-in-settings"] = dict(jobs=[], sources=sources(), editor="Each run starts at 1 page at a time from this site and "
                                "widens up to 4 while it answers cleanly.")

# Activity on Run (#1074, #1896 landed after round 3): the same words, no Continue there.
S["p1-activity-stopped"] = dict(jobs=S["p1-stopped-212"]["jobs"], sources=sources(**CONT), view="run", activity=True)
S["p2-activity-waiting"] = dict(jobs=S["p2-refused-429"]["jobs"], view="run", activity=True)

MARKERS = """() => {
  const first = (sel) => [...document.querySelectorAll(sel)].find((e) => e.offsetParent);
  const marks = [['1', first('[data-part="statusline"]')], ['2', first('[data-part="note"]')],
    ['3', document.getElementById('mini-pct')], ['4', first('[data-continue]') || first('[data-part="primary"] button:not(.hidden)')],
    ['5', first('.admonition.mock-notice')], ['6', first('.fieldset .admonition')], ['9', first('#act-error')],
    ['7', first('[role="timer"]')], ['8', first('[data-resume]')]];
  for (const [n, el] of marks) {
    if (!el || !el.offsetParent) continue;
    const r = el.getBoundingClientRect();
    const dot = document.createElement('span');
    dot.textContent = n;
    dot.style.cssText = `position:fixed;left:${Math.max(0, r.left - 9)}px;top:${r.top - 7}px;width:15px;height:15px;`
      + 'border-radius:50%;background:#7c3aed;color:#fff;font:700 10px/15px system-ui;text-align:center;z-index:99999';
    document.body.append(dot);
  }
}"""
NOTICE_JS = """([title, body, actions]) => {
  const host = document.querySelector('main') || document.body;
  const box = document.createElement('div');
  box.className = 'admonition mock-notice'; box.setAttribute('role', 'alert'); box.setAttribute('aria-label', 'Note');
  box.innerHTML = '<span class="admonition-icon" aria-hidden="true"><svg class="sx-icon"><use href="#material-pause-circle"></use></svg></span>'
    + '<div class="admonition-text"><p class="admonition-title"></p><p class="admonition-description"></p><div class="admonition-actions"></div></div>';
  box.querySelector('.admonition-title').textContent = title;
  box.querySelector('.admonition-description').textContent = body;
  for (const a of actions) { const b = document.createElement('button'); b.type = 'button'; b.className = 'ghost'; b.textContent = a.split(':')[0]; b.setAttribute('aria-label', a); box.querySelector('.admonition-actions').append(b); }
  host.prepend(box);
}"""
EDITOR_JS = """(sentence) => {
  const field = document.getElementById('source-edit-pace').closest('.fieldset');
  const box = document.createElement('div'); box.className = 'admonition';
  box.innerHTML = '<div class="admonition-text"><p class="admonition-description"></p></div>';
  box.querySelector('p').textContent = sentence;
  field.append(box);
  box.scrollIntoView({block: 'center'});
}"""
PRESS_JS = """(mode) => {
  if (mode === '409') for (const s of ROUTES['/api/sources'].sources) { s.kept_pages = 0; s.continues_from_job = null; }
  const real = window.fetch;
  window.fetch = (url, options) => {
    if (String(url).endsWith('/api/jobs') && options && options.method === 'POST') {
      if (mode === 'hang') return new Promise(() => {});
      return Promise.resolve({ok: false, status: 409, statusText: 'Conflict',
        json: async () => ({detail: 'elburoj has no kept pages to continue from. Start a new run instead.'})});
    }
    return real(url, options);
  };
}"""


def shoot(browser, name, cfg, theme, width):
    stub = harness.stub(sources=cfg.get("sources", sources()), jobs=cfg["jobs"],
                        engine_up=cfg.get("engine_up", True), schedules=cfg.get("schedules"))
    page_file = harness.build_page(OUT / "_build", stub, name=f"{name}-{theme}-{width}.html")
    page = browser.new_page(viewport={"width": width, "height": cfg.get("height", 760)},
                            color_scheme=theme, timezone_id="Asia/Riyadh")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(f"""{{ const D = Date, off = {NOW_MS} - D.now();
      window.Date = class extends D {{ constructor(...a) {{ if (a.length) super(...a); else super(D.now() + off); }}
        static now() {{ return D.now() + off; }} }}; }}""")
    page.goto(page_file.as_uri())
    harness.wait_until_settled(page)
    view = cfg.get("view", "jobs")
    if cfg.get("editor"):
        page.click('nav.side-rail button[data-view="sources"]'); page.wait_for_timeout(300)
        page.click('[data-edit-source="SHORT"]'); page.wait_for_timeout(500)
        page.evaluate(EDITOR_JS, cfg["editor"])
    elif view not in ("welcome",):
        page.click(f'nav.side-rail button[data-view="{view}"]')
        page.wait_for_selector(f"#view-{view}", state="visible")
        page.wait_for_timeout(500)
    if view == "run":
        page.evaluate("document.querySelector('[data-resume=elburoj]')?.scrollIntoView({block: 'center'})")
    if cfg.get("activity"):   # drawn by the panel's own renderActivity, through the mock's hook
        page.evaluate("(job) => { clearTimeout(window.__t); window.__mockRenderActivity(job); document.getElementById('activity').scrollIntoView({block: 'center'}); }", cfg["jobs"][0])
        page.wait_for_timeout(150)
    if cfg.get("open_mini"):
        page.click("#miniplayer summary")
        page.wait_for_timeout(200)
    if cfg.get("notice"):
        page.evaluate(NOTICE_JS, list(cfg["notice"]))
    if cfg.get("then"):
        page.evaluate("(jobs) => { window.__stubJobs = jobs; }", cfg["then"])
        announced = page.evaluate("""async (next) => {
          const real = window.fetch;
          window.fetch = (url, o) => String(url).includes('/api/jobs') && !(o && o.method === 'POST')
            ? Promise.resolve({ok: true, status: 200, json: async () => ({jobs: next})}) : real(url, o);
          await new Promise(r => setTimeout(r, 2200));
          return document.getElementById('jobs-announce').textContent;
        }""", cfg["then"])
        errors.append(f"ANNOUNCED: {announced!r}")
    if cfg.get("press"):
        page.evaluate(PRESS_JS, cfg["press"])
        page.click("[data-continue]")
        page.wait_for_timeout(600)
    page.evaluate(MARKERS)
    path = OUT / f"{name}-{theme}-{width}.png"
    page.screenshot(path=str(path))
    info = page.evaluate("""() => ({
      overflow: document.documentElement.scrollWidth > innerWidth,
      note: [...document.querySelectorAll('[data-part="note"]')].filter(n => !n.classList.contains('hidden')).map(n => n.innerText),
      timer: [...document.querySelectorAll('[role="timer"]')].map(n => n.innerText),
      buttons: [...document.querySelectorAll('[data-continue]')].map(b => [b.innerText, b.getAttribute('aria-label')]),
      status: [...document.querySelectorAll('[data-part="statusline"]')].map(n => n.innerText),
      refusal: [...document.querySelectorAll('[data-part="refusal"]')].filter(n => !n.classList.contains('hidden')).map(n => n.innerText),
      mini: [document.getElementById('mini-title')?.innerText, document.getElementById('mini-pct')?.innerText, document.getElementById('mini-sub')?.textContent, document.getElementById('mini-bar')?.style.width],
      activity: [document.getElementById('act-state')?.innerText, document.getElementById('act-error')?.innerText],
      warnWord: (() => { const s = document.querySelector('[data-part="statusline"] .job-status'); if (!s) return null;
        let bg = s; while (bg && getComputedStyle(bg).backgroundColor === 'rgba(0, 0, 0, 0)') bg = bg.parentElement;
        return [getComputedStyle(s).color, getComputedStyle(s.querySelector('.sx-icon')).color, bg ? getComputedStyle(bg).backgroundColor : null]; })(),
      touching: [...document.querySelectorAll('.admonition-actions')].map(r => { const b = [...r.children].map(x => x.getBoundingClientRect()); return b.length > 1 ? Math.round(b[1].left - b[0].right) : null; }),
      chip: [...document.querySelectorAll('[data-resume]')].map(b => b.innerText),
    })""")
    page.close()
    return path, errors, info


def sheet(browser, name, theme, shots):
    imgs = "".join(f'<figure><figcaption>{w}px</figcaption><img src="{p.as_uri()}"></figure>' for w, p in shots)
    html = OUT / f"_sheet-{name}-{theme}.html"
    html.write_text(f"""<!doctype html><meta charset=utf-8><style>body{{margin:0;padding:16px;display:flex;gap:16px;
      align-items:flex-start;background:{'#111' if theme == 'dark' else '#eee'};font:12px system-ui;color:{'#ddd' if theme == 'dark' else '#333'}}}
      figure{{margin:0}} img{{display:block;border:1px solid #888}}</style>
      <h3 style="writing-mode:vertical-rl;margin:0">{name} · {theme}</h3>{imgs}""", encoding="utf-8")
    page = browser.new_page(viewport={"width": 1320, "height": 820})
    page.goto(html.as_uri()); page.wait_for_timeout(200)
    page.screenshot(path=str(OUT / f"{name}-{theme}.png"), full_page=True); page.close()


report = {}
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for name, cfg in S.items():
        if len(sys.argv) > 3 and name not in sys.argv[3:]: continue
        for theme in ("light", "dark"):
            shots = []
            for width in (320, 400, 480):
                path, errors, info = shoot(browser, name, cfg, theme, width)
                shots.append((width, path))
                report[f"{name}/{theme}/{width}"] = {"errors": errors, **info}
            sheet(browser, name, theme, shots)
    browser.close()
(OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
bad = {k: v for k, v in report.items() if v["overflow"] or [e for e in v["errors"] if not e.startswith("ANNOUNCED")]}
print("renders", len(report), "| with page errors or overflow:", len(bad))
for k, v in bad.items():
    print("BAD", k, v["errors"][:2], "overflow" if v["overflow"] else "")
for k, v in report.items():
    if k.endswith("/light/400"):
        print(k, "|", v["status"], "|", v["note"], "|", v["timer"], "|", v["buttons"], "|", v["refusal"], "|", v["mini"], "|", v["chip"], "|", v["activity"], "|", v["warnWord"], "|", v["touching"], "|", [e for e in v["errors"] if e.startswith("ANN")])
