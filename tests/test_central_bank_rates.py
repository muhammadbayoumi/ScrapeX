"""central-bank-rates: each bank's page and the warehouse table (#2185).

Every fixture is a window CUT FROM THE LIVE PAGE on 2026-12-17; a fabricated fixture would
prove nothing (the GPP lesson). The numbers asserted below are the ones the banks printed.
"""
from __future__ import annotations

import re
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from scrapex import db as dbmod
from scrapex.config import ExtractSpec, SourceEntry
from scrapex.connectors import centralbank as cb
from scrapex.connectors.factory import build_connector
from scrapex.ingest import ingest_payloads
from scrapex.normalize import parse_date, parse_rate, parse_unit_count
from scrapex.rowspec import EXCHANGE_RATE
from scrapex.vocab import ExtractKind, ExtractScope

FX = Path(__file__).parent / "fixtures"
PAGES = {
    "www.cbe.org.eg": "centralbank_cbe.html",
    "centralbank.ae": "centralbank_cbuae.html",
    "www.cbk.gov.kw": "centralbank_cbk.html",
    "cbl.gov.ly": "centralbank_cbl.html",
    "cbi.iq": "centralbank_cbi.html",
    "www.cbb.gov.bh": "centralbank_cbb.html",
    "www.ecb.europa.eu": "centralbank_ecb.xml",
}


def page(host: str) -> str:
    return (FX / PAGES[host]).read_text(encoding="utf-8")


def parse(host: str, html: str | None = None):
    bank = cb.BANKS[host]
    return bank.parse(page(host) if html is None else html, bank)


def find(quotes, frm, to, kind):
    hits = [q for q in quotes if (q.from_ccy, q.to_ccy, q.rate_type) == (frm, to, kind)]
    assert len(hits) == 1, (frm, to, kind, hits)
    return hits[0]


class _Resp:
    def __init__(self, text): self.text = text


class _Fetcher:
    def __init__(self, text=""):
        self.text, self.urls = text, []

    def get(self, url, **kwargs):
        self.urls.append(url)
        return _Resp(self.text)

    def close(self): pass


def entry_for(host: str, key: str = "BANK_RATES") -> SourceEntry:
    bank = cb.BANKS[host]
    return SourceEntry.model_validate({
        "source_key": key, "source_name": bank.name, "base_url": f"https://{host}",
        "family": "central-bank-rates", "cadence": "daily", "authority": "official",
        "currency": bank.home, "vat_mode": "excl",
        "extract": [ExtractSpec(kind=ExtractKind.EXCHANGE_RATE, scope=ExtractScope.TARGETED)],
    })


# ---- normalize: what the banks print --------------------------------------------------

@pytest.mark.parametrize("raw,layout,iso", [
    ("16/12/2026", "DD/MM/YYYY", "2026-12-16"),
    ("17.12.2026", "DD.MM.YYYY", "2026-12-17"),
    ("2026-12-17", "YYYY-MM-DD", "2026-12-17"),
    ("15 Dec 2026", "D Mon YYYY", "2026-12-15"),
    ("16 December 2026", "D Month YYYY", "2026-12-16"),
    ("1 may 2026", "D Month YYYY", "2026-05-01"),
])
def test_each_banks_date_layout_reads(raw, layout, iso):
    assert parse_date(raw, layout).isoformat() == iso


@pytest.mark.parametrize("raw,layout", [
    ("16 Decembr 2026", "D Month YYYY"),   # not one of the twelve names
    ("32/12/2026", "DD/MM/YYYY"),          # no such day
    ("2026/12/17", "YYYY-MM-DD"),          # another layout's shape
    ("17-12-2026", "DD.MM.YYYY"),
])
def test_a_date_in_another_shape_is_refused(raw, layout):
    with pytest.raises(ValueError):
        parse_date(raw, layout)


@pytest.mark.parametrize("raw,value", [
    ("4.1E-05", Decimal("0.000041")),      # the UAE's Lebanese pound, as served
    ("2e3", Decimal(2000)),
    ("54.1440", Decimal("54.1440")),
    ("5,487,675.000", Decimal("5487675.000")),
    ("١٢٫٥", Decimal("12.5")),
])
def test_a_rate_reads_plain_and_scientific(raw, value):
    assert parse_rate(raw) == value


@pytest.mark.parametrize("raw", ["E-05", "rate", "4.1E"])
def test_a_rate_that_is_not_a_number_is_refused(raw):
    with pytest.raises(ValueError):
        parse_rate(raw)


def test_an_absent_rate_is_none():
    assert parse_rate(None) is None and parse_rate("  ") is None


# ---- each bank, as it printed itself on 2026-12-17 -----------------------------------

def test_egypt_gives_a_buy_and_a_sell_for_each_of_18_currencies():
    quotes, warnings = parse("www.cbe.org.eg")
    assert not warnings and len(quotes) == 36
    assert {q.rate_date for q in quotes} == {"2026-12-16"}
    assert find(quotes, "USD", "EGP", "BUY").rate == Decimal("54.1440")
    assert find(quotes, "USD", "EGP", "SELL").rate == Decimal("54.2840")
    assert find(quotes, "SAR", "EGP", "BUY").rate == Decimal("14.4276")


def test_egypts_yen_is_printed_per_100_and_stored_per_one():
    quotes, _ = parse("www.cbe.org.eg")
    yen = find(quotes, "JPY", "EGP", "BUY")
    assert yen.rate == Decimal("0.334284") and yen.note == "printed per 100 JPY"


def test_the_uae_gives_77_currencies_and_reads_the_lebanese_pound_in_scientific_notation():
    quotes, warnings = parse("centralbank.ae")
    assert not warnings and len(quotes) == 77
    assert {q.rate_date for q in quotes} == {"2026-12-16"}
    assert find(quotes, "USD", "AED", "OFFICIAL").rate == Decimal("3.6725")
    assert find(quotes, "IQD", "AED", "OFFICIAL").rate == Decimal("0.002422")
    assert find(quotes, "LYD", "AED", "OFFICIAL").rate == Decimal("0.561957")
    assert find(quotes, "LBP", "AED", "OFFICIAL").rate == Decimal("0.000041")


def test_kuwait_prints_fils_and_stores_dinars():
    quotes, warnings = parse("www.cbk.gov.kw")
    assert not warnings and len(quotes) == 10
    assert {q.rate_date for q in quotes} == {"2026-12-17"}
    usd = find(quotes, "USD", "KWD", "OFFICIAL")
    assert usd.rate == Decimal("0.3102") and usd.note == "published in fils per unit"


def test_kuwait_refuses_a_rate_printed_in_another_unit():
    html = page("www.cbk.gov.kw").replace("Fils/Unit", "Dinar/Unit", 1)
    with pytest.raises(ValueError, match="Dinar/Unit"):
        parse("www.cbk.gov.kw", html)


def test_libya_gives_its_own_mid_and_both_sides_per_stated_unit():
    quotes, warnings = parse("cbl.gov.ly")
    assert not warnings and len(quotes) == 60
    assert find(quotes, "USD", "LYD", "MID").rate == Decimal("6.5515")
    assert find(quotes, "USD", "LYD", "SELL").rate == Decimal("6.5679")
    assert find(quotes, "USD", "LYD", "BUY").rate == Decimal("6.5351")
    yen = find(quotes, "JPY", "LYD", "MID")
    assert yen.rate == Decimal("0.0404") and yen.note == "printed per 100 JPY"
    dinar = find(quotes, "DZD", "LYD", "MID")
    assert dinar.rate == Decimal("0.0468") and dinar.note == "printed per 10 DZD"


def test_libya_refuses_a_row_whose_labels_moved():
    html = page("cbl.gov.ly").replace("المتوسط:", "السعر:")
    with pytest.raises(ValueError, match="labels"):
        parse("cbl.gov.ly", html)


def test_iraq_prints_no_date_so_its_rows_carry_the_day_read_and_say_so(monkeypatch):
    class _Day:
        @staticmethod
        def now(tz):
            from datetime import datetime
            return datetime(2026, 12, 17, 8, 0, tzinfo=tz)
    monkeypatch.setattr(cb, "datetime", _Day)
    quotes, warnings = parse("cbi.iq")
    assert not warnings and len(quotes) == 19
    usd = find(quotes, "USD", "IQD", "OFFICIAL")
    assert usd.rate == Decimal("1510.000") and usd.rate_date == "2026-12-17"
    assert "prints no date" in usd.note


def test_iraq_skips_gold_and_stores_the_sdr_as_xdr():
    quotes, _ = parse("cbi.iq")
    codes = {q.from_ccy for q in quotes}
    assert "XDR" in codes and "SDR" not in codes and "GOLD" not in codes


def test_bahrain_gives_33_indicative_rates_and_reads_its_starred_dollar():
    quotes, warnings = parse("www.cbb.gov.bh")
    assert not warnings and len(quotes) == 33
    assert {q.rate_date for q in quotes} == {"2026-12-15"}
    usd = find(quotes, "USD", "BHD", "OFFICIAL")
    assert usd.rate == Decimal("0.376081") and "indicative" in usd.note


def test_the_ecb_quotes_one_euro_in_each_currency():
    quotes, warnings = parse("www.ecb.europa.eu")
    assert not warnings and len(quotes) == 29
    assert {q.from_ccy for q in quotes} == {"EUR"}
    assert find(quotes, "EUR", "USD", "OFFICIAL").rate == Decimal("1.0704")


def test_the_ecb_refuses_a_file_that_is_not_xml():
    with pytest.raises(ValueError, match="not XML"):
        parse("www.ecb.europa.eu", "<html>maintenance</html")


# ---- shapes that must fail loudly ----------------------------------------------------

@pytest.mark.parametrize("kept,refused", [(4, True), (5, False)])
def test_a_page_that_shrank_to_a_few_currencies_is_refused(kept, refused):
    """A bank that served a cut-down page answers 200 with a handful of rows; MIN_ROWS
    is what tells that from a day's rates. Four currencies fail, five pass."""
    lines = page("www.ecb.europa.eu").splitlines(keepends=True)
    rates = [i for i, line in enumerate(lines) if "currency=" in line]
    html = "".join(line for i, line in enumerate(lines) if i not in rates[kept:])
    if refused:
        with pytest.raises(ValueError, match="layout has changed"):
            parse("www.ecb.europa.eu", html)
    else:
        assert len(parse("www.ecb.europa.eu", html)[0]) == kept


@pytest.mark.parametrize("host,marker", [
    ("www.cbe.org.eg", "Rates for Date"),
    ("centralbank.ae", "Last updated"),
    ("www.cbk.gov.kw", "Updated | Thu"),
    ("www.cbb.gov.bh", "- EXCHANGE RATES"),
])
def test_a_page_that_lost_its_date_fails_rather_than_guessing_one(host, marker):
    html = page(host).replace(marker, "Something else")
    with pytest.raises(ValueError):
        parse(host, html)


@pytest.mark.parametrize("host", sorted(PAGES))
def test_a_redesigned_page_fails_rather_than_storing_nothing(host):
    with pytest.raises(ValueError):
        parse(host, "<html><body><h1>Welcome</h1></body></html>"
              if not host.endswith("europa.eu") else
              "<a xmlns='http://www.ecb.int/vocabulary/2002-08-01/eurofxref'/>")


def test_a_page_with_a_handful_of_rows_is_a_layout_change(monkeypatch):
    monkeypatch.setattr(cb, "MIN_ROWS", 20)
    with pytest.raises(ValueError, match="layout"):
        parse("www.cbk.gov.kw")      # 10 currencies


def test_an_unknown_currency_name_is_dropped_out_loud():
    html = page("www.cbe.org.eg").replace("Chinese Yuan", "Martian Credit")
    quotes, warnings = parse("www.cbe.org.eg", html)
    assert len(quotes) == 34
    assert len(warnings) == 1 and "Martian Credit" in warnings[0]


def test_a_rate_of_zero_is_refused():
    html = page("www.cbe.org.eg").replace("54.1440", "0.0000")
    with pytest.raises(ValueError, match="positive"):
        parse("www.cbe.org.eg", html)


# ---- the connector ------------------------------------------------------------------

def test_an_unknown_host_is_refused_never_guessed():
    entry = entry_for("www.cbe.org.eg").model_copy(update={"base_url": "https://bank.example"})
    with pytest.raises(ValueError, match="no central-bank parser"):
        next(iter(cb.CentralBankRatesConnector(_Fetcher()).fetch(entry)))


def test_the_factory_builds_this_family():
    connector, fetcher = build_connector(entry_for("www.cbe.org.eg"),
                                         rules=_rules(), crawl_settings=None)
    try:
        assert isinstance(connector, cb.CentralBankRatesConnector)
    finally:
        fetcher.close()


def _rules():
    from scrapex.robots import RobotsChoice
    from scrapex.source_settings import SourceRules
    return SourceRules(active=False, robots=RobotsChoice.OBEY, robots_custom=None,
                       user_agent=None, crawl_pace_s=2.5)


def test_a_peg_only_bank_sends_no_request_and_gives_its_peg():
    fetcher = _Fetcher()
    table = next(iter(cb.CentralBankRatesConnector(fetcher).fetch(entry_for("www.sama.gov.sa"))))
    assert fetcher.urls == []
    assert table.kind == ExtractKind.EXCHANGE_RATE and table.header == list(EXCHANGE_RATE.columns)
    [row] = table.rows
    as_dict = dict(zip(table.header, row, strict=True))
    assert (as_dict["from_ccy"], as_dict["to_ccy"], as_dict["rate"], as_dict["rate_type"]) == (
        "USD", "SAR", "3.75", "PEG")


@pytest.mark.parametrize("host,ccy,rate", [
    ("www.sama.gov.sa", "SAR", "3.75"), ("centralbank.ae", "AED", "3.6725"),
    ("www.qcb.gov.qa", "QAR", "3.64"), ("www.cbb.gov.bh", "BHD", "0.376"),
    ("cbo.gov.om", "OMR", "0.3845"),
])
def test_the_five_seed_pegs_are_reproduced(host, ccy, rate):
    bank = cb.BANKS[host]
    assert [(p.from_ccy, p.rate) for p in bank.pegs] == [("USD", rate)] and bank.home == ccy


def test_a_bank_page_and_its_peg_come_in_one_table_asked_for_once():
    fetcher = _Fetcher(page("centralbank.ae"))
    table = next(iter(cb.CentralBankRatesConnector(fetcher).fetch(entry_for("centralbank.ae"))))
    assert fetcher.urls == [
        "https://centralbank.ae/umbraco/Surface/Exchange/GetExchangeRateAllCurrency?lang=en"]
    kinds = [dict(zip(table.header, r, strict=True))["rate_type"] for r in table.rows]
    assert kinds.count("OFFICIAL") == 77 and kinds.count("PEG") == 1
    rates = {dict(zip(table.header, r, strict=True))["rate"] for r in table.rows}
    assert "0.000041" in rates and not any("E" in r for r in rates)


# ---- the warehouse ------------------------------------------------------------------

@pytest.fixture
def conn():
    c = dbmod.connect(":memory:")
    dbmod.migrate(c)
    yield c
    c.close()


def _ingest(conn, host, html=None, key="BANK_RATES"):
    entry = entry_for(host, key)
    table = next(iter(cb.CentralBankRatesConnector(
        _Fetcher(page(host) if html is None else html)).fetch(entry)))
    return ingest_payloads(conn, entry, [table.to_payload()])


def test_a_banks_table_lands_in_exchange_rate_and_nowhere_else(conn):
    before = conn.execute("SELECT COUNT(*) FROM currency_rate").fetchone()[0]
    result = _ingest(conn, "www.cbe.org.eg")
    assert not result.errors and result.observations == 36
    assert conn.execute("SELECT COUNT(*) FROM exchange_rate").fetchone()[0] == 36
    assert conn.execute("SELECT COUNT(*) FROM currency_rate").fetchone()[0] == before
    assert conn.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0] == 0


def test_an_unchanged_table_read_again_adds_nothing(conn):
    _ingest(conn, "www.cbe.org.eg")
    again = _ingest(conn, "www.cbe.org.eg")
    assert again.observations == 0 and again.duplicates == 36
    assert conn.execute("SELECT COUNT(*) FROM exchange_rate").fetchone()[0] == 36


def test_a_revised_figure_is_a_new_row_and_one_back_to_the_old_value_is_a_third(conn):
    _ingest(conn, "www.cbe.org.eg")
    _ingest(conn, "www.cbe.org.eg", page("www.cbe.org.eg").replace("54.1440", "54.1500"))
    _ingest(conn, "www.cbe.org.eg")
    readings = [r[0] for r in conn.execute(
        "SELECT rate FROM exchange_rate WHERE from_ccy='USD' AND rate_type='BUY' "
        "ORDER BY exchange_rate_id")]
    assert readings == ["54.1440", "54.1500", "54.1440"]


def test_ingest_and_the_schema_name_the_same_rate_types(conn):
    """The two deciders of RATE_TYPE: the table's CHECK and ingest's row check, which
    turns a bad kind into a row error instead of a failed transaction. Read from the
    live schema, so neither can move alone."""
    from scrapex import ingest

    sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'exchange_rate'").fetchone()[0]
    listed = re.search(r"rate_type IN \(([^)]*)\)", sql)
    assert listed, sql
    assert set(re.findall(r"'([A-Z]+)'", listed.group(1))) == ingest._RATE_TYPES


def test_the_table_refuses_an_update_and_a_delete(conn):
    _ingest(conn, "www.cbk.gov.kw")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE exchange_rate SET rate = '1'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM exchange_rate")


def test_a_renamed_source_carries_its_rates(conn):
    from scrapex.sources_admin import rename_source
    _ingest(conn, "www.cbk.gov.kw", key="CBK_RATES")
    rename_source(conn, "CBK_RATES", "KUWAIT_RATES")
    keys = {r[0] for r in conn.execute("SELECT DISTINCT source_key FROM exchange_rate")}
    assert keys == {"KUWAIT_RATES"}


def test_a_source_that_does_not_declare_exchange_rate_is_refused(conn):
    entry = entry_for("www.cbk.gov.kw").model_copy(update={"extract": [
        ExtractSpec(kind=ExtractKind.COMMODITY_PRICE, scope=ExtractScope.TARGETED)]})
    table = next(iter(cb.CentralBankRatesConnector(
        _Fetcher(page("www.cbk.gov.kw"))).fetch(entry)))
    result = ingest_payloads(conn, entry, [table.to_payload()])
    assert any("does not declare exchange_rate" in e for e in result.errors)
    assert conn.execute("SELECT COUNT(*) FROM exchange_rate").fetchone()[0] == 0


@pytest.mark.parametrize("field,value,message", [
    ("rate_date", "17/12/2026", "YYYY-MM-DD"),
    ("from_ccy", "usd", "currency codes"),
    ("to_ccy", "USD", "currency codes"),           # USD -> USD
    ("rate_type", "SPOT", "rate_type"),
    ("rate", "-1", "positive"),
    ("rate", "0", "positive"),
])
def test_a_malformed_row_is_a_row_error_that_names_the_field(conn, field, value, message):
    entry = entry_for("www.sama.gov.sa")
    table = next(iter(cb.CentralBankRatesConnector(_Fetcher()).fetch(entry)))
    row = dict(zip(table.header, table.rows[0], strict=True))
    row[field] = value
    table.rows[0] = [row[c] for c in table.header]
    result = ingest_payloads(conn, entry, [table.to_payload()])
    assert any(message in e for e in result.errors), result.errors
    assert conn.execute("SELECT COUNT(*) FROM exchange_rate").fetchone()[0] == 0


# ---- the merge gate's findings (#2187) -----------------------------------------------

@pytest.mark.parametrize("raw,count", [
    ("دولار واحد", 1), ("ليـرة", 1), ("100 ين", 100), ("10 روبل", 10), ("١٠٠ اوقية", 100),
])
def test_a_unit_count_is_read_through_normalize(raw, count):
    assert parse_unit_count(raw) == count


@pytest.mark.parametrize("raw", ["1,000 روبل", "100ين", "ين 100", "0 ين", "1.5 ين", "100 ين 2",
                                 "مائة ين", "ألف روبل", ""])
def test_a_unit_count_it_cannot_read_is_refused_never_taken_as_one(raw):
    with pytest.raises(ValueError, match="unit count"):
        parse_unit_count(raw)


def test_libya_refuses_a_unit_it_cannot_read():
    html = page("cbl.gov.ly").replace(" 100  ين ", " 1,000  ين ", 1)
    assert html != page("cbl.gov.ly")
    with pytest.raises(ValueError, match="unit count"):
        parse("cbl.gov.ly", html)


def _first_row(html: str, after: str) -> str:
    start = html.index(after)
    return re.search(r"<tr\b.*?</tr>", html[start:], re.DOTALL).group(0)


def test_a_pair_printed_twice_on_one_page_is_refused():
    html = page("cbi.iq")
    row = _first_row(html, 'id="tab-currency"')
    with pytest.raises(ValueError, match="printed twice"):
        parse("cbi.iq", html.replace(row, row + row, 1))


def test_iraq_reads_only_its_currency_table():
    later = ("<table><tr><td>Dollar sale price to banks</td><td>USD</td>"
             "<td>1,300.000</td></tr></table>")
    quotes, warnings = parse("cbi.iq", page("cbi.iq") + later)
    assert not warnings and len(quotes) == 19
    assert find(quotes, "USD", "IQD", "OFFICIAL").rate == Decimal("1510.000")


def test_iraq_refuses_a_currency_tab_with_no_table_even_when_a_later_tab_has_one():
    html = page("cbi.iq")
    tab = html.index('id="tab-currency"')
    emptied = html[:tab] + html[tab:].replace("<table", "<div", 1).replace("</table>", "</div>", 1)
    later = ('<div id="tab-gold"><table><tr><td>Gold</td><td>USD</td><td>1.000</td></tr>'
             "<tr><td>Euro</td><td>EUR</td><td>1.000</td></tr></table></div>")
    with pytest.raises(ValueError, match="no longer holds a table"):
        parse("cbi.iq", emptied + later)


def test_the_uae_refuses_a_rate_column_it_does_not_know():
    with pytest.raises(ValueError, match="Currency \\| Rates"):
        parse("centralbank.ae", re.sub(r">\s*Rates\s*<", ">AED per 100 units<",
                                       page("centralbank.ae"), count=1))


@pytest.mark.parametrize("host,bad", [("cbi.iq", "USD"), ("www.cbb.gov.bh", None)])
def test_a_row_dropped_for_a_code_that_is_not_iso_is_named_in_a_warning(host, bad):
    html = page(host)
    if host == "cbi.iq":
        html = html.replace(">USD<", ">US Dollar code<", 1)
    else:
        row = _first_row(html, ">Currency<")
        nxt = re.search(r"<tr\b.*?</tr>", html[html.index(row) + len(row):], re.DOTALL).group(0)
        html = html.replace(nxt, nxt + "<tr><td>Gold oz</td><td>1.000</td></tr>", 1)
    _quotes, warnings = parse(host, html)
    assert len(warnings) == 1 and "dropped" in warnings[0]


def test_a_cut_down_page_is_counted_in_currencies_not_rows():
    """Egypt prints two rows per currency: four currencies are eight rows and still too few."""
    html = page("www.cbe.org.eg")
    body = html[html.index("Currency"):]
    rows = re.findall(r"<tr\b.*?</tr>", body, re.DOTALL)
    assert len(parse("www.cbe.org.eg", html)[0]) == 36
    cut = html
    for row in rows[4:]:
        cut = cut.replace(row, "", 1)
    with pytest.raises(ValueError, match="layout"):
        parse("www.cbe.org.eg", cut)


class _At:
    """datetime with now() fixed: 2026-12-17 22:30 UTC, already the 18th in the Gulf."""
    @staticmethod
    def now(tz=None):
        from datetime import UTC, datetime
        return datetime(2026, 12, 17, 22, 30, tzinfo=UTC).astimezone(tz)


def test_an_undated_page_and_a_peg_take_the_banks_day_not_utcs(monkeypatch):
    monkeypatch.setattr(cb, "datetime", _At)
    assert {q.rate_date for q in parse("cbi.iq")[0]} == {"2026-12-18"}
    table = next(iter(cb.CentralBankRatesConnector(_Fetcher()).fetch(entry_for("www.sama.gov.sa"))))
    assert dict(zip(table.header, table.rows[0], strict=True))["rate_date"] == "2026-12-18"


def test_every_row_names_its_bank_and_a_peg_names_no_page_it_never_read():
    table = next(iter(cb.CentralBankRatesConnector(_Fetcher(page("centralbank.ae"))).fetch(
        entry_for("centralbank.ae"))))
    rows = [dict(zip(table.header, r, strict=True)) for r in table.rows]
    assert {r["source_name"] for r in rows} == {"Central Bank of the UAE"}
    read = [r for r in rows if r["rate_type"] != "PEG"]
    [peg] = [r for r in rows if r["rate_type"] == "PEG"]
    assert {r["source_url"] for r in read} == {
        "https://centralbank.ae/umbraco/Surface/Exchange/GetExchangeRateAllCurrency?lang=en"}
    assert peg["source_url"] == "" and "held in code" in peg["note"]


@pytest.mark.parametrize("column,value", [
    ("rate_date", "'2000-01-01'"), ("from_ccy", "'ZZZ'"), ("to_ccy", "'YYY'"),
    ("rate", "'1'"), ("rate_type", "'MID'"), ("source_name", "'x'"), ("note", "'x'"),
    ("source_url", "'x'"), ("run_id", "NULL"), ("recorded_at", "'2000-01-01'"),
])
def test_every_column_but_the_source_key_is_append_only(conn, column, value):
    _ingest(conn, "www.cbk.gov.kw")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute(f"UPDATE exchange_rate SET {column} = {value}")


def test_a_euro_table_read_again_adds_nothing(conn):
    """The ECB's rows all start from EUR and differ only in to_ccy."""
    _ingest(conn, "www.ecb.europa.eu")
    again = _ingest(conn, "www.ecb.europa.eu")
    assert again.observations == 0 and again.duplicates == 29
