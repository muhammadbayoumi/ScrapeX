# Decision profile — ScrapeX

The project's half of the `mbi-ask` skill, which puts an open decision to the owner. The
skill is the same file in every project and carries the choices, the page and its checks,
the question and the record. This carries what it cannot know, and nothing else.

## 1. The model

There are two, by what the question changes.

**A rule about the data: the engine, the `scrapex/` package.** It computes what a stored
row becomes. `scrapex/normalize.py` parses money, units, digits and dates,
`scrapex/pricekey.py` decides when two prices are the same one, and `scrapex/tax.py` and
`scrapex/config.py` hold a source's tax and its declared facts. The builder cannot be
pointed at one of these files: they import each other as a package, and a bare
`import scrapex` may find another checkout. So the page's folder holds an
`engine_model.py`, which takes the engine from one named checkout or stops:

```python
import os, pathlib, sys

ROOT = pathlib.Path(os.environ["SCRAPEX_CHECKOUT"]).resolve()
sys.path.insert(0, str(ROOT))
import scrapex

if pathlib.Path(scrapex.__file__).resolve().parent != ROOT / "scrapex":
    raise ImportError(f"scrapex came from {scrapex.__file__}, not from {ROOT}")
from scrapex import config, normalize, pricekey, tax
```

Run it with `SCRAPEX_CHECKOUT` set to the worktree the question is about:
`python -I build.py --model engine_model.py --out index.html`.

- **An option the engine does not hold yet is set inside `measure`**, on the module that
  uses the name: `m.pricekey._text = …`. The builder's `edits` reach only
  `engine_model.py`. A name set on `normalize` does not change `pricekey`, which imported
  its own copy.
- **The rows are the owner's, and every one the rule reaches is counted**, not a few
  examples. `.claude/mbi-diagnose-profile.md` says how a copy of the warehouse is read,
  and which frozen pages and vectors the repository holds.

**A question about a window: the surface itself, drawn by its harness.** `mbi-design`
draws a departure, a name or an icon. For any other choice of layout or size, the page's
folder holds a `panel_model.py`. It puts the checkout's `tools/` on `sys.path`, builds the
page with the harness `.claude/mbi-design-profile.md` names for that surface, opens it in
Chromium at the window's size, and returns the boxes it measures there. For the panel that
is `panel_harness.build_page(folder, panel_harness.stub())`, read after
`panel_harness.wait_until_settled(page)`. A colour, a size or a space comes from
`design/tokens.css`. It needs the browser install `CLAUDE.md` names.

## 2. The drawing kinds

- **A data rule:** the same stored rows before and after, side by side, as the Data page
  or the Sheet would show them, with the cell that changes marked. Beside them, how many
  rows, offers and sources each option changes, and how many it gets wrong.
- **A window:** the real surface to scale in each option, in light and dark, at the sizes
  section 4 of `.claude/mbi-design-profile.md` sets.
- **Where something runs or is kept:** one drawing of the parts for each option, the
  panel, each engine and the warehouse, with what crosses between them and who writes.
- **A source or a crawl:** a bar for each option's requests and hours, to one scale. The
  worst case is named as the count times its limit.

## 3. The drawing style

- **Arabic, right to left** (`LANG, DIR = "ar", "rtl"`, and `WORDS` in Arabic), in short
  plain sentences. A name from the code, an English label and a drawing of an English
  surface stay left to right.
- **The latest page that sets the look** is
  `docs/panel/pages/2026-11-03-restart-before-and-after/`: its colours in light and dark,
  its typefaces and its reading column go into the template's variables. A drawing of a
  ScrapeX surface keeps that surface's own colours, from `design/tokens.css`.
- **Units:** pixels for a window, a count with what it counts for rows, the currency's
  code beside every price, and hours for a crawl. Digits are 0 to 9.

## 4. Where pages go

`.claude/mbi-record-profile.md` has no section on artifact pages yet. **Not on record —**
the folder of a page that is not about the panel, and the branch a page is committed to.
The question is #2247. Until it is answered, a page about the panel goes where the panel's
pages already are, `docs/panel/pages/<date>-<name>/`. The repository is public, so what
section 1 of that profile keeps out is cut from the page first.
