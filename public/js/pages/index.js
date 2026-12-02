// Home (C1 to C5, M4). Which layout shows depends on two facts: how many pieces are saved and how many trips there are.
//   no pieces            C1  big "Start with your closet" box and the disabled trip form
//   pieces, no trips     C2  closet, add pieces, "Plan your first trip"
//   one trip             C3  the trip first, then the three tiles
//   two or more trips    C4  a row of trip cards with arrows (dots on a phone), then the tiles
import { startPage } from "../shell.js";
import { listTrips } from "../api.js";
import { el, icon, append, replaceChildren, skeleton, greetingWord, formatCount, formatDateRange } from "../ui.js";
import { homeIcon } from "./home-icons.js";

const main = document.getElementById("main");
const heading = document.getElementById("greeting");
const body = document.getElementById("home-body");

let me = await startPage({ showWelcome: true });
const GRID_GAP = 20;   // px between trip cards, same as the CSS

// Keep the greeting right if the profile panel changes the first name.
document.addEventListener("closetcast:me", (event) => {
  me = event.detail;
  drawGreeting(lastSubLine);
});

let lastSubLine = "";

async function load() {
  replaceChildren(body, skeleton("tile", 3));
  body.className = "tile-grid tile-grid-home";
  let trips = [];
  try {
    trips = (await listTrips()).trips;
  } catch (error) {
    drawGreeting(subLine(me.closet.saved, []));
    drawLoadError(error);
    return;
  }
  drawGreeting(subLine(me.closet.saved, trips));
  drawBody(me.closet.saved, trips);
}

// ---------- Greeting ----------

function subLine(saved, trips) {
  if (trips.length) return trips[0].headline;               // "Seattle is 4 days away, and it might rain."
  if (saved === 0) return "Let's start with your closet.";
  return "Your closet is ready. Where to first?";
}

function drawGreeting(sub) {
  lastSubLine = sub;
  replaceChildren(heading, [
    `${greetingWord()}, ${me.user.first_name}.`,
    el("br"),
    el("span", { class: "greeting-sub", text: sub }),
  ]);
  heading.classList.add("fade-in");
  heading.removeAttribute("aria-busy");
}

// A failed trip list still leaves the greeting; the message comes from the API, with Try again when retry is true.
function drawLoadError(error) {
  body.className = "";
  replaceChildren(body, el("div", { class: "error-box", role: "alert" }, [
    icon("alert"),
    el("span", { text: error.message }),
    error.retry ? el("button", { class: "btn btn-secondary btn-xs", type: "button", on: { click: load } }, [el("span", { text: "Try again" })]) : null,
  ]));
}

// ---------- Layouts ----------

function drawBody(saved, trips) {
  if (trips.length === 0 && saved === 0) return drawFirstRun();
  if (trips.length === 0) return drawNoTrips(saved);
  if (trips.length === 1) return drawOneTrip(saved, trips[0]);
  return drawManyTrips(saved, trips);
}

// C1: the hero box and the trip form (disabled until there is a piece).
function drawFirstRun() {
  body.className = "home-first-run";
  const formSlot = el("div", { class: "home-form-slot" });
  replaceChildren(body, [
    el("section", { class: "home-hero" }, [
      el("span", { class: "hero-blob hero-blob-1", "aria-hidden": "true" }),
      el("span", { class: "hero-blob hero-blob-2", "aria-hidden": "true" }),
      el("span", { class: "hero-blob hero-blob-3", "aria-hidden": "true" }),
      el("div", { class: "home-hero-inner" }, [
        el("span", { class: "home-hero-icon" }, icon("hanger", { size: 32 })),
        el("h2", { class: "home-hero-title", text: "Start with your closet" }),
        el("p", { class: "home-hero-text", text: "Add a few pieces so we can pack from them." }),
        el("a", { class: "btn", href: "/add.html" }, [icon("plus"), el("span", { text: "Add pieces" })]),
      ]),
    ]),
    formSlot,
  ]);
  mountForm(formSlot);
}

// The trip form belongs to the plan page's builder (js/widgets/trip-form.js); in compact mode it draws its own white card and title.
// If it cannot load, show the same fields switched off.
async function mountForm(container) {
  try {
    const { mountTripForm } = await import("../widgets/trip-form.js");
    mountTripForm(container, { closet: me.closet, compact: true });
  } catch (error) {
    console.warn("Trip form not available:", error);
    drawPlainForm(container);
  }
}

function drawPlainForm(container) {
  const field = (id, label, placeholder) => el("div", {}, [
    el("label", { class: "label home-label-off", for: id, text: label }),
    el("input", { class: "field", id, disabled: true, placeholder }),
  ]);
  replaceChildren(container, el("section", { class: "home-plan" }, [
    el("h2", { class: "home-plan-title", text: "Plan a new trip" }),
    field("home-where", "Where to?", "City and state, e.g. Portland, Maine"),
    field("home-dates", "Dates", "Choose dates"),
    el("p", { class: "home-note" }, [icon("alert", { size: 18 }), "Add a few pieces first so we can pack from your closet."]),
    el("button", { class: "btn", type: "button", disabled: true, "aria-disabled": "true" }, [el("span", { text: "Pack from my closet" })]),
  ]));
}

// C2: three tiles, the plan tile twice as wide.
function drawNoTrips(saved) {
  body.className = "tile-grid home-first-trip";
  replaceChildren(body, [closetTile(saved), addTile(), planTile("Plan your first trip", true)]);
}

// C3: the trip card leads, then the tiles.
function drawOneTrip(saved, trip) {
  body.className = "tile-grid tile-grid-feature";
  replaceChildren(body, [tripCard(trip), closetTile(saved), addTile(), planTile("Plan a new trip"), phonePlanButton()]);
}

// C4: "Your trips 4" with arrows, a row of cards, then the three tiles under it.
function drawManyTrips(saved, trips) {
  body.className = "home-trips";
  const row = el("div", { class: "trip-row" }, trips.map(tripCard));
  const previous = arrowButton("Previous trips", "left");
  const next = arrowButton("Next trips", "right");
  const dots = el("div", { class: "pager", "aria-hidden": "true" }, trips.map(() => el("span", { class: "pager-dot" })));

  const step = () => (row.firstElementChild?.offsetWidth || 380) + GRID_GAP;
  const slide = (direction) => {
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    row.scrollBy({ left: direction * step(), behavior: calm ? "auto" : "smooth" });
  };
  previous.addEventListener("click", () => slide(-1));
  next.addEventListener("click", () => slide(1));

  // Arrows switch off at the ends (and hide when everything fits); the long dot follows the card at the left edge.
  const sync = () => {
    const room = row.scrollWidth - row.clientWidth;
    const arrows = previous.parentElement;
    arrows.hidden = room <= GRID_GAP + 1;
    previous.disabled = row.scrollLeft <= 1;
    next.disabled = row.scrollLeft >= room - 1;
    const at = Math.min(trips.length - 1, Math.round(row.scrollLeft / step()));
    [...dots.children].forEach((dot, i) => (i === at ? dot.setAttribute("aria-current", "true") : dot.removeAttribute("aria-current")));
  };
  row.addEventListener("scroll", sync, { passive: true });
  window.addEventListener("resize", sync);

  replaceChildren(body, [
    el("div", { class: "home-trips-head" }, [
      el("h2", { class: "section-title" }, ["Your trips ", el("span", { class: "home-trips-count", text: String(trips.length) })]),
      el("div", { class: "home-arrows" }, [previous, next]),
    ]),
    row,
    dots,
    el("div", { class: "tile-grid tile-grid-home" }, [closetTile(saved), addTile(), planTile("Plan a new trip")]),
    phonePlanButton(),
  ]);
  sync();
}

// ---------- Pieces ----------

function arrowButton(label, direction) {
  return el("button", { class: "icon-btn", type: "button", "aria-label": label }, homeIcon(direction));
}

// "In 4 days". Today and "under way" are not in the mock-ups; these are the plain words for them.
function whenText(daysAway) {
  if (daysAway < 0) return "Under way";
  if (daysAway === 0) return "Today";
  return `In ${formatCount(daysAway, "day")}`;
}

// The weather kinds the API sends are rain, cold, mild and unknown (weather not loaded yet).
const SKY = { rain: "sky-rain", cold: "sky-cold", mild: "sky-mild", unknown: "sky-mild" };

function tripCard(trip) {
  const blobs = [1, 2, 3, 4].map(() => el("span", { class: "blob", "aria-hidden": "true" }));
  return el("a", { class: `trip-card sky ${SKY[trip.kind] || "sky-mild"}`, href: `/trip.html?id=${encodeURIComponent(trip.id)}` }, [
    ...blobs,
    el("span", { class: "trip-card-when", text: whenText(trip.days_away) }),
    el("span", { class: "trip-card-city", text: trip.place_label }),
    el("span", { class: "trip-card-meta" }, [formatDateRange(trip.start, trip.end), el("br"), trip.card_line]),
  ]);
}

function closetTile(saved) {
  return el("a", { class: "tile tile-closet", href: "/closet.html" }, [
    el("span", { class: "blob", "aria-hidden": "true" }),
    el("span", { class: "blob", "aria-hidden": "true" }),
    icon("hanger", { size: 34 }),
    el("span", {}, [el("span", { class: "tile-title", text: "Your closet" }), el("span", { class: "tile-sub", text: formatCount(saved, "piece") })]),
  ]);
}

function addTile() {
  return el("a", { class: "tile tile-add", href: "/add.html" }, [
    el("span", { class: "tile-icon" }, icon("plus")),
    el("span", {}, [el("span", { class: "tile-title", text: "Add pieces" }), el("span", { class: "tile-sub", text: "One photo each" })]),
  ]);
}

function planTile(title, large = false) {
  return el("a", { class: "tile tile-plan" + (large ? "" : " hide-on-phone"), href: "/plan.html" }, [
    el("span", { class: "tile-icon" }, icon("plus")),
    el("span", {}, [
      el("span", { class: "tile-title" + (large ? " tile-title-lg" : ""), text: title }),
      el("span", { class: "tile-sub", text: "Pick a city and dates. We'll pack from your closet." }),
    ]),
  ]);
}

// M4: on a phone the plan tile gives way to a full-width button under the tiles.
function phonePlanButton() {
  return el("a", { class: "btn btn-block home-phone-plan", href: "/plan.html" }, [icon("plus"), el("span", { text: "Plan a new trip" })]);
}

// Everything above is defined; now draw the page.
await load();
