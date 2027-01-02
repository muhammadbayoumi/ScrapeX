"""thefuelprice-chart: fuel prices of 19 Arab countries with their dates (#2241).

The fixture is the 38 real pages of 2027-01-02, each cut to the two parts the connector
reads: the heading that says whether the prices are today's, and the chartData block. So
the counts below are the site's own.
"""
from __future__ import annotations

import json
import re
import sqlite3
import zipfile
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from scrapex import db as dbmod
from scrapex.config import MANIFEST_FILE, load_manifest
from scrapex.connectors.base import CrawlBlocked
from scrapex.connectors.factory import _BUILDERS
from scrapex.connectors.thefuelprice import (
    _ARABIC,
    _ENGLISH,
    COUNTRIES,
    FUELS,
    UNITS,
    TheFuelPriceConnector,
    odd_readings,
    read_country,
)
from scrapex.ingest import ingest_payloads
from scrapex.rowspec import COMMODITY_PRICE, ENRICHMENT, RowView
from scrapex.tax import resolve
from scrapex.units import UNIT_NAMES
from scrapex.vocab import Cadence, ConnectorFamily

TODAY = "2027-01-02"
UNCONFIRMED = {"IQ", "KW", "SD", "TN", "DZ", "YE", "LY", "MR"}
with zipfile.ZipFile(Path(__file__).parent / "fixtures" / "thefuelprice_2027-01-02.zip") as _z:
    PAGES = {name.removesuffix(".html"): _z.read(name).decode("utf-8") for name in _z.namelist()}
_BLOCK = re.compile(r'(<script type="application/json" id="chartData">)(.*?)(</script>)', re.DOTALL)


class _Site:
    def __init__(self, **changed):
        self.pages = {**PAGES, **{name.replace("_", "-"): page for name, page in changed.items()}}
        self.urls: list[str] = []

    def get(self, url):
        self.urls.append(url)
        country, language = url.removeprefix("https://www.thefuelprice.com/F").split("/")
        page = self.pages[f"{country.upper()}-{language}"]
        if isinstance(page, Exception):
            raise page
        return SimpleNamespace(text=page)


def source():
    return next(s for s in load_manifest(MANIFEST_FILE).sources if s.source_key == "THEFUELPRICE")


def crawl(site=None, today=TODAY):
    return list(TheFuelPriceConnector(site or _Site(), today).fetch(source()))


def prices(table):
    view = RowView(COMMODITY_PRICE, table.header)
    return [{c: view.get(row, c) for c in COMMODITY_PRICE.columns} for row in table.rows]


def edited(country, change, languages=("en", "ar")):
    """Both pages of a country after `change(chart)`, as the keywords `_Site` takes."""
    out = {}
    for language in languages:
        page = PAGES[f"{country}-{language}"]
        chart = json.loads(_BLOCK.search(page)[2])
        change(chart)
        text = json.dumps(chart, ensure_ascii=False)
        out[f"{country}_{language}"] = _BLOCK.sub(lambda m, t=text: m[1] + t + m[3], page)
    return out


def newest(rows, country, key):
    return [r for r in rows if (r["country_code_alpha2"], r["material_key"]) == (country, key)][-1]


# ---- the whole site ---------------------------------------------------------------------

def test_every_series_of_every_country_lands_with_its_dates():
    table, details = crawl()
    rows = prices(table)
    assert table.defects == []
    dated = [r for r in rows if r["provenance"] == "reported"]
    assert len(dated) == 10_646                 # 10,648 on the site, less its two prices of 0
    assert len({(r["country_code_alpha2"], r["material_key"]) for r in dated}) == 92
    assert {r["country_code_alpha2"] for r in dated} == set(COUNTRIES)
    assert min(r["as_of_date"] for r in dated) == "1990-01-01"
    assert all(r["as_of_date"] == r["source_date"] for r in dated)
    assert {r["currency"] for r in rows} == {code for _, code in COUNTRIES.values()}
    assert Counter(r["unit"] for r in rows if r["provenance"] == "observed") == {
        "liter": 43, "cylinder": 12, "tonne": 4, "tanaka": 3, "m3": 1}
    assert len(details.rows) == 184             # 92 names in two languages


def test_a_run_costs_two_requests_a_country_and_reads_nothing_else():
    site = _Site()
    crawl(site)
    assert len(site.urls) == len(set(site.urls)) == 38
    assert set(site.urls) == {f"https://www.thefuelprice.com/F{c.lower()}/{lang}"
                              for c in COUNTRIES for lang in ("en", "ar")}


def test_only_a_country_the_site_confirms_has_a_price_of_today():
    table = crawl()[0]
    today = [r for r in prices(table) if r["provenance"] == "observed"]
    assert {r["country_code_alpha2"] for r in today} == set(COUNTRIES) - UNCONFIRMED
    assert all(not r["as_of_date"] for r in today)
    note = next(w for w in table.warnings if "no longer confirms" in w)
    assert set(re.findall(r"\b([A-Z]{2}) \(", note)) == UNCONFIRMED
    assert "KW (2024-01-01)" in note and "LY (2011-03-02)" in note


def test_todays_price_is_the_newest_reading():
    rows = [r for r in prices(crawl()[0]) if r["provenance"] == "observed"]
    diesel = newest(rows, "PS", "DIESEL")
    assert (diesel["price"], diesel["currency"], diesel["unit"], diesel["source_date"]) == (
        "8.12", "ILS", "liter", "2027-01-01")
    assert newest(rows, "BH", "DIESEL")["price"] == "0.245"


# ---- names the English page cannot settle alone -----------------------------------------

def test_yemens_two_markets_are_told_apart_by_the_arabic_page():
    rows = prices(crawl()[0])
    assert {r["material_key"] for r in rows if r["country_code_alpha2"] == "YE"} == {
        "GASOLINE_SANAA", "GASOLINE_ADEN", "DIESEL_SANAA", "DIESEL_ADEN"}
    assert newest(rows, "YE", "DIESEL_SANAA")["price"] == "345"
    assert newest(rows, "YE", "DIESEL_ADEN")["price"] == "220"


def test_the_emirates_cylinders_are_in_pounds_and_egypts_in_kilograms():
    rows = prices(crawl()[0])
    assert {r["material_key"] for r in rows
            if r["country_code_alpha2"] == "AE" and r["unit"] == "cylinder"} == {
        "LPG_25LB", "LPG_50LB"}
    assert newest(rows, "EG", "LPG_25KG")["price"] == "600"


def test_kuwaits_gas_oil_is_diesel_and_lebanons_gallon_is_a_tanaka():
    rows = prices(crawl()[0])
    assert newest(rows, "KW", "DIESEL")["price"] == "0.115"
    assert newest(rows, "LB", "DIESEL")["unit"] == "tanaka"


@pytest.mark.parametrize(("country", "index"), [("YE", 1), ("AE", 4)])
def test_a_changed_arabic_name_is_a_defect_and_never_the_english_guess(country, index):
    def rename(chart):
        chart["series"][index]["name"] = "اسم جديد"
    table = crawl(_Site(**edited(country, rename, ("ar",))))[0]
    assert len(table.defects) == 1 and "اسم جديد" in table.defects[0]
    keys = {r["material_key"] for r in prices(table) if r["country_code_alpha2"] == country}
    assert not keys & {"GASOLINE", "LPG_25KG", "GASOLINE_ADEN", "LPG_25LB"}


def test_one_product_has_one_name_and_the_sites_words_are_kept_beside_it():
    table, details = crawl()
    names = {}
    for r in prices(table):
        names.setdefault(r["material_key"], set()).add((r["material_label"], r["material_label_ar"]))
    assert all(len(one) == 1 for one in names.values()) and len(names) == 40
    view = RowView(ENRICHMENT, details.header)
    diesel = {(view.get(r, "lang"), view.get(r, "raw_value")) for r in details.rows
              if view.get(r, "external_product_id") == "DIESEL"}
    assert {("en", "KW: Gas Oil"), ("ar", "KW: ديزل"), ("ar", "EG: سولار")} <= diesel


def test_every_name_leads_to_a_fuel_and_every_fuel_has_a_name():
    reached = set(_ENGLISH.values()) | {k for by_name in _ARABIC.values() for k in by_name.values()}
    assert reached == set(FUELS)
    assert len({en for en, _ in FUELS.values()}) == len({ar for _, ar in FUELS.values()}) == len(FUELS)
    assert set(UNITS.values()) <= set(UNIT_NAMES)


# ---- what the site changes must be loud -------------------------------------------------

@pytest.mark.parametrize(("field", "value"), [("name", "Hydrogen"), ("unit", "Barrel")])
def test_an_unknown_fuel_or_unit_is_a_defect_and_the_rest_still_lands(field, value):
    def change(chart):
        chart["series"][2][field] = value
    tables = crawl(_Site(**edited("QA", change, ("en",))))
    assert len(tables) == 1                     # no names, or ingest would drop Qatar's
    assert len(tables[0].defects) == 1 and value in tables[0].defects[0]
    rows = prices(tables[0])
    assert {r["material_key"] for r in rows if r["country_code_alpha2"] == "QA"} == {
        "GASOLINE_91", "GASOLINE_95"}
    assert {r["country_code_alpha2"] for r in rows} == set(COUNTRIES)


def _other_currency(chart):
    chart["currency"] = "US Dollar"


def _wrong_order(chart):
    chart["series"][0]["data"].reverse()


def _same_day_twice(chart):
    chart["series"][0]["data"].append(chart["series"][0]["data"][-1])


def _negative(chart):
    chart["series"][0]["data"][-1][1] = -2


def _no_price(chart):
    chart["series"][0]["data"][-1][1] = None


def _no_series(chart):
    chart["series"] = []


def _all_zero(chart):
    chart["series"][0]["data"] = [["2026-01-01", 0]]


def _same_fuel_twice(chart):
    chart["series"][1]["name"] = chart["series"][0]["name"]


@pytest.mark.parametrize(("change", "says"), [
    (_other_currency, "US Dollar"), (_wrong_order, "not in date order"),
    (_same_day_twice, "not in date order"), (_negative, "not a dated price"),
    (_no_price, "not a dated price"), (_no_series, "holds no series"),
    (_all_zero, "no price at all"), (_same_fuel_twice, "same fuel"),
])
def test_a_shape_it_does_not_know_costs_that_country_and_says_so(change, says):
    table = crawl(_Site(**edited("QA", change)))[0]
    assert len(table.defects) == 1
    assert table.defects[0].startswith("QA: ") and says in table.defects[0]
    assert {r["country_code_alpha2"] for r in prices(table)} == set(COUNTRIES) - {"QA"}


def test_two_pages_that_disagree_are_not_paired():
    def later(chart):
        chart["series"][0]["data"][-1][1] = 9.99
    table = crawl(_Site(**edited("QA", later, ("ar",))))[0]
    assert "hold different readings" in table.defects[0]


@pytest.mark.parametrize(("find", "put", "says"), [
    ("Today&#x27;s selling prices", "Prices", "whether its prices are current"),
    ('id="fuel_prices_today"', 'id="other"', "whether its prices are current"),
    ('id="chartData"', 'id="other"', "no chartData"),
    ('"lang":"en"', '"lang":"ar"', "not the en page's"),
])
def test_a_moved_page_is_a_defect(find, put, says):
    page = PAGES["QA-en"]
    if find not in page:                        # how the page escapes the apostrophe
        find = find.replace("&#x27;", "'")
    assert page.count(find) == 1
    table = crawl(_Site(QA_en=page.replace(find, put)))[0]
    assert len(table.defects) == 1 and says in table.defects[0]


def test_a_price_in_the_new_ouguiya_is_not_filed_under_the_old_one():
    def add(chart):
        chart["series"][0]["data"].append(["2018-01-01", 40.1])
    table = crawl(_Site(**edited("MR", add)))[0]
    assert "ouguiya" in table.defects[0]


def test_a_block_or_his_stop_ends_the_run_and_a_site_that_is_gone_fails_it():
    with pytest.raises(CrawlBlocked):
        crawl(_Site(EG_en=CrawlBlocked("refused")))
    with pytest.raises(ValueError, match="no country page"):
        crawl(_Site(**{f"{c}_en": ValueError("gone") for c in COUNTRIES}))


# ---- odd prices -------------------------------------------------------------------------

def test_the_two_zeros_are_refused_and_the_four_typing_errors_kept_out_loud():
    table = crawl()[0]
    zero = [w for w in table.warnings if "price of 0" in w]
    assert zero == [f"SD {key}: the price of 0 on 2018-01-01 is refused"
                    for key in ("GASOLINE_IMPORTED", "DIESEL_IMPORTED")]
    odd = [w for w in table.warnings if "far from" in w]
    assert [w.split(" is far")[0] for w in odd] == [
        "PS LPG_48KG: 48 on 2025-08-01", "LB GASOLINE_98: 1674.0 on 2023-06-02",
        "LB LPG_10KG: 5660 on 2021-08-05", "LB LPG_10KG: 28600 on 2022-02-16"]
    assert any(r["price"] == "48" and r["as_of_date"] == "2025-08-01" for r in prices(table))


@pytest.mark.parametrize(("values", "odd"), [
    ((100, 201, 100), 1), ((100, 200, 100), 0), ((100, 49, 100), 1), ((100, 50, 100), 0),
    ((100, 300, 125), 1), ((100, 300, 126), 0),         # the neighbours must agree
    ((100, 300, 300), 0), ((100, 300), 0),              # a price that moved and stayed
])
def test_an_odd_reading_stands_alone_between_two_that_agree(values, odd):
    readings = [(f"2026-01-0{i}", Decimal(v)) for i, v in enumerate(values, 1)]
    assert len(odd_readings(readings)) == odd


def test_a_price_announced_ahead_waits_for_its_day():
    table = crawl(today="2026-12-31")[0]
    rows = prices(table)
    assert max(r["source_date"] for r in rows) == "2026-12-31"
    assert newest(rows, "QA", "DIESEL")["source_date"] < "2026-12-31"
    assert any(w.startswith("QA DIESEL: 1 price(s) dated after today, up to 2027-01-01")
               for w in table.warnings)
    assert crawl(today="1989-12-31")[0].rows == []


# ---- the warehouse ----------------------------------------------------------------------

@pytest.fixture()
def conn(tmp_path):
    c = dbmod.connect(tmp_path / "w.db")
    dbmod.migrate(c)
    c.row_factory = sqlite3.Row
    yield c
    c.close()


def store(conn, tables, day=TODAY):
    payloads = [t.to_payload().model_copy(update={"scraped_at": f"{day}T06:00:00Z"})
                for t in tables]
    return ingest_payloads(conn, source(), payloads)


def history(conn, country, key):
    return [tuple(r) for r in conn.execute(
        "SELECT po.business_date, po.price FROM price_observation po "
        "JOIN source_offer so USING (offer_id) JOIN source_variant sv USING (source_variant_id) "
        "JOIN source_product sp USING (source_product_id) "
        "WHERE so.country_code_alpha2 = ? AND sp.external_product_id = ? "
        "AND po.provenance = 'reported' ORDER BY 1", (country, key))]


def test_the_whole_history_is_stored_once_and_a_new_price_adds_one_row(conn):
    first = store(conn, crawl())
    assert first.errors == [] and first.rejected_out_of_scope == 0
    assert first.observations == 8_485          # the changes, and 63 prices of today
    assert history(conn, "BH", "DIESEL")[-2:] == [("2025-12-30", 0.2), ("2026-12-02", 0.245)]

    again = store(conn, crawl())
    assert again.observations == 0
    # Nothing is renamed by either run: the 80 events are the 40 products and their variants.
    assert [tuple(r) for r in conn.execute(
        "SELECT change_type, COUNT(*) FROM change_event GROUP BY 1")] == [("new", 80)]

    def dearer(chart):
        chart["series"][3]["data"].append(["2027-01-05", 0.25])
    store(conn, crawl(_Site(**edited("BH", dearer)), today="2027-01-06"),
          day="2027-01-06")
    assert history(conn, "BH", "DIESEL")[-2:] == [("2026-12-02", 0.245), ("2027-01-05", 0.25)]
    assert history(conn, "QA", "GASOLINE_91")[-1] == ("2027-01-01", 2.0)


def test_a_country_the_site_gave_up_on_keeps_its_last_price_and_its_date(conn):
    store(conn, crawl())
    assert history(conn, "KW", "DIESEL")[-1][1] == 0.115
    seen = conn.execute(
        "SELECT COUNT(*) FROM price_observation po JOIN source_offer so USING (offer_id) "
        "WHERE so.country_code_alpha2 = 'KW' AND po.provenance = 'observed'").fetchone()[0]
    assert seen == 0


def test_the_new_units_have_words_in_both_languages(conn):
    store(conn, crawl())
    words = {r["unit_code"]: (r["name"], r["name_ar"])
             for r in conn.execute("SELECT unit_code, name, name_ar FROM selling_unit")}
    assert words["cylinder"] == ("cylinder", "أسطوانة")
    assert words["tanaka"] == ("20-litre can (tanaka)", "صفيحة (20 لتر)")


# ---- the registration -------------------------------------------------------------------

def test_it_runs_weekly_and_names_the_countries_the_connector_reads():
    entry = source()
    assert entry.active and entry.cadence == Cadence.WEEKLY
    assert entry.family in _BUILDERS and entry.family == ConnectorFamily.THEFUELPRICE_CHART
    assert entry.extract[0].regions == list(COUNTRIES)
    assert len(crawl()[0].rows) > entry.min_expected_rows
    # The site states no tax clause, and the manifest claims none for it.
    assert not resolve({}, "SA", "DIESEL").verified and not entry.tax


def test_a_country_alone_reads_the_same_as_in_a_run():
    one = read_country("LY", PAGES["LY-en"], PAGES["LY-ar"])
    assert not one.confirmed and one.currency == "LYD"
    assert [(s.key, len(s.readings)) for s in one.series] == [("GASOLINE", 2), ("DIESEL", 2)]
