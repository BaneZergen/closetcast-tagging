// Closet page (F1 to F4): the saved pieces, filter chips, search, edit panel and remove dialog.
import { startPage } from "../shell.js";
import { listPieces, deletePiece } from "../api.js";
import { el, replaceChildren, skeleton, setWorking, openModal, formatCount, toast } from "../ui.js";
import { openEditPiece } from "../panels/edit-piece.js";
import { pieceIcon, pieceName, piecePhoto } from "../panels/piece-bits.js";

const main = document.getElementById("main");
await startPage();

// Filter chips, in the order F2 shows them. "check" is the "Needs a check" chip.
const CHIPS = [
  ["all", "All"], ["outerwear", "Outerwear"], ["top", "Tops"], ["bottom", "Bottoms"],
  ["shoes", "Shoes"], ["other", "Other"], ["check", "Needs a check"],
];
const GROUP_ORDER = ["outerwear", "top", "bottom", "shoes", "other", ""];   // the same order the API lists them in

const state = { pieces: [], filter: "all", query: "" };
const ui = {};   // the parts of the page that change after loading

drawPage();
load();
showSavedMessage();

// D7: the add page comes here with ?saved=N after "Save all to closet". Show it once, then drop it from the
// address so a reload or the back button does not show it again.
function showSavedMessage() {
  const saved = Number(new URLSearchParams(location.search).get("saved"));
  if (!Number.isInteger(saved) || saved <= 0) return;
  toast(`${formatCount(saved, "piece")} saved to your closet`);
  history.replaceState(null, "", "closet.html");
}

// ---------- Loading ----------

async function load() {
  replaceChildren(ui.content, el("div", { class: "piece-grid", "aria-hidden": "true" }, skeleton("card", 10)));
  try {
    const { pieces } = await listPieces("saved");
    state.pieces = pieces;
    drawContent();
  } catch (error) {
    showLoadError(error);
  }
}

function showLoadError(error) {
  const retry = error.retry
    ? el("button", { class: "btn btn-xs", type: "button", on: { click: load } }, el("span", { text: "Try again" }))
    : null;
  replaceChildren(ui.content, el("div", { class: "error-box closet-error", role: "alert" }, [
    pieceIcon("alert", 20), el("span", { text: error.message }), retry,
  ]));
}

// ---------- The page frame ----------

function drawPage() {
  ui.title = el("h1", { class: "closet-title", tabindex: "-1" }, ["Your closet.", el("span", { class: "greeting-sub skeleton closet-title-skeleton" })]);
  ui.content = el("div", {});
  replaceChildren(main, [
    el("section", { class: "page-hero page-hero-lg closet-hero" }, [
      el("span", { class: "closet-blob", "aria-hidden": "true" }),
      el("span", { class: "closet-blob", "aria-hidden": "true" }),
      el("span", { class: "closet-blob", "aria-hidden": "true" }),
      el("div", { class: "closet-hero-row" }, [ui.title, addPiecesButton()]),
    ]),
    ui.content,
  ]);
}

function addPiecesButton() {
  return el("a", { class: "btn", href: "add.html" }, [pieceIcon("plus"), el("span", { text: "Add pieces" })]);
}

// "14 pieces, ready to pack." or "Add your first piece."
function drawTitle() {
  const sub = state.pieces.length === 0
    ? "Add your first piece."
    : `${formatCount(state.pieces.length, "piece")}, ready to pack.`;
  replaceChildren(ui.title, ["Your closet.", el("br"), el("span", { class: "greeting-sub", text: sub })]);
}

// ---------- The content: empty state, or chips + search + grid ----------

function drawContent() {
  drawTitle();
  if (state.pieces.length === 0) return drawEmpty();   // F1
  drawToolbar();
  ui.status = el("div", { class: "closet-status", hidden: true });
  ui.grid = el("div", { class: "piece-grid" });
  replaceChildren(ui.content, [ui.tools, ui.status, ui.grid]);
  drawGrid(false);
}

function drawEmpty() {
  replaceChildren(ui.content, el("div", { class: "closet-empty fade-in" }, [
    el("span", { class: "closet-empty-icon", "aria-hidden": "true" }, pieceIcon("hanger", 36)),
    el("h2", { text: "Your closet is empty" }),
    el("p", { text: "Add the pieces you travel with, one photo each." }),
    addPiecesButton(),
  ]));
}

// ---------- Chips and search ----------

function drawToolbar() {
  ui.chips = {};
  const chipGroup = el("div", { class: "chip-group", role: "group", "aria-label": "Filter pieces" }, CHIPS.map(([key, label]) => {
    const chip = el("button", { class: "chip" + (key === "check" ? " chip-needs" : ""), type: "button", "aria-pressed": "false" });
    chip.addEventListener("click", () => { state.filter = key; refreshView(); });
    const parts = { chip, tick: key === "check" ? null : pieceIcon("check", 16), count: null };
    chip.append(...[
      parts.tick,
      key === "check" ? pieceIcon("alert", 16) : null,
      label,
      key === "check" ? (parts.count = el("span", { class: "chip-count" })) : null,
    ].filter(Boolean));
    ui.chips[key] = parts;
    return chip;
  }));

  const input = el("input", { type: "search", "aria-label": "Search your closet", placeholder: "Search your closet", autocomplete: "off" });
  input.addEventListener("input", () => { state.query = input.value; refreshView(); });
  ui.search = input;
  ui.tools = el("div", { class: "closet-tools" }, [
    chipGroup,
    el("label", { class: "search" }, [pieceIcon("search", 20), input]),
  ]);
  refreshChips();
}

// Which chip is on, and the amber count on "Needs a check" (hidden at zero).
function refreshChips() {
  for (const [key, parts] of Object.entries(ui.chips)) {
    const on = state.filter === key;
    parts.chip.setAttribute("aria-pressed", String(on));
    if (parts.tick) parts.tick.toggleAttribute("hidden", !on);   // an <svg> has no .hidden property
  }
  const needs = state.pieces.filter((p) => p.needs_check).length;
  ui.chips.check.count.textContent = needs;
  ui.chips.check.count.hidden = needs === 0;
}

function matchesFilter(piece) {
  const key = state.filter;
  if (key === "all") return true;
  if (key === "check") return piece.needs_check;
  if (key === "other") return piece.group === "other" || piece.group === "";   // pieces with no type yet sit here too
  return piece.group === key;
}

function matchesSearch(piece) {
  const query = state.query.trim().toLowerCase();
  return !query || `${piece.name} ${piece.type}`.toLowerCase().includes(query);
}

function refreshView() {
  refreshChips();
  drawGrid(false);
}

// ---------- The grid ----------

function drawGrid(fade = true) {
  const shown = state.pieces.filter((piece) => matchesFilter(piece) && matchesSearch(piece));
  const cards = shown.map(drawCard);
  if (!shown.length) cards.push(el("p", { class: "closet-empty-search", text: "No pieces match." }));
  replaceChildren(ui.grid, cards);
  ui.grid.classList.toggle("fade-in", fade);
  drawStatus(shown.length);
}

// "Showing 4 of 14 pieces" with "Clear filter", only while a filter or search is on.
function drawStatus(shownCount) {
  const filtered = state.filter !== "all" || state.query.trim() !== "";
  ui.status.hidden = !filtered;
  if (!filtered) return;
  const clear = el("button", { class: "link link-strong", type: "button", text: "Clear filter", on: { click: clearFilter } });
  replaceChildren(ui.status, [
    el("span", { role: "status", text: `Showing ${shownCount} of ${formatCount(state.pieces.length, "piece")}` }),
    clear,
  ]);
}

function clearFilter() {
  state.filter = "all";
  state.query = "";
  ui.search.value = "";
  refreshView();
}

// ---------- One card ----------

// The lines under the name: warmth and waterproof, or the note for an accessory or an unreadable photo.
function cardLines(piece) {
  if (piece.readable === false && piece.needs_check) {
    return el("p", { class: "piece-note", text: "We couldn't read this photo. Add its tags yourself." });
  }
  if (piece.group === "other") {
    return el("p", { class: "piece-tag" }, el("span", { class: "badge badge-unused", text: "Not used for packing yet" }));
  }
  const waterproofWords = { yes: "Waterproof", no: "Not waterproof", unsure: "Waterproof: not sure" }[piece.waterproof];
  return [
    ["light", "medium", "heavy"].includes(piece.warmth) ? el("p", { class: "piece-meta", text: `${piece.warmth[0].toUpperCase()}${piece.warmth.slice(1)} warmth` }) : null,
    waterproofWords ? el("p", { class: "piece-meta" + (piece.waterproof === "unsure" ? " is-alert" : ""), text: waterproofWords }) : null,
  ];
}

function drawCard(piece) {
  const name = pieceName(piece);
  const open = el("button", { class: "piece-open", type: "button", "aria-label": `Edit ${name}` }, [
    el("div", { class: "piece-media" }, piecePhoto(piece, "piece-photo")),
    // An unreadable photo with no name shows only the note, as in the mock-up.
    piece.readable === false && !piece.name ? null : el("p", { class: "piece-name", text: name }),
    cardLines(piece),
  ]);
  open.addEventListener("click", () => openEditPiece(piece, { onSaved: (updated) => pieceSaved(updated), onMissing: load }));
  const remove = el("button", {
    class: "piece-remove icon-btn icon-btn-sm", type: "button",
    "aria-label": `Remove ${name} from your closet`, "data-tip": "Remove from your closet",
    on: { click: () => confirmRemove(piece) },
  }, pieceIcon("trash"));
  return el("article", { class: "piece-card piece-card-closet", dataset: { id: piece.id } }, [open, remove]);
}

// ---------- Edit ----------

// The panel saved: swap the piece in, keep the API's group order, redraw, and ring the card for a moment.
function pieceSaved(updated) {
  const index = state.pieces.findIndex((p) => p.id === updated.id);
  if (index < 0) return;
  state.pieces[index] = updated;
  // Array.sort is stable, so inside a group the order the API gave is kept.
  state.pieces.sort((a, b) => GROUP_ORDER.indexOf(a.group) - GROUP_ORDER.indexOf(b.group));
  refreshView();
  const card = ui.grid.querySelector(`[data-id="${updated.id}"]`);
  if (card) {
    card.classList.add("is-flash");
    setTimeout(() => card.classList.remove("is-flash"), 1200);
  }
}

// ---------- Remove (F4) ----------

function confirmRemove(piece) {
  const name = pieceName(piece);
  const message = el("div", { class: "error-box", role: "alert", hidden: true });
  const cancel = el("button", { class: "btn btn-secondary", type: "button" }, el("span", { text: "Cancel" }));
  const remove = el("button", { class: "btn btn-danger", type: "button" }, el("span", { text: "Remove" }));
  const modal = openModal({
    title: `Remove ${name} from your closet?`,
    text: "It won't be packed for future trips.",
    body: message,
    actions: [cancel, remove],
    alert: true,
    initialFocus: ".btn-secondary",
  });
  cancel.addEventListener("click", () => modal.close());
  remove.addEventListener("click", async () => {
    setWorking(remove, true);
    try {
      await deletePiece(piece.id);
    } catch (error) {
      setWorking(remove, false);
      if (error.status === 404) {   // already deleted elsewhere: drop the stale card
        modal.close();
        pieceRemoved(piece.id);
        return;
      }
      replaceChildren(message, [pieceIcon("alert", 20), el("span", { text: error.message })]);
      message.hidden = false;   // pressing Remove again is the retry
      return;
    }
    modal.close();
    pieceRemoved(piece.id);
  });
}

function pieceRemoved(id) {
  state.pieces = state.pieces.filter((p) => p.id !== id);
  drawTitle();
  if (state.pieces.length === 0) { drawEmpty(); return ui.title.focus(); }
  const card = ui.grid.querySelector(`[data-id="${id}"]`);
  if (card) card.classList.add("is-removing");
  setTimeout(() => { refreshView(); ui.search.focus(); }, 150);   // let the card fade, close the gap, keep keyboard focus on the page
}
