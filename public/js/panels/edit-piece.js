// edit-piece.js: the edit panel (E1 to E8, phone sheet M2).
//
//   openEditPiece(piece, {onSaved, onDeleted})
//     Opens the panel for one piece. "Done" saves with checked: true, closes, and calls onSaved(updatedPiece).
//     For a photo the tagger could not read, the panel explains why and, when onDeleted is given,
//     offers "Remove" next to Done; it deletes the piece and calls onDeleted(id).
//
// The three hints (E2 to E4) and the thermal chip are worked out here from the piece's own fields.

import { getLabels, updatePiece, deletePiece } from "../api.js";
import { el, openPanel, setWorking, showFieldErrors, clearFieldErrors, replaceChildren, skeleton, toast } from "../ui.js";
import { pieceIcon, piecePhoto } from "./piece-bits.js";

const WARMTH_WORDS = { light: "Light", medium: "Medium", heavy: "Heavy" };
const WATERPROOF_WORDS = { yes: "Yes", no: "No", unsure: "Not sure" };

// ---------- Loading the style sheet and the label lists ----------

// The panel brings its own style sheet, so pages that use it need no extra <link>.
let stylesReady = null;
function ensureStyles() {
  if (!stylesReady) {
    stylesReady = new Promise((resolve) => {
      const link = el("link", { rel: "stylesheet", href: new URL("../../css/panels/edit-piece.css", import.meta.url).href });
      link.addEventListener("load", resolve);
      link.addEventListener("error", resolve);   // an unstyled panel still works
      document.head.appendChild(link);
    });
  }
  return stylesReady;
}

// The lists never change while the page is open, so ask once. A failure is not remembered.
let labelsPromise = null;
function loadLabels() {
  if (!labelsPromise) labelsPromise = getLabels().catch((error) => { labelsPromise = null; throw error; });
  return labelsPromise;
}

// ---------- The panel ----------

export async function openEditPiece(piece, { onSaved, onMissing, onDeleted } = {}) {
  await ensureStyles();
  const panel = openPanel({
    title: piece.readable === false ? "Tag this piece yourself" : "Edit piece",
    body: skeleton("line", 4),
    foot: [],   // an empty foot, filled with Done once the form is drawn
  });
  fillPanel(panel, piece, onSaved, onMissing, onDeleted);
}

// Draw the form once the labels are here, or an error with a retry.
async function fillPanel(panel, piece, onSaved, onMissing, onDeleted) {
  try {
    const labels = await loadLabels();
    drawForm(panel, piece, labels, onSaved, onMissing, onDeleted);
  } catch (error) {
    const retry = el("button", { class: "btn btn-xs", type: "button", on: { click: () => {
      replaceChildren(panel.body, skeleton("line", 4));
      fillPanel(panel, piece, onSaved, onMissing, onDeleted);
    } } }, [el("span", { text: "Try again" })]);
    replaceChildren(panel.body, el("div", { class: "error-box", role: "alert" }, [
      pieceIcon("alert", 20), el("span", { text: error.message }), error.retry ? retry : null,
    ]));
  }
}

function drawForm(panel, piece, labels, onSaved, onMissing, onDeleted) {
  // What the user has picked so far. Nothing is sent until Done.
  const state = {
    name: piece.name, type: piece.type, warmth: piece.warmth,
    waterproof: piece.waterproof, thermal: piece.thermal,
  };
  // Which packing group a type belongs to: "outerwear", "top", "bottom", "shoes" or "other".
  const groupOf = () => {
    const found = labels.types.find((t) => t.value === state.type);
    return found ? found.group : "";
  };

  const parts = buildParts(piece, labels, state);

  // Show or hide each part for the current picks. Runs after every change.
  function refresh() {
    const group = groupOf();
    const accessory = group === "other";          // E7: no warmth or waterproof
    parts.warmth.box.hidden = accessory;
    parts.waterproof.box.hidden = accessory;
    parts.unused.hidden = !accessory;
    const hint = hintFor(group, state);
    // E3, E4 and E8 do not show "Why we think so" next to their hint or thermal chip.
    const hintOnly = state.waterproof === "yes" || hint === OUTERWEAR_HINT || (state.thermal && !accessory);
    parts.why.hidden = accessory || !piece.evidence || hintOnly;
    parts.thermal.hidden = group !== "top" && group !== "bottom";   // E1, E8 show it; E2 to E5 and E7 do not
    parts.warmth.update();
    parts.waterproof.update();
    drawHint(parts.hint, hint);
    drawThermal(parts.thermal, state.thermal);
    parts.caption.update();
  }
  parts.onChange = refresh;
  refresh();

  const doneLabel = el("span", { text: "Done" });
  const done = el("button", { class: "btn btn-block", type: "button" }, doneLabel);
  const errorBox = el("div", { class: "error-box", role: "alert", hidden: true });
  // A photo the tagger could not read (maybe not clothing, maybe blurry): say so, and offer Remove.
  const unreadable = piece.readable === false;
  const unreadableNote = unreadable
    ? el("div", { class: "ep-unreadable" }, [pieceIcon("alert", 18), el("span", {}, [
        el("strong", { text: "We couldn't tag this photo." }),
        " Make sure it shows one clothing item, then tag it yourself or remove it.",
      ])])
    : null;
  const removeButton = unreadable && onDeleted
    ? el("button", { class: "btn btn-secondary", type: "button", on: { click: () => removeIt() } }, el("span", { text: "Remove" }))
    : null;
  async function removeIt() {
    if (removeButton.classList.contains("is-working")) return;
    setWorking(removeButton, true);
    try {
      await deletePiece(piece.id);
      panel.close("removed");
      onDeleted(piece.id);
    } catch (error) {
      setWorking(removeButton, false);
      toast(error.message, { error: true });
    }
  }
  panel.body.replaceChildren(...[unreadableNote, ...parts.nodes, errorBox].filter(Boolean));
  panel.foot.replaceChildren(...[removeButton, done].filter(Boolean));
  if (removeButton) done.classList.remove("btn-block");

  async function save() {
    if (done.classList.contains("is-working")) return;
    clearFieldErrors(panel.body);
    errorBox.hidden = true;
    setWorking(done, true);
    try {
      const { piece: updated } = await updatePiece(piece.id, {
        name: state.name.trim(), type: state.type, warmth: state.warmth,
        waterproof: state.waterproof, thermal: state.thermal, checked: true,
      });
      panel.close("saved");
      if (onSaved) onSaved(updated);
    } catch (error) {
      showSaveError(error);
      if (error.status === 404 && onMissing) onMissing();   // the piece is gone (deleted elsewhere): refresh the closet behind the panel
    } finally {
      setWorking(done, false);
    }
  }

  // Field problems go under their field; anything else goes in the box above Done.
  function showSaveError(error) {
    const leftOver = error.fields ? showFieldErrors(panel.body, error.fields) : [error.message];
    if (!leftOver.length) return;
    const retry = error.retry
      ? el("button", { class: "btn btn-xs", type: "button", on: { click: save } }, el("span", { text: "Try again" }))
      : null;
    replaceChildren(errorBox, [pieceIcon("alert", 20), el("span", { text: leftOver[0] }), retry]);
    errorBox.hidden = false;
    errorBox.scrollIntoView({ block: "nearest" });
  }

  done.addEventListener("click", save);
  parts.nameInput.addEventListener("keydown", (event) => { if (event.key === "Enter") save(); });
}

// ---------- The hints (E2 to E4) ----------

const OUTERWEAR_HINT = "Is this a winter coat? If so, set warmth to Heavy.";

// One hint at a time, care tag first (E2 is a medium softshell and shows only the care-tag hint).
function hintFor(group, state) {
  if (group === "other") return null;
  if (state.waterproof === "unsure") return "Check the care tag, then pick Yes or No.";
  if (state.waterproof === "yes") return "Fully waterproof, not just water-resistant? Check the care tag.";
  if (group === "outerwear" && state.warmth === "medium") return OUTERWEAR_HINT;
  return null;
}

function drawHint(box, message) {
  box.hidden = !message;
  if (message) replaceChildren(box, [pieceIcon("tag", 20), el("p", { text: message })]);
}

// ---------- The thermal chip (E8) ----------

function drawThermal(chip, on) {
  chip.setAttribute("aria-pressed", String(on));
  replaceChildren(chip, on ? [pieceIcon("check", 16), "Thermal / base layer"] : "+ Thermal / base layer");
}

// ---------- Building the parts ----------

function buildParts(piece, labels, state) {
  const parts = { onChange: () => {} };
  const change = () => parts.onChange();

  // Photo, and on a phone the name and type beside it (M2)
  const caption = buildCaption(labels, state);
  parts.caption = caption;
  const top = el("div", { class: "ep-top" }, [piecePhoto(piece, "ep-photo"), caption.node]);

  // Name
  const nameId = "ep-name";
  parts.nameInput = el("input", {
    class: "field field-lg ep-name", id: nameId, name: "name", type: "text", value: state.name,
    maxlength: 30, placeholder: "Name this piece", autocomplete: "off",
    on: { input: (event) => { state.name = event.target.value; change(); } },
  });
  const nameField = el("div", {}, [
    el("label", { class: "label", for: nameId, text: "Name" }),
    el("div", { class: "field-wrap" }, [parts.nameInput, el("span", { class: "ep-pencil", "aria-hidden": "true" }, pieceIcon("pencil"))]),
  ]);

  // Type
  const typeMenu = buildTypeMenu(labels, state, change);

  // Warmth and waterproof
  parts.warmth = buildSegmented("Warmth", "warmth", labels.warmth, WARMTH_WORDS, state, change);
  parts.waterproof = buildSegmented("Waterproof", "waterproof", labels.waterproof, WATERPROOF_WORDS, state, change);

  // Why we think so, hints, thermal chip, accessory note
  parts.why = el("p", { class: "why" }, [el("strong", { text: "Why we think so:" }), " " + piece.evidence]);
  parts.hint = el("div", { class: "hint", role: "note", hidden: true });
  parts.thermal = el("button", {
    class: "chip chip-thermal ep-thermal", type: "button", "aria-pressed": "false",
    on: { click: () => { state.thermal = !state.thermal; change(); } },
  });
  parts.unused = el("div", { class: "hint ep-unused", hidden: true }, [pieceIcon("info", 20), el("p", { text: "Not used for packing yet." })]);

  parts.nodes = [top, nameField, typeMenu, parts.warmth.box, parts.waterproof.box, parts.why, parts.hint, parts.unused, el("div", {}, parts.thermal)];
  return parts;
}

// Name and type as a heading next to the photo; only shown on a phone.
function buildCaption(labels, state) {
  const typeLine = el("p", { class: "ep-caption-type" });
  const nameLine = el("p", { class: "ep-caption-name" });
  return {
    node: el("div", { class: "ep-caption" }, [typeLine, nameLine]),
    update() {
      const found = labels.types.find((t) => t.value === state.type);
      typeLine.textContent = found ? found.label : "";
      nameLine.textContent = state.name.trim();
    },
  };
}

// A three-way toggle. "Not sure" gets the amber look (E2).
function buildSegmented(title, name, values, words, state, change) {
  const titleId = "ep-" + name + "-label";
  const buttons = values.map((value) => el("button", {
    class: "segmented-option" + (value === "unsure" ? " is-flagged" : ""), type: "button",
    "aria-pressed": "false", text: words[value] || value,
    on: { click: () => { state[name] = value; change(); } },
  }));
  const group = el("div", { class: "segmented", role: "group", "aria-labelledby": titleId, name }, buttons);
  return {
    box: el("div", {}, [el("p", { class: "label", id: titleId, text: title }), group]),
    update: () => buttons.forEach((button, i) => button.setAttribute("aria-pressed", String(values[i] === state[name]))),
  };
}

// ---------- The type drop-down (E6) ----------

// The 33 types, grouped by menu_group in the order the API lists them.
function groupTypes(types) {
  const groups = [];
  for (const type of types) {
    let group = groups.find((g) => g.name === type.menu_group);
    if (!group) groups.push(group = { name: type.menu_group, types: [] });
    group.types.push(type);
  }
  return groups;
}

function buildTypeMenu(labels, state, change) {
  const labelId = "ep-type-label";
  const button = el("button", {
    class: "select", type: "button", name: "type", "aria-haspopup": "listbox", "aria-expanded": "false",
    "aria-labelledby": labelId,
  });
  const text = el("span", {});
  button.append(text, pieceIcon("chevron"));

  const options = [];   // every option in menu order, for the arrow keys
  const columns = groupTypes(labels.types).map((group) => el("div", { class: "ep-menu-group", role: "group", "aria-label": group.name }, [
    el("p", { class: "ep-menu-title", "aria-hidden": "true", text: group.name }),
    group.types.map((type) => {
      const option = el("div", {
        class: "listbox-option", role: "option", tabindex: "-1", "aria-selected": "false",
        dataset: { value: type.value }, text: type.label,
        on: { click: () => pick(type.value) },
      });
      options.push(option);
      return option;
    }),
  ]));
  const list = el("div", { class: "listbox ep-listbox", role: "listbox", "aria-labelledby": labelId, hidden: true }, columns);

  function drawValue() {
    const found = labels.types.find((t) => t.value === state.type);
    text.className = found ? "" : "ep-placeholder";
    text.textContent = found ? found.label : "Choose a type";
    options.forEach((option) => option.setAttribute("aria-selected", String(option.dataset.value === state.type)));
  }

  function pick(value) {
    state.type = value;
    drawValue();
    close(false);
    // Move focus after the key press is over, so the same Enter does not click the button and reopen the menu.
    setTimeout(() => button.focus());
    change();
  }

  // Escape closes only the menu, not the panel: this listener runs on window before the panel's own.
  function onEscape(event) {
    if (event.key !== "Escape") return;
    event.stopPropagation();
    close();
  }
  function onOutside(event) {
    if (!list.contains(event.target) && !button.contains(event.target)) close(false);
  }
  // The menu is fixed to the screen, not the panel, so the panel's scrolling cannot cut it off.
  function place() {
    const box = button.getBoundingClientRect();
    const top = box.bottom + 8;
    Object.assign(list.style, { left: box.left + "px", width: box.width + "px", top: top + "px", maxHeight: Math.max(160, window.innerHeight - top - 16) + "px" });
  }
  function open() {
    list.hidden = false;
    place();
    window.addEventListener("resize", place);
    button.closest(".panel-body").addEventListener("scroll", closeQuietly);
    button.setAttribute("aria-expanded", "true");
    window.addEventListener("keydown", onEscape, true);
    document.addEventListener("pointerdown", onOutside);
    const selected = options.find((o) => o.getAttribute("aria-selected") === "true") || options[0];
    selected.focus();
    selected.scrollIntoView({ block: "nearest" });
  }
  function close(returnFocus = true) {
    if (list.hidden) return;
    list.hidden = true;
    button.setAttribute("aria-expanded", "false");
    window.removeEventListener("keydown", onEscape, true);
    document.removeEventListener("pointerdown", onOutside);
    window.removeEventListener("resize", place);
    button.closest(".panel-body").removeEventListener("scroll", closeQuietly);
    if (returnFocus) button.focus();
  }

  const closeQuietly = () => close(false);
  button.addEventListener("click", () => (list.hidden ? open() : close()));
  button.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" && list.hidden) { event.preventDefault(); open(); }
  });
  list.addEventListener("keydown", (event) => {
    const at = options.indexOf(document.activeElement);
    const move = { ArrowDown: at + 1, ArrowRight: at + 1, ArrowUp: at - 1, ArrowLeft: at - 1, Home: 0, End: options.length - 1 }[event.key];
    if (move !== undefined) {
      event.preventDefault();
      options[Math.max(0, Math.min(options.length - 1, move))].focus();
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      if (at >= 0) pick(options[at].dataset.value);
    } else if (event.key === "Tab") {
      close(false);
    }
  });

  drawValue();
  return el("div", { class: "ep-type" }, [el("p", { class: "label", id: labelId, text: "Type" }), button, list]);
}
