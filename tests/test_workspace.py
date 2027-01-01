"""Spec 21: the Workspace tabs. Each renders real data and keeps the dataset in view."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from scrapex import db as dbmod  # noqa: E402
from scrapex.config import MANIFEST_FILE  # noqa: E402
from scrapex.ingest import ingest_payloads  # noqa: E402
from scrapex.jobs import create_job, run_job_once  # noqa: E402
from scrapex.webui.app import create_app  # noqa: E402
from tests.test_ingest import make_entry, make_payload, one_row  # noqa: E402

SOURCE = "ELSEWEDYSHOP"
TABS = ["/changes", "/history", "/review", "/jobs", "/schedules", "/logs",
        "/exports", "/sync"]


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    p = tmp_path / "harvest.db"
    conn = dbmod.connect(p)
    dbmod.migrate(conn)
    entry = make_entry()
    ingest_payloads(conn, entry, [make_payload([one_row(price="100.00")])])
    ingest_payloads(conn, entry, [make_payload([one_row(price="130.00")],
                                               scraped_at="2026-07-20T10:00:00Z")])
    conn.commit()
    conn.close()
    return p


@pytest.fixture()
def client(db_path, tmp_path) -> TestClient:
    manifest = tmp_path / "sources.yaml"
    shutil.copy(MANIFEST_FILE, manifest)
    return TestClient(create_app(db_path, manifest_path=manifest))


# ---- every tab renders -------------------------------------------------------

@pytest.mark.parametrize("path", TABS)
def test_every_tab_renders(client, path):
    r = client.get(path)
    assert r.status_code == 200 and 'class="wstabs"' in r.text


def test_workspace_starts_without_a_top_header_bar(client):
    page = client.get("/data").text
    css = Path("scrapex/webui/static/webui.css").read_text(encoding="utf-8")

    assert 'class="topbar"' not in page
    assert "topbar-leading" not in page
    assert "runtime-status" not in page
    assert 'class="sidebar-toggle workspace-menu-button icon-button"' in page
    assert 'class="workspace-sidebar-status"' in page
    assert "#material-menu" in page
    assert "--workspace-sidebar-width" in css
    assert ".workspace-shell{min-height:100vh" in css
    assert ".workspace-sidebar{grid-column:1" in css
    assert "top:0;height:100vh" in css


@pytest.mark.parametrize("path", TABS + ["/", f"/source/{SOURCE}", "/manage"])
def test_no_arabic_leaks_into_the_interface(client, path):
    """Spec 1: the interface is English only.

    Arabic is legitimate as DATA — most sources in the manifest genuinely have
    Arabic display names — so those exact values are stripped before checking.
    Anything Arabic left over is interface text, which is a violation.
    """
    import re

    from scrapex.config import load_manifest

    body = client.get(path).text
    # The ARABIC name is the legitimate one to strip — the unmarked
    # source_name is English and can never trip this check.
    # Longest first: "السويد" is a PREFIX of "السويدي شوب", so replacing the short
    # one first would leave a fragment behind and fail for the wrong reason.
    names = sorted((e.source_name_ar for e in load_manifest(MANIFEST_FILE).sources),
                   key=len, reverse=True)
    for name in names:
        body = body.replace(name, "")
    leaked = re.findall(r"[؀-ۿ]+", body)
    assert not leaked, f"Arabic interface text leaked into {path}: {leaked[:3]}"


def test_no_arabic_sits_under_an_unmarked_column_key(db_path):
    """The owner's rule: a column name states the language of its content, in
    display AND in storage. So an UNMARKED key asserts English, and an Arabic
    character under one is a lie the reader cannot see.

    This is the only assertion in the suite that reads column CONTENT. Every
    other guard compares a header to the constant that produced it, so a
    consistent rename keeps them all green while the two languages swap
    columns. Written against the English side of BILINGUAL_COLUMNS so it holds
    the same meaning before and after that inversion.
    """
    import re
    import sqlite3

    from scrapex.reports import BILINGUAL_COLUMNS, table_payload

    conn = dbmod.connect(db_path)
    conn.row_factory = sqlite3.Row
    entry = make_entry()
    # A genuinely bilingual row: the site publishes both, so we capture both.
    ingest_payloads(conn, entry, [make_payload([one_row(
        external_product_id="9001", external_variant_id="9501",
        product_name_ar="كشاف ليد ٤٠٠ وات",
        product_name="LED Floodlight 400W",
        category_path_ar="إضاءة/كشافات",
        category_path="Lighting/Floodlights",
    )])])
    conn.commit()

    payload = table_payload(conn, SOURCE)
    unmarked = set(BILINGUAL_COLUMNS.values())
    offenders = [
        (key, row[key])
        for row in payload["rows"]
        for key in unmarked
        if isinstance(row.get(key), str) and re.search(r"[؀-ۿ]", row[key])
    ]
    conn.close()
    assert not offenders, (
        "these keys assert English and hold Arabic — the reader is told the "
        f"wrong language with nothing on screen to reveal it: {offenders[:3]}"
    )


def test_active_tab_is_marked_for_assistive_tech(client):
    assert 'aria-current="page"' in client.get("/jobs").text


def test_dataset_context_survives_tab_switches(client):
    """Spec 21: opening a tab from a dataset must not lose which dataset it was."""
    body = client.get(f"/source/{SOURCE}").text
    assert f"/changes?source_key={SOURCE}" in body
    assert f"/history?source_key={SOURCE}" in body


# ---- content, not just status codes -----------------------------------------

def test_the_data_page_states_when_each_source_was_last_crawled(client, db_path):
    """The freshness of the data is the first thing anyone asks, and the source
    cards were missing it. A READ-OUT on the web Data page — never a control."""
    body = client.get("/data").text
    assert "Last crawled" in body
    assert "rows seen" in body or "requests" in body
    # Ingest stamps the run when it starts, independently of the payload's date.
    conn = dbmod.connect(db_path)
    try:
        started_at = conn.execute(
            "SELECT started_at FROM crawl_run WHERE status = 'success' "
            "ORDER BY run_id DESC LIMIT 1").fetchone()[0]
    finally:
        conn.close()
    assert f'Last crawled <time data-utc="{started_at}"' in body


def test_the_data_freshness_readout_is_not_a_control(client):
    """The web UI is display-only (settings live in the extension). The freshness
    line must be text, never a button or a form that writes anything."""
    body = client.get("/data").text
    fresh = body.split("data-dataset-fresh", 1)[1].split("</span>", 1)[0]
    for control in ("<button", "<input", "<form", "<select"):
        assert control not in fresh, f"the freshness read-out grew a {control}"


def test_changes_tab_shows_the_movement_and_its_percentage(client):
    body = client.get("/changes", params={"source_key": SOURCE}).text
    assert "price increase" in body                 # the change type
    assert "100.0" in body and "130.0" in body      # previous and new value
    assert "+30.00" in body and "+30.0%" in body    # absolute AND percentage


def test_changes_tab_shows_first_current_min_max(client):
    body = client.get("/changes", params={"source_key": SOURCE}).text
    assert "Price history per offer" in body
    assert "First" in body and "Min" in body and "Max" in body


def test_history_tab_lists_runs_with_counts(client):
    body = client.get("/history").text
    assert "Rows seen" in body and "#1" in body     # two ingests -> at least run #1


def test_jobs_and_logs_tabs_show_a_real_job(client, db_path):
    from tests.test_jobs import _FakeManifest, _capture_ok

    conn = dbmod.connect(db_path)
    try:
        ref = create_job(conn, [SOURCE])
        run_job_once(conn, ref, _FakeManifest([SOURCE]), capture=_capture_ok([]))
    finally:
        conn.close()

    jobs = client.get("/jobs").text
    assert ref in jobs and "completed" in jobs
    logs = client.get("/logs", params={"job_ref": ref}).text
    assert "job started" in logs


def test_schedules_tab_states_the_limitation_plainly(client):
    body = client.get("/schedules").text
    assert "sleeping or powered-off" in body


def test_review_tab_says_nothing_auto_approves(client):
    body = client.get("/review").text
    assert "No confidence level ever approves" in body


def test_export_and_sync_tabs_are_real_controls_now(client):
    """Spec 21-23: both tabs run their destination instead of documenting a command."""
    assert "Export to Excel" in client.get("/exports").text
    sync = client.get("/sync").text
    assert "Send a test row" in sync


def test_apps_script_can_send_multiple_sources_and_exposes_existing_automation(client):
    """The UI composes the existing one-source delivery safely and never
    presents collection schedules as automatic Google delivery."""
    sync = client.get("/sync").text

    assert 'name="fsrc"' in sync
    assert "querySelectorAll('input[name=\"fsrc\"]:checked')" in sync
    assert "{source_keys: [keys[i]]}" in sync
    assert 'id="automation"' in sync and 'href="/schedules"' in sync
    assert 'call("/api/schedules", null, "GET")' in sync
    assert "delivery stays deliberate" in sync


def test_source_identity_uses_domain_names_key_and_plain_data_row_metric(client):
    sync = client.get("/sync").text
    styles = Path("design/components.css").read_text(encoding="utf-8")

    domain = sync.index("elsewedyshop.com")
    english = sync.index("Elsewedy Shop", domain)
    local = sync.index("السويدي شوب", english)
    footer = sync.index("source-identity-footer", local)
    key = sync.index("ELSEWEDYSHOP", local)
    assert domain < english < local < key
    assert "<small>Row</small>" in sync
    assert "source-identity-meta-bracket" in sync
    metric = sync.index("<small>Row</small>", key)
    assert footer < key < metric
    assert metric < sync.index(
        '<span class="source-identity-meta-value">2</span>', metric
    )
    # The metric reads in the mono face through the token (#1048), not a stack of its own.
    meta = styles.split("\n.source-identity-meta {", 1)[1].split("}", 1)[0]
    assert "font-family: var(--font-mono);" in meta
    assert "margin-inline-end: 0.45em;" in styles
    assert ".source-identity-meta-value {\n  color: inherit;" in styles


@pytest.mark.parametrize("path", ["/", f"/source/{SOURCE}", "/manage", "/schedules",
                                  "/exports", "/sync", "/changes", "/history", "/review"])
def test_source_identity_is_shared_across_every_source_listing(client, path):
    body = client.get(path).text
    assert "source-identity-name" in body, f"{path} bypassed the canonical source identity"
    assert "source-identity-key" in body, f"{path} omitted the stable source key"


@pytest.mark.parametrize("path", ["/changes", "/history", "/review"])
def test_source_scoped_pages_use_the_stacked_source_filter(client, path):
    import re

    body = client.get(path, params={"source_key": SOURCE}).text
    assert 'class="source-filter-menu"' in body
    assert '<select name="source_key"' not in body
    # THE TRIGGER'S OWN DOMAIN, COMPARED WHOLE. The popover lists every source, so looking
    # for the domain anywhere in the page passes when the trigger has lost the chosen one,
    # and code scanning reads `"<domain>" in body` as a URL check (#1935).
    trigger = body.split('class="source-filter-current"', 1)[1].split("</summary>", 1)[0]
    assert re.findall(r'class="source-identity-domain"[^>]*>([^<]*)<', trigger) == [
        "elsewedyshop.com"]


def test_source_filter_stays_above_sticky_table_headers():
    styles = Path("scrapex/webui/static/webui.css").read_text(encoding="utf-8")
    assert ".source-filter-menu[open]{z-index:var(--z-overlay)}" in styles
    assert ".source-filter-popover{position:absolute;z-index:1" in styles
    assert "var(--z-popover)" not in styles


def test_jobs_use_cards_and_canonical_source_identity(client, db_path):
    from tests.test_jobs import _FakeManifest, _capture_ok

    conn = dbmod.connect(db_path)
    try:
        ref = create_job(conn, [SOURCE])
        run_job_once(conn, ref, _FakeManifest([SOURCE]), capture=_capture_ok([]))
    finally:
        conn.close()

    body = client.get("/jobs").text
    assert 'class="job-card"' in body
    assert "New data rows" in body
    assert "source-identity-domain" in body
    assert "<table" not in body


def test_the_sync_tab_states_the_transport_exactly(client):
    """This asserted the words "NOT implemented" while request signing and
    adaptive batching were unbuilt. A9 built them, so the page now has to state
    what they do AND where they stop — the softness that keeps a sheet running
    an older script working is the part an owner would otherwise never guess."""
    sync = client.get("/sync").text
    assert "HMAC-SHA256" in sync and "FUNNEL_REQUIRE_SIGNATURE" in sync
    assert "halved and resent" in sync


def test_empty_states_are_designed_not_blank(client, tmp_path):
    """A fresh warehouse must explain itself rather than render an empty table."""
    empty = tmp_path / "empty.db"
    conn = dbmod.connect(empty)
    dbmod.migrate(conn)
    conn.commit()
    conn.close()
    manifest = tmp_path / "m.yaml"
    shutil.copy(MANIFEST_FILE, manifest)
    fresh = TestClient(create_app(empty, manifest_path=manifest))
    assert "No crawls recorded yet" in fresh.get("/history").text
    assert "Nothing awaiting review" in fresh.get("/review").text
    assert "No jobs yet" in fresh.get("/jobs").text
    # Schedules is an EDITOR now: an empty database still shows a row per
    # implemented source — creating a schedule is what the page is FOR — and
    # each unscheduled row says so.
    schedules_page = fresh.get("/schedules").text
    assert 'data-sched="' in schedules_page
    assert "no schedule yet" in schedules_page


# ---- sorting (spec 16) -------------------------------------------------------

def test_every_sortable_column_is_declared_to_the_grid(client):
    """Sorting moved into the grid's own header menu, so the assertion moves to
    the contract the grid is built from rather than a server-rendered link."""
    payload = client.get(f"/api/table/{SOURCE}").json()
    keys = {c["key"] for c in payload["columns"]}
    assert "product_name" in keys and "price" in keys


def test_sorting_changes_the_order_and_is_reversible(client, db_path):
    from scrapex.reports import browse_observations

    conn = dbmod.connect(db_path)
    try:
        entry = make_entry()
        for i, price in enumerate(["5.00", "90.00", "40.00"]):
            ingest_payloads(conn, entry, [make_payload(
                [one_row(external_product_id=f"p{i}", external_variant_id=f"v{i}",
                         product_name=f"Item {i}", price=price)])])
        asc = [r["price"] for r in browse_observations(
            conn, SOURCE, sort="price", direction="asc").rows]
        desc = [r["price"] for r in browse_observations(
            conn, SOURCE, sort="price", direction="desc").rows]
    finally:
        conn.close()
    assert asc == sorted(asc) and desc == sorted(desc, reverse=True)


def test_an_unknown_sort_key_falls_back_instead_of_reaching_sql(client, db_path):
    """The sort key is an ALLOW-LIST lookup, so a crafted value can never become
    SQL — it silently falls back to the default ordering."""
    from scrapex.reports import browse_observations

    conn = dbmod.connect(db_path)
    try:
        crafted = browse_observations(conn, SOURCE, sort="po.price; DROP TABLE x--")
        default = browse_observations(conn, SOURCE)
    finally:
        conn.close()
    assert [r["product_name_ar"] for r in crafted.rows] == [r["product_name_ar"] for r in default.rows]
    assert crafted.total == default.total


def test_the_table_payload_is_bounded_and_says_when_it_truncates(client):
    """The grid filters in the browser, which the owner chose. That is only
    honest while the page states what it did NOT load — a prefix presented as
    the whole is the failure the bound exists to prevent."""
    from scrapex.reports import TABLE_ROW_CAP

    payload = client.get(f"/api/table/{SOURCE}").json()

    assert payload["returned"] <= TABLE_ROW_CAP
    assert payload["truncated"] is (payload["total"] > payload["returned"])


def test_the_column_controls_live_on_the_columns(client):
    """They used to sit in a collapsed <details> holding a second table of
    checkboxes. They are now a three-dot menu on each header, built by the grid,
    so the assertion is that the grid is wired — not that a <th> exists."""
    body = client.get(f"/source/{SOURCE}").text
    assert "/static/grid.js" in body
    assert 'id="grid"' in body and f'data-source="{SOURCE}"' in body


def test_workspace_tools_panel_is_removed_in_favour_of_the_grid_chooser(client):
    body = client.get(f"/source/{SOURCE}").text
    grid_script = client.get("/static/grid.js").text
    assert "Workspace tools" not in body
    assert 'class="data-controls"' not in body
    assert "Choose Columns" in grid_script


def test_a_hidden_column_can_be_restored_from_the_grid_column_chooser(client):
    client.get(f"/source/{SOURCE}")
    client.post(f"/api/fields/{SOURCE}", json={"field_key": "sku", "hidden": True})

    fields = client.get(f"/api/fields/{SOURCE}").json()["fields"]
    hidden = next(field for field in fields if field["field_key"] == "sku")
    grid_script = client.get("/static/grid.js").text

    assert hidden["is_hidden"] is True
    assert "Show all columns" in grid_script
    assert '"/api/fields/"' in grid_script


def test_hiding_a_column_through_the_api_is_reflected_in_the_grid_payload(client):
    client.get(f"/source/{SOURCE}")                     # registers the fields
    r = client.post(f"/api/fields/{SOURCE}", json={"field_key": "sku", "hidden": True})
    assert r.status_code == 200
    payload = client.get(f"/api/table/{SOURCE}").json()
    assert "sku" not in {column["key"] for column in payload["columns"]}
    fields = client.get(f"/api/fields/{SOURCE}").json()["fields"]
    assert any(field["field_key"] == "sku" and field["is_hidden"] for field in fields)


def test_the_schedules_page_is_the_full_editor(client):
    """The owner's ruling, verbatim: editable, with everything. The page was a
    read-only table that said "set one from the side panel" — the opposite of
    the central control it is meant to be."""
    body = client.get("/schedules").text
    for role in ("freq", "weekday", "time", "tz", "mode", "missed",
                 "enabled", "save"):
        assert f'data-role="{role}"' in body, f"the {role} control is missing"
    # The overlap choice is gone here too (#1596): a busy slot is skipped and logged.
    assert 'data-role="overlap"' not in body
    assert "If this site's previous run is still going, ScrapeX skips the slot and lists it on the Jobs page." in body
    assert 'overlap_policy: "skip"' in body
    assert "/api/schedules/" in body, "no save path — still read-only"
    assert "Monday" in body                       # 0=Monday, server convention
    # The capability gate reaches this face too.
    assert "not published by this site" in body


def test_the_schedules_editor_uses_one_source_list_and_one_visible_panel(client):
    """A source is selected from one compact list while its complete editor is
    shown in a single detail panel; advanced policies remain folded initially."""
    body = client.get("/schedules").text

    assert 'id="schedule-search"' in body
    for state in ("all", "scheduled", "manual", "paused"):
        assert f'data-filter="{state}"' in body
    assert 'class="schedule-source-list"' in body
    assert 'data-source-choice=' in body and 'role="tab"' in body
    assert 'class="schedule-editor"' in body and 'role="tabpanel"' in body
    assert body.count('data-source-choice=') == body.count('role="tabpanel"')
    assert 'aria-selected="true"' in body and 'tabindex="-1"' in body
    assert "showSource" in body and '"ArrowDown"' in body
    assert 'class="schedule-advanced"' in body and "Run behavior" in body
    assert "Schedule summary" in body and "Showing ${shown}" in body
    assert "Frequency" in body and "Timezone" in body


def test_saved_views_are_reachable_from_the_page_again(client):
    """The merge that removed the old workspace-tools panel orphaned
    POST /api/views — a feature no user could reach. The Views popover is its
    restored caller: save from the page, see it listed, open it."""
    page = client.get(f"/source/{SOURCE}").text
    assert "Saved views" in page
    assert "/api/views/" in page, "the save form lost its endpoint"

    saved = client.post(f"/api/views/{SOURCE}",
                        json={"view_name": "غالي فقط",
                              "config": {"filters": {"price": "gte:120"},
                                         "q": "", "sort": "", "direction": "",
                                         "per_page": ""}})
    assert saved.status_code == 200

    page = client.get(f"/source/{SOURCE}").text
    assert "غالي فقط" in page, "a saved view must be listed where it was saved"


def test_a_view_naming_a_vanished_filter_says_so_on_the_page(client):
    """A view whose filter key no longer exists must SAY it was widened —
    the review found the old warning deleted and its test too weak to notice."""
    saved = client.post(f"/api/views/{SOURCE}",
                        json={"view_name": "قديم",
                              "config": {"filters": {"ghost_column": "has:x"},
                                         "q": "", "sort": "", "direction": "",
                                         "per_page": ""}}).json()
    view_id = saved["saved_view_id"] if "saved_view_id" in saved else \
        next(v["saved_view_id"] for v in saved.get("views", []) if v["view_name"] == "قديم")

    page = client.get(f"/source/{SOURCE}?view_id={view_id}").text
    assert "were ignored" in page, "the view widened silently"
    assert "ghost_column" in page, "the dropped filter must be NAMED"


def test_api_ui_serves_the_same_contract_the_sidebar_renders(client):
    """One module, two consumers: the endpoint's navigation must be exactly
    what the sidebar shows, source-scoped links included, and an unknown
    source must 404 instead of minting links to nowhere."""
    manifest = client.get(f"/api/ui?source_key={SOURCE}").json()
    keys = [d["key"] for d in manifest["navigation"]]
    assert keys[0] == "overview" and "settings" in keys
    data = next(d for d in manifest["navigation"] if d["key"] == "data")
    assert data["path"] == f"/source/{SOURCE}"
    assert {m["key"] for m in manifest["run_modes"]} == \
        {"update", "initial_crawl", "full_rebuild", "history_backfill"}

    page = client.get(f"/source/{SOURCE}").text
    for destination in manifest["navigation"]:
        assert destination["label"] in page, \
            f"sidebar lost {destination['label']} that /api/ui still promises"

    assert client.get("/api/ui?source_key=NOPE").status_code == 404


def test_choose_columns_offers_two_places_a_field_can_live(client):
    """The owner asked to MOVE fields between the table and the details, by
    hand. The chooser is two drop zones now — dragging between them writes the
    same is_hidden the checkbox does, through the same endpoint (one
    mechanism, two gestures), and a keyboard can do it with Left/Right."""
    grid = (Path("scrapex/webui/static/grid.js")).read_text(encoding="utf-8")
    assert '"In the table"' in grid and '"In the details"' in grid
    assert "moveToZone" in grid
    assert "ArrowLeft" in grid and "ArrowRight" in grid, \
        "a control only a mouse can reach is not a control"
