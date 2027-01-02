// The add-in reads Google's published copies. Change its tag only once the rows match,
// then wait for that change to reach the published config too (#2264).
import { CONFIG_KEY, lookUpRow, publishedTag, tellAddIn } from "./addinconfig.js";
import {
  DS_CHECK_KEY, DS_LINK_KEY, judgeDieselLink, readDieselStored,
} from "./dieselsheet.js";
import {
  EXCEL_AFTER_MINUTES, EXCEL_ALARM, EXCEL_KEYS, EXCEL_LOOK_LIMIT, EXCEL_LOOK_MINUTES,
  EXCEL_MESSAGE,
} from "./excelline.js";
import {
  CHECK_KEY, LINK_KEY, RATE_LIMITED, isLocked, judgeLink, readPublished, readStored,
  silentSheetToken,
} from "./ratesheet.js";
import { SheetsError } from "./sheets.js";

export const EXCEL_SHEETS = {
  diesel: {key: EXCEL_KEYS.diesel, linkKey: DS_LINK_KEY, checkKey: DS_CHECK_KEY,
           read: readDieselStored, judge: judgeDieselLink},
  rates: {key: EXCEL_KEYS.rates, linkKey: LINK_KEY, checkKey: CHECK_KEY,
          read: readStored, judge: judgeLink},
};

async function matchAlarm(storage, alarms) {
  const keys = Object.values(EXCEL_KEYS);
  const records = await storage.get(keys);
  if (!keys.some(key => records[key]?.wake)) {
    await alarms.clear(EXCEL_ALARM);
  } else if (!await alarms.get(EXCEL_ALARM)) {
    // Recreating an existing alarm postpones the other sheet's next look.
    await alarms.create(EXCEL_ALARM, {delayInMinutes: EXCEL_LOOK_MINUTES,
                                      periodInMinutes: EXCEL_LOOK_MINUTES});
  }
}

function refusal(record, error) {
  if (!(error instanceof SheetsError)) throw error;
  const {status, reason, kind, message} = error;
  record.fault = {result: "refused", status, reason, kind, message};
  if ((status === 403 || status === 404) && !RATE_LIMITED.has(reason)) record.foundAt = "";
}

let pending = Promise.resolve();

export function excelLook(name, {
  pressed = false, run = false, storage = globalThis.chrome?.storage.local,
  identity = globalThis.chrome?.identity, runtime = globalThis.chrome?.runtime,
  alarms = globalThis.chrome?.alarms, fetchImpl = fetch, now = () => new Date().toISOString(),
} = {}) {
  // The two links share one config tab. A failed look rejects its own caller only.
  pending = pending.then(look, look);
  return pending;

  async function look() {
    const {key, checkKey, read, judge} = EXCEL_SHEETS[name];
    const stored = await read(storage);
    const kept = (await storage.get(key))[key];
    const {id: sheetId, shown, link} = stored;
    if (sheetId && isLocked(stored, Date.parse(now()))) return "writing";
    if (!sheetId || !shown) {
      if (kept?.wake) await storage.set({[key]: {...kept, wake: false}});
      await matchAlarm(storage, alarms);
      return "none";
    }

    const url = link?.url || "";
    const {at, hash} = shown;
    const record = url && kept?.sheetId === sheetId && kept.url === url ? {...kept}
      : {sheetId, url, at, hash, stage: "sheet", looks: 0, fault: null,
         foundAt: "", tag: "", toldAt: "", wake: false};
    if (!url) {
      record.fault = {result: "no-link"};
      await storage.set({[key]: record});
      await matchAlarm(storage, alarms);
      return "no-link";
    }

    // A worker may have died on either side of the PUT. Prove the rows again.
    if (record.stage === "telling") record.stage = "sheet";
    if (record.at !== at || record.hash !== hash) {
      if (record.stage !== "sheet") record.looks = 0;
      Object.assign(record, {at, hash, stage: "sheet"});
    }
    if (pressed) {
      record.looks = 0;
      if (record.fault?.result === "config-late") record.stage = "sheet";
    }
    const early = Date.parse(now()) - Date.parse(record.toldAt) < EXCEL_AFTER_MINUTES * 60_000;
    if (!pressed && !run && (record.stage === "done" || (record.stage === "after" && early))) {
      // A stopped manual recheck can leave a wake on a completed tell.
      if (record.stage === "done" && record.wake) {
        await storage.set({[key]: {...record, wake: false}});
      }
      await matchAlarm(storage, alarms);
      return record.stage;
    }

    record.wake = true;
    await storage.set({[key]: record});
    await matchAlarm(storage, alarms);
    const network = {result: "refused", kind: "network"};
    if (record.stage === "config") {
      record.looks++;
      try {
        const copy = await publishedTag(url, {fetchImpl});
        if (copy.result === "read" && copy.tag === record.tag) {
          Object.assign(record, {stage: "after", looks: 0, fault: null});
        } else if (record.looks >= EXCEL_LOOK_LIMIT) {
          record.wake = false;
          record.fault = copy.result === "unreachable" ? network : {result: "config-late"};
        }
      } catch (error) {
        refusal(record, error);
        record.wake = false;
      }
      await storage.set({[key]: record});
      await matchAlarm(storage, alarms);
      return record.stage;
    }

    let token, fileId;
    if (record.stage === "sheet") {
      fileId = (await storage.get(CONFIG_KEY))[CONFIG_KEY]?.fileId;
      if (!fileId) {
        record.fault = {result: "no-config"};
        record.foundAt = "";
      } else {
        try {
          ({token} = await silentSheetToken(stored, {identity, runtime, fetchImpl}));
          const {result} = await lookUpRow(token, {fileId, link: url, fetchImpl});
          record.fault = result === "found" ? null : {result};
          record.foundAt = result === "no-row" ? "" : now();
        } catch (error) {
          refusal(record, error);
        }
      }
      // Show what the owner can fix even while Google is slow to serve the copy.
      await storage.set({[key]: record});
    }

    const copy = await readPublished(url, {fetchImpl});
    const latest = await read(storage);
    if (isLocked(latest, Date.parse(now())) || latest.id !== sheetId
        || latest.shown?.at !== at || latest.shown?.hash !== hash
        || latest.link?.url !== url || latest.link.savedAt !== link.savedAt) {
      return record.stage;
    }
    const limit = record.looks + 1 >= EXCEL_LOOK_LIMIT;
    const judged = judge(copy, stored, {late: record.stage === "sheet" && limit});
    const check = {url, sheetId, savedAt: link.savedAt, checkedAt: now(), ...judged};
    if (record.stage === "sheet") {
      record.looks++;
      if (judged.result === "pass") {
        record.looks = 0;
        if (record.fault) record.wake = false;
        else record.stage = "telling";
      } else if (limit) {
        record.wake = false;
        if (!record.fault) {
          if (judged.result === "unreachable") record.fault = network;
          else record.fault = {result: judged.result === "late" ? "sheet-late" : "link"};
        }
      }
    } else if (judged.result === "behind") {
      Object.assign(record, {stage: "sheet", looks: 1});
    } else if (record.stage === "done") {
      record.wake = false;
    } else if (judged.result === "pass") {
      if (!early) Object.assign(record, {stage: "done", wake: false});
    } else {
      record.looks++;
      if (limit) Object.assign(record, {stage: "done", wake: false});
    }
    await storage.set({[key]: record, [checkKey]: check});

    if (record.stage === "telling") {
      try {
        const answer = await tellAddIn(token, {fileId, link: url, fetchImpl, now});
        if (answer.result === "told") {
          Object.assign(record, {stage: "config", tag: answer.tag, toldAt: now()});
        } else {
          record.fault = answer;
          if (answer.result === "no-row") record.foundAt = "";
        }
      } catch (error) {
        refusal(record, error);
      }
      if (record.fault) Object.assign(record, {stage: "sheet", wake: false});
      await storage.set({[key]: record});
    }
    await matchAlarm(storage, alarms);
    return record.stage;
  }
}

export async function excelWake(deps = {}) {
  const {storage = chrome.storage.local} = deps;
  // Queued together, so one sheet's failure cannot keep the other from its look.
  const records = await storage.get(Object.values(EXCEL_KEYS));
  await Promise.all(Object.entries(EXCEL_KEYS).filter(([, key]) => records[key]?.wake)
    .map(([name]) => excelLook(name, deps)));
}

export function listenExcel(alarms = chrome.alarms, runtime = chrome.runtime,
                            storage = chrome.storage) {
  const deps = {alarms, runtime, storage: storage.local};
  alarms.onAlarm.addListener(alarm => {
    if (alarm.name === EXCEL_ALARM) return excelWake(deps);
    return undefined;
  });
  runtime.onMessage.addListener((message, _sender, respond) => {
    if (message?.type !== EXCEL_MESSAGE) return false;
    if (message.action !== "pressed" || !Object.hasOwn(EXCEL_SHEETS, message.sheet)) {
      respond({ok: false});
      return false;
    }
    excelLook(message.sheet, {...deps, pressed: true}).then(
      done => respond({ok: true, done}),
      error => respond({ok: false, error: String(error?.message || error)}));
    return true;
  });
  storage.onChanged.addListener(async (changes, area) => {
    if (area !== "local") return;
    const {oldValue, newValue} = changes[CONFIG_KEY] || {};
    const chosen = oldValue?.fileId !== newValue?.fileId || oldValue?.chosenAt !== newValue?.chosenAt;
    await Promise.all(Object.entries(EXCEL_SHEETS)
      .filter(([, sheet]) => chosen || changes[sheet.linkKey])
      .map(([name]) => excelLook(name, {...deps, pressed: true})));
  });
  return matchAlarm(storage.local, alarms);
}
