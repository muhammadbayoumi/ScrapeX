"""The Data page's grid, driven in a real browser.

Until now the only thing testing 3,000 lines of grid.js was `assert "..." in
script` — the file read as TEXT. That catches a renamed literal (it did, once)
and cannot catch a single behavioural regression: every defect the owner
reported was invisible to it.

These tests load the real grid.js against a fixture payload and ask the table
what it actually did. The fixture deliberately carries the shapes that broke:
space-padded names, a brand that is one space, a numeric column, Arabic names,
alphanumeric measurements, and a product name made of markup.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

playwright_api = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright_api.sync_playwright

import grid_harness as harness  # noqa: E402


# The values that caused real defects, kept together so a reader can see at a
# glance what this suite is defending.
PADDED_NAME = "                 Putty - 1 kg"
MARKUP_NAME = "<img src=x onerror=window.__pwned=1>"


def _payload() -> dict:
    def row(name, name_ar, price, unit, brand, observations, country, code, offer_id):
        return {
            "product_name": name, "product_name_ar": name_ar,
            "price": price, "currency": "SAR", "unit": unit,
            "brand": brand, "observations": observations,
            "country": country, "country_code_alpha2": code,
            "availability": "in_stock", "offer_id": offer_id,
            "tax_ref": 0, "product_link": "", "sku": f"SKU{offer_id}",
        }

    return {
        "source_key": "TESTSRC",
        "columns": [
            {"key": "product_name", "label": "Product name"},
            {"key": "product_name_ar", "label": "Product name (AR)"},
            {"key": "price", "label": "Price"},
            {"key": "unit", "label": "Unit"},
            {"key": "brand", "label": "Brand"},
            {"key": "observations", "label": "Observations"},
            {"key": "country_code_alpha2", "label": "Country code"},
            {"key": "availability", "label": "Availability"},
        ],
        "rows": [
            # A padded name. Sorted raw it files ahead of everything; the
            # product itself begins with P.
            row(PADDED_NAME, "معجون", 4.23, "2 kg", " ", 1, "Saudi Arabia", "SA", 1),
            row("Alpha cement", "أسمنت", 135.24, "10 kg", "AKS", 2, "Egypt", "EG", 2),
            row("Zinc sheet", "زنك", 9.66, "2.5 kg", "3M", 1, "Andorra", "AD", 3),
            {**row("Beta rebar", "حديد", 0.81, "", "", 2, "United Arab Emirates", "AE", 4),
             "availability": "no_longer_listed"},
        ],
        "tax_states": [{"tax_short": "Incl. 15%", "tax": "Includes VAT"}],
        "total": 4, "returned": 4, "truncated": False,
        "tree": None, "bilingual": {"product_name_ar": "product_name"},
        "moved_to_details": [],
    }


def _fields() -> dict:
    """What /api/fields answers: every column, and whether it is in the table."""
    return {"fields": [
        {"field_key": key, "display_name": label, "is_hidden": False}
        for key, label in [
            ("product_name", "Product name"), ("product_name_ar", "Product name (AR)"),
            ("price", "Price"), ("unit", "Unit"), ("brand", "Brand"),
            ("observations", "Observations"), ("country_code_alpha2", "Country code"),
        ]
    ]}


@pytest.fixture(scope="module")
def browser():
    """ONE driver and ONE Chromium for the file, which is what the other eight do.

    This fixture was module-scoped already, but the launch sat inside the closure it
    returned -- so `sync_playwright().start()` and `chromium.launch()` ran on every one
    of this file's 24 tests and the function-scoped `page` tore both down again. Only
    the temp directory was ever hoisted.

    It is the one browser file of nine that did that, and the cost is not its own: a
    driver and a browser process per test starves the machine while the rest of the
    suite runs beside it, which is the shape behind the 30-second Playwright timeouts
    recorded in #958, #976 and #1019 -- each in a DIFFERENT file, each passing alone.
    """
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        try:
            yield instance
        finally:
            instance.close()


@pytest.fixture(scope="module")
def page_factory(tmp_path_factory, browser):
    tmp = tmp_path_factory.mktemp("grid")
    # SERVED, because the grid's renderer is a module and file:// refuses modules.
    with harness.serve(tmp) as base:
        yield _opener(tmp, base, browser)


def _opener(tmp, base, browser):
    def open_grid(payload=None, *, expect_table=True, **kw):
        kw.setdefault("fields", _fields())
        # expect_table=False for a source with no rows: grid.js deliberately
        # never constructs a table for one, so waiting for the instance would
        # time out on the very case the test is about.
        target = harness.build_page(tmp, payload or _payload(), **kw)
        # A CONTEXT PER TEST, NOT A BROWSER. The isolation each test needs is a fresh
        # page with no shared storage; the process it runs in can be shared.
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()
        page.goto(f"{base}/{target.name}")
        if expect_table:
            # WAIT FOR ROWS, NOT FOR THE INSTANCE. An instance exists before its
            # first render, so a bare sleep was once the barrier actually doing
            # this job, and a machine slower than it ran every assertion against
            # an empty table.
            page.wait_for_function(
                "() => !!window.ScrapeXDataGrid"
                "  && !!ScrapeXDataGrid.find('#grid')"
                "  && document.querySelectorAll('#grid .dg-body .dg-row').length > 0")
        else:
            # Left as it was: for a source with no rows grid.js deliberately never
            # builds a table, so a row count is the wrong question here. This branch
            # was already a condition rather than a sleep.
            page.wait_for_function(
                "() => document.getElementById('grid-note')"
                "  && !document.getElementById('grid-note').hidden")
        return page, context

    return open_grid


@pytest.fixture
def page(page_factory):
    page, context = page_factory()
    yield page
    context.close()


def _sorted_names(page, field, direction):
    return page.evaluate(
        """([field, dir]) => {
            const t = ScrapeXDataGrid.find('#grid');
            t.setSort(field, dir);
            return t.getData('active').map(r => r[field]);
        }""",
        [field, direction],
    )


# ---- the record is the record ------------------------------------------------

def test_availability_spells_out_a_product_no_longer_listed(page):
    """His ruling on #1841: the row stays, marked. Spelled out, never colour alone,
    and the mark is what a complete crawl knows: not listed, not why."""
    badges = page.evaluate(
        "() => [...document.querySelectorAll('#grid .badge')]"
        ".map(b => [b.textContent.trim(), b.className])")
    assert ["No longer listed", "badge off"] in badges, badges
    assert ["In stock", "badge ok"] in badges, badges


def test_the_padded_name_is_delivered_and_kept_verbatim(page):
    """The grid must not tidy what the site published."""
    names = page.evaluate(
        "() => ScrapeXDataGrid.find('#grid').getData().map(r => r.product_name)")
    assert PADDED_NAME in names, "the captured value was altered before it arrived"
    brands = page.evaluate(
        "() => ScrapeXDataGrid.find('#grid').getData().map(r => r.brand)")
    assert " " in brands, "a brand published as a single space became something else"


def test_padding_decides_nothing_about_the_order(page):
    """The padded product sorts under P, not ahead of every row on the page."""
    ascending = _sorted_names(page, "product_name", "asc")
    assert [n.strip() for n in ascending] == [
        "Alpha cement", "Beta rebar", PADDED_NAME.strip(), "Zinc sheet"]
    # and the value that came back is still the padded one
    assert PADDED_NAME in ascending


def test_a_brand_of_one_space_is_offered_as_blank_not_as_a_value(page):
    """It is not a brand, so the filter must not list it as one."""
    values = page.evaluate("""() => {
        const col = document.querySelector('.dg-col[data-field="brand"]');
        col.querySelector('.material-filter-icon').parentElement.click();
        return [...document.querySelectorAll('.setfilter-row')].map(r => r.textContent);
    }""")
    assert "(Blanks)" in values
    assert " " not in values and "  " not in values


# ---- sorting -----------------------------------------------------------------

def test_a_numeric_column_sorts_numerically(page):
    assert _sorted_names(page, "price", "asc") == [0.81, 4.23, 9.66, 135.24]
    assert _sorted_names(page, "price", "desc") == [135.24, 9.66, 4.23, 0.81]


def test_a_measurement_column_sorts_by_its_number(page):
    """2 kg before 2.5 kg before 10 kg — not the text order 10, 2, 2.5."""
    units = [u for u in _sorted_names(page, "unit", "asc") if u]
    assert units == ["2 kg", "2.5 kg", "10 kg"]


def test_empties_sort_last_in_both_directions(page):
    assert _sorted_names(page, "unit", "asc")[-1] == ""
    assert _sorted_names(page, "unit", "desc")[-1] == ""


def test_arabic_sorts_by_arabic_collation(page):
    """أ ... not the order Unicode happens to store the letters in."""
    got = _sorted_names(page, "product_name_ar", "asc")
    want = page.evaluate(
        """(names) => names.slice().sort(
             new Intl.Collator(['ar','en'], {numeric: true}).compare)""",
        got,
    )
    assert got == want


def test_country_sorts_by_the_name_on_screen_not_the_hidden_code(page):
    """The cell reads "United Arab Emirates"; sorting on "AE" would put it second."""
    order = page.evaluate("""() => {
        const t = ScrapeXDataGrid.find('#grid');
        t.setSort('country_code_alpha2', 'asc');
        return t.getData('active').map(r => r.country);
    }""")
    assert order == ["Andorra", "Egypt", "Saudi Arabia", "United Arab Emirates"]


def test_the_sort_survives_a_rebuild(page):
    """Grouping rebuilds the table; it must not discard the chosen order."""
    before = page.evaluate("""() => {
        const t = ScrapeXDataGrid.find('#grid');
        t.setSort('price', 'asc');
        return t.getSorters().map(s => s.field + ':' + s.dir);
    }""")
    assert before == ["price:asc"]
    page.evaluate("""() => {
        const col = document.querySelector('.dg-col[data-field="brand"]');
        const b = col.querySelector('.material-menu-icon').parentElement;
        const r = b.getBoundingClientRect();
        const o = {bubbles:true, cancelable:true, button:0, buttons:1,
                   clientX:r.left+3, clientY:r.top+3, view:window};
        b.dispatchEvent(new MouseEvent('mousedown', o));
        b.dispatchEvent(new MouseEvent('mouseup', o));
        b.dispatchEvent(new MouseEvent('click', o));
        [...document.querySelector('.dg-menu').children]
          .find(x => /^Group by/.test(x.textContent)).click();
    }""")
    page.wait_for_timeout(700)
    after = page.evaluate(
        "() => ScrapeXDataGrid.find('#grid').getSorters().map(s => s.field+':'+s.dir)")
    assert after == ["price:asc"], "grouping threw the sort away"


# ---- markup is data, never code ---------------------------------------------

def test_a_group_header_renders_markup_as_text(page_factory):
    """A renderer that wrote a STRING group header through innerHTML ran it."""
    payload = _payload()
    payload["rows"][0]["product_name"] = MARKUP_NAME
    page, context = page_factory(payload)
    try:
        page.evaluate("""() => {
            const col = document.querySelector('.dg-col[data-field="product_name"]');
            const b = col.querySelector('.material-menu-icon').parentElement;
            const r = b.getBoundingClientRect();
            const o = {bubbles:true, cancelable:true, button:0, buttons:1,
                       clientX:r.left+3, clientY:r.top+3, view:window};
            b.dispatchEvent(new MouseEvent('mousedown', o));
            b.dispatchEvent(new MouseEvent('mouseup', o));
            b.dispatchEvent(new MouseEvent('click', o));
            [...document.querySelector('.dg-menu').children]
              .find(x => /^Group by/.test(x.textContent)).click();
        }""")
        page.wait_for_timeout(700)
        assert page.evaluate("() => window.__pwned") is None, "scraped markup ran"
        assert page.evaluate(
            "() => document.querySelectorAll('.dg-group img').length") == 0
        bands = page.evaluate(
            "() => [...document.querySelectorAll('.dg-group')].map(g => g.textContent)")
        assert any(MARKUP_NAME in b for b in bands), "the value should show as text"
    finally:
        context.close()


# ---- a control that can remove itself needs a door outside it ----------------

def test_the_columns_button_opens_the_chooser(page):
    """The header menu is carried by the columns the chooser can remove."""
    page.click("#grid-columns-button")
    page.wait_for_selector(".column-chooser", timeout=3000)
    assert page.is_visible(".column-chooser")


def test_the_columns_button_still_works_with_no_rows(page_factory):
    """A source with no rows still has columns to arrange."""
    payload = _payload()
    payload["rows"] = []
    payload["total"] = payload["returned"] = 0
    page, context = page_factory(payload, expect_table=False)
    try:
        page.click("#grid-columns-button")
        page.wait_for_selector(".column-chooser", timeout=3000)
        assert page.is_visible(".column-chooser")
    finally:
        context.close()


def test_header_filter_and_menu_are_keyboard_controls(page):
    """Real buttons: they tab, Enter presses them, and each says what it opens."""
    controls = page.evaluate("""() => {
        const column = document.querySelector('.dg-col[data-field="price"]');
        return [...column.querySelectorAll('.dg-header-button')]
          .map(control => ({
            tag: control.tagName,
            type: control.getAttribute('type'),
            label: control.getAttribute('aria-label'),
            menu: !!control.querySelector('.material-menu-icon'),
          }));
    }""")
    assert len(controls) == 2
    assert all(c["tag"] == "BUTTON" and c["type"] == "button" for c in controls)
    assert {c["label"] for c in controls} == {
        "Open filter for Price", "Open menu for Price"}

    page.focus('.dg-col[data-field="price"] .dg-header-menu')
    page.keyboard.press("Enter")
    page.wait_for_selector(".dg-menu", state="visible", timeout=3000)
    assert page.locator(".dg-menu").is_visible()
    # Escape closes it and hands the focus back to the button that opened it.
    page.keyboard.press("Escape")
    page.wait_for_selector(".dg-menu", state="detached", timeout=3000)
    assert page.evaluate(
        "() => document.activeElement.classList.contains('dg-header-menu')")


def test_escape_closes_a_menu_the_instant_it_opens(page):
    """CI pressed Escape faster than the menu armed its Escape listener, and the menu
    stayed open: the listener waited a turn, as only the outside-click one has to (the
    click that opened the menu is still travelling to the document). Pressed in the
    same turn as the menu opens, Escape must still close it."""
    still_open = page.evaluate("""() => {
        document.querySelector('.dg-col[data-field="price"] .dg-header-menu').click();
        const opened = !!document.querySelector('.dg-menu');
        document.activeElement.dispatchEvent(new KeyboardEvent(
          'keydown', {key: 'Escape', bubbles: true, cancelable: true}));
        return [opened, !!document.querySelector('.dg-menu')];
    }""")
    assert still_open == [True, False], (
        f"opened, then still open after Escape: {still_open}")


def test_the_pin_sub_menu_casts_a_sub_menus_shadow_over_its_menus(page):
    """Supabase's menu casts shadow-md and its sub-menu shadow-lg (dropdown-menu.tsx@86c813ec:87
    and :70). The renderer marks the sub-menu `dg-submenu`. This reads what each open menu
    computes, so a sub-menu drawn without its mark, or a first menu left open behind a
    second, turns it red (#1049)."""
    page.click('.dg-col[data-field="brand"] .dg-header-menu')
    page.wait_for_selector(".dg-menu", state="visible", timeout=3000)
    page.evaluate("""() => [...document.querySelector('.dg-menu').children]
        .find(x => x.textContent.trim() === 'Pin Column').click()""")
    page.wait_for_function("() => document.querySelectorAll('.dg-menu').length === 2",
                           timeout=3000)
    cast = page.evaluate("""() => {
        const token = (name) => {
          const probe = document.body.appendChild(document.createElement('div'));
          probe.style.boxShadow = `var(${name})`;
          const value = getComputedStyle(probe).boxShadow;
          probe.remove();
          return value;
        };
        return {
          md: token('--shadow-md'),
          lg: token('--shadow-lg'),
          menus: [...document.querySelectorAll('.dg-menu')].map((menu) => ({
            items: [...menu.querySelectorAll('.dg-menu-item')]
              .map((item) => item.textContent.trim()),
            shadow: getComputedStyle(menu).boxShadow,
          })),
        };
    }""")
    assert cast["md"] != cast["lg"], f"--shadow-md and --shadow-lg compute alike: {cast}"
    parent, child = cast["menus"]
    assert "Pin Column" in parent["items"] and "Pin Left" in child["items"], (
        f"expected the column menu, then its Pin sub-menu: {cast['menus']}")
    assert (parent["shadow"], child["shadow"]) == (cast["md"], cast["lg"]), (
        f"the column menu casts {parent['shadow']!r} and its Pin sub-menu "
        f"{child['shadow']!r}; Supabase's DropdownMenuContent casts shadow-md "
        f"({cast['md']!r}) and its DropdownMenuSubContent shadow-lg ({cast['lg']!r}).")


# ---- the footer must describe the table in front of you ----------------------

def test_the_footer_counts_the_rows_actually_shown(page):
    """dataFiltered fires before the filtered rows become the active set."""
    footer = page.evaluate("""() => {
        const t = ScrapeXDataGrid.find('#grid');
        t.setFilter([{field: 'price', test: (row) => row.price > 100}]);   // one row of four
        return null;
    }""")
    page.wait_for_timeout(300)
    shown, text = page.evaluate("""() => [
        ScrapeXDataGrid.find('#grid').getDataCount('active'),
        document.querySelector('.grid-footer-summary').textContent,
    ]""")
    assert shown == 1
    assert "TotalRows:1" in text.replace(" ", ""), (
        f"footer reported the previous state: {text!r}")


def _menu_item(page, field, pattern):
    """Open a column's three-dot menu and press the item whose text matches."""
    page.click(f'.dg-col[data-field="{field}"] .dg-header-menu')
    page.wait_for_selector(".dg-menu", state="visible", timeout=3000)
    page.evaluate(
        """(pattern) => [...document.querySelector('.dg-menu').children]
             .find(x => new RegExp(pattern).test(x.textContent)).click()""",
        pattern)


# ---- nesting must not take matching rows down with the branch ---------------

def test_filtering_while_nested_keeps_branches_that_hold_a_match(page):
    """A parent carries only the nested column, so it fails every other filter.

    Nested by Brand, the padded " " and the empty brand are one branch of two
    rows (Putty, Beta rebar); Alpha and Zinc stay flat. Filtering Observations
    to 2 must keep Alpha AND the branch, because Beta rebar inside it matches.
    """
    _menu_item(page, "brand", "^Nest rows by this column")
    page.wait_for_function(
        "() => document.querySelector('#grid .dg-tree-toggle') !== null", timeout=5000)
    kept = page.evaluate("""() => {
        const t = ScrapeXDataGrid.find('#grid');
        t.setFilter([{field: 'observations', test: (row) => String(row.observations) === '2'}]);
        return t.getDataCount('active');
    }""")
    assert kept == 2, "the filter dropped rows that match"


# ---- a column whose cell comes from elsewhere still groups ------------------

def test_grouping_by_a_derived_column_uses_what_the_cell_shows(page):
    """Country's field holds "AD"; the cell reads "Andorra"."""
    _menu_item(page, "country_code_alpha2", "^Group by")
    page.wait_for_function(
        "() => document.querySelectorAll('#grid .dg-group').length > 0", timeout=5000)
    # four distinct countries in the fixture, so a correct grouping is four bands
    groups = page.evaluate(
        "() => ScrapeXDataGrid.find('#grid').getGroups().map(g => g.getKey())")
    assert sorted(groups) == ["Andorra", "Egypt", "Saudi Arabia",
                              "United Arab Emirates"]


def test_expand_and_collapse_all_reach_every_group_level(page):
    """Two levels of bands: Expand All opens the inner bands too, and Collapse All
    closes them, so no level is left in the state the other one asked to leave."""
    _menu_item(page, "brand", "^Group by Brand")
    page.wait_for_function(
        "() => document.querySelectorAll('#grid .dg-group').length > 0", timeout=5000)
    _menu_item(page, "country_code_alpha2", "^Add Country code as Group Level 2")
    page.wait_for_function(
        "() => document.querySelectorAll('#grid .dg-group').length > 0", timeout=5000)
    drawn = """() => ({
        outer: document.querySelectorAll('#grid .dg-group[aria-level="1"]').length,
        inner: document.querySelectorAll('#grid .dg-group[aria-level="2"]').length,
        rows: document.querySelectorAll('#grid .dg-body .dg-row:not(.dg-group)').length,
    })"""
    # Four brands, as stored: " " and "" are two values to a band.
    assert page.evaluate(drawn) == {"outer": 4, "inner": 0, "rows": 0}

    _menu_item(page, "brand", "^Expand All Row Groups")
    page.wait_for_function(
        "() => document.querySelectorAll('#grid .dg-body .dg-row:not(.dg-group)').length === 4",
        timeout=5000)
    assert page.evaluate(drawn) == {"outer": 4, "inner": 4, "rows": 4}

    _menu_item(page, "brand", "^Collapse All Row Groups")
    page.wait_for_function(
        "() => document.querySelectorAll('#grid .dg-group[aria-level=\"2\"]').length === 0",
        timeout=5000)
    assert page.evaluate(drawn) == {"outer": 4, "inner": 0, "rows": 0}


def test_a_header_filter_narrows_the_rows_as_he_types_and_keeps_his_cursor(page):
    """The Datasets page puts a text filter under every column header. Typing narrows
    the rows at once, and the header redraws under the box he is typing in, so the
    box must keep the focus and the caret or every letter after the first is lost."""
    page.evaluate("""() => {
        const holder = document.createElement('div');
        holder.id = 'records';
        document.body.append(holder);
        new ScrapeXDataGrid(holder, {
          data: [{name: 'Alpha cement'}, {name: 'Beta rebar'}, {name: 'Alpine sand'}],
          columns: [{title: 'Name', field: 'name', headerFilter: 'input'}],
          height: '20rem',
        });
    }""")
    box = page.locator("#records .dg-header-input")
    box.click()
    page.keyboard.type("alp")
    page.wait_for_function(
        "() => document.querySelectorAll('#records .dg-body .dg-row').length === 2",
        timeout=5000)
    assert page.evaluate("""() => [document.activeElement.classList.contains('dg-header-input'),
                                    document.activeElement.value,
                                    document.activeElement.selectionStart]""") == [
        True, "alp", 3], "the box lost his place while the rows narrowed"
    assert sorted(page.locator("#records .dg-body .dg-row").all_inner_texts()) == [
        "Alpha cement", "Alpine sand"]


def test_wrapped_rows_are_placed_by_their_own_height(page_factory):
    """With Wrap Long Text on, a row is as tall as its text. Rows are placed one under
    the next by measured height, so a tall row must push the rest down rather than
    have them drawn over it."""
    payload = _payload()
    payload["rows"][1]["product_name"] = "A very long product name " * 12
    page, context = page_factory(
        payload,
        host_js="localStorage.setItem('scrapex-features-v2-TESTSRC', '{\"wrap\": true}');")
    try:
        page.wait_for_timeout(300)
        rows = page.evaluate("""() => [...document.querySelectorAll('#grid .dg-body .dg-row')]
            .sort((a, b) => a.dataset.index - b.dataset.index)
            .map((row) => { const box = row.getBoundingClientRect();
                            return [Math.round(box.top), Math.round(box.height)]; })""")
        assert len({height for _top, height in rows}) > 1, (
            f"the long name did not wrap, so this measures nothing: {rows}")
        for (top, height), (next_top, _next_height) in zip(rows, rows[1:]):
            assert abs(next_top - (top + height)) <= 1, f"a row overlaps or floats: {rows}"
    finally:
        context.close()


# ---- a dialog must always be closable ---------------------------------------

def test_the_chooser_can_be_closed_after_a_save_keeps_failing(page):
    """A server that is down must not hold the dialog shut."""
    # The LIST still loads; only storing a choice fails. Breaking both would
    # test an empty dialog instead of a dialog with unsaveable changes.
    page.evaluate("() => { window.__fetchFailures['POST /api/fields/'] = 500; }")
    page.click("#grid-columns-button")
    page.wait_for_selector(".column-chooser-row", timeout=3000)
    page.evaluate("""() => {
        const row = document.querySelector('.column-chooser-row input[type=checkbox]');
        row.checked = !row.checked;
        row.dispatchEvent(new Event('change', {bubbles: true}));
    }""")
    page.wait_for_timeout(400)
    assert page.evaluate(
        "() => window.__posts.some(p => p.path.includes('/api/fields/'))"), \
        "no save was attempted, so the test is not exercising a failed save"
    page.click(".column-chooser-close")
    page.wait_for_timeout(300)
    page.click(".column-chooser-close")
    page.wait_for_timeout(300)
    assert page.evaluate(
        "() => !document.querySelector('.column-chooser')"), "the dialog was trapped"


# ---- every link off this page opens someone else's site ---------------------

def test_outbound_links_carry_target_and_rel_together(page_factory):
    """target=_blank without rel=noopener hands the opened page a handle on this one.

    This also exercises externalLink() at all. The helper was introduced to
    remove six copies of the same two lines, and a bad rewrite left it calling
    ITSELF — infinite recursion — which every other test in this file sailed
    past, because none of them rendered a cell that builds a link.
    """
    payload = _payload()
    for i, row in enumerate(payload["rows"]):
        row["product_link"] = f"https://example.test/p/{i}"
    payload["columns"].append({"key": "product_link", "label": ""})
    page, context = page_factory(payload)
    try:
        links = page.evaluate("""() => [...document.querySelectorAll(
            '.dg-cell[data-field=product_link] a')].map(a => ({
                href: a.getAttribute('href'),
                target: a.getAttribute('target'),
                rel: a.getAttribute('rel'),
            }))""")
        assert links, "no product link was rendered at all"
        for link in links:
            assert link["target"] == "_blank"
            assert link["rel"] == "noopener noreferrer", link
            assert link["href"].startswith("https://example.test/")
    finally:
        context.close()


def test_only_an_http_address_is_drawn_as_a_product_link(page_factory):
    """product_link is scraped, and an href obeys whatever scheme it is handed.

    The renderer passed it to externalLink() unchecked while its two siblings in
    the same file parsed it first (#1044). The padded, mixed-case and tab-split
    variants are the ones a startsWith("javascript:") check lets through, and
    the relative path would resolve against the engine's own origin. Only the
    https row may draw an arrow, and no anchor on the page may carry another
    scheme.
    """
    payload = _payload()
    for offer_id in (5, 6):
        payload["rows"].append(dict(payload["rows"][1], product_name=f"Gamma {offer_id}",
                                    offer_id=offer_id, sku=f"SKU{offer_id}"))
    payload["total"] = payload["returned"] = len(payload["rows"])
    links = {
        1: "javascript:alert(1)",
        2: "  JaVaScRiPt:alert(1)  ",
        3: "java\tscript:alert(1)",
        # base64 because the harness inlines the payload into a <script>
        # element, which a literal closing script tag would end early.
        4: "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
        5: "/p/relative",
        6: "https://example.test/p/6",
    }
    for row in payload["rows"]:
        row["product_link"] = links[row["offer_id"]]
    payload["columns"].append({"key": "product_link", "label": ""})
    page, context = page_factory(payload)
    try:
        drawn = page.evaluate("""() => {
            const ids = ScrapeXDataGrid.find('#grid').getData('active').map(r => r.offer_id);
            const rows = [...document.querySelectorAll('#grid .dg-body .dg-row')]
              .sort((a, b) => a.dataset.index - b.dataset.index);
            return Object.fromEntries(rows.map((row, i) => {
                const a = row.querySelector('.dg-cell[data-field=product_link] a');
                return [ids[i], a ? a.getAttribute('href') : null];
            }));
        }""")
        assert drawn == {"1": None, "2": None, "3": None, "4": None, "5": None,
                         "6": "https://example.test/p/6"}
        schemes = page.evaluate(
            "() => [...document.querySelectorAll('a[href]')].map(a => a.protocol)")
        assert schemes and set(schemes) <= {"http:", "https:"}, schemes
    finally:
        context.close()


# ---- the harness stands in for source.html, so the two must agree ------------

def test_the_real_template_carries_every_id_the_grid_binds():
    template = (ROOT / "scrapex" / "webui" / "templates" / "source.html").read_text(
        encoding="utf-8")
    for element_id in harness.REQUIRED_IDS:
        assert f'id="{element_id}"' in template, (
            f"source.html has no #{element_id}; the harness would pass while the "
            f"real page failed")


# ---- the display time zone reaches the Data page too (spec 33), 2026-07-30 ---
#
# 6.7 names the Data page explicitly, and the record panel is where it keeps
# timestamps: the price timeline and the change feed. Both used to slice an
# instant down to ten characters by hand, so a period that opened at 22:30 UTC
# was filed under the 30th for a reader in Riyadh, where it was already the 31st.

OFFER_WITH_HISTORY = {
    "periods": [{"first_detected_at": "2026-07-30T22:30:00Z", "closed_at": None,
                 "price": 100.0, "currency": "SAR", "opened_because": "first_seen"}],
    "changes": [{"detected_at": "2026-07-30T22:30:00Z", "field_label": "price",
                 "display_previous": "90", "display_new": "100",
                 "display_change": "+10", "unit": ""}],
    # A calendar date, and the control in this test: it must NOT move.
    "observations": [{"business_date": "2026-07-30", "price": 100.0,
                      "currency": "SAR", "provenance": "observed"}],
    "attributes": [],
}


def test_the_record_panels_timestamps_follow_the_display_zone(page_factory):
    """The Data page converts an instant and leaves a business date alone."""
    page, context = page_factory(offer=OFFER_WITH_HISTORY)
    try:
        page.evaluate("() => window.ScrapeXTime.set('Asia/Riyadh')")
        opened = page.evaluate("""() => {
            document.querySelector('#grid .dg-body .dg-row .dg-select').click();
            return ScrapeXDataGrid.find('#grid').getSelectedRows().length;
        }""")
        assert opened == 1, "the row could not be selected, so no record opened"
        # Selecting a row opens the record card; the price timeline and the
        # change feed live behind its History button, which is where the two
        # converted instants are.
        page.click('#offer-panel [data-inspector-view="history"]')
        page.wait_for_selector("#offer-panel time[data-utc]", state="attached",
                               timeout=5000)

        # The price timeline is the card the History view opens on. The change
        # feed beside it is the same ScrapeXTime.node() call one section over;
        # what protects it from regressing is the static guard in
        # tests/test_display_time_zone.py, which refuses a hand-sliced instant
        # anywhere in grid.js at all.
        stamps = page.locator("#offer-panel time[data-utc]")
        assert stamps.count() >= 1, (
            "the price timeline rendered no converted instant at all")
        for index in range(stamps.count()):
            stamp = stamps.nth(index)
            assert stamp.get_attribute("data-utc") == "2026-07-30T22:30:00Z"
            assert stamp.get_attribute("title") == "Stored as 2026-07-30T22:30:00Z (UTC)"
            shown = stamp.text_content().strip()
            assert "31 July 2026" in shown or "31 Jul" in shown, (
                f"22:30Z is the 31st in Riyadh, so the day must move: {shown!r}")

        # The stored 30th is still readable on the very element that shows the
        # 31st, which is what keeps the conversion checkable (spec 33 6.12).
        # The business_date control — a calendar date must NOT move — is asserted
        # against the formatter directly in tests/test_panel_dom.py, since the
        # observations card lives in a section this view does not open.
        assert "2026-07-30T22:30:00Z" in page.inner_html("#offer-panel")
    finally:
        context.close()


# ---- the two capabilities the extension port is measured by, 2026-08-26 ------
#
# The plan that moves the source page into the extension proves its step 1 (the
# AR|EN toggle) and its step 3 (the record card's "Moved out of the table"
# section) through a DOM harness. Neither had a behavioural test on THIS surface,
# so there was no baseline for a port to be measured against:
#
#   * `grep -rn "grid-lang-toggle" tests/ tools/` returned nothing. The toggle
#     renders in this very harness -- `_payload()` has carried a non-empty
#     `bilingual` since the file was written -- and nobody had ever pressed it.
#   * `moved_to_details` is `[]` in EVERY rendered fixture in the repo: here at
#     :69 and twice in tests/test_tab_page_dom.py. The only non-empty assertions
#     are on the payload in Python, so the card below had never been drawn.
#
# A port whose gate is "the panel does what the engine does" needs the engine's
# half asserted first, or "correct" silently becomes "whatever the port did".

MOVED_OUT_OF_THE_TABLE = [{"key": "sku", "label": "SKU"}]


def test_a_column_moved_out_of_the_table_is_drawn_in_the_record_card(page_factory):
    """`R-45`: hiding a column MOVES it to the card. This draws the move.

    `sku` is the honest fixture for it -- it rides in every row of `_payload()`
    and is absent from `columns`, which is exactly the shape a hidden column has.
    """
    payload = _payload()
    payload["moved_to_details"] = MOVED_OUT_OF_THE_TABLE
    page, context = page_factory(payload, offer=OFFER_WITH_HISTORY)
    try:
        # The card is built only when a row is open: grid.js gates it on
        # `moved.length && openOfferRow`, so a non-empty list on its own draws
        # nothing and asserting on the payload could never have caught that.
        opened = page.evaluate("""() => {
            document.querySelector('#grid .dg-body .dg-row .dg-select').click();
            return ScrapeXDataGrid.find('#grid').getSelectedRows().length;
        }""")
        assert opened == 1, "the row could not be selected, so no record opened"

        # Under DETAILS, and this is the first thing the harness taught that
        # reading the source did not: grid.js pushes the card into
        # `detailSections.get("specifications")`, but "specifications" is a
        # SECTION inside the Details view rather than a view of its own. The
        # panel renders exactly two buttons -- details and history -- so a test
        # written from the source alone waits forever for a third.
        page.click('#offer-panel [data-inspector-view="details"]')
        page.wait_for_selector("#offer-panel", state="visible", timeout=5000)
        panel = page.inner_text("#offer-panel")

        # Case-insensitively: the heading is upper-cased by CSS, and `innerText`
        # reports the transformed text. A behavioural test must not go red
        # because a stylesheet changed its mind about capitals.
        assert "moved out of the table" in panel.lower(), (
            "a column was moved out of the table and the card did not say so; "
            f"the panel read: {panel[:400]!r}")
        # The VALUE, not just the heading: the card reads the key off the open
        # row (`openOfferRow[column.key]`), so a heading with an empty body is
        # the failure that looks like success. Row 0 carries offer_id 1.
        assert "SKU1" in panel, (
            "the moved column's heading drew but its value did not, so the card "
            f"is empty of the thing it exists to show; panel: {panel[:400]!r}")
    finally:
        context.close()


def test_an_empty_moved_list_draws_no_card_at_all(page_factory):
    """The control for the test above, and the state every other fixture is in.

    Without this the assertion above would pass just as well against a card that
    is always drawn, which is a different page from the one `R-45` asked for.
    """
    page, context = page_factory(offer=OFFER_WITH_HISTORY)
    try:
        page.evaluate(
            "() => document.querySelector('#grid .dg-body .dg-row .dg-select').click()")
        page.wait_for_selector("#offer-panel", state="visible", timeout=5000)
        # The SAME view the positive test reads, or this passes for the wrong
        # reason -- an absent card and an unopened section are indistinguishable
        # from outside, and asserting on the closed panel would be exactly the
        # weak assertion this pair of tests exists to replace.
        page.click('#offer-panel [data-inspector-view="details"]')
        page.wait_for_timeout(300)
        assert "moved out of the table" not in page.inner_text("#offer-panel").lower(), (
            "nothing was moved out of the table and the card drew anyway")
    finally:
        context.close()


def test_the_language_toggle_swaps_which_name_column_is_visible(page):
    """Step 1's subject: it changes VISIBILITY, and leaves the rows alone.

    The engine's toggle swaps which of the two name columns is shown rather than
    rewriting one column's contents, and that is the property the port has to
    keep: sort, filter and export each go on working against the column they
    name. So this asserts the swap AND that the row order did not move.
    """
    def visible():
        return page.evaluate("""() => {
            const t = ScrapeXDataGrid.find('#grid');
            return t.getColumns().filter(c => c.isVisible()).map(c => c.getField());
        }""")

    def order():
        return page.evaluate(
            "() => ScrapeXDataGrid.find('#grid').getData('active')"
            "  .map(r => r.offer_id)")

    page.wait_for_selector("#grid-lang-toggle", timeout=5000)
    before = order()
    assert "product_name" in visible(), "the table did not open on English names"

    page.click('#grid-lang-toggle .grid-lang-option[aria-label="Show Arabic fields"]')
    page.wait_for_function(
        """() => {
            const t = ScrapeXDataGrid.find('#grid');
            const c = t.getColumn('product_name_ar');
            return c && c.isVisible();
        }""", timeout=5000)
    after = visible()
    assert "product_name_ar" in after, "AR was pressed and the Arabic column stayed hidden"
    assert "product_name" not in after, (
        "AR was pressed and BOTH name columns are visible; the toggle is meant to "
        "swap them, not add one")
    assert order() == before, (
        "the language toggle reordered the table; it swaps a column's visibility "
        "and must not touch the rows")

    page.click('#grid-lang-toggle .grid-lang-option[aria-label="Show English fields"]')
    page.wait_for_function(
        """() => {
            const t = ScrapeXDataGrid.find('#grid');
            const c = t.getColumn('product_name');
            return c && c.isVisible();
        }""", timeout=5000)
    assert "product_name_ar" not in visible(), "EN was pressed and AR stayed visible"
    assert order() == before, "returning to English reordered the table"


def test_the_toggle_is_absent_rather_than_present_and_lying(page_factory):
    """No pairs means no control. `grid.js` returns early on an empty `bilingual`.

    Worth asserting because the panel's own `summarise` gets this wrong in the
    other direction -- it prints the word "bilingual" for `{}`, since an empty
    object is truthy in JS -- so the two surfaces do not agree today about what
    an empty pair set means.
    """
    payload = _payload()
    payload["bilingual"] = {}
    page, context = page_factory(payload)
    try:
        assert page.locator("#grid-lang-toggle").count() == 0, (
            "there are no bilingual pairs and the toggle rendered anyway, which "
            "offers the reader a control that cannot do anything")
    finally:
        context.close()


def test_a_promoted_site_named_column_is_one_column_in_both_languages(page_factory):
    """#1831 part (2). The switch uses the site's two names in `bilingual`
    to change the heading and the values together."""
    payload = _payload()
    payload["columns"] += [{"key": "Mounting Type", "label": "Mounting Type"},
                           {"key": "طريقة التركيب", "label": "طريقة التركيب"}]
    for row, english, arabic in zip(payload["rows"],
                                    ["Wall bracket", "Ceiling bracket", "", ""],
                                    ["حامل حائط", "حامل سقفي", "", ""]):
        row["Mounting Type"] = english
        row["طريقة التركيب"] = arabic
    payload["bilingual"]["طريقة التركيب"] = "Mounting Type"
    page, context = page_factory(payload)
    try:
        def visible():
            return page.evaluate("""() => {
                const t = ScrapeXDataGrid.find('#grid');
                return t.getColumns().filter(c => c.isVisible()).map(c => c.getField());
            }""")

        page.wait_for_selector("#grid-lang-toggle", timeout=5000)
        assert "Mounting Type" in visible(), "EN did not open on the English column"
        assert "طريقة التركيب" not in visible(), "EN left the Arabic twin visible"
        assert page.inner_text(
            '.dg-col[data-field="Mounting Type"] .dg-col-content') == "Mounting Type"
        assert page.inner_text(
            '.dg-cell[data-field="Mounting Type"]') == "Wall bracket"

        page.click('#grid-lang-toggle .grid-lang-option[aria-label="Show Arabic fields"]')
        page.wait_for_function(
            """() => {
                const t = ScrapeXDataGrid.find('#grid');
                const c = t.getColumn('طريقة التركيب');
                return c && c.isVisible();
            }""", timeout=5000)
        assert "Mounting Type" not in visible(), "AR left the English column visible"
        assert page.inner_text(
            '.dg-col[data-field="طريقة التركيب"] .dg-col-content') == "طريقة التركيب"
        assert page.inner_text(
            '.dg-cell[data-field="طريقة التركيب"]') == "حامل حائط"
    finally:
        context.close()


# ---- a width he dragged is his, across a reload ------------------------------
#
# grid.js keeps the widths he chose under `scrapex-grid-widths-v1-<source>`: it
# reads them once when the page loads and writes them when a column edge is
# dropped (the renderer's `columnResized`). Each test opens a fresh browser
# context, so a reload in the SAME context is the only way to see the stored
# value come back.

WIDTHS_KEY = "scrapex-grid-widths-v1-TESTSRC"


def _wait_for_rows(page):
    page.wait_for_function(
        "() => !!window.ScrapeXDataGrid"
        "  && !!ScrapeXDataGrid.find('#grid')"
        "  && document.querySelectorAll('#grid .dg-body .dg-row').length > 0")


def _header_widths(page):
    """Every data column's header as drawn, in CSS pixels."""
    return page.evaluate("""() => Object.fromEntries(
        [...document.querySelectorAll('#grid .dg-col[data-field]')]
          .map(c => [c.dataset.field, c.getBoundingClientRect().width]))""")


def _collect_errors(page):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    return errors


def _baseline_widths(page_factory):
    page, context = page_factory()
    try:
        return _header_widths(page)
    finally:
        context.close()


def test_a_dragged_column_comes_back_at_its_width_after_a_reload(page_factory):
    page, context = page_factory()
    try:
        errors = _collect_errors(page)
        natural = _header_widths(page)["brand"]
        handle = page.locator('#grid .dg-col[data-field="brand"] .dg-resize-handle')
        box = handle.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 60, y, steps=4)
        page.mouse.move(x + 160, y, steps=4)
        page.mouse.up()
        page.wait_for_timeout(100)
        dragged = _header_widths(page)["brand"]
        assert dragged >= natural + 140, f"the drag did not widen it: {natural} -> {dragged}"

        stored = page.evaluate(f"() => localStorage.getItem({WIDTHS_KEY!r})")
        assert stored is not None, "the dragged width was never saved"
        assert abs(json.loads(stored)["brand"] - dragged) <= 1, stored

        page.reload()
        _wait_for_rows(page)
        after = _header_widths(page)["brand"]
        assert abs(after - dragged) <= 1, (
            f"dragged to {dragged}, came back at {after} after a reload")
        assert not errors, errors
    finally:
        context.close()


@pytest.mark.parametrize("stored", [
    "not json {",
    '"a string"',
    "42",
    "[300, 400]",
    "null",
    '{"brand": -300, "price": "wide", "unit": null, "observations": 0,'
    ' "product_name": {"width": 400}, "country_code_alpha2": true}',
    # JSON has no NaN; an overflowing literal is how a non-finite number arrives.
    '{"brand": 1e999}',
], ids=["not-json", "string", "number", "array", "null", "bad-entries", "infinite"])
def test_a_corrupt_saved_width_is_ignored_and_the_grid_draws(page_factory, stored):
    baseline = _baseline_widths(page_factory)
    page, context = page_factory(
        host_js=f"localStorage.setItem({WIDTHS_KEY!r}, {json.dumps(stored)});")
    try:
        errors = _collect_errors(page)
        assert page.locator("#grid .dg-body .dg-row").count() == 4
        drawn = _header_widths(page)
        assert drawn.keys() == baseline.keys()
        for field, width in drawn.items():
            assert abs(width - baseline[field]) <= 1, (
                f"{stored!r} changed {field}: {baseline[field]} -> {width}")
        assert not errors, errors
    finally:
        context.close()


def test_a_good_width_beside_bad_ones_is_still_honoured(page_factory):
    page, context = page_factory(host_js=(
        f"localStorage.setItem({WIDTHS_KEY!r},"
        " JSON.stringify({brand: 300, price: -5, unit: 'wide', observations: null}));"))
    try:
        drawn = _header_widths(page)
        assert abs(drawn["brand"] - 300) <= 1, drawn
        data = {field: width for field, width in drawn.items() if not field.startswith("__")}
        assert all(width >= 128 for width in data.values()), drawn
    finally:
        context.close()


@pytest.mark.parametrize("value", [
    '[{"field": "brand", "width": 520, "visible": true}]',
    '{"brand": 520}',
], ids=["tabulator-shape", "widths-shape"])
def test_tabulators_old_layout_keys_are_not_read_as_widths(page_factory, value):
    """Tabulator kept its own column layout under `tabulator-scrapex-...`, which
    resetColumns still clears. The renderer that replaced it must not take a width
    from there, in Tabulator's own shape or in the shape the widths key holds."""
    baseline = _baseline_widths(page_factory)
    legacy = ("tabulator-scrapex-TESTSRC-columns", "tabulator-scrapex-TESTSRC-sort",
              "tabulator-scrapex-grid-v2-TESTSRC-columns",
              "tabulator-scrapex-grid-v3-TESTSRC-columns")
    page, context = page_factory(host_js="".join(
        f"localStorage.setItem({key!r}, {value!r});" for key in legacy))
    try:
        drawn = _header_widths(page)
        assert abs(drawn["brand"] - baseline["brand"]) <= 1, (
            f"an old Tabulator key set brand to {drawn['brand']}")
        assert page.evaluate(f"() => localStorage.getItem({WIDTHS_KEY!r})") is None
    finally:
        context.close()


# ---- the set filter, pressed the way he presses it ---------------------------
#
# Every filter test above calls setFilter() itself, so the path the owner takes
# -- the header's filter button, the popup's boxes, Apply -- had no test, and
# applyFilters() could read the stored field instead of what the cell shows and
# stay green. These open the real popup and read the table and the chip after.

def _filter_down_to(page, field, keep):
    """Open `field`'s set filter, untick everything, tick `keep`, press Apply."""
    page.click(f'#grid .dg-col[data-field="{field}"] .dg-header-button.dg-header-filter')
    page.wait_for_selector(".setfilter", state="visible", timeout=3000)
    page.locator(".setfilter-row.strong").click()          # (Select all) -> none
    assert page.locator(".setfilter .setfilter-count").inner_text() == (
        "0 of " + str(page.locator(".setfilter-row:not(.strong)").count()) + " selected")
    page.locator(".setfilter-row:not(.strong)", has_text=keep).click()
    page.locator(".setfilter-actions button", has_text="Apply").click()
    page.wait_for_selector(".setfilter", state="detached", timeout=3000)


def _shown_and_chips(page):
    return page.evaluate("""() => [
        ScrapeXDataGrid.find('#grid').getData('active').map(r => r.offer_id).sort(),
        [...document.querySelectorAll('#grid-chips .chip.pill')].map(c => c.textContent),
    ]""")


def test_the_set_filter_matches_the_country_name_the_cell_shows(page):
    """Country's field holds "EG"; the popup lists "Egypt", so Apply must match it."""
    _filter_down_to(page, "country_code_alpha2", "Egypt")
    shown, chips = _shown_and_chips(page)
    assert shown == [2], f"ticking Egypt kept {shown}"
    assert chips == ["Country code: is Egypt"], chips
    assert page.evaluate(
        "() => document.querySelector('.grid-footer-summary').textContent"
    ).replace(" ", "").startswith("TotalRows:1")


def test_the_set_filter_matches_a_padded_value_by_its_collapsed_entry(page_factory):
    """"  AKS  " and "AKS" are one entry in the list, so one tick keeps both rows."""
    payload = _payload()
    payload["rows"].append(dict(payload["rows"][1], product_name="Padded brand row",
                                brand="  AKS  ", offer_id=5, sku="SKU5"))
    payload["total"] = payload["returned"] = len(payload["rows"])
    page, context = page_factory(payload)
    try:
        _filter_down_to(page, "brand", "AKS")
        assert page.locator(".setfilter").count() == 0
        shown, chips = _shown_and_chips(page)
        assert shown == [2, 5], f"the padded AKS row was dropped: {shown}"
        assert chips == ["Brand: is AKS"], chips
        stored = page.evaluate(
            "() => ScrapeXDataGrid.find('#grid').getData('active').map(r => r.brand).sort()")
        assert stored == ["  AKS  ", "AKS"], "the filter altered the stored value"
    finally:
        context.close()


def test_the_set_filter_matches_a_numeric_column_as_text(page):
    """Every value in the popup is text; Observations holds numbers. 2 keeps two rows."""
    _filter_down_to(page, "observations", "2")
    shown, chips = _shown_and_chips(page)
    assert shown == [2, 4], f"ticking 2 kept {shown}"
    assert chips == ["Observations: is 2"], chips


def test_the_set_filters_search_ignores_case_and_narrows_the_choice(page):
    """The popup's own search box: mixed case finds the name, and Apply keeps it.

    grid.js has no "contains" text box of its own -- `active` only ever receives
    `{values}` from this popup (grid.js:643), so its `type: "like"` branch at
    :434 is reached by no control. This search box is the text the owner types.
    """
    page.click('#grid .dg-col[data-field="country_code_alpha2"] .dg-header-filter')
    page.wait_for_selector(".setfilter", state="visible", timeout=3000)
    page.fill(".setfilter input[type=search]", "sAUdi")
    listed = page.locator(".setfilter-row:not(.strong)").all_inner_texts()
    assert listed == ["Saudi Arabia"], listed
    page.locator(".setfilter-row:not(.strong)", has_text="Saudi Arabia").click()
    page.locator(".setfilter-actions button", has_text="Apply").click()
    page.wait_for_selector(".setfilter", state="detached", timeout=3000)
    shown, chips = _shown_and_chips(page)
    assert shown == [1], shown
    assert chips == ["Country code: is Saudi Arabia"], chips


# ---- the arrow column has no filter and no menu ------------------------------

def test_the_product_link_column_has_no_header_buttons(page_factory):
    payload = _payload()
    for i, row in enumerate(payload["rows"]):
        row["product_link"] = f"https://example.test/p/{i}"
    payload["columns"].append({"key": "product_link", "label": ""})
    page, context = page_factory(payload)
    try:
        header = page.locator('#grid .dg-col[data-field="product_link"]')
        assert header.count() == 1, "the product_link column was not drawn"
        assert header.locator(".dg-header-button").count() == 0, (
            "the arrow column offers a filter or a menu: " + header.inner_html())
        # the control: an ordinary column next to it does carry both
        assert page.locator(
            '#grid .dg-col[data-field="brand"] .dg-header-button').count() == 2
    finally:
        context.close()


# ---- the selection column ---------------------------------------------------

def test_the_select_column_is_a_narrow_fixed_select_all_box(page):
    header = page.locator('#grid .dg-col[data-field="__select"]')
    assert header.count() == 1, "row selection is on by default and drew no column"
    width = header.evaluate("el => el.getBoundingClientRect().width")
    assert abs(width - 44) <= 1, f"the select column is {width}px wide, not 44"
    assert header.locator(".dg-resize-handle").count() == 0
    box = header.locator("input[type=checkbox]")
    assert box.count() == 1, "the select column's header holds no select-all box"

    box.click()
    page.wait_for_function(
        "() => ScrapeXDataGrid.find('#grid').getSelectedRows().length === 4", timeout=3000)
    footer = page.evaluate(
        "() => document.querySelector('.grid-footer-summary').textContent")
    assert "Selected:4" in footer.replace(" ", ""), footer
    ticked = page.evaluate("""() => [...document.querySelectorAll(
        '#grid .dg-body .dg-row .dg-select')].map(b => b.checked)""")
    assert ticked == [True] * 4, ticked


# ---- nesting and grouping say where and how many -----------------------------

def _tree_toggle_fields(page):
    return page.evaluate("""() => [...document.querySelectorAll('#grid .dg-tree-toggle')]
        .map(t => t.closest('.dg-cell').dataset.field)""")


def test_the_tree_toggle_sits_in_the_nested_by_column(page):
    """Nested by Brand, the toggle is in Brand's cell, not the first column's."""
    _menu_item(page, "brand", "^Nest rows by this column")
    page.wait_for_function(
        "() => document.querySelector('#grid .dg-tree-toggle') !== null", timeout=5000)
    assert _tree_toggle_fields(page) == ["brand"]

    # Drag Price to the front: the first column changes, the toggle must not.
    header = page.locator('#grid .dg-col[data-field="price"] .grid-header-label')
    first = page.locator('#grid .dg-col[data-field="product_name"]')
    src, dst = header.bounding_box(), first.bounding_box()
    page.mouse.move(src["x"] + 3, src["y"] + src["height"] / 2)
    page.mouse.down()
    page.mouse.move(dst["x"] + 40, dst["y"] + dst["height"] / 2, steps=6)
    page.mouse.move(dst["x"] + 4, dst["y"] + dst["height"] / 2, steps=6)
    page.mouse.up()
    page.wait_for_function("""() => {
        const cols = [...document.querySelectorAll('#grid .dg-col[data-field]')]
          .map(c => c.dataset.field).filter(f => !f.startsWith('__'));
        return cols[0] === 'price';
    }""", timeout=3000)
    assert _tree_toggle_fields(page) == ["brand"]


def test_a_group_band_ends_with_its_count(page):
    _menu_item(page, "observations", "^Group by")
    page.wait_for_function(
        "() => document.querySelectorAll('#grid .dg-group').length > 0", timeout=5000)
    bands = page.evaluate(
        "() => [...document.querySelectorAll('#grid .dg-group')].map(g => g.textContent.trim())")
    assert sorted(bands) == ["1 (2)", "2 (2)"], bands


# ---- every header is drawn through the one label -----------------------------

def test_a_header_carries_the_grid_header_label(page):
    labels = page.evaluate("""() => Object.fromEntries(
        [...document.querySelectorAll('#grid .dg-col[data-field]')]
          .filter(c => !c.dataset.field.startsWith('__'))
          .map(c => [c.dataset.field,
                     (c.querySelector('.grid-header-label') || {}).textContent ?? null]))""")
    assert labels["brand"] == "Brand", labels
    assert labels["country_code_alpha2"] == "Country code", labels
    assert all(v is not None for v in labels.values()), labels


# ---- #1828: what Choose Columns lists, what a key does there, what a moved line reads --
#
# Round 7's review measured each of these on his rows, and no test caught one of them.

def _open_chooser(page, ready):
    page.click("#grid-columns-button")
    page.wait_for_selector(ready, timeout=3000)


def _drawn(page, zone):
    """The rows a zone of Choose Columns draws, top to bottom."""
    return page.eval_on_selector_all(
        f'[data-zone-body="{zone}"] .column-chooser-row',
        "rows => rows.map(row => row.dataset.field)")


def _orders(page):
    return [post["body"]["order"] for post in page.evaluate("() => window.__posts")
            if (post["body"] or {}).get("order")]


def test_one_arrow_press_moves_a_row_past_the_row_drawn_beside_it(page_factory):
    """A key the dialog does not draw sits between two it does in the saved order, because
    a publish registers every column it exported. Arrow Down stepped to that key, so a
    press saved an order and moved nothing he could see: on MADAR, 80 presses and 80
    saves moved «Brand» one row."""
    fields = {"fields": [
        {"field_key": key, "display_name": label, "is_hidden": False}
        for key, label in [("product_name", "Product name"),
                           ("kept_for_the_export", "Kept for the export"),
                           ("price", "Price"), ("unit", "Unit")]]}
    page, context = page_factory(fields=fields)
    try:
        _open_chooser(page, '.column-chooser-row[data-field="unit"]')
        assert _drawn(page, "table") == ["product_name", "price", "unit"]

        page.focus('.column-chooser-row[data-field="product_name"] .column-chooser-handle')
        page.keyboard.press("ArrowDown")
        page.wait_for_function("() => window.__posts.length === 1", timeout=3000)
        assert _drawn(page, "table") == ["price", "product_name", "unit"]
        # The key he cannot see keeps its place among the others.
        assert _orders(page) == [["kept_for_the_export", "price", "product_name", "unit"]]
        focused = page.evaluate(
            "() => document.activeElement.closest('.column-chooser-row').dataset.field")
        assert focused == "product_name", "focus left the row it moved"

        page.keyboard.press("ArrowUp")
        page.wait_for_function("() => window.__posts.length === 2", timeout=3000)
        assert _drawn(page, "table") == ["product_name", "price", "unit"]
        assert _orders(page)[1] == ["kept_for_the_export", "product_name", "price", "unit"]

        # At either end of the list there is no row to pass, and nothing is saved.
        page.keyboard.press("ArrowUp")
        page.focus('.column-chooser-row[data-field="unit"] .column-chooser-handle')
        page.keyboard.press("ArrowDown")
        page.wait_for_timeout(300)
        assert len(_orders(page)) == 2, _orders(page)
    finally:
        context.close()


# Two rows in each list of Choose Columns: «In the table» draws product_name and price,
# «In the details» draws brand and observations.
_TWO_LISTS = {"fields": [
    {"field_key": key, "display_name": label, "is_hidden": hidden}
    for key, label, hidden in [("product_name", "Product name", False),
                               ("brand", "Brand", True),
                               ("price", "Price", False),
                               ("observations", "Observations", True)]]}


def test_one_arrow_press_in_the_details_moves_a_row_past_the_row_drawn_beside_it(
        page_factory):
    """The same press in «In the details». The handler promises one move he can see per
    press in either list, and only «In the table» was ever pressed, so a press that read
    the table's rows for a details row passed (#2140's merge gate).

    What is drawn is read before the save is awaited: `moveField` redraws before the
    handler returns, so a press that moves nothing fails on what he sees, not on a wait
    for a save that never comes."""
    page, context = page_factory(fields=_TWO_LISTS)
    try:
        _open_chooser(page, '.column-chooser-row[data-field="observations"]')
        assert _drawn(page, "details") == ["brand", "observations"]

        page.focus('.column-chooser-row[data-field="brand"] .column-chooser-handle')
        page.keyboard.press("ArrowDown")
        assert _drawn(page, "details") == ["observations", "brand"]
        assert _drawn(page, "table") == ["product_name", "price"]
        focused = page.evaluate(
            "() => document.activeElement.closest('.column-chooser-row').dataset.field")
        assert focused == "brand", "focus left the row it moved"
        page.wait_for_function("() => window.__posts.length === 1", timeout=3000)
        assert _orders(page) == [["product_name", "price", "observations", "brand"]]

        page.keyboard.press("ArrowUp")
        assert _drawn(page, "details") == ["brand", "observations"]
        page.wait_for_function("() => window.__posts.length === 2", timeout=3000)
        assert _orders(page)[1] == ["product_name", "price", "brand", "observations"]
    finally:
        context.close()


def test_a_press_at_either_end_of_either_list_saves_nothing(page_factory):
    """The handler's promise: a press at either end of the list saves nothing. The table
    test presses both ends with nothing under «In the details», so a press that stepped
    through the rows of both lists passed it. That press saved an order and moved nothing
    he could see, as main's handler did (#2140's re-check, J21b). Here both lists hold
    rows, and each end of each list is pressed."""
    page, context = page_factory(fields=_TWO_LISTS)
    try:
        _open_chooser(page, '.column-chooser-row[data-field="observations"]')
        for key, press in [("brand", "ArrowUp"), ("observations", "ArrowDown"),
                           ("product_name", "ArrowUp"), ("price", "ArrowDown")]:
            page.focus(f'.column-chooser-row[data-field="{key}"] .column-chooser-handle')
            page.keyboard.press(press)
        assert _drawn(page, "details") == ["brand", "observations"]
        assert _drawn(page, "table") == ["product_name", "price"]

        # One press that does move is the barrier, not a timer: each save waits for the
        # one before it, so when this press's save is recorded, any save an end press
        # made was recorded first.
        page.focus('.column-chooser-row[data-field="brand"] .column-chooser-handle')
        page.keyboard.press("ArrowDown")
        assert _drawn(page, "details") == ["observations", "brand"]
        page.wait_for_function(
            "() => window.__posts.some(post => post.body && post.body.order"
            " && post.body.order.join() === 'product_name,price,observations,brand')",
            timeout=3000)
        assert _orders(page) == [["product_name", "price", "observations", "brand"]]
    finally:
        context.close()


def test_a_promoted_detail_he_hid_stays_listed_under_the_details(page_factory):
    """He ticked a detail, a publish registered it, and he unticked «Keep … in the
    table». It is still a column of the table, and the record still shows it as a detail,
    so the dialog lists it under «In the details», where ticking it brings it back. It
    was in neither list; main lists it there. A key kept only for the export stays out,
    hidden or not: its control is the panel's Columns list."""
    payload = _payload()
    payload["hidden_promoted"] = [{"key": "Colour", "label": "Colour"}]
    fields = _fields()
    fields["fields"] += [
        {"field_key": "Colour", "display_name": None, "original_name": "Colour",
         "label": "Colour", "is_hidden": True},
        {"field_key": "kept_for_the_export", "display_name": None,
         "original_name": "kept_for_the_export", "label": "kept_for_the_export",
         "is_hidden": True},
    ]
    page, context = page_factory(payload, fields=fields)
    try:
        _open_chooser(page, '.column-chooser-row[data-field="Colour"]')
        assert _drawn(page, "details") == ["Colour"]
        box = '.column-chooser-row[data-field="Colour"] input[type=checkbox]'
        assert page.get_attribute(box, "aria-label") == "Keep Colour in the table"
        page.check(box)
        page.wait_for_function("() => window.__posts.length === 1", timeout=3000)
        assert page.evaluate("() => window.__posts[0].body") == {
            "field_key": "Colour", "hidden": False}
        assert "Colour" in _drawn(page, "table") and _drawn(page, "details") == []
    finally:
        context.close()


def test_a_moved_line_reads_what_its_cell_reads(page_factory):
    """Each line of «Moved out of the table» is drawn by its column's own cell formatter,
    so it reads what the cell reads: «In stock», not the stored «in_stock»; the country
    beside its code; the price with its currency and unit; the tax state Tax prints in
    place of its empty field. A blank cell reads «—» on the card. And it keeps what the
    cell drew: the badge, and the code beside the country."""
    moved = [{"key": "availability", "label": "Availability"},
             {"key": "country_code_alpha2", "label": "Country code"},
             {"key": "price", "label": "Price"},
             {"key": "tax", "label": "Tax"},
             {"key": "brand", "label": "Brand"}]
    keys = [column["key"] for column in moved]

    drawn = _payload()
    drawn["columns"] = [c for c in drawn["columns"] if c["key"] not in keys] + moved
    page, context = page_factory(drawn)
    try:
        cells = page.evaluate("""(keys) => Object.fromEntries(keys.map((key) => [key,
            document.querySelector(`#grid .dg-body .dg-row[data-index="0"]
                                    .dg-cell[data-field="${key}"]`).innerText]))""", keys)
    finally:
        context.close()

    hidden = _payload()
    hidden["columns"] = [c for c in hidden["columns"] if c["key"] not in keys]
    hidden["moved_to_details"] = moved
    page, context = page_factory(hidden, offer=OFFER_WITH_HISTORY)
    try:
        page.evaluate("""() => document.querySelector(
            '#grid .dg-body .dg-row[data-index="0"] .dg-select').click()""")
        page.click('#offer-panel [data-inspector-view="details"]')
        page.wait_for_selector("#offer-panel .spec-row", timeout=5000)
        lines = page.evaluate("""() => {
            const card = [...document.querySelectorAll('#offer-panel .record-card')]
              .find((box) => /moved out of the table/i.test(box.textContent));
            return Object.fromEntries([...card.querySelectorAll('.spec-row')].map((row) =>
              [row.querySelector('dt').textContent, row.querySelector('dd').innerText]));
        }""")
        kept = page.evaluate("""() => {
            const card = [...document.querySelectorAll('#offer-panel .record-card')]
              .find((box) => /moved out of the table/i.test(box.textContent));
            const value = (label) => [...card.querySelectorAll('.spec-row')]
              .find((row) => row.querySelector('dt').textContent === label)
              .querySelector('dd');
            return {
              badge: (value('Availability').querySelector('.badge.ok') || {}).textContent
                     || null,
              code: (value('Country code').querySelector('.code') || {}).textContent || null,
            };
        }""")
    finally:
        context.close()

    assert lines["Availability"] == "In stock", lines
    # The elements, because the text cannot tell: a line copied as text reads
    # «Saudi ArabiaSA» exactly as the drawn one does (#2140's merge gate).
    assert kept == {"badge": "In stock", "code": "SA"}, kept
    for column in moved:
        cell = cells[column["key"]]
        expected = cell if cell.strip() else "—"
        assert lines[column["label"]] == expected, (column["key"], cell, lines)


def _promotable(*rows):
    return {"attributes": [
        {"attribute_code": code, "label": label, "products": 2, "of_products": 3,
         "promoted": False, **extra}
        for code, label, extra in rows]}


def _promote_heads(page):
    """Each promotable row's name, and the heading and sentence of the list it sits in."""
    return page.evaluate("""() => Object.fromEntries(
        [...document.querySelectorAll('.column-chooser-promote-row')].map((row) => {
          const zone = row.closest('[data-zone="promote"]');
          return [row.querySelector('.column-chooser-name').textContent,
                  zone.querySelector('h3').textContent + ' | ' +
                  zone.querySelector('p').textContent];
        }))""")


def test_each_kind_of_fact_he_can_promote_sits_under_its_own_sentence(page_factory):
    """A tick does a different thing to each kind, so each has its own list and the one
    sentence true of its rows: a detail becomes a column of the table and the export; a
    filter the shop offers is a column of the export already and joins the table; an
    axis joins the export only. One sentence for all three promised a filter the export
    it already had, and an axis a table column it never gets."""
    promotable = _promotable(
        ("colour", "Colour", {"by_the_site": False, "kind": "detail"}),
        ("shipping", "Shipping Method", {"by_the_site": True, "kind": "detail"}),
        ("axis:Size", "Size", {"by_the_site": False, "kind": "axis"}))
    page, context = page_factory(promotable=promotable)
    try:
        _open_chooser(page, ".column-chooser-promote-row")
        page.wait_for_function(
            "() => document.querySelectorAll('.column-chooser-promote-row').length === 3")
        heads = _promote_heads(page)
        assert heads["Colour"].startswith("Details you can promote | "), heads
        assert "a column of the table and the export" in heads["Colour"], heads
        assert heads["Shipping Method"].startswith("Site filters you can promote | "), heads
        assert "The export has each as a column already" in heads["Shipping Method"], heads
        assert "take it out of the table, and the export keeps it" in heads["Shipping Method"]
        assert heads["Size"].startswith("Variation axes you can promote | "), heads
        assert "a column of the export" in heads["Size"], heads
        assert "The table draws no axis as a column" in heads["Size"], heads
    finally:
        context.close()


def test_a_source_with_one_kind_of_fact_draws_one_list(page_factory):
    """SIKA publishes details and no filter or axis, so the dialog draws one list. A row
    without `kind`, as an older engine answers, is a detail."""
    page, context = page_factory(
        promotable=_promotable(("colour", "Colour", {"by_the_site": False})))
    try:
        _open_chooser(page, ".column-chooser-promote-row")
        shown = page.eval_on_selector_all(
            '[data-zone="promote"]', "zones => zones.filter(z => !z.hidden)"
            ".map(z => z.querySelector('h3').textContent)")
        assert shown == ["Details you can promote"], shown
    finally:
        context.close()


PROMOTE_FAILED = ("Could not load the details, site filters and variation axes you can "
                  "promote. To try again, close Choose Columns and open it again.")


#: Holds the dialog's two reads, the columns and what he can promote, until the test
#: releases each, and marks each settled once the dialog has handled its answer: a
#: timeout runs only after every promise callback the answer queued.
HOLD_THE_TWO_READS = """(reject) => {
    const answer = window.fetch;
    window.__held = {};
    window.__settled = {};
    window.fetch = (url, options) => {
      const path = String(url);
      const get = !(options && options.method && options.method !== 'GET');
      const kind = !get ? null : path.includes('/api/promotable/') ? 'promotable'
        : path.includes('/api/fields/') ? 'columns' : null;
      if (!kind) return answer(url, options);
      return new Promise((resolve, fail) => {
        const settle = () => setTimeout(() => { window.__settled[kind] = true; }, 0);
        window.__held[kind] = () => {
          if (kind === 'promotable' && reject) {
            fail(new TypeError('Failed to fetch'));
            settle();
            return;
          }
          answer(url, options).then(resolve, fail).then(settle, settle);
        };
      });
    };
}"""


@pytest.mark.parametrize("first", ["columns", "promotable"])
@pytest.mark.parametrize("failure", ["500", "rejected"])
def test_a_failed_read_of_what_he_can_promote_says_so_in_the_dialog(page_factory, failure,
                                                                   first):
    """The promote lists are the only control for each site facet the table no longer
    draws (#1828), so a read that fails says so. A 500 read as an empty list and a
    rejection hid the lists, and both left the dialog saying nothing (#2140's merge
    gate). The columns' own read can answer before it or after it, and the sentence
    stands either way."""
    page, context = page_factory(
        promotable=_promotable(("gangs", "Gangs", {"by_the_site": True})))
    try:
        if failure == "500":
            page.evaluate("() => { window.__fetchFailures['/api/promotable/'] = 500; }")
        page.evaluate(HOLD_THE_TWO_READS, failure == "rejected")
        page.click("#grid-columns-button")
        page.wait_for_function("() => window.__held.columns && window.__held.promotable",
                               timeout=3000)
        for kind in (first, "promotable" if first == "columns" else "columns"):
            page.evaluate("(kind) => window.__held[kind]()", kind)
            page.wait_for_function("(kind) => window.__settled[kind]", arg=kind,
                                   timeout=3000)

        assert page.text_content(".column-chooser-status") == PROMOTE_FAILED
        assert page.eval_on_selector_all(".column-chooser-row", "r => r.length") > 0
        assert page.eval_on_selector_all(
            '[data-zone="promote"]', "zones => zones.every(z => z.hidden)")
        assert page.eval_on_selector_all(".column-chooser-promote-row", "r => r.length") == 0
    finally:
        context.close()


# ---- #1828: the card holds what the table leaves ----------------------------------
#
# The engine names a section for each column it sends to the card
# (tests/test_a_column_he_sends_to_the_card.py); these draw where each one lands.

CARD_COLUMNS = [
    {"key": "stock_quantity", "label": "Stock count", "section": "Store"},
    {"key": "minimum_quantity", "label": "Minimum quantity", "section": "Store"},
    {"key": "price_min", "label": "Lowest price", "section": "History"},
    {"key": "price_max", "label": "Highest price", "section": "History"},
    {"key": "sku", "label": "SKU", "section": ""},
]


def _sent_to_the_card(columns=CARD_COLUMNS, **values):
    """A table that left `columns` to the card, its first row filling `values`."""
    payload = _payload()
    keys = {column["key"] for column in columns}
    payload["columns"] = [c for c in payload["columns"] if c["key"] not in keys]
    payload["moved_to_details"] = [dict(column) for column in columns]
    payload["rows"][0].update(values)
    return payload


def _open_record(page, view):
    page.evaluate("""() => document.querySelector(
        '#grid .dg-body .dg-row[data-index="0"] .dg-select').click()""")
    page.click(f'#offer-panel [data-inspector-view="{view}"]')
    page.wait_for_selector("#offer-panel .record-inspector-nav-section", timeout=5000)


def _sections(page):
    """The section buttons the open view's rail draws, by name."""
    return page.eval_on_selector_all(
        "#offer-panel .record-inspector-nav-section",
        "buttons => buttons.map(button => button.getAttribute('aria-label'))")


def _cards(page, section):
    """Each card the named section draws: its title, its lines and its footer."""
    drawn = _sections(page)
    assert section in drawn, f"no {section} section in {drawn}"
    page.click(f'#offer-panel .record-inspector-nav-section[aria-label="{section}"]')
    return page.evaluate("""() => [...document.querySelectorAll(
            '#offer-panel .record-inspector-content .record-card')].map((box) => ({
        title: (box.querySelector('.record-card-title') || {}).textContent || '',
        lines: Object.fromEntries([...box.querySelectorAll('.spec-row')].map((row) =>
            [row.querySelector('dt').textContent, row.querySelector('dd').innerText])),
        foot: (box.querySelector('.record-card-foot') || {}).textContent || null,
    }))""")


def test_each_moved_column_lands_in_the_card_its_section_names(page_factory):
    """Rows 2, 10 and 11. A store fact he sent to the card is in «This offer», under
    Store; a price fact is in «Price range», a History section of its own, with its
    currency and unit; a column he hid himself names no section and is in «Moved out of
    the table». Each is on one card only."""
    payload = _sent_to_the_card(stock_quantity=7, minimum_quantity=5,
                                price_min=4.0, price_max=4.5)
    page, context = page_factory(payload, offer=OFFER_WITH_HISTORY)
    try:
        _open_record(page, "details")
        details = _sections(page)
        store = {card["title"]: card["lines"] for card in _cards(page, "Store")}
        specifications = {card["title"]: card["lines"]
                          for card in _cards(page, "Specifications")}
        page.click('#offer-panel [data-inspector-view="history"]')
        history = _sections(page)
        ranges = {card["title"]: card["lines"] for card in _cards(page, "Price range")}
    finally:
        context.close()

    assert "Store" in details and "Specifications" in details
    assert store == {"This offer": {"Stock count": "7", "Minimum quantity": "5"}}
    assert specifications == {"Moved out of the table": {"SKU": "SKU1"}}
    assert history[:2] == ["Price history", "Price range"], history
    assert list(ranges) == ["Price range"]
    assert ranges["Price range"] == {"Lowest price": "4 SAR / 2 kg",
                                     "Highest price": "4.5 SAR / 2 kg"}


def test_no_price_range_section_when_no_price_fact_left_the_table(page_factory):
    """The rail draws a section only for cards it holds, so a source whose price facts
    stay in the table, or that has none, gets no empty «Price range»."""
    store_only = [column for column in CARD_COLUMNS if column["section"] == "Store"]
    page, context = page_factory(_sent_to_the_card(store_only, stock_quantity=7),
                                 offer=OFFER_WITH_HISTORY)
    try:
        _open_record(page, "history")
        assert "Price range" not in _sections(page)
    finally:
        context.close()


OBSERVED = [{"business_date": f"2026-07-{30 - n}", "price": 100.0 - n, "currency": "SAR",
             "provenance": "observed"} for n in range(2)]


@pytest.mark.parametrize("listed, total, foot", [
    (2, 330, "Showing the latest 2 of 330 observations"),
    (2, 3, "Showing the latest 2 of 3 observations"),
    (1, 2, "Showing the latest 1 of 2 observations"),
    (2, 2, None),     # every observation is listed, so there is nothing to say
    (2, None, None),  # an engine older than the count sends none, and none is guessed
])
def test_the_observations_card_says_how_many_it_does_not_list(page_factory, listed,
                                                              total, foot):
    """Row 7. The card lists the latest 200 observations and the engine counts them all,
    so where the list stops short the footer says so, naming what it counts."""
    offer = {**OFFER_WITH_HISTORY, "observations": OBSERVED[:listed]}
    if total is not None:
        offer["observations_total"] = total
    page, context = page_factory(offer=offer)
    try:
        _open_record(page, "history")
        cards = _cards(page, "Observations")
    finally:
        context.close()

    assert [card["foot"] for card in cards] == [foot]


def test_the_observations_footer_stays_outside_the_list_it_counts(page_factory):
    """The footer counts the list, so it sits outside the card's scrolling body and stays
    in view while the list scrolls, as Supabase's CardFooter does. A footer appended to
    the body passed both footer tests (#2140's merge gate); on his warehouse, 163 offers
    have more than 200 observations, and the sentence would sit below the 200th row."""
    many = [{"business_date": f"2026-{1 + n // 28:02d}-{1 + n % 28:02d}",
             "price": 100.0 + n, "currency": "SAR", "provenance": "observed"}
            for n in range(80)]
    offer = {**OFFER_WITH_HISTORY, "observations": many, "observations_total": 330}
    page, context = page_factory(offer=offer)
    try:
        _open_record(page, "history")
        page.click('#offer-panel .record-inspector-nav-section[aria-label="Observations"]')
        placed = page.evaluate("""() => {
            const foot = document.querySelector('#offer-panel .record-card-foot');
            if (!foot) return null;
            const body = foot.closest('.record-card').querySelector('.record-card-body');
            return {inBody: !!foot.closest('.record-card-body'),
                    scrolls: body.scrollHeight > body.clientHeight};
        }""")
    finally:
        context.close()

    assert placed is not None, "the observations card drew no footer"
    assert placed["scrolls"], "the list does not scroll, so nothing here places the footer"
    assert not placed["inBody"], "the footer scrolls away with the list it counts"


STORE_DETAILS = (
    [{"code": "stock_quantity", "label": "Stock quantity", "value": "7", "group": "Store"}]
    + [{"code": f"store_fact_{n}", "label": f"Store fact {n}", "value": f"value {n}",
        "group": "Store"} for n in range(1, 13)])


def test_a_moved_column_that_is_also_a_detail_is_shown_once_as_the_column(page_factory):
    """Row 8. SIKAEGSHOP states its stock count as a detail and as the column. The column
    is the one shown, «0» and all: it is the latest observation, and the stored detail
    can be older, still reading 7 (#100)."""
    payload = _sent_to_the_card(CARD_COLUMNS[:1], stock_quantity=0)
    page, context = page_factory(payload, offer={**OFFER_WITH_HISTORY,
                                                 "details": STORE_DETAILS})
    try:
        _open_record(page, "details")
        cards = {card["title"]: card["lines"] for card in _cards(page, "Store")}
    finally:
        context.close()

    assert cards["This offer"] == {"Stock count": "0"}
    assert "Stock quantity" not in cards["Store"]
    assert len(cards["Store"]) == 12


@contextlib.contextmanager
def _with_the_shipped_faces(tmp_path_factory, browser, payload, offer, *, width=1280,
                            scheme="light"):
    """The grid drawn in the faces the product ships, for a measure that depends on
    them. build_page inlines tokens.css and copies no font, so every face fails to load
    and a fallback's line metrics are measured instead: on one, a card of one line
    overflowed its own body by 4px; on Inter, by none."""
    tmp = tmp_path_factory.mktemp(f"faces-{scheme}-{width}")
    shutil.copytree(harness.STATIC / "fonts", tmp / "fonts")
    with harness.serve(tmp) as base:
        target = harness.build_page(tmp, payload, fields=_fields(), offer=offer)
        context = browser.new_context(viewport={"width": width, "height": 800},
                                      color_scheme=scheme)
        try:
            page = context.new_page()
            page.goto(f"{base}/{target.name}")
            page.wait_for_function(
                "() => document.querySelectorAll('#grid .dg-body .dg-row').length > 0")
            # Fails here, rather than measuring a fallback, if the faces stop loading.
            page.wait_for_function("""() => [...document.fonts].some(
                (face) => face.family === 'Inter' && face.status === 'loaded')""",
                                   timeout=5000)
            yield page
        finally:
            context.close()


@pytest.mark.parametrize("width", [1280, 640, 320])
def test_a_card_that_joins_a_section_takes_only_the_height_its_lines_need(
        tmp_path_factory, browser, width):
    """Row 12. «This offer» joins the Store card, which has twelve lines. It takes the
    height its one line needs, and the Store card keeps the rest; with the equal share
    each card gets, a card of one line stood as tall as one of twelve."""
    payload = _sent_to_the_card(CARD_COLUMNS[:1], stock_quantity=0)
    offer = {**OFFER_WITH_HISTORY, "details": STORE_DETAILS}
    with _with_the_shipped_faces(tmp_path_factory, browser, payload, offer,
                                 width=width) as page:
        _open_record(page, "details")
        page.click('#offer-panel .record-inspector-nav-section[aria-label="Store"]')
        boxes = page.evaluate("""() => [...document.querySelectorAll(
                '#offer-panel .record-inspector-content .record-card')].map((box) => {
            const body = box.querySelector('.record-card-body');
            return {title: box.querySelector('.record-card-title').textContent,
                    height: box.getBoundingClientRect().height,
                    cut: body.scrollHeight - body.clientHeight};
        })""")

    assert [box["title"] for box in boxes] == ["Store", "This offer"], boxes
    store, this_offer = boxes
    assert this_offer["cut"] <= 1, "the card that joined scrolls its own line"
    assert this_offer["height"] < store["height"] - 40, boxes


def test_show_all_columns_moves_only_the_columns_the_dialog_lists(page_factory):
    """Row 6. «Show all columns» acts on what the dialog lists. A key kept only for the
    export is the panel's Columns list's to show; ticking the box here showed it in the
    export too."""
    payload = _payload()
    payload["columns"] = [c for c in payload["columns"] if c["key"] != "brand"]
    payload["moved_to_details"] = [{"key": "brand", "label": "Brand"}]
    fields = _fields()
    for field in fields["fields"]:
        if field["field_key"] == "brand":
            field["is_hidden"] = True
    fields["fields"].append({"field_key": "kept_for_the_export", "display_name": None,
                             "original_name": "kept_for_the_export",
                             "label": "kept_for_the_export", "is_hidden": True})
    page, context = page_factory(payload, fields=fields)
    try:
        _open_chooser(page, '.column-chooser-row[data-field="brand"]')
        page.check('input[aria-label="Show all columns"]')
        page.wait_for_function("() => window.__posts.length >= 1", timeout=3000)
        page.wait_for_timeout(300)
        posted = [post["body"] for post in page.evaluate("() => window.__posts")]
    finally:
        context.close()

    assert posted == [{"field_key": "brand", "hidden": False}]


def test_a_card_column_is_listed_under_the_details_by_its_tables_name(page_factory):
    """Row 4. The route answers «Stock count» by its key, as a column the screen does not
    draw. The dialog names it as the table and the card do, and ticking it asks for it
    back in the table."""
    payload = _sent_to_the_card(CARD_COLUMNS[:1], stock_quantity=7)
    fields = _fields()
    fields["fields"].append({"field_key": "stock_quantity", "display_name": None,
                             "original_name": "stock_quantity", "label": "stock_quantity",
                             "is_hidden": True})
    page, context = page_factory(payload, fields=fields)
    try:
        _open_chooser(page, '.column-chooser-row[data-field="stock_quantity"]')
        assert _drawn(page, "details") == ["stock_quantity"]
        box = '.column-chooser-row[data-field="stock_quantity"] input[type=checkbox]'
        assert page.get_attribute(box, "aria-label") == "Keep Stock count in the table"
        page.check(box)
        page.wait_for_function("() => window.__posts.length === 1", timeout=3000)
        assert page.evaluate("() => window.__posts[0].body") == {
            "field_key": "stock_quantity", "hidden": False}
        assert "stock_quantity" in _drawn(page, "table")
    finally:
        context.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_observations_footer_reads_at_4_5_to_1_in_both_themes(tmp_path_factory,
                                                                  browser, scheme):
    """The footer is text-sm in --text-subtle, so it is held to 4.5:1 against what it is
    drawn on, in each theme the device can ask for."""
    from tests.test_panel_dom import _contrast

    offer = {**OFFER_WITH_HISTORY, "observations": OBSERVED, "observations_total": 330}
    with _with_the_shipped_faces(tmp_path_factory, browser, _payload(), offer,
                                 scheme=scheme) as page:
        _open_record(page, "history")
        page.click('#offer-panel .record-inspector-nav-section[aria-label="Observations"]')
        colours = page.evaluate("""() => {
            const foot = document.querySelector('#offer-panel .record-card-foot');
            if (!foot) return null;
            let under = foot;
            while (under && ['rgba(0, 0, 0, 0)', 'transparent'].includes(
                    getComputedStyle(under).backgroundColor)) {
                under = under.parentElement;
            }
            return [getComputedStyle(foot).color,
                    under ? getComputedStyle(under).backgroundColor : 'rgb(255, 255, 255)'];
        }""")

    assert colours is not None, "the observations card drew no footer"
    assert _contrast(*colours) >= 4.5, (scheme, colours)


# ---- the unit prints our word for it, in the page's language (#1830) ---------
#
# Ruling (a) of 2026-10-26: the Unit column and every price cell print OUR
# vocabulary from `selling_unit`, following the AR|EN switch. The rows carry
# `unit` and `unit_ar` from reports.table_payload; the grid only chooses which
# word to draw.

def _cells_drawn(page):
    return page.evaluate("""() => {
        const rows = [...document.querySelectorAll('#grid .dg-body .dg-row')]
          .sort((a, b) => a.dataset.index - b.dataset.index);
        return rows.map((row) => ({
            unit: row.querySelector('.dg-cell[data-field=unit]').textContent.trim(),
            per: (row.querySelector('.dg-cell[data-field=price] .per')
                  || {textContent: ""}).textContent,
        }));
    }""")


def test_the_unit_cell_and_price_cell_follow_the_language_switch(page_factory):
    """EN draws the English word; pressing AR redraws both cells in Arabic; a
    row with no Arabic word anywhere keeps its English (here, the code) in
    both languages."""
    payload = _payload()
    payload["rows"][0]["unit"] = "kilogram"
    payload["rows"][0]["unit_ar"] = "كيلوجرام"
    # A row born before its word (#1830): his `box` carried empty names, and
    # a row whose payload holds no `unit_ar` draws its `unit` either way.
    payload["rows"][1]["unit"] = "box"
    page, context = page_factory(payload)
    try:
        drawn = _cells_drawn(page)
        assert drawn[0]["unit"] == "kilogram"
        assert drawn[0]["per"] == " / kilogram"
        assert drawn[1]["unit"] == "box"

        page.click('#grid-lang-toggle .grid-lang-option[aria-label="Show Arabic fields"]')
        page.wait_for_function(
            """() => [...document.querySelectorAll('#grid .dg-body .dg-row .dg-cell[data-field=unit]')]
                 .some((cell) => cell.textContent.includes('كيلوجرام'))""",
            timeout=5000)
        drawn = _cells_drawn(page)
        assert drawn[0]["unit"] == "كيلوجرام", drawn
        assert drawn[0]["per"] == " / كيلوجرام", drawn
        assert drawn[1]["unit"] == "box", "a row with no unit_ar lost its word in AR"
    finally:
        context.close()


def _unit_payload():
    payload = _payload()
    for r, (en, ar) in zip(payload["rows"], [
        ("kilogram", "كيلوجرام"), ("box of 1,000 pieces", "علبة 1,000 قطعة"),
        ("gram", "جرام"), ("kilogram", "كيلوجرام"),
    ]):
        r.update(unit=en, unit_ar=ar)
    return payload


AR = '#grid-lang-toggle [aria-label="Show Arabic fields"]'
EN = '#grid-lang-toggle [aria-label="Show English fields"]'


def test_the_unit_filter_changes_words_but_keeps_the_same_offer(page_factory):
    page, context = page_factory(_unit_payload())
    try:
        page.click(AR)
        cells = {r["unit"] for r in _cells_drawn(page)}
        button = '#grid .dg-col[data-field="unit"] .dg-header-filter'
        page.click(button)
        choices = page.locator(".setfilter-row:not(.strong)")
        listed = choices.all_text_contents()
        assert listed == ["جرام", "علبة 1,000 قطعة", "كيلوجرام"]
        assert set(listed) == cells
        page.fill(".setfilter input[type=search]", "علبة")
        assert choices.all_text_contents() == ["علبة 1,000 قطعة"]
        choices.click()
        page.locator(".setfilter-actions button", has_text="Apply").click()
        assert _shown_and_chips(page) == [[2], ["Unit: is علبة 1,000 قطعة"]]

        page.click(EN)
        assert _shown_and_chips(page) == [[2], ["Unit: is box of 1,000 pieces"]]
        page.click(button)
        assert choices.all_text_contents() == ["box of 1,000 pieces", "gram", "kilogram"]
        assert choices.first.locator("input").is_checked()
    finally:
        context.close()


def test_unit_bands_and_nested_parents_follow_the_language_switch(page_factory):
    page, context = page_factory(_unit_payload())
    try:
        page.click(AR)
        _menu_item(page, "unit", "^Group by")
        bands = page.locator("#grid .dg-group-cell")
        bands.first.wait_for()
        assert set(bands.all_text_contents()) == {
            "جرام (1)", "علبة 1,000 قطعة (1)", "كيلوجرام (2)"}
        assert set(page.evaluate(
            "() => ScrapeXDataGrid.find('#grid').getGroups().map(g => g.getKey())"
        )) == {"gram", "box of 1,000 pieces", "kilogram"}
        page.click(EN)
        assert "kilogram (2)" in bands.all_text_contents()

        page.click(AR)
        _menu_item(page, "unit", "^Nest rows by this column")
        parent = page.locator('#grid .dg-cell[data-field="unit"]:has(.dg-tree-toggle)')
        assert parent.text_content() == "كيلوجرام (2)"
        page.click(EN)
        assert parent.text_content() == "kilogram (2)"
    finally:
        context.close()


def test_the_unit_sort_follows_the_words_on_screen(page_factory):
    page, context = page_factory(_unit_payload())
    try:
        # English puts box before gram. Arabic puts ج before ع.
        assert _sorted_names(page, "unit", "asc")[0] == "box of 1,000 pieces"
        page.click(AR)
        assert [r["unit"] for r in _cells_drawn(page)] == [
            "جرام", "علبة 1,000 قطعة", "كيلوجرام", "كيلوجرام"]
        assert _sorted_names(page, "unit", "desc") == [
            "kilogram", "kilogram", "box of 1,000 pieces", "gram"]
    finally:
        context.close()


def test_the_unit_sort_keeps_fractional_and_grouped_counts_in_order(page_factory):
    payload = _payload()
    for r, count in zip(payload["rows"], ["10", "2.5", "1,000", "2.25"]):
        r.update(unit=count + " pieces", unit_ar=count + " قطعة")
    page, context = page_factory(payload)
    try:
        page.click(AR)
        assert _sorted_names(page, "unit", "asc") == [
            "2.25 pieces", "2.5 pieces", "10 pieces", "1,000 pieces"]
    finally:
        context.close()


def test_the_unit_and_price_redraw_with_one_half_of_the_pair_hidden(page_factory):
    payload = _unit_payload()
    payload["columns"] = [c for c in payload["columns"] if c["key"] != "product_name_ar"]
    page, context = page_factory(payload)
    try:
        assert _cells_drawn(page)[0] == {"unit": "kilogram", "per": " / kilogram"}
        page.click(AR)
        assert _cells_drawn(page)[0] == {"unit": "كيلوجرام", "per": " / كيلوجرام"}
    finally:
        context.close()


def test_the_trade_price_follows_the_language_switch(page_factory):
    payload = _unit_payload()
    payload["columns"].insert(3, {"key": "price_trade", "label": "Trade price"})
    payload["rows"][0]["price_trade"] = 3.5
    page, context = page_factory(payload)
    try:
        trade = page.locator('#grid .dg-row[data-index="0"] .dg-cell[data-field="price_trade"]')
        assert trade.text_content() == "3.5 SAR / kilogram"
        page.click(AR)
        assert trade.text_content() == "3.5 SAR / كيلوجرام"
    finally:
        context.close()


def test_current_price_and_price_changes_follow_the_language_switch(page_factory):
    payload = _unit_payload()
    first, = OFFER_WITH_HISTORY["periods"]
    moved = "2026-07-31T22:30:00Z"
    offer = {**OFFER_WITH_HISTORY, "offer": payload["rows"][0], "periods": [
        dict(first, closed_at=moved),
        dict(first, first_detected_at=moved, price=4.23, opened_because="price_change"),
    ]}
    page, context = page_factory(payload, offer=offer)
    try:
        _open_record(page, "history")
        current = page.locator("#offer-panel .selected-product-price strong")
        changes = page.locator("#offer-panel .record-card", has_text="Price changes")
        prices = changes.locator("tbody td:nth-child(3)")
        assert current.text_content() == "4.23 SAR / kilogram"
        assert prices.all_text_contents() == ["100 SAR / kilogram", "4.23 SAR / kilogram"]
        page.click(AR)
        assert current.text_content() == "4.23 SAR / كيلوجرام"
        assert prices.all_text_contents() == ["100 SAR / كيلوجرام", "4.23 SAR / كيلوجرام"]
    finally:
        context.close()
