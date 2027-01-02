"""Spec: the price history is a timeline of real changes, not a daily copy.

Everything here is derived from the append-only evidence, so the tests check two
different promises: that the derivation is correct, and that it is rebuildable —
because being rebuildable is the only reason these layers are allowed to be
mutable while the evidence beneath them is not.
"""
from __future__ import annotations

import pytest

from scrapex import db as dbmod, pricehistory
from scrapex.ingest import ingest_payloads
from tests.test_ingest import make_entry, make_payload, one_row


@pytest.fixture()
def conn(tmp_path):
    c = dbmod.connect(tmp_path / "harvest.db")
    dbmod.migrate(c)
    try:
        yield c
    finally:
        c.close()


def crawl(conn, *, price="100.00", day="2026-07-01", stock="", brand="Elsewedy"):
    ingest_payloads(conn, make_entry(), [make_payload(
        [one_row(price=price, stock_quantity=stock, brand=brand)],
        scraped_at=f"{day}T10:00:00Z")])


def offer(conn) -> int:
    return conn.execute("SELECT offer_id FROM price_observation LIMIT 1").fetchone()[0]


# ---- the timeline is changes, not confirmations ------------------------------

def test_a_price_that_never_moves_is_one_period_however_often_it_is_crawled(conn):
    for day in ("2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"):
        crawl(conn, price="100.00", day=day)
    pricehistory.rebuild_all(conn)

    periods = pricehistory.timeline(conn, offer(conn))
    assert len(periods) == 1, "four crawls of an unchanged price are one price"
    assert periods[0]["first_detected_at"].startswith("2026-07-01")
    assert periods[0]["last_confirmed_at"].startswith("2026-07-04")
    assert periods[0]["opened_because"] == "first_seen"


def test_each_real_change_opens_exactly_one_period(conn):
    crawl(conn, price="100.00", day="2026-07-01")
    crawl(conn, price="100.00", day="2026-07-02")
    crawl(conn, price="130.00", day="2026-07-03")
    crawl(conn, price="130.00", day="2026-07-04")
    pricehistory.rebuild_all(conn)

    periods = pricehistory.timeline(conn, offer(conn))
    assert [p["price"] for p in periods] == [100.0, 130.0]
    assert periods[0]["closed_at"].startswith("2026-07-03"), "the old period closed"
    assert periods[1]["closed_at"] is None, "the current period stays open"
    assert periods[1]["opened_because"] == "price_change"


def test_a_stock_movement_alone_does_not_open_a_period(conn):
    """The owner wants the latest stock state, never its history."""
    crawl(conn, price="100.00", day="2026-07-01", stock="5")
    crawl(conn, price="100.00", day="2026-07-02", stock="41")
    pricehistory.rebuild_all(conn)
    assert len(pricehistory.timeline(conn, offer(conn))) == 1


def test_a_source_that_starts_publishing_a_manufacturer_is_not_a_price_change(conn):
    """Without the field list this is where every offer in a warehouse would
    appear to change price on the same day. A period follows the price (#1903),
    so the manufacturer joining opens none: the observation that carries it is
    appended, and the period takes its key."""
    crawl(conn, price="100.00", day="2026-07-01", brand="")
    crawl(conn, price="100.00", day="2026-07-02", brand="Lafarge")
    pricehistory.rebuild_all(conn)

    periods = pricehistory.timeline(conn, offer(conn))
    assert [p["opened_because"] for p in periods] == ["first_seen"], \
        "the price itself never moved"
    assert "brand" in periods[0]["price_fields"], "the period took the newest key"
    assert conn.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0] == 2, \
        "the observation that carries the manufacturer is kept"


# ---- current state -----------------------------------------------------------

def test_current_state_holds_the_latest_price_and_availability(conn):
    crawl(conn, price="100.00", day="2026-07-01")
    crawl(conn, price="130.00", day="2026-07-05", stock="9")
    pricehistory.rebuild_all(conn)

    state = conn.execute("SELECT * FROM offer_state WHERE offer_id = ?",
                         (offer(conn),)).fetchone()
    assert state["price"] == 130.0
    assert state["stock_quantity"] == 9.0
    assert state["first_seen_at"].startswith("2026-07-01")
    assert state["last_confirmed_at"].startswith("2026-07-05")


def test_at_most_one_period_is_open_per_offer(conn):
    """Two open periods would mean two current prices. The schema refuses it."""
    for day, price in (("2026-07-01", "100.00"), ("2026-07-02", "110.00"),
                       ("2026-07-03", "120.00")):
        crawl(conn, price=price, day=day)
    pricehistory.rebuild_all(conn)
    assert conn.execute(
        "SELECT COUNT(*) FROM price_period WHERE offer_id = ? AND closed_at IS NULL",
        (offer(conn),)).fetchone()[0] == 1


# ---- rebuildable, which is what makes it safe to be mutable ------------------

def test_rebuilding_twice_produces_the_same_timeline(conn):
    for day, price in (("2026-07-01", "100.00"), ("2026-07-02", "100.00"),
                       ("2026-07-03", "130.00")):
        crawl(conn, price=price, day=day)

    pricehistory.rebuild_all(conn)
    first = pricehistory.timeline(conn, offer(conn))
    pricehistory.rebuild_all(conn)
    second = pricehistory.timeline(conn, offer(conn))

    strip = lambda rows: [{k: v for k, v in r.items() if k != "price_period_id"}
                          for r in rows]
    assert strip(first) == strip(second)


def test_rebuilding_never_touches_the_evidence(conn):
    for day in ("2026-07-01", "2026-07-02"):
        crawl(conn, price="100.00", day=day)
    before = conn.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0]
    pricehistory.rebuild_all(conn)
    assert conn.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0] == before


def test_an_offer_with_no_observations_has_no_state(conn):
    crawl(conn)
    conn.execute("DELETE FROM offer_state")
    assert pricehistory.rebuild_offer(conn, 999) == 0


# ---- exact-date lookup -------------------------------------------------------

def test_a_confirmed_date_returns_the_period_that_covered_it(conn):
    crawl(conn, price="100.00", day="2026-07-01")
    crawl(conn, price="100.00", day="2026-07-10")
    pricehistory.rebuild_all(conn)

    answer = pricehistory.price_on(conn, offer(conn), "2026-07-05")
    assert answer["status"] == "confirmed" and answer["price"] == 100.0


def test_an_unconfirmed_date_says_so_instead_of_assuming_the_price_held(conn):
    """The spec is explicit: do not assume the previous price remained valid."""
    crawl(conn, price="100.00", day="2026-07-01")
    pricehistory.rebuild_all(conn)

    answer = pricehistory.price_on(conn, offer(conn), "2026-09-01")
    assert answer["status"] == "last_known"
    assert answer["price"] == 100.0, "the last known price is still useful"
    assert "No reliable observation" in answer["detail"]
    assert answer["observed_at"].startswith("2026-07-01"), \
        "the answer must carry the date it was actually observed"


def test_a_date_before_tracking_began_reports_the_first_tracking_date(conn):
    crawl(conn, price="100.00", day="2026-07-01")
    pricehistory.rebuild_all(conn)

    answer = pricehistory.price_on(conn, offer(conn), "2020-01-01")
    assert answer["status"] == "before_tracking"
    assert "2026-07-01" in answer["detail"]
    assert answer["price"] is None, "inventing a price here would be a lie"


def test_an_offer_with_no_history_says_nothing_was_ever_recorded(conn):
    crawl(conn)
    pricehistory.rebuild_all(conn)
    answer = pricehistory.price_on(conn, 999, "2026-07-01")
    assert answer["status"] == "no_history" and answer["price"] is None


# ---- warehouses written before any of this existed ---------------------------

def test_a_warehouse_of_daily_duplicates_collapses_into_its_real_changes(conn):
    """The migration path, simulated honestly.

    Rows written before the price key carry no hash, so the number itself is the
    only comparable thing they have. They cannot be produced by UPDATE-ing real
    rows — the append-only triggers refuse, which is the point — so they are
    INSERTed as a pre-0015 warehouse would have written them.
    """
    crawl(conn, price="100.00", day="2026-07-01")
    offer_id = offer(conn)
    run_id = conn.execute("SELECT run_id FROM price_observation").fetchone()[0]
    conn.execute("DELETE FROM price_period")

    legacy = [("2026-07-01", 100.0), ("2026-07-02", 100.0),
              ("2026-07-03", 100.0), ("2026-07-04", 150.0)]
    for day, price in legacy[1:]:
        conn.execute(
            "INSERT INTO price_observation (offer_id, observed_at, business_date, "
            " price, currency, tax_included, availability, run_id, "
            " record_hash, price_hash, price_fields) "
            "VALUES (?,?,?,?,?,?,?,?,?,NULL,NULL)",
            (offer_id, f"{day}T10:00:00Z", day, price, "EGP", 1, "in_stock",
             run_id, f"legacy-{day}"))
    conn.commit()

    pricehistory.rebuild_all(conn)
    periods = pricehistory.timeline(conn, offer_id)
    assert [p["price"] for p in periods] == [100.0, 150.0], \
        "four daily rows are two prices"


# ---- only a completed run may claim it confirmed anything --------------------

def test_a_failed_run_does_not_advance_the_confirmation(conn):
    """The spec is explicit: a failed, partial or cancelled run must not advance
    last_confirmed_at. Not finishing proves nothing about what is still true."""
    from scrapex.payload import PAYLOAD_VERSION, FunnelPayload
    from scrapex.rowspec import PRODUCT_PRICES
    from scrapex.vocab import ExtractKind

    crawl(conn, price="100.00", day="2026-07-01")
    before = conn.execute("SELECT last_confirmed_at FROM offer_state").fetchone()[0]

    # A payload whose every row is unusable: the run reports FAILED.
    broken = FunnelPayload(
        payload_version=PAYLOAD_VERSION, source_key="ELSEWEDYSHOP",
        kind=ExtractKind.PRODUCT_PRICES, client="cli",
        scraped_at="2026-07-09T10:00:00Z",
        source_url="https://elsewedyshop.com/products.json",
        header=list(PRODUCT_PRICES.columns),
        # Positioned by NAME against the spec, so widening the contract cannot
        # turn this into a ragged-row failure instead of the missing-price
        # failure it is actually testing.
        rows=[[{"external_product_id": "1001", "external_variant_id": "5001",
                "external_sku": "SKU1", "product_name": "LED",
                "brand": "Elsewedy", "brand_ar": "", "country_code_alpha2": "EG", "currency": "EGP",
                "tax_included": "1", "availability": "in_stock",
                }.get(col, "") for col in PRODUCT_PRICES.columns]])
    result = ingest_payloads(conn, make_entry(), [broken])

    assert result.status.value != "success", "the fixture must actually fail"
    after = conn.execute("SELECT last_confirmed_at FROM offer_state").fetchone()[0]
    assert after == before, "a run that did not complete confirmed nothing"


def test_a_successful_run_advances_the_confirmation_without_appending(conn):
    crawl(conn, price="100.00", day="2026-07-01")
    crawl(conn, price="100.00", day="2026-07-08")

    assert conn.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0] == 1
    assert conn.execute(
        "SELECT last_confirmed_at FROM offer_state").fetchone()[0] == "2026-07-08T10:00:00Z"
    assert conn.execute(
        "SELECT last_confirmed_at FROM price_period WHERE closed_at IS NULL"
    ).fetchone()[0] == "2026-07-08T10:00:00Z"


def test_a_rebuild_does_not_roll_a_confirmation_back_to_the_last_price_move(conn):
    """The bug this prevents: rebuild derives the timeline from observations, and
    a confirmation leaves no observation. A naive rebuild silently rewound every
    offer to the last time its price actually changed."""
    crawl(conn, price="100.00", day="2026-07-01")
    crawl(conn, price="100.00", day="2026-07-20")
    pricehistory.rebuild_all(conn)
    assert conn.execute(
        "SELECT last_confirmed_at FROM offer_state").fetchone()[0] == "2026-07-20T10:00:00Z"


# ---- the read surface (slice D) ----------------------------------------------

def test_the_api_serves_the_change_only_timeline(conn, tmp_path):
    import shutil

    import pytest as _pytest
    _pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from scrapex.config import MANIFEST_FILE
    from scrapex.webui.app import create_app

    for day, price in (("2026-07-01", "100.00"), ("2026-07-02", "100.00"),
                       ("2026-07-03", "130.00")):
        crawl(conn, price=price, day=day)
    offer_id = offer(conn)
    conn.commit()

    manifest = tmp_path / "sources.yaml"
    shutil.copy(MANIFEST_FILE, manifest)
    client = TestClient(create_app(tmp_path / "harvest.db", manifest_path=manifest))

    periods = client.get("/api/prices/timeline",
                         params={"offer_id": offer_id}).json()["periods"]
    assert [p["price"] for p in periods] == [100.0, 130.0], \
        "three crawls of two prices are two history rows, not three"

    unconfirmed = client.get("/api/prices/on",
                             params={"offer_id": offer_id, "date": "2027-01-01"}).json()
    assert unconfirmed["status"] == "last_known"
    assert "No reliable observation" in unconfirmed["detail"]


def test_browse_reports_when_a_price_was_last_confirmed_not_only_when_it_moved(conn):
    """A price confirmed yesterday must not read as months old just because that
    is when it last changed."""
    from scrapex.reports import browse_observations

    crawl(conn, price="100.00", day="2026-07-01")
    crawl(conn, price="100.00", day="2026-07-20")
    row = browse_observations(conn, "ELSEWEDYSHOP").rows[0]
    assert row["price_changed_on"] == "2026-07-01", "the price last moved then"
    assert row["last_confirmed_on"] == "2026-07-20", "...and was still true then"


def test_a_currency_flip_opens_a_period_named_for_what_happened(conn):
    """A period is one price in one currency (#1903), so the flip correctly opens a
    new period — but 'price_change' as its reason would tell the owner 20.50 EGP
    after 0.40 USD was a price move. The amounts are incomparable; the reason
    says so."""
    ingest_payloads(conn, make_entry(), [make_payload(
        [one_row(price="0.40", currency="USD")],
        scraped_at="2026-07-01T10:00:00Z")])
    ingest_payloads(conn, make_entry(), [make_payload(
        [one_row(price="20.50", currency="EGP")],
        scraped_at="2026-07-08T10:00:00Z")])
    pricehistory.rebuild_all(conn)

    periods = pricehistory.timeline(conn, offer(conn))
    assert [p["currency"] for p in periods] == ["USD", "EGP"]
    assert periods[1]["opened_because"] == "currency_change", \
        "a currency flip was filed as a price move"


def test_at_most_one_open_period_per_offer_is_enforced_again(conn):
    """Before the squash, migration 0030's rebuild silently dropped 0016's UNIQUE
    partial index and 0031 restored the backstop. A double-open is a loud
    IntegrityError, never two concurrent current prices (adversarial review,
    reproduced by execution)."""
    import sqlite3

    crawl(conn, price="100.00", day="2026-07-01")
    pricehistory.rebuild_all(conn)

    names = {r[1] for r in conn.execute("PRAGMA index_list('price_period')")}
    assert "ux_price_period_open" in names

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO price_period (offer_id, price_hash, first_detected_at, "
            "last_confirmed_at) VALUES (?, 'x', 't', 't')", (offer(conn),))


def test_a_closed_period_keeps_the_days_it_was_confirmed_true(conn):
    """The quiet days before a price moved are evidence, and they survive it.

    An unchanged price appends no observation — that is the design — so the ONLY
    record that 100.00 was still the price on the 4th is the confirmation
    written onto the open period. rebuild_offer derives the timeline from
    observations and deletes the periods first, so that record has to be
    carried across the rebuild or it is gone.

    It used to be carried for the OPEN period alone. The moment a period closed,
    its last_confirmed_at reverted to the last observation that continued it, so
    every genuine price change destroyed the proof that the old price had held
    through the days before it — unrecoverable, because there is no observation
    to re-derive it from.
    """
    for day in ("2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"):
        crawl(conn, price="100.00", day=day)
    crawl(conn, price="250.00", day="2026-07-10")     # a real move, closing the first
    pricehistory.rebuild_all(conn)

    periods = pricehistory.timeline(conn, offer(conn))
    assert len(periods) == 2
    closed, open_ = periods[0], periods[1]
    assert closed["closed_at"].startswith("2026-07-10")
    assert closed["last_confirmed_at"].startswith("2026-07-04"), (
        "the closed period must still say the 100.00 price was true on the 4th")
    assert open_["last_confirmed_at"].startswith("2026-07-10")


def test_rebuilding_again_never_walks_a_confirmation_backwards(conn):
    """Idempotence has to hold for the preserved value too, not just the shape.

    A rebuild reads the confirmations off the rows it is about to delete, so a
    rebuild of a rebuild must land on the same answer. If it did not, every
    derive would erode the history a little further and the damage would be
    invisible until someone compared two runs.
    """
    for day in ("2026-07-01", "2026-07-02", "2026-07-03"):
        crawl(conn, price="100.00", day=day)
    crawl(conn, price="250.00", day="2026-07-09")
    pricehistory.rebuild_all(conn)
    first = [(p["first_detected_at"], p["last_confirmed_at"], p["closed_at"])
             for p in pricehistory.timeline(conn, offer(conn))]

    pricehistory.rebuild_all(conn)
    pricehistory.rebuild_all(conn)
    again = [(p["first_detected_at"], p["last_confirmed_at"], p["closed_at"])
             for p in pricehistory.timeline(conn, offer(conn))]

    assert again == first
    assert first[0][1].startswith("2026-07-03")


def test_a_key_version_bump_fakes_no_price_change_and_opens_no_period(conn, monkeypatch):
    """The promise pricekey's docstring made and did not keep until 0048.

    PRICE_KEY_VERSION exists so the MEANING of a hashed field can change. The
    version was hashed into the digest and recorded nowhere, so after a bump the
    field set matched, the currency matched, and _same_price fell through to
    "price_change" — for every offer in the warehouse, on the next crawl. A
    period now follows the price alone (#1903), so a bump opens none, and the
    period takes the new key, so the crawl after the bump appends nothing.
    """
    from scrapex import pricekey

    crawl(conn, price="100.00", day="2026-07-01")
    monkeypatch.setattr(pricekey, "PRICE_KEY_VERSION", pricekey.PRICE_KEY_VERSION + 1)
    crawl(conn, price="100.00", day="2026-07-02")     # SAME price, new key meaning
    crawl(conn, price="100.00", day="2026-07-03")
    pricehistory.rebuild_all(conn)

    periods = pricehistory.timeline(conn, offer(conn))
    assert [p["opened_because"] for p in periods] == ["first_seen"], \
        "the owner must not be told a price moved when only our key did"
    assert periods[0]["price_fields"].startswith(f"v{pricekey.PRICE_KEY_VERSION},")
    assert periods[0]["last_confirmed_at"].startswith("2026-07-03")
    assert conn.execute("SELECT COUNT(*) FROM price_observation").fetchone()[0] == 2, \
        "the bump appends once, and the crawl after it matches the period's new key"


def test_the_key_version_never_leaks_into_the_field_set_it_sits_beside():
    """The stored field list starts with "v<N>". Read as a field, it would make
    every key written before a bump incomparable with every key after it."""
    from scrapex import pricekey

    assert "v3" not in pricekey.parse_fields("v3,effective,currency")
    assert pricekey.parse_fields("v3,effective,currency") == ("effective", "currency")
