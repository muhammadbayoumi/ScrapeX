"""#1831 part (2): a site-named column is ONE column in both languages.

His ruling of 2026-10-26, on #1831: «Under AR|EN, a site-named column's English
and Arabic rows are one column, paired by code as the record panel already pairs
them.» The record pairs the codes (pairByLanguage, design/grid.js); the table
filed each language under its own label, so promoting *Mounting Type* put the
English fact in the table and left «طريقة التركيب» on the card — two columns
for one fact — and «عدد الخطوط», the Arabic label of TWO codes, would have been
one column for two facts.

The seeding mirrors tests/test_a_column_he_sends_to_the_card.py: MADAR's real
sources.yaml entry, two products in through ingest, the attributes inserted the
way the connector files them. No network.
"""
from __future__ import annotations

import pytest

from scrapex import db as dbmod
from scrapex import fields, reports
from scrapex.config import MANIFEST_FILE, load_manifest
from scrapex.ingest import ingest_payloads
from scrapex.payload import PAYLOAD_VERSION, FunnelPayload
from scrapex.reports import table_payload
from scrapex.rowspec import PRODUCT_PRICES, RowBuilder
from scrapex.vocab import ExtractKind, ExtractScope

SOURCE = "MADAR"
AR_MOUNT = "طريقة التركيب"
AR_GANGS = "عدد الخطوط"


@pytest.fixture()
def conn():
    c = dbmod.connect(":memory:")
    dbmod.migrate(c)
    yield c
    c.close()


def _row(**over):
    base = dict(
        external_product_id="1001", external_variant_id="5001", external_sku="SKU1",
        product_name="Madar breaker 4P", product_name_ar="قاطع مدار رباعي",
        brand="Madar", brand_ar="",
        country_code_alpha2="SA", currency="SAR", tax_included="1",
        price_before="1,200.00", price_sale="", price="1,200.00",
        availability="in_stock",
    )
    base.update(over)
    return RowBuilder(PRODUCT_PRICES).row(**base)


def _detail(conn, product_id, code, label, value, lang):
    conn.execute(
        "INSERT INTO source_product_attribute (source_product_id, attribute_code, "
        " attribute_label, raw_value, attribute_group, lang, is_site_filter) "
        "VALUES (?,?,?,?,?,?,?)",
        (product_id, code, label, value, "Specifications", lang, 1))


def _detail_on_both(conn, code, label, first, second, lang="en"):
    products = conn.execute(
        "SELECT source_product_id FROM source_product ORDER BY external_product_id")
    for (product_id,), value in zip(products, (first, second), strict=True):
        _detail(conn, product_id, code, label, value, lang)


def _seed(conn, *, arabic=True, gangs=False):
    """Two active products; both languages of one fact, as MADAR files them."""
    entry = load_manifest(MANIFEST_FILE).get(SOURCE)
    rows = [_row(),
            _row(external_product_id="1002", external_variant_id="5002",
                 external_sku="SKU2", product_name="Madar breaker 2P",
                 product_name_ar="قاطع مدار ثنائي")]
    result = ingest_payloads(conn, entry, [FunnelPayload(
        payload_version=PAYLOAD_VERSION, source_key=SOURCE,
        kind=ExtractKind.PRODUCT_PRICES, client="cli", scraped_at="2026-12-14T10:00:00Z",
        source_url="https://www.madar.com/products.json",
        header=list(PRODUCT_PRICES.columns), rows=rows)])
    assert result.observations == 2, result
    mounts = {"1001": ("Wall Mount", "تركيب حائط"),
              "1002": ("Ceiling Mount", "تركيب سقفي")}
    for external_id, product_id in conn.execute(
            "SELECT external_product_id, source_product_id FROM source_product "
            "ORDER BY external_product_id").fetchall():
        english, arabic_value = mounts[external_id]
        _detail(conn, product_id, "mounting_type", "Mounting Type", english, "en")
        if arabic:
            _detail(conn, product_id, "mounting_type_ar", AR_MOUNT, arabic_value, "ar")
    if gangs:
        (first,) = conn.execute(
            "SELECT source_product_id FROM source_product "
            "WHERE external_product_id = '1001'").fetchall()
        _detail(conn, first[0], "gangs_ar", AR_GANGS, "4", "ar")
        _detail(conn, first[0], "number_of_ways_ar", AR_GANGS, "12", "ar")
    conn.commit()


def _named(payload):
    """The site-named columns as (key, label), in the table's order."""
    browse = {key for key, _ in reports.BROWSE_COLUMNS}
    return [(c["key"], c["label"]) for c in payload["columns"] if c["key"] not in browse]


def _values(payload):
    """The site-named cells, keyed by SKU — the rows arrive in the query's order,
    which is the Arabic name's, and no test should care which twin sorts first."""
    return {row["sku"]: {key: row[key] for key, _ in _named(payload)}
            for row in payload["rows"]}


# ---- the pair: one promotion, both languages, one switch ----------------------

@pytest.mark.parametrize("promoted", ["mounting_type", "mounting_type_ar"])
def test_one_promoted_language_builds_the_pair_and_the_switch_carries_it(conn, promoted):
    """Promoting either code gives the switch both of the site's column names."""
    _seed(conn)
    fields.set_promotion(conn, SOURCE, promoted, True)  # what the panel's tick writes

    payload = table_payload(conn, SOURCE)

    assert _named(payload) == [("Mounting Type", "Mounting Type"), (AR_MOUNT, AR_MOUNT)]
    assert payload["bilingual"][AR_MOUNT] == "Mounting Type"
    assert _values(payload) == {
        "SKU1": {"Mounting Type": "Wall Mount", AR_MOUNT: "تركيب حائط"},
        "SKU2": {"Mounting Type": "Ceiling Mount", AR_MOUNT: "تركيب سقفي"}}


# ---- neither promoted, or one language only -----------------------------------

def test_with_neither_promoted_the_table_holds_neither_and_the_card_lists_one_fact(conn):
    """Nothing promoted: no site-named column at all (the facets left the table in
    #1835), no pair offered to the switch, and the fact the table leaves is on the
    card, which pairs the rows itself. Passes on main."""
    _seed(conn)

    payload = table_payload(conn, SOURCE)

    assert _named(payload) == []
    assert "mounting_type_ar" not in payload["bilingual"]
    assert all(row["has_details"] for row in payload["rows"])


def test_a_fact_stated_in_one_language_only_is_one_column_with_no_pair(conn):
    """The English column stays visible in both languages when it has no twin."""
    _seed(conn, arabic=False)
    fields.set_promotion(conn, SOURCE, "mounting_type", True)

    payload = table_payload(conn, SOURCE)

    assert _named(payload) == [("Mounting Type", "Mounting Type")]
    assert payload["bilingual"] == {"product_name_ar": "product_name"}
    assert _values(payload) == {"SKU1": {"Mounting Type": "Wall Mount"},
                                "SKU2": {"Mounting Type": "Ceiling Mount"}}


# ---- the latent collision: one Arabic label, two codes ------------------------

def test_one_arabic_label_over_two_codes_is_two_columns_each_with_its_own_value(conn):
    """The first column keeps the registered name. The second adds its code."""
    _seed(conn, gangs=True)
    fields.set_promotion(conn, SOURCE, "gangs_ar", True)
    fields.set_promotion(conn, SOURCE, "number_of_ways_ar", True)

    payload = table_payload(conn, SOURCE)

    second = f"{AR_GANGS} (number_of_ways_ar)"
    assert _named(payload) == [(AR_GANGS, AR_GANGS), (second, AR_GANGS)]
    assert _values(payload) == {"SKU1": {AR_GANGS: "4", second: "12"},
                                "SKU2": {AR_GANGS: "", second: ""}}


def test_hiding_one_registered_label_hides_both_columns_that_share_it(conn):
    _seed(conn, gangs=True)
    fields.set_promotion(conn, SOURCE, "gangs_ar", True)
    fields.set_promotion(conn, SOURCE, "number_of_ways_ar", True)
    fields.ensure_fields(conn, SOURCE, [AR_GANGS])
    assert fields.set_visibility(conn, SOURCE, AR_GANGS, hidden=True)

    payload = table_payload(conn, SOURCE)

    assert _named(payload) == []
    assert payload["hidden_promoted"] == [
        {"key": AR_GANGS, "label": AR_GANGS},
        {"key": f"{AR_GANGS} (number_of_ways_ar)", "label": AR_GANGS}]


def test_a_detail_coded_sku_keeps_its_own_column_and_our_sku(conn):
    _seed(conn)
    _detail_on_both(conn, "sku", "SKU", "Site A", "Site B")
    before = {row["offer_id"]: row["sku"] for row in table_payload(conn, SOURCE)["rows"]}
    fields.set_promotion(conn, SOURCE, "sku", True)

    payload = table_payload(conn, SOURCE)

    assert _named(payload) == [("SKU", "SKU")]
    assert _values(payload) == {"SKU1": {"SKU": "Site A"}, "SKU2": {"SKU": "Site B"}}
    assert {row["offer_id"]: row["sku"] for row in payload["rows"]} == before

    # Hiding our column must not hide a detail whose code happens to match it.
    fields.ensure_fields(conn, SOURCE, ["sku"])
    assert fields.set_visibility(conn, SOURCE, "sku", hidden=True)
    payload = table_payload(conn, SOURCE)
    assert _named(payload) == [("SKU", "SKU")]
    assert payload["hidden_promoted"] == []


@pytest.mark.parametrize("name", ["sku", "currency", "country"])
def test_an_empty_label_falls_back_to_the_code_without_overwriting_a_row_cell(conn, name):
    _seed(conn)
    _detail_on_both(conn, name, "", "Site A", "Site B")
    before = {row["offer_id"]: row[name] for row in table_payload(conn, SOURCE)["rows"]}
    fields.set_promotion(conn, SOURCE, name, True)

    payload = table_payload(conn, SOURCE)

    key = f"{name} ({name})"
    assert _named(payload) == [(key, name)]
    assert _values(payload) == {"SKU1": {key: "Site A"}, "SKU2": {key: "Site B"}}
    assert {row["offer_id"]: row[name] for row in payload["rows"]} == before


def test_one_label_for_both_languages_pairs_the_two_distinct_keys(conn):
    _seed(conn)
    _detail_on_both(conn, "meta_title", "Meta Title", "First", "Second")
    _detail_on_both(conn, "meta_title_ar", "Meta Title", "الأول", "الثاني", "ar")
    fields.set_promotion(conn, SOURCE, "meta_title", True)

    payload = table_payload(conn, SOURCE)

    arabic = "Meta Title (meta_title_ar)"
    assert _named(payload) == [("Meta Title", "Meta Title"), (arabic, "Meta Title")]
    assert _values(payload) == {"SKU1": {"Meta Title": "First", arabic: "الأول"},
                                "SKU2": {"Meta Title": "Second", arabic: "الثاني"}}
    assert payload["bilingual"][arabic] == "Meta Title"


# ---- Choose Columns is untouched by the pair ----------------------------------

def test_choose_columns_still_lists_the_promoted_one_and_not_its_twin(conn):
    """The promotion stores the one code he ticked (source_attribute_promotion,
    one row per code) — never the twin. The chooser keeps listing the promoted
    one as the column, so a choice can be undone, and the twin stays an offered
    detail he has not ticked."""
    _seed(conn)
    fields.set_promotion(conn, SOURCE, "mounting_type", True)

    offered = {a["attribute_code"]: a
               for a in fields.promotable_attributes(conn, SOURCE)}

    assert fields.promoted_attributes(conn, SOURCE) == {"mounting_type"}
    assert offered["mounting_type"]["promoted"] is True
    assert offered["mounting_type"]["is_column"] is True
    assert offered["mounting_type_ar"]["promoted"] is False
    assert offered["mounting_type_ar"]["is_column"] is False


# ---- a source without the shape is the payload it already was -----------------

def test_a_source_with_no_site_named_column_is_byte_for_byte_what_it_is_today(conn):
    """No attribute rows, nothing promoted: the payload carries the agreed
    columns and the fixed bilingual pairs, and nothing else — the build changes
    no byte of it. Passes on main."""
    entry = load_manifest(MANIFEST_FILE).get(SOURCE)
    result = ingest_payloads(conn, entry, [FunnelPayload(
        payload_version=PAYLOAD_VERSION, source_key=SOURCE,
        kind=ExtractKind.PRODUCT_PRICES, client="cli", scraped_at="2026-12-14T10:00:00Z",
        source_url="https://www.madar.com/products.json",
        header=list(PRODUCT_PRICES.columns),
        rows=[_row(), _row(external_product_id="1002", external_variant_id="5002",
                           external_sku="SKU2", product_name="Madar breaker 2P",
                           product_name_ar="قاطع مدار ثنائي")])])
    assert result.observations == 2, result

    payload = table_payload(conn, SOURCE)

    browse = {key for key, _ in reports.BROWSE_COLUMNS}
    assert all(c["key"] in browse for c in payload["columns"])
    assert payload["bilingual"] == {"product_name_ar": "product_name"}
    assert all("mounting_type" not in row and "mounting_type_ar" not in row
               for row in payload["rows"])
