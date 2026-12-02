// trip-bits.js: small pieces the trip panels share (I14, I15, I20, I22).
//
//   pickRow(piece, {status, selected, single, hint, onPick})   one row of a picker list
//   pieceMeta(piece)              "Light warmth, waterproof"
//   coldHint(piece, trip)         "Might be cold: lows near 41°F", or null
//   uploadBlock(trip, text)       the "Upload a new piece" link with its line under it
//   showFailure(error, retry)     the API's message as a toast, with "Try again" when retry is true
//   loadCloset()                  the saved pieces, asked once per panel
//
// Every name and type from the API goes in with textContent (el's text) or as an attribute.

import { listPieces } from "../api.js";
import { el, toast } from "../ui.js";
import { pieceIcon, pieceName, piecePhoto } from "./piece-bits.js";

const WARMTH_WORDS = { light: "Light", medium: "Medium", heavy: "Heavy" };

// The line under a name in the pickers: "Heavy warmth", "Light warmth, waterproof" (I15).
// "n/a" and "" warmth say nothing about warmth.
export function pieceMeta(piece) {
  const warmth = WARMTH_WORDS[piece.warmth];
  const waterproof = piece.waterproof === "yes";
  if (warmth) return `${warmth} warmth${waterproof ? ", waterproof" : ""}`;
  return waterproof ? "Waterproof" : "";
}

// "Might be cold" (I15, I22). The rule is ours, taken from P1: light bottoms, dresses and skirts
// when the trip's coldest night is under 50°F. lowest_low_f comes from the trip.
const COLD_HINT_BELOW_F = 50;
export function coldHint(piece, trip) {
  const low = trip.lowest_low_f;
  if (low === null || low === undefined || low >= COLD_HINT_BELOW_F) return null;
  const legs = piece.group === "bottom" || piece.type === "dress" || piece.type === "skirt";
  if (piece.warmth !== "light" || !legs) return null;
  return el("span", { class: "pick-hint" }, [pieceIcon("alert", 14), `Might be cold: lows near ${Math.round(low)}°F`]);
}

// One row. status: "" (can be picked), or the text of a row that cannot be picked
// ("On your list", "Swapping out"). single: a radio row (I20, I22); otherwise a toggle (I15).
export function pickRow(piece, { trip, status = "", selected = false, single = false, onPick }) {
  const name = pieceName(piece);
  const meta = pieceMeta(piece);
  const text = el("span", { class: "pick-text" }, [
    el("span", { class: "pick-name" }, [
      el("span", { class: "pick-name-text", text: name }),
      piece.needs_check ? el("span", { class: "badge badge-check pick-badge" }, [pieceIcon("alert", 14), "Needs a check"]) : null,
    ]),
    meta ? el("span", { class: "pick-meta", text: meta }) : null,
    coldHint(piece, trip),
  ]);
  const main = el("span", { class: "pick-main" }, [piecePhoto(piece, "packing-photo"), text]);

  if (status) {
    return el("li", {}, el("div", { class: "pick-row is-dim" }, [main, el("span", { class: "pick-status", text: status })]));
  }
  const mark = el("span", { class: "pick-mark" + (single ? " is-radio" : ""), "aria-hidden": "true" },
    single ? el("span", { class: "pick-dot" }) : pieceIcon("check", 16));
  const state = single ? { role: "radio", "aria-checked": String(selected) } : { "aria-pressed": String(selected) };
  const button = el("button", { class: "pick-row", type: "button", ...state, dataset: { pieceId: piece.id },
    on: { click: () => onPick(piece, button) } }, [main, mark]);
  return el("li", {}, button);
}

// "Upload a new piece": Add pieces, with the way back to this trip in the address.
// The new piece is not added to the trip on its own (backend_api.md section 4).
export function uploadBlock(trip, line) {
  const back = `trip.html?id=${trip.id}`;
  return el("div", { class: "trip-upload" }, [
    el("a", { class: "link link-strong", href: `add.html?return=${encodeURIComponent(back)}`, text: "Upload a new piece" }),
    el("p", { class: "trip-upload-line", text: line }),
  ]);
}

// A failed call: the API's own message, and "Try again" when it says a retry may work.
export function showFailure(error, retry) {
  toast(error.message, { error: true, undo: error.retry && retry ? retry : null, undoLabel: "Try again" });
}

// The closet, for the pickers. Each panel asks fresh, so a piece added in another tab shows up.
export async function loadCloset() {
  const { pieces } = await listPieces("saved");
  return pieces;
}

// The failure box inside a panel body while the closet could not be loaded.
export function loadError(error, onRetry) {
  return el("div", { class: "error-box", role: "alert" }, [
    pieceIcon("alert", 20),
    el("span", { text: error.message }),
    error.retry ? el("button", { class: "btn btn-xs trip-retry", type: "button", on: { click: onRetry } }, el("span", { text: "Try again" })) : null,
  ]);
}
