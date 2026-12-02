// A few icons only the home page and its panels need (ui.js icon() has no camera or arrows).
// Paths are copied from the mock-ups. They are fixed strings, never API data.
const SVG_NS = "http://www.w3.org/2000/svg";

const SHAPES = {
  camera: [["rect", { x: 3, y: 4, width: 18, height: 16, rx: 3 }], ["circle", { cx: 9, cy: 10, r: 2 }], ["path", { d: "M21 16l-5-5-8 9" }]],
  left: [["path", { d: "M15 6l-6 6 6 6" }]],
  right: [["path", { d: "M9 6l6 6-6 6" }]],
};

export function homeIcon(name, size = 18) {
  const svg = document.createElementNS(SVG_NS, "svg");
  const attrs = {
    viewBox: "0 0 24 24", width: size, height: size, fill: "none", stroke: "currentColor",
    "stroke-width": 1.6, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", focusable: "false",
  };
  for (const [key, value] of Object.entries(attrs)) svg.setAttribute(key, value);
  for (const [tag, shape] of SHAPES[name]) {
    const part = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(shape)) part.setAttribute(key, value);
    svg.appendChild(part);
  }
  return svg;
}
