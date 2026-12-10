# Delete on the Data card: design proposal (stages 1–3)

The menu should gain a Delete group with two choices: "Erase collected data" and "Delete source and data". Both appear on price cards only and each opens a confirmation where the source key must be typed. My recommendation is two plain menu rows (Option C below) rather than the submenu. The engine needs one new route, and four engine defects must be fixed first. "Remove from the list" is left out of the card unless he decides otherwise.

Read at branch `claude/gallant-carson-3qqzct`, head `6b6927d` (PR #1645), and at the Supabase pin `86c813ec03e340ffbe4aeb97cd0c5bee7a0ead94` (sparse checkout). Nothing was edited and no network call was made. Marks: **[R]** means I read the cited line or a study quoted it. **[I]** means it is inferred: arithmetic, a scratch measurement, or something outside the pin.

**Where the ask comes from [R].** His relayed words are only «اريد اضافة خيار الحذف هنا» ("I want to add the delete option here"). The demand for a submenu comes from the computed task text, not from his relayed words. That is why the submenu (Option A) is drawn beside Option C and he chooses from the pictures.

---

## 0. Stage 1: intake, and what decides the design

**Collisions [R, study 1].**
- No open PR edits the menu, the routes or the editor's Remove-or-erase section.
- #1645 (claimed) holds `scrapex/webui/app.py` and `scrapex/version.py`, and sets VERSION to 0.4.61 (`scrapex/version.py:76`). The build starts from main after #1645 merges.
- The decision is still open in #1650 (stranding; "his decision, nothing built") and in #1567 finding 2 (seven items in the ⋮ menu, no primary action).
- #1067: the card is `role="link"` with controls inside it (`extension/app.js:6207-6215`). A submenu adds more nested controls.
- #1058 owns the menu keyboard model.

**Five facts decide the design.**

1. **Only price cards can carry Delete [R].**
   - A price row exists only for a manifest entry (`app.py:2188`).
   - `/wipe` returns 404 unless the key is in the manifest (`app.py:2764-2765`). `DELETE /api/sources/{key}` returns 404 when `remove_source` finds no block (`app.py:2746-2747`).
   - No route erases a dataset's or a directory's rows. `wipe_source` deletes price tables only (`storage.py:1807-1822`).
   - The menu already filters this way with no new code. A dataset card keeps only `RESOLVES_A_DATASET` actions and a directory card starts empty (`app.js:6654-6658`). New entries carrying `proof: MANIFEST_ONLY` therefore never reach those cards.

2. **On the Data tab, either action makes the card disappear [R].**
   - A card is drawn only while `observations > 0 || storedNotRows(s)` (`app.js:6198`).
   - So "erase, then remove" cannot be done as two presses here. The full delete has to be one choice, run by the engine.
   - "Remove from the list" on its own is exactly #1650's stranding. Measured by study 3: afterwards `/wipe`, `/active` and `GET` all answer 404, and the card is gone.

3. **The panel gives `/api/sources/*` 5,000 ms, and a wipe copies the whole warehouse first [R].**
   - Rule: `startup.js:164-165` gives every `/api/sources/...` request `destinationData`.
   - The backup is SQLite's page-by-page online copy (`archive.py:18-20`), taken inside `wipe_source` (`storage.py:1789`).
   - His warehouse is 2,148,061,184 bytes, measured at a 42.9 s cold read and 126 MB/s copy (`startup.js:39-55`).
   - [I] So the editor's Erase today is very likely reported as failed while the engine finishes the erase. `startup.js:59-64` records this exact trap for restore.
   - This changes the "in progress" and "no answer" states below, and needs a fix of its own.

4. **"Remove from the list" may not stick [I, study 1].**
   - `remove_source` rewrites the `sources.yaml` the engine resolved (`config.py:59,754-765`).
   - The installed engine is `--onefile` and bundles that file (`packaging/build_engine.py:64,170`), which is deleted at exit (`manifest_io.py:127-130`).
   - #1602 moved only five per-source fields into the warehouse.
   - The panel already shows which kind of engine he runs: About → Engine build reads "installed · …" or "source · …" (`app.js:4281-4290`).

5. **Recovery exists in the panel [R].** The Database page restores any listed backup (`app.js:7580-7600, 7883-7900`). A pre-wipe backup is listed there as "Tagged pre-wipe-KEY" (`app.js:7601-7608`).

---

## 1. Menu structure

### The menu as asked (Option A)

Today's seven rows are unchanged (`app.js:6588-6625`, `pause` swapped for "Edit schedule" when `scheduleSwitchOn()` is true, `app.js:6795-6797`). The per-card rows follow (`app.js:6798`). Then, last:

```
  Update now
  Open the data table
  Enrich organizations
  Recent changes
  Source settings
  Pause collecting            (or: Edit schedule)
  Export to Google Sheets
  … per-card rows (crawl/resume/interpret/profiles/Open <dataset>)
  ───────────────────────────  separator
  [trash] Delete            ›   trigger, aria-haspopup="menu", aria-expanded
      Erase collected data
        Keeps the source and its schedule.
      Delete source and data
        Removes the source and what it collected.
```

- **The submenu opens in place, directly under the trigger, at every width.** It does not open to the side (reasons in §3, M6). Because Delete is the last row, expanding it just adds two rows at the bottom of the same box. The chevron points down while it is open.
- **The trigger carries no `data-split-action`.** `split-button.js:70-74` closes the menu on any such click. Expand and collapse are handled in `app.js` beside `sourceMenu`, not in `design/split-button.js`, because there is only one consumer (no helper with one caller).

**Which card shows what (never draw an item whose route 404s):**

| Card | Erase collected data | Delete source and data | Remove from the list |
|---|---|---|---|
| Price card (manifest entry, observations > 0) | shown: `POST /api/sources/{key}/wipe` resolves [R] | shown only when `!capabilityRefusal("source_delete")`, the same gate as `app.js:7050-7051` | **not shown**; Q2 below |
| Dataset card (`kind:"dataset"`) | hidden; 404 [R, study 1] | hidden; the new route returns 404 for a dataset key | hidden |
| Directory card (`kind:"directory"`) | hidden; 404 | hidden; the route refuses it | hidden |
| Leftover (rows, but no manifest entry; AHRAMBC after #1645) | no card exists [R: `app.js:6198`, `app.py:2188`] | no card; Q7 | — |

- If neither child is live, no trigger is drawn. This follows the "no live action, no trigger" ruling (`app.js:6801-6809`).
- Erase sits under `source_admin`, available since 0.2.0 (`version.py:206-215`), which is older than the extension floor, so it needs no gate.

### Option C (Studio's split, recommended)

The same separator, then two top-level rows. Each carries the trash icon and the same second line:

```
  ───────────────────────────
  [trash] Erase collected data      Keeps the source and its schedule.
  [trash] Delete source and data    Removes the source and what it collected.
```

### Option B (scope chosen inside the dialog, not recommended)

One row, "Delete source…". It opens a dialog with a radio choice: Erase collected data / Delete source and data. This follows Studio's "Drop table with cascade?" checkbox (`DeleteConfirmationDialogs.tsx@86c813ec:321-356`). A radio inside a destructive confirmation has no precedent, and modality.mdx@86c813ec:26 asks dialogs to stay simple.

### Comparison, to be shown in the pictures

| | A (as asked) | B | C (recommended) |
|---|---|---|---|
| Presses to reach the dialog | 3 (⋮, Delete, item) | 2, plus the radio | 2 |
| Top-level rows (today 7) | 8 | 8 | 9 |
| Departures needing his side-by-side | 2 (M5, M6) | 1 | 0 |
| Extra panel lines compared with C [I] | about +80 (expand, keys, CSS) | about +60 | 0 |

**Recommendation: C.** Every element has a Supabase source, it is one press shorter and about 80 lines smaller, and it needs no new keyboard model. A is safe and drawable. If he prefers the grouping, A is built in place as specified above. His word decides.

---

## 2. Exact copy

The example source is MADAR (madar.com, المدار). `{products}` and `{rows}` come from the card's own `products` and `observations` (`app.py:2214-2215`). The card already shows "{products} products" (`app.js:6400`) and "Row [{observations}]" (`app.js:6216`). Counts use `fmtCount`, with singular forms "1 product" and "1 row". Zero cannot occur on a card, because `observations > 0`.

**Named line in both dialogs.** `madar.com · MADAR`, with the Arabic name below it. The same bidi treatment as `sourceIdentity` (`app.js:1576-1586`): domain `dir="ltr"`, key in `<code>`, Arabic `dir="auto"`.

### Erase dialog

- **Title:** Erase collected data?
- **Body:** Erasing deletes the {products} products and {rows} rows MADAR has collected. MADAR stays in your sources and keeps its schedule, so its next run collects again from scratch.
- **Body, second paragraph:** A backup of the whole database is taken first. Restoring it from the Database page also undoes every change made after it.
- **Field label:** Type MADAR to confirm.
- **Placeholder:** Type the source key
- **Buttons:** `Cancel` (default) · `Erase collected data` (danger, disabled until the field equals the key exactly).
- **While working:** the button reads `Erasing collected data…`, and Cancel and the field are disabled.

### Delete dialog

- **Title:** Delete source and data?
- **Body:** Deleting stops MADAR's scheduled runs, deletes the {products} products and {rows} rows it collected, and removes it from your sources. Its run history stays in Jobs.
  - [I] "run history stays" is drawn from what wipe keeps (`crawl_run`, `crawl_job`, study 3). The final wording takes the route's own `kept` field.
  - "removes it from your sources" depends on Q6.
- **Body, second paragraph, field and placeholder:** the same as Erase.
- **Buttons:** `Cancel` · `Delete source and data` (danger).
- **While working:** `Deleting source and data…`.

### Results

Success goes to `#datasets-msg`, which is `role=status` and survives the list reload (`app.html:598-604`). Focus moves to that line.

- **Erase:** Erased MADAR's collected data: {erased products} products, {erased rows} rows. Backup: {backup}
- **Delete:** Deleted MADAR and its data: {erased products} products, {erased rows} rows. Backup: {backup}
- The counts come from the engine's answer, so each route must return `erased{}` and `backup` (§4). The engine's own same-disk warning (`storage.py:1140-1145`) is appended verbatim when it is present.

Everything else is shown inside the dialog, which stays open:
- **A refusal (400, 404 or 409), always before any change:** the engine's sentence verbatim, then "Nothing was changed."
- **Delete stopped partway (500 `delete_incomplete`):** the engine's sentence naming what finished and what failed. The button becomes `Try again`, with the line "Finished steps are not repeated."
- **No answer before the deadline:** "The engine has not answered yet. It may still be working. Press Try again to check: finished steps are not repeated."
- **Engine unreachable (connection refused):** "Couldn't reach the engine. Nothing was sent."

---

## 3. Reference map

Class key: S = Supabase or Studio at the pin, G = covered by a gap source already in the table, N = no source recorded. Rows marked † apply to Option A only.

| # | Element | Reference | Class |
|---|---|---|---|
| M1 | Separator before the delete group | `packages/ui/src/components/shadcn/ui/dropdown-menu.tsx@86c813ec:173-183` (`-mx-1 my-1 h-px bg-border-overlay`, :179); placed at `apps/studio/components/layouts/TableEditorLayout/EntityListItem.tsx@86c813ec:421`. Token: the panel menu already paints border-overlay as `--line-strong` (`extension/components.css:1666`). Rule local to `.dataset-card` in `extension/app.css`, as at `app.css:555-613`; the panel has no separator rule today [R] | S |
| M2 | Delete group last in the menu, after the separator | `EntityListItem.tsx@86c813ec:421-432`; `AccountConnections.tsx@86c813ec:129-136`; `VectorBucketDetails/index.tsx@86c813ec:267-279` | S |
| M3 | Trash icon, text colour (not red); danger only on the dialog button | Icon: `EntityListItem.tsx@86c813ec:430`, `VectorBucketDetails/index.tsx@86c813ec:277` (`text-foreground-lighter`). Colour: `color-usage.mdx@86c813ec:10`; 33 of 39 Studio delete items are plain (study 2 [I]). Cost: one new sprite symbol, since `app.html`'s sprite has no delete glyph [R] | S |
| M4† | Trigger label "Delete", with chevron | Chevron: `dropdown-menu.tsx@86c813ec:58`; the panel has `material-chevron-right`. Label: his word. A trigger performs nothing; the outcome sits on each child, per `copywriting.mdx@86c813ec:23-27` and `copy-confirmations.tsx@86c813ec:21-25` vs :47. Stage 5 checks this | S |
| M5† | Destructive choices inside a submenu | 0 of 34 submenus in Studio, `packages/ui`, `ui-patterns` and the registry hold one (study 2 [I]). WAI-ARIA APG Menu is silent on what a submenu may contain | **N → his preference; needs the side-by-side vs C; mandate row if chosen** |
| M6† | Submenu opens in place, not beside its menu | Departs from `SubContent`'s side placement (`dropdown-menu.tsx@86c813ec:63-76`). [I] At 320 px the card is 184 px (`app.css:606-611`) and the menu is capped at 12 rem = 192 px (`app.css:613`); Supabase's SubContent is at least 128 px wide (:70). Side by side they need about 320 px, so it does not fit at 320 and is marginal at 400. Reflow: WCAG 2.2 SC 1.4.10, gap row `docs/DESIGN-SYSTEM-SOURCES.md:223` (#1070). Keys: APG Menu, where Enter, Space or ArrowRight opens and focuses the first child, and ArrowLeft or Escape closes and returns focus to the trigger. Row :218 names only Menu Button, so it must be widened. The group handler stops Escape from reaching `split-button.js:57-62` | **G + departure from the atom's placement → side-by-side; widen row :218** |
| M7 | A second line under each choice stating its consequence | `apps/studio/components/layouts/ProjectLayout/PauseFailedState.tsx@86c813ec:138-146`; panel classes `.split-button-option-copy` (`components.css:1726-1727`) | S |
| M8 | Choice labels | `copywriting.mdx@86c813ec:23-27` (name the outcome). "Erase" is the editor's existing verb (`app.html:928-929`): one action, one name | S |
| M9 | Hidden, not disabled, where the route 404s | CLAUDE.md rule; `app.js:6801-6809`; capability-gated precedent `app.js:7050-7051`. Studio disables with a reason only for permissions (`PauseFailedState.tsx@86c813ec:125-134`), not for a missing route | rule (repo) |
| D1 | Typed confirmation for both destructive choices | `apps/design-system/content/docs/fragments/text-confirm-dialog.mdx@86c813ec:9`; `packages/ui-patterns/src/Dialogs/TextConfirmModal.tsx@86c813ec:183-205` (label), :227-247 (button disabled until it matches; danger variant). Conflict recorded per `DESIGN-SYSTEM-SOURCES.md:205`: Studio empties a bucket without typing (`apps/studio/components/interfaces/Storage/EmptyBucketModal.tsx@86c813ec:56-79`). The docs rank first | S |
| D2 | What is typed is the source key, not "ERASE" | `apps/studio/components/interfaces/Storage/DeleteBucketModal.tsx@86c813ec:84-85` (`confirmString={bucket.id}`). Replaces `app.js:2493-2499`. The key is upper-case ASCII, so he never has to switch keyboard | S |
| D3 | The dialog shell: `#confirm-veil` plus a label, input and inline error | `app.html:2663-2683` maps it to ConfirmationModal; extended per TextConfirmModal (:144-215). `askToConfirm` gains an optional `typed` argument, so existing callers (`app.js:6084`, 7130) are unchanged | S |
| D4 | The title is a question naming the action, and repeats the entry point | `copywriting.mdx@86c813ec:195-201`; `copy-confirmations.tsx@86c813ec:35-47`; `modality.mdx@86c813ec:25` | S |
| D5 | Body: consequences, active voice, real counts | `copywriting.mdx@86c813ec:199-208` | S |
| D6 | The backup sentence | `DeleteProjectModal.tsx@86c813ec:160-162`; `VectorBucketDetails/index.tsx@86c813ec:301-305`. Ours is automatic (`storage.py:1789`) | S |
| D7 | `Cancel` + an action button that names the outcome | `copywriting.mdx@86c813ec:31-36`; `EmptyBucketModal.tsx@86c813ec:73-78`. "Cancel" is not ambiguous here, unlike Cancel job (`app.js:6098-6103`) | S |
| D8 | Working label; Cancel, field and Escape disabled while working | `copywriting.mdx@86c813ec:188-190`; `TextConfirmModal.tsx@86c813ec:217-247` (`disabled={loading}`) | S |
| D9 | Failure shown inside the dialog, with Try again | Inline message: `TextConfirmModal.tsx@86c813ec:215`. Named partial failure: `DeleteBucketModal.tsx@86c813ec:63-66`. The retry is handled inside the process: `docs/ENGINEERING-SOURCES.md:97` (Process Manager) | S + engineering source |
| D10 | Focus: opens on the field; Tab cycles field → Cancel → action; Cancel returns to the ⋮ trigger (the pressed item sits in a closed `<details>`); success moves to `#datasets-msg` (`tabindex=-1`) because the card is gone | WAI-ARIA APG Dialog (Modal): focus on close when the invoking element is gone. `askToConfirm` already cites APG (`app.js:6100-6104`). Row :218 must be widened to name APG Dialog | G (row :218 widened) |
| R1 | Result line | `#datasets-msg`, `role=status` (`app.html:598-604`); WCAG 2.2 SC 4.1.3, gap row :217 (#1066) | G |
| A1 | Arabic name and domain in the dialog | `app.js:1576-1586`; bidi gap row :213 (#1073) | G |
| A2 | Row touch targets, including the trigger | WCAG 2.2 SC 2.5.8, gap row :219 (#1051) | G |
| A3 | Expanded menu over the next card | Overlay order, gap row :221; the existing lift `app.css:597-599` | G |
| E1 | Steps composed in the engine, not in the panel | `docs/ENGINEERING-SOURCES.md:97`; CLAUDE.md's single-writer rule. Studio composes in the client (`DeleteVectorBucketModal.tsx@86c813ec:60-72`) but has no single-writer rule | engineering source |
| E2 | Contents deleted before the container | `DeleteVectorBucketModal.tsx@86c813ec:62-72` | S |

**Stage 3 status.**
- Option C leaves no N.
- Option A leaves M5 (N, his preference) and M6 (a departure from the atom's placement). Both need the side-by-side at 320, 400 and 480 px, full panel with the rail, both themes. Choosing A adds a mandate row for M5 and widens gap row :218 for M6 and D10.
- D10 needs row :218 widened under either option.
- The D1 conflict is recorded, not resolved by taste.

---

## 4. Engine: routes, safe order, failure handling, tests

### PR A: today's defects (needed by both choices; no new capability)

1. **A pinned price or absence row makes the wipe roll back.** Add `absence_period` and `retention_pin` (`WHERE offer_id IN (offers)`) to the tuple before `source_offer` (`storage.py:1807-1822`). Measured by study 3: one row of either gives `IntegrityError` today. Whether pins are deleted is Q4.
2. **A retry can push out the backup that holds the data.** Take the backup only when `source_product` rows exist. The 3-per-tag pruning (`storage.py:987`) and the second-resolution stamp otherwise let a retry evict or overwrite it (study 3, measured). Nothing destructive happens when the count is 0.
3. **The panel deadline is shorter than the backup.** Add `[/^\/api\/sources\/[^/]+\/(?:wipe|delete)(?:[/?]|$)/, STARTUP_DEADLINES.restoreCopy]` above the generic rule (`startup.js:164-165`). It is the same cost (copying the warehouse) and grows for the same reason, so it uses the same constant.
4. **`/wipe` ignores a busy source.** Refuse with 409, naming the job, when any job for the key has a non-terminal status (the query shape of `jobs.py:160-162`).
   - This is deliberately not `scheduler._blocking_job` (`scheduler.py:279-305`). That function ignores a paused price job, which can still write rows later. The two answer different questions, so they stay separate.
5. **`/wipe` returns counts.** Return `erased` (the counts `wipe_source` already builds, `storage.py:1803-1823`) and `backup` (`RunResult.location`).
6. **`get_source_id` reopens a closed registration** (`ingest.py:234`), so a stray ingest after a delete shows up instead of vanishing.

Out of scope here: #1408 (unreachable from a card, because a card implies a `source_site` row) and `undeclared_sources` reading the repo file (`storage.py:556`). Both are needed only for the leftover branch (Q7).

### PR B: `POST /api/sources/{key}/delete {confirm:true}`

The logic lives in `sources_admin.delete_source`.

**Refusals, before anything changes, in this order:**
- **(a)** Key not in `app.state.manifest` → 404 `unknown source 'KEY'`. The key check comes first so that `tests/test_a_dataset_card_offers_what_works.py`'s withheld test reads a 404 about the key, as `/wipe` does (`app.py:2764-2770`). Study 3 had the confirm check first.
- **(b)** `confirm` not true → 400 with the sentence.
- **(c)** A non-terminal job for the key → 409 naming the job.

**Steps inside `with dbmod.write_lock(...)`.** A `DbLockedError` becomes 409 `database_busy` (`app.py:714`).
1. Pause: `active=false` through the same save `_save_rules` uses (`app.py:2337`). This survives an installed engine's restart.
2. If products > 0, `wipe_source`: backup first, then one transaction.
3. Delete the `schedule` row, set `source_site.valid_to = now WHERE valid_to IS NULL`, commit.

**Then, outside the lock, last:**
4. `remove_source`, reload the manifest, `_follow_the_manifest()`. Removing first is #1650. Rename already keeps the manifest after the lock (`app.py:2722-2731`).

**Answers.**
- 200: `{ok, source_key, steps:{paused, erased:{…}|null, backup|null, schedule_removed, registration_closed, removed_from_list}, kept:[…], detail}`.
- 500 `delete_incomplete`: `{done:[…], failed, backup, detail}`.
- Every step is idempotent. Study 3 measured with a scratch prototype that a failure at the backup, after the erase, or at the manifest write each left a recoverable state, and a retry finished the job.

**Capability.** `Capability(key="source_delete", since="0.3.10", surfaces=(PANEL, ENGINE), panel_control=<the menu item's id>, commit=…)`, modelled on `version.py:261-280`.
- The extension floor rises from 0.3.9 to 0.3.10 (`version.py:375`; `tests/test_version.py:567` gets a MOVED FROM line).
- `extension/manifest.json:6` goes to 0.3.10, and the Chrome Web Store build is published first. Q8.

### Tests (each must fail on today's code, then be broken on purpose)

**PR A:**
- `tests/test_wipe_source.py`:
  - a pin, and separately an absence row, wipe cleanly and are counted (today: `IntegrityError`);
  - a retry on an empty source writes no backup, so the backup holding the data survives;
  - a non-terminal job gives 409 with nothing changed;
  - the answer carries `erased` and `backup`.
- `extension/tests/startup.test.mjs`: `deadlineForLocalRequest("/api/sources/MADAR/wipe","POST") === restoreCopy` (today 5000).
- A test that `get_source_id` reopens a closed registration.
- Mutations: drop the two tuple rows; back up unconditionally; remove the deadline row.

**PR B:**
- New `tests/test_delete_source.py`, on the real `db/engine/schema.sql`. A successful delete checks:
  - products 0 and the backup holds the rows;
  - the trigger SQL is identical and the neighbouring source is untouched;
  - `crawl_run` unchanged, `active=0`, no schedule row, `valid_to` set;
  - the manifest no longer names the key, and `POST /api/jobs` for it answers 404 (today it queues).
- Refusals: 404 for an unknown key before `confirm`, 400 without `confirm`, 409 for a busy source, 409 for `database_busy`. Nothing changes in any of them.
- Midway failures (wipe or manifest write monkeypatched) give a structured 500, and a retry completes.
- A declared source that never ingested answers 200 with no backup.
- `tests/test_a_dataset_card_offers_what_works.py`: `RECIPES` rows for `erase` and `delete`, both POST. Action names must match `[a-z]+` (the `_entries` regex, ~:169). The withheld test then proves both answer 404 for a dataset key.
- `tests/test_version.py`: the capability and the floor.
- `tests/test_panel_dom.py`, through `tools/panel_harness.py` at 320, 400 and 480 px:
  - Delete is last after the separator on a price card, and absent on dataset and directory cards;
  - only Erase appears without `source_delete`;
  - the keyboard model (A) or two rows (C);
  - the action button stays disabled until the key matches exactly;
  - request bodies are correct;
  - a 409 stays inline, and Try again re-POSTs;
  - success writes `#datasets-msg` and focuses it;
  - no horizontal overflow at 320 px;
  - the editor's Erase uses the same dialog and no `window.prompt`.
- Mutations: drop the capability gate; let Delete onto a dataset card; enable the action button regardless.

---

## 5. States the mock-up must draw (each at 320, 400 and 480 px, light and dark, real names)

1. Card list, menu closed (MADAR; HEIDELBERG_EG with «متجر هايدلبرج ماتيريالز الالكتروني» and `onlinestore.heidelbergmaterials.eg` as the longest text).
2. Menu open: separator plus Delete (A, collapsed) or the two rows (C).
3. A only: Delete expanded in place, with two-line choices wrapping at 320 px.
4. An engine without `source_delete`: Erase only.
5. A dataset card (`contractors`) and a directory card (`muqawil_org`) menus open, with no Delete.
6. Erase dialog: field empty, wrong key typed, right key typed. Delete dialog: the same three.
7. Counts at 1 and at many in the dialog body.
8. Working, including the long case (tens of seconds on a 2.1 GB warehouse [I]): button label, disabled Cancel and field.
9. Success: the card gone, the result line with a long Windows backup path and the same-disk warning, focus on the line. When it was the only card, the empty state "No data yet. Run a crawl from the Run tab." (`app.js:6200`).
10. Refused inside the dialog: 409 busy source, 409 `database_busy`, 404 because another session removed the source.
11. Delete stopped partway: erased but not removed, with Try again.
12. No answer before the deadline.
13. Engine stops between opening the menu and pressing: "Couldn't reach the engine. Nothing was sent."
14. Engine down when the page loads: the existing card, with no menu (`app.js:6265-6280`).
15. A panel 320 px high, menu open on the last card: the last Delete choice can be scrolled to [I: about 8 rows plus 2 two-line rows exceeds 320 px].
16. Live redraw: `loadDatasets` replaces `#datasets` (`app.js:6207`), so an expanded menu collapses. The dialog sits outside it, so the typed text survives. Draw both.
17. Focus rings on the trigger, the first child, the field and the result line.

---

## 6. Open questions that are his

1. **Submenu (A) or two rows (C)?** Recommendation: C. Decide from the side-by-side pictures; it is a departure either way.
2. **Should the Data card offer "Remove from the list, keep the data"?** Recommendation: no.
   - On this tab it hides the card while every row stays, and no panel control can reach them again (#1650, measured).
   - "Pause collecting" already means "stop, keep everything" (`app.js:6608-6610`).
   - It stays in the source editor, where his ruling put it (`app.html:911-913`).
   - If yes, it waits for #1650's answer on how such rows stay reachable.
3. **Should "Delete source and data" also offer "never allow this site again"?** Recommendation: not in this change. The refused-site list as a panel page is #1644 part 2. Once that page exists, the success line can link to it.
4. **Pinned prices (`retention_pin`): delete them with the data, or refuse?** Recommendation: delete them, name the count, and keep them in the backup. Refusing would be a dead end, because no panel control unpins (`retention.py:115-119` has no production caller). Whether his warehouse holds any is not measured.
5. **His settings tied to the key (saved views, tax rules, retention policy, currency rates, fields, attribute promotions; `sources_admin.py:43-53`): keep or delete with choice 3?** Recommendation: keep them, and list them in the route's `kept` field.
6. **Which engine does each machine run? (About → Engine build.)**
   - If "source": removal edits the tracked `sources.yaml`, and an update can restore it.
   - If "installed": the entry comes back at the next restart, paused, empty and with no schedule, because the warehouse half holds.
   - Options:
     - (a) The copy says so.
     - (b) The engine hides manifest entries whose registration is closed. This is a change in meaning; about 20 lines plus tests [I].
     - (c) Make add, update, rename and remove durable, which is the rest of #1583 and larger.
   - Recommendation: measure first, then (b) if installed.
7. **AHRAMBC after #1645 has rows and no card. Does he want a way to delete a source the engine no longer declares?**
   - The route can serve it safely (study 3, measured).
   - The leftover branch is held back here: it would be a capability with no control (CLAUDE.md).
   - The control is a separate design: a "No longer collected" card, or an action on the Database page's undeclared-sources warning (`storage.py:758,765-768`).
8. **VERSION 0.4.62/0.4.63 and the extension floor 0.3.9 → 0.3.10,** with the Chrome Web Store build republished first. Should PR A take its own VERSION bump? Merging is his call; the default is not to merge.

---

## 7. To record as issues (via `record-it`; not filed, since this session is read-only)

1. The `/api/sources/*` 5,000 ms deadline (`startup.js:164-165`) is shorter than wipe's backup (`storage.py:1789`, `archive.py:18-20`). [I] The editor's Erase very likely reports failure today over an erase that completes.
2. "Stop tracking" leaves the registration open, and `POST /api/jobs` still queues a crawl for the removed key (study 3, measured).
3. Manifest add, update, rename and remove do not survive an installed engine's restart (study 1). #1583 was closed after #1602 fixed only five fields.
4. `undeclared_sources` reads `MANIFEST_FILE`, not the engine's manifest (`storage.py:556`; `reconcile_active` already takes the argument, :587).
5. `/wipe` races an in-flight crawl of the same source.
6. Add the foreign-key trap (pins and absence rows) to #1650 as a comment.

---

## 8. Size and split

| Part | Production lines [I] | Tests [I] |
|---|---|---|
| PR A (engine fixes + deadline row) | about 45 | about 110 |
| PR B (route about 50; `delete_source` about 60; capability about 16; generated `export-version` about 30; panel `app.js` about 250 [A: +80], `app.css` about 40, `app.html` about 10 including the sprite symbol) | about 460 (A: about 540) | about 440 |
| **Total outside tests** | **about 505 (A: about 585)** | about 550 |

- The total is under the review skill's 1,000-line split, so no split is forced by size.
- The split into PR A and PR B is for independent merging and for the VERSION decision.
- Review fan-out from the table:
  - PR A (≤ 50 lines): no reviewers; read it and run the mutations.
  - PR B (201–600 lines): 4 reviewers, one per dimension.
- Panel CSS stays in `extension/app.css` beside the card's local menu rules (`app.css:555-613`). It does not go in `design/components.css`, which would be copied three times (`tools/sync_design_assets.py:50-52`).
- Order: #1645 merges → PR A → his answers to Q1, Q4–Q6 and Q8 → stage 4 mock-up → stage 5 review → his confirmation → PR B. Nothing is built before his confirmation.

**Not read:** Radix's collision behaviour, and the Studio bucket-list menu that holds both "Empty bucket" and "Delete bucket" (both outside the sparse checkout). Also not read: the bodies of #1650, #1408 and #1645 beyond what study 1 quoted, and his live warehouse (pin count, AHRAMBC rows, how long a wipe actually takes).

Cited files:
- `/home/user/ScrapeX/extension/app.js`, `/home/user/ScrapeX/extension/app.html`, `/home/user/ScrapeX/extension/app.css`, `/home/user/ScrapeX/extension/startup.js`, `/home/user/ScrapeX/extension/split-button.js`
- `/home/user/ScrapeX/scrapex/webui/app.py`, `/home/user/ScrapeX/scrapex/storage.py`, `/home/user/ScrapeX/scrapex/version.py`
- `/home/user/ScrapeX/tests/test_a_dataset_card_offers_what_works.py`, `/home/user/ScrapeX/docs/DESIGN-SYSTEM-SOURCES.md`
- `/root/.cache/scrapex/supabase-86c813ec03e3`