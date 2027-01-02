"""Connector contract + fetchers (ENGINEERING.md A1, A2, A3, F5, S7).

One SiteConnector per source; families share base classes ONLY once proven
(A3). Connectors never import each other; everything downstream of FetchAsync
is uniform: ScrapedTable -> funnel payload -> ingest.
"""
from __future__ import annotations

import math
import random
import re
import ssl
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    # Named here so the annotation on `_robots_reports` resolves for a reader
    # and for a checker. The RUNTIME import stays inside `_request`, where the
    # module is actually used — scrapex.robots imports nothing from here, but
    # keeping the runtime edge where it is costs nothing and adds no cycle.
    from ..robots import RobotsReport

    # Only annotated here: the rules arrive built, from `source_settings.effective`.
    from ..source_settings import SourceRules

import httpx

from ..config import SourceEntry, refusal, refused_host
from ..payload import FunnelPayload, new_payload, utc_now_iso
from ..vocab import ExtractKind, Fetcher, PayloadClient

# THE FALLBACK UA — and why it no longer names this tool.
#
# It read `ScrapeX/0.1 (+contact: owner)` until the owner asked what a published
# installation tells a site about the person running it. The answer was: the
# tool's name, in every request, from every user. That name buys nothing — it is
# not a contact anyone can reach ("owner" is not an address) and no site has a
# rule keyed to it — and it costs the one thing a request CAN hide. Everything
# else a site learns (the IP, the TLS handshake, the pace) comes from the
# network or from politeness and is not ours to withhold; this string is.
#
# `resolve_user_agent` prefers the panel's OWN Chrome, so this literal is the
# floor, reached only with no panel: the CLI and the tests. It is deliberately
# the same string sources.yaml already declares for ADVANCEDCASTLE — one
# known-good UA in the repo, not two that can drift apart.
#
# NOT rotation, and not per-request disguise: one stable identity that stops
# when a site says stop. `HttpFetcher`'s doctrine below refuses the former and
# is untouched by this.
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36")


def _accept_encoding() -> str:
    """Only what this build can actually decode, in Chrome's order.

    This was written as the literal `gzip, deflate, br, zstd` — Chrome's own
    string — and that was a promise this build cannot keep: `brotli` is not
    installed, so `httpx` has no `br` decoder and a server that took the offer
    would have answered with a body nothing here could read. Measured before it
    shipped; the header now says what is true.

    Asking httpx rather than keeping a list means installing `brotli` starts
    advertising `br` with no edit here, and never advertises it otherwise.
    """
    from httpx._decoders import SUPPORTED_DECODERS

    # Chrome's ORDER, filtered — not the registry's, which is alphabetical and
    # carries `identity`.
    return ", ".join(name for name in ("gzip", "deflate", "br", "zstd")
                     if name in SUPPORTED_DECODERS)


def browser_headers(user_agent: str, hints: str = "") -> dict[str, str]:
    """The headers that go WITH an agent, so the request stops contradicting it.

    A UA string alone is half a disguise, and measured it was the smaller half:
    the crawl sent 5 headers where Chrome sends 13. A request announcing Chrome
    while sending `Accept: */*` and no `Sec-CH-UA` at all describes a client
    that does not exist — arguably louder than one that never claimed to be a
    browser, which is why this ships with the agent rather than after it.

    DERIVED FROM THE AGENT IN USE, never from a constant. The agent is normally
    the panel's own Chrome and moves with it, so a fixed `Sec-CH-UA` here would
    announce one version while the UA announced another — a mismatch no real
    browser produces and a cheaper tell than the one it replaced.

    `hints` is the panel's own `navigator.userAgentData.brands`, already
    formatted. Chrome's GREASE brand ("Not?A_Brand" and friends) is deliberately
    unstable and cannot be computed from a version number, so when the panel has
    reported it we send exactly what the browser sends; the derivation below is
    only for when it has not.

    A NON-CHROME AGENT GETS NO CHROME HINTS. A source that declares its own
    agent (F5) means it, and `Sec-CH-UA` bolted onto a non-Chrome UA would be a
    contradiction of the kind this function exists to remove.

    WHAT THIS DOES NOT BUY. Header parity is not request parity: the TLS
    handshake still says Python, and header ORDER is only approximated here.
    This closes the gap a plain log or a header rule sees, not a real anti-bot
    system — see the module docstring on what this project does not attempt.
    """
    headers = {
        # Chrome's own, not `*/*`. This was the most visible tell after the UA.
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
                  "image/avif,image/webp,image/apng,*/*;q=0.8,"
                  "application/signed-exchange;v=b3;q=0.7",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": _accept_encoding(),
        "User-Agent": user_agent,
    }

    chrome = re.search(r"Chrome/(\d+)", user_agent)
    if not chrome:
        return headers

    if hints:
        headers["Sec-CH-UA"] = hints
    else:
        # The shape Chrome uses, with a GREASE entry that is plausible rather
        # than correct — see above. Reported hints are always preferred.
        version = chrome.group(1)
        headers["Sec-CH-UA"] = (f'"Chromium";v="{version}", '
                                f'"Google Chrome";v="{version}", '
                                f'"Not?A_Brand";v="24"')
    headers["Sec-CH-UA-Mobile"] = "?1" if "Mobile" in user_agent else "?0"
    for needle, platform in (("Windows NT", "Windows"), ("Macintosh", "macOS"),
                             ("Android", "Android"), ("X11", "Linux")):
        if needle in user_agent:
            headers["Sec-CH-UA-Platform"] = f'"{platform}"'
            break

    # THE NAVIGATION SET. A crawl fetches pages, which is what a browser calls a
    # navigation; a sitemap or a JSON endpoint would carry `empty`/`cors` in a
    # real browser, so these are right for the great majority and approximate
    # for the rest. Approximate beats absent: absent is the state that said
    # "not a browser" outright.
    headers["Sec-Fetch-Dest"] = "document"
    headers["Sec-Fetch-Mode"] = "navigate"
    headers["Sec-Fetch-Site"] = "none"
    headers["Sec-Fetch-User"] = "?1"
    headers["Upgrade-Insecure-Requests"] = "1"
    return headers

# WHY ONE SHARED SSL CONTEXT (2026-07-31)
#
# Every httpx.Client() builds its own, and building one here costs 1.6 SECONDS —
# not on the network, before a single byte is sent. cProfile puts 5.921s of 5.929s
# for three constructions inside one C call: _ssl._SSLContext.load_verify_locations.
# certifi's cacert.pem is 240 KB and this box has resident on-access AV, so OpenSSL
# re-reads it through the scanner every time. Same certificates from memory
# (cadata) cost 139 ms, so it is the file read, not the parse. Measured here:
#
#   httpx.Client()                          1633.1 ms
#   httpx.Client(verify=<shared context>)       0.6 ms      2700x
#
# It does NOT amortise: six consecutive builds ran 4083, 1744, 2121, 2503, 1675,
# 1601 ms. Nothing about that is ScrapeX's doing. What WAS ours is how often we
# paid it. The job worker built a fetcher on every poll while holding the
# warehouse write lock (jobs.py), so an idle engine burned ~42% of a core and
# stalled the owner's job inserts; the test suite paid it 37 times per run
# (10% of total wall clock).
#
# The context is built once, lazily, and shared. ssl.SSLContext is documented as
# safe for concurrent use once configured and nothing here mutates it afterwards.
# Verification is UNCHANGED — this is httpx's own default context, built via
# httpx.create_ssl_context(), just not rebuilt per client.
_SSL_CONTEXT: ssl.SSLContext | None = None
_SSL_CONTEXT_LOCK = threading.Lock()


def shared_ssl_context() -> ssl.SSLContext:
    """httpx's default CA-verifying context, built once per process."""
    global _SSL_CONTEXT
    if _SSL_CONTEXT is None:
        with _SSL_CONTEXT_LOCK:
            if _SSL_CONTEXT is None:      # another thread may have won the race
                _SSL_CONTEXT = httpx.create_ssl_context()
    return _SSL_CONTEXT


@dataclass
class ScrapedTable:
    """The raw normalized-row shape EVERY connector emits.

    Deliberately header[] + rows[][] of raw strings — the same shape the
    add-in's StreamingTsvReader yields, so downstream mapping is uniform and
    typing/cleaning happens once, later, in normalize + ingest (Q2).
    """

    source_key: str
    kind: ExtractKind
    source_url: str
    header: list[str]
    rows: list[list[str]] = field(default_factory=list)
    # Parts of a multi-page source that failed while the rest succeeded. Carrying
    # on when one page breaks is correct (Q3); silently dropping the fact that it
    # broke is not. GPP hid a whole energy type this way — four pages parsed,
    # electricity matched nothing, and the run reported plain success.
    # Deliberately NOT in to_payload: this describes the RUN, not the data, and
    # the payload contract is frozen across engines.
    warnings: list[str] = field(default_factory=list)
    # A warning says something went wrong and was contained. A DEFECT says more:
    # the data this run produced is KNOWN to be degraded, so the run may not be
    # reported clean. capture seeds these into the ingest result's errors, which
    # is what crawl_run.errors_count counts and what S8 alerts on. The distinction
    # is not academic: magento's English store failing was a warning, and that
    # warning was the only trace of a half-brand rewriting the price identity of
    # every offer the source publishes.
    defects: list[str] = field(default_factory=list)
    # Resume checkpoint for a multi-page source: a filename-safe id
    # ([A-Za-z0-9_-]) for the PAGE this table came from, empty when the
    # connector is single-page. The job journal embeds it in the payload's
    # FILENAME — never in the payload itself (same frozen-contract rule as
    # warnings) — and hands the journaled tokens back to the connector as
    # skip_tokens on resume, so a paused 400-page crawl re-fetches only what
    # it has not already fetched.
    page_token: str = ""
    # Products this table's connector met and deliberately did not emit. Not in
    # to_payload, like warnings. A complete crawl marks what it did not find as
    # no longer listed (ingest.mark_unlisted_products), and a product it refused
    # is on the site all the same: madar's "publishes a price RANGE" is not gone.
    refused_products: list[str] = field(default_factory=list)
    # Exchange rates the SITE ITSELF publishes: ISO code -> units per USD.
    # A storefront that prices for more than one country prints the rate it
    # converts with in its own page bootstrap. That number is a fact ABOUT THE
    # SOURCE, not a row of its data, so it travels the same road as warnings
    # and defects and is deliberately NOT in to_payload — the payload contract
    # is frozen across engines. capture writes these to currency_rate under
    # source_kind='shop', where 0054 guarantees a storefront's rate can never
    # be read as a market rate.
    published_rates: dict[str, float] = field(default_factory=dict)

    def to_payload(self, client: PayloadClient = PayloadClient.CLI, run_ref: str | None = None) -> FunnelPayload:
        return new_payload(
            source_key=self.source_key,
            kind=self.kind,
            client=client,
            scraped_at=utc_now_iso(),
            source_url=self.source_url,
            header=self.header,
            rows=self.rows,
            run_ref=run_ref,
        )


@runtime_checkable
class SiteConnector(Protocol):
    """One implementation per source. The ONLY site-specific code in the system."""

    connector_id: str

    def fetch(self, source: SourceEntry) -> Iterable[ScrapedTable]:
        """Fetch + parse this source into raw tables. Implementations own:
        transport choice, pagination, encoding, selectors, shape assertions (Q4).
        Yield one ScrapedTable per logical table (streaming, F3)."""
        ...


class ConnectorRegistry:
    """source_key -> connector. Explicit registration, no magic discovery (P5)."""

    def __init__(self) -> None:
        self._by_source: dict[str, SiteConnector] = {}

    def register(self, source_key: str, connector: SiteConnector) -> None:
        if source_key in self._by_source:
            raise ValueError(f"connector already registered for {source_key!r}")
        self._by_source[source_key] = connector

    def get(self, source_key: str) -> SiteConnector:
        try:
            return self._by_source[source_key]
        except KeyError:
            raise KeyError(
                f"no connector registered for {source_key!r} — is its module imported?"
            ) from None


class CrawlBlocked(RuntimeError):
    """The site is refusing us repeatedly. Stop the run; do not keep pushing."""


class CrawlInterrupted(CrawlBlocked):
    """The OWNER asked this run to stop, mid-fetch.

    Subclasses CrawlBlocked deliberately: every connector isolates per-page
    errors with a broad except but re-raises CrawlBlocked explicitly, so the
    interrupt inherits guaranteed propagation through all of them — a fresh
    exception type would be swallowed by the first `except Exception` page
    guard and the run would sail on for another quarter hour.
    """

    def __init__(self, control: str):
        super().__init__(f"the owner asked to {control} this run")
        self.control = control


class RobotsUnreachable(CrawlBlocked):
    """The site's robots.txt could not be reached: a 5xx, or no answer at all.

    RFC 9309 §2.3.1.4 makes that "complete disallow" (ES-2, the owner's ruling on
    #1585), so the run for this site PAUSES -- as a block by the site does since
    #1448 -- rather than crawling under the tool's own rules, which is what #1413
    did with it. A CrawlBlocked for the reason CrawlInterrupted gives: every
    connector's per-page guard already re-raises one, so no page of the host goes
    out after it and no guard needs a new clause.
    """

    def __init__(self, reason: str, brief: str | None = None):
        super().__init__(reason)
        #: The row's short form, which `stopped_brief` reads (#1772).
        self.brief = brief


class HostRefused(CrawlBlocked):
    """A request was about to go to a host ScrapeX never contacts (`config.REFUSED_HOSTS`).

    Raised by the client's request hook, before DNS or a connection, on every hop --
    a redirect from a harmless page included. A CrawlBlocked for the reason
    CrawlInterrupted gives: every per-page guard re-raises one, so the run of the
    source that led here stops at the first such request instead of trying again page
    after page. Not a pause: Resume would only be refused again, so every runner
    settles it as a failure (`jobs`, `directoryjob.pause_for_the_site`).
    """


def refuse_listed_host(request: httpx.Request) -> None:
    """The httpx request hook that keeps every fetcher away from a refused host.

    `raw_host` is the ASCII form httpx will resolve, so a Unicode spelling is checked
    as the name it becomes.
    """
    entry = refused_host(request.url.raw_host.decode("ascii"))
    if entry is not None:
        raise HostRefused(refusal(entry))


def stopped_brief(blocked: CrawlBlocked) -> str:
    """What the panel's row says stopped a site's run: the engine's own short form (#1772).

    `stopped_because` is the log's sentence, and the breaker's is three clauses and a URL.
    The row, the notice and the notification show this instead, so no surface shortens the
    engine's words by itself. A stop with no short form says its whole sentence.
    """
    return getattr(blocked, "brief", None) or stopped_because(blocked)


def stopped_because(blocked: CrawlBlocked) -> str:
    """How a job log names what stopped a site's run -- ONE spelling for every runner.

    AN UNREACHABLE robots.txt IS NOT A BLOCK, and "blocked by the site" over a
    refused connection would send him looking for a ban that does not exist. Its
    own sentence already names the host, the status and RFC 9309 (ES-2). A refused
    host is not a block by the site either: the refusal is ours, and says so.
    """
    if isinstance(blocked, (RobotsUnreachable, HostRefused)):
        return str(blocked)
    return f"blocked by the site ({blocked})"


# A stated total longer than this is not a count: no shop lists a quintillion products,
# 18 digits is the most a signed 64-bit count holds, and Python's own limit (4,300
# digits) sits far above it -- past that limit int() raises and takes the run with it.
# Such a total reads as no total (#2150, finding 1).
_TOTAL_DIGITS_AT_MOST = 18


def census_met(met: Iterable[str], totals: Iterable[object]) -> tuple[bool, str]:
    """Whether a walk met every product the site states it lists, and the line saying how
    close it came (#2136).

    `totals` holds the total each page the walk read stated, first to last. A walk can
    reach the last page a site states and still miss a product: something inserted or
    removed earlier in the sort moves one across a page edge mid-walk. An insertion
    repeats a product on two pages, which only the distinct ids show (#1917). A removal
    from a page already read lowers the total every later page states, and the walk then
    meets exactly that lower total, so every page must state the same total (#1841). One
    case still proves falsely, said by id: a product the walk already met is removed and a
    new one is added, both between the same two page reads. The walk then misses the new
    product, or one that the removal or a re-sort moved onto a page already read, and no
    response shows the difference (#2144). A re-sort with nothing removed adds no id to
    count, so a product it makes the walk miss leaves the total unmet.

    A product listed with no id proves nothing, because it could be any product: one the
    stated total counts, or one it leaves out (#2138). jsonld's `census_proven` and shopify's
    `unnamed` decide the same. An id is missing exactly when the row builder calls a field
    missing, None or "" (`rowspec.py:376`): a " " id lands as a product under that string,
    so it counts as one. A total not written in ASCII digits alone proves nothing: a float,
    a negative, a boolean, an absent or empty header. A total too long to be a count
    proves nothing either (`_TOTAL_DIGITS_AT_MOST`): reading it with `int()` would raise
    past Python's own 4,300-digit limit and fail the run (#2150, finding 1).

    The line goes to the job log on every run, proven or not, so a source whose stated
    total is never met shows by how much (his ruling on #2136). It names the products
    listed with no id, so a count that meets the total never reads as a proof.
    """
    ids = ["" if pid is None else str(pid) for pid in met]
    unnamed = ids.count("")
    distinct = len(set(ids) - {""})
    nameless = f"; {unnamed} listed with no id" if unnamed else ""
    texts = [str(total).strip() for total in totals]   # None, True, 2.0: "None", "True", "2.0"
    read = [int(text) for text in texts if text.isascii() and text.isdigit()
            and len(text) <= _TOTAL_DIGITS_AT_MOST]
    if not read:
        return False, (f"met {distinct}, and the site stated no total to check it "
                       f"against{nameless}")
    if len(read) < len(texts):
        return False, (f"met {distinct}, and {len(texts) - len(read)} of the {len(texts)} "
                       f"pages read stated no total to check it against{nameless}")
    if min(read) != max(read):
        return False, (f"met {distinct}, and the pages read stated different totals, from "
                       f"{min(read)} to {max(read)}{nameless}")
    if unnamed:
        return False, (f"met {distinct} of {read[0]} stated, and {unnamed} listed with no id, "
                       "which could be any product")
    return distinct == read[0], f"met {distinct} of {read[0]} stated"


def declare_frontier(fetcher, pages: int) -> None:
    """"I now know I will fetch `pages` more pages" — for any fetcher, or none.

    THE ONE GUARD, so no connector grows its own. A connector is handed whatever
    fetcher its caller built, and the connector tests build minimal fakes with
    just the methods under test: reaching straight for `expect_requests` turned a
    progress-display improvement into an AttributeError that failed real crawls
    of magento and salla. A display fact must never be able to do that.

    The fetcher, when it can hear this, uses it to give the Activity panel a
    denominator that is a count rather than a guess (HttpFetcher.expect_requests).
    A fetcher that cannot falls back to the panel's dated estimate, which is a
    worse number and an honest one.
    """
    declare = getattr(fetcher, "expect_requests", None)
    if declare is None:
        return
    try:
        declare(pages)
    except Exception:
        pass


def fetch_slot(fetcher, requests: int) -> dict:
    """What a fetcher has counted, in the one shape the panel's numerator reads.

    THE ONE SPELLING, and it is here for `declare_frontier`'s reason one function up:
    this is the other half of the same conversation — that one tells the fetcher what is
    coming, this one tells the panel what has happened. It lived in three places before
    (`capture.py`'s `measurements`, `directoryjob`'s `_measured`, and a fourth built by
    hand at a cell boundary) and had already drifted: the directory crawl's copy omitted
    `not_modified`, `retries`, `pace_s` and `honouring_delay`, so the one collector that
    runs for twenty-four hours showed none of the politeness rows
    `extension/app.js::activityCounters` draws, on a fetcher that carries all four.

    `webui/app.py::_fetch_progress` is the consumer and it reads `requests`, `state`,
    `expected`, `basis` and `as_of`; the other four are per-source rows beside them.

    GUARDED ON THE FETCHER exactly as `declare_frontier` is, and for the same measured
    reason: a caller may hold a minimal fake, and a display fact must never be able to
    raise. `fetcher=None` returns the numerator alone.
    """
    live: dict = {"requests": int(requests), "state": "fetching"}
    if fetcher is None:
        return live
    # A connector that enumerated its frontier outranks the estimate seeded from the
    # last successful run: it counted, the estimate guessed.
    expected = getattr(fetcher, "expected_requests", None)
    if expected:
        live["expected"] = int(expected)
        live["basis"] = "declared"
        live["as_of"] = None
    # 304s are the single best sign a recurring crawl is being cheap and polite, and
    # retries the best early sign a site is pushing back.
    live["not_modified"] = int(getattr(fetcher, "not_modified_count", 0) or 0)
    live["retries"] = int(getattr(fetcher, "retry_count", 0) or 0)
    # The pace IN FORCE, which is not the setting: robots.txt can raise it, and whether
    # that was honoured is the owner's own per-run choice. A run that was fast because
    # the site asked for nothing and one that was fast because we overrode a 10s delay
    # must not look identical while it happens.
    live["pace_s"] = float(getattr(fetcher, "_min_interval_s", 0.0) or 0.0)
    live["honouring_delay"] = bool(getattr(fetcher, "_honour_crawl_delay", True))
    return live


@dataclass(frozen=True)
class RobotsRead:
    """What one read of a host's robots.txt came back with (`HttpFetcher.read_robots`)."""

    #: The file asked for, so a report about a source that reads two hosts can say
    #: which one it means.
    url: str
    #: The file, when it was served (200). None for no file or no answer.
    text: str | None
    #: Why it could not be read, when it could not: "HTTP 403", "HTML page" (a
    #: 200 whose body is a web page, not the file -- #1410), "ConnectError: ...".
    #: Empty for a readable 200 and for a 404, which is an answer: there is no
    #: file.
    unreadable: str
    #: RFC 9309 §2.3.1.4: the crawl must pause (`robots.is_unreachable`).
    unreachable: bool
    #: Only from `read_robots(answer_promptly=True)`: the site asked to be retried
    #: after this many seconds, more than the route will wait. The crawl waits it.
    retry_after_s: float | None = None
    #: Only from `read_robots(answer_promptly=True)`: the retries' time budget ran out
    #: before their attempts did. The crawl would have kept retrying.
    cut_short: bool = False


class RobotsDisallowed(RuntimeError):
    """This source is set to obey robots.txt, and robots.txt said no.

    Its own class because the alternative -- returning nothing, or a 403-shaped
    failure -- makes a deliberate refusal indistinguishable from a site being
    down, and those need opposite responses from the owner.
    """


class HttpFetcher:
    """Shared polite HTTP transport (F5): rate-limited, retrying, one UA.

    Connectors receive a fetcher; they never build their own httpx client, so
    politeness and retry policy stay in one place (Q1).

    STAYING UNBLOCKED ACROSS A LARGE CRAWL
    --------------------------------------
    A source like globalpetrolprices needs ~845 country pages for original
    local-currency prices. The way through that is not to look less like a bot;
    it is to cost the server almost nothing and to stop the moment it objects.
    Four mechanisms, in order of how much they help:

    1. CONDITIONAL REQUESTS. Every response's ETag / Last-Modified is kept and
       replayed on the next crawl. An unchanged page then answers 304 with no
       body at all. Prices move weekly, so after the first pass the great
       majority of a re-crawl is 304s — cheaper for the server than for us, and
       the single biggest reason a large recurring crawl stays welcome.
    2. BACK OFF WHEN TOLD TO. 429 and 503 are honoured, including Retry-After,
       with exponential backoff. This was documented as "retrying" and was not
       implemented at all: any 429 simply raised and killed the run.
    3. JITTER. A request exactly every 1.000s is a machine signature and hits
       rate limiters in phase. The interval is randomised around its base.
    4. A CIRCUIT BREAKER. After enough consecutive refusals the run raises
       CrawlBlocked instead of hammering a site that has already said no.

    Deliberately NOT here: user-agent rotation, proxy rotation, header
    spoofing, CAPTCHA handling. Those evade a decision the site has made. The
    UA stays honest and contactable, and when the site says stop, we stop.
    """

    # Refusals in a row before we accept that the answer is no.
    BLOCK_LIMIT = 5
    # Exponential-backoff ceiling for OUR OWN retries.
    MAX_BACKOFF_S = 120.0
    # A server-named Retry-After is the site telling us its price; honouring
    # two minutes of a requested hour is not honouring it. 15 minutes is the
    # most a single retry will wait — beyond that the wait is noted and capped,
    # not silently shrunk to 120s as before.
    MAX_RETRY_AFTER_S = 900.0
    RETRY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})
    # Statuses that may mean "not in that shape" rather than "not at all", and
    # so are worth one attempt without the optional parameters. 429 is NOT here:
    # it is about pace, and asking again immediately in any shape is the one
    # thing a rate-limited site has just told us not to do.
    DROP_STATUSES = frozenset({400, 403, 404, 414, 422})

    def __init__(
        self,
        user_agent: str = DEFAULT_USER_AGENT,
        min_interval_s: float = 1.0,  # F5: <= 1 req/s default
        timeout_s: float = 30.0,
        max_attempts: int = 3,
        jitter: float = 0.3,          # +/- 30% around the base interval
        honour_crawl_delay: bool = True,
                 robots_choice: str = "default",
                 robots_custom: dict | None = None,
                 obey_disallow: bool = False,
        client_hints: str = "",
    ) -> None:
        self._client = httpx.Client(
            headers=browser_headers(user_agent, client_hints),
            timeout=timeout_s,
            follow_redirects=True,
            # EVERY HOP, BEFORE IT LEAVES: httpx runs request hooks inside its
            # redirect loop, so a refused host is refused as a redirect target and
            # for its robots.txt too -- not only as the URL a connector asked for.
            event_hooks={"request": [refuse_listed_host]},
            verify=shared_ssl_context(),   # see the note above: 1633ms -> 0.6ms
            # THE LAST THING THE REQUEST SAID ABOUT ITSELF BEFORE ITS HEADERS.
            #
            # `browser_headers` made the crawl's headers match the agent it
            # claims; this is the layer under them. Chrome has spoken HTTP/2 to
            # every site that offers it for years, so a client announcing Chrome
            # over HTTP/1.1 contradicted itself during the TLS handshake —
            # before a single header was sent, and visible to any server without
            # reading one.
            #
            # NOT A PREFERENCE THE SITE CANNOT REFUSE: this adds "h2" to the
            # ALPN list offered at handshake and the SERVER chooses. A site that
            # speaks only HTTP/1.1 still gets HTTP/1.1, so nothing that works
            # today stops working.
            #
            # No fallback when `h2` is missing, deliberately. It is a hard
            # dependency (`httpx[http2]` in pyproject), so absent means a broken
            # install, and httpx's ImportError names the fix. Degrading quietly
            # would leave a crawl contradicting its own agent with nothing said.
            http2=True,
        )
        self._min_interval_s = min_interval_s
        self._last_request_at = 0.0
        #: Guards the pace, so N workers sharing this fetcher still make one
        #: request per interval. See `_throttle` for the measurement.
        self._throttle_lock = threading.Lock()
        self._max_attempts = max(1, max_attempts)
        self._jitter = max(0.0, min(jitter, 0.9))
        self._consecutive_refusals = 0
        # host -> parsed robots.txt (None = fetched and unusable). Loaded
        # lazily on the first request to each host. The manifest promised
        # "robots crawl-delay 10s — honored" for ELBUROJ and NOTHING read
        # robots.txt at all; a promise in a comment is not a mechanism.
        self._robots: dict[str, object] = {}
        #: host -> the file as it arrived, for the report.
        self._robots_text: dict[str, str] = {}
        #: host -> why `_robots_for` refused it. A refusal is an answer about
        #: the source, not the request, so it is given again without a second
        #: robots.txt fetch -- uncached, every page re-fetched the file.
        self._robots_refused: dict[str, ValueError] = {}
        #: host -> why its robots.txt could not be reached (ES-2). Cached for the
        #: refusal's reason: every later request of that host re-raises without a
        #: second robots.txt fetch, and without a page fetch either.
        self._robots_unreachable: dict[str, tuple[str, str]] = {}
        #: One robots.txt read per host, however many workers share this
        #: fetcher (#1572). Unlocked, every worker whose first request left
        #: before the first answer arrived fetched the file itself: 6 workers,
        #: 6 fetches, all outside the pacer.
        self._robots_lock = threading.Lock()
        self._user_agent = user_agent
        # The owner's per-run choice (2026-07-28). Default TRUE: a crawler that
        # ignores a site's asked-for pace by default is one that gets the owner
        # blocked without him choosing it. Turning it off is his to make and is
        # recorded in the run's warnings either way, so a job's log always says
        # which pace it ran at — otherwise a fast crawl and a polite one look
        # identical afterwards.
        self._honour_crawl_delay = honour_crawl_delay
        # WHOSE DECISION THIS FETCHER CARRIES. Passed in rather than read from
        # settings here, because one crawl can run several sources and each may
        # have answered differently -- a fetcher that looked the answer up would
        # give them all the same one.
        self._robots_choice = robots_choice
        self._robots_custom = robots_custom
        # NAMED AS THE SETTING IS. This read "because `HttpFetcher(**crawl_
        # settings(conn))` is a real call site" — it is not one any more. That
        # splat tied the constructor's keyword list to a settings dict nothing
        # kept in step, and it passed `user_agent=""` straight through, so the
        # rate refresh sent an empty User-Agent for as long as the owner typed
        # none. Every call names its arguments now.
        #
        # The names still match, because matching names are easier to follow
        # than a mapping — but that is now a convenience, not a constraint, and
        # tests/test_http_fetcher.py holds the line that actually matters: no
        # splat comes back.
        self._obey_disallow = obey_disallow
        #: host -> RobotsReport, so the file is read once and the report can be
        #: shown to the owner afterwards without fetching it again. Typed as the
        #: real thing rather than `object`: it was the latter, so nothing checked
        #: what went in, and `decide()` -- which needs a RobotsReport -- was
        #: being handed something the type system knew nothing about.
        self._robots_reports: dict[str, RobotsReport] = {}
        self.robots_warnings: list[str] = []
        # url -> {"ETag": ..., "Last-Modified": ...}, replayed on the next visit.
        self._validators: dict[str, dict[str, str]] = {}
        self.requests_count = 0   # recorded into crawl_run (F5 accounting)
        self.not_modified_count = 0
        self.retry_count = 0
        #: Requests this run had to make in a costlier shape because the site
        #: refused the efficient one, or ran without the site's robots.txt
        #: because it could not be read. Read into the run's warnings — a crawl
        #: that quietly costs ten times the requests is a bill nobody sees.
        self.degradations: list[str] = []
        #: (host, parameter) pairs proven refused, so the lesson is asked once
        #: on that host and never leaked to a second host the same connector
        #: happens to visit. A parameter name alone is not a site decision.
        self._refused_params: set[tuple[str, str]] = set()
        # How many requests this crawl expects to make IN TOTAL, once something
        # actually knows. None until then, and None is the honest answer: a
        # sitemap-driven connector learns its frontier before it fetches a
        # single product page, while a connector that discovers pages as it
        # walks genuinely cannot know, and must not be made to guess.
        #
        # It lives here because this object is already the one counting
        # requests: an expectation in a different unit from the count it is
        # compared against is how a progress bar starts lying. See
        # expect_requests below for the one arithmetic rule.
        self.expected_requests: int | None = None
        # Optional live-progress hook, called after EVERY completed request with
        # (requests_count, url). A 450-page country crawl used to be a quarter
        # hour of total silence — 0/1 sources, zero requests, a start-time
        # heartbeat — indistinguishable from a hang while everything was fine.
        # The display's failure must never become the crawl's: the call site
        # guards the hook.
        self.on_request = None
        # Called once with the new total whenever expect_requests raises it, so
        # a denominator reaches the panel the moment it is known instead of at
        # the next throttled request tick.
        self.on_expectation = None

    # ---- what this crawl expects to cost ------------------------------------

    def expect_requests(self, pages: int) -> None:
        """A connector declaring "I now know I will fetch `pages` more pages".

        Counted FROM THE REQUESTS ALREADY MADE, because that is the only way the
        expectation stays in the same unit as the counter it will be compared
        with: reading a sitemap index costs real requests before the frontier is
        known, and an expectation that ignored them would be short by exactly
        those pages and the bar would arrive at 100% early.

        The declaration only ever goes UP. A connector that enumerates a second
        frontier (a second sitemap, a second category tree) is adding to what it
        will fetch, not replacing it — and a bar that shrank mid-crawl would be
        the same lie in the other direction.

        The number remains an EXPECTATION and every screen that shows it says
        so: a retry, a 404 or a variant page can still make the real count
        differ. It is not a budget and nothing here enforces it.
        """
        try:
            more = int(pages)
        except (TypeError, ValueError):
            return                      # a display input never breaks a crawl
        if more < 0:
            return
        declared = self.requests_count + more
        if self.expected_requests is None or declared > self.expected_requests:
            self.expected_requests = declared
            if self.on_expectation is not None:
                # Published NOW rather than at the next request tick. That tick
                # is throttled to every tenth request to keep the writes free,
                # but a frontier is normally known while the count is still in
                # single figures — so waiting for it would leave every crawl
                # that DOES know its total showing "unknown" for its first ten
                # pages, which is the exact complaint being fixed.
                try:
                    self.on_expectation(declared)
                except Exception:
                    pass

    # ---- validators, so a repeat crawl can be answered with 304 -------------

    def fresh_session(self) -> HttpFetcher:
        """A SECOND fetcher with this one's settings and none of its state.

        For the rare case where a site's answer depends on the session itself
        and the crawl's session must not be disturbed. advancedcastle is the
        one: it pins the country in a cookie on a session's first request and
        thereafter redirects every URL to that country, so reading its Egyptian
        page on the crawl's own session returns the Saudi one — 200, no error —
        and asking for it FIRST would have turned every remaining product page
        Egyptian. A separate session answers the question and touches nothing.

        Deliberately a method here rather than a connector building its own
        client: politeness, retries and the honest UA stay defined in exactly
        one place (Q1). Deliberately NOT inheriting validators, robots cache or
        counters either — those describe the crawl, and this is not the crawl.
        The caller closes it.

        BUT IT DOES INHERIT THE SOURCE'S ROBOTS ANSWER (#1413). It did not: a
        Zid source set to `obey` stopped obeying the moment a connector asked
        for a fresh session, because the choice, the custom rule and the tool
        default all fell back to the constructor's defaults.
        """
        return HttpFetcher(
            user_agent=self._user_agent,
            min_interval_s=self._min_interval_s,
            timeout_s=self._client.timeout.read or 30.0,
            max_attempts=self._max_attempts,
            jitter=self._jitter,
            honour_crawl_delay=self._honour_crawl_delay,
            robots_choice=self._robots_choice,
            robots_custom=self._robots_custom,
            obey_disallow=self._obey_disallow,
        )

    def remember_validators(self, state: dict[str, dict[str, str]]) -> None:
        """Load validators kept from a previous crawl."""
        self._validators.update(state or {})

    def validators(self) -> dict[str, dict[str, str]]:
        """The validators to keep for the next crawl."""
        return dict(self._validators)

    def _conditional_headers(self, url: str, headers: dict | None) -> dict:
        stored = self._validators.get(url)
        if not stored:
            return headers or {}
        merged = dict(headers or {})
        if "ETag" in stored:
            merged.setdefault("If-None-Match", stored["ETag"])
        if "Last-Modified" in stored:
            merged.setdefault("If-Modified-Since", stored["Last-Modified"])
        return merged

    def _store_validators(self, url: str, response: httpx.Response) -> None:
        keep = {k: response.headers[k] for k in ("ETag", "Last-Modified")
                if k in response.headers}
        if keep:
            self._validators[url] = keep

    @staticmethod
    def _validator_url(url: str, params) -> str:
        """The exact resource a validator describes, including its query.

        An ETag for ``?page=1`` says nothing about ``?page=2``.  Keying the
        cache only by the path made the second live samehgabriel page inherit
        page one's validator and answer 304 with no JSON body.
        """
        if params is None:
            return str(url)
        return str(httpx.URL(url, params=params))

    # ---- the request path ---------------------------------------------------

    def get(self, url: str, **kwargs) -> httpx.Response:
        return self._request("GET", url, **kwargs)

    def get_dropping(self, url: str, optional: Iterable[str] = (),
                     **kwargs) -> httpx.Response:
        """GET, and if the request is REFUSED, ask again without `optional`.

        WHY THIS EXISTS, measured 2026-08-13 on samehgabriel.com. Its Store API
        answers 200 to /wp-json/wc/store/products and 403 to the same URL with
        `?per_page=1` — any value, even 1. Not the page size, not the range: the
        presence of that one parameter trips a rule at the edge. The crawl had
        been dead for twelve days over a query string.

        A refusal of the whole endpoint is a decision to respect. A refusal of
        one OPTIONAL parameter is not the same thing: `per_page` is an
        efficiency, and asking for the same rows in smaller pages is the request
        the site is willing to answer. So this degrades ONCE, and only for
        parameters the caller has named as optional — never the address, never
        anything the answer depends on.

        THE DEGRADATION IS RECORDED, NOT ABSORBED. `degradations` is read into
        the run's warnings, because a crawl that quietly costs ten times the
        requests is a bill nobody sees until it is a block. Silence here would
        turn one visible outage into a permanent invisible cost.

        `sticky` keeps the lesson for the rest of the run: having learned that
        the site refuses a parameter, asking 300 more times is both rude and
        slow.
        """
        from urllib.parse import urlsplit

        names = [n for n in optional if n]
        params = dict(kwargs.pop("params", None) or {})
        droppable = [n for n in names if n in params]
        host = urlsplit(url).netloc.lower()

        if droppable and all((host, n) in self._refused_params for n in droppable):
            for name in droppable:
                params.pop(name)
            return self._request("GET", url, params=params or None, **kwargs)

        try:
            return self._request("GET", url, params=params or None, **kwargs)
        except httpx.HTTPStatusError as refusal:
            if not droppable or refusal.response.status_code not in self.DROP_STATUSES:
                raise
            lighter = {k: v for k, v in params.items() if k not in droppable}
            answer = self._request("GET", url, params=lighter or None, **kwargs)
            # Only now, with proof that the lighter request works, is the lesson
            # worth keeping — a 403 that was really about something else must
            # not teach us to drop a parameter for ever.
            self._refused_params.update((host, name) for name in droppable)
            self.degradations.append(
                f"{host} refused "
                f"{', '.join(sorted(droppable))} with HTTP "
                f"{refusal.response.status_code} and answered without it — this "
                "crawl is using the site's own page size, which costs more "
                "requests for the same rows")
            return answer

    def post(self, url: str, **kwargs) -> httpx.Response:
        return self._request("POST", url, **kwargs)

    def _robots_for(self, url: str):
        # A HOST ALREADY ANSWERED IS ANSWERED WITHOUT THE LOCK. One lock serves every
        # host, and a read now retries -- up to a 900s Retry-After per attempt -- so a
        # page of a host read long ago waited behind another host's backoff. The
        # three caches are written once per host, after the answer is final, and a
        # dict lookup is atomic, so reading them here asks nothing of the site.
        from urllib.parse import urlsplit

        host = urlsplit(url).netloc
        if (host in self._robots or host in self._robots_refused
                or host in self._robots_unreachable):
            return self._load_robots(url)
        # HELD ACROSS THE FETCH, so a worker that arrives while the file is being
        # read waits for that answer instead of asking again: once per host, its
        # retries included, so no worker asks while another is backing off.
        with self._robots_lock:
            return self._load_robots(url)

    def _load_robots(self, url: str):
        from urllib.parse import urlsplit
        from urllib.robotparser import RobotFileParser

        from ..robots import unreachable_brief, unreachable_reason

        host = urlsplit(url).netloc
        if host in self._robots:
            return self._robots[host]
        if host in self._robots_refused:
            raise ValueError(str(self._robots_refused[host]))
        if host in self._robots_unreachable:
            raise RobotsUnreachable(*self._robots_unreachable[host])
        read = self.read_robots(url)
        if read.unreachable:
            # A SERVER OR NETWORK FAILURE IS COMPLETE DISALLOW (ES-2, the owner's
            # ruling on #1585, replacing #1413's for these). RFC 9309 §2.3.1.4: the
            # crawler "MUST assume complete disallow". #1413 crawled on under the
            # tool's own rules; now the site's run pauses -- under every choice,
            # since no rule of the site's was read for a choice to act on. Only
            # after every attempt `read_robots` makes has failed. No degradation
            # line: the pause carries this reason into the log, and two lines for
            # one fact disagree in time.
            reason = unreachable_reason(host, read.unreadable)
            brief = unreachable_brief(read.unreadable)
            self._robots_unreachable[host] = (reason, brief)
            raise RobotsUnreachable(reason, brief)
        parser = None
        if read.text is not None:
            parser = RobotFileParser()
            parser.parse(read.text.splitlines())
            # Kept so the report shown to the owner can quote the actual lines.
            # RobotFileParser answers questions and cannot be asked what it read.
            self._robots_text[host] = read.text
        if read.unreadable:
            # AN UNREADABLE FILE IS TREATED AS NO FILE, AND SAYS SO (#1413, the
            # owner's ruling). It was cached as "no rules" with nothing written,
            # so a 503 on robots.txt switched every robots check off in silence
            # -- under `obey` too. NOW ONLY RFC 9309's "unavailable" (§2.3.1.3)
            # reaches here: a 4xx other than 404, or a read that failed for a
            # reason that is not the network's (`robots.is_unreachable`). The
            # tool's own rules apply, under every choice, and the run's log names
            # the status that put them there. One line per host: this branch runs
            # once per host. A WARNING, not a note: the site's own rules were
            # never read.
            self.degradations.append(
                f"{host}: robots.txt could not be read ({read.unreadable}) — treated "
                f"as if the site had none; the tool's own rules apply "
                f"(pace {self._min_interval_s:g}s)")
        if parser is not None:
            try:
                self._apply_site_delay(host, url)
            except ValueError as refusal:
                self._robots_refused[host] = refusal
                raise
        # CACHED LAST. `_apply_site_delay` raises for a custom choice with no
        # rule stored; cached first, the next request would find the parser and
        # skip the delay without a word.
        self._robots[host] = parser
        return parser

    def read_robots(self, url: str, *, answer_promptly: bool = False) -> RobotsRead:
        """Read the robots.txt of `url`'s host as the crawl reads it. Caches nothing.

        TWO CALLERS, ONE READ: `_load_robots` and `GET /api/sources/{key}/robots`.
        The route built its own client -- a 15s timeout against the crawl's 30s, no
        browser headers, no HTTP/2 -- so a slow or header-sensitive site could be
        reported readable and pause the crawl, or the reverse. Reading through this
        fetcher makes the pause the route reports the pause the crawl takes.

        RETRIED LIKE A PAGE (the owner's ruling on #1585): the same attempts, the
        same statuses and the same backoff as `_request`, so one dropped connection
        does not pause a site for the day. Only the LAST attempt's outcome decides.
        The plain client, NOT `self.get`: a robots fetch inside `_request` would
        recurse, and it must not count as a crawl request or trip the breaker.

        BUT IT IS PACED LIKE ONE (#1302): the site served it, so the first page owes
        the interval after it. Outside the pacer, page one left 1.2 s and 2.3 s
        later on two studies -- the second against the `Crawl-delay: 10` this very
        file asked for. A retry waits its backoff AND the pace, as `_request`'s does.

        `answer_promptly` IS THE ROUTE'S, AND ONLY THE ROUTE'S (the coordinator's rulings
        on #1588). The panel waits on that answer, with no timeout of its own, and a
        503 naming Retry-After 900 held it fifteen minutes per retry. So:

          * a wait the site names longer than this fetcher's timeout is not waited:
            the read ends on the answer it has, and `retry_after_s` says what the site
            asked;
          * and the retries share ONE budget -- the same timeout, counted from the end
            of the first attempt. No wait starts that would run past it, a retry is
            given only what is left of it as its own timeout, and when nothing is
            left the read ends on its last outcome and `cut_short` says the crawl
            would have kept going. The whole read is at most two timeouts.

        Same attempts, same statuses, same classification -- only the WAITING differs,
        and the crawl keeps the full one.
        """
        from urllib.parse import urlsplit

        from ..robots import is_unreachable

        parts = urlsplit(url)
        robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
        text, unreadable = None, ""
        outcome: int | Exception
        budget_s = (self._client.timeout.read or 30.0) if answer_promptly else None
        #: When the retries' budget runs out (`answer_promptly` only).
        deadline: float | None = None
        #: Both set only under `answer_promptly`; see the docstring.
        retry_after_s: float | None = None
        cut_short = False

        def no_time_for(wait: float) -> bool:
            """Would this wait, then the pace before the next attempt, pass the
            deadline? The pace is counted at its jittered maximum: never a guess
            that lets an attempt start late."""
            if deadline is None:
                return False
            pace = self._min_interval_s * (1.0 + self._jitter)
            return time.monotonic() + wait + pace >= deadline

        try:
            answer = None
            failure: httpx.TransportError | None = None
            for attempt in range(1, self._max_attempts + 1):
                if attempt > 1:
                    self._throttle()
                answer, failure = None, None
                # A RETRY UNDER A DEADLINE GETS ONLY WHAT IS LEFT OF IT as its
                # timeout, or one slow attempt would carry the read a whole timeout
                # past the budget it was started inside.
                limit = ({} if deadline is None
                         else {"timeout": max(0.001, deadline - time.monotonic())})
                try:
                    answer = self._client.get(robots_url, **limit)
                except httpx.TransportError as exc:
                    # The same clause `_request` has: worth another try, and the
                    # last one's failure is the answer.
                    failure = exc
                finally:
                    with self._throttle_lock:
                        self._last_request_at = time.monotonic()
                    if budget_s is not None and deadline is None:
                        deadline = time.monotonic() + budget_s
                if attempt == self._max_attempts:
                    break
                if failure is None and answer.status_code not in self.RETRY_STATUSES:
                    break
                asked: float | None = None
                if failure is None:
                    asked = self._retry_after_s(answer)
                    if budget_s is not None and asked is not None and asked > budget_s:
                        retry_after_s = asked
                        break
                wait = self._backoff_delay(attempt, answer)
                if no_time_for(wait):
                    # The site's own number, when it named one, is said here too:
                    # within the budget, past what is left of it.
                    cut_short, retry_after_s = True, asked
                    break
                self.retry_count += 1
                time.sleep(wait)
            if failure is not None:
                raise failure
            assert answer is not None, "the loop ends on an answer or a failure"
            outcome = answer.status_code
            if answer.status_code == 200:
                if answer.headers.get("content-type", "").split(";")[0].strip().lower() \
                        == "text/html":
                    # A WEB PAGE IS NOT A RULES FILE (#1410, finding 3): a
                    # single-page site answers every path with its shell --
                    # sikaegshop's robots.txt came back as its Next.js page,
                    # 200 text/html -- and parsing a page finds no rule, so the
                    # look claimed a file the site never published. The owner's
                    # ruling on #1413 names the answer: treated as if the site
                    # had none, the tool's own rules apply, and the log says so.
                    # A 200 is an ANSWER, not the server's or the network's
                    # failure, so `unreachable` stays false and the crawl does
                    # not pause (#1585's rule is for the server and the network).
                    unreadable = "HTML page"
                else:
                    text = answer.text
            elif answer.status_code != 404:
                # 404 is an ANSWER: the site has no file. Anything else means we
                # never got to read one (#1413).
                unreadable = f"HTTP {answer.status_code}"
        except HostRefused:
            # Not "robots.txt could not be read": nothing was sent, and the run must
            # hear why rather than crawl on as if the site had no file.
            raise
        except Exception as exc:
            # Classified by type in `is_unreachable`: the network's failure pauses,
            # any other (too many redirects, a body that would not decode) does not.
            outcome = exc
            text, unreadable = None, f"{type(exc).__name__}: {exc}"
        return RobotsRead(url=robots_url, text=text, unreadable=unreadable,
                          unreachable=is_unreachable(outcome),
                          retry_after_s=retry_after_s, cut_short=cut_short)

    def _robots_report(self, host: str, url: str) -> RobotsReport:
        """What this host's robots.txt says for this crawler, read once."""
        from ..robots import inspect

        report = self._robots_reports.get(host)
        if report is None:
            report = inspect(url, self._robots_text.get(host),
                             user_agent=self._user_agent)
            self._robots_reports[host] = report
        return report

    def _robots_decision(self, host: str, url: str, *, url_disallowed: bool):
        """`decide()` for this fetcher's source -- the ONE place both the pace and
        the Disallow answer come from, so what `GET /robots` reports and what the
        crawl does are the same function's answer (#1413)."""
        from ..robots import RobotsChoice, RobotsCustom, decide

        report = self._robots_report(host, url)
        custom = None
        if self._robots_choice == RobotsChoice.CUSTOM and self._robots_custom:
            custom = RobotsCustom(
                enforce_disallow=bool(self._robots_custom.get("enforce_disallow")),
                crawl_delay_s=self._robots_custom.get("crawl_delay_s"))
        return report, custom, decide(
            report, RobotsChoice(self._robots_choice), custom=custom,
            tool_default_obeys=self._obey_disallow,
            honour_site_delay=self._honour_crawl_delay,
            url_disallowed=url_disallowed)

    def _apply_site_delay(self, host: str, url: str) -> None:
        """Act on the Crawl-delay a readable robots.txt asks for, and say which way.

        THE PACE IN FORCE BECOMES THE SLOWER OF ITSELF AND `decide()`'s DELAY,
        and nothing else moves it -- that is the agreement #1413 asked for. Only a
        site delay LONGER than the pace already in force needs a sentence: a
        shorter one changes nothing whoever wins.
        """
        from ..robots import RobotsChoice

        # A FILE THAT ASKS FOR NO DELAY ASKS NOTHING HERE. Checked before
        # `decide()`, which refuses a custom choice with no rule stored: that
        # refusal belongs to the question the rule answers, and on a site with no
        # Crawl-delay the only such question is a disallowed path.
        if not self._robots_report(host, url).crawl_delay_s:
            return
        report, custom, verdict = self._robots_decision(host, url, url_disallowed=False)
        asked = report.crawl_delay_s
        pace_before = self._min_interval_s
        if verdict.delay_s and verdict.delay_s > self._min_interval_s:
            # Slowing down is never the wrong direction.
            self._min_interval_s = float(verdict.delay_s)
        if not asked or asked <= pace_before:
            return
        if custom is not None and custom.crawl_delay_s is not None:
            # THE OWNER'S PER-SOURCE WORD IS APPLIED AS SET (#1413). It was only a
            # floor: the site's delay then raised it, so a custom 2s under a 10s
            # site ran at 10s while `GET /robots` reported 2s. Said only when
            # the site asked for MORE, because that is the override he must see.
            if asked <= float(custom.crawl_delay_s):
                return
            self.robots_warnings.append(
                f"{host}: robots.txt asks for a {asked:g}s crawl delay — your "
                f"custom rule for this source sets {float(custom.crawl_delay_s):g}s "
                f"and is applied as set; this run paces itself at "
                f"{self._min_interval_s:g}s and may be rate-limited or blocked by "
                "the site")
            return
        if verdict.delay_s:
            # The site's own asked-for pace WON over our default, above.
            if (not self._honour_crawl_delay
                    and self._robots_choice == RobotsChoice.OBEY):
                # THE SOURCE'S RULE WINS (#1413, the owner's ruling). Said
                # apart from the plain "honoured" line, because the tool-wide
                # switch reads OFF and this run is slow anyway: without the
                # reason, that looks like the switch not working.
                self.robots_warnings.append(
                    f"{host}: robots.txt asks for a {asked:g}s crawl delay — "
                    "honoured because this source is set to obey robots.txt, "
                    "although the tool-wide switch to honour crawl delays is off")
            else:
                self.robots_warnings.append(
                    f"{host}: robots.txt asks for a {asked:g}s crawl delay — honoured")
            return
        # The owner turned it off for this run. Said OUT LOUD and with the
        # number, because the whole point of the switch is that he knows what
        # he is overriding — and because a run that was fast for this reason
        # must be distinguishable afterwards from one that was fast because the
        # site asked for nothing.
        self.robots_warnings.append(
            f"{host}: robots.txt asks for a {asked:g}s crawl delay — "
            f"IGNORED at your request; this run paces itself at "
            f"{self._min_interval_s}s and may be rate-limited or "
            "blocked by the site")

    def sitemap_urls(self, url: str) -> list[str]:
        """Sitemap addresses the site's own robots.txt advertises, in order.

        The robots file is already fetched lazily before the first request to a
        host. Exposing only its `Sitemap:` declarations lets a fallback discover
        a catalogue without guessing a plugin-specific filename, while keeping
        the robots cache and its network accounting in one place.
        """
        from urllib.parse import urlsplit

        self._robots_for(url)
        host = urlsplit(url).netloc
        found: list[str] = []
        for line in self._robots_text.get(host, "").splitlines():
            name, separator, value = line.partition(":")
            if separator and name.strip().lower() == "sitemap" and value.strip():
                found.append(value.strip())
        return list(dict.fromkeys(found))

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        robots = self._robots_for(url)
        if robots is not None and not robots.can_fetch(self._user_agent, url):
            # NO LONGER ONE RULING FOR EVERY SITE. docs/robots-policy.md carried
            # "Disallow is informational" for every source from 2026-07-22; it
            # is now what a source gets when it has said nothing, and the source
            # can say otherwise. scrapex/robots.py resolves the three cases and
            # writes the sentence that explains whichever happened.
            from urllib.parse import urlsplit

            host = urlsplit(url).netloc
            _, _, verdict = self._robots_decision(host, url, url_disallowed=True)

            # ONE line per host: a 400-page crawl must not write 400 of them.
            marker = f"{host}: robots.txt disallows"
            if not any(w.startswith(marker) for w in self.robots_warnings):
                self.robots_warnings.append(f"{marker} — {verdict.reason}")
            if not verdict.may_fetch:
                # RAISED, not skipped. A skipped page becomes an empty crawl
                # that reports success, and a source that silently stops being
                # collected is the worst failure this product has. The owner
                # chose to obey; the run must say so out loud and stop.
                raise RobotsDisallowed(verdict.reason)
        validator_url = str(url)
        if method == "GET":
            validator_url = self._validator_url(url, kwargs.get("params"))
            kwargs["headers"] = self._conditional_headers(
                validator_url, kwargs.get("headers"))
        last_error: Exception | None = None
        for attempt in range(1, self._max_attempts + 1):
            self._throttle()
            try:
                response = self._client.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                # A dropped connection is not a refusal; it is worth one more try.
                last_error = exc
                if attempt == self._max_attempts:
                    raise
                self.retry_count += 1
                self._sleep_backoff(attempt)
                continue
            self.requests_count += 1
            if self.on_request is not None:
                try:
                    self.on_request(self.requests_count, url)
                except CrawlBlocked:
                    # The hook is also where the owner's Pause/Cancel arrives
                    # (CrawlInterrupted). Swallowing THAT with the display
                    # errors would make the brakes decorative.
                    raise
                except Exception:
                    pass

            if response.status_code == 304:
                # Unchanged since our last visit. The caller asked for content,
                # so this is only useful to a caller that opted in by keeping
                # validators — it is surfaced, never silently treated as empty.
                self.not_modified_count += 1
                self._consecutive_refusals = 0
                return response

            if response.status_code in self.RETRY_STATUSES and attempt < self._max_attempts:
                if response.status_code in (429, 503):
                    self._consecutive_refusals += 1
                    self._trip_breaker_if_needed(url, response.status_code)
                self.retry_count += 1
                self._sleep_backoff(attempt, response)
                continue

            if response.status_code in (401, 403, 429):
                self._consecutive_refusals += 1
                self._trip_breaker_if_needed(url, response.status_code)
            else:
                self._consecutive_refusals = 0

            self._store_validators(validator_url, response)
            response.raise_for_status()
            return response

        raise last_error or RuntimeError(f"{method} {url} exhausted its attempts")

    def _trip_breaker_if_needed(self, url: str, status: int) -> None:
        if self._consecutive_refusals >= self.BLOCK_LIMIT:
            blocked = CrawlBlocked(
                f"{self._consecutive_refusals} refusals in a row (last: HTTP {status} "
                f"on {url}). Stopping rather than pressing a site that has said no — "
                "slow the crawl down or spread it over more runs, and retry later.")
            blocked.brief = f"{self._consecutive_refusals} refusals in a row, last HTTP {status}"
            raise blocked

    @staticmethod
    def _retry_after_s(response: httpx.Response) -> float | None:
        """The delay a response's Retry-After names in seconds, or None.

        None also for an HTTP date: the default backoff stands for that, as it
        always has. One reading, for `_backoff_delay` and `read_robots` alike.

        AND NONE FOR A NUMBER THAT IS NOT A WAIT. The header is the site's string,
        and `float()` takes "inf", "nan" and "1e999": `inf` reached the panel's JSON
        and crashed the route with a 500, and `nan` slipped past `min`/`max` -- every
        comparison with it is false -- into `sleep(0)`, a retry with no wait at all.
        A negative one is no wait either. Each falls back to the default backoff.
        """
        try:
            value = float(response.headers.get("Retry-After", ""))
        except ValueError:
            return None
        return value if math.isfinite(value) and value >= 0 else None

    def _backoff_delay(self, attempt: int, response: httpx.Response | None = None) -> float:
        """How long `_sleep_backoff` waits before attempt `attempt + 1`.

        Retry-After when the server names a delay, else exponential backoff. A
        server-named delay gets its own, much higher ceiling: silently shrinking a
        requested hour to two minutes was the OPPOSITE of honouring it, and
        re-knocking early is how a polite crawler stops being welcome. When the cap
        does bite, it is recorded, not hidden.

        Its own function so `read_robots(answer_promptly=True)` can ask how long a
        wait WOULD be before deciding whether it has the time for it.
        """
        delay = min(self._min_interval_s * (2 ** attempt), self.MAX_BACKOFF_S)
        asked = self._retry_after_s(response) if response is not None else None
        if asked is not None:
            delay = min(asked, self.MAX_RETRY_AFTER_S)
            if asked > self.MAX_RETRY_AFTER_S:
                self.robots_warnings.append(
                    f"server asked for Retry-After {asked:.0f}s; waited the "
                    f"{self.MAX_RETRY_AFTER_S:.0f}s ceiling instead")
        return max(0.0, delay)

    def _sleep_backoff(self, attempt: int, response: httpx.Response | None = None) -> None:
        time.sleep(self._backoff_delay(attempt, response))

    def _throttle(self) -> None:
        """One request per interval, HOWEVER MANY THREADS SHARE THIS FETCHER.

        THE LOCK IS HELD ACROSS THE SLEEP, and that is the whole mechanism rather
        than an oversight. Releasing it before sleeping would let every waiting
        thread read the same `_last_request_at`, all decide no wait was owed, and
        fire together.

        MEASURED BEFORE IT WAS ADDED, 2026-08-21, because a rate limit that is
        only believed is not one. Four threads, a 200 ms interval, five requests
        each:

            20 requests in 1.02 s, against an honest minimum of 3.80 s
            14 of 19 gaps under the interval, the shortest 0.0 ms

        `R-21` says one source owns every outbound request and paces itself per
        site; `F5` sets the default at one request a second. Adding concurrency to
        a crawl without this would have quadrupled the real rate against a live
        site and reported itself as a speedup.

        IT DOES NOT COST THE PARALLELISM, which is the point worth understanding.
        Only the SLOT is serialised, not the request: with a one-second pace and
        muqawil's measured six-second latency, requests still start a second apart
        and six are in flight at once. Throughput goes from one page per six
        seconds to one per second while never exceeding one request a second.
        """
        with self._throttle_lock:
            # Jittered, so a long crawl is not a metronome sitting in phase with
            # whatever window a rate limiter counts in.
            interval = self._min_interval_s
            if self._jitter:
                interval *= 1.0 + random.uniform(-self._jitter, self._jitter)
            elapsed = time.monotonic() - self._last_request_at
            if elapsed < interval:
                time.sleep(interval - elapsed)
            self._last_request_at = time.monotonic()

    def close(self) -> None:
        self._client.close()


class BrowserFetcher:
    """Playwright transport — owner-decided day-one infrastructure (A3 carve-out).

    Import cost is paid only when a connector actually requests
    fetcher: browser (S7 flakiness policy lives with the implementation).
    """

    def __init__(self) -> None:
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
        except ImportError as exc:
            raise RuntimeError(
                "BrowserFetcher requires the browser extra: "
                "pip install -e .[browser] && playwright install chromium"
            ) from exc
        # The two members every caller reads unconditionally. They were missing,
        # and the consequence was worse than a missing number: capture.py:220
        # and cli.py:212 call close() from a `finally`, so the AttributeError
        # was raised BY the release path and replaced whatever the crawl had
        # actually failed with. The owner would have read
        # "'BrowserFetcher' object has no attribute 'close'" instead of the
        # real cause, on the one path built to guarantee release.
        self.requests_count = 0   # recorded into crawl_run, same as HttpFetcher
        self.robots_warnings: list[str] = []

    def close(self) -> None:
        """Nothing outlives a fetch, so there is nothing to release.

        Deliberate and stated rather than absent: each get_html opens its own
        playwright context and browser and closes both in its own `finally`
        (below), so no handle survives the call. The method exists because the
        callers' guaranteed-release path is allowed to assume it does.
        """

    def get_html(self, url: str, wait_selector: str | None = None, retries: int = 2) -> str:
        """Fetch a fully-rendered page. S7: selector waits (never fixed sleeps),
        2 retries with backoff, artifacts on final failure.

        A REFUSED HOST IS REFUSED BEFORE THE BROWSER STARTS -- but only as the URL
        asked for. Chromium follows redirects and loads subresources itself, outside
        the httpx hook, so a page that leads there is NOT covered. Nothing calls this
        fetcher today; whoever wires it in owes it a route-level refusal first.
        """
        entry = refused_host(url)
        if entry is not None:
            raise HostRefused(refusal(entry))
        from playwright.sync_api import sync_playwright

        last_error: Exception | None = None
        for attempt in range(retries + 1):
            self.requests_count += 1   # every attempt is a real page load
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    try:
                        page = browser.new_page()
                        page.goto(url, wait_until="networkidle")
                        if wait_selector:
                            page.wait_for_selector(wait_selector)
                        return page.content()
                    finally:
                        browser.close()
            except Exception as exc:
                last_error = exc
                time.sleep(2**attempt)
        raise RuntimeError(f"browser fetch failed after {retries + 1} attempts: {url}") from last_error


def resolve_user_agent(source_user_agent: str | None,
                       crawl_settings: dict | None = None) -> str:
    """WHICH UA a crawl presents, decided in ONE place.

    There were two copies of this chain — here and in the robots-inspection
    endpoint (`webui/app.py`) — plus a two-level version in the Settings
    template. Three readings of one question, and adding the panel's browser
    agent would have had to land in all three or the page would report an agent
    the crawl does not use. They hold the same knowledge and change for the same
    reason, so they are one function now.

    Four levels, each answering a DIFFERENT question:

    1. The source DECLARES one. It declares it for a reason — Zid 403s anything
       else (F5) — so nothing global may override it.
    2. The owner TYPED one in the panel. His word beats any automatic choice.
    3. The panel REPORTED its own Chrome. The default, and the point of the
       change: it tracks the browser's real version as Chrome updates itself,
       and Chrome's reduced UA is low-entropy BY DESIGN, so it blends into the
       crowd in a way a string written here never could. It also keeps the
       crawl consistent with the owner's own browsing from the same IP.
    4. `DEFAULT_USER_AGENT`. No panel has ever spoken: the CLI and the tests.
    """
    chosen = crawl_settings or {}
    return (source_user_agent
            or chosen.get("user_agent")
            or chosen.get("browser_user_agent")
            or DEFAULT_USER_AGENT)


def resolve_fetcher(source: SourceEntry, rules: SourceRules,
                    crawl_settings: dict | None = None) -> HttpFetcher | BrowserFetcher:
    """Build the transport for a price source: the general rules, then this source's own.

    `rules` is `source_settings.effective(conn, key, source)` -- his choice for this
    source, else what `source` shipped with (#1584). `source` still says HOW the site is
    read (`fetcher`), which is the manifest's to say and not his.
    """
    if source.fetcher == Fetcher.BROWSER:
        return BrowserFetcher()
    return source_fetcher(rules, crawl_settings)


def source_fetcher(rules: SourceRules,
                   crawl_settings: dict | None = None) -> HttpFetcher:
    """An `HttpFetcher` for ONE source of any kind: his general rules, then its own.

    THE ONE PLACE A SOURCE'S RULES BECOME A FETCHER, for a price source
    (`resolve_fetcher`) and a directory (`contractors.make_fetch`) alike. A directory had
    only `general_fetcher` (#1414 stage 1), because the per-source rules lived in a
    `SourceEntry` it does not have; they live in the warehouse now, for both.

    The user agent is `resolve_user_agent`'s decision — see it for the four
    levels and why each exists.
    """
    # ONE PLACE DECIDES THE PACE, AND IT TAKES THE SLOWEST OPINION.
    #
    # There were three of these and only one was connected. The owner's setting
    # reached the fetcher; a site's own robots Crawl-delay is applied later in
    # `_robots_for`; and `robots_custom.crawl_delay_s` — declared in the
    # manifest, documented, shown in the web UI, computed all the way into
    # `Decision.delay_s` — was read by nobody. `decide()`'s verdict is consulted
    # only for `may_fetch`, and only on a path robots.txt DISALLOWS, so an owner
    # who set a per-source delay saw it in the interface and it did nothing.
    #
    # Slowest wins, which is the rule `_robots_for` already follows in its own
    # words: "slowing down is never the wrong direction". So a per-source pace
    # can hold a site back and can never push one forward past the owner's
    # setting — including a `crawl_pace_s` typed too small by accident.
    #
    # The site's Crawl-delay is NOT one of these opinions when the custom rule
    # names a delay: that delay is applied as set, and `_apply_site_delay` does
    # not raise it (#1413).
    #
    # A CUSTOM DELAY IS A PACE ONLY UNDER `custom` (#1591). This read
    # `source.robots_custom` whatever the choice, so a rule left beside `obey` slowed
    # the crawl with nothing on screen saying why. `rules.robots_custom` is None
    # outside custom -- `effective`'s invariant, and the table's CHECK.
    source_paces = []
    if rules.crawl_pace_s:
        source_paces.append(float(rules.crawl_pace_s))
    custom_delay = (rules.robots_custom or {}).get("crawl_delay_s")
    if custom_delay:
        source_paces.append(float(custom_delay))
    return general_fetcher(
        crawl_settings,
        source_user_agent=rules.user_agent,
        source_paces=tuple(source_paces),
        # The source's own answer, and what it means when the source did not
        # give one. Read HERE and not inside the fetcher because a single crawl
        # can run several sources and each may have answered differently.
        robots_choice=rules.robots,
        robots_custom=rules.robots_custom,
    )


def general_fetcher(crawl_settings: dict | None = None, *,
                    source_user_agent: str | None = None,
                    source_paces: tuple[float, ...] = (),
                    robots_choice: str = "default",
                    robots_custom: dict | None = None) -> HttpFetcher:
    """An `HttpFetcher` built from the owner's crawl settings — the GENERAL rules.

    ONE READING OF THE SETTINGS FOR EVERY COLLECTOR (#1414). `resolve_fetcher`
    needs a `SourceEntry`, and a directory is not one: muqawil and the Oman
    register have no manifest entry, no family and no extract spec, so building a
    `SourceEntry` for them would be a contract that says nothing true. They took
    `HttpFetcher(min_interval_s=1.0)` instead, and no pace, timeout, agent or
    robots switch the owner set ever reached them. So the settings half lives
    here, and each caller adds what it alone knows: a price source its per-source
    rules, a directory nothing yet — the tool default for robots.

    `crawl_settings` is `capture.crawl_settings(conn)`'s dict; a key it lacks
    reads as the shipped default, which is what the command line passes.
    """
    chosen = crawl_settings or {}
    # `or` would treat a deliberate 0 as "unset" and silently restore the 1-second
    # default, so a setting the owner changed would appear not to work at all.
    interval = chosen.get("min_interval_s")
    timeout = chosen.get("timeout_s")
    # Absent means HONOUR. A missing setting must never be read as permission
    # to ignore a site's asked-for pace — the safe reading of silence is the
    # polite one.
    honour = chosen.get("honour_crawl_delay")
    # The owner's pace is the floor every source-level opinion is weighed
    # against — `resolve_fetcher` says why the slowest wins.
    paces = [1.0 if interval is None else float(interval), *source_paces]

    return HttpFetcher(
        user_agent=resolve_user_agent(source_user_agent, chosen),
        # The panel's own brands, and ONLY when the panel's own agent is the one
        # being used. A source that declares its agent gets no hints at all
        # (`browser_headers`), and the owner's typed agent is not the panel's
        # browser either — sending this machine's brands beside a different
        # agent would be the mismatch the hints exist to avoid.
        client_hints=("" if (source_user_agent or chosen.get("user_agent"))
                      else chosen.get("client_hints", "")),
        min_interval_s=max(paces),
        timeout_s=30.0 if timeout is None else float(timeout),
        honour_crawl_delay=True if honour is None else bool(honour),
        robots_choice=robots_choice,
        robots_custom=robots_custom,
        obey_disallow=bool(chosen.get("obey_disallow")),
    )

