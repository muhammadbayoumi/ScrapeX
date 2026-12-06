"""«Price changed on» is the day the price last MOVED (#1903).

Ingest writes a new observation whenever anything in the record changes: a stock
count, the availability, a unit or a brand joining the price key. The column read
the newest observation's own day, so on his warehouse it moved on 1,175 offers
though no price did. His ruling of 2026-12-05 picked option A: the column reads
the date of the newest observation whose price differs from the one before it.
Every observation of the offer counts, the source's own dated figures as well as
what we saw, those dated after the price the row shows included (his answer of
2026-12-06, on #2145).

Every test goes through the real ingest on the real schema, and reads every
surface that prints the date: the Data table, the browse page with its filter and
sort, and the export the Sheet is written from.
"""
from __future__ import annotations

import pytest

from scrapex import db as dbmod, reports
from scrapex.ingest import ingest_payloads
from tests.test_ingest import make_entry, make_payload, one_row
from tests.test_ingest_reported import ANCHOR_1M, ANCHOR_1Y, CURRENT, _entry, _payload

SOURCE = "ELSEWEDYSHOP"


@pytest.fixture()
def conn(tmp_path):
    c = dbmod.connect(tmp_path / "harvest.db")
    dbmod.migrate(c)
    try:
        yield c
    finally:
        c.close()


def crawl(conn, day, *, at="10:00:00", **row):
    ingest_payloads(conn, make_entry(), [make_payload([one_row(**row)], scraped_at=f"{day}T{at}Z")])


def priced(amount: str, **row) -> dict:
    """A row whose struck-through price is its own, so only `price` says what it costs."""
    return {"price": amount, "price_before": amount, **row}


def observations(conn) -> list[tuple]:
    return [tuple(r) for r in conn.execute(
        "SELECT business_date, price, currency, price_hash, stock_quantity, provenance "
        "FROM price_observation ORDER BY business_date, price_observation_id")]


def dates(conn, source: str = SOURCE) -> dict[str, str]:
    """Each surface's «Price changed on» for the source's one row."""
    table = reports.table_payload(conn, source)["rows"]
    browse = reports.browse_observations(conn, source).rows
    header, exported = reports.export_source_table(conn, source)
    assert len(table) == len(browse) == len(exported) == 1, (len(table), len(browse), len(exported))
    return {"table": table[0]["price_changed_on"], "browse": browse[0]["price_changed_on"],
            "export": exported[0][header.index("price_changed_on")]}


def on_every_surface(day: str) -> dict[str, str]:
    return {"table": day, "browse": day, "export": day}


# ---- the two causes the issue measured: a new observation at the same price -----

def test_a_stock_count_that_moves_does_not_move_the_date(conn):
    crawl(conn, "2026-07-01", stock_quantity="5")
    crawl(conn, "2026-07-02", stock_quantity="41")
    seen = observations(conn)
    assert [(o[0], o[1], o[4]) for o in seen] == [("2026-07-01", 1200.0, 5.0),
                                                ("2026-07-02", 1200.0, 41.0)], \
        "the stock count wrote a second observation at the same price"

    assert dates(conn) == on_every_surface("2026-07-01")


def test_a_brand_joining_the_price_key_does_not_move_the_date(conn):
    crawl(conn, "2026-07-01", brand="")
    crawl(conn, "2026-07-02", brand="Lafarge")
    first, second = observations(conn)
    assert first[1] == second[1] and first[3] != second[3], \
        "the brand changed the price key and wrote an observation at the same price"

    assert dates(conn) == on_every_surface("2026-07-01")


def test_a_unit_joining_the_price_key_does_not_move_the_date(conn):
    """The cause the issue was opened for: MADAR learning «per tonne» (#1848)."""
    crawl(conn, "2026-07-01")
    crawl(conn, "2026-07-03", unit="kg", basis_quantity="1")
    assert conn.execute("SELECT COUNT(*) FROM source_offer").fetchone()[0] == 1, \
        "the unit is learned by the same offer"
    first, second = observations(conn)
    assert first[1] == second[1] and first[3] != second[3], \
        "the unit changed the price key and wrote an observation at the same price"

    assert dates(conn) == on_every_surface("2026-07-01")


# ---- a price that does move -------------------------------------------------------

def test_a_price_that_moves_dates_from_the_day_it_moved(conn):
    crawl(conn, "2026-07-01", **priced("1,200.00"))
    crawl(conn, "2026-07-05", **priced("1,300.00"))
    crawl(conn, "2026-07-09", **priced("1,300.00", stock_quantity="9"))
    assert len(observations(conn)) == 3

    assert dates(conn) == on_every_surface("2026-07-05")


def test_a_price_that_moves_back_dates_from_its_return_not_from_its_first_day(conn):
    """1,200 is the price the row shows, and it was first seen on 07-01. It moved
    away and came back, so the price last moved on 07-09."""
    crawl(conn, "2026-07-01", **priced("1,200.00"))
    crawl(conn, "2026-07-05", **priced("1,300.00"))
    crawl(conn, "2026-07-09", **priced("1,200.00"))
    crawl(conn, "2026-07-12", **priced("1,200.00", stock_quantity="3"))

    assert dates(conn) == on_every_surface("2026-07-09")


def test_a_move_and_a_return_on_one_day_date_from_that_day(conn):
    """Two observations share 07-05. Only their order says which came last, and
    a comparison by day alone would skip the return and read 07-07."""
    crawl(conn, "2026-07-01", **priced("1,200.00"))
    crawl(conn, "2026-07-05", at="09:00:00", **priced("1,300.00"))
    crawl(conn, "2026-07-05", at="15:00:00", **priced("1,200.00"))
    crawl(conn, "2026-07-07", **priced("1,200.00", stock_quantity="3"))
    assert [o[0] for o in observations(conn)] == ["2026-07-01", "2026-07-05", "2026-07-05",
                                                  "2026-07-07"]

    assert dates(conn) == on_every_surface("2026-07-05")


def test_a_price_that_moved_twice_dates_from_its_last_move_not_its_first(conn):
    """1,200, then 1,300, then the 1,400 the row shows. The newest different
    price is 1,300, so the price last moved on 07-09. Reading the oldest
    different price, 1,200, would date it from 1,300's day, 07-05."""
    crawl(conn, "2026-07-01", **priced("1,200.00"))
    crawl(conn, "2026-07-05", **priced("1,300.00"))
    crawl(conn, "2026-07-09", **priced("1,400.00"))
    crawl(conn, "2026-07-12", **priced("1,400.00", stock_quantity="3"))
    assert [(o[0], o[1]) for o in observations(conn)] == [
        ("2026-07-01", 1200.0), ("2026-07-05", 1300.0), ("2026-07-09", 1400.0),
        ("2026-07-12", 1400.0)]

    assert dates(conn) == on_every_surface("2026-07-09")


def test_two_prices_on_one_day_before_the_price_shown_do_not_date_it(conn):
    """07-05 held two different prices, 1,300 and then 1,400, and the 1,500 the
    row shows followed on 07-09. Both differ from 1,500, and only their order
    says 1,400 came last. Taken in the other order, 1,400 would read as the
    start of the price shown, and the row would read 07-05."""
    crawl(conn, "2026-07-01", **priced("1,200.00"))
    crawl(conn, "2026-07-05", at="09:00:00", **priced("1,300.00"))
    crawl(conn, "2026-07-05", at="15:00:00", **priced("1,400.00"))
    crawl(conn, "2026-07-09", **priced("1,500.00"))
    crawl(conn, "2026-07-12", **priced("1,500.00", stock_quantity="3"))
    assert [(o[0], o[1]) for o in observations(conn)] == [
        ("2026-07-01", 1200.0), ("2026-07-05", 1300.0), ("2026-07-05", 1400.0),
        ("2026-07-09", 1500.0), ("2026-07-12", 1500.0)]

    assert dates(conn) == on_every_surface("2026-07-09")


def test_another_offers_rows_do_not_date_this_one(conn):
    """Offer A moved from 1,200 to 1,300 on 07-05, and offer B was first seen at 1,500
    on 07-03, between A's two prices. Each offer is dated from its own rows only. Read
    across offers, the first row after A's 1,200 would be B's, and A would read B's
    first day, 07-03 (#2145's merge gate)."""
    crawl(conn, "2026-07-01", **priced("1,200.00"))
    crawl(conn, "2026-07-03", **priced("1,500.00", external_product_id="1002",
                                       external_variant_id="5002", external_sku="SKU2"))
    crawl(conn, "2026-07-05", **priced("1,300.00"))

    page = reports.browse_observations(conn, SOURCE, sort="sku")
    assert [(r["sku"], r["price_changed_on"]) for r in page.rows] == [
        ("SKU1", "2026-07-05"), ("SKU2", "2026-07-03")]
    table = {r["sku"]: r["price_changed_on"]
             for r in reports.table_payload(conn, SOURCE)["rows"]}
    header, exported = reports.export_source_table(conn, SOURCE)
    export = {r[header.index("sku")]: r[header.index("price_changed_on")] for r in exported}
    assert table == export == {"SKU1": "2026-07-05", "SKU2": "2026-07-03"}


def test_a_currency_change_at_the_same_number_dates_from_the_change(conn):
    """1,200 EGP is not the 1,200 USD before it. Ingest records the flip as its own
    event, never as a price move (`scrapex/ingest.py`, the currency flip). The
    price the row shows began on the day of the flip."""
    crawl(conn, "2026-07-01", **priced("1,200.00", currency="USD"))
    crawl(conn, "2026-07-04", **priced("1,200.00", currency="EGP"))
    crawl(conn, "2026-07-08", **priced("1,200.00", currency="EGP", stock_quantity="9"))
    assert [(o[0], o[2]) for o in observations(conn)] == [
        ("2026-07-01", "USD"), ("2026-07-04", "EGP"), ("2026-07-08", "EGP")]

    assert dates(conn) == on_every_surface("2026-07-04")


# ---- whose observations count: every one, those after the price the row shows too ----

def test_a_backfilled_price_dates_from_the_claim_that_set_it_not_an_older_claim_of_it(conn):
    """An offer with only the source's dated claims shows the newest one (the face
    rule), and is dated from its claims. 20.50 was claimed for 2024 too, but the
    price went to 15.50 in between, so it last moved on 06-21."""
    older = dict(price="20.50", provenance="reported", as_of_date="2024-06-21")
    ingest_payloads(conn, _entry(), [_payload([older, ANCHOR_1Y, ANCHOR_1M])])
    assert [(o[0], o[1], o[5]) for o in observations(conn)] == [
        ("2024-06-21", 20.5, "reported"), ("2025-07-21", 15.5, "reported"),
        ("2026-06-21", 20.5, "reported")]

    assert dates(conn, "GPP_ENERGY") == on_every_surface("2026-06-21")


def test_an_observed_price_dates_from_the_sources_own_figures_before_it(conn):
    """We saw 20.50 on 07-01. The source's own dated figures say 15.50 a year
    before and 20.50 since 06-21, so the price the row shows began on 06-21, not on
    the day we first crawled it. «Previous price» reads the same history: 15.50,
    the price before that run. The Pink Sheet's October figure is this case."""
    first = _payload([CURRENT, ANCHOR_1M, ANCHOR_1Y]).model_copy(
        update={"scraped_at": "2026-07-01T09:00:00Z"})
    ingest_payloads(conn, _entry(), [first])
    assert [(o[0], o[1], o[5]) for o in observations(conn)] == [
        ("2025-07-21", 15.5, "reported"), ("2026-06-21", 20.5, "reported"),
        ("2026-07-01", 20.5, "observed")]

    assert dates(conn, "GPP_ENERGY") == on_every_surface("2026-06-21")
    row = reports.table_payload(conn, "GPP_ENERGY")["rows"][0]
    assert (float(row["price"]), row["price_previous"]) == (20.5, 15.5), \
        "the row shows the price we saw, and the price before its run"


def test_a_price_that_moved_after_the_face_and_came_back_dates_from_its_return(conn):
    """A later crawl still sees the 20.50 we saw on 07-01, and brings the source's own
    figures: 21.00 for 07-10, then 20.50 again for 07-15. The price the row shows went
    away and came back after we last saw it, so it last moved on 07-15, and «Previous
    price» beside it reads the 21.00 before that return. GPP_ENERGY offers 5059 and
    7472 had this shape on his warehouse. Read only up to the face, they dated from
    the start of the face's own run, here 06-21 (his answer of 2026-12-06, on #2145)."""
    first = _payload([CURRENT, ANCHOR_1M, ANCHOR_1Y]).model_copy(
        update={"scraped_at": "2026-07-01T09:00:00Z"})
    away = dict(price="21.00", provenance="reported", as_of_date="2026-07-10")
    back = dict(price="20.50", provenance="reported", as_of_date="2026-07-15")
    second = _payload([CURRENT, away, back]).model_copy(
        update={"scraped_at": "2026-07-20T09:00:00Z"})
    ingest_payloads(conn, _entry(), [first])
    ingest_payloads(conn, _entry(), [second])
    assert [(o[0], o[1], o[5]) for o in observations(conn)] == [
        ("2025-07-21", 15.5, "reported"), ("2026-06-21", 20.5, "reported"),
        ("2026-07-01", 20.5, "observed"), ("2026-07-10", 21.0, "reported"),
        ("2026-07-15", 20.5, "reported")], "the source's figures run on past the face"
    row = reports.table_payload(conn, "GPP_ENERGY")["rows"][0]
    assert (float(row["price"]), row["price_previous"]) == (20.5, 21.0), \
        "the row shows the 20.50 we saw, and the price before its return"

    assert dates(conn, "GPP_ENERGY") == on_every_surface("2026-07-15")


def test_a_later_claim_with_nothing_after_it_does_not_date_the_price_shown(conn):
    """A later crawl still sees 20.50 and brings the source's own claim of 21.00
    for 07-15, with nothing after it. The row still shows the 20.50 we saw on 07-01,
    and the 21.00 contradicts it rather than dating it, so the row keeps the start
    of its own run: 06-21. Read with no fallback, nothing would follow the 21.00,
    and the row would read the offer's first day, 2025-07-21."""
    first = _payload([CURRENT, ANCHOR_1M, ANCHOR_1Y]).model_copy(
        update={"scraped_at": "2026-07-01T09:00:00Z"})
    later = dict(price="21.00", provenance="reported", as_of_date="2026-07-15")
    second = _payload([CURRENT, later]).model_copy(
        update={"scraped_at": "2026-07-20T09:00:00Z"})
    ingest_payloads(conn, _entry(), [first])
    ingest_payloads(conn, _entry(), [second])
    assert [(o[0], o[1], o[5]) for o in observations(conn)] == [
        ("2025-07-21", 15.5, "reported"), ("2026-06-21", 20.5, "reported"),
        ("2026-07-01", 20.5, "observed"), ("2026-07-15", 21.0, "reported")], \
        "the claim is stored, dated after the price the row shows"
    assert float(reports.table_payload(conn, "GPP_ENERGY")["rows"][0]["price"]) == 20.5

    assert dates(conn, "GPP_ENERGY") == on_every_surface("2026-06-21")


# ---- the browse page filters and sorts by the same date ------------------------------

def test_the_filter_and_the_sort_read_the_date_the_row_prints(conn):
    """Offer A's price has stood since 07-01; a stock count wrote it again on 07-09.
    Offer B's price was first seen on 07-05. By the face's own day A sorts after B
    and no row is before 07-03; by the day the price moved, A comes first."""
    crawl(conn, "2026-07-01", **priced("1,200.00"))
    crawl(conn, "2026-07-09", **priced("1,200.00", stock_quantity="4"))
    crawl(conn, "2026-07-05", **priced("1,500.00", external_product_id="1002",
                                       external_variant_id="5002", external_sku="SKU2"))

    by_date = reports.browse_observations(conn, SOURCE, sort="price_changed_on")
    assert [(r["sku"], r["price_changed_on"]) for r in by_date.rows] == [
        ("SKU1", "2026-07-01"), ("SKU2", "2026-07-05")]
    newest_first = reports.browse_observations(conn, SOURCE, sort="price_changed_on",
                                               direction="desc")
    assert [r["sku"] for r in newest_first.rows] == ["SKU2", "SKU1"]

    before = reports.browse_observations(
        conn, SOURCE, column_filters={"price_changed_on": ("before", "2026-07-03")})
    assert (before.total, [r["sku"] for r in before.rows]) == (1, ["SKU1"])
    on_the_day = reports.browse_observations(
        conn, SOURCE, column_filters={"price_changed_on": ("is", "2026-07-01")})
    assert [r["sku"] for r in on_the_day.rows] == ["SKU1"]
    after = reports.browse_observations(
        conn, SOURCE, column_filters={"price_changed_on": ("after", "2026-07-05")})
    assert (after.total, after.rows) == (0, []), "07-09 is when stock moved, not the price"


def test_the_schema_says_the_date_is_computed_from_the_observations():
    """The schema page names where a column comes from. The date is no longer one
    stored field, so it must not name one."""
    origin = reports.column_origin("price_changed_on")
    assert origin.startswith("computed: price_observation"), origin
    assert origin != "price_observation.business_date"
