"""Publishing refuses any source or dataset whose host lacks PUBLISH consent (#2274).

Every model, key, and figure in this file is invented. No network request is made.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path

import pytest

from scrapex import config
from scrapex import db as dbmod
from scrapex.outputs import NotConfiguredError, apps_script_send, excel_export
from scrapex.publish import NotPublishable, publish_source, refuse_unpublished

HOST = "consent.example"
RECORD = "#1"
SITE_URL = f"https://www.{HOST}"
BASE_CONSENT = {"stated_on": "2026-01-01", "stated_by": "Legal Department"}
MODEL_PAGE_RE = re.compile(r"(?:cat|caterpillar)\.com/\S*/\d+\.html", re.IGNORECASE)
REPO_ROOT = Path(__file__).resolve().parents[1]


class _RecordingSink:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def ensure_workbook(self, folder: str, workbook: str):
        self.calls.append(("ensure_workbook", folder, workbook))
        return "handle"

    def write_tab(self, handle, tab: str, header: list[str], rows: list[list]) -> None:
        self.calls.append(("write_tab", handle, tab, header, rows))

    def location(self, handle) -> str:
        self.calls.append(("location", handle))
        return "recorded://location"


class _RecordingClient:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def send(self, payload) -> int:
        self.calls.append(("send", payload))
        return 1

    def call_action(self, action: str) -> dict:
        self.calls.append(("call_action", action))
        return {}


@pytest.fixture
def consent_env(tmp_path, monkeypatch):
    path = tmp_path / "consents.json"
    monkeypatch.setattr(config, "consents_file", lambda: path)
    monkeypatch.setitem(config.CONSENT_HOSTS, HOST, RECORD)
    return path


@pytest.fixture
def engine_conn(tmp_path):
    conn = dbmod.connect(tmp_path / "engine.db")
    dbmod.migrate(conn)
    yield conn
    conn.close()


def _write_consents(path: Path, entries: dict) -> None:
    path.write_text(json.dumps(entries), encoding="utf-8")


def _insert_site(conn, source_key: str, base_url: str) -> int:
    cur = conn.execute(
        "INSERT INTO source_site (source_key, source_name, base_url) VALUES (?, ?, ?)",
        (source_key, source_key.title(), base_url),
    )
    conn.commit()
    return int(cur.lastrowid)


def _insert_dataset(conn, source_id: int, dataset_key: str) -> None:
    conn.execute(
        "INSERT INTO dataset_definition "
        "(source_id, dataset_key, original_name, dataset_kind, discovery_method) "
        "VALUES (?, ?, ?, 'table', 'manual')",
        (source_id, dataset_key, dataset_key),
    )
    conn.commit()


def _expected_sentence(key: str) -> str:
    return f"{key} is not published: no consent from {HOST} covers it ({RECORD})."


def _find_model_page_urls(roots: Iterable[Path]) -> list[Path]:
    hits: list[Path] = []
    for root in roots:
        paths = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
        for path in paths:
            text = path.read_text(encoding="utf-8", errors="ignore")
            if MODEL_PAGE_RE.search(text):
                hits.append(path)
    return hits


# ---- consent_gap ---------------------------------------------------------------------

def test_consent_gap_for_publish(consent_env):
    # No file at all -> missing consent
    missing = config.consent_gap(f"https://{HOST}/items", "PUBLISH")
    assert missing == config.RefusedHost(HOST, config.CONSENT_MISSING, RECORD)

    # Consent covering READ, LICENSED_TOOL and PICTURES still lacks PUBLISH
    _write_consents(
        consent_env,
        {HOST: {**BASE_CONSENT, "covers": ["READ", "LICENSED_TOOL", "PICTURES"]}},
    )
    without_publish = config.consent_gap(f"https://{HOST}/items", "PUBLISH")
    assert without_publish == config.RefusedHost(HOST, config.CONSENT_MISSING, RECORD)

    # Subdomain inherits parent's consent gap
    subdomain = config.consent_gap(f"https://www.{HOST}/x", "PUBLISH")
    assert subdomain == config.RefusedHost(HOST, config.CONSENT_MISSING, RECORD)

    # Consent covering READ and PUBLISH -> allowed (None)
    _write_consents(consent_env, {HOST: {**BASE_CONSENT, "covers": ["READ", "PUBLISH"]}})
    assert config.consent_gap(f"https://{HOST}/items", "PUBLISH") is None
    assert config.consent_gap(f"https://www.{HOST}/x", "PUBLISH") is None

    # Corrupt non-JSON file -> CONSENT_UNREADABLE
    consent_env.write_bytes(b"not JSON")
    unreadable = config.consent_gap(f"https://{HOST}/items", "PUBLISH")
    assert unreadable == config.RefusedHost(HOST, config.CONSENT_UNREADABLE, RECORD)

    # Unlisted host -> None
    assert config.consent_gap("https://example.com", "PUBLISH") is None


def test_consent_gap_rejects_unknown_use(consent_env):
    with pytest.raises(ValueError, match="SELL"):
        config.consent_gap(SITE_URL, "SELL")


# ---- publish_source & refuse_unpublished ---------------------------------------------

@pytest.mark.parametrize("covers", [None, ["READ"]])
def test_publish_source_refuses_source_key_without_publish_consent(
    consent_env, engine_conn, covers
):
    if covers is not None:
        _write_consents(consent_env, {HOST: {**BASE_CONSENT, "covers": covers}})
    _insert_site(engine_conn, "INVENTED_SRC", SITE_URL)
    sink = _RecordingSink()

    with pytest.raises(NotPublishable) as exc:
        publish_source(engine_conn, "INVENTED_SRC", sink, "folder", "book")
    assert str(exc.value) == _expected_sentence("INVENTED_SRC")
    assert sink.calls == []


@pytest.mark.parametrize("covers", [None, ["READ"]])
def test_publish_source_refuses_dataset_key_without_publish_consent(
    consent_env, engine_conn, covers
):
    if covers is not None:
        _write_consents(consent_env, {HOST: {**BASE_CONSENT, "covers": covers}})
    source_id = _insert_site(engine_conn, "INVENTED_SITE", SITE_URL)
    _insert_dataset(engine_conn, source_id, "INVENTED_DS")
    sink = _RecordingSink()

    with pytest.raises(NotPublishable) as exc:
        publish_source(engine_conn, "INVENTED_DS", sink, "folder", "book")
    assert str(exc.value) == _expected_sentence("INVENTED_DS")
    assert sink.calls == []


def test_refuse_unpublished_allows_publish_consent_unlisted_host_and_unknown_key(
    consent_env, engine_conn
):
    _write_consents(consent_env, {HOST: {**BASE_CONSENT, "covers": ["READ", "PUBLISH"]}})
    source_id = _insert_site(engine_conn, "CONSENT_SRC", SITE_URL)
    _insert_dataset(engine_conn, source_id, "CONSENT_DS")
    _insert_site(engine_conn, "OPEN_SRC", "https://example.com")

    refuse_unpublished(engine_conn, "CONSENT_SRC")
    refuse_unpublished(engine_conn, "CONSENT_DS")
    refuse_unpublished(engine_conn, "OPEN_SRC")
    refuse_unpublished(engine_conn, "MISSING_KEY")


# ---- excel_export & apps_script_send -------------------------------------------------

def test_excel_export_writes_nothing_and_reports_sentence(consent_env, engine_conn):
    _write_consents(consent_env, {HOST: {**BASE_CONSENT, "covers": ["READ"]}})
    _insert_site(engine_conn, "INVENTED_SRC", SITE_URL)
    sink = _RecordingSink()

    result = excel_export(engine_conn, ["INVENTED_SRC"], sink=sink)
    assert not result.ok
    assert result.rows == 0
    assert sink.calls == []
    assert _expected_sentence("INVENTED_SRC") in result.detail


def test_apps_script_send_refuses_before_client_call(consent_env, engine_conn):
    _write_consents(consent_env, {HOST: {**BASE_CONSENT, "covers": ["READ"]}})
    _insert_site(engine_conn, "INVENTED_SRC", SITE_URL)
    client = _RecordingClient()

    with pytest.raises(NotConfiguredError) as exc:
        apps_script_send(engine_conn, "INVENTED_SRC", client=client)
    assert str(exc.value) == _expected_sentence("INVENTED_SRC")
    assert client.calls == []


# ---- repository guard against real model pages ---------------------------------------

def test_repository_holds_no_real_model_page_urls():
    roots = [
        REPO_ROOT / "scrapex",
        REPO_ROOT / "tests",
        REPO_ROOT / "db",
        REPO_ROOT / "docs",
        REPO_ROOT / "extension",
        REPO_ROOT / "tools",
        REPO_ROOT / "sources.yaml",
    ]
    hits = _find_model_page_urls(roots)
    assert hits == [], f"real model page URL found in: {[str(p) for p in hits]}"


def test_model_page_guard_catches_leaked_address(tmp_path):
    leak = tmp_path / "sample.txt"
    leaked_url = "".join(["https://www.", "cat", ".com/en_US/products/new/100001.html"])
    leak.write_text(f"see {leaked_url}\n", encoding="utf-8")

    hits = _find_model_page_urls([tmp_path])
    assert hits == [leak]
