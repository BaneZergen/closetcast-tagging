// Profile panel (J1). openProfile(user, { onChanged })
// Name fields save when they lose focus, the cold/warm choice saves when picked, the picture on upload or remove.
// onChanged({user, closet}) runs after each save so the top bar can redraw.
import { updateMe, uploadAvatar, deleteAvatar } from "../api.js";
import { el, icon, openPanel, setWorking, showFieldErrors, toast, isSupportedPhoto, shrinkPhoto } from "../ui.js";
import { signOutAndLeave } from "../shell.js";
import { homeIcon } from "../pages/home-icons.js";

// The panel brings its own style sheet, so it looks right on every page (home.css is only linked from index.html).
function addProfileStyles() {
  if (document.querySelector(`link[data-profile-css]`)) return;
  document.head.appendChild(el("link", { rel: "stylesheet", href: new URL("../../css/panels/profile.css", import.meta.url).href, "data-profile-css": "" }));
}

const RUNS = [["cold", "Cold"], ["just_right", "Just right"], ["warm", "Warm"]];
const PHOTO_ACCEPT = ".jpg,.jpeg,.png,.webp,.heic,.heif";
const BAD_FILE = "That file type isn't supported. Use jpg, png, heic or webp.";   // same words as the API's 415

export function openProfile(user, { onChanged = () => {} } = {}) {
  addProfileStyles();
  let current = user;                       // last user object the server sent
  const saved = {};                         // last saved text of each name field
  const form = el("form", { class: "profile-form", novalidate: true, on: { submit: (event) => event.preventDefault() } });

  const initials = () => ((current.first_name || "").charAt(0) + (current.last_name || "").charAt(0)).toUpperCase();
  const fullName = () => `${current.first_name} ${current.last_name}`.trim();

  // Take a server answer: remember it and tell the page.
  const accept = (me) => {
    current = me.user;
    onChanged(me);
  };

  // ---------- Picture ----------
  const avatar = el("div", { class: "avatar", role: "img" });
  const fileInput = el("input", { type: "file", accept: PHOTO_ACCEPT, hidden: true, on: { change: onFile } });
  const cameraButton = el("button", {
    class: "icon-btn icon-btn-dark icon-btn-xs", type: "button", "aria-label": "Change profile picture",
    on: { click: () => fileInput.click() },
  }, homeIcon("camera", 16));
  const uploadButton = el("button", { class: "btn btn-secondary btn-xs", type: "button", on: { click: () => fileInput.click() } }, [
    el("span", { text: "Upload photo" }),
  ]);
  const removeButton = el("button", { class: "link link-muted", type: "button", on: { click: onRemove } }, "Remove");

  function drawAvatar() {
    avatar.setAttribute("aria-label", `Profile picture: ${fullName()}`);
    avatar.replaceChildren(
      current.avatar_url ? el("img", { src: current.avatar_url, alt: "" }) : document.createTextNode(initials()),
      cameraButton,
    );
  }

  async function onFile() {
    const file = fileInput.files[0];
    fileInput.value = "";                   // so picking the same file again still fires change
    if (!file) return;
    if (!isSupportedPhoto(file)) { toast(BAD_FILE, { error: true }); return; }
    setWorking(uploadButton, true);
    try {
      accept(await uploadAvatar(await shrinkPhoto(file)));
      drawAvatar();
    } catch (error) {
      toast(error.message, { error: true });
    }
    setWorking(uploadButton, false);
  }

  async function onRemove() {
    if (!current.avatar_url) return;        // nothing to remove
    try {
      accept(await deleteAvatar());
      drawAvatar();
    } catch (error) {
      toast(error.message, { error: true });
    }
  }

  // ---------- Name fields ----------
  function nameField(name, label) {
    const input = el("input", { class: "field", id: "profile-" + name, name, type: "text", value: current[name] || "", autocomplete: "off" });
    saved[name] = input.value;
    input.addEventListener("blur", () => saveField(input));
    input.addEventListener("keydown", (event) => { if (event.key === "Enter") input.blur(); });
    input.addEventListener("input", () => clearOne(input));   // an error goes away as soon as the field is edited
    return el("div", {}, [el("label", { class: "label", for: input.id, text: label }), el("div", { class: "field-wrap" }, input)]);
  }

  function clearOne(input) {
    input.removeAttribute("aria-invalid");
    input.removeAttribute("aria-describedby");
    form.querySelector("#" + input.id + "-err")?.remove();
  }

  async function saveField(input) {
    const name = input.name;
    if (input.value === saved[name]) return;
    const sent = input.value;
    const before = saved[name];
    saved[name] = sent;                     // set first so a second blur (or closing) does not send it twice
    try {
      accept(await updateMe({ [name]: sent }));
      input.value = saved[name] = current[name];   // the server trims spaces
      drawAvatar();                         // initials may have changed
    } catch (error) {
      saved[name] = before;
      if (error.fields) showFieldErrors(form, error.fields);
      else toast(error.message, { error: true });
    }
  }

  // ---------- Cold / warm ----------
  const choiceButtons = RUNS.map(([value, label]) => el("button", {
    class: "choice", type: "button", "aria-pressed": String(current.runs === value), dataset: { value }, text: label,
    on: { click: () => pickRuns(value) },
  }));

  async function pickRuns(value) {
    const before = current.runs;
    markRuns(value);
    try {
      accept(await updateMe({ runs: value }));
    } catch (error) {
      markRuns(before);
      toast(error.message, { error: true });
    }
  }
  const markRuns = (value) => choiceButtons.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.value === value)));

  // ---------- Layout (J1) ----------
  drawAvatar();
  form.append(
    el("div", { class: "profile-picture" }, [
      avatar,
      el("div", {}, [
        el("p", { class: "profile-picture-title", text: "Profile picture" }),
        el("div", { class: "profile-picture-actions" }, [uploadButton, removeButton, fileInput]),
        el("p", { class: "profile-formats", text: "jpg, png, heic or webp" }),
      ]),
    ]),
    el("div", { class: "field-row" }, [nameField("first_name", "First name"), nameField("last_name", "Last name")]),
    nameField("username", "Username"),
    el("div", {}, [
      el("p", { class: "label", text: "Do you run cold, warm, or just right?" }),
      el("div", { class: "choices", role: "group", "aria-label": "Do you run cold, warm, or just right?" }, choiceButtons),
    ]),
    el("button", { class: "btn btn-secondary btn-block profile-signout", type: "button", on: { click: signOutAndLeave } }, [
      icon("signout"), el("span", { text: "Sign out" }),
    ]),
  );

  const panel = openPanel({
    title: "Profile",
    variant: "narrow",
    body: form,
    // Escape or a click outside leaves no blur event, so save any edited field on the way out.
    onClose: () => form.querySelectorAll("input.field").forEach((input) => saveField(input)),
  });
  panel.body.classList.add("profile-body");
  return panel;
}
