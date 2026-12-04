"""A parent_sku change that never happened is not recorded, and the ones stored go (#1902).

`_get_product` read every column `TRACKED_PRODUCT_FIELDS` compares except `parent_sku`, so
every crawl compared the incoming parent with '' and wrote a `field_updated` event for a
value the product already held, once per row of the product. On his warehouse that was
81,007 events, 379 of them real. The fix reads the column. Migration 0028 deletes the false
ones and keeps the real ones, by a rule taken from each warehouse's own rows: the first event
of each product first seen before the crawl run that wrote its source's first parent_sku
event. His word of 2026-12-04 on #1902: «احذفها بعد نسخة احتياطية (موصى به)».
"""
from __future__ import annotations

import sqlite3

import pytest

from scrapex import db as dbmod
from scrapex.changes import TRACKED_PRODUCT_FIELDS
from scrapex.databases.domain import EngineDatabase
from scrapex.ingest import ingest_payloads
from tests.test_ingest import make_entry, make_payload, one_row

MIGRATION = "0028_a_parent_sku_change_that_never_happened_is_not_kept.sql"

#: A value for every incoming key a tracked field reads. A stored column the lookup
#: forgets is then compared with '' and shows up as a change; a blank here would not.
EVERY_TRACKED_KEY = {
    "product_name_ar": "كشاف ليد 400 وات",
    "product_link": "https://elsewedyshop.com/products/led-400",
    "brand": "Elsewedy",
    "brand_ar": "السويدي",
    "parent_sku": "PARENT-1",
    "category_path_ar": "إضاءة > كشافات",
    "category_path": "Lighting > Floodlights",
    "category_external_id": "cat-77",
    "product_name": "LED Floodlight 400W",
    "lang": "en",
    "display_method": "options_priced",
}


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = dbmod.connect(":memory:")
    dbmod.migrate(c)
    yield c
    c.close()


def _field_events(conn, column: str) -> list[tuple]:
    return [tuple(row) for row in conn.execute(
        "SELECT previous_value, new_value FROM change_event "
        "WHERE change_type = 'field_updated' AND field_key = ? ORDER BY change_event_id",
        (column,))]


# ---- the fix: the lookup reads every tracked column ---------------------------

def test_the_fixture_fills_every_key_a_tracked_field_reads():
    """`product_sku` is derived from `parent_sku` (`ingest._product_sku`). Every other key
    must be here, or the test below passes for a field without ever reading it."""
    keys = {key for _, key in TRACKED_PRODUCT_FIELDS} - {"product_sku"}
    assert keys - set(EVERY_TRACKED_KEY) == set()


@pytest.mark.parametrize("column", [column for column, _ in TRACKED_PRODUCT_FIELDS])
def test_a_product_crawled_again_unchanged_records_no_change(conn, column):
    entry = make_entry()
    row = one_row(**EVERY_TRACKED_KEY)
    ingest_payloads(conn, entry, [make_payload([row])])
    ingest_payloads(conn, entry, [make_payload([row], scraped_at="2026-07-17T10:00:00Z")])
    assert _field_events(conn, column) == []


def test_the_variations_of_one_product_in_one_crawl_record_no_parent_change(conn):
    """The shape that gave MADAR about 4,000 a crawl: each later row of a product compared
    the parent with '' again, so seven variations wrote six events in the crawl that first
    stored the product, and seven in every crawl after it."""
    rows = [one_row(external_variant_id=str(5001 + n), external_sku=f"SKU-{n}",
                    parent_sku="PARENT-1") for n in range(7)]
    entry = make_entry()
    ingest_payloads(conn, entry, [make_payload(rows)])
    ingest_payloads(conn, entry, [make_payload(rows, scraped_at="2026-07-17T10:00:00Z")])
    assert _field_events(conn, "parent_sku") == []


def test_a_parent_the_shop_changes_is_recorded_with_what_it_was(conn):
    entry = make_entry()
    ingest_payloads(conn, entry, [make_payload([one_row(parent_sku="PARENT-1")])])
    ingest_payloads(conn, entry, [make_payload([one_row(parent_sku="PARENT-2")],
                                               scraped_at="2026-07-17T10:00:00Z")])
    assert _field_events(conn, "parent_sku") == [("PARENT-1", "PARENT-2")]
    assert conn.execute("SELECT parent_sku FROM source_product").fetchone()[0] == "PARENT-2"


# ---- the migration: the stored false events go, the real ones stay -------------

def _behind(tmp_path, monkeypatch):
    """A warehouse one migration behind 0028, on the real stream."""
    db = EngineDatabase(tmp_path / "scrapex-engine.db")
    whole = db._migrations
    at = [one.name for one in whole].index(MIGRATION)
    monkeypatch.setattr(db, "_migrations", whole[:at])
    db.initialize()
    return db, whole, at


def _advance(db, monkeypatch, whole, at) -> list[int]:
    monkeypatch.setattr(db, "_migrations", whole[:at + 1])
    return db.initialize()


def _source(conn, key: str) -> int:
    return conn.execute("INSERT INTO source_site (source_key) VALUES (?)", (key,)).lastrowid


def _product(conn, source_id: int, external_id: str, first_seen: str) -> int:
    return conn.execute(
        "INSERT INTO source_product (source_id, external_product_id, first_seen_at, parent_sku) "
        "VALUES (?, ?, ?, ?)", (source_id, external_id, first_seen, "P-" + external_id)).lastrowid


def _run(conn, source_id: int, started: str) -> int:
    return conn.execute("INSERT INTO crawl_run (source_id, started_at) VALUES (?, ?)",
                        (source_id, started)).lastrowid


def _event(conn, product_id: int, at: str, run_id: int | None, *, field: str = "parent_sku",
           previous: str = "", new: str = "P", change_type: str = "field_updated") -> int:
    return conn.execute(
        "INSERT INTO change_event (source_product_id, field_key, previous_value, new_value, "
        "change_type, detected_at, run_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (product_id, field, previous, new, change_type, at, run_id)).lastrowid


def _ids(conn) -> set[int]:
    return {row[0] for row in conn.execute("SELECT change_event_id FROM change_event")}


def test_only_the_first_fill_of_a_product_that_was_there_before_survives(tmp_path, monkeypatch):
    """His warehouse's shape. P1 and P2 were there before the run that began sending
    parent_sku; P3 was inserted inside that run, with its parent, and its second variation
    wrote the source's earliest event. That event is false: the rule takes the run's start,
    not the event's time, or P3's first event would pass as real."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    with db.connect() as conn:
        source = _source(conn, "MADAR")
        p1 = _product(conn, source, "1", "2026-07-01T09:00:00Z")
        p2 = _product(conn, source, "2", "2026-07-02T09:00:00Z")
        began = _run(conn, source, "2026-07-29T11:00:00Z")
        p3 = _product(conn, source, "3", "2026-07-29T11:00:05Z")
        p3_inside = _event(conn, p3, "2026-07-29T11:00:06Z", began)
        p1_real = _event(conn, p1, "2026-07-29T11:00:10Z", began)
        p1_again = _event(conn, p1, "2026-07-29T11:00:11Z", began)
        p2_real = _event(conn, p2, "2026-07-29T11:00:20Z", began)
        later = _run(conn, source, "2026-08-05T08:00:00Z")
        repeats = [_event(conn, p, "2026-08-05T08:01:00Z", later) for p in (p1, p2, p3)]
        other = [_event(conn, p1, "2026-08-05T08:02:00Z", later, field="product_name_ar",
                        previous="", new="اسم"),
                 _event(conn, p2, "2026-07-02T09:00:00Z", None, field="product",
                        previous=None, new="2", change_type="new")]
        conn.commit()
        before = _ids(conn)
    assert _advance(db, monkeypatch, whole, at) == [whole[at].number]
    with db.connect() as conn:
        assert _ids(conn) == {p1_real, p2_real, *other}
        assert before - _ids(conn) == {p3_inside, p1_again, *repeats}
        assert conn.execute("PRAGMA user_version").fetchone()[0] == whole[at].number


def test_each_source_is_judged_by_its_own_first_parent_event(tmp_path, monkeypatch):
    """Two sources began sending on different days. A product of the later one, first seen
    between the two days, was there before ITS source began, so its first event is real."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    with db.connect() as conn:
        early, late = _source(conn, "SAMEHGABRIEL"), _source(conn, "MADAR")
        early_run = _run(conn, early, "2026-07-25T14:00:00Z")
        late_run = _run(conn, late, "2026-07-29T11:00:00Z")
        a1 = _product(conn, early, "a1", "2026-07-20T00:00:00Z")
        a2 = _product(conn, early, "a2", "2026-07-27T00:00:00Z")
        b1 = _product(conn, late, "b1", "2026-07-27T00:00:00Z")
        a1_real = _event(conn, a1, "2026-07-25T14:04:35Z", early_run)
        a2_false = _event(conn, a2, "2026-07-29T12:00:00Z", _run(conn, early, "2026-07-29T12:00:00Z"))
        b1_real = _event(conn, b1, "2026-07-29T11:10:32Z", late_run)
        conn.commit()
    _advance(db, monkeypatch, whole, at)
    with db.connect() as conn:
        assert _ids(conn) == {a1_real, b1_real}
        assert a2_false not in _ids(conn)


def test_a_warehouse_with_no_parent_events_loses_nothing(tmp_path, monkeypatch):
    db, whole, at = _behind(tmp_path, monkeypatch)
    with db.connect() as conn:
        source = _source(conn, "GPP_ENERGY")
        p = _product(conn, source, "1", "2026-07-01T00:00:00Z")
        run = _run(conn, source, "2026-07-02T00:00:00Z")
        kept = {_event(conn, p, "2026-07-02T00:01:00Z", run, field="brand", previous="", new="X"),
                _event(conn, p, "2026-07-02T00:01:00Z", run, field="effective_price",
                       previous="1", new="2", change_type="price_increase")}
        conn.commit()
    _advance(db, monkeypatch, whole, at)
    with db.connect() as conn:
        assert _ids(conn) == kept


def test_a_change_from_one_parent_to_another_is_never_deleted(tmp_path, monkeypatch):
    """Only the false signature is touched: an event with a previous value is a real move,
    whoever's product it is and whenever it came."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    with db.connect() as conn:
        source = _source(conn, "MADAR")
        run = _run(conn, source, "2026-07-29T11:00:00Z")
        newer = _product(conn, source, "9", "2026-08-01T00:00:00Z")
        false_one = _event(conn, newer, "2026-08-02T00:00:00Z", run)
        moved = _event(conn, newer, "2026-08-03T00:00:00Z", run, previous="P-old", new="P-new")
        conn.commit()
    _advance(db, monkeypatch, whole, at)
    with db.connect() as conn:
        assert _ids(conn) == {moved}
        assert false_one not in _ids(conn)


def test_an_event_that_names_no_run_is_judged_by_its_own_time(tmp_path, monkeypatch):
    db, whole, at = _behind(tmp_path, monkeypatch)
    with db.connect() as conn:
        source = _source(conn, "SAMEHGABRIEL")
        before = _product(conn, source, "1", "2026-07-20T00:00:00Z")
        after = _product(conn, source, "2", "2026-07-26T00:00:00Z")
        first = _event(conn, before, "2026-07-25T14:04:35Z", None)
        later = _event(conn, after, "2026-07-27T00:00:00Z", None)
        conn.commit()
    _advance(db, monkeypatch, whole, at)
    with db.connect() as conn:
        assert _ids(conn) == {first}
        assert later not in _ids(conn)


def test_running_the_migration_a_second_time_deletes_nothing(tmp_path, monkeypatch):
    db, whole, at = _behind(tmp_path, monkeypatch)
    with db.connect() as conn:
        source = _source(conn, "MADAR")
        began = _run(conn, source, "2026-07-29T11:00:00Z")
        p1 = _product(conn, source, "1", "2026-07-01T00:00:00Z")
        p3 = _product(conn, source, "3", "2026-07-29T11:00:05Z")
        _event(conn, p3, "2026-07-29T11:00:06Z", began)
        _event(conn, p1, "2026-07-29T11:00:10Z", began)
        _event(conn, p1, "2026-08-05T00:00:00Z", _run(conn, source, "2026-08-05T00:00:00Z"))
        conn.commit()
    _advance(db, monkeypatch, whole, at)
    with db.connect() as conn:
        once = _ids(conn)
        assert len(once) == 1
        conn.executescript(whole[at].path.read_text(encoding="utf-8"))
        assert _ids(conn) == once
