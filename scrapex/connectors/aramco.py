"""aramco-fuel-page family connector — the official Saudi monthly fuel prices.

Probed live 2026-07-23: aramco.com/ar/what-we-do/energy-products/retail-fuels
publishes the month's retail prices under one heading — «أسعار المنتجات لشهر
يوليو 2026 م (﷼ / لتر)» — followed by value/label pairs (2.18 / بنزين 91 …).
The heading's month says nothing about the day a price started: on 2 January
2027 it still read December 2026, and gasoline 98 changes around the 11th. A
fuel that starts on a day of its own prints it on a third line, «اعتبارًا من 1
يناير 2027»; that price lands twice, as what we read today and as the source's
claim for that day. robots.txt allows the path.

Parsed from the tag-stripped TEXT, deliberately: the page is a React build
whose class names churn per release, while the reading order — heading, then
number, then product name — IS the published content. Selectors would rot;
the words are the contract.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import NamedTuple

from ..config import SourceEntry
from ..normalize import parse_date, strip_markup
from ..rowspec import COMMODITY_PRICE, RowBuilder
from .base import CrawlBlocked, HttpFetcher, ScrapedTable

PRICES_PATH = "/ar/what-we-do/energy-products/retail-fuels"
# The SAME page in English — one extra request for the second half of the
# owner's standing bilingual rule (the Arabic page was read and only
# English machine keys were kept).
PRICES_PATH_EN = "/en/what-we-do/energy-products/retail-fuels"
# Verified live 2026-07-23: "Prices for the month of July 2026 (﷼ /liter)".
_HEADING_EN = "Prices for the month of"

_HEADING = "أسعار المنتجات لشهر"
_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")
_MONTH_IN_HEADING = re.compile(r"لشهر\s+(\S+)\s+(\d{4})")
_MONTHS = {"يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "مايو": 5,
           "يونيو": 6, "يوليو": 7, "أغسطس": 8, "سبتمبر": 9,
           "أكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12}

# «اعتبارًا من 1 يناير 2027». The tanween is typed more than one way, so the first
# word is matched by its letters.
_STARTS = re.compile(r"اعتبار\S*\s+من\b")
_START_DAY = re.compile(_STARTS.pattern + r"\s+(\d{1,2})\s+(\S+)\s+(\d{4})(?:\s*م)?")

# The labels the page prints, mapped to material keys. An unmapped label is a
# warning, never a silent drop — that is how Turkey vanished from GPP.
# The English edition's labels, lowercased — the same five materials.
_MATERIALS_EN = {
    "gasoline 91": "GASOLINE_91",
    "gasoline 95": "GASOLINE_95",
    "gasoline 98": "GASOLINE_98",
    "diesel": "DIESEL",
    "kerosene": "KEROSENE",
}

_MATERIALS = {
    "بنزين 91": "GASOLINE_91",
    "بنزين 95": "GASOLINE_95",
    "بنزين 98": "GASOLINE_98",
    "ديزل": "DIESEL",
    "الكيروسين": "KEROSENE",
    "كيروسين": "KEROSENE",
}


def page_lines(html: str) -> list[str]:
    """The page as reading-order text lines, styles and scripts removed.

    This connector had the rule right and the other two did not, which is
    exactly why it now shares theirs: three copies of one rule drift, and the
    one that drifted put a paragraph of CSS in madar's description."""
    text = strip_markup(html, separator="\n")
    return [line.strip() for line in text.splitlines() if line.strip()]


def parse_month(heading: str) -> str:
    """«… لشهر يوليو 2026 م …» -> '2026-07-01'.

    LOUD when unreadable (Q4): the month is the source's dating for every
    figure on the page — stamping today instead would file an official
    monthly price under the wrong date."""
    found = _MONTH_IN_HEADING.search(heading)
    month = _MONTHS.get(found.group(1)) if found else None
    if not month:
        raise ValueError(
            f"the Aramco prices heading no longer carries a readable month: "
            f"{heading[:80]!r}")
    return f"{int(found.group(2)):04d}-{month:02d}-01"


class Figure(NamedTuple):
    price: str
    label: str
    note: str = ""      # the line under the label, when the page prints one


def parse_start(note: str) -> str:
    """«اعتبارًا من 1 يناير 2027» -> '2027-01-01'. ValueError on any other line."""
    found = _START_DAY.fullmatch(note.strip())
    month = _MONTHS.get(found.group(2)) if found else None
    if not month:
        raise ValueError(f"{note[:80]!r} is not a start date")
    return parse_date(f"{found.group(3)}-{month:02d}-{int(found.group(1)):02d}",
                      "YYYY-MM-DD").isoformat()


def parse_pairs(lines: list[str], start: int) -> list[Figure]:
    """The figures in reading order after the heading: price, label, and the one
    line some of them carry under the label.

    A line under a label is a note when it opens as a start date does, or when the
    next price follows it; anything else is the page's text after the list, and
    ends it. Fewer than three figures is a redesigned page, not a small month — LOUD."""
    figures: list[Figure] = []
    i = start + 1
    while i + 1 < len(lines) and _NUMBER.match(lines[i]):
        price, label = lines[i], lines[i + 1]
        i += 2
        note = ""
        if i < len(lines) and not _NUMBER.match(lines[i]) and (
                _STARTS.match(lines[i])
                or (i + 1 < len(lines) and _NUMBER.match(lines[i + 1]))):
            note = lines[i]
            i += 1
        figures.append(Figure(price, label, note))
    if len(figures) < 3:
        raise ValueError(
            f"the Aramco prices section yielded only {len(figures)} value/label "
            "pair(s) — the page layout has changed")
    return figures


class AramcoFuelConnector:
    connector_id = "aramco-fuel-page"

    def __init__(self, fetcher: HttpFetcher) -> None:
        self._fetcher = fetcher

    def fetch(self, source: SourceEntry) -> Iterable[ScrapedTable]:
        builder = RowBuilder(COMMODITY_PRICE)
        url = source.base_url.rstrip("/") + PRICES_PATH
        html = self._fetcher.get(url).text
        lines = page_lines(html)
        try:
            start = next(i for i, line in enumerate(lines) if _HEADING in line)
        except StopIteration:
            raise ValueError(
                "the Aramco retail-fuels page no longer carries the prices "
                f"heading «{_HEADING}» — layout change, nothing parsed") from None
        month = parse_month(lines[start])
        vat = "1" if source.vat_mode.value == "incl" else "0"
        english = self._english_labels(source, warnings_out := [])
        today = datetime.now(UTC).date().isoformat()     # the day ingest gives an observed row
        rows: list[list[str]] = []
        unread = {m for spec in source.extract for m in spec.materials}
        warnings: list[str] = list(warnings_out)
        for price, label, note in parse_pairs(lines, start):
            material = _MATERIALS.get(label)
            if material is None:
                warnings.append(
                    f"price {price} carries the unmapped label {label!r} — "
                    "dropped OUT LOUD; extend the label map if it is a fuel")
                continue
            unread.discard(material)
            starts = ""
            if note:
                try:
                    starts = parse_start(note)
                except ValueError:
                    warnings.append(
                        f"the line {note[:80]!r} under {label!r} is not a start date we can "
                        "read, so its price is stored as of the day it was read")
            if starts > today:
                warnings.append(
                    f"{label!r} at {price} starts on {starts}, which has not come yet — "
                    "not stored this run; the first run from that day stores it")
                continue
            # The site's own words, in both languages: «بنزين 91» here and
            # "Gasoline 91" from the English edition of the same page.
            fields = {
                "material_label": english.get(material, ""),
                "material_label_ar": label,
                "material_key": material,
                "country_code_alpha2": source.default_region or "SA",
                "currency": source.currency or "SAR", "unit": "liter",
                "tax_included": vat, "price": price,
                # The source's own dating, never our crawl date: the fuel's start day
                # where the page prints one, else the month of the heading.
                "source_date": starts or month,
                "price_basis": "original",
            }
            rows.append(builder.row(provenance="observed", **fields))
            # Ingest dates an observed row by the crawl, so a start day the page prints also
            # lands as the source's own claim, the way gpp.country_rows lands its page's "Last
            # update". Read late, the price still starts on its day (#2199). A fuel with no
            # such line gets no claim: the heading's month is not the day its price started.
            if starts:
                rows.append(builder.row(provenance="reported", as_of_date=starts, **fields))
        if unread:
            warnings.append(
                "the page gave no price for " + ", ".join(sorted(unread)) + " — check whether "
                "the page dropped it or its layout moved")
        yield ScrapedTable(source.source_key, COMMODITY_PRICE.kind, url,
                           builder.header, rows, warnings=warnings)

    def _english_labels(self, source: SourceEntry, warnings: list) -> dict:
        """material key -> the English page's own label. {} when unavailable.

        Same page, same value/label rhythm, English words: the mapping is by
        PRICE, because the two editions publish the same figures in the same
        order and the price is the one thing that cannot be translated."""
        try:
            html = self._fetcher.get(source.base_url.rstrip("/") + PRICES_PATH_EN).text
            lines = page_lines(html)
            start = next(i for i, line in enumerate(lines) if _HEADING_EN in line)
            labels = {}
            for _price, label, _note in parse_pairs(lines, start):
                material = _MATERIALS_EN.get(label.strip().lower())
                if material:
                    labels[material] = label.strip()
            return labels
        except CrawlBlocked:
            raise
        except Exception as exc:
            warnings.append(f"english edition unavailable — labels stay "
                            f"Arabic-only this run: {exc}")
            return {}
