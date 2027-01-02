"""aramco-fuel-page — the official Saudi monthly prices, live-shaped.

The fixture is a window CUT FROM THE LIVE PAGE on 2026-07-23 (React build,
styles and all): a fabricated fixture would prove nothing (the GPP lesson).
"""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scrapex import db as dbmod
from scrapex import dieselsheet
from scrapex.config import ExtractSpec, SourceEntry
from scrapex.connectors.aramco import (
    _MONTHS, AramcoFuelConnector, page_lines, parse_month, parse_pairs,
    parse_start,
)
from scrapex.ingest import ingest_payloads
from scrapex.rowspec import COMMODITY_PRICE, RowView
from scrapex.vocab import ExtractKind, ExtractScope

FX = Path(__file__).parent / "fixtures"
HTML = (FX / "aramco_retail_fuels.html").read_text(encoding="utf-8")

# The section as the page carried it on 2027-01-02, classes removed (#2242). The heading
# still names December; only diesel states the day its price started.
STARTS = "اعتبارًا من 1 يناير 2027"
JANUARY = f"""<h2>أسعار المنتجات لشهر ديسمبر 2026 م (﷼ / لتر)</h2>
<div><h3>2.18</h3><p>بنزين 91</p></div>
<div><h3>2.33</h3><p>بنزين 95</p></div>
<div><h3>3.89</h3><p>بنزين 98</p></div>
<div><h3>2.21</h3><p>ديزل</p><p>{STARTS}</p></div>
<div><h3>1.75</h3><p>الكيروسين</p></div>
<h2>اكتشف وقود أرامكو برو فورس الجديد</h2><p>اقرأ المزيد</p>"""
JANUARY_EN = """<h2>Prices for the month of December 2026 (﷼ /liter)</h2>
<div><h3>2.18</h3><p>Gasoline 91</p></div>
<div><h3>2.33</h3><p>Gasoline 95</p></div>
<div><h3>3.89</h3><p>Gasoline 98</p></div>
<div><h3>2.21</h3><p>Diesel</p><p>Effective from January 1, 2027</p></div>
<div><h3>1.75</h3><p>Kerosene</p></div>"""
FUELS = {"GASOLINE_91", "GASOLINE_95", "GASOLINE_98", "DIESEL", "KEROSENE"}


class _Resp:
    def __init__(self, text): self.text = text


class _StubFetcher:
    def __init__(self): self.requests_count = 0
    def get(self, url, **kwargs):
        self.requests_count += 1
        assert url.endswith("/ar/what-we-do/energy-products/retail-fuels")
        return _Resp(HTML)
    def close(self): pass


def make_entry() -> SourceEntry:
    return SourceEntry.model_validate(dict(
        source_key="ARAMCO_FUEL_SA", source_name="أرامكو السعودية",
        base_url="https://www.aramco.com", family="aramco-fuel-page",
        cadence="monthly", authority="official", currency="SAR",
        default_region="SA", vat_mode="incl",
        extract=[ExtractSpec(kind=ExtractKind.COMMODITY_PRICE,
                             scope=ExtractScope.LATEST_ONLY,
                             materials=["GASOLINE_91", "GASOLINE_95",
                                        "GASOLINE_98", "DIESEL", "KEROSENE"],
                             regions=["SA"])],
    ))


# ---- pure parsers ------------------------------------------------------------

def test_the_heading_month_parses_to_the_sources_own_date():
    lines = page_lines(HTML)
    heading = next(l for l in lines if "أسعار المنتجات لشهر" in l)
    assert parse_month(heading) == "2026-07-01"


def test_an_unreadable_month_is_loud_never_todays_date():
    with pytest.raises(ValueError, match="readable month"):
        parse_month("أسعار المنتجات لشهر ~~~ ؟؟")


def test_pairs_read_in_page_order_and_a_thin_page_is_loud():
    lines = page_lines(HTML)
    start = next(i for i, l in enumerate(lines) if "أسعار المنتجات لشهر" in l)
    pairs = parse_pairs(lines, start)
    assert ("2.18", "بنزين 91", "") in pairs and ("1.79", "ديزل", "") in pairs
    # The first line of the page's text after the list ends it, and is nobody's note.
    assert len(pairs) == 5 and pairs[-1] == ("1.75", "الكيروسين", "")
    with pytest.raises(ValueError, match="layout has changed"):
        parse_pairs(["heading", "1.0", "بنزين 91", "prose"], 0)


@pytest.mark.parametrize("note, day", [
    (STARTS, "2027-01-01"),
    ("اعتباراً من 11 أغسطس 2026 م", "2026-08-11"),     # the tanween after the alef
    ("اعتبارا من ١ يناير ٢٠٢٧", "2027-01-01"),          # no tanween, Arabic-Indic digits
])
def test_a_start_line_reads_as_its_day(note, day):
    assert parse_start(note) == day


@pytest.mark.parametrize("note", [
    "اعتبارًا من 31 فبراير 2027", "اعتبارًا من 1 ينير 2027", "اعتبارًا من يناير 2027",
    "اعتبارًا من 1 يناير 2027 وحتى إشعار آخر", "1 يناير 2027", "شامل الضريبة",
])
def test_any_other_line_is_not_a_start_day(note):
    with pytest.raises(ValueError):
        parse_start(note)


# ---- the full fetch ----------------------------------------------------------

def _fetch(arabic: str, english: str | None = None):
    """(observed rows by fuel, claims by fuel, warnings) of one read of these two pages."""
    class _Pages(_StubFetcher):
        def get(self, url, **kwargs):
            self.requests_count += 1
            if "/en/" in url:
                assert english is not None
                return _Resp(english)
            return _Resp(arabic)

    table = next(iter(AramcoFuelConnector(_Pages()).fetch(make_entry())))
    view = RowView(COMMODITY_PRICE, table.header)
    read = [view.as_dict(r) for r in table.rows]
    rows = {r["material_key"]: r for r in read if r["provenance"] == "observed"}
    claims = {r["material_key"]: r for r in read if r["provenance"] == "reported"}
    assert len(read) == len(rows) + len(claims)
    return rows, claims, table.warnings


def _about_the_list(warnings):
    """The warnings about the price list; a page with no English edition adds its own."""
    return [w for w in warnings if not w.startswith("english edition unavailable")]


def test_aramco_emits_the_five_official_rows():
    rows, claims, warnings = _fetch(HTML)

    assert set(rows) == FUELS and not claims        # July's page printed no start day
    assert not _about_the_list(warnings)
    g91 = rows["GASOLINE_91"]
    assert g91["price"] == "2.18"
    assert g91["currency"] == "SAR" and g91["unit"] == "liter"
    assert g91["country_code_alpha2"] == "SA" and g91["tax_included"] == "1"
    # The heading month is the SOURCE's dating, never our crawl date.
    assert g91["source_date"] == "2026-07-01" and g91["as_of_date"] == ""
    assert g91["price_basis"] == "original"
    assert rows["KEROSENE"]["price"] == "1.75"


def test_only_the_fuel_that_prints_its_start_day_gets_a_claim():
    """The heading says December, diesel starts on 1 January, gasoline 98 states no day."""
    rows, claims, warnings = _fetch(JANUARY, JANUARY_EN)

    assert {m: r["price"] for m, r in rows.items()} == {
        "GASOLINE_91": "2.18", "GASOLINE_95": "2.33", "GASOLINE_98": "3.89",
        "DIESEL": "2.21", "KEROSENE": "1.75"}
    assert claims == {"DIESEL": {**rows["DIESEL"], "provenance": "reported",
                                 "as_of_date": "2027-01-01"}}
    assert rows["DIESEL"]["source_date"] == "2027-01-01"
    assert rows["GASOLINE_98"]["source_date"] == "2026-12-01"
    # The English edition carries the same line, and kerosene is named past it.
    assert rows["DIESEL"]["material_label"] == "Diesel"
    assert rows["KEROSENE"]["material_label"] == "Kerosene"
    assert warnings == []


@pytest.mark.parametrize("line", ["السعر شامل الضريبة", "اعتبارًا من 31 فبراير 2027",
                                  "اعتبارًا من 1 ينير 2027"])
def test_a_line_that_is_no_start_day_is_named_and_dates_nothing(line):
    rows, claims, warnings = _fetch(JANUARY.replace(STARTS, line), JANUARY_EN)
    assert set(rows) == FUELS and rows["DIESEL"]["price"] == "2.21"
    assert not claims and rows["DIESEL"]["source_date"] == "2026-12-01"
    assert len(warnings) == 1 and line in warnings[0] and "ديزل" in warnings[0]


def test_an_unreadable_start_day_under_the_last_fuel_is_named_too():
    """No price follows it, so only its first words tell it from the text after the list."""
    line = "اعتبارًا من مطلع يناير"
    page = JANUARY.replace("الكيروسين</p>", f"الكيروسين</p><p>{line}</p>")
    rows, claims, warnings = _fetch(page, JANUARY_EN)
    assert set(rows) == FUELS and set(claims) == {"DIESEL"}
    assert len(warnings) == 1 and line in warnings[0]


def test_a_list_that_ends_early_names_the_fuels_it_lost():
    """Two strange lines under diesel end the list there, and kerosene is not read."""
    page = JANUARY.replace(f"<p>{STARTS}</p>", "<p>ملاحظة</p><p>أخرى</p>")
    rows, _claims, warnings = _fetch(page, JANUARY_EN)
    assert set(rows) == FUELS - {"KEROSENE"}
    assert len(warnings) == 1 and "no price for KEROSENE" in warnings[0]


def test_a_price_that_has_not_started_is_not_stored_as_todays():
    page = JANUARY.replace("يناير 2027", "يناير 2999")
    rows, claims, warnings = _fetch(page, JANUARY_EN)
    assert set(rows) == FUELS - {"DIESEL"} and not claims
    assert len(warnings) == 1 and "2999-01-01" in warnings[0] and "2.21" in warnings[0]


def test_a_price_that_starts_today_is_stored_and_dated():
    today = datetime.now(UTC).date()
    month = next(name for name, number in _MONTHS.items() if number == today.month)
    page = JANUARY.replace(STARTS, f"اعتبارًا من {today.day} {month} {today.year}")
    rows, claims, warnings = _fetch(page, JANUARY_EN)
    assert set(rows) == FUELS and warnings == []
    assert claims["DIESEL"]["as_of_date"] == today.isoformat()


def test_an_unmapped_label_is_dropped_out_loud():
    rows, _claims, warnings = _fetch(HTML.replace("بنزين 98", "وقود مستقبلي غامض"))

    assert set(rows) == FUELS - {"GASOLINE_98"}
    assert any("وقود مستقبلي غامض" in w for w in warnings), \
        "an unknown fuel label vanished without a word"


def test_a_redesigned_page_fails_loud_not_empty():
    class _Redesigned(_StubFetcher):
        def get(self, url, **kwargs):
            self.requests_count += 1
            return _Resp("<html><body><h1>Welcome</h1></body></html>")

    with pytest.raises(ValueError, match="layout change"):
        next(iter(AramcoFuelConnector(_Redesigned()).fetch(make_entry())))


def test_aramco_end_to_end_into_warehouse():
    entry = make_entry()
    table = next(iter(AramcoFuelConnector(_StubFetcher()).fetch(entry)))
    conn: sqlite3.Connection = dbmod.connect(":memory:")
    try:
        dbmod.migrate(conn)
        result = ingest_payloads(conn, entry, [table.to_payload()])
        offers = conn.execute("SELECT COUNT(*) FROM source_offer").fetchone()[0]
    finally:
        conn.close()
    assert result.observations == 5 and not result.errors
    assert offers == 5


def _read_on(conn, day: str, html: str):
    """One crawl of this page on that day, stored as the job stores it."""
    class _Page(_StubFetcher):
        def get(self, url, **kwargs):
            self.requests_count += 1
            return _Resp(html)

    entry = make_entry()
    table = next(iter(AramcoFuelConnector(_Page()).fetch(entry)))
    payload = table.to_payload().model_copy(update={"scraped_at": f"{day}T07:00:00Z"})
    result = ingest_payloads(conn, entry, [payload])
    assert not result.errors
    return result


def _diesel_rows(conn):
    return [(r[5], r[4], r[6]) for r in dieselsheet.sheet_rows(conn) if r[0] == "SAU"]


@pytest.fixture
def conn():
    c = dbmod.connect(":memory:")
    dbmod.migrate(c)
    yield c
    c.close()


def test_a_price_read_late_starts_on_the_day_the_page_prints(conn):
    """The PC was off over 1 January: the page is read on the 20th (#2199)."""
    _read_on(conn, "2026-07-25", HTML)
    _read_on(conn, "2027-01-20", JANUARY)
    assert _diesel_rows(conn) == [("2026-07-25", 1.79, ""), ("2027-01-01", 2.21, 1.79)]


def test_read_on_its_first_day_the_claim_adds_no_row(conn):
    """His warehouse on 2027-01-02: 2.21 was read on the 1st, and the line agrees."""
    _read_on(conn, "2026-07-25", HTML)
    _read_on(conn, "2027-01-01", JANUARY.replace(f"<p>{STARTS}</p>", ""))
    again = _read_on(conn, "2027-01-02", JANUARY)
    assert again.observations == 0
    assert _diesel_rows(conn) == [("2026-07-25", 1.79, ""), ("2027-01-01", 2.21, 1.79)]


def test_a_price_with_no_start_day_starts_when_it_is_read(conn):
    """The heading's month dates nothing: read on 12 December, the 1st is not claimed."""
    _read_on(conn, "2026-07-25", HTML)
    _read_on(conn, "2026-12-12", JANUARY.replace(f"<p>{STARTS}</p>", ""))
    assert _diesel_rows(conn) == [("2026-07-25", 1.79, ""), ("2026-12-12", 2.21, 1.79)]
