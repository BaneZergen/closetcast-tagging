// trip-view.js: draws the trip page (H1, H2, I1 to I11, M3) from a trip object.
// Every function here only builds nodes; nothing calls the API. trip.js owns the data.
//
//   drawLoading({cityName, pieceCount})     H1 full-page loading screen
//   drawUnavailable({onRetry})              H2 "Couldn't get the weather right now."
//   drawProblem(error, {onRetry})           any other failure, with the API's message
//   drawSkeleton()                          placeholder shapes while the trip loads
//   drawTrip(trip, {days})                  the whole results page
//   drawDays(trip, {page, size, onPage})    the day cards, paged on long trips
//
// Buttons carry data-action (tick, details, swap, remove, add-piece, i-have-one, fix-tag,
// delete-trip, forecast-keep, forecast-remove); trip-actions.js handles them.
// Packing rows carry data-piece-id.

import { el, icon, ICONS, formatDay, formatTemp, formatRain, formatCount } from "../ui.js";

// Icons from the trip artboards. Added to the shared table (fixed strings, never API data)
// so icon() can draw them; the "trip-" prefix keeps them apart from other pages' icons.
Object.assign(ICONS, {
  "trip-back": { paths: ["M15 6l-6 6 6 6"] },
  "trip-next": { paths: ["M9 6l6 6-6 6"] },
  "trip-dots": { circles: [[5, 12, 1.2], [12, 12, 1.2], [19, 12, 1.2]] },
  "trip-info": { paths: ["M12 11v6M12 7.5v.5"], circles: [[12, 12, 9]] },
  "trip-cloud": { paths: ["M7 18a4 4 0 0 1-.6-8A6 6 0 0 1 18 9.5a3.5 3.5 0 0 1-.5 8.5z"],
    tint: { color: "var(--mint)", paths: ["M7 18a4 4 0 0 1-.6-8A6 6 0 0 1 18 9.5a3.5 3.5 0 0 1-.5 8.5z"] } },
  "trip-rain": { paths: ["M7 15a4 4 0 0 1-.6-8A6 6 0 0 1 18 6.5a3.5 3.5 0 0 1-.5 8.5z", "M8 18l-1 3M12 18l-1 3M16 18l-1 3"],
    tint: { color: "var(--baby-blue)", paths: ["M7 15a4 4 0 0 1-.6-8A6 6 0 0 1 18 6.5a3.5 3.5 0 0 1-.5 8.5z"] } },
  "trip-snow": { paths: ["M12 3v18M4.2 7.5l15.6 9M4.2 16.5l15.6-9"] },
  // Cold nights use a chilly-wind glyph: below 40°F is cold, not snow.
  "trip-wind": { paths: ["M3 8.5h10.5a2.75 2.75 0 1 0-2.75-2.75", "M3 12.5h15.5a2.75 2.75 0 1 1-2.75 2.75", "M3 16.5h7"],
    tint: { color: "var(--lavender)", circles: [[16, 7, 5]] } },
  "trip-sun": { paths: ["M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"], circles: [[12, 12, 4]],
    tint: { color: "var(--butter)", circles: [[12, 12, 4]] } },
  "trip-thermo": { paths: ["M10 14.5V5a2 2 0 0 1 4 0v9.5a4 4 0 1 1-4 0z"], tint: { color: "var(--lavender)", circles: [[12, 18, 3.2]] } },
  "trip-umbrella": { paths: ["M4 12a8 8 0 0 1 16 0z", "M12 12v6a2 2 0 0 0 4 0"], tint: { color: "var(--baby-blue)", paths: ["M4 12a8 8 0 0 1 16 0z"] } },
  "trip-tag": { paths: ["M3 12V4h8l10 10-8 8z"], circles: [[7.5, 8.5, 1.3]] },
  "trip-photo": { width: 1.5, paths: ["M6 4h12a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3z", "M21 16l-5-5-9 9"], circles: [[9, 10, 2]] },
  "trip-swap": { paths: ["M7 4L4 7l3 3", "M4 7h13a3 3 0 0 1 3 3v1", "M17 20l3-3-3-3", "M20 17H7a3 3 0 0 1-3-3v-1"] },
});

// The list headings, in the order the API sorts items. "other" and "" (no type yet) are Accessories.
const GROUPS = [
  { title: "Outerwear", groups: ["outerwear"] },
  { title: "Tops", groups: ["top"] },
  { title: "Bottoms", groups: ["bottom"] },
  { title: "Shoes", groups: ["shoes"] },
  { title: "Accessories", groups: ["other", ""] },
];

// Example products for "Or get one". There is no product backend: shown as a static example.
// Example suggestions until a retailer is connected (labeled "Example" on the card).
// Prices checked Dec 2, 2026: Arc'teryx via REI, Uniqlo on uniqlo.com (a limited-time price).
const EXAMPLE_PRODUCTS = {
  rain: { brand: "Arc'teryx", name: "Beta Jacket", note: "Gore-Tex, fully waterproof", price: "$400", photo: "/img/products/rain.jpg" },
  cold: { brand: "Uniqlo", name: "Hybrid Down Parka", note: "Warm down fill", price: "$149.90", photo: "/img/products/cold.jpg" },
};

// "Wed Feb 3, Fri Feb 5, Sat Feb 6" -> "Wed and Fri–Sat"; all trip days -> "every day".
// The trip header already shows the dates, so weekdays are enough here.
function friendlyDays(message, days) {
  const index = days.map((day) => String(message).includes(day.label));
  const picked = index.map((hit, i) => (hit ? i : -1)).filter((i) => i >= 0);
  if (!picked.length) return null;
  if (picked.length === days.length && days.length > 1) return "every day";
  const day = (i) => days[i].label.split(" ")[0];
  const runs = [];
  for (const i of picked) {
    const last = runs[runs.length - 1];
    if (last && i === last[1] + 1) last[1] = i; else runs.push([i, i]);
  }
  const parts = runs.map(([a, b]) => (a === b ? day(a) : `${day(a)}–${day(b)}`));
  const list = parts.length === 1 ? parts[0] : parts.slice(0, -1).join(", ") + " and " + parts[parts.length - 1];
  return "on " + list;
}

function alertWhen(alert, days) {
  const message = String(alert.message || "");
  const typical = message.includes("common");
  const when = friendlyDays(message, days || []);
  if (!when) return message.split(", but")[0].replace(/\.$/, "") + ".";
  if (alert.type === "cold") return (typical ? "Cold nights are common " : "Nights below 40°F ") + when + ".";
  return (typical ? "Rain is common " : "Rain expected ") + when + ".";
}
const ALERT_TITLES = { rain: "No rain jacket in your closet", cold: "No warm coat in your closet" };

const NO_NAME = "a piece without a name";   // backend_api.md: shown when a piece's name is ""
const blobs = () => [1, 2, 3, 4].map(() => el("span", { class: "blob", "aria-hidden": "true" }));

// "2026-12-09" -> "Wed, Dec 9"
const longDay = (iso) => formatDay(iso).replace(" ", ", ");

// The header colour: rain wins, then cold, otherwise mild (I1, I4, I6, I7).
function skyOf(trip) {
  const kinds = trip.days.map((day) => day.kind);
  if (kinds.includes("rain")) return "sky-rain";
  if (kinds.includes("cold")) return "sky-cold";
  return "sky-mild";
}

// ---------- H1: loading ----------

export function drawLoading({ cityName, pieceCount }) {
  const second = el("p", { class: "trip-loading-line is-second", "aria-hidden": "true",
    text: `Picking from your ${pieceCount} pieces...` });
  const fill = el("div", { class: "trip-loading-fill" });
  const screen = el("section", { class: "trip-loading sky sky-rain" }, [
    blobs(),
    el("span", { class: "trip-loading-glow", "aria-hidden": "true" }),
    el("div", { class: "trip-loading-head" }, [
      el("a", { class: "logo", href: "/index.html" }, [icon("logo"), el("span", { text: "closetcast" })]),
    ]),
    el("div", { class: "trip-loading-body" }, [
      el("p", { class: "trip-loading-city", text: cityName }),
      el("p", { class: "trip-loading-line", role: "status", text: `Checking the weather in ${cityName}...` }),
      second,
      el("div", { class: "trip-loading-bar", "aria-hidden": "true" }, fill),
    ]),
  ]);
  // The API answers in one call, so the second line and the bar are timed here (backend_api.md section 4).
  second.style.visibility = "hidden";   // keeps its space, so nothing jumps when it shows
  fill.style.width = "15%";
  setTimeout(() => { second.style.visibility = ""; fill.style.width = "45%"; }, 500);
  setTimeout(() => { fill.style.width = "75%"; }, 3000);
  return screen;
}

// ---------- H2: weather unavailable, and other failures ----------

export function drawUnavailable({ onRetry }) {
  const retry = el("button", { class: "btn", type: "button", on: { click: () => onRetry(retry) } },
    el("span", { text: "Try again" }));
  return el("div", { class: "trip-unavailable fade-in" }, [
    [1, 2, 3].map(() => el("span", { class: "auth-blob", "aria-hidden": "true" })),
    el("div", { class: "trip-unavailable-body" }, [
      el("span", { class: "trip-unavailable-icon" }, icon("trip-cloud", { size: 34 })),
      el("h1", { class: "trip-unavailable-title", text: "Couldn't get the weather right now." }),
      el("p", { class: "trip-unavailable-text", text: "Your trip is saved. Try again in a moment." }),
      el("div", { class: "trip-unavailable-actions" }, [
        retry,
        el("a", { class: "btn btn-secondary", href: "/index.html" }, el("span", { text: "Back to home" })),
      ]),
    ]),
  ]);
}

// A failure with no artboard (trip not found, server error): the API's text, Try again when retry is true.
export function drawProblem(error, { onRetry }) {
  const retry = error.retry
    ? el("button", { class: "btn btn-sm", type: "button", on: { click: () => onRetry(retry) } }, el("span", { text: "Try again" }))
    : null;
  return el("div", { class: "trip-problem fade-in" }, [
    el("p", { class: "error-box", role: "alert" }, [icon("alert"), el("span", { text: error.message })]),
    el("div", { class: "trip-problem-actions" }, [
      retry,
      el("a", { class: "btn btn-secondary btn-sm", href: "/index.html" }, el("span", { text: "Back to home" })),
    ]),
  ]);
}

export function drawSkeleton() {
  return el("div", { class: "trip-skeleton", "aria-hidden": "true" }, [
    el("div", { class: "skeleton trip-skeleton-nav" }),
    el("div", { class: "skeleton-tile trip-skeleton-header" }),
    el("div", { class: "skeleton trip-skeleton-title" }),
    el("div", { class: "trip-skeleton-rows" }, Array.from({ length: 6 }, () => el("div", { class: "skeleton trip-skeleton-row" }))),
  ]);
}

// ---------- I1 to I11: the results page ----------

// days: the node from drawDays, so trip.js can swap it on its own when the user pages.
export function drawTrip(trip, { days }) {
  const hasAlerts = trip.alerts.length > 0;
  return el("div", { class: "trip-view fade-in" }, [
    drawNav(),
    drawHeader(trip, days),
    el("div", { class: "trip-layout" + (hasAlerts ? " has-alerts" : "") }, [
      hasAlerts ? el("div", { class: "trip-alerts" }, trip.alerts.map((alert) => drawAlert(alert, trip.days))) : null,
      drawList(trip),
    ]),
    el("p", { class: "trip-credit" }, el("a", { href: "https://open-meteo.com/", rel: "noopener", target: "_blank", text: trip.attribution })),
  ]);
}

function drawNav() {
  return el("div", { class: "trip-nav" }, [
    el("a", { class: "trip-home", href: "/index.html" }, [icon("trip-back", { size: 18 }), el("span", { text: "Home" })]),
    // Opens the I13 menu, whose only item is "Delete trip".
    el("button", { class: "icon-btn", type: "button", "aria-label": "Trip options", "aria-expanded": "false",
      dataset: { action: "delete-trip" } }, icon("trip-dots")),
  ]);
}

function drawHeader(trip, days) {
  const typical = trip.source === "typical";
  return el("section", { class: `trip-header sky ${skyOf(trip)}` }, [
    blobs(),
    el("div", { class: "trip-header-info" }, [
      el("div", { class: "trip-header-text" }, [
        el("h1", { class: "trip-title", text: trip.place_label }),
        trip.summary ? el("p", { class: "trip-summary", text: trip.summary }) : null,
        el("p", { class: "trip-dates", text: `${longDay(trip.start)} to ${longDay(trip.end)}` }),
        el("p", { class: "trip-caveat" }, [
          icon("trip-info", { size: 18 }),
          typical
            ? el("span", {}, [el("strong", { text: "No forecast yet, so this is typical weather for these dates." }), " We'll update it about 2 weeks before you leave."])
            : el("span", { text: "Forecasts can change. We check again every time you open this trip." }),
        ]),
      ]),
      el("div", { class: "trip-badges" }, el("span", { class: "badge badge-sky", text: typical ? "Typical weather" : "Live forecast" })),
    ]),
    days,
  ]);
}

// ---------- Day cards ----------

const DAY_ICON = { rain: "trip-rain", cold: "trip-wind", mild: "trip-sun", cool: "trip-cloud" };

function drawDay(day, typical) {
  const kind = DAY_ICON[day.kind] ? day.kind : "cool";
  return el("div", { class: `day-card is-${kind}` }, [
    el("p", { class: "day-date", text: day.label }),
    el("div", { class: "day-cond" }, [
      el("span", { class: "day-icon", "aria-hidden": "true" }, icon(DAY_ICON[kind])),
      el("span", { text: day.status }),
    ]),
    el("p", { class: "day-high", text: formatTemp(day.high_f, { typical }) }),
    el("p", { class: "day-low", text: formatTemp(day.low_f, { typical }) }),
    day.rain_in !== null && day.rain_in !== undefined ? el("p", { class: "day-rain", text: formatRain(day.rain_in) }) : null,
    day.rain_note ? el("p", { class: "day-note", text: day.rain_note }) : null,
  ]);
}

// Short trips show every day (I1, I6). Longer ones page `size` days at a time (I9: "Days 1 to 7 of 10").
// The last page is filled from the end ("Days 8 to 10 of 10"), so every page has `size` cards of equal width.
export const firstDayOf = (page, size, total) => Math.max(0, Math.min(page * size, total - size));

export function drawDays(trip, { page = 0, size = 7, onPage }) {
  const typical = trip.source === "typical";
  const total = trip.days.length;
  if (total <= size) {
    // Typical-weather tiles are wider so "Rain in 2 of the last 5 years" fits on one line.
    const tileWidth = typical ? 236 : 190;
    return el("div", { class: "day-strip trip-days", style: {
      gridTemplateColumns: `repeat(${total}, minmax(0, 1fr))`, maxWidth: `${total * tileWidth}px` } },
      trip.days.map((day) => drawDay(day, typical)));
  }
  const first = firstDayOf(page, size, total);
  const shown = trip.days.slice(first, first + size);
  const last = first + shown.length;
  // One grid: arrows either side of the cards on wide screens, beside the note on a phone (trip.css).
  return el("div", { class: "trip-days day-pager" }, [
    el("button", { class: "icon-btn day-pager-btn is-prev", type: "button", "aria-label": "Earlier days",
      disabled: page === 0, on: { click: () => onPage(page - 1) } }, icon("trip-back", { size: 18 })),
    el("div", { class: "day-strip", style: { gridTemplateColumns: `repeat(${size}, minmax(0, 1fr))` } },
      shown.map((day) => drawDay(day, typical))),
    el("button", { class: "icon-btn day-pager-btn is-next", type: "button", "aria-label": "More days",
      disabled: last >= total, on: { click: () => onPage(page + 1) } }, icon("trip-next", { size: 18 })),
  ]);
}

// ---------- Alert cards ----------

function drawAlert(alert, days = []) {
  if (alert.type === "check_label") {
    // I3: the softer lavender note, no product.
    return el("section", { class: "note-card" }, [
      icon("trip-tag"),
      el("div", {}, [
        el("p", { class: "note-text", text: alert.message }),
        el("button", { class: "note-link", type: "button", text: "Fix its tag",
          dataset: { action: "fix-tag", pieceId: alert.piece_id || "" } }),
      ]),
    ]);
  }
  const product = EXAMPLE_PRODUCTS[alert.type] || EXAMPLE_PRODUCTS.rain;
  // A short title, then when it matters: "Rain expected on Thu and Sat–Sun."
  return el("section", { class: "alert-card alert-card-v2" }, [
    el("div", { class: "alert-head" }, [
      // Same icon and tint as that day's weather tile: rain cloud (blue) or cold night (lavender).
      el("div", { class: "alert-icon " + (alert.type === "cold" ? "is-cold" : "is-rain") }, icon(alert.type === "cold" ? "trip-wind" : "trip-rain")),
      el("div", {}, [
        el("p", { class: "alert-title", text: ALERT_TITLES[alert.type] || "Something is missing" }),
        el("p", { class: "alert-when", text: alertWhen(alert, days) }),
      ]),
    ]),
    el("button", { class: "btn btn-secondary btn-sm alert-have", type: "button",
      title: "Pick it from your closet, or upload a photo of it.",
      dataset: { action: "i-have-one", alert: alert.type } }, el("span", { text: "I have one" })),
    el("div", { class: "alert-shop" }, [
      el("p", { class: "alert-shop-label" }, ["Or get one ", el("span", { class: "alert-example", text: "Example" })]),
      el("div", { class: "alert-product" }, [
        el("img", { class: "alert-product-photo", src: product.photo, alt: `${product.brand} ${product.name}` }),
        el("div", { class: "alert-product-text" }, [
          el("span", { class: "alert-brand", text: product.brand }),
          el("span", { class: "alert-shop-name", text: product.name }),
          el("span", { class: "alert-note", text: product.note }),
        ]),
        el("div", { class: "alert-product-buy" }, [
          el("span", { class: "alert-price", text: product.price }),
          // A static example: no link until there is a real product.
          el("span", { class: "btn btn-secondary btn-sm alert-see", "aria-disabled": "true" }, el("span", { text: "See it" })),
        ]),
      ]),
    ]),
  ]);
}

// ---------- Packing list ----------

function drawList(trip) {
  return el("div", { class: "trip-list" }, [
    trip.forecast_change ? drawForecastChange(trip.forecast_change) : null,
    el("div", { class: "list-head" }, [
      el("div", { class: "list-head-title" }, [
        el("h2", { class: "section-title", text: "From your closet" }),
        el("span", { class: "badge badge-count", text: formatCount(trip.counts.pieces, "piece") }),
      ]),
      el("button", { class: "btn btn-secondary btn-sm trip-add-btn", type: "button", dataset: { action: "add-piece" } }, [
        icon("plus"),
        el("span", { class: "on-wide", text: "Add a piece" }),
        el("span", { class: "on-phone", text: "Add" }),
      ]),
    ]),
    el("p", { class: "trip-list-hint" }, [
      el("span", { class: "on-wide", text: "Tick pieces as you pack. Select one to see why it's packed, swap it or remove it." }),
      el("span", { class: "on-phone", text: "Tick pieces as you pack. Tap one to see why it's packed, swap it or remove it." }),
    ]),
    trip.counts.packed > 0 ? drawProgress(trip.counts) : null,
    GROUPS.map((group) => drawGroup(group, trip.items.filter((item) => group.groups.includes(item.group)))),
    trip.skipped.length ? drawSkipped(trip.skipped) : null,
    // One notice at a time: the untagged pieces may be the missing tops, bottoms or shoes.
    trip.basics_message && !trip.skipped.length ? drawBasics(trip.basics_message) : null,
  ]);
}

// I23: "5 of 8 packed" and a bar, once something is ticked. "All packed" at the end (P1).
function drawProgress({ pieces, packed }) {
  const percent = pieces ? Math.round((100 * packed) / pieces) : 0;
  return el("div", { class: "trip-progress" }, [
    el("span", { class: "trip-progress-label", text: packed >= pieces ? "All packed" : `${packed} of ${pieces} packed` }),
    el("div", { class: "progress-track trip-progress-track", role: "progressbar", "aria-label": "Packed",
      "aria-valuemin": "0", "aria-valuemax": String(pieces), "aria-valuenow": String(packed) },
      el("div", { class: "progress-fill", style: { width: `${percent}%` } })),
  ]);
}

function drawGroup(group, items) {
  if (!items.length) return null;
  return [
    el("h3", { class: "packing-group-title", text: group.title }),
    el("ul", { class: "packing-list" }, items.map(drawRow)),
  ];
}

function drawRow(item) {
  const name = item.name || NO_NAME;
  return el("li", { class: "packing-row" + (item.packed ? " is-packed" : ""),
    dataset: { pieceId: item.piece_id, action: "details" } }, [
    el("button", { class: "tick", type: "button", "aria-label": "Packed", "aria-pressed": String(item.packed),
      title: "Mark as packed", dataset: { action: "tick" } }, icon("check")),
    // The row opens the details panel (I14); this part is the keyboard way in (Enter or Space).
    el("div", { class: "packing-main", role: "button", tabindex: "0", "aria-haspopup": "dialog", dataset: { action: "details" } }, [
      drawPhoto(item, name),
      el("div", { class: "packing-text" }, [
        el("p", { class: "packing-name", text: name }),
        drawReason(item),
      ]),
    ]),
    el("div", { class: "packing-actions" }, [
      el("button", { class: "icon-btn icon-btn-field icon-btn-sm", type: "button", "aria-label": `Swap ${name}`,
        "data-tip": "Swap", dataset: { action: "swap" } }, icon("trip-swap")),
      el("button", { class: "icon-btn icon-btn-field icon-btn-sm", type: "button", "aria-label": `Remove ${name} from this trip`,
        "data-tip": "Remove from this trip", dataset: { action: "remove" } }, icon("close")),
    ]),
    el("span", { class: "packing-chev", "aria-hidden": "true" }, icon("trip-next")),
  ]);
}

// The thumbnail, or the grey placeholder when there is no photo or it fails to load.
function drawPhoto(item, name) {
  const placeholder = () => el("div", { class: "packing-photo", role: "img", "aria-label": `Photo of ${name}` }, icon("trip-photo"));
  if (!item.photo_url) return placeholder();
  const img = el("img", { class: "packing-photo", src: item.photo_url, alt: `Photo of ${name}`, loading: "lazy", width: 56, height: 56 });
  img.addEventListener("error", () => img.replaceWith(placeholder()), { once: true });
  return img;
}

// Weather pieces show a short reason with the full one as a tooltip; the phone shows the full one (M3).
// Basics show nothing; pieces the user added show "Added by you" (I16).
function drawReason(item) {
  if (item.added_by_you) return el("p", { class: "trip-added-line" }, el("span", { class: "trip-added", text: "Added by you" }));
  if (!item.reason_short) return null;
  const rainy = /rain/i.test(item.reason);   // rain reasons get the cloud, cold and cool ones the thermometer
  return el("p", { class: "packing-reason", title: item.reason }, [
    el("span", { class: "packing-reason-icon " + (rainy ? "is-rain" : "is-cold") }, icon(rainy ? "trip-rain" : "trip-thermo", { size: 14 })),
    el("span", { class: "on-wide", text: item.reason_short }),
    el("span", { class: "on-phone", text: item.reason }),
  ]);
}

// I10: pieces packing skipped because they have no tags.
function drawSkipped(skipped) {
  // Name the pieces that have names; count the rest ("2 pieces need tags", "Navy coat and 1 more piece need tags").
  const named = skipped.map((piece) => piece.name).filter(Boolean);
  const unnamed = skipped.length - named.length;
  const count = (n) => `${n} ${n === 1 ? "piece" : "pieces"}`;
  const who = !named.length ? count(unnamed)
    : unnamed ? `${named.join(", ")} and ${unnamed} more ${unnamed === 1 ? "piece" : "pieces"}`
    : named.join(", ");
  const verb = skipped.length === 1 ? "needs" : "need";
  return el("div", { class: "trip-notice is-tags" }, [
    el("p", { class: "trip-notice-text" }, [
      el("span", { class: "trip-notice-icon is-tag" }, icon("trip-tag")),
      el("span", {}, [el("strong", { text: who }), ` ${verb} tags before we can pack ${skipped.length === 1 ? "it" : "them"}.`]),
    ]),
    el("button", { class: "btn btn-secondary btn-sm", type: "button",
      dataset: { action: "fix-tag", pieceIds: skipped.map((piece) => piece.piece_id).join(",") } },
      el("span", { text: "Fix tags" })),
  ]);
}

// I11: the closet lacks tops, bottoms or shoes. "Add pieces" is plain navigation.
function drawBasics(message) {
  return el("div", { class: "trip-notice" }, [
    el("p", { class: "trip-notice-text" }, [
      el("span", { class: "trip-notice-icon" }, icon("trip-info")),
      el("span", { text: message }),
    ]),
    el("a", { class: "btn btn-secondary btn-sm", href: "/add.html" }, el("span", { text: "Add pieces" })),
  ]);
}

// I19: the new forecast dropped the rain or cold some pieces were packed for.
function drawForecastChange(change) {
  return el("div", { class: "trip-banner", role: "status" }, [
    el("span", { class: "trip-banner-icon" }, icon("trip-cloud")),
    el("div", { class: "trip-banner-text" }, [
      el("p", { class: "trip-banner-title", text: change.message }),
      el("p", { class: "trip-banner-sub", text: "Pieces you added or removed yourself always stay as you set them." }),
    ]),
    el("div", { class: "trip-banner-actions" }, [
      el("button", { class: "btn btn-secondary btn-sm trip-banner-keep", type: "button", dataset: { action: "forecast-keep" } },
        el("span", { text: "Keep them" })),
      el("button", { class: "btn btn-sm", type: "button", dataset: { action: "forecast-remove" } },
        el("span", { text: "Remove them" })),
    ]),
  ]);
}
