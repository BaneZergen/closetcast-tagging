// piece-bits.js: small pieces the closet page and the edit panel share.
// Icons here are fixed strings (copied from the mock-ups), never API data.
import { el } from "../ui.js";

const SVG_NS = "http://www.w3.org/2000/svg";

// Each icon is a list of [shape, attributes]. The stroke style is set once in pieceIcon().
const SHAPES = {
  photo: [["rect", { x: 3, y: 4, width: 18, height: 16, rx: 3 }], ["circle", { cx: 9, cy: 10, r: 2 }], ["path", { d: "M21 16l-5-5-9 9" }]],
  pencil: [["path", { d: "M4 20h4L19 9l-4-4L4 16z" }]],
  chevron: [["path", { d: "M6 9l6 6 6-6" }]],
  tag: [["path", { d: "M3 12V4h8l10 10-8 8z" }], ["circle", { cx: 7.5, cy: 8.5, r: 1.3 }]],
  info: [["circle", { cx: 12, cy: 12, r: 9 }], ["path", { d: "M12 11v6M12 7.5v.5" }]],
  alert: [["circle", { cx: 12, cy: 12, r: 9 }], ["path", { d: "M12 7v6M12 16.5v.5" }]],
  check: [["path", { d: "M5 12l5 5 9-10" }]],
  search: [["circle", { cx: 11, cy: 11, r: 7 }], ["path", { d: "M20 20l-4-4" }]],
  trash: [["path", { d: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" }]],
  hanger: [["path", { d: "M10 4.25a2 2 0 1 1 2 2V7.5L4.25 14.75C3 15.9 3.8 18 5.5 18H18.5c1.7 0 2.5-2.1 1.25-3.25L12 7.5" }]],
  plus: [["path", { d: "M12 5v14M5 12h14" }]],
};

export function pieceIcon(name, size = 18) {
  const svg = document.createElementNS(SVG_NS, "svg");
  const attrs = {
    viewBox: "0 0 24 24", width: size, height: size, fill: "none", stroke: "currentColor",
    "stroke-width": 1.6, "stroke-linecap": "round", "stroke-linejoin": "round",
    "aria-hidden": "true", focusable: "false",
  };
  for (const [key, value] of Object.entries(attrs)) svg.setAttribute(key, value);
  for (const [shape, shapeAttrs] of SHAPES[name]) {
    const node = document.createElementNS(SVG_NS, shape);
    for (const [key, value] of Object.entries(shapeAttrs)) node.setAttribute(key, value);
    svg.appendChild(node);
  }
  return svg;
}

// The API says to show this when a piece has no name.
export const pieceName = (piece) => piece.name || "a piece without a name";

export const photoAlt = (piece) =>
  piece.readable === false ? "Blurry photo we could not read" : `Photo of ${pieceName(piece)}`;

// The stored photo, or the grey photo icon when it cannot be loaded.
// className is "piece-photo" (closet card) or "ep-photo" (edit panel).
export function piecePhoto(piece, className) {
  const classes = className + (piece.readable === false ? " is-unreadable" : "");
  const placeholder = () => el("div", { class: classes, role: "img", "aria-label": photoAlt(piece) }, pieceIcon("photo", 28));
  if (!piece.photo_url) return placeholder();
  const img = el("img", { class: classes, src: piece.photo_url, alt: photoAlt(piece), loading: "lazy" });
  img.addEventListener("error", () => img.replaceWith(placeholder()), { once: true });
  return img;
}
