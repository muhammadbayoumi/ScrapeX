# Delete on the Data card, round 2: Erase and Delete as jobs, in a side submenu (stages 1–3, what changed)

**The design in seven lines** (with his second set of decisions applied, D1–D7 below).
- The price card's ⋮ menu gains a separator and a last row, **Delete ›**. Its two choices open **beside** the menu, through the Data page grid's submenu model, which moves into one shared module with two callers. When the child would cover "Delete ›", it opens **above** it (D1).
- Each choice opens **one typed-key dialog**. The source editor's "Erase data" and the Jobs row's **Retry** open the same dialog.
- The press **queues a job** and the dialog closes. A Sonner toast says "Queued in Jobs: Erase collected data · madar.com". From then on the job lives in **Jobs**: steps, log, Cancel while nothing has changed yet, and Retry after a failure or a partial stop.
- The engine adds **two job kinds** (`source_erase`, `source_delete`) as registry entries and migration `0025` (approved, D2). `/wipe` becomes the queue for Erase, `/delete` is new, and both refuse a busy source before queueing. One capability, `source_delete`, tells a new engine from an old one; his order setting has its own, `deletion_order` (stage-5 round 2), so PR B splits by capability (§2.9, §12).
- **Delete is six steps in one press** (D5), in the order he decided on 2026-10-20 (**E1**): **back up first, then pause**, erase (pinned prices included, D6), delete its settings (D7), close the registration in the warehouse, remove the entry from `sources.yaml` where that file persists (D3). Where the file persists, step 1 also saves **a copy of `sources.yaml` beside the backup**, and restoring that backup from the Database page puts the file back too, so the warehouse and the file never disagree (**E3**, §2.11).
- **He chooses the order** an Erase or Delete takes beside running jobs (D4): "Start it now" (running crawls' writes wait for it) or "Wait for running jobs to finish" (nothing starts beside it). The choice is a **setting with a default** in Settings → Crawl pace and engine; the default is **"Start it now"** (**E2**); the dialog names the order in one sentence and holds no control (§2.5).
- What is still his (§10): **the release and the B1/B2 split (Q1)**, whether "Stop tracking" also closes the registration under D3 (**Q5**), and the mini-player's name in a short panel (Q4, both options now drawn). The order's default (Q2) and a Delete's first two steps (Q6) are decided (E2, E1). The trash glyph (M3) is answered by the study: none (stage-5 round 2). Round 1's Check again machinery and the in-dialog wait stay obsolete (§8.3).

**Where this was read.** `origin/main` at `0951118` was extracted read-only into `delete-mock2/_main`, and every `path:line` is that tree's. The prototype is the scratch worktree `delete-proto2`, detached at `0951118`; its own line numbers differ wherever it adds code. Supabase was read at the pin `86c813ec03e340ffbe4aeb97cd0c5bee7a0ead94` in `/root/.cache/scrapex/supabase-86c813ec03e3`. Nothing in `/home/user/ScrapeX` was touched, and no network call was made.

**Marks.**
- `path:line` is `0951118`.
- `path@86c813ec:line` is the pin.
- **[R]** means the line was opened and read for this addendum.
- **[I]** means arithmetic, inference, or a measurement from round 1 (`delete-mock/measure/*.json`) that stage 4 must re-measure.
- **engine today** is a sentence the engine produces at `0951118`, cited.
- **proposed engine text (PR B)** does not exist yet. **proposed panel text** is new panel copy.

---

**His decisions of 2026-10-24 (#1669), which supersede the text below wherever they differ:**
- **E5 narrows E3's restore.** Restoring a Delete's own backup puts back **only the deleted source's entry** into the `sources.yaml` in use; every later change to that file stays. The full copy saved beside the backup stays there for reference and is never switched in. Engine shape (PR B, §2.11): after the database's own checks and just before its switch, in the same write-lock hold, the engine reads the key's entry from the copy and inserts it into the current file through the manifest's add path (`manifest_io.add_source`), validated exactly as Add source validates (the refused-host check and the schema included). If the current file already holds the key, the file is left as it is and the result line says so. If the entry fails validation, the restore refuses with nothing changed and says why. If the database's switch then fails, the inserted entry is removed again. Then the manifest is reloaded through the seam. Words: C-b2 "A copy of sources.yaml was saved with this backup. Restoring also puts MADAR's entry back into {path}; nothing else in that file changes, and the full copy stays beside the backup."; C-b3 "{label} is live, and MADAR's entry is back in sources.yaml; nothing else in that file changed. The database that was in use has been moved aside, not deleted." (**proposed panel text**, G3-26b, G3-26c redrawn). `sources_copy` gains `source_key` (**proposed engine field**).
- **Q5 is decided: yes.** The editor's "Stop tracking" (`DELETE /api/sources/{key}`) also closes the source's registration in the warehouse, the same as the card's Delete, so "removed from your sources" has one representation; the collected data stays. PR B, about 5 engine lines plus a test [I]; it rides in the part that carries D3's closed-registration filter. Stop tracking's own screen is unchanged, so nothing new is drawn.
- **Still his:** Q1 (the release and the parts' order), whose version numbers now come from the merge session (`main` is at engine 0.4.68, so this document's 0.4.62/0.4.63 figures are stale).

## His decisions, second set (2026-10-11)

He took these after this addendum was first written. **Where they differ from anything below, they win**, and every section they touch has been rewritten to match. The drawings were re-rendered (§9).

| # | His decision | What it moves | Where |
|---|---|---|---|
| **D1** | **Placement (b).** The child opens **above** its own "Delete ›" when it would otherwise cover it. (a), the grid's rule as shipped, and cmpS are **declined**. | `placeFloating`'s `avoid` clause is the design, not a proposal. (a) and cmpS are drawn only as labelled references (G1-03a, G1-03c, G1-04a, G1-09a). D-new-1 becomes a mandate row. The measured cost of (b) stays on the record: at 320 and 400 the child covers "Export to Google Sheets", so a pointer moving up to it lands in the child (G1-09). | §5.3, §8.1 M6′, §8.2, §9 G1 |
| **D2** | **Migration `0025` approved**: `source_erase` and `source_delete` added to `crawl_job.job_kind`'s CHECK by a table rebuild like `0023`, applied through the panel's database upgrade. | Old Q1 is closed. | §2.2, §10 |
| **D3** | **"Removed from your sources" is recorded in both places.** The warehouse is authoritative: a closed registration hides the source from every list, from `POST /api/jobs` and from the scheduler, survives restarts, and "Add source" with the same key reopens it. The entry is also removed from `sources.yaml` wherever that file persists. | Delete gains a sixth step (the file). The seam from the worker to the web app's manifest is designed (§2.11), and so is the installed engine whose bundled file is deleted at exit: the step leaves that file alone and says why (G3-16b; the source-tree engine's edit is G3-16c). Old Q4 is closed. | §2.4, §2.6, §2.11, §10 |
| **D4** | **Priority is his choice.** When an Erase or Delete meets running jobs, it either runs **now** (running crawls' writes wait for it, up to the whole-warehouse-copy bound instead of 10 s, so nothing is lost) or **after** the running jobs finish (nothing starts beside it). | Two engine rules (§2.5): a dispatch rule for "after" and a raised write-lock wait for "now". Where the choice lives was left to the study: **a setting with a default, beside "Sites crawled at the same time", and no control in the typed dialog**; the dialog names the order in one sentence (§2.5 gives the evidence). New states: the setting (G3-21a/b, G4-05d), the dialog in each order (G2-21a/b), the Jobs row in each order (G3-01a/b/c "after"; G3-02, G3-22a/b "now"). Old Q3 is closed. | §2.5, §3, §6.1, §7, §8.1, §9, §10 |
| **D5** | **SR-11 ("Delete is two actions, never one") is superseded on the Data card only.** "Delete source and data" does, in one press and in his words, **"pause → back up → erase → close the registration and remove from the list"** (the option he took read "pause, then erase, then remove", offered as "pause, then back up and erase, then remove"). The source editor keeps its two actions. | Old Q7 is closed. The build rewrites the SR-11 text where §10 lists it. **Stage-5 round 2 (refs-r2-rules-r2-D5-order):** this row used to read "backs up, pauses, …", which is the design's order, not his. The design backs up first (§2.4) and the change was never put to him; it was, as **Q6** (§10), drawn side by side (G3-04d, G3-04e). **Decided by him, E1 (2026-10-20): back up first, then pause** -- the drawn order (G3-04d); G3-04e stays as a labelled reference. | §2.4, §7 (C-d4 note), §10 |
| **D6** | **Pinned prices (`retention_pin`) are deleted with the data.** The log names their count; the backup keeps them. | PR A's wipe includes `retention_pin`. Both dialog bodies say "including any pinned prices". The erase step logs a pins line. Old Q5 is closed. | §2.4, §7 |
| **D7** | **His settings tied to the key are deleted by "Delete source and data"**: saved views, tax rules, retention policy, currency rates, fields, attribute promotions (`sources_admin.py:43-53`). They go in the safe order, inside the same backup. The Delete dialog says so, and the log lists what was deleted. "Erase collected data" keeps them. | Delete's fourth step. The Delete body gains a sentence naming the kinds (C-d4b). A Delete takes its backup when there are rows **or** settings, so no setting is ever deleted without a copy. Old Q6 is closed. | §2.4, §2.6, §7 |

**Where the order lives (D4), in brief.** The study answers it from the sources. The full argument is in §2.5.
- **No choice inside the typed dialog.**
  - `modality.mdx@86c813ec:26` says "**Simple:** No layered elements … unless necessary."
  - Studio's precedent is plain: **0 of the 22 `TextConfirmModal` blocks** in `apps/studio/components` hold a control (`delete-mock2/scripts/count_dialog_controls.py`).
  - The 5 of 110 `ConfirmationModal`s that do hold one (a checkbox) choose **what** the action covers: "Drop column with cascade?" (`DeleteConfirmationDialogs.tsx@86c813ec:260-291`), "Also remove custom domain add-on" (`CustomDomainDelete.tsx@86c813ec:76-101`), "Skip these queries" (`ExplorerNotebookTab.tsx@86c813ec:537-570`). None chooses **when**.
- **A setting with a default.** The order is a property of his machine (3 jobs at once, a 2.1 GB warehouse), not of one press. The panel already keeps "what runs beside what" as a setting with an effect line: "Sites crawled at the same time" (`app.html:2291-2293`, `app.js:1011-1021`, `jobs.py:451-464`).
- **The dialog names the order in one clause**, so the press is never a surprise.
- **Jobs shows the order on each row** it affects.
- **The default is "Start it now"** (his E2, 2026-10-20).

**Stage-5 round 1 (2026-10-11): what the critical review changed.** Fourteen findings were verified (one *must fix*, thirteen *should fix*). Each is fixed inside his decisions, or put to him (Q5). None changes the side submenu, the job shape, the shared dialog or the backup rule.

| Finding | What changed | Where |
|---|---|---|
| a11y-r1-A3-1 (must fix) | Focus entering another row of the parent menu closes the child, as the pointer already did. ArrowUp after Enter no longer lands on a row the child hides. | §5.4, §5.5, G1-06c |
| a11y-r1-A3-2 | Hover intent: another row closes the child only after the pointer rests on it 300 ms. A straight move to a choice no longer closes it on the way. | §5.5, G1-09b |
| a11y-r1-A3-3 | The veil answers "no" only to a press that started on it, so a drag that selects the key cannot close the dialog. The card keeps focus inside when its text is pressed. | §6.5, G2-22 |
| a11y-r1-A3-4 | A deletion that settles is said in the toast on the page he is on (not on Jobs, which announces it already). | §3, §4, G3-07b, G3-08b, G3-12b |
| states-r1-R5-S1 | The dialog opens with no read: the order is read with each entry page's own read. Retry shows its press while it reads its counts. | §6.1, G2-23 |
| refs-r1-R6-4 | A count or an order that could not be read is said in the dialog in one sentence. | §7 C-d3–C-d5, G2-08, G2-21b |
| states-r1-R5-H1 | The 409 carries `cancellable`; "or cancel it in Jobs" is said only when Jobs offers a Cancel. | §2.3, §6.4, G4-09b |
| states-r1-R5-H3 | Delete names the currency rates among what it collected, and names the schedule. Erase says it keeps the rates. | §7 C-d3, C-d4, C-d4b |
| states-r1-R5-H4 | A deletion that waits for the lock holds nothing, so no crawl note says its writes wait for it. The in-engine lock line is drawn. | §3, G3-02, G3-02b |
| states-r1-R5-H2 | "A retry skips the finished steps" became "A retry takes a new backup first, then carries on from the erase." Its cost is named. | §2.6, §2.7, §12 |
| states-r1-R5-W1 | A Delete's summary at 1 with no settings, and at 0 / 0, are written and drawn. | §2.6, G3-08d, G3-08e |
| states-r1-R5-W2 | The editor's holds line counts through the dialog's `countOf`: "1 product · 1 row". | §7 C-e2, G2-15c |
| refs-r1-R6-2 | The grid's Pin Column submenu keeps its shipped rule: only the card passes `avoid`. | §5.1, §5.3 |
| refs-r1-R1-1 | J4 is reclassed rule (repo), a departure from Studio's Cancel-while-deleting, drawn beside it. | §8.1, §8.2, G3-05s |
| refs-r1-R6-5 | Whether "Stop tracking" also closes the registration under D3 is put to him as Q5. | §2.11, §10 |

**Stage-5 round 2 (2026-10-11): what the critical review changed.** Eleven findings were verified (one *must fix*, ten *should fix*). Each is fixed inside his decisions, or put to him (Q6). None changes the side submenu, the job shape, the shared dialog or the backup rule, and "Remove from the list" is still not drawn.

| Finding | What changed | Where |
|---|---|---|
| states-r2-shwc-r2-1 (must fix) | A job's hand-off no longer redraws the source editor, which rewrote his unsaved typing from the stored row. Only a deletion of the edited source that settles redraws, in the editor, its holds, scope and "Erase data" (`drawEditorHolds`), and no input. | §4, G4-12 |
| refs-r2-J4-removing | J4 is split. No Cancel while erasing keeps the one-transaction reason (rule (repo)). No Cancel while a Delete removes (steps 4-6) is the proposal's own choice (J4b), argued for itself and drawn beside the alternative. | §2.8, §8.1, §8.2, G3-06s |
| refs-r2-rules-r2-D5-order | The D5 row quotes his words. That the design backs up before it pauses is put to him as Q6, with what each order does. | D5, §2.4, §10 Q6, G3-04d, G3-04e |
| refs-r2-rules-r2-order-capability | The order setting has its own capability, `deletion_order`, whose ledger entry claims the setting. The radios, the save and the dialog's clause follow that key. A B1 engine (`source_delete` only) draws no control, reads no setting, and its dialog says "now". | §2.9, §12, G4-05e, G4-05f |
| refs-r2-M3 | No glyph is S (Studio glyphs a destructive row only where every row of its menu has one: 30 menus; 2 icon-less ones leave it bare; none glyphs it alone). The glyph is a departure with no source, recommended against. Q3 is closed by the study. | §8.1 M3, §8.2, §10, G1-02a, G1-02b |
| states-r2-shwc-r2-2 | Every deletion that settles in one tick is said in one toast, failures first. **Superseded in round 3:** one outcome per toast, the most urgent. | §3, G3-23 |
| states-r2-shwc-r2-3 | The settle toast says what happened: the summary's first sentence, then where Retry is (since round 3, "Retry it in Jobs."). | §7 C-t2, G3-07b, G3-08b, G3-12b, G3-14d |
| states-r2-shwc-r2-4 | Words only: a key's tax rules and column settings are its own (the ingest and exports write them), not "settings you made"; summaries and logs name the kinds, never "21 of your settings"; the start line names settings only when there are some; an already-paused source reads "Deleting removes it…". | §2.3, §2.4, §2.6, §7 C-d4, C-d4b, C-j6 |
| states-r2-shwc-r2-5 | A 409 caused by a paused job says "Resume it and let it finish, or cancel it in Jobs, then try again." | §2.3, §7 C-d11, G2-10c |
| states-r2-shwc-r2-6 | Retry is offered on a source's newest deletion of either kind. A Retry whose detail read answers 404 opens no dialog and says the source is no longer in his sources. **Superseded in round 3:** Retry by one rule, withheld for a key the list lacks, and the race said in the row. | §2.7, §3, G3-24, G3-25 |
| states-r2-shwc-r2-7 | When the edited source leaves every list after its Delete settles, the panel returns to the Library, as Stop tracking does, and the toast says why. **Superseded in round 3:** the Library's own line says it (L1), no toast. | §4, G4-13 |

## His decisions, third set (2026-10-20)

He took these after stage-5 round 3's review. **Where they differ from anything below, they win.**

| # | His decision | What it moves | Where |
|---|---|---|---|
| **E1** | **A Delete backs up first, then pauses.** The drawn order stands. | Q6 is closed. G3-04d is the design; G3-04e, his D5's first wording, stays drawn as a labelled reference only. A Cancel during the copy changes nothing, and the copy holds MADAR as it was, so restoring it undoes the whole Delete -- the reopen that follows a restore settles that Delete and never runs it again (§2.11, stage-5 round 4). | D5, §2.4, §10, G3-04d, G3-04e |
| **E2** | **The order's default is "Start it now"**, as drawn. | Q2 is closed. Every machine starts with "now" until he changes it in Settings (G3-21a draws it checked). | §2.5, §10, G3-21a |
| **E3** | **The `sources.yaml` edit is covered by the backup.** A copy of `sources.yaml` is saved **beside** the warehouse backup, under the same tag and stamp, and restoring that backup from the Database page restores the file too, so the warehouse and the file never disagree. | Step 1 of a Delete copies the file where it persists, and logs it; the Delete's summary names both copies; the cancel line names both (an installed engine's names the backup alone, G3-04f; stage-5 round 4); a copy that fails fails the Delete before any change, the backup kept (G3-12c); the backup listing names the copy on its backup (`sources_copy`, a proposed engine field); the restore puts the file back with the database, both or neither, and the Delete that took the backup is settled, never run again (G3-26d, G3-26e). An installed engine's Delete edits no file, so it takes no copy and says why. Drawn: G3-08a (the summary), G3-16a and G4-07d (the log line, after "Backed up" and before "Paused"), G3-16b (the installed engine), G3-04d (the cancel line), G3-26a (the Database page's row), G3-26b (its confirmation), G3-26c (the result). **Its limit, recorded:** only a Delete's own backup carries a copy, so restoring an older backup after a Delete leaves the warehouse and the file apart (§2.11, §11 item 22). | §2.4, §2.6, §2.11, §7, §9 |

**Stage-5 round 3 (2026-10-20): what the critical review changed.** Eleven findings were verified (all *should fix*), with three open inspection defects and six optional findings. Each *should fix* and each defect is fixed, inside his decisions, or put to him (Q1); the round's rule was the simpler design, and no fix adds a mode or a state machine. None changes the side submenu, the job shape, the shared dialog or the backup rule.

| Finding | What changed | Where |
|---|---|---|
| refs-r3-rules-r3-retry-on-a-gone-key, a11y-r3-3, states-r3-states-r3-shwc-2 | **Retry by one rule** (`retryOffered`), from lists the page already holds: no job of its source open; no newer deletion of its source that does at least as much (a cancelled one does nothing, so it covers nothing); and its source still reachable -- in the sources list, or out of it only because this Delete closed its registration. Thirteen cases, every one the findings list and the cancelled ones, hold against the prototype's own function (`delete-mock2/scripts/retry_rule.mjs`). A key the list does not hold is a key whose detail read and queue door answer 404, so its Retry is not drawn (G3-25: View log only). When the source leaves between the draw and the press, the 404 is said **in the row's own refusal line**, only what the 404 tells ("MADAR is no longer in your sources, so this erase can't run again."), the list is read again, Retry goes, focus goes to the row's ⋮; no toast (G3-25b). | §2.7, §3, G3-25, G3-25b |
| states-r3-states-r3-shwc-1 | **A newer Erase no longer withdraws an older partial Delete's Retry**: an Erase does less than a Delete (it keeps the source, its schedule and its settings), so only a newer Delete covers either kind. The same dead end, closed once more: a Cancel on a Retry's queued job no longer leaves the partial Delete it retried without Retry (a cancelled deletion covers nothing). | §2.7, G3-24b, G3-24c |
| a11y-r3-a11y-r3-1 | When the open editor's source is deleted, **the Library says it in its own line** (the panel's inline state component `.banner`, Supabase's Admonition with a description and no title), focus goes to that line, and that job takes no toast. The line says why first and stays short, because the Library does not scroll: "MADAR is no longer in your sources, so its editor closed. Delete source and data · MADAR: completed." It is whole and focused at every width in a 320 px-high panel; its cost there is §11 item 21. **Stage-5 round 4 (a11y-r4-2): it clears once focus moves on from it**, because while it is up a 320 px-high Library has no room for its list. | §4, G4-13, G4-13b, G4-13c |
| a11y-r3-a11y-r3-2, refs-r3-J11 (optional), states-r3-words-r3-shwc-8 (optional, in part) | **One outcome per toast, for Sonner's 4 s.** Of the deletions settled in one tick the toast says the most urgent, failed or partial first; every outcome stays on its Jobs row, the surface for what must persist or be reached. **No queue, no hold, no longer duration**: the toast sits above an open dialog's veil, as Sonner's toaster sits above Radix modals, and the focused control is kept clear of it. Its measured cost at 320 is §11 item 18. **Superseded in stage-5 round 4 (a11y-r4-1, refs-r4-J11):** above the veil and click-through, a press on the toast reached the controls it hid; the outcome is now held while a dialog is open and said when it closes, and the toast is back under the veil. | §3, §7 C-t2, G3-23, G3-23b, G3-23c, G3-23d |
| states-r3-states-r3-shwc-3 | **A failed summary's first sentence says what went wrong and what to do first**: "Nothing was erased: not enough free space for its backup, so free some space first." The settle toast quotes it, then "Retry it in Jobs." | §2.6, §7 C-t2, C-j7, G3-12a, G3-12b, G3-13, G3-23 |
| states-r3-states-r3-shwc-4 | **The editor's holds follow its list row**: a settle that moved the edited source's counts (a crawl included) reads its holds again (one GET) and redraws the identity card's "[Row N]" from the same row, writing no input; the editor's Erase dialog then names the counts the job would erase. | §4, G4-12b, G4-12c |
| refs-r3-rules-r3-split-not-carried-to-him, states-r3-cost-r3-shwc-6 | **Q1 now carries the split**, with each way's VERSIONs, floors and store republishes, and the sizes in the review skill's one unit, changed lines. **Stage-5 round 4:** B1's own parts are named and Q1 counts each part's release (below). | §10 Q1, §12 |
| states-r3-cost-r3-shwc-5 | **The raised ingest wait is named in B1**, which runs every deletion "now", so B1's dialog and J9 note stay true. | §12 |
| Inspection: G4-08b | Both of Q4's options are drawn at one moment, 4 s on, the toast gone: the first (G4-08e) and the second (G4-08c), and where the second's shortened name is read whole (G4-08d, Jobs). G4-08b keeps the moment the toast is up. | §10 Q4 |
| Inspection: G3-05, G3-03a/b | A popup's marker outline is drawn inside its own edge, never over the row text beside it. | the marked sheets |
| Inspection: G4-07d | Its "How it was produced" says the log's end comes first at every width. | G4-07d |
| states-r3-words-r3-shwc-7 (optional) | A 409 by a **pausing** crawl says "Cancel it in Jobs, or resume it once it has paused, then try again."; by a **cancelling** one "Try again once it has stopped." | §2.3, §7 C-d11, G2-10d, G2-10e |
| a11y-r3-4, a11y-r3-5, states-r3-cost-r3-shwc-9 (optional, words only) | The toast is not called a region that is always in the accessibility tree (it is `display: none` while empty); §3 of the sheet states the 480 px slow-pointer limit it measured; §12 quotes the tick cost the review measured. | SHEET §2, §3, §7 |

**Stage-5 round 4 (2026-10-24): what the critical review changed.** Eight findings were verified (two *must fix*, six *should fix*). Each is fixed inside his decisions; the round's rule stayed the simpler design and no new mode. None changes the side submenu, the job shape, the shared dialog, the backup rule or his E1-E3.

| Finding | What changed | Where |
|---|---|---|
| a11y-r4-a11y-r4-1 (*must fix*), refs-r4-r4-refs-j11-click-through-is-a-departure | **A deletion that settles while a dialog is open is held, and said when the dialog closes**: the hold the panel already applies to the Data and Jobs redraws for the same overlays (`answerConfirm` runs the held redraw on close, `app.js:6138`; `jobsHolding`, `:7974`), now applied to the toast that names their outcome. Round 3 drew the toast above the veil, click-through: at 320 a press on its words reached the typed dialog's Erase or the restore's button hidden under it, a press on it beside the card closed the dialog, and Tab landed on a Cancel painted 0 of its 26 px. The toast is back under the veil, as shipped (`app.css:290-291`, `:297-298`). Click-through above a dialog was a departure from Sonner, not Sonner's form, and round 3 called it Sonner's; the hold is a departure too, and it is **drawn beside Sonner's own form**, the toaster above the modal taking the pointer (`sonner.tsx@86c813ec:21-23`), which at 320 still covers the actions and the focused Cancel. | §3, §7 C-t2, §8.1 J11, §8.2, §11 item 18, G3-23d, G3-23e, G3-23s, G3-26f |
| a11y-r4-a11y-r4-2 | **The Library's line clears once focus moves on from it** (or first lands anywhere else): it was focused and is `role=status`, so it has been said. While it is up its height comes out of the Library's card, which does not scroll: in a 320 px-high panel the list was 0 px tall, every Edit a Tab reached was painted 0 of 26 px, and the walk scrolled a card that has no scrollbar. Round 3's record (21 of 26 px) came from a walk that clipped by the viewport only and scrolled the page back before measuring; the walk is now hit-tested, every clip counted, and measured where it leaves the page. | §4, §11 item 21, G4-13, G4-13b, G4-13c |
| states-r4-states4-restore-requeues-its-own-deletion (*must fix*) | **A restore never runs a deletion again.** A deletion's backup is taken inside its own step 1, so the restored copy holds that job as running; at `0951118` the reopen's orphan sweep turns every running job back into queued (`jobs.py:1322-1324`, run after a restore by `_follow_the_warehouse`, `:1511`), so the Delete would run again without its typed key and no restore could undo it. PR B: the sweep never queues a deletion again; one it finds mid-step settles from its own checkpoint, before its first change as cancelled, after it as partially completed with the runner's own "Already done" sentence, and logs why. Restoring a deletion's own backup therefore ends that deletion cancelled, and E1's and E3's "restoring it undoes the whole Delete" is true. | §2.11, §11 item 24, G3-26d, G3-26e |
| states-r4-states4-cancel-line-has-one-form | **The cancel line has every form**: a source-tree engine's Delete names both copies; an installed engine's names the backup alone; a Cancel before the backup (queued, or waiting for the lock) names no backup: "Cancelled before changing anything: nothing was backed up or erased." (a Delete: "… backed up, paused or erased."). | §2.4, §2.8, G3-04f, G3-02c |
| states-r4-states4-step1-copy-failure-unspecified | **A step-1 copy of `sources.yaml` that fails fails the Delete before any change**, the backup kept, Retry offered: "Nothing was deleted: sources.yaml couldn't be copied beside its backup ({error}). The backup it took is at {path}." Going on would let step 6 edit the file with no copy beside the backup, which E3 exists to prevent, and nothing would say so. | §2.4, §2.6, G3-12c |
| refs-r4-r4-rules-q1-b1-parts, states-r4-cost4-q1-release-count-vs-b1-parts | **B1's parts are named, in the order they merge, each with its size, VERSION, floor move and store republish**, and Q1 is restated as counts of engine releases and store republishes. Every engine part takes a VERSION, and every VERSION on main is released (#1584's and #1596's engine parts each were), so (i) is two engine releases, not one, and it needs one part over the 1,000-line limit; (ii) is three. The recommendation moves to (ii): his E2 made "Start it now" the default, so until B2 lands nothing he does by default changes. | §10 Q1, §12 |

---

## 0. His decisions, first set (2026-10-11, #1669) and what each one moves

| # | Decision | What it moves in the design |
|---|---|---|
| 1 | Erase and Delete run **as a job** in Jobs | The dialog only queues (under 1 s [I]). Every long or failing state moves to the Jobs row. The engine needs two kinds, a runner, a migration (§2.2) and a busy refusal at the door (§2.3). |
| 2 | **Side submenu**, reusing the grid's `dg-submenu` model | M6 (in place) is gone. The grid's placement and keys (`extension/datagrid.js:1214-1257, 1301-1311`) are shared rather than copied (§5.1). **The reused placement is not the picture he chose (cmpS).** §5.3 showed why and asked for a second look; **he answered with D1: (b).** |
| 3 | **One dialog** in the card menu and the source editor | `wipeSourceData`'s `window.prompt("Type ERASE")` (`extension/app.js:2488-2519`) is replaced on a new engine. Retry is the dialog's third entry point (§6.1). |
| 4 | Backups kept as they are | `backup_now` keeps 3 per tag (`scrapex/storage.py:1150` → `prune_backups`). Every Erase and Delete still takes a full pre-change copy. The only new rule is PR A's "only when rows exist", which keeps a Retry from pushing out the copy that holds the data (§2.7). |
| 5 | "Remove from the list" waits for #1650 | It is not drawn. No other choice is drawn. |

**Q1, Q2 and Q3 from round 1 are answered by these decisions.** Q9 (his ruling SR-11) is answered by D5.

---

## 1. Stage 1: intake, for what changed

### Collisions [R, at `0951118`; open PRs not re-checked, since there is no network]

The build re-runs `gh pr list --search` on every file named here before its first edit.

- **#1645** (claimed) holds `scrapex/webui/app.py` and `scrapex/version.py`. PR B edits both, so PR B starts from main after #1645 merges.
- **#1058** owns the menu keyboard model. This design gives the card menu the grid's keys (§5.4), so #1058 then has two models to reconcile instead of three.
- **#1650**: "Remove from the list", not drawn.
- **#1567** finding 2: seven rows in the card menu. This design adds one.
- **Newly touched since round 1** (round 1 named none of these):
  - `scrapex/jobs.py` (registry), `scrapex/vocab.py` (stages), `db/engine/migrations/` (a 0025);
  - `extension/jobsview.js` (kind labels, controls, lines), `extension/datagrid.js` (the extraction);
  - one new `extension/` module and its test file;
  - **for the second set:** `scrapex/settings.py` (the `deletion_order` setting), `scrapex/webui/app.py` `_queue_state`/`_queued_behind` (`:5153-5226`) and the manifest routes (`:2342-2345`, `:2658-2663`, `:2704-2711`, `:2725-2727`), `scrapex/manifest_io.py`, `scrapex/sources_admin.py`, `scrapex/storage.py` `wipe_source`, the scheduler's source lookup, and `extension/app.html`'s Settings → Crawl pace and engine (`:2291-2293`).

### What exists today, which this design builds on [R]

**The job registry**
- The registry and its contract `(conn, job_ref, admission=None)`: `scrapex/jobs.py:56-80`.
- `JOB_KINDS` is derived from the registry: `:84-86`.
- `create_job` names refs `job_` + 12 hex characters (`:126`). `commit=False` lets a route attach to the same transaction (`:121-125`).
- `set_control` is compare-and-swap, and "the rule lives once, where the write happens": `:167-229`.
- `_finish` logs "job {status}": `:1381-1386`. `_fail_orphan` logs "worker error: {exc}": `:1799-1811`.
- **The warehouse refuses a kind it does not list.** `crawl_job.job_kind` carries a CHECK of five kinds (`db/engine/migrations/0023_a_scheduled_run_may_be_skipped.sql:69-71`). SQLite cannot alter a CHECK, so a new kind costs a table rebuild, as `0023` did (`:15-17`).

**The queue door and the job payload**
- `POST /api/jobs` answers **200** `{job_ref, status:"queued", …}` (`scrapex/webui/app.py:4969-4971`). It refuses a duplicate under `BEGIN IMMEDIATE` (`:4950-4964`).
- `_job_view` returns the progress pair with a per-kind unit (`:5269-5345`, `PROGRESS_UNITS` `:5235-5247`). A kind whose total is written at creation stays out of `SEEDED_UNTIL_A_RUNNER_CLAIMS_IT` (`:5249-5266`).

**The Jobs page**
- `extension/jobsview.js`:
  - `KIND_LABELS` `:30-36` and `jobLabel` `:135-141`;
  - `jobWaitingLine` `:217-243`, `controlsFor` `:253-260`;
  - `summaryClass` `:264-266`: a skip's reason is drawn muted;
  - `STATUS_LOOK` `:276-300`, `primaryControl` and `menuControls` `:382-391`, `refusalLine` `:393-396`.
- The row's parts are built in `extension/app.js:8293-8346` and filled in `:8356-8473`.
- `pressJobControl` `:8654`.
- The redraw is held while a menu, the filter or the confirmation is open: `jobsHolding` `:7974-7977`, `renderJobs` `:8080-8081`.

**Today's Erase and Remove routes**
- `/wipe` is synchronous. It copies the whole warehouse inside the write lock (`scrapex/webui/app.py:2731-2763`, `wipe_source` `scrapex/storage.py:1766-1837`, backup at `:1789`).
- His warehouse is 2,148,061,184 bytes: 42.9 s cold read, 126 MB/s copy (`extension/startup.js:39-55`). The panel gives `/api/sources/*` 5,000 ms (`:13`, `:164-165`).
- `DELETE /api/sources/{key}` removes the manifest entry only (`app.py:2715-2729`).

**The card, its menu, the editor and the toast**
- The card list keeps sources with `observations > 0` (`app.js:6198`). Its empty state is "No data yet. Run a crawl from the Run tab." (`:6200`).
- The menu: `sourceMenu` `:6800-6826`; "no live action, no trigger" `:6802-6809`; `split-button.js:40-75`.
- Capability gate: `capabilityRefusal` `:948-967`, `scheduleSwitchOn` `:7050-7052`. The three-way gate is `sourceRulesMode` `:1988-2002`.
- **The interpretation precedent: withheld, not narrated.**
  - The engine sends a yes/no `interpretation_live` (`app.py:793`, `:819-843`).
  - The card hides the badge and writes nothing in its place (`app.js:6449-6464`).
  - The card's menu row stays live, and the route's 409 says why (`app.js:6734-6738`).
- **The toast**: `#toast` is `role=status`, sits inside the content column and never over the rail, and lets presses through (`app.html:2668-2670`, `app.css:288-307`). `showToast` holds it 4 s, citing `sonner.tsx@86c813ec:9` (`app.js:7099-7105`).
- **The mini-player** draws any live job, with View job, Pause and Cancel (`app.js:5829-5858`, `app.html:2404-2425`). It prints `counters.observations` as "new data rows" (`:5851-5852`).

**For the second set of decisions [R]**
- **The worker runs inside the web app's process.** `create_app` builds `app.state.runner = JobRunner(price_path, lambda: SourceResolver(app.state.manifest, …))` (`scrapex/webui/app.py:622-625`). The runner sees the manifest only through that lambda; it cannot reload it.
- **Every manifest route reloads it itself.** Each does `app.state.manifest = load_manifest(app.state.manifest_path)` and then `_follow_the_manifest()` (`app.py:575`): add `:2342-2345`, edit `:2658-2663`, rename `:2704-2711`, remove `:2725-2727`.
- **Where the manifest lives.** `MANIFEST_FILE` is `scrapex/../sources.yaml` (`config.py:58`), unless `SCRAPEX_SOURCES` names another (`config.py:643-654`). The packaged engine is a PyInstaller one-file build (`packaging/build_engine.py:170`) that carries `sources.yaml` inside the bundle (`:64`). So its file sits in the extraction folder, which is deleted at exit: "the packaged engine deletes that file at exit" (`app.py:2309-2311`, `manifest_io.py:127-130`, #1583). `enginelaunch.frozen()` tells the two builds apart (`enginelaunch.py:42-49`).
- **A registration can close.** `source_site` carries `valid_to` (`db/engine/schema.sql:928-961`), and readers that want live rows ask `valid_to IS NULL` (`catalog.py:37`, `:202`). His per-source choices (`source_setting`, migration `0022:65`) are keyed on the registration's `source_id`, not on the key.
- **His settings tied to the key** are the tables `sources_admin._KEYED_TABLES` names (`sources_admin.py:43-53`): `dataset_field`, `saved_view`, `schedule`, `retention_policy`, `tax_rule`, `source_attribute_promotion`, `job_log_entry`, `currency_rate`. Two of them are not settings: the schedule goes with the registration, and `job_log_entry` is run history, which stays. `currency_rate` holds rows only for a shop that publishes implied rates (`:27-34`).
- **Pinned prices** live in `retention_pin` (`schema.sql:391-399`), which references `source_offer`. `wipe_source` does not delete them today (`storage.py:1803-1822`), so a pin fails the erase on its FOREIGN KEY. That is PR A item 1.
- **How jobs run beside each other.**
  - `_dispatch` fills the wave up to `job_capacity` with the lowest-id queued job (`jobs.py:1690-1727`).
  - `job_capacity` is his "Sites crawled at the same time" setting, `crawl_parallel_sources` (`jobs.py:451-464`, `settings.py:104`, `app.html:2291-2293`). His machine runs 3.
  - **A drain rule already exists.** While a restore waits for the worker's handles, "nothing new starts until the wave drains" (`jobs.py:1717`, `self._reopen`).
  - A crawl takes the write lock only around its ingest (`jobs.py:1451-1465`, `capture.py:308`). The lock's wait is `timeout_s = 10.0` (`db.py:495`). The in-process gate refuses after that with "another crawl in this runtime is writing to the database; …" (`db.py:511-515`).
- **What the panel says about a queued job** comes from `_queue_state` and `_queued_behind`: `{position, capacity, running_count, running, starting_now}` (`app.py:5153-5226`). `jobWaitingLine` turns it into "waiting for a slot — the engine crawls N at a time and is busy with ALSWEED" (`jobsview.js:217-243`). That line names keys, not domains.
- **Settings** are read by `GET /api/settings` and saved by `POST /api/settings` (`app.py:3173-3179`, `:3250`). The panel loads the crawl group when its section opens (`app.js:10517`, `loadCrawlSettings` `:1023`). The shipped radio choice with a label and a description is "What kind of site is this?" (`app.html:413-428`).

---

## 2. (a) The engine shape (built by PR A and PR B; given here so the drawing is honest)

### 2.1 Two kinds, not one kind with an action field

The kinds are `source_erase` and `source_delete`. The reasons:

1. **The kind is the only field the Jobs row reads to name a job.** The row reads `KIND_LABELS[job_kind]` (`jobsview.js:136`, `app.js:8389-8401`). An action field would have to live in `checkpoint_json`, which `_job_view` does not send (`app.py:5298-5345`). The row could not name the action without a new payload field and a second lookup.
2. **The warehouse guards kinds and nothing else.** The CHECK at `0023:69-71` refuses an unknown kind. An action inside JSON is unguarded.
3. **Retry is "the same kind again".** Each kind has one route (§2.3), so Retry needs no mapping table.
4. **The step totals differ (2 and 6)**, and each kind's unit is declared once in `PROGRESS_UNITS`.
5. **It costs nothing twice.** Both strings widen the same CHECK in one migration. The delete runner calls the same erase function, so the erase has one implementation and two callers.

### 2.2 The runner and its registry entry

- **One module, `scrapex/deletionjob.py`**, with `run_source_erase_job_once` and `run_source_delete_job_once`. It sits alongside `datasetjob.py` and `directoryjob.py`, it is synchronous and connection-injected, and it accepts and ignores `admission`, as `datasetjob.py:352-365` does.
- **Two registry entries** in `SPECIALISED_RUNNERS` (`jobs.py:76-81`): `"source_erase": (".deletionjob", "run_source_erase_job_once")` and `"source_delete": (".deletionjob", "run_source_delete_job_once")`. `JOB_KINDS` follows on its own (`:84-86`).
- **Migration `0025`** is a rebuild that only widens `job_kind`'s CHECK. It is the `0023` recipe: every column copied by name, `legacy_alter_table = ON`, `ix_crawl_job_status` recreated (`0023:24-36`, the rebuild `:38-93`). His warehouse takes it through the panel's existing database upgrade (`app.js:9467` `upgradeDatabaseFromPanel`). **Approved by him (D2).**
- **`PROGRESS_UNITS`** gains `"steps"` for both kinds (`app.py:5235`). The routes write the total at creation inside the `commit=False` transaction (`jobs.py:121-125`), so the kinds stay out of `SEEDED_UNTIL_A_RUNNER_CLAIMS_IT`. That is the `organization_enrichment` precedent (`app.py:5257-5263`).
- **No counter named `observations` or `products`.** The mini-player would print it as "new data rows" (`app.js:5851-5852`).

### 2.3 The routes that queue, their answers and their refusals

| Route | Kind | Answer on success |
|---|---|---|
| `POST /api/sources/{key}/wipe {confirm:true}` (**contract changed**) | `source_erase` | **200** `{ok:true, job_ref, status:"queued", job_kind, source_key, entry_kept:true, detail}` |
| `POST /api/sources/{key}/delete {confirm:true}` (**new**) | `source_delete` | **200**, the same shape without `entry_kept` |

- **Why 200 and not 202.** It is the repo's one queue door: `POST /api/jobs` answers 200 with `{job_ref, status:"queued"}` (`app.py:4969-4971`). A second status code for the same meaning would be a second convention.
- **Why `detail` stays in `/wipe`'s answer.** An extension at 0.3.9 prints `"✓ {detail} The source is still registered."` (`app.js:2510-2512`). With `detail` set to "Queued job_3f1c0a9be27d to erase MADAR's collected data. Follow it in Jobs." (**proposed engine text, PR B**), an old panel stays truthful against a new engine.
- **Optional `retry_of: job_ref`.** It is kept in `checkpoint_json`, and the new job's log opens with it (§2.4).

**Refusals before queueing.** Nothing is written in any of them. They come in this order:

1. **404** when the key is not in the manifest: "unknown source 'MADAR'" (**engine today**, `app.py:2743-2744`). `/delete` reuses the line, so `tests/test_a_dataset_card_offers_what_works.py` reads the same 404 for a dataset key.
2. **400** when `confirm` is not true:
   - `/wipe` (**engine today**, `app.py:2746-2749`): "this erases every row this source ever ingested; send confirm=true to proceed (a backup is taken first)".
   - `/delete` (**proposed engine text, PR B**): "this pauses the source, erases every row it ever ingested, deletes its settings and removes it from your sources; send confirm=true to proceed (a backup is taken first)".
   - The panel always sends `confirm`, so neither is a drawn state.
3. **409 `source_busy`** when any non-terminal job (a terminal one is in `TERMINAL_JOB_STATUSES`) names the key.
   - It is asked under `BEGIN IMMEDIATE` and held until `create_job` writes, as the interpretation refusal is (`app.py:4950-4964`). So two presses, from the card and the editor, cannot both queue.
   - It is deliberately not `scheduler._blocking_job` (`scheduler.py:279-305`), which ignores a paused price job that can still write later.
   - Fields (**proposed engine fields, PR B**): `{error:"source_busy", job_ref, job_kind, status, source_keys, cancellable, detail}`. The panel names the open job from them by **the Jobs row's own name**, `jobLabel`: "Crawl · madar.com is running. Let it finish, or cancel it in Jobs, then try again. Nothing new was queued." (**proposed panel text**, C-d11). A job ref is shown on no Jobs row and the Jobs search does not match one, so a sentence that names the ref sends him nowhere (stage-4 round 1).
   - **`cancellable`** (stage-5 round 1) is whether `set_control` would take a Cancel for that job now: true for a crawl and for a deletion that is queued, waiting for the lock or backing up; false for a deletion past its backup (§2.8). When it is false the panel says "Erase collected data · madar.com is running. Let it finish, then try again. Nothing new was queued." and drops "or cancel it in Jobs", which no control would honour (G4-09b). The rule is `set_control`'s, asked in one place.
   - **A paused job** (stage-5 round 2): a paused job moves only once resumed (`jobsview.js:233`), so the next step follows the status: "Crawl · madar.com is paused. Resume it and let it finish, or cancel it in Jobs, then try again. Nothing new was queued." (G2-10c), and the `detail` says the same. A **pausing** job will not finish either: it stops at its next boundary and waits for Resume, and Jobs offers it Cancel only, so "… is pausing. Cancel it in Jobs, or resume it once it has paused, then try again." (G2-10d); a **cancelling** job is already ending and Jobs offers it no control, so "… is cancelling. Try again once it has stopped." (G2-10e; stage-5 round 3, both **proposed panel text**, the `detail` the same).
   - `detail` (**proposed engine text, PR B**) stays for an older panel and any other client: "job_3f1c0a9be27d is running for MADAR. Let it finish, or cancel it in Jobs, then try again. Nothing was queued." When `cancellable` is false it reads "… Let it finish, then try again. Nothing was queued." The panel shows it verbatim only when the fields are absent.
   - A `database_busy` at queue time is not a drawn state. Queueing takes no `write_lock` (`app.py:4944-4968` precedent: `read_conn`, then `create_job`), only SQLite's own write transaction [I].

**The same busy rule from the other side (PR B).** While a deletion job for a key is open, these refuse with the 409 above:
- `POST /api/jobs` for that key;
- `DELETE /api/sources/{key}`, `/rename`, `/edit` and `/active`.

Otherwise a crawl queued behind a Delete would ingest into a closed registration, or a rename would move the key out from under the job.

**The queue door records the order (D4).** The route reads his `deletion_order` setting when it queues and keeps it in the job's `checkpoint_json` (`jobs.py:121-125`, the same `commit=False` transaction). A queued job keeps the order it was queued with, and the Settings hint says so. A change made later moves no job already in Jobs.

**Adding a source whose registration is closed reopens it (D3).** `POST /api/sources` with that key clears `valid_to` on the same `source_site` row, so its run history stays joined. The add then appends the manifest block only if the file lacks it: on an installed engine the bundled file still lists the key (§2.11). Today `add_source` refuses a key that is already in the file (`manifest_io.py:108-113`), so PR B has the route skip the append there rather than answer "already exists".

### 2.4 Steps, stages and log lines

**The cancel boundary sits before the first change.** The backup changes nothing, so it comes first, and Cancel is honoured right after it. **His E1 (2026-10-20) decides it: back up first, then pause** (G3-04d, drawn); G3-04e, his D5's first wording (pause first), stays as a labelled reference. Where `sources.yaml` persists, a Delete's step 1 also copies that file beside the backup (his E3, §2.11). The changes then follow (D3, D5, D6, D7), numbered as the steps below:

2. pause;
3. erase, pinned prices included;
4. delete his settings;
5. close the registration;
6. remove the entry from `sources.yaml`.

Each later step is safe only because the earlier ones finished, so a failed step stops the job (§2.6).

**Erase is 2 steps** (back up, erase). **Delete is 6** (back up, pause, erase, settings, close, file): **decided, back up first** (E1, 2026-10-20). The lines below are stamped in the job's log in this order; the drawings print them verbatim (G3-16 its start, G3-16a its middle, G3-16c and G3-16b its end, G3-17 and G3-17b a retry's, G3-01c, G3-22b).

| Step | `stage` (the Activity box prints it raw, `app.js:5681`) | Erase | Delete | Log line |
|---|---|---|---|---|
| start | (status `running`) | ✓ | ✓ | Erase: "Erasing MADAR's collected data: 1,284 products and 48,213 rows. MADAR, its schedule and its settings stay." Delete: "Deleting MADAR: pausing it, erasing its 1,284 products and 48,213 rows, deleting its settings and removing it from your sources." (", deleting its settings" only when it has some: "Deleting ELSEWEDYSHOP: pausing it, erasing its 1 product and 1 row and removing it from your sources.") Retry adds a first line, "Retry of job_3f1c0a9be27d." (all **proposed engine text, PR B**) |
| the order (D4) | `queued` while it waits; then `running` | ✓ | ✓ | Logged once, only when other jobs are running. **After:** "Waiting for 2 running jobs to finish: job_c71e0b52a9d4 (ALSWEED) and job_5e2b9d07c1a3 (HEIDELBERG_EG). Nothing new starts until this job is done." **Now:** "Starting now beside 2 running jobs: their writes wait for this job instead of failing." (**proposed engine text, PR B**) |
| wait for the lock | `waiting for the write lock` | ✓ | ✓ | Logged once. Another process: "Waiting for the write lock: another ScrapeX app (pid 4312) is writing to the warehouse." This engine: "Waiting for the write lock: another job in this engine is writing to the warehouse." (**proposed engine text, PR B**; the holder comes from `db.write_lock_holder`, `db.py:433-452`) |
| 1 back up (first: E1, decided) | `backing up` | 1 of 2 | 1 of 6 | "Backing up the whole database first." (**proposed**), then `backup_now`'s own record (**engine today**, `storage.py:1139-1146`): "Backed up 2,148,061,184 bytes to C:\Users\Owner\.scrapex\engine\scrapex-engine.pre-wipe-MADAR-20261011T091520Z.backup.db. This backup is on the same disk as the database, so it does not survive that drive failing. Set a backup folder on another disk to protect against that." **When the backup is skipped:** an Erase takes none when the source has no rows; a Delete takes none only when it has **neither rows nor settings** (D7: no setting is deleted without a copy). Then: "MADAR has no collected data to erase. No backup was taken." / "MADAR has no collected data or settings left. No backup was taken." (**proposed**; PR A item 2, widened by D7). **Each backup is named by its own stamp**, the moment its "Backing up" line is written (`archive.py:31`), so a Retry's copy never takes its first job's name (G3-17: 091520Z, then 092004Z). **A Delete, then (his E3):** where its `sources.yaml` persists, "Copied sources.yaml (C:\Users\Owner\ScrapeX\sources.yaml) beside the backup as scrapex-engine.pre-wipe-MADAR-20261011T091520Z.sources.yaml. Restoring that backup from the Database page puts this file back too."; on an installed engine, "Saved no copy of sources.yaml: this engine unpacks it from its bundle at every start, and this Delete leaves it as it is." (**proposed**, G3-16a, G3-16b). **If the copy fails** (stage-5 round 4), the Delete stops there, before any change: "Couldn't copy sources.yaml (C:\Users\Owner\ScrapeX\sources.yaml) beside the backup: [Errno 5] Input/output error. Nothing was paused, erased or removed." (**proposed**; the OS error **chosen**; §2.6, G3-12c). The copy is taken exactly when step 6 will edit the file: one condition, two callers (§2.11). A Retry with nothing left to delete takes no backup, so no copy (G3-08e); its first job's copy, taken in step 1 before any change (E1), already holds the file as it was before the Delete. |
| — cancel boundary — | | | | Erase: "Cancelled before erasing anything. The backup it took stays at {path}." Delete (E1, E3), where `sources.yaml` persists: "Cancelled before changing anything: nothing was paused or erased. The backup it took stays at {path}, with its copy of sources.yaml beside it." (G3-04d); on an installed engine, which saved no copy: "Cancelled before changing anything: nothing was paused or erased. The backup it took stays at {path}." (G3-04f, stage-5 round 4). **Before the backup** -- queued, or waiting for the lock (stage-5 round 4) -- there is no backup to name: Erase "Cancelled before changing anything: nothing was backed up or erased." (G3-02c); Delete "Cancelled before changing anything: nothing was backed up, paused or erased." A queued one is settled by `set_control` at once, which writes the line there (at `0951118` a queued Cancel writes no line); one waiting for the lock is settled by its lock loop. (all **proposed**) |
| 2 pause | `erasing` | — | 2 of 6 | "Paused MADAR: no scheduled run starts it." On a retry: "MADAR is already paused." (**proposed**) |
| 3 erase (D6) | `erasing` | 2 of 2 | 3 of 6 | `wipe_source`'s own line (**engine today's format**, `storage.py:1832-1836`), with PR A's `retention_pin` in its delete order: "Wiped MADAR: price_period 1284, offer_state 1284, price_observation 48213, retention_pin 3, source_offer 1284, source_variant 1284, source_product 1284. Backup first: {path}". Then, when there were pins: "3 pinned prices were deleted with the data; the backup keeps them." At 1: "1 pinned price was deleted with the data; the backup keeps it." (**proposed**; omitted at 0) |
| 4 settings (D7) | `removing` | — | 4 of 6 | "Deleted MADAR's 2 saved views, 1 tax rule, 1 retention policy, 14 column settings and 3 attribute promotions. The backup keeps them." Kinds at 0 are left out; with none at all: "MADAR had no settings to delete." (Stage-5 round 2, states-r2-shwc-r2-4: no line calls them "yours". The tax rules are copied from the key's `sources.yaml` entry by the ingest, `ingest.py:950-958`, `tax.py:143`, and the column settings are registered for every column an export touches, `publish.py:239-241`, `fields.py:65`; the `dataset_field` rows are counted as "column settings", which is what they are.) The `currency_rate` rows the same step deletes are what its crawls published, not his (stage-5 round 1), so they get a line of their own when there are any: "Deleted the 4 currency rates MADAR published; the backup keeps them." (**proposed**; the counts are **chosen**; the drawn sources publish none) |
| 5 close the registration (D3) | `removing` | — | 5 of 6 | "Closed MADAR's registration and removed its schedule: no source list, run or schedule shows it now." (**proposed**) |
| 6 remove from `sources.yaml` (D3) | `removing` | — | 6 of 6 | Where the file persists: "Removed MADAR from sources.yaml (C:\Users\Owner\ScrapeX\sources.yaml)." (path **chosen**). On an installed engine: "Left sources.yaml as it is: this engine unpacks it from its bundle at every start and deletes it at exit. MADAR's closed registration keeps it out of your sources." (**proposed**; §2.11) |
| end | — | ✓ | ✓ | `_finish`'s "job completed" (**engine today**, `jobs.py:1385`) |

**PR A splits `wipe_source` in two and widens it.** Today the function takes its own backup inside (`storage.py:1789`) and deletes no pins (`:1803-1822`). It becomes two parts:
- the backup, only when there is something to restore;
- the delete transaction, `retention_pin` and absence rows included.

**Steps 1 to 5 of a Delete (1 to 2 of an Erase) run inside one `write_lock` hold**, so no row can arrive between the copy and the last change. The file step runs after the lock is released, because it writes no warehouse row.

**Settings in the safe order (D7).** Step 4 deletes the key's rows in `dataset_field`, `saved_view`, `retention_policy`, `tax_rule`, `source_attribute_promotion` and the shop's own `currency_rate` rows. These are the tables `sources_admin._KEYED_TABLES` names (`sources_admin.py:43-53`), minus three:
- `source_site` is the registration, closed in step 5;
- `schedule` goes with the registration in step 5;
- `job_log_entry` is run history, which stays in Jobs.

It comes after the erase and before the close, because each is needed only while the step before it can still fail:
- If the erase fails, his settings still describe data that is still there.
- If the close fails, the source is empty and unconfigured, but still listed. A retry finishes it (§2.7).

### 2.5 The order he chooses (D4), and how each order holds the write lock

**The problem, measured.**
- His machine runs 3 jobs at once (`jobs.py:66-70`).
- A deletion holds the write lock from its backup to its last warehouse change. On his 2,148,061,184-byte warehouse that is about 17 s warm and up to about 90 s cold [I, `startup.js:39-55`].
- A crawl's ingest takes the same lock and waits 10 s for it (`jobs.py:1464`, `db.py:495`). Then that source's write is lost (`jobs.py:858-860`).
- Today's `/wipe` and a full rebuild already do this.

He made it his choice. The two orders:

| | **Start it now** | **Wait for running jobs to finish** |
|---|---|---|
| When it starts | At the next dispatch, beside whatever runs. It is dispatched **outside** the "Sites crawled at the same time" budget: `job_capacity` is "the owner's site budget" (`jobs.py:451-464`), and a deletion crawls no site and makes no request. | When every running job has finished. From the moment it is next in the queue, **nothing new starts** until it is done. This is the restore's drain rule (`jobs.py:1717`, `self._reopen`), applied to one job. |
| The write lock | It takes the lock at once, after any write already in progress. While it holds the lock, **a crawl's ingest in this engine waits for it up to the whole-warehouse-copy bound** (600 s, the panel's `restoreCopy`, `startup.js:57-65`) instead of 10 s. `_locked_capture` (`jobs.py:1451-1465`) passes that `timeout_s` while a deletion of this engine holds the lock or waits for it. **Nothing is lost.** | It never contends with a job of this engine. Another app (pid 4312) can still hold the lock, and then it waits, in either order (§2.4's lock line). |
| What crawls see | Their ingest pauses up to about 17 to 90 s [I]. Their rows say "its writes wait for Erase collected data · madar.com" (G3-22a). | They finish as they would have. Jobs that come due meanwhile queue behind it and say "waiting for Erase collected data · madar.com, which runs alone" (G3-01a). |
| What it costs him | About 1 to 2 minutes for the deletion. The running crawls pause once, for that copy. | The deletion waits as long as the longest running job: hours, behind a slow site. Every scheduled run that comes due meanwhile waits too. |
| `_queued_behind` (PR B) | Not queued behind anything | `exclusive: true` on the deletion. `behind_exclusive: {job_ref, job_kind, source_keys}` on each job queued behind it. Both are facts the worker enforces, sent from the one place that knows them (`app.py:5153-5226`'s own rule). |

**What does not change.**
- One writer at a time. `DbLockedError` still means "wait".
- The deletion's own lock loop (log once, check Cancel, stamp the heartbeat, try again) is the same in both orders.
- The raised bound applies only while a deletion holds the lock. A crawl beside a crawl still waits 10 s.
- **Engine-build, reported, not papered over:** if even the 600 s bound runs out, the crawl reads `DbLockedError`'s in-process sentence. It says "another crawl in this runtime is writing to the database …" (`db.py:511-515`) though the holder is a deletion job. The panel's own `database_busy` refusals carry the same wording (§11, item 1).

**Where he chooses: a setting with a default, not a control in the dialog.** His decision is the order. Where it lives is the study's answer, from the sources:
1. **Keep the destructive dialog simple.** `modality.mdx@86c813ec:26`: "**Simple:** No layered elements like subtitles or admonitions unless necessary. Put all the focus on the actions to get out of the dialog." The Text Confirm Dialog is "a deliberate speed bump" with one job: typed intent (`text-confirm-dialog.mdx@86c813ec:7-11`).
2. **Studio's precedent.**
   - **0 of 22** `TextConfirmModal` blocks in `apps/studio/components` hold a choice control (`delete-mock2/scripts/count_dialog_controls.py`, run at the pin).
   - **5 of 110** `ConfirmationModal`s hold a checkbox. All five choose **what** the action covers:
     - "Drop column with cascade?" and its table and entity forms (`DeleteConfirmationDialogs.tsx@86c813ec:260-291`, `:321`, `:456`);
     - "Also remove custom domain add-on" (`CustomDomainDelete.tsx@86c813ec:76-101`);
     - "Skip these queries" when running a notebook (`ExplorerNotebookTab.tsx@86c813ec:537-570`).
   - **None chooses when.** And the docs keep Confirmation Modal away from "irreversible or high-risk actions" (`confirmation-modal.mdx@86c813ec:66`).
3. **The order is a property of his machine, not of one press.** It turns on his job capacity and his warehouse's size, which change rarely. A setting is how the panel already keeps "what runs beside what": "Sites crawled at the same time", with an effect line in his terms (`app.html:2291-2293`, `app.js:1011-1021`). The new fieldset sits right under it.
4. **A per-press choice would also be dishonest about live state.** Whether jobs are running can change between the dialog opening and the press. The worker decides at dispatch, and the dialog could only guess.

**So:**
- **The setting** is "When you erase or delete a source while jobs are running", with two options: "Start it now" and "Wait for running jobs to finish". Each has a one-line consequence, and a hint says "An erase or delete already in Jobs keeps the order it was queued with."
  - It is drawn with the panel's own radio choice (`app.html:413-428`), which is RadioGroupStacked's label plus description (`radio-group-stacked.mdx@86c813ec`).
  - It sits in Settings → Crawl pace and engine and is saved by that section's Save. It is drawn only where the engine deploys `source_delete` (G3-21a, G3-21b, G4-05d).
- **The dialog names the order** in its last paragraph (C-d5). The order is read with the entry page's own read (§6.1), so the dialog opens at once. If that read failed, the paragraph names no order rather than guess one, and says it could not read it (G2-21b).
- **Jobs shows the order** on every row it affects (G3-01a, G3-22a).
- **The default is "Start it now"**, his E2 (2026-10-20), as recommended here before (§10, Q2, closed). It finishes in minutes, loses nothing, and holds no scheduled run back. "Wait" can hold the whole engine for hours. Every drawing uses "now" unless it says otherwise.
- **Not proposed: a per-job override in Jobs** (for example, "Start now" on a deletion that is waiting). It would be a second place to make the same choice. It can follow if the setting proves too coarse.

### 2.6 How a step failure settles

The runner catches each step's failure itself. `_fail_orphan` is only the backstop for a crash ("worker error: {exc}", **engine today**, `jobs.py:1806-1807`).

| Outcome | `status` | `error_summary` (the row's summary line) |
|---|---|---|
| Every step done | `completed` | **A result, drawn muted.** This is the `skipped` precedent: a reason that is not an error, in the same field (`vocab.py:485-490`, `jobsview.js:262-266`). Erase: "Erased 1,284 products and 48,213 rows. Backup: {path}". At 1: "Erased 1 product and 1 row. Backup: {path}". At 0: "MADAR had no collected data to erase. No backup was taken." Delete, at 0, 1 and many of each part (stage-5 round 1, G3-08a, G3-08d, G3-08e; reworded in stage-5 round 2 so its first sentence decides the state and the settle toast can quote it, and so it names the kinds, never "21 of your settings"): "Deleted MADAR and its 1,284 products and 48,213 rows, keeping a backup and a copy of sources.yaml. Also deleted: 2 saved views, 1 tax rule, 1 retention policy, 14 column settings and 3 attribute promotions. Backup: {path}, with scrapex-engine.pre-wipe-MADAR-20261011T091520Z.sources.yaml beside it" (his E3: the first sentence says the way back exists, the last names both copies; on an installed engine, which takes no copy, "…, keeping a backup." and "Backup: {path}", G3-16b) · with no settings: "Deleted ELSEWEDYSHOP and its 1 product and 1 row, keeping a backup and a copy of sources.yaml. It had no settings. Backup: …" (never "0 settings") · with no rows left: "Deleted MADAR, keeping a backup and a copy of sources.yaml. It had no collected data left. Also deleted: …. Backup: …" · with neither: "Deleted MADAR. It had no collected data or settings left, so no backup was taken." (all **proposed engine text, PR B**) |
| A step failed **before any change** | `failed` | No space for the backup: "Nothing was erased: not enough free space for its backup, so free some space first." (**proposed**, stage-5 round 3: what went wrong and what to do first, in the sentence the toast quotes) + "Not enough free space in C:\Users\Owner\.scrapex\engine for a backup of 2,148,061,184 bytes. Free some space or choose another folder." (**engine today**, `storage.py:1130-1132`, verbatim, so the other way out is on the row and in the log). The erase transaction rolled back after the backup: "Nothing was erased: the erase failed and was rolled back (FOREIGN KEY constraint failed)." (SQLite's own message in the brackets) + "The backup it took is at {path}." (**proposed**; no first step is named, because nothing in the panel removes that cause). A Delete whose step-1 copy of `sources.yaml` fails (stage-5 round 4): "Nothing was deleted: sources.yaml couldn't be copied beside its backup ([Errno 5] Input/output error). The backup it took is at {path}." (**proposed**, G3-12c; the error **chosen**). Going on would let step 6 edit the file with no copy beside the backup, the case E3 exists to prevent, and nothing would say so. No first step is named, for nothing in the panel removes an OS error's cause; Retry takes a new backup and copies the file again |
| A step failed **after a change** (Delete only) | `partially_completed` | Paused, then the erase failed: "Erasing MADAR failed: FOREIGN KEY constraint failed. Nothing was erased. Already done: paused. The backup it took is at {path}. A retry takes a new backup first, then carries on from the erase." (stage-5 round 1: the retry backs up again, §2.7, so "skips the finished steps" was untrue.) Erased and settings deleted, then closing failed: "Closing MADAR's registration failed: disk I/O error. Already done: paused, 1,284 products and 48,213 rows erased, its settings deleted. A retry skips those steps." With no settings: "… 1 product and 1 row erased (it had no settings). A retry skips those steps." Closed, then the file failed: "Editing sources.yaml failed: {error}. Already done: MADAR is out of every list (its registration is closed); a retry edits the file again." (**proposed engine text, PR B**. "disk I/O error" is SQLite's `SQLITE_IOERR` text, **chosen** for the drawing) |
| Cancelled at the boundary | `cancelled` | None, as every cancel today (`datasetjob.py:539`). The log says what stayed (§2.4). |

**The fact that decides the state comes first** in every failure summary: what failed, or "Nothing was erased:" and why, with what to do first where the panel has a step to offer (stage-5 round 3, states-r3-shwc-3; `copywriting.mdx@86c813ec:66`) The row clamps the summary to two lines with View log for the rest (`app.js:8451-8463`), so a summary that ends with its deciding fact hides it at every width (stage-4 round 1: G3-12a, G3-14a, G3-20). An engine sentence inside a summary stays verbatim.

- **Why `partially_completed` and never `completed_with_errors`.** The vocabulary defines `completed_with_errors` as "every source ran, but at least one degraded" and `partially_completed` as "a whole source failed" (`vocab.py:477-482`). Read with steps as the units, a failed step stops the job, because the safe order forbids running a later step after an earlier one failed. So nothing "ran but degraded". The file step is last, so nothing follows it either, and its failure is a partial stop like the others.
- **What counts as a change.** On Erase, nothing changes until the erase commits. The backup file is not a change to the data.

### 2.7 Retry

- Retry queues **a new job of the same kind** through the same route, with `confirm:true` and `retry_of`. It takes the order his setting holds at that moment (§2.3).
- **Every step is idempotent:**
  - the backup runs only when there is something to restore (rows, or for a Delete rows or settings);
  - pausing a paused source is a no-op;
  - an empty erase deletes 0 rows, and 0 pins;
  - deleting settings that are gone deletes 0 rows;
  - the close is guarded by `WHERE valid_to IS NULL`;
  - removing an entry the file no longer has is a no-op (`remove_source` returns False, `manifest_io.py:186-202`).
- So a retry finishes what is left and repeats nothing that changed anything.
- **What it repeats: the backup, when there is still data** (stage-5 round 1). After a failed erase (G3-15a, G3-13) nothing was erased, so the retry takes a new full copy before it carries on: about 17 s warm, up to about 90 s cold [I] of write lock on his 2,148,061,184-byte warehouse, and one more copy under the same `pre-wipe-{key}` tag, which keeps 3 (`prune_backups`, decision 4). The summary says so ("A retry takes a new backup first, then carries on from the erase."), and G3-17b draws that backup under its own stamp. After a partial stop past the erase (G3-14a) there is nothing left to restore, so no backup is taken and "A retry skips those steps." is true.
- **The first-press refusals apply.** If another job for the key is open, the retry gets the 409.
- **Retry by one rule** (stage-5 round 3; it replaces round 2's "newest deletion of either kind"). `retryOffered` offers Retry on a `failed` or `partially_completed` deletion only while pressing it could still do something, from lists the page already holds: (1) **no job of its source is open**; (2) **no newer deletion of its source does at least as much** -- a Delete does at least as much as either kind, an Erase only as much as an Erase -- so a newer Delete withdraws an older Erase's Retry (G3-24), and a newer Erase does **not** withdraw an older partial Delete's: the Erase keeps the source, its schedule and its settings, so that Delete's Retry is still the only way to finish it (G3-24b, its dialog G3-24c; states-r3-shwc-1). **A cancelled deletion does nothing** (Cancel is honoured only before the first change, §2.8), so it covers nothing: a Cancel pressed on a Retry's queued job gives the partial Delete it retried its Retry back, the only way to finish a source whose card is gone (not drawn; no drawn Retry changes); (3) **its source can still be reached**: the sources list holds the key, or this very Delete took it out (it stopped after closing the registration, step 5, so its detail read still answers). A key the list does not hold is a key whose detail read and queue door answer 404 (`app.py:2181` builds the list from every manifest entry; `:2359-2362` the 404), so a Retry there could never work and is not drawn (G3-25). A list never read withholds nothing. Every case the round-3 findings list, and the cancelled ones, is a line of `delete-mock2/scripts/retry_rule.mjs`, which runs them against the prototype's own `retryOffered`: thirteen cases, all hold; PR B's test of the pure rule starts from them.
- **A 404 at the press is an answer, said in the row** (stage-5 round 2; round 3). The source can leave between the list the row was drawn from and the press (another window's Stop tracking, a rename). Retry reads `GET /api/sources/{key}` for its counts; that route and the queue door ask the same first question (`app.py:2359-2362`; refusal 1, §2.3), so on a 404 no dialog opens and nothing is sent. The row's own refusal line, the one a refused Cancel uses (`role="alert"`, kept until the job moves), says only what the 404 tells: "MADAR is no longer in your sources, so this erase can't run again." (**proposed panel text**; no promise of where the data is: a rename moves it under another key). The list is read again, the rule withdraws Retry, and focus goes to the row's ⋮, as after any press whose action is gone. No toast (G3-25b).
- **Retry asks for the typed key again**, through the same dialog (§6.1).
  - His ruling SR-11 says erasing is "confirmed by typing, not by an OK" (`docs/archive/RULINGS.md:349`). D5 supersedes only its "two actions" half, and only on the Data card.
  - On a `failed` job, the retry is the first press that erases anything.
  - Studio's Retry buttons ask nothing (`CronJobsTab.CleanupNotice.tsx@86c813ec:259-269`, `PlatformWebhooksEndpointDetails.tsx@86c813ec:123-131`). But their first press asked nothing either, so they do not speak to a typed-confirmed action.

### 2.8 Cancel: yes while queued, waiting or backing up; no after that

- **Precedent.** Studio offers Cancel during a batched deletion (`CronJobsTab.CleanupNotice.tsx@86c813ec:218-241`). The repo's own rule is that a held job stops at its next safe boundary (`jobs.py:167-179`).
- **The engine side (PR B):**
  - `set_control` refuses **Pause** for both kinds. A paused deletion would resume with a stale backup.
  - It refuses **Cancel** once `stage` has left `backing up`.
  - **Two reasons, not one** (stage-5 round 2, refs-r2-J4-removing). While erasing (Erase step 2, Delete step 3) the reason is the repo's: `wipe_source` erases in one transaction (`storage.py:1804` … `:1827`), so there is no boundary inside it (J4). While a Delete removes (steps 4-6: settings, registration, file), the steps **are** separate and a Cancel could settle at the next boundary; it is withheld by **the proposal's own choice** (J4b): a Cancel there would leave G3-14a's state, an erased, unconfigured source still in his list (G3-14c), which only a Retry finishes, for a window of about 3 s by the drawn stamps [I]. The alternative, Cancel offered at those boundaries, is drawn beside it (G3-06 / G3-06s).
  - The rule lives once, where the write happens (`jobs.py:186-202`'s own argument). The panel's `controlsFor` mirrors it, as it mirrors the status rules today (`jobsview.js:245-260`).
- **When Cancel takes effect.**
  - A queued job settles at once. That includes one waiting under "after", and then the jobs queued behind it start. `set_control` writes its cancel line (§2.4) as it settles it.
  - While it waits for the lock, Cancel ends the wait, and the line says nothing was backed up (§2.4, G3-02c).
  - **During the backup, Cancel takes effect when the copy ends.** That can be up to about 90 s on his warehouse [I], and the row says "cancelling at its next safe boundary" (**panel today**, `jobsview.js:241`).
- **The copy itself is not made interruptible.** `backup_database` copies in one call (`archive.py:52`). Making the copy abortable is a separate change and is not proposed.

### 2.9 Capability, the old `/wipe`, and what each engine draws

- **The capability.** `Capability(key="source_delete", since="0.3.10", surfaces=(PANEL, ENGINE), panel_control="source-delete-trigger", …)`, modelled on `version.py:300-315`.
  - **Two keys** (stage-5 round 2, refs-r2-rules-r2-order-capability). PR B is over 1,000 lines by the sheet's own count, so it splits by capability (§12), and each part ships its control beside its key: **`source_delete`** (B1: Erase-as-a-job, Delete, the dialog, the editor's entry, Jobs, E3's copy and restore, and the raised ingest wait; every deletion runs "now") and **`deletion_order`** (B2: the setting and the "after" drain), whose ledger entry claims `deletion_order` in its `settings` (`version.py:132`), so the ledger's guard `test_every_setting_a_capability_claims_is_a_setting_the_engine_has` covers it (the unclaimed-setting guard checks only `crawl_` keys, `tests/test_version.py:205-206`). A B1 engine answers an unknown `deletion_order` with 400 (`app.py:3262-3263`), so the panel draws no fieldset and sends no key there (G4-05e), and its dialog says "now" with no read (G4-05f).
  - The extension floor rises from 0.3.9 to 0.3.10 (`version.py:375-378`), and the Chrome Web Store build is published first. **His Q1.**
- **How the panel tells the engines apart: before the press, never from the answer's shape** (`app.js:946-947`). The three-way gate is `sourceRulesMode`'s (`app.js:1988-2002`), generalised to `capabilityMode(key)`. It then has two callers, `source_rules` and `source_delete`.

| Engine | `capabilityMode` | Card menu | Source editor's "Erase data" | Settings |
|---|---|---|---|---|
| Deploys `source_delete` | present | Separator + **Delete ›** (Erase, Delete) | The shared dialog → `/wipe` queues → the job | The order fieldset and its value in the Save **only where `deletion_order` is also deployed** (B2); a B1 engine has none (G4-05e) |
| Known not to (its report lists no `source_delete`, or it is too old to report) | legacy | Today's menu. No separator, no Delete. | **Today's path, unchanged**: `window.prompt`, then synchronous `/wipe` (`app.js:2488-2519`). This is the precedent "keeps the old controls where it is missing" (`version.py:304-305`, `sourceRulesMode`'s `legacy`). Its 5,000 ms trap stays for old engines only (§11, item 2). | No order fieldset. `deletion_order` is never sent, so an old engine's "unknown setting" 400 cannot happen (G4-05d). |
| Cannot be known (report failed, extension version unread) | refused | Today's menu | The button writes `capabilityRefusal("source_delete")` into `#source-edit-danger-result`, brings that line into view (it sits below the fold, G2-17b and G4-06b), and sends nothing. This is the `source_rules` precedent (`app.js:1983-1985`). | No order fieldset |

### 2.10 What `/api/sources` adds

`deletion_live: true|false` on each price row: is a `source_erase` or `source_delete` job open for this key? It is computed like `interpretation_live` (`app.py:819-843`), with **one** query per request for all keys.

**A yes/no, and only that**, for the precedent's reason (`app.py:825-842`): the card has nothing to narrate, so nothing to get wrong. The card and the editor use it to withhold Delete and Erase (§4).

**And it lists no closed registration (D3).** The list starts from the manifest's entries (`app.py:749`). PR B leaves out every key whose `source_site.valid_to` is set, with the same one query. On an installed engine, the bundled file lists a deleted key again after a restart, and this filter is what keeps it out.

### 2.11 "Removed from your sources", in both places (D3): the seam

**The warehouse is authoritative.** Step 5 closes the registration: `UPDATE source_site SET valid_to = now WHERE source_key = ? AND valid_to IS NULL` (`schema.sql:928-961`). That one row is what every reader asks:

| Reader | Today | With a closed registration (PR B) |
|---|---|---|
| `GET /api/sources` (Run's list, the Data cards, Sources, Jobs' names) | the manifest's entries (`app.py:749`) | leaves the key out (§2.10) |
| `POST /api/jobs` | accepts any key the resolver finds: the manifest, else an open `source_site` row (`sourceresolver.py:61-67`, "`valid_to IS NULL` is the whole of 'live'"). So it still queues a key "Stop tracking" took out of the file (re-run in stage 5, `verify/r6-5`) | also refuses a closed key, with the same 404 "unknown source 'MADAR'" |
| The scheduler | resolves through `SourceResolver(app.state.manifest, …)` (`app.py:622-625`, `jobs.py:1593`) | the resolver answers a closed key as unknown, so no schedule fires it. Step 5 also removes its schedule. |
| A restart | reloads the file (`app.py:573`) | the row survives, so the key stays out even if the file still lists it |
| "Add source" with the same key | `add_source` refuses a key already in the file (`manifest_io.py:108-113`) | reopens the same row (§2.3), so its run history stays joined |

**The file follows.** Step 6 removes the entry from `sources.yaml`, so the file and the warehouse never disagree where the file lasts.
- **The seam.** The job runs on a worker thread **in the web app's own process** (`app.py:622-625`). That thread holds the manifest only as a provider lambda, so it cannot reload `app.state.manifest` itself.
  - PR B gives `JobRunner` one more callable from `create_app`: `remove_from_manifest(key) -> str`. It is exactly what `DELETE /api/sources/{key}` does today (`app.py:2725-2727`): `remove_source(key, app.state.manifest_path)`, then `app.state.manifest = load_manifest(…)`, then `_follow_the_manifest()`.
  - That code is extracted so the route and the runner share it: **two callers of one piece of knowledge**, not a helper with one caller.
  - The web app's manifest is reloaded inside that call, so the next `/api/sources` already agrees.
- **The file now has two writers**: the add, edit, rename and remove routes, and the runner. All of its writes take one in-process lock, as the rename's remove-then-add pair already needs (`app.py:2704-2705`).
- **A runner without the callable** (the CLI, tests) logs "Left sources.yaml as it is: no app holds it here." and finishes. The warehouse already hides the source.
- **An installed engine.**
  - Its `sources.yaml` is the copy PyInstaller unpacks from the bundle at every start (`packaging/build_engine.py:64`, `:170`, `config.py:58`), and the engine deletes it at exit (`app.py:2309-2311`, `manifest_io.py:127-130`, #1583).
  - An edit to that copy would be gone at the next start. So the step checks `enginelaunch.frozen()` (`enginelaunch.py:42-49`) and whether the resolved path is under the bundle's folder. If both hold, it does not edit, and it says why (G3-16b).
  - At the next start the bundled file lists MADAR again. §2.10's filter keeps it out of every list, and the scheduler's resolver keeps it out of every run.
  - `SCRAPEX_SOURCES` pointing at a file of his own (`config.py:643-654`) persists, so that file is edited.

**His E3 (2026-10-20): the file edit is covered by the backup.** So the warehouse and the file never disagree after a restore of a Delete's own backup, as after the Delete (the one case it does not cover is named below, "a backup with no copy").
- **Where the copy lives.** In step 1, right after `backup_now` writes the warehouse copy, the runner copies the engine's `sources.yaml` (`app.state.manifest_path`, through the same seam as step 6) **into the backup's own folder**: his backup folder, else beside the database (`backup_folder`, `storage.py:776-778`). It is named after the backup, `.backup.db` → `.sources.yaml`: `scrapex-engine.pre-wipe-MADAR-20261011T091520Z.sources.yaml`, the same stem, tag and stamp. Its log line follows the backup's (§2.4). It is part of step 1, before the cancel boundary, so a Cancel keeps both copies and says so (G3-04d); and if the copy fails, the Delete fails there, before any change, keeping the backup (§2.6, G3-12c; stage-5 round 4).
- **Never offered as a backup of its own.** `list_backups` globs `{stem}.*backup*` and keeps only the database suffix (`storage.py:907-908`); the copy's name has neither.
- **Pruned with its backup.** The prune's sidecar loop removes `-wal` and `-shm` beside a backup it deletes (`storage.py:1080-1088`); PR B adds the `.sources.yaml` named after it, so the copy goes when its backup goes (3 per tag, decision 4).
- **Listed on its backup.** `GET /api/storage`'s backup entries gain `sources_copy: {name, restores_to}` when the copy is beside that backup (**proposed engine field, PR B**). The Database page's row says "· with its copy of sources.yaml" (G3-26a).
- **Restored with it, both or neither.** Today `POST /api/storage/restore` checks, copies and verifies the backup, then moves the live database aside (`.replaced-{stamp}`, `storage.py:1222-1232`) and puts the copy in place, putting the original back if that switch fails (`:1233-1235`), all under the write lock (`app.py:4084-4107`). PR B adds the file **after the database's checks and just before its switch**, in the same hold: the current `sources.yaml` is moved aside as `sources.replaced-{stamp}.yaml`, the copy takes its place; if the database's switch then fails, the file is put back too, and if the file cannot be replaced the restore refuses with nothing changed. Then the manifest is reloaded through the seam (`load_manifest`, `_follow_the_manifest()`), so the next `/api/sources` lists what the restored warehouse and file both hold. The confirmation says it before the press, with where the file goes and that the current one is moved aside, not deleted (G3-26b); the result line names both files back and both moved aside (G3-26c). All **proposed panel text**.
- **A restore never runs a deletion again** (stage-5 round 4, states-r4-restore-requeues-its-own-deletion). The backup is taken inside the deletion's own step 1, so the restored copy holds that job as running, at "backing up", and its log ends at "Backing up the whole database first." -- the lines after it were written after the copy. At `0951118` the restore releases the worker's connection (`app.py:4101`), the worker reopens and runs the orphan sweep (`_follow_the_warehouse`, `jobs.py:1511`), and the sweep turns every running job, whatever its kind, back into queued (`jobs.py:1322-1324`) on the ground that "the checkpoint records which sources already completed" (`:1296`). That is true of a crawl, not of a deletion: the Delete would run again from step 1 without its typed key, take a new backup and delete MADAR again, and restoring that backup would queue it once more. **PR B: `reclaim_orphaned_jobs` never queues a `source_erase` or `source_delete` again.** One it finds preparing, running or resuming with no runtime behind it settles from its own checkpoint: no change recorded (it was in step 1 or before; E1 put the backup first) → `cancelled`; a change recorded → `partially_completed`, with the runner's own "Already done: …" sentence (§2.6). It logs why, in the sweep's own form (**proposed engine text**): "orphan sweep: job_3f1c0a9be27d was running with no runtime behind it, so it is now cancelled: the sweep never queues a deletion again, and this warehouse holds none of its changes (it was in step 1 of 6, its backup)." The same rule covers an engine restarted after a crash mid-deletion (the startup sweep, `jobs.py:1608`; not drawn). So restoring a Delete's own backup ends that Delete **cancelled** -- no Retry (a cancelled deletion covers nothing and is no failure, §2.7), nothing sent -- MADAR is back in every list with its rows and its entry, and the restore undoes the whole Delete, as E1 and E3 say (G3-26d, G3-26e). Jobs that ran after the copy was taken are not in the restored warehouse's history, as after every restore today. Retry, with its typed key, stays the only way to run a deletion again. **Its limit:** a deletion the copy holds as **queued** -- only under "after", pressed while that backup was being copied -- stays queued, as every queued job does across a reopen today, and runs after the restore as he pressed it (§11 item 24).
- **An installed engine.** Its Delete does not edit the bundled file (step 6, above), so there is nothing to cover: it takes no copy and its log says why (G3-16b), its summary names the backup alone, and its backup is listed and restored as today. Restoring it reopens the registration, and the bundled file still lists the key, so the two agree. `SCRAPEX_SOURCES` pointing at a file of his own persists, so that file is copied. The copy is taken exactly when step 6 will edit the file, in a job that takes a backup: a Retry with nothing left to delete takes neither (G3-08e), and its first job's copy, taken in step 1 before any change (E1), already holds the file as it was before the Delete.
- **The Delete dialog** keeps C-d5's "Restoring that backup from the Database page also undoes every change made after it.": since E3 that is true of the `sources.yaml` edit too, where the file persists.
- **The case E3 does not cover: a backup with no copy that predates a Delete** (not drawn; §11 item 22). Only a Delete's own backup carries a copy. Restoring an older one after MADAR's Delete (G3-26a lists one, "Before an upgrade", 4 October) brings back MADAR's rows and its **open** registration, while the source-tree file no longer lists MADAR, and the restore, as today, leaves the file alone. That is the state "Stop tracking" leaves today (Q5): no card, because the list is the manifest's (`app.py:2181`); the rows kept; the key still resolved from its open registration (`sourceresolver.py:100-111`), so `POST /api/jobs` still queues it. "Add source" with the key puts the entry back (it refuses only a key the file holds, `manifest_io.py:112-113`), and the rows rejoin it. Today's confirmation for such a backup says nothing about it; one sentence there naming the sources the restore brings back without a card would be a new state of the restore dialog, so it is put to him rather than drawn.
- **"Stop tracking" is not this seam, and it is his question (Q5, stage-5 round 1).** The source editor's Stop tracking is `DELETE /api/sources/{key}` (`app.py:2715-2729`): it edits only the file. Its registration stays open, so the resolver still finds the key (`sourceresolver.py:61-67`), `POST /api/jobs` still queues it, and on an installed engine the file edit is undone at the next start (`manifest_io.py:127-130`). All of that is true today. Under D3 the card's Delete records "removed from your sources" in the warehouse; whether Stop tracking records it the same way decides whether there is one representation of "on his list" or two. PR B shares the route's three lines with the runner (above) but does not change what the route does. §10 asks him, with a recommendation.
- **His per-source choices (`source_setting`, `0022:65`)** are keyed on the registration, not the key, so they stay with the closed row. On a reopen they come back, which includes the pause from step 2: **a re-added source starts paused**, and nothing crawls it until he turns it on. That matches "never set a source active without his word". It is his to overrule (§10).

---

## 3. (b) The Jobs row for these kinds

**Every part is the row that ships** (`app.js:8293-8473`). Nothing is added to the row's frame. The new behaviour is in four places:
- two `KIND_LABELS` entries;
- the progress unit;
- `jobWaitingLine`: two stages of a deletion, and the three lines his order (D4) adds. It now also reads the job list and the sources, because a row's note can depend on **another** row; renderJobs counts that line among the row's inputs, so the row redraws when the other job moves;
- `controlsFor`, `primaryControl`, `summaryClass` and `refusalLine` for the two kinds.

**The label repeats the entry point's words.** `KIND_LABELS.source_erase = "Erase collected data"` and `KIND_LABELS.source_delete = "Delete source and data"`. This follows `modality.mdx@86c813ec:25`: "Reiterative: Dialog header and confirmation button text and should match the action and flow on from the entry point" (sic). `jobLabel` then names the job **"Erase collected data · madar.com"** wherever it appears: the row, the mini-player, the Cancel question and the toast. That is the "one name for one job" rule (`app.js:5841-5843`).

| State | Status line (`STATUS_LOOK`, today's) | Progress | Note line (`jobWaitingLine`) | Summary line | Primary | ⋮ |
|---|---|---|---|---|---|---|
| **Order "after" (D4)**: queued while jobs run | [schedule] Queued · Erase collected data | 0 of 2 steps | "waiting for 2 running jobs to finish (onlinestore.heidelbergmaterials.eg; alsweed.sa); nothing new starts beside it" (**proposed panel text**, from `queued_behind.exclusive`) | — | — | View log, Cancel job… |
| …a job queued behind it | [schedule] Queued · Crawl | (its own) | "waiting for Erase collected data · madar.com, which runs alone" (**proposed panel text**, from `queued_behind.behind_exclusive`) | — | (its own) | (its own) |
| **Order "now" (D4)**: a job running beside a deletion that **holds** the lock (backing up, erasing, removing) | [pending] Running · Crawl | (its own) | "its writes wait for Erase collected data · madar.com" (**proposed panel text**: a rule stated from the list, not a claim that it is writing now). **Not while the deletion waits for the lock** (stage-5 round 1): then it holds nothing, and the writer it waits for may be this very crawl's ingest (`capture.py:308`), so the crawl's row has no note (G3-02, G3-02b) | — | (its own) | (its own) |
| Running, waiting for the lock | [pending] Running · … | 0 of 2 steps | "waiting for the write lock — another job or app is writing to the warehouse" (**proposed panel text**, from `stage`) | — | — | View log, Cancel job… |
| Running, backing up | [pending] Running · … | 0 of 2 steps (Delete: 0 of 6) | "backing up the whole database first" (**proposed panel text**) | — | — | View log, Cancel job… |
| Cancelling during the backup | [block] Cancelling · … | 0 of 2 steps | "cancelling at its next safe boundary" (**panel today**, `jobsview.js:241`) | — | — | View log |
| Running, erasing or removing | [pending] Running · … | 1 of 2 steps / 1…5 of 6 | — | — | — | View log |
| Completed | [check-circle] Completed · … | 2 of 2 steps (bar full) | — | **muted**: "Erased 1,284 products and 48,213 rows. Backup: C:\…" (2-line clamp + View log, `app.js:8451-8463`) | — | View log |
| Completed, Delete | [check-circle] Completed · Delete source and data | 6 of 6 steps | — | muted: "Deleted MADAR and its 1,284 products and 48,213 rows, keeping a backup and a copy of sources.yaml. Also deleted: 2 saved views, 1 tax rule, 1 retention policy, 14 column settings and 3 attribute promotions. Backup: …" (E3) | — | View log |
| Failed, nothing changed | [cancel] Failed · … | 0 of 2 steps | — | **red**: "Nothing was erased: not enough free space for its backup, so free some space first. Not enough free space in …" | **Retry** | View log |
| Partially completed | [warning] Partially completed · Delete source and data | 4 of 6 steps | — | red: "Closing MADAR's registration failed: disk I/O error. Already done: paused, … erased, its settings deleted. A retry skips those steps." | **Retry** | View log |
| Cancelled | [block] Cancelled · … | 0 of 2 steps | — | — (the log says what stayed) | — | View log |

**After a Delete, the identity falls back to the key.** Sources no longer lists MADAR, so the row names it "MADAR" alone: no domain, no Arabic name. This is today's rule for a key Sources does not list (`jobsview.js:115-123`, `app.js:8367-8371`).

**Retry.**
- **Where and when.** It is the row's one action (`table.mdx@86c813ec:201`, cited at `jobsview.js:381`), offered by §2.7's one rule (`retryOffered`, pure, in `jobsview.js`), computed from the job list and the sources list the page already holds.
- **The words.** Visible "Retry" is Studio's word (`CronJobsTab.CleanupNotice.tsx@86c813ec:265-267`). The accessible name is today's pattern, `${text} ${named}` (`app.js:8425`): "Retry Erase collected data · madar.com, Started 11 Oct, 9:15 AM → 9:16 AM".
- **What the press does.** It opens the shared dialog, and does not `POST /control` (§6.1). The handler branches in `pressJobControl` (`app.js:8654`).

**Cancel pressed too late.** The poll is 1.5 s, so a press can land after the backup. The route then answers 409 and the row says "Cancel was refused: Erase collected data · madar.com had already started erasing." (**proposed panel text**, a branch of `refusalLine` `jobsview.js:393-396`). Delete reads "…had already started deleting." Today's "…is already running" would be untrue there.

**The log.** View log is today's control (`app.js:8451-8467`, `openJobLog` `:8627-8646`). The lines are §2.4's, each stamped.

**The outcome is said on the page he is on (stage-5 round 1).** The dialog closed when the job was queued, the mini-player hides when it settles, and Jobs announces a status change only into `#jobs-announce`, inside the Jobs view (`app.html:93`). So a deletion that settled while he was on Data drew its outcome (a card gone, or nothing at all for a failure) with no word. Now the panel keeps the deletion jobs its last tick saw open; when one leaves the active list it reads that job once (`GET /api/jobs/{ref}`), redraws what it changed if the tick did not already, and, **off Jobs**, says it in the toast: "Erase collected data · madar.com: completed.", then the summary's first sentence, and for a failed or partial job its next step, "Retry it in Jobs." ("Its log is in Jobs." where Jobs offers no Retry; round 1 had only "…: failed. Its log is in Jobs."; **proposed panel text**, C-t2). The words are Jobs' own announcement (`jobsTake`'s `{jobLabel}: {status}`); the toast is the live region on every view (`app.html:2670`; it is `display: none` while empty, `app.css:307`, so it enters the accessibility tree when written, as every toast today), Sonner's tool for an outcome whose surface has closed (`sonner.mdx@86c813ec:63-64`), with its next step (`:74`). Studio toasts its own batched deletion's outcome the same way (`CronJobsTab.useCleanupActions.ts@86c813ec:111`, `:152`, `:159`). On Jobs the toast stays quiet, because `#jobs-announce` already speaks there (G3-07b, G3-08b, G3-12b). **One outcome per toast** (stage-5 round 3, a11y-r3-2, refs-r3-J11): for Sonner's 4 s (`sonner.tsx@86c813ec:9`), and of the deletions settled in one tick the toast says the most urgent, a failed or partial one first (G3-23). What must persist or be reached is not a 4 s message: every outcome stays on its Jobs row with its summary, its log and its Retry (G3-23b). **Held while a dialog is open** (stage-5 round 4, a11y-r4-1): a deletion that settles while the typed dialog, a question or the restore confirmation is open waits, and the most urgent outcome is said when the dialog closes, after the Data list it is an outcome of has caught up -- the hold `answerConfirm` already runs for the Jobs and Data redraws (`app.js:6138`; `jobsHolding`, `:7974`). If the close says its own outcome (the hand-off after a press, "Queued in Jobs: …"), that stands and the held one stays on its Jobs row, where the hand-off points. No queue: one held outcome, the most urgent. The toast stays under the veil and click-through, as shipped (`app.css:290-291`, `:297-298`), and the control holding focus is kept clear of it (`keepClearOfToast`). G3-23d draws the dialog with nothing over it, G3-23e its close, G3-26f the restore confirmation. **A departure from Sonner**, whose toaster shows the toast at once above Radix modals and takes the pointer there (`sonner.tsx@86c813ec:21-23`; a close button, `:67`), drawn beside it (G3-23s): at 320 Sonner's form covers the typed dialog's bottom 79 px with its actions for 4 s, a press at Cancel's or Erase's centre lands on the toast, and Tab lands on a Cancel painted 0 of its 26 px (SC 2.4.11). Round 3 drew the toast above the veil and click-through, called that Sonner's form, and a press on its words reached the controls it hid (§11 item 18). Round 2 put every outcome of a tick in one toast: up to 28 words and eight lines at 320, dimmed under an open dialog's veil.

**The mini-player** (every tab) draws the job by `jobLabel`, for example "Erase collected data · madar.com — running" with "0% · 0 of 2 steps".
- **It names a deletion whole.** The card draws no status line and the toast is gone after 4 s, so this bar is what names the job on every other tab; the shipped one-line ellipsis cut it to "Erase col…" at 320 px, the action and the source both lost (stage-4 round 1). For the two deletion kinds only, the name wraps (`overflow-wrap: anywhere`) and the progress moves to the line under it (`renderMiniplayer` toggles `mini-wraps`). Every other kind keeps today's one line. Cost, measured (G4-08b, stage-4 round 2): while a deletion is in it the bar is 99 px high at 320 and 400 and 76.5 px at 480, against 50.5 px on one line -- 48.5 px more at 320 and 400, 26 px at 480. In a short panel that hides the Data list's ⋮; whether the name still wraps there is his (§10 item 4), with both options drawn at one moment (G4-08e the wrap, G4-08c one line, G4-08d the name whole in Jobs).
- It hides **Pause** and shows **Cancel** only when `controlsFor` offers it. Today both are always drawn (`app.js:5856-5857`, `:10481-10482`). This is a small change, guarded by a test.
- "View job" stays as it is (Run's Activity, `:10478-10480`).

**Today's slot line names keys.** "waiting for a slot — the engine crawls 3 at a time and is busy with ALSWEED" (`jobsview.js:229-231`) prints keys; the new lines above print the domain, the panel's one identity (#1542). The slot line is not reached by a deletion any more: "now" is dispatched outside the budget and "after" waits for every running job. It is left as it is (§11).

**Pre-existing defect, not fixed here (§11).** The Activity box on Run labels the progress pair "Sites done" for every kind (`app.js:5698`). It would read "Sites done 0 / 2" for an Erase, as it already reads page pairs for an interpretation. The drawing shows it as it is.

---

## 4. (c) The Data card while the job is open, and after

| Moment | The card | Its menu | Evidence |
|---|---|---|---|
| Queued or running | **Unchanged.** Same counts, because nothing is erased until step 2 or 3 commits. Under the order "after" that can last hours (G3-01b). **No status line**: the job is on the mini-player (every tab) and in Jobs. | **Delete › is withheld** (`deletion_live`). The other rows stay. "Update now" is refused by the route's 409 (§2.3), as the interpretation row is (`app.js:6734-6738`). | Withheld, not narrated: `app.py:825-842`, `app.js:6449-6464`. A press already owed is not offered twice. |
| A crawl of MADAR is running (not a deletion) | Unchanged | Delete › **stays live**. Its press gets the 409 inside the dialog (G2-10). | The interpretation row's precedent: "the row stays live and the refusal says why" (`app.js:6734-6738`) |
| Erase completed | **Gone**: 0 observations (`app.js:6198`). The redraw comes from the poll noticing the job settle (`pollJobOnce` → `redrawWhatTheJobChanged`, `app.js:5948`, `:5979`, `:5995-5998`). If it was the only card: "No data yet. Run a crawl from the Run tab." (`:6200`). The toast says "Erase collected data · madar.com: completed" (§3, G3-07b). | — | today's mechanism; the toast is stage-5 round 1's |
| Delete completed | Gone, and gone from Run's source list (`loadSources` in the same redraw) | — | today's mechanism |
| Failed, nothing changed | Unchanged; the toast says "Erase collected data · madar.com: failed. Nothing was erased: not enough free space for its backup, so free some space first. Retry it in Jobs." (§3, G3-12b) | Delete › offered again (the flag is false) | — |
| Partial: paused, erase failed | Unchanged, paused | Delete › offered again. A new Delete and the Jobs Retry both finish it. | — |
| Partial: erased, removal failed | **Gone** (0 rows) while Sources still lists MADAR | — | **Retry in Jobs is the way to finish.** This answers round 2's open item 15, "no Data card offers the remaining step". |

**The editor (same flag).** "Erase data" is hidden while `deletion_live`, and also when `holds` reads all zero ("nothing yet", `app.js:1947-1957`). That is "no live action, no trigger" (`app.js:6802-6809`). **Its holds follow its list row** (stage-5 round 3, states-r3-shwc-4): on any settle, a crawl of it included, `redrawWhatTheJobChanged` reloads the sources list (as today, `app.js:5995-5997`), and when the edited source's row -- its counts or its deletion flag -- differs from the one the holds were drawn beside, the holds are read again (`drawEditorHolds`: one GET `/api/sources/{key}`) and the identity card's "[Row N]" is redrawn from the same row, writing no input, so what he typed stays (G4-12's rule). A settle that did not move the row reads nothing (G4-12). The editor's Erase dialog then names the counts the job would erase (G4-12b, G4-12c). **A source that leaves every list** while its editor is open (its Delete completed) has no editor to stay on: the panel goes back to the Library, as Stop tracking does, and because that swaps the page he was typing in -- a materially changed page state, which a toast must not be the only word for (`sonner.mdx@86c813ec:66`, `:71-72`) -- the Library says it **in its own line**, the panel's inline state component `.banner` (`components.css:370`), Supabase's Admonition with a description and no title (`admonition.mdx@86c813ec:20`): why the page changed, first, then the job's name and how it ended, "MADAR is no longer in your sources, so its editor closed. Delete source and data · MADAR: completed." (a partial one adds "Retry it in Jobs."). The summary's sentence stays on the Jobs row: the Library does not scroll (`app.css:423`), and with that sentence the line was 228 px tall at 320, its end cut where nothing could scroll to it in a 320 px-high panel (G4-13b). Focus goes to that line and that job takes no toast (G4-13; stage-5 round 3, a11y-r3-1). **It clears once focus moves on from it** -- a Tab, a press elsewhere -- or first lands anywhere else, and any navigation still clears it (stage-5 round 4, a11y-r4-2): it was focused and is `role=status`, so it has been said, and while it is up its height comes out of the card (G4-13b: in a 320 px-high panel the list is 0 px tall). Once it clears, every stop of the Library is painted whole (G4-13c). §11 item 21.
- **After its own press, too.** A press already owed is not offered twice, on the editor as on the card (G2-14 re-reads the list): the editor is drawn again from a fresh `/api/sources` read, which lists the deletion open, so "Erase data" is withheld (G2-15b = G2-16b). Its intro, "Two different things. Read which one you want.", is withheld with it: with one action left there are not two things.
- **Its holds line says "rows"**, not "prices": "1,284 products · 48,213 rows". It is the card's word for that count (`[Row 48,213]`), the dialog's and the job summary's, and the dialog now opens over this line (stage-4 round 1, G2-15a). **proposed panel text**, a one-word change to `app.js:1947-1957`.
- **Its paragraph states the backup with its condition** (C-e3): "A backup is taken first whenever it has collected data." replaces "A backup is taken first, always." (`app.html:933-934`). The Erase job takes no backup of a source with no rows (§2.4), and the editor offers "Erase data" while its holds are unread (G2-08), so "always" would promise a copy the job does not take. The new sentence is also true of an old engine, whose synchronous `/wipe` backs up every time (`storage.py:1776-1777`, `:1789`), so one sentence serves both. **proposed panel text** (stage-4 round 2).

---

## 5. (d) The side submenu on the card menu, reusing the grid's model

### 5.1 DRY: one shared module, two callers (chosen), not a copy and not a wrapper

The grid's submenu knowledge is two things. Both would change for the same reason: #1058's keyboard model, or Supabase's SubContent placement.

1. **Placement.** `_position(element, x, y, flipX)`: beside the item, flip to the other side at the edge, clamp 8 px inside the window (`datagrid.js:1301-1311`).
2. **Keys.** The arrow branch of `_menuKeys` (`:1235-1257`):
   - ArrowDown and ArrowUp walk the enabled items, with wrap;
   - ArrowRight on a parent opens its child and focuses the child's first item;
   - ArrowLeft in a child closes it and focuses the parent.

**What this design does with them.**
- **They move into `extension/menus.js`**: `placeFloating(element, x, y, flipX)` and `menuArrowKeys(event, items, {openChild, closeChild, inChild})`.
- **Two callers:**
  - `datagrid.js` keeps its own portal and popup bookkeeping (`_openSubmenu`, `_closeSubmenu`, `_showFloating`) and calls the module;
  - the card menu in `app.js` keeps its own open and close, inside the `<details>`, and calls the module.
- **Rejected alternatives:**
  - *Copying the 35 lines* would make two sources of one keyboard model.
  - *Importing `datagrid.js`* would pull vendored TanStack into the panel (`datagrid.js:20-40`).
  - *Teaching `design/split-button.js` a submenu* would put a second implementation in a file synced to three surfaces, two of which have no submenu (`split-button.js:3-9`).
- **The module needs its own test file.** The grid's two tests (`tests/test_datagrid_dom.py:1229`, `:1293`) must keep passing unchanged. That is the proof the extraction moved behaviour and changed none.
- **Only the card passes `avoid`** (stage-5 round 1). D1 decided (b) for the child of "Delete ›". The grid calls `placeFloating(child, box.right, box.top, box.left)` with no `avoid`, which is its rule as shipped, so its Pin Column submenu lands where it does today at every width (re-measured: 240, 320, 400 and 1000 px identical to `origin/main`, `verify/after-s5r1/r6-2`). An earlier prototype passed the trigger there too, which moved that submenu above its item at 240 and 320 px, a change he never saw. If one rule for both is wanted, the grid's 320 px case is drawn for him first.

### 5.2 Markup: the child stays inside the `<details>`, as a sibling, not nested

```
<details class="split-button-menu">
  <summary … aria-haspopup="menu" aria-expanded>⋮</summary>
  <div class="split-button-options" role="menu">
    … today's rows …
    <div role="separator" class="source-delete-separator"></div>
    <button role="menuitem" class="split-button-option source-delete-trigger"
            aria-haspopup="menu" aria-expanded="false" aria-controls="del-MADAR">
      [trash?] Delete  [chevron-right]</button>          ← no data-split-action
  </div>
  <div id="del-MADAR" class="split-button-options source-delete-choices" role="menu"
       aria-label="Delete" hidden>
    <button role="menuitem" data-split-action="erase">Erase collected data
      <span>Keeps the source and its schedule.</span></button>
    <button role="menuitem" data-split-action="delete">Delete source and data
      <span>Removes the source and what it collected.</span></button>
  </div>
</details>
```

Why this shape:
- **Inside the `<details>`.**
  - `split-button.js`'s outside-press test, `menu.contains(event.target)` (`:63-67`), counts a press on the child as inside, with no change to the shared file.
  - Closing the menu hides the child with it, so nothing is left floating.
  - Escape in the child reaches the `<details>` handler (`:57-62`): the whole menu closes and focus returns to ⋮. That is the grid's own Escape: "closes the whole popup, focus to the anchor" (`datagrid.js:1268-1274`).
- **A sibling of the parent `role=menu`, linked by `aria-controls`.** This avoids round 1's `role=menu` nested directly inside `role=menu` (round 2 §8 item 4). The grid portals the child for the same effect (`datagrid.js:1219`).
- **The trigger carries no `data-split-action`**, because `split-button.js:70-74` closes the menu on any such press. It opens the child on click and on `pointerenter` (`datagrid.js:1193-1199`). A `pointerenter` on any sibling row closes the child (`:1199`).
- **`position: fixed`**, set by `placeFloating`. Width is the card menu's own floor and cap, `11rem`–`12rem` (`app.css:613`). The look is SubContent's: `min-w-32` (128 px) is under the floor, and `shadow-lg` is `.dg-submenu`'s (`grid-theme.css:396-399`, `dropdown-menu.tsx@86c813ec:70`).

### 5.3 Placement at 320, 400 and 480: (b), his choice (D1)

**Decided (D1, 2026-10-11): (b).** When the grid's rule would put the child over its own "Delete ›", the child opens above it. (a) and cmpS are declined, and are kept below and in the drawings only as labelled references, so the reason stays visible. What follows is the study he chose from.

**The constraints [R].**
- The rail is `position: relative; z-index: 30` (`app.css:1338-1339`).
- An open card menu is lifted only to `--z-overlay`, 20 (`app.css:601-603`, `tokens.css:453-455`).
- The panel's own overlay rule is "inside the content column, never over the rail" (`app.css:290-291`, the toast).

So a child kept inside the card's stacking context **cannot paint over the rail**. Round 1's `cmpS`, which he chose then and declined with D1, was a box portaled to `<body>` and shifted over the rail by 52 and 56 px (`delete-mock/measure/cmpS-light@{320,400}.json`, `regions_found`).

**The reused rule, computed [I].** These come from round 1's measured menu and "Delete" row boxes (`cmpS-light@*.json`, `menu.last_row`). The child is 176 px wide (the 11rem floor) and about 140 px high (two 3-line rows at 66 px [I]). Stage 4 measures it again.

| Width | Delete row (x, top) | **(a) Grid rule as shipped**: right of the row; if it overflows, flip to the row's left; clamp 8 px | **(b) (a) + "never over its own trigger"**: when (a) would cover the trigger row, put the box's bottom at the row's top | cmpS (what he saw) |
|---|---|---|---|---|
| 320 | 18–199, 525 | x 8–184, y 525–665: **covers the trigger row x 18–184, the label "Delete" included**. Rail clear. | x 8–184, y 385–525: covers menu rows above; trigger visible. Rail clear. | x 192–320 over the menu 12 px and **the rail 52 px** |
| 400 | 90–271, 491 | x 8–184, y 491–631: **covers the trigger x 90–184, the label included**. Rail clear. | x 8–184, y 351–491. Rail clear. | over the menu 4 px and **the rail 56 px** |
| 480 | 170–351, 473 | x 8–184, y 473–613: covers the trigger x 170–184 (the glyph column), label visible | x 8–184, y 333–473 | flipped left, x 37–165, beside the menu |

**Why (b) was recommended, and chosen.**
- **Under (a), the first choice lands under the pointer.**
  - With a mouse, `pointerenter` on "Delete ›" opens the child over the row. The click he aims at "Delete" then lands on **"Erase collected data"** and opens the Erase dialog.
  - That press is guarded (the dialog asks for the typed key), but it is a misdirected press. It occurs at 320 and 400, the two widths he uses most narrowly.
  - [I]. Stage 4 measures it: hover the trigger, press at the same point, and record which element received the press.
- **(b) keeps the trigger in view and under the pointer, and stays off the rail.**
- **The grid is untouched by (b).** It never passes `avoid` (§5.1), so its submenu keeps the shipped rule at every width, and its tests are unchanged (`test_datagrid_dom.py:1293` asserts `sub.right <= menu.left + 1`).
- **Short panel.** When (b) has no room above (the row near the top of a 320 px-high panel), it falls back to (a) below, then to the clamp. The box always stays inside the window; the grid already clamps `top` (`datagrid.js:1311`).

**cmpS cannot be built as he saw it without two departures.**
- A portal above the rail would break the panel's "never over the rail" rule (`app.css:290-291`).
- A portal outside the `<details>` would need `split-button.js`'s containment test changed in its three synced copies.
- So cmpS was drawn as the reference he had chosen, beside (a) and (b). **He picked (b) (D1).**

**The cost of (b), measured, and kept on the record.**
- **It covers the rows above "Delete ›".** At 320 and 400 that includes "Export to Google Sheets", so a pointer moving up to Export lands in the child ("Delete source and data") and the child stays open (G1-09). At 480 the child closes and the menu stays. Under (a), the declined rule, the child closes at every width (G1-09a, reference). A misdirected press under (b) still meets the typed key.
- **What closes it, measured** (G1-09, after its shot): the pointer resting 300 ms on another row of the menu (hover intent, §5.5), focus entering another row of the menu, Escape (the whole menu), a press outside the menu, a scroll of the list. **What does not:** the pointer leaving the child for anything that is not a menu row, since the grid's model has no pointer-leave close (`datagrid.js:1193-1199`); and ArrowLeft while focus is on ⋮, since ArrowLeft closes it only from inside the child (`menus.js` `menuArrowKeys`).
- **At 480 it also overlaps the parent menu.** No width here has room for the child beside the menu, so the grid's rule flips it left of "Delete ›" and clamps it 8 px inside the window; at 480 that puts it 35 px over the parent menu across its whole height, and the four rows under it ("Recent changes", "Source settings", "Edit schedule", "Export to Google Sheets") show only as fragments of their labels (G1-03b and every (b) state at 480; the sheets' "Child box" line prints the overlap). Its edge (`--line-strong`) and `shadow-lg` are what separate it from those rows, and that edge measures 1.43–1.65:1 (§11 item 14).

### 5.4 Keys: the grid's keys, both levels; Tab and Escape stay as today

- **Inside the card menu and the child**, `menuArrowKeys` applies (§5.1):
  - ArrowDown and ArrowUp walk, with wrap, skipping disabled rows;
  - **ArrowRight** on "Delete ›" opens the child and focuses "Erase collected data";
  - **ArrowLeft** in the child closes it and focuses "Delete ›".
- **Enter or Space** on "Delete ›" opens the child without moving focus. That is the grid's behaviour (its click handler, `datagrid.js:1196`). Tab or ArrowRight then enters the child. APG Menu has Enter also focus the first child item. That difference belongs to #1058 together with the grid's, and it is named there, not changed here.
- **Focus entering another row of the parent menu closes the child** (stage-5 round 1, a11y-r1-A3-1): the pointer rule, copied to the keyboard. Under (b) the child sits over the rows above "Delete ›", so after Enter, ArrowUp put focus on "Export to Google Sheets" with that row 0 % visible at 320 px under the child (WCAG 2.2 SC 2.4.11), and Enter there ran it. Now the child closes as focus arrives, and the row and its ring are in view (G1-06c: 0.93–0.96 of the row at 320, where the list already clips the menu's left edge; 1 at 400 and 480). It is a `focus` listener on those rows, the card's own, so the grid is unchanged and a press on the menu's padding still runs nothing.
- **Escape** anywhere closes the whole menu, and focus returns to ⋮ (`split-button.js:57-62` = `datagrid.js:1268-1274`).
- **Tab** moves on, as today. The child comes right after the options in DOM order, so Tab from "Delete ›" reaches "Erase collected data".
  - Leaving by Tab does not close the menu. That is pre-existing (round 2 §8 item 17), and §11 records it.
  - **No `focusout` handler is added.** Round 1's handler, keyed on `relatedTarget`, crashed and closed the menu on a press on its own padding.
- The extension then has **two menu keyboard models**, not three: the grid and the card menu share one, and the Jobs row keeps its APG Menu Button keys (`app.js:8520-8531`). Gap row `docs/DESIGN-SYSTEM-SOURCES.md:218` (#1058) is widened to name APG Menu's submenu keys.

### 5.5 How it closes, and what must not close it

| Press or event | Child | Menu | Why |
|---|---|---|---|
| Escape | closes | closes, focus → ⋮ | `split-button.js:57-62` |
| ArrowLeft in the child | closes, focus → "Delete ›" | stays | `menus.js` (grid `:1249-1256`) |
| The pointer **resting 300 ms** on another row | closes | stays | grid `:1199`, with hover intent (stage-5 round 1): the close waits 300 ms and is cancelled if the pointer enters the child or "Delete ›" first. Under (b) a straight move from "Delete ›" to a choice crosses the uncovered part of "Export to Google Sheets" at 480 px, and an immediate close there sent the press to ALSWEED's card behind the menu (G1-09b). 300 ms is Radix's submenu pointer grace as recalled; its source is outside the sparse checkout and was not re-read [I] |
| Focus entering another row of the parent menu | closes | stays | the pointer rule, copied to the keyboard (§5.4, G1-06c) |
| The pointer leaves the child for anything that is not a menu row | **stays** | stays | the grid's model has no pointer-leave close (`:1193-1199`); measured, G1-09 |
| ArrowLeft with focus on ⋮ (not in the child) | **stays** | stays | `menuArrowKeys` closes only from inside the child; measured, G1-09 |
| A press outside the `<details>` (another card, the rail, the page) | closes | closes | `split-button.js:63-67` |
| **A press on the child's padding, on the separator, or between rows** | **stays** | **stays** | containment. No `focusout` handler, so no crash. **Focus stays where it was**: the menu's `mousedown` keeps such a press from handing focus to the card (a link outside the `<details>`, where Escape and the arrows no longer reach the menu and Enter would open the dataset behind it); Escape still closes the menu. Measured in G1-07. |
| Choosing a choice | closes | closes, the dialog opens | `split-button.js:70-74` |
| The Data list scrolls | closes; focus → "Delete ›" if it was inside | stays (it scrolls with its card) | the grid closes what a scroll would strand (`datagrid.js:1145-1148`) |

### 5.6 When the engine lacks `source_delete`, and the one-child rule

- **No "Delete ›" row and no separator at all** (§2.9). Erase-on-the-card exists only as a job, so an old engine has no live child. The rule is "no live action, no trigger" (`app.js:6802-6809`).
- **"One child in a submenu" cannot occur under one capability**, so no code is written for it. If a later change makes it reachable (#1650's "Remove from the list" alone, say), the rule is: **a lone live choice is a plain row with its full label, never a one-item submenu.**
- The evidence for that rule [R, script `delete-mock2/scripts/count_subcontent.py`]: 34 `*SubContent` blocks in `apps/studio/components`, `packages/ui/src`, `packages/ui-patterns/src` and the registry, and **0 static single-item submenus**. The smallest fixed submenu holds 2 items. The six one-item counts are `.map()` lists of variable length.

### 5.7 Live redraws while it is open, and where focus goes

- **`loadDatasets` is held while a card menu, its child or the shared dialog is open.** It runs once they close. This is Jobs' precedent (`jobsHolding` = menu ∥ filter ∥ confirmation, `app.js:7974-7977`; the held render runs on close, `:8517`, `:8565`).
- **Focus after the held redraw:**
  - to the same card's ⋮, found by key;
  - if that card is gone (its job completed meanwhile), to the ⋮ of the card now at that position, else the last card's ⋮;
  - else to the empty-state line, given `tabindex="-1"`.

---

## 6. (e) The shared dialog

### 6.1 Three entry points, one dialog

| Entry | Kinds | Counts come from | Focus returns to | Hand-off |
|---|---|---|---|---|
| Card menu choice | Erase, Delete | the card's own row (`products`, `observations`), so no request | the card's ⋮. The card is still there, because the job has not run. | toast |
| Source editor "Erase data" | Erase | the editor's `holds` (`app.js:1947-1957`). If unread ("…" or "—"), the count-free body. | "Erase data" when he cancels. After the press queues the job, "Erase data" is withheld (§4), so focus goes to the section's heading, "Remove or erase" (`tabindex="-1"`, APG Dialog's logical place when the invoker is gone), kept clear of the toast (G2-15b) | toast |
| Jobs row "Retry" | the row's kind | `GET /api/sources/{key}` `holds`, one request, beside the order's read; Retry shows the panel's in-flight look (aria-disabled, aria-busy) and keeps focus while they run (G2-23). If the counts' read fails, the count-free body says so. | the row's ⋮ (Retry is withdrawn, §3) | toast; the new row appears at the top |

**Every entry also reads his order (D4), with its own read, before the press** (stage-5 round 1, states-r1-R5-S1; `readDeletionOrder` in the prototype): the Data list beside `/api/sources`, the source editor beside its holds, Retry beside its counts. **The dialog then opens with no request**, in under 60 ms in every drawn state (`dialog_drawn_ms_after_press`). Before, it awaited `GET /api/settings` (and on Data the Sources payload) after the press: up to 5 s with nothing drawn and focus on `<body>`, 10 s from Retry, and a second press in that gap swapped the dialog and cleared what he typed (`verify/open_latency`). The Data list does not wait for the settings read, so a slow one never holds the cards back. The last paragraph names the order (C-d5). If the read failed or has not answered, it names none and says so (C-d5 unread, G2-21b). Read per page, not per panel, so a change he saved in Settings is what the next Data page says.

### 6.2 Composition: TextConfirmModal is the base [R]

- **Title**, a question that repeats the entry point (`copywriting.mdx@86c813ec:195-201`, `modality.mdx@86c813ec:25`).
- **Named line**: `madar.com · MADAR`, the Arabic name under it. The bidi treatment is `sourceIdentity`'s (`app.js:1569-1590`).
- **Body**: consequences, active voice (`copywriting.mdx@86c813ec:204-209`). Delete's has three paragraphs: what it does, which settings go (D7), and the order and the backup (D4). Erase's has two. **No control is added to the body** for the order (§2.5): the dialog stays TextConfirmModal's composition, as all 22 of Studio's are.
- **Field**: "Type MADAR to confirm." (`TextConfirmModal.tsx@86c813ec:183-205`). The match is **trimmed and case-sensitive** (`:94-101`).
- **Cancel** is TextConfirmModal's opt-in (`text-confirm-dialog.mdx@86c813ec:63-65`).
- **The action** is danger and stays **disabled until the trimmed key matches** (`:230-247`). A mismatch shows no message, because Supabase shows none while the action is disabled (round 1, F7).

### 6.3 The press, under the 5,000 ms the panel gives `/api/sources/*`

| Part | While the queue answers (usually under 1 s [I]) | Source |
|---|---|---|
| Action | **"Queueing the erase…"** / **"Queueing the delete…"**, with `aria-disabled` and `aria-busy`. Focus stays on it. | `copywriting.mdx@86c813ec:176-184` "Describe what's happening". It is preferred to `:186-191` "Match the action verb", because the press only queues: "Erasing collected data…" would be untrue for the half second it shows. The press-in-flight pattern is `components.css:449-455` (#1542). |
| Cancel | disabled | `TextConfirmModal.tsx@86c813ec:220-229` |
| Escape and the veil | ignored | `DeleteProjectModal.tsx@86c813ec:147-149` |
| Field | **enabled** | `TextConfirmModal.tsx@86c813ec:207-212`. Round 1's disabled field (a departure) is dropped: the press is too short to need it. |
| Status (hidden, `role=status`, polite) | the same "Queueing the erase…" | round 2's split (`sonner.mdx@86c813ec:66-70`) |

### 6.4 Refusals and no answer: inline, `role="alert"`, below the actions; the dialog stays

- **The rule.** A failed submission that leaves the form visible is shown inline (`forms.mdx@86c813ec:60`, `sonner.mdx@86c813ec:66-70`, `connect-interstitials.mdx@86c813ec:214-216`).
- **The field keeps the typed key.** The action stays pressable, and focus stays on it.
- **The panel shows the engine's sentence verbatim and adds nothing.** Round 2's s10b said "nothing" twice, because the panel appended "The engine changed nothing." to an engine sentence that already said it. The one exception is the 409, which the panel names itself from the refusal's fields (C-d11), so the job is named the way Jobs names it.

| Answer | Shown |
|---|---|
| 409 `source_busy` | the open job by its Jobs name, from the refusal's fields: "Crawl · madar.com is running. Let it finish, or cancel it in Jobs, then try again. Nothing new was queued." When `cancellable` is false (a deletion past its backup): "Erase collected data · madar.com is running. Let it finish, then try again. Nothing new was queued." (**proposed panel text**, C-d11, over **proposed engine fields, PR B**, §2.3; G4-09b). Without the fields, the engine's `detail` verbatim |
| 404 | "unknown source 'MADAR'" (**engine today**, `app.py:2743-2744`) |
| No answer within 5,000 ms (a `TimeoutError`, `startup.js:215-217`; not `kind:"http"`, `backend.js:157-160`) | "No answer from the engine. If your press reached it, the job is listed in Jobs." (**proposed panel text**) |
| Any other failure without an HTTP answer (connection refused or dropped) | "Couldn't reach the engine. If your press reached it, the job is listed in Jobs." (**proposed panel text**; the first sentence is today's phrase, `app.js:6271`) |

**Only a press that starts on the veil closes the dialog** (stage-5 round 1, a11y-r1-A3-3). He may select the key to copy it: a drag that starts in the card and is released on the veil fires its click on the veil, their nearest common ancestor, and that closed the dialog with the typed key. The veil now answers "no" only to a click whose press began on it; a plain press on the veil still closes it (G2-22). Radix's Dialog, under TextConfirmModal (`TextConfirmModal.tsx@86c813ec:135-144`), dismisses on a pointerdown outside, so a drag from inside never closes it. The card takes `tabindex="-1"`, so a press on its own text keeps focus inside the dialog rather than on `<body>`.

**Why no "Check again".** A second press is safe:
- if the first reached the engine and its job is still open, the engine refuses the second with the 409 that names it;
- if that job already finished, the second queues a job whose steps find nothing to do (§2.7).

So nothing claims what the panel cannot know, and no read is added.

### 6.5 Success: the dialog closes, a toast confirms, focus goes back

- **The toast** is "Queued in Jobs: Erase collected data · madar.com" (**proposed panel text**). It goes through today's `showToast` (`app.js:7099-7105`), and the label is `jobLabel`, the job's one name.
  - Supabase: "Use a toast … to confirm an operation after its originating surface has closed" (`sonner.mdx@86c813ec:63-64`).
  - The pattern is the panel's own: "Enabled scheduled runs for {site}" (`app.js:7155`).
- **Then `pollJob({fresh:true})`.** The mini-player shows the job on every tab within one read. That is the call `pressJobControl` already makes (`app.js:8680`).
- **Focus goes back to the invoker** (§6.1, APG Dialog). `keepClearOfToast` keeps the focused element clear of the toast (`app.js:7170-7176`): the card's ⋮ itself, not its whole card (centring a whole card in a short list carried the ⋮ above it, G4-08b), and on the editor the section's heading (G2-15b).
- **Only a box he can scroll back moves.** Today's `keepClearOfToast` calls `scrollIntoView`, and a plain `focus()` scrolls the same way: both scroll every ancestor that is a scroll container, and `overflow: hidden` makes one. In a short panel that scrolled `#view-data > .card` (`app.css:424-430`) and sliced its "Browse Data" heading, with no scrollbar to undo it (G4-08b, stage-4 round 2). The build scrolls only the nearest ancestor whose overflow is `auto` or `scroll` (the Data list, the Jobs view, the editor), for the toast and for the redraw's focus return (§5.7, `focus({preventScroll: true})` then that scroll). The drawings measure every page for a hidden box with a scroll offset; none is left.
- **The toast needs one CSS line**, `overflow-wrap: anywhere` on `.toast`. At 320 its inner width is about 196 px [I: 320 − 16 − (52 + 16) − 2×20 padding]. "onlinestore.heidelbergmaterials.eg" is one unbroken word of about 210 px [I].
- **Why not a result line with a control (round 1's R1).**
  - The originating surface is gone, and Supabase's answer for that is the toast.
  - `#datasets-msg` is never cleared (round 2 §8 item 18), so "queued" would go stale there.
  - A long line swallowed the list in a short panel (R2-A1).
  - The toast is `pointer-events: none` by design (`app.css:290-297`), and a timed control would need WCAG 2.2.1 handling. The job is reachable from Jobs (the rail) and from the mini-player.

---

## 7. (f) Exact copy

**Counts** use `fmtCount` (or `toLocaleString`), with singular forms "1 product", "1 row", "1 pinned price", "1 saved view", "1 tax rule", "1 retention policy", "1 column setting", "1 attribute promotion" and "1 running job". **0** occurs only on a Retry of a Delete whose erase finished (the dialog) and on a completed job that found nothing (the summary). **Unknown** occurs when `holds` is unread. Checked against `copywriting.mdx@86c813ec`: sentence case (`:231`), verbs (`:19-36`), outcomes (`:23-29`), loading (`:174-191`), consequences and active voice (`:193-209`).

| Id | Where | String | Whose |
|---|---|---|---|
| C-m1 | menu trigger | Delete | his word (round 1 M4) |
| C-m2 | choice 1 | Erase collected data / Keeps the source and its schedule. | panel copy, round 1 (approved through 3 rounds) |
| C-m3 | choice 2 | Delete source and data / Removes the source and what it collected. | panel copy, round 1. "Removes" is true by D3. It does not name the settings: the line stays one short consequence, and the dialog names them (C-d4b) |
| C-d1 | Erase title | Erase collected data? | panel, round 1 |
| C-d2 | Delete title | Delete source and data? | panel, round 1 |
| C-d3 | Erase body, many / 1 / 0 / unknown / unreadable | "Erasing deletes the 1,284 products and 48,213 rows MADAR has collected, including any pinned prices. MADAR stays in your sources with its schedule, its settings and any currency rates it published, so its next run collects again from scratch." · "…the 1 product and 1 row ELSEWEDYSHOP has collected, including any pinned prices…" · at 0: "MADAR has no products or rows left, so erasing finds nothing to delete. MADAR stays in your sources with its schedule, its settings and any currency rates it published." · unknown: "Erasing deletes the products and rows MADAR has collected, including any pinned prices. MADAR stays…" · unreadable (the read failed): the same, then "How many products and rows MADAR holds couldn't be read just now." | panel, round 1, revised: "including any pinned prices" (D6; the card does not know whether there are any, so the words claim none) and "its settings" (D7: Erase keeps them; "its", not "your", since stage-5 round 2). **Stage-5 round 1:** Erase keeps a key's published currency rates (`wipe_source` deletes no `currency_rate`, `storage.py:1803-1822`), so the body says so and no longer says "everything it collected"; a failed count read is said (G2-08). **proposed panel text** |
| C-d4 | Delete body, many / 1 / 0 / unknown / unreadable | "Deleting pauses MADAR, deletes the 1,284 products and 48,213 rows it collected (including any pinned prices and any currency rates it published) and removes it from your sources. Its run history stays in Jobs." · "…deletes the 1 product and 1 row it collected (including …)…" · at 0: "MADAR has no products or rows left. Deleting pauses it, deletes any currency rates it published and removes it from your sources. Its run history stays in Jobs." · unknown: "Deleting pauses MADAR, deletes the products and rows it collected (including …)…" · unreadable: the same, then "How many products and rows MADAR holds couldn't be read just now." The schedule and the settings are C-d4b's paragraph. | **proposed panel text** (D6, D7). **Stage-5 round 1 (states-r1-R5-H3):** a key's `currency_rate` rows are written by its crawls (`rates.py:312`, `ingest.py:1201`, `capture.py:366`), so they are named among what it COLLECTED. What D7 deletes is unchanged. **Already paused** (the row the entry point read says `active: false`, as on a Retry after "Paused MADAR"): "MADAR is already paused. Deleting removes it from your sources with the 1,284 products and 48,213 rows it collected (including any pinned prices and any currency rates it published). Its run history stays in Jobs." · at 0: "MADAR has no products or rows left and is already paused. Deleting removes it from your sources with any currency rates it published. Its run history stays in Jobs." (stage-5 round 2: never "Deleting deletes"). **D5:** all of this happens in one press on the Data card, which supersedes his ruling SR-11 there only. The source editor keeps its two actions. |
| C-d4b | Delete body, second paragraph (D7) | "It also deletes its schedule, any tax rules and column settings it has, and any saved views, retention policy and attribute promotions you set for it." (stage-5 round 2, states-r2-shwc-r2-4; was C-d4's "its schedule and any settings you made for it" and "Those settings are its saved views, tax rules, retention policy, fields and attribute promotions.": the tax rules come from `sources.yaml` through the ingest and the column settings from exports, so neither is "you made"; C-d4's first paragraph now ends at "removes it from your sources", and an already-paused source reads "MADAR is already paused. Deleting removes it from your sources with the 1,284 products and 48,213 rows it collected (…)") | **proposed panel text**; the kinds are `sources_admin.py:43-53`'s, minus the schedule (closed with the registration, named in C-d4), the run history (kept) and the currency rates (collected, named in C-d4; stage-5 round 1) |
| C-d5 | both, last paragraph: the order (D4) and the backup | **With rows to erase (the backup is certain): now:** "ScrapeX runs it now as a job in Jobs and backs up the whole database first; running crawls' writes wait for it. Restoring that backup from the Database page also undoes every change made after it." · **after:** "ScrapeX runs it as a job in Jobs once any running jobs finish, and nothing new starts beside it. It backs up the whole database first. Restoring that backup…" · **setting unread:** "ScrapeX runs it as a job in Jobs and backs up the whole database first. Restoring that backup…" **At 0 or unknown, the backup is stated with its condition**, because the job backs up only when there is something to restore (§2.4): Delete at 0 or unknown (now): "ScrapeX runs it now as a job in Jobs; running crawls' writes wait for it. It backs up the whole database first if anything of MADAR's is left to delete; with nothing left, it takes no backup. Restoring a backup from the Database page also undoes every change made after it." · Erase unknown: "…if MADAR has products or rows; with none, it takes no backup." (G2-07, G2-08; stage-4 round 1, reworded in stage-5 round 1 to match C-d4's currency rates) · **setting unread** (failed or not answered yet; stage-5 round 1): the order-free sentence, then "Whether it starts now or waits for running jobs follows your setting in Settings, which couldn't be read just now." (G2-21b) | **proposed panel text** |
| C-s1 | Settings legend (D4) | When you erase or delete a source while jobs are running | **proposed panel text** |
| C-s2 | option 1 | Start it now / Running crawls keep going. Any write they make while it backs up and erases waits for it instead of failing. | **proposed panel text** |
| C-s3 | option 2 | Wait for running jobs to finish / Nothing new starts beside it, so scheduled runs wait too. It can wait as long as the longest running crawl. | **proposed panel text** |
| C-s4 | hint | An erase or delete already in Jobs keeps the order it was queued with. | **proposed panel text** |
| C-s5 | after Save | saved — it applies to the next crawl, not one already running | **panel today** (`app.js` `saveCrawlSettings`), unchanged; see §11 |
| C-d6 | field | Type MADAR to confirm. · placeholder: Type the source key | `TextConfirmModal.tsx@86c813ec:183-205` form |
| C-d7 | buttons | Cancel · Erase collected data / Delete source and data | round 1 D7 |
| C-d8 | pressing | Queueing the erase… / Queueing the delete… | **proposed panel text** (§6.3) |
| C-d9 | no answer | No answer from the engine. If your press reached it, the job is listed in Jobs. | **proposed panel text** |
| C-d10 | network failure | Couldn't reach the engine. If your press reached it, the job is listed in Jobs. | **proposed panel text**, first sentence today's (`app.js:6271`) |
| C-d11 | 409 busy | Crawl · madar.com is running. Let it finish, or cancel it in Jobs, then try again. Nothing new was queued. · (a paused job; stage-5 round 2) Crawl · madar.com is paused. Resume it and let it finish, or cancel it in Jobs, then try again. Nothing new was queued. · (a deletion already queued) Erase collected data · madar.com is queued. Let it finish… · (`cancellable` false: a deletion past its backup; stage-5 round 1) Erase collected data · madar.com is running. Let it finish, then try again. Nothing new was queued. · (a pausing job; stage-5 round 3) Crawl · madar.com is pausing. Cancel it in Jobs, or resume it once it has paused, then try again. Nothing new was queued. · (a cancelling job) Crawl · madar.com is cancelling. Try again once it has stopped. Nothing new was queued. | **proposed panel text** from the 409's **proposed engine fields** (`job_kind`, `status`, `source_keys`; PR B): `jobLabel` and `statusWords`, the Jobs row's own name. The engine's `detail` ("job_3f1c0a9be27d is running for MADAR. … Nothing was queued.", **proposed engine text**) is shown only when the fields are absent |
| C-d12 | 404 | unknown source 'MADAR' | **engine today**, `app.py:2743-2744` |
| C-t1 | toast | Queued in Jobs: Erase collected data · madar.com | **proposed panel text** |
| C-t2 | toast, when a deletion this panel saw open settles, off Jobs (stage-5 rounds 1-3); while a dialog is open, said when it closes (round 4) | "{jobLabel}: {status}.", then the summary's first sentence, then for a failed or partial job its next step: "Erase collected data · madar.com: completed. Erased 1,284 products and 48,213 rows." · "Erase collected data · madar.com: failed. Nothing was erased: not enough free space for its backup, so free some space first. Retry it in Jobs." · "Delete source and data · madar.com: partially completed. Closing MADAR's registration failed: disk I/O error. Retry it in Jobs." ("Its log is in Jobs." where Jobs offers no Retry). **One outcome per toast**, for Sonner's 4 s; of several settled in one tick, the most urgent (G3-23) | **proposed panel text**; `copywriting.mdx@86c813ec:66`, `:91`, `sonner.mdx@86c813ec:74`; the first sentence is the engine's, written to decide the state and, for a failure, to say what to do first (§2.6) |
| C-r1 | the Jobs row's refusal line, a Retry whose source left between the draw and the press (stage-5 round 3; was a toast) | MADAR is no longer in your sources, so this erase can't run again. (a Delete: "… so this delete can't run again.") | **proposed panel text** (G3-25b) |
| C-l1 | the Library's line, when the open editor's source was deleted (stage-5 round 3; cleared once focus moves on, round 4) | "MADAR is no longer in your sources, so its editor closed. Delete source and data · MADAR: completed." (C-t2's first sentence for that job, without its summary's sentence, which stays on the Jobs row); a partial one adds "Retry it in Jobs." | **proposed panel text** (G4-13, G4-13b) |
| C-b1 | the Database page's backup row, a Delete's backup with its copy (E3) | Tagged pre-wipe-MADAR · 11 October 2026, 9:15 AM · with its copy of sources.yaml | the row is today's; the tail is **proposed panel text** (G3-26a) |
| C-b2 | its restore confirmation, added after today's text (E3) | A copy of sources.yaml was saved with this backup. Restoring also puts MADAR's entry back into C:\Users\Owner\ScrapeX\sources.yaml; nothing else in that file changes, and the full copy stays beside the backup. (his E5, 2026-10-24) | **proposed panel text** (G3-26b) |
| C-b3 | its result line (E3) | Tagged pre-wipe-MADAR is live, and MADAR's entry is back in sources.yaml; nothing else in that file changed. The database that was in use has been moved aside, not deleted. (his E5) | **proposed panel text**; today's line without a copy is unchanged (G3-26c) |
| C-j1 | kind labels | Erase collected data · Delete source and data | **proposed panel text** (= C-m2, C-m3) |
| C-j2 | progress | 0 of 2 steps · 1 of 2 steps · 2 of 2 steps · 0…6 of 6 steps | unit **proposed engine text** (`PROGRESS_UNITS`); the frame is today's `progressLine` (`jobsview.js:163-174`). The totals are 2 and 6, so always plural. |
| C-j3 | note, lock | waiting for the write lock — another job or app is writing to the warehouse | **proposed panel text** |
| C-j4 | note, backup | backing up the whole database first | **proposed panel text** |
| C-j5 | note, cancelling | cancelling at its next safe boundary | **panel today**, `jobsview.js:241` |
| C-j5a | note, order "after" (D4) | waiting for 2 running jobs to finish (onlinestore.heidelbergmaterials.eg; alsweed.sa); nothing new starts beside it · at 1: "waiting for 1 running job to finish (…)" | **proposed panel text**, from `queued_behind.exclusive` (**proposed engine field, PR B**) |
| C-j5b | note on a job queued behind it | waiting for Erase collected data · madar.com, which runs alone | **proposed panel text**, from `queued_behind.behind_exclusive` |
| C-j5c | note on a job running beside it, order "now" (D4) | its writes wait for Erase collected data · madar.com | **proposed panel text** |
| C-j6 | completed summary, many / 1 / 0 | §2.6. A Delete's first sentence says what it deleted and that the way back exists ("Deleted MADAR and its 1,284 products and 48,213 rows, keeping a backup and a copy of sources.yaml."; E3), its last names both copies, the second names the kinds ("Also deleted: 2 saved views, … and 3 attribute promotions."), "It had no settings." at 0 (G3-08d), and "no backup was taken" when nothing was left (G3-08e) | **proposed engine text (PR B)** |
| C-j7 | failed / partial summaries | §2.6: the deciding fact first ("Nothing was erased:" and why, with what to do first, or what failed), then the engine's own sentence verbatim and what finished | engine today + **proposed engine text (PR B)**, marked per line |
| C-j8 | primary | Retry (accessible name: Retry {jobLabel}, {timeLine}) | Studio word; today's naming pattern |
| C-j9 | Cancel question | Cancel this job? · "Cancelling stops it for good. What it already stored stays in the warehouse." · Keep job / Cancel job | **panel today**, `app.js` `confirmedControl`. It stays true for these kinds, so it is unchanged (#1542's "one sentence, true for every kind"). |
| C-j10 | Cancel too late | Cancel was refused: Erase collected data · madar.com had already started erasing. (Delete: …started deleting.) | **proposed panel text** |
| C-j11 | log lines | §2.4: the order lines (D4), the pins line (D6), the settings line (D7), the close and file lines (D3) | engine today / **proposed engine text (PR B)**, marked per line |
| C-e1 | editor, refused mode | `capabilityRefusal("source_delete")`'s sentence, brought into view under the button (it is written below the fold) | **panel today** (`app.js:948-967`, `version.js:72-76`); two defects in it are newly reached here, §11 item 12 |
| C-e2 | editor, holds line | 1,284 products · 48,213 rows · "This would erase 1,284 products, 48,213 rows." · at 1: "1 product · 1 row" · "This would erase 1 product, 1 row." | **panel today** with one word changed ("prices" → "rows", §4); stage-5 round 1: through the dialog's own `countOf`, one formatter for one count, so it reads singular at 1 as the dialog over it does (G2-15c) |
| C-e3 | editor, the Erase paragraph's last sentence | "A backup is taken first whenever it has collected data." (was "A backup is taken first, always.", `app.html:933-934`) | **proposed panel text** (§4): the Erase job backs up only a source with rows (§2.4); true of an old engine's `/wipe` too |
| C-o1 | old panel against a new engine | "✓ Queued job_3f1c0a9be27d to erase MADAR's collected data. Follow it in Jobs. The source is still registered." | `detail` is **proposed engine text (PR B)**; the frame is **panel today** (`app.js:2510-2512`) |

---

## 8. (g) Reference map, departures, and what is obsolete

### 8.1 New or changed rows

Rows unchanged from round 1 keep their round-2 sheet entries: M1, M2, M7, M8, M9, D1–D7, D10, A1–A3, E1, E2. Classes: **S** Supabase at the pin; **G** a named gap row; **N** none; **repo** a shipped panel or engine precedent.

| # | Element | Reference | Class |
|---|---|---|---|
| M3 | Trash glyph on "Delete ›" in an icon-less menu | Unchanged from round 1: the colour is S, the glyph's presence N. **Still his pick** (cmpAn) | mixed: S / N |
| M4′ | "Delete ›" as a SubTrigger: chevron right, **never turns**; open state = hover fill | `dropdown-menu.tsx@86c813ec:51` (`data-[state=open]:bg-overlay-hover`), `:58` (ChevronRight `ml-auto!`, `text-foreground-lighter`). Round 1's turned chevron belonged to M6 and is dropped. Label: his word. | **S** (label: his word) |
| M5 | Destructive choices inside a submenu | 0 of 34 submenus at the pin hold one (round 1; recount: `count_subcontent.py`) | **N, his preference.** Mandate row if confirmed |
| M6′ | Child placed beside the menu | Atom: SubContent `dropdown-menu.tsx@86c813ec:63-76` (`min-w-32`, `shadow-lg`). Rule: the grid's shipped placement (`datagrid.js:1301-1311`, guarded by `test_datagrid_dom.py:1293`). The clause "never over its own trigger" (§5.3 (b)) has no source; **he chose it (D1)**, and only the card's child passes it (the grid keeps (a), §5.1). Hover intent (300 ms) and the focus rule (§5.4, §5.5) come with (b); the delay is Radix's pointer grace as recalled, not re-read [I]. Radix's collision code was not read (outside the sparse checkout). | **S** atom + **repo** rule. The (b) clause: **his choice (D1)**, a mandate row with the build. Hover intent: **N** [I] |
| M10 | Submenu keys: ArrowRight opens and focuses, ArrowLeft closes; Down/Up walk; Escape closes all; Tab moves | `datagrid.js:1235-1257`, `:1268-1274`; `split-button.js:57-62`; APG Menu (not re-read, no network) | **repo** + **G** (`DESIGN-SYSTEM-SOURCES.md:218`, to be widened to APG Menu submenus; #1058) |
| M11 | "Delete ›" withheld while a deletion job is open | `app.py:819-843` (`interpretation_live`), `app.js:6449-6464` | **repo** |
| M12 | Child inside the `<details>`, a sibling menu linked by `aria-controls` | `split-button.js:63-67` (containment), `datagrid.js:1219` (the grid's sibling-by-portal) | **repo** |
| M13 | Redraw held while menu, child or dialog is open; focus back by key | `app.js:7974-7977`, `:8517`, `:8565` | **repo** |
| M14 | Shared `menus.js` (placement + arrow keys), two callers | CLAUDE.md DRY; `datagrid.js:1235-1257`, `:1301-1311` | **rule (repo)** |
| D8′ | Press state: "Queueing the erase…", Cancel disabled, Escape ignored, **field enabled** | `copywriting.mdx@86c813ec:176-184`; `TextConfirmModal.tsx@86c813ec:207-212, 220-229`; `DeleteProjectModal.tsx@86c813ec:147-149`; `components.css:449-455` | **S** (its round-1 departure removed) |
| D9′ | Refusal and no-answer inline, `role="alert"`; engine sentence verbatim, nothing appended | `sonner.mdx@86c813ec:66-70`; `forms.mdx@86c813ec:60`; `connect-interstitials.mdx@86c813ec:214-216` | **S** |
| D11 | One dialog, three entry points (card, editor, Retry) | His decision 3; SR-11 `docs/archive/RULINGS.md:349` (typed, not an OK) | **rule (his)** |
| D12 | Hand-off by toast, not a result line | `sonner.mdx@86c813ec:63-64`; `app.html:2668-2670`, `app.css:288-307`, `app.js:7099-7105` | **S** |
| D13 | Counts read from the entry's own data; count-free body when unread | `app.js:1947-1957`, `:6198`; `copywriting.mdx@86c813ec:195-201` | **S** + **repo** |
| J1 | Kind label = the choice's words | `jobsview.js:30-36, 135-141`; `modality.mdx@86c813ec:25` | **S** + **repo** |
| J2 | "n of N steps" + bar | `jobsview.js:163-197`; `app.py:5235-5266`; `CronJobsTab.CleanupNotice.tsx@86c813ec:218-230` ("{n}/{N} batches") | **S** + **repo** |
| J3 | Note line for the lock wait and the backup | `jobsview.js:199-243` ("why this job is not moving") | **repo**; words **proposed** |
| J4 | Cancel until the backup ends; no Pause; a late Cancel refused | `jobs.py:167-202` (a held job settles at its next safe boundary); `jobsview.js:245-260` (controls matched to `set_control`); `wipe_source` erases in one transaction (`storage.py:1804`, `:1827`), so there is no later boundary. **A departure from Studio**, whose batched deletion offers a visible Cancel while it deletes (`CronJobsTab.CleanupNotice.tsx@86c813ec:233-236`) and stops at the next batch (`CronJobsTab.useCleanupActions.ts@86c813ec:108-113`); drawn beside it (G3-05, G3-05s). Only "no Pause" rests on Studio, which has none | **rule (repo)**; a departure from S, shown (stage-5 round 1, was S + repo) |
| J5 | Retry as the row's one action, by one rule (stage-5 round 3: no job of its source open; no newer deletion of its source that does at least as much; its source still reachable), and the row's refusal line when the source left before the press | `CronJobsTab.CleanupNotice.tsx@86c813ec:259-269`; `PlatformWebhooksEndpointDetails.tsx@86c813ec:123-131`; `table.mdx@86c813ec:201`; `app.py:2181`, `:2359-2362` (the list and the 404) | **S** + rule (repo) |
| J6 | Completed summary in `error_summary`, drawn muted | `vocab.py:485-490`, `jobsview.js:262-266` (skipped); `CronJobsTab.CleanupNotice.tsx@86c813ec:247-252` ("Successfully deleted {n} rows.") | **repo** + **S** |
| J7 | Mini-player names a deletion whole (its name wraps, progress under it); hides Pause; Cancel per `controlsFor` | `app.js:5829-5858`, `:10481-10482`; the wrap for the two deletion kinds is this design's (§3) | **repo** |
| J8 | Identity falls back to the key after a Delete | `jobsview.js:115-123` | **repo** (unchanged) |
| E3 | Editor's Erase: three modes; hidden at a known 0 and while `deletion_live` | `app.js:1988-2002`, `:1983-1985`, `:6802-6809`; `version.py:304-305` | **repo** |
| E4 | Engine: two kinds, registry, migration, routes, busy 409, steps, lock wait, settling, Retry, Cancel | §2; `docs/ENGINEERING-SOURCES.md:97` (Process Manager: "a step's failure is handled inside the process rather than reported to whoever started it") | **engineering source** |
| S1 | **His order setting (D4)**: a fieldset with a legend and two radios, each a label and a one-line consequence, plus a hint. It sits in Settings → Crawl pace and engine under "Sites crawled at the same time", and is drawn only with `source_delete`. | `radio-group-stacked.mdx@86c813ec` (label + description items); the panel's own radio choice `app.html:413-428` (`label.check`, `.hint.muted`); the setting beside it `app.html:2291-2293`, `app.js:1011-1021`; every value a shared class (`app.css:1164-1166` `.check`, `:314` `.hint`, `:311` `.stack`) | **S** + **repo** |
| D14 | The dialog **names** the order in one clause and holds **no control** for it (C-d5); an unread setting names none | `modality.mdx@86c813ec:26` ("Simple"); 0 of 22 `TextConfirmModal` blocks in Studio hold a control (`count_dialog_controls.py`); `confirmation-modal.mdx@86c813ec:66`; `copywriting.mdx@86c813ec:204-209` (consequences) | **S** |
| J9 | Note on a job running beside a deletion that **holds** the lock (not while it waits for it, stage-5 round 1): "its writes wait for {jobLabel}" | `jobsview.js:199-243` ("why this job is not moving"); `db.py:495` (one writer); §2.5 | **repo**; words **proposed** |
| J11 | A deletion that settles is said in the toast on the page he is on, off Jobs (stage-5 round 1); one outcome per toast, Sonner's 4 s (round 3); **held while a dialog is open and said when it closes**, under the veil and click-through as shipped (round 4) | `sonner.mdx@86c813ec:63-64`, `:74`; `sonner.tsx@86c813ec:9`; Studio's own batched deletion toasts its outcome (`CronJobsTab.useCleanupActions.ts@86c813ec:111`, `:152`, `:159`); `jobsTake`'s `{jobLabel}: {status}`; the hold, `answerConfirm` (`app.js:6138`) and `jobsHolding` (`:7974`); the toast as shipped, `app.css:290-291`, `:297-298`. **A departure from Sonner**, whose toaster sits above Radix modals and takes the pointer there (`sonner.tsx@86c813ec:21-23`): drawn beside it, G3-23d vs G3-23s | **S** (words, 4 s, one per toast) + rule (repo); the hold a departure from S, shown |
| L1 | The Library's one line when the open editor's source was deleted; focus on it; no toast for that job (stage-5 round 3); cleared once focus moves on (round 4) | `sonner.mdx@86c813ec:66`, `:71-72`; `admonition.mdx@86c813ec:20`; `components.css:370` `.banner` | **S** + rule (repo) |
| R1, R2, R3 | A Delete's backup on the Database page "with its copy of sources.yaml", its restore confirmation and its result line (his E3) | today's rows, dialog and result line (`renderSnapshots` `app.js:7696`, `openRestoreDialog` `:7852` and its sentence `:7859`, `restoreSnapshot` `:7883` and its line `:7905-7906`); `storage.py:907-908`, `:1160-1162`, `:1222-1232`; the words proposed; the confirmation's path wraps at 320 (`.modal-copy` `overflow-wrap: anywhere`, proto; gap row `:223`) | rule (repo) |
| J10 | Notes for the order "after": "waiting for N running jobs to finish (…); nothing new starts beside it", and "waiting for {jobLabel}, which runs alone" on a job behind it | `_queued_behind`'s rule, facts from the one place that knows them (`app.py:5190-5226`); `jobsview.js:217-243` | **repo**; words and fields **proposed** |
| E5 | Engine, the two orders: the "after" drain (the restore's `_reopen` rule, `jobs.py:1717`, for one job); "now" dispatched outside the site budget, with a crawl's ingest waiting up to the whole-copy bound while a deletion holds the lock | `jobs.py:451-464`, `:1451-1465`, `:1707-1727`; `db.py:495`; `startup.js:57-65` (600 s and its expiry); CLAUDE.md "DbLockedError means wait" | **repo** + **rule** |
| E6 | Engine, "removed from your sources" in both places: the closed registration is authoritative; the runner's `remove_from_manifest` is the DELETE route's code, shared; the file is left alone on an installed engine, and says why | `schema.sql:928-961`; `app.py:622-625`, `:2725-2727`, `:2309-2311`; `manifest_io.py:127-130`, `:186-202`; `enginelaunch.py:42-49`; CLAUDE.md DRY (one source, two callers) | **repo** + **rule** |
| E7 | Engine, Delete's pins and settings: pins erased with the data and counted (D6); his settings deleted after the erase and before the close, inside the same backup, and listed (D7); a Delete backs up when there are rows or settings | his D6 and D7; `sources_admin.py:43-53`; `schema.sql:391-399`; `storage.py:1803-1822` | **rule (his)** |

**Totals (the 32 rows above; stage-5 round 1 moved J4 and added J11).**
- **S, or S with repo: 13.** M4′, M6′ (the atom), D8′, D9′, D12, D13, D14, J1, J2, J5, J6, J11, S1.
- **repo or rule only: 15.** M11, M12, M13, M14, J3, J4 (a departure from S, shown), J7, J8, J9, J10, E3, E5, E6, E7, and D11 (his rule).
- **G with repo: 1.** M10, with row `:218` to be widened.
- **N, or mixed with an N part: 2 rows, 3 parts.** M3 (the glyph), M5, and M6′'s clause (b). M5 and (b) are his choices; M3 is still a picture for him (§8.2).
- **Engineering source: 1.** E4.

### 8.2 Departures he chooses from pictures

Each picture is the whole panel with the rail, at 320, 400 and 480, in light and dark.

| Id | Departure | Supabase or the alternative | Status |
|---|---|---|---|
| **M5** | Destructive choices inside a submenu | Studio's plain last row (round 1's C) | **His preference, chosen 2026-10-11.** Stays a departure. The mandate row lands with the build. |
| **D-new-1** (M6′ (b)) | When the box would cover its own trigger, put it above the trigger | (a) the grid's rule as shipped, which covers the trigger row at 320 and 400; and cmpS, what he saw, which goes over the rail and cannot be built without two further departures (§5.3) | **Chosen (D1, 2026-10-11).** The mandate row lands with the build. (a) and cmpS stay as labelled references: G1-03a, G1-03c, G1-04a, G1-09a. His choice is G1-03b, G1-04b, G1-09. |
| **M3** | Trash glyph on "Delete ›" | Supabase's icon-less menus put no glyph on the destructive row (round 1 F5) | **Still open from round 1** (cmpAn) |
| **J4** (stage-5 round 1) | Cancel only until the backup ends; none while erasing or removing | Studio's batched deletion: a visible Cancel for as long as it deletes, stopping at the next batch (`CronJobsTab.CleanupNotice.tsx@86c813ec:233-236`, `CronJobsTab.useCleanupActions.ts@86c813ec:108-113`) | **Study-backed proposal, his to see**: `wipe_source` erases in one transaction (`storage.py:1804`, `:1827`), so there is no batch to stop at, and making the erase batched would let a cancel leave a half-erased source. Pictures: G3-05 (this design) beside G3-05s (Studio's form, a reference). The mandate row lands with the build |
| **J11** (stage-5 round 4) | A deletion that settles while a dialog is open is held, and said when the dialog closes (G3-23d, G3-23e, G3-26f) | Sonner's toaster above Radix modals, taking the pointer (`sonner.tsx@86c813ec:21-23`): the toast at once over the dialog (G3-23s; at 320 it covers the actions, a press lands on it, Tab lands under it) | **Proposed, rule (repo)**: the hold `answerConfirm` runs for the Data and Jobs redraws. His to see; the mandate row lands with the build. |

**Not departures, and why:**
- **Where his order lives (D4)** follows Supabase: a setting drawn as RadioGroupStacked (S1), and a typed dialog with no control in it (D14).
- M6 (in place) is gone.
- D8's disabled field is dropped, so it follows TextConfirmModal.
- "Close stays live during the press" (s08eC) is gone: there is no long press.

### 8.3 Obsolete from the first proposal, rounds 0–2

- **Layouts.**
  - Option A in place (M6), the turned chevron, the group's own keys (F12);
  - Option B and Option C, and their comparisons and sheets: `cmpA`, `cmpC`, `cmpCn`, `cmp-AC`, `s02C`, `s04C`, `s15C`, `s17aC`;
  - `cmpS` survives only as G1-03c, and (a) only as G1-03a, G1-04a and G1-09a: references he declined (D1).
- **The in-dialog wait.**
  - the 17–90 s press: D8's long label "Erasing collected data…", `s08e`, `s08d`, `s08eS`, `s08dS`, `s08eC*`;
  - **the whole Check again machinery**: H2, R2-3s, R2-5s, R2-6s, R2-8s, R2-9s, `readDeletion`, `endedBy`, Check-mode re-opening, the per-key memory, the `GET /api/storage` `last` reads, "nothing left to erase: an earlier press erased it";
  - states `s12`, `s12b`–`s12h`, `s12k`, `s12r`, `s12z`, `s12g`, `s12g2`, `s12E`, `s12bE`, `s12dE`, `s12eE`, `s13b`.
- **The 500 `delete_incomplete` inside the dialog** (`s11`, `s11b`, `s19r1`, `s19r2`). A partial stop is now the Jobs row's `partially_completed`.
- **The result line in `#datasets-msg`** (R1, `s09a`–`s09f`, `s17c`, `s21*`), the `.dataset-body` room guard (R2-A1), and the `backup_warning` field round 2 asked for. The log now carries `backup_now`'s warning (**engine today**, `storage.py:1144-1146`).
- **The `focusout` close** (R2-A2's fix). It crashed on a press on the menu's padding (lesson).
- **"The engine changed nothing." appended after refusals** (S10).
- **Engine: round 1's PR A items 3 and 5.**
  - The `/wipe` and `/delete` deadline row → `restoreCopy` is not needed: the queue answers fast. The old-engine path keeps its trap (§11, item 2).
  - "`/wipe` returns `erased` and `backup`" is replaced by the job's summary and log.
  - Item 4, the busy refusal, moves to PR B (§2.3).
  - **Items 1, 2 and 6 stay in PR A**: pins and absence rows in the wipe; the backup only when rows exist; `get_source_id` must not reopen a closed registration.
- **Placeholders s10a and s11.** They are now proposed engine text, written out in §2.3 and §2.6.
- **Superseded by his second set (D1–D7):**
  - old Q1 (the schema change) → D2;
  - old Q3, the lock-contention options (a) runs alone / (b) raise every write's wait / (c) as today → D4's two orders, chosen per machine in Settings (§2.5);
  - old Q4, the file (i) or the warehouse (ii) → D3, both (§2.11);
  - old Q5, pins → D6;
  - old Q6, keep his settings on Delete → D7, delete them;
  - old Q7, SR-11 → D5;
  - **G3-01a's "waiting for a slot … busy with ALSWEED"** for a deletion: no longer reachable. "Now" is dispatched outside the site budget, and "after" waits for every running job, so G3-01a now draws "after";
  - the Delete's "n of 5" (and "n of 4" under old Q4 (ii)) → 6 steps.

---

## 9. (h) The states to draw

Each state is drawn at 320, 400 and 480, light and dark, through the prototype's own code reacting to the stub's answers (`delete-mock2/render.py`, `engine.js`), with real keys, domains and names from `sources.yaml`:
- MADAR (`:22`), madar.com, Madar / المدار;
- ALSWEED (`:228`), alsweed.sa;
- ELSEWEDYSHOP (`:406`), elsewedyshop.com, السويدي شوب;
- HEIDELBERG_EG (`:574`), onlinestore.heidelbergmaterials.eg, «متجر هايدلبرج ماتيريالز الالكتروني», the longest.

**Chosen, not measured:**
- the counts: MADAR 1,284 / 48,213; ELSEWEDYSHOP **1 / 1**; HEIDELBERG_EG 46 / 9,870; ALSWEED 312 / 2,906;
- pinned prices (D6): MADAR 3, HEIDELBERG_EG **1**;
- its settings (D7): MADAR 2 saved views, 1 tax rule, 1 retention policy, 14 column settings, 3 attribute promotions (21); HEIDELBERG_EG 1 saved view, 9 column settings (10);
- the job refs `job_3f1c0a9be27d` (the first job) and `job_8a2c41e07b19` (its retry), and the crawls `job_c71e0b52a9d4`, `job_5e2b9d07c1a3`, `job_9d40c6a1e2f7`;
- pid 4312;
- the backup folder, stem and stamp. The name form is real (`archive.py:31`);
- a source-tree engine's `C:\Users\Owner\ScrapeX\sources.yaml`;
- "disk I/O error".

**His order (D4) in the drawings.** Every state runs under "Start it now", the recommended default, except G2-21a and G3-01a/b/c ("Wait for running jobs to finish") and G2-21b (the setting could not be read). Engines without `source_delete` send no such setting.

**What the second set changed in the drawings.** Every state was re-rendered with the prototype as it now stands.
- **D1** retitles four states as references: G1-03a, G1-03c, G1-04a and G1-09a. Each sheet opens with "REFERENCE ONLY".
- **D3, D6, D7** change every Delete count (n of 6) and every Delete summary and log: G3-03b, G3-06, G3-08a, G3-14a, G3-15a, G3-16, G3-17, G4-07b, G4-07d, G4-08a.
- **D6, D7, D4** change every dialog body: all of G2, plus G1-04a, G4-02a, G4-07a and G4-09.
- **D4** redraws G3-01a/b/c as the order "after", and G3-02 under "now".
- **New states:** G2-21a, G2-21b, G3-01c, G3-16b, G3-16c, G3-21a, G3-21b, G3-22a, G3-22b and G4-05d. That makes **121 states**, 1,452 shots, 726 measure files and **486 sheets** (G4-10 composed only).
- **No state was dropped.** The slot wait the old G3-01a drew is unreachable now, and G3-01a draws its replacement.
- **Stage-4 round 2 adds two windows on long logs**, G3-16a (the Delete's middle; G3-16 now draws its start, which no window drew) and G3-17b (the retry's end, which no width drew). That makes **123 states**, 1,476 shots, 738 measure files and **494 sheets**.
- **Stage-5 round 1 adds ten** (each marked NEW on its sheet): G1-06c, G1-09b, G2-15c, G2-22, G2-23, G3-02b, G3-05s (a reference), G3-08d, G3-08e and G4-09b, and redraws G3-02, G3-07b, G3-08b and G3-12b. That makes **133 states** plus G4-10, 1,596 shots, 798 measure files and **534 sheets**. Every state was re-rendered with the prototype as it now stands.
- **Stage-5 round 2 adds twelve** (each marked NEW, or REFERENCE, on its sheet): G2-10c, G3-04d, G3-04e, G3-06s (a reference), G3-14d, G3-23, G3-24, G3-25, G4-05e, G4-05f, G4-12 and G4-13, swaps the roles of G1-02a (now the departure) and G1-02b (now the design), and redraws every state whose menu, dialog body, toast, summary or log changed. That makes **145 states** plus G4-10, 1,740 shots, 870 measure files and **582 sheets**.
- **Stage-5 round 3 and his third set add seventeen** (each marked NEW on its sheet): G2-10d, G2-10e, G3-23b, G3-23c, G3-23d, G3-24b, G3-24c, G3-25b, G3-26a, G3-26b, G3-26c (his E3), G4-08c, G4-08d, G4-08e, G4-12b, G4-12c and G4-13b; retitle G3-04d (decided, E1) and G3-04e (a reference); and redraw every state, since the toast, the failed and Delete summaries, the Delete's log and the Retry rule changed under them. That makes **162 states** plus G4-10, 1,944 shots, 972 measure files and **650 sheets**.
- **What the measurements check, since stage-4 round 2.** Every text line in the measured regions, against its own box, every clipping ancestor, and **what is painted over it** (a line under the card's own ⋮ is flagged; one under an open menu or dialog is recorded). The Data card's heading is a measured region. Every page is checked for **a box with `overflow: hidden` that was scrolled** (no one can scroll it back). A line flagged in today's UI is labelled pre-existing only where origin/main, driven the same way, flags the same line (`delete-mock2/scripts/main_baseline.py`, G1-13a/b).

**Sheets.** All are in `delete-mock2/sheets/`. Each state has four: `{id}-light.png`, `{id}-dark.png`, and the `-marked` variant of each. The marked one adds numbered markers and the marker · element · reference · class table. G4-10 is dark only.

### G1: card menu and side submenu

| Id | State | Sheets |
|---|---|---|
| G1-01 | Data list, menus closed: the four price cards, as today. | `sheets/G1-01-{light,dark}{,-marked}.png` |
| G1-02a | THE DEPARTURE (M3, stage-5 round 2): the same menu with a trash glyph on “Delete ›”, drawn for the comparison only. | `sheets/G1-02a-{light,dark}{,-marked}.png` |
| G1-02b | MADAR's menu on a new engine: today's rows, a separator, “Delete ›” last, no glyph (M3: Supabase's form, the design). | `sheets/G1-02b-{light,dark}{,-marked}.png` |
| G1-03a | REFERENCE, declined (D1): pointer on “Delete ›”, the child under (a), the grid's rule as shipped. | `sheets/G1-03a-{light,dark}{,-marked}.png` |
| G1-03b | Pointer on “Delete ›”: the child under (b), never over its own trigger (his choice, D1). | `sheets/G1-03b-{light,dark}{,-marked}.png` |
| G1-03c | REFERENCE, declined (D1): cmpS as he saw it in round 1, portaled over the rail. | `sheets/G1-03c-{light,dark}{,-marked}.png` |
| G1-04a | REFERENCE, declined (D1): hover “Delete ›”, then press at the same point, under (a): at 320 and 400 the press lands on “Erase collected data” and opens the Erase dialog; at 480 it lands on “Delete ›”. | `sheets/G1-04a-{light,dark}{,-marked}.png` |
| G1-04b | Hover “Delete ›”, then press at the same point, under (b), his choice: the press lands on “Delete ›” and nothing else opens. | `sheets/G1-04b-{light,dark}{,-marked}.png` |
| G1-05a | Keyboard 1/5: Tab to “Delete ›” (focus ring, child closed). | `sheets/G1-05a-{light,dark}{,-marked}.png` |
| G1-05b | Keyboard 2/5: ArrowRight opens the child and focuses “Erase collected data”. | `sheets/G1-05b-{light,dark}{,-marked}.png` |
| G1-05c | Keyboard 3/5: ArrowDown moves to “Delete source and data”. | `sheets/G1-05c-{light,dark}{,-marked}.png` |
| G1-05d | Keyboard 4/5: ArrowLeft closes the child and returns to “Delete ›”. | `sheets/G1-05d-{light,dark}{,-marked}.png` |
| G1-05e | Keyboard 5/5: Escape closes the menu; focus on MADAR's ⋮. | `sheets/G1-05e-{light,dark}{,-marked}.png` |
| G1-06a | Enter on “Delete ›” opens the child; focus stays on “Delete ›”. | `sheets/G1-06a-{light,dark}{,-marked}.png` |
| G1-06b | Then Tab enters the child: focus on “Erase collected data”. | `sheets/G1-06b-{light,dark}{,-marked}.png` |
| G1-06c **(new, stage-5)** | Enter on “Delete ›”, then ArrowUp: focus enters “Export to Google Sheets”, the child closes, the focused row whole in view. | `sheets/G1-06c-{light,dark}{,-marked}.png` |
| G1-07 | Presses on the child's padding, the separator and the gap between rows: nothing closes, nothing opens, no page error. | `sheets/G1-07-{light,dark}{,-marked}.png` |
| G1-08a | A press on the rail's empty space: menu and child close; the page stays. | `sheets/G1-08a-{light,dark}{,-marked}.png` |
| G1-08b | A press on another card's body: menu and child close, and that card opens its dataset, as today. | `sheets/G1-08b-{light,dark}{,-marked}.png` |
| G1-08c | A press on MADAR's own card body: menu and child close, and the card opens its dataset, as today. | `sheets/G1-08c-{light,dark}{,-marked}.png` |
| G1-09 | Pointer moves to “Export to Google Sheets”, under (b), his choice: MEASURED, the child covers that row, so the pointer lands in the child and it stays open (at 480 it rests on Export and the child closes after 300 ms). | `sheets/G1-09-{light,dark}{,-marked}.png` |
| G1-09a | REFERENCE, declined (D1): pointer moves to “Export to Google Sheets”, under (a): the child closes, the menu stays. | `sheets/G1-09a-{light,dark}{,-marked}.png` |
| G1-09b **(new, stage-5)** | The pointer straight from “Delete ›” to “Erase collected data”, under (b): at 480 it crosses Export, the child stays open (hover intent), and the press opens the Erase dialog. | `sheets/G1-09b-{light,dark}{,-marked}.png` |
| G1-10 | The Data list scrolls with the child open: the child closes, focus goes to “Delete ›”. | `sheets/G1-10-{light,dark}{,-marked}.png` |
| G1-11 | Engine known to lack source_delete (legacy): today's seven-row menu, no separator, no Delete. | `sheets/G1-11-{light,dark}{,-marked}.png` |
| G1-12 | Capability cannot be checked (refused): today's menu. | `sheets/G1-12-{light,dark}{,-marked}.png` |
| G1-13a | Dataset card (contractors): its menu, no Delete. | `sheets/G1-13a-{light,dark}{,-marked}.png` |
| G1-13b | Directory card (oman_tenderboard): its menu, no Delete. | `sheets/G1-13b-{light,dark}{,-marked}.png` |
| G1-14 | MADAR with a deletion job open: “Delete ›” withheld, the card otherwise unchanged, no status line. | `sheets/G1-14-{light,dark}{,-marked}.png` |
| G1-15 | Panel 320 px high, menu on the last card: “Delete ›” reached by scrolling the list; the child stays inside the window (measured). Height 320 px. | `sheets/G1-15-{light,dark}{,-marked}.png` |
| G1-16 | HEIDELBERG_EG's card and menu: the child's choices wrap (lines counted); the long identity as today. | `sheets/G1-16-{light,dark}{,-marked}.png` |

### G2: the dialog, from every entry point

| Id | State | Sheets |
|---|---|---|
| G2-01 | Erase from MADAR's card, field empty: the action disabled, focus in the field. | `sheets/G2-01-{light,dark}{,-marked}.png` |
| G2-02 | Wrong key “madar”: the action stays disabled, no message. | `sheets/G2-02-{light,dark}{,-marked}.png` |
| G2-03 | Key “ MADAR ” with spaces: the action enabled (trimmed). | `sheets/G2-03-{light,dark}{,-marked}.png` |
| G2-04a | Delete dialog, field empty. | `sheets/G2-04a-{light,dark}{,-marked}.png` |
| G2-04b | Delete dialog, wrong key. | `sheets/G2-04b-{light,dark}{,-marked}.png` |
| G2-04c | Delete dialog, right key. | `sheets/G2-04c-{light,dark}{,-marked}.png` |
| G2-05a | Counts at 1 (ELSEWEDYSHOP), Erase: “the 1 product and 1 row”. | `sheets/G2-05a-{light,dark}{,-marked}.png` |
| G2-05b | Counts at 1 (ELSEWEDYSHOP), Delete. | `sheets/G2-05b-{light,dark}{,-marked}.png` |
| G2-06 | Counts many, the longest text: HEIDELBERG_EG 46 / 9,870, the Arabic name and the long domain in the named line (Delete). | `sheets/G2-06-{light,dark}{,-marked}.png` |
| G2-07 | Counts at 0: Delete via Retry after its erase finished: “MADAR has no collected data left…”. | `sheets/G2-07-{light,dark}{,-marked}.png` |
| G2-08 | Counts unknown (the editor's holds unread): the count-free body. | `sheets/G2-08-{light,dark}{,-marked}.png` |
| G2-09 | Pressing: “Queueing the erase…”, Cancel disabled, Escape and the veil ignored, the field enabled, the hidden polite status says the same. | `sheets/G2-09-{light,dark}{,-marked}.png` |
| G2-10a | Refused 409 source_busy (a crawl of MADAR running), Erase: the engine's sentence, role=alert below the actions, focus on the action. | `sheets/G2-10a-{light,dark}{,-marked}.png` |
| G2-10b | Refused 409 source_busy, Delete. | `sheets/G2-10b-{light,dark}{,-marked}.png` |
| G2-10d **(new, stage-5 round 3)** | Refused 409 by a **pausing** crawl of MADAR, Erase: “… is pausing. Cancel it in Jobs, or resume it once it has paused, then try again.” | `sheets/G2-10d-{light,dark}{,-marked}.png` |
| G2-10e **(new, stage-5 round 3)** | Refused 409 by a **cancelling** crawl: “… is cancelling. Try again once it has stopped.” | `sheets/G2-10e-{light,dark}{,-marked}.png` |
| G2-10c **(new, stage-5 round 2)** | Refused 409 by a **paused** crawl of MADAR, Erase: “… is paused. Resume it and let it finish, or cancel it in Jobs, then try again.” | `sheets/G2-10c-{light,dark}{,-marked}.png` |
| G2-11 | Refused 404 “unknown source 'MADAR'” (removed by another session). | `sheets/G2-11-{light,dark}{,-marked}.png` |
| G2-12 | No answer within 5,000 ms (TimeoutError). | `sheets/G2-12-{light,dark}{,-marked}.png` |
| G2-13 | Engine unreachable at the press: “Couldn't reach the engine. If your press reached it, the job is listed in Jobs.”. | `sheets/G2-13-{light,dark}{,-marked}.png` |
| G2-14 | Success from the card: the dialog gone; the toast “Queued in Jobs: Erase collected data · madar.com”; focus on MADAR's ⋮; the mini-player shows the job. | `sheets/G2-14-{light,dark}{,-marked}.png` |
| G2-14b | …4 s later: the toast gone (Sonner's default), the mini-player showing the job it covered. | `sheets/G2-14b-{light,dark}{,-marked}.png` |
| G2-15a | Editor entry: “Erase data” opens the same dialog (Erase). | `sheets/G2-15a-{light,dark}{,-marked}.png` |
| G2-15b | Editor entry, success (Enter held: one POST, one job): the toast; “Erase data” withheld now, as in G2-16b, and focus on the section's heading. | `sheets/G2-15b-{light,dark}{,-marked}.png` |
| G2-15c **(new, stage-5)** | The editor at 1 (ELSEWEDYSHOP): “1 product · 1 row”, “This would erase 1 product, 1 row.” | `sheets/G2-15c-{light,dark}{,-marked}.png` |
| G2-16a | Editor with holds “nothing yet”: “Erase data” hidden. | `sheets/G2-16a-{light,dark}{,-marked}.png` |
| G2-16b | Editor while a deletion job is open: “Erase data” hidden. | `sheets/G2-16b-{light,dark}{,-marked}.png` |
| G2-17a | Editor on a legacy engine: today's window.prompt path (the prompt itself is native and not drawn; it was answered with Cancel). | `sheets/G2-17a-{light,dark}{,-marked}.png` |
| G2-17b | Editor in refused mode: the capability sentence in its result line, nothing sent. | `sheets/G2-17b-{light,dark}{,-marked}.png` |
| G2-18a | Retry entry from a partial Delete row (paused, then the erase failed): the same dialog, counts read again. | `sheets/G2-18a-{light,dark}{,-marked}.png` |
| G2-18b | Retry, success: the toast; the new row on top; Retry withdrawn on the old row; focus on its ⋮. | `sheets/G2-18b-{light,dark}{,-marked}.png` |
| G2-19 | Panel 320 px high: the field, the buttons and the alert reachable; focus scrolled into view. Height 320 px. | `sheets/G2-19-{light,dark}{,-marked}.png` |
| G2-20a | Keyboard: field → Cancel → action; Escape closes when idle; focus back to MADAR's ⋮ (the card entry). | `sheets/G2-20a-{light,dark}{,-marked}.png` |
| G2-20b | Keyboard, the editor entry: Escape closes; focus back on “Erase data”. | `sheets/G2-20b-{light,dark}{,-marked}.png` |
| G2-20c | Keyboard, the Retry entry: Escape closes; focus back on Retry. | `sheets/G2-20c-{light,dark}{,-marked}.png` |
| G2-21a **(new)** | His order “Wait for running jobs to finish” (D4): the Erase dialog's last paragraph says the job runs once any running jobs finish, with nothing new beside it. | `sheets/G2-21a-{light,dark}{,-marked}.png` |
| G2-21b **(new)** | His setting cannot be read: the dialog names no order, and says it could not read it. | `sheets/G2-21b-{light,dark}{,-marked}.png` |
| G2-22 **(new, stage-5)** | Dragging from the key in the dialog and releasing on the veil: the dialog stays, with the typed “MADA” and the selection. | `sheets/G2-22-{light,dark}{,-marked}.png` |
| G2-23 **(new, stage-5)** | Retry pressed while its reads run: Retry in the in-flight look, focus on it, a second press does nothing; then the dialog. | `sheets/G2-23-{light,dark}{,-marked}.png` |

### G3: the Jobs row, the Data card and his order, through every job state

| Id | State | Sheets |
|---|---|---|
| G3-01a | His order “Wait for running jobs to finish” (D4): the Erase queued, “waiting for 2 running jobs to finish (…); nothing new starts beside it”; a scheduled crawl queued behind it names it. | `sheets/G3-01a-{light,dark}{,-marked}.png` |
| G3-01b | …and the Data card: unchanged, “Delete ›” withheld. | `sheets/G3-01b-{light,dark}{,-marked}.png` |
| G3-01c **(new)** | …its log: the waiting line names the two running jobs. | `sheets/G3-01c-{light,dark}{,-marked}.png` |
| G3-02 | Running, waiting for the write lock (another app holds it): the lock note; the log names pid 4312; the crawl beside it has no note (a deletion that waits holds nothing). | `sheets/G3-02-{light,dark}{,-marked}.png` |
| G3-02b **(new, stage-5)** | The same, held by a lane of this engine: the log's lock line names no pid. | `sheets/G3-02b-{light,dark}{,-marked}.png` |
| G3-02c **(new, stage-5 round 4)** | Cancel while it waits for the lock: the log's last line names no backup. | `sheets/G3-02c-{light,dark}{,-marked}.png` |
| G3-03a | Running, backing up (Erase): 0 of 2 steps, “backing up the whole database first”, ⋮ Cancel job…; the mini-player without Pause. | `sheets/G3-03a-{light,dark}{,-marked}.png` |
| G3-03b | Running, backing up (Delete): 0 of 6 steps. | `sheets/G3-03b-{light,dark}{,-marked}.png` |
| G3-04a | Cancel during the backup 1/3: the question. | `sheets/G3-04a-{light,dark}{,-marked}.png` |
| G3-04b | Cancel during the backup 2/3: “Cancelling”, “cancelling at its next safe boundary”. | `sheets/G3-04b-{light,dark}{,-marked}.png` |
| G3-04c | Cancel during the backup 3/3: “Cancelled”; the log: “Cancelled before erasing anything. The backup it took stays at …”. | `sheets/G3-04c-{light,dark}{,-marked}.png` |
| G3-04d **(stage-5 round 2; decided, E1)** | A Delete backs up, then pauses: Cancel during its backup leaves nothing changed, the backup and its sources.yaml copy kept. | `sheets/G3-04d-{light,dark}{,-marked}.png` |
| G3-04e **(REFERENCE ONLY, declined by E1)** | His D5's first wording, a Delete pauses, then backs up: the same Cancel would leave MADAR paused. | `sheets/G3-04e-{light,dark}{,-marked}.png` |
| G3-04f **(new, stage-5 round 4)** | The decided order on an installed engine: no copy of sources.yaml saved, so the cancel line names the backup alone. | `sheets/G3-04f-{light,dark}{,-marked}.png` |
| G3-05 | Running, erasing: 1 of 2 steps; no Cancel in ⋮ or the mini-player. | `sheets/G3-05-{light,dark}{,-marked}.png` |
| G3-05s **(new, stage-5, REFERENCE)** | Supabase's form of J4: Cancel offered while erasing, as Studio's batched deletion offers it; not buildable here. | `sheets/G3-05s-{light,dark}{,-marked}.png` |
| G3-06 | Delete running, removing: 4 of 6 steps (its settings deleted, closing the registration). | `sheets/G3-06-{light,dark}{,-marked}.png` |
| G3-06s **(new, stage-5 round 2, REFERENCE)** | The alternative to J4b: the Delete removing (4 of 6) with Cancel offered at its step boundaries. | `sheets/G3-06s-{light,dark}{,-marked}.png` |
| G3-07a | Erase completed: the full bar; the muted summary clamped to two lines + View log. | `sheets/G3-07a-{light,dark}{,-marked}.png` |
| G3-07b | …and the Data list: MADAR's card gone, the others stay; the toast says “Erase collected data · madar.com: completed”. | `sheets/G3-07b-{light,dark}{,-marked}.png` |
| G3-08a | Delete completed: the row names “MADAR” by its key alone; the summary. | `sheets/G3-08a-{light,dark}{,-marked}.png` |
| G3-08b | …and Data: the card gone; the toast says “Delete source and data · MADAR: completed”. | `sheets/G3-08b-{light,dark}{,-marked}.png` |
| G3-08c | …and Run: MADAR's source row gone. | `sheets/G3-08c-{light,dark}{,-marked}.png` |
| G3-08d **(new, stage-5)** | Delete completed at 1 with no settings (ELSEWEDYSHOP): “Deleted ELSEWEDYSHOP and its 1 product and 1 row. It had no settings. Backup: …”. | `sheets/G3-08d-{light,dark}{,-marked}.png` |
| G3-08e **(new, stage-5)** | Delete completed at 0 / 0 (G2-07's retry): “Deleted MADAR. It had no collected data or settings left, so no backup was taken.” | `sheets/G3-08e-{light,dark}{,-marked}.png` |
| G3-09 | Completed when it was the only card: Data reads “No data yet. Run a crawl from the Run tab.”. | `sheets/G3-09-{light,dark}{,-marked}.png` |
| G3-10 | Completed at 1: “Erased 1 product and 1 row. Backup: …”. | `sheets/G3-10-{light,dark}{,-marked}.png` |
| G3-11 | Completed at 0: “MADAR had no collected data to erase. No backup was taken.”. | `sheets/G3-11-{light,dark}{,-marked}.png` |
| G3-12a | Failed with nothing changed (no free space for the backup): the red summary, Retry the row's one action. | `sheets/G3-12a-{light,dark}{,-marked}.png` |
| G3-12b | …and the Data card: unchanged, “Delete ›” back; the toast says “Erase collected data · madar.com: failed. Nothing was erased: not enough free space for its backup, so free some space first. Retry it in Jobs.” | `sheets/G3-12b-{light,dark}{,-marked}.png` |
| G3-12c **(new, stage-5 round 4)** | A Delete whose step-1 copy of sources.yaml fails: failed before any change, the backup kept, Retry. | `sheets/G3-12c-{light,dark}{,-marked}.png` |
| G3-13 | Failed after the backup (FOREIGN KEY constraint failed): the red summary names the kept backup; Retry. | `sheets/G3-13-{light,dark}{,-marked}.png` |
| G3-14a | Partial Delete, erased then closing failed: “Partially completed”, the summary names what finished; Retry. | `sheets/G3-14a-{light,dark}{,-marked}.png` |
| G3-14b | …and Data: the card gone (0 rows). | `sheets/G3-14b-{light,dark}{,-marked}.png` |
| G3-14c | …while Sources still lists MADAR. | `sheets/G3-14c-{light,dark}{,-marked}.png` |
| G3-14d **(new, stage-5 round 2)** | A partial Delete settles while he is on Data: the card goes, and the toast says what failed and where Retry is. | `sheets/G3-14d-{light,dark}{,-marked}.png` |
| G3-15a | Partial Delete, paused then the erase failed: Retry. | `sheets/G3-15a-{light,dark}{,-marked}.png` |
| G3-15b | …and the Data card: it stays (paused); “Delete ›” offered again. | `sheets/G3-15b-{light,dark}{,-marked}.png` |
| G3-16 | The Delete's log open, its start: every step stamped -- the start line, the lock line, "Backing up the whole database first." and the stamped head of "Backed up" (at 400 and 480 the backup path whole under it). | `sheets/G3-16-{light,dark}{,-marked}.png` |
| G3-16a **(new, stage-4 round 2)** | …its middle: the backup's stamped lines open the box, the long Windows backup path wraps whole at every width, and at 400 and 480 the wipe line with retention_pin follows. The log is 720–1,206 px in a 288 px box, so four windows draw it (G3-16, G3-16a, G3-16c, G3-16b). | `sheets/G3-16a-{light,dark}{,-marked}.png` |
| G3-16c **(new)** | …its end: the pinned prices (D6), the settings it deleted (D7), the closed registration and the sources.yaml edit (D3) (at 320: the wipe line's retention_pin and the pins line). | `sheets/G3-16c-{light,dark}{,-marked}.png` |
| G3-16b **(new)** | The same Delete on an installed (packaged) engine: the log's end says sources.yaml was left as it is, and why MADAR stays out of your sources; its summary names the backup alone (E3: no copy of a file it did not edit). | `sheets/G3-16b-{light,dark}{,-marked}.png` |
| G3-17 | Retry pressed → the dialog → the new job's row (2 of 6); its log opens “Retry of job_3f1c0a9be27d.”, then its own start line and its own “Backing up the whole database first.”. | `sheets/G3-17-{light,dark}{,-marked}.png` |
| G3-17b **(new, stage-4 round 2)** | …the retry's log, its end: its own backup under its own stamp (…092004Z, not the first job's 091520Z), then “MADAR is already paused.”. A Delete backs up before it pauses (§2.4), so the pause line follows the new backup; the retry's log is taller than one box at 320 and 400, so two windows draw it. | `sheets/G3-17b-{light,dark}{,-marked}.png` |
| G3-18 | Cancel pressed just after the backup ended: “Cancel was refused: … had already started erasing.”. | `sheets/G3-18-{light,dark}{,-marked}.png` |
| G3-19 | The Activity box on Run during the Erase: “running · backing up”, “Sites done 0 / 2” drawn as it is (the pre-existing mislabel). | `sheets/G3-19-{light,dark}{,-marked}.png` |
| G3-20 | Two deletion jobs (MADAR completed, ALSWEED failed) under the status filter “Failed”: today's narrowing line. | `sheets/G3-20-{light,dark}{,-marked}.png` |
| G3-21a **(new)** | Where he chooses the order (D4): Settings → Crawl pace and engine, beside “Sites crawled at the same time”; “Start it now” checked (the recommended default). | `sheets/G3-21a-{light,dark}{,-marked}.png` |
| G3-21b **(new)** | …“Wait for running jobs to finish” chosen and saved. | `sheets/G3-21b-{light,dark}{,-marked}.png` |
| G3-22a **(new)** | His order “Start it now” (D4): the Erase backing up beside two running crawls; each crawl row says its writes wait for it. | `sheets/G3-22a-{light,dark}{,-marked}.png` |
| G3-22b **(new)** | …its log: “Starting now beside 2 running jobs: their writes wait for this job instead of failing.”. | `sheets/G3-22b-{light,dark}{,-marked}.png` |
| G3-23 **(stage-5 round 3)** | Two deletions settle in one tick: one outcome per toast, the failure (the most urgent), for Sonner's 4 s. | `sheets/G3-23-{light,dark}{,-marked}.png` |
| G3-23b **(new, stage-5 round 3)** | …where every outcome is reached: Jobs, both rows, drawn once the toast's 4 s have run out. | `sheets/G3-23b-{light,dark}{,-marked}.png` |
| G3-23c **(new, stage-5 round 3)** | The same in a panel 320 px high. | `sheets/G3-23c-{light,dark}{,-marked}.png` |
| G3-23d **(stage-5 round 3; redrawn, round 4)** | The same while the typed dialog is open: the outcome held until it closes, nothing over the dialog; focus and what he typed stay. | `sheets/G3-23d-{light,dark}{,-marked}.png` |
| G3-23e **(new, stage-5 round 4)** | …then Cancel: the Data list catches up and the held outcome is said. | `sheets/G3-23e-{light,dark}{,-marked}.png` |
| G3-23s **(new, stage-5 round 4; REFERENCE)** | Supabase's form: the outcome shown at once above the dialog, the toast taking the pointer. | `sheets/G3-23s-{light,dark}{,-marked}.png` |
| G3-24 **(new, stage-5 round 2)** | A newer Delete of MADAR completed: the older failed Erase offers no Retry. | `sheets/G3-24-{light,dark}{,-marked}.png` |
| G3-24b **(new, stage-5 round 3)** | A partial Delete, then a newer completed Erase: the Delete keeps its Retry. | `sheets/G3-24b-{light,dark}{,-marked}.png` |
| G3-24c **(new, stage-5 round 3)** | …its Retry: the Delete's dialog in G2-07's 0 / paused form. | `sheets/G3-24c-{light,dark}{,-marked}.png` |
| G3-25 **(stage-5 round 3)** | A failed Erase whose source has left his sources: Retry withheld, View log only. | `sheets/G3-25-{light,dark}{,-marked}.png` |
| G3-25b **(new, stage-5 round 3)** | The race: Retry pressed after the source left: the row's refusal line says so, Retry goes, focus on its ⋮; no toast. | `sheets/G3-25b-{light,dark}{,-marked}.png` |
| G3-26a **(new, his E3)** | The Database page: a Delete's backup “with its copy of sources.yaml”. | `sheets/G3-26a-{light,dark}{,-marked}.png` |
| G3-26b **(new, his E3)** | …its restore confirmation names the copy, where it goes and what is moved aside. | `sheets/G3-26b-{light,dark}{,-marked}.png` |
| G3-26c **(new, his E3)** | …restored: the result line names both files back and both moved aside. | `sheets/G3-26c-{light,dark}{,-marked}.png` |
| G3-26d **(new, stage-5 round 4)** | …then Jobs: the Delete that took the backup, settled cancelled by the reopen, its log ending with the sweep's line; no Retry. | `sheets/G3-26d-{light,dark}{,-marked}.png` |
| G3-26e **(new, stage-5 round 4)** | …and Data: MADAR's card back. | `sheets/G3-26e-{light,dark}{,-marked}.png` |
| G3-26f **(new, stage-5 round 4)** | The restore confirmation open while a deletion fails: the outcome held, nothing over its buttons. | `sheets/G3-26f-{light,dark}{,-marked}.png` |

### G4: live, engine, long, short

| Id | State | Sheets |
|---|---|---|
| G4-01a | A live redraw arrives with the child open: held (menu, child and focus stay). | `sheets/G4-01a-{light,dark}{,-marked}.png` |
| G4-01b | …Escape: the held redraw runs; focus on MADAR's ⋮, found by key; ALSWEED's new counts drawn. | `sheets/G4-01b-{light,dark}{,-marked}.png` |
| G4-02a | A live redraw while the dialog is open: held; the typed key and the counts stay. | `sheets/G4-02a-{light,dark}{,-marked}.png` |
| G4-02b | …Cancel: the held redraw runs; focus on MADAR's ⋮ by key. | `sheets/G4-02b-{light,dark}{,-marked}.png` |
| G4-03a | The card that held focus is gone after the held redraw: focus to the ⋮ now at its position. | `sheets/G4-03a-{light,dark}{,-marked}.png` |
| G4-03b | …and when no card is left: focus to the empty-state line. | `sheets/G4-03b-{light,dark}{,-marked}.png` |
| G4-04a | Engine down on load: today's offline Data card, no menu. | `sheets/G4-04a-{light,dark}{,-marked}.png` |
| G4-04b | Engine down: Jobs' down state, as today. | `sheets/G4-04b-{light,dark}{,-marked}.png` |
| G4-05a | An old engine without the capability: the card menu as today. | `sheets/G4-05a-{light,dark}{,-marked}.png` |
| G4-05b | …the editor keeps today's Erase data (its legacy path; pressing it is G2-17a). | `sheets/G4-05b-{light,dark}{,-marked}.png` |
| G4-05c | …and Jobs: old-kind rows unchanged. | `sheets/G4-05c-{light,dark}{,-marked}.png` |
| G4-05d **(new)** | …and Settings: no order control (his D4 setting ships with the capability). | `sheets/G4-05d-{light,dark}{,-marked}.png` |
| G4-05e **(new, stage-5 round 2)** | A B1 engine (`source_delete`, no `deletion_order`): Settings has no order control. | `sheets/G4-05e-{light,dark}{,-marked}.png` |
| G4-05f **(new, stage-5 round 2)** | …and its Delete dialog says it starts now, with no setting read. | `sheets/G4-05f-{light,dark}{,-marked}.png` |
| G4-06a | The extension cannot read its own version (refused): no Delete. | `sheets/G4-06a-{light,dark}{,-marked}.png` |
| G4-06b | …the editor's Erase writes the refusal. | `sheets/G4-06b-{light,dark}{,-marked}.png` |
| G4-07a | The longest real text, the dialog: HEIDELBERG_EG's named line and its 409. | `sheets/G4-07a-{light,dark}{,-marked}.png` |
| G4-07b | The longest real text, Jobs: “Delete source and data · onlinestore.heidelbergmaterials.eg”, the summary clamped. | `sheets/G4-07b-{light,dark}{,-marked}.png` |
| G4-07c | The longest real text, the toast: “Queued in Jobs: Delete source and data · onlinestore.heidelbergmaterials.eg” wraps (overflow-wrap: anywhere). | `sheets/G4-07c-{light,dark}{,-marked}.png` |
| G4-07d | The longest real text, the log: every line wrapped, none clipped. | `sheets/G4-07d-{light,dark}{,-marked}.png` |
| G4-08a | Panel 320 px high: a partial Jobs row with its summary and log open; the last element reachable. Height 320 px. | `sheets/G4-08a-{light,dark}{,-marked}.png` |
| G4-08b | Panel 320 px high: Q4's first option while the toast is up; the toast clear of the focused ⋮ (keepClearOfToast), which the shrunken list clips at 320 and 400 (painted 0 / 4 / 26 of 26 px). Height 320 px. | `sheets/G4-08b-{light,dark}{,-marked}.png` |
| G4-08c **(new, stage-5 round 3)** | Q4's second option, 4 s on, the toast gone: the name on one line in a panel this short; the ⋮ in view at 400 and 480, 14 of its 26 px at 320. | `sheets/G4-08c-{light,dark}{,-marked}.png` |
| G4-08d **(new, stage-5 round 3)** | …where its shortened name is read whole: Jobs. | `sheets/G4-08d-{light,dark}{,-marked}.png` |
| G4-08e **(new, stage-5 round 3)** | Q4's first option at G4-08c's moment: the name whole, the Data list and the ⋮ paying for it (0 / 4 / 26 of 26 px). | `sheets/G4-08e-{light,dark}{,-marked}.png` |
| G4-09 | A double press: the second press, from a window drawn before the first job existed, reads the 409 naming that job; Enter held there sends one POST. (Within one panel no second press is offered: G2-15b, G2-14.) | `sheets/G4-09-{light,dark}{,-marked}.png` |
| G4-09b **(new, stage-5)** | The second press meets an Erase past its backup: “Let it finish, then try again.”, no “cancel it in Jobs”. | `sheets/G4-09b-{light,dark}{,-marked}.png` |
| G4-10 | Dark theme, composed from the dark shots of G1-03b, G2-04c, G2-09, G3-12a, G3-14a, G3-21a and G3-22a: the danger action, the warning tone, the muted summary, the order setting and the notes, with their measured contrast. | `sheets/G4-10-dark{,-marked}.png` |
| G4-12 **(new, stage-5 round 2)** | The source editor mid-edit while a crawl hands off: what he typed stays, focus stays in the name. | `sheets/G4-12-{light,dark}{,-marked}.png` |
| G4-12b **(new, stage-5 round 3)** | The editor open while a crawl of MADAR completes: its holds follow the new counts; what he typed stays. | `sheets/G4-12b-{light,dark}{,-marked}.png` |
| G4-12c **(new, stage-5 round 3)** | …its Erase dialog names the new counts. | `sheets/G4-12c-{light,dark}{,-marked}.png` |
| G4-13 **(stage-5 round 3)** | The editor open on MADAR when its Delete completes: back to the Library, which says why in its own line, focus on it; no toast. | `sheets/G4-13-{light,dark}{,-marked}.png` |
| G4-13b **(new, stage-5 round 3; redrawn, round 4)** | The same in a panel 320 px high, at its arrival: the line whole and focused; while it is up the list has no room. | `sheets/G4-13b-{light,dark}{,-marked}.png` |
| G4-13c **(new, stage-5 round 4)** | …then four Tabs: the line clears, the list takes its room back, every stop painted whole. | `sheets/G4-13c-{light,dark}{,-marked}.png` |

**Not drawn:**
- an 0.3.9 panel against a new engine. Its line (C-o1) is checked by a test of the route's `detail`, because the harness renders only the current panel;
- the native `window.prompt` of the legacy editor path. It is recorded, not drawn (G2-17a);
- a Delete that stops at the file step. It is written out in §2.6.

---

## 10. (i) What is his

**Decided on 2026-10-11 (his second set):**
- the schema change, old Q1 → **D2**, approved;
- the order beside running crawls, old Q3 → **D4**, his choice per machine;
- where "removed from your sources" is recorded, old Q4 → **D3**, both places;
- pinned prices, old Q5 → **D6**, deleted with the data;
- his settings on Delete, old Q6 → **D7**, deleted;
- SR-11 on the Data card, old Q7 → **D5**, superseded there only. The build rewrites the ruling's text where it says "two actions": `extension/app.html:911-913`, `scrapex/webui/app.py:2716-2724` and `:2735`, `extension/tests/diagnostic-app-nomodule.html:768`. The editor keeps both actions.

**Decided on 2026-10-20 (his third set):**
- the order's default, Q2 → **E2**, "Start it now";
- a Delete's first two steps, Q6 → **E1**, back up first, then pause;
- the `sources.yaml` edit → **E3**, covered by the backup: a copy beside it, restored with it (§2.11).

**Still his:**
1. **The release, and whether B1 and B2 ship together** (stage-5 round 3; restated in stage-5 round 4 with B1's own parts, refs-r4-rules-q1-b1-parts, states-r4-cost4-q1). VERSION is 0.4.60 on main and 0.4.61 on #1645's branch; PR A (no contract change) takes **0.4.62 with no floor change** either way. PR B splits by capability (§12), **B1** under `source_delete` and **B2** under `deletion_order`, and B1 is too big for one part, so it merges as four. **One unit throughout: changed lines (added + deleted) outside `tests/` and fixtures**, the review skill's (`review/SKILL.md:103`; the limit is 1,000): the panel's measured on the prototype by `delete-mock2/scripts/b1_parts.py`, the engine's [I] (§12). **Three rules set what each part costs.** A merge that changes what the engine does takes its own VERSION (`version.py:73`), and every VERSION on main is tagged and released (`.github/workflows/tag-the-release.yml:3`, "The rule is that no `VERSION` sits unreleased."): #1584's engine part took 0.4.53 and its panel part 0.4.54, #1596's step 1 took 0.4.57. A part that touches only the panel takes none (#1542's parts A, B, C1-C3 and the grid's parts 2/6-6/6 merged with no bump). A floor move needs the store build published first (`tests/test_version.py:567-569`).

   | # | Part, in merge order | Changed lines | VERSION (if nothing else moves it between) | Floor | Store republish |
   |---|---|---|---|---|---|
   | P1 | **Assets**: `menus.js` and the grid's move to it, the harnesses (panel only) | **455** (159 authored + 296 that `tools/sync_design_assets.py` copies) | none | none | none needed |
   | P2 | **Rules and dark paths** (panel only): the Jobs rules for the two kinds (`jobsview.js`), the shared dialog's typed form, the settle toast and its hold, the Library's line, the Data list's hold and focus return, the Database page's E3 text. The deletion paths are reached only by a deletion job or a `sources_copy` no engine sends yet; the rest (the dialog's focus and veil rules, the Data list's focus return) is panel behaviour that needs no engine | **695** | none | none | none needed |
   | P3 | **The engine, behind no route**: the two kinds, migration 0025, the runner and its steps, settling, the sweep's rule, D3's seam, E3's copy, prune and restore, the closed-registration filter, the raised ingest wait; no capability. Today's panel against it is today's panel; the one thing he does is the database upgrade to 0025 through today's upgrade screen (D2), as for 0022 and 0023 -- not drawn, for no pixel of it is this design's | about **680** [I] | **0.4.63** (migration 0025) | none | none |
   | P4 | **The routes, `source_delete` and its controls**: `/wipe` queueing, `/delete`, the 409 and its guards, `deletion_live`, the capability; the card's "Delete ›", the dialog's words, the editor's Erase, Jobs' Retry | about **936** (726 panel and 20 ledger, measured; about 190 engine [I]) | **0.4.64** | 0.3.9 → **0.3.10** | **yes, first** |
   | B2 | **`deletion_order` and its control**: the setting, its save, the dialog's "after" and unread clauses, the "after" drain and its notes | about **199** (99 panel and 20 ledger and setting, measured; about 80 engine [I]) | under (i) inside P4; under (ii) **0.4.65** | under (ii) 0.3.10 → **0.3.11** | under (ii) **yes, again** |

   The drawing aids (the declined placements, the trash glyph, the Sonner-form toast) are 81 more prototype lines; none ships.
   - **(i) B2 inside B1's last part**: P4 and B2 as one part, about **1,135** changed lines -- **over the 1,000 limit by about 135**, a cost of its own: it needs his OK for one part over the limit, or a cut that takes a key's control out of the part that adds the key, which "a capability and its control ship in one change" forbids. Then **two engine releases** (0.4.63, 0.4.64), **one floor move**, **one store republish**; both keys since 0.3.10, so his D4 choice exists from the first day a Delete does.
   - **(ii) B2 after B1**: every part under the limit, each key beside its control. **Three engine releases** (0.4.63, 0.4.64, 0.4.65), **two floor moves**, **two store republishes**. Between P4 and B2 every Erase and Delete runs "now" -- a running crawl's write waits up to the whole-copy bound, nothing lost -- and he cannot choose "after". B2 cannot keep 0.3.10: the store's 0.3.10 build would carry B1's panel without B2's radios, and the engine would tell that build it misses nothing.
   - **Recommendation: (ii)** (it was (i) while (i) was counted as one release). His E2 made "Start it now" the default, so between P4 and B2 nothing he does by default changes; every part stays inside the review skill's limit with each key beside its control; its cost is one more engine release and one more store republish than (i). Merging is his call; the default is not to merge. The prototype dates both keys 0.3.10, as (i) has them; under (ii) B2's key moves to 0.3.11.
2. ~~**The order's default (D4)**~~ **decided, E2 (2026-10-20): "Start it now"**, drawn checked in G3-21a; every dialog drawing uses it unless it says otherwise. ("Wait for running jobs to finish" stays the other radio.)
3. ~~**The trash glyph on "Delete ›" (M3)**~~ **answered by the study (stage-5 round 2)**: none. Studio glyphs a destructive row only where every row of its menu has one; this menu's rows have none (§8.1 M3). He reviews the answer from G1-02b (the design) beside G1-02a (the departure).
4. **The mini-player's whole name for a deletion, in a short panel** (measured). The mini-player names a deletion whole: its name wraps and its progress takes a line of its own. That makes it 99 px high at 320 and 400 wide (76.5 at 480), against 50.5 px for the one-line mini-player every other kind keeps. In a 320 px-high panel the 48.5 px come out of the Data list, its only scroller. **Both options are drawn at one moment**, 4 s after the press with the toast gone, each measured on its own page (stage-5 round 3, the G4-08b inspection):
   - **The whole name in every panel** (as every other sheet draws it; **G4-08e**, and G4-08b while the toast is up): the list keeps 0 / 4 / 44.5 px at 320 / 400 / 480, and the ⋮ focus returns to is painted 0 / 4 / 26 of its 26 px. Focus is hidden at 320 and 400.
   - **The wrap only where the panel is tall enough** (**G4-08c**; a drawing aid wraps the name only in a panel at least 400 px tall, and a shorter one shortens it with an ellipsis, as for every kind today): the bar 50.5 px, the list keeps 22.5 / 52.5 / 70.5 px, and the ⋮ is painted 14 / 26 / 26 of its 26 px -- in view at 400 and 480, a little over half of it at 320. **G4-08d** draws where the shortened name is read whole: Jobs, one press away on the rail.
   - **Recommendation: the second.** In a panel this short the job is still named whole in Jobs, and more of the ⋮ he just used stays in view (14 / 26 / 26 px against 0 / 4 / 26). The height below which the name shortens is his; the drawings use 400 and measured 320.

5. **"Stop tracking" under D3** (stage-5 round 1, refs-r1-R6-5). D3 records "removed from your sources" in the warehouse for the card's Delete. The source editor's Stop tracking (`DELETE /api/sources/{key}`, `app.py:2715-2729`) removes the file entry only, and keeps the data (SR-11's two actions, unchanged). Its registration stays open, so today, measured in stage 5 (`verify/r6-5`): the resolver still finds the key (`sourceresolver.py:61-67`), `POST /api/jobs` still queues it, and on an installed engine it is back in Sources after the next start (`manifest_io.py:127-130`).
   - **(i) Stop tracking stays file-only**, as today. "On his list" then has two representations, and which one decides depends on the button that removed it. Cost: none now; #1650 inherits the split.
   - **(ii) Stop tracking also closes the registration**, keeping the data. One representation: §2.10's filter keeps the key out of every list, `POST /api/jobs` and the scheduler, it survives a restart on an installed engine, and "Add source" reopens it (§2.3). Cost [I]: the route gains the one close statement Delete's step 5 runs, about 5 lines plus a test, in PR B, which already shares and guards that route.
   - **Recommendation: (ii), in PR B.** D3 makes the warehouse authoritative; (ii) makes that true for both ways off the list, and #1650 inherits one rule. Default: as today (i) until he says.

6. ~~**A Delete's first two steps (D5, stage-5 round 2)**~~ **decided, E1 (2026-10-20): back up first, then pause**, the drawn order (G3-04d). A Cancel during the copy changes nothing; the copy holds MADAR as it was, so restoring it undoes the whole Delete, `sources.yaml` included (E3), and the reopen settles that Delete rather than run it again (§2.11; stage-5 round 4). G3-04e stays as a labelled reference.

**Stated, his to overrule (no question needed unless he disagrees):**
- **"Start it now" runs outside "Sites crawled at the same time".** That setting is the site budget (`jobs.py:451-464`), and a deletion crawls no site. Inside the budget, "now" would wait for a slot, and with 3 crawls running it would not be "now" (§2.5).
- **A source he re-adds after a Delete starts paused.** His per-source choices stay with the closed registration and come back on the reopen (§2.11).
- **The file step leaves an installed engine's bundled `sources.yaml` alone** and says so in the log. The closed registration is what keeps the source out (§2.11, G3-16b).

**Questions left out on purpose, because the study answers them:**
- Where the order lives: a setting, with no control in the dialog (§2.5).
- The trash glyph on "Delete ›": none, Supabase's form (stage-5 round 2).
- Cancel mid-backup: yes, at the boundary.
- Retry asks for the typed key: SR-11's "typed" half stands.
- The hand-off is a toast: Sonner.
- One child becomes a plain row.
- Withheld, not narrated.
- Two kinds, not one.

---

## 11. To record as issues (not filed: this session is read-only)

1. **`DbLockedError`'s in-process sentence names "another crawl" for any holder** (`db.py:511-515`). Under the order "now", a crawl's write waits up to the 600 s bound. If even that runs out, it reads "another crawl in this runtime is writing…" though the holder is a deletion job. A panel route that meets the lock answers `database_busy` in the same words. Engine-build, PR B.
2. **The legacy path keeps round 1's trap.** An old engine's synchronous `/wipe` under the panel's 5,000 ms (`startup.js:13`, `:164-165`) is reported failed while it completes (round 1 §7 item 1).
3. **The Activity box labels the progress pair "Sites done" for every kind** (`app.js:5698`). It reads page pairs for an interpretation today, and steps for these kinds.
4. **Card menus stay open when Tab leaves them** (`split-button.js:55-67`; round 2 §8 item 17).
5. **Nothing clears `#datasets-msg`** (round 2 §8 item 18). It is no longer written by this design.
6. **ELSEWEDYSHOP's card reads "1 products" and "1 rows seen"** (`app.js:6400`, `:6525`; round 2 §5).
7. **The grid's Enter on a submenu parent opens without focusing the first child**, where APG Menu focuses it (`datagrid.js:1196`). For #1058.
8. **`backup_database` cannot be interrupted** (`archive.py:52`), so a Cancel during a 90 s backup waits for the copy.
9. **The queue's slot line names keys, not domains**: "busy with ALSWEED" (`jobsview.js:229-231`). The panel's one identity is the domain (#1542), and the new D4 lines use it.
10. **"saved — it applies to the next crawl, not one already running"** is the crawl section's only Save message (`app.js` `saveCrawlSettings`). With the order in the same section it speaks for crawls only. The fieldset's own hint covers the order (C-s4).
11. **The 600 s whole-copy bound expires as the warehouse grows** (`startup.js:57`: "600000 covers a warehouse near 11 GB, AND THAT IS ALSO ITS EXPIRY DATE"). The "now" wait inherits that expiry.
12. **`capabilityRefusal`'s sentence, newly reached by the editor's Erase** (`version.js:72-76`; today's `wipeSourceData` has no gate). With the version report failing (500) it says the engine "is too old to say which features it deploys", a cause the panel cannot know; and it ends "Update the engine to 0.3.10." while naming the engine as 0.4.60, which reads as a downgrade (G2-17b). Shared by every capability, so not changed here.
13. **The Data page has one scroller, and a short panel leaves it little room** (`#view-data` does not scroll, `app.css:423`; the list shrinks, `app.css:470-480`). With today's one-line mini-player a 320 px-high panel keeps 22.5 / 52.5 / 70.5 px of list at 320 / 400 / 480 wide (measured, G4-08b's wrap_cost). **This design's wrapped deletion name takes 48.5 px more** and leaves 0 / 4 / 44.5 px, so focus returned to the ⋮ is painted 0 and 4 of its 26 px at 320 and 400 (G4-08e; one line, G4-08c: 14 and 26). That part is a trade-off of this design, his to choose (§10 item 4), not a pre-existing limit.
14. **Boundaries under 3:1 on this design's parts, all in shared tokens**: the separator before "Delete ›" 1.54:1 light / 1.65:1 dark and the child's edge 1.43–1.54:1 / 1.63–1.65:1 (`--line-strong`, today's card-menu edge; under (b) the child sits over menu rows on the same surface, so its edge and shadow are the only cue); the typed-key field and Cancel 1.21:1 / 1.09:1 (the shared control border); the toast 1.19:1 / 1.09:1. The sheets print each, measured. Raising them is a token decision for the whole panel.
15. **Dataset and directory cards clip their own text** (pre-existing, measured against origin/main with the same drive, `delete-mock2/scripts/main_baseline.py`; G1-13a/b): the coverage button "Contractor profiles: 704 of 17,304 (4.1%)" does not wrap (the shared button rule's `white-space: nowrap`, `components.css:398-415`) and is cut by the list's edge at 320 and 400; the badges "Interpret stored pages" and "Continue the stopped crawl" are wider than their boxes at 320 (`.badge`, `components.css:734-748`); and at 400 the directory domain "etendering.tenderboard.gov.om" runs under the card's own ⋮. The same cards' "off" badges measure 2.68:1 in light (`#ca8a10` on `#fff4d5`, `components.css:757`), under the 4.5:1 their 12 px text needs; origin/main measures the same.
16. **The Jobs row's status line runs under a wider primary button at 320 px** (found drawing G2-23, stage-5 round 1). Its spans are `white-space: nowrap` in a `minmax(0, 1fr)` column beside the primary (`app.css` `.job-line > span`, `.job-primary`), so a primary wider than "Retry" (a working word such as "Reading…" was tried) puts "Partially completed" 12–18 px under it. Pre-existing; this design keeps Retry's word so it is not reached.
17. **A deletion this panel did not see open is not announced when it settles** (C-t2 reads the panel's own ticks). A panel opened after the job settled learns the outcome from Jobs, as today.
18. **A toast over an open dialog: drawn above it in round 3, held since round 4** (stage-5 round 3, then round 4, a11y-r4-1, refs-r4-J11). Round 3 drew the settle toast above the veil and click-through, and called that Sonner's form. Measured at 320 by the round-4 review: it covered the typed dialog's bottom 79 px, all 26 px of its actions among them, for 4 s; a press on its words reached the Erase or the restore's button hidden under it (one real click queued an Erase, one restored the warehouse); a press on it beside the card closed the dialog at every width; and Tab landed on a Cancel painted 0 of its 26 px (SC 2.4.11). Click-through above a dialog is a departure from Sonner, whose toaster takes the pointer there (`sonner.tsx@86c813ec:21-23`). **Now:** the outcome is held while any dialog is open and said when it closes (§3, G3-23d, G3-23e, G3-26f), and the toast is back under the veil, as shipped; Sonner's own form is drawn beside it (G3-23s) and still covers the actions and the focused Cancel at 320. Whether he prefers Sonner's form is his to see from the two pictures; nothing is filed.
19. **Hover intent has a speed floor at 480** (stage-5 round 3, a11y-r3-5, measured by the review): the straight path from "Delete ›" to "Erase collected data" crosses "Export to Google Sheets" and "Edit schedule"; at 150 and 300 px/s the child stays open, at 60 and 100 px/s the pointer rests on them over 300 ms, the child closes, and the press lands on the card, opening ALSWEED's dataset in a new tab. Nothing is deleted (the typed key still stands between); at 320 and 400 every speed stays open. A pointer-path rule (a safe triangle) would be a new mechanism; not added.
20. **A restore whose file step fails is refused with nothing changed** (E3, §2.11): the file is switched just before the database and put back if the database's switch fails. Not drawn: today's refusal path in the restore dialog ("The restore did not happen: … Nothing has been changed.") carries it.
21. **The Library's line, in a 320 px-high panel** (stage-5 round 3, then round 4, a11y-r4-2; G4-13b, G4-13c, measured). `#view-sources` does not scroll (`app.css:423`), so while the line is up its height comes out of the Library's card: the list is 0 px tall at every width, and at 320 px wide the card's subtitle and count are cut by its box. Round 3 recorded "no Tab stop is wholly hidden (the first Edit is painted 21 of its 26 px)" from a walk that clipped by the viewport only and scrolled the page back before measuring; hit-tested, every Edit was painted 0 of 26 px and the walk scrolled the card, which has no scrollbar. **Now** the line clears once focus moves on from it (§4): after the first Tab the list is 33 / 45 / 71 px tall at 320 / 400 / 480, every stop (the search box and the three Edits) is painted whole, the card's heading stays whole, and only the list, which he can scroll, has moved (G4-13c). Making the Library scroll would change a shared page rule; not done here.
22. **A restore of a backup with no `sources.yaml` copy, taken before a Delete, leaves the warehouse and the file apart** (E3's limit, §2.11; not drawn). The restored warehouse holds the deleted source's rows and an open registration, the source-tree file no longer lists it: the state "Stop tracking" leaves today (Q5), with no card and the key still resolved (`sourceresolver.py:100-111`). "Add source" with the key rejoins them. Saying it in that backup's restore confirmation would be one new sentence and a new state of the dialog: his to weigh.
23. **At 320 the Database page's backup row breaks E3's tail mid-word** (G3-26a, G3-26c; measured). The row's text column is squeezed by its size column on origin/main already (the title cut 37 px, the date broken "Octo / ber"; `measure/_main/G3-26a-light@320.json`), and "· with its copy of sources.yaml" wraps there as "sourc / es.ya / ml": the row is 246.7 px tall at 320, 106.4 at 400 and 75.2 at 480. Widening the column is a change to the shared row (`manageRow`, `app.js:3668`); SHEET §8 item 19.
24. **A restore runs a deletion the copy holds as queued** (stage-5 round 4, §2.11; not drawn). The sweep settles every deletion it finds mid-step, so a restore never runs the deletion that took the backup again. A deletion the copy holds as **queued** -- only under the order "after", pressed while that backup was being copied -- stays queued, as every queued job does across a reopen today, and runs after the restore as he pressed it: after the restore has undone it, if it had already run in the warehouse the restore replaced. Settling those too would be a new rule of the restore (which jobs survive it), so it is recorded rather than made.

---

## 12. Size, cost, order

**Requests.**
- Opening the dialog costs **no request** (stage-5 round 1). His order (D4) is read with each entry page's own read: one `GET /api/settings` per Data list draw (not awaited by the cards) and per source-editor draw, only on an engine that deploys `deletion_order` (B2; a B1 engine reads none, stage-5 round 2); a Retry reads it beside its one `GET /api/sources/{key}`.
- A deletion that settles while the panel watches costs one `GET /api/jobs/{ref}` (C-t2), and a redraw only if that tick did not already make one.
- The press is one POST, then `pollJob({fresh:true})`, which already runs after a press.
- Settling uses today's `redrawWhatTheJobChanged`, which (stage-5 round 2) no longer redraws the source editor's form: the editor re-reads its holds (one GET) only when a settle moved its source's list row (stage-5 round 3, G4-12b: 1 read; G4-12: 0 reads in a hand-off tick that did not move it).
- **What a live tick redraws, measured by the stage-5 round-3 review** at the largest real list (200 rows, `JOBS_LIMIT`): a steady tick changes 2 rows (no deletion) or 3 (an Erase backing up beside two crawls) with no main-thread block; the tick that sees a job settle re-reads history and redraws all 200 rows, its longest block 20 ms when one of the crawls settles (no deletion in the list) and 51 ms when the Erase settles (`review-states-honesty-words-cost/r3/r3_tick_cost.json`).
- A Database page that lists a Delete's backup costs nothing new: `sources_copy` rides on `GET /api/storage`'s own answer (E3).
- `/api/sources` gains one query, which answers both `deletion_live` and the closed registrations.
- **No new polling.**
- A Jobs row's note now reads the list the page already holds. It is one of the row's inputs, so a tick redraws only the rows whose note changed.

**Lines, in the review skill's one unit: changed lines outside `tests/` and fixtures** (`review/SKILL.md`: "Over 1,000 changed lines outside `tests/` and fixtures, split first"; stage-5 round 3, refs-r3-split: round 2 counted code lines without comments, a unit the rule does not use). Measured with `git diff --numstat` in `delete-proto2` (added + deleted, new files counted whole), re-run on 2026-10-24 after the prototype's last round-4 edit (`delete-mock2/scripts/b1_parts.py` prints the parts below):

| Part | Changed lines |
|---|---|
| The panel's own files, measured | **1,739**: `app.js` 1,274, `jobsview.js` 142, `app.html` 77, `app.css` 80, `backend.js` 8, `design/datagrid.js` 53, `design/menus.js` 95 (new), the icon 5, the design gallery 5. MOCK-UP comments included; the drawing aids among them (81 lines with the glyph's copies: the declined placements, the trash glyph, the Sonner-form toast) ship in no part |
| The copies `tools/sync_design_assets.py` writes, measured | **306**: `extension/datagrid.js` and `scrapex/webui/static/datagrid.js` 53 each, `extension/menus.js` and `scrapex/webui/static/menus.js` 95 each, the icon's two copies 5 each (a drawing aid: 296 ship) |
| The harnesses and the sync tool, measured | **11** |
| The prototype's ledger and setting stubs, measured | **40** (`version.py` 35, `settings.py` 5) |
| The engine, not prototyped | about **535 code lines [I]** (runner about 210, routes and busy refusals about 80, migration about 70 SQL, closed-registration filter and reopen about 45, the manifest seam about 40 and E3's copy, prune and restore about 15, the two orders about 45, flag and capability about 30; stage-5 round 4 adds about 20: the sweep's rule for deletions, the step-1 copy's failure, the cancel lines' forms); at the panel's own measured ratio of changed to code lines (1,513 to 884, the round-3 review's `verify/refs-r3-split/size_probe.out`; 1.71) about **950 changed lines [I]**: P3 about 680, P4 about 190, B2 about 80 |

**PR B passes 1,000 changed lines by far, so it splits by capability** (stage-5 round 2; the drawings carry it, G4-05e, G4-05f). A capability and its control ship together:
- **PR B1**, under `source_delete`: the kinds, the routes, the runner, the migration, D3's seam and E3's copy and restore, **the raised ingest wait for "now"** (stage-5 round 3, states-r3-shwc-5: B1 runs every deletion "now", so its dialog's "running crawls' writes wait for it" and the J9 note need it; without it a crawl's write waits 10 s, `db.py:495`, and is lost), and the panel. About **2,470 changed lines** plus the 296 copied (stage-5 round 4: re-measured after the round's edits, the drawing aids left out), **in four parts**, below.
- **PR B2**, under `deletion_order`: the setting, its save, the dialog's "after" and unread clauses, `readDeletionOrder`, the "after" drain and its `queued_behind` fields, the "after" notes (C-j5a/b). About **199 changed lines**: 99 in the panel (counted by block in the diff: the fieldset 28, the settings load and save 19, `readDeletionOrder` 24 and its 3 calls, the dialog's clauses about 9, the "after" notes 16), 20 in the ledger and the setting, and about 80 engine [I].
- **B1's parts, in the order they merge** (stage-5 round 4, refs-r4-rules-q1-b1-parts; each part's VERSION, floor and store republish are §10 Q1's table): **P1** assets, panel only, **455** (159 authored + 296 copied); **P2** rules and dark paths, panel only, **695** (`app.js` 496 by function, `jobsview.js` 126, `backend.js` 8, `app.html` 26, `app.css` 39); **P3** the engine behind no route and no capability, about **680** [I]; **P4** the routes, `source_delete` and its controls, about **936** (`app.js` 680, `app.html` 18, `app.css` 28, the ledger 20, measured; about 190 engine [I]). Each is under 1,000, and each key ships beside its control in P4 (and B2). P4 with B2 inside it is about **1,135**, over the limit: Q1's (i). The panel's lines are assigned by the function each changed line sits in (`delete-mock2/_r4_parts/by_function.py`); stage 7 measures the real build again before the first edit, and he approves the parts.
- **PR A**: about 50 code lines [I], about 85 changed.

**Tests** fail on today's code, then are broken on purpose:
- the route refusals on the real `db/engine/schema.sql`;
- each settle path (failed, partial at each step, cancelled), with nothing changed where it says so;
- the retry's idempotence;
- the closed registration hiding the key from `/api/sources`, `POST /api/jobs` and the scheduler, and the reopen;
- the file step on a source-tree engine and on a frozen one;
- each order: "after" starts nothing beside it; under "now" a crawl's write waits instead of failing;
- the mini-player's Pause;
- `menus.js`'s own file, plus the grid's two tests unchanged;
- the card menu's focus rule and hover intent (G1-06c, G1-09b), the veil's press-start rule (G2-22), the settle toast on every view but Jobs (G3-07b, G3-12b), the 409's `cancellable` both ways (G4-09, G4-09b);
- stage-5 round 3 and E3: `retryOffered`'s thirteen cases (`delete-mock2/scripts/retry_rule.mjs` is their draft); one outcome per toast, the most urgent first (G3-23); the Retry race's refusal line and focus on ⋮ (G3-25b); the editor's holds and "[Row N]" following its list row with no input written, and 0 reads when the row did not move (G4-12, G4-12b); the Library's line and its focus (G4-13); E3's copy beside the backup and its log line, its prune with its backup, `sources_copy` on the listing, and the restore's both-or-neither (the database's switch failing puts the file back; the file failing refuses with nothing changed), on the real schema, and no copy on a frozen engine;
- stage-5 round 4: a settle while each kind of dialog is open writes no toast and is said when the dialog closes, unless the close wrote the hand-off (G3-23d, G3-23e, G3-26f); the Library's line clears when focus leaves it and when focus first lands elsewhere (G4-13c); the sweep never queues a deletion again -- restore a deletion's own backup, reopen, and assert the job is cancelled, not queued, and that a crash after its first change settles it partially completed with its "Already done" sentence (G3-26d); each cancel line's form, source-tree, installed and before the backup (G3-04d, G3-04f, G3-02c), and a queued Cancel's line written by `set_control`; a step-1 copy that fails fails the Delete with nothing changed and the backup kept (G3-12c);
- the tests that run `pollJobOnce` in a sandbox (`the-crawl-hands-off-to-its-interpretation.test.mjs` and two more) stub the two names it now calls: 12 of them fail in the prototype until they do, and 3 more fail on `capabilityMode` (the earlier round's `sourceRulesMode` generalisation), measured with `node --test extension/tests/*.test.mjs`;
- `test_panel_dom.py` at 320, 400 and 480 for G1-05/06/07, G2-03/09/10/12/21, G3-01/03/12/17/21/22 and G4-01/03/05d.

**Order.**
1. #1645 merges.
2. PR A.
3. His answers to §10's questions.
4. Stage 4 (these states, re-rendered for his second set).
5. Stage 5 review.
6. His confirmation.
7. PR B.

Nothing is built before step 6.
