// shell.js: what every signed-in page does first.
//
//   startPage({requireUser = true, showWelcome = false}) -> Promise<{user, closet}>
//     Calls GET /api/me (a 401 goes to signin.html), draws the top bar, marks the current page,
//     and opens the welcome pop-up (js/panels/welcome.js) when showWelcome is set and the user has not seen it.
//   updateShell({user, closet})   redraw the profile button after a profile change
//   openProfile()                 open the profile panel (js/panels/profile.js)
//   signOutAndLeave()             sign out, then go to signin.html

import { getMe, signOut, SIGNIN_PAGE } from "./api.js";
import { el, icon, toast } from "./ui.js";

// Which top-bar entry belongs to which page file.
const PAGE_OF_FILE = {
  "": "home", "index.html": "home", "closet.html": "closet", "add.html": "add",
  "plan.html": "plan", "trip.html": "trip",
};

const state = { user: null, closet: null, menuButton: null };

export async function startPage({ requireUser = true, showWelcome = false } = {}) {
  const current = PAGE_OF_FILE[location.pathname.split("/").pop()] || "";
  drawTopBar(current);
  if (!requireUser) return { user: null, closet: null };

  const me = await getMe();   // a 401 redirects inside api.js and never returns here
  updateShell(me);

  // The welcome pop-up (B1 to B3) opens itself only when welcome_seen is false. It lives in js/panels/welcome.js.
  if (showWelcome) loadPanel("./panels/welcome.js", "maybeOpenWelcome", me.user);
  return me;
}

// The profile panel (J1) in js/panels/profile.js. After each save it redraws the top bar and tells the page
// with a "closetcast:me" event (the home page uses it to update the greeting).
export function openProfile() {
  loadPanel("./panels/profile.js", "openProfile", state.user, {
    onChanged: (me) => {
      updateShell(me);
      document.dispatchEvent(new CustomEvent("closetcast:me", { detail: me }));
    },
  });
}

// Panels load only when first opened, so pages stay small. A panel not written yet logs a warning.
async function loadPanel(path, exportName, ...args) {
  try {
    const module = await import(path);
    module[exportName](...args);
  } catch (error) {
    console.warn(`Could not open ${path}:`, error);
  }
}

export async function signOutAndLeave() {
  try {
    await signOut();
  } catch (error) {
    toast(error.message, { error: true });
    return;
  }
  location.assign(SIGNIN_PAGE);
}

// ---------- Top bar ----------

function drawTopBar(current) {
  const menuButton = el("button", {
    class: "icon-btn topbar-avatar", type: "button", "aria-label": "Menu",
    "aria-haspopup": "menu", "aria-expanded": "false",
  });
  state.menuButton = menuButton;

  const bar = el("header", { class: "topbar" }, [
    el("a", { class: "logo", href: "/index.html", "aria-current": current === "home" ? "page" : null }, [
      icon("logo"), el("span", { text: "closetcast" }),
    ]),
    el("nav", { class: "topbar-nav", "aria-label": "Main" }, [
      el("a", { class: "navlink hide-on-phone", href: "/closet.html", "aria-current": current === "closet" ? "page" : null, text: "Closet" }),
      el("a", { class: "btn btn-sm hide-on-phone", href: "/plan.html", "aria-current": current === "plan" ? "page" : null }, [
        icon("plus"), el("span", { text: "Plan a new trip" }),
      ]),
      menuButton,
    ]),
  ]);
  setUpMenu(menuButton, current);

  // The soft glow sits behind everything; the bar goes first in the body.
  if (!document.querySelector(".page-glow")) document.body.prepend(el("div", { class: "page-glow", "aria-hidden": "true" }));
  document.querySelector(".page-glow").after(bar);

  // After scrolling, the bar gets a cream background and a soft shadow.
  const onScroll = () => bar.classList.toggle("is-scrolled", window.scrollY > 4);
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();
}

// Redraw the profile button: the picture if there is one, otherwise the first initial ("M").
export function updateShell({ user, closet }) {
  if (user) state.user = user;
  if (closet) state.closet = closet;
  const button = state.menuButton;
  if (!button || !state.user) return;
  const initial = (state.user.first_name || "").trim().charAt(0).toUpperCase();
  if (state.user.avatar_url) {
    button.replaceChildren(el("img", { src: state.user.avatar_url, alt: "" }));
  } else {
    button.replaceChildren(document.createTextNode(initial));
  }
}

// The account menu (C5): Closet, Profile, Sign out.
function setUpMenu(button, current) {
  let menu = null;

  const close = (returnFocus = true) => {
    if (!menu) return;
    menu.remove();
    menu = null;
    button.setAttribute("aria-expanded", "false");
    document.removeEventListener("click", onOutside, true);
    if (returnFocus) button.focus();
  };
  const onOutside = (event) => {
    if (menu && !menu.contains(event.target) && !button.contains(event.target)) close(false);
  };

  const item = (props, iconName, label, onClick) =>
    el(props.href ? "a" : "button", {
      class: "menu-item", role: "menuitem", tabindex: "-1", type: props.href ? null : "button", ...props,
      on: onClick ? { click: onClick } : undefined,
    }, [icon(iconName), el("span", { text: label })]);

  const open = () => {
    menu = el("div", { class: "menu", role: "menu", "aria-label": "Account" }, [
      item({ href: "/closet.html", "aria-current": current === "closet" ? "page" : null }, "hanger", "Closet"),
      item({}, "profile", "Profile", () => { close(false); openProfile(); }),
      item({}, "signout", "Sign out", () => { close(false); signOutAndLeave(); }),
    ]);
    // Arrow keys move between items; Escape and Tab close the menu.
    menu.addEventListener("keydown", (event) => {
      const items = [...menu.querySelectorAll(".menu-item")];
      const at = items.indexOf(document.activeElement);
      if (event.key === "ArrowDown") { event.preventDefault(); items[(at + 1) % items.length].focus(); }
      if (event.key === "ArrowUp") { event.preventDefault(); items[(at - 1 + items.length) % items.length].focus(); }
      if (event.key === "Escape") { event.preventDefault(); close(); }
      if (event.key === "Tab") close(false);
    });
    button.after(menu);
    button.setAttribute("aria-expanded", "true");
    document.addEventListener("click", onOutside, true);
    menu.querySelector(".menu-item").focus();
  };

  button.addEventListener("click", () => (menu ? close() : open()));
}
