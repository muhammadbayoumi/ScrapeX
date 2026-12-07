"""Each answer the Data page reads is one function, and its route is that function.

THE LIGHT FILE STORES THESE BODIES (#1199). A reader with no engine will open a record
card, an activity tree and the dataset list from a copy the engine wrote, so the copy
must be the route's own answer rather than a second build of it. Three of them lived
inside `create_app` closures, where a second caller could only copy them:

    GET /api/offer/{source}/{id}     ->  reports.offer_card
    GET /api/taxonomy/{dataset}      ->  taxonomy.dataset_taxonomy
    the datasets the listing shows   ->  extract_service.listed_datasets / dataset_folds

Each test holds the route's bytes to the function's, as FastAPI serialises a route
with no response model, which is how the light file writes them.
"""
from __future__ import annotations

import json
import shutil
import sqlite3

import pytest

pytest.importorskip("fastapi")
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from scrapex import db as dbmod
from scrapex import features, taxonomy
from scrapex.config import MANIFEST_FILE
from scrapex.extract import service
from scrapex.features import FeatureKey, FeatureState
from scrapex.ingest import ingest_payloads
from scrapex.reports import offer_card
from scrapex.webui.app import create_app
from tests.test_an_activity_filter_reads_what_is_stored import (
    _dataset,
    _hold,
    _record,
    _tree,
)
from tests.test_ingest import make_entry, make_payload, one_row

SOURCE = "ELSEWEDYSHOP"


def _as_served(payload) -> bytes:
    """A route with no response model: `jsonable_encoder`, then `JSONResponse`."""
    return JSONResponse(content=jsonable_encoder(payload)).body


@pytest.fixture()
def db_path(tmp_path):
    """One offer, ingested twice at two prices, so its story has a change in it, and
    one stated detail, so its card's `details` is not empty."""
    path = tmp_path / "harvest.db"
    conn = dbmod.connect(path)
    dbmod.migrate(conn)
    ingest_payloads(conn, make_entry(), [make_payload(
        [one_row()], scraped_at="2026-07-16T10:00:00Z")])
    ingest_payloads(conn, make_entry(), [make_payload(
        [one_row(price="1,100.00", price_before="1,100.00")],
        scraped_at="2026-07-20T10:00:00Z")])
    # As tests/test_api_fields.py stores one: the table the card's details read.
    product = conn.execute("SELECT source_product_id FROM source_product").fetchone()[0]
    conn.execute(
        "INSERT INTO source_product_attribute (source_product_id, attribute_code, "
        " attribute_label, raw_value, attribute_group, lang, is_site_filter) "
        "VALUES (?, 'cable_gauge', 'Cable gauge', '2.5 mm', 'Specifications', 'en', 0)",
        (product,))
    conn.commit()
    conn.close()
    return path


@pytest.fixture()
def client(db_path, tmp_path):
    manifest = tmp_path / "sources.yaml"
    shutil.copy(MANIFEST_FILE, manifest)
    return TestClient(create_app(db_path, manifest_path=manifest))


def _offer_id(db_path) -> int:
    with sqlite3.connect(db_path) as conn:
        return conn.execute("SELECT offer_id FROM source_offer").fetchone()[0]


# ---- the record card ---------------------------------------------------------

def test_the_offer_route_serves_the_card_byte_for_byte(client, db_path):
    """If this fails, the card a reader opens offline is not the card the engine shows."""
    offer_id = _offer_id(db_path)
    conn = dbmod.connect(db_path)
    try:
        card = offer_card(conn, SOURCE, offer_id)
    finally:
        conn.close()

    response = client.get(f"/api/offer/{SOURCE}/{offer_id}")

    assert response.status_code == 200
    assert response.content == _as_served(card)
    assert list(card) == ["offer", "periods", "observations", "observations_total",
                          "changes", "details"]
    # NOT VACUOUS: two prices, so the story has a history and a change to compare.
    assert len(card["observations"]) == 2 and card["changes"], card


def test_the_card_holds_the_offers_own_history_readings_and_details(db_path):
    """The byte test above compares the route with this very function, so a defect
    inside the function moves both sides. Here each part is held to what was stored:
    two price periods, oldest first; two readings, newest first; one stated detail."""
    offer_id = _offer_id(db_path)
    conn = dbmod.connect(db_path)
    try:
        card = offer_card(conn, SOURCE, offer_id)
    finally:
        conn.close()

    assert card["offer"]["offer_id"] == offer_id
    assert [period["price"] for period in card["periods"]] == [1200.0, 1100.0]
    assert all("price_period_id" in period for period in card["periods"])
    assert [reading["price"] for reading in card["observations"]] == [1100.0, 1200.0]
    assert [reading["business_date"] for reading in card["observations"]] == sorted(
        (reading["business_date"] for reading in card["observations"]), reverse=True)
    assert "2.5 mm" in json.dumps(card["details"], ensure_ascii=False), card["details"]


def test_another_sources_offer_is_no_card_and_a_404(client, db_path):
    """The ownership rule moved with the card: it never confirms another source's id."""
    offer_id = _offer_id(db_path)
    conn = dbmod.connect(db_path)
    try:
        assert offer_card(conn, "GPP_ENERGY", offer_id) is None
        assert offer_card(conn, SOURCE, offer_id + 1000) is None
    finally:
        conn.close()

    assert client.get(f"/api/offer/GPP_ENERGY/{offer_id}").status_code == 404
    assert client.get(f"/api/offer/{SOURCE}/{offer_id + 1000}").status_code == 404


# ---- the activity tree -------------------------------------------------------

@pytest.fixture()
def directory(tmp_path):
    """muqawil's profile dataset: one record holding the interests tree, and a
    `licensed_activities` membership, a group his warehouse stores (8,451 rows) and
    the source declares as a table, not a tree."""
    path = tmp_path / "directory.db"
    conn = dbmod.connect(path)
    dbmod.migrate(conn)
    definition, version = _dataset(conn)
    nodes = _tree(conn)
    record = _record(conn, definition, version, "6001")
    _hold(conn, record, nodes["leaf"])
    _hold(conn, record, nodes["other"], group_key="licensed_activities")
    conn.close()
    return path


def test_the_taxonomy_route_serves_the_function_byte_for_byte(directory, tmp_path):
    manifest = tmp_path / "sources.yaml"
    shutil.copy(MANIFEST_FILE, manifest)
    client = TestClient(create_app(directory, manifest_path=manifest))
    conn = dbmod.connect(directory)
    try:
        answer = taxonomy.dataset_taxonomy(conn, "contractor_profiles")
        tree = taxonomy.group_tree(conn, "interests")
        table_group = taxonomy.group_tree(conn, "licensed_activities")
    finally:
        conn.close()

    response = client.get("/api/taxonomy/contractor_profiles")

    assert response.status_code == 200
    assert response.content == _as_served(answer)
    # Only the group declared as a tree. `licensed_activities` stores a scheme too,
    # and it is a table, so it never reaches the filter control.
    assert answer == {"dataset_key": "contractor_profiles", "groups": [tree]}
    assert tree["scheme"] is not None
    assert table_group["scheme"] is not None, (
        "the fixture no longer stores the table group, so this proves nothing")


def test_a_declared_tree_that_stores_nothing_is_left_out(tmp_path):
    """`interests` is declared as a tree, and an empty warehouse holds no scheme for it.
    A group with no scheme would draw an empty filter control."""
    conn = dbmod.connect(tmp_path / "empty.db")
    dbmod.migrate(conn)
    try:
        assert taxonomy.dataset_taxonomy(conn, "contractor_profiles") == {
            "dataset_key": "contractor_profiles", "groups": []}
    finally:
        conn.close()


def test_a_dataset_with_no_vocabulary_answers_no_groups(directory):
    conn = dbmod.connect(directory)
    try:
        assert taxonomy.dataset_taxonomy(conn, "contractors") == {
            "dataset_key": "contractors", "groups": []}
    finally:
        conn.close()


# ---- the dataset list and its folds ------------------------------------------

def _two_datasets_and_a_link(conn, *, status="confirmed", cardinality="one_to_one"):
    definition, _version = _dataset(conn)  # contractor_profiles, on muqawil_org
    source = conn.execute(
        "SELECT source_id FROM dataset_definition WHERE dataset_definition_id = ?",
        (definition,)).fetchone()[0]
    parent = conn.execute(
        "INSERT INTO dataset_definition "
        "  (source_id, dataset_key, original_name, dataset_kind, discovery_method) "
        "VALUES (?, 'contractors', 'Contractors', 'table', 'repeating_dom') "
        "RETURNING dataset_definition_id", (source,)).fetchone()[0]
    conn.execute(
        "INSERT INTO dataset_relationship (source_id, relationship_key, "
        "  parent_dataset_id, child_dataset_id, cardinality, review_status) "
        "VALUES (?, 'profile_of', ?, ?, ?, ?)",
        (source, parent, definition, cardinality, status))
    conn.commit()


def test_the_list_names_every_live_dataset_with_its_site(tmp_path):
    conn = dbmod.connect(tmp_path / "list.db")
    dbmod.migrate(conn)
    try:
        _two_datasets_and_a_link(conn)
        listed = service.listed_datasets(conn)
    finally:
        conn.close()

    assert sorted((row["site_key"], row["dataset_key"]) for row in listed) == [
        ("muqawil_org", "contractor_profiles"), ("muqawil_org", "contractors")]


def test_a_dataset_counts_only_its_active_rows_and_an_empty_one_counts_none(
        tmp_path):
    """The number on the dataset's card. A record the site stopped publishing is
    marked `unavailable` (`sightings.mark_unavailable`), stays on the table, and is not
    counted; a dataset with no rows reads 0, never the 1 a `count(*)` over the outer
    join would give."""
    path = tmp_path / "counts.db"
    conn = dbmod.connect(path)
    dbmod.migrate(conn)
    try:
        _two_datasets_and_a_link(conn, status="suggested")  # two cards, no fold
        definition, version = conn.execute(
            "SELECT d.dataset_definition_id, v.schema_version_id "
            "FROM dataset_definition AS d JOIN dataset_schema_version AS v "
            "ON v.dataset_definition_id = d.dataset_definition_id "
            "WHERE d.dataset_key = 'contractor_profiles'").fetchone()
        for cid in ("8001", "8002", "8003"):
            _record(conn, definition, version, cid)
        conn.execute("UPDATE generic_record SET status = 'unavailable' "
                     "WHERE record_key = 'key-8003'")
        conn.commit()
        counted = {row["dataset_key"]: row["rows"]
                   for row in service.listed_datasets(conn)}
    finally:
        conn.close()

    assert counted == {"contractor_profiles": 2, "contractors": 0}
    manifest = tmp_path / "sources.yaml"
    shutil.copy(MANIFEST_FILE, manifest)
    listed = TestClient(create_app(path, manifest_path=manifest)).get(
        "/api/sources").json()["sources"]
    assert {row["source_key"]: row["observations"] for row in listed
            if row.get("kind") == "dataset"} == counted


def test_a_retired_dataset_is_not_listed_and_its_live_link_folds_nothing(tmp_path):
    """No writer sets `dataset_definition.valid_to` yet. Listed, a retired dataset
    would draw a card over a table its resolver (`dataset_schema_fields`) no longer
    finds. And the first writer may retire the dataset and leave its link live, so the
    link must then fold nothing: `_dataset_listing` looks every folded child up among
    the listed rows, and a retired one is not among them."""
    conn = dbmod.connect(tmp_path / "retired.db")
    dbmod.migrate(conn)
    try:
        _two_datasets_and_a_link(conn)
        conn.execute("UPDATE dataset_definition "
                     "SET valid_to = strftime('%Y-%m-%dT%H:%M:%SZ','now') "
                     "WHERE dataset_key = 'contractor_profiles'")
        conn.commit()
        keys = [row["dataset_key"] for row in service.listed_datasets(conn)]
        folds = service.dataset_folds(conn, keys)
    finally:
        conn.close()

    assert keys == ["contractors"]
    assert folds == {}


def test_the_list_reads_its_rows_by_position_whatever_the_row_factory(tmp_path):
    """Both production connections hand back `sqlite3.Row`, which answers to a name as
    well as a position, so a read by name would pass every other test in this file. A
    plain connection hands back tuples, and only a read by position survives one."""
    path = tmp_path / "plain.db"
    conn = dbmod.connect(path)
    dbmod.migrate(conn)
    try:
        _two_datasets_and_a_link(conn)
        by_row = service.listed_datasets(conn)
    finally:
        conn.close()
    plain = sqlite3.connect(path)
    try:
        assert plain.row_factory is None
        by_tuple = service.listed_datasets(plain)
    finally:
        plain.close()

    assert by_tuple == by_row
    assert sorted(row["dataset_key"] for row in by_row) == [
        "contractor_profiles", "contractors"]


def test_the_list_is_empty_when_the_catalogue_is_switched_off(tmp_path, monkeypatch):
    """The flag gates the advertisement, and this list is it."""
    monkeypatch.setattr(features, "_FEATURES", tuple(
        FeatureState(one.key, False, one.stage, one.detail)
        if one.key == FeatureKey.GENERIC_DATASET_CATALOG else one
        for one in features._FEATURES))
    assert features.is_enabled(FeatureKey.GENERIC_DATASET_CATALOG) is False
    conn = dbmod.connect(tmp_path / "off.db")
    dbmod.migrate(conn)
    try:
        _two_datasets_and_a_link(conn)
        assert service.listed_datasets(conn) == []
    finally:
        conn.close()


@pytest.mark.parametrize(("status", "cardinality", "folds"), [
    ("confirmed", "one_to_one", {"contractor_profiles": "contractors"}),
    ("suggested", "one_to_one", {}),
    ("confirmed", "one_to_many", {}),
])
def test_only_a_confirmed_one_to_one_link_folds_a_card(tmp_path, status, cardinality, folds):
    conn = dbmod.connect(tmp_path / "folds.db")
    dbmod.migrate(conn)
    try:
        _two_datasets_and_a_link(conn, status=status, cardinality=cardinality)
        keys = [row["dataset_key"] for row in service.listed_datasets(conn)]
        assert service.dataset_folds(conn, keys) == folds
    finally:
        conn.close()


def test_a_retired_link_folds_no_card(tmp_path):
    """No writer sets `dataset_relationship.valid_to` yet. A retired link no longer
    holds, and folding on it would hide a card behind it."""
    conn = dbmod.connect(tmp_path / "unlinked.db")
    dbmod.migrate(conn)
    try:
        _two_datasets_and_a_link(conn)
        conn.execute("UPDATE dataset_relationship "
                     "SET valid_to = strftime('%Y-%m-%dT%H:%M:%SZ','now')")
        conn.commit()
        keys = [row["dataset_key"] for row in service.listed_datasets(conn)]
        folds = service.dataset_folds(conn, keys)
    finally:
        conn.close()

    # Both ends are listed, so only the link's own `valid_to` can stop the fold.
    assert sorted(keys) == ["contractor_profiles", "contractors"]
    assert folds == {}


@pytest.mark.parametrize("shape", [list, dict.fromkeys, iter],
                         ids=["list", "dict", "iterator"])
def test_the_listed_keys_fold_the_same_from_any_iterable(tmp_path, shape):
    """`_dataset_listing` passes its rows keyed by dataset and these tests pass a list.
    `Iterable[str]` promises an iterator too, which can be read only once."""
    conn = dbmod.connect(tmp_path / "shapes.db")
    dbmod.migrate(conn)
    try:
        _two_datasets_and_a_link(conn)
        folds = service.dataset_folds(conn, shape(["contractor_profiles", "contractors"]))
    finally:
        conn.close()

    assert folds == {"contractor_profiles": "contractors"}


def test_one_key_alone_is_refused_rather_than_split_into_letters(tmp_path):
    """A `str` is an `Iterable[str]` too: it iterates its characters. One key passed
    where the listed keys belong folded nothing and said nothing."""
    conn = dbmod.connect(tmp_path / "one.db")
    dbmod.migrate(conn)
    try:
        _two_datasets_and_a_link(conn)
        with pytest.raises(TypeError, match="not one key"):
            service.dataset_folds(conn, "contractors")
    finally:
        conn.close()


def test_a_child_that_is_itself_a_parent_keeps_its_card(tmp_path):
    conn = dbmod.connect(tmp_path / "deep.db")
    dbmod.migrate(conn)
    try:
        _two_datasets_and_a_link(conn)
        # contractors is now a child as well as a parent.
        source = conn.execute("SELECT source_id FROM source_site").fetchone()[0]
        top = conn.execute(
            "INSERT INTO dataset_definition "
            "  (source_id, dataset_key, original_name, dataset_kind, discovery_method) "
            "VALUES (?, 'firms', 'Firms', 'table', 'repeating_dom') "
            "RETURNING dataset_definition_id", (source,)).fetchone()[0]
        middle = conn.execute(
            "SELECT dataset_definition_id FROM dataset_definition "
            "WHERE dataset_key = 'contractors'").fetchone()[0]
        conn.execute(
            "INSERT INTO dataset_relationship (source_id, relationship_key, "
            "  parent_dataset_id, child_dataset_id, cardinality, review_status) "
            "VALUES (?, 'listing_of', ?, ?, 'one_to_one', 'confirmed')",
            (source, top, middle))
        conn.commit()
        keys = [row["dataset_key"] for row in service.listed_datasets(conn)]
        folds = service.dataset_folds(conn, keys)
    finally:
        conn.close()

    assert folds == {"contractor_profiles": "contractors"}


@pytest.mark.parametrize("listed", [["contractor_profiles"], ["contractors"]],
                         ids=["parent-unlisted", "child-unlisted"])
def test_a_link_to_a_dataset_that_is_not_listed_folds_nothing(tmp_path, listed):
    """Either end. A child folded under a parent that has no card would have none
    either, and a folded child that has no card is one `_dataset_listing` cannot look
    up."""
    conn = dbmod.connect(tmp_path / "unlisted.db")
    dbmod.migrate(conn)
    try:
        _two_datasets_and_a_link(conn)
        assert service.dataset_folds(conn, listed) == {}
    finally:
        conn.close()
