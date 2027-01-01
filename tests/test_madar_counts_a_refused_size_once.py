"""A size the charter refused is counted once for one offer, however many pages list it.

The walk builds a product's rows on every listing page it appears on: when the catalogue
shifts mid-walk, one product repeats across a page edge (#2136). Finding 7 of #2156: the
refusal count was taken per built row, so that one offer was counted once per page and
the line said more offers lost their size than did. The line's own code names what it
counts — units.refused_sizes counts offers («N offers state ... in M categories») — and
custom_json already counts each listed product once through its `seen` set. The offer
here is the row, so magento now counts each row key once: two members of one parent stay
two offers, and the same row met again on a later page adds nothing.

His newest MADAR crawl (run 297, 2026-12-12) said «67 offers state in 13 categories»;
the count per stored run cannot be re-read from the warehouse (the refusal is held in
the aggregate line only, and the per-page journal is not mirrored there), so the size of
the correction on his data is not stated here.

Every offer quoted is a real one from his warehouse, named by its offer or product id.
The two-page listing is built: no stored run can name the products it repeated.
"""

from __future__ import annotations

import pytest

from scrapex import db as dbmod
from scrapex import localinbox
from scrapex.connectors.magento import MagentoGraphqlConnector
from scrapex.vocab import ExtractKind
from tests.test_a_product_no_longer_listed_is_marked import (
    _manifest,
    _ranged,
    _real,
    _simple,
)
from tests.test_a_size_counts_only_in_a_believed_category import (
    _COMPRESSORS,
    _Filed,
    _sized,
)


def _configurable(uid: str, children: list[str]) -> dict:
    """A ConfigurableProduct whose Specifications panel states the family's size, as
    offer 1214's compressor does: the panel's value rides every member's row."""
    product = _simple(uid)
    product.update({
        "__typename": "ConfigurableProduct",
        "custom_attributesV2": {"items": [{"code": "size", "value": "50 لتر"}]},
        "variants": [{"attributes": [], "product": _simple(child)} for child in children],
    })
    return product


# Offer 1214's tank, whose Specifications size the charter refuses in its category.
_REFUSED_ONE = ("the unit charter refused the size 1 offer states in 1 category it does "
                f"not list: {_COMPRESSORS} 1")
_REFUSED_TWO = ("the unit charter refused the size 2 offers state in 1 category it does "
                f"not list: {_COMPRESSORS} 2")


def test_a_refused_offer_listed_on_two_pages_is_counted_once():
    """The catalogue shifted mid-walk and the tank is listed on page 1 and again on page
    2 (#2136's mechanism). One offer lost its unit, and the line says one: the second
    page met the same row, not a new offer."""
    connector = MagentoGraphqlConnector(_Filed(
        [[_sized("C", "50 لتر"), _simple("A")], [_sized("C", "50 لتر")]],
        {"C": "NDQ=", "A": "NDQ="}))
    list(connector.fetch(_manifest("MADAR")))
    assert connector.size_refusals == _REFUSED_ONE


def test_two_offers_refused_once_each_count_twice():
    """The tank and a second compressor beside it, one page: two offers the gate turned
    away are two refusals. The count is per offer, never per run."""
    connector = MagentoGraphqlConnector(_Filed(
        [[_sized("C", "50 لتر"), _sized("D", "24 لتر")]],
        {"C": "NDQ=", "D": "NDQ="}))
    list(connector.fetch(_manifest("MADAR")))
    assert connector.size_refusals == _REFUSED_TWO


def test_a_parent_s_two_refused_children_are_two_offers():
    """A configurable whose panel states the size carries it on both members' rows: two
    offers were refused, and the count says two — the key is the row's, never the
    product's."""
    connector = MagentoGraphqlConnector(_Filed(
        [[_configurable("P", ["P1", "P2"])]], {"P": "NDQ="}))
    tables = list(connector.fetch(_manifest("MADAR")))
    priced = next(t for t in tables if t.kind == ExtractKind.PRODUCT_PRICES)
    assert len(priced.rows) == 2
    assert connector.size_refusals == _REFUSED_TWO


def test_a_product_refused_whole_counts_no_size_refusal():
    """A real price RANGE is refused whole: no row was built, so the gate turned no size
    away and the size line counts nothing — the walk names the product instead, on the
    other line."""
    ranged = _ranged("R")
    ranged["custom_attributesV2"] = {"items": [{"code": "size", "value": "50 لتر"}]}
    connector = MagentoGraphqlConnector(_Filed([[ranged]], {"R": "NDQ="}))
    tables = list(connector.fetch(_manifest("MADAR")))
    priced = next(t for t in tables if t.kind == ExtractKind.PRODUCT_PRICES)
    assert priced.rows == [] and priced.refused_products == ["R"]
    assert connector.size_refusals == ""


@pytest.fixture()
def warehouse(tmp_path, monkeypatch):
    monkeypatch.setattr(localinbox, "JOURNAL_DIR", tmp_path / "journal")
    conn = dbmod.connect(tmp_path / "w.db")
    dbmod.migrate(conn)
    yield conn
    conn.close()


def test_the_job_log_names_the_count_the_connector_produced(warehouse):
    """The path the engine takes: capture reads the connector's count onto the job, and
    the line logged for the two-page crawl above is the once-per-offer one."""
    fetcher = _Filed(
        [[_sized("C", "50 لتر"), _simple("A")], [_sized("C", "50 لتر")]],
        {"C": "NDQ=", "A": "NDQ="})
    result, _connector = _real(fetcher, MagentoGraphqlConnector, warehouse,
                               _manifest("MADAR"))
    assert result.ingest.status.value == "success", result.ingest.errors
    assert _REFUSED_ONE in result.ingest.notices
    assert not any("2 offers state" in notice for notice in result.ingest.notices)
