"""The exchange-rate sheet's projection and route (#2185, design #2186), on the real schema.

T_EXCHANGE_RATES is the history, one row per RATE_KEY, which the add-in loads with ReplaceAll
and converts each price at its own date; T_EXCHANGE_RATES_LATEST is each bank's newest day.
"""
from __future__ import annotations

import pytest

from scrapex import db as dbmod
from scrapex import exchangerates as fx


@pytest.fixture()
def conn():
    c = dbmod.connect(":memory:")
    dbmod.migrate(c)
    yield c
    c.close()


def put(conn, day, frm, to, rate, kind="OFFICIAL", source="CBK_RATES",
        name="Central Bank of Kuwait", note=""):
    cur = conn.execute(
        "INSERT INTO exchange_rate (source_key, rate_date, from_ccy, to_ccy, rate, rate_type, "
        "source_name, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (source, day, frm, to, rate, kind, name, note))
    return cur.lastrowid


def test_the_names_are_the_add_ins_and_the_title_never_names_scrapex():
    assert fx.SHEET_HEADER == ["RATE_KEY", "RATE_DATE", "FROM_CCY", "TO_CCY", "RATE",
                               "RATE_TYPE", "SOURCE", "NOTE"]
    assert fx.HISTORY_TAB == "T_EXCHANGE_RATES"
    assert fx.LATEST_TAB == "T_EXCHANGE_RATES_LATEST"
    assert fx.SHEET_TITLE == "mbi-lab Exchange Rates"
    assert "scrapex" not in fx.SHEET_TITLE.lower()


def test_a_history_row_is_the_add_ins_eight_columns(conn):
    put(conn, "2026-12-17", "USD", "KWD", "0.3102", note="printed in fils")
    rows, last = fx.history_after(conn, 0)
    assert rows == [["2026-12-17|USD|KWD|OFFICIAL", "2026-12-17", "USD", "KWD", "0.3102",
                     "OFFICIAL", "Central Bank of Kuwait", "printed in fils"]]
    assert last == 1


def test_history_keeps_every_date_oldest_first(conn):
    put(conn, "2026-12-16", "USD", "KWD", "0.3101")
    put(conn, "2026-12-17", "USD", "KWD", "0.3102")
    rows, _ = fx.history_after(conn, 0)
    assert [r[0] for r in rows] == ["2026-12-16|USD|KWD|OFFICIAL", "2026-12-17|USD|KWD|OFFICIAL"]


def test_only_what_came_after_the_id_is_sent_and_asking_again_sends_nothing(conn):
    first = put(conn, "2026-12-16", "USD", "KWD", "0.3101")
    put(conn, "2026-12-17", "USD", "KWD", "0.3102")
    rows, last = fx.history_after(conn, first)
    assert [r[1] for r in rows] == ["2026-12-17"]
    again, same = fx.history_after(conn, last)
    assert again == [] and same == last


def test_a_revised_key_appears_once_at_its_newest_reading(conn):
    put(conn, "2026-12-17", "USD", "EGP", "54.1440", kind="BUY", source="CBE_RATES",
        name="Central Bank of Egypt")
    put(conn, "2026-12-17", "EUR", "EGP", "58.0000", kind="BUY", source="CBE_RATES",
        name="Central Bank of Egypt")
    put(conn, "2026-12-17", "USD", "EGP", "54.1500", kind="BUY", source="CBE_RATES",
        name="Central Bank of Egypt")
    rows, last = fx.history_after(conn, 0)
    assert [(r[0], r[4]) for r in rows] == [("2026-12-17|USD|EGP|BUY", "54.1500"),
                                            ("2026-12-17|EUR|EGP|BUY", "58.0000")]
    assert last == 3


def test_a_revision_after_the_written_id_arrives_as_its_key_again(conn):
    put(conn, "2026-12-17", "USD", "EGP", "54.1440", kind="BUY")
    _, last = fx.history_after(conn, 0)
    put(conn, "2026-12-17", "USD", "EGP", "54.1500", kind="BUY")
    rows, _ = fx.history_after(conn, last)
    assert rows == [["2026-12-17|USD|EGP|BUY", "2026-12-17", "USD", "EGP", "54.1500", "BUY",
                     "Central Bank of Kuwait", ""]]


def test_a_long_history_arrives_in_pieces_and_none_is_lost(conn):
    for day in range(1, 8):
        put(conn, f"2026-12-{day:02d}", "USD", "KWD", "0.31")
    seen, after = [], 0
    while True:
        rows, after_next = fx.history_after(conn, after, limit=3)
        if not rows:
            break
        seen += [r[1] for r in rows]
        after = after_next
    assert seen == [f"2026-12-{d:02d}" for d in range(1, 8)]


@pytest.mark.parametrize("after_id, limit", [(-1, 10), (0, 0)])
def test_a_negative_id_or_an_empty_piece_is_refused(conn, after_id, limit):
    with pytest.raises(ValueError):
        fx.history_after(conn, after_id, limit=limit)


def test_pending_counts_every_row_after_the_id_revisions_included(conn):
    put(conn, "2026-12-17", "USD", "EGP", "54.1440", kind="BUY")
    put(conn, "2026-12-17", "USD", "EGP", "54.1500", kind="BUY")
    assert fx.pending(conn, 0) == 2 and fx.pending(conn, 1) == 1 and fx.pending(conn, 2) == 0
    with pytest.raises(ValueError):
        fx.pending(conn, -1)


def test_latest_is_each_banks_newest_day_at_its_newest_reading(conn):
    put(conn, "2026-12-16", "USD", "KWD", "0.3101")
    put(conn, "2026-12-17", "USD", "KWD", "0.3102")
    put(conn, "2026-12-17", "USD", "KWD", "0.3103")
    put(conn, "2026-12-16", "USD", "AED", "3.6725", source="CBUAE_RATES",
        name="Central Bank of the UAE")
    rows = fx.latest_table(conn)
    assert [(r[0], r[4]) for r in rows] == [("2026-12-16|USD|AED|OFFICIAL", "3.6725"),
                                            ("2026-12-17|USD|KWD|OFFICIAL", "0.3103")]


def test_two_banks_giving_one_key_are_refused_by_name(conn):
    put(conn, "2026-12-17", "USD", "SAR", "3.75", source="SAMA_RATES", name="SAMA")
    fx.assert_keys_unique(conn)
    put(conn, "2026-12-17", "USD", "SAR", "3.75", source="OTHER_RATES", name="Other")
    with pytest.raises(fx.DuplicateRateKey, match="2026-12-17[|]USD[|]SAR[|]OFFICIAL"):
        fx.assert_keys_unique(conn)


def test_the_summary_counts_keys_apart_from_readings(conn):
    assert fx.summary(conn) == {"keys": 0, "rows": 0, "banks": 0, "first_date": None,
                                "last_date": None}
    put(conn, "2026-12-16", "USD", "KWD", "0.3101")
    put(conn, "2026-12-17", "USD", "KWD", "0.3102")
    put(conn, "2026-12-17", "USD", "KWD", "0.3103")
    put(conn, "2026-12-16", "USD", "AED", "3.6725", source="CBUAE_RATES")
    assert fx.summary(conn) == {"keys": 3, "rows": 4, "banks": 2,
                                "first_date": "2026-12-16", "last_date": "2026-12-17"}


def _client(tmp_path, rows):
    from fastapi.testclient import TestClient

    from scrapex.config import MANIFEST_FILE
    from scrapex.webui.app import create_app

    path = tmp_path / "w.db"
    c = dbmod.connect(str(path))
    dbmod.migrate(c)
    for row in rows:
        put(c, *row[:4], **row[4] if len(row) > 4 else {})
    c.commit()
    c.close()
    return TestClient(create_app(path, manifest_path=MANIFEST_FILE))


def test_the_route_answers_the_tabs_the_piece_and_the_summary(tmp_path):
    client = _client(tmp_path, [("2026-12-16", "USD", "KWD", "0.3101"),
                                ("2026-12-17", "USD", "KWD", "0.3102")])
    body = client.get("/api/exchange-rates/sheet?after_id=0").json()
    assert body["title"] == "mbi-lab Exchange Rates"
    assert body["history_tab"] == "T_EXCHANGE_RATES"
    assert body["latest_tab"] == "T_EXCHANGE_RATES_LATEST"
    assert body["header"][0] == "RATE_KEY"
    assert len(body["history"]) == 2 and len(body["latest"]) == 1
    assert body["last_id"] == 2 and body["pending"] == 2 and body["more"] is False
    assert body["summary"] == {"keys": 2, "rows": 2, "banks": 1,
                               "first_date": "2026-12-16", "last_date": "2026-12-17"}
    after = client.get("/api/exchange-rates/sheet?after_id=2").json()
    assert after["history"] == [] and after["pending"] == 0 and after["last_id"] == 2


def test_a_peek_answers_the_counts_and_no_history(tmp_path):
    client = _client(tmp_path, [("2026-12-16", "USD", "KWD", "0.3101"),
                                ("2026-12-17", "USD", "KWD", "0.3102")])
    body = client.get("/api/exchange-rates/sheet?after_id=1&peek=true").json()
    assert body["history"] == [] and body["last_id"] == 1
    assert body["pending"] == 1 and body["more"] is False
    assert len(body["latest"]) == 1 and body["summary"]["keys"] == 2
    assert client.get("/api/exchange-rates/sheet?after_id=-1&peek=true").status_code == 400


def test_the_route_says_more_only_past_one_piece(tmp_path, monkeypatch):
    monkeypatch.setattr(fx, "HISTORY_PAGE_ROWS", 1)
    client = _client(tmp_path, [("2026-12-16", "USD", "KWD", "0.3101"),
                                ("2026-12-17", "USD", "KWD", "0.3102")])
    first = client.get("/api/exchange-rates/sheet?after_id=0").json()
    assert first["more"] is True and len(first["history"]) == 1 and first["pending"] == 2
    last = client.get("/api/exchange-rates/sheet?after_id=1").json()
    assert last["more"] is False and len(last["history"]) == 1 and last["pending"] == 1


def test_the_route_refuses_a_negative_id_and_a_clashing_key(tmp_path):
    client = _client(tmp_path, [("2026-12-17", "USD", "SAR", "3.75",
                                 {"source": "SAMA_RATES", "name": "SAMA"}),
                                ("2026-12-17", "USD", "SAR", "3.75",
                                 {"source": "OTHER_RATES", "name": "Other"})])
    assert client.get("/api/exchange-rates/sheet?after_id=-1").status_code in (400, 409)
    clash = client.get("/api/exchange-rates/sheet?after_id=0")
    assert clash.status_code == 409 and "USD|SAR" in clash.json()["detail"]


def test_the_route_refuses_a_negative_id(tmp_path):
    client = _client(tmp_path, [("2026-12-17", "USD", "KWD", "0.3102")])
    response = client.get("/api/exchange-rates/sheet?after_id=-1")
    assert response.status_code == 400 and "negative" in response.json()["detail"]
