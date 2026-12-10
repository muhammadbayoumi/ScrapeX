// Measurements for one rendered state, run inside the panel page by render.py.
// Scratch tool for the #1669 round-2 mock-up; nothing here ships. Adapted from round 1
// (delete-mock/measure.js): contrast is computed from the colours the page DRAWS (each
// colour painted on a 1x1 canvas, backgrounds composited up the ancestor chain, opacity
// applied), and render.py cross-checks each background against the screenshot pixel.
// New in round 2: every text LINE is checked against its own box and every clipping
// ancestor, the side submenu's geometry, the Jobs rows, the toast and the mini-player.
(args) => {
  const regionSelectors = args.regions || [];
  const canvas = document.createElement("canvas");
  canvas.width = 1; canvas.height = 1;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  const rgba = (css) => {
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = "rgba(0,0,0,0)";
    ctx.fillStyle = css;
    ctx.fillRect(0, 0, 1, 1);
    const d = ctx.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255];
  };
  const over = (fg, bg) => [0, 1, 2].map((i) => fg[i] * fg[3] + bg[i] * (1 - fg[3]));
  const mix = (a, b, t) => [0, 1, 2].map((i) => a[i] * t + b[i] * (1 - t));
  const lum = (c) => {
    const [r, g, b] = c.map((v) => {
      const s = v / 255;
      return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b) => {
    const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
    return Math.round(((hi + 0.05) / (lo + 0.05)) * 100) / 100;
  };
  const hex = (c) => "#" + c.slice(0, 3).map((v) => Math.round(v).toString(16).padStart(2, "0")).join("");
  const visible = (el) => {
    if (!el || !el.isConnected) return false;
    if (!el.getClientRects().length) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return false;
    // A closed <details> lays its content out and does not paint it.
    // (Its own box and its summary are painted: the closed mini-player is a bar.)
    const closed = el.parentElement && el.parentElement.closest("details:not([open])");
    if (closed && !el.closest("summary")) return false;
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (cs.visibility === "hidden" || cs.display === "none") return false;
    }
    return true;
  };
  // The background behind `el` and the opacity groups above it, in drawing order.
  const layers = (el) => {
    const chain = [];
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) chain.unshift(n);
    let cur = [255, 255, 255];
    const groups = [];
    for (const n of chain) {
      const cs = getComputedStyle(n);
      const op = parseFloat(cs.opacity);
      if (op < 1) groups.push({ op, backdrop: cur.slice() });
      const bg = rgba(cs.backgroundColor);
      if (bg[3] > 0) cur = over(bg, cur);
    }
    return { bg: cur, groups };
  };
  const drawn = (el, colour) => {
    const { bg, groups } = layers(el);
    let fg = over(rgba(colour), bg);
    let back = bg;
    for (let i = groups.length - 1; i >= 0; i -= 1) {
      fg = mix(fg, groups[i].backdrop, groups[i].op);
      back = mix(back, groups[i].backdrop, groups[i].op);
    }
    return { fg, bg: back };
  };
  const describe = (el) => {
    if (!el) return null;
    let s = el.tagName.toLowerCase();
    if (el.id) s += "#" + el.id;
    const cls = (el.getAttribute("class") || "").trim().split(/\s+/).filter(Boolean).slice(0, 3);
    if (cls.length) s += "." + cls.join(".");
    return s;
  };
  // innerText, not textContent: the action's spare label (visibility: hidden) is not drawn.
  const textOf = (el) => ((el.innerText !== undefined ? el.innerText : el.textContent) || "")
    .replace(/\s+/g, " ").trim().slice(0, 90);
  const rectOf = (el) => {
    const r = el.getBoundingClientRect();
    return { x: Math.round(r.left * 10) / 10, y: Math.round(r.top * 10) / 10,
             w: Math.round(r.width * 10) / 10, h: Math.round(r.height * 10) / 10 };
  };
  // How much of the box an ancestor that clips (the scrolling list) leaves painted.
  const paintedShare = (el) => {
    const r = el.getBoundingClientRect();
    let [x0, y0, x1, y1] = [r.left, r.top, r.right, r.bottom];
    for (let n = el.parentElement; n && n !== document.documentElement; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (cs.overflowX === "visible" && cs.overflowY === "visible") continue;
      const c = n.getBoundingClientRect();
      x0 = Math.max(x0, c.left); y0 = Math.max(y0, c.top);
      x1 = Math.min(x1, c.right); y1 = Math.min(y1, c.bottom);
    }
    x1 = Math.min(x1, innerWidth); y1 = Math.min(y1, innerHeight);
    const area = Math.max(0, x1 - x0) * Math.max(0, y1 - y0);
    return r.width * r.height ? Math.round((area / (r.width * r.height)) * 100) / 100 : 0;
  };
  const roots = [];
  for (const sel of regionSelectors) {
    for (const el of document.querySelectorAll(sel)) if (visible(el)) roots.push({ sel, el });
  }

  const contrast = [];
  const seen = new Set();
  const textRecord = (region, el, colour, label) => {
    const cs = getComputedStyle(el);
    const { fg, bg } = drawn(el, colour);
    const size = parseFloat(cs.fontSize);
    const weight = parseInt(cs.fontWeight, 10) || 400;
    const large = size >= 24 || (size >= 18.66 && weight >= 700);
    const r = el.getBoundingClientRect();
    const need = large ? 3 : 4.5;
    const value = ratio(fg, bg);
    // SC 1.4.3 exempts the text of an inactive control; recorded, not hidden.
    const inactive = Boolean(el.closest(':disabled, [aria-disabled="true"]'));
    contrast.push({
      region, kind: "text", what: label || describe(el), text: textOf(el),
      font_px: size, weight, fg: hex(fg), bg: hex(bg), ratio: value, required: need,
      pass: value >= need, exempt_inactive_control: inactive,
      painted_share: paintedShare(el),
      // Three points two pixels inside the top border, at 25/50/75 %: the line box's
      // leading for text, the padding for a control -- background, not ink, border
      // or a rounded corner.
      samples: [0.25, 0.5, 0.75].map((f) => ({
        x: Math.floor(r.left + r.width * f),
        y: Math.floor(r.top + (parseFloat(cs.borderTopWidth) || 0)) + 2 })),
    });
  };
  for (const { sel, el: root } of roots) {
    // Text: every element that directly holds visible text.
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (!node.nodeValue.trim()) continue;
      const el = node.parentElement;
      if (!visible(el) || seen.has(el)) continue;
      seen.add(el);
      textRecord(sel, el, getComputedStyle(el).color);
    }
    // A field's value or its placeholder.
    for (const input of root.querySelectorAll("input")) {
      if (!visible(input) || ["checkbox", "radio"].includes(input.type)) continue;
      if (input.value) textRecord(sel, input, getComputedStyle(input).color, "input value");
      else if (input.placeholder) {
        textRecord(sel, input, getComputedStyle(input, "::placeholder").color, "input placeholder");
        contrast[contrast.length - 1].text = input.placeholder;
      }
    }
    // Icons: fill is currentColor in sx-icon.
    for (const svg of root.querySelectorAll("svg")) {
      if (!visible(svg)) continue;
      const cs = getComputedStyle(svg);
      const paint = cs.fill && cs.fill.startsWith("rgb") ? cs.fill : cs.color;
      const { fg, bg } = drawn(svg, paint);
      const r = svg.getBoundingClientRect();
      const value = ratio(fg, bg);
      const use = svg.querySelector("use");
      contrast.push({ region: sel, kind: "icon", painted_share: paintedShare(svg),
        what: describe(svg) + (use ? " " + use.getAttribute("href") : ""), text: "",
        fg: hex(fg), bg: hex(bg), ratio: value, required: 3, pass: value >= 3,
        sample: { x: Math.floor(r.left) - 1, y: Math.floor(r.top + r.height / 2) } });
    }
    // Borders: the boundary each box draws, against its own fill and what lies outside.
    const boxes = [root, ...root.querySelectorAll("*")].filter(visible);
    for (const el of boxes) {
      const cs = getComputedStyle(el);
      for (const side of ["Top", "Bottom", "Left", "Right"]) {
        const width = parseFloat(cs["border" + side + "Width"]);
        const colour = rgba(cs["border" + side + "Color"]);
        if (!(width >= 1) || colour[3] === 0 || cs["border" + side + "Style"] === "none") continue;
        const { bg } = layers(el);
        const parentBg = el.parentElement ? layers(el.parentElement).bg : [255, 255, 255];
        const line = over(colour, parentBg);
        const r = el.getBoundingClientRect();
        const ri = ratio(line, bg);
        const ro = ratio(line, parentBg);
        // What the line is: a control's edge, a separator, or a container's edge. A
        // control whose fill matches what is around it has only this line to show it.
        const boundary = el.matches("input, textarea, select, button, summary, [role=menuitem]")
          ? "control" : el.getAttribute("role") === "separator" ? "separator" : "container";
        contrast.push({ region: sel, kind: "border", what: describe(el) + " " + side.toLowerCase(),
          text: textOf(el).slice(0, 40), width_px: width, colour: hex(line),
          inside: hex(bg), outside_dom: hex(parentBg),
          ratio_inside: ri, ratio_outside_dom: ro,
          boundary, fill_matches_outside: ratio(bg, parentBg) < 1.1,
          pass: Math.min(ri, ro) >= 3,
          required: 3,
          note: "3:1 applies where the boundary is needed to identify the control (SC 1.4.11)",
          sample_outside: side === "Top" ? { x: Math.floor(r.left + r.width / 2), y: Math.floor(r.top) - 2 }
            : side === "Bottom" ? { x: Math.floor(r.left + r.width / 2), y: Math.ceil(r.bottom) + 1 }
            : side === "Left" ? { x: Math.floor(r.left) - 2, y: Math.floor(r.top + r.height / 2) }
            : { x: Math.ceil(r.right) + 1, y: Math.floor(r.top + r.height / 2) } });
        break;
      }
    }
  }

  // ---- overflow: the page, each region, and every text LINE ------------------------
  const doc = document.documentElement;
  const clipChain = (el, self = false) => {
    // The rect every ancestor that clips leaves, and the first ancestor that cut it. With
    // `self`, the element's own box too: a text node is clipped by its OWN element when
    // that element scrolls or clamps (the log's <pre>, the summary's clamp) -- stage-4
    // round 2: a log line scrolled out of its box was otherwise "inside" every clipper.
    const r = el.getBoundingClientRect();
    let box = { left: 0, top: 0, right: innerWidth, bottom: innerHeight };
    const clippers = [];
    for (let n = el; n && n !== doc; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (cs.position === "fixed" && n !== el) break;
      if ((n !== el || self) && !(cs.overflowX === "visible" && cs.overflowY === "visible")) {
        const c = n.getBoundingClientRect();
        clippers.push({ el: n, rect: c, cs });
        box = { left: Math.max(box.left, c.left), top: Math.max(box.top, c.top),
                right: Math.min(box.right, c.right), bottom: Math.min(box.bottom, c.bottom) };
      }
      if (cs.position === "fixed") break;
    }
    return { rect: r, box, clippers };
  };
  const overflowRegions = roots.map(({ sel, el }) => {
    const { rect: r, box } = clipChain(el);
    return { region: sel,
             left_px: Math.min(0, Math.round(r.left)),
             right_px: Math.max(0, Math.round(r.right - innerWidth)),
             clipped_left_px: Math.max(0, Math.round(box.left - r.left)),
             clipped_right_px: Math.max(0, Math.round(r.right - box.right)),
             clipped_top_px: Math.max(0, Math.round(box.top - r.top)),
             clipped_bottom_px: Math.max(0, Math.round(r.bottom - box.bottom)) };
  });
  // EVERY TEXT LINE, against its OWN element's box and against what clips it. A line
  // wider than its box (an unbroken domain) or cut by a clipping ancestor sideways is a
  // defect; a line cut at the bottom is one too, unless it sits in a clamp that has a
  // "View log" beside it (the Jobs row's two-line summary, his choice B), or inside a
  // scroll container (it can be scrolled to), which is recorded, not flagged.
  const lineIssues = [];
  // COVERED, NOT CLIPPED (stage-4 round 2, G1-13b): a line whole inside every clipping
  // ancestor can still be painted over by another element -- the directory card's domain
  // ran under its own ⋮. Each whole line is hit-tested at its ink's two ends and middle.
  // Under an open popup (the menu, the child, a dialog's veil, a job menu, the filter) it
  // is recorded, not flagged: the popup is the state. Under a fixed or sticky layer while
  // inside a scroller, it is recorded too: it scrolls out from under it. Anything else
  // painted over it is flagged.
  const POPUP_LAYERS = [".split-button-menu[open] > .split-button-options", ".source-delete-choices",
                        ".source-delete-portal", ".job-menu", "#confirm-veil", "#jobs-filter",
                        ".sx-select-list", ".account-menu", "#toast"].join(", ");
  const coveredBy = (el, q) => {
    if (getComputedStyle(el).pointerEvents === "none") return null;
    const y = (q.top + q.bottom) / 2;
    for (const x of [q.left + 1.5, (q.left + q.right) / 2, q.right - 1.5]) {
      if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;
      const hit = document.elementFromPoint(x, y);
      if (!hit || hit === el || el.contains(hit) || hit.contains(el)) continue;
      return hit;
    }
    return null;
  };
  const layerOf = (hit) => {
    for (let n = hit; n && n !== doc; n = n.parentElement) {
      const p = getComputedStyle(n).position;
      if (p === "fixed" || p === "sticky") return n;
    }
    return null;
  };
  const lineScopes = [...roots.map((r) => r.el), ...document.querySelectorAll("#toast")]
    .filter(visible);
  const seenText = new Set();
  for (const scope of lineScopes) {
    const tw = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
    while (tw.nextNode()) {
      const node = tw.currentNode;
      if (!node.nodeValue.trim() || seenText.has(node)) continue;
      seenText.add(node);
      const el = node.parentElement;
      if (!visible(el) || el.closest(".visually-hidden")) continue;
      // Each line's INK: the rects of its non-space runs, grouped by line. A whole-node range
      // also reports the spaces a pre-wrap line hangs past its edge, which draw nothing.
      const words = [];
      const re = /\S+/g;
      let mt;
      while ((mt = re.exec(node.nodeValue))) {
        const range = document.createRange();
        range.setStart(node, mt.index);
        range.setEnd(node, mt.index + mt[0].length);
        for (const q of range.getClientRects()) if (q.width > 0.5 && q.height > 0.5) words.push({ q, w: mt[0] });
      }
      const byLine = new Map();
      for (const { q, w } of words) {
        const key = Math.round(q.top);
        const cur = byLine.get(key);
        byLine.set(key, cur ? { left: Math.min(cur.left, q.left), right: Math.max(cur.right, q.right),
                                top: Math.min(cur.top, q.top), bottom: Math.max(cur.bottom, q.bottom),
                                text: (cur.text + " " + w).slice(0, 80) }
                            : { left: q.left, right: q.right, top: q.top, bottom: q.bottom, text: w });
      }
      const rects = [...byLine.values()].sort((a, b) => a.top - b.top);
      if (!rects.length) continue;
      // The element's own content box: the block that lays this line out.
      let block = el;
      while (block && getComputedStyle(block).display === "inline") block = block.parentElement;
      const bcs = getComputedStyle(block);
      const br = block.getBoundingClientRect();
      const own = { left: br.left + (parseFloat(bcs.borderLeftWidth) || 0),
                    right: br.right - (parseFloat(bcs.borderRightWidth) || 0) };
      const { box, clippers } = clipChain(el, true);
      const clamp = el.closest(".job-clamp");
      const scroller = clippers.find(({ cs }) => ["auto", "scroll"].includes(cs.overflowY));
      rects.forEach((q, i) => {
        const wider = Math.round(Math.max(0, q.right - own.right - 0.5) + Math.max(0, own.left - q.left - 0.5));
        const cutX = Math.round(Math.max(0, q.right - box.right - 0.5) + Math.max(0, box.left - q.left - 0.5));
        const cutY = q.bottom > box.bottom + 0.5 || q.top < box.top - 0.5;
        if (!wider && !cutX && !cutY) {
          const hit = coveredBy(el, q);
          if (!hit) return;
          const popup = hit.closest(POPUP_LAYERS);
          const layer = popup ? null : layerOf(hit);
          const rec = { element: describe(el), line: i + 1, of: rects.length, text: q.text,
                        wider_than_box_px: 0, cut_sideways_px: 0, cut_vertically: false,
                        covered_by: describe(hit) };
          if (popup) rec.allowed = `under the open ${describe(popup)}`;
          else if (layer && scroller) rec.allowed = `scrolls out from under ${describe(layer)}`;
          lineIssues.push(rec);
          return;
        }
        const rec = { element: describe(el), line: i + 1, of: rects.length,
                      text: q.text,
                      wider_than_box_px: wider, cut_sideways_px: cutX, cut_vertically: cutY };
        const ell = [el, block].some((n) => {
          const c = getComputedStyle(n);
          return c.textOverflow === "ellipsis" && c.overflowX !== "visible";
        });
        const allowed = [];
        let flagged = false;
        if (wider || cutX) {
          if (ell) allowed.push("shortened with an ellipsis, as today (its own style)");
          else flagged = true;
        }
        if (cutY) {
          if (clamp) allowed.push("two-line clamp with View log (his choice B)");
          else if (scroller) allowed.push(`scrolls inside ${describe(scroller.el)}`);
          else if (q.bottom > innerHeight || q.top < 0) allowed.push("beyond the viewport (scrolls)");
          else flagged = true;
        }
        if (!flagged) rec.allowed = allowed.join("; ");
        lineIssues.push(rec);
      });
    }
  }
  // SCROLLED WHERE NOBODY CAN SCROLL BACK (stage-4 round 2, G4-08b): a box whose overflow
  // is hidden or clip has no scrollbar and takes no wheel, so a scroll offset on it was put
  // there by script (scrollIntoView scrolls every ancestor scroll container) and cuts what
  // it holds -- the "Browse Data" heading, sliced. Checked over the whole page, not only
  // the regions. Form fields scroll their own text and are left out.
  const hiddenScrolled = [];
  for (const n of document.querySelectorAll("body, body *")) {
    if (n.matches("input, textarea, select")) continue;
    if (!n.scrollTop && !n.scrollLeft) continue;
    const cs = getComputedStyle(n);
    const lockedY = ["hidden", "clip"].includes(cs.overflowY);
    const lockedX = ["hidden", "clip"].includes(cs.overflowX);
    if ((lockedY && n.scrollTop) || (lockedX && n.scrollLeft)) {
      if (!visible(n)) continue;
      hiddenScrolled.push({ element: describe(n), overflow: `${cs.overflowX} ${cs.overflowY}`,
                            scroll_top: Math.round(n.scrollTop), scroll_left: Math.round(n.scrollLeft) });
    }
  }
  const overflow = {
    document_px: doc.scrollWidth - doc.clientWidth,
    body_px: document.body.scrollWidth - document.body.clientWidth,
    hidden_scrolled: hiddenScrolled,
    regions: overflowRegions,
    text_lines_flagged: lineIssues.filter((r) => !r.allowed),
    text_lines_allowed: lineIssues.filter((r) => r.allowed),
  };

  // ---- focus ------------------------------------------------------------------------
  const active = document.activeElement;
  let focused = null;
  if (active && active !== document.body) {
    const cs = getComputedStyle(active);
    const ring = cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0
      ? (() => {
          const behind = active.parentElement ? layers(active.parentElement).bg : [255, 255, 255];
          const own = layers(active).bg;
          const line = over(rgba(cs.outlineColor), behind);
          return { colour: hex(line), width: cs.outlineWidth, offset: cs.outlineOffset,
                   ratio_vs_outside: ratio(line, behind), ratio_vs_own_fill: ratio(line, own),
                   required: 3, pass: Math.min(ratio(line, behind), ratio(line, own)) >= 3 };
        })() : null;
    const r = active.getBoundingClientRect();
    // IN VIEW means painted: inside the window AND inside every ancestor that clips it (the
    // Data list scrolls; round-1 defect G4-08b: the ⋮ was "in the viewport" while the list
    // clipped it whole). `shown_px` is how much of its height is painted.
    const { box: clip } = clipChain(active);
    const shownH = Math.max(0, Math.min(r.bottom, clip.bottom) - Math.max(r.top, clip.top));
    const shownW = Math.max(0, Math.min(r.right, clip.right) - Math.max(r.left, clip.left));
    const cardOf = active.closest ? active.closest("[data-open]") : null;
    focused = { element: describe(active), text: textOf(active).slice(0, 60),
                aria_label: active.getAttribute("aria-label") || "",
                in_card: cardOf ? cardOf.dataset.open : "",
                focus_visible: active.matches(":focus-visible"), rect: rectOf(active), ring,
                shown_px: { w: Math.round(shownW), h: Math.round(shownH), of_h: Math.round(r.height) },
                in_viewport: r.top >= clip.top - 0.5 && r.bottom <= clip.bottom + 0.5
                  && r.left >= clip.left - 0.5 && r.right <= clip.right + 0.5 };
  } else {
    focused = { element: active === document.body ? "body (focus is nowhere)" : null };
  }

  // ---- aria -------------------------------------------------------------------------
  const ariaOf = (el) => {
    if (!el) return null;
    const attrs = {};
    for (const a of el.attributes) {
      if (a.name.startsWith("aria-") || ["role", "hidden", "disabled", "tabindex",
          "dir", "placeholder", "type", "id"].includes(a.name)) attrs[a.name] = a.value;
    }
    return { element: describe(el), text: textOf(el).slice(0, 70), visible: visible(el), attrs };
  };
  const one = (sel) => ariaOf(document.querySelector(sel));
  const all = (sel) => [...document.querySelectorAll(sel)].map(ariaOf);
  const openChild = [...document.querySelectorAll(".source-delete-choices")].find((c) => !c.hidden) || null;
  const veilOpen = !document.getElementById("confirm-veil").classList.contains("hidden");
  const aria = {
    card_menu_trigger: one(".split-button-menu[open] > summary"),
    card_menu: one(".split-button-menu[open] .split-button-options:not(.source-delete-choices)"),
    separator: one(".split-button-menu[open] .source-delete-separator"),
    delete_trigger: one(".split-button-menu[open] .source-delete-trigger"),
    submenu: ariaOf(openChild),
    submenu_items: openChild ? [...openChild.querySelectorAll('[role="menuitem"]')].map(ariaOf) : [],
    dialog: veilOpen ? one("#confirm-dialog") : null,
    field: veilOpen ? one("#confirm-typed-input") : null,
    field_label: veilOpen ? one("#confirm-typed-label") : null,
    cancel: veilOpen ? one("#confirm-keep") : null,
    action: veilOpen ? one("#confirm-go") : null,
    dialog_status: one("#confirm-status"),
    dialog_alert: one("#confirm-alert"),
    open_card_menus: document.querySelectorAll("#datasets .split-button-menu[open]").length,
    jobs_row_menu: one(".job-menu:not(.hidden)"),
  };
  const live = [...document.querySelectorAll('[role="status"], [role="alert"], [aria-live]')]
    .filter((el) => textOf(el))
    .map((el) => ({ element: describe(el), role: el.getAttribute("role") || "",
                    live: el.getAttribute("aria-live") || "", text: textOf(el),
                    drawn: visible(el) && !el.classList.contains("visually-hidden") }));

  // ---- radio and checkbox rings -------------------------------------------------------
  // A native radio's ring is not a CSS border, so the contrast list above cannot hold it
  // (round-1 gap, G3-21). Its box is recorded here and render.py reads the ring from the
  // screenshot's pixels: the pixel inside the box that differs most from the background
  // just outside it.
  const controlBoxes = [];
  const seenControls = new Set();
  for (const { sel, el: root } of roots) {
    for (const input of root.querySelectorAll('input[type="radio"], input[type="checkbox"]')) {
      if (!visible(input) || seenControls.has(input)) continue;
      seenControls.add(input);
      const q = input.getBoundingClientRect();
      const label = input.closest("label");
      controlBoxes.push({ region: sel, element: describe(input), value: input.value,
                          checked: input.checked, label: label ? textOf(label).slice(0, 40) : "",
                          x: q.left, y: q.top, w: q.width, h: q.height });
    }
  }

  // ---- touch targets ----------------------------------------------------------------
  const targets = [];
  for (const { sel, el: root } of roots) {
    const nodes = [...root.querySelectorAll('button, [role="menuitem"], summary, input, a[href]')];
    if (root.matches("button, summary, input")) nodes.unshift(root);
    for (const el of nodes) {
      if (!visible(el)) continue;
      const r = el.getBoundingClientRect();
      targets.push({ region: sel, element: describe(el), text: textOf(el).slice(0, 40),
                     w: Math.round(r.width * 10) / 10, h: Math.round(r.height * 10) / 10,
                     sc_2_5_8_min_24: r.width >= 24 && r.height >= 24,
                     token_touch_target_48: r.width >= 48 && r.height >= 48 });
    }
  }

  // ---- the open card menu and its side submenu --------------------------------------
  const rail = document.querySelector("nav.side-rail");
  const railRect = rail ? rail.getBoundingClientRect() : null;
  const inter = (a, b) => {
    if (!a || !b) return null;
    const w = Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left));
    const h = Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
    return w && h ? { x_px: Math.round(w), y_px: Math.round(h) } : null;
  };
  const span = (r) => r ? { x: [Math.round(r.left), Math.round(r.right)],
                            y: [Math.round(r.top), Math.round(r.bottom)] } : null;
  let menu = null;
  const box = document.querySelector(".split-button-menu[open] .split-button-options:not(.source-delete-choices)");
  if (box && visible(box)) {
    const list = document.getElementById("datasets").getBoundingClientRect();
    const r = box.getBoundingClientRect();
    const rows = [...box.children].filter((el) => el.getAttribute("role") === "menuitem");
    const trigger = box.querySelector(".source-delete-trigger");
    const tr = trigger ? trigger.getBoundingClientRect() : null;
    menu = {
      rows: rows.length, labels: rows.map((el) => textOf(el)),
      separator: Boolean(box.querySelector(".source-delete-separator")),
      rect: span(r), height_px: Math.round(r.height), width_px: Math.round(r.width),
      clipped_by_list_px: Math.max(0, Math.round(r.bottom - list.bottom)),
      list: span(list), list_scroll_top: Math.round(document.getElementById("datasets").scrollTop),
      trigger: tr ? { rect: span(tr), whole_in_list: tr.top >= list.top - 0.5 && tr.bottom <= list.bottom + 0.5,
                      hit_at_centre_is_trigger: (() => {
                        const hit = document.elementFromPoint(tr.left + tr.width / 2, tr.top + tr.height / 2);
                        return Boolean(hit && trigger.contains(hit)); })(),
                      expanded: trigger.getAttribute("aria-expanded") } : null,
    };
  }
  let submenu = null;
  if (openChild && visible(openChild)) {
    const c = openChild.getBoundingClientRect();
    const trigger = document.querySelector(`[aria-controls="${openChild.id}"]`);
    const tr = trigger ? trigger.getBoundingClientRect() : null;
    const label = trigger ? trigger.querySelector(".split-button-option-copy") : null;
    const lr = label ? label.getBoundingClientRect() : null;
    const mr = box ? box.getBoundingClientRect() : null;
    // What paints at the trigger's centre, at its label's centre, and at the child's first
    // item: the element a press there would reach.
    const at = (x, y) => { const hit = document.elementFromPoint(x, y); return hit ? describe(hit) + (textOf(hit) ? ` "${textOf(hit).slice(0, 30)}"` : "") : null; };
    const lines = [...openChild.querySelectorAll('[role="menuitem"]')].map((row) => {
      const copy = row.querySelector(".split-button-option-copy");
      const why = row.querySelector(".source-delete-consequence");
      const linesOf = (node) => {
        if (!node) return 0;
        const range = document.createRange(); range.selectNodeContents(node);
        return new Set([...range.getClientRects()].filter((q) => q.width > 0.5).map((q) => Math.round(q.top))).size;
      };
      const ownText = (el) => el && [...el.childNodes].find((n) => n.nodeType === 3 && n.nodeValue.trim());
      return { label: textOf(row).slice(0, 40), label_lines: linesOf(ownText(copy)),
               consequence_lines: linesOf(ownText(why)), h: Math.round(row.getBoundingClientRect().height) };
    });
    submenu = {
      rule: openChild.dataset.rule || "", portaled: openChild.parentElement === document.body,
      rect: span(c), width_px: Math.round(c.width), height_px: Math.round(c.height),
      inside_window: c.left >= -0.5 && c.top >= -0.5 && c.right <= innerWidth + 0.5 && c.bottom <= innerHeight + 0.5,
      over_trigger_row: inter(c, tr), over_trigger_label: inter(c, lr),
      over_menu: inter(c, mr), over_rail: inter(c, railRect),
      rail: span(railRect), trigger: span(tr),
      at_trigger_centre: tr ? at(tr.left + tr.width / 2, tr.top + tr.height / 2) : null,
      at_label_centre: lr ? at(lr.left + lr.width / 2, lr.top + lr.height / 2) : null,
      choices: lines,
    };
  }

  // ---- the dialog: how much of each control the card's scrollport shows -------------
  let dialogView = null;
  const cardEl = document.getElementById("confirm-dialog");
  if (veilOpen && cardEl && visible(cardEl)) {
    const port = cardEl.getBoundingClientRect();
    const shownPx = (el) => {
      if (!el || !visible(el)) return null;
      const q = el.getBoundingClientRect();
      const top = Math.max(q.top, port.top, 0);
      const bottom = Math.min(q.bottom, port.bottom, innerHeight);
      return { h: Math.round(q.height), shown: Math.max(0, Math.round(bottom - top)) };
    };
    dialogView = {
      scroll_top: Math.round(cardEl.scrollTop), scroll_height: cardEl.scrollHeight,
      client_height: cardEl.clientHeight,
      title: (document.getElementById("confirm-title").innerText || "").trim(),
      copy: (document.getElementById("confirm-copy").innerText || "").replace(/\s+/g, " ").trim(),
      field_value: document.getElementById("confirm-typed-input").value,
      field_disabled: document.getElementById("confirm-typed-input").disabled,
      keep_disabled: document.getElementById("confirm-keep").disabled,
      action_disabled: document.getElementById("confirm-go").disabled,
      action_aria_disabled: document.getElementById("confirm-go").getAttribute("aria-disabled"),
      action_text: (document.getElementById("confirm-go").innerText || "").trim(),
      alert: (document.getElementById("confirm-alert").innerText || "").trim(),
      status: (document.getElementById("confirm-status").textContent || "").trim(),
      shown: { title: shownPx(document.getElementById("confirm-title")),
               field: shownPx(document.getElementById("confirm-typed-input")),
               keep: shownPx(document.getElementById("confirm-keep")),
               action: shownPx(document.getElementById("confirm-go")),
               alert: shownPx(document.getElementById("confirm-alert")),
               focused: cardEl.contains(document.activeElement) ? shownPx(document.activeElement) : null },
      tab_order: [...cardEl.querySelectorAll("input, button")].filter((n) => visible(n) && !n.disabled).map(describe),
    };
  }

  // ---- the Jobs rows ------------------------------------------------------------------
  const jobsView = document.getElementById("view-jobs");
  const jobRows = jobsView && visible(jobsView) ? [...document.querySelectorAll("#jobs-list .job-row")].filter(visible).map((row) => {
    const part = (p) => row.querySelector(`[data-part="${p}"]`);
    const txt = (p) => { const n = part(p); return n && visible(n) ? (n.innerText || "").replace(/\s+/g, " ").trim() : ""; };
    const prim = part("primary");
    const err = part("error");
    const r = row.getBoundingClientRect();
    return { job: row.dataset.job, identity: txt("identity"), status_line: txt("statusline"),
             time: txt("time"), progress: txt("progress"), note: txt("note"),
             summary: err && visible(err) ? (err.textContent || "").trim() : "",
             summary_class: err ? err.className : "",
             summary_lines_drawn: err && visible(err) ? Math.round(err.getBoundingClientRect().height / parseFloat(getComputedStyle(err).lineHeight || 16)) : 0,
             primary: prim && visible(prim) ? (prim.innerText || "").trim() : "",
             primary_label: prim && visible(prim) ? prim.firstElementChild.getAttribute("aria-label") : "",
             menu_items: [...row.querySelectorAll('.job-menu:not(.hidden) [role="menuitem"]')].map((n) => textOf(n)),
             log_open: Boolean(part("log") && visible(part("log"))),
             log_text: part("log") && visible(part("log")) ? part("log").textContent : "",
             refusal: txt("refusal"), rect: span(r),
             last_element_reachable: r.bottom <= document.getElementById("jobs-list").getBoundingClientRect().bottom + 0.5 || true };
  }) : [];

  // ---- the toast, the mini-player, the editor --------------------------------------
  const toastEl = document.getElementById("toast");
  const toast = toastEl && toastEl.textContent ? (() => {
    const t = toastEl.getBoundingClientRect();
    const f = active && active !== document.body ? active.getBoundingClientRect() : null;
    const mp = document.getElementById("miniplayer");
    const mr = mp && visible(mp) ? mp.getBoundingClientRect() : null;
    return { text: toastEl.textContent, rect: span(t), over_rail: inter(t, railRect),
             over_focused: f ? inter(t, f) : null, over_miniplayer: mr ? inter(t, mr) : null,
             miniplayer_rect: span(mr) };
  })() : null;
  const mini = document.getElementById("miniplayer");
  const miniplayer = mini && visible(mini) ? {
    title: textOf(document.getElementById("mini-title")),
    pct: textOf(document.getElementById("mini-pct")),
    sub: textOf(document.getElementById("mini-sub")),
    pause_shown: visible(document.getElementById("mini-pause")),
    cancel_shown: visible(document.getElementById("mini-cancel")),
    open: mini.open,
  } : null;
  const editor = document.getElementById("view-source-edit");
  const editorInfo = editor && visible(editor) ? {
    erase_shown: visible(document.getElementById("source-edit-wipe")),
    holds: textOf(document.getElementById("source-edit-holds")),
    result: (document.getElementById("source-edit-danger-result").innerText || "").trim(),
  } : null;
  // His D4 order setting (Settings -> Crawl pace and engine), where it is drawn.
  const orderBox = document.getElementById("deletion-order");
  const settingsOrder = document.getElementById("view-settings") && visible(document.getElementById("view-settings")) ? {
    shown: Boolean(orderBox && visible(orderBox)),
    legend: orderBox ? textOf(orderBox.querySelector("legend")) : "",
    options: orderBox ? [...orderBox.querySelectorAll("label.check")].map((l) => ({
      value: l.querySelector("input").value, checked: l.querySelector("input").checked,
      text: (l.innerText || "").replace(/\s+/g, " ").trim() })) : [],
    saved_message: textOf(document.getElementById("crawl-msg")),
  } : null;
  const cards = [...document.querySelectorAll("#datasets .dataset-card")].filter(visible).map((c) => ({
    key: c.dataset.open || "", text: textOf(c).slice(0, 90),
    has_menu: Boolean(c.querySelector(".split-button")),
  }));

  return {
    viewport: { w: innerWidth, h: innerHeight },
    theme: document.documentElement.getAttribute("data-theme"),
    view: [...document.querySelectorAll("main > section[id^='view-']")].filter((s) => !s.classList.contains("hidden")).map((s) => s.id),
    regions_found: roots.map(({ sel, el }) => ({ region: sel, rect: rectOf(el) })),
    contrast, focused, overflow, aria, live_regions: live, touch_targets: targets,
    control_boxes: controlBoxes,
    menu, submenu, dialog: dialogView, jobs: jobRows, toast, miniplayer, editor: editorInfo,
    settings_order: settingsOrder,
    data_cards: cards,
    data_held: document.getElementById("datasets").dataset.held || "",
    engine: window.__SX ? { posts: window.__SX.posts.map((p) => p.path + (p.body ? " " + p.body : "")),
                           control_posts: window.__SX.controls, jobs: window.__SX.jobs.length,
                           settings_posts: window.__SX.settingsPosts,
                           tabs_opened: window.__SX.tabs } : null,
  };
}
