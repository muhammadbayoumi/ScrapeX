"""Reported rows: the source's dated claims, kept apart from what WE watched.

A reported row says "the publisher states this price held on that date". It is
real data worth keeping — ten years of it, in GPP's case — and it is not an
observation of ours. Everything here proves the separation holds end to end:
the date it lands under, the change stream it must never enter, the derived
timeline it must never rewrite, and the absence bookkeeping it must not touch.

The bug this file exists to prevent: before the pass-through, the ingest
adapter dropped provenance and as_of_date, so every history anchor landed as a
TODAY observation — three "months ago" prices stamped with the crawl date,
colliding with the current price, confirming or contradicting it at random.
"""
from __future__ import annotations

import sqlite3

import pytest

from scrapex import db as dbmod
from scrapex import pricehistory
from scrapex.config import ExtractSpec, SourceEntry
from scrapex.connectors.base import ScrapedTable
from scrapex.ingest import (
    _canon_amount,
    _commodity_to_product_row,
    _observation_values,
    ingest_payloads,
)
from scrapex.normalize import parse_money, record_hash
from scrapex.rowspec import COMMODITY_PRICE, RowBuilder
from scrapex.vocab import ExtractKind, ExtractScope


def _entry() -> SourceEntry:
    return SourceEntry.model_validate(dict(
        source_key="GPP_ENERGY", source_name="أسعار الطاقة العالمية",
        base_url="https://www.globalpetrolprices.com", family="static-html-table",
        cadence="weekly", authority="aggregator", currency="USD",
        extract=[ExtractSpec(kind=ExtractKind.COMMODITY_PRICE,
                             scope=ExtractScope.LATEST_ONLY,
                             materials=["DIESEL"], regions=["*"])],
    ))


def _payload(rows_kv: list[dict]):
    builder = RowBuilder(COMMODITY_PRICE)
    rows = []
    for kv in rows_kv:
        base = dict(material_key="DIESEL", country_code_alpha2="EG", currency="EGP",
                    unit="liter", tax_included="1", price_basis="original")
        base.update(kv)
        rows.append(builder.row(**base))
    table = ScrapedTable("GPP_ENERGY", ExtractKind.COMMODITY_PRICE,
                         "https://www.globalpetrolprices.com",
                         builder.header, rows)
    return table.to_payload()


@pytest.fixture()
def conn():
    c: sqlite3.Connection = dbmod.connect(":memory:")
    dbmod.migrate(c)
    yield c
    c.close()


def _observations(conn):
    return conn.execute(
        "SELECT business_date, price, provenance FROM price_observation "
        "ORDER BY price_observation_id").fetchall()


def _changes(conn):
    return conn.execute(
        "SELECT change_type, previous_value, new_value FROM change_event "
        "WHERE field_key = 'price'").fetchall()


CURRENT = dict(price="20.50")
ANCHOR_1M = dict(price="20.50", provenance="reported", as_of_date="2026-06-21")
ANCHOR_1Y = dict(price="15.50", provenance="reported", as_of_date="2025-07-21")


def test_a_reported_row_lands_under_the_date_the_source_names(conn):
    ingest_payloads(conn, _entry(), [_payload([CURRENT, ANCHOR_1M, ANCHOR_1Y])])

    rows = _observations(conn)
    assert [(r["provenance"], r["business_date"]) for r in rows] == [
        ("observed", rows[0]["business_date"]),   # ours, dated by the crawl
        # Older claims are written first (#2066): the page lists a year ago last.
        ("reported", "2025-07-21"),
        ("reported", "2026-06-21"),
    ]
    # And the crawl date is NOT the anchor's date — the whole point.
    assert rows[0]["business_date"] not in ("2026-06-21", "2025-07-21")


def test_a_backfilled_anchor_never_fires_a_change_event(conn):
    """15.50-a-year-ago arriving after today's 20.50 is history, not a crash.
    Before the split it produced a 'price_decrease' dated this morning."""
    ingest_payloads(conn, _entry(), [_payload([CURRENT, ANCHOR_1Y])])

    assert _changes(conn) == []


def test_next_weeks_price_is_compared_to_our_last_observation_not_the_anchor(conn):
    """The previous-read orders by insertion; the freshest row after week 1 is
    the year-ago anchor at 15.50. Comparing 21.00 against IT would report a
    +35% jump when the real move is 20.50 -> 21.00."""
    ingest_payloads(conn, _entry(), [_payload([CURRENT, ANCHOR_1Y])])
    ingest_payloads(conn, _entry(), [_payload([dict(price="21.00")])])

    moves = _changes(conn)
    assert len(moves) == 1
    # change_event stores values as text; the numbers are what matters.
    assert (float(moves[0]["previous_value"]), float(moves[0]["new_value"])) == (20.5, 21.0)


def test_reported_rows_do_not_open_or_close_derived_periods(conn):
    """The derived timeline records what ScrapeX watched (owner rule: real
    changes only). A publisher's anchors must not write it."""
    ingest_payloads(conn, _entry(), [_payload([CURRENT, ANCHOR_1M, ANCHOR_1Y])])
    offer_id = conn.execute("SELECT offer_id FROM source_offer").fetchone()[0]
    pricehistory.rebuild_offer(conn, offer_id)

    periods = conn.execute(
        "SELECT COUNT(*) FROM price_period WHERE offer_id = ?", (offer_id,)).fetchone()[0]
    assert periods == 1, "anchors opened periods — publisher dating wrote our history"


def test_a_reported_row_without_a_date_is_rejected_not_guessed(conn):
    result = ingest_payloads(conn, _entry(), [_payload([
        dict(price="19.00", provenance="reported"),   # no as_of_date
    ])])

    assert result.rejected_out_of_scope == 1
    assert _observations(conn) == []


def test_recrawling_the_same_anchor_is_idempotent(conn):
    """Week 2 re-reads the same country page; the same (date, price) anchor must
    not duplicate. The dedupe key includes business_date, so it cannot."""
    ingest_payloads(conn, _entry(), [_payload([CURRENT, ANCHOR_1M])])
    result = ingest_payloads(conn, _entry(), [_payload([CURRENT, ANCHOR_1M])])

    rows = _observations(conn)
    assert len([r for r in rows if r["provenance"] == "reported"]) == 1
    assert result.duplicates >= 1


def test_a_month_a_later_edition_restates_at_an_old_value_is_a_new_row(conn):
    """#1993: A, then B, then A again. Without the edition the third row was the first
    one's duplicate, and every reader, which takes a month's newest row, kept showing B."""
    month = dict(provenance="reported", as_of_date="2026-07-01")
    for price, edition in (("20.50", "2026M09"), ("21.00", "2026M10"), ("20.50", "2026M11")):
        ingest_payloads(conn, _entry(), [_payload([dict(month, price=price, edition=edition)])])
    assert [r["price"] for r in _observations(conn)] == [20.5, 21.0, 20.5]


def test_one_edition_read_twice_is_still_one_row(conn):
    row = dict(price="20.50", provenance="reported", as_of_date="2026-07-01",
               edition="2026M09")
    ingest_payloads(conn, _entry(), [_payload([row])])
    result = ingest_payloads(conn, _entry(), [_payload([row])])
    assert len(_observations(conn)) == 1
    assert result.duplicates == 1


DIESEL = dict(material_key="DIESEL", country_code_alpha2="EG", currency="EGP", price="20.50",
              tax_included="1")
AT = "2026-11-04T09:00:00Z"


def _hash(**row) -> str:
    return _observation_values(_commodity_to_product_row(dict(DIESEL, **row)), AT)["record_hash"]


def test_a_row_with_no_edition_hashes_exactly_as_before():
    """Every source but the Pink Sheet leaves it blank, so no stored row re-hashes."""
    before = record_hash({"effective": _canon_amount(parse_money("20.50")), "regular": "",
                          "sale": "", "currency": "EGP", "vat": 1, "availability": "unknown",
                          "stock": ""})
    assert _hash(provenance="reported", as_of_date="2026-07-01") == before
    assert _hash() == before


def test_an_observed_row_never_takes_an_edition_into_its_hash():
    """The publisher's dating does not drive our own observations' identity; only a
    reported row's month is restated by an edition."""
    assert _hash(edition="2026M09") == _hash()
    reported = dict(provenance="reported", as_of_date="2026-07-01")
    assert _hash(edition="2026M09", **reported) != _hash(**reported)
    assert _hash(edition="2026M09", **reported) != _hash(edition="2026M10", **reported)


def _reported(conn):
    return [(r["business_date"], r["price"]) for r in _observations(conn)
            if r["provenance"] == "reported"]


def test_the_same_price_at_a_later_date_is_not_written_again(conn):
    """His rule (2026-11-30, #2066): a price is written once, when it changes. 20.50
    a month ago and 20.50 again later say one thing: the price held from the first
    date on. This test used to pin the opposite, two rows, and every crawl re-dating
    the page's past figures is how Egypt diesel came to hold 40 rows of 20.50."""
    result = ingest_payloads(conn, _entry(), [_payload([
        ANCHOR_1M, dict(price="20.50", provenance="reported", as_of_date="2026-07-13"),
    ])])

    assert _reported(conn) == [("2026-06-21", 20.5)]
    assert result.duplicates == 1, "a skipped repeat must still be counted"


def test_a_weekly_last_update_at_an_unchanged_price_writes_nothing(conn):
    """GPP stamps every page each Monday. Week 2 states the same 20.50 under a new
    date: under his rule nothing is written, and the current price is confirmed."""
    # Mondays far from the day the suite runs: a claim dated today would collide with
    # today's own observation on the dedupe key and prove nothing about the rule.
    ingest_payloads(conn, _entry(), [_payload([
        CURRENT, dict(price="20.50", provenance="reported", as_of_date="2026-06-01")])])
    week2 = ingest_payloads(conn, _entry(), [_payload([
        CURRENT, dict(price="20.50", provenance="reported", as_of_date="2026-06-08")])])

    assert _reported(conn) == [("2026-06-01", 20.5)]
    assert week2.observations == 0
    assert (week2.duplicates, week2.confirmed) == (1, 1)


def test_a_changed_price_at_a_later_date_is_written(conn):
    ingest_payloads(conn, _entry(), [_payload([
        ANCHOR_1M, dict(price="21.00", provenance="reported", as_of_date="2026-07-13"),
    ])])

    assert _reported(conn) == [("2026-06-21", 20.5), ("2026-07-13", 21.0)]


def test_a_claim_older_than_anything_stored_is_written(conn):
    """Nothing is in force before the first row, so an older claim at the same price
    is the earlier start of that price, not a repeat."""
    ingest_payloads(conn, _entry(), [_payload([ANCHOR_1M])])
    ingest_payloads(conn, _entry(), [_payload([
        dict(price="20.50", provenance="reported", as_of_date="2025-07-21")])])

    assert sorted(_reported(conn)) == [("2025-07-21", 20.5), ("2026-06-21", 20.5)]


def test_the_same_number_in_another_currency_is_a_change(conn):
    """The currency is part of the price key, so 20.50 EGP then 20.50 USD is never
    'the same price' (the currency-flip guard)."""
    ingest_payloads(conn, _entry(), [_payload([
        ANCHOR_1M,
        dict(price="20.50", currency="USD", provenance="reported", as_of_date="2026-07-13"),
    ])])

    assert len(_reported(conn)) == 2


def test_a_new_price_stated_today_and_a_month_ago_lands_once_at_the_older_date(conn):
    """GPP lists a page newest first: "last update" 21.00, then "a month ago" 21.00.
    Written in that order the new price would land twice; older claims go first, so
    it lands once, at the date it already held."""
    ingest_payloads(conn, _entry(), [_payload([
        dict(price="20.50", provenance="reported", as_of_date="2026-03-09")])])
    ingest_payloads(conn, _entry(), [_payload([
        dict(price="21.00", provenance="reported", as_of_date="2026-11-23"),
        dict(price="21.00", provenance="reported", as_of_date="2026-10-30"),
    ])])

    assert _reported(conn) == [("2026-03-09", 20.5), ("2026-10-30", 21.0)]


def test_our_own_observation_is_a_price_in_force_too(conn):
    """A claim dated after a day we observed the same price says nothing new."""
    observed = _payload([CURRENT]).model_copy(update={"scraped_at": "2026-06-01T09:00:00Z"})
    ingest_payloads(conn, _entry(), [observed])
    result = ingest_payloads(conn, _entry(), [_payload([
        dict(price="20.50", provenance="reported", as_of_date="2026-06-15")])])

    assert [r["business_date"] for r in _observations(conn)] == ["2026-06-01"]
    assert _reported(conn) == []
    assert result.duplicates == 1


def test_an_edition_row_keeps_its_own_rule(conn):
    """Which edition restated a month is what the Pink Sheet's rows record (his answer
    on #1993), so an edition restating the same value is still its own row. Whether
    editions follow #2066 too is his question, asked on the PR."""
    month = dict(price="20.50", provenance="reported", as_of_date="2026-07-01")
    for edition in ("2026M09", "2026M10"):
        ingest_payloads(conn, _entry(), [_payload([dict(month, edition=edition)])])

    assert _reported(conn) == [("2026-07-01", 20.5), ("2026-07-01", 20.5)]


def test_a_claim_on_a_date_an_edition_already_priced_says_nothing_new(conn):
    """The price in force on a date includes the rows stored ON that date. An edition
    joins the record hash and a plain claim does not, so the dedupe key cannot stop a
    plain claim repeating an edition's price for the same month: only this rule does."""
    month = dict(price="20.50", provenance="reported", as_of_date="2026-07-01")
    ingest_payloads(conn, _entry(), [_payload([dict(month, edition="2026M09")])])
    result = ingest_payloads(conn, _entry(), [_payload([month])])

    assert _reported(conn) == [("2026-07-01", 20.5)]
    assert result.duplicates == 1


def test_on_one_date_the_row_written_last_is_the_price_in_force(conn):
    """A source that corrects a date it already stated leaves both rows on that date,
    and the correction, written last, is the price that holds after it: the reading
    #1993 gave a revised month."""
    for price in ("20.50", "21.00"):
        ingest_payloads(conn, _entry(), [_payload([
            dict(price=price, provenance="reported", as_of_date="2026-06-01")])])
    result = ingest_payloads(conn, _entry(), [_payload([
        dict(price="21.00", provenance="reported", as_of_date="2026-06-08")])])

    assert _reported(conn) == [("2026-06-01", 20.5), ("2026-06-01", 21.0)]
    assert result.duplicates == 1


def test_an_anchor_alone_does_not_mark_the_offer_as_seen(conn):
    """`seen` drives absence bookkeeping: it asserts the offer is on the site
    TODAY. A ten-year-old anchor asserts no such thing."""
    result = ingest_payloads(conn, _entry(), [_payload([ANCHOR_1Y])])

    assert result.seen == {}


# ---- the fetch-time pulse (lives here for the shared db fixture) -------------

def test_a_running_jobs_row_gains_a_pulse_during_the_fetch(conn):
    """The job's progress unit is sources, so a 450-page single-source fetch
    sat at '0/1, 0 requests' with a start-time heartbeat for a quarter hour —
    indistinguishable from a hang. The capture layer now hangs a throttled
    per-request hook on the fetcher; this drives it exactly as a fetcher would
    and reads what the panel reads."""
    import json

    from scrapex.capture import _job_progress
    from scrapex.jobs import create_job, job_logs

    job_ref = create_job(conn, ["GPP_ENERGY"])
    job_id = conn.execute("SELECT job_id FROM crawl_job WHERE job_ref=?",
                          (job_ref,)).fetchone()[0]
    tick = _job_progress(conn, job_id, "GPP_ENERGY")

    for count in range(1, 121):
        tick(count, f"https://example.test/page/{count}")

    row = conn.execute("SELECT counters_json, last_heartbeat_at FROM crawl_job "
                       "WHERE job_id=?", (job_id,)).fetchone()
    slot = json.loads(row["counters_json"])["sources"]["GPP_ENERGY"]
    assert slot["requests"] == 120, \
        "the progress figure the panel shows never moved"
    assert slot["state"] == "fetching"
    assert row["last_heartbeat_at"], "no pulse — a watchdog reads this as a hang"
    lines = [entry["message"] for entry in job_logs(conn, job_ref)]
    assert "fetching — 50 requests so far" in lines
    assert "fetching — 100 requests so far" in lines
    # Throttled: two narrations for 120 pages, not 120.
    assert sum("fetching" in line for line in lines) == 2


def test_what_a_connector_could_not_collect_reaches_the_job_log(conn):
    """The run that lost NATURAL_GAS entirely logged three clean lines and read
    as a full success: the connector's warnings were printed by the CLI path
    and dropped by the job path. A loss the log never mentions is a loss the
    owner discovers from the data, months later."""
    from scrapex.capture import CaptureResult
    from scrapex.ingest import IngestResult
    from scrapex.jobs import create_job, job_logs, run_job_once

    def fake_capture(conn_, entry, job_id=None):
        return CaptureResult(
            ingest=IngestResult(source_key=entry.source_key, run_id=1),
            requests_count=5, tables=1, rows=3,
            warnings=["NATURAL_GAS/EG: country page published no local price"])

    class _Manifest:
        def get(self, key): return _entry()

    job_ref = create_job(conn, ["GPP_ENERGY"])
    run_job_once(conn, job_ref, _Manifest(), capture=fake_capture)

    lines = [(entry["level"], entry["message"]) for entry in job_logs(conn, job_ref)]
    assert ("warning", "NATURAL_GAS/EG: country page published no local price") in [
        (lvl.lower(), msg) for lvl, msg in lines], \
        "the connector's warning never reached the job log"


# ---- the current price is what WE saw, not what was last inserted ------------

def test_the_offers_face_is_the_observed_price_not_the_last_inserted_anchor(conn):
    """The defect the owner photographed: one crawl lands today's observed
    20.50 and then the source's backfilled anchors, all stamped with the same
    observed_at. Ordering by observed_at with an id tiebreak crowned the LAST
    INSERT — the year-ago 15.5 anchor — so the Data page showed diesel at 15.5
    EGP dated a year back while the source said 20.5 today."""
    from scrapex.reports import browse_observations, table_payload

    ingest_payloads(conn, _entry(), [_payload([CURRENT, ANCHOR_1M, ANCHOR_1Y])])

    page = browse_observations(conn, "GPP_ENERGY")
    assert len(page.rows) == 1
    assert float(page.rows[0]["price"]) == 20.50
    assert page.rows[0]["price_changed_on"] != "2025-07-21"

    grid = table_payload(conn, "GPP_ENERGY")
    assert float(grid["rows"][0]["price"]) == 20.50
    assert grid["rows"][0]["price_changed_on"] != "2025-07-21"


def test_a_pure_backfill_offer_speaks_with_its_newest_dated_claim(conn):
    """--history can land before any live crawl. An offer with only reported
    rows has no observation to show; the newest-dated claim is then honestly
    the best known price — not the oldest, and not nothing."""
    from scrapex.reports import browse_observations

    ingest_payloads(conn, _entry(), [_payload([ANCHOR_1Y, ANCHOR_1M])])

    page = browse_observations(conn, "GPP_ENERGY")
    assert len(page.rows) == 1
    assert float(page.rows[0]["price"]) == 20.50   # the 1M claim, newest
    assert page.rows[0]["price_changed_on"] == "2026-06-21"


def test_the_official_source_lands_on_the_observation_and_reaches_the_grid(conn):
    """The attribution's whole journey: connector row -> ingest -> the payload
    the Data page grid actually reads. Germany's absent attribution stays
    empty at every step."""
    from scrapex.reports import table_payload

    ingest_payloads(conn, _entry(), [_payload([
        dict(price="20.50",
             official_source_name="Ministry of Petroleum and Mineral Resources",
             official_source_link="https://www.petroleum.gov.eg/ar-eg/Pages/HomePage.aspx"),
    ])])

    stored = conn.execute(
        "SELECT official_source_name, official_source_link FROM price_observation").fetchone()
    assert stored["official_source_name"] == "Ministry of Petroleum and Mineral Resources"

    grid = table_payload(conn, "GPP_ENERGY")
    assert [c["key"] for c in grid["columns"]].count("official_source") == 1
    row = grid["rows"][0]
    assert row["official_source"] == "Ministry of Petroleum and Mineral Resources"
    assert row["official_source_link"].startswith("https://www.petroleum.gov.eg/")


def test_a_source_that_attributes_nothing_gets_no_source_column(conn):
    """Column presence follows the data: a shop with no attributions must not
    grow a column of blanks."""
    from scrapex.reports import table_payload

    ingest_payloads(conn, _entry(), [_payload([CURRENT])])

    grid = table_payload(conn, "GPP_ENERGY")
    assert "official_source" not in [c["key"] for c in grid["columns"]]


# ---- the change feed speaks human, and one offer can tell its story ----------

def test_change_events_are_described_for_humans_not_in_schema_vocabulary(conn):
    """The owner's report: the Changes list printed `source_variant` as a
    field with None on both sides — two such rows per new record, saying
    nothing. A 'new' event means "first seen", and it says so with the
    record's name; a price move carries its percent."""
    from scrapex.changes import recent_changes

    ingest_payloads(conn, _entry(), [_payload([CURRENT])])
    ingest_payloads(conn, _entry(), [_payload([dict(price="22.55")])])

    feed = recent_changes(conn, "GPP_ENERGY")
    by_type = {c["change_type"]: c for c in feed}

    news = [c for c in feed if c["change_type"] == "new"]
    assert news, "no new events at all"
    for event in news:
        assert event["field_label"] in ("record", "variant"), event["field_key"]
        assert event["display_change"] == "first seen"
        assert "source_" not in event["field_label"]
    assert any(c["display_new"] == "DIESEL" for c in news), \
        "a first-seen event never names what was seen"

    move = by_type["price_increase"]
    assert move["field_label"] == "price"
    assert move["display_previous"] == "20.5" and move["display_new"] == "22.55"
    assert move["display_change"] == "+2.05 (+10.0%)"


def test_an_offer_tells_its_own_story_including_its_first_seen_events(conn):
    """changes_for_offer must include the parent record's 'first seen' events
    even though they carry no offer_id — they were recorded before the offer
    existed, and they are part of its story."""
    from scrapex.changes import changes_for_offer

    ingest_payloads(conn, _entry(), [_payload([CURRENT])])
    ingest_payloads(conn, _entry(), [_payload([dict(price="22.55")])])
    offer_id = conn.execute("SELECT offer_id FROM source_offer").fetchone()[0]

    story = changes_for_offer(conn, offer_id)
    kinds = {c["change_type"] for c in story}
    assert "price_increase" in kinds
    assert "new" in kinds, "the offer's story starts at first seen, which is missing"


def test_price_extremes_first_and_current_are_not_inverted(conn):
    """The owner's screenshot: Egypt diesel First 20.5 -> Current 15.5,
    change -24.4%, while the source itself states +32.3% over the year. Both
    ends were insertion-order picks: 'first' was today's price (inserted
    first) and 'current' was the year-ago anchor (inserted last)."""
    from scrapex.reports import price_extremes

    ingest_payloads(conn, _entry(), [_payload([CURRENT, ANCHOR_1M, ANCHOR_1Y])])

    row = price_extremes(conn, "GPP_ENERGY")[0]
    assert row["first_price"] == 15.5, "First is not the earliest KNOWN price"
    assert row["current_price"] == 20.5, "Current is not what we last SAW"
    assert row["price_min"] == 15.5 and row["price_max"] == 20.5
    assert row["observations"] == 3
    assert row["change_abs"] == 5.0
    assert round(row["change_pct"], 1) == 32.3, "the site's own year figure"


def test_a_new_record_appears_once_in_the_feed_not_twice(conn):
    """Registering one record emits product AND variant events; for a source
    without option labels the variant row repeats the product row with
    nothing to add, so every new record showed twice. Collapsed on display;
    both events stay stored."""
    from scrapex.changes import recent_changes

    ingest_payloads(conn, _entry(), [_payload([CURRENT])])

    feed = recent_changes(conn, "GPP_ENERGY")
    news = [c for c in feed if c["change_type"] == "new"]
    assert len(news) == 1, [f"{c['field_key']}={c['display_new']}" for c in news]
    assert news[0]["field_label"] == "record"
    stored = conn.execute("SELECT COUNT(*) FROM change_event "
                          "WHERE change_type='new'").fetchone()[0]
    assert stored == 2, "the collapse deleted data instead of shaping display"


# ---- history backfill from the interface -------------------------------------

def test_a_history_job_reaches_the_connector_and_a_forged_one_is_refused(conn):
    """The owner runs everything from the panel; the ten-year backfill is now a
    job mode. The panel gates it per source, but a job is data and data can be
    forged — the capability check in capture is the one that counts."""
    import pytest as _pytest

    from scrapex.capture import capture_source
    from scrapex.jobs import create_job, get_job, run_job_once
    from scrapex.vocab import RunMode

    seen = {}

    def fake_capture(conn_, entry, job_id=None, history=False):
        from scrapex.capture import CaptureResult
        from scrapex.ingest import IngestResult
        seen["history"] = history
        return CaptureResult(ingest=IngestResult(source_key=entry.source_key, run_id=1),
                             requests_count=1, tables=1, rows=1)

    class _Manifest:
        def get(self, key): return _entry()

    ref = create_job(conn, ["GPP_ENERGY"], run_mode=RunMode.HISTORY_BACKFILL)
    run_job_once(conn, ref, _Manifest(), capture=fake_capture)
    assert seen["history"] is True, "the mode never reached the capture layer"
    assert get_job(conn, ref)["status"] == "completed"

    # And the real capture layer refuses a family with no history capability.
    from scrapex.config import SourceEntry
    shop = SourceEntry.model_validate(dict(
        source_key="ELSEWEDYSHOP", source_name="السويدي شوب",
        base_url="https://elsewedyshop.com", family="shopify-json",
        cadence="daily", authority="shop", currency="EGP", vat_mode="incl",
        extract=[{"kind": "product_prices"}]))
    with _pytest.raises(ValueError, match="not supported for family"):
        capture_source(conn, shop, history=True)


def test_the_sources_api_declares_who_supports_history():
    from scrapex.connectors.factory import supports_history
    from scrapex.vocab import ConnectorFamily

    assert supports_history(ConnectorFamily.STATIC_HTML_TABLE) is True
    assert supports_history(ConnectorFamily.SHOPIFY_JSON) is False


def test_a_schedule_for_an_inactive_source_rearms_without_firing(conn):
    """`active` finally MEANS something: it gates the AUTOMATION. A due
    schedule for an inactive source re-arms silently; flipping the source
    active lets the same schedule fire on the next tick. Manual runs were
    never gated — the flag governs schedules, not the owner's hand."""
    from datetime import timedelta

    from scrapex.jobs import list_jobs
    from scrapex.scheduler import fire_due, upsert_schedule, utcnow

    class _Manifest:
        def __init__(self, active): self._active = active
        def get(self, key):
            entry = _entry()
            object.__setattr__(entry, "active", self._active) if False else None
            entry = entry.model_copy(update={"active": self._active})
            return entry

    upsert_schedule(conn, "GPP_ENERGY", frequency="daily", run_at="00:00")
    conn.execute("UPDATE schedule SET next_run_at = ? WHERE source_key = 'GPP_ENERGY'",
                 ((utcnow() - timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),))
    conn.commit()

    fired = fire_due(conn, manifest=_Manifest(active=False))
    assert fired == [], "an inactive source's schedule fired anyway"
    assert list_jobs(conn) == []

    conn.execute("UPDATE schedule SET next_run_at = ? WHERE source_key = 'GPP_ENERGY'",
                 ((utcnow() - timedelta(seconds=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),))
    conn.commit()
    fired = fire_due(conn, manifest=_Manifest(active=True))
    assert len(fired) == 1, "the active source's schedule did not fire"


def test_the_latest_pick_runs_on_the_index_not_a_sort(conn):
    """The ten-year backfill froze every page: the latest-per-offer subquery
    ordered by an EXPRESSION no index serves, so 136k observations each paid a
    ~500-row sort (measured live: 6.3s -> 0.06s after the rewrite). The plan
    itself is pinned — a regression to a temp-sort shape is a performance
    cliff waiting for the next backfill."""
    from scrapex.reports import _LATEST_PER_OFFER

    plan = "\n".join(r[3] for r in conn.execute(
        f"EXPLAIN QUERY PLAN SELECT COUNT(*) {_LATEST_PER_OFFER}", ("GPP_ENERGY",)))
    assert "ix_price_obs_provenance" in plan, plan
    assert "USE TEMP B-TREE" not in plan, f"the pick sorts again:\n{plan}"


# ---- change-only backfill + the publisher's implied rates --------------------

def test_the_backfill_stores_change_points_not_weekly_repeats(conn):
    """Owner rule extended to the backfill: a fixed price repeated weekly for
    years says ONE thing. First point + each change carries it all — between
    two kept points the price held, by construction. Egypt diesel measured
    522 stored points holding 13 distinct levels before this."""
    from datetime import date

    from scrapex.connectors.gpp import GlobalPetrolPricesConnector
    from scrapex.rowspec import COMMODITY_PRICE, RowBuilder, RowView

    class _F:
        requests_count = 0
        def get(self, url, **kw):
            class R:
                status_code = 200
                text = ('<script>data.addRows(['
                        "[' يوم 01 شهر 08 سنة 2016',1.8],"
                        "[' يوم 08 شهر 08 سنة 2016',1.8],"
                        "[' يوم 15 شهر 08 سنة 2016',1.8],"
                        "[' يوم 22 شهر 08 سنة 2016',2.1],"
                        "[' يوم 29 شهر 08 سنة 2016',2.1],"
                        "[' يوم 05 شهر 09 سنة 2016',20.5]]);</script>")
                headers = {}
            self.requests_count += 1
            return R()
        def close(self): pass

    from scrapex.connectors.gpp import CountryPrice
    connector = GlobalPetrolPricesConnector(_F(), history=True)
    builder = RowBuilder(COMMODITY_PRICE)
    detail = CountryPrice(price="20.5", currency="EGP", unit="liter")
    rows = connector._history_rows(builder, "DIESEL", "EG", detail,
                                   "https://www.globalpetrolprices.com",
                                   "/Egypt/diesel_prices/", "EGP", "liter", "1", [])
    view = RowView(COMMODITY_PRICE, builder.header)
    kept = [(view.as_dict(r)["as_of_date"], view.as_dict(r)["price"])
            for r in rows]
    assert kept == [("2016-08-01", "1.8"), ("2016-08-22", "2.1"),
                    ("2016-09-05", "20.5")], kept


def test_the_publishers_implied_rate_is_recorded_and_feeds_the_usd_column(conn):
    """Egypt's 20.50 EGP beside the site's 0.40 USD implies 1 USD = 51.25 EGP
    — the publisher's own arithmetic, read not asserted. It lands in
    currency_rate and the Data page's USD column uses it, making 128
    currencies rankable in one column."""
    from scrapex.reports import table_payload

    ingest_payloads(conn, _entry(), [_payload([
        dict(price="20.50", original_price="20.50",
             converted_usd_price="0.40", source_date="2026-07-13"),
    ])])

    rate = conn.execute("SELECT currency, per_usd, as_of FROM currency_rate").fetchone()
    assert rate["currency"] == "EGP"
    assert abs(rate["per_usd"] - 51.25) < 1e-9
    assert rate["as_of"] == "2026-07-13"

    grid = table_payload(conn, "GPP_ENERGY")
    row = grid["rows"][0]
    assert row["price_usd"] == "0.40", row["price_usd"]


@pytest.mark.parametrize("local, usd, per_usd", [
    ("2,446.00", "1.700", 2446 / 1.7),          # Argentina, the notice #2049 quotes
    ("26,600.000", "1.010", 26600 / 1.01),      # Vietnam
    ("1,234,567.5", "0.090", 1234567.5 / 0.09),
    ("3,925,000.000", "1,320.500", 3925000 / 1320.5),  # both sides grouped
    ("20.50", "0.40", 51.25),                   # unchanged below 1,000
])
def test_a_grouped_pair_implies_the_publishers_rate(conn, local, usd, per_usd):
    """193 notices a run, the same 18 currencies every week: a local price of 1,000
    or more is printed with comma groups and float() refused it (#2049)."""
    result = ingest_payloads(conn, _entry(), [_payload([
        dict(price=local, original_price=local, converted_usd_price=usd,
             source_date="2026-11-23"),
    ])])

    rate = conn.execute("SELECT currency, per_usd, as_of FROM currency_rate").fetchone()
    assert rate is not None, result.notices
    assert abs(rate["per_usd"] - per_usd) < 1e-9 * per_usd
    assert not [n for n in result.notices if "implied rate" in n]


@pytest.mark.parametrize("local, usd", [("N/A", "1.70"), ("2446.00", "-")])
def test_a_pair_that_does_not_parse_is_still_a_notice_and_the_price_lands(conn, local, usd):
    result = ingest_payloads(conn, _entry(), [_payload([
        dict(price="2446.00", original_price=local, converted_usd_price=usd),
    ])])

    assert conn.execute("SELECT COUNT(*) FROM currency_rate").fetchone()[0] == 0
    assert [n for n in result.notices if "implied rate" in n and "does not parse" in n]
    assert len(_observations(conn)) == 1


def test_previous_and_change_read_the_move_before_the_current_price(conn):
    """The Data page's Previous/Change columns and the Changes page's table
    answer the same question: what did the price move FROM, and by how much —
    not since the dawn of history."""
    from scrapex.reports import price_extremes, table_payload

    ingest_payloads(conn, _entry(), [_payload([
        dict(price="20.50"),
        dict(price="15.50", provenance="reported", as_of_date="2025-07-21"),
        dict(price="10.00", provenance="reported", as_of_date="2016-08-01"),
    ])])

    row = table_payload(conn, "GPP_ENERGY")["rows"][0]
    assert row["price_previous"] == 15.5
    assert row["price_change"] == "+5.00 (+32.3%)"
    assert row["price_min"] == 10.0 and row["price_max"] == 20.5
    assert row["observations"] == 3

    ext = price_extremes(conn, "GPP_ENERGY")[0]
    assert ext["first_price"] == 10.0        # context: the earliest known
    assert ext["price_previous"] == 15.5
    assert ext["current_price"] == 20.5
    assert ext["change_pct"] == 32.26 or abs(ext["change_pct"] - 32.26) < 0.05


def test_a_currency_flip_does_not_leak_into_min_max_previous(conn):
    """The flip guard has to hold on the DATA PAGE too: after USD 0.40 ->
    EGP 20.50, Previous/Change must stay empty and Min/Max must speak ONLY the
    current currency — 0.40 in the same numeric column as 20.50 (or a +5025%
    Change) is the corruption the guard exists to prevent (adversarial
    review, reproduced by execution)."""
    from scrapex.reports import price_extremes, table_payload

    ingest_payloads(conn, _entry(), [_payload([
        dict(price="0.40", original_price="0.40", currency="USD"),
    ])])
    ingest_payloads(conn, _entry(), [_payload([
        dict(price="20.50", original_price="20.50"),
    ])])

    row = table_payload(conn, "GPP_ENERGY")["rows"][0]
    assert row["currency"] == "EGP"
    assert row["price_previous"] == "" and row["price_change"] == ""
    assert row["price_min"] == 20.5 and row["price_max"] == 20.5
    assert row["observations"] == 1

    extreme = price_extremes(conn, "GPP_ENERGY")[0]
    assert extreme["price_min"] == 20.5 and extreme["price_max"] == 20.5
    assert extreme["first_price"] == 20.5 and extreme["current_price"] == 20.5
    assert extreme["price_previous"] is None and extreme["change_pct"] is None
