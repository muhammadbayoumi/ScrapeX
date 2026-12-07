"""A walk meets every product its site states, counted once, by one rule (#2136, #2138).

Four connectors read a total the site states: custom_json (SIKAEGSHOP), hybris (MASDAR),
woocommerce (SAMEHGABRIEL) and magento (MADAR). Each reaches the last page the site states,
and then `base.census_met` decides whether the walk met every product: every page must state
the same total, and the distinct ids the walk met must equal it. A product moved across a
page edge mid-walk repeats on one page and is never met on the other (#1917), one removed
from a page already read lowers the total every later page states (#1841), and a product
listed with no id could be any product, so it proves nothing (#2138). Magento reads its total
from the listing query it already sends; no request is added.

Every run says how close it came, «met N of M stated», in its job log at INFO, proven or
not (his ruling on #2136). A resume skips the pages its paused attempt read, so its count
says so rather than read as products missing.
"""
from __future__ import annotations

import pytest

from scrapex import capture as capmod
from scrapex import db as dbmod
from scrapex import localinbox
from scrapex.connectors import custom_json as custom_json_mod
from scrapex.connectors import magento as magento_mod
from scrapex.connectors import shopify as shopify_mod
from scrapex.connectors.base import CrawlInterrupted, census_met
from scrapex.connectors.custom_json import CustomJsonConnector
from scrapex.connectors.hybris import HybrisOccConnector
from scrapex.connectors.magento import MagentoGraphqlConnector
from scrapex.connectors.shopify import ShopifyConnector
from scrapex.connectors.woocommerce import WooCommerceConnector
from scrapex.jobs import create_job, get_job, job_logs, run_job_once
from tests import test_hybris as hybris_fx
from tests import test_woocommerce as woo_fx
from tests.test_a_product_no_longer_listed_is_marked import (
    _JsonFetcher,
    _JsonResponse,
    _magento_entry,
    _MagentoFetcher,
    _manifest,
    _ranged,
    _real,
    _sika,
    _sika_entry,
    _simple,
)
from tests.test_each_family_proves_a_complete_crawl import (
    _occ,
    _OccShifting,
    _shop,
    _Shopify,
    _StoreShifting,
    _woo,
)
from tests.test_ingest import make_payload, one_row

NOT_PROVEN = ("this run did not prove the listing complete, so no product was marked as no "
              "longer listed")


@pytest.fixture()
def warehouse(tmp_path, monkeypatch):
    monkeypatch.setattr(localinbox, "JOURNAL_DIR", tmp_path / "journal")
    path = tmp_path / "w.db"
    conn = dbmod.connect(path)
    dbmod.migrate(conn)
    yield path, conn
    conn.close()


# ---- the one rule ----------------------------------------------------------------

@pytest.mark.parametrize(("met", "stated", "verdict"), [
    (["1", "2", "3"], 3, (True, "met 3 of 3 stated")),
    (["1", "2", "3"], 4, (False, "met 3 of 4 stated")),
    (["1", "2", "2", "3"], 4, (False, "met 3 of 4 stated")),
    (["1", "2", "3", "4"], 3, (False, "met 4 of 3 stated")),
    ([], 5, (False, "met 0 of 5 stated")),
    (["1", "2", "3"], "3", (True, "met 3 of 3 stated")),
    (["1", "2", "3"], " 3 ", (True, "met 3 of 3 stated")),
    (["1", "2", "3"], "003", (True, "met 3 of 3 stated")),
], ids=["every product met", "one short of the total", "a repeat across a page edge",
        "more than the total", "nothing met", "a total in a header", "a header with spaces",
        "leading zeros"])
def test_a_walk_is_proven_only_when_its_distinct_named_ids_equal_the_total(met, stated, verdict):
    assert census_met(met, [stated]) == verdict


NAMELESS = "listed with no id, which could be any product"


@pytest.mark.parametrize(("met", "stated", "verdict"), [
    (["1", "", "3"], 3, (False, f"met 2 of 3 stated, and 1 {NAMELESS}")),
    (["1", "", "", "3"], 3, (False, f"met 2 of 3 stated, and 2 {NAMELESS}")),
    (["1", "", "3"], 2, (False, f"met 2 of 2 stated, and 1 {NAMELESS}")),
    (["", ""], 0, (False, f"met 0 of 0 stated, and 2 {NAMELESS}")),
    (["1", None], 1, (False, f"met 1 of 1 stated, and 1 {NAMELESS}")),
], ids=["the total counts it too", "two of them", "the total counts only the named",
        "a total of 0", "an id that is None"])
def test_a_product_listed_with_no_id_proves_nothing(met, stated, verdict):
    """It could be any product: one the total counts, or one the total leaves out (#2138).
    The other census rules decide the same: jsonld's `census_proven`, shopify's `unnamed`."""
    assert census_met(met, [stated]) == verdict


def test_an_id_of_spaces_is_an_id_as_the_row_builder_stores_it():
    """`rowspec.py:376` calls only "" missing, so a " " id lands as a product under it."""
    assert census_met(["1", " "], [2]) == (True, "met 2 of 2 stated")


@pytest.mark.parametrize(("totals", "line"), [
    ([], "met 1, and the site stated no total to check it against; 1 listed with no id"),
    ([1, None], ("met 1, and 1 of the 2 pages read stated no total to check it against; "
                 "1 listed with no id")),
    ([1, 2], ("met 1, and the pages read stated different totals, from 1 to 2; "
              "1 listed with no id")),
], ids=["no total stated", "a page states none", "the pages disagree"])
def test_every_line_names_the_products_listed_with_no_id(totals, line):
    assert census_met(["1", ""], totals) == (False, line)


@pytest.mark.parametrize("stated", [
    None, "", "   ", True, False, 2.0, "2.0", -2, "-2", "+2", "two", "٢", "²", [2], {"n": 2},
], ids=["absent", "empty", "blank", "true", "false", "a float", "a float in text",
        "negative", "negative in text", "signed", "a word", "an Arabic-Indic digit",
        "a superscript digit", "a list", "an object"])
def test_a_total_not_written_in_digits_proves_nothing(stated):
    """A boolean is an int to Python, and `str.isdigit` accepts digits `int` cannot read."""
    assert census_met(["1", "2"], [stated]) == (
        False, "met 2, and the site stated no total to check it against")


def test_the_ids_may_arrive_as_a_generator():
    """custom_json hands them over as it reads them."""
    assert census_met((pid for pid in ("1", "2", "2")), [2]) == (True, "met 2 of 2 stated")


# ---- every page must state the same total ---------------------------------------------
# A product removed from a page already read lowers the total every later page states, and
# the walk, having missed the product it shifted across the edge, meets exactly that many.

@pytest.mark.parametrize(("totals", "verdict"), [
    ([3, 3, 3], (True, "met 3 of 3 stated")),
    (["3", 3, " 003 "], (True, "met 3 of 3 stated")),
    ([4, 3], (False, "met 3, and the pages read stated different totals, from 3 to 4")),
    ([3, 2, 3], (False, "met 3, and the pages read stated different totals, from 2 to 3")),
    ([2, 3, 4], (False, "met 3, and the pages read stated different totals, from 2 to 4")),
    ([3, 3, 4], (False, "met 3, and the pages read stated different totals, from 3 to 4")),
    ([3, None], (False, "met 3, and 1 of the 2 pages read stated no total to check it against")),
    ([None, 3, ""], (False, "met 3, and 2 of the 3 pages read stated no total to check it "
                            "against")),
    ([None, None], (False, "met 3, and the site stated no total to check it against")),
    ([], (False, "met 3, and the site stated no total to check it against")),
], ids=["every page the same", "the same total written three ways",
        "a product removed from a page already read", "a total that dips on a middle page",
        "a total that grows", "only the last page states a new total",
        "the last page states none", "two of three state none",
        "no page states one", "no page read"])
def test_every_page_must_state_the_same_total(totals, verdict):
    assert census_met(["1", "2", "3"], totals) == verdict


# ---- every caller, by the same rule ------------------------------------------------
# A page is a list of products: "2" is listed and priced, "~2" is listed and unpriced, so the
# walk refuses it and it is still on the site, and "" is listed with no id, and unpriced, so
# it gives no row a later step could file under an empty id.

def _sika_one(i):
    if not i:
        return {**_sika(9, price=0), "product_id": None}
    return _sika(int(i.lstrip("~")), price=0 if i.startswith("~") else 10)


def _per_page(stated, pages):
    """One total that every page states, or a list of the total each page states."""
    return stated if isinstance(stated, list) else [stated] * len(pages)


class _JsonShifting(_JsonFetcher):
    """Each page states its own pagination.total: the catalogue changed while the walk read it."""

    def __init__(self, pages, totals):
        super().__init__(pages, total=None)
        self.totals = totals

    def get(self, url, **kwargs):
        answer = super().get(url, **kwargs)
        page = int(url.rsplit("page=", 1)[1]) if "page=" in url else 1
        answer.json()["pagination"]["total"] = self.totals[page - 1]
        return answer


def _sika_walk(pages, stated):
    connector = CustomJsonConnector(
        _JsonShifting([[_sika_one(i) for i in page] for page in pages], _per_page(stated, pages)))
    list(connector.fetch(_sika_entry()))
    return connector


def _masdar_walk(pages, stated):
    listed = [[_occ(i.lstrip("~"), price=None if i.startswith("~") or not i else 25.5)
               for i in page] for page in pages]
    connector = HybrisOccConnector(_OccShifting(listed, _per_page(stated, pages)))
    list(connector.fetch(hybris_fx.make_entry()))
    return connector


def _woo_one(i):
    if not i:
        return {**_woo(9, price="0"), "id": None}
    return _woo(int(i.lstrip("~")), price="0" if i.startswith("~") else "100000")


def _woo_walk(pages, stated):
    # A page that states no total answers X-WP-Total "None", which is no number either.
    connector = WooCommerceConnector(
        _StoreShifting([[_woo_one(i) for i in page] for page in pages], _per_page(stated, pages)))
    list(connector.fetch(woo_fx.make_entry()))
    return connector


class _MagentoShifting(_MagentoFetcher):
    """Each listing page states its own total_count, or none: the catalogue changed while the
    walk read it."""

    def __init__(self, pages, totals):
        super().__init__(pages)
        self.totals = totals

    def post(self, url, json=None, **kwargs):
        answer = super().post(url, json=json, **kwargs)
        listing = (answer.json().get("data") or {}).get("products") or {}
        if "total_count" in listing:
            total = self.totals[(json or {}).get("variables", {}).get("currentPage", 1) - 1]
            if total is None:
                del listing["total_count"]
            else:
                listing["total_count"] = total
        return answer


def _madar_walk(pages, stated):
    # A real price range is what madar's walk refuses.
    listed = [[_simple(i) if i and not i.startswith("~") else _ranged(i.lstrip("~"))
               for i in page] for page in pages]
    connector = MagentoGraphqlConnector(_MagentoShifting(listed, _per_page(stated, pages)))
    list(connector.fetch(_magento_entry()))
    return connector


WALKS = {"custom_json": _sika_walk, "hybris": _masdar_walk, "woocommerce": _woo_walk,
         "magento": _madar_walk}


@pytest.mark.parametrize("family", WALKS)
@pytest.mark.parametrize(("pages", "stated", "verdict"), [
    ([["1", "2"], ["3"]], 3, (True, "met 3 of 3 stated")),
    ([["1", "2"], ["3"]], 4, (False, "met 3 of 4 stated")),
    ([["1", "2"], ["2", "3"]], 4, (False, "met 3 of 4 stated")),
    ([["1", "2"], ["3"]], 2, (False, "met 3 of 2 stated")),
    ([["1", "~2"], ["3"]], 3, (True, "met 3 of 3 stated")),
    ([["1", ""], ["3"]], 3, (False, f"met 2 of 3 stated, and 1 {NAMELESS}")),
    ([["1", ""], ["3"]], 2, (False, f"met 2 of 2 stated, and 1 {NAMELESS}")),
    ([["", ""]], 0, (False, f"met 0 of 0 stated, and 2 {NAMELESS}")),
    ([["1", "2"], ["3"]], None, (False, "met 3, and the site stated no total to check it against")),
], ids=["every product met", "one short of the total", "a repeat across a page edge",
        "more met than the total", "a product it refused is still met",
        "a product with no id", "a product with no id the total leaves out",
        "a total of 0 and two products with no id", "no total stated"])
def test_every_caller_proves_its_walk_by_the_one_rule(family, pages, stated, verdict):
    connector = WALKS[family](pages, stated)
    assert (connector.census_proven, connector.census_count) == verdict


@pytest.mark.parametrize("family", WALKS)
@pytest.mark.parametrize(("pages", "totals", "verdict"), [
    ([["1", "2"], ["4"]], [4, 3],
     (False, "met 3, and the pages read stated different totals, from 3 to 4")),
    ([["1", "2"], ["4", "5"], ["6", "7"]], [6, 5, 6],
     (False, "met 6, and the pages read stated different totals, from 5 to 6")),
    ([["1", "2"], ["3"]], [3, None],
     (False, "met 3, and 1 of the 2 pages read stated no total to check it against")),
    ([["1", "2"], ["3", "4"], ["5", "6"]], [6, 6, 6], (True, "met 6 of 6 stated")),
    ([["1", "2", "3"], ["5", "6", "7"], ["7", "8"]], [7, 7, 8],
     (False, "met 7, and the pages read stated different totals, from 7 to 8")),
], ids=["a product removed from a page already read", "a total that dips on a middle page",
        "a page that states no total", "every page states the same total",
        "only the last page states a new total"])
def test_every_caller_hands_over_the_total_every_page_stated(family, pages, totals, verdict):
    """Each walk that disagrees met as many products as some page states while one still
    listed went unmet. In the first two, 3 left page one's edge when 2 was removed. In the
    last (#2144 item 7), 2 left and 8 arrived before page two, so 4 crossed page one's edge,
    then a product arriving before the last page pushed 7 onto it: the walk met the 7 its
    first pages state, and only the last page's new total shows it."""
    connector = WALKS[family](pages, totals)
    assert (connector.census_proven, connector.census_count) == verdict


def test_custom_json_proves_nothing_when_its_page_cap_stopped_the_walk(monkeypatch):
    """The runaway cap stopped the walk short of the last page the API states. Meeting
    the total then proves nothing: the API's own figures disagree with each other."""
    monkeypatch.setattr(custom_json_mod, "_MAX_PAGES", 2)
    connector = CustomJsonConnector(
        _JsonFetcher([[_sika(1), _sika(2)], [_sika(3)], [_sika(4)]], total=3))
    list(connector.fetch(_sika_entry()))
    assert (connector.census_proven, connector.census_count) == (False, "met 3 of 3 stated")


@pytest.mark.parametrize("family", WALKS)
def test_nothing_is_counted_before_the_walk(family):
    assert {"custom_json": CustomJsonConnector, "hybris": HybrisOccConnector,
            "woocommerce": WooCommerceConnector,
            "magento": MagentoGraphqlConnector}[family].census_count == ""


class _Recording(_MagentoFetcher):
    def __init__(self, pages):
        super().__init__(pages)
        self.sent: list[str] = []

    def post(self, url, json=None, **kwargs):
        self.sent.append((json or {}).get("query", ""))
        return super().post(url, json=json, **kwargs)


def test_magento_reads_its_total_from_the_listing_query_it_already_sends():
    """#2136: no request is added for it. Only the listing pages ask total_count."""
    fetcher = _Recording([[_simple("A"), _simple("B")], [_simple("C")]])
    connector = MagentoGraphqlConnector(fetcher)
    list(connector.fetch(_magento_entry()))
    assert connector.census_count == "met 3 of 3 stated"
    asked = [query for query in fetcher.sent if "total_count" in query]
    assert asked == [magento_mod._QUERY, magento_mod._QUERY], "one per listing page, no more"
    assert "total_count" in magento_mod._QUERY_ENRICHED


def test_magento_proves_nothing_when_its_last_stated_page_was_not_reached():
    """Every product met, and the walk still stopped at an empty page before the last."""
    connector = MagentoGraphqlConnector(_MagentoFetcher([[_simple("A")], []], total=1))
    list(connector.fetch(_magento_entry()))
    assert (connector.census_proven, connector.census_count) == (False, "met 1 of 1 stated")


# ---- capture writes the line, proven or not -------------------------------------------

class _SikaDetails(_JsonShifting):
    """The listing, and the product page custom_json reads for each listed product."""

    def get(self, url, **kwargs):
        last = url.rstrip("/").split("/")[-1]
        if last.isdigit():
            return _JsonResponse(_sika(int(last)))
        return super().get(url, **kwargs)


EVERY = [["1", "2"], ["3"]]

# Each fetcher takes the total each of EVERY's two pages states.
SOURCES = {
    "SIKAEGSHOP": (CustomJsonConnector,
                   lambda totals: _SikaDetails([[_sika(int(i)) for i in p] for p in EVERY],
                                               totals)),
    "MASDAR": (HybrisOccConnector,
               lambda totals: _OccShifting([[_occ(i) for i in p] for p in EVERY], totals)),
    "SAMEHGABRIEL": (WooCommerceConnector,
                     lambda totals: _StoreShifting([[_woo(int(i)) for i in p] for p in EVERY],
                                                   totals)),
    "MADAR": (MagentoGraphqlConnector,
              lambda totals: _MagentoShifting([[_simple(i) for i in p] for p in EVERY], totals)),
}


@pytest.mark.parametrize("key", SOURCES)
def test_a_proven_run_says_it_met_every_product_stated(warehouse, key):
    _path, conn = warehouse
    connector_cls, fetcher = SOURCES[key]
    result, connector = _real(fetcher([3, 3]), connector_cls, conn, _manifest(key))
    assert result.ingest.status.value == "success", result.ingest.errors
    assert connector.census_proven is True
    assert "met 3 of 3 stated" in result.ingest.notices
    assert NOT_PROVEN not in result.ingest.notices


@pytest.mark.parametrize("key", SOURCES)
def test_a_run_one_short_says_by_how_much(warehouse, key):
    _path, conn = warehouse
    connector_cls, fetcher = SOURCES[key]
    result, connector = _real(fetcher([4, 4]), connector_cls, conn, _manifest(key))
    assert connector.census_proven is False
    assert "met 3 of 4 stated" in result.ingest.notices
    assert NOT_PROVEN in result.ingest.notices


@pytest.mark.parametrize("key", SOURCES)
def test_a_run_whose_pages_stated_different_totals_says_so(warehouse, key):
    """Every product met, and the pages stated 4, then 3: one left mid-walk."""
    _path, conn = warehouse
    connector_cls, fetcher = SOURCES[key]
    result, connector = _real(fetcher([4, 3]), connector_cls, conn, _manifest(key))
    assert connector.census_proven is False
    assert ("met 3, and the pages read stated different totals, from 3 to 4"
            in result.ingest.notices)
    assert NOT_PROVEN in result.ingest.notices


FETCHERS = {"SIKAEGSHOP": _SikaDetails, "MASDAR": _OccShifting, "SAMEHGABRIEL": _StoreShifting,
            "MADAR": _MagentoShifting}


def _listed(key, i):
    """Product i as each source lists it, priced; "" is listed with no id, and unpriced."""
    if key == "SIKAEGSHOP":
        return _sika(int(i)) if i else _sika_one("")
    if key == "MASDAR":
        return _occ(i) if i else _occ("", price=None)
    if key == "SAMEHGABRIEL":
        return _woo(int(i)) if i else _woo_one("")
    return _simple(i) if i else _ranged("")


def _listing(key, pages, stated):
    return FETCHERS[key]([[_listed(key, i) for i in page] for page in pages],
                         [stated] * len(pages))


def _stored(conn, key):
    """Each stored product's status, and how many removed or returned events there are."""
    statuses = dict(conn.execute(
        "SELECT sp.external_product_id, sp.status FROM source_product sp "
        "JOIN source_site ss ON ss.source_id = sp.source_id WHERE ss.source_key = ?", (key,)))
    events = conn.execute(
        "SELECT COUNT(*) FROM change_event ce "
        "JOIN source_product sp ON sp.source_product_id = ce.source_product_id "
        "JOIN source_site ss ON ss.source_id = sp.source_id "
        "WHERE ss.source_key = ? AND ce.change_type IN ('removed', 'returned')",
        (key,)).fetchone()[0]
    return statuses, events


@pytest.mark.parametrize("key", SOURCES)
def test_a_product_listed_with_no_id_marks_nothing_when_the_total_leaves_it_out(warehouse, key):
    """The seed walk lists 1-6. The next lists 1-5 and a sixth served with no id and unpriced,
    and every page states 5: the total counts only the products named. The nameless one could
    be 6, still listed, so the walk proves nothing and 6 is not marked (#2138)."""
    _path, conn = warehouse
    connector_cls = SOURCES[key][0]
    seeded, connector = _real(_listing(key, [["1", "2", "3"], ["4", "5", "6"]], 6),
                              connector_cls, conn, _manifest(key))
    assert connector.census_proven is True, seeded.ingest.notices
    before = _stored(conn, key)
    statuses, events = before
    assert (len(statuses), set(statuses.values()), events) == (6, {"active"}, 0), before

    result, connector = _real(_listing(key, [["1", "2", "3"], ["4", "5", ""]], 5),
                              connector_cls, conn, _manifest(key))

    assert connector.census_proven is False
    assert f"met 5 of 5 stated, and 1 {NAMELESS}" in result.ingest.notices
    assert NOT_PROVEN in result.ingest.notices
    assert _stored(conn, key) == before, "no product marked, and none came back"


@pytest.mark.parametrize(("total", "line"),[(3, "met 3 of 3 stated"), (4, "met 3 of 4 stated")],
                         ids=["proven", "one short"])
def test_every_run_says_it_in_its_job_log_at_info(warehouse, monkeypatch, total, line):
    """The path the engine takes: the job loop logs what capture said."""
    _path, conn = warehouse
    fetcher = SOURCES["SIKAEGSHOP"][1]([total, total])
    fetcher.requests_count = 0
    connector = CustomJsonConnector(fetcher)
    monkeypatch.setattr(capmod, "build_connector",
                        lambda entry, rules, crawl=None: (connector, fetcher))
    ref = create_job(conn, ["SIKAEGSHOP"])

    run_job_once(conn, ref, {"SIKAEGSHOP": _manifest("SIKAEGSHOP")})

    logged = [(e["level"], e["source_key"]) for e in job_logs(conn, ref) if e["message"] == line]
    assert logged == [("info", "SIKAEGSHOP")]


def test_a_family_that_states_no_total_writes_no_count(warehouse, monkeypatch):
    """shopify proves its walk with no stated total (#1841), so it has no count to say.
    An empty line in the job log would read as a broken entry."""
    _path, conn = warehouse
    monkeypatch.setattr(shopify_mod, "PAGE_SIZE", 2)
    result, connector = _real(_Shopify([[_shop(1), _shop(2)], [_shop(3)]]), ShopifyConnector,
                              conn, _manifest("ELSEWEDYSHOP"))
    assert result.ingest.status.value == "success", result.ingest.errors
    assert connector.census_proven is True
    assert "" not in result.ingest.notices
    assert not [note for note in result.ingest.notices if note.startswith("met ")]


# ---- a resume counts only what it read --------------------------------------------------

class _PausedOnPageTwo(_MagentoFetcher):
    def post(self, url, json=None, **kwargs):
        if (json or {}).get("variables", {}).get("currentPage") == 2:
            raise CrawlInterrupted("pause")
        return super().post(url, json=json, **kwargs)


def _job(conn, key) -> int:
    return get_job(conn, create_job(conn, [key]))["job_id"]


def test_a_resume_says_its_count_covers_only_the_pages_it_read(warehouse):
    _path, conn = warehouse
    entry = _manifest("MADAR")
    job_id = _job(conn, "MADAR")
    pages = [[_simple("A"), _simple("B")], [_simple("C")]]
    with pytest.raises(CrawlInterrupted):
        _real(_PausedOnPageTwo(pages), MagentoGraphqlConnector, conn, entry, job_id=job_id)

    result, connector = _real(_MagentoFetcher(pages), MagentoGraphqlConnector, conn, entry,
                              job_id=job_id, resume=True)

    assert connector.skip_tokens == {"page-1"}
    assert ("this resume counted only the pages the paused attempt had not read: "
            "met 1 of 3 stated") in result.ingest.notices
    assert "met 1 of 3 stated" not in result.ingest.notices, "said bare, it reads as two gone"


def test_a_resume_with_nothing_journaled_counts_the_whole_walk(warehouse):
    _path, conn = warehouse
    result, _connector = _real(_MagentoFetcher([[_simple("A"), _simple("B")], [_simple("C")]]),
                               MagentoGraphqlConnector, conn, _manifest("MADAR"),
                               job_id=_job(conn, "MADAR"), resume=True)
    assert "met 3 of 3 stated" in result.ingest.notices


def test_a_resume_by_a_connector_that_cannot_skip_counts_the_whole_walk(warehouse):
    """custom_json cannot skip a page, so capture drops the journal and it walks whole."""
    _path, conn = warehouse
    payload = make_payload([one_row()]).model_copy(update={"source_key": "SIKAEGSHOP"})
    localinbox.write_payload(localinbox.JOURNAL_DIR, payload, token="page-1")
    assert localinbox.list_tokens(localinbox.JOURNAL_DIR, "SIKAEGSHOP") == {"page-1"}
    connector_cls, fetcher = SOURCES["SIKAEGSHOP"]

    result, _connector = _real(fetcher([3, 3]), connector_cls, conn, _manifest("SIKAEGSHOP"),
                               job_id=_job(conn, "SIKAEGSHOP"), resume=True)

    assert "met 3 of 3 stated" in result.ingest.notices
    assert not any(note.startswith("this resume") for note in result.ingest.notices)
