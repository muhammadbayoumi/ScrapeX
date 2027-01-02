"""Mock-ups for #1834: the Manage account backup card in every state, through the
real panel harness, at 320/400/480 px, light and dark, three widths side by side.

usage: python mockup_backup.py <checkout> <out dir> [state ...]
The checkout's own tools/panel_harness.py and extension/ are used, so pointing it
at a main worktree draws BEFORE and at the study branch draws AFTER.
"""
import asyncio
import json
import re
import sys
import tempfile
from pathlib import Path

checkout, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
only = set(sys.argv[3:])
sys.path.insert(0, str(checkout / "tools"))
import panel_harness as harness  # noqa: E402
assert Path(harness.__file__).resolve().is_relative_to(checkout.resolve()), harness.__file__
from playwright.async_api import async_playwright  # noqa: E402

out_dir.mkdir(parents=True, exist_ok=True)
WIDTHS = (320, 400, 480)
HEIGHT = 720
AT_ONCE = 6          # pages open together in the one browser
ACCOUNT = {"name": "Muhammad Bayoumi", "email": "owner@example.com",
           "picture": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAf"
                      "FcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="}
STARTED = "2026-10-26T05:14:43Z"

# His backup of 2026-10-26 05:14Z, as the engine described it.
BUNDLE = {
    "name": "scrapex-bundle-20261026-051443.zip", "bytes": 903717178,
    "sha256": "a" * 64, "files": 84, "uncompressed_bytes": 2646990179,
    "created_at": "2026-10-26T05:17:21Z", "engine_version": "0.4.71",
    "bundle_format": 1,
    "panel_pack": {"name": "scrapex-bundle-20261026-051443-panel.jsonl.gz",
                   "bytes": 4728610, "sha256": "c" * 64},
    "light": {"light_format": 1,
              "parts_file": {"name": "scrapex-bundle-20261026-051443-light.gz",
                             "bytes": 17386940, "sha256": "b" * 64},
              "tables": [], "faults": []},
    "light_error": None,
}
# His own sources, as the manifest names them, and the harness's contractors dataset.
sys.path.insert(0, str(checkout))
from scrapex.config import load_manifest  # noqa: E402
SOURCES = [{"source_key": s.source_key, "source_name": s.source_name,
            "base_url": s.base_url, "family": "generic", "active": True,
            "implemented": True, "observations": 1, "products": 1}
           for s in load_manifest().sources]
SOURCES += [s for s in harness.STRESS_SOURCES if s.get("kind") == "dataset"]
DRIVE = {"folder": "folder-1", "files": [
    {"id": "p1", "name": "latest.json", "createdTime": "2026-10-20T14:40:02Z", "size": "900"},
    {"id": "f1", "name": "scrapex-bundle-20261020-141122.zip",
     "createdTime": "2026-10-20T14:11:22Z", "size": "863990956"}],
    "pointer": {"file_id": "f1", "name": "scrapex-bundle-20261020-141122.zip",
                "bytes": 863990956, "sha256": "d" * 64,
                "created_at": "2026-10-20T14:13:40Z", "engine_version": "0.4.66",
                "bundle_format": 1, "panel_pack": None, "light": None}}

# What GET /api/bundle/progress answers in each build state (the proposed route).
RECORD = {"build_id": "20261026-051443", "started_at": STARTED}
BUILD = {
    "idle": {"state": "idle"},
    "copy": {**RECORD, "state": "building", "step": "copy"},
    "export": {**RECORD, "state": "building", "step": "export", "done": 3, "total": 18,
               "current": "MADAR"},
    "pack-check": {**RECORD, "state": "building", "step": "pack"},
    "pack": {**RECORD, "state": "building", "step": "pack", "done": 1262485504,
             "total": 2646990179},
    "light": {**RECORD, "state": "building", "step": "light", "done": 12, "total": 18,
              "current": "contractors"},
    "built": {**RECORD, "state": "built", "step": "light", "result": BUNDLE,
              "finished_at": "2026-10-26T05:17:21Z"},
    "failed": {**RECORD, "state": "failed", "step": "pack",
               "finished_at": "2026-10-26T05:16:40Z",
               "detail": "the bundle did not verify, so nothing was packed: "
                         "datasets/MADAR/details.jsonl: checksum does not match"},
}

LONGEST = max((s for s in SOURCES if s.get("base_url")),
              key=lambda s: len(s["base_url"].split("/")[2]))
BUILD["longest"] = {**BUILD["export"], "done": 17, "current": LONGEST["source_key"]}

# name: (description, plan). A plan's keys:
#   progress   what the route answers now     then      what it answers after one tick
#   press      press Back up now              wait      JS condition to wait for
#   skew_ms    move the panel's clock on      lock_held another window holds the upload lock
#   silent     the route stops answering      old       an engine with neither new route
STATES = {
    "00-idle": ("Before the press", {"progress": BUILD["idle"]}),
    "01-copy": ("Step 1 running: the copy has no count",
                {"progress": BUILD["copy"], "press": True}),
    "02-export": ("Step 2: 3 of 18 datasets", {"progress": BUILD["export"], "press": True}),
    "03-pack-check": ("Step 3 while it checks: no count yet",
                      {"progress": BUILD["pack-check"], "press": True}),
    "04-pack": ("Step 3 compressing", {"progress": BUILD["pack"], "press": True}),
    "05-light": ("Step 4: 12 of 18 tables", {"progress": BUILD["light"], "press": True}),
    "06-upload": ("Step 5: the upload at 35 %",
                  {"progress": BUILD["light"], "then": BUILD["built"], "press": True,
                   "upload_hold": 316301012,
                   "wait": "/3[0-9]%/.test(document.querySelector('#manage-backup-steps')"
                           "?.innerText || '')"}),
    "07-success": ("Done", {"progress": BUILD["light"], "then": BUILD["built"], "press": True,
                            "wait": "/Backed up/.test(document.querySelector("
                                    "'#manage-backup-msg').innerText)"}),
    "08-build-fails": ("The build stops, with the engine's reason",
                       {"progress": BUILD["pack"], "then": BUILD["failed"], "press": True,
                        "wait": "document.querySelector('#manage-backup-msg span.err')"}),
    "09-engine-restarted": ("The engine restarted mid-build",
                            {"progress": BUILD["export"], "then": BUILD["idle"], "press": True,
                             "wait": "document.querySelector('#manage-backup-msg span.err')"}),
    "10-old-engine": ("An engine older than this panel: the build is one step",
                      {"old": True, "press": True}),
    "11-engine-down": ("The engine stopped answering for 30 s",
                       {"progress": BUILD["export"], "press": True, "silent": True,
                        "skew_ms": 31000,
                        "wait": "document.querySelector('#manage-backup-msg span.err')"}),
    "12-reopened": ("The panel opened while a build runs: it follows, no press",
                    {"progress": BUILD["export"]}),
    "13-unsent": ("The panel opened after a build ended and Drive does not hold it",
                  {"progress": BUILD["built"]}),
    "14-other-window": ("Another panel window is uploading this backup",
                        {"progress": BUILD["light"], "then": BUILD["built"], "press": True,
                         "lock_held": True,
                         "wait": "/Another ScrapeX window/.test(document.querySelector("
                                 "'#manage-backup-steps').innerText)"}),
    "15-stalled": ("No change for 10 minutes: said, and nothing is stopped",
                   {"progress": BUILD["export"], "press": True, "skew_ms": 601000}),
    "16-failed-while-closed": ("The panel opened after a build failed",
                               {"progress": BUILD["failed"]}),
    "17-not-started": ("The engine is down when he presses",
                       {"progress": BUILD["idle"], "press": True, "start_down": True,
                        "wait": "document.querySelector('#manage-backup-msg span.err')"}),
    "18-start-refused": ("The engine refuses the press: a restore is running",
                         {"progress": BUILD["idle"], "press": True,
                          "refuse": [409, "The engine is putting a database in place. "
                                          "Try again in a moment."],
                          "wait": "document.querySelector('#manage-backup-msg span.err')"}),
    "19-upload-fails": ("Google refuses the upload: the built backup can be sent again",
                        {"progress": BUILD["light"], "then": BUILD["built"], "press": True,
                         "upload_fail": [403, "The user's Drive storage quota has been exceeded."],
                         "wait": "document.querySelector('#manage-backup-msg span.err')"}),
    "20-sending": ("Upload to Drive pressed for a backup built earlier",
                   {"progress": BUILD["built"], "send": True, "upload_hold": 316301012,
                    "wait": "/3[0-9]%/.test(document.querySelector('#manage-backup-steps')"
                            "?.innerText || '')"}),
    "21-settings": ("The same backup pressed from Settings",
                    {"progress": BUILD["export"], "press": True, "door": "settings"}),
    "22-settings-unsent": ("Settings opened after a build Drive does not hold",
                           {"progress": BUILD["built"], "door": "settings"}),
    "23-short": ("The shortest panel, 320 px high",
                 {"progress": BUILD["export"], "press": True, "height": 320}),
    "24-forced-colours": ("The system's forced colours",
                          {"progress": BUILD["export"], "press": True, "forced": True}),
    "25-more-contrast": ("The system's more contrast",
                         {"progress": BUILD["export"], "press": True, "contrast": True}),
    "26-longest-name": ("His longest source name",
                        {"progress": BUILD["longest"], "press": True}),
    "99-markers": ("Numbered markers for the reference sheet",
                   {"progress": BUILD["export"], "press": True}),
}

HOOK = """(plan) => {
  window.__plan = plan;
  window.__sx_lock_held = Boolean(plan.lock_held);
  const realNow = Date.now.bind(Date);
  window.__skew = 0;
  Date.now = () => realNow() + window.__skew;
  const prior = window.fetch;
  window.fetch = async (url, options = {}) => {
    const s = String(url);
    const method = (options && options.method) || "GET";
    const answer = (status, body, headers = {}) => ({
      ok: status >= 200 && status < 300, status, statusText: String(status),
      headers: {get: (k) => headers[String(k).toLowerCase()] ?? null},
      json: async () => body, text: async () => JSON.stringify(body)});
    if (s.endsWith("/api/bundle/start") || s.endsWith("/api/bundle/progress")) {
      if (window.__plan.old) return answer(404, {detail: "Not Found"});
    }
    if (s.endsWith("/api/bundle/start")) {
      if (window.__plan.start_down) throw new TypeError("Failed to fetch");
      if (window.__plan.refuse) {
        return answer(window.__plan.refuse[0], {detail: window.__plan.refuse[1]});
      }
      window.__started = true;
      return answer(200, window.__plan.progress);
    }
    if (s.endsWith("/api/bundle/progress")) {
      if (window.__silent) throw new TypeError("Failed to fetch");
      if (window.__plan.press && !window.__started) return answer(200, {state: "idle"});
      return answer(200, window.__plan.progress);
    }
    if (s.endsWith("/api/bundle") && method === "POST") return new Promise(() => {});
    if (window.__plan.upload_fail && method === "POST" && s.includes("/upload/drive/")) {
      return answer(window.__plan.upload_fail[0],
                    {error: {code: window.__plan.upload_fail[0],
                             message: window.__plan.upload_fail[1]}});
    }
    const hold = window.__plan.upload_hold;
    if (hold && s.startsWith("https://upload.harness.invalid/session/")) {
      const range = (options.headers || {})["Content-Range"] || "";
      const m = /bytes (\\d+)-(\\d+)\\/(\\d+)/.exec(range);
      if (m && Number(m[3]) > 100000000) {
        const end = Number(m[2]);
        if (end + 1 < hold) return answer(308, {}, {range: `bytes=0-${end}`});
        return new Promise(() => {});
      }
    }
    return prior(url, options);
  };
}"""


MARK = """(spots) => {
  for (const [n, selector, edge] of spots) {
    const node = document.querySelector(selector);
    if (!node) continue;
    const box = node.getBoundingClientRect();
    const tag = document.createElement("span");
    tag.textContent = n;
    tag.style.cssText = "position:fixed;z-index:99999;min-width:16px;height:16px;"
      + "border-radius:8px;background:#d00;color:#fff;font:bold 11px/16px sans-serif;"
      + "text-align:center;padding:0 3px;box-shadow:0 0 0 1px #fff;";
    tag.style.left = (edge === "right" ? box.right - 8 : box.left - 10) + "px";
    tag.style.top = (box.top - 8) + "px";
    document.body.appendChild(tag);
  }
}"""
SPOTS = [
    [1, "#manage-backup", "left"],
    [2, "#manage-backup-steps", "left"],
    [3, "#manage-backup-steps .job-step[data-state=done] .job-step-mark", "left"],
    [4, "#manage-backup-steps .job-step[data-state=current] .job-step-mark", "left"],
    [5, "#manage-backup-steps .job-step[data-state=pending] .job-step-mark", "left"],
    [6, "#manage-backup-steps .job-step[data-state=done] .job-step-body", "right"],
    [7, "#manage-backup-steps .job-step[data-state=current] .job-step-line > span", "right"],
    [8, "#manage-backup-steps .job-step-count", "right"],
    [9, "#manage-backup-steps .job-step-bar", "right"],
    [10, "#manage-backup-steps .job-step-note", "right"],
    [11, "#manage-backup-steps .job-step[data-state=pending] .job-step-body", "right"],
    [12, "#manage-backup-msg", "left"],
]


DOORS = {
    "manage": {"press": "#manage-backup", "send": "#manage-backup-send",
               "card": ".manage-account-backup", "steps": "#manage-backup-steps"},
    "settings": {"press": "#drive-backup", "send": "#drive-backup-send",
                 "card": "section[aria-labelledby=google-heading]",
                 "steps": "#drive-backup-steps"},
}

# What the pictures cannot say: each text's contrast as drawn, anything wider than the card,
# and whether a tick keeps the nodes it redraws.
MEASURE = """async ([card, steps]) => {
  const box = document.querySelector(card);
  const paint = document.createElement("canvas").getContext("2d", {willReadFrequently: true});
  const rgba = (c) => { paint.clearRect(0, 0, 1, 1); paint.fillStyle = c;
    paint.fillRect(0, 0, 1, 1);
    const d = paint.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (a, b) => a.slice(0, 3).map((v, i) => v * a[3] + b[i] * (1 - a[3])).concat(1);
  const behind = (node) => { const stack = [];
    for (let n = node; n; n = n.parentElement) stack.push(rgba(getComputedStyle(n).backgroundColor));
    return stack.reverse().reduce((under, c) => over(c, under), [255, 255, 255, 1]); };
  const lum = (c) => { const f = c.slice(0, 3).map((v) => { v /= 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2]; };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
    return Math.round((x + 0.05) / (y + 0.05) * 100) / 100; };
  const contrast = {};
  const text = (name, selector) => { const node = box.querySelector(selector); if (!node) return;
    const under = behind(node);
    contrast[name] = ratio(over(rgba(getComputedStyle(node).color), under), under); };
  text("done words", ".job-step[data-state=done] .job-step-body > span");
  text("running words", ".job-step[data-state=current] .job-step-line > span");
  text("pending words", ".job-step[data-state=pending] .job-step-body > span");
  text("count", ".job-step-count");
  text("note", ".job-step-note");
  text("warning words", ".job-step-warning > span");
  text("status", "[role=status] span");
  text("check on its mark", ".job-step[data-state=done] .sx-icon");
  const fill = box.querySelector(".job-step-bar-fill");
  if (fill) { const track = behind(fill.parentElement);
    contrast["bar on its track"] = ratio(behind(fill), track);
    contrast["track on the card"] = ratio(track, behind(box)); }
  const warn = box.querySelector(".job-step-warning .sx-icon");
  if (warn) contrast["warning icon"] = ratio(rgba(getComputedStyle(warn).color), behind(warn));
  const ring = box.querySelector(".job-step[data-state=current] .job-step-mark");
  if (ring) contrast["the ring's moving edge"] =
    ratio(rgba(getComputedStyle(ring).borderBlockStartColor), behind(ring));
  const edge = box.getBoundingClientRect().right + 0.5;
  const wide = [...box.querySelectorAll("*")].filter((n) => n.getClientRects().length
    && n.getBoundingClientRect().right > edge).map((n) => n.id || String(n.className));
  const row = document.querySelector(`${steps} .job-step[data-state=current]`);
  await new Promise((done) => setTimeout(done, 1300));
  return {contrast, wide, page_scrolls_sideways:
            document.documentElement.scrollWidth > document.documentElement.clientWidth,
          row_kept_over_a_tick: row ? row.isConnected : null};
}"""


def drive_in_its_own_words(page_file):
    """The harness puts every module in one scope, so sheets.js's `refuse` and `ask` replace
    drive.js's, and a refused upload is drawn with the sentence about spreadsheets. In the
    extension each module has its own."""
    html = page_file.read_text(encoding="utf-8")
    start = html.index("class DriveError extends Error")
    end = html.index("class SheetsError extends Error", start)
    own, hits = re.subn(r"\b(refuse|ask)\(", r"drive_\1(", html[start:end])
    # sheets.js's own functions of these names come after its error class.
    assert hits > 10 and "function drive_refuse(" in own, hits
    page_file.write_text(html[:start] + own + html[end:], encoding="utf-8")
    return page_file


async def run_state(browser, tmp, gate, name, plan, scheme, width):
    async with gate:
        door = DOORS[plan.get("door", "manage")]
        stub = harness.stub(signed_in=ACCOUNT, bundle=BUNDLE, sources=SOURCES,
                            drive=json.loads(json.dumps(DRIVE)),
                            timezone={"zone": "Asia/Riyadh", "updatedAt": 9_999_999_999_999})
        page_file = drive_in_its_own_words(
            harness.build_page(tmp, stub, name=f"{name}-{scheme}-{width}.html"))
        context = await browser.new_context(
            viewport={"width": width, "height": plan.get("height", HEIGHT)},
            timezone_id="Asia/Riyadh", color_scheme=scheme,
            forced_colors="active" if plan.get("forced") else "none",
            contrast="more" if plan.get("contrast") else "no-preference")
        page = await context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(page_file.as_uri())
        await page.wait_for_function(
            "() => performance.getEntriesByName('scrapex:idle-work-done').length > 0",
            timeout=30_000)
        await page.evaluate(f"window.ScrapeXAppearance.set({{mode: 'manual', scheme: '{scheme}', "
                            "palette: 'supabase', deviceColors: false})")
        await page.wait_for_selector("#welcome-signed-in:visible", timeout=20_000)
        await page.evaluate(HOOK, plan)
        if plan.get("door") == "settings":
            await page.click('nav.side-rail button[data-view="settings"]')
            await page.click('button.settings-toggle[data-sect="s-output"]')
        else:
            await page.click("#manage-account")
        await page.wait_for_selector(f"{door['card']}:visible")
        await page.wait_for_timeout(900)
        if plan.get("press"):
            await page.click(door["press"])
        if plan.get("send"):
            await page.click(f"{door['send']}:visible")
        await page.wait_for_timeout(1600)              # one progress tick lands
        if plan.get("silent"):
            await page.evaluate("() => { window.__silent = true; }")
        if plan.get("then"):
            await page.evaluate("(next) => { window.__plan.progress = next; }", plan["then"])
        if plan.get("skew_ms"):
            await page.wait_for_timeout(300)
            await page.evaluate("(ms) => { window.__skew = ms; }", plan["skew_ms"])
            await page.wait_for_timeout(1500)
        if plan.get("wait"):
            await page.wait_for_function(f"() => {plan['wait']}", timeout=40_000)
        await page.evaluate("(card) => document.querySelector(card)"
                            ".scrollIntoView({block: 'center'})", door["card"])
        await page.wait_for_timeout(300)
        if name.startswith("99-"):
            await page.evaluate(MARK, SPOTS)
        shot = tmp / f"{name}-{scheme}-{width}.png"
        await page.screenshot(path=str(shot))
        text = await page.inner_text(door["card"])
        measured = await page.evaluate(MEASURE, [door["card"], door["steps"]])
        await context.close()
        return {"width": width, "shot": shot, "text": text, "errors": errors, **measured}


async def side_by_side(browser, shots, title, path):
    cells = "".join(f'<figure><img src="{s["shot"].as_uri()}"><figcaption>{s["width"]} px'
                    "</figcaption></figure>" for s in shots)
    sheet = path.with_suffix(".html")
    sheet.write_text(
        "<html><body style='margin:0;padding:16px;background:#888;font:14px sans-serif'>"
        f"<div style='color:#fff;margin-bottom:8px'>{title}</div>"
        f"<div style='display:flex;gap:16px;align-items:flex-start'>{cells}</div>"
        "<style>figure{margin:0}figcaption{color:#fff;text-align:center}"
        "img{display:block;border:1px solid #333}</style></body></html>", encoding="utf-8")
    page = await browser.new_page(viewport={"width": 1300, "height": 200})
    await page.goto(sheet.as_uri())
    await page.screenshot(path=str(path), full_page=True)
    await page.close()
    sheet.unlink()


async def draw(browser, tmp, gate, name, description, plan):
    """One state, in both themes. One file a state, so several runs can share a folder."""
    report = {}
    for scheme in ("light", "dark"):
        shots = await asyncio.gather(*(run_state(browser, tmp, gate, name, plan, scheme, width)
                                       for width in WIDTHS))
        await side_by_side(browser, shots, f"{name} · {description} · {scheme}",
                           out_dir / f"{name}-{scheme}.png")
        report[scheme] = [{k: v for k, v in s.items() if k != "shot"} for s in shots]
    (out_dir / f"{name}.json").write_text(json.dumps(report, indent=1, ensure_ascii=False),
                                          encoding="utf-8")
    bad = [s["errors"] for shots in report.values() for s in shots if s["errors"]]
    print(name, "page errors:", bad[:2], flush=True)


async def main():
    wanted = {n: s for n, s in STATES.items() if not only or n in only}
    async with async_playwright() as p:
        with tempfile.TemporaryDirectory() as tmpdir:
            browser = await p.chromium.launch()
            gate = asyncio.Semaphore(AT_ONCE)
            done = await asyncio.gather(
                *(draw(browser, Path(tmpdir), gate, n, d, plan)
                  for n, (d, plan) in wanted.items()), return_exceptions=True)
            await browser.close()
    failed = [(n, repr(r)[:300]) for n, r in zip(wanted, done) if isinstance(r, Exception)]
    print("drawn", len(wanted) - len(failed), "failed", failed)
    sys.exit(bool(failed))


asyncio.run(main())
