import { test } from "node:test";
import assert from "node:assert/strict";

import * as diesel from "../dieselsheet.js";
import * as rates from "../ratesheet.js";
import {
  EXCEL_AFTER_MINUTES, EXCEL_ALARM, EXCEL_KEYS, EXCEL_LOOK_LIMIT, EXCEL_LOOK_MINUTES,
  EXCEL_MESSAGE,
} from "../excelline.js";

test("the two Excel records have their own keys beside the sheets and their checks", () => {
  assert.deepEqual(EXCEL_KEYS, {diesel: "dieselSheetExcel", rates: "exchangeRateSheetExcel"});
  const keys = Object.values(EXCEL_KEYS);
  assert.notEqual(keys[0], keys[1]);
  for (const value of [...Object.values(diesel), ...Object.values(rates)]) {
    assert.ok(!keys.includes(value));
  }
  assert.equal(EXCEL_ALARM, "excel-tell");
  assert.equal(EXCEL_MESSAGE, "excel-tell");
  assert.deepEqual([EXCEL_LOOK_MINUTES, EXCEL_LOOK_LIMIT, EXCEL_AFTER_MINUTES], [5, 12, 10]);
});
