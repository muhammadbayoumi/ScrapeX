"""thefuelprice-chart family connector: fuel prices of 19 Arab countries, with their dates.

Studied in #2241. Each country has one page in English and one in Arabic, and each page
carries its whole price history in one JSON block, `<script id="chartData">`: one series
per fuel, each reading a date and a price.

EVERY RUN READS EVERYTHING, because the history costs no extra request: two requests a
country, 38 in all. Each reading lands as `reported` on the date the site gives it, and
ingest skips the ones it already holds. The newest also lands as `observed`, today's price,
only where the site itself calls the page "Today's selling prices".

WHERE THE SITE STOPPED CONFIRMING, NOTHING IS TODAY'S PRICE. Eight pages say "we haven't
been able to confirm them since ..." instead, Libya's since 2016. Their prices keep their
own dates and no row claims we saw them today.

BOTH LANGUAGES ARE READ, because neither is enough alone. Yemen's English page names two
series `Gasoline`, and only the Arabic one says Sana'a or Aden. The Emirates' cylinders are
`25 kg` in English and 25 pounds in Arabic.

A name, a unit or a currency this file does not know is a defect of the run, never a guess.
"""
from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from itertools import pairwise

from bs4 import BeautifulSoup

from ..config import SourceEntry
from ..normalize import parse_date, parse_sheet_amount
from ..rowspec import COMMODITY_PRICE, ENRICHMENT, RowBuilder
from ..vocab import DetailGroup
from .base import CrawlBlocked, HttpFetcher, ScrapedTable

#: Country -> its currency as the English page names it, and the ISO code.
COUNTRIES: dict[str, tuple[str, str]] = {
    "SA": ("Saudi Rial", "SAR"), "EG": ("Egyptian Pound", "EGP"),
    "IQ": ("Iraqi Dinar", "IQD"), "JO": ("Jordanian Dinar", "JOD"),
    "AE": ("UAE Dirham", "AED"), "OM": ("Omani Rial", "OMR"),
    "PS": ("shekel", "ILS"), "QA": ("Qatari Rial", "QAR"),
    "LB": ("Lebanese pound", "LBP"), "MA": ("Moroccan Dirham", "MAD"),
    "BH": ("Bahraini Dinar", "BHD"), "SY": ("Syrian Pound", "SYP"),
    "KW": ("Kuwaiti Dinar", "KWD"), "SD": ("Sudanese Pound", "SDG"),
    "TN": ("Tunisian Dinar", "TND"), "DZ": ("Algerian Dinar", "DZD"),
    "YE": ("Yemeni Rial", "YER"), "LY": ("Libyan Dinar", "LYD"),
    # The old ouguiya: the site's last Mauritanian reading is of 2014.
    "MR": ("Mauritanian Ouguiya", "MRO"),
}
#: On this day ten old ouguiyas (MRO) became one new one (MRU), and the site's name for the
#: currency says neither.
_NEW_OUGUIYA = "2018-01-01"

#: The unit as both pages name it, English then Arabic -> ours. The English word alone is not
#: enough: Lebanon's "Gallon" is «صفيحة», a tanaka of 20 litres as the site's comparison page
#: says (#2241), and a Gallon of any other Arabic word is a unit this file does not know.
UNITS = {("Liter", "لتر"): "liter", ("Ton", "طن"): "tonne", ("Cubic Meter", "متر مكعب"): "m3",
         ("Cylinder", "أسطوانة"): "cylinder", ("Cylinder", "قارورة"): "cylinder",
         ("Gallon", "صفيحة"): "tanaka"}

#: What a country's prices cannot say for themselves: a warning of every run that reads it.
NOTES = {
    "SY": "the site names one Syrian pound for every price, but those from 2025-01-01 are on "
          "the scale of the new pound and those up to 2023-01-03 on the scale of the old one. "
          "Both are stored as SYP, so the fall between them is not a price change",
}

#: Our key -> one name in each language. One product carries one name, so two countries'
#: words for the same fuel cannot rename it on every run; the site's own words for each
#: country are kept beside it as `name_as_published`.
FUELS: dict[str, tuple[str, str]] = {
    "GASOLINE": ("Gasoline", "بنزين"),
    "GASOLINE_80": ("Gasoline 80", "بنزين 80"),
    "GASOLINE_90": ("Gasoline 90", "بنزين 90"),
    "GASOLINE_91": ("Gasoline 91", "بنزين 91"),
    "GASOLINE_92": ("Gasoline 92", "بنزين 92"),
    "GASOLINE_95": ("Gasoline 95", "بنزين 95"),
    "GASOLINE_98": ("Gasoline 98", "بنزين 98"),
    "GASOLINE_REGULAR": ("Gasoline, regular", "بنزين عادي"),
    "GASOLINE_SUPER": ("Gasoline, super", "بنزين ممتاز"),
    "GASOLINE_UNLEADED": ("Gasoline, unleaded", "بنزين بدون رصاص"),
    "GASOLINE_IMPORTED": ("Gasoline, imported", "بنزين مستورد"),
    "GASOLINE_SANAA": ("Gasoline (Sana'a)", "بنزين (صنعاء)"),
    "GASOLINE_ADEN": ("Gasoline (Aden)", "بنزين (عدن)"),
    "DIESEL": ("Diesel", "ديزل"),
    "DIESEL_50": ("Diesel 50", "ديزل 50"),
    "DIESEL_SUPER": ("Diesel, super", "ديزل ممتاز"),
    "DIESEL_IMPORTED": ("Diesel, imported", "ديزل مستورد"),
    "DIESEL_BUNKER": ("Diesel, ship bunkers", "ديزل للبواخر"),
    "DIESEL_SANAA": ("Diesel (Sana'a)", "ديزل (صنعاء)"),
    "DIESEL_ADEN": ("Diesel (Aden)", "ديزل (عدن)"),
    "HEATING_OIL": ("Heating oil", "مازوت"),
    "KEROSENE": ("Kerosene", "كيروسين"),
    "NGV": ("Natural gas for vehicles", "غاز طبيعي للسيارات"),
    "LPG": ("LPG cylinder", "أسطوانة غاز"),
    "LPG_5KG": ("LPG cylinder 5 kg", "أسطوانة غاز 5 كجم"),
    "LPG_10KG": ("LPG cylinder 10 kg", "أسطوانة غاز 10 كجم"),
    "LPG_12KG": ("LPG cylinder 12 kg", "أسطوانة غاز 12 كجم"),
    "LPG_12_5KG": ("LPG cylinder 12.5 kg", "أسطوانة غاز 12.5 كجم"),
    "LPG_25KG": ("LPG cylinder 25 kg", "أسطوانة غاز 25 كجم"),
    "LPG_48KG": ("LPG cylinder 48 kg", "أسطوانة غاز 48 كجم"),
    "LPG_50KG": ("LPG cylinder 50 kg", "أسطوانة غاز 50 كجم"),
    "LPG_25LB": ("LPG cylinder 25 lb", "أسطوانة غاز 25 رطل"),
    "LPG_50LB": ("LPG cylinder 50 lb", "أسطوانة غاز 50 رطل"),
    "FUEL_OIL_3_5": ("Fuel oil 3.5%", "زيت الوقود 3.5% كبريت"),
    "FUEL_OIL_1": ("Fuel oil 1%", "زيت الوقود 1% كبريت"),
    "FUEL_OIL_BUNKER": ("Fuel oil, ship bunkers", "زيت الوقود للبواخر"),
    "JET_FUEL_LOCAL": ("Jet fuel, local", "وقود الطائرات المحلية"),
    "JET_FUEL_FOREIGN": ("Jet fuel, foreign", "وقود الطائرات الأجنبية"),
    "JET_FUEL_CHARTER": ("Jet fuel, charter", "وقود طائرات الرحلات العارضة"),
    "ASPHALT": ("Asphalt", "أسفلت"),
}

#: The English page's name, lower-cased -> our key. Kuwait, Tunisia, Algeria and Sudan call
#: diesel gas oil; their Arabic pages say «ديزل», «غازوال», «مازوت/ديزل» and «جازولين».
_ENGLISH = {
    "gasoline": "GASOLINE", "gasoline 80": "GASOLINE_80", "gasoline 90": "GASOLINE_90",
    "gasoline e plus 91": "GASOLINE_91", "gasoline 91 (plus)": "GASOLINE_91",
    "gasoline 91 (premium)": "GASOLINE_91", "gasoline 91 (regular)": "GASOLINE_91",
    "gasoline m91": "GASOLINE_91", "gasoline 92": "GASOLINE_92",
    "gasoline 95": "GASOLINE_95", "unleaded gasoline 95": "GASOLINE_95",
    "gasoline 95 (premium)": "GASOLINE_95", "gasoline 95 (special)": "GASOLINE_95",
    "gasoline 95 (super)": "GASOLINE_95", "gasoline 95 (unleaded)": "GASOLINE_95",
    "gasoline m95 (super)": "GASOLINE_95", "gasoline 98": "GASOLINE_98",
    "gasoline 98 (super)": "GASOLINE_98", "gasoline 98 (ultra)": "GASOLINE_98",
    "gasoline 98 (ultimax)": "GASOLINE_98", "gasoline (normal)": "GASOLINE_REGULAR",
    "gasoline (essence normale)": "GASOLINE_REGULAR", "gasoline (super)": "GASOLINE_SUPER",
    "gasoline (essence super)": "GASOLINE_SUPER",
    "gasoline (unleaded/essence super sans plomb)": "GASOLINE_UNLEADED",
    "gasoline (imported)": "GASOLINE_IMPORTED",
    "diesel": "DIESEL", "gas oil": "DIESEL", "gas oil 50": "DIESEL_50",
    "gas oil (super)": "DIESEL_SUPER", "gas oil (imported)": "DIESEL_IMPORTED",
    "diesel - bunker": "DIESEL_BUNKER", "heating oil": "HEATING_OIL",
    "kerosene": "KEROSENE", "ngv": "NGV",
    "l.p.g": "LPG", "l.p.g (5 kg)": "LPG_5KG", "l.p.g (10 kg)": "LPG_10KG",
    "l.p.g (12 kg)": "LPG_12KG", "l.p.g (12.5 kg)": "LPG_12_5KG",
    "l.p.g (25 kg)": "LPG_25KG", "l.p.g (48 kg)": "LPG_48KG", "l.p.g (50 kg)": "LPG_50KG",
    "fuel oil 3.5%": "FUEL_OIL_3_5", "fuel oil 1.0%": "FUEL_OIL_1",
    "fuel oil - bunker": "FUEL_OIL_BUNKER", "jet fuel - local": "JET_FUEL_LOCAL",
    "jet fuel - foreign": "JET_FUEL_FOREIGN", "jet fuel - charter": "JET_FUEL_CHARTER",
    "asphalt": "ASPHALT",
}
#: Where the English name is not enough: for these, the Arabic page's name decides alone.
_ARABIC = {
    ("YE", "gasoline"): {"بنزين (صنعاء)": "GASOLINE_SANAA", "بنزين (عدن)": "GASOLINE_ADEN"},
    ("YE", "diesel"): {"ديزل (صنعاء)": "DIESEL_SANAA", "ديزل (عدن)": "DIESEL_ADEN"},
    ("AE", "l.p.g (25 kg)"): {"أسطوانة الغاز (25 رطل)": "LPG_25LB"},
    ("AE", "l.p.g (50 kg)"): {"أسطوانة الغاز (50 رطل)": "LPG_50LB"},
}

_TODAY = "Today's selling prices"
_LATEST = "Latest available selling prices"
#: A reading more than twice both its neighbours, or less than half of both, while the two
#: stand within a quarter of each other, is a typing error and not a price that moved.
_ODD_TIMES = 2
_NEIGHBOURS_AGREE = Decimal("1.25")


@dataclass
class Series:
    """One fuel of one country, as both pages state it."""

    key: str
    unit: str
    names: dict[str, str]                   # language -> the page's own name
    readings: list[tuple[str, Decimal]]     # date, price: oldest first, each above zero
    zeros: list[str]                        # dates whose price the site gives as 0


@dataclass
class Country:
    code: str
    currency: str
    confirmed: bool                         # the page calls its prices today's
    series: list[Series]
    unknown: list[str]                      # a fuel or unit this file cannot name


def _squeeze(text: str) -> str:
    return " ".join(text.split())


def _chart(soup: BeautifulSoup, language: str) -> dict:
    block = soup.find("script", id="chartData")
    if block is None or not block.string:
        raise ValueError(f"the {language} page carries no chartData: layout change")
    chart = json.loads(block.string)
    if chart.get("lang") != language or not chart.get("series"):
        raise ValueError(f"chartData is not the {language} page's, or holds no series")
    return chart


def _is_confirmed(soup: BeautifulSoup) -> bool:
    """Whether the page calls its prices today's; a heading it never had is a layout change."""
    heading = soup.select_one("#fuel_prices_today h2")
    title = _squeeze(heading.get_text(" ")) if heading else ""
    if title not in (_TODAY, _LATEST):
        raise ValueError(f"the page no longer says whether its prices are current ({title!r})")
    return title == _TODAY


def _readings(name: str, data: list) -> tuple[list[tuple[str, Decimal]], list[str]]:
    readings, zeros = [], []
    for day, value in data:
        when, price = parse_date(day, "YYYY-MM-DD"), parse_sheet_amount(value)
        if when is None or price is None or price < 0:
            raise ValueError(f"{name}: {day!r} {value!r} is not a dated price")
        if price == 0:
            zeros.append(day)
        else:
            readings.append((when.isoformat(), price))
    if any(later <= earlier for (earlier, _), (later, _) in pairwise(readings)):
        raise ValueError(f"{name}: the readings are not in date order")
    if not readings:
        raise ValueError(f"{name}: no price at all")
    return readings, zeros


def read_country(code: str, english: str, arabic: str) -> Country:
    """One country from its two pages. Raises on a shape this file does not know."""
    soup = BeautifulSoup(english, "lxml")
    en, ar = _chart(soup, "en"), _chart(BeautifulSoup(arabic, "lxml"), "ar")
    named, currency = COUNTRIES[code]
    if en["currency"] != named:
        raise ValueError(f"the page's currency is {en['currency']!r}, not {named!r}")
    # The two pages are paired by position, so the same readings must sit in the same place.
    if [one["data"] for one in en["series"]] != [one["data"] for one in ar["series"]]:
        raise ValueError("the English and Arabic pages hold different readings")
    series, unknown = [], []
    for one, twin in zip(en["series"], ar["series"], strict=True):
        name, name_ar = _squeeze(one["name"]), _squeeze(twin["name"])
        by_arabic = _ARABIC.get((code, name.lower()))
        key = by_arabic.get(name_ar) if by_arabic else _ENGLISH.get(name.lower())
        unit = UNITS.get((one["unit"], twin["unit"]))
        if key is None or unit is None:
            unknown.append(f"{name!r} / {name_ar!r} per {one['unit']!r} / {twin['unit']!r}")
            continue
        readings, zeros = _readings(name, one["data"])
        if currency == "MRO" and readings[-1][0] >= _NEW_OUGUIYA:
            raise ValueError(f"a price of {readings[-1][0]} may be in the new ouguiya, worth "
                             "ten old ones, and the page does not say which")
        series.append(Series(key, unit, {"en": name, "ar": name_ar}, readings, zeros))
    keys = [one.key for one in series]
    if len(keys) != len(set(keys)):
        raise ValueError(f"two series read as the same fuel: {sorted(keys)}")
    return Country(code, currency, _is_confirmed(soup), series, unknown)


def odd_readings(readings: list[tuple[str, Decimal]]) -> list[tuple[str, Decimal]]:
    """Readings far from both neighbours while the neighbours agree with each other."""
    odd = []
    for (_, before), (day, price), (_, after) in zip(
            readings, readings[1:], readings[2:], strict=False):
        low, high = sorted((before, after))
        if high <= low * _NEIGHBOURS_AGREE and (
                price > high * _ODD_TIMES or price * _ODD_TIMES < low):
            odd.append((day, price))
    return odd


class TheFuelPriceConnector:
    connector_id = "thefuelprice-chart"

    def __init__(self, fetcher: HttpFetcher, today: str = ""):
        self._fetcher = fetcher
        self._today = today or datetime.now(UTC).date().isoformat()

    def _page(self, source: SourceEntry, code: str, language: str) -> str:
        return self._fetcher.get(
            f"{source.base_url.rstrip('/')}/F{code.lower()}/{language}").text

    def fetch(self, source: SourceEntry) -> Iterable[ScrapedTable]:
        countries: list[Country] = []
        defects: list[str] = []
        for code in COUNTRIES:
            try:
                countries.append(read_country(code, self._page(source, code, "en"),
                                              self._page(source, code, "ar")))
            except CrawlBlocked:
                raise       # the site is refusing us, or he asked to stop
            except Exception as exc:
                defects.append(f"{code}: no price this run: {exc}")
        if not countries:
            raise ValueError("no country page could be read: " + "; ".join(defects))

        builder = RowBuilder(COMMODITY_PRICE)
        rows: list[list[str]] = []
        warnings: list[str] = []
        unconfirmed: list[str] = []
        names: dict[tuple[str, str], list[str]] = {}
        tax = "1" if source.vat_mode.value == "incl" else "0"
        for country in countries:
            defects += [f"{country.code}: {what} is a fuel or unit this connector does not "
                        "know: no price for it this run" for what in country.unknown]
            if country.code in NOTES:
                warnings.append(f"{country.code}: {NOTES[country.code]}")
            if not country.confirmed and country.series:
                newest = max(one.readings[-1][0] for one in country.series)
                unconfirmed.append(f"{country.code} ({newest})")
            for one in country.series:
                where = f"{country.code} {one.key}"
                warnings += [f"{where}: the price of 0 on {day} is refused" for day in one.zeros]
                warnings += [f"{where}: {price:f} on {day} is far from the readings before and "
                             "after it; it is stored as the site publishes it"
                             for day, price in odd_readings(one.readings)]
                # A price announced ahead waits for its day, or it would read as today's.
                held = [(day, price) for day, price in one.readings if day <= self._today]
                if len(held) < len(one.readings):
                    warnings.append(f"{where}: {len(one.readings) - len(held)} price(s) dated "
                                    f"after today, up to {one.readings[-1][0]}, wait for "
                                    "their day")
                if not held:
                    continue
                english, arabic = FUELS[one.key]
                common = {"material_key": one.key, "material_label": english,
                          "material_label_ar": arabic, "country_code_alpha2": country.code,
                          "currency": country.currency, "unit": one.unit, "tax_included": tax,
                          "price_basis": "original"}
                # Oldest first: ingest compares each with the price in force on its date.
                rows += [builder.row(**common, provenance="reported", as_of_date=day,
                                     source_date=day, price=f"{price:f}") for day, price in held]
                if country.confirmed:
                    day, price = held[-1]
                    rows.append(builder.row(**common, provenance="observed", source_date=day,
                                            price=f"{price:f}"))
                for language, name in one.names.items():
                    names.setdefault((one.key, language), []).append(f"{country.code}: {name}")
        if unconfirmed:
            warnings.insert(0, "the site no longer confirms the prices of these countries, so "
                            "they keep their own dates and none is today's price (each with "
                            "the date of its last one): " + ", ".join(unconfirmed))
        yield ScrapedTable(source.source_key, COMMODITY_PRICE.kind, source.base_url,
                           builder.header, rows, warnings=warnings, defects=defects)
        if defects:
            # Ingest drops the names a run does not restate, and a country that failed has
            # not stopped publishing its own.
            return
        details = RowBuilder(ENRICHMENT)
        yield ScrapedTable(source.source_key, ENRICHMENT.kind, source.base_url, details.header, [
            details.row(external_product_id=key, attribute_code="name_as_published",
                        attribute_label="Name as published", raw_value=name, lang=language,
                        attribute_group=DetailGroup.MORE_INFORMATION.value)
            for (key, language), published in names.items() for name in published])
