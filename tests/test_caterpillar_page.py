"""Tests for `scrapex.sites.caterpillar.read_product_page` (#2275).

Every label, model, figure, and path number in this file is invented. None is
taken from a real machine, and no network request is made.
"""
from __future__ import annotations

import json
from dataclasses import fields

import pytest

from scrapex.sites.caterpillar import Fit, PageChanged, ProductPage, SpecLine, read_product_page


def _ld_script(payload) -> str:
    body = payload if isinstance(payload, str) else json.dumps(payload)
    return f'<script type="application/ld+json">{body}</script>'


def _default_product(**overrides) -> dict:
    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "Model Z900 Loader",
        "model": "Z900",
        "brand": "Acme Heavy",
        "category": "Demo Loaders",
        "image": "/images/invented-z900.jpg",
    }
    data.update(overrides)
    return data


def _default_breadcrumb(items: list[tuple[int, str]] | None = None) -> dict:
    entries = items if items is not None else [
        (1, "Home"),
        (2, "New Equipment"),
        (3, "Demo Loaders"),
    ]
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": pos, "item": {"name": label}}
            for pos, label in entries
        ],
    }


def _spec_row(label: str, us: str, metric: str) -> str:
    return (
        f'<tr>'
        f'<td><strong>{label}</strong></td>'
        f'<td><span class="unit-us">{us}</span>'
        f'<span class="unit-metric">{metric}</span></td>'
        f'</tr>'
    )


def _spec_section(heading: str | None, rows: list[tuple[str, str, str]]) -> str:
    head_html = (
        f'<h3 class="accordion__heading_download">{heading}</h3>'
        if heading is not None
        else ""
    )
    rows_html = "".join(_spec_row(label, us, metric) for label, us, metric in rows)
    return f"{head_html}<table><tbody>{rows_html}</tbody></table>"


def _page_html(
    *,
    scripts: list[str] | None = None,
    spec_tabs: list[str] | None = None,
    include_download_wrapper: bool = True,
    extra_outside_specs: str = "",
    compat_html: str = "",
) -> str:
    if scripts is None:
        scripts = [_ld_script(_default_product()), _ld_script(_default_breadcrumb())]
    if spec_tabs is None:
        spec_tabs = [
            _spec_section("Drive Unit", [("Rated Output", "90 hp", "67 kW")]),
        ]
    tabs_html = "".join(
        f'<div class="pdp-tab__content_download">{tab}</div>' for tab in spec_tabs
    )
    download_html = (
        f'<section id="download--specifications">{tabs_html}</section>'
        if include_download_wrapper
        else ""
    )
    return (
        "<!doctype html><html><head>"
        + "".join(scripts)
        + "</head><body>"
        + extra_outside_specs
        + download_html
        + compat_html
        + "</body></html>"
    )


def _compat_html(groups: list[tuple[str, list[tuple[str, list[tuple[str, str | None, str]]]]]]) -> str:
    articles: list[str] = []
    for group_name, subgroups in groups:
        sub_parts: list[str] = []
        for sub_name, links in subgroups:
            link_parts: list[str] = []
            for text, variant, href in links:
                nl = f' data-nltext="{variant}"' if variant is not None else ""
                link_parts.append(f'<a href="{href}"{nl}>{text}</a>')
            sub_parts.append(
                f'<div class="compatible-product-list-accordion">'
                f'<h3>{sub_name}</h3>{"".join(link_parts)}</div>'
            )
        articles.append(
            f'<article class="accordion__item"><h2>{group_name}</h2>{"".join(sub_parts)}</article>'
        )
    return f'<div class="productPdpCompatible">{"".join(articles)}</div>'


# ---- specifications ------------------------------------------------------------------

def test_machine_page_reads_two_sections_and_ignores_duplicate_table_outside():
    tab_body = (
        _spec_section("Drive Unit", [
            ("Rated Output", "90 hp", "67 kW"),
            ("Peak Torque", "320 lb-ft", "434 N·m"),
        ])
        + _spec_section("Service Refill Capacities", [
            ("Fuel Tank", "42 gal (US)", "159 L"),
            ("Hydraulic System", "28 gal (US)", "106 L"),
        ])
    )
    duplicate_outside = f'<div class="visible-specs">{tab_body}</div>'
    html = _page_html(spec_tabs=[tab_body], extra_outside_specs=duplicate_outside)

    page = read_product_page(html)
    assert page.specs == (
        SpecLine("Drive Unit", "Rated Output", "90 hp", "67 kW"),
        SpecLine("Drive Unit", "Peak Torque", "320 lb-ft", "434 N·m"),
        SpecLine("Service Refill Capacities", "Fuel Tank", "42 gal (US)", "159 L"),
        SpecLine("Service Refill Capacities", "Hydraulic System", "28 gal (US)", "106 L"),
    )


@pytest.mark.parametrize("heading", ["", "   ", None])
def test_attachment_page_with_empty_or_missing_heading_uses_empty_section(heading):
    tab_body = _spec_section(heading, [
        ("Cutting Width", "24 in", "610 mm"),
        ("Weight", "410 lb", "186 kg"),
    ])
    page = read_product_page(_page_html(spec_tabs=[tab_body]))
    assert page.specs == (
        SpecLine("", "Cutting Width", "24 in", "610 mm"),
        SpecLine("", "Weight", "410 lb", "186 kg"),
    )


def test_later_pdp_tab_content_download_blocks_are_ignored():
    first = _spec_section("Dimensions", [("Height", "110 in", "2,794 mm")])
    second = _spec_section("Standard Equipment", [("Alarm", "Standard", "Standard")])
    third = _spec_section("Optional Equipment", [("Beacon", "Optional", "Optional")])
    page = read_product_page(_page_html(spec_tabs=[first, second, third]))
    assert page.specs == (
        SpecLine("Dimensions", "Height", "110 in", "2,794 mm"),
    )


def test_only_the_download_block_and_its_own_headings_count():
    other = _spec_section("Other", [("Reach", "9 ft", "3 m")])
    outside = f'<div class="pdp-tab__content_download">{other}</div>'
    row = _spec_row("Height", "110 in", "2,794 mm")
    inside = _spec_section("Dimensions", []) + f"<h3>Note</h3><table>{row}{row}</table>"
    page = read_product_page(_page_html(spec_tabs=[inside], extra_outside_specs=outside))
    line = SpecLine("Dimensions", "Height", "110 in", "2,794 mm")
    assert page.specs == (line, line)


def test_two_engine_sections_and_duplicate_label_in_one_section_stay_distinct():
    tab_body = (
        _spec_section("Engine Alpha", [
            ("Output", "105 hp", "78 kW"),
            ("Output", "112 hp", "84 kW"),
        ])
        + _spec_section("Engine Beta", [
            ("Output", "125 hp", "93 kW"),
        ])
    )
    page = read_product_page(_page_html(spec_tabs=[tab_body]))
    assert page.specs == (
        SpecLine("Engine Alpha", "Output", "105 hp", "78 kW"),
        SpecLine("Engine Alpha", "Output", "112 hp", "84 kW"),
        SpecLine("Engine Beta", "Output", "125 hp", "93 kW"),
    )


def test_identical_word_values_are_kept_in_both_us_and_metric():
    tab_body = _spec_section("Cab", [("Backup Horn", "Standard", "Standard")])
    page = read_product_page(_page_html(spec_tabs=[tab_body]))
    assert page.specs == (
        SpecLine("Cab", "Backup Horn", "Standard", "Standard"),
    )


def test_whitespace_line_breaks_and_nbsp_are_cleaned_in_heading_label_and_values():
    nbsp = chr(0xA0)
    tab_body = _spec_section(
        f"  Drive{nbsp}{nbsp}Unit \n ",
        [(f"  Rated\t\nOutput{nbsp} ", f" 90{nbsp}hp ", "  67  \n kW ")],
    )
    page = read_product_page(_page_html(spec_tabs=[tab_body]))
    assert page.specs == (
        SpecLine("Drive Unit", "Rated Output", "90 hp", "67 kW"),
    )


# ---- product JSON-LD & breadcrumb trail ----------------------------------------------

def test_product_fields_out_of_order_trail_and_image_omitted():
    product = _default_product(
        name="  Model  X77  ",
        model=" X77 ",
        brand="  Demo  Maker ",
        category="  Utility  Loaders ",
        image="/images/must-never-appear-999.png",
    )
    breadcrumb = _default_breadcrumb([
        (3, "Utility Loaders"),
        (1, "Home"),
        (2, "New Equipment"),
    ])
    html = _page_html(scripts=[_ld_script(product), _ld_script(breadcrumb)])

    page = read_product_page(html)
    assert page.name == "Model X77"
    assert page.model == "X77"
    assert page.brand == "Demo Maker"
    assert page.category == "Utility Loaders"
    assert page.trail == ("Home", "New Equipment", "Utility Loaders")

    assert "image" not in {f.name for f in fields(ProductPage)}
    assert "must-never-appear-999.png" not in repr(page)


# ---- fits ----------------------------------------------------------------------------

def test_fits_reads_groups_subgroups_variants_missing_nltext_and_duplicates():
    compat = _compat_html([
        ("Buckets", [
            ("Standard Duty", [
                ("General Bucket", "Pin-On", "/en_ZA/products/new/attachments/buckets/10001.html"),
                ("Heavy Bucket", None, "/en_ZA/products/new/attachments/buckets/10002.html"),
                ("General Bucket", "Pin-On", "/en_ZA/products/new/attachments/buckets/10001.html"),
            ]),
            ("Ditch Cleaning", [
                ("Wide Bucket", "Coupler", "/en_ZA/products/new/attachments/buckets/10003.html"),
            ]),
        ]),
        ("Hammers", [
            ("Hydraulic Hammers", [
                ("Hammer H50", "Silenced", "/en_ZA/products/new/attachments/hammers/20001.html"),
            ]),
        ]),
    ])
    page = read_product_page(_page_html(compat_html=compat))
    assert page.fits == (
        Fit("Buckets", "Standard Duty", "General Bucket", "Pin-On",
            "/en_ZA/products/new/attachments/buckets/10001.html"),
        Fit("Buckets", "Standard Duty", "Heavy Bucket", "",
            "/en_ZA/products/new/attachments/buckets/10002.html"),
        Fit("Buckets", "Standard Duty", "General Bucket", "Pin-On",
            "/en_ZA/products/new/attachments/buckets/10001.html"),
        Fit("Buckets", "Ditch Cleaning", "Wide Bucket", "Coupler",
            "/en_ZA/products/new/attachments/buckets/10003.html"),
        Fit("Hammers", "Hydraulic Hammers", "Hammer H50", "Silenced",
            "/en_ZA/products/new/attachments/hammers/20001.html"),
    )


def test_fits_returns_empty_tuple_when_container_missing_or_without_articles():
    assert read_product_page(_page_html(compat_html="")).fits == ()
    assert read_product_page(
        _page_html(compat_html='<div class="productPdpCompatible"><p>None</p></div>')
    ).fits == ()
    # The block's own anchor and title are there on every page, groups or not
    only_title = (
        '<div class="productPdpCompatible"><a id="compatible-anchor"></a>'
        '<h3>Made to work together</h3></div>'
    )
    assert read_product_page(_page_html(compat_html=only_title)).fits == ()


# ---- PageChanged refusals ------------------------------------------------------------

def _assert_page_changed(html: str, expected_part: str) -> None:
    with pytest.raises(PageChanged) as exc:
        read_product_page(html)
    msg = str(exc.value)
    assert msg.startswith("the page layout has changed: "), msg
    assert expected_part in msg, msg


def test_page_changed_on_bad_json_ld():
    # No Product
    _assert_page_changed(
        _page_html(scripts=[_ld_script(_default_breadcrumb())]),
        "Product",
    )
    # Two Products
    _assert_page_changed(
        _page_html(scripts=[
            _ld_script(_default_product()),
            _ld_script(_default_product(model="Z901")),
            _ld_script(_default_breadcrumb()),
        ]),
        "Product",
    )
    # Missing model
    no_model = _default_product()
    del no_model["model"]
    _assert_page_changed(
        _page_html(scripts=[_ld_script(no_model), _ld_script(_default_breadcrumb())]),
        "model",
    )
    # Empty brand
    _assert_page_changed(
        _page_html(scripts=[
            _ld_script(_default_product(brand="   ")),
            _ld_script(_default_breadcrumb()),
        ]),
        "brand",
    )
    # Unparseable JSON
    _assert_page_changed(
        _page_html(scripts=[
            _ld_script("{not valid json"),
            _ld_script(_default_product()),
            _ld_script(_default_breadcrumb()),
        ]),
        "JSON",
    )
    # Two BreadcrumbLists, and one that is empty
    for trails in ([_default_breadcrumb()] * 2, [_default_breadcrumb([])]):
        _assert_page_changed(
            _page_html(scripts=[_ld_script(x) for x in (_default_product(), *trails)]),
            "BreadcrumbList",
        )
    # No BreadcrumbList
    _assert_page_changed(
        _page_html(scripts=[_ld_script(_default_product())]),
        "BreadcrumbList",
    )


def test_page_changed_on_bad_specifications():
    # Missing download--specifications
    _assert_page_changed(
        _page_html(include_download_wrapper=False),
        "download--specifications",
    )
    # Missing pdp-tab__content_download inside download--specifications
    _assert_page_changed(
        _page_html(spec_tabs=[]),
        "pdp-tab__content_download",
    )
    # No tr at all
    _assert_page_changed(
        _page_html(spec_tabs=['<h3 class="accordion__heading_download">Engine</h3><table></table>']),
        "tr",
    )
    # Row with no strong
    _assert_page_changed(
        _page_html(spec_tabs=[
            '<h3 class="accordion__heading_download">Engine</h3>'
            '<table><tr><td>Power</td><td><span class="unit-us">90 hp</span>'
            '<span class="unit-metric">67 kW</span></td></tr></table>'
        ]),
        "Engine",
    )
    # Row with two strong
    two = _spec_row("Power</strong><strong>Torque", "90 hp", "67 kW")
    _assert_page_changed(_page_html(spec_tabs=[f"<table>{two}</table>"]), "2 strong")
    # Row with empty strong label
    _assert_page_changed(
        _page_html(spec_tabs=[
            '<h3 class="accordion__heading_download">Engine</h3>'
            '<table><tr><td><strong>   </strong></td><td><span class="unit-us">90 hp</span>'
            '<span class="unit-metric">67 kW</span></td></tr></table>'
        ]),
        "Engine",
    )
    # Row with two unit-us
    _assert_page_changed(
        _page_html(spec_tabs=[
            '<h3 class="accordion__heading_download">Engine</h3>'
            '<table><tr><td><strong>Power</strong></td><td>'
            '<span class="unit-us">90 hp</span><span class="unit-us">95 hp</span>'
            '<span class="unit-metric">67 kW</span></td></tr></table>'
        ]),
        "Power",
    )
    # Row with no unit-metric
    _assert_page_changed(
        _page_html(spec_tabs=[
            '<h3 class="accordion__heading_download">Engine</h3>'
            '<table><tr><td><strong>Power</strong></td><td>'
            '<span class="unit-us">90 hp</span></td></tr></table>'
        ]),
        "Power",
    )


@pytest.mark.parametrize("us, metric", [(" ", "67 kW"), ("90 hp", "")])
def test_page_changed_on_an_empty_value(us, metric):
    tab = _spec_section("Engine", [("Power", us, metric)])
    _assert_page_changed(_page_html(spec_tabs=[tab]), "empty value")


def test_fits_never_vanish_without_a_word():
    def block(group: str, number: int) -> tuple:
        path = f"/en_ZA/products/new/attachments/{number}.html"
        return group, [("Standard", [(f"Item {number}", None, path)])]

    whole = _compat_html([block("Buckets", 10001), block("Hammers", 10002)])
    assert len(read_product_page(_page_html(compat_html=whole)).fits) == 2
    for old, new, count, part in (
        ("accordion__item", "renamed", -1, "2 compatible links on the page, 0"),
        ("accordion__item", "renamed", 1, "2 compatible links on the page, 1"),
        ("compatible-product-list-accordion", "renamed", -1, "no subgroup"),
        ("compatible-product-list-accordion", "renamed", 1, "no subgroup"),
        ("<a ", "<span ", -1, "no link"),
    ):
        _assert_page_changed(_page_html(compat_html=whole.replace(old, new, count)), part)


def test_page_changed_on_bad_fits():
    # Subgroup with no h3
    no_h3 = (
        '<div class="productPdpCompatible"><article class="accordion__item">'
        '<h2>Buckets</h2>'
        '<div class="compatible-product-list-accordion">'
        '<a href="/en_ZA/products/new/attachments/10001.html">Bucket</a>'
        '</div></article></div>'
    )
    _assert_page_changed(_page_html(compat_html=no_h3), "h3")

    # Link with no href
    no_href = (
        '<div class="productPdpCompatible"><article class="accordion__item">'
        '<h2>Buckets</h2>'
        '<div class="compatible-product-list-accordion"><h3>Standard</h3>'
        '<a>Bucket</a></div></article></div>'
    )
    _assert_page_changed(_page_html(compat_html=no_href), "href")

    # Link with empty text
    empty_text = (
        '<div class="productPdpCompatible"><article class="accordion__item">'
        '<h2>Buckets</h2>'
        '<div class="compatible-product-list-accordion"><h3>Standard</h3>'
        '<a href="/en_ZA/products/new/attachments/10001.html">   </a></div></article></div>'
    )
    _assert_page_changed(_page_html(compat_html=empty_text), "Standard")

    # Link pointing to another host
    other_host = _compat_html([
        ("Buckets", [("Standard", [
            ("Bucket", "Pin-On", "https://other.example/en_ZA/products/new/attachments/10001.html"),
        ])]),
    ])
    _assert_page_changed(_page_html(compat_html=other_host), "href")

    # Group and subgroup with an empty name, and a path with more after it
    path = "/en_ZA/products/new/attachments/10001.html"
    for group, subgroup, href, part in (
        (" ", "Standard", path, "h2"),
        ("Buckets", " ", path, "h3"),
        ("Buckets", "Standard", path + "?x=1", "href"),
    ):
        bad = _compat_html([(group, [(subgroup, [("Bucket", None, href)])])])
        _assert_page_changed(_page_html(compat_html=bad), part)

    # Link whose last path segment is not a number
    non_numeric = _compat_html([
        ("Buckets", [("Standard", [
            ("Bucket", "Pin-On", "/en_ZA/products/new/attachments/overview.html"),
        ])]),
    ])
    _assert_page_changed(_page_html(compat_html=non_numeric), "href")
