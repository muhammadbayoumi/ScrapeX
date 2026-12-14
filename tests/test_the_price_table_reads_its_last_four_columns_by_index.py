"""THE PRICE TABLE READS ITS LAST FOUR COLUMNS BY INDEX, NOT FROM THE END.

The first finding of #1904: table_payload read display_method, minimum_quantity,
quantity_increment and stock_quantity as r[-4]..r[-1], so one column appended
after po.stock_quantity moved all four onto the wrong values with no word —
the step printed as Minimum quantity and the minimum as Display method, and
701 tests passed over the shifted table (#1848's merge gate). The same file
already states the rule beside brand_ar: an explicit index, never r[-1].

Seeded the way test_display_method_and_quantity_facts.py seeds it — the file
that already tests these four columns — through its own fixtures and helpers.
"""
from __future__ import annotations

import inspect
import io
import tokenize

import scrapex.reports
from scrapex.reports import table_payload
from tests import test_display_method_and_quantity_facts as facts

# The Ø32mm epoxy rebar member. Its four values are all different and
# recognisable: display method member_list, minimum 0.25, step 0.05, stock 8.
_SKU = "101153212"


def _row_by_sku(conn, sku: str) -> dict:
    rows = {r["sku"]: r for r in table_payload(conn, "MADAR")["rows"]}
    assert sku in rows, f"the fixture must produce one row for {sku}"
    return rows[sku]


class _OneColumnLonger:
    """Hands execute() the real SELECT with `, 'appended'` inserted after
    po.stock_quantity — the exact shape the finding demonstrates: one column
    appended, nothing else changed."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=()):
        if "po.stock_quantity " in sql:
            sql = sql.replace("po.stock_quantity ",
                              "po.stock_quantity , 'appended' ")
        return self._conn.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_each_of_the_four_reads_its_own_column(tmp_path):
    """Through the real table_payload, each of the four keys holds its own
    value. This passes on main today — the binding happens to be right — so it
    guards what the fix must keep, not what it repairs."""
    conn = facts._ingest(tmp_path)
    try:
        row = _row_by_sku(conn, _SKU)
        assert row["display_method"] == "member_list"
        assert row["minimum_quantity"] == "0.25"
        assert row["quantity_increment"] == "0.05"
        assert row["stock_quantity"] == "8"
    finally:
        conn.close()


def test_a_column_appended_after_stock_count_moves_nothing(tmp_path, monkeypatch):
    """THE GUARD. One column appended after po.stock_quantity and the row still
    reads its own four values — and price_basis still receives the row's own
    minimum and step, spied at the call so the argument order is observed, not
    inferred from a string that can coincide ('1,000 kg' hides a wrong pair)."""
    conn = facts._ingest(tmp_path)
    try:
        calls: list[tuple] = []
        real = scrapex.reports.price_basis

        def spying(*args):
            calls.append(args)
            return real(*args)

        monkeypatch.setattr(scrapex.reports, "price_basis", spying)

        row = _row_by_sku(_OneColumnLonger(conn), _SKU)
        assert row["display_method"] == "member_list"
        assert row["minimum_quantity"] == "0.25"
        assert row["quantity_increment"] == "0.05"
        assert row["stock_quantity"] == "8"
        # price_basis(unit_code, weight, weight_unit, quantity_is_decimal,
        # minimum, increment): the rebar members weigh 1000 kg; every such
        # call must carry the row's own minimum and step, shifted by nothing.
        rebar = [c for c in calls if c[1] == 1000.0]
        assert rebar, "the rebar members' basis must be among the calls"
        assert all(c[-2:] == (0.25, 0.05) for c in rebar), rebar
    finally:
        conn.close()


def test_no_read_counts_from_the_end_of_the_row():
    """THE WEAK KIND OF GUARD: it catches the text, not the effect — a read
    that counts from the end could come back in another spelling and pass.
    Comments are stripped as tokens before the check: the rule's own comments
    say «not r[-1]», and prose is not a read. The test above is the one that
    catches the effect: an appended column, and every key holding its value."""
    source = inspect.getsource(scrapex.reports.table_payload)
    tokens = [t for t in tokenize.generate_tokens(io.StringIO(source).readline)
              if t.type != tokenize.COMMENT]
    code = tokenize.untokenize(tokens)
    assert "r[-" not in code, (
        "a positional read counts from the END of the row; an appended column "
        "would silently steal it — use the column's explicit index")
