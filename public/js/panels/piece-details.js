// piece-details.js: "On your Seattle list", the panel for one row of the trip (I14; the phone sheet too).
//
//   openPieceDetails({trip, pieceId, saveTag, onSwap, onRemove})
//     Shows why the piece is packed and its warmth and waterproof tags. There is no Done button:
//     each toggle saves at once through saveTag(pieceId, field, value), which returns the
//     re-read trip (backend_api.md section 4). Swap and Remove close the panel and hand over to
//     the page; on a phone this panel is the only way to reach them (the row buttons are hidden).

import { el, icon, openPanel } from "../ui.js";
import { pieceIcon, pieceName, piecePhoto } from "./piece-bits.js";
import { showFailure } from "./trip-bits.js";

const WARMTH = [["light", "Light"], ["medium", "Medium"], ["heavy", "Heavy"]];
const WATERPROOF = [["yes", "Yes"], ["no", "No"], ["unsure", "Not sure"]];

// "rain jacket" -> "Rain jacket", the type line under the name (I14 shows "Jeans").
const typeWord = (type) => (type ? type[0].toUpperCase() + type.slice(1) : "");

export function openPieceDetails({ trip, pieceId, saveTag, onSwap, onRemove }) {
  let item = trip.items.find((row) => row.piece_id === pieceId);
  if (!item) return;
  let saving = false;   // one save at a time: extra presses while one is out are ignored

  const why = el("p", { class: "trip-why-text", text: item.why });
  const warmth = toggleGroup("Warmth", WARMTH, "warmth");
  const waterproof = toggleGroup("Waterproof", WATERPROOF, "waterproof");

  // "trip-swap" is one of the icons trip-view.js adds to the shared table.
  const swapButton = el("button", { class: "btn trip-details-swap", type: "button" },
    [icon("trip-swap", { size: 18 }), el("span", { text: "Swap for another piece" })]);
  const removeButton = el("button", { class: "btn btn-secondary", type: "button" }, el("span", { text: "Remove from trip" }));

  const panel = openPanel({
    title: `On your ${trip.city_name} list`,
    variant: "cream",
    body: [
      el("div", { class: "trip-details-head" }, [
        piecePhoto(item, "trip-details-photo"),
        el("div", { class: "trip-details-names" }, [
          el("p", { class: "trip-details-name", text: pieceName(item) }),
          item.type ? el("p", { class: "trip-details-type", text: typeWord(item.type) }) : null,
        ]),
      ]),
      el("div", { class: "trip-why" }, [el("p", { class: "label trip-why-label", text: "Why it's packed" }), why]),
      el("div", { class: "trip-details-tags" }, [warmth.node, waterproof.node]),
      el("p", { class: "trip-details-note" }, [pieceIcon("info", 16), "Changes save to your closet and update this list right away."]),
    ],
    foot: [swapButton, removeButton],
  });
  panel.element.classList.add("trip-details");

  swapButton.addEventListener("click", () => { panel.close(); onSwap(item); });
  removeButton.addEventListener("click", () => { panel.close(); onRemove(item); });

  // A row of three toggles. The pressed one is the piece's tag; "Not sure" is flagged amber.
  function toggleGroup(label, options, field) {
    const buttons = options.map(([value, text]) => el("button", {
      class: "segmented-option" + (value === "unsure" ? " is-flagged" : ""), type: "button", text,
      "aria-pressed": String(item[field] === value),
      on: { click: () => choose(field, value) },
    }));
    const group = el("div", { class: "segmented", role: "group", "aria-label": label }, buttons);
    const node = el("div", { class: "trip-details-field" }, [el("p", { class: "label", text: label }), group]);
    const show = (value) => buttons.forEach((button, i) => button.setAttribute("aria-pressed", String(options[i][0] === value)));
    return { node, group, show };
  }

  const groups = { warmth, waterproof };

  async function choose(field, value) {
    if (saving || item[field] === value) return;
    saving = true;
    groups[field].show(value);                       // show the choice at once
    groups[field].group.setAttribute("aria-busy", "true");
    try {
      const updated = await saveTag(item.piece_id, field, value);
      const fresh = updated.items.find((row) => row.piece_id === item.piece_id);
      // Packing may drop the piece after a tag change; the panel has nothing left to show then.
      if (!fresh) { panel.close(); return; }
      item = fresh;
      why.textContent = item.why;
      warmth.show(item.warmth);
      waterproof.show(item.waterproof);
    } catch (error) {
      groups[field].show(item[field]);               // back to what is saved
      showFailure(error, () => choose(field, value));
    } finally {
      saving = false;
      groups[field].group.removeAttribute("aria-busy");
    }
  }

  return panel;
}
