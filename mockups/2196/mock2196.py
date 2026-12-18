"""#2196 mock-up: the exchange-rate sheet card's link field, where he pastes Google's
Publish-to-web link and the card checks it anonymously before keeping it.
Usage: python mock2196.py <worktree> <out> [state ...]   (reuses mock2186's harness and shots)"""
import sys

import mock2186 as m

LINK = ("https://docs.google.com/spreadsheets/d/e/2PACX-1vQ3kR8sT0uW2xY4zA6bC8dE0fG2hI4jK6lM8nO0pQ2r"
        "S4tU6vW8xY0zA2bC4dE6fG8hI0jK2l/pub?output=tsv")
HOW = ("In the sheet, choose File › Share › Publish to web, pick T_EXCHANGE_RATES and "
       "Tab-separated values (.tsv), press Publish, and paste the link it gives you here.")
PLACEHOLDER = "https://docs.google.com/spreadsheets/d/e/…/pub?output=tsv"
NEW_SHEET = ("This is a new sheet, so its link is new. After you paste it here, replace the old "
             "link in the add-in's config sheet too.")

W = dict(m.WRITTEN)
NO_LINK = dict(W, tone="neutral", title="The add-in cannot read the sheet yet",
               detail="Paste its published link below", link="",
               field=dict(value="", button="save", disabled=True, hint=HOW, result=""))
STATES = {
    "01-no-link": NO_LINK,
    "02-pasted": dict(NO_LINK, field=dict(value=LINK, button="save", hint=HOW, result="")),
    "03-checking": dict(NO_LINK, field=dict(value=LINK, button="busy", hint=HOW,
                                            result="Checking the link…")),
    "04-saved": dict(W, link="", field=dict(value=LINK, button="copy",
                                            hint="Paste it in the add-in's config sheet.",
                                            result="The add-in can read this link.", ok=True)),
    "05-copied": dict(W, link="", field=dict(value=LINK, button="copied",
                                             hint="Paste it in the add-in's config sheet.",
                                             result="Link copied.", ok=True)),
    "06-not-published": dict(NO_LINK, field=dict(
        value=LINK, button="save", hint=HOW, err=True,
        result="Google answered 401: the sheet is not published yet. Publish it, then save again.")),
    "07-not-a-publish-link": dict(NO_LINK, field=dict(
        value="https://docs.google.com/spreadsheets/d/1kQ3vR8sT0uW2xY4zA6bC8dE0fG2hI4jK6lM8nO0pQ2r/edit",
        button="save", hint=HOW, err=True,
        result="This is not a Publish to web link. Its address starts with "
               "https://docs.google.com/spreadsheets/d/e/ and ends with output=tsv.")),
    "08-another-tab": dict(NO_LINK, field=dict(
        value=LINK, button="save", hint=HOW, err=True,
        result="This link shows another tab. Pick T_EXCHANGE_RATES when you publish.")),
    "09-unreachable": dict(NO_LINK, field=dict(
        value=LINK, button="save", hint=HOW, err=True,
        result="Could not reach Google. Check the connection, then save again.")),
    "10-link-stopped": dict(W, tone="error", title="The add-in's link stopped working",
                            detail="Google answered 401. Publish the sheet again", link="",
                            field=dict(value=LINK, button="save", hint=HOW, result="")),
    "11-recreated": dict(NO_LINK, note=NEW_SHEET),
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
  const words = {save: 'Save', busy: 'Checking…', copy: 'Copy', copied: 'Copied'}[f.button];
  label.textContent = words;
  icon.setAttribute('href', f.button === 'copy' || f.button === 'copied'
    ? '#material-content-copy' : '#material-check');
  b.disabled = !!f.disabled;
  if (f.button === 'busy') b.setAttribute('aria-disabled', 'true');
  $('fx-sheet-link-hint').textContent = f.hint;
  const r = $('fx-sheet-copy-result');
  r.innerHTML = f.result ? '' : '&nbsp;';
  if (f.result) r.textContent = f.result;
  r.classList.toggle('err', !!f.err);
}""" % PLACEHOLDER

base = m.APPLY
m.APPLY = "(s) => { (" + base + ")(s); (" + EXTRA + ")(s); }"
m.STATES = STATES
m.WRITTEN = dict(STATES["04-saved"])
m.main()
