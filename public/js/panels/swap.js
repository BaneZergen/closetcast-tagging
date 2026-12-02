// swap.js: the two "pick one piece" panels of the trip page.
//
//   openSwap({trip, item, onSwapped})
//     I22 "Swap Dark jeans". Lists the closet's pieces of the same group. "Use this instead" runs the
//     swap recipe (backend_api.md section 4): remove the old row, then add the new piece.
//     Calls onSwapped(updatedTrip, item, newPiece); the page shows the toast with Undo.
//
//   openIHaveOne({trip, kind, onDone})
//     I20 "Which jacket is waterproof?" (kind "rain") or "Which coat is your warmest?" (kind "cold").
//     Marks the picked jacket, re-reads the trip, and adds the jacket when it is still not on the list.
//     Calls onDone(updatedTrip, piece).

import { updatePiece, getTrip, addTripItems, updateTripItem } from "../api.js";
import { el, openPanel, replaceChildren, setWorking, isWorking, skeleton } from "../ui.js";
import { pieceName } from "./piece-bits.js";
import { pickRow, uploadBlock, showFailure, loadCloset, loadError } from "./trip-bits.js";

// I22's heading over the list: "Your bottoms".
const GROUP_WORDS = { outerwear: "outerwear", top: "tops", bottom: "bottoms", shoes: "shoes", other: "accessories", "": "accessories" };

// The shared frame: a radio list loaded from the closet, an upload link and one main button.
// rows(pieces) returns [{piece, status}] in order; act(piece) does the work and returns what onPicked needs.
function openPickOne({ title, intro, listLabel, uploadLine, buttonText, rows, act, onPicked }) {
  let picked = null;
  const button = el("button", { class: "btn", type: "button", disabled: true }, el("span", { text: buttonText }));
  const panel = openPanel({
    title, variant: "cream", body: skeleton("line", 5),
    foot: [uploadBlock(intro.trip, uploadLine), button],
  });

  function pick(piece, row) {
    picked = piece;
    panel.body.querySelectorAll('.pick-row[role="radio"]').forEach((other) => other.setAttribute("aria-checked", String(other === row)));
    button.disabled = false;
  }

  function draw(pieces) {
    const items = rows(pieces);
    const list = items.length
      ? el("ul", { class: "pick-list", role: "radiogroup", "aria-label": listLabel },
        items.map(({ piece, status }) => pickRow(piece, { trip: intro.trip, status, single: true, onPick: pick })))
      : el("p", { class: "trip-pick-empty", text: intro.empty });
    replaceChildren(panel.body, [intro.top, list]);
  }

  async function load() {
    replaceChildren(panel.body, skeleton("line", 5));
    try {
      draw(await loadCloset());
    } catch (error) {
      replaceChildren(panel.body, loadError(error, load));
    }
  }

  async function submit() {
    if (isWorking(button) || !picked) return;   // a second press while it saves
    setWorking(button, true);
    try {
      const result = await act(picked);
      panel.close();
      onPicked(result, picked);
    } catch (error) {
      setWorking(button, false);
      showFailure(error, submit);
    }
  }

  button.addEventListener("click", submit);
  load();
}

// ---------- I22: swap ----------

export function openSwap({ trip, item, onSwapped }) {
  const name = pieceName(item);
  const onList = new Set(trip.items.map((row) => row.piece_id));
  openPickOne({
    title: `Swap ${name}`,
    intro: {
      trip,
      top: [
        el("p", { class: "trip-pick-intro" }, ["Pick one to use instead of your ", el("b", { text: name }), "."]),
        el("h3", { class: "trip-pick-group", text: `Your ${GROUP_WORDS[item.group] ?? "accessories"}` }),
      ],
      empty: "There's nothing else of this kind in your closet yet.",   // ours: no mock-up shows it
    },
    listLabel: "Pick one",
    uploadLine: "You'll come right back to this trip.",
    buttonText: "Use this instead",
    // The picker lists saved pieces with the same group (backend_api.md section 4).
    // The piece going out comes first, as on I22.
    rows: (pieces) => pieces.filter((piece) => piece.group === item.group)
      .sort((a, b) => (b.id === item.piece_id) - (a.id === item.piece_id))
      .map((piece) => ({
        piece,
        status: piece.id === item.piece_id ? "Swapping out" : onList.has(piece.id) ? "On your list" : "",
      })),
    act: (piece) => swapPieces(trip.id, item.piece_id, piece.id),
    onPicked: (updated, piece) => onSwapped(updated, item, piece),
  });
}

// The swap recipe. If adding fails after the removal went through, put the old piece back,
// so a failed swap leaves the list as it was.
async function swapPieces(tripId, outId, inId) {
  await updateTripItem(tripId, outId, { removed: true });
  try {
    const { trip } = await addTripItems(tripId, [inId]);
    return trip;
  } catch (error) {
    await updateTripItem(tripId, outId, { removed: false }).catch(() => {});
    throw error;
  }
}

// Undo for a swap (backend_api.md section 4): take the new piece off, put the old one back.
export async function undoSwap(tripId, outId, inId) {
  await updateTripItem(tripId, inId, { removed: true });
  const { trip } = await updateTripItem(tripId, outId, { removed: false });
  return trip;
}

// ---------- I20, I21: "I have one" ----------

// The rain wording is I20's. The cold wording ("Which coat is your warmest?", "Mark heavy and add")
// is backend_api.md's; its intro line is ours, written to match the rain one.
const HAVE_ONE = {
  rain: {
    title: "Which jacket is waterproof?",
    intro: "Pick the jacket that keeps rain out. We'll mark it waterproof and add it to this trip.",
    help: "Not sure? A waterproof jacket usually says so on its inside label.",
    button: "Mark waterproof and add",
    change: { waterproof: "yes" },
  },
  cold: {
    title: "Which coat is your warmest?",
    intro: "Pick the coat that keeps you warmest. We'll mark it heavy and add it to this trip.",
    help: null,
    button: "Mark heavy and add",
    change: { warmth: "heavy" },
  },
};

export function openIHaveOne({ trip, kind, onDone }) {
  const words = HAVE_ONE[kind] || HAVE_ONE.rain;
  openPickOne({
    title: words.title,
    intro: {
      trip,
      top: [
        el("p", { class: "trip-pick-intro", text: words.intro }),
        words.help ? el("p", { class: "trip-pick-help", text: words.help }) : null,
      ],
      empty: "There are no jackets in your closet yet.",   // ours: no mock-up shows it
    },
    listLabel: "Your jackets",
    uploadLine: "Not in your closet yet? You'll come right back here.",
    buttonText: words.button,
    rows: (pieces) => pieces.filter((piece) => piece.group === "outerwear").map((piece) => ({ piece, status: "" })),
    act: (piece) => markAndAdd(trip.id, piece.id, words.change),
    onPicked: onDone,
  });
}

// The "I have one" recipe (backend_api.md section 4): mark the piece (checked, since the user said so),
// re-read the trip, and add the piece if packing still left it off (removed earlier, or a tag missing).
async function markAndAdd(tripId, pieceId, change) {
  await updatePiece(pieceId, { ...change, checked: true });
  const { trip } = await getTrip(tripId);
  if (trip.items.some((row) => row.piece_id === pieceId)) return trip;
  return (await addTripItems(tripId, [pieceId])).trip;
}
