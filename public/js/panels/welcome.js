// First sign-in welcome (B1 to B3). maybeOpenWelcome(user) opens it only when welcome_seen is false.
// Step 1 asks "cold, warm, or just right". Next saves the answer and shows step 2. Skip just marks the welcome as seen.
import { updateMe } from "../api.js";
import { el, icon, openModal, setWorking, isWorking, toast } from "../ui.js";
import { updateShell } from "../shell.js";


// The panel brings its own style sheet, so it looks right on every page (home.css is only linked from index.html).
function addWelcomeStyles() {
  if (document.querySelector(`link[data-welcome-css]`)) return;
  document.head.appendChild(el("link", { rel: "stylesheet", href: new URL("../../css/panels/welcome.css", import.meta.url).href, "data-welcome-css": "" }));
  if (!document.querySelector("link[data-hero-blob-css]")) document.head.appendChild(el("link", { rel: "stylesheet", href: new URL("../../css/hero-blob.css", import.meta.url).href, "data-hero-blob-css": "" }));
}

const QUESTION = "Do you run cold, warm, or just right?";

// The three answers with their blob colours from B1 (two soft circles behind each card).
const ANSWERS = [
  { value: "cold", title: "Cold", sub: "Extra layer, warmer socks", blobs: ["#A9D4F5", "#C9C2F2"] },
  { value: "just_right", title: "Just right", sub: "Pack for the forecast", blobs: ["#BFEADB", "#E3F1FC"] },
  { value: "warm", title: "Warm", sub: "Lighter layers", blobs: ["#F8CFC8", "#FFEBC2"] },
];

export function maybeOpenWelcome(user) {
  if (!user || user.welcome_seen) return null;
  return openWelcome(user);
}

function openWelcome(user) {
  addWelcomeStyles();
  let picked = null;
  let finished = false;                    // true once welcome_seen is saved

  // The hero at the top: the logo, then the heading (moved in from the modal's own title).
  const hero = el("div", { class: "welcome-hero" }, [
    el("span", { class: "hero-blob hero-blob-1", "aria-hidden": "true" }),
    el("span", { class: "hero-blob hero-blob-2", "aria-hidden": "true" }),
    el("span", { class: "hero-blob hero-blob-3", "aria-hidden": "true" }),
    el("a", { class: "logo", href: "/index.html" }, [icon("logo"), el("span", { text: "closetcast" })]),
  ]);
  const content = el("div", { class: "welcome-body" });

  const modal = openModal({
    title: `Hi ${user.first_name}, one quick question.`,
    // Closing without Skip (Escape, click outside) counts as Skip, so the pop-up does not nag.
    onClose: () => { if (!finished) save({ welcome_seen: true }, { quiet: true }); },
  });
  const heading = modal.element.querySelector(".modal-title");
  hero.append(heading);
  modal.element.classList.add("welcome");
  modal.element.replaceChildren(hero, content);

  // Save to the server and tell the top bar. Returns true on success.
  async function save(changes, { quiet = false } = {}) {
    try {
      updateShell(await updateMe(changes));
      finished = true;
      return true;
    } catch (error) {
      if (!quiet) toast(error.message, { error: true });
      return false;
    }
  }

  // ---------- Step 1 (B1, B2) ----------
  function showQuestion() {
    const next = el("button", { class: "btn", type: "button", disabled: true, "aria-disabled": "true", on: { click: onNext } }, [
      el("span", { text: "Next" }),
    ]);
    const cards = ANSWERS.map((answer) => answerCard(answer));

    function answerCard(answer) {
      const card = el("button", { class: "welcome-choice", type: "button", "aria-pressed": "false", dataset: { value: answer.value } }, [
        el("span", { class: "welcome-blob welcome-blob-1", style: { background: answer.blobs[0] }, "aria-hidden": "true" }),
        el("span", { class: "welcome-blob welcome-blob-2", style: { background: answer.blobs[1] }, "aria-hidden": "true" }),
        el("span", { class: "welcome-check", "aria-hidden": "true" }, icon("check", { size: 16 })),
        el("span", { class: "welcome-choice-title", text: answer.title }),
        el("span", { class: "welcome-choice-sub", text: answer.sub }),
      ]);
      card.addEventListener("click", () => {
        picked = answer.value;
        cards.forEach((other) => other.setAttribute("aria-pressed", String(other === card)));
        next.disabled = false;
        next.removeAttribute("aria-disabled");
      });
      return card;
    }

    async function onNext() {
      if (!picked || isWorking(next)) return;   // ignore a repeated Enter
      setWorking(next, true);
      const ok = await save({ runs: picked, welcome_seen: true });
      setWorking(next, false);
      if (ok) showFirstPieces();
    }

    let skipping = false;                  // one PATCH however many times Skip is activated
    const skip = el("button", { class: "link", type: "button", text: "Skip", on: { click: async () => {
      if (skipping) return;
      skipping = true;
      const ok = await save({ welcome_seen: true });
      skipping = false;
      if (ok) modal.close("skip");
    } } });

    content.replaceChildren(
      el("h2", { class: "welcome-question", text: QUESTION }),
      el("div", { class: "welcome-choices", role: "group", "aria-label": QUESTION }, cards),
      el("div", { class: "welcome-actions" }, [skip, next]),
    );
    modal.element.focus();               // no card starts selected or ringed (B1)
  }

  // ---------- Step 2 (B3) ----------
  function showFirstPieces() {
    heading.textContent = "Let's add your first pieces.";
    hero.classList.add("is-tall");
    const add = el("a", { class: "btn welcome-add", href: "/add.html" }, [icon("plus"), el("span", { text: "Add pieces" })]);
    content.replaceChildren(
      el("p", { class: "welcome-text", text: "Take one photo of each piece you travel with. We'll tag it for you, and you can check the tags before saving." }),
      add,
    );
    add.focus();
  }

  showQuestion();
  return modal;
}
