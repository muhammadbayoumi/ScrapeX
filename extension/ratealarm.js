// The exchange-rate sheet's hourly check, run by the service worker (#2185, design #2186).
//
// The switch "Keep the sheet up to date" arms ALARM (ratesheet.js armAlarm); each time it
// fires, this writes whatever the engine stored since the last write, exactly as Update now
// does, and records how it went where the card reads it. It runs with no window: the token
// is Chrome's silent one, so it opens no sign-in, and a refusal is recorded, never retried
// in a loop. Nothing here runs while the switch is off or the sheet does not exist. After
// the write, whatever its outcome, the add-in's saved link is checked again (#2196): that
// read needs neither the engine nor a Google sign-in.

import { getBackend } from "./engine.js";
import { accountFor, getToken } from "./identity.js";
import {
  ALARM, checkSavedLink, isLocked, outcomeOf, readEnginePage, readStored, updateSheet,
  writeLink, writeStored,
} from "./ratesheet.js";
import { SheetsError } from "./sheets.js";

/**
 * The hourly write, then the link check. Answers what the write did, for the tests: "off",
 * "busy", "written" or "failed"; a failure is also on record, `outcome.automatic`, for the
 * card, and the link's check is on record as `link` whatever the write did.
 */
export async function runAutomatic({
  storage = globalThis.chrome?.storage.local, identity = globalThis.chrome?.identity,
  runtime = globalThis.chrome?.runtime,
  fetchImpl = fetch, backend = getBackend, now = () => new Date().toISOString(),
} = {}) {
  const stored = await readStored(storage);
  if (!stored.auto || !stored.id) return "off";
  if (isLocked(stored, Date.parse(now()))) return "busy";
  const startedAt = now();
  const done = await writeOnce(stored, {storage, identity, runtime, fetchImpl, backend, now,
                                        startedAt});
  const latest = await readStored(storage);
  const checked = await checkSavedLink(latest, {fetchImpl, runStartedAt: startedAt, now});
  if (checked.link) await writeLink(checked.link, {}, storage);
  return done;
}

/** One automatic write, its outcome recorded: "written" or "failed". */
async function writeOnce(stored, {storage, identity, runtime, fetchImpl, backend, now,
                                  startedAt}) {
  try {
    const held = await getToken({interactive: false, identity, runtime});
    if (held.state !== "ok") {
      throw new SheetsError("Chrome is not signed in to Google.", 401, "no-token");
    }
    const who = await accountFor(held.token, fetchImpl);
    const email = who.state === "ok" ? who.account.email : "";
    if (stored.account && email !== stored.account) {
      throw new SheetsError(
        `Chrome is signed in as ${email || "another account"}, and the sheet belongs to ` +
        `${stored.account}.`, null, "other-account");
    }
    const base = await backend();
    const {record} = await updateSheet(held.token, {
      stored, account: email,
      readPage: (afterId) => readEnginePage(afterId, {base, fetchImpl}),
      save: (record) => writeStored(record, storage),
      fetchImpl, now, startedAt,
    });
    await writeStored({...record, outcome: {at: now(), ok: true, automatic: true}}, storage);
    return "written";
  } catch (error) {
    const latest = await readStored(storage);
    delete latest.running;
    await writeStored({...latest, outcome: outcomeOf(error, {automatic: true, at: now()})},
                      storage);
    return "failed";
  }
}

/** Registered at the worker's top level, as MV3 requires of every listener. */
export function listen(alarms = chrome.alarms) {
  alarms.onAlarm.addListener((alarm) => {
    if (alarm.name === ALARM) return runAutomatic();
    return undefined;
  });
}
