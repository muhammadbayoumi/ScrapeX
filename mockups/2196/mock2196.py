"""#2196 mock-up: the exchange-rate sheet card's link field, where he pastes Google's
Publish-to-web link and the card checks it anonymously before keeping it.
Usage: python mock2196.py <worktree> <out> [state ...]   (reuses mock2186's harness and shots)"""
import sys

import mock2186 as m

LINK = ("https://docs.google.com/spreadsheets/d/e/2PACX-1vQ3kR8sT0uW2xY4zA6bC8dE0fG2hI4jK6lM8nO0pQ2r"
        "S4tU6vW8xY0zA2bC4dE6fG8hI0jK2l/pub?output=tsv")
HOW = ("In the sheet, choose File › Share › Publish to web, pick T_EXCHANGE_RATES and "
       "Tab-separated values (.tsv), keep \u201cAutomatically republish when changes are made\u201d "
       "ticked, press Publish, and paste the link it gives you here.")
PLACEHOLDER = "https://docs.google.com/spreadsheets/d/e/…/pub?output=tsv"
SAVED_HINT = "Paste it in the add-in's config sheet."

W = dict(m.WRITTEN, link="", title="Sheet up to date", detail="Rates checked 17 Dec, 10:02")
W_LINK_BAD = dict(W, tone="error", title="The add-in's link needs attention", detail="Sheet written 17 Dec, 09:02")
EMPTY = dict(value="", button="save", disabled=True, hint=HOW, result="No link saved for the add-in.")
PASTED = dict(EMPTY, value=LINK, disabled=False)
SAVED = dict(value=LINK, button="copy", hint=SAVED_HINT, ok=True,
             result="Link checked 17 Dec, 10:02: it shows the newest rows.")


def err(text, base=PASTED):
    # aria-invalid only for a refusal at Save; a saved link he did not change is not invalid input.
    return dict(base, err=True, invalid=base is not SAVED, result=text)


STATES = {
    "01-no-link": dict(W, field=EMPTY),
    "02-pasted": dict(W, field=PASTED),
    "03-checking": dict(W, field=dict(PASTED, button="busy", result="Checking the link…")),
    "04-saved": dict(W, field=SAVED),
    "05-copied": dict(W, field=dict(SAVED, button="copied")),
    "05b-copy-failed": dict(W, field=dict(SAVED, button="copyfail")),
    "06-refused": dict(W, field=err("Google answered 404. Check that the sheet is published "
                                    "to the web, then save again.")),
    "07-not-a-publish-link": dict(W, field=err(
        "This is not a Publish to web link. A Publish to web link starts with "
        "https://docs.google.com/spreadsheets/d/e/ and has output=tsv.",
        dict(PASTED, value="https://docs.google.com/spreadsheets/d/1kQ3vR8sT0uW2xY4zA6bC8dE0fG2hI4jK6lM8nO0pQ2r/edit"))),
    "08-not-the-header": dict(W, field=err(
        "Its first row is not the rates header (RATE_KEY…). Publish T_EXCHANGE_RATES as .tsv.")),
    "08b-too-few-rows": dict(W, field=err(
        "This link shows 269 rows; T_EXCHANGE_RATES holds 538. Publish T_EXCHANGE_RATES.",
        dict(PASTED, value=LINK[:-10] + "gid=1791335885&single=true&output=tsv"))),
    "09-unreachable": dict(W, field=err("Could not reach Google. Check the connection, then save again.")),
    "10-behind": dict(W, field=dict(SAVED, result=(
        "Link checked 17 Dec, 09:02: Google has not republished the rows written 17 Dec, 09:02 "
        "yet. The card checks again in an hour."))),
    "10c-behind-switch-off": dict(W, auto=False, field=dict(SAVED, result=(
        "Link checked 17 Dec, 09:02: Google has not republished the rows written 17 Dec, 09:02 "
        "yet. Update now checks it again."))),
    "10b-still-behind": dict(W_LINK_BAD, field=err(
        "Link checked 17 Dec, 10:02: the rows written 17 Dec, 09:02 are still missing. In the "
        "sheet's Publish to web dialog, check that \u201cAutomatically republish when changes are "
        "made\u201d is ticked.", SAVED)),
    "11-stopped": dict(W_LINK_BAD, field=err(
        "Link checked 17 Dec, 10:02: Google answered 404. Check that the sheet is still published "
        "to the web.", SAVED)),
    "12-recheck-offline": dict(W, field=dict(
        SAVED, result="Link checked 17 Dec, 10:02: could not reach Google. The card checks again "
                      "every hour.")),
    "13-edited": dict(W, field=dict(PASTED, value=LINK[:-10] + "gid=0&single=true&output=tsv",
                                    result="Not checked yet. Press Save to check it.")),
    "14-recreated": dict(W, field=dict(
        EMPTY, result="This is a new sheet, so it has a new link. Publish it, paste the link here, "
                      "then replace the old link in the add-in's config sheet.")),
    "15-engine-down": dict(m.STATES["04-engine-down-sheet-made"], field=SAVED),
}

EXTRA = """(s) => {
  const f = s.field; if (!f) return;
  const $ = (id) => document.getElementById(id);
  $('fx-sheet-link').classList.remove('hidden');
  const input = $('fx-sheet-tsv');
  input.removeAttribute('readonly');
  input.placeholder = %r;
  input.value = f.value;
  const b = $('fx-sheet-copy');
  const icon = b.querySelector('use');
  const label = b.querySelector('span');
  const words = {save: 'Save', busy: 'Checking…', copy: 'Copy', copied: 'Copied', copyfail: 'Press Ctrl+C'}[f.button];
  label.textContent = words;
  icon.setAttribute('href', f.button.startsWith('cop')
    ? '#material-content-copy' : f.button === 'busy' ? '#material-sync' : '#material-check');
  b.disabled = !!f.disabled;
  if (f.button === 'busy') b.setAttribute('aria-disabled', 'true');
  $('fx-sheet-link-hint').textContent = f.hint;
  const r = $('fx-sheet-copy-result');
  r.innerHTML = f.result ? '' : '&nbsp;';
  if (f.result) r.textContent = f.result;
  r.classList.toggle('err', !!f.err);
  r.classList.toggle('ok-text', !!f.ok && !f.err);
  if (f.invalid) input.setAttribute('aria-invalid', 'true');
  input.setAttribute('aria-describedby', 'fx-sheet-link-hint fx-sheet-copy-result');
}""" % PLACEHOLDER

base = m.APPLY
m.APPLY = "(s) => { (" + base + ")(s); (" + EXTRA + ")(s); }"
m.STATES = STATES
m.WRITTEN = dict(STATES["04-saved"])
m.main()
