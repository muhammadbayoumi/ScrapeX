"""The exchange-rate sheet's two pages, read from `exchange_rate` (#2185).

The owner's design, word for word on #2185: ScrapeX creates one Google Sheet, its link goes
into the add-in's config, and it holds two pages, «جدول يحفظ الاسعار التاريخية وجدول لاسعار
اخر يوم». Both pages carry the same eight columns, fixed by the add-in's contract:

    RATE_KEY, RATE_DATE, FROM_CCY, TO_CCY, RATE, RATE_TYPE, SOURCE, NOTE

meaning 1 FROM_CCY = RATE TO_CCY, with RATE_KEY = 'YYYY-MM-DD|FROM|TO|TYPE'.

THE LATEST PAGE is each bank's newest day, the current reading of every figure on it. The
panel replaces it whole on every write: ~270 rows.

THE HISTORY PAGE is append-only, like the table under it: the panel sends the id it last
wrote and receives only what came after, so the page never has to be rewritten past the
panel's 40,000-row write cap. A figure the bank revised after it was written arrives as a
second row with the same RATE_KEY, its NOTE saying it revises the earlier one; the newest
row for a key stands.

Nothing here computes a rate. A row is a figure as the bank printed it (divided down to one
unit, said in its note); a wrong number is diagnosed at the stored row (CLAUDE.md).
"""
from __future__ import annotations

import sqlite3

SHEET_HEADER = ["RATE_KEY", "RATE_DATE", "FROM_CCY", "TO_CCY", "RATE", "RATE_TYPE",
                "SOURCE", "NOTE"]

#: The two pages of the sheet, by the names the add-in reads.
LATEST_TAB = "T_EXCHANGE_RATES"
HISTORY_TAB = "T_EXCHANGE_RATES_HISTORY"

#: Rows in one history answer. The panel asks again from the last id it received, so a
#: first write of a long history arrives in pieces its own 40,000-row cap accepts.
HISTORY_PAGE_ROWS = 20_000

_REVISES = "revises an earlier reading of this key; the newest row stands"


def rate_key(day: str, frm: str, to: str, kind: str) -> str:
    return f"{day}|{frm}|{to}|{kind}"


def _sheet_row(row: sqlite3.Row | tuple, note: str) -> list[str]:
    day, frm, to, rate, kind, source = row[1], row[2], row[3], row[4], row[5], row[6]
    return [rate_key(day, frm, to, kind), day, frm, to, rate, kind, source, note]


class DuplicateRateKey(ValueError):
    """Two banks produced one RATE_KEY on one page: the key no longer identifies a row."""


def latest_table(conn: sqlite3.Connection) -> list[list[str]]:
    """Each bank's newest day, the newest reading of each figure on it.

    Sorted by key, so two writes of an unchanged warehouse produce the same page. Raises
    DuplicateRateKey if two sources ever give the same key, because the add-in looks a
    rate up by that key and would silently take one of them.
    """
    found = conn.execute(
        """
        WITH newest_day AS (
            SELECT source_key, MAX(rate_date) AS rate_date FROM exchange_rate GROUP BY source_key
        ), current AS (
            SELECT MAX(e.exchange_rate_id) AS exchange_rate_id
              FROM exchange_rate e JOIN newest_day d
                ON d.source_key = e.source_key AND d.rate_date = e.rate_date
             GROUP BY e.source_key, e.rate_date, e.from_ccy, e.to_ccy, e.rate_type
        )
        SELECT e.exchange_rate_id, e.rate_date, e.from_ccy, e.to_ccy, e.rate, e.rate_type,
               e.source_name, e.note, e.source_key
          FROM exchange_rate e JOIN current c USING (exchange_rate_id)
        """).fetchall()
    rows: dict[str, list[str]] = {}
    owner: dict[str, str] = {}
    for row in found:
        sheet = _sheet_row(row, row[7])
        key = sheet[0]
        if key in rows:
            raise DuplicateRateKey(
                f"{owner[key]} and {row[8]} both give {key}; RATE_KEY no longer identifies "
                "one rate, so the page was not built")
        rows[key], owner[key] = sheet, row[8]
    return [rows[key] for key in sorted(rows)]


def history_after(conn: sqlite3.Connection, after_id: int,
                  limit: int = HISTORY_PAGE_ROWS) -> tuple[list[list[str]], int]:
    """Rows stored after `after_id`, oldest first, and the last id among them.

    The id the panel sends back next time is the one returned here; it is `after_id`
    itself when nothing new was stored, so asking twice appends nothing twice.
    """
    if after_id < 0:
        raise ValueError(f"after_id {after_id} is negative")
    found = conn.execute(
        """
        SELECT e.exchange_rate_id, e.rate_date, e.from_ccy, e.to_ccy, e.rate, e.rate_type,
               e.source_name, e.note,
               EXISTS (SELECT 1 FROM exchange_rate p
                        WHERE p.exchange_rate_id < e.exchange_rate_id
                          AND p.source_key = e.source_key AND p.rate_date = e.rate_date
                          AND p.from_ccy = e.from_ccy AND p.to_ccy = e.to_ccy
                          AND p.rate_type = e.rate_type) AS revises
          FROM exchange_rate e
         WHERE e.exchange_rate_id > ?
         ORDER BY e.exchange_rate_id
         LIMIT ?
        """, (after_id, limit)).fetchall()
    rows = []
    for row in found:
        note = row[7]
        if row[8]:
            note = f"{note}; {_REVISES}" if note else _REVISES
        rows.append(_sheet_row(row, note))
    last = found[-1][0] if found else after_id
    return rows, last
