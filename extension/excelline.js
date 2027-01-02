import { RATE_LIMITED, addInLink, googleTitle, isLocked } from "./ratesheet.js";

// The panel sends the press to the worker, which owns both records (#2264).
export const EXCEL_KEYS = {diesel: "dieselSheetExcel", rates: "exchangeRateSheetExcel"};
export const EXCEL_ALARM = "excel-tell";
export const EXCEL_MESSAGE = "excel-tell";
export const EXCEL_LOOK_MINUTES = 5;
export const EXCEL_LOOK_LIMIT = 12;
export const EXCEL_AFTER_MINUTES = 10;

/** A previous success says nothing about a new write, even at the same published link. */
export function excelLine(stored, excel, {when, rowKey, linkSays, now}) {
  if (!stored.id) return null;
  if (isLocked(stored, now)) {
    return {tone: "neutral", title: "Excel waits for the sheet",
            detail: "It is told after the new rows are written"};
  }
  if (stored.shown === null) {
    return {tone: "neutral", title: "Excel is not told about this update",
            detail: "The sheet may hold part of it until the next write finishes"};
  }
  if (!stored.shown) return null;
  const url = addInLink(stored);
  if (!url) {
    return {tone: "neutral", title: "Excel is not told yet",
            detail: "Save the link for the add-in below"};
  }
  const waiting = {tone: "loading", title: "Excel waits for Google"};
  const checked = `Checked every ${EXCEL_LOOK_MINUTES} minutes while Chrome is open`;
  const sheet = {...waiting, detail: "Google has not republished this sheet yet. " + checked};
  if (excel?.sheetId !== stored.id || excel.url !== url || excel.at !== stored.shown.at) {
    return sheet;
  }

  const fault = excel.fault;
  if (fault) {
    const error = {tone: "error", title: "Excel is not told"};
    const republish = "Publish to web dialog, check that “Automatically republish when " +
                      "changes are made” is ticked, then press Update now";
    switch (fault.result) {
      case "no-config":
        return {tone: "neutral", title: "Excel is not told yet",
                detail: "In Console, press Open the Console and choose the add-in's config sheet"};
      case "no-row":
        return {...error, detail: "The add-in's config sheet does not have this link. In its " +
          `3.DataSource tab, paste it in the ${rowKey} row, under SOURCE_URI, then press Update now`};
      case "two-rows":
        return {...error, detail: "Two rows of the config sheet's 3.DataSource tab have this " +
          "link. Keep one, then press Update now"};
      case "row-off":
        return {tone: "error", title: "Excel does not load this sheet",
                detail: "Its row in the config sheet is switched off. Set IS_ACTIVE to TRUE, " +
                  "then press Update now"};
      case "not-kept":
        return {...error, detail: "The config sheet did not keep the change. Press Update now"};
      case "sheet-late":
        return {...error, detail: "Google still shows the previous rows after " +
          `${EXCEL_LOOK_LIMIT} checks. In this sheet's ` + republish};
      case "config-late":
        return {...error, detail: "Google still shows the old config sheet after " +
          `${EXCEL_LOOK_LIMIT} checks. In the config sheet's ` + republish};
      case "link":
        return {...error, detail: linkSays};
      case "refused": {
        const {kind, status, reason, message} = fault;
        if (kind === "network") {
          return {...error, detail: "Could not reach Google. Press Update now"};
        }
        const google = googleTitle(fault).replace(/\.$/, "");
        if (status === 429 || RATE_LIMITED.has(reason)) {
          return {...error, detail: google + ". Press Update now in a few minutes"};
        }
        if (status === 401 || reason === "insufficientPermissions") {
          return {...error, detail: google +
            ". Sign in again from the Account button, then press Update now"};
        }
        if (status === 403 || status === 404) {
          return {...error, detail: `Google returned ${status} for the add-in's config sheet ` +
            `as ${stored.account}. Check the account, or choose the sheet again from Open the Console`};
        }
        return {...error, detail: message.replace(/\.$/, "") + ". Press Update now"};
      }
      default:
        throw new Error(`No Excel text for fault ${fault.result}.`);
    }
  }

  switch (excel.stage) {
    case "telling":
      return {tone: "loading", title: "Telling Excel", detail: "Writing the add-in's config sheet"};
    case "sheet":
      return sheet;
    case "config":
      return {...waiting, detail: "Google has not republished the add-in's config sheet yet. " +
        checked};
    case "after":
    case "done":
      return {tone: "positive", title: "Excel can load this sheet",
              detail: `Rows written ${when(stored.shown.at)}. Start Excel, or press Data in the add-in`};
    default:
      throw new Error(`No Excel text for stage ${excel.stage}.`);
  }
}
