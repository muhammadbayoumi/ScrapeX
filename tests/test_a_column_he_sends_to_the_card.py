"""#1828: a column the table leaves is on the offer's card, and only one its source fills.

The engine's half of #1828's reference sheet. The card itself is drawn in
`tests/test_grid_dom.py`; this file holds which columns a price table draws, which it
sends to the card and to which section there, and what moving one back writes. Each
test names the row of the sheet it holds.
"""
from __future__ import annotations

import shutil

import pytest

from scrapex import db as dbmod
from scrapex import fields
from scrapex.ingest import ingest_payloads
from scrapex.reports import column_presence, export_source_table, offer_card, table_payload
from tests.test_ingest import make_entry, make_payload, one_row

SOURCE = "ELSEWEDYSHOP"

#: The columns his decision 1 of 2026-12-05 stops drawing where the source leaves them
#: blank on every row (row 13), each with what fills it on one product.
GATED = {
    "display_method": {"display_method": "simple"},
    "minimum_quantity": {"minimum_quantity": "5"},
    "quantity_increment": {"quantity_increment": "5"},
    "stock_quantity": {"stock_quantity": "7"},
    "category_leaf": {"category_path": "Cables > Low voltage"},
    "category_leaf_ar": {"category_path_ar": "كابلات > جهد منخفض"},
}


@pytest.fixture()
def conn():
    c = dbmod.connect(":memory:")
    dbmod.migrate(c)
    yield c
    c.close()


def _two_products(**first):
    """Two products of one source; only the first carries `first`."""
    return [one_row(**first),
            one_row(external_product_id="1002", external_variant_id="5002",
                    external_sku="SKU2", product_name="Second cable")]


def _ingest(conn, rows):
    ingest_payloads(conn, make_entry(), [make_payload(rows)])


def _table(conn):
    payload = table_payload(conn, SOURCE)
    return ([column["key"] for column in payload["columns"]],
            {column["key"]: column for column in payload["moved_to_details"]})


# ---- row 13: a column blank on every row of its source is not drawn ----------

def test_a_column_blank_on_every_row_is_neither_drawn_nor_listed_on_the_card(conn):
    _ingest(conn, _two_products())

    present = column_presence(conn, SOURCE)
    columns, moved = _table(conn)

    for key in GATED:
        assert key not in present, key
        assert key not in columns, key
        # Nor a line of «—» on every offer's card (row 3).
        assert key not in moved, key


@pytest.mark.parametrize("key", list(GATED))
def test_one_product_filling_a_gated_column_brings_it_back(conn, key):
    """The gate asks this source's own rows (his ruling of 2026-07-22): one product of
    two filling the column is enough, and the other's cell stays blank."""
    _ingest(conn, _two_products(**GATED[key]))

    assert key in column_presence(conn, SOURCE)


def test_an_arabic_leaf_read_from_the_shops_labels_alone_is_drawn(conn):
    """A shop that files in flat Arabic labels and states no path, as SAMEHGABRIEL does.
    The row reads its Arabic leaf from the path or else the labels, so the gate asks
    both. No fixture had a label without a path, so a gate on the path alone passed
    every test (#2140's merge gate)."""
    _ingest(conn, _two_products())
    (pid,), = conn.execute("SELECT source_product_id FROM source_product "
                           "WHERE external_product_id = '1001'").fetchall()
    conn.execute(
        "INSERT INTO source_product_attribute (source_product_id, attribute_code, "
        " attribute_label, raw_value, attribute_group, lang, is_site_filter) "
        "VALUES (?, 'category_ar', 'التصنيف', 'إنارة', 'Specifications', 'ar', 0)", (pid,))
    assert conn.execute("SELECT COUNT(*) FROM source_product "
                        "WHERE COALESCE(category_path_ar, '') != ''").fetchone()[0] == 0

    payload = table_payload(conn, SOURCE)

    assert "category_leaf_ar" in column_presence(conn, SOURCE)
    assert "category_leaf_ar" in [column["key"] for column in payload["columns"]]
    assert sorted(row["category_leaf_ar"] for row in payload["rows"]) == ["", "إنارة"]


def test_the_export_prints_what_it_printed_before(conn):
    """Row 13 gates the table, not the export: the category leaves stay in its header
    on a source that classifies nothing, as they did before."""
    _ingest(conn, _two_products())

    header, _rows = export_source_table(conn, SOURCE)

    assert {"category_leaf", "category_leaf_ar"} <= set(header)


# ---- rows 2, 3 and 10: what the table leaves is on the card, in its section ---

def _with_history(conn, **first):
    """Two products, the first observed twice at two prices, so the source has a range
    and a count of observations to show."""
    _ingest(conn, _two_products(**first))
    _ingest(conn, [one_row(price="1,150.00", price_before="1,150.00", **first),
                   _two_products()[1]])


def test_each_card_column_the_source_fills_leaves_the_table_for_its_section(conn):
    _with_history(conn, stock_quantity="7", minimum_quantity="5", price_trade="1,100.00")

    columns, moved = _table(conn)

    expected = {"stock_quantity": ("Stock count", "Store"),
                "minimum_quantity": ("Minimum quantity", "Store"),
                "price_trade": ("Trade price", "Store"),
                "price_min": ("Lowest price", "History"),
                "price_max": ("Highest price", "History"),
                "observations": ("Observations", "History")}
    for key, (label, section) in expected.items():
        assert key not in columns, key
        assert moved[key] == {"key": key, "label": label, "section": section}
    # Filled on no row, so on no card either (row 3).
    assert "quantity_increment" not in moved and "quantity_increment" not in columns


def test_a_column_he_hid_himself_names_no_section_and_lands_in_the_general_card(conn):
    """Row 10: hiding any other column moves it to «Moved out of the table», as before."""
    _ingest(conn, _two_products())
    fields.ensure_fields(conn, SOURCE, ["sku"])
    assert fields.set_visibility(conn, SOURCE, "sku", True)

    columns, moved = _table(conn)

    assert "sku" not in columns
    assert moved["sku"] == {"key": "sku", "label": "SKU", "section": ""}


def test_a_column_he_hid_and_a_card_column_are_one_list_in_the_tables_order(conn):
    """One list, in the table's own column order, whichever reason put each there."""
    _with_history(conn, stock_quantity="7")
    fields.ensure_fields(conn, SOURCE, ["sku"])
    fields.set_visibility(conn, SOURCE, "sku", True)

    _columns, moved = _table(conn)

    assert list(moved) == ["sku", "price_min", "price_max", "observations", "stock_quantity"]


# ---- row 9: a card column's own detail is not offered twice -------------------

def _detail_on_both(conn, code, label, value, *, site_filter=False):
    for (pid,) in conn.execute("SELECT source_product_id FROM source_product").fetchall():
        conn.execute(
            "INSERT INTO source_product_attribute (source_product_id, attribute_code, "
            " attribute_label, raw_value, attribute_group, lang, is_site_filter) "
            "VALUES (?,?,?,?,?,?,?)",
            (pid, code, label, value, "Specifications", "en", int(site_filter)))


def _offered(conn):
    return {attribute["attribute_code"]: attribute
            for attribute in fields.promotable_attributes(conn, SOURCE)}


def test_a_detail_that_is_a_card_columns_own_fact_is_not_offered_beside_it(conn):
    """SIKAEGSHOP states its stock count as a detail as well as the column. The column is
    listed under «In the details», where a tick brings it back to the table, so the
    detail is not offered for promotion beside it. One he promoted before stays listed,
    so the choice can still be undone."""
    _ingest(conn, _two_products(stock_quantity="7"))
    _detail_on_both(conn, "stock_quantity", "Stock quantity", "7")
    _detail_on_both(conn, "colour", "Colour", "Red")

    assert "colour" in _offered(conn)
    assert "stock_quantity" not in _offered(conn)

    fields.set_promotion(conn, SOURCE, "stock_quantity", True)

    assert _offered(conn)["stock_quantity"]["promoted"] is True


# ---- row 5: a site filter is a column of the table once he ticks it ------------

def test_a_site_filter_is_a_column_of_the_table_only_once_he_ticks_it(conn):
    """#1835 takes the shop's facets out of the table, and «Site filters you can promote»
    brings one back. Before, every site filter was offered as a column already, so its
    box read ticked while the table no longer drew it."""
    _ingest(conn, _two_products())
    _detail_on_both(conn, "gangs", "Gangs", "2", site_filter=True)

    entry = _offered(conn)["gangs"]
    assert entry["by_the_site"] is True and entry["is_column"] is False
    # The table keys a promoted detail by its CODE (#1831 part 2), the export by
    # its label — the two surfaces name one column differently on purpose.
    assert "gangs" not in _table(conn)[0]
    assert "Gangs" in export_source_table(conn, SOURCE)[0]

    fields.set_promotion(conn, SOURCE, "gangs", True)

    assert _offered(conn)["gangs"]["is_column"] is True
    assert "gangs" in _table(conn)[0]
    assert "Gangs" in export_source_table(conn, SOURCE)[0]

    fields.set_promotion(conn, SOURCE, "gangs", False)

    assert "gangs" not in _table(conn)[0]
    assert "Gangs" in export_source_table(conn, SOURCE)[0]


# ---- row 7's count: the card says how many observations it does not list -------

def test_the_offer_card_counts_every_observation_beyond_the_ones_it_lists(conn, monkeypatch):
    _with_history(conn)
    offer_id = conn.execute(
        "SELECT so.offer_id FROM source_offer so "
        "JOIN source_variant sv ON sv.source_variant_id = so.source_variant_id "
        "WHERE sv.external_variant_id = '5001'").fetchone()[0]

    card = offer_card(conn, SOURCE, offer_id)
    assert card["observations_total"] == len(card["observations"]) == 2

    # The list is bounded (200 on the card); the count is not. Bound it at one here
    # rather than write 201 observations.
    from scrapex import reports
    bounded = reports.offer_observations
    monkeypatch.setattr(reports, "offer_observations",
                        lambda c, oid, limit=1: bounded(c, oid, limit=limit))

    card = offer_card(conn, SOURCE, offer_id)
    assert len(card["observations"]) == 1
    assert card["observations_total"] == 2


# ---- rows 4 and 6, through the routes the panel calls --------------------------

@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "harvest.db"
    c = dbmod.connect(path)
    dbmod.migrate(c)
    _with_history(c, price_trade="1,100.00")
    _detail_on_both(c, "cable_gauge", "Cable gauge", "2.5 mm")
    c.commit()
    c.close()
    return path


@pytest.fixture()
def client(db_path, tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from scrapex.config import MANIFEST_FILE
    from scrapex.webui.app import create_app

    manifest = tmp_path / "sources.yaml"
    shutil.copy(MANIFEST_FILE, manifest)
    return TestClient(create_app(db_path, manifest_path=manifest))


def _hidden(answer, key):
    return next(f for f in answer["fields"] if f["field_key"] == key)["is_hidden"]


def _stored(db_path, key):
    """What one card column's place is written as: its row's is_hidden, and the
    promotions of this source's card columns. With what the table, the card and each
    export draw from them."""
    c = dbmod.connect(db_path)
    try:
        row = c.execute("SELECT is_hidden FROM dataset_field "
                        "WHERE source_key = ? AND field_key = ?", (SOURCE, key)).fetchone()
        promoted = sorted(r[0] for r in c.execute(
            "SELECT attribute_code FROM source_attribute_promotion WHERE source_key = ? "
            "AND attribute_code LIKE ?", (SOURCE, fields.COLUMN_PREFIX + "%")))
        columns, moved = _table(c)
        shown, _rows = fields.apply_schema(c, SOURCE, *export_source_table(c, SOURCE),
                                           schema=fields.CURRENT_VIEW)
        full, _rows = fields.apply_schema(c, SOURCE, *export_source_table(c, SOURCE),
                                          schema=fields.ORIGINAL_SCHEMA)
    finally:
        c.close()
    return {"is_hidden": row[0] if row else None, "promoted": promoted,
            "in_table": key in columns, "on_card": key in moved,
            "shown": shown, "full": full}


def test_both_fields_routes_list_a_card_column_in_the_details_until_he_moves_it(client):
    """GET answers the chooser, and every change it makes reads the list back from
    POST. Each lists «Trade price» as in the details while the table leaves it to
    the card, and as in the table once he moves it there."""
    assert _hidden(client.get(f"/api/fields/{SOURCE}").json(), "price_trade") is True
    renamed = client.post(f"/api/fields/{SOURCE}",
                          json={"field_key": "sku", "display_name": "Code"}).json()
    assert _hidden(renamed, "price_trade") is True

    moved = client.post(f"/api/fields/{SOURCE}",
                        json={"field_key": "price_trade", "hidden": False}).json()
    assert _hidden(moved, "price_trade") is False
    assert _hidden(client.get(f"/api/fields/{SOURCE}").json(), "price_trade") is False


@pytest.mark.parametrize("key", ["price_trade", "price_min"])
def test_moving_a_card_column_to_the_table_and_back_stores_what_never_moving_it_stores(
        client, db_path, key):
    """Row 4. Its place is its promotion alone. Writing is_hidden as well made a move
    to the table and back a different stored state from never moving it (#1828's
    round-3 review)."""
    client.get(f"/api/fields/{SOURCE}")  # a GET registers nothing (#1192)
    never = _stored(db_path, key)
    assert never["on_card"] and not never["in_table"] and never["promoted"] == []

    client.post(f"/api/fields/{SOURCE}", json={"field_key": key, "hidden": False})
    in_table = _stored(db_path, key)
    assert in_table["in_table"] and not in_table["on_card"]
    assert in_table["promoted"] == [fields.COLUMN_PREFIX + key]
    assert in_table["is_hidden"] == 0

    client.post(f"/api/fields/{SOURCE}", json={"field_key": key, "hidden": True})
    back = _stored(db_path, key)
    assert back["on_card"] and not back["in_table"] and back["promoted"] == []
    assert back["is_hidden"] == 0
    # The export of what is shown prints the column only while the table draws it; the
    # full export prints it in all three states (his answer of 2026-12-06, on #1828).
    assert key not in never["shown"] and key in in_table["shown"] and key not in back["shown"]
    assert key in never["full"] and key in in_table["full"] and key in back["full"]
    # Its order moves once, when his first change registers the columns (#1192), and
    # never again after that.
    assert set(never["shown"]) == set(back["shown"])
    assert [column for column in in_table["shown"] if column != key] == back["shown"]


def test_reset_sends_every_card_column_back_and_keeps_the_details_he_promoted(client, db_path):
    """«Reset» puts the table back as it was agreed: the card columns return to the card.
    A detail he promoted is a choice about his data rather than the layout, and stays."""
    client.post(f"/api/fields/{SOURCE}", json={"field_key": "price_trade", "hidden": False})
    client.post(f"/api/promotable/{SOURCE}",
                json={"attribute_code": "cable_gauge", "promote": True})
    assert _stored(db_path, "price_trade")["in_table"]

    client.post(f"/api/fields/{SOURCE}", json={"reset": True})

    after = _stored(db_path, "price_trade")
    assert after["on_card"] and not after["in_table"] and after["promoted"] == []
    assert "price_trade" not in after["shown"] and "price_trade" in after["full"]
    columns = [c["key"] for c in client.get(f"/api/table/{SOURCE}").json()["columns"]]
    # The table keys a promoted detail by its code (#1831 part 2); its label is
    # the site's.
    assert "cable_gauge" in columns
