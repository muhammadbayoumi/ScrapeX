"""The Console's diesel sheet card, rendered through the panel (#2198, design #2204).

The card reads chrome.storage and messages the service worker; it never calls the engine
(console.js:4). Each test seeds what the worker would have stored, opens the Console the
way the owner does, and reads the card's words, which are design #2204's states as its
mock-up (`mockups/2198/mock2198.py` on `claude/mock-2198-diesel-card`) drew them.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("playwright")
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from tests.test_panel_dom import (  # noqa: F401  the fixtures
    AN_OWNER, _google_publishes, browser, open_panel, settle_view, text_of)

# Guards the extension's panel; see tests/test_the_extension_gate_is_complete.py.
pytestmark = pytest.mark.extension

CONSOLE = 'nav.side-rail button[data-view="console"]'
STORE, ENGINE, AUTO, LINK = ("dieselSheet", "dieselSheetEngine", "dieselSheetAuto",
                             "dieselSheetLink")
HEADER = ["CountryKey", "price_date", "price"]
SUMMARY = {"countries": 159, "rows": 26318, "newest_date": "2026-10-05"}
UP = {"at": "2026-12-19T10:00:00Z", "up": True, "digest": "d1", "summary": SUMMARY}
WRITTEN = {"id": "ds1", "url": "https://docs.google.com/spreadsheets/d/ds1/edit",
           "account": "owner@example.com", "gid": 0, "header": HEADER, "digest": "d1",
           "rows": 26318, "countries": 159, "writtenAt": "2026-12-19T09:02:00Z",
           "checkedAt": "2026-12-19T09:02:00Z"}
PUBLISHED = ("https://docs.google.com/spreadsheets/d/e/2PACX-1vQabc_DEF-123/pub"
             "?gid=0&single=true&output=tsv")
SAVED = {"url": PUBLISHED, "sheetId": "ds1", "savedAt": "2026-12-19T09:03:00Z",
         "checkedAt": "2026-12-19T09:03:00Z", "result": "pass"}


def _recent() -> str:
    """A lock taken a minute ago, which isLocked still honours."""
    return (datetime.now(timezone.utc) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(open_panel, local, *, signed_in=AN_OWNER, answer=None):
    """The Console with `local` in chrome.storage; `answer` is the worker's, or none at all."""
    page = open_panel(signed_in=signed_in, local=local)
    if answer is not None:
        page.evaluate("(a) => { window.__answerRuntime = () => Promise.resolve(a); }", answer)
    page.click(CONSOLE)
    page.wait_for_function("() => !document.getElementById('ds-sheet').closest('.hidden')")
    return page


def _state(page):
    return (page.get_attribute("#ds-sheet-state", "data-tone"),
            text_of(page, "#ds-sheet-state-title"), text_of(page, "#ds-sheet-state-detail"))


def _visible(page, *ids):
    return {i: page.is_visible(f"#{i}") for i in ids}


CASES = {
    "02-reading-first-open": (
        {}, AN_OWNER,
        ("loading", "Reading the diesel prices", "The first time only")),
    "01-not-signed-in": (
        {ENGINE: UP}, None,
        ("neutral", "Not signed in to Google", "Sign in from the Account button")),
    "03-engine-down": (
        {ENGINE: {"at": "2026-12-19T10:00:00Z", "up": False}}, AN_OWNER,
        ("error", "The engine is not running", "Start it from Engines")),
    "05-no-diesel-yet": (
        {ENGINE: {**UP, "summary": {"countries": 0, "rows": 0, "newest_date": None}}},
        AN_OWNER,
        ("neutral", "No diesel prices collected yet", "Run Global Petrol Prices from Run")),
    "06-not-created": (
        {ENGINE: UP}, AN_OWNER,
        ("neutral", "26,318 rows from 159 countries are ready", "Newest change 5 Oct 2026")),
    "12-changes-to-write": (
        {STORE: WRITTEN, AUTO: True, LINK: SAVED,
         ENGINE: {**UP, "digest": "d2", "summary": {**SUMMARY, "rows": 26325}}}, AN_OWNER,
        ("neutral", "The sheet's rows changed",
         "26,318 written, 26,325 now. The next daily check writes them")),
    "12b-changes-auto-off": (
        {STORE: WRITTEN, LINK: SAVED,
         ENGINE: {**UP, "digest": "d2", "summary": {**SUMMARY, "rows": 26325}}}, AN_OWNER,
        ("neutral", "The sheet's rows changed", "26,318 written, 26,325 now. Press Update now")),
    "16-engine-refused": (
        {STORE: WRITTEN, LINK: SAVED,
         ENGINE: {**UP, "refused": "The engine answered 409: the country code 'XK' has no "
                                   "ISO 3166 alpha-3 key."}}, AN_OWNER,
        ("error", "The engine answered 409: the country code 'XK' has no ISO 3166 alpha-3 key.",
         "Nothing was written; the sheet keeps its last rows")),
    "17-in-trash": (
        {STORE: {**WRITTEN, "file": {"trashed": True}}, ENGINE: UP}, AN_OWNER,
        ("error", "The sheet is in your Drive's trash", "Restore it to keep its link")),
    "18-not-found": (
        {STORE: {**WRITTEN, "file": {"missing": True}}, ENGINE: UP}, AN_OWNER,
        ("error", "Google cannot find the sheet",
         "It was deleted, or ScrapeX's access to it was removed")),
    "20-other-account": (
        {STORE: WRITTEN, ENGINE: UP},
        {**AN_OWNER, "email": "other@example.com"},
        ("error", "Signed in as other@example.com", "The sheet belongs to owner@example.com")),
}


@pytest.mark.parametrize("name", list(CASES))
def test_the_card_says_each_state_in_the_designs_words(open_panel, name):
    local, account, expected = CASES[name]
    page = _open(open_panel, local, signed_in=account)
    assert _state(page) == expected
    assert page.js_errors == []


def test_a_sheet_not_yet_made_offers_create_and_nothing_a_sheet_would_have(open_panel):
    page = _open(open_panel, {ENGINE: UP})
    assert page.is_visible("#ds-sheet-create") and page.is_enabled("#ds-sheet-create")
    assert _visible(page, "ds-sheet-update", "ds-sheet-restore", "ds-sheet-open",
                    "ds-sheet-link", "ds-sheet-facts") == dict.fromkeys(
        ["ds-sheet-update", "ds-sheet-restore", "ds-sheet-open", "ds-sheet-link",
         "ds-sheet-facts"], False)
    assert not page.is_visible("#ds-sheet .fx-sheet-auto-row")
    assert page.locator("#ds-sheet-excel").count() == 1
    assert page.is_hidden("#ds-sheet-excel")


def test_create_waits_for_a_sign_in(open_panel):
    page = _open(open_panel, {ENGINE: UP}, signed_in=None)
    assert page.is_visible("#ds-sheet-create") and page.is_disabled("#ds-sheet-create")


def test_create_waits_for_rows_to_write(open_panel):
    page = _open(open_panel, {ENGINE: {**UP, "summary": {**SUMMARY, "rows": 0}}})
    assert page.is_disabled("#ds-sheet-create")


def test_a_written_sheet_shows_its_facts_link_and_switch(open_panel):
    page = _open(open_panel, {STORE: WRITTEN, AUTO: True, LINK: SAVED, ENGINE: UP})
    tone, title, detail = _state(page)
    assert (tone, title) == ("positive", "Sheet up to date")
    assert detail.startswith("Diesel prices checked ")
    assert text_of(page, "#ds-sheet-countries") == "159"
    assert text_of(page, "#ds-sheet-rows") == "26,318"
    assert page.is_visible("#ds-sheet-update") and page.is_enabled("#ds-sheet-update")
    assert page.is_visible("#ds-sheet-open")
    assert page.get_attribute("#ds-sheet-open", "href") == WRITTEN["url"]
    assert page.input_value("#ds-sheet-tsv") == PUBLISHED
    assert text_of(page, "#ds-sheet-save-result").endswith("it shows every row.")
    assert page.is_checked("#ds-sheet-auto")
    assert not page.is_visible("#ds-sheet-create")
    assert not page.is_visible("#ds-sheet-restore")


def test_no_link_saved_asks_for_the_publish_steps(open_panel):
    page = _open(open_panel, {STORE: WRITTEN, ENGINE: UP})
    assert text_of(page, "#ds-sheet-save-result") == "No link saved for the add-in."
    assert text_of(page, "#ds-sheet-link-hint").startswith(
        "In the sheet, choose File › Share › Publish to web, pick T_DIESEL")
    assert not page.is_checked("#ds-sheet-auto")


def test_a_recreated_sheet_says_its_link_is_new(open_panel):
    page = _open(open_panel, {STORE: {**WRITTEN, "recreated": True}, ENGINE: UP})
    assert text_of(page, "#ds-sheet-link-hint").startswith(
        "This is a new sheet, so it has a new link.")


def test_a_late_link_turns_the_card_red(open_panel):
    late = {**SAVED, "result": "late", "writtenAt": WRITTEN["writtenAt"]}
    page = _open(open_panel, {STORE: WRITTEN, LINK: late, ENGINE: UP})
    tone, title, detail = _state(page)
    assert (tone, title) == ("error", "The add-in's link needs attention")
    assert detail.startswith("Sheet written ")
    assert text_of(page, "#ds-sheet-save-result").endswith(
        ": Google still shows the previous rows.")


def test_an_unfinished_write_replaces_the_last_link_error(open_panel):
    page = _open(open_panel, {STORE: {**WRITTEN, "shown": None}, ENGINE: UP,
                              LINK: {**SAVED, "result": "late"}})
    assert text_of(page, "#ds-sheet-save-result") == (
        "The last write did not finish, so the link was not checked.")
    assert "err" not in page.get_attribute("#ds-sheet-save-result", "class")
    assert _state(page)[0] != "error"
    assert _excel(page) == ("neutral", "Excel is not told about this update",
                            "The sheet may hold part of it until the next write finishes")


def test_the_trash_offers_restore_and_no_update(open_panel):
    page = _open(open_panel, {STORE: {**WRITTEN, "file": {"trashed": True}}, ENGINE: UP})
    assert page.is_visible("#ds-sheet-restore") and page.is_enabled("#ds-sheet-restore")
    assert not page.is_visible("#ds-sheet-update")
    assert not page.is_visible("#ds-sheet-facts")


def test_a_lost_sheet_offers_create_again(open_panel):
    page = _open(open_panel, {STORE: {**WRITTEN, "file": {"missing": True}}, ENGINE: UP})
    assert page.is_visible("#ds-sheet-create")
    assert not page.is_visible("#ds-sheet-update")


def test_a_running_write_says_its_progress_and_locks_update(open_panel):
    running = {**WRITTEN, "running": {"phase": "writing", "done": 10000, "total": 26318,
                                      "at": _recent()}}
    page = _open(open_panel, {STORE: running, LINK: SAVED, ENGINE: UP})
    assert _state(page) == ("loading", "Writing the sheet", "10,000 of 26,318 rows")
    assert _excel(page) == ("neutral", "Excel waits for the sheet",
                            "It is told after the new rows are written")
    assert text_of(page, "#ds-sheet-update") == "Updating…"


def test_a_stale_lock_is_not_a_running_write(open_panel):
    """A worker that died leaves its lock; past LOCK_MINUTES the card stops saying it writes."""
    dead = {**WRITTEN, "running": {"phase": "writing", "done": 0, "total": 26318,
                                   "at": "2026-12-19T00:00:00Z"}}
    page = _open(open_panel, {STORE: dead, LINK: SAVED, ENGINE: UP})
    assert _state(page)[1] == "Sheet up to date"


def test_a_running_create_says_so(open_panel):
    running = {"running": {"phase": "creating", "at": _recent()}}
    page = _open(open_panel, {STORE: running, ENGINE: UP})
    assert _state(page) == ("loading", "Creating the sheet", "In your Google Drive")


def test_opening_the_console_peeks_through_the_worker_and_never_the_engine(open_panel):
    page = _open(open_panel, {ENGINE: UP})
    page.wait_for_function("() => (window.__runtimeMessages || []).length > 0")
    assert page.evaluate("() => window.__runtimeMessages") == [
        {"type": "diesel-sheet", "action": "peek"}]
    asked = [c for c in page.evaluate("() => window.__calls") if "diesel" in c]
    assert asked == []


def test_update_now_asks_the_worker_and_waits_for_its_answer(open_panel):
    page = _open(open_panel, {STORE: WRITTEN, LINK: SAVED, ENGINE: UP})
    page.click("#ds-sheet-update")
    page.wait_for_function(
        "() => document.getElementById('ds-sheet-state-title').textContent === 'No answer yet'")
    assert _state(page) == ("loading", "No answer yet",
                            "The card shows the result when it arrives")
    assert text_of(page, "#ds-sheet-update") == "Updating…"
    assert {"type": "diesel-sheet", "action": "update"} in page.evaluate(
        "() => window.__runtimeMessages")


def test_a_second_press_while_waiting_sends_nothing(open_panel):
    page = _open(open_panel, {STORE: WRITTEN, LINK: SAVED, ENGINE: UP})
    page.click("#ds-sheet-update")
    page.wait_for_function(
        "() => document.getElementById('ds-sheet-state-title').textContent === 'No answer yet'")
    page.evaluate("() => document.getElementById('ds-sheet-update').click()")
    updates = [m for m in page.evaluate("() => window.__runtimeMessages")
               if m["action"] == "update"]
    assert updates == [{"type": "diesel-sheet", "action": "update"}]


def test_a_worker_refusal_is_said_on_the_card(open_panel):
    page = _open(open_panel, {STORE: WRITTEN, LINK: SAVED, ENGINE: UP},
                 answer={"ok": False, "error": "No diesel sheet action update."})
    page.click("#ds-sheet-update")
    page.wait_for_function(
        "() => document.getElementById('ds-sheet-state-title').textContent"
        " === 'No diesel sheet action update.'")
    assert _state(page) == ("error", "No diesel sheet action update.", "Press Update now")
    assert page.is_enabled("#ds-sheet-update")


def test_the_switch_writes_its_own_key(open_panel):
    page = _open(open_panel, {STORE: WRITTEN, LINK: SAVED, ENGINE: UP})
    page.evaluate("""() => {
      window.__alarms = [];
      window.chrome.alarms = {create: async (name, info) => { window.__alarms.push([name, info]); },
                              clear: async () => true, get: async () => undefined};
      // Every value the card writes under the switch's key, read by a plain predicate: a
      // promise predicate in wait_for_function returns once it settles, even to false.
      window.__autoWrites = [];
      const told = window.__sx_storage_changed;
      window.__sx_storage_changed = (changes, area) => {
        if ("dieselSheetAuto" in changes) window.__autoWrites.push(changes.dieselSheetAuto.newValue);
        return told(changes, area);
      };
    }""")
    page.click("#ds-sheet .fx-sheet-auto-row")
    page.wait_for_function("() => window.__autoWrites.includes(true)", timeout=5_000)
    page.wait_for_function("() => window.__alarms.length > 0", timeout=5_000)
    # Once a day, the owner's word on #2198 (2026-12-20), not the rate sheet's hourly.
    assert page.evaluate("() => window.__alarms") == [
        ["diesel-sheet", {"delayInMinutes": 1440, "periodInMinutes": 1440}]]
    assert "once a day" in page.text_content("#ds-sheet-auto-hint")
    stored = page.evaluate("async () => (await chrome.storage.local.get('dieselSheet'))"
                           ".dieselSheet")
    assert "auto" not in stored  # the switch never writes the worker's record


def _title_becomes(page, title, timeout=5_000):
    page.wait_for_function(
        "(t) => document.getElementById('ds-sheet-state-title').textContent === t",
        arg=title, timeout=timeout)


def _actions(page):
    return [m["action"] for m in page.evaluate("() => window.__runtimeMessages || []")]


def _record_link_writes(page):
    """Every link the card writes, in order: a promise predicate in wait_for_function returns
    as soon as it settles, even to false, so a test waits on this list instead."""
    page.evaluate("""() => {
      window.__dsLinks = [];
      const store = chrome.storage.local, set = store.set;
      store.set = (patch) => {
        if ("dieselSheetLink" in patch) window.__dsLinks.push(patch.dieselSheetLink.url);
        return set(patch);
      };
    }""")


def test_the_card_follows_what_the_worker_writes_while_it_is_open(open_panel):
    page = _open(open_panel, {STORE: WRITTEN, LINK: SAVED, ENGINE: UP})
    _title_becomes(page, "Sheet up to date")
    page.evaluate("(s) => chrome.storage.local.set({dieselSheet: s})",
                  {**WRITTEN, "file": {"trashed": True}})
    _title_becomes(page, "The sheet is in your Drive's trash")
    assert page.js_errors == []


def test_the_peeks_own_write_does_not_make_the_card_peek_again(open_panel):
    """The worker's peek writes the engine's answer; the card redraws it and asks nothing more.

    In Chrome a listener that peeked on every change would peek, be told of its own write,
    and peek again without end."""
    page = open_panel(signed_in=AN_OWNER, local={STORE: WRITTEN, LINK: SAVED, ENGINE: UP})
    page.evaluate("""(engine) => {
      window.__answerRuntime = async (message) => {
        if (message.action === "peek") {
          await chrome.storage.local.set({dieselSheetEngine: engine});
        }
        return {ok: true, up: true};
      };
    }""", {**UP, "refused": "The engine answered 409: no."})
    page.click(CONSOLE)
    _title_becomes(page, "The engine answered 409: no.")
    with pytest.raises(PlaywrightTimeoutError):
        page.wait_for_function(
            "() => (window.__runtimeMessages || []).filter((m) => m.action === 'peek').length > 1",
            timeout=1_000)
    assert _actions(page) == ["peek"]


def test_save_keeps_a_link_google_publishes_under_its_own_key(open_panel):
    page = _open(open_panel, {STORE: WRITTEN, ENGINE: UP})
    _google_publishes(page, {"status": 200,
                             "body": "\t".join(HEADER) + "\nEGY\t2026-10-05\t10"})
    _record_link_writes(page)
    page.fill("#ds-sheet-tsv", PUBLISHED)
    page.click("#ds-sheet-save")
    page.wait_for_function("(u) => window.__dsLinks.includes(u)", arg=PUBLISHED, timeout=5_000)
    kept = page.evaluate(
        "async () => (await chrome.storage.local.get('dieselSheetLink')).dieselSheetLink")
    assert (kept["url"], kept["sheetId"]) == (PUBLISHED, WRITTEN["id"])
    assert page.js_errors == []


def test_an_answer_for_a_link_he_has_since_edited_is_not_kept(open_panel):
    newer = ("https://docs.google.com/spreadsheets/d/e/2PACX-1vQnewNEW-456/pub"
             "?gid=0&single=true&output=tsv")
    page = _open(open_panel, {STORE: WRITTEN, ENGINE: UP})
    _google_publishes(page, {"hold": True})
    _record_link_writes(page)
    page.fill("#ds-sheet-tsv", PUBLISHED)
    page.click("#ds-sheet-save")
    page.wait_for_function("() => (window.__sx_google_read || []).length === 1", timeout=5_000)
    page.evaluate("() => { window.__stale = window.__sx_release; }")
    page.fill("#ds-sheet-tsv", newer)  # he edits the field while Google answers
    page.click("#ds-sheet-save")
    page.wait_for_function("() => window.__sx_google_read.length === 2", timeout=5_000)
    body = "\t".join(HEADER) + "\nEGY\t2026-10-05\t10"
    page.evaluate("(b) => { window.__stale({status: 200, body: b});"
                  " window.__sx_release({status: 200, body: b}); }", body)
    page.wait_for_function("(u) => window.__dsLinks.includes(u)", arg=newer, timeout=5_000)
    assert page.evaluate("() => window.__dsLinks") == [newer]
    assert page.input_value("#ds-sheet-tsv") == newer


def test_restore_asks_the_worker_to_restore(open_panel):
    page = _open(open_panel, {STORE: {**WRITTEN, "file": {"trashed": True}}, ENGINE: UP})
    page.click("#ds-sheet-restore")
    page.wait_for_function("() => (window.__runtimeMessages || []).length >= 2", timeout=5_000)
    assert _actions(page) == ["peek", "restore"]


def test_create_asks_the_worker_to_create(open_panel):
    page = _open(open_panel, {ENGINE: UP})
    page.click("#ds-sheet-create")
    page.wait_for_function("() => (window.__runtimeMessages || []).length >= 2", timeout=5_000)
    assert _actions(page) == ["peek", "create"]


EXCEL = "dieselSheetExcel"
SHOWN = {"at": WRITTEN["writtenAt"], "hash": "d1"}
DONE = {"sheetId": WRITTEN["id"], "url": PUBLISHED, "at": SHOWN["at"], "stage": "done"}
WITH_ROWS = {STORE: {**WRITTEN, "shown": SHOWN}, LINK: SAVED, ENGINE: UP, EXCEL: DONE}


def _excel(page):
    assert page.is_visible("#ds-sheet-excel")
    return (page.get_attribute("#ds-sheet-excel", "data-tone"),
            text_of(page, "#ds-sheet-excel-title"), text_of(page, "#ds-sheet-excel-detail"))


@pytest.mark.parametrize("record, expected", [
    ({"stage": "sheet"}, ("loading", "Excel waits for Google",
                          "Google has not republished this sheet yet. "
                          "Checked every 5 minutes while Chrome is open")),
    ({"fault": {"result": "no-config"}}, (
        "neutral", "Excel is not told yet",
        "In Console, press Open the Console and choose the add-in's config sheet")),
    ({"fault": {"result": "no-row"}}, (
        "error", "Excel is not told",
        "The add-in's config sheet does not have this link. In its 3.DataSource tab, "
        "paste it in the SRC_Diesel row, under SOURCE_URI, then press Update now")),
])
def test_diesel_says_what_excel_is_waiting_for(open_panel, record, expected):
    page = _open(open_panel, {**WITH_ROWS, EXCEL: {**DONE, **record}})
    assert _excel(page) == expected


@pytest.mark.parametrize("account", [AN_OWNER, None])
def test_excel_can_still_load_the_written_rows_when_the_engine_stops(open_panel, account):
    page = _open(open_panel, WITH_ROWS, signed_in=account)
    when = page.evaluate("at => ScrapeXTime.format(at, 'short')", SHOWN["at"])
    ready = ("positive", "Excel can load this sheet",
             f"Rows written {when}. Start Excel, or press Data in the add-in")
    assert _excel(page) == ready
    page.evaluate("() => chrome.storage.local.set({dieselSheetEngine: {up: false}})")
    _title_becomes(page, "The engine is not running")
    assert _excel(page) == ready


def test_diesel_follows_excel_and_only_hints_about_the_saved_link(open_panel):
    page = _open(open_panel, WITH_ROWS)
    hint = "#ds-sheet-link-hint"
    paste = "Paste it in the add-in's config sheet, in the SRC_Diesel row."
    assert text_of(page, hint) == paste
    found = {**DONE, "foundAt": SAVED["savedAt"]}
    when = page.evaluate("at => ScrapeXTime.format(at, 'short')", found["foundAt"])
    matched = f"Found in the add-in's config sheet {when}."
    for patch, title, words in [
        ({"stage": "telling"}, "Telling Excel", matched),
        ({"url": "other"}, "Excel waits for Google", paste),
        ({"stage": "done"}, "Excel can load this sheet", matched),
        ({"sheetId": "other"}, "Excel waits for Google", paste),
        ({"stage": "telling"}, "Telling Excel", matched),
        ({"at": "2026-12-18T09:02:00Z"}, "Excel waits for Google", matched),
    ]:
        page.evaluate("r => chrome.storage.local.set({dieselSheetExcel: r})", {**found, **patch})
        page.wait_for_function(
            "t => document.getElementById('ds-sheet-excel-title').textContent === t", arg=title)
        assert text_of(page, hint) == words
    page.fill("#ds-sheet-tsv", PUBLISHED + "&another")
    assert text_of(page, hint).startswith("In the sheet, choose File")


def test_a_redraw_with_the_same_words_is_not_announced_again(open_panel):
    page = _open(open_panel, WITH_ROWS)
    _excel(page)
    page.evaluate("""() => {
      window.__changed = 0;
      new MutationObserver(list => { window.__changed += list.length; }).observe(
        document.getElementById('ds-sheet-excel'),
        {childList: true, characterData: true, subtree: true});
    }""")
    page.evaluate("r => chrome.storage.local.set({dieselSheetExcel: r})",
                  {**DONE, "foundAt": SAVED["savedAt"]})
    page.wait_for_function(
        "() => document.getElementById('ds-sheet-link-hint').textContent.startsWith('Found')")
    assert page.evaluate("() => window.__changed") == 0
    page.evaluate("r => chrome.storage.local.set({dieselSheetExcel: r})",
                  {**DONE, "stage": "telling"})
    page.wait_for_function("() => window.__changed > 0")


def test_excel_names_the_saved_links_fault_while_another_link_is_typed(open_panel):
    check = {**SAVED, "result": "status", "status": 404}
    page = _open(open_panel, {**WITH_ROWS, "dieselSheetLinkCheck": check,
                              EXCEL: {**DONE, "fault": {"result": "link"}}})
    told = ("error", "Excel is not told", text_of(page, "#ds-sheet-save-result"))
    assert "404" in told[2]
    assert _excel(page) == told
    page.fill("#ds-sheet-tsv", PUBLISHED + "&another")
    assert text_of(page, "#ds-sheet-save-result") != told[2]
    assert _excel(page) == told


@pytest.mark.parametrize("fault, result, first", [
    ("sheet-late", "late", ("error", "The add-in's link needs attention")),
    ("config-late", "pass", ("positive", "Sheet up to date")),
])
def test_only_a_late_sheet_turns_the_first_line_red(open_panel, fault, result, first):
    check = {**SAVED, "result": result, "writtenAt": SHOWN["at"]}
    page = _open(open_panel, {**WITH_ROWS, "dieselSheetLinkCheck": check,
                              EXCEL: {**DONE, "fault": {"result": fault}}})
    page.set_viewport_size({"width": 320, "height": 800})
    settle_view(page, "console")
    assert _state(page)[:2] == first
    tone, title, detail = _excel(page)
    assert (tone, title) == ("error", "Excel is not told")
    assert ("previous rows" if result == "late" else "old config sheet") in detail
    assert page.eval_on_selector("#ds-sheet", "el => el.scrollWidth <= el.clientWidth")
