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
adds a few testers, unlisted (`PLATFORM-PLAN` Decision 6). The backend is the engine; a
release is a `VERSION` bump, which ships the engine to every installation.

- **The panel**: render it through `tools/panel_harness.py`, whole, rail included.
- **The extension's own pages**: render them through `tools/tabpage_harness.py`.
- **The web workspace the engine serves**, which the panel opens in tabs: its pages through
  the engine's own app over a seeded warehouse — `tools/screenshot_workspace.py`, or the
  `webui_page` helper in `tests/test_the_focus_ring_draws_in_the_web_ui.py` — and the Data
  page's grid alone through `tools/grid_harness.py`.
- **The shared components and tokens** are authored in `design/`.
  `tools/sync_design_assets.py` copies each to the surfaces that load it, and
  `docs/DESIGN-SYSTEM.md`, under *File ownership*, says which file owns what.

## 4. Sizes, themes, data, states and checks

- **The panel: widths 320, 400 and 480 px**, the owner's choice — 320 is the WCAG reflow
  floor, 480 is Supabase's smallest breakpoint — **and a shortest height of 320 px.**
- **The extension's own pages: 1280 and 360 px wide**, as their tests draw them — the
  Data page's only at 1280.
- **The web workspace: 1280 and 1024 px wide**, as `tools/screenshot_workspace.py` draws
  it; 1024 is the narrow end it must still hold.
- **Not on record —** whether WCAG's 320 px reflow floor also applies to the extension's
  pages and the workspace, and the shortest height of each. The question is #2073.
- **Both themes**, light and dark.
- **Real data:** the owner's own sources' names, Arabic among them, and the engine's own
  strings.
- **A state this platform adds: a scroll to an element, measured after the view's entry
  animation** — the document still equals the viewport. `.visually-hidden` is absolute, so
  a live region with no positioned ancestor stretches the document and the scroll slides
  the whole panel; during the animation a transformed view contains it, and nothing shows.
- The skill's "backend down" is the engine down. Its "same instant before and after" is
  rendered from `main` in a temporary worktree at that moment.

## 5. The writing guide

Supabase's `copywriting.mdx` at the pin, applied as `docs/DESIGN-SYSTEM.md#copy` sets out.
The wording test checks only the rules a machine can; the rest are the review's.

## 6. Where a study is recorded

On the page's study issue, in milestone 47, *UI study, page by page*, which holds the
panel's pages and the extension's own. When a page's study is closed, a new study is a new
issue in the same milestone, linking the old one. The owner left the web workspace's pages
out of that milestone for now, on 2026-10-07. **Not on record —** where a study of one is
recorded meanwhile. The question is #2074.

## 7. Gap sources for this platform

The gap rule is the one `docs/DESIGN-SYSTEM-SOURCES.md` states under *Gap sources: studied,
not adopted*. This platform adds the Chrome extension APIs, the side panel among them. The
gaps already named, and the sources each is studied against, are that section's table.
