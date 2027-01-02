// The service worker the manifest names. A module, so the exchange-rate sheet's hourly
// check shares ratesheet.js and sheets.js with the panel rather than keeping a copy.
//
// Order is the point: the trace first, as importScripts loaded it before; then the
// side-panel opener, unchanged; then the alarm. Every listener is added while these
// modules evaluate, in the worker's first turn, as MV3 requires.
import "./startup-trace.js";
import "./background.js";
import { listen } from "./ratealarm.js";
import { listenDiesel } from "./dieselalarm.js";
import { listenExcel } from "./exceltell.js";

listen();
listenDiesel();
listenExcel();
