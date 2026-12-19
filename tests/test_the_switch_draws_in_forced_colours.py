"""The panel's switch is seen in forced colours (#2205).

Windows high contrast discards backgrounds and box-shadows, and `.m3-switch` drew its
track and handle with nothing else: a sighted user saw no switch and no state. Its
forced-colours block draws the track with an outline and keeps system colours for the
handle and the on track. Each state is read from a real switch of the panel, rendered with
forced colours on, in both schemes: off, on, hovered either way, focused either way, and
disabled. Every colour a state paints must be a system colour, never a token that forced
colours would have replaced.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright")
from tests.test_panel_dom import browser, open_panel  # the fixtures

# Guards the extension's panel; see tests/test_the_extension_gate_is_complete.py.
pytestmark = pytest.mark.extension

#: A real switch of the panel's markup, the exchange-rate card's, moved into view: the
#: Finance view's switches sit under a disclosure that the first screen does not open.
SWITCH = "#google_finance_auto_refresh"

PLACE = """(selector) => {
  const row = document.querySelector(selector).closest('.m3-switch');
  row.id = 'switch-probe';
  document.querySelector('main').prepend(row);
  for (const el of row.querySelectorAll('*')) el.style.transition = 'none';
}"""

READ = """() => {
  const probe = document.createElement('span'); document.body.append(probe);
  const colour = (v) => { probe.style.color = ''; probe.style.color = v; return getComputedStyle(probe).color; };
  const system = {canvas: colour('Canvas'), text: colour('CanvasText'),
                  highlight: colour('Highlight'), highlightText: colour('HighlightText')};
  probe.remove();
  const track = document.querySelector('#switch-probe .m3-switch-track');
  const handle = track.querySelector('.m3-switch-handle');
  const t = getComputedStyle(track), h = getComputedStyle(handle);
  return {system,
          track: {outline: [t.outlineStyle, parseFloat(t.outlineWidth), t.outlineColor],
                  background: t.backgroundColor, shadow: t.boxShadow, opacity: t.opacity},
          handle: {background: h.backgroundColor, width: handle.getBoundingClientRect().width}};
}"""


@pytest.fixture()
def forced(open_panel):
    def opener(scheme: str):
        page = open_panel()
        page.emulate_media(forced_colors="active", color_scheme=scheme)
        page.evaluate(PLACE, SWITCH)
        page.mouse.move(0, 0)
        return page
    return opener


def _rgb(colour: str) -> tuple[float, ...]:
    """The colour's channels without its alpha."""
    return tuple(float(part) for part in colour[colour.index("(") + 1:-1].split(",")[:3])


def _set(page, on: bool) -> None:
    page.evaluate("""([selector, on]) => { document.querySelector(selector).checked = on; }""",
                  [SWITCH, on])


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_forced_colours_are_emulated_at_all(forced, scheme):
    """Without this, every other test here could pass against a page that never entered
    forced colours, and so prove nothing."""
    page = forced(scheme)
    assert page.evaluate("matchMedia('(forced-colors: active)').matches")


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_an_off_switch_draws_an_outlined_track_and_a_canvas_text_handle(forced, scheme):
    page = forced(scheme)
    _set(page, False)
    read = page.evaluate(READ)
    system = read["system"]
    assert read["track"]["outline"] == ["solid", 2.0, system["text"]], read
    assert read["handle"]["background"] == system["text"] != system["canvas"], read


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_an_on_switch_draws_a_highlight_track_and_a_highlight_text_handle(forced, scheme):
    page = forced(scheme)
    _set(page, True)
    read = page.evaluate(READ)
    system = read["system"]
    assert read["track"]["background"] == system["highlight"], read
    assert read["track"]["outline"][:2] == ["solid", 2.0], read
    assert read["track"]["outline"][2] == system["highlight"], read
    assert read["handle"]["background"] == system["highlightText"] != system["highlight"], read
    # The on track opts out of forced colours, so the theme's inset ring would be painted
    # as it is: a brand-coloured ring inside the Highlight track.
    assert read["track"]["shadow"] == "none", read


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_on_and_off_differ_in_more_than_the_handle_position(forced, scheme):
    """The state is read from colour as well as from where the handle sits: a track the
    same in both states leaves only a 1.125rem shift to tell them apart."""
    page = forced(scheme)
    _set(page, False)
    off = page.evaluate(READ)
    _set(page, True)
    on = page.evaluate(READ)
    assert off["track"]["background"] != on["track"]["background"], (off, on)
    assert off["handle"]["background"] != on["handle"]["background"], (off, on)


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("on", [False, True])
def test_a_hovered_switch_keeps_its_system_colours(forced, scheme, on):
    """The hover rules paint tokens (`--control-hover`, `--switch-track-hover`) and are
    more specific than the forced-colours block; on an on switch, whose track opts out of
    forced colours, a token would show through."""
    page = forced(scheme)
    _set(page, on)
    rest = page.evaluate(READ)
    page.hover(SWITCH, force=True)
    assert page.evaluate("""(s) => document.querySelector(s).matches(':hover')""", SWITCH)
    hovered = page.evaluate(READ)
    # Chromium keeps a forced background's alpha and replaces its colour, so the off
    # track's hover token computes as Canvas at the token's alpha: the colour is compared.
    assert _rgb(hovered["track"]["background"]) == _rgb(rest["track"]["background"]), (rest, hovered)
    assert hovered["track"]["outline"] == rest["track"]["outline"], (rest, hovered)
    assert hovered["handle"]["background"] == rest["handle"]["background"], (rest, hovered)
    if on:
        assert hovered["track"]["shadow"] == "none", hovered


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("on", [False, True])
def test_a_focused_switch_draws_its_ring_in_a_system_colour(forced, scheme, on):
    """The focus ring is a `color-mix` of `--focus`; on the on track, which opts out of
    forced colours, that mix would be painted as it is."""
    page = forced(scheme)
    _set(page, on)
    page.keyboard.press("Tab")  # keyboard modality, so programmatic focus is :focus-visible
    page.focus(SWITCH)
    assert page.evaluate("""(s) => document.querySelector(s).matches(':focus-visible')""", SWITCH)
    read = page.evaluate(READ)
    system = read["system"]
    style, width, colour = read["track"]["outline"]
    assert style == "solid" and width >= 2.0, read
    assert colour in (system["text"], system["highlight"]), read


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_a_disabled_switch_is_still_drawn(forced, scheme):
    """Disabled fades the track to .38 opacity; its outline and handle are still there."""
    page = forced(scheme)
    _set(page, False)
    page.evaluate("""(s) => { document.querySelector(s).disabled = true; }""", SWITCH)
    read = page.evaluate(READ)
    assert read["track"]["outline"][:2] == ["solid", 2.0], read
    assert float(read["track"]["opacity"]) > 0, read
    assert read["handle"]["width"] > 0, read


def test_without_forced_colours_the_switch_keeps_its_tokens(open_panel):
    """The block applies in forced colours only: the ordinary switch draws no outline."""
    page = open_panel()
    page.evaluate(PLACE, SWITCH)
    page.mouse.move(0, 0)
    read = page.evaluate(READ)
    assert read["track"]["outline"][0] == "none", read
