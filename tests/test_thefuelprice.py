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
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from scrapex import db as dbmod
from scrapex import dieselsheet
from scrapex.config import MANIFEST_FILE, load_manifest
from scrapex.connectors import thefuelprice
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


#: Each series' last price, set down by hand from the names on the pages and not from the
#: connector's maps, which could send one fuel's history to another and still count 92.
LAST = """
SA SAR GASOLINE_98 liter 2026-12-01 3.89
SA SAR GASOLINE_95 liter 2026-11-01 2.33
SA SAR GASOLINE_91 liter 2026-11-01 2.18
SA SAR DIESEL liter 2026-11-01 1.79
SA SAR KEROSENE liter 2026-11-01 1.75
SA SAR LPG_12_5KG cylinder 2026-11-01 26.23
EG EGP GASOLINE_80 liter 2026-12-10 22.75
EG EGP GASOLINE_92 liter 2026-12-10 24.5
EG EGP GASOLINE_95 liter 2026-12-10 26.5
EG EGP DIESEL liter 2026-12-10 22.5
EG EGP KEROSENE liter 2026-12-10 22.5
EG EGP LPG_12_5KG cylinder 2026-12-10 300
EG EGP LPG_25KG cylinder 2026-12-10 600
EG EGP NGV m3 2026-11-01 13
IQ IQD GASOLINE_REGULAR liter 2016-01-17 450
IQ IQD GASOLINE_95 liter 2016-01-17 750
IQ IQD GASOLINE_IMPORTED liter 2016-01-17 900
JO JOD GASOLINE_90 liter 2027-01-01 0.98
JO JOD GASOLINE_95 liter 2027-01-01 1.275
JO JOD GASOLINE_98 liter 2027-01-01 1.425
JO JOD DIESEL liter 2027-01-01 0.85
JO JOD KEROSENE liter 2027-01-01 0.55
JO JOD LPG_12_5KG cylinder 2027-01-01 7
JO JOD LPG_50KG cylinder 2027-01-01 37.35
JO JOD FUEL_OIL_3_5 tonne 2027-01-01 473.78
JO JOD FUEL_OIL_1 tonne 2027-01-01 508.89
JO JOD JET_FUEL_LOCAL liter 2027-01-01 0.719
JO JOD JET_FUEL_FOREIGN liter 2027-01-01 0.724
JO JOD JET_FUEL_CHARTER liter 2027-01-01 0.739
JO JOD FUEL_OIL_BUNKER tonne 2027-01-01 473.78
JO JOD DIESEL_BUNKER liter 2027-01-01 0.85
JO JOD ASPHALT tonne 2027-01-01 531.11
AE AED GASOLINE_98 liter 2027-01-01 3.07
AE AED GASOLINE_95 liter 2027-01-01 2.95
AE AED GASOLINE_91 liter 2027-01-01 2.88
AE AED DIESEL liter 2027-01-01 3.54
AE AED LPG_25LB cylinder 2026-01-01 54
AE AED LPG_50LB cylinder 2026-01-01 108
OM OMR GASOLINE_91 liter 2025-10-01 0.229
OM OMR GASOLINE_95 liter 2025-10-01 0.239
OM OMR GASOLINE_98 liter 2026-11-01 0.399
OM OMR DIESEL liter 2027-01-01 0.333
PS ILS GASOLINE_95 liter 2027-01-01 7.69
PS ILS GASOLINE_98 liter 2027-01-01 9.75
PS ILS DIESEL liter 2027-01-01 8.12
PS ILS KEROSENE liter 2027-01-01 8.12
PS ILS LPG_5KG cylinder 2027-01-01 40
PS ILS LPG_12KG cylinder 2027-01-01 95
PS ILS LPG_48KG cylinder 2027-01-01 380
QA QAR GASOLINE_95 liter 2027-01-01 2.1
QA QAR GASOLINE_91 liter 2027-01-01 2
QA QAR DIESEL liter 2027-01-01 2.05
LB LBP GASOLINE_95 tanaka 2026-12-31 2130000
LB LBP GASOLINE_98 tanaka 2026-12-31 2148000
LB LBP DIESEL tanaka 2026-12-31 1900000
LB LBP LPG_10KG cylinder 2026-12-31 1711000
MA MAD GASOLINE_95 liter 2026-12-16 14.09
MA MAD DIESEL liter 2026-12-16 14.68
BH BHD GASOLINE_91 liter 2026-12-02 0.218
BH BHD GASOLINE_95 liter 2026-12-02 0.238
BH BHD GASOLINE_98 liter 2026-12-02 0.378
BH BHD DIESEL liter 2026-12-02 0.245
SY SYP GASOLINE_90 liter 2026-11-15 185
SY SYP GASOLINE_95 liter 2026-11-15 195
SY SYP HEATING_OIL liter 2026-11-15 150
SY SYP LPG_10KG cylinder 2026-11-15 1600
KW KWD GASOLINE_91 liter 2024-01-01 0.085
KW KWD GASOLINE_95 liter 2024-01-01 0.105
KW KWD GASOLINE_98 liter 2024-01-01 0.215
KW KWD DIESEL liter 2024-01-01 0.115
KW KWD KEROSENE liter 2024-01-01 0.115
SD SDG GASOLINE_IMPORTED liter 2023-02-01 547
SD SDG DIESEL_IMPORTED liter 2023-02-01 628
TN TND GASOLINE liter 2022-11-24 2.525
TN TND DIESEL_SUPER liter 2022-11-24 2.55
TN TND GASOLINE_SUPER liter 2022-11-24 2.855
TN TND DIESEL_50 liter 2022-11-24 2.205
TN TND DIESEL liter 2022-11-24 1.985
TN TND LPG cylinder 2022-09-18 8.8
DZ DZD GASOLINE_REGULAR liter 2020-06-06 43.71
DZ DZD GASOLINE_UNLEADED liter 2020-06-06 45.62
DZ DZD GASOLINE_SUPER liter 2020-06-06 45.97
DZ DZD DIESEL liter 2020-06-06 29.01
YE YER GASOLINE_SANAA liter 2020-04-02 295
YE YER GASOLINE_ADEN liter 2020-04-02 165
YE YER DIESEL_SANAA liter 2020-04-02 345
YE YER DIESEL_ADEN liter 2020-04-02 220
LY LYD GASOLINE liter 2011-03-02 0.15
LY LYD DIESEL liter 2011-03-02 0.2
MR MRO GASOLINE liter 2014-07-15 401
MR MRO HEATING_OIL liter 2014-07-15 384.6
MR MRO LPG_12KG cylinder 2014-07-15 3020
"""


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
    last = {(r["country_code_alpha2"], r["material_key"]): r for r in dated}    # oldest first
    assert [" ".join((c, r["currency"], key, r["unit"], r["as_of_date"], r["price"]))
            for (c, key), r in last.items()] == LAST.split("\n")[1:-1]
    assert {(r["tax_included"], r["price_basis"]) for r in rows} == {("1", "original")}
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


def test_an_unconfirmed_country_with_no_fuel_it_knows_does_not_end_the_run():
    def change(chart):
        for series in chart["series"]:
            series["unit"] = "Barrel"
    table = crawl(_Site(**edited("LY", change, ("en",))))[0]
    assert [d[:4] for d in table.defects] == ["LY: ", "LY: "]
    assert {r["country_code_alpha2"] for r in prices(table)} == set(COUNTRIES) - {"LY"}


@pytest.mark.parametrize("languages", [("en",), ("en", "ar")])
def test_a_gallon_is_a_tanaka_only_where_the_arabic_page_says_so(languages):
    """Lebanon's is «صفيحة», 20 litres; any other country's would be another measure."""
    def change(chart):
        chart["series"][0]["unit"] = "Gallon" if chart["lang"] == "en" else "غالون"
    table = crawl(_Site(**edited("QA", change, languages)))[0]
    assert len(table.defects) == 1 and "'Gallon'" in table.defects[0]
    assert {r["unit"] for r in prices(table) if r["country_code_alpha2"] == "QA"} == {"liter"}


def test_every_run_says_that_syrias_fall_is_a_new_pound_and_not_a_price():
    table = crawl()[0]
    said = [w for w in table.warnings if w.startswith("SY: ")]
    assert len(said) == 1 and "from 2025-01-01 are on the scale of the new pound" in said[0]
    assert "up to 2023-01-03 on the scale of the old one" in said[0]
    assert said[0].endswith("is not a price change")
    days = {r["as_of_date"] for r in prices(table)
            if r["country_code_alpha2"] == "SY" and r["as_of_date"]}
    assert {"2023-01-03", "2025-01-01"} <= days
    assert not [d for d in days if "2023-01-03" < d < "2025-01-01"]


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


def test_with_no_date_given_today_is_the_utc_day(monkeypatch):
    """The scheduled run gives none: 31 December in UTC, already 2027 in his zone."""
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 31, 22, 30, tzinfo=UTC).astimezone(tz)
    monkeypatch.setattr(thefuelprice, "datetime", Clock)
    table = next(iter(TheFuelPriceConnector(_Site()).fetch(source())))
    assert max(r["source_date"] for r in prices(table)) == "2026-12-31"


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


def _palestine(*readings):
    """A Palestine whose diesel ends in these readings instead of the January price,
    and of December's when they give one."""
    def change(chart):
        diesel = next(s for s in chart["series"] if s["name"] in ("Diesel", "ديزل", "سولار"))
        assert diesel["data"][-2:] == [["2026-12-01", 8.49], ["2027-01-01", 8.12]]
        first = -2 if readings and readings[0][0] == "2026-12-01" else -1
        diesel["data"][first:] = [list(r) for r in readings]
    return _Site(**edited("PS", change))


def _sheet(conn, since="2026-12-01"):
    return [(r[5], r[4], r[6]) for r in dieselsheet.sheet_rows(conn)
            if r[0] == "PSE" and r[5] >= since]


@pytest.mark.parametrize(("first", "then", "rows"), [
    # posted late: we read December's price on 2 January, before the site gave January's
    ((), (("2027-01-01", 8.12),), [("2027-01-01", 8.12, 8.49)]),
    # corrected after we read it
    ((("2027-01-01", 8.12),), (("2027-01-01", 8.02),), [("2027-01-01", 8.02, 8.49)]),
    # dated the very day we read it: stored once, as what we saw
    ((("2027-01-02", 8.12),), (("2027-01-02", 8.12),), [("2027-01-02", 8.12, 8.49)]),
])
def test_a_late_or_corrected_price_writes_no_change_the_site_never_made(conn, first, then, rows):
    store(conn, crawl(_palestine(*first)))
    for day in ("2027-01-09", "2027-01-16"):
        store(conn, crawl(_palestine(*then), today=day), day=day)
        assert _sheet(conn)[1:] == rows


@pytest.mark.parametrize(("runs", "rows"), [
    # December corrected under our reading of it, then January back at the figure we had read
    ((("2026-12-05", ()), ("2027-01-02", (("2027-01-01", 8.49),)),
      ("2027-01-09", (("2026-12-01", 8.4), ("2027-01-01", 8.49)))),
     [("2026-12-01", 8.4), ("2026-12-05", 8.49)]),
    # January posted late and February back at December's price, both after a month unread
    ((("2027-01-02", ()), ("2027-02-06", (("2027-01-01", 8.12), ("2027-02-01", 8.49)))),
     [("2026-12-01", 8.49), ("2027-01-01", 8.12), ("2027-01-02", 8.49)]),
    # at that figure for the second time already: an older, closed period holds it too
    ((("2026-12-05", ()), ("2027-01-02", (("2027-01-01", 8.12),)),
      ("2027-02-02", (("2027-01-01", 8.12), ("2027-02-01", 8.49))),
      ("2027-03-09", (("2027-01-01", 8.12), ("2027-02-01", 8.4), ("2027-03-01", 8.49)))),
     [("2026-12-01", 8.49), ("2027-01-01", 8.12), ("2027-02-01", 8.4), ("2027-02-02", 8.49)]),
])
def test_a_price_the_site_returned_to_is_the_newest_row(conn, runs, rows):
    """Ingest skips the dated return, since our reading holds its price: the day is ours."""
    for day, readings in runs:
        store(conn, crawl(_palestine(*readings), today=day), day=day)
    assert [(d, p) for d, p, _ in _sheet(conn)] == rows       # in the very run that finds it
    store(conn, crawl(_palestine(*runs[-1][1]), today="2027-03-16"), day="2027-03-16")
    assert [(d, p) for d, p, _ in _sheet(conn)] == rows       # and while it stays so


def test_a_price_the_site_takes_back_ends_on_the_day_we_saw_it_gone(conn):
    """The older figure is the newest price again, and we had read it after the other's date."""
    for day, readings in (("2027-01-02", ()), ("2027-01-09", (("2027-01-01", 8.12),)),
                          ("2027-01-16", ())):
        store(conn, crawl(_palestine(*readings), today=day), day=day)
    assert [(d, p) for d, p, _ in _sheet(conn)] == [
        ("2026-12-01", 8.49), ("2027-01-01", 8.12), ("2027-01-16", 8.49)]


def test_a_date_given_later_for_the_price_returned_to_leaves_one_change(conn):
    """January's price, which we had read after that date, is not confirmed any more."""
    for day, readings in (("2027-02-06", (("2027-01-01", 8.12),)), ("2027-02-13", ()),
                          ("2027-03-09", (("2027-01-01", 8.12), ("2027-02-01", 8.49)))):
        store(conn, crawl(_palestine(*readings), today=day), day=day)
    assert [(d, p) for d, p, _ in _sheet(conn)] == [
        ("2026-12-01", 8.49), ("2027-01-01", 8.12), ("2027-02-01", 8.49)]


def test_a_price_the_site_no_longer_confirms_does_not_come_back(conn, monkeypatch):
    """Our December reading, then January posted late by a page that confirms nothing."""
    store(conn, crawl(_palestine()))
    monkeypatch.setattr(thefuelprice, "_is_confirmed", lambda soup: False)
    store(conn, crawl(_palestine(("2027-01-01", 8.12)), today="2027-01-09"), day="2027-01-09")
    assert _sheet(conn) == [("2026-12-01", 8.49, 8.99), ("2027-01-01", 8.12, 8.49)]


def test_a_price_posted_late_after_a_correction_still_writes_one_change(conn):
    """Two prices are dated 1 January; the later one is in force when we read it again."""
    for day, readings in (("2027-01-02", (("2027-01-01", 8.12),)),
                          ("2027-01-09", (("2027-01-01", 8.02),)),
                          ("2027-01-16", (("2027-01-01", 8.02), ("2027-01-08", 7.9)))):
        store(conn, crawl(_palestine(*readings), today=day), day=day)
    assert _sheet(conn)[1:] == [("2027-01-01", 8.02, 8.49), ("2027-01-08", 7.9, 8.02)]


def test_a_price_that_returns_on_the_day_we_read_it_is_a_change(conn):
    """December's figure again, dated the crawl day: the store holds it as observed only."""
    back = (("2027-01-01", 8.12), ("2027-01-09", 8.49))
    store(conn, crawl())
    store(conn, crawl(_palestine(*back), today="2027-01-09"), day="2027-01-09")
    store(conn, crawl(_palestine(*back), today="2027-01-16"), day="2027-01-16")
    assert _sheet(conn)[1:] == [("2027-01-01", 8.12, 8.49), ("2027-01-09", 8.49, 8.12)]


def test_the_new_units_have_words_in_both_languages(conn):
    store(conn, crawl())
    words = {r["unit_code"]: (r["name"], r["name_ar"])
             for r in conn.execute("SELECT unit_code, name, name_ar FROM selling_unit")}
    assert words["cylinder"] == ("cylinder", "أسطوانة")
    assert words["tanaka"] == ("20-litre can (tanaka)", "صفيحة (20 لتر)")


# ---- the registration -------------------------------------------------------------------

def test_it_is_registered_active_and_weekly_for_the_countries_the_connector_reads():
    entry = source()
    assert entry.active and entry.cadence == Cadence.WEEKLY
    assert entry.robots == "obey" and entry.crawl_pace_s == 2.5
    assert entry.family == ConnectorFamily.THEFUELPRICE_CHART
    assert isinstance(_BUILDERS[entry.family](_Site()), TheFuelPriceConnector)
    assert entry.extract[0].regions == list(COUNTRIES)
    assert len(crawl()[0].rows) > entry.min_expected_rows
    # The site states no tax clause, and the manifest claims none for it.
    assert not resolve({}, "SA", "DIESEL").verified and not entry.tax


def test_a_country_alone_reads_the_same_as_in_a_run():
    one = read_country("LY", PAGES["LY-en"], PAGES["LY-ar"])
    assert not one.confirmed and one.currency == "LYD"
    assert [(s.key, len(s.readings)) for s in one.series] == [("GASOLINE", 2), ("DIESEL", 2)]
