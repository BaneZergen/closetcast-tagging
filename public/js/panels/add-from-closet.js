// add-from-closet.js: "Add from your closet" (I15), then I16 on the page.
//
//   openAddFromCloset({trip, onAdded})
//     Lists the saved closet by group, with search and filter chips. Pieces already on the list
//     are dimmed ("On your list"). "Add N to trip" sends POST /api/trips/{id}/items, closes the
//     panel, and calls onAdded(updatedTrip, addedIds).

import { addTripItems } from "../api.js";
import { el, openPanel, replaceChildren, setWorking, isWorking, skeleton } from "../ui.js";
import { pieceIcon } from "./piece-bits.js";
import { pickRow, uploadBlock, showFailure, loadCloset, loadError } from "./trip-bits.js";

// Chip label, the piece groups it shows, and the heading in the list. "" (no type yet) is with Accessories.
const FILTERS = [
  { label: "All", groups: null },
  { label: "Outerwear", groups: ["outerwear"] },
  { label: "Tops", groups: ["top"] },
  { label: "Bottoms", groups: ["bottom"] },
  { label: "Shoes", groups: ["shoes"] },
  { label: "Accessories", groups: ["other", ""] },
];

export function openAddFromCloset({ trip, onAdded }) {
  const state = { pieces: [], filter: FILTERS[0], query: "", picks: new Set() };
  const onList = new Set(trip.items.map((item) => item.piece_id));

  const addButton = el("button", { class: "btn", type: "button", disabled: true }, el("span", { text: "Add to trip" }));
  const panel = openPanel({
    title: "Add from your closet",
    variant: "cream",
    headExtra: el("p", { class: "panel-sub", text: "Pieces you add stay on this list, even when the forecast changes." }),
    body: skeleton("line", 6),
    foot: [uploadBlock(trip, "You'll come right back to this trip."), addButton],
  });

  const list = el("div", { class: "trip-pick-groups" });

  // Search and chips run in the browser (backend_api.md: GET /api/pieces).
  function drawList() {
    const query = state.query.trim().toLowerCase();
    const shown = state.pieces.filter((piece) =>
      (!state.filter.groups || state.filter.groups.includes(piece.group)) &&
      (!query || `${piece.name} ${piece.type}`.toLowerCase().includes(query)));
    const groups = FILTERS.slice(1).map((group) => {
      const pieces = shown.filter((piece) => group.groups.includes(piece.group));
      if (!pieces.length) return null;
      return [
        el("h3", { class: "trip-pick-group", text: group.label }),
        el("ul", { class: "pick-list" }, pieces.map((piece) => pickRow(piece, {
          trip, status: onList.has(piece.id) ? "On your list" : "", selected: state.picks.has(piece.id), onPick: togglePick,
        }))),
      ];
    }).filter(Boolean);
    // No mock-up shows an empty search; this line is ours.
    replaceChildren(list, groups.length ? groups : el("p", { class: "trip-pick-empty", text: "No pieces match." }));
  }

  function togglePick(piece, button) {
    if (state.picks.has(piece.id)) state.picks.delete(piece.id);
    else state.picks.add(piece.id);
    button.setAttribute("aria-pressed", String(state.picks.has(piece.id)));
    const count = state.picks.size;
    addButton.disabled = count === 0;
    addButton.firstChild.textContent = count ? `Add ${count} to trip` : "Add to trip";
  }

  function drawBody() {
    const search = el("input", { type: "search", "aria-label": "Search your closet", placeholder: "Search your closet",
      on: { input: () => { state.query = search.value; drawList(); } } });
    const chips = FILTERS.map((filter) => el("button", {
      class: "chip chip-sm", type: "button", "aria-pressed": String(filter === state.filter), text: filter.label,
      on: { click: () => {
        state.filter = filter;
        chips.forEach((chip, i) => chip.setAttribute("aria-pressed", String(FILTERS[i] === filter)));
        drawList();
      } },
    }));
    replaceChildren(panel.body, [
      el("label", { class: "search search-lg" }, [pieceIcon("search", 20), search]),
      el("div", { class: "chip-group trip-pick-chips", role: "group", "aria-label": "Filter pieces" }, chips),
      list,
    ]);
    drawList();
  }

  async function load() {
    replaceChildren(panel.body, skeleton("line", 6));
    try {
      state.pieces = await loadCloset();
      drawBody();
    } catch (error) {
      replaceChildren(panel.body, loadError(error, load));
    }
  }

  async function submit() {
    if (isWorking(addButton) || !state.picks.size) return;   // a second press while it saves
    const ids = [...state.picks];
    setWorking(addButton, true);
    try {
      const { trip: updated } = await addTripItems(trip.id, ids);
      panel.close();
      onAdded(updated, ids);
    } catch (error) {
      setWorking(addButton, false);
      showFailure(error, submit);
    }
  }

  addButton.addEventListener("click", submit);
  load();
}
