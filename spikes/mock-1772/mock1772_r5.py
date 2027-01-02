"""Round-5 mock-up for #1772, on 2027-01-02's main. python mock1772_r5.py <worktree> <outdir>

Rendered through tools/panel_harness.py at 320/400/480 px, light and dark. Jobs carry the
engine's own slots (`fetch.sources[key] = {state, kept_pages, stopped_because}`) and the
sources carry `continues_from_job`, exactly as the part-1 engine sends them.
"""
import datetime as dt, json, pathlib, sys

WT = pathlib.Path(sys.argv[1]).resolve()
OUT = pathlib.Path(sys.argv[2]).resolve(); (OUT / "_build").mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(WT / "tools"))
import panel_harness as harness  # noqa: E402
sys.path.insert(0, str(WT))
from scrapex import robots  # noqa: E402
assert pathlib.Path(harness.__file__).resolve().is_relative_to(WT)
assert pathlib.Path(robots.__file__).resolve().is_relative_to(WT)
from playwright.sync_api import sync_playwright  # noqa: E402

NOW = dt.datetime(2026, 10, 20, 13, 0, 0, tzinfo=dt.timezone.utc)
iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
NOW_MS = int(NOW.timestamp() * 1000)
BLOCKED = "5 refusals in a row, last HTTP 429"   # `HttpFetcher` breaker's own short form
ROBOTS_503 = robots.unreachable_brief("HTTP 503")       # the engine's own words, called here
ROBOTS_NO_ANSWER = robots.unreachable_brief("no answer")


def src(key, url, name, **extra):
    base = {"source_key": key, "base_url": url, "source_name": name, "family": "salla-html",
            "active": True, "implemented": True, "observations": 5120, "products": 1880,
            "kept_pages": 0, "kept_at": None, "kept_stale_days": None, "continues_from_job": None}
    base.update(extra)
    return base


def sources(**over):
    rows = {s["source_key"]: dict(s) for s in harness.STRESS_SOURCES}
    rows["elburoj"] = src("elburoj", "https://elburoj.com", "البروج")
    rows["muqawil_org"] = src("muqawil_org", "https://muqawil.org", "Saudi Contractors Authority")
    for key, fields in over.items():
        rows[key].update(fields)
    return list(rows.values())


def job(ref, status, keys, done, total, slots=None, backoff=None, **extra):
    if slots is None and status == "running":
        slots = {keys[0]: {"state": "fetching", "requests": done}}
    if backoff:
        slots = {**slots, keys[0]: {**slots[keys[0]], "backoff": backoff}}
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
    return {"state": "stopped_by_site", "requests": kept, "kept_pages": kept, "stopped_because": why}


def reading(requests, **more):
    return {"state": "fetching", "requests": requests, **more}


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
S["p1-stopped-0-robots"] = dict(jobs=[job("job_p1", "stopped_by_site", ["elburoj"], 0, 640, {"elburoj": stop(0, ROBOTS_503)})],
                                sources=sources())
S["p1-stopped-0-no-answer"] = dict(jobs=[job("job_p1", "stopped_by_site", ["elburoj"], 0, 640, {"elburoj": stop(0, ROBOTS_NO_ANSWER)})],
                                   sources=sources())
S["p1-set-up-a-new-run-pressed"] = dict(jobs=S["p1-stopped-0-robots"]["jobs"], sources=sources(), press="new")
S["p1-pages-over-7-days"] = dict(jobs=[job("job_p1", "stopped_by_site", ["elburoj"], 212, 640, {"elburoj": stop(212)},
                                           created_at="2026-10-09T11:40:00Z", started_at="2026-10-09T11:40:02Z", finished_at="2026-10-09T12:58:00Z")],
                                 sources=sources(elburoj={"kept_pages": 212, "kept_stale_days": 11, "continues_from_job": "job_p1"}))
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
S["p1-two-sites-one-continues"] = dict(
    jobs=[job("job_p1", "stopped_by_site", ["elburoj", "muqawil_org"], 249, 1578,
              {"elburoj": stop(212), "muqawil_org": stop(37, "5 refusals in a row, last HTTP 403")})],
    sources=sources(elburoj={"kept_pages": 212, "continues_from_job": "job_p1"}))
S["p1-two-sites-stopped-long-domain"] = dict(
    jobs=[job("job_p1", "stopped_by_site", ["LONG_AR", "elburoj"], 249, 1578, {"LONG_AR": stop(37), "elburoj": stop(212)})],
    sources=sources(elburoj={"kept_pages": 212, "continues_from_job": "job_p1"}, LONG_AR={"kept_pages": 37, "continues_from_job": "job_p1"}))
S["p1-continued-then-cancelled"] = dict(
    jobs=[job("job_c1", "cancelled", ["elburoj"], 0, 640, {"elburoj": {"state": "fetching", "requests": 0}},
              created_at="2026-10-20T12:59:00Z", started_at="2026-10-20T12:59:02Z", finished_at="2026-10-20T12:59:30Z"),
          job("job_p1", "stopped_by_site", ["elburoj"], 212, 640, {"elburoj": stop(212)})],
    sources=sources(elburoj={"kept_pages": 212}))
S["p1-older-row-past-tense"] = dict(jobs=[job("job_new", "stopped_by_site", ["elburoj"], 300, 640, {"elburoj": stop(300)},
                                              created_at="2026-10-21T06:00:00Z", started_at="2026-10-21T06:00:02Z", finished_at="2026-10-21T07:10:00Z"),
                                          job("job_p1", "stopped_by_site", ["elburoj"], 212, 640, {"elburoj": stop(212)}),
                                          job("job_p0", "stopped_by_site", ["elburoj"], 0, 640, {"elburoj": stop(0, ROBOTS_503)},
                                              created_at="2026-10-19T11:40:00Z", started_at="2026-10-19T11:40:02Z", finished_at="2026-10-19T11:41:00Z")],
                                    sources=sources(elburoj={"kept_pages": 300, "continues_from_job": "job_new"}))
RUNNING = [job("job_p1", "running", ["elburoj"], 212, 640)]
NOW_RUNS = job("job_c1", "running", ["elburoj"], 240, 640, created_at="2026-10-20T12:59:00Z", started_at="2026-10-20T12:59:02Z")
S["p1-live-running-to-stopped"] = dict(jobs=RUNNING, sources=sources(elburoj={"kept_pages": 212}),
                                       then=[S["p1-stopped-212"]["jobs"][0]], then_sources=sources(**CONT))
S["p1-live-continued-run-completes"] = dict(
    jobs=[NOW_RUNS, S["p1-stopped-212"]["jobs"][0]], sources=sources(elburoj={"kept_pages": 240}),
    then=[{**NOW_RUNS, "status": "completed", "finished_at": "2026-10-20T13:00:00Z",
           "fetch": {**NOW_RUNS["fetch"], "sources": {"elburoj": {"state": "done", "requests": 640}}}},
          S["p1-stopped-212"]["jobs"][0]], then_sources=sources())
S["p1-engine-goes-down-with-rows"] = dict(
    jobs=[job("job_r1", "running", ["muqawil_org"], 640, 938), S["p1-stopped-212"]["jobs"][0]], sources=sources(**CONT), then="down")
S["p1-continue-accepted"] = dict(jobs=S["p1-stopped-212"]["jobs"], sources=sources(**CONT), press="200")
S["p1-continue-no-answer"] = dict(jobs=S["p1-stopped-212"]["jobs"], sources=sources(**CONT), press="silent")
S["p1-one-stopped-while-it-runs"] = dict(jobs=[job("job_p1", "running", ["elburoj", "muqawil_org"], 832, 1578,
                                                   {"elburoj": stop(212), "muqawil_org": reading(620)})],
                                         sources=sources(elburoj={"kept_pages": 212}))
S["p1-run-page-while-it-runs"] = dict(jobs=RUNNING, sources=sources(elburoj={"kept_pages": 212, "kept_at": "2026-10-20T12:58:00Z"}), view="run")
S["p1-continue-in-flight"] = dict(jobs=S["p1-stopped-212"]["jobs"], sources=sources(**CONT), press="hang")
S["p1-continue-refused"] = dict(jobs=S["p1-stopped-212"]["jobs"], sources=sources(**CONT), press="409")
S["p1-sources-row"] = dict(jobs=[], sources=sources(elburoj={"kept_pages": 212, "kept_at": "2026-10-20T12:58:00Z",
                                                             "continues_from_job": "job_p1"}), view="run")
S["p1-sources-row-over-7-days"] = dict(jobs=[], sources=sources(elburoj={"kept_pages": 212, "kept_at": "2026-10-09T12:58:00Z",
                                       "kept_stale_days": 11, "continues_from_job": "job_p1"}), view="run")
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
S["p2-one-of-two-waits"] = dict(jobs=[job("job_a6", "running", ["elburoj", "muqawil_org"], 832, 1578,
    {"elburoj": reading(212, backoff=wait("refused", 150, 3, http_status=429)), "muqawil_org": reading(620)})])
S["p2-two-of-two-wait"] = dict(jobs=[job("job_a6", "running", ["elburoj", "muqawil_org"], 832, 1578,
    {"elburoj": reading(212, backoff=wait("refused", 150, 3, http_status=429)),
     "muqawil_org": reading(620, backoff=wait("told_to_wait", 552, 12))})])
S["p2-one-slowed-of-two"] = dict(jobs=[job("job_a7", "running", ["elburoj", "muqawil_org"], 832, 1578,
    {"elburoj": reading(212), "muqawil_org": reading(620, backoff={"reason": "slowed", "in_flight": 1, "from_in_flight": 2})})])
S["p2-mini-player-open"] = dict(jobs=S["p2-refused-429"]["jobs"], open_mini=True)
S["p2-slowed"] = dict(jobs=[job("job_a5", "running", ["muqawil_org"], 640, 938, backoff={"reason": "slowed", "in_flight": 1, "from_in_flight": 2})])
S["p2-short-320-high"] = dict(jobs=S["p2-bot-check-42min-long-name"]["jobs"], height=320)
S["p2-engine-down"] = dict(jobs=S["p2-refused-429"]["jobs"], engine_up=False)
S["p2-live-tick-running-to-waiting"] = dict(jobs=[job("job_a1", "running", ["elburoj"], 212, 640)],
                                            then=[job("job_a1", "running", ["elburoj"], 212, 640, backoff=wait("refused", 150, 3, http_status=429))])

# E4a (part 4): the notice where the panel opens, the shared .admonition, Supabase's callout
# (Admonition.tsx@86c813ec), role="alert", its actions named by what they act on. Its words
# are the panel's own (`noticeWords`), written from these jobs and these sources.
S["p4-notice-one"] = dict(jobs=S["p1-stopped-212"]["jobs"], sources=sources(**CONT), notice=True, view="welcome")
S["p4-notice-no-page-kept"] = dict(jobs=S["p1-stopped-0-robots"]["jobs"], sources=sources(), notice=True, view="welcome")
S["p4-notice-one-job-two-sites"] = dict(jobs=S["p1-two-sites-stopped"]["jobs"], sources=S["p1-two-sites-stopped"]["sources"], notice=True, view="welcome")
S["p4-notice-three"] = dict(jobs=[S["p1-stopped-212"]["jobs"][0],
                                  job("job_p2", "stopped_by_site", ["muqawil_org"], 37, 938, {"muqawil_org": stop(37)}),
                                  job("job_p3", "stopped_by_site", ["SHORT"], 0, 100, {"SHORT": stop(0, ROBOTS_503)})],
                            sources=sources(elburoj={"kept_pages": 212, "continues_from_job": "job_p1"},
                                            muqawil_org={"kept_pages": 37, "continues_from_job": "job_p2"}), notice=True, view="welcome")
# E5 (part 3): in the governor's own unit, pages at a time; and nothing learned yet
# The ceiling is the engine's own figure for the site; a site read one page at a time says nothing.
S["p3-pace-in-settings"] = dict(jobs=[], sources=sources(SHORT={"most_at_once": 4}), editor=4)

# The same rows in forced colours and with more contrast, and the page's end at 320 px high.
S["p1-forced-colours"] = dict(jobs=[S["p2-refused-429"]["jobs"][0], S["p1-two-sites-stopped"]["jobs"][0]],
                              sources=S["p1-two-sites-stopped"]["sources"], media={"forced_colors": "active"})
S["p1-more-contrast"] = dict(jobs=S["p1-forced-colours"]["jobs"], sources=S["p1-two-sites-stopped"]["sources"], media={"contrast": "more"})
S["p1-short-scrolled-to-the-end"] = dict(jobs=S["p1-older-row-past-tense"]["jobs"], sources=S["p1-older-row-past-tense"]["sources"], height=320, end=True)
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
NOTICE_JS = """async (jobs) => {
  const {title, body, about} = await window.__mockNotice(jobs);
  const actions = [`Show in Jobs: ${about}`, `Dismiss: the notice about ${about}`];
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
EDITOR_JS = """(most) => {
  const sentence = `Each run starts at 1 page at a time from this site and widens up to ${most} while it answers cleanly. The minimum seconds above still applies.`;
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
      window.__posted = JSON.parse(options.body);
      if (mode === 'hang') return new Promise(() => {});
      if (mode === 'silent') return Promise.reject(new TypeError('Failed to fetch'));
      if (mode === '200') {
        ROUTES['/api/jobs'].jobs = [window.__continued, ...ROUTES['/api/jobs'].jobs];
        for (const s of ROUTES['/api/sources'].sources) if (s.source_key === 'elburoj') s.continues_from_job = null;
        return Promise.resolve({ok: true, status: 200, json: async () => ({job_ref: 'job_c1'})});
      }
      return Promise.resolve({ok: false, status: 409, statusText: 'Conflict',
        json: async () => ({detail: 'elburoj has no kept pages to continue from. Start a new run instead.'})});
    }
    return real(url, options);
  };
}"""


# A live change: what the panel does when the next reads answer differently, what its live
# regions say meanwhile, and where the focus and the page's nodes are afterwards.
LIVE_JS = """async ([next, sources]) => {
  const said = [];
  const watch = new MutationObserver((records) => records.forEach((r) => {
    const region = (r.target.nodeType === 1 ? r.target : r.target.parentElement)?.closest('[aria-live="polite"], [role="status"], [role="alert"]');
    if (region && region.textContent.trim()) said.push((region.id || region.className) + ': ' + region.textContent.trim());
  }));
  watch.observe(document.body, {subtree: true, childList: true, characterData: true});
  const button = document.querySelector('[data-part="primary"]:not(.hidden) button:not(.hidden)');
  button?.focus();
  if (next === 'down') window.fetch = () => Promise.reject(new TypeError('Failed to fetch'));
  else {
    ROUTES['/api/jobs'].jobs = next;
    if (sources) ROUTES['/api/sources'].sources = sources;
  }
  await new Promise((r) => setTimeout(r, 5200));
  watch.disconnect();
  return {said, focus: document.activeElement?.getAttribute('aria-label') || document.activeElement?.tagName};
}"""


def shoot(browser, name, cfg, theme, width):
    stub = harness.stub(sources=cfg.get("sources", sources()), jobs=cfg["jobs"],
                        engine_up=cfg.get("engine_up", True), schedules=cfg.get("schedules"))
    page_file = harness.build_page(OUT / "_build", stub, name=f"{name}-{theme}-{width}.html")
    page = browser.new_page(viewport={"width": width, "height": cfg.get("height", 760)},
                            color_scheme=theme, timezone_id="Asia/Riyadh", **cfg.get("media", {}))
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
        page.evaluate(NOTICE_JS, cfg["jobs"])
    if cfg.get("end"):
        page.evaluate("() => { const all = document.querySelectorAll('#jobs-list [data-continue], #jobs-list [data-part=note]'); all[all.length - 1].scrollIntoView({block: 'end'}); }")
    live = None
    if cfg.get("then"):
        live = page.evaluate(LIVE_JS, [cfg["then"], cfg.get("then_sources")])
    if cfg.get("press"):
        page.evaluate("(job) => { window.__continued = job; }", NOW_RUNS)
        page.evaluate(PRESS_JS, cfg["press"])
        page.focus("[data-continue]")
        page.keyboard.press("Enter")
        page.wait_for_timeout(900)
        live = page.evaluate("""() => ({focus: document.activeElement?.getAttribute('aria-label') || document.activeElement?.id,
          posted: window.__posted, said: document.getElementById('jobs-announce').textContent,
          selected: [...document.querySelectorAll('#sites input:checked')].map((i) => i.dataset.key)})""")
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
      disabled: [...document.querySelectorAll('[data-continue]')].map((b) => b.getAttribute('aria-disabled')),
      mini: [document.getElementById('mini-title')?.innerText, document.getElementById('mini-pct')?.innerText, document.getElementById('mini-sub')?.textContent, document.getElementById('mini-bar')?.style.width],
      activity: [document.getElementById('act-state')?.innerText, document.getElementById('act-error')?.innerText],
      warnWord: (() => { const s = document.querySelector('[data-part="statusline"] .job-status'); if (!s) return null;
        let bg = s; while (bg && getComputedStyle(bg).backgroundColor === 'rgba(0, 0, 0, 0)') bg = bg.parentElement;
        return [getComputedStyle(s).color, getComputedStyle(s.querySelector('.sx-icon')).color, bg ? getComputedStyle(bg).backgroundColor : null]; })(),
      touching: [...document.querySelectorAll('.admonition-actions')].map(r => { const b = [...r.children].map(x => x.getBoundingClientRect()); return b.length > 1 ? Math.round(b[1].left - b[0].right) : null; }),
      chip: [...document.querySelectorAll('[data-resume]')].map(b => b.innerText),
    })""")
    info["live"] = live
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
        print(k, "|", v["status"], "|", v["note"], "|", v["timer"], "|", v["buttons"], "|", v["refusal"], "|", v["mini"], "|", v["chip"], "|", v["activity"], "|", v["warnWord"], "|", v["touching"], "|", v["live"], "|", v["disabled"])
