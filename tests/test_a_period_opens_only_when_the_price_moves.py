"""A price period opens only when the price or the currency moves (#1903).

`pricehistory._same_price` opened a period whenever the price key moved. That covered a
brand or a unit joining or leaving the key (`fields_changed`), its text changing (filed as
`price_change`), and a key-version bump (`key_version_changed`). None of those is the price
moving, and the table's «Price changed on» never counted them (#2145). On his warehouse
4,194 of 32,760 periods were such boundaries.

A period now follows the price and the currency alone. The open period takes the newest
key, so ingest's gate keeps matching it. Migration 0030 merges the stored periods in place,
after the upgrade's own copy. His words of 2026-12-07 on #1903: «صحّحها في مكانها (موصى
به)».

Every offer here is a real one from his warehouse, named by its id. Its stored prices,
currencies, VAT basis, dates and confirmations are kept, and each confirmation is a crawl
at the moment his warehouse holds. Two things are built, and each is marked:
- Which value moved inside a key whose field set stayed the same. The warehouse keeps no
  key value per observation, so the brand's text moves here.
- The cases no offer of his has reached: a currency flip, and a bump of the key's version.
"""
from __future__ import annotations

import contextlib
import sqlite3
from datetime import UTC, datetime, timedelta
from unittest import mock

import pytest

from scrapex import cli, pricehistory, pricekey, reports
from scrapex import db as dbmod
from scrapex.databases import DatabaseRegistry, EngineDatabase
from scrapex.ingest import ingest_payloads
from tests.test_ingest import make_entry, make_payload, one_row
from tests.test_ingest_reported import _entry as _gpp_entry
from tests.test_ingest_reported import _payload as _gpp_payload

MIGRATION = "0030_a_period_opens_only_when_the_price_moves.sql"

SOURCES = {
    "MADAR": dict(source_name="Madar", source_name_ar="مدار",
                  base_url="https://www.madar.com", family="magento-graphql",
                  currency="SAR", default_region="SA"),
    "ALSWEED": dict(source_name="Alsweed", source_name_ar="السويد",
                    base_url="https://alsweed.sa", family="salla-html",
                    currency="SAR", default_region="SA"),
    "SIKAEGSHOP": dict(source_name="Sika Egypt Shop", source_name_ar="سيكا مصر",
                       base_url="https://www.sikaegshop.com", family="custom-json-api",
                       currency="EGP", default_region="EG"),
}

NO_BRAND = {"brand": "", "brand_ar": ""}

#: The key's field list gained its version between 2026-07-26 and 2026-07-29: on his
#: warehouse every row crawled before it carries the bare list, under the same digest.
PREFIXED_FROM = "2026-07-29"

#: Each real offer: its source, the row every crawl of it sends, and its crawls in time
#: order as (instant, price, what differs from the row). A crawl that repeats the key
#: before it is the confirmation his warehouse holds at that instant.
OFFERS = {
    252: dict(source="MADAR", vat="1", region="SA",
              name="MBC Blato Mody-Bond 30 SBR Bonding Agent",
              crawls=[("2026-07-25T06:57:09Z", "65.21", NO_BRAND),
                      ("2026-09-05T07:36:09Z", "65.21", NO_BRAND),
                      ("2026-10-25T08:57:47Z", "65.21",
                       {"brand": "MBC Blato", "brand_ar": "MBC بلاتو"}),
                      ("2026-11-02T07:02:32Z", "65.21",
                       {"brand": "MBC Blato", "brand_ar": "MBC بلاتو"})]),
    # Built: the brand's text on 2026-08-15 and 2026-10-25. Its key's digest moved on both
    # days at the same price with the same field set, and main filed each as a price change.
    326: dict(source="MADAR", vat="1", region="SA", name="Saveto Vetonit Marble Max",
              crawls=[("2026-07-25T06:57:09Z", "81.93", NO_BRAND),
                      ("2026-07-28T04:52:19Z", "81.93", NO_BRAND),
                      ("2026-07-29T11:10:06Z", "81.93",
                       {"brand": "Saveto", "brand_ar": "ساڤيتو"}),
                      ("2026-08-11T13:14:21Z", "81.93",
                       {"brand": "Saveto", "brand_ar": "ساڤيتو"}),
                      ("2026-08-15T10:42:04Z", "81.93",
                       {"brand": "Saveto Co.", "brand_ar": "ساڤيتو"}),
                      ("2026-08-17T07:33:32Z", "81.93",
                       {"brand": "Saveto Co.", "brand_ar": "ساڤيتو"}),
                      ("2026-08-23T06:56:34Z", "71.24",
                       {"brand": "Saveto Co.", "brand_ar": "ساڤيتو"}),
                      ("2026-08-30T06:55:40Z", "71.24",
                       {"brand": "Saveto Co.", "brand_ar": "ساڤيتو"}),
                      ("2026-09-05T07:36:09Z", "81.93",
                       {"brand": "Saveto Co.", "brand_ar": "ساڤيتو"}),
                      ("2026-10-25T08:57:47Z", "81.93",
                       {"brand": "Saveto Weber", "brand_ar": "ساڤيتو"}),
                      ("2026-12-06T07:15:09Z", "81.93",
                       {"brand": "Saveto Weber", "brand_ar": "ساڤيتو"})]),
    3791: dict(source="ALSWEED", vat="1", region="SA", name="خلاط دش جي اس عادي ايطالي",
               crawls=[("2026-07-25T07:19:11Z", "298.00", NO_BRAND),
                       ("2026-08-30T06:55:59Z", "298.00", NO_BRAND),
                       ("2026-12-06T07:54:43Z", "318.01",
                        {"brand": "GS", "brand_ar": "جي اس"})]),
    # Its trade price and its stock count each appended a row inside the period, as on
    # his warehouse.
    3662: dict(source="SIKAEGSHOP", vat="0", region="EG", name="Sika Gard 701 W 20KG",
               unit={"unit": "kg", "basis_quantity": "20", "selling_unit_raw": "20KG",
                     "selling_unit_raw_lang": "en"},
               crawls=[("2026-07-25T07:03:27Z", "2280.00", NO_BRAND),
                       ("2026-07-26T08:34:49Z", "2280.00", {"brand": "SIKA", "brand_ar": ""}),
                       ("2026-07-29T12:42:56Z", "2280.00",
                        {"brand": "SIKA", "brand_ar": "", "price_trade": "1710.00"}),
                       ("2026-08-02T05:49:35Z", "2280.00",
                        {"brand": "SIKA", "brand_ar": "", "price_trade": "1710.00",
                         "availability": "out_of_stock", "stock_quantity": "0"}),
                       ("2026-08-29T10:11:42Z", "2280.00",
                        {"brand": "SIKA", "brand_ar": "", "price_trade": "1710.00",
                         "stock_quantity": "4"}),
                       ("2026-10-08T06:58:48Z", "2280.00",
                        {"brand": "SIKA", "brand_ar": "", "price_trade": "1710.00",
                         "stock_quantity": "2"}),
                       ("2026-12-07T06:16:41Z", "2280.00",
                        {"brand": "SIKA", "brand_ar": "", "price_trade": "1710.00",
                         "stock_quantity": "2"})]),
    # Built: the brand's text on 2026-10-25, as for 326.
    1625: dict(source="MADAR", vat="0", region="SA", name="Saudi Cement",
               unit={"unit": "kg", "basis_quantity": "50", "selling_unit_raw": "50 كجم",
                     "selling_unit_raw_lang": "ar"},
               crawls=[("2026-07-25T06:57:20Z", "16.80", NO_BRAND),
                       ("2026-07-28T04:52:31Z", "16.80", NO_BRAND),
                       ("2026-07-29T11:10:19Z", "16.80",
                        {"brand": "Saudi Cement", "brand_ar": "اسمنت السعودية"}),
                       ("2026-09-05T07:36:24Z", "16.80",
                        {"brand": "Saudi Cement", "brand_ar": "اسمنت السعودية"}),
                       ("2026-10-25T08:58:05Z", "16.80",
                        {"brand": "Saudi Cement Co.", "brand_ar": "اسمنت السعودية"}),
                       ("2026-12-06T07:15:27Z", "16.80",
                        {"brand": "Saudi Cement Co.", "brand_ar": "اسمنت السعودية"})]),
}

#: What his warehouse stores for each, by main's rule: (opened, closed, confirmed, price,
#: why). Read from it with mode=ro on 2026-12-07.
STORED = {
    252: [("2026-07-25T06:57:09Z", "2026-10-25T08:57:47Z", "2026-09-05T07:36:09Z", 65.21,
           "first_seen"),
          ("2026-10-25T08:57:47Z", None, "2026-11-02T07:02:32Z", 65.21, "fields_changed")],
    326: [("2026-07-25T06:57:09Z", "2026-07-29T11:10:06Z", "2026-07-28T04:52:19Z", 81.93,
           "first_seen"),
          ("2026-07-29T11:10:06Z", "2026-08-15T10:42:04Z", "2026-08-11T13:14:21Z", 81.93,
           "fields_changed"),
          ("2026-08-15T10:42:04Z", "2026-08-23T06:56:34Z", "2026-08-17T07:33:32Z", 81.93,
           "price_change"),
          ("2026-08-23T06:56:34Z", "2026-09-05T07:36:09Z", "2026-08-30T06:55:40Z", 71.24,
           "price_change"),
          ("2026-09-05T07:36:09Z", "2026-10-25T08:57:47Z", "2026-09-05T07:36:09Z", 81.93,
           "price_change"),
          ("2026-10-25T08:57:47Z", None, "2026-12-06T07:15:09Z", 81.93, "price_change")],
    3791: [("2026-07-25T07:19:11Z", "2026-12-06T07:54:43Z", "2026-08-30T06:55:59Z", 298.0,
            "first_seen"),
           ("2026-12-06T07:54:43Z", None, "2026-12-06T07:54:43Z", 318.01, "fields_changed")],
    3662: [("2026-07-25T07:03:27Z", "2026-07-26T08:34:49Z", "2026-07-25T07:03:27Z", 2280.0,
            "first_seen"),
           ("2026-07-26T08:34:49Z", None, "2026-12-07T06:16:41Z", 2280.0, "fields_changed")],
    1625: [("2026-07-25T06:57:20Z", "2026-07-29T11:10:19Z", "2026-07-28T04:52:31Z", 16.8,
            "first_seen"),
           ("2026-07-29T11:10:19Z", "2026-10-25T08:58:05Z", "2026-09-05T07:36:24Z", 16.8,
            "fields_changed"),
           ("2026-10-25T08:58:05Z", None, "2026-12-06T07:15:27Z", 16.8, "price_change")],
}

#: What the rule derives for each. It is also what migration 0030 left for each on a
#: one-step copy of his warehouse.
DERIVED = {
    252: [("2026-07-25T06:57:09Z", None, "2026-11-02T07:02:32Z", 65.21, "first_seen")],
    326: [("2026-07-25T06:57:09Z", "2026-08-23T06:56:34Z", "2026-08-17T07:33:32Z", 81.93,
           "first_seen"),
          ("2026-08-23T06:56:34Z", "2026-09-05T07:36:09Z", "2026-08-30T06:55:40Z", 71.24,
           "price_change"),
          ("2026-09-05T07:36:09Z", None, "2026-12-06T07:15:09Z", 81.93, "price_change")],
    3791: [("2026-07-25T07:19:11Z", "2026-12-06T07:54:43Z", "2026-08-30T06:55:59Z", 298.0,
            "first_seen"),
           ("2026-12-06T07:54:43Z", None, "2026-12-06T07:54:43Z", 318.01, "price_change")],
    3662: [("2026-07-25T07:03:27Z", None, "2026-12-07T06:16:41Z", 2280.0, "first_seen")],
    1625: [("2026-07-25T06:57:20Z", None, "2026-12-06T07:15:27Z", 16.8, "first_seen")],
}


def _mains_same_price(previous, current):
    """`pricehistory._same_price` as main ran it, to write a warehouse as his was written.
    Its version reader, `pricekey.parse_version`, left with it and is inlined here."""
    def version(stored):
        for token in (stored or "").split(","):
            if token.startswith("v") and token[1:].isdigit():
                return int(token[1:])
        return 1

    old_hash = previous["price_hash"] or pricehistory.UNKNOWN_KEY
    new_hash = current["price_hash"] or pricehistory.UNKNOWN_KEY
    if not old_hash or not new_hash:
        return previous["price"] == current["price"], "price_change"
    old_fields = pricekey.parse_fields(previous["price_fields"])
    new_fields = pricekey.parse_fields(current["price_fields"])
    if not pricekey.comparable(old_fields, new_fields):
        return False, "fields_changed"
    if old_hash == new_hash:
        return True, "price_change"
    if version(previous["price_fields"]) != version(current["price_fields"]):
        return False, "key_version_changed"
    if (previous["currency"] or "") != (current["currency"] or ""):
        return False, "currency_change"
    return False, "price_change"


@pytest.fixture()
def conn(tmp_path):
    c = dbmod.connect(tmp_path / "harvest.db")
    dbmod.migrate(c)
    try:
        yield c
    finally:
        c.close()


def _crawl(conn, offer_id: int, at: str, price: str, differs: dict, *,
           currency: str = "") -> None:
    offer = OFFERS[offer_id]
    source = offer["source"]
    fields = dict(external_product_id=str(offer_id), external_variant_id=f"{offer_id}-1",
                  external_sku=f"{offer_id}-1", product_name=offer["name"],
                  country_code_alpha2=offer["region"],
                  currency=currency or SOURCES[source]["currency"],
                  tax_included=offer["vat"], price=price, price_before=price,
                  **offer.get("unit", {}))
    row = one_row(**{**fields, **differs})
    with contextlib.ExitStack() as stack:
        if at < PREFIXED_FROM:
            stack.enter_context(mock.patch.object(
                pricekey.PriceKey, "field_list", property(lambda key: ",".join(key.fields))))
        result = ingest_payloads(conn, make_entry(source_key=source, **SOURCES[source]),
                                 [make_payload([row], source_key=source, scraped_at=at)])
    assert result.errors == [], result.errors
    conn.commit()


def _write(conn, *offer_ids: int) -> None:
    for offer_id in offer_ids:
        for at, price, differs in OFFERS[offer_id]["crawls"]:
            _crawl(conn, offer_id, at, price, differs)


def _offer(conn, offer_id: int) -> int:
    return conn.execute(
        "SELECT so.offer_id FROM source_offer so "
        "JOIN source_variant sv ON sv.source_variant_id = so.source_variant_id "
        "JOIN source_product sp ON sp.source_product_id = sv.source_product_id "
        "WHERE sp.external_product_id = ?", (str(offer_id),)).fetchone()[0]


def _periods(conn, offer_id: int) -> list[tuple]:
    return [(p["first_detected_at"], p["closed_at"], p["last_confirmed_at"], p["price"],
             p["opened_because"])
            for p in pricehistory.timeline(conn, _offer(conn, offer_id))]


def _observations(conn, offer_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM price_observation WHERE offer_id = ?",
                        (_offer(conn, offer_id),)).fetchone()[0]


def _every_period(conn) -> list[tuple]:
    return [tuple(row) for row in conn.execute(
        "SELECT offer_id, first_detected_at, closed_at, last_confirmed_at, price, currency, "
        "price_hash, price_fields, price_before, price_sale, tax_included, opened_because "
        "FROM price_period ORDER BY offer_id, first_detected_at")]


# ---- the rule, through ingest ---------------------------------------------------

def test_a_brand_joining_at_the_same_price_opens_no_period(conn):
    """252: MADAR's export added the brand to its key on 2026-10-25, at 65.21 SAR as
    before. Main opened a `fields_changed` period, so the card's current period began that
    day while the table said the price last moved on 2026-07-25."""
    _write(conn, 252)
    assert _periods(conn, 252) == DERIVED[252]
    held = pricehistory.timeline(conn, _offer(conn, 252))[0]
    assert "brand" in held["price_fields"].split(","), "the period kept the key it opened with"


def test_the_crawl_after_a_key_change_appends_nothing(conn):
    """The open period takes the newest key, because ingest asks the OPEN period whether a
    crawl brings anything new. Left on the key it opened with, 252's crawl of 2026-11-02
    would append a third observation, and so would every crawl after it."""
    _write(conn, 252)
    assert _observations(conn, 252) == 2, "the two crawls that confirmed appended rows"


def test_a_unit_priced_offer_whose_brand_joins_keeps_one_period(conn):
    """3662: SIKAEGSHOP's 20 kg pail, its unit in the key from its first crawl, gained the
    brand a day later at 2280 EGP. Its trade price and stock count appended rows after it,
    and the price never moved: one period, six observations, as on his warehouse."""
    _write(conn, 3662)
    assert _periods(conn, 3662) == DERIVED[3662]
    assert _observations(conn, 3662) == 6


@pytest.mark.parametrize("offer_id", [326, 1625])
def test_a_brand_text_that_moves_at_the_same_price_is_not_a_price_change(conn, offer_id):
    """326 and 1625: the key's digest moved with its field set unchanged, at the same
    price, on days our reading changed (312 of main's 316 such labels fell on 2026-08-15
    and 2026-10-25). Main called each a price change. 326's real moves, 81.93 to 71.24
    and back, still open a period each."""
    _write(conn, offer_id)
    assert _periods(conn, offer_id) == DERIVED[offer_id]


def test_a_price_that_moves_as_a_brand_joins_is_a_price_change(conn):
    """3791: ALSWEED's mixer went from 298 to 318.01 SAR on the crawl that first read its
    brand. Main filed that as `fields_changed`, so the watch strip, which counts
    `price_change`, missed a real move. 63 such boundaries on his warehouse."""
    _write(conn, 3791)
    assert _periods(conn, 3791) == DERIVED[3791]


def test_a_currency_flip_at_the_same_number_opens_a_currency_change_period(conn):
    """Built: no offer of his has changed currency. The same number in another currency
    is not the same price, and the period says what moved (`currency_change`)."""
    _crawl(conn, 3791, "2026-07-25T07:19:11Z", "298.00", NO_BRAND)
    _crawl(conn, 3791, "2026-08-30T06:55:59Z", "298.00", NO_BRAND, currency="USD")
    _crawl(conn, 3791, "2026-09-30T06:55:59Z", "300.00",
           {"brand": "GS", "brand_ar": "جي اس"}, currency="USD")
    assert [(p[3], p[4]) for p in _periods(conn, 3791)] == [
        (298.0, "first_seen"), (298.0, "currency_change"), (300.0, "price_change")]


def test_a_price_and_a_currency_that_move_together_are_a_currency_change(conn):
    """Built. The amounts are incomparable whatever they are, so the currency names it."""
    _crawl(conn, 3791, "2026-07-25T07:19:11Z", "298.00", NO_BRAND)
    _crawl(conn, 3791, "2026-08-30T06:55:59Z", "80.00", NO_BRAND, currency="USD")
    assert [p[4] for p in _periods(conn, 3791)] == ["first_seen", "currency_change"]


#: Built: on his warehouse no step moved the previous price or the tax while the price
#: and the currency held. Here the previous price moves, then the tax.
MONEY_MOVES = [("2026-08-30T06:55:59Z", {"price_before": "320.00"}),
               ("2026-09-30T06:55:59Z", {"price_before": "330.00"}),
               ("2026-10-30T06:55:59Z", {"price_before": "330.00", "tax_included": "0"}),
               ("2026-11-30T06:55:59Z", {"price_before": "330.00", "tax_included": "0"})]


def _money(conn, offer_id: int) -> list[tuple]:
    return [(p["price"], p["price_before"], p["tax_included"], p["opened_because"])
            for p in pricehistory.timeline(conn, _offer(conn, offer_id))]


def test_a_previous_price_or_a_tax_that_moves_at_the_same_price_opens_no_period(conn):
    """Each moves the key, so each appends a row, and neither is the price moving. The
    period shows the newest of both, beside the newest key it holds."""
    for at, differs in MONEY_MOVES:
        _crawl(conn, 3791, at, "298.00", {**NO_BRAND, **differs})
    assert _money(conn, 3791) == [(298.0, 330.0, 0, "first_seen")]
    assert _periods(conn, 3791)[0][2] == "2026-11-30T06:55:59Z"
    assert _observations(conn, 3791) == 3


def test_a_key_version_bump_opens_no_period(conn, monkeypatch):
    """Built: the version has never been bumped. It moves every digest in the warehouse
    while the price stands still, so it appends one observation and opens nothing."""
    _crawl(conn, 252, "2026-07-25T06:57:09Z", "65.21", NO_BRAND)
    monkeypatch.setattr(pricekey, "PRICE_KEY_VERSION", pricekey.PRICE_KEY_VERSION + 1)
    _crawl(conn, 252, "2026-09-05T07:36:09Z", "65.21", NO_BRAND)
    _crawl(conn, 252, "2026-11-02T07:02:32Z", "65.21", NO_BRAND)
    assert _periods(conn, 252) == [
        ("2026-07-25T06:57:09Z", None, "2026-11-02T07:02:32Z", 65.21, "first_seen")]
    assert _observations(conn, 252) == 2


# ---- the confirmations a rebuild carries ------------------------------------------

def test_a_closed_period_keeps_its_confirmation_after_its_key_moved(conn):
    """326's first run ended on 2026-08-23 and was last confirmed on 2026-08-17. Its key
    moved twice inside it, so the period holds the newest key, not the key its first
    observation carries. A rebuild that found a period again by its key would not find it,
    and would roll that confirmation back to 2026-08-15, its last observation."""
    _write(conn, 326)
    pricehistory.rebuild_all(conn)
    pricehistory.rebuild_all(conn)
    assert _periods(conn, 326) == DERIVED[326]


def test_a_rebuild_over_what_main_stored_keeps_every_confirmation(conn, monkeypatch):
    """326, written by main's rule, holds six periods. A rebuild by the new rule merges
    them into three. Each merged period carries the latest confirmation of the periods it
    absorbed: the first run's 2026-08-17 belonged to main's third period."""
    with monkeypatch.context() as m:
        m.setattr(pricehistory, "_same_price", _mains_same_price)
        _write(conn, 326)
        assert _periods(conn, 326) == STORED[326], "the fixture is not his warehouse's shape"
    pricehistory.rebuild_all(conn)
    assert _periods(conn, 326) == DERIVED[326]


# ---- the screens that read periods --------------------------------------------------

def _days_ago(days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_the_watch_strip_counts_a_price_that_moved_as_a_brand_joined(conn):
    """3791's move, dated inside the strip's week."""
    _crawl(conn, 3791, _days_ago(5), "298.00", NO_BRAND)
    _crawl(conn, 3791, _days_ago(1), "318.01", {"brand": "GS", "brand_ar": "جي اس"})
    assert reports.watch(conn, "ALSWEED")["moved"] == 1


def test_the_watch_strip_does_not_count_a_brand_text_that_moved_at_the_same_price(conn):
    """326's 2026-10-25 shape, dated inside the strip's week."""
    brand = {"brand": "Saveto", "brand_ar": "ساڤيتو"}
    _crawl(conn, 326, _days_ago(5), "81.93", brand)
    _crawl(conn, 326, _days_ago(1), "81.93", {**brand, "brand": "Saveto Weber"})
    assert reports.watch(conn, "MADAR")["moved"] == 0


# ---- migration 0030: what main stored becomes what the rule derives -----------------

def _behind(tmp_path, monkeypatch):
    """A warehouse one migration behind 0030, on the real stream."""
    db = EngineDatabase(tmp_path / "scrapex-engine.db")
    whole = db._migrations
    at = [one.name for one in whole].index(MIGRATION)
    monkeypatch.setattr(db, "_migrations", whole[:at])
    db.initialize()
    return db, whole, at


def _advance(db, monkeypatch, whole, at) -> list[int]:
    monkeypatch.setattr(db, "_migrations", whole[:at + 1])
    return db.initialize()


def _written_by_main(db, monkeypatch, *offer_ids: int) -> None:
    with monkeypatch.context() as m, contextlib.closing(db.connect()) as conn:
        m.setattr(pricehistory, "_same_price", _mains_same_price)
        _write(conn, *offer_ids)
        for offer_id in offer_ids:
            assert _periods(conn, offer_id) == STORED[offer_id], offer_id


def test_the_migration_leaves_what_the_rule_derives(tmp_path, monkeypatch):
    """The five real offers, as main stored them: 15 periods become 8. A rebuild by the
    new rule over the result changes no column of any period, the key, the field list and
    the money of each run's newest observation included. On a one-step copy of his
    warehouse the same held for all 19,930 offers: 32,760 periods became 28,566."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    _written_by_main(db, monkeypatch, *OFFERS)

    assert _advance(db, monkeypatch, whole, at) == [whole[at].number]

    with contextlib.closing(db.connect()) as conn:
        for offer_id in OFFERS:
            assert _periods(conn, offer_id) == DERIVED[offer_id], offer_id
        # Main kept 3662's period on the field list its opening row carried, written
        # before the version prefix. The run's newest row carries the prefix.
        assert pricehistory.timeline(conn, _offer(conn, 3662))[0]["price_fields"] == \
            "v1,effective,regular,sale,currency,vat,region,unit,brand"
        migrated = _every_period(conn)
        assert len(migrated) == 8
        pricehistory.rebuild_all(conn)
        assert _every_period(conn) == migrated


def test_a_sources_dated_figure_never_lends_a_period_its_key(tmp_path, monkeypatch):
    """GPP_ENERGY's crawl stores our price and the year-old figure the page dates, under
    one crawl's instant, and the dated one is written last. The run's newest observation
    is ours: a period is built from what we observed (`pricehistory._observations`)."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    with contextlib.closing(db.connect()) as conn:
        ingest_payloads(conn, _gpp_entry(), [_gpp_payload([
            dict(price="20.50"),
            dict(price="15.50", provenance="reported", as_of_date="2025-07-21")])])
        conn.commit()
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        newest_first = [tuple(row) for row in conn.execute(
            "SELECT provenance, price_hash, price_fields FROM price_observation "
            "ORDER BY observed_at DESC, price_observation_id DESC")]
        assert [row[0] for row in newest_first] == ["reported", "observed"], \
            "the dated figure must be the newest row, or nothing here is tested"
        reported, observed = newest_first[0][1:], newest_first[1][1:]
        assert reported != observed, "the dated figure must carry a key of its own"
        migrated = _every_period(conn)
        assert [(row[4], row[6], row[7]) for row in migrated] == [(20.5, *observed)]
        pricehistory.rebuild_all(conn)
        assert _every_period(conn) == migrated


def test_no_period_keeps_a_key_only_reason_after_the_migration(tmp_path, monkeypatch):
    db, whole, at = _behind(tmp_path, monkeypatch)
    _written_by_main(db, monkeypatch, *OFFERS)
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM price_period WHERE opened_because IN "
            "('fields_changed', 'key_version_changed')").fetchone()[0] == 0


def test_the_migration_keeps_a_currency_flip_apart(tmp_path, monkeypatch):
    """Built, as above. Main stored a flip at the same number as `currency_change` and the
    brand that joined after it as `fields_changed`. The flip stays a boundary, and the
    brand's period joins the one before it."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    with monkeypatch.context() as m, contextlib.closing(db.connect()) as conn:
        m.setattr(pricehistory, "_same_price", _mains_same_price)
        _crawl(conn, 3791, "2026-07-25T07:19:11Z", "298.00", NO_BRAND)
        _crawl(conn, 3791, "2026-08-30T06:55:59Z", "298.00", NO_BRAND, currency="USD")
        _crawl(conn, 3791, "2026-09-30T06:55:59Z", "298.00",
               {"brand": "GS", "brand_ar": "جي اس"}, currency="USD")
        assert [p[4] for p in _periods(conn, 3791)] == [
            "first_seen", "currency_change", "fields_changed"]
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        assert _periods(conn, 3791) == [
            ("2026-07-25T07:19:11Z", "2026-08-30T06:55:59Z", "2026-07-25T07:19:11Z", 298.0,
             "first_seen"),
            ("2026-08-30T06:55:59Z", None, "2026-09-30T06:55:59Z", 298.0, "currency_change")]


def test_the_migration_names_a_price_and_a_currency_that_moved_together_by_the_currency(
        tmp_path, monkeypatch):
    """Built, as above. Main named the boundary by the currency, and so does the rule."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    with monkeypatch.context() as m, contextlib.closing(db.connect()) as conn:
        m.setattr(pricehistory, "_same_price", _mains_same_price)
        _crawl(conn, 3791, "2026-08-30T06:55:59Z", "298.00", NO_BRAND)
        _crawl(conn, 3791, "2026-09-30T06:55:59Z", "80.00", NO_BRAND, currency="USD")
        assert [p[4] for p in _periods(conn, 3791)] == ["first_seen", "currency_change"]
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        assert [p[3:] for p in _periods(conn, 3791)] == [
            (298.0, "first_seen"), (80.0, "currency_change")]


def test_the_migration_shows_the_newest_previous_price_and_tax_of_a_run(tmp_path,
                                                                      monkeypatch):
    """Built, as above. Main opened a `price_change` period for each move at the same
    price. The merged period shows the newest of both, as a rebuild does."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    with monkeypatch.context() as m, contextlib.closing(db.connect()) as conn:
        m.setattr(pricehistory, "_same_price", _mains_same_price)
        for when, differs in MONEY_MOVES:
            _crawl(conn, 3791, when, "298.00", {**NO_BRAND, **differs})
        assert _money(conn, 3791) == [(298.0, 320.0, 1, "first_seen"),
                                      (298.0, 330.0, 1, "price_change"),
                                      (298.0, 330.0, 0, "price_change")]
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        assert _money(conn, 3791) == [(298.0, 330.0, 0, "first_seen")]
        migrated = _every_period(conn)
        pricehistory.rebuild_all(conn)
        assert _every_period(conn) == migrated


def test_a_second_run_of_the_migration_merges_nothing(tmp_path, monkeypatch):
    db, whole, at = _behind(tmp_path, monkeypatch)
    _written_by_main(db, monkeypatch, *OFFERS)
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        once = _every_period(conn)
        conn.executescript(whole[at].path.read_text(encoding="utf-8"))
        assert _every_period(conn) == once


def test_the_migration_touches_no_observation(tmp_path, monkeypatch):
    every = "SELECT * FROM price_observation ORDER BY price_observation_id"
    db, whole, at = _behind(tmp_path, monkeypatch)
    _written_by_main(db, monkeypatch, *OFFERS)
    with contextlib.closing(db.connect()) as conn:
        before = [tuple(row) for row in conn.execute(every)]
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        assert [tuple(row) for row in conn.execute(every)] == before
        assert len(before) == 2 + 6 + 2 + 6 + 3, "252, 326, 3791, 3662 and 1625, as stored"


def _a_late_crawl_written_by_main(db, monkeypatch):
    """252 as main's rule writes it, with one crawl ingested after a later one.

    07-25 opens the period and 09-05 confirms it. A payload scraped on 08-01, carrying a
    brand, is ingested after both: ingest takes any scraped_at, so it appends an
    observation, and `_confirm_seen` stamps 08-01 onto the open period and offer_state.
    Main splits on the brand, so the closed period keeps 09-05 while the open one holds
    08-01: a run whose LAST period does not hold its latest confirmation. `scrapex crawl`
    then `scrapex ingest` delivers such a payload (cli.py:636-727), and so does
    /api/capture beside a paused or running job (app.py:5456-5470); no panel control does,
    and his warehouse holds 0 such runs.
    """
    with monkeypatch.context() as m, contextlib.closing(db.connect()) as conn:
        m.setattr(pricehistory, "_same_price", _mains_same_price)
        _crawl(conn, 252, "2026-07-25T06:57:09Z", "65.21", NO_BRAND)
        _crawl(conn, 252, "2026-09-05T07:36:09Z", "65.21", NO_BRAND)
        _crawl(conn, 252, "2026-08-01T00:00:00Z", "65.21",
               {"brand": "MBC Blato", "brand_ar": "MBC بلاتو"})
        assert _periods(conn, 252) == [
            ("2026-07-25T06:57:09Z", "2026-08-01T00:00:00Z", "2026-09-05T07:36:09Z", 65.21,
             "first_seen"),
            ("2026-08-01T00:00:00Z", None, "2026-08-01T00:00:00Z", 65.21, "fields_changed")]


def test_the_migration_keeps_the_latest_confirmation_when_the_last_period_is_not_latest(
        tmp_path, monkeypatch):
    """A run's confirmation is the latest of its periods', not its last period's."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    _a_late_crawl_written_by_main(db, monkeypatch)
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        assert _periods(conn, 252) == [
            ("2026-07-25T06:57:09Z", None, "2026-09-05T07:36:09Z", 65.21, "first_seen")]


def test_a_rebuild_after_the_migration_hands_offer_state_the_runs_confirmation(
        tmp_path, monkeypatch):
    """offer_state takes the open period's confirmation where it is later than both its own
    and the newest observation's (`rebuild_offer`'s `confirmed`)."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    _a_late_crawl_written_by_main(db, monkeypatch)
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        offer_id = _offer(conn, 252)
        assert conn.execute("SELECT last_confirmed_at FROM offer_state WHERE offer_id = ?",
                            (offer_id,)).fetchone()[0] == "2026-08-01T00:00:00Z"
        pricehistory.rebuild_offer(conn, offer_id)
        state = conn.execute("SELECT last_confirmed_at FROM offer_state WHERE offer_id = ?",
                             (offer_id,)).fetchone()[0]
        assert (state, _periods(conn, 252)[-1][2]) == ("2026-09-05T07:36:09Z",
                                                        "2026-09-05T07:36:09Z")


def test_init_db_copies_the_warehouse_before_the_migration_merges(tmp_path, monkeypatch,
                                                                  capsys):
    """His word was to correct in place after the backup. The door the engine's start
    shares with `scrapex init-db` copies the file before any migration (#2113), and the
    copy keeps main's periods."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    _written_by_main(db, monkeypatch, 326)
    registry = DatabaseRegistry(EngineDatabase(db.path),
                                pointer_file=tmp_path / "databases.json")
    monkeypatch.setattr(DatabaseRegistry, "defaults", classmethod(lambda cls, **kw: registry))

    assert cli.main(["init-db"]) == 0

    out = capsys.readouterr().out
    copies = sorted(tmp_path.glob(f"{db.path.stem}.pre-upgrade-*.backup.db"))
    assert len(copies) == 1, out
    count = "SELECT COUNT(*) FROM price_period"
    with contextlib.closing(sqlite3.connect(copies[0])) as copy:
        assert copy.execute("PRAGMA user_version").fetchone()[0] == whole[at - 1].number
        assert copy.execute(count).fetchone()[0] == len(STORED[326])
    with contextlib.closing(sqlite3.connect(db.path)) as live:
        assert live.execute("PRAGMA user_version").fetchone()[0] == whole[-1].number
        assert live.execute(count).fetchone()[0] == len(DERIVED[326])
