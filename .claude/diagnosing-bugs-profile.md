# Diagnosis profile — ScrapeX

The project's half of the `diagnosing-bugs` skill. The skill is the same file in every
project and carries the loop, the hypotheses, the probes and the stop. This carries what
it cannot know, and nothing else.

## 1. The loops this project has

- **`pytest`, cut into the tiers CI runs.** `python -m pytest -m docs` for a document,
  `python -m pytest -m "extension or docs"` for the panel, `python -m pytest` for the
  engine. A loop is usually one file at the seam: `python -m pytest tests/<file>.py -k
  <test>`. Unless one is already set, `tests/conftest.py` points `SCRAPEX_DATA_ROOT` at a
  temporary folder, so the suite never reaches the owner's warehouse.
- **Two things a local run does not do, and CI does.**
  - *The browser suites*, which `CLAUDE.md` says a local green never ran, and how to
    install them. A panel symptom has no loop until its browser suite runs here and goes
    red, not skipped.
  - *The migration stream.* CI's engine tier sets `SCRAPEX_FULL_MIGRATIONS=1` and builds
    every database from every migration; a local run restores a schema template instead.
    A symptom in a migration or an upgrade loops with the flag set.
- **The JavaScript suites `pytest` never reaches**: the two `node --test` commands
  `CLAUDE.md` names, and `node contract/parity/parity.test.mjs`, the JavaScript
  `normalize` against the frozen vectors. None needs an install.
- **The browser harnesses.** `tools/panel_harness.py`, `tools/grid_harness.py` and
  `tools/tabpage_harness.py` load the panel, the Data page's grid and an extension tab
  page in a real browser, with `chrome.*` stubbed and a captured engine answer handed
  through a stubbed `fetch`. A symptom on a page loops there with no engine at all. They
  need the browser install `CLAUDE.md` names; the browser suites drive them.
- **Frozen input, in the repository.**
  - `tests/fixtures/`: pages and API answers saved from the sources. Those under
    `tests/fixtures/live/` are live captures, trimmed, and each set has a capture note
    (`*CAPTURE*.md`) saying where it was fetched, how, and what was cut. A new capture
    follows that shape, and comes from a stored page (below) before it comes from a site.
  - `contract/normalize-vectors.v1.json`: the frozen `normalize` corpus, held by
    `tests/test_contract.py` and the parity test. Re-freezing it is a fix, never a loop
    step.
- **A copy of the warehouse, under a scratch data root.** What a crawl stored is the
  frozen copy of what the site served: its rows, the HTML it kept
  (`generic_page_snapshot`), and every job's log lines (`job_log_entry`). A loop reads
  them from a copy, never the live file, and reaches the copy through a data root of its
  own: `SCRAPEX_DATA_ROOT` set to a scratch folder before Python starts (it is read at
  import), the copy placed at `engine/scrapex-engine.db` inside it, and no other
  `SCRAPEX_` path variable inherited. The root holds no `databases.json` or
  `location.json`: both name a database by absolute path, and a root copied from his
  `~/.scrapex` leads every command back to his warehouse. Every command then resolves the
  copy, including those with no `--db`. The copy carries his saved settings, his Apps
  Script deployment URL and its token among them, so the loop clears `funnel_url` and
  `funnel_token` in it before anything else runs.
  - `python -m scrapex.cli peek <source>` shows what landed for a price source.
  - `python -m scrapex.cli contractors --approve --run-ref <ref>` interprets the pages a
    directory crawl stored, with no request: it is what the panel's "Interpret stored
    pages" job runs.
- **A server on this machine** is the app built in the loop's own process, the way the
  suite builds it: `create_app(databases=DatabaseRegistry.defaults())` behind a test
  client, under the scratch root. `create_app` starts no job worker unless asked;
  `scrapex.cli ui` always starts one, and on a copy that worker requeues the jobs that
  were running, fires due schedules and refreshes currency rates from the web, so it is
  a live run, not a loop. Without the worker the app still has routes that reach out,
  a `GET` among them: capturing a source, probing a URL, reading a source's robots.txt,
  refreshing rates, testing or sending to Apps Script, and restarting the engine. A loop
  never calls one of them as it is. A symptom in any but the restart loops on its route
  with the function that fetches replaced, as the suite replaces `capture_source` and
  `probe_url`. The restart fetches nothing: it starts a helper that writes his engine log
  and starts `ui` on port 8000, then ends the loop's process with exit code 0, a false
  green. A restart symptom loops only with the helper, the thread and the process exit
  replaced, as the suite's restart fixture does. A loop that needs a real port serves the
  app on a free one, never 8000: the panel takes whatever holds that port for his engine
  and draws his pages from its database.

## 2. What a loop never runs against

- **The live sites ScrapeX collects from**, every source in `sources.yaml` and every
  contractor directory: `crawl`, `contractors --plan`, `--crawl` or `--details`, a run
  started from the panel, and the `Scrape (scheduled)` workflow, which crawls a live
  source each time it is dispatched. A site changes under the loop, so its verdict
  drifts, and a loop's repeats are a crawl that breaks the politeness budget `CLAUDE.md`
  sets.
- **The Google targets.** The spreadsheet the panel creates and publishes to, the owner's
  Drive and the backups uploaded to it, the configuration workbook the panel's Console
  reads and edits, and the Apps Script staging inbox `funnel-test` posts to. They hold his
  data and others read them. The extension reaches them under a token Chrome holds, which
  a loop never borrows. The engine reaches three Google services itself: Places
  enrichment, with `SCRAPEX_GOOGLE_PLACES_API_KEY`, billed; the Apps Script funnel, with
  the deployment URL and token saved in the warehouse, or `SCRAPEX_FUNNEL_URL` and
  `SCRAPEX_FUNNEL_TOKEN` when none is saved; and the currency-rate refresh, which reads
  Google Finance. A loop runs with those variables unset, on a copy whose funnel
  settings are cleared (§1), and runs none of the three.
- **His warehouse.** A command run without a data root of its own resolves his, and
  `--db` is not enough: `contractors` and the commands that take `--registry` have none,
  and `restore-database` replaces the database the registry names. `init-db` migrates
  it, `ingest` and `wipe-source` write to it, and his engine holds its write lock, so a
  loop that writes it is the second writer `CLAUDE.md` calls a defect. A loop sets the
  scratch root (§1), every time.
- **His running engine.** Its `/api/health` and `/api/version` are evidence, read once
  (§3); a loop never drives it, since even a `GET` there can fetch a live site, and a job
  started on it holds the lock and outlasts the session.
- **His engine log.** `engine.log` lives in `~/.scrapex`, and no data root moves it. A loop
  that starts an engine through the native host or the restart helper appends to the file
  every panel failure sends him to, and can rotate it from under his engine.
- **His folders and his machine.** `~/.scrapex` and `~/ScrapeX` are his.
  `install-native-host`, `autostart` and `schedule` change the native host's
  registration, a Startup entry and a scheduled task: never a loop step, and §3 says why
  a check of them here can lie.

## 3. Where the evidence is

- **A wrong number is diagnosed at the stored row first**, by `CLAUDE.md`'s rule, which
  says where each answer puts the defect and where a value is never corrected. A row that
  keeps the page it was read from (a membership names its stored page) then tells a parse
  defect from a site that said it.
- **Which engine he runs, before a loop on a checkout stands for his.** `/api/health`
  answers with `version`, `build` (a released build or a source checkout, its commit, and
  `stale` when the process predates the tree on disk) and `schema_lag` (migrations his
  warehouse has not run). `/api/version` adds the changed modules. Many commits share one
  `VERSION`, so the commit is what names the code. `CLAUDE.md`'s four traps apply to every
  loop here, the stale engine and the editable install above all.
- **The logs.**
  - *The job log*, `job_log_entry` in the warehouse: every line of every job, with its
    time, level and the source that wrote it. The panel's Jobs rows and the engine's Logs
    page show all of them, and `/api/jobs/<ref>/logs` returns them with their `total`.
  - *`engine.log`*: the engine process's standard output and error, so its tracebacks and
    warnings. The web server logs at `warning`, so no request lines. It rolls at a size
    cap and keeps one older file, `engine.log.1`; a restart that finds it held writes
    `engine.log.restart` beside it. It is the only record of an engine that never came up,
    and he cannot open it, so the session reads it.
  - *`contractors.log`*, under the data root: a contractor directory crawl's own lines.
- **How he hands over a captured artifact.** He works only from the panel (`CLAUDE.md`),
  so the ask names a control, never a command. A job's log: *Download full log* on the
  Run page's activity card (every entry), or *Copy visible log*. A copy of the
  warehouse: *Back up now* puts the database, a plain export of every dataset, and a
  manifest of row counts and checksums into his Drive; the loop reads the downloaded copy
  once it matches the manifest. What he saw: a screenshot of the panel. Asked once, it is
  not a loop step.
- **The session's shell is not his machine.** Here the Bash and PowerShell tools are
  sandboxed: a write outside the repository — the registry, a folder under his home or
  his app data — is virtualized, and a sandboxed read afterwards sees it, so it looks done
  while Windows and Chrome never see it. A machine-level check or change (the native host,
  a Startup entry, a scheduled task) runs in the Terminal panel, his real shell, and is
  verified there. Files inside the repository are real.
