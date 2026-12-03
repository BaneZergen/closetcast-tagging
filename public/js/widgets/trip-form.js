// trip-form.js: the "Plan a new trip" form (artboards G1 to G6, and the disabled one on C1).
//
//   mountTripForm(container, { closet, compact }) -> { destroy }
//     closet   {saved, drafts, needs_check} from startPage(); with saved 0 the form is disabled
//     compact  true on the home page: the form sits in its own card with the "Plan a new trip" title
//
// What it does: suggests cities while the user types (waits 250 ms after the last key and drops
// answers that arrive late), lets the user pick a date range on a calendar, says whether the
// weather will be a live forecast or typical, and on submit saves the trip and opens trip.html.

import { searchPlaces, createTrip } from "../api.js";
import { el, icon, ICONS, setWorking, isWorking } from "../ui.js";
import { createCalendar, addDays, formatShort } from "./calendar.js";

// The form's own stylesheet loads with the module, so pages need no extra <link>.
const css = new URL("../../css/widgets/trip-form.css", import.meta.url).href;
// Compare the resolved .href, because a page may link it with a relative path.
if (![...document.querySelectorAll('link[rel="stylesheet"]')].some((link) => link.href === css)) {
  document.head.appendChild(el("link", { rel: "stylesheet", href: css }));
}

// Icons the shared set does not have (paths copied from G1 and C1).
ICONS["tf-pin"] = { paths: ["M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.5C5 14.8 12 21 12 21z"], circles: [[12, 9.5, 2.5]] };
ICONS["tf-calendar"] = { paths: ["M3 10h18M8 3v4M16 3v4"] };
ICONS["tf-cloud"] = { paths: ["M7 18h10a4 4 0 0 0 .4-7.98A6 6 0 0 0 6.1 11 3.5 3.5 0 0 0 7 18z"],
  tint: { color: "var(--baby-blue)", paths: ["M7 18h10a4 4 0 0 0 .4-7.98A6 6 0 0 0 6.1 11 3.5 3.5 0 0 0 7 18z"] } };
ICONS["tf-clock"] = { paths: ["M12 7.5V12l3 2"], circles: [[12, 12, 9]], tint: { color: "var(--butter)", circles: [[12, 12, 9]] } };
ICONS["tf-info"] = { paths: ["M12 11v6M12 7.5v.5"], circles: [[12, 12, 9]] };

const SEARCH_DELAY_MS = 250;
const MAX_TRIP_DAYS = 30;       // the server refuses longer trips
const MAX_DAYS_AHEAD = 365;     // and trips that START more than a year away
const PHONE_QUERY = "(max-width: 759px)";
const NOT_FOUND_MESSAGE = "We couldn't find that city. Try adding the state.";
const US_ONLY_MESSAGE = "ClosetCast packs for US trips for now. Try a US city, like Seattle or Austin.";

// The calendar icon has a rounded rectangle, which icon() cannot draw, so it is added by hand.
function calendarIcon() {
  const svg = icon("tf-calendar");
  const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  for (const [k, v] of Object.entries({ x: 3, y: 5, width: 18, height: 16, rx: 3 })) rect.setAttribute(k, v);
  svg.prepend(rect);
  return svg;
}

export function mountTripForm(container, { closet, compact = false } = {}) {
  const closetEmpty = !closet || closet.saved === 0;
  const state = {
    place: null,         // the suggestion the user picked: {label, name, admin1, latitude, longitude, timezone, today, forecast_until}
    suggestions: [],
    active: 0,           // highlighted suggestion
    query: "",           // what the suggestions were fetched for
    searchId: 0,         // bumps on every search so late answers can be recognised
    timer: null,
    start: null, end: null,
    calendar: null,
    calendarOpen: false,
  };

  // ---------- Pieces of the form ----------

  const listId = "trip-city-list";
  const cityInput = el("input", {
    id: "trip-city", class: "field field-with-icon", name: "city", type: "text", autocomplete: "off",
    placeholder: "City and state, e.g. Portland, Maine",
    role: "combobox", "aria-autocomplete": "list", "aria-expanded": "false", "aria-controls": listId,
  });
  const cityList = el("ul", { id: listId, class: "listbox trip-suggestions", role: "listbox", "aria-label": "Cities", hidden: true });
  const cityError = el("div", { class: "trip-error-slot", "aria-live": "polite" });

  const datesInput = el("input", {
    id: "trip-dates", class: "field field-with-icon", name: "dates", type: "text", readonly: true,
    autocomplete: "off", placeholder: "Choose dates",
    "aria-haspopup": "dialog", "aria-expanded": "false",
  });
  const datesWrap = el("div", { class: "field-wrap trip-dates-wrap" }, [
    el("span", { class: "field-icon" }, [calendarIcon()]),
    datesInput,
  ]);
  const note = el("div", { class: "trip-note-slot", "aria-live": "polite" });

  const submit = el("button", {
    type: "submit", class: "btn btn-block", disabled: true, "aria-disabled": "true",
  }, [el("span", { text: "Pack from my closet" })]);
  const submitError = el("div", { class: "trip-error-slot", "aria-live": "polite" });

  // City and dates can be filled in anyway; only the button waits for saved pieces.
  // Uploaded but unsaved pieces (drafts) get their own line, since that is the easiest way to get stuck.
  const drafts = (closet && closet.drafts) || 0;
  const closetHint = closetEmpty
    ? el("div", { class: "trip-closet-callout" + (drafts ? " is-drafts" : "") }, [
        el("span", { class: "trip-callout-icon" }, [icon(drafts ? "alert" : "hanger", { size: 20 })]),
        el("div", { class: "trip-callout-text" }, [
          el("p", { class: "trip-callout-title",
            text: drafts ? `${drafts} ${drafts === 1 ? "piece" : "pieces"} waiting to be saved` : "Your closet is empty" }),
          el("p", { class: "trip-callout-sub",
            text: drafts ? "Save them first, then we can pack." : "Add a few pieces to pack from." }),
        ]),
        el("a", { class: "btn btn-sm trip-callout-btn", href: "/add.html" }, [el("span", { text: drafts ? "Finish saving" : "Add pieces" })]),
      ])
    : null;

  const form = el("form", { class: "trip-form" + (compact ? " trip-form-compact" : ""), novalidate: true }, [
    el("div", {}, [
      el("label", { class: "label", for: "trip-city", text: "Where to?" }),
      el("div", { class: "field-wrap" }, [el("span", { class: "field-icon" }, [icon("tf-pin")]), cityInput]),
      cityList,
      cityError,
    ]),
    el("div", {}, [
      el("label", { class: "label", for: "trip-dates", text: "Dates" }),
      datesWrap,
      note,
    ]),
    closetHint,
    submit,
    submitError,
  ]);
  if (compact) {
    // On the home page the form is a white card with its own title (C1).
    const card = el("section", { class: "trip-form-card" }, [el("h2", { class: "panel-title", text: "Plan a new trip" }), form]);
    container.replaceChildren(card);
  } else {
    container.replaceChildren(form);
  }

  // ---------- Small helpers ----------

  function showError(slot, message, { retry = null } = {}) {
    slot.replaceChildren();
    if (!message) return;
    const line = el("p", { class: "field-error", id: slot === cityError ? "trip-city-err" : "trip-submit-err" }, [
      icon("alert"), el("span", { text: message }),
    ]);
    if (retry) line.append(" ", el("button", { type: "button", class: "link link-strong", text: "Try again", on: { click: retry } }));
    slot.appendChild(line);
  }

  function setCityInvalid(on) {
    if (on) { cityInput.setAttribute("aria-invalid", "true"); cityInput.setAttribute("aria-describedby", "trip-city-err"); }
    else { cityInput.removeAttribute("aria-invalid"); cityInput.removeAttribute("aria-describedby"); }
  }

  // The button needs a city from the list, both dates, a closed calendar and a closet with pieces.
  function updateSubmit() {
    const ready = !closetEmpty && state.place && state.start && state.end && !state.calendarOpen;
    submit.disabled = !ready || isWorking(submit);
    submit.setAttribute("aria-disabled", String(!ready));
  }

  // "Live forecast" when the trip ends on or before the place's forecast_until date, else "Typical weather".
  function updateNote() {
    note.replaceChildren();
    if (!state.place || !state.start || !state.end) return;
    const live = state.end <= state.place.forecast_until;
    // One tinted line: an icon, a bold label, then a short explanation.
    note.appendChild(el("p", { class: "trip-note " + (live ? "is-live" : "is-typical") }, [
      icon(live ? "tf-cloud" : "tf-clock", { size: 18 }),
      el("span", {}, live
        ? [el("strong", { text: "Live forecast" }), " for these dates."]
        : [el("strong", { text: "Typical weather for now." }), " We'll update it 2 weeks before you go."]),
    ]));
  }

  function showDates() {
    datesInput.value = !state.start ? "" : state.end && state.end !== state.start
      ? `${formatShort(state.start)} to ${formatShort(state.end)}`
      : formatShort(state.start);   // while only the start is picked, or for a one-day trip
    updateNote();
    updateSubmit();
  }

  // ---------- City suggestions ----------

  function hideSuggestions() {
    cityList.replaceChildren();
    cityList.hidden = true;
    cityInput.setAttribute("aria-expanded", "false");
    cityInput.removeAttribute("aria-activedescendant");
  }

  // The part of the label the user already typed is bold (G6). Compared without case.
  function labelWithBold(label, typed) {
    let n = 0;
    while (n < label.length && n < typed.length && label[n].toLowerCase() === typed[n].toLowerCase()) n++;
    return n === 0 ? [label] : [el("b", { text: label.slice(0, n) }), label.slice(n)];
  }

  function drawSuggestions() {
    cityList.replaceChildren();
    state.suggestions.forEach((place, i) => {
      cityList.appendChild(el("li", {
        id: `trip-city-opt-${i}`, class: "listbox-option trip-suggestion", role: "option",
        "aria-selected": String(i === state.active),
        // mousedown, not click: it fires before the input loses focus
        on: { mousedown: (event) => { event.preventDefault(); choosePlace(place); },
              mousemove: () => { if (state.active !== i) { state.active = i; markActive(); } } },
      }, [icon("tf-pin", { size: 18 }), el("span", {}, labelWithBold(place.label, state.query))]));
    });
    cityList.hidden = state.suggestions.length === 0;
    cityInput.setAttribute("aria-expanded", String(!cityList.hidden));
    markActive();
  }

  function markActive() {
    [...cityList.children].forEach((item, i) => item.setAttribute("aria-selected", String(i === state.active)));
    if (cityList.hidden) return;
    cityInput.setAttribute("aria-activedescendant", `trip-city-opt-${state.active}`);
  }

  async function runSearch(text) {
    const id = ++state.searchId;
    state.query = text;
    try {
      const { places, outside_us: outsideUs } = await searchPlaces(text);
      if (id !== state.searchId) return;   // the user typed more since: this answer is old
      state.suggestions = places;
      state.active = 0;
      if (places.length === 0 && outsideUs) {
        // A real place, just not in the US: a friendly note, not an error.
        hideSuggestions();
        cityError.replaceChildren(el("p", { class: "trip-city-info" }, [icon("tf-info", { size: 18 }), el("span", { text: US_ONLY_MESSAGE })]));
        setCityInvalid(false);
      } else if (places.length === 0) {
        hideSuggestions();
        showError(cityError, NOT_FOUND_MESSAGE);
        setCityInvalid(true);
      } else {
        drawSuggestions();
      }
    } catch (error) {
      if (id !== state.searchId) return;
      hideSuggestions();
      showError(cityError, error.message, { retry: error.retry ? () => runSearch(text) : null });
      setCityInvalid(true);
    }
  }

  function onCityInput() {
    clearTimeout(state.timer);
    state.searchId++;                 // anything still on its way is now out of date
    state.suggestions = [];
    hideSuggestions();
    showError(cityError, "");
    setCityInvalid(false);
    if (state.place) { state.place = null; updateNote(); updateSubmit(); }   // typing again un-picks the city
    const text = cityInput.value.trim();
    if (text.length < 2) return;      // the server needs at least 2 characters
    state.timer = setTimeout(() => runSearch(text), SEARCH_DELAY_MS);
  }

  function choosePlace(place) {
    clearTimeout(state.timer);
    state.searchId++;
    state.place = place;
    cityInput.value = place.label;
    state.suggestions = [];
    hideSuggestions();
    showError(cityError, "");
    setCityInvalid(false);
    applyPlaceLimits();
    showDates();
  }

  // Days before "today" in the chosen city are not allowed. If the dates picked earlier are now too early, drop them.
  function applyPlaceLimits() {
    const limits = { min: state.place.today, max: addDays(state.place.today, MAX_DAYS_AHEAD) };
    ensureCalendar();
    state.calendar.setLimits(limits);
    if (state.start && (state.start < limits.min || state.start > limits.max)) {
      state.start = null; state.end = null;
      state.calendar.setRange(null, null);
    }
  }

  cityInput.addEventListener("input", onCityInput);
  cityInput.addEventListener("keydown", (event) => {
    if (cityList.hidden) return;
    const count = state.suggestions.length;
    if (event.key === "ArrowDown") { event.preventDefault(); state.active = (state.active + 1) % count; markActive(); }
    else if (event.key === "ArrowUp") { event.preventDefault(); state.active = (state.active + count - 1) % count; markActive(); }
    else if (event.key === "Enter") { event.preventDefault(); choosePlace(state.suggestions[state.active]); }
    else if (event.key === "Escape") { event.stopPropagation(); hideSuggestions(); }
  });
  cityInput.addEventListener("blur", () => {
    clearTimeout(state.timer);   // drop a search that is waiting or on its way, or its answer would reopen the list
    state.searchId++;
    hideSuggestions();
  });

  // ---------- Dates and the calendar ----------

  const phone = window.matchMedia(PHONE_QUERY);
  const compactCalendar = () => compact || phone.matches;   // one month on small screens

  // "Today" is the city's own date once a city is picked; before that, the browser's date.
  // Picking the city afterwards tightens the limits (applyPlaceLimits) and drops dates that no longer fit.
  function todayIso() {
    if (state.place) return state.place.today;
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  }

  function ensureCalendar() {
    if (state.calendar) return;
    state.calendar = createCalendar({
      min: todayIso(), max: addDays(todayIso(), MAX_DAYS_AHEAD),
      maxDays: MAX_TRIP_DAYS, months: compactCalendar() ? 1 : 2,
      onPick(start, end) {
        state.start = start; state.end = end;
        showDates();
      },
    });
    state.calendar.element.hidden = true;
    datesWrap.appendChild(state.calendar.element);
  }
  phone.addEventListener("change", () => state.calendar && state.calendar.setMonths(compactCalendar() ? 1 : 2));

  function openCalendar() {
    if (state.calendarOpen) return;
    ensureCalendar();                 // dates can come before the city
    state.calendarOpen = true;
    state.calendar.setRange(state.start, state.end);
    state.calendar.showMonthOf(state.start || todayIso());
    state.calendar.element.hidden = false;
    datesInput.setAttribute("aria-expanded", "true");
    document.addEventListener("pointerdown", onOutsidePointer, true);
    document.addEventListener("keydown", onEscape);
    updateSubmit();
  }

  function closeCalendar({ returnFocus = false } = {}) {
    if (!state.calendarOpen) return;
    state.calendarOpen = false;
    state.calendar.element.hidden = true;
    datesInput.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", onOutsidePointer, true);
    document.removeEventListener("keydown", onEscape);
    if (returnFocus) datesInput.focus();
    updateSubmit();
  }

  function onOutsidePointer(event) {
    if (!datesWrap.contains(event.target)) closeCalendar();
  }

  datesInput.addEventListener("click", () => (state.calendarOpen ? closeCalendar() : openCalendar()));
  datesInput.addEventListener("keydown", (event) => {
    if (["Enter", " ", "ArrowDown"].includes(event.key)) { event.preventDefault(); openCalendar(); }
  });
  function onEscape(event) {
    if (event.key === "Escape") closeCalendar({ returnFocus: true });
  }

  // ---------- Submit ----------

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (submit.disabled || isWorking(submit)) return;
    showError(submitError, "");
    setWorking(submit, true);
    try {
      const { trip } = await createTrip({ place: state.place, start: state.start, end: state.end });
      location.assign(`/trip.html?id=${encodeURIComponent(trip.id)}&new=1`);   // trip.html fetches the weather
    } catch (error) {
      showError(submitError, error.message);   // the button stays pressable: that is the retry
      setWorking(submit, false);
      updateSubmit();
    }
  });

  return {
    destroy() {
      document.removeEventListener("pointerdown", onOutsidePointer, true);
      document.removeEventListener("keydown", onEscape);
      clearTimeout(state.timer);
      container.replaceChildren();
    },
  };
}
