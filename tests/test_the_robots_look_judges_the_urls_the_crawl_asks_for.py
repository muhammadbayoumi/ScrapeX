"""#1410, first finding: the robots look judges the urls the crawl asks for.

The look (`GET /api/sources/{key}/robots`, `robots.inspect`) answered "would
obeying block everything" from the BASE url alone. MADAR's crawl POSTs every
request to https://www.madar.com/graphql (magento.py), and madar's robots.txt
disallows /graphql while its root is allowed: the look said "allows this
source, asks for no delay" for a file whose rule forbids the crawl's every
request. Choosing obey would have collected nothing, with the check saying it
was fine -- the answer the owner was shown was not the one the crawl acts on,
which is the agreement #1413 wrote.

Now the connector declares the urls its crawl asks for before it has read a
page (its `entry_urls`), the registry answers for any source, and `inspect`
judges THESE: obeying blocks everything only when every one of them is
refused. robots.txt rules do not depend on the method, so the POST url is
judged like any. The direct tests call `inspect`; the route tests mirror
`test_the_route_says_which_robots_txt_it_read` in
tests/test_what_robots_reports_is_what_the_crawl_does.py.
"""
from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from scrapex.config import ExtractSpec, SourceEntry, load_manifest
from scrapex.connectors import factory, magento
from scrapex.connectors.base import DEFAULT_USER_AGENT, HttpFetcher
from scrapex.connectors.magento import MagentoGraphqlConnector
from scrapex.robots import inspect
from scrapex.vocab import ExtractKind, ExtractScope

MADAR_BASE = "https://www.madar.com"
MADAR_ENTRY_URLS = ("https://www.madar.com/graphql",)
MADAR_FILE = "User-agent: *\nDisallow: /graphql\n"


def madar_entry() -> SourceEntry:
    return SourceEntry.model_validate(dict(
        source_key="MADAR", source_name="Madar",
        base_url=MADAR_BASE, family="magento-graphql",
        currency="SAR", default_region="SA", vat_mode="excl",
        extract=[ExtractSpec(kind=ExtractKind.PRODUCT_PRICES,
                             scope=ExtractScope.CENSUS)],
    ))


# ---- the look judges the crawl's own urls --------------------------------------

def test_madars_entry_url_refused_means_obeying_would_block_everything():
    """MADAR's file refuses exactly the url the crawl opens on: the look must
    say obeying blocks everything, not "allows this source"."""
    report = inspect(MADAR_BASE, MADAR_FILE, user_agent=DEFAULT_USER_AGENT,
                     entry_urls=MADAR_ENTRY_URLS)

    assert report.entry_urls == list(MADAR_ENTRY_URLS)
    assert report.entry_urls_disallowed is True
    assert report.obeying_would_block_everything is True
    assert report.summary().endswith("disallows the pages this source crawls"), (
        report.summary())


def test_judged_on_the_base_url_alone_the_source_still_reads_allowed():
    """Without entry urls the answer is what it always was: the base url is
    allowed, so nothing is claimed against obeying."""
    report = inspect(MADAR_BASE, MADAR_FILE, user_agent=DEFAULT_USER_AGENT)

    assert report.obeying_would_block_everything is False
    assert report.summary() == (f"www.madar.com: allows this source, "
                                "asks for no delay")


def test_an_entry_url_the_file_allows_leaves_obey_usable():
    """The base url refused and the entry url allowed: obeying still collects,
    so nothing may claim it blocks everything -- the base url's own answer
    stays on its own field."""
    file = "User-agent: *\nDisallow: /\nAllow: /graphql\n"
    report = inspect(MADAR_BASE, file, user_agent=DEFAULT_USER_AGENT,
                     entry_urls=MADAR_ENTRY_URLS)

    assert report.base_url_disallowed is True
    assert report.entry_urls_disallowed is False
    assert report.obeying_would_block_everything is False
    assert report.summary() == (f"www.madar.com: allows this source, "
                                "asks for no delay")


def test_one_allowed_entry_url_among_refused_ones_keeps_the_crawl_alive():
    """EVERY entry url refused blocks everything; one allowed url means the
    crawl still has somewhere to go."""
    urls = ("https://www.madar.com/graphql", "https://www.madar.com/store")
    report = inspect(MADAR_BASE, MADAR_FILE, user_agent=DEFAULT_USER_AGENT,
                     entry_urls=urls)

    assert report.entry_urls_disallowed is False
    assert report.obeying_would_block_everything is False


@pytest.mark.parametrize("everyone, named, blocked", [
    ("/graphql", "/cart", False),
    ("/cart", "/graphql", True),
])
def test_the_entry_url_is_judged_for_our_own_crawler(everyone, named, blocked):
    """A group that names the crawler replaces the `*` group, so the entry url is
    judged by the rules for OUR agent and not by everyone's."""
    file = (f"User-agent: *\nDisallow: {everyone}\n\n"
            f"User-agent: Mozilla\nDisallow: {named}\n")
    report = inspect(MADAR_BASE, file, user_agent="Mozilla/5.0",
                     entry_urls=MADAR_ENTRY_URLS)

    assert report.names_us == "Mozilla"
    assert report.obeying_would_block_everything is blocked


def test_no_robots_txt_claims_nothing_even_with_entry_urls():
    """A source with no file has not refused anything, whatever urls it would
    have asked for: found is false and nothing is claimed."""
    report = inspect(MADAR_BASE, None, entry_urls=MADAR_ENTRY_URLS)

    assert report.found is False
    assert report.entry_urls_disallowed is False
    assert report.obeying_would_block_everything is False
    assert report.summary() == ("www.madar.com: no robots.txt — "
                                "the site asks for nothing")


# ---- an entry url on another host answers to that host's own file --------------

def test_an_entry_url_on_another_host_is_not_judged_from_this_hosts_file():
    """The parser holds THIS host's file, so a url on another host judged from
    it would be a claim about `api.other.test` made from `shop.test`'s file.
    The crawl reads that host's own file on first contact: the url is left out
    of the list and of the judgement, and the answer is the base url's own."""
    report = inspect("https://shop.test/", "User-agent: *\nDisallow: /\n",
                     user_agent=DEFAULT_USER_AGENT,
                     entry_urls=("https://api.other.test/v1/products",))

    assert report.entry_urls == []
    assert report.base_url_disallowed is True
    assert report.entry_urls_disallowed is report.base_url_disallowed
    assert report.obeying_would_block_everything is True
    assert report.summary() == "shop.test: disallows the pages this source crawls"


def test_an_entry_url_on_this_host_is_judged_beside_one_on_another_host():
    """One refused on this host beside one on another: judged on the one this
    file governs, so obeying blocks everything."""
    urls = ("https://shop.test/graphql", "https://api.other.test/v1/products")
    report = inspect("https://shop.test/", MADAR_FILE,
                     user_agent=DEFAULT_USER_AGENT, entry_urls=urls)

    assert report.entry_urls == ["https://shop.test/graphql"]
    assert report.entry_urls_disallowed is True
    assert report.obeying_would_block_everything is True


def test_a_host_written_in_another_case_is_the_same_host():
    """A host name has no case, so a base url written with a capital still has
    its entry url judged from its own file."""
    report = inspect("https://Shop.test/", MADAR_FILE,
                     user_agent=DEFAULT_USER_AGENT,
                     entry_urls=("https://shop.test/graphql",))

    assert report.entry_urls == ["https://shop.test/graphql"]
    assert report.obeying_would_block_everything is True


def test_an_allowed_entry_url_on_this_host_keeps_the_crawl_alive_beside_another_hosts():
    """The same pairing with the this-host url allowed: not everything is
    blocked, whatever the other host's file would have said."""
    urls = ("https://shop.test/store", "https://api.other.test/v1/products")
    report = inspect("https://shop.test/", MADAR_FILE,
                     user_agent=DEFAULT_USER_AGENT, entry_urls=urls)

    assert report.entry_urls == ["https://shop.test/store"]
    assert report.entry_urls_disallowed is False
    assert report.obeying_would_block_everything is False


# ---- the registry answers for any source ----------------------------------------

def test_the_registry_answers_madars_entry_urls():
    """MADAR's crawl opens on its /graphql endpoint, and the registry names it."""
    source = madar_entry()

    assert factory.entry_urls(source) == MADAR_ENTRY_URLS
    assert factory.entry_urls(source) == magento.entry_urls(source)


def test_a_base_url_that_ends_in_a_slash_names_the_same_endpoint():
    entry = madar_entry().model_copy(update={"base_url": MADAR_BASE + "/"})

    assert factory.entry_urls(entry) == MADAR_ENTRY_URLS


def test_a_family_that_declares_no_entry_urls_answers_the_base_url():
    """A family whose connector declares none is judged on what the look
    judged until now, so its answer does not change."""
    source = SourceEntry.model_validate(dict(
        source_key="SHOP", source_name="Shop", base_url="https://shop.test",
        family="shopify-json", currency="SAR", default_region="SA",
        vat_mode="incl",
        extract=[ExtractSpec(kind=ExtractKind.PRODUCT_PRICES,
                             scope=ExtractScope.CENSUS)],
    ))

    assert factory.entry_urls(source) == ("https://shop.test",)


class _PostingRecorder:
    """A fetcher that answers an empty store and records every url it is
    asked to POST to."""

    def __init__(self) -> None:
        self.posted: list[str] = []

    def post(self, url, json=None, **kwargs):
        self.posted.append(url)
        query = (json or {}).get("query", "")
        if "categoryList" in query:
            return _Answer({"data": {"categoryList": [{"children": []}]}})
        return _Answer({"data": {"products": {
            "items": [], "page_info": {"total_pages": 1}}}})

    def close(self) -> None:
        pass


class _Answer:
    def __init__(self, payload): self._payload = payload

    def json(self): return self._payload


def test_fetch_posts_to_the_urls_the_registry_names(monkeypatch):
    """`fetch` asks `entry_urls` for its endpoint, so what the registry judges
    and what the crawl asks cannot drift apart. A different answer from
    `entry_urls` must move the crawl's requests with it."""
    source = madar_entry()

    def other_entry_urls(s):
        assert s is source
        return ("https://www.madar.com/asked-for-endpoint",)
    monkeypatch.setattr(magento, "entry_urls", other_entry_urls)

    fetcher = _PostingRecorder()
    list(MagentoGraphqlConnector(fetcher).fetch(source))

    assert fetcher.posted, "the crawl asked for nothing"
    assert set(fetcher.posted) == {"https://www.madar.com/asked-for-endpoint"}, (
        sorted(set(fetcher.posted)))


def test_fetch_posts_where_the_registry_says_madar_crawls():
    source = madar_entry()

    fetcher = _PostingRecorder()
    list(MagentoGraphqlConnector(fetcher).fetch(source))

    assert fetcher.posted, "the crawl asked for nothing"
    assert set(fetcher.posted) == set(factory.entry_urls(source)), (
        sorted(set(fetcher.posted)))


# ---- the route the panel reads ---------------------------------------------------

@pytest.fixture(scope="module")
def panel(tmp_path_factory):
    """One warehouse holding MADAR's real manifest block, for the route tests.
    Standing a warehouse up is the slow part; nothing here writes to it."""
    import os
    import subprocess
    import sys

    import yaml
    from fastapi.testclient import TestClient

    root = tmp_path_factory.mktemp("route-madar")
    real = load_manifest(Path(__file__).resolve().parents[1] / "sources.yaml")
    [madar] = [s for s in real.sources if s.source_key == "MADAR"]
    [unbuilt] = [s for s in real.sources if s.source_key == "AHMEDELSALLAB"]
    assert unbuilt.family not in factory._BUILDERS, unbuilt.family
    manifest = root / "sources.yaml"
    manifest.write_text(
        yaml.safe_dump({"sources": [
            madar.model_dump(mode="json"),
            # The same shop, collected through the browser transport.
            dict(madar.model_dump(mode="json"), source_key="MADAR_BROWSER",
                 fetcher="browser"),
            # A source listed before its connector is built.
            unbuilt.model_dump(mode="json")]}),
        encoding="utf-8")
    database = root / "engine.db"
    made = subprocess.run([sys.executable, "-m", "scrapex.cli", "init-db",
                           "--db", str(database)],
                          env=dict(os.environ, SCRAPEX_SOURCES=str(manifest)),
                          capture_output=True, text=True, timeout=300)
    assert made.returncode == 0, made.stderr

    from scrapex.webui.app import create_app

    return TestClient(create_app(db_path=str(database),
                                 manifest_path=str(manifest)))


def _ask_the_route(panel, monkeypatch, robots, key="MADAR") -> dict:
    """`GET /api/sources/{key}/robots` over a site whose robots.txt answers
    `robots`, read offline through a stubbed client."""
    real_client = httpx.Client

    def stubbed_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(
            lambda request: robots)
        return real_client(*args, **kwargs)
    monkeypatch.setattr(httpx, "Client", stubbed_client)
    try:
        response = panel.get(f"/api/sources/{key}/robots")
    finally:
        monkeypatch.setattr(httpx, "Client", real_client)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_route_says_madars_crawl_would_be_blocked(panel, monkeypatch):
    """MADAR's real manifest entry, a served file that disallows /graphql:
    the look must say obeying would block everything -- the url the crawl
    asks for, not the root the file allows."""
    shown = _ask_the_route(panel, monkeypatch,
                           httpx.Response(200, text=MADAR_FILE))

    assert shown["found"] is True, shown
    assert shown["would_block_everything"] is True, shown
    assert "disallows the pages this source crawls" in shown["summary"], shown


def test_the_route_claims_nothing_when_madar_publishes_no_robots_txt(
        panel, monkeypatch):
    """No file, nothing claimed -- with MADAR's entry urls passed for judging
    all the same."""
    shown = _ask_the_route(panel, monkeypatch, httpx.Response(404))

    assert shown["found"] is False, shown
    assert shown["would_block_everything"] is False, shown
    assert "no robots.txt" in shown["summary"], shown


def test_the_route_judges_a_browser_source_on_the_base_url_alone(
        panel, monkeypatch):
    """The browser transport reads no robots.txt, so the look claims nothing
    about that crawl's own urls."""
    shown = _ask_the_route(panel, monkeypatch,
                           httpx.Response(200, text=MADAR_FILE),
                           key="MADAR_BROWSER")

    assert shown["crawl_reads_robots"] is False, shown
    assert shown["summary"].startswith("www.madar.com: allows this source"), shown


def test_the_route_answers_for_a_source_whose_family_has_no_connector(
        panel, monkeypatch):
    """A source listed before its connector is built (`family: TBD-probe`) is
    unknown to the registry. The look answers from the base url, and does not
    fail."""
    shown = _ask_the_route(panel, monkeypatch,
                           httpx.Response(200, text=MADAR_FILE),
                           key="AHMEDELSALLAB")

    assert shown["found"] is True, shown
    assert shown["would_block_everything"] is False, shown


# ---- the two kinds the route meets that are not SourceEntry ---------------------
#
# The route has served directories since #1584, and a tender since its registry
# joined `shipped_with`'s fallback chain. Neither carries a `family`, so the
# registry -- which asks `source.family` first -- must never see them: the
# route's isinstance guard is what keeps the look at the base url for both.

def test_the_route_answers_for_a_directory_judged_on_the_base_url_alone(
        panel, monkeypatch):
    """With the guard's isinstance term gone, the Directory reaches the
    registry and the look 500s for every directory source. It answers 200,
    judged on the base url alone."""
    shown = _ask_the_route(panel, monkeypatch,
                           httpx.Response(200, text=MADAR_FILE),
                           key="muqawil_org")

    assert shown["found"] is True, shown
    assert shown["would_block_everything"] is False, shown
    assert shown["summary"] == ("muqawil.org: allows this source, "
                                "asks for no delay"), shown


def test_the_route_answers_for_a_tender_judged_on_the_base_url_alone(
        panel, monkeypatch):
    """The other kind the route can meet: a TenderSource also carries no
    family, so the same guard keeps the registry out of its answer."""
    shown = _ask_the_route(panel, monkeypatch,
                           httpx.Response(200, text=MADAR_FILE),
                           key="worldbank_org")

    assert shown["found"] is True, shown
    assert shown["would_block_everything"] is False, shown
    assert shown["summary"] == ("search.worldbank.org: allows this source, "
                                "asks for no delay"), shown
