"""The Finance cards' status box keeps its shape and its tone in forced colours (#2204 stage 5).

Forced colours drop the tone's background, so the box keeps a CanvasText border and its dot
is drawn in CanvasText, whatever the tone. And beside a title of two lines the detail is never
squeezed into a column one word wide: it keeps 8rem. Excel's longer detail goes below
the title even where the other boxes put theirs beside it.
"""
from __future__ import annotations

import pytest

pytest.importorskip("playwright")
from tests.test_panel_dom import browser, open_panel  # the fixtures

# Guards the extension's panel; see tests/test_the_extension_gate_is_complete.py.
pytestmark = pytest.mark.extension

BOXES = ["#finance-rate-state", "#fx-sheet-state"]
TONES = ["neutral", "positive", "loading", "error"]

#: The box, moved into view: the Finance view is not the first screen. Transitions off, so
#: no colour is read halfway through one.
PLACE = """([selector, tone]) => {
  const box = document.querySelector(selector);
  box.classList.remove('hidden');
  box.dataset.tone = tone;
  const holder = document.createElement('div');
  holder.style.width = '420px';
  holder.append(box);
  document.querySelector('main').prepend(holder);
  for (const el of [box, ...box.querySelectorAll('*')]) el.style.transition = 'none';
}"""

READ = """(selector) => {
  const probe = document.createElement('span'); document.body.append(probe);
  probe.style.color = 'CanvasText';
  const text = getComputedStyle(probe).color;
  probe.remove();
  const box = document.querySelector(selector);
  const b = getComputedStyle(box);
  const dot = getComputedStyle(box.querySelector('.finance-rate-state-dot'));
  return {text, border: [b.borderTopStyle, parseFloat(b.borderTopWidth), b.borderTopColor],
          dot: dot.backgroundColor};
}"""


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("tone", TONES)
@pytest.mark.parametrize("selector", [*BOXES, "#fx-sheet-excel", "#ds-sheet-excel"])
def test_in_forced_colours_the_box_has_a_border_and_its_dot_is_canvas_text(
        open_panel, selector, tone, scheme):
    page = open_panel()
    # At 430px and below all the boxes stack, even without Excel's own rule.
    page.set_viewport_size({"width": 480, "height": 800})
    page.emulate_media(forced_colors="active", color_scheme=scheme)
    assert page.evaluate("matchMedia('(forced-colors: active)').matches")
    page.evaluate(PLACE, [selector, tone])
    seen = page.evaluate(READ, selector)
    assert seen["border"] == ["solid", 1.0, seen["text"]], seen
    assert seen["dot"] == seen["text"], seen
    if selector.endswith("-excel"):
        # Where the detail is drawn, not align-items' word: Chromium 151 reads it back as
        # `flex-start` and 159 as `flow-start`.
        drawn = page.eval_on_selector(selector, """box => {
          const title = box.firstElementChild.getBoundingClientRect();
          const detail = box.lastElementChild.getBoundingClientRect();
          const style = getComputedStyle(box.lastElementChild);
          return {below: detail.top >= title.bottom, indent: detail.left - title.left,
                  maxWidth: style.maxWidth, textAlign: style.textAlign};
        }""")
        assert drawn == {"below": True, "indent": 0, "maxWidth": "none", "textAlign": "start"}


@pytest.mark.parametrize("selector", BOXES)
def test_a_long_title_never_squeezes_the_detail_below_8rem(open_panel, selector):
    page = open_panel()
    page.set_viewport_size({"width": 900, "height": 800})
    page.evaluate(PLACE, [selector, "neutral"])
    widths = page.evaluate("""(selector) => {
      const box = document.querySelector(selector);
      box.querySelector('strong').textContent =
        'A status title long enough to wrap onto a second line in this card';
      const detail = box.querySelector(':scope > span:last-child');
      // Short, as the box's details are: unguarded, it shrank to ~60px over two lines.
      detail.textContent = 'Checked 5 Oct';
      const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
      const r = detail.getBoundingClientRect();
      return {detail: r.width, lines: Math.round(r.height / parseFloat(getComputedStyle(detail).lineHeight)), rem};
    }""", selector)
    assert widths["detail"] >= 8 * widths["rem"] - 0.5, widths
    assert widths["lines"] == 1, widths
