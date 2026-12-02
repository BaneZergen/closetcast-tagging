// Trip page (trip.html?id=...): loading (H1), weather unavailable (H2), the results (I1 to I11, M3)
// and, through trip-actions.js, everything the user can do on the list (I12 to I23).
//
// This module owns the trip on screen:
//   getTrip()          the trip object on screen (null before it loads)
//   setTrip(trip)      store a trip from any API answer and redraw the page
//   reload()           GET /api/trips/{id} (no weather call), then redraw
//   tripId             the id from the address
//   actions            click handlers by data-action name: actions.tick = ({trip, pieceId, button, event}) => ...
// Every packing row has data-piece-id; a click on any [data-action] inside the page calls actions[name].

import { startPage } from "../shell.js";
import { getTrip as fetchTrip, refreshTrip } from "../api.js";
import { replaceChildren, setWorking, isWorking, toast } from "../ui.js";
import { drawLoading, drawUnavailable, drawProblem, drawSkeleton, drawTrip, drawDays, firstDayOf } from "./trip-view.js";
import { wireActions } from "./trip-actions.js";

const main = document.getElementById("main");
const params = new URLSearchParams(location.search);
export const tripId = params.get("id") || "";
const isNew = params.get("new") === "1";

const state = { trip: null, dayPage: 0, daySize: 0, pieceCount: 0 };
export const actions = {};

export const getTrip = () => state.trip;

export function setTrip(trip) {
  state.trip = trip;
  document.title = `${trip.city_name} trip · closetcast`;
  draw();
}

export async function reload() {
  const stamp = startRequest();
  const { trip } = await fetchTrip(tripId);
  if (isLatest(stamp)) setTrip(trip);
  return trip;
}

// Answers can come back out of order (two quick ticks, or a tick while the opening refresh is
// still out). Each request takes a number, and only the newest one's answer is drawn.
let requestCount = 0;
export const startRequest = () => ++requestCount;
export const isLatest = (stamp) => stamp === requestCount;

// ---------- Drawing ----------

// Days per page follow the window so each card stays about 150px wide or more:
// 7 at 1400px and up (I9), 6 on a smaller laptop, 5 on a tablet, 3 on a phone (M3).
const phone = matchMedia("(max-width: 759px)");
const narrow = matchMedia("(max-width: 1199px)");
const laptop = matchMedia("(max-width: 1399px)");
const daysPerPage = () => (phone.matches ? 3 : narrow.matches ? 5 : laptop.matches ? 6 : 7);

function daysNode() {
  const size = daysPerPage();
  const lastPage = Math.max(0, Math.ceil(state.trip.days.length / size) - 1);
  state.dayPage = Math.min(state.dayPage, lastPage);
  state.daySize = size;
  return drawDays(state.trip, { page: state.dayPage, size, onPage: showDayPage });
}

function draw() {
  const view = drawTrip(state.trip, { days: daysNode() });
  // Fade in only the first time; a redraw of a page already on screen should not flash.
  if (main.querySelector(".trip-view")) view.classList.remove("fade-in");
  const focus = focusedButton();
  replaceChildren(main, view);
  restoreFocus(focus);
}

// A redraw replaces every node, so keyboard focus would fall back to the page top.
// Remember which button had it (by its action and piece) and focus the new copy.
function focusedButton() {
  const active = document.activeElement;
  if (!active || !main.contains(active) || !active.dataset.action) return null;
  return { action: active.dataset.action, pieceId: active.closest("[data-piece-id]")?.dataset.pieceId || "" };
}

function restoreFocus(focus) {
  if (!focus) return;
  const row = focus.pieceId ? main.querySelector(`[data-piece-id="${CSS.escape(focus.pieceId)}"]`) : main;
  const target = row?.querySelector(`[data-action="${CSS.escape(focus.action)}"]`);
  // Focus without scrolling, so the page does not jump; the add button is the fallback for a removed row.
  (target || main.querySelector('[data-action="add-piece"]'))?.focus({ preventScroll: true });
}

// Paging swaps only the day cards and keeps focus on the arrows: on the pressed one,
// or on the other one when the pressed one is now switched off (first or last page).
function showDayPage(page) {
  const label = document.activeElement?.getAttribute("aria-label");
  state.dayPage = page;
  main.querySelector(".trip-days").replaceWith(daysNode());
  if (!label) return;
  const buttons = [...main.querySelectorAll(".day-pager-btn")];
  const pressed = buttons.find((button) => button.getAttribute("aria-label") === label);
  const target = pressed && !pressed.disabled ? pressed : buttons.find((button) => !button.disabled);
  target?.focus();
}

// On a resize, keep the first day on screen in view instead of the page number.
function redrawDays() {
  const node = state.trip && main.querySelector(".trip-days");
  if (!node) return;
  const firstShown = firstDayOf(state.dayPage, state.daySize, state.trip.days.length);
  state.dayPage = Math.floor(firstShown / daysPerPage());
  node.replaceWith(daysNode());
}
[phone, narrow, laptop].forEach((query) => query.addEventListener("change", redrawDays));

// One listener for every action button; trip-actions.js fills in `actions`.
main.addEventListener("click", (event) => {
  const button = event.target.closest("[data-action]");
  if (!button || !main.contains(button) || !state.trip) return;
  const handler = actions[button.dataset.action];
  if (!handler) return;
  const row = button.closest("[data-piece-id]");
  handler({ trip: state.trip, pieceId: button.dataset.pieceId || row?.dataset.pieceId || null, button, event });
});

// ---------- Loading ----------

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function showUnavailable() {
  document.title = "Trip · closetcast";
  replaceChildren(main, drawUnavailable({ onRetry: retryUnavailable }));
}

// No answer at all: a dropped request (0) or a gateway page such as Vercel's 504 timeout.
// backend_api.md says these count as "weather unavailable" (H2), not as an error to show.
const noAnswer = (error) => error.status === 0 || error.status >= 502;

// The problem box's "Try again" waits too, and ignores a second press (keyboard Enter still fires
// on a working button, because setWorking only blocks the mouse).
function showProblem(error, onRetry) {
  replaceChildren(main, drawProblem(error, { onRetry: (button) => {
    if (isWorking(button)) return;
    setWorking(button, true);
    onRetry();
  } }));
}

// H2 "Try again": the button waits, then the results replace the screen, or H2 stays.
async function retryUnavailable(button) {
  if (isWorking(button)) return;   // a second Enter or Space while waiting
  setWorking(button, true);
  try {
    const { trip } = await refreshTrip(tripId);
    if (trip.weather_status === "ready") { setTrip(trip); return; }
  } catch (error) {
    // No answer at all (timeout, non-JSON page) is the same as "unavailable"; anything else says why.
    if (!noAnswer(error)) toast(error.message, { error: true });
  }
  setWorking(button, false);
}

// H1 while the first weather is fetched. No answer at all counts as H2 (backend_api.md).
async function loadWithScreen(trip) {
  const screen = drawLoading({ cityName: trip.city_name, pieceCount: state.pieceCount });
  document.body.append(screen);
  try {
    // A short minimum so the screen does not flash, long enough for its second line (at 500 ms) to show.
    const [answer] = await Promise.all([refreshTrip(tripId), wait(1000)]);
    if (isNew) history.replaceState(null, "", "trip.html?id=" + encodeURIComponent(tripId));
    if (answer.trip.weather_status === "ready") setTrip(answer.trip);
    else showUnavailable();
  } catch (error) {
    if (noAnswer(error)) showUnavailable();
    else showProblem(error, () => loadWithScreen(trip));
  } finally {
    screen.remove();
  }
}

// A trip that already has weather is drawn at once; refresh then updates it in place.
async function refreshQuietly() {
  const stamp = startRequest();
  try {
    const { trip } = await refreshTrip(tripId);
    // Redraw only when something changed, so a page the user is already using is left alone.
    // An action sent while this was out wins: its answer is newer.
    if (!isLatest(stamp)) return;
    if (trip.weather_status === "ready" && JSON.stringify(trip) !== JSON.stringify(state.trip)) setTrip(trip);
  } catch (error) {
    toast(error.message, { error: true, undo: error.retry ? refreshQuietly : null, undoLabel: "Try again" });
  }
}

async function start() {
  replaceChildren(main, drawSkeleton());
  const { closet } = await startPage();
  state.pieceCount = closet.saved;
  if (!tripId) { location.replace("/index.html"); return; }
  await openTrip();
}

async function openTrip() {
  let trip;
  try {
    ({ trip } = await fetchTrip(tripId));
  } catch (error) {
    showProblem(error, () => { replaceChildren(main, drawSkeleton()); openTrip(); });
    return;
  }
  // The contract: always refresh on open; H1 only for a new trip or one with no weather yet.
  if (isNew || trip.weather_status !== "ready") {
    await loadWithScreen(trip);
  } else {
    setTrip(trip);
    refreshQuietly();
  }
}

wireActions({ main, actions, getTrip, setTrip, reload, tripId, startRequest, isLatest });
start();
