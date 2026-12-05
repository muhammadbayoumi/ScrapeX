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
- **Frozen input, in the repository.**
  - `tests/fixtures/`: pages and API answers saved from the sources. Those under
    `tests/fixtures/live/` are live captures, trimmed, and each set has a capture note
    (`*CAPTURE*.md`) saying where it was fetched, how, and what was cut. A new capture
    follows that shape, and comes from a stored page (below) before it comes from a site.
  - `contract/normalize-vectors.v1.json`: the frozen `normalize` corpus, held by
    `tests/test_contract.py` and the parity test. Re-freezing it is a fix, never a loop
    step.
- **Stored rows, on a copy of the warehouse.** What a crawl stored is the frozen copy of
  what the site served: its rows, the HTML it kept (`generic_page_snapshot`), and every
  job's log lines (`job_log_entry`). A loop reads them from a copy, never the live file.
  `python -m scrapex.cli peek <source> --db <copy>` shows what landed for one source.
  "Interpret stored pages", a job the panel offers, re-reads what a crawl stored without
  fetching; run on a copy, it replays a parse over real input.
- **A server on this machine** is an engine of the loop's own:
  `python -m scrapex.cli ui --port <free port> --db <copy> --no-open`, with
  `SCRAPEX_DATA_ROOT` set to a scratch folder before Python starts, because it is read at
  import. Never his engine, and never port 8000, the product's default: the panel takes
  whatever holds that port for his engine and draws his pages from its database. The
  loop's engine is stopped when the loop ends.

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
  data, others read them, and every Google call belongs to the extension under a token
  Chrome holds: a loop has no credential, and must not borrow one. Google Places
  enrichment carries billing and quotas.
- **His warehouse.** Any `scrapex` command run without `--db`, and without a data root of
  its own, resolves the registry, and the registry names his warehouse. `init-db` migrates
  it, `ingest` and `wipe-source` write to it, and his engine holds its write lock, so a
  loop that writes it is the second writer `CLAUDE.md` calls a defect. A loop passes
  `--db` to a copy, every time.
- **His running engine.** A `GET` is evidence, read once (§3); a loop never drives it, and
  a job started on it holds the lock and outlasts the session.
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
