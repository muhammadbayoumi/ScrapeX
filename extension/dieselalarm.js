// The diesel sheet's writer, run by the service worker (#2198, design #2204).
//
// The Console's card never calls the engine (console.js:4); it sends this worker a message
// and draws what lands in storage. The worker asks the engine, writes Google, and records
// each outcome under dieselsheet.js's keys. The daily check runs only while the card's
// switch is on and the sheet exists: it peeks first (no rows), and writes only when the
// engine's digest changed or the previous write was interrupted. The token is silent, so
// nothing here opens a sign-in; a refusal is recorded, never retried in a loop.

import { getBackend } from "./engine.js";
import { isLocked, outcomeOf, readShown, silentSheetToken } from "./ratesheet.js";
import { fileState, restoreFile, SheetsError } from "./sheets.js";
import {
  DS_ALARM, DS_MESSAGE, checkDieselLink, readDieselEngine, readDieselStored,
  writeDieselCheck, writeDieselEngine, writeDieselRecord, writeDieselSheet,
} from "./dieselsheet.js";

//: One run at a time in this worker; the stored lock covers a panel or a worker that died.
let dieselRunning = false;

const dieselDefaults = () => ({
  storage: globalThis.chrome?.storage.local, identity: globalThis.chrome?.identity,
  runtime: globalThis.chrome?.runtime, fetchImpl: fetch, backend: getBackend,
  now: () => new Date().toISOString(),
});

/** The engine's answer without rows, kept for the card: `{at, up, digest, summary}`. */
export async function dieselPeek(deps = {}) {
  const {storage, fetchImpl, backend, now} = {...dieselDefaults(), ...deps};
  const at = now();
  let engine;
  try {
    const sheet = await readDieselEngine({base: await backend(), peek: true, fetchImpl});
    engine = {at, up: true, digest: sheet.digest, summary: sheet.summary};
  } catch (error) {
    if (error.kind === "engine-down") engine = {at, up: false};
    else engine = {at, up: true, refused: String(error.message)};
  }
  await writeDieselEngine(engine, storage);
  return engine;
}

/**
 * Write the sheet if the engine's rows changed, then check the add-in's link. Answers
 * "busy", "written", "unchanged" or "failed". `recreate` is Create the sheet after Google
 * lost it; `restore` takes it out of the trash first.
 */
export async function dieselUpdate({automatic = false, recreate = false, restore = false,
                                    ...deps} = {}) {
  const {storage, identity, runtime, fetchImpl, backend, now} = {...dieselDefaults(), ...deps};
  const first = await readDieselStored(storage);
  if (dieselRunning || isLocked(first, Date.parse(now()))) return "busy";
  dieselRunning = true;
  let done;
  try {
    done = await dieselWriteOnce(first, {automatic, recreate, restore, storage, identity,
                                         runtime, fetchImpl, backend, now});
  } finally {
    dieselRunning = false;
  }
  const check = await checkDieselLink(await readDieselStored(storage), {fetchImpl, now});
  if (check) await writeDieselCheck(check, storage);
  return done;
}

async function dieselWriteOnce(stored, {automatic, recreate, restore, storage, identity,
                                        runtime, fetchImpl, backend, now}) {
  try {
    const {token, email} = await silentSheetToken(stored, {identity, runtime, fetchImpl});
    if (stored.id && restore) await restoreFile(token, stored.id, {fetchImpl});
    if (stored.id && !recreate) {
      const file = await fileState(token, stored.id, {fetchImpl});
      if (file.trashed) throw new SheetsError("The sheet is in the Drive trash.", null, "trashed");
    }
    const sheet = await readDieselEngine({base: await backend(), fetchImpl});
    await writeDieselEngine({at: now(), up: true, digest: sheet.digest, summary: sheet.summary},
                            storage);
    const {running: _r, file: _f, ...kept} = stored;
    if (stored.id && !recreate && sheet.digest === stored.digest && stored.shown !== null) {
      if (!automatic || !stored.shown) {
        kept.shown = await readShown(token, stored, {tab: sheet.tab, fetchImpl, now});
      }
      await writeDieselRecord({...kept, checkedAt: now(),
                               outcome: {at: now(), ok: true, automatic}}, storage);
      return "unchanged";
    }
    const record = await writeDieselSheet(token, {
      stored, sheet, account: email, recreate, fetchImpl, now,
      save: (progress) => writeDieselRecord(progress, storage),
    });
    await writeDieselRecord({...record, outcome: {at: now(), ok: true, automatic}}, storage);
    return "written";
  } catch (error) {
    const latest = await readDieselStored(storage);
    const {running: _r, ...kept} = latest;
    // Gone is the file's state, not a failed write: the card offers Restore or Create.
    if (error.kind === "trashed") kept.file = {trashed: true};
    else if (error.kind === "missing") kept.file = {missing: true};
    else kept.outcome = outcomeOf(error, {automatic, at: now()});
    if (error.kind === "engine-down") {
      await writeDieselEngine({at: now(), up: false}, storage);
    }
    await writeDieselRecord(kept, storage);
    return "failed";
  }
}

/** A peek suffices only if the last write finished and the rows are unchanged. */
export async function dieselAutomatic(deps = {}) {
  const all = {...dieselDefaults(), ...deps};
  const stored = await readDieselStored(all.storage);
  if (!stored.auto || !stored.id) return "off";
  if (dieselRunning || isLocked(stored, Date.parse(all.now()))) return "busy";
  const engine = await dieselPeek(all);
  if (!engine.up || engine.refused || engine.digest !== stored.digest || !stored.shown) {
    // Down or refused, the write records it as the automatic update that failed.
    return dieselUpdate({...all, automatic: true});
  }
  // The rows are already the sheet's: the check went well, and an earlier automatic
  // failure stops being the card's news, as dieselUpdate's own unchanged path records it.
  // A press that ran or is running while the peek waited has said its own outcome, and it
  // stands: the check records its ok only over the outcome it read before the peek.
  const latest = await readDieselStored(all.storage);
  const at = all.now();
  const untouched = !dieselRunning && !isLocked(latest, Date.parse(at))
    && JSON.stringify(latest.outcome) === JSON.stringify(stored.outcome);
  if (untouched) {
    await writeDieselRecord({...latest, checkedAt: at, outcome: {at, ok: true, automatic: true}},
                            all.storage);
  }
  const check = await checkDieselLink(latest, {fetchImpl: all.fetchImpl, now: all.now});
  if (check) await writeDieselCheck(check, all.storage);
  return "unchanged";
}

/** The card's messages: peek, update, create (after Google lost the sheet), restore. */
export async function dieselMessage(action, deps = {}) {
  if (action === "peek") {
    const engine = await dieselPeek(deps);
    return {ok: true, up: engine.up};
  }
  if (action === "update") return {ok: true, done: await dieselUpdate(deps)};
  if (action === "create") {
    const stored = await readDieselStored({...dieselDefaults(), ...deps}.storage);
    return {ok: true, done: await dieselUpdate({...deps, recreate: Boolean(stored.id)})};
  }
  if (action === "restore") return {ok: true, done: await dieselUpdate({...deps, restore: true})};
  return {ok: false, error: `No diesel sheet action ${action}.`};
}

/** Registered at the worker's top level, as MV3 requires of every listener. */
export function listenDiesel(alarms = chrome.alarms, runtime = chrome.runtime) {
  alarms.onAlarm.addListener((alarm) => {
    if (alarm.name === DS_ALARM) return dieselAutomatic();
    return undefined;
  });
  runtime.onMessage.addListener((message, _sender, respond) => {
    if (!message || message.type !== DS_MESSAGE) return false;
    dieselMessage(message.action).then(respond, (error) =>
      respond({ok: false, error: String((error && error.message) || error)}));
    return true;  // the answer comes later
  });
}
