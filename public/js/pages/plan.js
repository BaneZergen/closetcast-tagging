// Plan a trip (G1 to G6). The page is a card with the title, a close button and the shared trip form.
import { startPage } from "../shell.js";
import { el, icon } from "../ui.js";
import { mountTripForm } from "../widgets/trip-form.js";

const main = document.getElementById("main");

// A card-shaped placeholder while we ask who is signed in
const loading = el("div", { class: "plan-card plan-card-loading skeleton", "aria-hidden": "true" });
main.appendChild(loading);

const { closet } = await startPage();

const formBox = el("div");
const card = el("section", { class: "plan-card fade-in", "aria-labelledby": "plan-title" }, [
  el("div", { class: "plan-card-head" }, [
    el("h1", { class: "display-m plan-title", id: "plan-title", text: "Plan a new trip" }),
    // Close leaves without saving anything
    el("a", { class: "icon-btn icon-btn-field", href: "/index.html", "aria-label": "Close" }, [icon("close", { size: 18 })]),
  ]),
  formBox,
]);
loading.replaceWith(card);
mountTripForm(formBox, { closet, compact: false });
