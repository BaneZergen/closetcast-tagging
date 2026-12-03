// ui.js: small helpers every page shares. No string is ever parsed as HTML here.
//
//   el(tag, props, children)            build an element (textContent and attributes only)
//   icon(name)                          an inline SVG from the fixed ICONS table
//   toast(message, {undo, duration, error})   one bottom message at a time
//   openPanel({...}) / openModal({...})       side panel or pop-up with backdrop
//   setWorking(button, on), isWorking(button)
//   showFieldErrors(form, fields), clearFieldErrors(form), showFormError(box, message)
//   formatDateRange, formatDay, formatTemp, formatRain, formatCount, greetingWord
//   skeleton(kind, count)
//   isSupportedPhoto(file), shrinkPhoto(file)
//   setUpPasswordToggles(root)

const SVG_NS = "http://www.w3.org/2000/svg";

// ---------- Building DOM ----------

// el("button", {class: "btn", type: "button", on: {click: fn}}, ["Save"])
// props: class, text, dataset, on (event handlers), style (object); anything else is an attribute.
// true sets an empty attribute, false/null/undefined leaves it out. Strings in children become text nodes.
export function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  applyProps(node, props);
  append(node, children);
  return node;
}

function applyProps(node, props) {
  for (const [key, value] of Object.entries(props || {})) {
    if (value === false || value === null || value === undefined) continue;
    if (key === "class") node.setAttribute("class", value);
    else if (key === "text") node.textContent = String(value);
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key === "style") Object.assign(node.style, value);
    else if (key === "on") for (const [type, fn] of Object.entries(value)) node.addEventListener(type, fn);
    else node.setAttribute(key, value === true ? "" : String(value));
  }
}

export function append(node, children) {
  for (const child of [].concat(children ?? [])) {
    if (child === null || child === undefined || child === false) continue;
    if (Array.isArray(child)) append(node, child);
    else if (child instanceof Node) node.appendChild(child);
    else node.appendChild(document.createTextNode(String(child)));
  }
  return node;
}

// Remove every child, then add new ones.
export function replaceChildren(node, children) {
  node.replaceChildren();
  return append(node, children);
}

// Icon paths copied from the mock-ups. Add new ones here; they are fixed strings, never API data.
export const ICONS = {
  logo: { box: 48, width: 3, paths: ["M20 8.5a4 4 0 1 1 4 4V15L8.5 29.5C6 31.8 7.6 36 11 36H37c3.4 0 5-4.2 2.5-6.5L24 15"] },
  hanger: { paths: ["M10 4.25a2 2 0 1 1 2 2V7.5L4.25 14.75C3 15.9 3.8 18 5.5 18H18.5c1.7 0 2.5-2.1 1.25-3.25L12 7.5"] },
  plus: { paths: ["M12 5v14M5 12h14"] },
  profile: { paths: ["M4 21a8 8 0 0 1 16 0"], circles: [[12, 8, 4]] },
  signout: { paths: ["M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10"] },
  eye: { paths: ["M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6S2 12 2 12z"], circles: [[12, 12, 3]] },
  eyeOff: { paths: ["M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6S2 12 2 12z", "M4 4l16 16"], circles: [[12, 12, 3]] },
  alert: { paths: ["M12 7v6M12 16.5v.5"], circles: [[12, 12, 9]] },
  check: { paths: ["M5 12.5l4.5 4.5L19 7.5"] },
  close: { paths: ["M6 6l12 12M18 6L6 18"] },
};

export function icon(name, { size } = {}) {
  const spec = ICONS[name];
  const box = spec.box || 24;
  const svg = document.createElementNS(SVG_NS, "svg");
  const attrs = {
    viewBox: `0 0 ${box} ${box}`, fill: "none", stroke: "currentColor",
    "stroke-width": spec.width || 1.6, "stroke-linecap": "round", "stroke-linejoin": "round",
    "aria-hidden": "true", focusable: "false",
  };
  // Default 20px so an icon never falls back to the browser's 300px; a CSS width/height still wins.
  Object.assign(attrs, { width: size || 20, height: size || 20 });
  for (const [k, v] of Object.entries(attrs)) svg.setAttribute(k, v);
  // Two-tone icons: a brand-colour shape drawn first, under the navy line.
  if (spec.tint) {
    const { color, paths = [], circles = [] } = spec.tint;
    for (const d of paths) {
      const path = document.createElementNS(SVG_NS, "path");
      path.setAttribute("d", d); path.style.fill = color; path.style.stroke = "none";  // style, so CSS variables work
      svg.appendChild(path);
    }
    for (const [cx, cy, r] of circles) {
      const circle = document.createElementNS(SVG_NS, "circle");
      circle.setAttribute("cx", cx); circle.setAttribute("cy", cy); circle.setAttribute("r", r);
      circle.style.fill = color; circle.style.stroke = "none";
      svg.appendChild(circle);
    }
  }
  for (const d of spec.paths || []) {
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", d);
    svg.appendChild(path);
  }
  for (const [cx, cy, r] of spec.circles || []) {
    const circle = document.createElementNS(SVG_NS, "circle");
    circle.setAttribute("cx", cx); circle.setAttribute("cy", cy); circle.setAttribute("r", r);
    svg.appendChild(circle);
  }
  return svg;
}

// ---------- Toast ----------

let currentToast = null;

// toast("Removed from your list", {undo: () => ..., duration}) -> {close}
// Stays 4 s, or 6 s with Undo; the timer waits while the pointer is over it. One at a time.
export function toast(message, { undo = null, undoLabel = "Undo", duration, error = false } = {}) {
  if (currentToast) currentToast.close(true);
  const time = duration ?? (undo ? 6000 : 4000);
  const box = el("div", {
    class: "toast" + (undo ? " toast-undo" : "") + (error ? " toast-error" : ""),
    role: error ? "alert" : "status",
  });
  const text = el("span", { text: message });
  append(box, undo ? [] : icon(error ? "alert" : "check"));
  append(box, text);

  let timer = null;
  let closed = false;
  const close = (instant = false) => {
    if (closed) return;
    closed = true;
    clearTimeout(timer);
    if (currentToast === handle) currentToast = null;
    if (instant) { box.remove(); return; }
    box.classList.add("is-leaving");
    setTimeout(() => box.remove(), 150);
  };
  const start = () => { clearTimeout(timer); timer = setTimeout(() => close(), time); };

  if (undo) {
    append(box, el("button", {
      class: "toast-action", type: "button", text: undoLabel,
      on: { click: () => { close(); undo(); } },
    }));
  }
  box.addEventListener("mouseenter", () => clearTimeout(timer));
  box.addEventListener("mouseleave", start);
  box.addEventListener("focusin", () => clearTimeout(timer));
  box.addEventListener("focusout", start);

  const handle = { close: (instant = false) => close(instant), element: box };
  currentToast = handle;
  document.body.appendChild(box);
  start();
  return handle;
}

// ---------- Panels and pop-ups ----------

const openLayers = [];   // the overlay on top handles Escape and Tab

function focusables(root) {
  return [...root.querySelectorAll(
    'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
  )].filter((node) => node.getClientRects().length > 0);   // skip hidden ones
}

// Shared by openPanel and openModal: backdrop, Escape, focus in and back, page lock.
function openLayer(box, { onClose, beforeClose, closeOnScrim = true, initialFocus } = {}) {
  const returnTo = document.activeElement;
  const scrim = el("div", { class: "scrim", "aria-hidden": "true" });
  let closed = false;

  const layer = {
    element: box,
    close(reason = "close") {
      if (closed) return;
      // beforeClose can keep the layer open (e.g. unsaved edits). "force" always closes.
      if (beforeClose && reason !== "force" && beforeClose(reason) === false) return;
      closed = true;
      openLayers.splice(openLayers.indexOf(layer), 1);
      document.removeEventListener("keydown", onKey, true);
      box.classList.add("is-leaving");
      scrim.classList.add("is-leaving");
      setTimeout(() => { box.remove(); scrim.remove(); }, 200);
      if (!openLayers.length) document.body.classList.remove("is-locked");
      if (returnTo && document.contains(returnTo)) returnTo.focus();
      if (onClose) onClose(reason);
    },
  };

  function onKey(event) {
    if (openLayers[openLayers.length - 1] !== layer) return;
    if (event.key === "Escape") { event.preventDefault(); layer.close("escape"); }
    if (event.key === "Tab") {   // keep Tab inside the overlay
      const items = focusables(box);
      if (!items.length) { event.preventDefault(); return; }
      const first = items[0], last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
  }

  if (closeOnScrim) scrim.addEventListener("click", () => layer.close("scrim"));
  document.addEventListener("keydown", onKey, true);
  document.body.classList.add("is-locked");
  document.body.append(scrim, box);
  openLayers.push(layer);

  const target = (initialFocus && box.querySelector(initialFocus)) || focusables(box)[0] || box;
  if (target === box) box.setAttribute("tabindex", "-1");
  target.focus();
  return layer;
}

let layerCount = 0;
const nextId = (prefix) => `${prefix}-${++layerCount}`;

// Side panel (E1, J1, I14, I15). Returns {element, body, foot, close}.
//   title: string; body, foot: nodes; variant: "cream" | "narrow" | "";
//   headExtra: nodes placed under the title; onClose(reason).
export function openPanel({ title, body = [], foot = null, variant = "", headExtra = null, onClose, beforeClose, initialFocus } = {}) {
  const titleId = nextId("panel-title");
  const bodyEl = el("div", { class: "panel-body" }, body);
  const footEl = foot ? el("div", { class: "panel-foot" }, foot) : null;
  const closeBtn = el("button", { class: "icon-btn icon-btn-field", type: "button", "aria-label": "Close" }, icon("close"));
  const box = el("aside", {
    class: "panel" + (variant ? " panel-" + variant : ""),
    role: "dialog", "aria-modal": "true", "aria-labelledby": titleId,
  }, [
    el("div", { class: "panel-head" }, [
      el("div", {}, [el("h2", { class: "panel-title", id: titleId, text: title }), headExtra]),
      closeBtn,
    ]),
    bodyEl,
    footEl,
  ]);
  const layer = openLayer(box, { onClose, beforeClose, initialFocus });
  closeBtn.addEventListener("click", () => layer.close("button"));
  return { element: box, body: bodyEl, foot: footEl, close: layer.close };
}

// Pop-up or confirm dialog (B1, I13, I17). Returns {element, body, close}.
//   title, text: strings; body, actions: nodes; wide: true for .modal-wide;
//   alert: true for a confirm (role alertdialog, the backdrop does not close it); showClose: adds the X.
export function openModal({ title, text = null, body = [], actions = [], wide = false, alert = false, showClose = false, onClose, initialFocus } = {}) {
  const titleId = nextId("modal-title");
  const head = showClose
    ? el("div", { class: "modal-head" }, [el("h2", { class: "modal-title", id: titleId, text: title })])
    : el("h2", { class: "modal-title", id: titleId, text: title });
  const box = el("div", {
    class: "modal" + (wide ? " modal-wide" : ""),
    role: alert ? "alertdialog" : "dialog", "aria-modal": "true", "aria-labelledby": titleId,
  }, [
    head,
    text ? el("p", { class: "modal-text", text }) : null,
    body,
    actions.length ? el("div", { class: "modal-actions" }, actions) : null,
  ]);
  const layer = openLayer(box, { onClose, closeOnScrim: !alert, initialFocus });
  if (showClose) {
    const closeBtn = el("button", { class: "icon-btn icon-btn-field", type: "button", "aria-label": "Close",
      on: { click: () => layer.close("button") } }, icon("close"));
    head.appendChild(closeBtn);
  }
  return { element: box, body: box, close: layer.close };
}

// ---------- Buttons ----------

// Working state: same width, spinner instead of the label (label must sit in a <span>), clicks ignored.
export function setWorking(button, on) {
  button.classList.toggle("is-working", Boolean(on));
  if (on) { button.setAttribute("aria-busy", "true"); button.setAttribute("aria-disabled", "true"); }
  else { button.removeAttribute("aria-busy"); button.removeAttribute("aria-disabled"); }
}
// CSS stops mouse clicks on a working button, but Enter and Space still fire "click"; drop those here, once for every page.
document.addEventListener("click", (event) => {
  if (event.target instanceof Element && event.target.closest(".is-working")) {
    event.preventDefault();
    event.stopImmediatePropagation();
  }
}, true);
export const isWorking = (button) => button.classList.contains("is-working");

// ---------- Form errors ----------

// Show {field_name: message} from an ApiError under the input with that name attribute.
// Returns the messages whose field has no input, so the caller can show them elsewhere.
export function showFieldErrors(form, fields = {}) {
  clearFieldErrors(form);
  const leftOver = [];
  let first = null;
  for (const [name, message] of Object.entries(fields || {})) {
    const input = form.querySelector(`[name="${CSS.escape(name)}"]`);
    if (!input) { leftOver.push(message); continue; }
    const errorId = (input.id || name) + "-err";
    input.setAttribute("aria-invalid", "true");
    input.setAttribute("aria-describedby", errorId);
    // The message goes after the .field-wrap if the input sits in one (the eye button shares it).
    const anchor = input.closest(".field-wrap") || input;
    anchor.after(el("p", { class: "field-error", id: errorId }, [icon("alert"), message]));
    first = first || input;
  }
  if (first) first.focus();
  return leftOver;
}

export function clearFieldErrors(form) {
  form.querySelectorAll(".field-error").forEach((node) => node.remove());
  form.querySelectorAll('[aria-invalid="true"]').forEach((input) => {
    input.removeAttribute("aria-invalid");
    input.removeAttribute("aria-describedby");
  });
}

// One error line for the whole form (A4). Pass "" or null to hide it.
export function showFormError(box, message) {
  replaceChildren(box, message ? [icon("alert"), el("span", { text: message })] : []);
  box.hidden = !message;
}

// ---------- Formatters ----------

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

// "2026-12-09" -> local Date. new Date("2026-12-09") would read it as UTC and can land on Dec 8.
export function parseDate(iso) {
  const [y, m, d] = String(iso).split("-").map(Number);
  return new Date(y, m - 1, d);
}

// "Dec 9 to 11", "Dec 30 to Jan 2", "Dec 9" for a one-day trip.
export function formatDateRange(start, end) {
  const a = parseDate(start), b = parseDate(end);
  const first = `${MONTHS[a.getMonth()]} ${a.getDate()}`;
  if (start === end) return first;
  const sameMonth = a.getMonth() === b.getMonth() && a.getFullYear() === b.getFullYear();
  return `${first} to ${sameMonth ? b.getDate() : MONTHS[b.getMonth()] + " " + b.getDate()}`;
}

// "Wed Dec 9"
export function formatDay(iso) {
  const d = parseDate(iso);
  return `${WEEKDAYS[d.getDay()]} ${MONTHS[d.getMonth()]} ${d.getDate()}`;
}

// 49 -> "49°", typical -> "~49°", null -> "–"
export function formatTemp(value, { typical = false } = {}) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "–";
  return `${typical ? "~" : ""}${Math.round(Number(value))}°`;
}

// 0.42 -> "0.42 in rain"; null -> "" (typical weather has no amount)
export function formatRain(inches) {
  if (inches === null || inches === undefined) return "";
  return `${Number(inches).toFixed(2)} in rain`;
}

// formatCount(1, "piece") -> "1 piece"; formatCount(2, "piece") -> "2 pieces"
export function formatCount(n, word, plural = word + "s") {
  return `${n} ${n === 1 ? word : plural}`;
}

// "Good evening" from the viewer's clock. Only "evening" appears in the mock-ups.
export function greetingWord(now = new Date()) {
  const hour = now.getHours();
  if (hour < 5 || hour >= 18) return "Good evening";
  if (hour < 12) return "Good morning";
  return "Good afternoon";
}

// ---------- Loading placeholders ----------

// skeleton("card", 5) -> array of nodes. Kinds: "card" (piece card), "tile" (home tile), "line".
export function skeleton(kind = "card", count = 1) {
  const make = {
    card: () => el("div", { class: "skeleton-card", "aria-hidden": "true" }, [
      el("div", { class: "skeleton-photo" }),
      el("div", { class: "skeleton-line skeleton-line-title" }),
      el("div", { class: "skeleton-line", style: { width: "50%" } }),
    ]),
    tile: () => el("div", { class: "skeleton-tile", "aria-hidden": "true" }),
    line: () => el("div", { class: "skeleton skeleton-line", "aria-hidden": "true" }),
  }[kind];
  return Array.from({ length: count }, make);
}

// ---------- Photos ----------

const PHOTO_EXTENSIONS = ["jpg", "jpeg", "png", "webp", "heic", "heif"];
const SHRINKABLE = ["jpg", "jpeg", "png", "webp"];
const LONG_SIDE = 1568;            // what the tagger uses; bigger only costs upload time
const MAX_BYTES = 4000000;         // the server's upload limit

const extensionOf = (file) => (String(file.name || "").split(".").pop() || "").toLowerCase();

// Checked before upload (spec section 5). The server checks again.
export const isSupportedPhoto = (file) => PHOTO_EXTENSIONS.includes(extensionOf(file));

// Shrink a JPEG, PNG or WebP to 1568 px on its long side, as a JPEG. HEIC goes up untouched
// (most browsers cannot decode it). If the browser cannot read the file, the original is sent.
export async function shrinkPhoto(file) {
  if (!SHRINKABLE.includes(extensionOf(file))) return file;
  let bitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });   // respects phone rotation
  } catch {
    return file;
  }
  const scale = Math.min(1, LONG_SIDE / Math.max(bitmap.width, bitmap.height));
  if (scale === 1 && file.size <= MAX_BYTES) { bitmap.close(); return file; }

  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#FFFFFF";   // JPEG has no transparency: see-through PNG areas become white, not black
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();

  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
  if (!blob) return file;
  const name = String(file.name || "photo").replace(/\.[^.]+$/, "") + ".jpg";
  return new File([blob], name, { type: "image/jpeg" });
}

// ---------- Show password ----------

// Wires every <button data-show-password="inputId"> under root: toggles the input between hidden and shown.
export function setUpPasswordToggles(root = document) {
  root.querySelectorAll("[data-show-password]").forEach((button) => {
    const input = document.getElementById(button.dataset.showPassword);
    const draw = () => {
      const shown = input.type === "text";
      button.setAttribute("aria-pressed", String(shown));
      button.setAttribute("aria-label", shown ? "Hide password" : "Show password");
      button.replaceChildren(icon(shown ? "eyeOff" : "eye"));
    };
    button.addEventListener("click", () => {
      input.type = input.type === "password" ? "text" : "password";
      draw();
    });
    draw();
  });
}
