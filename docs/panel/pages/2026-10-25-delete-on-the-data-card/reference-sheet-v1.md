# Reference sheet: Delete on the Data card (#1669), stage 4 mock-up, round 2

The menu is his Option A. "Delete" is the last row of the card's ⋮ menu, after a separator, and it expands in place to show "Erase collected data" and "Delete source and data". Option C (two plain rows) is drawn beside it for comparison. Price cards only. "Remove from the list" is not drawn, because it waits for #1650.

- **Drawings.** `sheets/` holds 374 sheets: 92 states × light/dark × clean/marked, plus `cmp-AC` (light/dark × clean/marked), plus round 2's `grid-submenu` (light/dark; a full-tab page, no marked variant). Every panel image shows the whole panel, rail included, at 320, 400 and 480 px side by side; `grid-submenu` shows the Data page, a full tab, at 1280 px. They were rendered by `render.py` and `compose.py` through `tools/panel_harness.py` of the scratch worktree.
- **Gallery.** `gallery.html` lists them all.
- **Scratch only.** Nothing here ships. The build happens later, in its own PR, after he confirms.

**Citation conventions.**
- `path:line` means the worktree's HEAD `0951118` (origin/main, unmodified). **proto** means the prototype's uncommitted edit in that worktree, cited by function name (its line numbers move with every edit).
- `path@86c813ec:line` means Supabase at the pin, read in `/root/.cache/scrapex/supabase-86c813ec03e3`.
- Every citation below was opened and its line read. **✓** means it says what is claimed. **✗** means it does not, and the row is corrected. **↓** means the class was lowered.
- Where the proposal's line number came from its own head `6b6927d` and the code only moved, the line is re-located here; that is not counted as wrong.

---

## 0. Round 2: the review's findings, and what changed

The review sent 17 verified findings: 15 defects, two of them found in two lenses each (R2-5r is R2-7s; R2-6r is R2-A4). Its ids repeat across lenses, so this sheet suffixes them: **r** for references, values and rules; **s** for states, honesty, words and cost; **A** for accessibility, narrow width and Arabic.

| Finding | What changed | Where to see it |
|---|---|---|
| **R2-A1** (must fix) in a short panel the result line took the list's whole height: the remaining cards fell to 0 px and Shift+Tab landed inside the 0 px list | proto `app.html` wraps the list and the line in `.dataset-body`; proto `app.css` gives the list at least half of that room (`min-height: 50%`, a proportion, not a typed size), and a longer line scrolls inside itself (it is focused after success, so the keys scroll it). The line keeps the proposal's content: the long path and the same-disk warning. Measured below (§3, "R2-A1, measured"). | `s21a1`, `s21a2` (s09a at 440 and 320 px high), `s21c1`, `s21c2` (s09c), `s21d1`, `s21d2` (s09d), `s21b1`, `s21b2` (s12b) |
| **R2-1r** the extension already ships a submenu that opens BESIDE its menu, with ArrowRight and ArrowLeft (the Data page grid's "Pin Column"), and the sheet said A "does not start a third" model | M5, M6 and §3's keyboard row name it, with its two tests. The claim is withdrawn: under A the extension has **two** submenu models, under C **one** (§3). A's keys go to #1058 together with the grid's ArrowRight and ArrowLeft. The grid's submenu is drawn, so he sees it before he confirms M6. | `sheets/grid-submenu-{light,dark}.png`; §1 M5, M6; §3 |
| **R2-2r** without the glyph, A's chevron sat beside "Delete", 108 px from the row's end | proto `app.css` `.source-delete-trigger .source-delete-chevron { grid-column: -2; }`: the last column, as SubTrigger's `ml-auto!` pins it (`dropdown-menu.tsx@86c813ec:58`). | `sheets/cmpAn-{light,dark}.png`, bottom row |
| **R2-3r** F9's third part (the separator and the description as split-button atoms in `components.css`, reconciled with the `<strong>` label) was not done, and the sheet did not say so | **Recorded, not built.** The two rules stay page-local; the reason is in M7: each has one caller (CLAUDE.md: "no helper with one caller"), and the `<strong>` convention would draw these two labels bolder than the card menu's seven bare-text rows. M3 now cites the panel's own glyph-less destructive row, `app.html:1508-1518`. The F9 row below says what was and was not done. | §1 M3, M7; the F9 row of round 1 |
| **R2-5r / R2-7s** a Check again whose own read failed said "The engine refused this press" | proto `pressConfirmGo`: a failed read in Check mode says "Couldn't read what the engine did: {detail}" / "Check again reads it again; it sends no {delete}." and stays a check. The refusal sentence now follows a POST only, and is drawn where it belongs. | `s12h` (GET /api/storage answers the engine's own 503 `database_unavailable`); `s12r` (s12d's press sent again and refused, 409 `database_busy`) |
| **R2-6r / R2-A4** a failed press was announced politely (`role=status`) where `sonner.mdx@86c813ec:69-70` asks `role="alert"`, and D9 handed the choice to him | Two regions. `#confirm-alert` is `role="alert"`, visible, below the actions, written fresh on each outcome; the field's `aria-describedby` points at it. `#confirm-status` stays `role=status`, polite and always visually hidden, and carries the working label only. D9 and §8 no longer defer it. | every dialog failure (s10a–s13, s11, s12*, s19r1, s19r2): `measure/*.json` `aria.dialog_alert`, `live_regions` |
| **R2-A2** Tab out of the open menu left it open, so the held redraw never ran, and focus landed under the menu | proto `loadDatasets`: a `focusout` whose `relatedTarget` is outside the menu closes it, as the Jobs row menu (Tab, `app.js:8530`) and the Jobs filter (focusout, `:8580-8582`) close theirs. The held redraw then puts focus back, by card key, on whatever held it (`focusInDatasets`). That card menus stay open on Tab is pre-existing: §8 item 17, to be recorded as an issue. | `s16a4` (beside s16a2) |
| **R2-A3** after Check again found no change, focus stayed on the action, now destructive: a second Enter, or one held key, sent the delete again | proto `showConfirmOutcome({handedBack})`: when a check hands the press back, focus goes to Close, the choice that changes nothing (`askToConfirm`'s own rule). Sending takes a deliberate Tab. **Measured** (`round2/probe_double_enter.json`, 400 px): a second Enter 0, 150 or 400 ms after Check again, and an Enter held for 20 auto-repeats, send **no** second POST (1 POST in every case, where round 1 sent 2); the second Enter presses Close, so the dialog closes with s12f's line and the next press opens in Check mode. | `s12c`, `s12d`, `s12e`, `s12dE`, `s12eE` (focus on Close, measured) |
| **R2-1s** no sheet said how long s08 stands: the press backs up the whole database first | D8, s08e and s08d say it: about 17 s warm and up to about 90 s cold on his 2,148,061,184-byte warehouse; 4.8 s measured here, 92% of it the backup. The "Backing up…" wording the finding proposed was refuted (copywriting's "Match the action verb" supports "Erasing collected data…"), so the label is unchanged. **Close live during the press** is drawn beside the proposal, a departure from TextConfirmModal for his choice. | `s08e`, `s08d` (titles and notes); `s08eC` (the proposal, then Close live, then Close pressed, then the answer landing) |
| **R2-2s** Cancel after a 500 `delete_incomplete` wrote no line, read nothing and left the erased card showing its old counts | After `delete_incomplete` the secondary button reads **Close**; Close, Escape or the veil writes the engine's sentence under the list and reads the list again. | `s11b` (beside s11) |
| **R2-3s** after Close (s12f) nothing read the list when the engine finished; a second press on the stale card was answered "unknown source 'MADAR'" and "The engine changed nothing." | Option (a), no added request: the line now reads "…It may still be working: open Data again to see what it did."; the same choice on that card re-opens the question in **Check mode** and sends nothing; a key whose card is gone is forgotten. Option (b), polling every 15 s up to the 600,000 ms deadline, would cost up to 40 GETs per unanswered press; not chosen (§7). | `s12g` (s12f, then the re-opened question, then Check again) |
| **R2-5s** a press offered by s12d and sent after the first had finished read "Erased MADAR's collected data: 0 products, 0 rows." | proto `deletionResult`: an `erased` with every count 0 reads "MADAR had no collected data left to erase: an earlier press erased it." "An earlier press" only when the panel knows of one it never had answered. | `s12z`, the count at 0 |
| **R2-6s** s12c said "Not finished yet … Check again in a minute" for ever, and never offered the press again | It says only what the two reads show — erased and still listed: still running, or stopped before removing it — and hands the press back, as s12e does; PR B's delete skips the steps it already finished. Round 1's H2 rule (below) is amended. | `s12c` |
| **R2-8s** "The engine finished after the panel stopped waiting." followed "Couldn't reach the engine" | The clause appears only when the press ended by the panel's deadline (`endedBy`, kept by `confirmFailure`). | `s13b` (beside s13); `s12b`, `s12bE`, `s12g2` keep it |
| **R2-9s** transitional states not drawn: "Checking…", the window between a 200 and the list's reload, and the Erase side of s12–s12e | **Checking:** the outcome it checks stays in view, and the button says "Checking what the engine did…" (`copywriting.mdx@86c813ec:176-184`, "Loading schema...", not "Loading..."). **Reload:** the dialog keeps its working label until the list has been read again, then closes, writes the line and moves focus. **Erase:** drawn. "Check again" keeps its label: it matches its verb, and the finding only asked to consider an object. | `s12k`; `s09w`; `s12E`, `s12bE`, `s12dE`, `s12eE` |

**Not changed in round 2:** the layout choice (A), "Remove from the list" (not drawn), and engine sentences (none invented: s12h's and s12r's are the engine's own, raised here). Round 2's new panel sentences are listed in §4 as **NEW (round 2)**.

**Not done here, and why:** two issues the findings ask to record (card menus that stay open on Tab, R2-A2; and nothing ever clears the result line) need a GitHub write, which this session may not make. They are §8 items 17 and 18, for the session that files them.

## 0a. Round 1: the review's findings, and what changed

| Finding | What changed | Where to see it |
|---|---|---|
| **F2** (must fix) M6 was never drawn beside Supabase's side submenu, and its room arithmetic put the rail on the wrong side | proto layout `S` (drawing only): the same trigger, its choices in a portaled box beside the menu at SubContent's 128 px floor. The room is now measured both ways, against the viewport, the rail and the list (§3). M6 is "shown side by side" only in `cmpS`. | `sheets/cmpS-{light,dark}.png` (A's in-place group above Supabase's box, with the room table) |
| **F4** M8 cited his ruling as support, with the clause that forbids a one-step delete cut out | M8 quotes the ruling in full. The conflict is a new open question, **Q9**, which needs his explicit word. The four comments the build must rewrite are listed. | §1 M8, §6 Q9 |
| **F5** M3 classed the trash glyph's presence as S | M3 is split: the colour is S, and a glyph in a menu whose other rows have none is the proposal's own. Both are drawn side by side. | `sheets/cmpAn-*.png` (A with / without), `sheets/cmpCn-*.png` (C with / without) |
| **F7** the typed match did not trim, as TextConfirmModal does | proto `typedMatches` trims both sides and stays case-sensitive. No mismatch message is added, because Supabase shows none on Enter while its action is disabled. | `s06e4` ("MADAR " enables the action); `s06e2` ("madar" stays disabled) |
| **F8** D9 was classed N; D8's disabled field had no picture | D9 is reclassed **S** (Supabase's docs prescribe the inline failure), and the status line moved below the actions as `connect-interstitials.mdx` says. D8's disabled field is drawn beside TextConfirmModal's enabled one. | §1 D8, D9; `sheets/s08eS-*.png`, `sheets/s08dS-*.png` |
| **F9** the consequence line and chevron were in `--muted`, and the open trigger had no open state | Both now use `--text-subtle` (Supabase's `foreground-lighter`). The open trigger wears the row's hover fill (`data-[state=open]:bg-overlay-hover`). **Round 2 (R2-3r):** F9's third part — the separator and the description as split-button atoms in `components.css`, reconciled with `<strong>` — was **not done** in round 1, and this row did not say so. It is declined, with the reason in M7. | every menu sheet; values in §3 |
| **F12** A's arrow keys pre-empted #1058 beside the Jobs menu's shipped model | ArrowRight and ArrowLeft are removed from the group. It keeps the card menu's own model: Tab, Enter or Space, Escape. #1058 and the Jobs menu are named as collisions. | §3 keyboard row; `s17aA1`, `s17aA2` |
| **A3-1** (must fix) in a short panel, focus landed on controls scrolled out of sight | proto `focusInConfirm` scrolls the card just far enough to show each focused control. A refusal scrolls its line and the action into view. Six short-panel states were added. | `s19e1`, `s19d1` (440 px), `s19e2`, `s19d2` (256 px), `s19r1`, `s19r2` (a refusal at 440 and 256) |
| **A3-3** a drag that selected the key and ended outside the card closed the dialog | The veil closes the dialog only when the press also started on the veil, as Radix decides "outside" on pointerdown | `round1/probe/probe_round1.json` (A3-3: the dialog stays open after both drags and keeps "MADAR"; a plain click still closes it) |
| **H1** (must fix) on an engine without PR A, a successful Erase said "0 products, 0 rows" | proto `deletionResult` shows the engine's own `detail` whenever `erased` is absent | `sheets/s09c-*.png` (with PR A above, without PR A below) |
| **H2** (must fix) after the deadline, Try again re-sent the destructive POST and then misreported | After a press the engine never answered, the action reads **Check again**. It only reads `GET /api/sources` and `GET /api/storage` `last` and sends no POST (measured). It offers the press again only when the data is unchanged; **round 2 (R2-6s)** also offers it when the data is erased and the source still listed, and puts focus on Close whenever it does (R2-A3). | `s12` and its four follow-ons: `s12b` (it had finished), `s12c` (erased, not yet removed), `s12d` (no change, no backup), `s12e` (backup made, data unchanged) |
| **S1** after the deadline, Cancel left the card on screen, and the word implied the press was undone | Once a press goes unanswered, the secondary button reads **Close**. Closing it, by Escape, or by the veil reloads both surfaces and writes a line in `#datasets-msg`. | `sheets/s12f-*.png` (step 1 s12, step 2 after Close) |
| **S4** the Run tab kept the deleted source | Success, and closing after no answer, both call `redrawWhatTheJobChanged` | `sheets/s09g-*.png` (the Run tab after Delete) |
| **S5** a live tick closed the open menu and dropped focus to `<body>` | proto `loadDatasets` holds the redraw while a card's menu is open, as Jobs holds its own, and runs it when the menu closes, with focus back on that card's ⋮ | `s16a1` (before), `s16a2` (the tick waits), `s16a3` (Escape, Escape: the redraw runs) |
| **S6** the Delete success state was not drawn | Drawn at many, at 1, and as the only card | `s09d`, `s09e`, `s09f` |
| **S7** s13's "Nothing was sent." claimed a cause the panel cannot know | The new line reads: "Couldn't reach the engine. If it stopped during the press, the erase may have happened. Check again once the engine is back." The list is read again when the engine comes back (`setStatus`). | `s13`; `round1/probe/probe_round1.json` (S7) |
| **S10** passive voice; D5's ✓ was wrong | "ScrapeX backs up the whole database first.", "The engine changed nothing.", "Try again skips the steps the engine already finished." D5 is corrected. | every dialog sheet; §1 D5 |

**Not changed:** the layout choice (A), "Remove from the list" (not drawn), and engine sentences (none invented). Every panel sentence added in round 1 is **new panel copy**, listed in §4 as such. It goes into the proposal before stage 6.

---

## 1. Reference table: marker · element · reference · class · marked sheets

Class key:
- **S**: Supabase docs, `packages/ui`, `ui-patterns`, the registry or Studio at the pin.
- **G**: a named gap row in `docs/DESIGN-SYSTEM-SOURCES.md` (the gap table, `:207-225`). That table's own rule (`:209`) is that its sources are "studied, not adopted" until he reviews the study, so a G here is only as settled as its row.
- **N**: no source.
- **rule (repo)** / **engineering source**: as the proposal names them.
- **†** marks Option A only.

Marked sheets are `sheets/<id>-light-marked.png` and `sheets/<id>-dark-marked.png`. `cmp-AC` is `sheets/cmp-AC-<theme>-marked.png`, with A's row above C's. A width suffix such as `@480` means the marker is drawn only at that width, because the wheeled list hides it at the others.

| # | Element | Reference (opened and quoted) | Class | Marked sheets |
|---|---|---|---|---|
| M1 | Separator before the delete group (`div.source-delete-separator`, `role=separator`) | **Element:** `packages/ui/src/components/shadcn/ui/dropdown-menu.tsx@86c813ec:179` `className={cn('-mx-1 my-1 h-px bg-border-overlay', className)}` ✓.<br>**Placement:** `apps/studio/components/layouts/TableEditorLayout/EntityListItem.tsx@86c813ec:421` `<DropdownMenuSeparator />` directly before "Delete table" ✓.<br>**Value corrected ✗:** the proposal said the panel "paints border-overlay as `--line-strong` (`components.css:1666`)". `:1666` is `padding: var(--sp-1);`, and the menu's border is `:1668` `border: 1px solid var(--line-strong);`. `--line-strong` is the panel's transcription of Supabase's **`--border-stronger`** (`extension/tokens.css:111-121`). At the pin, `border-overlay` is a lighter alpha of the foreground (`packages/ui/build/css/source/compat.css@86c813ec:45-47`, 4%+34%·c) than `border-stronger` (`:51-53`, 5%+45%·c).<br>The panel has no border-overlay token. Its menu border already stands in `--line-strong` for Supabase's `border border-overlay` (`dropdown-menu.tsx@86c813ec:87`), and the separator follows that existing substitution.<br>**Measured:** 1.54:1 light, 1.65:1 dark (below 3:1). The menu's own border measures the same. | **S** (element and placement). The value is the panel's existing substitution, not Supabase's token. | s02A, s02C, s03A, s04A, s04C, s16a1, s16a2, cmpA, cmpC, cmpS, cmpAn, cmpCn, cmp-AC |
| M2 | Delete group last in the menu, after the separator | ✓ `EntityListItem.tsx@86c813ec:421-432`: separator, then "Delete table", the end of that branch.<br>✓ `apps/studio/components/interfaces/Account/Preferences/AccountConnections.tsx@86c813ec:129-136`: separator, then "Remove connection", then `</DropdownMenuContent>` at `:137`.<br>✓ `apps/studio/components/interfaces/Storage/VectorBuckets/VectorBucketDetails/index.tsx@86c813ec:267-279`: separator at `:267`, "Delete table" at `:270-279`, last before `:280`. | **S** (3 of 3 hold) | s02A, s02C, s03A, s04A, s04C, s15A, s15C, s16a1, s16a2, cmpA, cmpC, cmpAn, cmpCn, cmp-AC |
| M3 | Trash glyph on the delete row(s), in the row's text colour, not red. Danger only on the dialog's action. | **The colour (S):** ✓ `EntityListItem.tsx@86c813ec:430` `<Trash size={12} className="shrink-0" />` has no colour class, so it inherits the row's colour. ✓ `apps/studio/components/layouts/ProjectLayout/PauseFailedState.tsx@86c813ec:139` `<Trash size={14} />` inherits too. ✗ `VectorBucketDetails/index.tsx@86c813ec:277` is `text-foreground-lighter`: it supports "not red", not "text colour". ✓ `apps/design-system/content/docs/color-usage.mdx@86c813ec:10` "Use accent text colors (e.g. text-destructive, text-warning) sparingly…". Re-counted by script over `apps/studio/components` (a heuristic): of the 47 Trash icons in menu items mentioning "Delete", 37 carry no colour class, 6 are `foreground-lighter` and 4 are destructive.<br>**The glyph's presence (round 1, F5 ✗ ↓):** Supabase puts a trash on the destructive row only where the menu's other rows carry icons too. The review's count over Dropdown, Context and Menubar menus in `apps/studio`, `packages/ui-patterns`, `packages/ui` and the registry (`verify/F5/menus.py`): 35 menus with a trash on the destructive item, of which 33 give every other item an icon, 2 are mixed, and **0** put the trash on the only icon-bearing row. In 5 icon-less menus the destructive item has no glyph either (`apps/design-system/registry/default/example/page-layout-list.tsx@86c813ec:133-140`, `apps/studio/components/interfaces/Organization/OAuthApps/PublishAppSidePanel/index.tsx@86c813ec:281-299`, among them; the first paints its Delete `text-destructive`, a colour M3 does not take, so it is cited for the missing glyph only). The card menu's seven other rows carry no icon (proto `sourceMenu`), so the glyph is the proposal's own. **The panel's own precedent (round 2, R2-3r):** Manage account's "Disconnect and erase everything" (`app.html:1508-1518`) is a destructive menu row with no icon slot; its comment gives the reason ("no symbol in the sprite means 'erase'"), in a one-item menu. **Drawn both ways** (`cmpAn`, `cmpCn`). In A without the glyph, the children keep their empty icon column, the indent that nests them under "Delete".<br>**Danger on the action:** `packages/ui-patterns/src/Dialogs/TextConfirmModal.tsx@86c813ec:234-236` ✓. "Check again" (round 1) only reads, so it is not danger (proto `showConfirmOutcome`).<br>**Panel:** the shared option icon is accent (`extension/components.css:1723` `color: var(--accent-ink);`), and proto overrides it to `color: inherit`. Measured: 20.62:1 light, 15.14:1 dark on the menu; 19.08:1 / 14.32:1 on A's open trigger.<br>**Glyph:** there is no `material-delete` in `extension/app.html`'s sprite or `design/material-icons.svg` at HEAD. Proto adds Material Icons "delete". | **mixed:** the colour **S**; the glyph's presence in an icon-less menu **N** (the proposal's own), drawn beside Supabase's glyph-less row for his choice. Lowered from S. | s02A, s02C, s03A, s04A, s04C, s16a1, s16a2, cmpA, cmpC, cmpS, cmp-AC. In A, M3 is the trigger's icon, because A's children have none. In C, it is each row's icon. Absent by design in cmpAn, cmpCn. |
| M4† | Trigger "Delete", with a chevron; its open state | **Chevron:** ✓ `dropdown-menu.tsx@86c813ec:58` `<ChevronRight className="ml-auto! shrink-0 text-foreground-lighter" size={12} />`. Round 1 (F9): drawn in `--text-subtle`, which is `foreground-lighter` (below, M7). Measured on the open fill: 5.08:1 light, 5.84:1 dark. **Round 2 (R2-2r):** it sits in the row's last column with or without the glyph (proto `.source-delete-trigger .source-delete-chevron { grid-column: -2 }`), as `ml-auto!` pins it; without the glyph it had fallen into the 1fr column, 8 px after the word. One value departure remains: it turns down (`material-expand-more`) while open. Supabase's SubTrigger chevron never turns, because its SubContent opens to the side. The turn belongs to M6. The panel has both glyphs at HEAD (`app.html:2786`, `:2853`).<br>**Open state (round 1, F9):** ✓ `dropdown-menu.tsx@86c813ec:51` `focus:bg-overlay-hover data-[state=open]:bg-overlay-hover`. The open trigger wears the row's hover fill and border (`components.css:1707-1711`; proto `.source-delete-trigger[aria-expanded="true"]`). The fill is 1.08:1 against the menu, the same step as hover. The open state is also carried by the turned chevron, the group under it, and `aria-expanded`.<br>**Label ↓:** "Delete" is his word. The proposal cited `copywriting.mdx@86c813ec:23-27` ✓ ("Be specific about outcomes") and `copy-confirmations.tsx@86c813ec:21-25 vs :47`. ✗ `:21-23` is the Cancel button: the bare "Delete" of the **Bad** example is `:24-26`, against the Good "Delete project" at `:46-48`. The argument that "a trigger performs nothing, so the rule binds only the children" is the proposal's own, not a Supabase clause. | **mixed:** chevron S (one value departure, the turn); open state S; label = his preference. | s02A, s03A, s04A, s17aA1, s16a1, s16a2, cmpA, cmpS, cmpAn, cmp-AC |
| M5† | Destructive choices inside a submenu | Re-counted: of the 34 `DropdownMenuSubContent` / `ContextMenuSubContent` / `MenubarSubContent` blocks in `apps/studio/components`, `packages/ui/src`, `packages/ui-patterns/src` and `apps/design-system/registry`, **0** contain Delete, Remove, Trash, Drop, Truncate, Erase, destructive or danger. This matches study 2.<br>"APG Menu is silent on submenu content" was not re-read (no network).<br>**The extension's own submenu (round 2, R2-1r):** the Data page grid already ships one. `extension/datagrid.js:1214` `_openSubmenu` portals a `.dg-submenu` to `<body>` beside its item; `:1243-1255` ArrowRight on a `.dg-menu-parent` opens it and focuses its first item, ArrowLeft closes it and returns focus; `:1301-1311` `_position` flips it to the other side at the window's edge, then clamps it 8 px inside. `extension/grid.js:701` is "Pin Column" (`menu: pinMenu(field)`), and `extension/grid-theme.css:396-399` cites "Supabase's DropdownMenuSubContent (dropdown-menu.tsx@86c813ec:70)". Guarded by `tests/test_datagrid_dom.py:1229` `test_the_arrow_keys_walk_a_menu_and_open_and_close_its_submenu` and `:1293` `test_a_menu_and_its_submenu_at_the_right_edge_stay_on_screen`. The card's own "Open the data table" (`app.js:6597`) opens that page (`:6874` `data.html?source=`). Its submenu holds no destructive item either. Drawn: `sheets/grid-submenu-*.png`.<br>**[I] for stage 5:** proto places the group as `div role="menu"` directly inside the card's `role="menu"`. WAI-ARIA 1.2 lists a menu's owned elements as group, menuitem* and separator, so this nesting must be checked. | **N.** His preference (Q1: A). A mandate row is needed if he confirms from the pictures. | s03A, s04A, s15A, s17aA2, s16a1, s16a2, cmpA, cmpS, cmp-AC |
| M6† | Group expands in place under the trigger, not beside the menu | **Departs from** `SubContent`, `dropdown-menu.tsx@86c813ec:63-76`. ✓ `:70` `min-w-32` (128 px). "Side placement" is not in that file: it holds only `data-[side=…]` animation classes, and the placement is Radix's default. Radix's placement and collision code is not in the sparse checkout and is not on disk. It was not read.<br>**The rail is on the RIGHT (round 1, F2 ✗):** `app.css:28` `grid-template-columns: minmax(0, 1fr) var(--panel-rail-width)`, `:1335-1336` `nav.side-rail { grid-column: 2;`, and `app.html:2` `dir="ltr"`. The round-0 sheet said the LEFT room "is an over-estimate because the rail is not subtracted". That was wrong: the rail is inside the right-hand room.<br>**Measured room** (cmpA, every theme): right of the menu 116 / 124 / 124 px to the viewport at 320 / 400 / 480, of which the rail takes 52 / 56 / 56, so **64 / 68 / 68 px to the rail**. Left of the menu 12 / 84 / 164 px to the viewport, and −17 / 51 / 131 px inside the list `#datasets`, which already cuts the menu 17 px at 320.<br>**Supabase's placement, drawn (`cmpS`):** a box at its 128 px floor, portaled as Radix does. At 480 it flips LEFT and fits (x 37–165, inside the list). At 320 and 400 neither side has 128 px, so it is shifted inside the viewport: x 192–320 and 272–400. That puts it over the parent menu by 12 / 4 px and over the **rail** by 52 / 56 px. At its natural width, 294 px, it fits on no side at any width. [I] Flip-then-shift is the placement the review described. floating-ui's default may instead keep it on the best side and overflow the viewport. Neither was read.<br>**Width:** card menu cap `app.css:613` `max-width: 12rem` ✓; card 184 px at 320 per the comment at `:607-611` ✓.<br>**Reflow:** gap row `DESIGN-SYSTEM-SOURCES.md:223` "The panel below 480px \| WCAG 2.2 SC 1.4.10; the Chrome `sidePanel` API \| #1070" ✓.<br>**The extension already places a submenu beside its menu (round 2, R2-1r):** the grid's "Pin Column" (M5; `grid-submenu`), which flips to the menu's left at the window's right edge (measured: menu x 1048–1272, submenu x 825–1049, at 1280 px). That is a full-tab page with the room this panel lacks (table below); A's in-place group would be the extension's second submenu and its first that opens in place.<br>**Keys (round 1, F12; round 2, R2-1r):** the group adds no arrow keys. That is not the extension's only submenu key model: the grid's opens on ArrowRight and closes on ArrowLeft. See §3's keyboard row. | **G** (`:223`), plus a **departure from the atom's placement**, now drawn beside Supabase's own in `cmpS` | s03A, s04A, s17aA1, s17aA2, s16a1, s16a2, cmpA, cmpS, cmpAn, cmp-AC. In A, M6 points at the turned chevron, or at the focused first choice (s17aA2). In cmpS, it points at Supabase's box. |
| M7 | A second line under each choice, stating its consequence | ✓ `PauseFailedState.tsx@86c813ec:138-146`: `<p>Delete project</p>` over `:143` `<p className="text-foreground-lighter">Project cannot be restored once it is deleted</p>`. Panel `.split-button-option-copy` at `components.css:1726-1727` ✓.<br>**Colour (round 1, F9):** `foreground-lighter` is `var(--tertiary-foreground)` (`compat.css@86c813ec:17`), which the panel holds as `--text-subtle` (`tokens.css:134`, dark `:526`). Proto now paints the line in that token: #696969 on #ffffff, 5.49:1 light; #989a99 on #181a19, 6.18:1 dark.<br>**Width note for stage 5:** Studio's menu is `className="w-72"` (288 px, `PauseFailedState.tsx@86c813ec:124`), and the card menu is 192 px. So, measured at every width, "Erase collected data" takes 3 lines (1+2, 66 px) and "Delete source and data" takes 5 (2+3, 98 px). The proposal drew two lines.<br>**Where the rules live (round 2, R2-3r): page-local, recorded.** F9 asked for the separator (`.source-delete-separator`) and the description (`.source-delete-consequence`) as split-button atoms in `components.css`, reconciled with the existing label convention. They stay in `app.css`, for two reasons. (1) Each has one caller, the Data card's delete group, and CLAUDE.md asks for "no helper with one caller". (2) The convention they would join is `<strong>Label</strong> description` (`app.html:239-240`, `:247-248`, `:1515-1517`; `data.html:166-167`, `:176-177`; styled by `components.css:1727`), and `<strong>` draws the label bolder than plain text, while the card menu's seven other rows are bare text (proto `sourceMenu`): the two choices would be the menu's only bold rows. Manage account's description (`app.html:1517`) is the second place this knowledge lives; if the build rewrites that row to a description atom, both move into `components.css` together, by `tools/sync_design_assets.py` from `design/components.css`. | **S** (one width note) | s02C, s03A, s04A, s04C, s15A@480, s15C@480, s16a1, s16a2, cmpA, cmpC, cmpS, cmpAn, cmpCn, cmp-AC |
| M8 | Choice labels "Erase collected data", "Delete source and data" | ✓ `copywriting.mdx@86c813ec:23-27`.<br>✗ the proposal cited `app.html:928-929` as the editor's "Erase", but that is "Stop tracking". The editor's verb is `app.html:931` "Erase its collected data" and `:935` button "Erase data".<br>**His ruling, quoted in full (round 1, F4 ✗):** `app.html:911-913`: "TWO actions, never one. The owner's ruling: stopping a source and erasing its data are different things with different outcomes, so neither can be mistaken for the other. Each says what it keeps." `scrapex/webui/app.py:2716-2724` (`api_remove_source`) repeats it: "stopping a source and erasing its data are two separate actions with two clear outcomes". The original record is `docs/archive/RULINGS.md:349`, SR-11 (Owner 2026-07-28, `412785b`): "**Delete is two actions, never one.** *Stop tracking* keeps every row ever collected; *Erase collected data* keeps the registration. Both confirmed by typing, not by an OK."<br>The round-0 sheet ticked this ruling ✓ as support, with the middle cut out. **It does not support "Delete source and data"**: that choice stops, erases and removes in one press (proto `confirmSourceDeletion`; PR B's `steps{paused, erased, …, removed_from_list}`). The proposal's reason is §0 fact 2: on the Data tab the card vanishes after either action, so "erase, then remove" cannot be two presses there. #1669's combined action would **supersede SR-11**, and that is **his decision, Q9 (§6)**. "Erase collected data" alone is the second of his two actions and agrees with the ruling, typed confirmation included.<br>**If he confirms Q9, the build rewrites:** `extension/app.html:911-913`, `scrapex/webui/app.py:2716-2724` and `:2735` (the `/wipe` docstring, "The second of the owner's two actions"), and `extension/tests/diagnostic-app-nomodule.html:768` (a copy of the app.html comment). | **S** for the wording. "Delete source and data" **contradicts his recorded ruling (Q9)**. | s02C, s03A, s04A, s04C, s15A, s15C, s17aC, s16a1, s16a2, cmpA, cmpC, cmpS, cmpAn, cmpCn, cmp-AC |
| M9 | Hidden, not disabled, where the route 404s or the engine lacks the capability | ✓ CLAUDE.md: "if the route 404s, do not draw the control".<br>✓ `app.js:6802-6810` "NO LIVE ACTION, NO TRIGGER" (the proposal said `6801-6809`, off by one).<br>✓ `app.js:7050-7051` `return !capabilityRefusal("schedule_active_switch");`.<br>✓ the kind filter, `app.js:6654-6658` (`MANIFEST_ONLY` at `:6568`).<br>Contrary Studio precedent, for permission rather than a missing route: `PauseFailedState.tsx@86c813ec:125-134` disables the item with a tooltip ✓. | **rule (repo)** | s04A, s04C (no capability), s05a (dataset), s05b (directory), s14 (engine down) |
| D1 | Typed confirmation for both destructive choices | **Pattern:** ✓ `apps/design-system/content/docs/fragments/text-confirm-dialog.mdx@86c813ec:9` "Use Text Confirm Dialog for irreversible operations such as deleting buckets, projects…".<br>✓ `TextConfirmModal.tsx@86c813ec:183-205`: the label "Type {confirmString} to confirm."<br>✓ `:243` `disabled={!isFormValid \|\| loading}`; `:234-236` danger.<br>**Trim (round 1, F7):** ✓ `TextConfirmModal.tsx@86c813ec:94-101` trims both sides (`val.trim()` against `z.literal(confirmString.trim())`). Proto `typedMatches` now does the same and stays case-sensitive: "MADAR " enables the action (s06e4), and "madar" does not (s06e2). Supabase's mismatch message (`:86`, shown by `FormMessage` at `:215`) appears only after a submit. A disabled submit button blocks Enter's implicit submission (`verify/F7/implicit.py`), so on a mismatch Supabase shows nothing, and neither does the mock.<br>**Conflict (recorded per `DESIGN-SYSTEM-SOURCES.md:205` ✓):** ✓ `apps/studio/components/interfaces/Storage/EmptyBucketModal.tsx@86c813ec:56-79` empties a bucket without typing, even though its contents "cannot be recovered" (`:64-65`). Our Erase *is* recoverable, from the pre-wipe backup. By the docs' own scope ("irreversible"), the case for typing is weaker on Erase than on Delete. His SR-11 (M8) asks for typing on both.<br>**Field border:** `--line`, 1.21:1 light, 1.09–1.12:1 dark (the panel's input style, unchanged). | **S**, with the conflict recorded | s06e1, s06e2, s06e3, s06e4, s06d1, s06d2, s06d3, s07a, s07b, s08e, s08d, s08eS, s08dS, s17b, s16b1, s16b2, s19*, cmpFull |
| D2 | What is typed is the source key, not "ERASE" | ✓ `apps/studio/components/interfaces/Storage/DeleteBucketModal.tsx@86c813ec:84-85` `confirmPlaceholder="Type bucket name"`, `confirmString={bucket.id}`.<br>✓ `apps/studio/components/interfaces/Settings/General/DeleteProjectPanel/DeleteProjectModal.tsx@86c813ec:143-144` (the project name).<br>It replaces ✓ `app.js:2493-2499` `window.prompt(… "Type ERASE to confirm:")`. The mock does **not** touch the source editor: `wipeSourceData` is unchanged in proto, so the editor's prompt is not drawn. | **S** | s06e1, s06e2, s06e3, s06e4, s06d1, s06d2, s06d3, s07a, s07b, s16b1, s16b2, s19*, cmpFull |
| D3 | The dialog shell: `#confirm-veil`, plus label, field and inline status | ✓ `app.html:2663-2667` maps it to "Supabase's ConfirmationModal (variant="destructive"…)", with the shell at `:2672-2683` (`role="alertdialog"`).<br>It is extended per ✓ `TextConfirmModal.tsx@86c813ec:144-215` (the label and input sit inside the form).<br>Existing callers are unchanged: ✓ `app.js:6084` (Cancel job) and `:7130`. The Tab trap they share now scrolls to the focused control (A3-1), which can only bring a control into view.<br>Note: TextConfirmModal shows **no Cancel by default** (`blockDeleteButton = true`, `:84`). Cancel is the documented opt-in: `text-confirm-dialog.mdx@86c813ec:63-65`, and registry `text-confirm-dialog-with-cancel-button.tsx@86c813ec:36` `blockDeleteButton={false}` ✓.<br>Tension for stage 5: `modality.mdx@86c813ec:26` "Simple: No layered elements like subtitles or admonitions unless necessary". Ours has a named line, two paragraphs and the field. | **S** | s06e1, s06e2, s06e3, s06e4, s06d1, s06d2, s06d3, s07a, s07b, s16b1, s16b2, s19*, cmpFull |
| D4 | The title is a question naming the action, and it repeats the entry point | ✓ `copywriting.mdx@86c813ec:195-201` ("Delete this project? This action cannot be undone…").<br>✓ `apps/design-system/registry/default/example/copy-confirmations.tsx@86c813ec:35-47` ("Delete this project?" … "Delete project").<br>✓ `apps/design-system/content/docs/ui-patterns/modality.mdx@86c813ec:25` "Reiterative: Dialog header and confirmation button text and should match the action and flow on from the entry point." | **S** | as D3 |
| D5 | Body: consequences, active voice, real counts, singular at 1 | ✓ `copywriting.mdx@86c813ec:195-209` (consequences at `:195-202`, "Use active voice" at `:204-209`, Bad: "All data will be removed if this project is deleted").<br>**✗ round 0 (S10):** the backup sentence was "A backup of the whole database is taken first.", an agentless passive, so the ✓ on active voice was false. **Round 1:** "ScrapeX backs up the whole database first. Restoring that backup from the Database page also undoes every change made after it." The panel's outcome sentences are active too (§4).<br>The counts come from the card's own row (proto `datasetSources`). At 1 it reads "1 product and 1 row" (s07a). | **S** | as D3 |
| D6 | The backup sentence | ✓ `DeleteProjectModal.tsx@86c813ec:160-162`: the "Back up your database with the Supabase CLI" section.<br>✓ `VectorBucketDetails/index.tsx@86c813ec:302-305` "This will also delete any data in your bucket. Make sure you have a backup if you want to keep your data."<br>Ours states an automatic backup: ✓ `scrapex/storage.py:1789` `backup = backup_now(conn, db_path, tag=f"pre-wipe-{source_key}")`.<br>**↓ The restore clause** ("Restoring that backup from the Database page also undoes every change made after it") has no Supabase precedent. It is the proposal's own consequence statement, under `copywriting.mdx:195-201`. The restore it names exists: `app.js:7900` `post("/api/storage/restore", …)`, and the backup is listed as "Tagged pre-wipe-KEY" (`app.js:7608`). | **S** for the backup mention; the restore clause is the proposal's own | as D3 |
| D7 | `Cancel`, plus an action button that names the outcome | ✓ `copywriting.mdx@86c813ec:31-36` (Secondary: "Cancel"; "Match button text to the action").<br>✓ `EmptyBucketModal.tsx@86c813ec:73-78` (Cancel / "Empty bucket").<br>Cancel is TextConfirmModal's opt-in (D3).<br>**Round 1 (S1, H2):** once a press has gone unanswered, the secondary button cancels nothing, so it reads **Close**. The action reads **Check again** (a read, not danger). It reads the destructive label again only when a check shows the data unchanged, or (round 2, R2-6s) erased and still listed; focus then goes to Close (R2-A3). **Round 2 (R2-2s):** after a 500 `delete_incomplete` the secondary button reads **Close** too: the press changed things, so it cancels nothing (s11, s11b).<br>Today's "Cancel job" question is `app.js:6084-6090` (keep "Keep job", go "Cancel job"), and `:6101-6102` explains why Cancel was ambiguous there ✓. | **S** | s06e1–s06e4, s06d1–s06d3, s07a, s07b, s08e, s08d, s08eS, s08dS, s10a, s10b, s10c, s11, s12, s12c, s12d, s12e, s13, s16b1, s16b2, s19*, cmpFull |
| D8 | Working label; Cancel, field and Escape disabled while working | **Label:** ✓ `copywriting.mdx@86c813ec:188-190` ("Delete project" → "Deleting project...").<br>**Cancel and the action:** `TextConfirmModal.tsx@86c813ec:217-247` disables Cancel (`:225` `disabled={loading}`) and the action (`:242-243`) ✓.<br>**Escape:** `onOpenChange` calls `onCancel` with no loading guard (`:138-142`). The guard exists in Studio: ✓ `DeleteProjectModal.tsx@86c813ec:147-149` `if (!isSubmitting) onClose()`.<br>**The field (round 1, F8):** TextConfirmModal leaves it **enabled** (`:207-212`, no `disabled`). The proposal disables it (§2 "Cancel and the field are disabled"), so that part is the proposal's own. It is now **drawn beside Supabase's version** (`s08eS`, `s08dS`; §3), for his choice.<br>Focus stays on the action through `aria-disabled`, the press-in-flight pattern at `components.css:449-455` ✓ (#1542).<br>The dimmed label is below 4.5:1 (2.2:1 light, 3.07:1 dark), exempt as an inactive control.<br>**How long it stands (round 2, R2-1s):** the press backs up the whole database before it deletes anything (`storage.py:1789`, inside `write_lock`, `app.py:2754`). On his 2,148,061,184-byte warehouse that is about **17 s** at the 126 MB/s copy rate his machine measured (`startup.js:52`) and up to about **90 s** cold (`startup.js:129-131`). Measured here: 4.8 s for a 2.15 GB warehouse, 4.4 s (92%) of it the backup (`verify/R2-1/wipe_time_2048.json`), on a disk about 3.9 times faster than his. With today's 5,000 ms deadline every press on his warehouse becomes s12; under PR A item 3 (600,000 ms) s08 stands 17–90 s with the rail veiled and nothing that closes. **The label stays** "Erasing collected data…": `copywriting.mdx@86c813ec:186-191` ("Match the action verb") asks for it, and the single POST reports no progress that could switch it to "Backing up…".<br>**The alternative, drawn for his choice (round 2):** Close stays live during the press (`s08eC`): Close, Escape or the veil leaves the press running, the line under the list says "…has not answered yet. Its answer will show here.", and the engine's answer replaces it. It departs from `TextConfirmModal.tsx@86c813ec:225` (`disabled={loading}`). | **S** for 3 of 4 parts (label, Cancel, Escape). Disabling the field is the proposal's own, drawn beside TextConfirmModal's. Close during the press is a departure, drawn beside it. | s08e, s08d, s08eS, s08dS, s08eC |
| D9 | A failure shown inside the dialog, below the actions | **Round 1 (F8) ↑ to S:** Supabase's documentation, which ranks first (`DESIGN-SYSTEM-SOURCES.md:194`), prescribes the inline failure:<br>✓ `apps/design-system/content/docs/ui-patterns/forms.mdx@86c813ec:60` "Show submission failures inline near the form actions when the user needs to retry or change something. Reserve toasts for non-blocking feedback or completed operations whose originating surface is no longer visible."<br>✓ `apps/design-system/content/docs/components/sonner.mdx@86c813ec:66-70` "Do not use a toast as the only feedback for: … A failed submission that leaves the form or interstitial visible. Show a `role="alert"` message in destructive text near the actions."<br>✓ `apps/design-system/content/docs/ui-patterns/connect-interstitials.mdx@86c813ec:214-216` "Show a submission or action failure as simple destructive text below the actions."<br>**Conflict, recorded per `:205`:** Studio reports a failed delete as a toast and leaves the modal open (`DeleteVectorBucketModal.tsx@86c813ec:74-77` `toast.error(…)`; `onSuccess()` only at `:36-46`). Studio ranks 4th (`:197`) and the docs win. No toast is drawn.<br>**Placement corrected:** the failure line now sits **below** `.modal-actions` (proto `app.html`), as `connect-interstitials.mdx:214-216` says. Round 0 had it above.<br>**Role (round 2, R2-6r/R2-A4) ✓:** `sonner.mdx@86c813ec:69-70` asks a `role="alert"` message for a failed submission that leaves the form visible, and that is now the value: `#confirm-alert role="alert"`, written fresh on every outcome, with the field's `aria-describedby` on it. The working label has its own region, `#confirm-status role=status aria-live=polite`, always visually hidden (`setConfirmBusy`). The same split is in the implementations: `packages/ui/src/components/shadcn/ui/field.tsx@86c813ec:209` (FieldError) is `role="alert"`, and so is the panel's own job refusal (`app.js:8320` `role="alert" data-part="refusal"`).<br>**Wording:** the engine's sentence is shown verbatim; a partial failure is named (`DeleteBucketModal.tsx@86c813ec:63-66`, also a toast there). The retry inside the process is ✓ `docs/ENGINEERING-SOURCES.md:97` (Process Manager). Round 1: Try again follows only a 500 `delete_incomplete`, an answer. After no answer, the button reads Check again (H2). A check whose own read fails says so and is never "refused" (round 2, R2-5r/R2-7s, s12h). The hidden working-label region is under gap row `:217`. | **S** (docs); **engineering source** for the retry | s10a, s10b, s10c, s11, s12, s12c, s12d, s12e, s12E, s12dE, s12eE, s12h, s12k, s12r, s12g, s13, s19r1, s19r2 |
| D10 | Focus: opens on the field; Tab cycles field → Cancel → action; Cancel returns to the card's ⋮; success moves focus to `#datasets-msg` (`tabindex=-1`) because the card is gone | `askToConfirm` cites APG: ✓ `app.js:6103-6104` "the alertdialog pattern (WAI-ARIA APG)".<br>Today the shell opens on the choice that changes nothing (`app.js:6102`, `app.html:2666-2667`). The typed variant opens on the field instead, which changes that ruling for this one dialog.<br>**Round 1 (A3-1):** every focus inside the dialog goes through proto `focusInConfirm`, which scrolls the card only as far as it takes to show the control (`block: "nearest"`), with `scroll-margin-block: var(--sp-3)` so the ring shows. At HEAD, `app.js:6123` and `:6155` focus with `preventScroll`. Measured in the s19 states (§3).<br>**After Close following no answer (S1):** focus goes back to the card's ⋮, found again by key after the list is reloaded (s12f).<br>**Round 2:** a check that hands the destructive press back puts focus on **Close**, the choice that changes nothing (R2-A3; s12c–s12e, s12dE, s12eE). A question re-opened in Check mode opens on **Check again**, a read (s12g). Success moves focus to the line only after the list has been read again (R2-9s). After Close on a partial delete, focus goes to the card's ⋮ or, the card being gone, to the line (s11b). A redraw held behind a card menu puts focus back, by card key, on whatever held it when the menu closed (R2-A2, s16a4).<br>Gap row `:218` names only Menu Button, Listbox and Tabs ✓, so it must be widened to name APG Dialog (Modal). The APG Dialog text was not re-read here.<br>**Focus ring:** `--focus` #98e3c0, measured at 1.49:1 light. That is his ruling R-85, recorded at the value (`tokens.css:188-197`). Dark #2f7a57 measures 3.26–3.37:1. | **G** once `:218` is widened by the build PR; N until then | s06e1–s06e4, s06d1–s06d3, s07a, s07b, s08e, s08d, s08eS, s08dS, s08eC, s17b, s09a, s09c, s09d, s09e, s09w, s12b, s12bE, s12dE, s12eE, s12g, s12g2, s12k, s12z, s11b, s13b, s16a4, s17c, s16b1, s16b2, s19*, s21*, cmpFull |
| R1 | The result line in `#datasets-msg` | ✓ `app.html:601-604`: `role="status" aria-live="polite"`, outside `#datasets` so the reload does not erase it. Proto adds `tabindex="-1"`.<br>Gap row ✓ `:217` "Status messages … WCAG 2.2 SC 4.1.3; WAI-ARIA 1.2 `status`…" (#1066).<br>Round 1 adds three of its lines: an engine without PR A shows its own `detail` (s09c, H1); a check that finds the press done (s12b, H2); closing after no answer (s12f, S1).<br>**Round 2:** the line and the list share the room below the heading (R2-A1, `.dataset-body`): the list keeps at least half, a longer line scrolls inside itself. It is written, and focused, only after the list has been read again (R2-9s, s09w). New lines: nothing left to erase (s12z, R2-5s), the engine's sentence after Close on a partial delete (s11b, R2-2s), and Close during the press (s08eC2, the alternative).<br>[I] for stage 5: moving focus into a live region can be announced twice. | **G** | s09a, s09b, s09c, s09d, s09e, s09f, s12b, s12bE, s12f, s12g2, s12z, s11b, s13b, s17c, s21*, s08eC2, s08eC3 |
| A1 | The Arabic name and the domain (on the card and in the dialog's named line) | ✓ `app.js:1576-1586` (`sourceIdentity`): Arabic `dir="auto"` at `:1577`, domain `dir="ltr"` at `:1579`, key in `<code>` at `:1586`. Proto `deletionNamed` repeats it.<br>Gap row ✓ `:213` (bidi; #1073). | **G** | s01a, s01b, s06e1–s06e4, s06d1–s06d3, s07a, s07b, s16b1, s16b2, s19*, cmpFull |
| A2 | Row touch targets, the trigger included | Gap row ✓ `:219` "Touch-target size outside action cells \| WCAG 2.2 SC 2.5.8 \| #1051".<br>**Measured:** trigger 182×38, choices 182×66 and 182×98. No target under 24 px in any shot (`summarise.py`). | **G** | s02C, s03A, s04A, s04C, s15A, s15C, s16a1, s16a2, cmpA, cmpC, cmpAn, cmpCn, cmp-AC |
| A3 | The expanded menu over the next card | Gap row ✓ `:221` "Order among overlays on one layer \| CSS 2.2 Appendix E; the HTML `dialog` top layer \| #410".<br>**✗** the lift is not at `app.css:597-599`, which is comment. It is ✓ `:601-603` `z-index: var(--z-overlay);`. | **G** | s02A, s02C, s03A, s04A, s04C, s15A0, s15A, s15C0, s15C, s16a1, s16a2, cmpA, cmpC, cmpS, cmpAn, cmpCn, cmp-AC |
| E1 | The steps are composed in the engine, not in the panel | ✓ `docs/ENGINEERING-SOURCES.md:97`; CLAUDE.md's single-writer rule.<br>Studio composes in the client: ✓ `DeleteVectorBucketModal.tsx@86c813ec:61-73`. | **engineering source** | none (engine side; no marker) |
| E2 | Contents deleted before their container | ✓ `DeleteVectorBucketModal.tsx@86c813ec:63-73` ("delete all indexes from the bucket first" at `:63`, then `deleteBucket` at `:73`) | **S** | none (engine side) |

**Totals (25 rows):**
- **S: 14.** M1, M2, M7, M8 (wording; Q9 open), D1, D2, D3, D4, D5, D6, D7, D8 (3 of 4 parts), D9, E2.
- **Mixed: 2.** M3 (colour S, glyph N), M4 (chevron and open state S, label his word).
- **G: 6.** M6, D10, R1, A1, A2, A3. D10's G depends on widening `:218`.
- **N: 1.** M5 (his preference). Two more parts are N inside mixed or S rows: M3's glyph and D8's disabled field. Each is drawn beside Supabase's version.
- **Other: 2.** M9 (rule, repo), E1 (engineering source).

**Compared with round 0:**
- D9 rises from N to S.
- M3 falls from S to mixed.
- M8 now records a conflict with his ruling (Q9).
- D5's ✓ was corrected.

**Option C** carries none of the † rows. Under C, M3/M7/M8/A2 sit on top-level rows, and C still carries M3's glyph (N) unless he picks `cmpCn`.

---

## 2. Citations that do not say what was claimed

**Tally for the proposal's §3 table: 73 citations.**
- **70** were opened at the pin or in the worktree, and their lines read.
- **3** are W3C pages that were not re-read, because there is no network here: APG Menu "silent on submenu content" (M5), the APG Menu keys (M6) and APG Dialog (D10).
- **10 do not say what is claimed** (items 1–10 below), and 6 were re-located.

**The proposal's errors (round 0):**
1. **M1** `extension/components.css:1666` is `padding: var(--sp-1);`. The menu border is `:1668`, and this is the same at `6b6927d`.
2. **M1** "the panel paints border-overlay as `--line-strong`": `tokens.css:111-121` transcribes `--line-strong` from Supabase's **`--border-stronger`**. `border-overlay` (`compat.css@86c813ec:45-47`) is a different, lighter alpha.
3. **M3** `VectorBucketDetails/index.tsx@86c813ec:277` is `text-foreground-lighter`, not the text colour.
4. **M3** study 2's "33 of 39 plain" was not reproduced. The re-count is 43 of 49 items and 37 of 47 icons.
5. **M4** `copy-confirmations.tsx@86c813ec:21-25` is the Cancel button. The Bad "Delete" is `:24-26`. Also, M4's class S rested on the proposal's own argument.
6. **M6** `dropdown-menu.tsx@86c813ec:63-76` does not set side placement. That is Radix's default, which was not read.
7. **M8** `app.html:928-929` is "Stop tracking". Erase is `:931` and `:935`.
8. **D8** `TextConfirmModal.tsx@86c813ec:217-247` was cited for "field and Escape disabled". It disables neither (`:207-212`, `:138-142`).
9. **D9** `TextConfirmModal.tsx@86c813ec:215` is the field's validation message, not an inline press failure.
10. **A3** `app.css:597-599` is comment. The rule is `:601-603`.

**This sheet's own round-0 errors, found by the review and corrected in round 1:**

11. **M6 (F2)** "To the left edge it is 12 / 84 / 164 px, an over-estimate because the rail is not subtracted". The rail is on the right (`app.css:28`, `:1335-1336`). The sheet also said M6 was "shown side by side in `cmp-AC`", which held no Supabase placement.
12. **M8 (F4)** quoted `app.html:911-913` as "TWO actions, never one … Each says what it keeps" ✓. The cut clause names the two actions, stop and erase, and it rules out the one-step delete the row cited it for.
13. **M3 (F5)** classed the glyph's presence S, on evidence that was only about its colour.
14. **D9 (F8)** classed N "against Studio's toast". Supabase's docs (`forms.mdx:60`, `sonner.mdx:66-70`, `connect-interstitials.mdx:214-216`) prescribe the inline failure and outrank Studio.
15. **D5 (S10)** ✓ "active voice" while the backup sentence in that body was passive.
16. **M6 (F12)** "The panel's menu has no arrow-key movement between rows today". That holds for the card menu only. The Jobs row menu ships the APG Menu Button keys (`app.js:8474`, `:8520-8531`; `tests/test_panel_dom.py` `test_the_rows_menu_follows_the_menu_button_pattern`).
17. **M7 (F9)** cited `PauseFailedState.tsx@86c813ec:142` for the `text-foreground-lighter` description. That class is at `:143`.

**This sheet's own round-1 errors, found by the round-2 review and corrected:**

18. **§3 keyboard row (R2-1r)** "Which model every menu follows is #1058's decision, so A does not start a third." The extension already ships a submenu with its own keys (the grid's, ArrowRight/ArrowLeft) that the row never named, so under A there are two submenu models, not one.
19. **F9 row (R2-3r)** listed F9 as fixed while its third part (the atoms) was not done.
20. **D9 (R2-6r)** classed S on `sonner.mdx`'s clause while keeping the `role` that clause departs from, and handed the choice to him.

**Re-located (the code moved between heads, the citation was right at `6b6927d`):**

| Proposal (at `6b6927d`) | Here (at `0951118`) | What |
|---|---|---|
| `app.py:714` | `app.py:701-707` | `database_busy` |
| `app.py:2764-2765` | `:2743-2744` | `/wipe` 404 |
| `app.py:2746-2747` | `:2725-2726` | DELETE 404 |
| `app.js:4281-4290` | `:4285`, `:4291` | Engine build |
| `app.js:6098-6103` | `:6084-6090` and `:6101-6102` | Cancel job |
| `VectorBucketDetails/index.tsx:301-305` | `:302-305` | the backup advice |

**Verified and correct as cited:**
- Supabase:
  - `dropdown-menu.tsx:51`, `:58`, `:70`, `:87`, `:173-183`
  - `EntityListItem.tsx:421`, `:421-432`, `:430`
  - `AccountConnections.tsx:129-136`
  - `VectorBucketDetails/index.tsx:267-279`
  - `color-usage.mdx:10`
  - `copywriting.mdx:23-27`, `:31-36`, `:188-190`, `:195-201`, `:199-208`, `:204-209`
  - `copy-confirmations.tsx:35-47`
  - `modality.mdx:25`
  - `text-confirm-dialog.mdx:9`
  - `forms.mdx:60`, `sonner.mdx:63-70`, `connect-interstitials.mdx:212-223` (round 1)
  - `TextConfirmModal.tsx:94-101`, `:144-215`, `:183-205`, `:207-212`, `:227-247`
  - `EmptyBucketModal.tsx:56-79`, `:73-78`
  - `DeleteBucketModal.tsx:63-66`, `:84-85`
  - `DeleteProjectModal.tsx:147-149`, `:160-162`
  - `DeleteVectorBucketModal.tsx:36-46`, `:60-72`, `:74-77`
  - `PauseFailedState.tsx:125-134`, `:138-146`, `:143`
  - `compat.css:16-17`
  - the 0 of 34 submenus
- Repo:
  - `app.css:28`, `:606-611`, `:613`, `:1335-1336`; `app.html:2`
  - `components.css:449-455`, `:1707-1711`, `:1726-1727`
  - `tokens.css:133-134`, `:525-526`
  - `app.html:598-604`, `:911-913`, `:2663-2683`, `:2670` (`#toast`)
  - the sprite has no delete glyph
  - `app.js:1576-1586`, `:2493-2499`, `:5995-5998`, `:6084`, `:6100-6104`, `:6123`, `:6139`, `:6155`, `:6198`, `:6200`, `:6207`, `:6265-6280`, `:6400`, `:6525`, `:6654-6658`, `:7050-7051`, `:7130`, `:7601-7608`, `:7974-7977`, `:8079-8081`, `:8474`, `:8517`, `:8520-8531`
  - `split-button.js:57-62`, `:70-74`
  - `storage.py:1137-1153`, `:1140-1145`, `:1709`, `:1789`, `:1807-1822`, `:1832-1837`
  - `scrapex/webui/app.py:2716-2724`, `:2735`, `:2754-2763`
  - `startup.js:13`, `:39-55`, `:59-64`, `:65`, `:164-165`
  - `version.py:206-215`, `:375`
  - `extension/manifest.json:6`
  - `tests/test_version.py:86-99`
  - `docs/archive/RULINGS.md:349`; `extension/tests/diagnostic-app-nomodule.html:768`
  - `ENGINEERING-SOURCES.md:97`
  - `DESIGN-SYSTEM-SOURCES.md:192-197`, `:205`, `:213`, `:217`, `:218`, `:219`, `:221`, `:223`
  - `sources_admin.py:43-53`
  - `retention.py:115-119` (no production caller: `git grep` finds only the definitions)

---

## 3. (a) Each departure, side by side with Supabase's version or the alternative

He chose A (a submenu). The skill requires each departure to be shown beside Supabase's answer or the alternative, as whole-panel images at the three widths in both themes. **These are those images.** Every one shows 320, 400 and 480 px, rail included.

| Departure | What the mock does | Supabase / the alternative | Images (light and dark) |
|---|---|---|---|
| **M5**: destructive choices in a submenu (A) | "Delete ›" holds both choices | 0 of 34 submenus at the pin hold a destructive item. Studio puts Delete as a plain last row (M2), which is C. | `sheets/cmp-AC-{light,dark}.png` (A's row above C's, with the measurements table).<br>Per option: `cmpA`, `cmpC`. Collapsed A beside C: `s02A` / `s02C`. Engine without `source_delete`: `s04A` / `s04C`. Full text: `cmpFull`. |
| **M6**: expands in place, not beside the menu (A) | The group opens under the trigger, inside the same 192 px box; the chevron turns down | `SubContent` opens beside the menu, at least 128 px wide (`dropdown-menu.tsx@86c813ec:70`). **Drawn**: at 480 it flips left and fits; at 320 and 400 neither side has room, so it is shifted over the parent menu and onto the rail (table below). At its natural 294 px it fits nowhere. **The extension already does it Supabase's way (round 2, R2-1r):** the Data page grid's "Pin Column" opens beside its menu and flips at the edge (`datagrid.js:1214`, `:1301-1311`) — on a full-tab page, where the room exists. | `sheets/cmpS-{light,dark}.png`: A's in-place group (top) above Supabase's box (bottom), with the room table.<br>`sheets/grid-submenu-{light,dark}.png`: the grid's submenu as it ships.<br>Short panel: `s15A` / `s15C` (320 px high, each with its step 1). Keyboard: `s17aA1`, `s17aA2` against `s17aC`. |
| **M3**: a trash glyph in a menu whose other rows have none (A and C) | The trash on "Delete" (A) or on both rows (C) | Supabase's icon-less menus draw the destructive row with no glyph (5 at the pin; 0 lone trash glyphs). **Measured cost of the glyph:** in C the icon column takes the width "Delete source and data" needs, so without it that row is 3 lines (66 px) instead of 5 (98 px), and C's menu is 407 px instead of 439. In A only the trigger loses it (475 px against 479), because the children keep their indent. | `sheets/cmpAn-{light,dark}.png` (A with, above A without); `sheets/cmpCn-{light,dark}.png` (C with, above C without) |
| **D8**: the field disabled while the press runs | Field, Cancel and the action disabled | TextConfirmModal disables Cancel and the action and leaves the field enabled (`TextConfirmModal.tsx@86c813ec:207-212`) | `sheets/s08eS-{light,dark}.png` (Erase: the proposal above, Supabase's below); `sheets/s08dS-{light,dark}.png` (Delete) |
| **D8, round 2 (R2-1s)**: nothing closes the dialog while the press runs — 17–90 s on his warehouse | The proposal (as TextConfirmModal): Cancel, Escape and the veil disabled until the engine answers | **The alternative:** Close stays live during the press; it takes s12f's path, and the answer lands under the list when the POST returns. It departs from `TextConfirmModal.tsx@86c813ec:225` `disabled={loading}`. | `sheets/s08eC-{light,dark}.png`: the proposal (row 1), Close live (row 2), Close pressed (row 3), the answer landing (row 4) |
| **Keys: A's group (F12)**, and **D10**'s dialog focus: widen gap row `:218` | **Round 1:** the group adds **no arrow keys**. Enter or Space on "Delete" opens it and focuses the first choice; Tab moves through the choices like every other row; Escape closes the group and returns to "Delete"; the next Escape closes the menu (`round1/probe/probe_round1.json`, F12). That is the card menu's model today (`split-button.js:57-62`, Escape only; Tab moves), plus the one nesting step. | **Collisions, named:** #1058 owns the menu keyboard model (`DESIGN-SYSTEM-SOURCES.md:218`; proposal §0). The extension ships **three** menu keyboard models today: (1) the card menu's (`split-button.js:57-62`: Escape only, Tab moves); (2) the Jobs row menu's APG Menu Button keys — ArrowDown, ArrowUp, Home, End, Escape and Tab (`app.js:8474`, `:8520-8531`, #1542), guarded by `tests/test_panel_dom.py` `test_the_rows_menu_follows_the_menu_button_pattern`; (3) **the grid's menu and its submenu (round 2, R2-1r)** — ArrowDown/ArrowUp walk, **ArrowRight opens the submenu and focuses its first item, ArrowLeft closes it** (`datagrid.js:1243-1255`), Escape closes the whole popup (`_showFloating`'s `onKey`), guarded by `tests/test_datagrid_dom.py:1229` and `:1293`. The round-1 line "A does not start a third" was wrong (§2 item 18). **Under A** the extension has two submenu models: the grid's, beside its menu with arrow keys, and A's, in place with Enter or Space, Tab and Escape. **Under C** it keeps one, the grid's. #1058 decides one model for every menu, the grid's ArrowRight/ArrowLeft included; if it adopts the grid's for submenus, A's trigger takes ArrowRight to open and ArrowLeft to close. D10 still widens `:218` to name APG Dialog. | No picture separates key models; the grid's submenu is drawn (`grid-submenu`, with its keys measured). Focus as drawn: `s17aA1`, `s17aA2`, `s17aC`, `s16a1`, `s16a4`, `s06e1`, `s17b`, `s17c`, `s19*`, `s12c`–`s12e` (focus on Close). |

**M6, measured** (`cmpS`, `cmpA`; light and dark identical; the rail is on the right):

| Width | Room right of the menu (to the viewport) | …of which the rail | Room left of the menu (to the viewport · inside the list) | Supabase's box at 128 px | Over the parent menu · over the rail |
|---|---|---|---|---|---|
| 320 | 116 px (64 to the rail) | x 268–320 | 12 · −17 (the list already cuts the menu) | neither side fits: shifted to x 192–320 | 12 px · 52 px |
| 400 | 124 px (68 to the rail) | x 344–400 | 84 · 51 | neither side fits: shifted to x 272–400 | 4 px · 56 px |
| 480 | 124 px (68 to the rail) | x 424–480 | 164 · 131 | flipped **left**, x 37–165, inside the list | 0 · 0 |

At its natural width (294 px, measured with `width: max-content`) the box fits on no side at any width.

**A against C, measured.** These come from `measure/cmpA-*.json`, `measure/cmpC-*.json`, `measure/s02A-*.json` and `measure/s15{A,C}-*.json`. The panel is 720 px high unless noted, and light and dark are identical except for contrast.

| Measurement | A: "Delete" expands in place (his choice) | C: two plain rows |
|---|---|---|
| Presses from the card to the dialog (measured, every width) | **3** (⋮, Delete, choice) | **2** (⋮, choice) |
| Top-level rows in the menu (today: 7) | 8 | 9 |
| Menu height, px (320 / 400 / 480) | expanded 479 / 479 / 479; collapsed 311 / 311 / 311 | 439 / 439 / 439 |
| List's visible height, px | 473 / 503 / 521 | 473 / 503 / 521 |
| Wheel needed to see the last choice | 40 / 10 / 0 px (at 320 the menu, 479 px, is taller than the list's 473) | 0 / 0 / 0 |
| Horizontal page overflow at 320 | 0 px | 0 px |
| Menu's left edge cut by the list at 320 (today's menu: 16 px) | 17 px | 17 px |
| Lowest text contrast in the menu (the consequence line; 4.5:1 needed) | 5.49:1 light · 6.18:1 dark (`--text-subtle`, round 1) | same |
| Icon contrast (3:1 needed) | trash 19.08:1 / 14.32:1 on the open fill; chevron 5.08:1 / 5.84:1 (`--text-subtle`) | trash 20.62:1 / 15.14:1 |
| Separator and menu border (3:1 where the edge is the only boundary) | 1.54:1 light · 1.65:1 dark | same |
| Open trigger's fill against the menu [computed from the drawn colours] | 1.08:1 light, 1.06:1 dark (the hover step), plus the turned chevron and `aria-expanded` | no trigger |
| Choice rows (label lines + consequence lines, height) | Erase 1+2 = 3 lines, 66 px · Delete 2+3 = 5 lines, 98 px | same |
| Touch targets | trigger 182×38; choices 182×66 and 182×98 | 182×66 and 182×98 |
| Panel 320 px high: wheel to reach the last choice (320 / 400 / 480) | 2 wheel events: 138 / 163 / 163 px (after 3 presses) | 4 / 4 / 3 wheel events: 375 / 370 / 352 px (after 1 press) |
| Panel 320 px high: last choice whole in the list | top only at 320 (98 px row in a 73 px window); whole at 400 and 480 | same |
| Room for Supabase's side box | see the M6 table: only at 480, by flipping left | not applicable |
| Departures from Supabase | 3 (M5, M6, M3's glyph) | 1 (M3's glyph) |
| Submenu models in the extension (round 2, R2-1r) | 2: the grid's (beside, arrow keys) and A's (in place: Enter or Space opens, Tab moves, Escape closes the group first) | 1: the grid's |
| Extra panel lines against C [I, proposal §1] | about +80 | 0 |

Contrast, overflow and touch size do not separate the two options; presses, rows, height and new code do.

**A3-1, measured in a short panel** (`measure/s19*-*.json`, `dialog_view`: px of each control inside the card's scrollport). Round 0 measured the action at 0 of 26 px after Tab, Tab at 320×440.

| State | 320 | 400 | 480 |
|---|---|---|---|
| `s19e1` Erase, 440 high, Tab, Tab: the focused action | focused 26/26 px | focused 26/26 px | focused 26/26 px |
| `s19d1` Delete, 440 high, Tab, Tab: the focused action | focused 26/26 px | focused 26/26 px | focused 26/26 px |
| `s19e2` Erase, 256 high, just opened: the focused field | focused 34/34 px | focused 34/34 px | focused 34/34 px |
| `s19d2` Delete, 256 high, just opened: the focused field | focused 34/34 px | focused 34/34 px | focused 34/34 px |
| `s19r1` delete_incomplete, 440 high: status line · focused Try again | status 156/156, focused 26/26 px | status 117/117, focused 26/26 px | status 117/117, focused 26/26 px |
| `s19r2` delete_incomplete, 256 high: status line · focused Try again | status 156/156, focused 26/26 px | status 117/117, focused 26/26 px | status 117/117, focused 26/26 px |

**R2-A1, measured** (`measure/s21*-*.json`, px; the list and the line after success with focus on the line, then Shift+Tab from the line and the list wheeled to its end). Round 1 measured the list at **0 px** after the same Erase at 320×440, 320×320, 400×320 and 480×320, with Shift+Tab landing on a 0 px ⋮.

| State | 320 | 400 | 480 |
|---|---|---|---|
| `s21a1` Erase succeeded (s09a), 440 high | list 97 · line 81 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 97/221 after 2 wheel events | list 112 · line 96 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 112/157 after 1 wheel event | list 121 · line 105 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 121/157 after 1 wheel event |
| `s21a2` Erase succeeded (s09a), 320 high | list 37 · line 21 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 37/221 after 2 wheel events | list 52 · line 36 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 52/157 after 2 wheel events | list 61 · line 45 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 61/157 after 2 wheel events |
| `s21c1` Erase on an engine without PR A (s09c), 440 high | list 97 · line 81 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 97/221 after 2 wheel events | list 112 · line 96 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 112/157 after 1 wheel event | list 121 · line 105 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 121/157 after 1 wheel event |
| `s21c2` the same, 320 high | list 37 · line 21 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 37/221 after 2 wheel events | list 52 · line 36 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 52/157 after 2 wheel events | list 61 · line 45 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 61/157 after 2 wheel events |
| `s21d1` Delete succeeded (s09d), 440 high | list 97 · line 81 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 97/221 after 2 wheel events | list 112 · line 96 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 112/157 after 1 wheel event | list 121 · line 105 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 121/157 after 1 wheel event |
| `s21d2` Delete succeeded (s09d), 320 high | list 37 · line 21 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 37/221 after 2 wheel events | list 52 · line 36 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 52/157 after 1 wheel event | list 61 · line 45 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 61/157 after 1 wheel event |
| `s21b1` Check again found it done (s12b), 440 high | list 97 · line 81 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 97/221 after 2 wheel events | list 112 · line 96 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 112/157 after 1 wheel event | list 121 · line 105 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 121/157 after 1 wheel event |
| `s21b2` the same, 320 high | list 37 · line 21 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 37/221 after 2 wheel events | list 52 · line 36 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 52/157 after 1 wheel event | list 61 · line 45 (scrolls) · Shift+Tab → HEIDELBERG_EG ⋮ 26/26 · last card 61/157 after 1 wheel event |

At the default 720 px height (s09a) the line is whole and the list keeps the rest: 320: list 259, line 198; 400: list 325, line 162; 480: list 397, line 108.

If he confirms A:
- M5 becomes a **mandate row** with the reason "his preference".
- D10 **widens gap row `:218`** (APG Dialog). Menu keys stay with #1058, which now also has the grid's submenu keys to reconcile with A's (R2-1r).
- Both land in `docs/DESIGN-SYSTEM-SOURCES.md` in the PR that builds it.
- M3's glyph, D8's field and Close during the press are his to pick from `cmpAn` / `cmpCn`, `s08eS` / `s08dS` and `s08eC`.

---

## 4. (b) Every string drawn, and whose it is

**Panel copy from the proposal's §2**, drawn through proto `confirmSourceDeletion`, `deleteGroup` and `confirmFailure`.
- **Menu:**
  - "Delete" (A's trigger)
  - "Erase collected data" / "Keeps the source and its schedule."
  - "Delete source and data" / "Removes the source and what it collected."
- **Titles:** "Erase collected data?" and "Delete source and data?"
- **Named line:** `{domain} · {KEY}`, with the Arabic name under it. The data comes from `sources.yaml` through `/api/sources`.
- **Erase body:** "Erasing deletes the {n products} and {n rows} {KEY} has collected. {KEY} stays in your sources and keeps its schedule, so its next run collects again from scratch."
- **Delete body:** "Deleting stops {KEY}'s scheduled runs, deletes the {n products} and {n rows} it collected, and removes it from your sources. Its run history stays in Jobs." Three parts of it are not settled:
  - "removes it from your sources" depends on **Q6**;
  - "run history stays" is [I], taken from what wipe keeps; the final wording should come from the route's `kept`;
  - the whole choice depends on **Q9** (his ruling SR-11).
- **Field:** the label "Type {KEY} to confirm." and the placeholder "Type the source key".
- **Buttons:**
  - "Cancel"
  - "Erase collected data" / "Delete source and data"
  - working: "Erasing collected data…" / "Deleting source and data…"
  - "Try again" (after a 500 `delete_incomplete` only)
- **Result line:** "Erased {KEY}'s collected data: {n} products, {n} rows. Backup: {path}" and "Deleted {KEY} and its data: {n} products, {n} rows. Backup: {path}" (s09d, s09e at 1, s09f). The template is panel copy; the counts and path are engine fields (below).
- **Unchanged, today's:**
  - the empty state "No data yet. Run a crawl from the Run tab." (`app.js:6200`, s09b, s09f);
  - the offline card (`app.js:6270-6278`, s14);
  - the menu's seven rows.

**NEW panel copy, round 2** (not in the proposal's §2; it goes into the proposal before stage 6):
- **Check again, delete erased and still listed (s12c, R2-6s; replaces round 1's "Not finished yet … Check again in a minute."):** "Not finished. {KEY}'s data is erased and {KEY} is still in your sources: the delete is still running or stopped before removing it. {Delete source and data} sends it again: if the first is still running, the engine runs this one after it or refuses it; if it stopped, the engine skips the steps it already finished."
- **Checking (s12k, R2-9s; replaces "Checking…"):** "Checking what the engine did…" (the button and the hidden status).
- **A check whose read fails (s12h, R2-5r/R2-7s):** "Couldn't read what the engine did: {engine sentence}" / "Check again reads it again; it sends no {erase|delete}."
- **Nothing left to erase (s12z, R2-5s):** "{KEY} had no collected data left to erase: an earlier press erased it." (Erase) and "Deleted {KEY}. It had no collected data left: an earlier press erased it." (Delete, not drawn). Without an earlier unanswered press, the sentence ends at "…to erase." / "…left."
- **Closed after no answer (s12f, R2-3s; replaces round 1's "…so this list can still change."):** "You pressed “{go}” for {KEY} and the engine has not answered. It may still be working: open Data again to see what it did."
- **The same choice re-opened in Check mode (s12g, R2-3s):** "You pressed “{go}” at {time} and the engine has not answered." / "Check again reads what the engine has done, without sending the {noun} again."
- **Check again found it done after "Couldn't reach the engine" (s13b, R2-8s):** "Erased {KEY}'s collected data." followed by the engine's `last.detail` — without "The engine finished after the panel stopped waiting.", which stays only after the deadline (s12b, s12bE, s12g2).
- **Close after a partial delete (s11b, R2-2s):** the engine's own `delete_incomplete` sentence, under the list (no panel words; the sentence is s11's placeholder, §4 below).
- **Close during the press, the alternative (s08eC2, R2-1s):** "You pressed “{go}” for {KEY} and the engine has not answered yet. Its answer will show here."
- **Drawn for the first time:** "{engine sentence}" / "The engine refused this press. Your first press may still be running, or may have finished: Check again reads what the engine has done." (s12r, after the engine's real 409 `database_busy`).

**Panel copy rewritten in round 1** (S10, active voice; `copywriting.mdx@86c813ec:204-209`):
- "ScrapeX backs up the whole database first. Restoring that backup from the Database page also undoes every change made after it." (was "A backup of the whole database is taken first. Restoring it from …")
- "The engine changed nothing." after a 400, 404 or 409 (was "Nothing was changed.")
- "Try again skips the steps the engine already finished." after `delete_incomplete` (was "Finished steps are not repeated.")

**NEW panel copy (round 1; not in the proposal's §2; it goes into the proposal before stage 6):**
- **No answer (H2):** "The engine has not answered yet. It may still be working." / "Check again reads what the engine has done, without sending the {erase|delete} again." Buttons: **Check again** and **Close**.
- **Unreachable (S7):** "Couldn't reach the engine. If it stopped during the press, the {erase|delete} may have happened. Check again once the engine is back." The first sentence is today's panel phrase (`app.js:6271`).
- **Check again found it done (s12b):** "Erased {KEY}'s collected data. The engine finished after the panel stopped waiting." / "Deleted {KEY} and its data. The engine finished after the panel stopped waiting.", followed by the engine's own `last.detail` when it is the wipe of this key ("Wiped MADAR: …").
- ~~**Check again, delete half done (s12c):** "Not finished yet. The engine erased {KEY}'s data and has not removed {KEY} yet. Check again in a minute."~~ Replaced in round 2 (R2-6s, above).
- **Check again, unchanged (s12d, s12e):** "No change yet. {KEY} still has its data, and the engine has made no backup since you pressed: the {noun} is still running or never arrived." or "Not finished. The engine made its backup at {time}, and {KEY} still has its data: the {noun} is still running or has stopped.", then "{Delete source and data} sends it again; if the first is still running, the engine runs this one after it or refuses it." The action reads the destructive label again.
- **A refusal after an unanswered press:** "{engine sentence}" / "The engine refused this press. Your first press may still be running, or may have finished: Check again reads what the engine has done." (drawn in round 2: s12r).
- ~~**Closed after no answer (s12f, S1):** "…It may still be working, so this list can still change."~~ Replaced in round 2 (R2-3s, above).
- ~~**Working, while checking:** "Checking…"~~ Replaced in round 2 (R2-9s, above).
- **Engine without PR A (s09c, H1):** "Erased {KEY}'s collected data.", followed by the engine's own `detail`.

**Engine sentences produced today, shown verbatim:**
- **503 `database_unavailable`, s12h (round 2):** "database not found at C:\Users\Owner\.scrapex\engine\scrapex-engine.db; reconnect its storage and try again". It is `_sqlite_connect`'s own sentence (`scrapex/databases/domain.py:270-272`), raised by `render.py` for his warehouse path (the path is chosen: the folder and stem of the backup path), and served as `{"ok": false, "error": "database_unavailable", "detail": …}` by `app.py:672-685`.
- **404, s10c:** "unknown source 'MADAR'". This is `/wipe` at `scrapex/webui/app.py:2743-2744`, `detail=f"unknown source {source_key!r}"`.
- **409 `database_busy`, s10b:** "another crawl in this runtime is writing to the database; it has held the write lock for more than 10s. Wait for it to finish and retry — nothing was written."
  - It is `DbLockedError` from `scrapex/db.py:511-515`, raised for real by `render.py` and served as `{"ok": false, "error": "database_busy", "detail": …}` by `app.py:701-707`.
  - The other `DbLockedError` sentence, for a second process, is `db.py:527-530` and is not drawn.
  - With today's 5,000 ms panel deadline, s10b would appear as s12 instead (the lock waits 10 s, `db.py:495`).
- **`/wipe`'s `detail`, s09c, and `last.detail`, s12b:** "Wiped MADAR: price_period 1284, offer_state 1284, price_observation 48213, source_offer 1284, source_variant 1284, source_product 1284. Backup first: {path}". This is `wipe_source`'s f-string (`storage.py:1832-1836`) over the chosen counts. The real route on a temp warehouse answers the same keys with the same sentence (`verify/H1/engine_wipe.json`, ELSEWEDYSHOP).
- **backup_now's record, s12e** (read for its time and tag, not shown): "Backed up 2,148,061,184 bytes to {path}. This backup is on the same disk…" (`storage.py:1137-1146`).
- **Same-disk warning, s09a, s09b, s09d–s09f, s17c, s21a*, s21d*, s08eC3:** "This backup is on the same disk as the database, so it does not survive that drive failing. Set a backup folder on another disk to protect against that." It is `scrapex/storage.py:1144-1146`, read from source by `render.py`.
  - The engine produces it today, but **no answer carries it to the panel**. `wipe_source` keeps only the path (`storage.py:1832-1836`), and `/wipe` answers `{ok, source_key, detail, entry_kept}` (`app.py:2761-2763`).
  - So the mock needed a `backup_warning` field that neither PR A nor PR B proposes. The proposal must add it, or the line ends at the path.
- **The backup path's name form:** `{stem}.{tag}-{stamp}.backup{suffix}` (`scrapex/archive.py:31`), with tag `pre-wipe-{KEY}` (`storage.py:1789`). The folder and stem were chosen (see §5).
- **Not drawn, but today's:** `/wipe`'s 400 "this erases every row this source ever ingested; send confirm=true to proceed (a backup is taken first)" (`app.py:2746-2749`). The panel always sends `confirm: true`.

**Proposed engine fields, PR A item 5 and PR B (not produced today):**
- `/wipe` 200: `erased{}` and `backup`.
- `/delete` 200: `steps{paused, erased, backup, schedule_removed, registration_closed, removed_from_list}`, `kept`, `detail`.
- `/delete` 404: "unknown source '{KEY}'", the same as `/wipe` by design (proposal §4 (a)). Not drawn separately.
- The panel builds the result line from `erased.source_product`, `erased.price_observation` and `backup`. **Round 1 (H1):** where `erased` is absent, it shows the engine's `detail` instead.
- That PR B's `/delete` writes the wipe's `storage_last` record, which Check again reads, is [I]. It holds if PR B reuses `wipe_source`.

**Placeholders. These are neither the engine's sentences nor the proposal's.**
- **s10a, 409 busy source:** "job_3f1c0a9be27d is running for MADAR; let it finish or cancel it first". The proposal says only "409 naming the job" (PR A item 4, PR B (c)).
- **s11, s11b (under the list, round 2), s19r1, s19r2, 500 `delete_incomplete`:** "MADAR is paused, its data is erased and its registration is closed, but removing it from your sources failed: PermissionError: [Errno 13] Permission denied: 'sources.yaml'". The proposal says only "the engine's sentence naming what finished and what failed".
- **This breaks the skill's rule "A sentence the engine does not produce is not shown"** (and the task's "the exact proposed sentences"), because no exact proposed sentence exists. Each sheet labels them as placeholders.
- Before stage 6, PR A and PR B must write these two sentences into the proposal, and s10a, s11, s11b and s19r* must be redrawn with them.
- Separately, s11's file name assumes a source engine (Q6).

---

## 5. (c) Counts and other values: chosen, not measured

**Counts are chosen to exercise 1 and many. They are not measured from his warehouse, which cannot be reached from here.**

| Source (from the worktree's `sources.yaml`) | Domain | English / Arabic name | Products | Rows |
|---|---|---|---|---|
| MADAR (`:22`) | madar.com | Madar / المدار | 1,284 | 48,213 |
| ALSWEED (`:228`) | alsweed.sa | Alsweed / السويد | 312 | 2,906 |
| ELSEWEDYSHOP (`:406`) | elsewedyshop.com | Elsewedy Shop / السويدي شوب | **1** | **1** |
| HEIDELBERG_EG (`:574`), the longest text | onlinestore.heidelbergmaterials.eg | Heidelberg Materials Egypt Online Store / متجر هايدلبرج ماتيريالز الالكتروني | 46 | 9,870 |

**Also chosen, not measured:**
- the ELSEWEDYSHOP crawl that finishes during s16: 37 products;
- the last-crawl times (2026-10-08 to 10-10), with `rows_seen` = products and `requests_count` 12;
- the erased counts in the 200 answers, derived from the counts above (`price_period`, `offer_state`, `source_offer`, `source_variant` = products; `price_observation` = rows; the rest 0);
- the backup folder and stem `C:\Users\Owner\.scrapex\engine\scrapex-engine…`, chosen for length (the name form is real);
- the stamp `20261010T091512Z`, except in s12b–s12e, their Erase twins (s12bE, s12dE, s12eE), s12g2, s12z and s13b, where the record is stamped with the render's real clock, because a check counts only what is newer than the press;
- (round 2) the warehouse path in s12h's 503 sentence, `C:\Users\Owner\.scrapex\engine\scrapex-engine.db`: the backup path's folder and stem, chosen; the sentence around it is the engine's;
- (round 2) the delays that draw the transitional states: GET /api/storage 3 s late (s12k), GET /api/sources 2.5 s late (s09w); and the press held until released (s08eC);
- the backed-up size 2,148,061,184 bytes in s12e's record: his warehouse as `startup.js:39-55` records it;
- the job id `job_3f1c0a9be27d`;
- the dataset card `contractors` (the harness's `STRESS_SOURCES`) and the directory card `oman_tenderboard` (the engine's own `scrapex.directories.BUILDERS`);
- what the engine did after the deadline in s12b–s12e (`window.__SX_ENGINE_DID`).

**The counts do exercise 1 and many:**
- the dialog says "1 product and 1 row" (s07a) and "46 products and 9,870 rows" (s07b);
- the Delete result line says "1 product, 1 row" (s09e) and "1,284 products, 48,213 rows" (s09d);
- the cards show "1,284 products", and also the **pre-existing** "1 products" and "1 rows seen" on ELSEWEDYSHOP's card (`app.js:6400`, `:6525`).

That plural defect is not this design's. It should be recorded as an issue.

---

## 6. (d) Open questions that change the copy, and the states each affects

| Q | His open question | What it changes | States |
|---|---|---|---|
| **Q4** | Pinned prices (`retention_pin`): delete them with the data, or refuse? The recommendation is to delete them and name the count. No panel control unpins (`retention.py:115-119` has no production caller). | **Delete them:** both dialog bodies and the result line gain a pin count; none is drawn. **Refuse:** a new refusal state inside the dialog. Today any pin or absence row makes `/wipe` roll back with `IntegrityError` (PR A item 1), which is the case s12e draws after a deadline. | s06e1–4, s06d1–3, s07a, s07b, s16b1, s16b2, cmpFull; result lines s09a–s09f, s17c; plus a refusal state like s10 if "refuse" |
| **Q5** | Settings tied to the key (`sources_admin.py:43-53`: saved views, tax rules, retention policy, currency rates, fields, attribute promotions): keep them on "Delete source and data", or delete them? The recommendation is to keep them and list them in `kept`. | The Delete body says nothing about settings today. "Its run history stays in Jobs" would grow into the `kept` list, and so would the Delete result line, which now draws only the proposal's tally (the route's `kept` is not shown). | s06d1–3, s07b, s08d, s08dS, s10a, s11, s12, s12b–e, s16b1, s16b2, s19d*, cmpFull; the Delete result line **s09d, s09e, s09f** |
| **Q6** | Installed or source engine (About → Engine build, `app.js:4285` / `:4291`)? On an installed engine the entry comes back at the next restart, paused and empty. | "…and removes it from your sources" in the Delete body. The menu's consequence "Removes the source and what it collected." The file s11's placeholder names. The Delete result line "Deleted {KEY} and its data". Each needs option (a), (b) or (c). | Delete body: s06d1–3, s07b, s08d, s08dS, s10a, s11, s12, s16b1, s16b2, s19d*, cmpFull. Menu line: s02C, s03A, s15A, s15C, s16a1, s16a2, s17aA2, s17aC, cmpA, cmpC, cmpS, cmpAn, cmpCn, cmp-AC. Result line: s09d, s09e, s09f, s12b, s12g2, s21d1, s21d2, s21b1, s21b2; the engine's sentence under the list in s11b. |
| **Q8** | VERSION (0.4.62/0.4.63 after #1645's 0.4.61) and the extension floor 0.3.9 → 0.3.10, with the Chrome Web Store build published first | Whether "Delete source and data" appears at all. It is hidden where the engine lacks `source_delete`. The mock renders as extension 0.3.10, and proto's `version.py` declares `since="0.3.10"`, a placeholder that is not a decision. s09c draws the panel 0.3.10 against an engine without PR A. | s04A and s04C (Erase only), s09c, against every state that shows Delete |
| **Q9 (new, round 1)** | **His ruling SR-11** (`docs/archive/RULINGS.md:349`; `app.html:911-913`; `app.py:2716-2724`): "Delete is two actions, never one. Stop tracking keeps every row ever collected; Erase collected data keeps the registration." #1669's "Delete source and data" stops, erases and removes in one press. Does #1669 supersede SR-11 for the Data card? **His explicit word is needed.** The proposal's reason (§0 fact 2) is that on the Data tab the card vanishes after either action, so the two presses cannot both be made there. | **Yes:** the build rewrites `app.html:911-913`, `app.py:2716-2724` and `:2735`, and `extension/tests/diagnostic-app-nomodule.html:768`. **No:** the Data card offers only "Erase collected data", which is s04A / s04C's menu, and the full delete stays in the source editor as two actions. | every state that shows "Delete source and data": s02C, s03A, s06d1–3, s07b, s08d, s08dS, s09d–g, s10a, s11, s12–s12f, s15A, s15C, s16a1, s16a2, s16b1, s16b2, s17aA2, s17aC, s19d*, s19r*, cmpA, cmpC, cmpS, cmpAn, cmpCn, cmpFull, cmp-AC; round 2's s11b, s12g, s12g2, s12h, s12k, s12r, s16a4, s21d1, s21d2, s21b1, s21b2 |

Q1 is decided: A, drawn with C beside it, with Supabase's side placement beside it (cmpS), and (round 2) with the extension's own side submenu drawn (grid-submenu). Q2 is decided: "Remove from the list" is not drawn until #1650 is fixed. Q3 needs no change for now. Q7 (AHRAMBC, rows with no card) has no card, so it is not drawn. **Three departures are his to pick from their pictures:** M3's glyph (`cmpAn`, `cmpCn`), D8's field (`s08eS`, `s08dS`), and (round 2, R2-1s) Close during the press (`s08eC`). Round 2 adds no open question: the interface questions it raised (the alert role, the result line's room, focus after a check, the re-opened question) are answered here from the sources.

---

## 7. (e) Cost, as the proposal states it (§4, §8), and what round 1 adds

- **Requests added by the panel:**
  - One `POST` per confirmed press: `/api/sources/{key}/wipe`, or the new `/api/sources/{key}/delete {confirm:true}`.
  - Then `redrawWhatTheJobChanged` (round 1, S4): `GET /api/sources` (plus `/api/schedules` where the schedule switch is on, `loadSources`), and `GET /api/sources` again for the cards on the Data tab.
  - The dialog reads its counts from the card already loaded, so opening it costs no request.
  - **Round 1:** Try again re-POSTs only after a 500 `delete_incomplete`. After no answer, each press of **Check again** costs two GETs (`/api/sources`, `/api/storage`) and **no POST**, measured in s12b–s12e (`posts_after_check` = the first press only). Closing after no answer costs one redraw. The engine coming back after an unanswered press costs one redraw (`setStatus`).
- **Round 2:** a question re-opened in Check mode (s12g) sends nothing until Check again, which costs the same two GETs. Reading the list again before the dialog closes (R2-9s) moves the existing two `GET /api/sources` inside the dialog; it adds none. **Not chosen (R2-3s option b):** a GET /api/sources every 15 s after an unanswered press until its card changes, capped at the 600,000 ms deadline: up to **40 GETs per unanswered press**. Close during the press (s08eC, the alternative) adds no request.
- **The wait (round 2, R2-1s):** each Erase or Delete holds the write lock for a whole-database backup first — about 17 s warm, up to about 90 s cold on his warehouse (D8) — during which every other writer, a crawl included, gets `database_busy` after its 10 s lock wait (`db.py:495`).
- **Polling:** none added. The existing live redraw (`redrawWhatTheJobChanged` → `loadDatasets`) now **waits while a card's menu is open** and runs when it closes (s16a2, s16a3). The dialog and the typed key survive it (s16b2).
- **Engine change, PR A** (today's defects, needed by A and C alike; about 45 production lines and 110 test lines; no new capability):
  1. Pins and absence rows are included in the wipe.
  2. The backup is taken only when rows exist.
  3. A panel deadline row for `/wipe` and `/delete` → `restoreCopy`, 600,000 ms (`startup.js:65`). Today they get 5,000 ms (`startup.js:13`, `:164-165`) against a whole-warehouse backup; his warehouse is 2,148,061,184 bytes (`startup.js:39-55`).
  4. 409 for a busy source.
  5. `erased` and `backup` in the `/wipe` answer.
  6. `get_source_id` reopens a closed registration.
- **Engine change, PR B:**
  - **Scope:** the new route, `sources_admin.delete_source`, and the capability `source_delete` (`since="0.3.10"`, PANEL+ENGINE, modelled on `schedule_active_switch` at `version.py:300-315`).
  - **Size:** about 460 production lines (**A: about 540**) and about 440 test lines. A costs about 80 more panel lines than C, for the expand and collapse, the keys and the CSS [I].
- **Round 2 adds to the panel** about +60 production lines [I, the prototype's diff without comments and without the drawing-only switches `S`, the glyph and Close during the press]: the alert region, the check's own failure, focus on Close after a hand-back, Close after a partial stop, the per-key memory and Check-mode re-opening, the zero line, `endedBy`, the reload before closing, the list's room, and the menu's focusout. Each needs its `tests/test_panel_dom.py` case and a mutation that breaks it.
- **Round 1 adds to the panel** about +100 production lines [I, counted from the prototype's diff without comments, and without the drawing-only layout `S` and glyph switch]: the check (`readDeletion`), the redraw hold, `focusInConfirm`, the veil's pointerdown, the trim, the H1 fallback, and Close/Check again. Each needs its `tests/test_panel_dom.py` case and a mutation that breaks it.
- **Total outside tests:** about 665, or about 745 with A [I]. That is under the review skill's 1,000-line split. Review fan-out: PR A, none; PR B, 4 reviewers.
- **VERSION and the extension floor:**
  - VERSION at this HEAD is 0.4.60 (`version.py:76`); #1645 sets 0.4.61.
  - PR B raises the floor from 0.3.9 to 0.3.10. The floor is the newest panel capability's `since` (`version.py:375-378`), and `extension/manifest.json:6` is 0.3.9.
  - `tests/test_version.py` gains a MOVED FROM line.
  - The Chrome Web Store build is published first, which is why s09c (panel 0.3.10, engine without PR A) is a supported state (`tests/test_version.py:86-99`).
  - Whether PR A takes its own bump is Q8. Merging is his call, and the default is not to merge.
- **Added by this mock-up, not in the proposal's cost:**
  - a `backup_warning` field on both 200 answers (§4);
  - the two engine sentences s10a and s11 need (§4);
  - round 1's panel copy (§4, NEW).

---

## 8. Found while drawing and verifying (for the stage-5 reviewer)

**Fixed in round 1:** round 0's items 1 (Delete success: s09d–s09f), 4 ("Nothing was sent.": S7), 5 (trim: F7), 6 (consequence and chevron colour: F9; its atoms part was declined in round 2, M7) and 9 (the field's disabling, now drawn beside Supabase's: F8).

**Fixed in round 2:** item 10 below (`role="alert"`, R2-6r/R2-A4).

**Still open:**
1. **Placeholders (s10a, s11, s19r1, s19r2)** show sentences no engine produces (§4).
2. **s10b says "nothing" twice.** The engine's "…retry — nothing was written." is followed by the panel's "The engine changed nothing." (proto `confirmFailure` appends it to every 400, 404 and 409).
3. **The menu is 192 px, against Studio's 288 px** (`w-72`) for a two-line item, so the choices wrap to 3 and 5 lines (M7).
4. **`role="menu"` is nested directly in `role="menu"`** (M5) [I]. In layout S the box is portaled out of the menu, so it is not nested there.
5. **Focus moved into a `role=status` live region** (R1) [I].
6. **The menu's left edge is cut by the list at 320:** 17 px, under A and C alike. Today's menu is cut 16 px. This is pre-existing and should be recorded as an issue.
7. **The focus ring is 1.49:1 in light** in every keyboard state. This is his ruling R-85 at that value (`tokens.css:188-197`), not a defect to file.
8. **"Heidelberg Materials Egypt Online Store"** is shortened on its card at every width, and "Elsewedy Shop" at 320. The English name appears whole nowhere; the dialog shows the domain and the Arabic name whole (cmpFull). This is today's `sourceIdentity`, unchanged here.
9. **The editor's Erase** (`app.js:2493-2499`, `window.prompt` "Type ERASE") is not touched by the mock. The proposal moves it to the same dialog, but no picture shows it.
10. ~~**New, round 1:** `#confirm-status` is `role="status"`, where `sonner.mdx@86c813ec:70` asks `role="alert"` for a failed submission (D9).~~ Fixed in round 2: failures go to `#confirm-alert role="alert"`.
11. **New, round 1 [I]:** `GET /api/storage` `last` holds only the newest storage action. If another storage action runs between the pre-wipe backup and Check again, the check misses that backup and says "no backup since you pressed" while the data is unchanged. The rows are read from `/api/sources`, so it never reports an erase or delete that did not happen, and never misses one that did.
12. **New, round 1:** the Run tab's source rows draw the `[`/`]` of the row count at 4.28:1 (#7a7a7a on #ffffff), their row border at 1.21:1, and a 16×16 checkbox (under SC 2.5.8's 24 px) (s09g). That is the Run tab's own styling, pre-existing and not this design's. It should be recorded as an issue.
13. **New, round 1:** A3-3's fix (the veil's `pointerdown`) and the Tab trap's scrolling (A3-1) apply to the shared `#confirm-veil`, so the existing Cancel-job question gets them too. That is a behaviour change on a shipped screen, for the build's tests. Close, Check again and the trim apply only to a typed question.
14. **New, round 1:** the keyboard focus ring on the danger action, drawn for the first time (s19e1, s19d1, s19r1, s19r2), measures 3.26:1 against the card in dark but 2.2:1 against the button's red fill, which a 2 px gap in the card's colour separates it from. In light it is 1.49:1, his R-85 (item 7). It is the panel-wide `--focus` on today's `.danger` button, unchanged here.
15. **New, round 2 (R2-2s, R2-6s):** after a delete that stopped partway (s11b) or a check that finds it erased and still listed (s12c), the card leaves the Data tab — it has 0 rows (`loadDatasets` keeps cards with `observations > 0`) — while the engine still lists the source. Inside the dialog the press can be sent again; once it is closed, **no Data card offers the remaining step**. How he finishes it then is not drawn, and is for the proposal (the source editor's actions are not part of this design).
16. **New, round 2 (R2-A1):** in a 320 px high panel the room below the Data card's heading is about 74 px, so the list and a long result line get about half each, and the line scrolls inside itself (s21a2, s21c2, s21d2, s21b2). Everything stays reachable, by wheel and by key, but very little of either is shown at once. The heading itself (`#view-data .view-heading`, today's) takes most of the height.
17. **Pre-existing, to be recorded as an issue (R2-A2):** today every card menu stays open when Tab leaves it, and covers the next card's ⋮ that Tab focused (`split-button.js:55-67` closes on Escape and an outside click only). The prototype closes the Data card menus on focusout (s16a4); the shared `split-button.js` and its other menus are unchanged. Not filed from here: this session may not write to GitHub.
18. **Pre-existing, to be recorded as an issue:** nothing ever clears `#datasets-msg`; a result line stays under the list across view changes until the next action writes over it.

---

## 9. The sheets

Each state has four files:
- `sheets/<id>-light.png` and `sheets/<id>-dark.png`, clean;
- `sheets/<id>-light-marked.png` and `sheets/<id>-dark-marked.png`, with markers.

Each file shows 320, 400 and 480 px side by side. A state with `sheet_blocks` shows several states, one row each (the side-by-side sheets: cmpS, cmpAn, cmpCn, s08eS, s08dS, s09c, s12f, s15A, s15C, cmpFull). The A/C comparison is `sheets/cmp-AC-{light,dark}[-marked].png`.

- **G1, the menu:** s01a, s01b, s02A, s02C, s03A, s04A, s04C, s05a, s05b, s15A0, s15A, s15C0, s15C, s17aA1, s17aA2, s17aC
- **G2, the dialog:** s06e1, s06e2, s06e3, s06e4, s06d1, s06d2, s06d3, s07a, s07b, s08e, s08d, s08eS, s08dS, s17b, and round 2's s08eC, s08eC2, s08eC3
- **G3, outcomes:** s09a, s09b, s09c, s09d, s09e, s09f, s09g, s10a, s10b, s10c, s11, s12, s12b, s12c, s12d, s12e, s12f, s13, s17c, the short panels s19e1, s19d1, s19e2, s19d2, s19r1, s19r2, and round 2's s09w, s11b, s12E, s12bE, s12dE, s12eE, s12k, s12h, s12r, s12z, s12g, s12g2, s13b, s21a1, s21a2, s21c1, s21c2, s21d1, s21d2, s21b1, s21b2
- **G4, live and engine:** s14, s16a1, s16a2, s16a3, s16a4 (round 2), s16b1, s16b2. Also indexed G4: cmpA, cmpC, cmpS, cmpAn, cmpCn and cmpFull, which `gallery.html` shows under the comparison, with round 2's `grid-submenu` (a full-tab page, not the panel: one sheet per theme, no marked variant).

Every state is drawn at every width in both themes: 92 states × 3 widths × 2 themes = 552 shots and 552 measurement files. Measured over all 552 files: 0 with a page or console error, 0 with horizontal page overflow, 18 touch targets under 24 px, every one the Run tab's own 16×16 source checkbox in s09g (pre-existing, §8 item 12). Text below its threshold, other than inactive controls: only span.source-identity-meta-bracket 4.28:1 in s09g (the Run tab's own, §8 item 12). (`summarise.py`, `round2/fill.py`.)
