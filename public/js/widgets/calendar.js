// calendar.js: the two-month date-range calendar (G2) and the plain year-month-day arithmetic it needs.
//
// All dates here are "YYYY-MM-DD" strings. Nothing goes through the browser's local time zone:
// day maths uses Date.UTC, which has no time zone and no daylight-saving jumps.
// Because the strings are zero-padded, comparing them as text (a < b) compares them as dates.
//
//   createCalendar({ min, max, maxDays, months, onPick }) -> { element, setRange, setLimits, setMonths, showMonthOf }
//     min / max     first day, and last day a trip can START (strings); the end may pass max
//     maxDays       longest trip, in days (the end can be at most start + maxDays - 1)
//     months        1 or 2 months on screen
//     onPick(start, end)  called after every click; end is null after the first click of a range

import { el } from "../ui.js";

const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];
const WEEKDAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const DOW_LABELS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];

// ---------- Plain date arithmetic ----------

const pad = (n) => String(n).padStart(2, "0");
export const makeIso = (y, m, d) => `${y}-${pad(m)}-${pad(d)}`;   // m is 1 to 12

export function splitIso(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return { y, m, d };
}

// 0 = Sunday, for any date, in any time zone.
export function weekdayOf(iso) {
  const { y, m, d } = splitIso(iso);
  return new Date(Date.UTC(y, m - 1, d)).getUTCDay();
}

export function daysInMonth(y, m) {
  return new Date(Date.UTC(y, m, 0)).getUTCDate();   // day 0 of the next month = last day of this one
}

export function addDays(iso, n) {
  const { y, m, d } = splitIso(iso);
  const t = new Date(Date.UTC(y, m - 1, d + n));
  return makeIso(t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate());
}

// A month as a number, so "December 2026 + 1" is easy: year * 12 + (month - 1).
const monthIndex = (iso) => { const { y, m } = splitIso(iso); return y * 12 + (m - 1); };
const monthIndexParts = (index) => ({ y: Math.floor(index / 12), m: (index % 12) + 1 });

// "Wed, Dec 9" for the dates field.
export function formatShort(iso) {
  const { m, d } = splitIso(iso);
  return `${WEEKDAY_NAMES[weekdayOf(iso)].slice(0, 3)}, ${MONTH_NAMES[m - 1].slice(0, 3)} ${d}`;
}

// "Wednesday, December 9, 2026" for screen readers.
function formatLong(iso) {
  const { y, m, d } = splitIso(iso);
  return `${WEEKDAY_NAMES[weekdayOf(iso)]}, ${MONTH_NAMES[m - 1]} ${d}, ${y}`;
}

// ---------- The calendar ----------

function chevron(direction) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [k, v] of Object.entries({
    viewBox: "0 0 24 24", width: 18, height: 18, fill: "none", stroke: "currentColor",
    "stroke-width": 1.6, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true",
  })) svg.setAttribute(k, v);
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", direction === "left" ? "M15 6l-6 6 6 6" : "M9 6l6 6-6 6");
  svg.appendChild(path);
  return svg;
}

export function createCalendar({ min, max, maxDays = 30, months = 2, onPick }) {
  const state = { min, max, maxDays, months, start: null, end: null, hover: null, view: monthIndex(min) };

  const prev = el("button", { type: "button", class: "icon-btn icon-btn-field", "aria-label": "Previous month",
    on: { click: () => moveView(-1) } }, [chevron("left")]);
  const next = el("button", { type: "button", class: "icon-btn icon-btn-field", "aria-label": "Next month",
    on: { click: () => moveView(1) } }, [chevron("right")]);
  const monthsBox = el("div", { class: "cal-months" });
  const element = el("div", { class: "calendar", role: "dialog", "aria-label": "Choose dates" }, [
    el("div", { class: "cal-nav" }, [prev, next]),
    monthsBox,
  ]);

  function moveView(step) {
    state.view += step;
    draw();
  }

  // Which days can be clicked right now.
  function isDisabled(iso) {
    if (iso < state.min) return true;
    // With a start picked and no end yet, the end can be at most maxDays after it, even past `max`
    // (`max` limits the start only, like the server).
    if (state.start && !state.end) return iso > addDays(state.start, state.maxDays - 1);
    return iso > state.max;
  }

  // Airbnb-style range: a soft band runs from the start circle to the end circle.
  // The button draws the band; the inner span draws the circle.
  function dayButton(iso, dayNumber) {
    const button = el("button", {
      type: "button",
      class: "cal-day",
      "aria-label": formatLong(iso),
      dataset: { date: iso },
      disabled: isDisabled(iso),
      on: { click: () => pick(iso) },
    }, [el("span", { class: "cal-num", text: String(dayNumber) })]);
    const dow = weekdayOf(iso);
    if (dow === 0) button.classList.add("is-row-start");
    if (dow === 6) button.classList.add("is-row-end");
    return button;
  }

  // Marks the picked range, or while only the start is picked, a preview up to the day under the pointer.
  function paintRange() {
    const end = state.end || (state.hover && state.hover > state.start ? state.hover : null);
    const preview = !state.end && Boolean(end);
    for (const button of monthsBox.querySelectorAll(".cal-day")) {
      const iso = button.dataset.date;
      const isStart = iso === state.start;
      const isEnd = Boolean(end) && iso === end && end !== state.start;
      const picked = isStart || (isEnd && !preview);
      button.classList.toggle("is-start", isStart);
      button.classList.toggle("has-band", Boolean(isStart && end && end !== state.start));
      button.classList.toggle("is-end", isEnd);
      button.classList.toggle("is-range", Boolean(state.start && end && iso > state.start && iso < end));
      button.classList.toggle("is-preview", preview);
      button.setAttribute("aria-pressed", String(picked));
    }
  }

  monthsBox.addEventListener("pointerover", (event) => {
    const day = event.target.closest?.(".cal-day");
    if (!day || day.disabled || !state.start || state.end) return;
    state.hover = day.dataset.date;
    paintRange();
  });
  monthsBox.addEventListener("pointerleave", () => {
    if (!state.hover) return;
    state.hover = null;
    paintRange();
  });

  function monthBlock(index) {
    const { y, m } = monthIndexParts(index);
    const grid = el("div", { class: "cal-grid" }, DOW_LABELS.map((label) => el("span", { class: "cal-dow", text: label })));
    const blanks = weekdayOf(makeIso(y, m, 1));
    for (let i = 0; i < blanks; i++) grid.appendChild(el("span"));
    for (let d = 1; d <= daysInMonth(y, m); d++) grid.appendChild(dayButton(makeIso(y, m, d), d));
    return el("div", {}, [el("p", { class: "cal-title", text: `${MONTH_NAMES[m - 1]} ${y}` }), grid]);
  }

  function draw() {
    const first = monthIndex(state.min);
    let last = monthIndex(state.max);
    // A trip that runs past `max` needs its later days to be reachable with the Next arrow.
    if (state.start) last = Math.max(last, monthIndex(state.end || addDays(state.start, state.maxDays - 1)));
    state.view = Math.max(first, Math.min(state.view, last));
    prev.disabled = state.view <= first;
    next.disabled = state.view + state.months - 1 >= last;
    monthsBox.replaceChildren();
    for (let i = 0; i < state.months; i++) monthsBox.appendChild(monthBlock(state.view + i));
    monthsBox.style.gridTemplateColumns = state.months === 1 ? "minmax(0, 1fr)" : "";
    paintRange();
  }

  // Click 1 sets the start, click 2 the end. A click before the start begins again. A third click begins again.
  function pick(iso) {
    state.hover = null;
    if (!state.start || state.end || iso < state.start) {
      state.start = iso;
      state.end = null;
    } else {
      state.end = iso;   // same day as the start makes a one-day trip
    }
    draw();
    // draw() rebuilt the buttons, so put keyboard focus back on the day that was picked
    monthsBox.querySelector(`[data-date="${iso}"]`)?.focus();
    onPick(state.start, state.end);
  }

  draw();
  return {
    element,
    // The form calls this when it already knows the dates (or clears them).
    setRange(start, end) { state.start = start; state.end = end; draw(); },
    setLimits({ min: newMin, max: newMax }) { state.min = newMin; state.max = newMax; draw(); },
    setMonths(count) { state.months = count; draw(); },
    showMonthOf(iso) { state.view = monthIndex(iso); draw(); },
  };
}
