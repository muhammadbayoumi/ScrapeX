"""The six other product families prove a complete crawl before one marks a product (#1841).

#1863 built the mark, and the proof for madar's and sika's connectors. These are the other
six, to the scope of 2026-12-05 on #1841. A connector says `census_proven` only after it
walked its whole listing, and names every product it met and did not store, because a
refused product is still on the site. A walk that cannot account for a product proves
nothing, and capture then marks nothing (test_a_product_no_longer_listed_is_marked.py).

- hybris (MASDAR): the last page the API states, and as many products met as it says it
  holds. A product moved across a page edge repeats on one page and is never met.
- woocommerce (SAMEHGABRIEL): the same from X-WP-TotalPages and X-WP-Total. Its JSON-LD
  route proves nothing: it reads only the first product sitemap that yields.
- salla (ALSWEED, ELBUROJ), zid (ADVANCEDCASTLE): every sitemap read, and every listed page
  landed or named. salla names a page by the /p{id} in its URL. zid's id is the page's own
  sku, so a page that never answered leaves the run unproven.
- shopify (ELSEWEDYSHOP, SPARK_ESHOP): the shop states no total, so only a short page that
  is not empty.
- heidelberg (HEIDELBERG_EG): all three whole tables answered.
"""
from __future__ import annotations

import copy
import json

import pytest

from scrapex import db as dbmod
from scrapex import localinbox
from scrapex.connectors import shopify as shopify_mod
from scrapex.connectors.heidelberg import HeidelbergPriceMatrixConnector
from scrapex.connectors.hybris import HybrisOccConnector
from scrapex.connectors.jsonld import WalkTally
from scrapex.connectors.salla import SallaConnector
from scrapex.connectors.shopify import ShopifyConnector
from scrapex.connectors.woocommerce import WooCommerceConnector
from scrapex.connectors.zid import ZidConnector
from scrapex.localinbox import safe_token
from tests import test_heidelberg as heidelberg_fx
from tests import test_hybris as hybris_fx
from tests import test_salla as salla_fx
from tests import test_shopify as shopify_fx
from tests import test_woocommerce as woo_fx
from tests import test_zid as zid_fx
from tests.test_a_product_no_longer_listed_is_marked import (
    _fresh,
    _manifest,
    _real,
    _sheet,
    _status,
    _table,
)


class _Json:
    def __init__(self, payload, headers=None):
        self._payload, self.headers = payload, headers or {}

    def json(self):
        return self._payload


class _Text:
    def __init__(self, text):
        self.text = text


def _refused(tables) -> list[str]:
    return [p for t in tables for p in t.refused_products]


@pytest.fixture()
def warehouse(tmp_path, monkeypatch):
    monkeypatch.setattr(localinbox, "JOURNAL_DIR", tmp_path / "journal")
    path = tmp_path / "w.db"
    conn = dbmod.connect(path)
    dbmod.migrate(conn)
    yield path, conn
    conn.close()


def _vanished(path) -> list[str]:
    """Read through another connection, so what is asserted is what was committed."""
    return [r[0] for r in _fresh(path, "SELECT external_product_id FROM source_product "
                                       "WHERE status = 'vanished' ORDER BY 1")]


# ---- one rule for the three sitemap walks ---------------------------------------

@pytest.mark.parametrize(("tally", "proven"), [
    (WalkTally(), True),
    (WalkTally(priceless=3, unparsed=2, unreachable=1, refused=["1", "2", "3"]), True),
    (WalkTally(unreadable_children=["https://shop.example/sitemap-2.xml: 503"]), False),
    (WalkTally(unnamed=1), False),
    (WalkTally(skipped=1), False),
], ids=["every page landed", "every page that gave no row is named",
        "a child sitemap was not read", "a page could not be named", "a page was skipped"])
def test_one_census_rule_serves_every_sitemap_walk(tally, proven):
    assert tally.census_proven() is proven


def test_a_page_the_walk_cannot_name_is_counted_and_not_dropped():
    tally = WalkTally()
    tally.not_landed("1000001")
    tally.not_landed("")
    assert (tally.refused, tally.unnamed) == (["1000001"], 1)


# ---- hybris (MASDAR) --------------------------------------------------------------

def _occ(code, price=25.5):
    product = {"code": code, "name": f"منتج {code}", "url": f"/p/{code}",
               "stock": {"stockLevelStatus": "inStock"}}
    if price is not None:
        product["price"] = {"value": price, "currencyIso": "SAR"}
    return product


class _Occ:
    """OCC search in Arabic only, serving `pages` and stating `pagination` on each."""

    def __init__(self, pages, **pagination):
        self.pages, self.requests_count = pages, 0
        self.pagination = {"totalPages": len(pages),
                           "totalResults": sum(len(page) for page in pages), **pagination}

    def get(self, url, params=None, **kwargs):
        self.requests_count += 1
        if url.endswith("/languages"):
            return _Json({"languages": [{"isocode": "ar", "active": True}]})
        page = int((params or {}).get("currentPage", 0))
        body = {"products": self.pages[page] if page < len(self.pages) else []}
        if self.pagination["totalPages"] is not None:
            body["pagination"] = {**self.pagination, "currentPage": page}
        return _Json(body)

    def close(self):
        pass


def _masdar_walk(fetcher):
    connector = HybrisOccConnector(fetcher)
    return connector, list(connector.fetch(hybris_fx.make_entry()))


def test_hybris_proves_a_walk_to_the_stated_last_page_that_met_every_product():
    """The captured two-page set: totalPages 2, totalResults 4, one product unpriced."""
    connector = HybrisOccConnector(hybris_fx._StubFetcher())
    assert connector.census_proven is False, "nothing is proved before the walk"
    tables = list(connector.fetch(hybris_fx.make_entry()))
    assert connector.census_proven is True
    assert _refused(tables) == ["1000300"], "an unpriced product is still on the site"


def test_hybris_proves_nothing_when_a_page_comes_back_empty_early():
    connector, _tables = _masdar_walk(_Occ([[_occ("1")], []]))
    assert connector.census_proven is False


def test_hybris_proves_nothing_when_the_api_states_no_page_count():
    """The safety net ends the walk on a short page, and that is not the API's word."""
    connector, _tables = _masdar_walk(_Occ([[_occ("1")]], totalPages=None))
    assert connector.census_proven is False


def test_hybris_proves_nothing_when_it_met_fewer_products_than_stated():
    connector, _tables = _masdar_walk(_Occ([[_occ("1"), _occ("2")]], totalResults=3))
    assert connector.census_proven is False


def test_hybris_proves_nothing_when_the_api_states_no_total():
    connector, _tables = _masdar_walk(_Occ([[_occ("1"), _occ("2")]], totalResults=None))
    assert connector.census_proven is False


def test_hybris_a_repeat_across_a_page_edge_is_not_every_product():
    """Four met and four stated, but 2 twice and some fourth product never."""
    connector, _tables = _masdar_walk(_Occ([[_occ("1"), _occ("2")], [_occ("2"), _occ("3")]]))
    assert connector.census_proven is False


def test_hybris_a_product_with_no_code_leaves_the_total_unmet():
    connector, tables = _masdar_walk(_Occ([[_occ("1"), _occ("", price=None)]]))
    assert connector.census_proven is False
    assert _refused(tables) == [], "a product with no code cannot be named"


def test_hybris_names_a_refusal_from_a_page_that_yields_no_table():
    """Every product on the second page is unpriced, so that page yields no table."""
    connector, tables = _masdar_walk(_Occ([[_occ("1")], [_occ("2", price=None)]]))
    assert connector.census_proven is True
    assert _refused(tables) == ["2"]


class _OccShifting(_Occ):
    """Each page states its own totalResults: the catalogue changed while the walk read it."""

    def __init__(self, pages, totals):
        super().__init__(pages)
        self.totals = totals

    def get(self, url, params=None, **kwargs):
        answer = super().get(url, params=params, **kwargs)
        pagination = answer.json().get("pagination")
        if pagination is not None:
            pagination["totalResults"] = self.totals[int((params or {}).get("currentPage", 0))]
        return answer


# 1002 leaves after page 0 is read, so 1004 shifts onto page 0 and is never met. Page 1
# then states 5, the five codes met. Page 0 stated 6.
SHIFTED = [[_occ("1001"), _occ("1002"), _occ("1003")], [_occ("1005"), _occ("1006")]]


def test_hybris_a_product_removed_from_a_page_already_read_proves_nothing():
    connector, _tables = _masdar_walk(_OccShifting(SHIFTED, [6, 5]))
    assert connector.census_proven is False


def test_hybris_a_total_that_dips_on_a_middle_page_proves_nothing():
    """2 leaves after page 0 and 7 arrives before page 2: the first and last totals agree
    with the six met, 3 was never met, and only the middle page shows the change."""
    connector, _tables = _masdar_walk(_OccShifting(
        [[_occ("1"), _occ("2")], [_occ("4"), _occ("5")], [_occ("6"), _occ("7")]], [6, 5, 6]))
    assert connector.census_proven is False


def test_hybris_proves_a_walk_whose_every_page_stated_the_same_total():
    connector, _tables = _masdar_walk(_OccShifting(
        [[_occ("1"), _occ("2")], [_occ("3"), _occ("4")], [_occ("5"), _occ("6")]], [6, 6, 6]))
    assert connector.census_proven is True


MASDAR = ["1001", "1002", "1003", "1004", "1005"]


def test_masdar_is_marked_off_a_proven_walk_and_returns(warehouse):
    path, conn = warehouse
    entry = _manifest("MASDAR")
    every = [[_occ(c) for c in MASDAR[:3]], [_occ(c) for c in MASDAR[3:]]]
    result, connector = _real(_Occ(every), HybrisOccConnector, conn, entry)
    assert result.ingest.status.value == "success", result.ingest.errors
    assert connector.census_proven is True

    _real(_Occ([[_occ(c) for c in MASDAR[:3]], [_occ("1004")]]), HybrisOccConnector, conn, entry)
    assert _vanished(path) == ["1005"]
    assert _table(conn, "MASDAR")["1005"] == "no_longer_listed"
    assert _sheet(conn, "MASDAR")["1005"] == "no_longer_listed"
    assert _table(conn, "MASDAR")["1001"] == "in_stock"

    _real(_Occ(every), HybrisOccConnector, conn, entry)
    assert _vanished(path) == []
    assert _sheet(conn, "MASDAR")["1005"] == "in_stock"


def test_masdar_keeps_a_product_that_lost_its_price(warehouse):
    """905 of its products were unpriced on 2026-08-30. Unpriced is still listed."""
    path, conn = warehouse
    entry = _manifest("MASDAR")
    _real(_Occ([[_occ(c) for c in MASDAR]]), HybrisOccConnector, conn, entry)

    _real(_Occ([[_occ("1001"), _occ("1002"), _occ("1003"), _occ("1004", price=None)]]),
          HybrisOccConnector, conn, entry)

    assert _vanished(path) == ["1005"]
    assert _status(conn)["1004"] == "active"


def test_masdar_marks_nothing_when_a_product_left_a_page_already_read(warehouse):
    """The gate's case: 1004 is still listed, and the walk never met it."""
    path, conn = warehouse
    entry = _manifest("MASDAR")
    seed = ["1001", "1002", "1003", "1004", "1005", "1006"]
    _real(_Occ([[_occ(c) for c in seed[:3]], [_occ(c) for c in seed[3:]]]),
          HybrisOccConnector, conn, entry)

    _result, connector = _real(_OccShifting(SHIFTED, [6, 5]), HybrisOccConnector, conn, entry)

    assert connector.census_proven is False
    assert _vanished(path) == []


# ---- woocommerce (SAMEHGABRIEL), the Store API ---------------------------------------

def _woo(pid, price="100000"):
    return {"id": pid, "name": f"منتج {pid}", "type": "simple", "sku": f"W{pid}",
            "permalink": f"https://samehgabriel.com/product/p{pid}/", "is_in_stock": True,
            "variations": [], "attributes": [],
            "prices": {"price": price, "regular_price": price, "sale_price": price,
                       "currency_code": "EGP", "currency_minor_unit": 2}}


class _Store:
    """The Store API serving `pages`, with the headers a shop states (None drops one)."""

    def __init__(self, pages, stated=None):
        self.pages, self.requests_count = pages, 0
        headers = {"X-WP-TotalPages": str(len(pages)),
                   "X-WP-Total": str(sum(len(page) for page in pages)), **(stated or {})}
        self.headers = {name: value for name, value in headers.items() if value is not None}

    def get_dropping(self, url, optional=(), params=None, **kwargs):
        self.requests_count += 1
        page = (params or {}).get("page", 1)
        return _Json(self.pages[page - 1] if page <= len(self.pages) else [], self.headers)

    def get(self, url, **kwargs):
        raise AssertionError(f"unexpected request: {url}")

    def close(self):
        pass


def _woo_walk(fetcher):
    connector = WooCommerceConnector(fetcher)
    return connector, list(connector.fetch(woo_fx.make_entry()))


def test_woo_proves_a_walk_to_the_stated_last_page_that_met_every_product():
    connector, tables = _woo_walk(_Store([[_woo(1), _woo(2)], [_woo(3, price="0")]]))
    assert connector.census_proven is True
    assert _refused(tables) == ["3"], "listed at 0 gave no row and is still listed"


def test_woo_proves_nothing_when_the_shop_states_no_page_count():
    connector, _tables = _woo_walk(_Store([[_woo(1), _woo(2)], [_woo(3)]],
                                          {"X-WP-TotalPages": None}))
    assert connector.census_proven is False


def test_woo_proves_nothing_when_it_met_fewer_products_than_stated():
    connector, _tables = _woo_walk(_Store([[_woo(1), _woo(2)]], {"X-WP-Total": "3"}))
    assert connector.census_proven is False


def test_woo_proves_nothing_when_the_shop_states_no_total():
    connector, _tables = _woo_walk(_Store([[_woo(1), _woo(2)]], {"X-WP-Total": None}))
    assert connector.census_proven is False


def test_woo_a_repeat_across_a_page_edge_is_not_every_product():
    connector, _tables = _woo_walk(_Store([[_woo(1), _woo(2)], [_woo(2), _woo(3)]]))
    assert connector.census_proven is False


def test_woo_proves_nothing_when_a_page_comes_back_empty_early():
    connector, _tables = _woo_walk(_Store([[_woo(1)], []], {"X-WP-Total": "1"}))
    assert connector.census_proven is False


def test_woo_a_product_with_no_id_leaves_the_total_unmet():
    nameless = {**_woo(2, price="0"), "id": None}
    connector, tables = _woo_walk(_Store([[_woo(1), nameless]]))
    assert connector.census_proven is False
    assert _refused(tables) == []


class _StoreShifting(_Store):
    """Each response states its own X-WP-Total: the catalogue changed while the walk read it."""

    def __init__(self, pages, totals):
        super().__init__(pages)
        self.totals = totals

    def get_dropping(self, url, optional=(), params=None, **kwargs):
        answer = super().get_dropping(url, optional=optional, params=params, **kwargs)
        page = (params or {}).get("page", 1)
        answer.headers = {**answer.headers, "X-WP-Total": str(self.totals[page - 1])}
        return answer


# Product 2 leaves after page 1 is read, so 6 shifts onto page 1 and is never met. Page 2
# then states 9, the nine ids met. Page 1 stated 10.
SHIFTED_WOO = [[_woo(p) for p in range(1, 6)], [_woo(p) for p in range(7, 11)]]


def test_woo_a_product_removed_from_a_page_already_read_proves_nothing():
    connector, _tables = _woo_walk(_StoreShifting(SHIFTED_WOO, [10, 9]))
    assert connector.census_proven is False


def test_woo_a_total_that_dips_on_a_middle_page_proves_nothing():
    connector, _tables = _woo_walk(_StoreShifting(
        [[_woo(1), _woo(2)], [_woo(4), _woo(5)], [_woo(6), _woo(7)]], [6, 5, 6]))
    assert connector.census_proven is False


def test_woo_proves_a_walk_whose_every_page_stated_the_same_total():
    connector, _tables = _woo_walk(_StoreShifting(
        [[_woo(1), _woo(2)], [_woo(3), _woo(4)], [_woo(5), _woo(6)]], [6, 6, 6]))
    assert connector.census_proven is True


SAMEH = list(range(1, 11))


def test_samehgabriel_is_marked_off_a_proven_walk_and_returns(warehouse):
    """Ten products, because his bound for this source is 30%, and it reads rows too."""
    path, conn = warehouse
    entry = _manifest("SAMEHGABRIEL")
    every = [[_woo(p) for p in SAMEH[:5]], [_woo(p) for p in SAMEH[5:]]]
    result, connector = _real(_Store(every), WooCommerceConnector, conn, entry)
    assert result.ingest.status.value == "success", result.ingest.errors
    assert connector.census_proven is True

    _real(_Store([[_woo(p) for p in SAMEH[:5]], [_woo(6), _woo(7), _woo(8), _woo(9, price="0")]]),
          WooCommerceConnector, conn, entry)
    assert _vanished(path) == ["10"], "9 is listed at no price, 10 is not listed"

    _real(_Store(every), WooCommerceConnector, conn, entry)
    assert _vanished(path) == []


def test_samehgabriel_marks_nothing_when_a_product_left_a_page_already_read(warehouse):
    """The gate's case: 6 is still listed, and the walk never met it."""
    path, conn = warehouse
    entry = _manifest("SAMEHGABRIEL")
    _real(_Store([[_woo(p) for p in SAMEH[:5]], [_woo(p) for p in SAMEH[5:]]]),
          WooCommerceConnector, conn, entry)

    _result, connector = _real(_StoreShifting(SHIFTED_WOO, [10, 9]), WooCommerceConnector,
                               conn, entry)

    assert connector.census_proven is False
    assert _vanished(path) == []


# ---- woocommerce, the JSON-LD route -----------------------------------------------

def test_woo_json_ld_route_proves_nothing_even_when_every_page_landed():
    """It reads only the first product sitemap that yields, so it cannot say it read them
    all. None of SAMEHGABRIEL's 28 runs to 2026-12-05 took this route."""
    connector, tables = _woo_walk(woo_fx._PageFallbackFetcher())
    assert any("public product pages" in w for t in tables for w in t.warnings), (
        "the JSON-LD route was taken")
    assert [row for t in tables for row in t.rows], "and its one listed page landed"
    assert connector.census_proven is False


# ---- salla (ALSWEED, ELBUROJ) and zid (ADVANCEDCASTLE) --------------------------------

def _index(children) -> str:
    return ("<sitemapindex>" + "".join(f"<sitemap><loc>{url}</loc></sitemap>" for url in children)
            + "</sitemapindex>")


def _urlset(urls) -> str:
    return "<urlset>" + "".join(f"<url><loc>{url}</loc></url>" for url in urls) + "</urlset>"


def _product_page(sku, price="450"):
    """A product page's Product JSON-LD: the one shape salla and zid read a price from."""
    node = {"@context": "https://schema.org", "@type": "Product", "name": f"منتج {sku}",
            "sku": sku, "offers": {"@type": "Offer", "price": price, "priceCurrency": "SAR",
                                   "availability": "https://schema.org/InStock"}}
    return ('<html><head><script type="application/ld+json">'
            f"{json.dumps(node, ensure_ascii=False)}</script></head><body></body></html>")


class _Sitemapped:
    """A shop whose `root` indexes a child sitemap listing `listed`, plus `extra_children`
    (url -> text, or None for one that does not answer)."""

    def __init__(self, root, child, page_url, listed, *, failing=(), bare=(), priceless=(),
                 extra_children=None):
        self.root, self.child, self.page_url, self.listed = root, child, page_url, listed
        self.failing, self.bare, self.priceless = failing, bare, priceless
        self.extra_children = extra_children or {}
        self.requests_count = 0

    def get(self, url, **kwargs):
        self.requests_count += 1
        if url == self.root:
            return _Text(_index([self.child, *self.extra_children]))
        if url == self.child:
            return _Text(_urlset([self.page_url.format(p) for p in self.listed]))
        if url in self.extra_children:
            if self.extra_children[url] is None:
                raise RuntimeError(f"stub: {url} did not answer")
            return _Text(self.extra_children[url])
        product = next((p for p in self.listed if url == self.page_url.format(p)), None)
        if product is None:
            raise AssertionError(f"unexpected request: {url}")
        if product in self.failing:
            raise RuntimeError(f"stub: {url} did not answer")
        if product in self.bare:
            return _Text("<html><body>no product here</body></html>")
        return _Text(_product_page(product, price="0" if product in self.priceless else "450"))

    def close(self):
        pass


def _alsweed(listed, **kwargs):
    return _Sitemapped("https://alsweed.sa/ar/sitemap.xml", "https://alsweed.sa/ar/sitemap-1.xml",
                       "https://alsweed.sa/ar/item/p{}", listed, **kwargs)


def _advancedcastle(listed, **kwargs):
    return _Sitemapped("https://advancedcastle.com/sitemap.xml",
                       "https://advancedcastle.com/sitemap_products.xml",
                       "https://advancedcastle.com/products/item-{}", listed, **kwargs)


SALLA = ["1000001", "1000002", "1000003", "1000004", "1000005"]
ZID = ["AC-1", "AC-2", "AC-3", "AC-4", "AC-5"]


def _salla_walk(fetcher, skip=()):
    connector = SallaConnector(fetcher)
    connector.skip_tokens = set(skip)
    return connector, list(connector.fetch(salla_fx.make_entry()))


def _zid_walk(fetcher):
    connector = ZidConnector(fetcher)
    return connector, list(connector.fetch(zid_fx.make_entry()))


def test_salla_proves_a_walk_that_read_every_sitemap_and_landed_every_page():
    connector = SallaConnector(_alsweed(SALLA))
    assert connector.census_proven is False, "nothing is proved before the walk"
    tables = list(connector.fetch(salla_fx.make_entry()))
    assert connector.census_proven is True
    assert _refused(tables) == []


@pytest.mark.parametrize("trouble", ["failing", "bare", "priceless"])
def test_salla_names_a_page_that_gave_no_row_by_the_id_in_its_url(trouble):
    """ALSWEED's run of 2026-08-30: 2 pages did not answer, 119 carried no JSON-LD, 5 no price."""
    connector, tables = _salla_walk(_alsweed(SALLA, **{trouble: ["1000002"]}))
    assert connector.census_proven is True
    assert _refused(tables) == ["1000002"]


def test_salla_proves_nothing_when_a_child_sitemap_did_not_answer():
    connector, _tables = _salla_walk(_alsweed(
        SALLA, extra_children={"https://alsweed.sa/ar/sitemap-2.xml": None}))
    assert connector.census_proven is False


def test_salla_proves_nothing_when_a_child_sitemap_lists_sitemaps_of_its_own():
    """One level is all the walk reads, so the pages under the second are unread."""
    nested = _index(["https://alsweed.sa/ar/sitemap-3.xml"])
    connector, tables = _salla_walk(_alsweed(
        SALLA, extra_children={"https://alsweed.sa/ar/sitemap-2.xml": nested}))
    assert connector.census_proven is False
    assert any("sitemap-2.xml: lists 1 sitemap(s) of its own" in w
               for t in tables for w in t.warnings)


def test_salla_proves_nothing_on_a_resume():
    connector, _tables = _salla_walk(
        _alsweed(SALLA), skip=[safe_token("https://alsweed.sa/ar/item/p1000001")])
    assert connector.census_proven is False


def test_zid_proves_a_walk_that_read_every_sitemap_and_landed_every_page():
    connector = ZidConnector(_advancedcastle(ZID))
    assert connector.census_proven is False, "nothing is proved before the walk"
    tables = list(connector.fetch(zid_fx.make_entry()))
    assert connector.census_proven is True
    assert _refused(tables) == []


def test_zid_names_an_unpriced_page_by_its_sku():
    connector, tables = _zid_walk(_advancedcastle(ZID, priceless=["AC-2"]))
    assert connector.census_proven is True
    assert _refused(tables) == ["AC-2"]


@pytest.mark.parametrize("trouble", ["failing", "bare"])
def test_zid_cannot_name_a_page_that_gave_no_product(trouble):
    """A zid id is the page's own sku. ADVANCEDCASTLE's last three runs each lost a page."""
    connector, tables = _zid_walk(_advancedcastle(ZID, **{trouble: ["AC-2"]}))
    assert connector.census_proven is False
    assert _refused(tables) == []


def test_zid_proves_nothing_when_a_child_sitemap_did_not_answer():
    connector, _tables = _zid_walk(_advancedcastle(
        ZID, extra_children={"https://advancedcastle.com/sitemap_pages.xml": None}))
    assert connector.census_proven is False


CHALLENGE = ("<!DOCTYPE html><html><head><title>Just a moment...</title></head>"
             "<body>Checking your browser before accessing the site.</body></html>")
NO_SITEMAP = pytest.mark.parametrize("body", [CHALLENGE, ""],
                                     ids=["a challenge page", "an empty body"])


@NO_SITEMAP
def test_salla_proves_nothing_when_a_child_sitemap_answers_with_no_sitemap_in_it(body):
    connector, tables = _salla_walk(_alsweed(
        SALLA, extra_children={"https://alsweed.sa/ar/sitemap-2.xml": body}))
    assert connector.census_proven is False
    assert any("sitemap-2.xml: answered with no sitemap in it" in w
               for t in tables for w in t.warnings)


@NO_SITEMAP
def test_zid_proves_nothing_when_a_child_sitemap_answers_with_no_sitemap_in_it(body):
    connector, tables = _zid_walk(_advancedcastle(
        ZID, extra_children={"https://advancedcastle.com/sitemap_pages.xml": body}))
    assert connector.census_proven is False
    assert any("sitemap_pages.xml: answered with no sitemap in it" in w
               for t in tables for w in t.warnings)


def test_a_child_sitemap_that_lists_nothing_is_still_read():
    """A well-formed empty <urlset/> cannot be told from a child that lost its list. It
    counts as read, so a shop whose pages sitemap is empty can still prove its walk."""
    connector, _tables = _salla_walk(_alsweed(
        SALLA, extra_children={"https://alsweed.sa/ar/sitemap-2.xml": "<urlset/>"}))
    assert connector.census_proven is True


def test_alsweed_is_marked_off_a_proven_walk_and_returns(warehouse):
    path, conn = warehouse
    entry = _manifest("ALSWEED")
    result, _connector = _real(_alsweed(SALLA), SallaConnector, conn, entry)
    assert result.ingest.status.value == "success", result.ingest.errors

    _real(_alsweed(SALLA, failing=["1000005"]), SallaConnector, conn, entry)
    assert _vanished(path) == [], "a listed page that did not answer is not gone"

    _real(_alsweed(SALLA[:4]), SallaConnector, conn, entry)
    assert _vanished(path) == ["1000005"]

    _real(_alsweed(SALLA), SallaConnector, conn, entry)
    assert _vanished(path) == []


def test_alsweed_marks_nothing_when_a_child_sitemap_answers_a_challenge_page(warehouse):
    """The gate's case: the two products only sitemap-2 lists, 40%, under both bounds."""
    path, conn = warehouse
    entry = _manifest("ALSWEED")
    _real(_alsweed(SALLA), SallaConnector, conn, entry)

    _result, connector = _real(
        _alsweed(SALLA[:3], extra_children={"https://alsweed.sa/ar/sitemap-2.xml": CHALLENGE}),
        SallaConnector, conn, entry)

    assert connector.census_proven is False
    assert _vanished(path) == []


def test_advancedcastle_is_marked_off_a_proven_walk_and_returns(warehouse):
    path, conn = warehouse
    entry = _manifest("ADVANCEDCASTLE")
    result, _connector = _real(_advancedcastle(ZID), ZidConnector, conn, entry)
    assert result.ingest.status.value == "success", result.ingest.errors

    _real(_advancedcastle(ZID[:4]), ZidConnector, conn, entry)
    assert _vanished(path) == ["AC-5"]

    _real(_advancedcastle(ZID), ZidConnector, conn, entry)
    assert _vanished(path) == []


def test_an_advancedcastle_walk_that_lost_a_page_marks_nothing_and_says_so(warehouse):
    path, conn = warehouse
    entry = _manifest("ADVANCEDCASTLE")
    _real(_advancedcastle(ZID), ZidConnector, conn, entry)

    result, connector = _real(_advancedcastle(ZID[:4], failing=["AC-4"]), ZidConnector,
                              conn, entry)

    assert connector.census_proven is False
    assert _vanished(path) == [], "AC-5 is unlisted, and the lost page could be any product"
    assert any("did not prove the listing complete" in n for n in result.ingest.notices)


# ---- shopify (ELSEWEDYSHOP, SPARK_ESHOP) ------------------------------------------------

def _shop(pid, variants=1):
    return {"id": pid, "title": f"منتج {pid}", "handle": f"p{pid}", "vendor": "",
            "options": [{"name": "Title"}], "images": [],
            "variants": [{"id": pid * 10 + n, "title": "Default Title",
                          "option1": "Default Title", "price": "100.00",
                          "compare_at_price": None, "available": True, "sku": f"S{pid}-{n}"}
                         for n in range(variants)]}


class _Shopify:
    """/products.json serving `pages`; the other locale has nothing new to say."""

    def __init__(self, pages):
        self.pages, self.requests_count = pages, 0

    def get(self, url, **kwargs):
        self.requests_count += 1
        if "/en/products.json" in url:
            return _Json({"products": []})
        page = int(url.rsplit("page=", 1)[1])
        return _Json({"products": self.pages[page - 1] if page <= len(self.pages) else []})

    def close(self):
        pass


@pytest.fixture()
def two_per_page(monkeypatch):
    """A shopify page holds 250. Two is the same rule at a size a test can hold."""
    monkeypatch.setattr(shopify_mod, "PAGE_SIZE", 2)


def _shopify_walk(pages):
    connector = ShopifyConnector(_Shopify(pages))
    return connector, list(connector.fetch(shopify_fx.make_entry()))


def test_shopify_proves_a_walk_that_ended_on_a_short_page(two_per_page):
    connector = ShopifyConnector(_Shopify([[_shop(1), _shop(2)], [_shop(3)]]))
    assert connector.census_proven is False, "nothing is proved before the walk"
    list(connector.fetch(shopify_fx.make_entry()))
    assert connector.census_proven is True


def test_shopify_an_empty_page_proves_nothing(two_per_page):
    """A catalogue that fills its last page ends on an empty one, which says nothing."""
    connector, _tables = _shopify_walk([[_shop(1), _shop(2)], [_shop(3), _shop(4)]])
    assert connector.census_proven is False


def test_shopify_names_a_product_that_gave_no_row(two_per_page):
    connector, tables = _shopify_walk([[_shop(1), _shop(2, variants=0)], [_shop(3)]])
    assert connector.census_proven is True
    assert _refused(tables) == ["2"]


def test_shopify_a_product_with_no_id_proves_nothing(two_per_page):
    nameless = {**_shop(2, variants=0), "id": None}
    connector, tables = _shopify_walk([[_shop(1), nameless], [_shop(3)]])
    assert connector.census_proven is False
    assert _refused(tables) == []


SHOP_PAGES = [[_shop(1), _shop(2)], [_shop(3), _shop(4)], [_shop(5)]]


def test_elsewedyshop_is_marked_off_a_proven_walk_and_returns(warehouse, two_per_page):
    path, conn = warehouse
    entry = _manifest("ELSEWEDYSHOP")
    result, connector = _real(_Shopify(SHOP_PAGES), ShopifyConnector, conn, entry)
    assert result.ingest.status.value == "success", result.ingest.errors
    assert connector.census_proven is True

    _real(_Shopify([[_shop(1), _shop(2)], [_shop(3)]]), ShopifyConnector, conn, entry)
    assert _vanished(path) == ["4", "5"]

    _real(_Shopify(SHOP_PAGES), ShopifyConnector, conn, entry)
    assert _vanished(path) == []


def test_an_elsewedyshop_walk_ending_on_an_empty_page_marks_nothing(warehouse, two_per_page):
    path, conn = warehouse
    entry = _manifest("ELSEWEDYSHOP")
    _real(_Shopify(SHOP_PAGES), ShopifyConnector, conn, entry)

    result, _connector = _real(_Shopify(SHOP_PAGES[:2]), ShopifyConnector, conn, entry)

    assert _vanished(path) == [], "5 is unlisted, and a full last page did not say it ended"
    assert any("did not prove the listing complete" in n for n in result.ingest.notices)


# ---- heidelberg (HEIDELBERG_EG) ------------------------------------------------------

def _heidelberg_walk(fetcher):
    connector = HeidelbergPriceMatrixConnector(fetcher)
    return connector, list(connector.fetch(heidelberg_fx.make_entry()))


def test_heidelberg_proves_a_crawl_that_read_its_three_tables():
    connector = HeidelbergPriceMatrixConnector(heidelberg_fx._StubFetcher())
    assert connector.census_proven is False, "nothing is proved before the crawl"
    tables = list(connector.fetch(heidelberg_fx.make_entry()))
    assert connector.census_proven is True
    assert _refused(tables) == [heidelberg_fx.TOURAH_UNPRICED], (
        "catalogued with no price in any city is still catalogued")


def test_heidelberg_a_product_listed_with_no_id_proves_nothing():
    products = copy.deepcopy(heidelberg_fx._fixture("Products"))
    products.append({**products[0], "id": None})
    connector, _tables = _heidelberg_walk(heidelberg_fx._StubFetcher(tables={"Products": products}))
    assert connector.census_proven is False


@pytest.mark.parametrize("table", ["Products", "Plants", "ProductsPrices"])
def test_heidelberg_a_table_that_did_not_answer_proves_nothing(table):
    connector = HeidelbergPriceMatrixConnector(
        heidelberg_fx._StubFetcher(tables={table: {"Message": "An error has occurred."}}))
    with pytest.raises(ValueError, match="did not answer a JSON array"):
        list(connector.fetch(heidelberg_fx.make_entry()))
    assert connector.census_proven is False


def test_heidelberg_is_marked_off_a_proven_crawl_and_returns(warehouse):
    path, conn = warehouse
    entry = _manifest("HEIDELBERG_EG")
    result, connector = _real(heidelberg_fx._StubFetcher(), HeidelbergPriceMatrixConnector,
                              conn, entry)
    assert result.ingest.status.value == "success", result.ingest.errors
    assert connector.census_proven is True
    gone = heidelberg_fx.HELWAN_SINGLE
    assert _status(conn)[gone] == "active"

    without = heidelberg_fx._StubFetcher(tables={
        "Products": [p for p in heidelberg_fx._fixture("Products") if p.get("id") != gone],
        "ProductsPrices": [r for r in heidelberg_fx._fixture("ProductsPrices")
                           if r.get("productId") != gone]})
    _real(without, HeidelbergPriceMatrixConnector, conn, entry)
    assert _vanished(path) == [gone]

    _real(heidelberg_fx._StubFetcher(), HeidelbergPriceMatrixConnector, conn, entry)
    assert _vanished(path) == []
