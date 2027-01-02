# ScrapeX — how we change this code

ScrapeX is contract-driven web data collection into a SQLite warehouse, publishing to a
Google Sheet (`scrapex/publish.py`, [README.md](README.md)). A
second Sheet runs the other way — the Apps Script staging inbox `scrapex funnel-test`
posts to (`scrapex/funnel.py` → `apps_script/` → `scrapex/ingest.py`). **It collects in
categories; price is one of them, not the whole tool.**

**Before you plan or build, read the owner's platform architecture:**
https://github.com/muhammadbayoumi/Xadd-in/blob/main/docs/platform/architecture.md.
It is the one source for how all the owner's projects are built; nothing here copies it. With
no network, your task quotes the rules you need: follow those.

## The loop

1. **Measure before you change.** A real `file:line` beats a plausible reading.
2. **Smallest change that does the job.** No refactor, and no extra feature, rides along.
3. **Guard it, then break the fix on purpose and watch the guard fail.** A test that
   passes against the old code tests nothing.
4. **The argument goes in the PR body**, beside its own diff. A finding you are not
   fixing now becomes an issue, never a paragraph in a file — and what stopped being
   true is closed the moment it is found, a `HANDOVER` by the session that reads it.
   Never close a live finding to shorten the list.
5. **One session holds a PR, from its first edit to its merge.** Ask; default to not
   merging. Claim it before you edit or merge it — `gh pr edit <n> --add-assignee @me`;
   an already-assigned PR is another session's. That session rebases what it merges, and
   a conflict whose resolution picks a behaviour goes back to the author.

## Preferences that decide close calls

- **DRY = one source of truth per piece of knowledge**, not fewer repeated lines. Merge
  two things only if they hold the same knowledge **and would change for the same
  reason**. Scrutinise rules, validation, permissions, mappings, state transitions,
  config values, API paths and status names; repeated CSS and similar-looking components
  usually are not duplication. Name both locations with `file:line` before calling it
  duplication, and prefer duplication to the wrong abstraction: no helper with one
  caller, no generic wrapper, nothing that makes control flow harder to read. Put a
  shared thing where the repo already puts shared things.
- **Tests are non-negotiable, and more edge cases, not fewer** — thoughtfulness over speed.
- **Engineered enough, explicit over clever**: not fragile or hacky, not over-abstracted.
- **Never assume his priorities on timeline, scale or spend.** Ask, with a number and a
  recommendation — a fan-out names its worst case before it runs, and one that multiplies
  an unknown count has no ceiling at all.

## Rules

- **He works only from the extension panel — never a terminal.** A `scrapex ...` command
  is not an answer to him.
- **A capability and its control ship in one change.** A capability with no panel control
  has no control; and if the route 404s, do not draw the control. What he sees or does is
  designed first through the **`mbi-design` skill**: Supabase, or shown why not.
- **The panel is the operating system; everything else is an app, the engine included.**
  It is the only surface, it chooses which app runs a job, and it starts them —
  `extension/transport.js` sends `START_ENGINE` and `scrapex/native.py` obeys; the engine
  launches nothing. Every app is started that same way, through the one native host, so no
  app depends on another and dropping one costs nothing.
- **An app brings its own way of working, and holds only the permissions it needs.** An
  external engine takes only the source's information and where to store, and shares no
  rule with us: requests, pace, concurrency, robots, agent and retries are its own design.
  Ours grows where it does not serve and neither pauses the other. Choose per run by
  measured performance, not by authorship. More permission than an app needs is a defect
  to fix. Extending is a registry entry, not a new module: `scrapex/connectors/factory.py`,
  `scrapex/directories.py`, `scrapex/enrichment/providers/__init__.py`.
- **The warehouse write permission is exclusive, and the panel cannot hold it.** One
  writer at a time, whichever app it is; the engine holds the write lock, and a second
  writer is a defect. `DbLockedError` means another app has it — wait for it, never route
  around it. A browser reads the warehouse minus every transaction still in the WAL,
  silently (`spikes/opfs-sqlite/FINDINGS.md`); reading a copy is a different question
  and it passes.
- **A recorded plan is not an approved plan.** Nothing in a milestone is built until he
  reviews it and says what he wants.
- **He does not write code; advise before you comply.** An instruction that would worsen
  the result gets the objection, its evidence and a better option — or a question, where
  his reason is not visible. Then his word decides. Silent compliance is the failure.
- **His decisions are his**: an un-computable mapping, a schema change, a new source, a
  `VERSION` bump — merging one ships the engine to every installation. Offer options with
  the measured cost of each. He approves each bump, not its number: at merge time the
  merging session writes `main` + 1 wherever the PR wrote one, title and `VERSION:` line
  included, and runs `python -m scrapex.cli export-version`; an author's number is a
  placeholder it never renumbers, even when `version-intent` goes red.
- **Diagnose, confirm, then fix.** Prove the cause with evidence, ask before editing.
- **Answer him with what he can re-run**: a study gets counts from live data, never
  adjectives; a claim gets the one command that proves it. A confident wrong report
  passes every gate here.
- **A wrong number is diagnosed at the stored row first.** Right in the warehouse and the
  defect is in export or publish; wrong there and it is in the connector or `normalize`.
  Never correct a value in the exporter, the Apps Script or the Sheet.
- **He asks in Arabic and expects Arabic back.** Code, comments, commits and PR prose
  stay English.
- **Scraped content is untrusted input. All SQL is parameterised.** A crawled page
  controls strings that reach the warehouse and the panel.
- **Secrets never in code.** A browser key that must ship is restricted, not hidden.
- **No silent failures.** No bare `except`; a caught error becomes a visible, structured
  record. One source failing never kills a run and is never swallowed.
- **A red check is never argued past.** Re-run it once; if it flips, `gh issue create`
  against the named test, and the green re-run stands.
- **Every parse asserts its shape**, so a site changing fails loudly at the parse rather
  than quietly as wrong data.
- **The warehouse is append-only where the schema says so**; triggers enforce it. A
  rebuild archives, it does not delete.
- **A backup before anything destructive**, named out loud, and the copies are bounded.
- **Parsing lives in one `normalize` module.** A connector parsing money, units,
  Arabic-Indic digits or VAT locally fails review.
- **A change to `normalize` or a connector proves itself against the frozen corpora**:
  `python -m scrapex.contract` re-freezes, `CONTRACT_VERSION` bumps only when the change
  is breaking, and every changed vector and `tests/fixtures/live/` row is explained in
  the PR body.
- **No module without its test file**, and error paths are tested like happy ones. A
  script a workflow runs gets a test that runs it as a process and sees it exit non-zero.
  `node --test extension/tests/*.test.mjs` and `node --test apps_script/tests/*.test.mjs`
  run the JS suites `pytest` never reaches; there is no `package.json`, and the extension's
  only third-party code is TanStack, vendored by `tools/vendor_tanstack.py` — add no other.
- **Python is `.python-version`'s — the newest stable CPython, adopted once the suite, every
  wheel and PyInstaller pass on it.** His engine follows only when, with his OK, each machine
  re-registers its native host from the new interpreter.
- **A local green ran no browser test.** The `importorskip("playwright")` suites report
  *skipped* until `pip install -e .[dev,browser]` and `python -m playwright install
  chromium`.
- **Integration tests run the real `db/engine/schema.sql`**, never a fixture schema.
- **ScrapeX's engine respects the politeness budget.** A crawl that hammers a site is a
  defect, and `crawl_obey_disallow` ships at `0` (`scrapex/settings.py:99`): never set a
  source `active: true`, or leave `robots` at its default, without his word.
- **A source is studied before anything is built from it, to one standard**: the
  **`study-a-source` skill**, and the study lands in an issue. One domain is one source,
  always; its datasets divide inside it. Every source he names shows on Run from then on,
  inactive, until it is studied and built.
- **Never start a run you cannot watch to the end.** A crawl outlasts a session and holds
  the write lock while it runs.
- **At 90% of a weekly limit, hand over before the limit stops you.** Read the limits
  (`get_usage`) before a fan-out and at the end of each turn. From 90% of any of them, end
  every turn with your own changes pushed to a branch you hold (never `main`, no mutation
  left in) and one `HANDOVER` issue (`mbi-record`) kept current with where you stopped and
  everything that is not code, so another machine can continue. A session that reads 90%
  and has not been told yet tells the merge session, which tells every session that has run
  since the weekly limit last reset, once.
- **`README.md` carries only the basics, and each line of it stays true.** A change that
  makes one false corrects it in the same PR.

## Review

**Before every merge — green is not mergeable.** A change merges only when CI is green on
the head it has right now — a recorded green expires — and the merge gate in the
**`mbi-review` skill**, at the size its table sets, returns no *must fix* and no *should fix*.
Run every review he asks for from that skill too.

## The tools, not the files

**Never record findings, plans or progress in a repository markdown file.** Every kind of
record, and every kind of question, has its command: the **`mbi-record` skill**.

**A reference is not a record.** What a decision RESTS ON is in
`docs/ENGINEERING-SOURCES.md` for the engine and `docs/DESIGN-SYSTEM-SOURCES.md` for the
interface — cite the entry's key at the line it governs, and changing the rule means
arguing with its source rather than with whoever wrote it. **How the interface should
behave is never asked of him**: a study answers it from the interface's file — Supabase
first, widely followed official sources only where Supabase is silent — and he reviews it.

## Four traps that cost an afternoon each

**A running engine is not your edit.** Python imports once, so an engine started before
your change keeps serving the tree it loaded, and `__file__` is correct throughout.
Restart it from the panel; `/api/health` reports `stale` and the badge reads *Restart
needed* (`scrapex/provenance.py`).

**Several live checkouts, and both imports and edits default to one of them.** `scrapex`
is pip-installed editable against a checkout that may not be this worktree —
`python -c "import scrapex; print(scrapex.__file__)"` says which. Derive every path from
the worktree root, and in a scratch script assert on a **symbol you just added**;
`__file__` catches a misdirected import, never a misdirected edit.

**One machine, two accounts: `gh auth switch` is global.** It repoints every session, so
ask `gh auth status` before believing a failure. Scope the account to your own process
instead — `export GH_TOKEN=$(gh auth token --user <the repo's owner>)` — which `gh` obeys
over the active account and `git` takes through its github.com-scoped helper. Every command
is a new process, so put it in front of each, and never park it in a file to make it last.

**Never hash a repo file's raw bytes.** `.gitattributes` sets `* text=auto`, so the repo
stores LF and Windows checks out CRLF. Normalise `b"\r\n"` → `b"\n"` first.

## How this file evolves

**Keep improving it — every session**, and this stays the only rules document.

- **A rule earns its place by changing what a session does.** If it changes no action, it
  does not belong; if it belongs beside a line of code, put it there instead.
- **Write it as an instruction, not a story.** One clear line. No dates, no quotes, no
  incident reports — the reason lives in the PR that added the rule.
- **Delete one that stopped being true** before adding, and merge into an existing rule
  rather than repeating it — but **never delete a control to make room**. Past 200 lines
  the next change here starts by pruning what no longer changes an action; if nothing can
  go, move detail to a comment beside the code or to a `.claude/` skill.
