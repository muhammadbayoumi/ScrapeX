"""A class in markup has to resolve to a rule, or it is a lie about the page.

I shipped `class="btn"` and `class="btn icon-btn"` on 2026-08-05. Neither name
exists in any stylesheet in this repository; the codebase already had `ghost`,
`icon-button` and `compact`. Both buttons rendered unstyled, every gate was
green, and the mistake was found by looking at the page.

Nothing structural stopped it, because `class` is being asked to do three
different jobs at once — carry styling, mark JS hooks, and mark test selectors
— and only the first has anything checking it.

THE RULE THIS FILE ENFORCES:

    `class` is for styling. Every class in markup must resolve to a rule in
    some stylesheet the page loads.

    JavaScript hooks and test selectors use `data-*` or `id`. They are not
    styling and must not borrow the attribute that is.

MEASURED ON THE DAY THE RULE WAS WRITTEN: 994 class names defined across 18
stylesheets, 647 statically resolvable uses in markup, and 17 that resolved to
nothing. Sixteen were dead attributes carrying meaning no rule gave them —
`dataset-group` beside a JS hook that actually reads `[data-dataset-group]`,
`class="primary"` on a button whose base rule is already primary, `my-1` from a
utility framework this project does not use. One, `tabs`, was a real selector
hook, and it moved to the class that already described the element.

WHAT THIS DOES NOT CHECK. A class added by JavaScript never appears in markup,
so it cannot be checked here; `is-rail-active` and `is-open` are invisible to
this test. That is a real gap and naming it is better than implying coverage
this does not have.
"""

from __future__ import annotations

import collections
import pathlib
import re

import pytest

from tests.test_a_palette_may_change_nothing_but_colour import _palette_entries

# Guards the extension: this file reads extension/ sources, so a change to a
# button must run it. See tests/test_the_extension_gate_is_complete.py.
pytestmark = [pytest.mark.extension, pytest.mark.docs]

ROOT = pathlib.Path(__file__).resolve().parents[1]

#: Stylesheets whose rules are available to the markup checked below. The two
#: canonical sheets in `design/` are the shared vocabulary; the rest are the
#: per-surface sheets. Distributed copies under `extension/` and
#: `scrapex/webui/static/` are byte-equal to the canon, so reading the canon is
#: reading both.
#:
#: THE GUARD FOR THAT IS `tests/test_design_system.py`, whose
#: `test_generated_design_assets_are_current` asserts `sync(check=True) == []` over
#: `tools/sync_design_assets.py`'s ASSETS map. This line named `tests/test_vendor.py`
#: until 2026-08-22, which does not check it: the only byte-equality assertion in
#: that file compares the two vendored copies of the grid's library. So the claim above was
#: true and its stated evidence was the wrong file -- a reader checking it would have
#: found nothing and could reasonably have concluded the copies were unguarded.
#: LESSONS §13 is about this class; it is the instance that is a FILE reference
#: rather than a test name, which is why the guard added there cannot catch it.
CANONICAL = ("design/components.css", "design/tokens.css")
#: DERIVED, not typed. This was a hand-written tuple until 2026-08-15, and the
#: Data page's stylesheet was missing from it the moment the page was written —
#: so every class on that page read as undefined. A list of surfaces that a
#: human has to remember to extend is the same shape of blindness the panel
#: wiring guard was fixed for: it fails on the ONE page nobody added.
#:
#: The shared sheets are excluded because they are the canon above, and the
#: vendored ones because they are not ours to hold to this vocabulary.
SURFACE_SHEETS = tuple(
    f"extension/{path.name}"
    for path in sorted((ROOT / "extension").glob("*.css"))
    if path.name not in ("components.css", "tokens.css"))

#: Class attributes a template computes cannot be resolved by reading the file.
JINJA = re.compile(r"\{\%.*?\%\}|\{\{.*?\}\}", re.S)
COMPUTED = ""

#: Names that are legitimately in markup without a styling rule. Every entry
#: needs a reason, and "it is used somewhere" is not one — a JS or test hook
#: belongs on `data-*` or `id`. This list is empty on purpose: it was emptied
#: when the rule was written, and an addition to it is a decision, not a fix.
ALLOWED_WITHOUT_A_RULE: dict[str, str] = {}


def _classes_defined_in(css: str) -> set[str]:
    """Class names a stylesheet defines rules for.

    Comments and `url("…")` values are stripped first. Without that,
    `url("x-mark.svg")` reads as a rule for a class named `svg` — which does
    not break the "used but undefined" direction (it only adds a name nobody
    writes) but does break the catalogue's own check, where a stray name looks
    like a component defined on the wrong page.
    """
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    body = re.sub(r"url\([^)]*\)", "", body)
    return set(re.findall(r"\.([a-zA-Z][\w-]*)", body))


def _live_markup(html: str) -> str:
    """The markup a page renders: what a <pre> shows as code, and comments, removed."""
    return re.sub(r"<pre\b.*?</pre>|<!--.*?-->", "", html, flags=re.S)


def _webui_sheets() -> list[pathlib.Path]:
    static = ROOT / "scrapex" / "webui" / "static"
    return [p for p in sorted(static.rglob("*.css"))
            if p.name not in ("components.css", "tokens.css")]


@pytest.fixture(scope="module")
def defined() -> set[str]:
    sheets = [ROOT / p for p in CANONICAL + SURFACE_SHEETS] + _webui_sheets()
    present = [p for p in sheets if p.exists()]
    assert len(present) == len(sheets), (
        f"a stylesheet named here is missing: "
        f"{[str(p) for p in sheets if not p.exists()]}")
    names: set[str] = set()
    for path in present:
        names |= _classes_defined_in(path.read_text(encoding="utf-8"))
    return names


def _markup() -> list[pathlib.Path]:
    """EVERY page the extension ships, not just the panel.

    This globbed nothing but app.html until 2026-08-12, so onboarding.html's
    classes were never resolved and neither would any new page's have been —
    a gate that grows blind spots as the product grows is worse than one that
    fails, because its green keeps meaning what it used to mean.

    tests/ is excluded: the diagnostic twin exists to be minimal, and holding
    it to the shared vocabulary would be holding it to the opposite of its
    purpose.
    """
    pages = sorted(page for page in (ROOT / "extension").glob("*.html"))
    return pages + sorted((ROOT / "scrapex" / "webui" / "templates").rglob("*.html"))


def _used() -> dict[str, set[str]]:
    """Every statically resolvable class in markup, and the files it is in.

    A class attribute the template computes is replaced by a sentinel and any
    token touching it is skipped — `schedule-state-{{ state }}` is not the
    class `schedule-state-`. Its static neighbours in the same attribute are
    still checked, which is where the value is.
    """
    where: dict[str, set[str]] = collections.defaultdict(set)
    for path in _markup():
        text = JINJA.sub(COMPUTED, path.read_text(encoding="utf-8"))
        for attribute in re.findall(r'class="([^"]*)"', text):
            for name in attribute.split():
                if COMPUTED in name or not re.fullmatch(r"[a-zA-Z][\w-]*", name):
                    continue
                where[name].add(str(path.relative_to(ROOT)).replace("\\", "/"))
    return dict(where)


def test_every_class_in_markup_resolves_to_a_rule(defined):
    """THE GUARD. An unresolvable class renders as nothing and reads as a
    feature, and no other test in this repository can tell the difference."""
    unresolved = {name: files for name, files in _used().items()
                  if name not in defined and name not in ALLOWED_WITHOUT_A_RULE}

    assert not unresolved, "classes in markup that no stylesheet defines:\n" + "\n".join(
        f"  {name:<28} {', '.join(sorted(files))}" for name, files in sorted(unresolved.items()))


def test_every_shared_component_is_in_the_catalogue(defined):
    """UI-1. Nobody reuses what nobody can see.

    `design/components.css` holds the vocabulary both surfaces share, and until
    2026-08-05 there was no page that showed it. A hand-written list in a
    document goes stale in a week; this fails the moment a component exists in
    the sheet and nowhere on the catalogue page.

    The rule is presence, not a section per class — a modifier like `hi` or
    `compact` appears on the base component it modifies, which is exactly where
    a reader needs to see it. The commonest reason a modifier "does not work"
    is that its rule is `.card.hi` and it was written on a `<div>`.
    """
    css = (ROOT / "design" / "components.css").read_text(encoding="utf-8")
    shared = _classes_defined_in(css)

    gallery = (ROOT / "design" / "gallery.html")
    assert gallery.exists(), "the catalogue is gone; its header comment says why it exists"
    shown: set[str] = set()
    # A class named in the code a <pre> shows, or in a comment, is not an example of it.
    for attribute in re.findall(r'class="([^"]*)"', _live_markup(gallery.read_text(encoding="utf-8"))):
        shown |= set(attribute.split())

    missing = sorted(shared - shown)
    assert not missing, (
        "shared components with no live example in design/gallery.html:\n  "
        + "\n  ".join(missing))


def test_the_catalogue_uses_only_the_canonical_sheets(defined):
    """The catalogue has to be the real thing or it teaches a fiction.

    It loads `tokens.css` and `components.css` from beside it — the canonical
    files, not the distributed copies — so a change to the canon shows up here
    the moment it is made, with no sync step in between.
    """
    gallery = (ROOT / "design" / "gallery.html").read_text(encoding="utf-8")
    for sheet in ('href="tokens.css"', 'href="components.css"'):
        assert sheet in gallery, f"the catalogue no longer loads {sheet}"

    # Its own chrome is allowed one <style> block, and every rule in it is
    # prefixed `g-`. A component styled here rather than in components.css
    # would look right on this page and be missing everywhere else.
    chrome = re.search(r"<style>(.*?)</style>", gallery, re.S)
    assert chrome, "the catalogue lost its own chrome styles"
    own = {name for name in _classes_defined_in(chrome.group(1))
           if not name.startswith("g-")}
    assert not own, (
        f"the catalogue styles {sorted(own)} itself; a component belongs in "
        f"design/components.css, or it exists only on this page")


def test_every_class_the_catalogue_writes_resolves_to_a_rule():
    """`test_every_class_in_markup_resolves_to_a_rule` reads `_markup()`, the pages the
    extension and the web UI ship, and never the catalogue. Since #637 each token it
    shows is a class (`g-radius-sm`), and a class whose rule is gone renders the
    component's default -- a pill, for a chip -- while its label still names the token.

    Resolved against what this page loads -- the two canonical sheets and its own
    <style> block -- and not against `defined`, the union of every sheet: a class only
    extension/app.css defines renders as nothing here."""
    gallery = (ROOT / "design" / "gallery.html").read_text(encoding="utf-8")
    chrome = re.search(r"<style>(.*?)</style>", gallery, re.S)
    assert chrome, "the catalogue lost its own chrome styles"
    known = _classes_defined_in(chrome.group(1))
    for sheet in CANONICAL:
        known |= _classes_defined_in((ROOT / sheet).read_text(encoding="utf-8"))
    # Either quote: a single-quoted attribute is markup the page renders too.
    used = {name for _, attribute in re.findall(r"""class=(["'])(.*?)\1""", _live_markup(gallery))
            for name in attribute.split()}
    assert used, "the catalogue's markup carries no class at all; the pattern stopped matching"
    assert not used - known, (
        f"design/gallery.html writes classes no sheet it loads defines: {sorted(used - known)}")


def test_the_allow_list_cannot_grow_without_a_reason():
    """An allow-list with bare names becomes a place to hide mistakes. Every
    entry states why the class exists with no rule behind it; a name and an
    empty string is how this guard stops being a guard."""
    for name, reason in ALLOWED_WITHOUT_A_RULE.items():
        assert len(reason.split()) >= 5, (
            f"{name!r} is allowed without a rule but the reason is {reason!r}")


def test_the_ui_kit_holds_rules_and_no_plan():
    """A plan and its progress are milestones, and a gap is an issue, never a paragraph (#708).

    docs/UI-KIT.md held a section 6: items UI-0 to UI-4 with their status written in, one of
    them an open gap. The rules it carried now sit beside the code they govern, and what it
    recorded is in git and in #1058. This fails if a plan is written back in."""
    text = (ROOT / "docs" / "UI-KIT.md").read_text(encoding="utf-8")
    markers = [m.group(0).strip() for m in re.finditer(
        r"— \*(?:done|gap|first slice done)[^*\n]*\*|^#{2,3} UI-\d+\b.*$|^## \d+\. The plan\b.*$",
        text, re.M)]
    assert not markers, (
        f"docs/UI-KIT.md holds plan markers again: {markers}. A plan is a milestone, a gap "
        f"is an issue (CLAUDE.md, the mbi-record skill), and a rule goes beside its code.")



def test_the_design_system_teaches_one_colour_choice():
    """R-85 left one colour choice and #1040 keeps it, and design/ taught four for weeks
    after (#696): "identical under all four colour choices (Supabase, WhatsApp, GitHub,
    device)", a Device colours switch, and a palette example named `brand`, which is only
    an alias now. Prose is checked by nothing else, so the phrases that carried the old
    model are refused where the design system is written."""
    stale = re.compile(r"four colou?r|all four", re.IGNORECASE)
    found = [f"{path.relative_to(ROOT).as_posix()}:{number}"
             for path in sorted((ROOT / "design").rglob("*"))
             if path.suffix in {".css", ".js", ".html", ".svg", ".txt"}
             for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if stale.search(line)]
    assert not found, f"design/ still teaches more than one colour choice: {found}"

    # The catalogue and the web UI's settings page are where the choice is offered.
    for page in (ROOT / "design" / "gallery.html", ROOT / "scrapex" / "webui" / "templates" / "settings.html"):
        text = page.read_text(encoding="utf-8")
        assert not re.search(r"device\s+(?:theme\s+and\s+)?colou?rs?\b", text, re.IGNORECASE), (
            f"{page.relative_to(ROOT).as_posix()} still offers or names device colours, which R-85 removed")

    # The tiles, and the palettes the example names, are the registry's: one piece of
    # knowledge, held in design/appearance.js.
    registry = _palette_entries()
    expected = [(re.search(r'label: "([^"]+)"', entry).group(1),
                 re.search(r'description: "([^"]+)"', entry).group(1)) for entry in registry.values()]
    gallery = (ROOT / "design" / "gallery.html").read_text(encoding="utf-8")
    # A tile is any element whose class list holds the component, in any order and
    # beside its state classes (appearance.js adds is-active to the selected one).
    tile = re.compile(r"""class=["'](?:[^"']*\s)?appearance-palette-tile(?:\s[^"']*)?["']""")
    tiles = [re.search(r"<strong>([^<]+)</strong>\s*<small>([^<]+)</small>", markup).groups()
             for markup in tile.split(_live_markup(gallery))[1:]]
    assert tiles == expected, f"the catalogue's colour tiles {tiles} are not the registry's {expected}"
    named = re.findall(r"\[\s*[\"']([a-z-]+)[\"']\s*,\s*\{", gallery)
    assert named, "the catalogue's palette example is gone, or its shape changed"
    assert set(named) <= set(registry), (
        f"the catalogue's palette example names {sorted(set(named) - set(registry))}, "
        f"which the registry does not hold (aliases are not palettes)")
