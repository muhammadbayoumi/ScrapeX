"""The third finding of #1410: an HTML body served with 200 is not a robots file.

A single-page site answers every path with its shell --
``www.sikaegshop.com/robots.txt`` returned its 12,772-byte Next.js page, status
200, ``Content-Type: text/html`` -- and ``HttpFetcher.read_robots`` took the body
as the file. No line of a web page is a rule, so the look answered ``found:
true``, "allows this source, asks for no delay", for a site that never published
a rules file. The owner's ruling on #1413 already covers it: a robots.txt that
cannot be read is treated as if the site had none -- the tool's own rules apply
-- and the run's log says so once per host. A 200 is an ANSWER, not the server's
or the network's failure, so the crawl does not pause (#1585's rule is
untouched).

Driven through the real HttpFetcher over a stubbed transport, as
tests/test_what_robots_reports_is_what_the_crawl_does.py does; the route test
mirrors ``test_the_route_says_which_robots_txt_it_read`` there.
"""
from __future__ import annotations

import httpx
import pytest

from scrapex.connectors.base import HttpFetcher, RobotsUnreachable
from scrapex.robots import RobotsChoice, decide, inspect

HOST = "shop.test"
PAGE = f"https://{HOST}/products/1"
#: A web page: no line of it is a robots rule. What sikaegshop served was a
#: 12,772-byte Next.js shell; this is the same shape, small.
SHELL = ('<!DOCTYPE html>\n<html>\n<head><title>Shop</title></head>\n'
         '<body><div id="__next">single-page shell</div></body>\n</html>\n')


def _over(content_type: str | None) -> HttpFetcher:
    """A fetcher whose site answers EVERY path with its HTML shell -- a
    single-page site -- under the content type named (None sends none)."""
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {} if content_type is None else {"Content-Type": content_type}
        return httpx.Response(200, content=SHELL.encode(), headers=headers)

    fetcher = HttpFetcher(min_interval_s=0.0, jitter=0.0)
    fetcher._client = httpx.Client(transport=httpx.MockTransport(handler),
                                   follow_redirects=True)
    return fetcher


@pytest.fixture(autouse=True)
def _no_real_sleeping(monkeypatch):
    """The 503 test retried under the crawl's own backoff; nobody waits that."""
    now = [1_000.0]

    def sleep(seconds):
        now[0] += seconds
    monkeypatch.setattr("scrapex.connectors.base.time.monotonic", lambda: now[0])
    monkeypatch.setattr("scrapex.connectors.base.time.sleep", sleep)


# ---- the read: a web page is not the file -------------------------------------

@pytest.mark.parametrize("content_type", [
    pytest.param("text/html; charset=utf-8", id="lowercase"),
    pytest.param("Text/HTML; charset=utf-8", id="capitalised"),
])
def test_an_html_page_served_as_robots_txt_is_not_read_as_one(content_type):
    read = _over(content_type).read_robots(PAGE)

    assert read.text is None, "the page was parsed as the rules file"
    assert read.unreadable == "HTML page", read
    assert read.unreachable is False, "a 200 is an answer: the crawl does not pause"


def test_a_text_plain_200_is_still_the_file():
    read = _over("text/plain").read_robots(PAGE)

    assert read.text == SHELL
    assert read.unreadable == ""
    assert read.unreachable is False


def test_a_200_with_no_content_type_is_still_the_file():
    read = _over(None).read_robots(PAGE)

    assert read.text == SHELL
    assert read.unreadable == ""
    assert read.unreachable is False


def test_a_404_is_still_no_file_with_nothing_written():
    def no_file(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404 if str(request.url).endswith("/robots.txt") else 200)

    fetcher = HttpFetcher(min_interval_s=0.0, jitter=0.0)
    fetcher._client = httpx.Client(transport=httpx.MockTransport(no_file))

    read = fetcher.read_robots(PAGE)

    assert read.text is None and read.unreadable == "" and read.unreachable is False
    assert fetcher.degradations == [] and fetcher.robots_warnings == []


def test_a_503_is_still_unreachable_and_pauses():
    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    fetcher = HttpFetcher(min_interval_s=0.0, jitter=0.0)
    fetcher._client = httpx.Client(transport=httpx.MockTransport(down))

    with pytest.raises(RobotsUnreachable):
        fetcher.get(PAGE)


# ---- what the owner is shown, and what the crawl does -------------------------

def test_the_look_on_an_html_page_says_the_file_could_not_be_read():
    fetcher = _over("text/html; charset=utf-8")
    read = fetcher.read_robots(PAGE)

    report = inspect(PAGE, read.text, user_agent=fetcher._user_agent,
                     unreadable=read.unreadable, unreachable=read.unreachable)

    assert report.found is False, "a page the site never published was called a file"
    assert report.unreadable == "HTML page"
    assert report.summary() == f"{HOST}: robots.txt could not be read (HTML page)"


def test_decide_lets_the_crawl_go_on_under_the_tools_own_rules():
    fetcher = _over("text/html; charset=utf-8")
    read = fetcher.read_robots(PAGE)
    report = inspect(PAGE, read.text, user_agent=fetcher._user_agent,
                     unreadable=read.unreadable, unreachable=read.unreachable)

    verdict = decide(report, RobotsChoice.DEFAULT, url_disallowed=True)
    a_403 = decide(inspect(PAGE, None, unreadable="HTTP 403"), RobotsChoice.DEFAULT,
                   url_disallowed=True)

    assert verdict.may_fetch is True
    assert verdict.reason.endswith("HTML page — nothing to obey"), verdict.reason
    assert verdict.reason == a_403.reason.replace("HTTP 403", "HTML page"), (
        "the same answer a 403 gives")


def test_a_source_set_to_obey_crawls_on_and_writes_the_line_once_per_host():
    fetcher = _over("text/html; charset=utf-8")
    fetcher._robots_choice = "obey"

    assert fetcher.get(PAGE).status_code == 200, "the page was not fetched"
    fetcher.get(PAGE + "?again=1")

    notes = [w for w in fetcher.degradations if "could not be read" in w]
    assert len(notes) == 1, f"one host, {len(notes)} lines: {fetcher.degradations}"
    assert "HTML page" in notes[0] and HOST in notes[0], notes[0]
    assert "tool's own rules apply" in notes[0], notes[0]
    assert not any("could not be read" in w for w in fetcher.robots_warnings), (
        fetcher.robots_warnings)


# ---- the route the panel reads ------------------------------------------------

ROUTE_SOURCES = {"DEF": ("default", None)}


@pytest.fixture(scope="module")
def panel(tmp_path_factory):
    """One warehouse and one manifest for the source the route is asked about,
    as tests/test_what_robots_reports_is_what_the_crawl_does.py stands its up."""
    import os
    import subprocess
    import sys

    import yaml
    from fastapi.testclient import TestClient

    root = tmp_path_factory.mktemp("route")
    sources = []
    for key, (choice, custom) in ROUTE_SOURCES.items():
        block = {"source_key": key, "source_name": key, "base_url": f"https://{HOST}",
                 "family": "custom-json-api", "cadence": "daily", "authority": "shop",
                 "active": False, "currency": "SAR", "default_region": "SA",
                 "vat_mode": "incl", "robots": choice,
                 "extract": [{"kind": "product_prices", "scope": "census"}]}
        if custom:
            block["robots_custom"] = custom
        sources.append(block)
    manifest = root / "sources.yaml"
    manifest.write_text(yaml.safe_dump({"sources": sources}), encoding="utf-8")
    database = root / "engine.db"
    made = subprocess.run([sys.executable, "-m", "scrapex.cli", "init-db",
                           "--db", str(database)],
                          env=dict(os.environ, SCRAPEX_SOURCES=str(manifest)),
                          capture_output=True, text=True, timeout=300)
    assert made.returncode == 0, made.stderr

    from scrapex.webui.app import create_app

    return TestClient(create_app(db_path=str(database), manifest_path=str(manifest)))


def test_the_route_reports_the_page_as_unreadable_not_found(panel, monkeypatch):
    """The panel's look says what the crawl does: no file was read, the crawl
    goes on, and the summary carries the reason the log will carry."""
    real_client = httpx.Client

    def stubbed_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(
            lambda request: httpx.Response(200, text=SHELL, headers={
                "Content-Type": "text/html; charset=utf-8"}))
        return real_client(*args, **kwargs)
    monkeypatch.setattr(httpx, "Client", stubbed_client)
    try:
        response = panel.get("/api/sources/DEF/robots")
    finally:
        monkeypatch.setattr(httpx, "Client", real_client)

    assert response.status_code == 200, response.text
    shown = response.json()
    assert shown["unreadable"] == "HTML page", shown
    assert shown["found"] is False, shown
    assert shown["would_block_everything"] is False, shown
    assert "robots.txt could not be read (HTML page)" in shown["summary"], shown
