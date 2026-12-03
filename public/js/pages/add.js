// Add pieces (D1 to D9, M1): choose photos -> tag them (3 at a time) -> check the cards -> save to the closet.
// One page, four screens drawn into <main>: drop zone, tagging, review grid. Saving goes to closet.html.
import { startPage } from "../shell.js";
import { uploadPiece, listPieces, deletePiece, saveDrafts } from "../api.js";
import {
  el, append, replaceChildren, icon, toast, openModal, setWorking,
  skeleton, isSupportedPhoto, shrinkPhoto, formatCount, isWorking,
} from "../ui.js";

const main = document.getElementById("main");
const MAX_AT_ONCE = 3;                      // uploads running together (backend_api.md section 4)
const WRONG_FILE = "That file type isn't supported. Use jpg, png, heic or webp.";
// "Upload a new piece" on a trip sends ?return=trip.html?id=...; only that exact shape is followed, so the
// address cannot send the user to another site.
const RETURN_TO = (() => {
  const back = new URLSearchParams(location.search).get("return") || "";
  return /^trip\.html\?id=[\w-]+$/.test(back) ? back : null;
})();

const state = {
  pieces: [],   // drafts on the server, in the order the API gives them
  failed: [],   // photos that did not upload: {file, error}; kept here so "Try again" can resend them
};

// ---------- small builders ----------

// Fixed icon paths, never API data. The two icons below are not in ui.js ICONS.
function svgIcon(paths, size) {
  const svg = icon("close", { size });   // borrow an svg with the right attributes, then swap the paths
  svg.replaceChildren(...paths.map((d) => {
    const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
    p.setAttribute("d", d);
    return p;
  }));
  return svg;
}
const imageIcon = () => svgIcon(["M3 7a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3z", "M21 16l-5-5-9 9", "M9 8.2v.1"], 28);
const tagIcon = () => svgIcon(["M3 12V4h8l10 10-8 8z", "M6.2 8.5a1.3 1.3 0 1 0 2.6 0 1.3 1.3 0 1 0-2.6 0"], 20);
const trashIcon = () => svgIcon(["M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"], 20);
const uploadIcon = () => svgIcon(["M12 15V4M7 9l5-5 5 5M4 15v5h16v-5"], 28);
const photoButtonIcon = () => svgIcon(["M3 7a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3z", "M21 16l-5-5-8 9", "M9 8.2v.1"], 20);

function show(nodes, { review = false } = {}) {
  main.classList.toggle("is-review", review);
  replaceChildren(main, nodes);
  window.scrollTo(0, 0);
}

const WARMTH_TEXT = { light: "Light warmth", medium: "Medium warmth", heavy: "Heavy warmth" };
const WATERPROOF_TEXT = { yes: "Waterproof", no: "Not waterproof", unsure: "Waterproof: not sure" };

// ---------- piece card (D2, D3, D8) ----------

function photoNode(piece) {
  const label = piece.readable ? `Photo of ${piece.name}` : "Blurry photo we could not read";
  const img = el("img", {
    class: "piece-photo" + (piece.readable ? "" : " is-unreadable"),
    src: piece.photo_url, alt: label, loading: "lazy",
  });
  // If the photo cannot load, show the empty slot from the mock-up instead of a broken image.
  img.addEventListener("error", () => {
    const slot = el("div", { class: "piece-photo" + (piece.readable ? "" : " is-unreadable"), role: "img", "aria-label": label }, imageIcon());
    img.replaceWith(slot);
  });
  return img;
}

function badgeNode(piece, { fresh = false } = {}) {
  if (piece.needs_check) {
    return el("span", { class: "piece-badge badge badge-check" }, [icon("alert", { size: 14 }), "Needs a check"]);
  }
  return el("span", { class: "piece-badge badge badge-checked" + (fresh ? " is-new" : "") }, [icon("check", { size: 14 }), "Checked"]);
}

// One piece. mode "tagging" has no badge and no actions (D2); "review" has both (D3, D8).
function pieceCard(piece, { mode, fresh = false } = {}) {
  const media = el("div", { class: "piece-media" }, [photoNode(piece)]);
  const card = el("article", { class: "piece-card" }, [media]);
  if (mode === "review") media.appendChild(badgeNode(piece, { fresh }));

  if (!piece.readable) {
    card.appendChild(el("p", { class: "piece-note" }, [
      el("strong", { text: "We couldn't tag this photo." }), " Tag it yourself or remove it.",
    ]));
    card.classList.add("is-unreadable");   // keeps its remove button visible
  } else {
    card.appendChild(el("p", { class: "piece-name", text: piece.name }));
    if (!piece.packable) {
      card.appendChild(el("p", { class: "piece-tag" }, el("span", { class: "badge badge-unused", text: "Not used for packing yet" })));
    } else {
      if (WARMTH_TEXT[piece.warmth]) card.appendChild(el("p", { class: "piece-meta", text: WARMTH_TEXT[piece.warmth] }));
      if (WATERPROOF_TEXT[piece.waterproof]) {
        card.appendChild(el("p", { class: "piece-meta" + (piece.waterproof === "unsure" ? " is-alert" : ""), text: WATERPROOF_TEXT[piece.waterproof] }));
      }
    }
  }
  if (mode !== "review") return card;

  // Review only: open the edit panel on click or Enter, and a bin button to drop it from the batch.
  card.dataset.id = piece.id;
  card.tabIndex = 0;
  card.addEventListener("click", () => editPiece(piece));
  card.addEventListener("keydown", (event) => {
    if (event.target === card && (event.key === "Enter" || event.key === " ")) { event.preventDefault(); editPiece(piece); }
  });
  const remove = el("button", {
    class: "piece-remove icon-btn icon-btn-sm", type: "button",
    "aria-label": "Remove from this batch", "data-tip": "Remove from this batch",
  }, trashIcon());
  remove.addEventListener("click", (event) => { event.stopPropagation(); removePiece(piece, remove); });
  media.appendChild(remove);
  return card;
}

const taggingSkeleton = () => el("div", { class: "skeleton-card", "aria-label": "Tagging this piece" }, [
  el("div", { class: "skeleton-photo" }),
  el("div", { class: "skeleton-line skeleton-line-title" }),
  el("div", { class: "skeleton-line", style: { width: "45%" } }),
  el("div", { class: "skeleton-line", style: { width: "55%" } }),
]);

// A photo that did not upload (not on the sheet): the API's text, then Try again (only when retry is true) and Remove.
function failedCard(slot) {
  const actions = el("div", { class: "piece-fail-actions" });
  const card = el("article", { class: "piece-card is-failed" }, [
    el("div", { class: "piece-media" }, [el("div", { class: "piece-photo is-unreadable", role: "img", "aria-label": `Photo ${slot.file.name}` }, imageIcon())]),
    el("p", { class: "piece-note", text: slot.error.message }),
    actions,
  ]);
  if (slot.error.retry) actions.appendChild(el("button", { class: "link link-strong", type: "button", text: "Try again", on: { click: () => retryFailed(slot, card) } }));
  actions.appendChild(el("button", { class: "link link-muted", type: "button", text: "Remove", on: { click: () => { state.failed = state.failed.filter((s) => s !== slot); renderReview(); } } }));
  return card;
}

// ---------- screen 1: drop zone (D1, D6) ----------

function showDrop() {
  const input = el("input", {
    type: "file", multiple: "", class: "visually-hidden-input", tabindex: "-1", "aria-hidden": "true",
    accept: ".jpg,.jpeg,.png,.heic,.heif,.webp,image/jpeg,image/png,image/webp,image/heic,image/heif",
  });
  const choose = () => input.click();
  input.addEventListener("change", () => { const files = [...input.files]; input.value = ""; startBatch(files); });

  const zone = el("div", { class: "dropzone" }, [
    el("div", {}, [
      el("div", { class: "dropzone-icon" }, uploadIcon()),
      el("p", { class: "dropzone-title dropzone-idle" }, ["Drag photos here or ", el("button", { class: "link", type: "button", text: "choose photos", on: { click: choose } })]),
      el("p", { class: "dropzone-title dropzone-over-label", text: "Drop to add" }),
      el("p", { class: "dropzone-lead", text: "One piece per photo." }),
      el("button", { class: "btn", type: "button", on: { click: choose } }, [photoButtonIcon(), el("span", { text: "Choose photos" })]),
      el("p", { class: "dropzone-fine dropzone-fine-first", text: "Your photos are saved to your closet so you can see your pieces." }),
      el("p", { class: "dropzone-fine", text: "Accepted: jpg, png, heic, webp." }),
    ]),
    el("figure", { class: "dropzone-example" }, [
      el("img", { class: "dropzone-example-photo", src: "/img/examples/coat.jpg", alt: "A cream wool coat with a fur collar, laid out flat" }),
      el("figcaption", { text: "Example: one piece per photo, laid out flat" }),
    ]),
  ]);
  wireDrop(zone);
  show([
    el("h1", { class: "add-title add-title-plain", text: "Add pieces" }),
    el("p", { class: "add-sub add-sub-plain", text: "Photograph the clothes you travel with. We'll tag each piece for you." }),
    el("div", { class: "dropzone-frame fade-in" }, [
      el("span", { class: "add-blob dz-blob-1", "aria-hidden": "true" }),
      el("span", { class: "add-blob dz-blob-2", "aria-hidden": "true" }),
      el("span", { class: "add-blob dz-blob-3", "aria-hidden": "true" }),
      zone,
    ]),
    input,
  ]);
  state.pickFiles = choose;
}

// Drag and drop on the zone; the counter stops the highlight flickering when the pointer crosses child elements.
function wireDrop(zone) {
  let depth = 0;
  zone.addEventListener("dragenter", () => { depth += 1; zone.classList.add("is-dragover"); });
  zone.addEventListener("dragleave", () => { depth -= 1; if (depth <= 0) { depth = 0; zone.classList.remove("is-dragover"); } });
  zone.addEventListener("drop", (event) => {
    depth = 0;
    zone.classList.remove("is-dragover");
    startBatch([...event.dataTransfer.files]);
  });
}
// A photo dropped outside the zone must not make the browser open it and leave the page.
for (const name of ["dragover", "drop"]) window.addEventListener(name, (event) => event.preventDefault());

// ---------- screen 2: tagging (D2) ----------

function startBatch(files) {
  const good = files.filter(isSupportedPhoto);
  if (good.length < files.length) toast(WRONG_FILE, { error: true });
  if (good.length === 0) return;
  showTagging(good.map((file) => ({ file, piece: null, error: null })));
}

async function tagOne(slot) {
  try {
    const file = await shrinkPhoto(slot.file);
    slot.piece = (await uploadPiece(file)).piece;
    slot.error = null;
  } catch (error) {
    slot.error = error;
    slot.wrongType = error.status === 415;   // the server looked inside the file and it is not a photo (D6)
  }
}

async function showTagging(slots) {
  const total = slots.length;
  let done = 0;
  const label = el("p", { class: "progress-label" });
  const fill = el("div", { class: "progress-fill" });
  const track = el("div", { class: "progress-track", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": String(total) }, fill);
  const grid = el("div", { class: "piece-grid piece-grid-review is-tagging" });
  const drawProgress = () => {
    label.textContent = `Tagging ${done} of ${total}`;
    track.setAttribute("aria-valuenow", String(done));
    fill.style.width = `${(done / total) * 100}%`;
  };
  drawProgress();
  for (const slot of slots) { slot.node = taggingSkeleton(); grid.appendChild(slot.node); }
  show([
    heroBox("Add pieces", "Hang tight while we tag your photos. This takes about 2 seconds a photo.", el("div", { class: "progress" }, [label, track])),
    grid,
  ]);

  let next = 0;
  const worker = async () => {
    while (next < total) {
      const slot = slots[next++];
      await tagOne(slot);
      done += 1;
      drawProgress();
      if (slot.wrongType) slot.node.remove();
      else if (slot.piece) { const card = pieceCard(slot.piece, { mode: "tagging" }); slot.node.replaceWith(card); slot.node = card; }
      else { const card = failedCard(slot); slot.node.replaceWith(card); slot.node = card; }
    }
  };
  await Promise.all(Array.from({ length: Math.min(MAX_AT_ONCE, total) }, worker));

  for (const slot of slots) {
    if (slot.piece) state.pieces.push(slot.piece);
    else if (!slot.wrongType) state.failed.push(slot);
  }
  if (slots.some((s) => s.wrongType)) toast(WRONG_FILE, { error: true });
  setTimeout(renderReview, 400);   // a beat to see the last card fill in
}

function heroBox(title, sub, extra) {
  return el("div", { class: "add-hero" }, [
    el("span", { class: "add-blob add-blob-1", "aria-hidden": "true" }),
    el("span", { class: "add-blob add-blob-2", "aria-hidden": "true" }),
    el("span", { class: "add-blob add-blob-3", "aria-hidden": "true" }),
    el("h1", { class: "add-title", text: title }),
    sub ? el("p", { class: "add-sub" }, sub) : null,   // sub is a string or a list of nodes
    extra,
  ]);
}

// ---------- screen 3: review (D3, D4, D5, D8, M1) ----------

const flaggedPieces = () => state.pieces.filter((p) => p.needs_check);

function renderReview(flashId = null) {
  if (state.pieces.length === 0 && state.failed.length === 0) { showDrop(); return; }
  const flagged = flaggedPieces();
  const others = state.pieces.filter((p) => !p.needs_check);
  const total = state.pieces.length;

  // Phones read the shorter M1 sentence: the tail sits in a wide-only span
  let sub = "";
  if (total && flagged.length) sub = [`We tagged ${formatCount(total, "piece")}. Check the flagged ones first`, el("span", { class: "label-wide", text: ", then save them all" }), "."];
  else if (total && state.failed.length) sub = `We tagged ${formatCount(total, "piece")}. Some photos didn't upload.`;   // not on the artboards
  else if (total) sub = "Everything looks right. Save them to your closet.";
  const addMore = el("button", { class: "link link-strong add-hero-action", type: "button", text: "Choose photos", on: { click: () => showDropForMore() } });

  const nodes = [heroBox("Check your pieces", sub, addMore)];
  const cardFor = (piece) => pieceCard(piece, { mode: "review", fresh: piece.id === flashId });

  if (state.failed.length) {
    nodes.push(el("div", { class: "add-group" }, el("div", { class: "piece-grid piece-grid-review" }, state.failed.map(failedCard))));
  }
  if (flagged.length) {
    nodes.push(group(`Check these first (${flagged.length})`, flagged.map(cardFor)));
    if (others.length) nodes.push(group(`Everything else (${others.length})`, others.map(cardFor)));
  } else if (total) {
    nodes.push(group(`All pieces checked (${total})`, others.map(cardFor)));
  }
  if (total) nodes.push(saveBar(flagged.length, total, state.failed.length));
  show(nodes, { review: true });
  if (flashId) flashCard(flashId, { scroll: false });
}

const group = (title, cards) => el("section", { class: "add-group" }, [
  el("h2", { class: "group-title add-group-title", text: title }),
  el("div", { class: "piece-grid piece-grid-review" }, cards),
]);

// Choosing more photos from the review screen: open the picker directly, tag them, come back here.
function showDropForMore() {
  const input = el("input", { type: "file", multiple: "", accept: ".jpg,.jpeg,.png,.heic,.heif,.webp" });
  input.addEventListener("change", () => startBatch([...input.files]));
  input.click();
}

function saveBar(flaggedCount, total, failedCount) {
  const ready = flaggedCount === 0 && failedCount === 0;   // photos that did not upload count as unchecked
  let text = `All ${total} ${total === 1 ? "piece" : "pieces"} checked.`;
  if (flaggedCount) text = `Check ${flaggedCount} more ${flaggedCount === 1 ? "piece" : "pieces"} first`;
  else if (failedCount) text = `${formatCount(failedCount, "photo")} didn't upload.`;
  // Phones get the short label and the "Show me" link inside the text (M1)
  const saveButton = el("button", { class: "btn", type: "button" }, [
    el("span", { class: "label-wide", text: "Save all to closet" }), el("span", { class: "label-narrow", text: "Save all" }),
  ]);
  saveButton.addEventListener("click", () => (flaggedCount ? confirmSave() : saveAll(saveButton)));
  const actions = [];
  if (flaggedCount) actions.push(el("button", { class: "link label-wide", type: "button", text: "Show me", on: { click: showFlagged } }));
  actions.push(saveButton);
  return el("div", { class: "save-bar" + (ready ? " is-ready" : ""), role: "status" }, [
    el("p", { class: "save-bar-text" }, [el("span", { class: "save-bar-icon", "aria-hidden": "true" }, ready ? icon("check") : tagIcon()),
      el("span", {}, [text, flaggedCount ? " " : null]),
      flaggedCount ? el("button", { class: "link label-narrow", type: "button", text: "Show me", on: { click: showFlagged } }) : null,
    ]),
    el("div", { class: "save-bar-actions" }, actions),
  ]);
}

// "Show me": scroll to the first flagged card and ring it for 1.2 s.
function showFlagged() {
  const first = flaggedPieces()[0];
  if (first) flashCard(first.id, { scroll: true });
}

function flashCard(id, { scroll }) {
  const card = main.querySelector(`.piece-card[data-id="${id}"]`);
  if (!card) return;
  if (scroll) card.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  card.classList.add("is-flash");
  setTimeout(() => card.classList.remove("is-flash"), 1200);
}

// ---------- actions on a card ----------

// The edit panel is another file (js/panels/edit-piece.js); it is loaded when first needed.
async function editPiece(piece) {
  try {
    const { openEditPiece } = await import("../panels/edit-piece.js");
    openEditPiece(piece, {
      onSaved: (updated) => { replaceInState(updated); renderReview(updated.id); },
      onDeleted: (id) => { state.pieces = state.pieces.filter((p) => p.id !== id); renderReview(); },
    });
  } catch (error) {
    console.warn("Could not open the edit panel:", error);
    toast("Couldn't open the editor. Please try again.", { error: true });
  }
}

function replaceInState(updated) {
  state.pieces = state.pieces.map((p) => (p.id === updated.id ? updated : p));
}

async function removePiece(piece, button) {
  if (button.disabled) return;   // a second press must not send a second DELETE
  button.disabled = true;
  try {
    await deletePiece(piece.id);
  } catch (error) {
    button.disabled = false;
    toast(error.message, { error: true });
    return;
  }
  state.pieces = state.pieces.filter((p) => p.id !== piece.id);
  renderReview();
}

async function retryFailed(slot, card) {
  const waiting = taggingSkeleton();
  card.replaceWith(waiting);
  await tagOne(slot);
  if (slot.piece) {
    state.failed = state.failed.filter((s) => s !== slot);
    state.pieces.push(slot.piece);
    renderReview(slot.piece.id);
  } else {
    waiting.replaceWith(failedCard(slot));
  }
}

// ---------- saving (D9, D7) ----------

// D9: flagged pieces are allowed through, after a question.
function confirmSave() {
  const flaggedCount = flaggedPieces().length;
  const rest = state.pieces.length - flaggedCount;
  const many = flaggedCount !== 1;
  const later = el("button", { class: "btn", type: "button" }, el("span", { text: "Save and check later" }));
  const modal = openModal({
    title: `${flaggedCount} ${many ? "pieces still need" : "piece still needs"} a check`,
    text: `Save the other ${rest} now and check ${many ? "these" : "it"} later? Until then, we'll pack them carefully: a "not sure" jacket comes with a reminder to check its label, and pieces without tags are left out.`,
    actions: [
      el("button", { class: "btn btn-secondary", type: "button", text: "Check them now", on: { click: () => modal.close() } }),
      later,
    ],
    alert: true,
    initialFocus: ".modal-actions .btn:not(.btn-secondary)",
  });
  modal.element.classList.add("modal-save");   // D9 is wider than the shared modal
  later.addEventListener("click", async () => {
    const ok = await saveAll(later);
    if (ok) modal.close();
  });
}

// Saves every draft, then opens the closet, which shows D7's "14 pieces saved to your closet" from ?saved=.
// When the user came from a trip, it goes back to that trip instead (with the same message there as a toast).
async function saveAll(button) {
  if (isWorking(button)) return false;   // Enter or Space can still fire while the button is busy
  setWorking(button, true);
  try {
    const { saved } = await saveDrafts();
    if (RETURN_TO) {
      toast(`${formatCount(saved, "piece")} saved to your closet`);
      setTimeout(() => location.assign(RETURN_TO), 1100);
    } else {
      location.assign(`closet.html?saved=${saved}`);
    }
    return true;
  } catch (error) {
    setWorking(button, false);
    toast(error.message, { error: true });
    return false;
  }
}

// ---------- start ----------

await startPage();
append(main, el("div", { class: "piece-grid piece-grid-review" }, skeleton("card", 6)));   // loading shapes (no spinner)
try {
  const { pieces } = await listPieces("draft");
  state.pieces = pieces;
} catch (error) {
  toast(error.message, { error: true });
}
if (state.pieces.length) renderReview(); else showDrop();
