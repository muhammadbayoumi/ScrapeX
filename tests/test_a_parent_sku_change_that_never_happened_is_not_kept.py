"""A parent_sku change that never happened is not recorded, and the ones stored go (#1902).

`_get_product` read every column `TRACKED_PRODUCT_FIELDS` compares except `parent_sku`, so
every crawl compared the incoming parent with '' and wrote a `field_updated` event for a
value the product already held, once per row of the product. The fix reads the column.

Migration 0028 deletes the stored false ones. Every event it meets has an empty previous
value, a real change included, so it judges each product by its own events. All of them stay
when they name more than one parent. Otherwise only the first stays, and only when the
product was there before that event's run began. The migration tests write their warehouses
through ingest with main's lookup (`_mains_lookup`), as his were written, because a row
built by hand can take a shape ingest never writes (#2113's gate). His word of 2026-12-04
on #1902: «احذفها بعد نسخة احتياطية (موصى به)».
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
import time

import pytest

from scrapex import cli
from scrapex import db as dbmod
from scrapex import ingest as ingest_module
from scrapex.changes import TRACKED_PRODUCT_FIELDS, product_field_diffs
from scrapex.databases import DatabaseRegistry, EngineDatabase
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


def _mains_lookup(stored: dict, incoming: dict):
    """The diff as main ran it. Its lookup selected no parent_sku, so the stored parent
    read as '' and every row of a product wrote one more event."""
    return product_field_diffs({k: v for k, v in stored.items() if k != "parent_sku"},
                               incoming)


def _rows(product: str, parent: str = "", variations: int = 1) -> list[list[str]]:
    return [one_row(external_product_id=product, external_variant_id=f"{product}-{n}",
                    external_sku=f"{product}-{n}", parent_sku=parent)
            for n in range(variations)]


def _crawl(conn, rows: list[list[str]], day: int) -> int:
    """One crawl, begun at the top of a second, so the run and the first product it inserts
    share that second, as 33 of 35 runs on his warehouse did. Returns the run."""
    time.sleep(1 - time.time() % 1 + 0.02)
    result = ingest_payloads(conn, make_entry(), [make_payload(
        rows, scraped_at=f"2026-07-{day:02d}T10:00:00Z")])
    assert result.errors == []
    conn.commit()
    return result.run_id


def _parent_events(conn) -> list[tuple]:
    """Each parent_sku event as (product, run, previous, new), in the order written."""
    return [tuple(row) for row in conn.execute(
        "SELECT sp.external_product_id, c.run_id, c.previous_value, c.new_value "
        "FROM change_event c "
        "JOIN source_product sp ON sp.source_product_id = c.source_product_id "
        "WHERE c.field_key = 'parent_sku' ORDER BY c.change_event_id")]


def _other_events(conn) -> list[tuple]:
    return [tuple(row) for row in conn.execute(
        "SELECT change_event_id, field_key, change_type, previous_value, new_value, run_id "
        "FROM change_event WHERE field_key <> 'parent_sku' ORDER BY change_event_id")]


def _run_again(conn, whole, at) -> None:
    """0028's statement once more, on the warehouse as it stands."""
    conn.executescript(whole[at].path.read_text(encoding="utf-8"))


def test_a_product_keeps_the_fill_it_got_and_loses_every_repeat(tmp_path, monkeypatch):
    """His warehouse's shape. 1 and 2 came before the source sent parents. 3 came in the
    first crawl that sent them, in that run's start second, with its parent, and its second
    variation wrote that run's first event a second later. Only 1's and 2's first events are
    real.

    Each precondition below is a state a wrong rule needs to show itself. 3 is first seen in
    its run's start second, where `<=` would keep its event. Its event comes a second after
    it, where the event's time would keep it in place of the run's start. Every product's
    'new' event comes before its parent events, where a rule that numbered every event of a
    product, rather than its parent events, would count the wrong one."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    insert = ingest_module._get_product

    def a_slow_insert_of_3(conn, source_id, r, *args, **kwargs):
        found = insert(conn, source_id, r, *args, **kwargs)
        if found[2] and r["external_product_id"] == "3":
            time.sleep(1.05)
        return found

    with monkeypatch.context() as m, contextlib.closing(db.connect()) as conn:
        m.setattr(ingest_module, "product_field_diffs", _mains_lookup)
        m.setattr(ingest_module, "_get_product", a_slow_insert_of_3)
        _crawl(conn, _rows("1", variations=2) + _rows("2"), 16)
        sent = _rows("3", "PARENT-3", 2) + _rows("1", "PARENT-1", 2) + _rows("2", "PARENT-2")
        began = _crawl(conn, sent, 17)
        again = _crawl(conn, sent, 18)
        assert _parent_events(conn) == [
            ("3", began, "", "PARENT-3"), ("1", began, "", "PARENT-1"),
            ("1", began, "", "PARENT-1"), ("2", began, "", "PARENT-2"),
            ("3", again, "", "PARENT-3"), ("3", again, "", "PARENT-3"),
            ("1", again, "", "PARENT-1"), ("1", again, "", "PARENT-1"),
            ("2", again, "", "PARENT-2")]
        seen, started, event = conn.execute(
            "SELECT (SELECT first_seen_at FROM source_product WHERE external_product_id = '3'), "
            "       (SELECT started_at FROM crawl_run WHERE run_id = ?), "
            "       (SELECT MIN(c.detected_at) FROM change_event c "
            "          JOIN source_product sp ON sp.source_product_id = c.source_product_id "
            "         WHERE sp.external_product_id = '3' AND c.field_key = 'parent_sku')",
            (began,)).fetchone()
        assert seen == started < event
        assert [row[0] for row in conn.execute(
            "SELECT sp.external_product_id FROM source_product sp "
            "WHERE (SELECT MIN(c.change_event_id) FROM change_event c "
            "       WHERE c.source_product_id = sp.source_product_id AND c.change_type = 'new') "
            "    < (SELECT MIN(c.change_event_id) FROM change_event c "
            "       WHERE c.source_product_id = sp.source_product_id "
            "         AND c.field_key = 'parent_sku') "
            "ORDER BY sp.external_product_id")] == ["1", "2", "3"]
        others = _other_events(conn)
    assert _advance(db, monkeypatch, whole, at) == [whole[at].number]
    kept = [("1", began, "", "PARENT-1"), ("2", began, "", "PARENT-2")]
    with contextlib.closing(db.connect()) as conn:
        assert _parent_events(conn) == kept
        assert _other_events(conn) == others
        assert conn.execute("PRAGMA user_version").fetchone()[0] == whole[at].number
        _run_again(conn, whole, at)
        assert _parent_events(conn) == kept


def test_a_product_that_moved_keeps_every_event(tmp_path, monkeypatch):
    """The gate's case (a). Main stored a move from A to B as ('', 'B'), the shape of a
    repeat, so no rule reading one event at a time can tell it from one. Read together, the
    product's events name two parents, so it moved, and every event stays, its repeats with
    them: the column did hold A and then B."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    with monkeypatch.context() as m, contextlib.closing(db.connect()) as conn:
        m.setattr(ingest_module, "product_field_diffs", _mains_lookup)
        runs = [_crawl(conn, _rows("7", parent), 16 + n)
                for n, parent in enumerate(("", "A", "A", "B", "B"))]
        written = _parent_events(conn)
    assert written == [("7", runs[1], "", "A"), ("7", runs[2], "", "A"),
                       ("7", runs[3], "", "B"), ("7", runs[4], "", "B")]
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        assert _parent_events(conn) == written
        assert conn.execute("SELECT parent_sku FROM source_product").fetchone()[0] == "B"
        _run_again(conn, whole, at)
        assert _parent_events(conn) == written


def test_a_late_fill_stays_and_so_does_a_repeat_shaped_like_one(tmp_path, monkeypatch):
    """The gate's case (b), and the rule's one limitation.

    Y came in the second crawl with no parent and gained one in the third. That is a real
    fill by a product first seen after its source began sending parents, so a rule that
    asks when the source began would delete it.

    Z came in the first crawl with its parent. A product with one row writes no event in
    the crawl that inserts it, so its first repeat comes a crawl later, in exactly the shape
    of Y's fill: first seen in one run, first event in a later one. Nothing stored tells the
    two apart, so the rule keeps both rather than delete a real one. X, with two rows, wrote
    its first repeat inside the run that inserted it, and loses every event."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    with monkeypatch.context() as m, contextlib.closing(db.connect()) as conn:
        m.setattr(ingest_module, "product_field_diffs", _mains_lookup)
        sent = _rows("X", "PARENT-X", 2) + _rows("Z", "PARENT-Z")
        _crawl(conn, sent, 16)
        second = _crawl(conn, sent + _rows("Y"), 17)
        third = _crawl(conn, sent + _rows("Y", "PARENT-Y"), 18)
        written = _parent_events(conn)
    assert [event for event in written if event[0] != "X"] == [
        ("Z", second, "", "PARENT-Z"), ("Z", third, "", "PARENT-Z"),
        ("Y", third, "", "PARENT-Y")]
    assert sum(event[0] == "X" for event in written) == 5
    _advance(db, monkeypatch, whole, at)
    kept = [("Z", second, "", "PARENT-Z"), ("Y", third, "", "PARENT-Y")]
    with contextlib.closing(db.connect()) as conn:
        assert _parent_events(conn) == kept
        _run_again(conn, whole, at)
        assert _parent_events(conn) == kept


def test_only_an_event_with_no_previous_value_is_ever_deleted(tmp_path, monkeypatch):
    """The fixed release records what a parent replaced, so every parent event it writes
    carries a previous value, and 0028's statement deletes none of them. No door reaches
    that today: every door that writes upgrades first, and none runs a migration twice. The
    statement deletes rows, so its bound is pinned anyway, on its one way to meet such an
    event: run again on a warehouse the fixed release has written. W's two variations name
    different parents, the one shape the rest of the rule would delete: one parent event,
    written in the run that inserted W."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        run = _crawl(conn, [one_row(external_product_id="W", external_variant_id=f"W-{n}",
                                    external_sku=f"W-{n}", parent_sku=f"W-{n}")
                            for n in (1, 2)], 16)
        assert _parent_events(conn) == [("W", run, "W-1", "W-2")]
        _run_again(conn, whole, at)
        assert _parent_events(conn) == [("W", run, "W-1", "W-2")]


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


def test_an_event_that_names_no_run_is_judged_by_its_own_time(tmp_path, monkeypatch):
    """Ingest names its run on every event, so this one is built by hand. A product first
    seen before an event that names no run filled its parent then; one first seen in that
    event's own second came with it."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    with contextlib.closing(db.connect()) as conn:
        source = _source(conn, "SAMEHGABRIEL")
        before = _product(conn, source, "1", "2026-07-20T00:00:00Z")
        with_it = _product(conn, source, "2", "2026-07-27T00:00:00Z")
        first = _event(conn, before, "2026-07-25T14:04:35Z", None)
        repeat = _event(conn, before, "2026-07-26T00:00:00Z", None)
        inside = _event(conn, with_it, "2026-07-27T00:00:00Z", None)
        conn.commit()
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        assert _ids(conn) == {first}
        assert {repeat, inside}.isdisjoint(_ids(conn))


def test_a_warehouse_with_no_parent_events_loses_nothing(tmp_path, monkeypatch):
    db, whole, at = _behind(tmp_path, monkeypatch)
    with contextlib.closing(db.connect()) as conn:
        source = _source(conn, "GPP_ENERGY")
        p = _product(conn, source, "1", "2026-07-01T00:00:00Z")
        run = _run(conn, source, "2026-07-02T00:00:00Z")
        kept = {_event(conn, p, "2026-07-02T00:01:00Z", run, field="brand", previous="", new="X"),
                _event(conn, p, "2026-07-02T00:01:00Z", run, field="effective_price",
                       previous="1", new="2", change_type="price_increase")}
        conn.commit()
    _advance(db, monkeypatch, whole, at)
    with contextlib.closing(db.connect()) as conn:
        assert _ids(conn) == kept


# ---- the doors: a copy before any of them advances the warehouse ---------------

def test_init_db_copies_a_behind_warehouse_before_it_upgrades_it(tmp_path, monkeypatch, capsys):
    """The registry's own errors send a reader to `scrapex init-db` ("delete it and run
    'scrapex init-db'"), and without `--db` it opens his warehouse. It migrated a behind
    file with no copy beside it, and 0028 deletes rows. It now readies the file as the
    engine's start does: the copy first, named, then the upgrade (#2113)."""
    db, whole, at = _behind(tmp_path, monkeypatch)
    with monkeypatch.context() as m, contextlib.closing(db.connect()) as conn:
        m.setattr(ingest_module, "product_field_diffs", _mains_lookup)
        _crawl(conn, _rows("1", "PARENT-1", 2), 16)
        _crawl(conn, _rows("1", "PARENT-1", 2), 17)
        assert len(_parent_events(conn)) == 3
    registry = DatabaseRegistry(EngineDatabase(db.path),
                                pointer_file=tmp_path / "databases.json")
    monkeypatch.setattr(DatabaseRegistry, "defaults", classmethod(lambda cls, **kw: registry))

    code = cli.main(["init-db"])

    out, err = capsys.readouterr()
    copies = sorted(tmp_path.glob(f"{db.path.stem}.pre-upgrade-*.backup.db"))
    assert (code, len(copies), err) == (0, 1, ""), out
    said = [line for line in out.splitlines()
            if line.startswith("backed up the engine database to ")]
    assert len(said) == 1 and said[0].endswith(f"{copies[0].name} before upgrading"), out
    assert out.index(said[0]) < out.index("upgraded the engine database: applied [")
    parent_events = "SELECT COUNT(*) FROM change_event WHERE field_key = 'parent_sku'"
    with contextlib.closing(sqlite3.connect(copies[0])) as copy:
        assert copy.execute("PRAGMA user_version").fetchone()[0] == whole[at - 1].number
        assert copy.execute(parent_events).fetchone()[0] == 3
    with contextlib.closing(sqlite3.connect(db.path)) as live:
        assert live.execute("PRAGMA user_version").fetchone()[0] == whole[-1].number
        assert live.execute(parent_events).fetchone()[0] == 0
    assert _pointed_at(tmp_path / "databases.json") == str(db.path)


# ---- init-db in every other state its default file can be in (#2113, second gate) ----

def _init_db_reads(tmp_path, monkeypatch, live):
    """`defaults()` as init-db reads it: `live`, and a pointer beside it that does not
    exist yet. Returns the pointer's path."""
    pointer = tmp_path / "databases.json"
    registry = DatabaseRegistry(EngineDatabase(live), pointer_file=pointer)
    monkeypatch.setattr(DatabaseRegistry, "defaults", classmethod(lambda cls, **kw: registry))
    return pointer


def _pointed_at(pointer) -> str:
    return json.loads(pointer.read_text(encoding="utf-8"))["engine_path"]


def test_init_db_creates_a_missing_warehouse_says_so_and_points_at_it(
        tmp_path, monkeypatch, capsys):
    live = tmp_path / "engine" / "scrapex-engine.db"
    pointer = _init_db_reads(tmp_path, monkeypatch, live)

    code = cli.main(["init-db"])

    out, err = capsys.readouterr()
    assert (code, err) == (0, ""), out
    assert out.splitlines() == ["created the engine database",
                                f"Engine database at {live}: up to date"]
    assert _pointed_at(pointer) == str(live)
    assert cli.main(["database-status", "--registry", str(pointer)]) == 0, \
        capsys.readouterr()


def test_init_db_points_at_a_current_warehouse_that_has_no_pointer(
        tmp_path, monkeypatch, capsys):
    """`database-status`, `backup-databases` and `restore-database` answer a missing
    pointer by sending the reader to init-db, and init-db wrote one only for a file it
    had just created. On a current warehouse it said "up to date", wrote nothing, and
    the next command sent him back again."""
    live = tmp_path / "engine" / "scrapex-engine.db"
    EngineDatabase(live).initialize()
    pointer = _init_db_reads(tmp_path, monkeypatch, live)
    assert cli.main(["database-status", "--registry", str(pointer)]) == 1
    assert "run 'scrapex init-db'" in capsys.readouterr().err

    code = cli.main(["init-db"])

    out, err = capsys.readouterr()
    assert (code, err, out.splitlines()) == (
        0, "", [f"Engine database at {live}: up to date"])
    assert _pointed_at(pointer) == str(live)
    assert not list(tmp_path.rglob("*.pre-upgrade-*")), \
        "a current warehouse was copied as if it were behind"
    assert cli.main(["database-status", "--registry", str(pointer)]) == 0, \
        capsys.readouterr()


def test_init_db_names_the_damage_in_its_warehouse_and_points_at_nothing(
        tmp_path, monkeypatch, capsys):
    """Why init-db asks for the corruption scan. A damaged page reads as Healthy to the
    identity check the engine's start asks for, so without the scan init-db would say
    "up to date" over a file `database-status` calls Failed."""
    live = tmp_path / "engine" / "scrapex-engine.db"
    db = EngineDatabase(live)
    db.initialize()
    with contextlib.closing(sqlite3.connect(live)) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        page = conn.execute("PRAGMA page_size").fetchone()[0]
        root = conn.execute("SELECT rootpage FROM sqlite_master "
                            "WHERE type = 'table' AND name = 'absence_period'").fetchone()[0]
    with open(live, "r+b") as handle:
        handle.seek((root - 1) * page)
        handle.write(b"\x00" * page)
    fault = db.health(integrity=True)
    assert (db.health(integrity=False).ok, fault.status) == (True, "Failed")
    pointer = _init_db_reads(tmp_path, monkeypatch, live)

    code = cli.main(["init-db"])

    out, err = capsys.readouterr()
    assert code == 1 and "up to date" not in out, out
    assert err.splitlines() == [
        "error: the database was not upgraded because its fault is not a pending "
        f"migration: engine: Failed. {fault.action}",
        f"error: the engine database is failed — {fault.action}",
    ]
    assert not pointer.exists(), "a damaged warehouse was recorded as the live one"
    assert not list(tmp_path.rglob("*.pre-upgrade-*")), \
        "a damaged warehouse was copied to be upgraded"
