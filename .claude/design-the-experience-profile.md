# Design profile — ScrapeX

The project's half of the `design-the-experience` skill. The skill is the same file in
every project and carries the stages, the three reasons for a departure, the states and
the review. This carries what it cannot know, and nothing else.

## 1. The design system and its pin

**Supabase's design system**, pinned to the commit `design/supabase.NOTICE.txt` names; the
same file is the licence notice and the statement of changes. Check it out for searching
with `python tools/checkout_supabase_pin.py`, which prints the directory; re-runs are
cheap. Cite a reference as `path@<the pin's first eight characters>:line`.

## 2. Its sources, in order, and the record of departures

`docs/DESIGN-SYSTEM-SOURCES.md` ranks the sources, in its *Source-Conflict Resolution
Order*, and records departures: a gap in *Gap sources: studied, not adopted*, a mandate in
*Mandates*. Its *Barred* line names the design systems that cannot govern anything Supabase
covers. The rules document is `CLAUDE.md`.

## 3. The surfaces and the harness

The owner is the only user of every surface until the extension's first publish, which
adds a few testers, unlisted (`PLATFORM-PLAN` Decision 6). The backend is the engine, and
Google through Chrome's sign-in: Drive for backups, Sheets for publishing. The Console
calls Google alone, never the engine. A release is a `VERSION` bump, which ships the engine
to every installation, or a `scrapex-v*` tag, which ships the extension; neither triggers
the other (`PLATFORM-PLAN` Decision 21).

- **The panel**: render it through `tools/panel_harness.py`, whole, rail included.
- **The extension's own pages**: render them through `tools/tabpage_harness.py`.
- **The web workspace the engine serves**, which the panel opens in tabs: its pages through
  the engine's own app over a seeded warehouse — `tools/screenshot_workspace.py`, or the
  `webui_page` helper in `tests/test_the_focus_ring_draws_in_the_web_ui.py` — and the Data
  page's grid alone through `tools/grid_harness.py`.
- **The chooser page**, `docs/picker/scrapex-picker.html`, which the panel opens from the
  owner's site to pick a spreadsheet through Google Picker: harness None. It styles
  itself, loads none of `design/`, and no tool renders it.
- **The engine's own window**, what a person sees on running the downloaded engine
  (`packaging/engine_entry.py`): harness None, as no tool renders it.
- **The shared components and tokens** are authored in `design/`.
  `tools/sync_design_assets.py` copies each to the surfaces that load it, and
  `docs/DESIGN-SYSTEM.md`, under *File ownership*, says which file owns what.

**What stays native.** Supabase is written for React and Radix. Every surface here but the
engine's window is plain HTML, CSS and JavaScript; that window is a console that prints
text, after a splash image. `docs/DESIGN-SYSTEM.md` sets the boundary in §0, item 1:
Supabase governs values and components, not the implementation layer, and what its class
strings say is transcribed into CSS. Its principle 5 takes native semantics first. An
element kept native under those two rules is class T, and cites them. **Not on record —**
which is the base where the panel draws its own select beside native ones: the native
`<select>`, or Supabase's Select translated. The question is #2082.

## 4. Sizes, themes, data, states and checks

- **The panel: widths 320, 400 and 480 px**, the owner's choice — 320 is the WCAG reflow
  floor, 480 is Supabase's smallest breakpoint — **and a shortest height of 320 px.**
- **The extension's own pages and the web workspace are web pages, so their narrowest
  width is 320 px**, WCAG's reflow floor. Above it, each is drawn at the widths its tests
  use: the extension's pages at 1280 and 360, `data.html` only at 1280; the workspace at
  1280, 1024, 900 and 640, and on a touch screen from 360 up. Its stylesheets change
  layout at many widths between.
- **Not on record —** the shortest height of the extension's pages and the workspace. The
  question is #2073.
- **Light and dark**, each followed from the device or set by hand (`design/appearance.js`),
  **and the operating system's forced colours and more contrast**, which the shared sheets
  draw.
- **Real data:** the owner's own sources' names, Arabic among them, and the strings the
  engine and Google return.
- **A state this platform adds: a scroll to an element, measured after the view's entry
  animation** — the document still equals the viewport. `.visually-hidden` is absolute, so
  a live region with no positioned ancestor stretches the document and the scroll slides
  the whole panel; during the animation a transformed view contains it, and nothing shows.
- The skill's "backend down" is the engine down, or Google refusing where a page calls
  Google; for the Console, Google alone. Its "same instant before and after" is rendered
  from `main` in a temporary worktree at that moment.

## 5. The writing guide

Supabase's `copywriting.mdx` at the pin, applied as `docs/DESIGN-SYSTEM.md#copy` sets out.
The wording test checks only the rules a machine can; the rest are the review's.

## 6. Where a study is recorded

On a study issue titled `STUDY: …`, in milestone 47, *UI study, page by page*, which
holds the panel's pages and the extension's own. A page may have several studies open at
once: each is its own issue, and a new one links the page's earlier studies, open or
closed. The owner left the web workspace's pages out of that milestone for now, on
2026-10-07, and it names neither the chooser page nor the engine's window. **Not on
record —** where a study of any of these is recorded meanwhile. The question is #2074.

## 7. Gap sources for this platform

The gap rule is the one `docs/DESIGN-SYSTEM-SOURCES.md` states under *Gap sources: studied,
not adopted*. This platform adds the Chrome extension APIs, the side panel among them. The
gaps already named, and the sources each is studied against, are that section's table.
