"""central-bank-rates family connector: official exchange rates as each central bank prints them.

Studied in #2185 (2026-12-17). Each bank publishes one table of foreign currencies against
its own, daily, on one page; there is no API except the ECB's XML. One domain is one source,
so each bank is its own `sources.yaml` entry, and the bank's parser is chosen here by the
source's host. A host with no entry is refused, never guessed.

ONE ROW IS ONE FIGURE AS PUBLISHED: on rate_date, 1 from_ccy = rate to_ccy. A bank that
prints a buy and a sell gives two rows, BUY and SELL; a mid is taken only where the bank
prints one (Libya), never computed here (his word on #2185: both, «الاثنين»). A figure the
bank prints per 10, per 100 or in fils is divided down to one unit with Decimal arithmetic,
and the row's note says how it was printed.

THE PEGS are fixed parities each bank states, and are emitted every run as PEG rows dated
the day they were read. Three banks are pegs only for now: the Saudi Central Bank publishes
its table through a form, one currency per post; Qatar's and Oman's sites serve an
incomplete TLS chain the engine refuses (#2185 §2). Their currencies still arrive through
the other banks' tables.

Every parse asserts its shape: a page that loses its date, its header or most of its rows
fails here, loudly. A currency name the map does not know is dropped OUT LOUD as a warning
(the Turkey lesson, connectors/gpp.py), never silently and never guessed.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from ..config import SourceEntry
from ..normalize import parse_date, parse_rate, parse_unit_count, strip_markup
from ..rowspec import EXCHANGE_RATE, RowBuilder
from .base import HttpFetcher, ScrapedTable

# Fewer rows than this on a bank's page is a redesigned page, not a quiet day. Set from
# the study: the smallest table read was Libya's 20 rows and Kuwait's 10.
MIN_ROWS = 5

_ISO = re.compile(r"[A-Z]{3}")


@dataclass(frozen=True)
class Quote:
    rate_date: str
    from_ccy: str
    to_ccy: str
    rate: Decimal
    rate_type: str
    note: str = ""


@dataclass(frozen=True)
class Peg:
    from_ccy: str
    rate: str
    basis: str


Parsed = tuple[list[Quote], list[str]]


@dataclass(frozen=True)
class Bank:
    name: str
    home: str
    path: str | None
    parse: Callable[[str, Bank], Parsed] | None
    # The bank's own zone: a page that prints no date, and a peg, are dated by the
    # bank's day, not UTC's, which for three hours a night is still yesterday.
    zone: str
    pegs: tuple[Peg, ...] = ()

    def today(self) -> str:
        return datetime.now(ZoneInfo(self.zone)).date().isoformat()


def _rows(html: str) -> list[list[str]]:
    """Every table row of a page as its cells' text, empty rows dropped."""
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.DOTALL | re.IGNORECASE):
        cells = [strip_markup(c).replace("\xa0", " ").strip()
                 for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.DOTALL | re.IGNORECASE)]
        if any(cells):
            out.append(cells)
    return out


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", strip_markup(html).replace("\xa0", " "))


def _amount(raw: str, what: str) -> Decimal:
    value = parse_rate(raw)
    if value is None or value <= 0:
        raise ValueError(f"{what}: {raw!r} is not a positive rate")
    return value


def _per_unit(value: Decimal, unit: int) -> Decimal:
    """A figure printed per `unit` units, as the figure for one unit, exactly."""
    # Normalised only when divided, so '310.200' fils is '0.3102', while a figure printed
    # per one unit keeps every digit the bank printed ('54.1440').
    return value if unit == 1 else (value / Decimal(unit)).normalize()


def _code(raw: str, names: dict[str, str], warnings: list[str], bank: str) -> str | None:
    code = names.get(raw)
    if code is None:
        warnings.append(f"{bank}: the currency {raw!r} is not in the name map; its row was "
                        "dropped. Extend the map if it is a currency.")
    return code


def _enough(quotes: list[Quote], bank: Bank) -> None:
    # One pair and kind printed twice on one page would land as a revision of itself on
    # every read, and which row stands would depend on the page's order.
    seen: set[tuple[str, str, str]] = set()
    for q in quotes:
        key = (q.from_ccy, q.to_ccy, q.rate_type)
        if key in seen:
            raise ValueError(f"{bank.name}: {q.from_ccy}->{q.to_ccy} {q.rate_type} is printed "
                             "twice; the page layout has changed")
        seen.add(key)
    if len({q.from_ccy if q.to_ccy == bank.home else q.to_ccy for q in quotes}) < MIN_ROWS:
        raise ValueError(f"{bank.name}: only {len(quotes)} rate(s) parsed; the page layout "
                         "has changed")


# ---- Central Bank of Egypt: buy and sell, EGP per unit ------------------------------

_CBE_NAMES = {
    "US Dollar": "USD", "Euro": "EUR", "Pound Sterling": "GBP", "Canadian Dollar": "CAD",
    "Danish Krone": "DKK", "Norwegian Krone": "NOK", "Swedish Krona": "SEK",
    "Swiss Franc": "CHF", "Japanese Yen 100": "JPY", "Saudi Riyal": "SAR",
    "Kuwaiti Dinar": "KWD", "UAE Dirham": "AED", "Australian Dollar": "AUD",
    "Bahraini Dinar": "BHD", "Omani Riyal": "OMR", "Qatari Riyal": "QAR",
    "Jordanian Dinar": "JOD", "Chinese Yuan": "CNY",
}
# The page prints the yen per 100 in its name.
_CBE_UNITS = {"Japanese Yen 100": 100}


def parse_cbe(html: str, bank: Bank) -> Parsed:
    found = re.search(r"Rates for Date:\s*(\d{2}/\d{2}/\d{4})", _text(html))
    if not found:
        raise ValueError(f"{bank.name}: the page no longer says 'Rates for Date:'")
    day = parse_date(found.group(1), "DD/MM/YYYY").isoformat()
    rows = _rows(html)
    if ["Currency", "Buy", "Sell"] not in rows:
        raise ValueError(f"{bank.name}: the table header is no longer Currency | Buy | Sell")
    quotes, warnings = [], []
    for cells in rows:
        if len(cells) != 3 or cells[0] == "Currency":
            continue
        code = _code(cells[0], _CBE_NAMES, warnings, bank.name)
        if code is None:
            continue
        unit = _CBE_UNITS.get(cells[0], 1)
        note = f"printed per {unit} {code}" if unit != 1 else ""
        for kind, raw in (("BUY", cells[1]), ("SELL", cells[2])):
            quotes.append(Quote(day, code, bank.home,
                                _per_unit(_amount(raw, f"{bank.name} {code}"), unit), kind, note))
    _enough(quotes, bank)
    return quotes, warnings


# ---- Central Bank of the UAE: one rate, AED per unit ---------------------------------

_CBUAE_NAMES = {
    "US Dollar": "USD", "Argentine Peso": "ARS", "Australian Dollar": "AUD",
    "Bangladesh Taka": "BDT", "Bahrani Dinar": "BHD", "Brunei Dollar": "BND",
    "Brazilian Real": "BRL", "Botswana Pula": "BWP", "Belarus Rouble": "BYN",
    "Canadian Dollar": "CAD", "Swiss Franc": "CHF", "Chilean Peso": "CLP",
    "Chinese Yuan - Offshore": "CNH", "Chinese Yuan": "CNY", "Colombian Peso": "COP",
    "Czech Koruna": "CZK", "Danish Krone": "DKK", "Algerian Dinar": "DZD",
    "Egypt Pound": "EGP", "Euro": "EUR", "GB Pound": "GBP", "Hongkong Dollar": "HKD",
    "Hungarian Forint": "HUF", "Indonesia Rupiah": "IDR", "Indian Rupee": "INR",
    "Iceland Krona": "ISK", "Jordan Dinar": "JOD", "Japanese Yen": "JPY",
    "Kenya Shilling": "KES", "Korean Won": "KRW", "Kuwaiti Dinar": "KWD",
    "Kazakhstan Tenge": "KZT", "Lebanon Pound": "LBP", "Sri Lanka Rupee": "LKR",
    "Moroccan Dirham": "MAD", "Macedonia Denar": "MKD", "Mexican Peso": "MXN",
    "Malaysia Ringgit": "MYR", "Nigerian Naira": "NGN", "Norwegian Krone": "NOK",
    "NewZealand Dollar": "NZD", "Omani Rial": "OMR", "Peru Sol": "PEN",
    "Philippine Piso": "PHP", "Pakistan Rupee": "PKR", "Polish Zloty": "PLN",
    "Qatari Riyal": "QAR", "Serbian Dinar": "RSD", "Russia Rouble": "RUB",
    "Saudi Riyal": "SAR", "Sudanese Pound": "SDG", "Swedish Krona": "SEK",
    "Singapore Dollar": "SGD", "Thai Baht": "THB", "Tunisian Dinar": "TND",
    "Turkish Lira": "TRY", "Trin Tob Dollar": "TTD", "Taiwan Dollar": "TWD",
    "Tanzania Shilling": "TZS", "Uganda Shilling": "UGX", "Vietnam Dong": "VND",
    "Yemen Rial": "YER", "South Africa Rand": "ZAR", "Zambian Kwacha": "ZMW",
    "Azerbaijan manat": "AZN", "Bulgarian lev": "BGN", "Ethiopian birr": "ETB",
    "Iraqi dinar": "IQD", "Israeli new shekel": "ILS", "Libyan dinar": "LYD",
    "Mauritian rupee": "MUR", "Nepalese rupee": "NPR", "Romanian leu": "RON",
    "Syrian pound": "SYP", "Turkmen manat": "TMT", "Uzbekistani som": "UZS",
    "Iranian rial": "IRR",
}


def parse_cbuae(html: str, bank: Bank) -> Parsed:
    found = re.search(r"Last updated:\s*[A-Za-z]+ (\d{1,2} [A-Za-z]+ \d{4})", _text(html))
    if not found:
        raise ValueError(f"{bank.name}: the page no longer says 'Last updated:'")
    day = parse_date(found.group(1), "D Month YYYY").isoformat()
    rows = _rows(html)
    if ["", "Currency", "Rates"] not in rows:
        raise ValueError(f"{bank.name}: the table header is no longer Currency | Rates")
    quotes, warnings = [], []
    for cells in rows:
        if len(cells) != 3 or cells[1] == "Currency":
            continue
        code = _code(cells[1], _CBUAE_NAMES, warnings, bank.name)
        if code is None:
            continue
        quotes.append(Quote(day, code, bank.home, _amount(cells[2], f"{bank.name} {code}"),
                            "OFFICIAL", "published for VAT-related obligations"))
    _enough(quotes, bank)
    return quotes, warnings


# ---- Central Bank of Kuwait: one rate, in fils per unit ------------------------------

_CBK_NAMES = {
    "US Dollar": "USD", "EURO": "EUR", "Pound Sterling": "GBP", "Japanese Yen": "JPY",
    "Swiss Franc": "CHF", "Saudi Riyal": "SAR", "Emirati Dirham": "AED",
    "Qatari Riyal": "QAR", "Bahraini Dinar": "BHD", "Omani Rial": "OMR",
}
_CBK_ROW = re.compile(
    r'class="lbl">([^<]+)</span></li>\s*<li class="col-val"><span class="val">([^<]+)</span>'
    r'<span class="lbl">([^<]+)</span>')
_FILS_PER_DINAR = 1000


def parse_cbk(html: str, bank: Bank) -> Parsed:
    found = re.search(r"Updated \| [A-Za-z]{3} (\d{2}\.\d{2}\.\d{4})", _text(html), re.IGNORECASE)
    if not found:
        raise ValueError(f"{bank.name}: the page no longer says 'Updated | <day> dd.mm.yyyy'")
    day = parse_date(found.group(1), "DD.MM.YYYY").isoformat()
    quotes, warnings = [], []
    for name, raw, unit in _CBK_ROW.findall(html):
        if unit.strip() != "Fils/Unit":
            raise ValueError(f"{bank.name}: a rate is printed in {unit.strip()!r}, not Fils/Unit")
        code = _code(name.strip(), _CBK_NAMES, warnings, bank.name)
        if code is None:
            continue
        rate = _per_unit(_amount(raw, f"{bank.name} {code}"), _FILS_PER_DINAR)
        quotes.append(Quote(day, code, bank.home, rate, "OFFICIAL",
                            "published in fils per unit"))
    _enough(quotes, bank)
    return quotes, warnings


# ---- Central Bank of Libya: mid, sell and buy, per a stated unit ---------------------

_CBL_NAMES = {
    "الدولار الأمريكي": "USD", "اليورو": "EUR", "الجنيه الاسترليني": "GBP",
    "الدولار الكندي": "CAD", "الدولار الاسترالي": "AUD", "الفرنك السويسري": "CHF",
    "الكرونر السويدي": "SEK", "الكرونر النرويجي": "NOK", "الكرونر الدنمركي": "DKK",
    "الين الياباني": "JPY", "الريال السعودي": "SAR", "الدرهم الاماراتي": "AED",
    "الدينار التونسي": "TND", "الدينار الجزائري": "DZD", "الدرهم المغربي": "MAD",
    "اوقية موريتانية": "MRU", "فرنك افريقي": "XOF", "الروبل الروسي": "RUB",
    "الليرة التركية": "TRY", "الايوان الصيني": "CNY",
}
# The six labels every row carries, in the order the page prints them.
_CBL_LABELS = ("التاريخ", "العملة", "الوحدة", "المتوسط", "بيع", "شراء")
_LYD = "د.ل"


def parse_cbl(html: str, bank: Bank) -> Parsed:
    rows = _rows(html)
    if list(_CBL_LABELS) not in rows:
        raise ValueError(f"{bank.name}: the table header is no longer {_CBL_LABELS}")
    quotes, warnings = [], []
    for cells in rows:
        if len(cells) != 6 or cells == list(_CBL_LABELS) or not cells[0].startswith(_CBL_LABELS[0]):
            continue
        pairs = [c.split(":", 1) for c in cells]
        if tuple(p[0].strip() for p in pairs) != _CBL_LABELS or any(len(p) != 2 for p in pairs):
            raise ValueError(f"{bank.name}: a row's labels are no longer {_CBL_LABELS}")
        day_raw, name, unit_raw, mid, sell, buy = (p[1].strip() for p in pairs)
        day = parse_date(day_raw, "YYYY-MM-DD").isoformat()
        code = _code(name, _CBL_NAMES, warnings, bank.name)
        if code is None:
            continue
        unit = parse_unit_count(unit_raw)
        note = f"printed per {unit} {code}" if unit != 1 else ""
        for kind, raw in (("MID", mid), ("SELL", sell), ("BUY", buy)):
            value = _amount(raw.replace(_LYD, ""), f"{bank.name} {code}")
            quotes.append(Quote(day, code, bank.home, _per_unit(value, unit), kind, note))
    _enough(quotes, bank)
    return quotes, warnings


# ---- Central Bank of Iraq: one rate, ISO codes, no date printed ----------------------

# Not ISO 4217 as printed: the SDR's code is XDR.
_CBI_CODES = {"SDR": "XDR"}
# Not an exchange rate: the price of gold, which the same table carries.
_CBI_NOT_CURRENCIES = {"GOLD"}


def parse_cbi(html: str, bank: Bank) -> Parsed:
    start = html.find('id="tab-currency"')
    if start < 0:
        raise ValueError(f"{bank.name}: the homepage no longer carries the currency tab")
    # The tab's one table, and nothing after it: later tables on the homepage carry
    # other figures (the dollar sold to banks) in the same three-cell shape.
    # The tab ends where the next tab begins; a table past that is another tab's.
    end = html.find('id="tab-', start + 1)
    tab = html[start:] if end < 0 else html[start:end]
    table = re.search(r"<table\b.*?</table>", tab, re.DOTALL | re.IGNORECASE)
    if table is None:
        raise ValueError(f"{bank.name}: the currency tab no longer holds a table")
    # The page prints no date: the figure is the one standing on the bank's day it was read.
    day = bank.today()
    quotes, warnings = [], []
    for cells in _rows(table.group(0)):
        if len(cells) != 3:
            continue
        name, raw_code, raw = cells
        if raw_code in _CBI_NOT_CURRENCIES:
            continue
        code = _CBI_CODES.get(raw_code, raw_code)
        if not _ISO.fullmatch(code):
            warnings.append(f"{bank.name}: {name!r} carries the code {raw_code!r}, which is "
                            "not a currency code; its row was dropped")
            continue
        if code == bank.home:
            continue
        quotes.append(Quote(day, code, bank.home, _amount(raw, f"{bank.name} {code}"),
                            "OFFICIAL", "the page prints no date; dated the day it was read"))
    _enough(quotes, bank)
    return quotes, warnings


# ---- Central Bank of Bahrain: one indicative rate, ISO codes -------------------------

_STAR = "✱"


def parse_cbb(html: str, bank: Bank) -> Parsed:
    rows = _rows(html)
    title = next((c[0] for c in rows if c and c[0].endswith("EXCHANGE RATES")), None)
    found = re.fullmatch(r"(\d{1,2} [A-Za-z]{3} \d{4}) - EXCHANGE RATES", title or "")
    if not found:
        raise ValueError(f"{bank.name}: the table no longer opens with '<date> - EXCHANGE RATES'")
    day = parse_date(found.group(1), "D Mon YYYY").isoformat()
    if ["Currency", "BHD"] not in rows:
        raise ValueError(f"{bank.name}: the table header is no longer Currency | BHD")
    quotes, warnings = [], []
    for cells in rows:
        if len(cells) != 2 or cells == ["Currency", "BHD"]:
            continue
        code = cells[0].replace(_STAR, "").strip()
        if not _ISO.fullmatch(code):
            warnings.append(f"{bank.name}: {cells[0]!r} is not a currency code; dropped")
            continue
        quotes.append(Quote(day, code, bank.home, _amount(cells[1], f"{bank.name} {code}"),
                            "OFFICIAL", "the bank calls these rates indicative"))
    _enough(quotes, bank)
    return quotes, warnings


# ---- European Central Bank: the euro reference rates, XML ----------------------------

_ECB_NS = "{http://www.ecb.int/vocabulary/2002-08-01/eurofxref}"


def parse_ecb(text: str, bank: Bank) -> Parsed:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"{bank.name}: the reference-rate file is not XML: {exc}") from None
    dated = root.find(f".//{_ECB_NS}Cube[@time]")
    if dated is None:
        raise ValueError(f"{bank.name}: the file carries no dated Cube")
    day = parse_date(dated.get("time"), "YYYY-MM-DD").isoformat()
    quotes = []
    for cube in dated.findall(f"{_ECB_NS}Cube"):
        code, raw = cube.get("currency") or "", cube.get("rate") or ""
        if not _ISO.fullmatch(code):
            raise ValueError(f"{bank.name}: {code!r} is not a currency code")
        # The ECB quotes one euro in each currency: the euro is the FROM side.
        quotes.append(Quote(day, bank.home, code, _amount(raw, f"{bank.name} {code}"),
                            "OFFICIAL", "euro foreign exchange reference rate"))
    _enough(quotes, bank)
    return quotes, []


# ---- the registry: one entry per bank host ------------------------------------------

BANKS: dict[str, Bank] = {
    "www.cbe.org.eg": Bank("Central Bank of Egypt", "EGP",
                           "/en/economic-research/statistics/cbe-exchange-rates", parse_cbe, "Africa/Cairo"),
    # The page fetches this fragment for its table; the study read the same one.
    "centralbank.ae": Bank("Central Bank of the UAE", "AED",
                           "/umbraco/Surface/Exchange/GetExchangeRateAllCurrency?lang=en",
                           parse_cbuae, "Asia/Dubai",
                           (Peg("USD", "3.6725", "the dirham's fixed parity; the bank's own "
                                "USD row reads 3.6725"),)),
    "www.cbk.gov.kw": Bank("Central Bank of Kuwait", "KWD",
                           "/en/monetary-policy/market-operations/exchange-rates", parse_cbk, "Asia/Kuwait"),
    "cbl.gov.ly": Bank("Central Bank of Libya", "LYD", "/currency-exchange-rates/", parse_cbl, "Africa/Tripoli"),
    "cbi.iq": Bank("Central Bank of Iraq", "IQD", "/", parse_cbi, "Asia/Baghdad"),
    "www.cbb.gov.bh": Bank("Central Bank of Bahrain", "BHD", "/facilities-interest-rates/",
                           parse_cbb, "Asia/Bahrain",
                           (Peg("USD", "0.376", "fixed by Decree 48 of 2001: 1 BHD = 2.659 USD"),)),
    "www.ecb.europa.eu": Bank("European Central Bank", "EUR",
                              "/stats/eurofxref/eurofxref-daily.xml", parse_ecb, "Europe/Berlin"),
    # Pegs only, for the reasons in the module docstring.
    "www.sama.gov.sa": Bank("Saudi Central Bank", "SAR", None, None, "Asia/Riyadh",
                            (Peg("USD", "3.75", "the riyal's fixed parity"),)),
    "www.qcb.gov.qa": Bank("Qatar Central Bank", "QAR", None, None, "Asia/Qatar",
                           (Peg("USD", "3.64", "the riyal's fixed parity; the bank's homepage "
                                "prints US Dollar 3.64"),)),
    "cbo.gov.om": Bank("Central Bank of Oman", "OMR", None, None, "Asia/Muscat",
                       (Peg("USD", "0.3845", "the rial's fixed parity"),)),
}


def bank_for(source: SourceEntry) -> Bank:
    host = (urlparse(source.base_url).hostname or "").lower()
    bank = BANKS.get(host)
    if bank is None:
        raise ValueError(f"{source.source_key}: no central-bank parser for the host {host!r}; "
                         f"known: {sorted(BANKS)}")
    return bank


def _decimal_text(value: Decimal) -> str:
    """A rate as plain decimal text, never an exponent: Decimal('4.1E-05') -> '0.000041'."""
    return format(value, "f")


class CentralBankRatesConnector:
    connector_id = "central-bank-rates"

    def __init__(self, fetcher: HttpFetcher) -> None:
        self._fetcher = fetcher

    def fetch(self, source: SourceEntry) -> Iterable[ScrapedTable]:
        bank = bank_for(source)
        builder = RowBuilder(EXCHANGE_RATE)
        quotes: list[Quote] = []
        warnings: list[str] = []
        url = source.base_url.rstrip("/")
        if bank.path is not None and bank.parse is not None:
            url = url + bank.path
            quotes, warnings = bank.parse(self._fetcher.get(url).text, bank)
        read = len(quotes)
        # A peg is not read from the bank: it is the parity held in BANKS, so its row
        # says so and names no page. A bank that moves its peg moves it here, by hand.
        for peg in bank.pegs:
            quotes.append(Quote(bank.today(), peg.from_ccy, bank.home, Decimal(peg.rate),
                                "PEG", f"{peg.basis}; a fixed parity held in code, not read "
                                "from the bank"))
        rows = [builder.row(rate_date=q.rate_date, from_ccy=q.from_ccy, to_ccy=q.to_ccy,
                            rate=_decimal_text(q.rate), rate_type=q.rate_type,
                            source_name=bank.name, note=q.note,
                            source_url=url if i < read else "")
                for i, q in enumerate(quotes)]
        yield ScrapedTable(source.source_key, EXCHANGE_RATE.kind, url, builder.header, rows,
                           warnings=warnings)
