// trip-actions.js: what the buttons on the trip page do (I12 to I23, and M3 on a phone).
//
// wireActions(ctx) fills ctx.actions, the handlers trip.js calls by data-action name:
//   tick, details, swap, remove, add-piece, i-have-one, fix-tag, delete-trip, forecast-keep, forecast-remove
//
// Every action redraws the page from the trip the API sends back, shows the API's message when it
// fails, and ignores a second press while its request is out.

import { updateTripItem, updatePiece, deleteTrip, answerForecastChange, listPieces } from "../api.js";
import { el, toast, openModal, setWorking, isWorking } from "../ui.js";
import { pieceIcon, pieceName } from "../panels/piece-bits.js";
import { openPieceDetails } from "../panels/piece-details.js";
import { openAddFromCloset } from "../panels/add-from-closet.js";
import { openSwap, undoSwap, openIHaveOne } from "../panels/swap.js";
import { showFailure } from "../panels/trip-bits.js";
import { openEditPiece } from "../panels/edit-piece.js";

let ctx;   // {main, actions, getTrip, setTrip, reload, tripId, startRequest, isLatest} from trip.js

export function wireActions(context) {
  ctx = context;
  Object.assign(ctx.actions, {
    tick, details, swap, remove,
    "add-piece": addPiece,
    "i-have-one": iHaveOne,
    "fix-tag": fixTag,
    "delete-trip": toggleTripMenu,
    "forecast-keep": ({ button }) => answerForecast(button, "keep"),
    "forecast-remove": ({ button }) => answerForecast(button, "remove"),
  });
  // The row's name area is a div with role="button"; Enter and Space open it like a click.
  ctx.main.addEventListener("keydown", (event) => {
    const target = event.target;
    if ((event.key === "Enter" || event.key === " ") && target.matches?.('[role="button"][data-action]')) {
      event.preventDefault();
      target.click();
    }
  });
}

// ---------- Helpers ----------

// One request per key at a time ("tick:<id>", "remove:<id>"...): a double click sends it once.
const pending = new Set();
async function once(key, work) {
  if (pending.has(key)) return;
  pending.add(key);
  try { await work(); } finally { pending.delete(key); }
}

// Draw a trip that came back from the API, unless a newer request has been sent since.
function show(trip, stamp) {
  if (stamp === undefined || ctx.isLatest(stamp)) ctx.setTrip(trip);
}

// An answer from a panel is the newest thing we know; it also outdates any answer still on its way.
function showNow(trip) {
  ctx.startRequest();
  ctx.setTrip(trip);
}

const itemOf = (pieceId) => ctx.getTrip().items.find((item) => item.piece_id === pieceId);
const rowOf = (pieceId) => ctx.main.querySelector(`.packing-row[data-piece-id="${CSS.escape(pieceId)}"]`);
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Added, swapped or restored rows get the lavender ring for 1.2 s (motion note), and come into view.
function flash(pieceIds) {
  const rows = pieceIds.map(rowOf).filter(Boolean);
  rows.forEach((row) => row.classList.add("is-flash"));
  rows[0]?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  setTimeout(() => rows.forEach((row) => row.classList.remove("is-flash")), 1200);
}

// ---------- Tick (I23) ----------

function tick({ pieceId, button }) {
  return once("tick:" + pieceId, async () => {
    const packed = button.getAttribute("aria-pressed") !== "true";
    // Show the tick at once; the answer then redraws the row and the "N of M packed" line.
    button.setAttribute("aria-pressed", String(packed));
    button.closest(".packing-row")?.classList.toggle("is-packed", packed);
    const stamp = ctx.startRequest();
    try {
      const { trip } = await updateTripItem(ctx.tripId, pieceId, { packed });
      show(trip, stamp);
    } catch (error) {
      showFailure(error, () => tick({ pieceId, button: rowOf(pieceId)?.querySelector(".tick") || button }));
      ctx.reload().catch(() => {});   // put the row back as the server has it
    }
  });
}

// ---------- Details (I14) ----------

function details({ pieceId }) {
  openPieceDetails({
    trip: ctx.getTrip(),
    pieceId,
    saveTag,
    onSwap: (item) => swap({ pieceId: item.piece_id }),
    onRemove: (item) => remove({ pieceId: item.piece_id }),
  });
}

// The I14 recipe: save the tag with checked: true (the user set it), then re-read the trip.
async function saveTag(pieceId, field, value) {
  await updatePiece(pieceId, { [field]: value, checked: true });
  return ctx.reload();
}

// ---------- Remove (I17, I18) ----------

function remove({ pieceId }) {
  const item = itemOf(pieceId);
  if (!item) return;
  if (!item.remove_warning) { once("remove:" + pieceId, () => removeItem(item)); return; }
  // A weather piece asks first, with the API's own warning (I17).
  const cancel = el("button", { class: "btn btn-secondary", type: "button" }, el("span", { text: "Cancel" }));
  const confirm = el("button", { class: "btn btn-danger", type: "button" }, el("span", { text: "Remove anyway" }));
  const modal = openModal({ title: `Remove your ${pieceName(item)}?`, text: item.remove_warning, alert: true, actions: [cancel, confirm], initialFocus: ".btn-secondary" });
  cancel.addEventListener("click", () => modal.close());
  confirm.addEventListener("click", () => {
    if (isWorking(confirm)) return;
    setWorking(confirm, true);
    once("remove:" + pieceId, async () => {
      const done = await removeItem(item);
      if (done) modal.close(); else setWorking(confirm, false);
    });
  });
}

// The row fades, the list closes the gap on redraw, and the toast offers Undo (6 s).
async function removeItem(item) {
  const row = rowOf(item.piece_id);
  row?.classList.add("is-leaving");
  const stamp = ctx.startRequest();
  try {
    const [{ trip }] = await Promise.all([updateTripItem(ctx.tripId, item.piece_id, { removed: true }), wait(150)]);
    show(trip, stamp);
    toast(`Removed ${pieceName(item)} from this trip.`, { undo: () => undoRemove(item) });
    return true;
  } catch (error) {
    row?.classList.remove("is-leaving");
    showFailure(error, () => remove({ pieceId: item.piece_id }));
    return false;
  }
}

function undoRemove(item) {
  return once("undo:" + item.piece_id, async () => {
    try {
      const { trip } = await updateTripItem(ctx.tripId, item.piece_id, { removed: false });
      showNow(trip);
      flash([item.piece_id]);
    } catch (error) {
      showFailure(error, () => undoRemove(item));
    }
  });
}

// ---------- Swap (I22) ----------

function swap({ pieceId }) {
  const item = itemOf(pieceId);
  if (!item) return;
  openSwap({
    trip: ctx.getTrip(),
    item,
    onSwapped: (trip, out, piece) => {
      showNow(trip);
      flash([piece.id]);
      toast(`Swapped ${pieceName(out)} for ${pieceName(piece)}`, { undo: () => undoSwapping(out, piece) });
    },
  });
}

function undoSwapping(out, piece) {
  return once("undo-swap:" + out.piece_id, async () => {
    try {
      showNow(await undoSwap(ctx.tripId, out.piece_id, piece.id));
      flash([out.piece_id]);
    } catch (error) {
      showFailure(error, () => undoSwapping(out, piece));
      ctx.reload().catch(() => {});   // half an undo may have gone through; show what the server has
    }
  });
}

// ---------- Add from your closet (I15, I16) ----------

function addPiece() {
  const trip = ctx.getTrip();
  openAddFromCloset({
    trip,
    onAdded: (updated, ids) => {
      showNow(updated);
      flash(ids);
      const count = ids.length === 1 ? "1 piece" : `${ids.length} pieces`;
      toast(`Added ${count} to your ${updated.city_name} list`);
    },
  });
}

// ---------- "I have one" (I20, I21) ----------

function iHaveOne({ button }) {
  const kind = button.dataset.alert === "cold" ? "cold" : "rain";
  openIHaveOne({
    trip: ctx.getTrip(),
    kind,
    onDone: (trip, piece) => {
      showNow(trip);
      flash([piece.id]);
      toast(`${pieceName(piece)} marked ${kind === "cold" ? "heavy" : "waterproof"} and added`);
    },
  });
}

// ---------- "Fix its tag" (I3) and "Fix tags" (I10) ----------

// A piece on the list opens the details panel, whose toggles save at once.
// A piece packing skipped has no row (it may lack a type), so it opens the closet's edit panel,
// one piece after another; each Done re-reads the trip.
function fixTag({ button }) {
  const single = button.dataset.pieceId;
  if (single && itemOf(single)) { details({ pieceId: single }); return; }
  const ids = single ? [single] : (button.dataset.pieceIds || "").split(",").filter(Boolean);
  return once("fix-tags", async () => {
    setWorking(button, true);
    try {
      const { pieces } = await listPieces("saved");
      editInTurn(ids.map((id) => pieces.find((piece) => piece.id === id)).filter(Boolean));
    } catch (error) {
      showFailure(error, () => fixTag({ button }));
    } finally {
      setWorking(button, false);
    }
  });
}

function editInTurn(queue) {
  const [piece, ...rest] = queue;
  if (!piece) return;
  const next = () => { ctx.reload().catch((error) => showFailure(error)); editInTurn(rest); };
  openEditPiece(piece, { onSaved: next, onMissing: next });
}

// ---------- Delete trip (I13) ----------

let menu = null;

function toggleTripMenu({ button }) {
  if (menu) { closeTripMenu(); return; }
  const item = el("button", { class: "menu-item trip-menu-danger", type: "button", role: "menuitem" },
    [pieceIcon("trash", 20), el("span", { text: "Delete trip" })]);
  menu = el("div", { class: "menu trip-menu", role: "menu", "aria-label": "Trip options" }, item);
  button.after(menu);
  button.setAttribute("aria-expanded", "true");
  item.focus();
  item.addEventListener("click", () => { closeTripMenu(); confirmDelete(); });
  // Close on a click anywhere else or on Escape. The listeners go once the menu closes.
  setTimeout(() => document.addEventListener("click", outside, true));
  document.addEventListener("keydown", onEscape, true);
}

function outside(event) {
  if (menu && !menu.contains(event.target) && !event.target.closest('[data-action="delete-trip"]')) closeTripMenu();
}

function onEscape(event) {
  if (event.key !== "Escape" || !menu) return;
  event.preventDefault();
  closeTripMenu();
  ctx.main.querySelector('[data-action="delete-trip"]')?.focus();
}

function closeTripMenu() {
  menu?.remove();
  menu = null;
  ctx.main.querySelector('[data-action="delete-trip"]')?.setAttribute("aria-expanded", "false");
  document.removeEventListener("click", outside, true);
  document.removeEventListener("keydown", onEscape, true);
}

function confirmDelete() {
  const trip = ctx.getTrip();
  const cancel = el("button", { class: "btn btn-secondary", type: "button" }, el("span", { text: "Cancel" }));
  const remove = el("button", { class: "btn btn-danger", type: "button" }, el("span", { text: "Delete trip" }));
  const modal = openModal({
    title: `Delete your ${trip.city_name} trip?`,
    text: "This removes the trip and its packing list. Your closet stays as it is.",
    alert: true, actions: [cancel, remove], initialFocus: ".btn-secondary",
  });
  cancel.addEventListener("click", () => modal.close());
  remove.addEventListener("click", async () => {
    if (isWorking(remove)) return;
    setWorking(remove, true);
    try {
      await deleteTrip(ctx.tripId);
      location.assign("/index.html");   // the trip is gone; home lists what is left
    } catch (error) {
      setWorking(remove, false);
      showFailure(error);
    }
  });
}

// ---------- Forecast changed (I19) ----------

function answerForecast(button, action) {
  return once("forecast", async () => {
    const buttons = [...button.parentElement.querySelectorAll("button")];
    setWorking(button, true);
    buttons.forEach((other) => { if (other !== button) other.disabled = true; });
    const stamp = ctx.startRequest();
    try {
      const { trip } = await answerForecastChange(ctx.tripId, action);
      show(trip, stamp);
    } catch (error) {
      setWorking(button, false);
      buttons.forEach((other) => { other.disabled = false; });
      showFailure(error, () => answerForecast(button, action));
    }
  });
}
