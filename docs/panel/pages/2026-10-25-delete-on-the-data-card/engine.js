// A FAKE ENGINE FOR THE #1669 ROUND-2 DRAWINGS, appended after the harness stub (which
// it wraps). Scratch; nothing here ships. It answers the routes this design touches the
// way PROPOSAL-v2 §2 says the engine will, from one scenario object, and KEEPS STATE, so
// the prototype's own code reacting to it is what draws every state:
//
//   GET  /api/sources                 the price rows, each with `deletion_live` (§2.10)
//   GET  /api/sources/{key}           {source, holds} -- the editor's and Retry's counts
//   POST /api/sources/{key}/wipe      queue a source_erase job (§2.3), or refuse
//   POST /api/sources/{key}/delete    queue a source_delete job, or refuse
//   GET  /api/jobs[?active_only]      the list, newest first
//   GET  /api/jobs/{ref}[/logs]       one job, its log
//   POST /api/jobs/{ref}/control      cancel (and the refusal once a change has begun)
//   GET  /api/settings                the stub's settings plus `deletion_order` (his D4)
//   POST /api/settings                records what the panel saved
//
// Everything else falls through to the harness stub, which also still applies its own
// knobs (blackhole_routes, route_delays, fail_routes) to a POST planned as "pass".
// The render script drives it through window.__SX (set, add, source, remove, log, gone).
(() => {
  const SCN = __SCENARIO__;
  const BACKEND = __BACKEND__;
  const base = window.fetch;
  const SETTLED = new Set(["cancelled", "completed", "completed_with_errors",
                           "partially_completed", "failed", "skipped"]);
  const DELETION = new Set(["source_erase", "source_delete"]);
  const clone = (v) => JSON.parse(JSON.stringify(v));
  const E = window.__SX = {
    sources: clone(SCN.sources),
    jobs: clone(SCN.jobs || []),
    logs: clone(SCN.logs || {}),
    refs: clone(SCN.refs || []),
    plan: clone(SCN.plan || {}),
    posts: [],
    reads: [],
    controls: [],
    tabs: [],
    gone: false,
    detailFails: Boolean(SCN.detail_fails),
    now: SCN.now || "2026-10-11T09:15:12Z",
    // His D4 setting, as an engine that deploys `source_delete` sends it; null for an
    // engine that has no such setting (an old one).
    order: SCN.order === undefined ? "now" : SCN.order,
    settingsPosts: [],
    // GET /api/settings answered (stage-5 round 2: a B1 engine's dialog reads none).
    settingsReads: 0,
  };
  const open = (job) => !SETTLED.has(job.status);
  // set_control's Cancel rule for these kinds (§2.8), ONCE: the control route below and the
  // 409's `cancellable` both ask it, so the refusal never offers a Cancel the route refuses.
  const BEFORE_ANY_CHANGE = ["waiting for the write lock", "backing up"];
  const cancellable = (job) => !DELETION.has(job.job_kind) ? open(job)
    : job.status === "queued" || (job.status === "running" && BEFORE_ANY_CHANGE.includes(job.stage));
  const findJob = (ref) => E.jobs.find((job) => job.job_ref === ref);
  E.set = (ref, patch) => { Object.assign(findJob(ref), clone(patch)); };
  E.add = (job) => { E.jobs.unshift(clone(job)); };
  E.log = (ref, entries) => { E.logs[ref] = (E.logs[ref] || []).concat(clone(entries)); };
  E.source = (key, patch) => {
    Object.assign(E.sources.find((s) => s.source_key === key), clone(patch));
  };
  E.remove = (key) => { E.sources = E.sources.filter((s) => s.source_key !== key); };
  // A press from ANOTHER panel window (a second side panel, or the web UI), which this
  // page did not draw: the queue door runs exactly as for a POST, and it is recorded
  // apart from this page's own posts (G4-09).
  E.elsewhere = [];
  E.pressFrom = (key, verb) => { E.elsewhere.push(`${verb} ${key}`); return queue(key, verb, {confirm: true}); };
  E.deletionLive = (key) => E.jobs.some((job) => DELETION.has(job.job_kind) && open(job)
    && (job.source_keys || []).includes(key));
  // A tab the panel opened (a card body's press opens its dataset): recorded, not opened.
  if (window.chrome && chrome.tabs) {
    const create = chrome.tabs.create;
    chrome.tabs.create = (opts) => { E.tabs.push((opts && opts.url) || ""); return create(opts); };
  }

  const reply = (status, body) => ({ok: status >= 200 && status < 300, status,
    statusText: status === 404 ? "Not Found" : "", headers: {get: () => null},
    json: async () => clone(body), text: async () => JSON.stringify(body)});
  const wait = (ms, signal) => new Promise((done, fail) => {
    const stop = () => fail(signal.reason || Object.assign(new Error("aborted"), {name: "AbortError"}));
    if (signal && signal.aborted) { stop(); return; }
    const timer = setTimeout(done, ms);
    if (signal) signal.addEventListener("abort", () => { clearTimeout(timer); stop(); }, {once: true});
  });

  // THE QUEUE DOOR (PROPOSAL-v2 §2.3), in its order: unknown key 404 (the engine's
  // sentence today, app.py:2743-2744), then any open job naming the key 409 (proposed
  // engine text, PR B), then a new job. Nothing is written by a refusal.
  const queue = (key, verb, body) => {
    const row = E.sources.find((s) => s.source_key === key);
    if (!row) return reply(404, {detail: `unknown source '${key}'`});
    const busy = E.jobs.find((job) => open(job) && (job.source_keys || []).includes(key));
    if (busy) {
      // The engine's own sentence stays in `detail` (for an older panel and any other
      // client); the panel names the job from the fields beside it (PR B), by the Jobs
      // row's own label -- a job ref is shown on no row (PROPOSAL-v2 §6.4).
      // `cancellable` (stage-5 round 1, states-r1-R5-H1): whether Jobs offers this job a
      // Cancel now, so neither sentence sends him to a Cancel that is not there.
      // A paused job (stage-5 round 2, states-r2-shwc-r2-5) finishes only once resumed,
      // so its next step is Resume or Cancel, never "Let it finish" alone.
      // Pausing and cancelling (stage-5 round 3, words-r3-shwc-7): a pausing job will not
      // finish either, and a cancelling one is already ending with no Cancel to offer.
      const can = cancellable(busy);
      const next = busy.status === "paused"
        ? "Resume it and let it finish, or cancel it in Jobs, then try again."
        : busy.status === "pausing"
          ? "Cancel it in Jobs, or resume it once it has paused, then try again."
        : busy.status === "cancelling" ? "Try again once it has stopped."
        : can ? "Let it finish, or cancel it in Jobs, then try again." : "Let it finish, then try again.";
      return reply(409, {error: "source_busy", job_ref: busy.job_ref, job_kind: busy.job_kind,
        status: busy.status, source_keys: busy.source_keys, cancellable: can,
        detail: `${busy.job_ref} is ${busy.status.replace(/_/g, " ")} for ${key}. ${next}`
          + " Nothing was queued."});
    }
    const kind = verb === "delete" ? "source_delete" : "source_erase";
    const ref = E.refs.shift() || ("job_" + Math.random().toString(16).slice(2, 14));
    const at = E.now;
    const job = {job_ref: ref, job_kind: kind, status: "queued", run_mode: "update",
      source_keys: [key], current_source_key: null, stage: null,
      progress: {done: 0, total: kind === "source_delete" ? 6 : 2, unit: "steps"},
      fetch: {requests: 0, expected: null, basis: null}, queued_behind: null, counters: {},
      created_at: at, started_at: null, finished_at: null, last_heartbeat_at: null,
      error_summary: null};
    // His D4 order "after": the worker starts nothing more until the running jobs drain,
    // then runs this alone -- `_queued_behind` says so with `exclusive` (PR B).
    const running = E.jobs.filter((one) => one.status === "running");
    if (E.order === "after" && running.length) {
      job.queued_behind = {position: 1, capacity: 3, running_count: running.length,
        running: running.map((one) => ({job_ref: one.job_ref, source_keys: one.source_keys})),
        starting_now: false, exclusive: true};
    }
    E.jobs.unshift(job);
    const first = (body && body.retry_of) ? [{logged_at: at, level: "info", source_key: key,
      message: `Retry of ${body.retry_of}.`}] : [];
    E.logs[ref] = first;
    const answer = {ok: true, job_ref: ref, status: "queued", job_kind: kind, source_key: key,
      detail: verb === "delete"
        ? `Queued ${ref} to delete ${key}. Follow it in Jobs.`
        : `Queued ${ref} to erase ${key}'s collected data. Follow it in Jobs.`};
    if (verb === "wipe") answer.entry_kept = true;
    return reply(200, answer);
  };

  window.fetch = async (url, options = {}) => {
    const path = String(url).replace(BACKEND, "");
    const method = String((options && options.method) || "GET").toUpperCase();
    const signal = options && options.signal;
    if (!String(url).startsWith(BACKEND)) return base(url, options);
    if (E.gone) throw new TypeError("Failed to fetch");
    if (!SCN.engine_up) return base(url, options);
    let body = null;
    try { body = JSON.parse((options && options.body) || "null"); } catch (_) { body = null; }
    if (method === "GET" && /^\/api\/sources\/[^/?]+$/.test(path)) E.reads.push(path);

    // The settings: the harness's answer, plus his D4 order where this engine has it. A
    // failure the harness plans (fail_routes) passes through untouched.
    if (/^\/api\/settings(?:\?|$)/.test(path)) {
      if (method === "POST") {
        E.settingsPosts.push(body);
        if (body && body.deletion_order) E.order = body.deletion_order;
        return reply(200, {ok: true});
      }
      E.settingsReads += 1;
      const answer = await base(url, options);
      if (!answer.ok) return answer;
      const data = await answer.json();
      // His machine crawls 3 sites at once (D4's premise, jobs.py:66-70), so his
      // "Sites crawled at the same time" reads 3 -- the capacity the Jobs drawings use.
      data.settings = {...(data.settings || {}),
                       crawl_parallel_sources: {...((data.settings || {}).crawl_parallel_sources || {}),
                                                value: String(SCN.parallel || 3)}};
      if (E.order !== null) data.settings.deletion_order = {value: E.order};
      return reply(200, data);
    }

    // HIS E3 (2026-10-20): the Database page's list of copies, with a Delete's backup and the
    // copy of sources.yaml beside it (`sources_copy`, proposed engine field, PR B). The rest
    // of the page is the harness's answer; a scenario without `storage` leaves it whole.
    if (SCN.storage && method === "GET" && /^\/api\/storage(?:\?|$)/.test(path)) {
      const answer = await base(url, options);
      const data = await answer.json();
      return reply(200, {...data, ...clone(SCN.storage)});
    }
    if (SCN.storage && method === "POST" && /^\/api\/storage\/restore(?:\?|$)/.test(path)) {
      E.restores = (E.restores || []).concat([body]);
      // THE COPY'S WAREHOUSE TAKES THE LIVE ONE'S PLACE (stage-5 round 4): its sources, its
      // jobs and their logs, as PR B's restore and its reopen sweep leave them (§2.11) --
      // the deletion that took this backup settled, never queued again.
      if (SCN.after_restore) {
        E.sources = clone(SCN.after_restore.sources);
        E.jobs = clone(SCN.after_restore.jobs);
        E.logs = clone(SCN.after_restore.logs || {});
      }
      return reply(200, {ok: true, detail: "restored (fake engine)"});
    }

    if (method === "GET" && /^\/api\/sources(?:\?|$)/.test(path)) {
      return reply(200, {sources: E.sources.map((s) => (s.kind ? s
        : {...s, deletion_live: E.deletionLive(s.source_key)}))});
    }
    const one = path.match(/^\/api\/sources\/([^/?]+)$/);
    if (method === "GET" && one) {
      const key = decodeURIComponent(one[1]);
      const row = E.sources.find((s) => s.source_key === key);
      // A slow read (stage-5 round 1, G2-23): what the panel shows while it waits.
      if (SCN.detail_delay) await wait(SCN.detail_delay, signal);
      if (E.detailFails) return reply(500, {detail: "the engine could not do that"});
      if (!row) return reply(404, {detail: `unknown source '${key}'`});
      return reply(200, {source: row, holds: {products: row.products, observations: row.observations,
                                              details: 0}, implemented: true});
    }
    const press = path.match(/^\/api\/sources\/([^/?]+)\/(wipe|delete)$/);
    if (press && method === "POST") {
      const key = decodeURIComponent(press[1]);
      const verb = press[2];
      const before = E.posts.filter((p) => p.path.endsWith("/" + verb)).length;
      E.posts.push({path, body: (options && options.body) || null});
      const planned = E.plan[verb] || {mode: "queue"};
      const plan = Array.isArray(planned) ? planned[Math.min(before, planned.length - 1)] : planned;
      if (plan.mode === "pass") return base(url, options);
      if (plan.mode === "gone") throw new TypeError("Failed to fetch");
      if (plan.delay) await wait(plan.delay, signal);
      if (plan.mode === "legacy") {
        // An old engine's synchronous /wipe, exactly today's keys (app.py:2761-2763).
        const row = E.sources.find((s) => s.source_key === key);
        row.products = 0; row.observations = 0;
        return reply(200, {ok: true, source_key: key, detail: plan.detail, entry_kept: true});
      }
      return queue(key, verb, body);
    }

    if (method === "GET" && /^\/api\/jobs\/[^/?]+\/logs/.test(path)) {
      const ref = decodeURIComponent(path.split("/")[3]);
      const entries = E.logs[ref] || [];
      return reply(200, {entries, total: entries.length, truncated: false});
    }
    const jobOne = path.match(/^\/api\/jobs\/([^/?]+)$/);
    if (method === "GET" && jobOne) {
      const job = findJob(decodeURIComponent(jobOne[1]));
      return job ? reply(200, job) : reply(404, {detail: `unknown job '${jobOne[1]}'`});
    }
    const control = path.match(/^\/api\/jobs\/([^/?]+)\/control$/);
    if (control && method === "POST") {
      const ref = decodeURIComponent(control[1]);
      const job = findJob(ref);
      E.controls.push({ref, control: body && body.control});
      if (!job) return reply(404, {detail: `unknown job '${ref}'`});
      const plan = (E.plan.control || {})[ref];
      if (plan && plan.delay) await wait(plan.delay, signal);
      // set_control's rule for these kinds (§2.8): a queued job settles at once; one that
      // has changed nothing is held to its next safe boundary; after that, 409.
      if (body && body.control === "cancel" && DELETION.has(job.job_kind)) {
        if (!cancellable(job)) return reply(409, {detail: `job '${ref}' is ${job.status}`});
        if (job.status === "queued") {
          Object.assign(job, {status: "cancelled", finished_at: E.now});
          return reply(200, {ok: true, job_ref: ref, status: "cancelled"});
        }
        // Running and nothing changed yet: held to its next safe boundary.
        Object.assign(job, {status: "cancelling"});
        return reply(200, {ok: true, job_ref: ref, status: "cancelling"});
      }
      return reply(409, {detail: `job '${ref}' is ${job.status}`});
    }
    if (method === "GET" && /^\/api\/jobs(?:\?|$)/.test(path)) {
      const query = new URLSearchParams(path.split("?")[1] || "");
      const limit = Number(query.get("limit") || 20);
      const active = query.get("active_only") === "true";
      const jobs = E.jobs.filter((job) => !active || open(job)).slice(0, limit);
      return reply(200, {jobs});
    }
    return base(url, options);
  };
})();
