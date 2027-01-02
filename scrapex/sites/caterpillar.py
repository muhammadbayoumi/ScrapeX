"""Host-free parser for a Caterpillar product page's HTML (#2275).

The module only reads a page it is given and fetches nothing: no request, no file,
no database and no window. Every model and figure in the tests is invented.

It parses one product page (machine or attachment) into checked records and
raises `PageChanged` when the expected HTML or JSON-LD structure is missing.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

_FIT_PATH_RE = re.compile(r"/[a-z]{2}_[A-Z]{2}/products/new/[a-z0-9/-]+/\d+\.html", re.ASCII)


@dataclass(frozen=True)
class SpecLine:
    section: str
    label: str
    us: str
    metric: str


@dataclass(frozen=True)
class Fit:
    group: str
    subgroup: str
    name: str
    variant: str
    path: str


@dataclass(frozen=True)
class ProductPage:
    name: str
    model: str
    brand: str
    category: str
    trail: tuple[str, ...]
    specs: tuple[SpecLine, ...]
    fits: tuple[Fit, ...]


class PageChanged(ValueError):
    """The page does not have the shape this reader knows."""


def _changed(part: str) -> PageChanged:
    return PageChanged(f"the page layout has changed: {part}")


def _clean(text: str) -> str:
    return " ".join(text.split())


def _is_ld_json(tag: Tag) -> bool:
    if tag.name != "script":
        return False
    script_type = tag.get("type")
    return isinstance(script_type, str) and script_type.strip().lower() == "application/ld+json"


def _read_product_and_trail(soup: BeautifulSoup) -> tuple[str, str, str, str, tuple[str, ...]]:
    products: list[dict] = []
    breadcrumbs: list[dict] = []
    for script in soup.find_all(_is_ld_json):
        raw = script.get_text().strip()
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise _changed("application/ld+json script is not valid JSON") from exc
        if not isinstance(data, dict):
            continue
        kind = data.get("@type")
        if kind == "Product":
            products.append(data)
        elif kind == "BreadcrumbList":
            breadcrumbs.append(data)

    if len(products) != 1:
        raise _changed(f"expected 1 Product JSON-LD object, found {len(products)}")
    product = products[0]
    values: list[str] = []
    for field in ("name", "model", "brand", "category"):
        raw_val = product.get(field)
        if not isinstance(raw_val, str) or not (cleaned := _clean(raw_val)):
            raise _changed(f"Product JSON-LD missing or empty {field}")
        values.append(cleaned)

    if len(breadcrumbs) != 1:
        raise _changed(f"expected 1 BreadcrumbList JSON-LD object, found {len(breadcrumbs)}")
    items = breadcrumbs[0].get("itemListElement")
    if not isinstance(items, list) or not items:
        raise _changed("BreadcrumbList JSON-LD missing itemListElement")
    ordered: list[tuple[int, str]] = []
    for entry in items:
        if not isinstance(entry, dict):
            raise _changed("BreadcrumbList itemListElement entry is not an object")
        pos = entry.get("position")
        if not isinstance(pos, int) or isinstance(pos, bool):
            raise _changed("BreadcrumbList itemListElement missing integer position")
        item = entry.get("item")
        raw_name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(raw_name, str) or not (label := _clean(raw_name)):
            raise _changed("BreadcrumbList itemListElement missing or empty item.name")
        ordered.append((pos, label))
    trail = tuple(label for _, label in sorted(ordered, key=lambda pair: pair[0]))
    return values[0], values[1], values[2], values[3], trail


def _is_spec_node(tag: Tag) -> bool:
    if tag.name == "tr":
        return True
    if tag.name == "h3":
        classes = tag.get("class") or []
        return "accordion__heading_download" in classes
    return False


def _read_specs(soup: BeautifulSoup) -> tuple[SpecLine, ...]:
    container = soup.find(id="download--specifications")
    if container is None:
        raise _changed("missing download--specifications element")
    tab = container.find(class_="pdp-tab__content_download")
    if tab is None:
        raise _changed("missing pdp-tab__content_download inside download--specifications")

    specs: list[SpecLine] = []
    section = ""
    for node in tab.find_all(_is_spec_node):
        if node.name == "h3":
            section = _clean(node.get_text())
            continue
        strongs = node.find_all("strong")
        if len(strongs) != 1:
            raise _changed(
                f"specification row in section {section!r} has {len(strongs)} strong elements"
            )
        label = _clean(strongs[0].get_text())
        if not label:
            raise _changed(f"specification row in section {section!r} has empty label")
        us_nodes = node.find_all(class_="unit-us")
        if len(us_nodes) != 1:
            raise _changed(
                f"specification row {label!r} in section {section!r} "
                f"has {len(us_nodes)} unit-us elements"
            )
        metric_nodes = node.find_all(class_="unit-metric")
        if len(metric_nodes) != 1:
            raise _changed(
                f"specification row {label!r} in section {section!r} "
                f"has {len(metric_nodes)} unit-metric elements"
            )
        us = _clean(us_nodes[0].get_text())
        metric = _clean(metric_nodes[0].get_text())
        if not us or not metric:
            raise _changed(f"specification row {label!r} in section {section!r} has an empty value")
        specs.append(SpecLine(section=section, label=label, us=us, metric=metric))

    if not specs:
        raise _changed("no specification rows (tr) inside download--specifications")
    return tuple(specs)


def _read_fits(soup: BeautifulSoup) -> tuple[Fit, ...]:
    compat = soup.find(class_="productPdpCompatible")
    if compat is None:
        return ()
    articles = compat.find_all("article", class_="accordion__item")

    fits: list[Fit] = []
    for article in articles:
        h2 = article.find("h2")
        if h2 is None or not (group := _clean(h2.get_text())):
            raise _changed("compatible group article missing h2")
        subgroup_els = article.find_all(class_="compatible-product-list-accordion")
        if not subgroup_els:
            raise _changed(f"compatible group {group!r} has no subgroup")
        for subgroup_el in subgroup_els:
            h3 = subgroup_el.find("h3")
            if h3 is None or not (subgroup := _clean(h3.get_text())):
                raise _changed(f"compatible subgroup in group {group!r} missing h3")
            links = subgroup_el.find_all("a")
            if not links:
                raise _changed(f"compatible subgroup {subgroup!r} in group {group!r} has no link")
            for link in links:
                name = _clean(link.get_text())
                if not name:
                    raise _changed(f"compatible link in subgroup {subgroup!r} has empty text")
                href = link.get("href")
                if not isinstance(href, str) or not href:
                    raise _changed(f"compatible link {name!r} in subgroup {subgroup!r} missing href")
                if not _FIT_PATH_RE.fullmatch(href):
                    raise _changed(
                        f"compatible link {name!r} in subgroup {subgroup!r} has unexpected href {href!r}"
                    )
                raw_variant = link.get("data-nltext")
                variant = _clean(raw_variant) if isinstance(raw_variant, str) else ""
                fits.append(Fit(
                    group=group,
                    subgroup=subgroup,
                    name=name,
                    variant=variant,
                    path=href,
                ))
    # A renamed group would otherwise read as "nothing fits". The block's own anchor and
    # title sit outside the groups on every page, so only a link with an address counts.
    linked = len(compat.find_all("a", href=True))
    if linked != len(fits):
        raise _changed(f"{linked} compatible links on the page, {len(fits)} inside known groups")
    return tuple(fits)


def read_product_page(html: str) -> ProductPage:
    """Parse one product page's HTML into checked product, spec, and fit records."""
    soup = BeautifulSoup(html, "lxml")
    name, model, brand, category, trail = _read_product_and_trail(soup)
    specs = _read_specs(soup)
    fits = _read_fits(soup)
    return ProductPage(
        name=name,
        model=model,
        brand=brand,
        category=category,
        trail=trail,
        specs=specs,
        fits=fits,
    )
