"""The exchange-rate sheet's two tabs, read from `exchange_rate` (#2185, design #2186).

The owner's design, word for word on #2185: ScrapeX creates one Google Sheet and keeps it
current, and he pastes its link into the RateX add-in's config sheet, «الى بيحصل ان scrapex
هو الى بينشئ الشيت المفروض كمان يحدثه وانا اضيف بس link فى config sheet». Two tabs, «جدول
يحفظ الاسعار التاريخية وجدول لاسعار اخر يوم». Both carry the add-in's eight columns:

    RATE_KEY, RATE_DATE, FROM_CCY, TO_CCY, RATE, RATE_TYPE, SOURCE, NOTE

meaning 1 FROM_CCY = RATE TO_CCY, with RATE_KEY = 'YYYY-MM-DD|FROM|TO|TYPE'.

T_EXCHANGE_RATES IS THE HISTORY, ONE ROW PER RATE_KEY. The add-in loads it with ReplaceAll
and converts each price at the rate of its own date, so the tab keeps every date ever
collected. The panel sends the id it last wrote and receives only what came after; a key it
has not written is appended, and a key it has written is rewritten in place with the newer
reading. The tab is never rewritten whole: at about 269 rows a day that would pass the
panel's 40,000-row write cap within about 150 days.

T_EXCHANGE_RATES_LATEST is each bank's newest day, the current reading of every figure on
it, replaced whole on every write.

Nothing here computes a rate. A row is a figure as the bank printed it (divided down to one
unit, said in its note); a wrong number is diagnosed at the stored row (CLAUDE.md).
"""
from __future__ import annotations

import sqlite3

SHEET_HEADER = ["RATE_KEY", "RATE_DATE", "FROM_CCY", "TO_CCY", "RATE", "RATE_TYPE",
                "SOURCE", "NOTE"]

#: The sheet's title. The add-in reads it through a public link, so it never names ScrapeX.
SHEET_TITLE = "mbi-lab Exchange Rates"
#: The tabs, by the names the add-in reads.
HISTORY_TAB = "T_EXCHANGE_RATES"
LATEST_TAB = "T_EXCHANGE_RATES_LATEST"

#: Rows in one history answer. The panel asks again from the last id it received, so a first
#: write of a long history arrives in pieces its own 40,000-row cap accepts.
HISTORY_PAGE_ROWS = 20_000

_COLUMNS = ("e.exchange_rate_id, e.rate_date, e.from_ccy, e.to_ccy, e.rate, e.rate_type, "
            "e.source_name, e.note, e.source_key")


class DuplicateRateKey(ValueError):
    """Two banks produced one RATE_KEY: the key no longer identifies a rate."""


def rate_key(day: str, frm: str, to: str, kind: str) -> str:
    return f"{day}|{frm}|{to}|{kind}"


def _sheet_row(row: sqlite3.Row | tuple) -> list[str]:
    day, frm, to, rate, kind, source, note = row[1], row[2], row[3], row[4], row[5], row[6], row[7]
    return [rate_key(day, frm, to, kind), day, frm, to, rate, kind, source, note]


def assert_keys_unique(conn: sqlite3.Connection) -> None:
    """Raise DuplicateRateKey if two sources ever stored the same RATE_KEY.

    The add-in looks a rate up by that key and would silently take one of them. No two banks
    quote the same pair today (each quotes against its own currency, #2185), and this is
    what says so if one ever does.
    """
    clash = conn.execute(
        """
        SELECT rate_date, from_ccy, to_ccy, rate_type, group_concat(DISTINCT source_key)
          FROM exchange_rate
         GROUP BY rate_date, from_ccy, to_ccy, rate_type
        HAVING COUNT(DISTINCT source_key) > 1
         LIMIT 1
        """).fetchone()
    if clash:
        raise DuplicateRateKey(
            f"{clash[4]} all give {rate_key(*clash[:4])}; RATE_KEY no longer identifies one "
            "rate, so the sheet was not built")


def latest_table(conn: sqlite3.Connection) -> list[list[str]]:
    """Each bank's newest day, the newest reading of each figure on it, sorted by key."""
    found = conn.execute(
        f"""
        WITH newest_day AS (
            SELECT source_key, MAX(rate_date) AS rate_date FROM exchange_rate GROUP BY source_key
        ), current AS (
            SELECT MAX(e.exchange_rate_id) AS exchange_rate_id
              FROM exchange_rate e JOIN newest_day d
                ON d.source_key = e.source_key AND d.rate_date = e.rate_date
             GROUP BY e.source_key, e.rate_date, e.from_ccy, e.to_ccy, e.rate_type
        )
        SELECT {_COLUMNS}
          FROM exchange_rate e JOIN current c USING (exchange_rate_id)
        """).fetchall()
    return sorted((_sheet_row(row) for row in found), key=lambda r: r[0])


def history_after(conn: sqlite3.Connection, after_id: int,
                  limit: int = HISTORY_PAGE_ROWS) -> tuple[list[list[str]], int]:
    """The keys stored after `after_id`, each at its newest reading in this answer, and the
    last id the answer covers.

    Oldest first, by the id of each key's first row in the answer, so a first write lays the
    history down in the order it was collected. A key read twice inside one answer appears
    once, at its later reading. The id to send next time is the one returned here; it is
    `after_id` itself when nothing new was stored, so asking twice writes nothing twice.
    """
    if after_id < 0:
        raise ValueError(f"after_id {after_id} is negative")
    if limit < 1:
        raise ValueError(f"limit {limit} is not a positive number of rows")
    found = conn.execute(
        f"""
        SELECT {_COLUMNS}
          FROM exchange_rate e
         WHERE e.exchange_rate_id > ?
         ORDER BY e.exchange_rate_id
         LIMIT ?
        """, (after_id, limit)).fetchall()
    rows: dict[str, list[str]] = {}
    for row in found:
        sheet = _sheet_row(row)
        rows[sheet[0]] = sheet      # a dict keeps the first position and takes the last value
    last = found[-1][0] if found else after_id
    return list(rows.values()), last


def pending(conn: sqlite3.Connection, after_id: int) -> int:
    """Rows stored after `after_id`: what is still to be written, revisions included."""
    if after_id < 0:
        raise ValueError(f"after_id {after_id} is negative")
    return conn.execute("SELECT COUNT(*) FROM exchange_rate WHERE exchange_rate_id > ?",
                        (after_id,)).fetchone()[0]


def summary(conn: sqlite3.Connection) -> dict:
    """What the warehouse holds for the sheet, as the card states it.

    `keys` is the number of rows T_EXCHANGE_RATES holds once a write completes; `rows`
    counts every stored reading, revisions included, and is larger once a bank revises.
    """
    keys, rows, banks, first, last = conn.execute(
        """
        SELECT (SELECT COUNT(*) FROM (SELECT 1 FROM exchange_rate
                                       GROUP BY rate_date, from_ccy, to_ccy, rate_type)),
               COUNT(*), COUNT(DISTINCT source_key), MIN(rate_date), MAX(rate_date)
          FROM exchange_rate
        """).fetchone()
    return {"keys": keys, "rows": rows, "banks": banks, "first_date": first,
            "last_date": last}
