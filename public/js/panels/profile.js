// Profile panel (J1). openProfile(user, { onChanged })
// Names and the cold/warm choice save together with Save; Cancel puts them back. The picture saves on upload or remove.
// Closing with unsaved edits asks first. onChanged({user, closet}) runs after each save so the top bar can redraw.
import { updateMe, uploadAvatar, deleteAvatar } from "../api.js";
import { el, icon, openPanel, openModal, setWorking, showFieldErrors, clearFieldErrors, toast, isSupportedPhoto, shrinkPhoto } from "../ui.js";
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

  // ---------- Names and cold / warm: edited here, saved together ----------
  const NAME_FIELDS = [["first_name", "First name", "Enter your first name."], ["last_name", "Last name", "Enter your last name."]];
  const inputs = {};
  let runs = current.runs;                  // the picked choice, saved or not

  function nameField(name, label) {
    const input = el("input", { class: "field", id: "profile-" + name, name, type: "text", value: current[name] || "",
      maxlength: "40", autocomplete: "off" });
    input.addEventListener("input", () => { clearOne(input); refresh(); });   // an error goes away as soon as the field is edited
    input.addEventListener("keydown", (event) => { if (event.key === "Enter") onSave(); });
    inputs[name] = input;
    return el("div", {}, [el("label", { class: "label", for: input.id, text: label }), el("div", { class: "field-wrap" }, input)]);
  }

  function clearOne(input) {
    input.removeAttribute("aria-invalid");
    input.removeAttribute("aria-describedby");
    form.querySelector("#" + input.id + "-err")?.remove();
  }

  // What would be sent: only the values that differ from the saved account.
  function changes() {
    const out = {};
    for (const [name] of NAME_FIELDS) {
      if (inputs[name].value.trim() !== (current[name] || "")) out[name] = inputs[name].value.trim();
    }
    if (runs !== current.runs) out.runs = runs;
    return out;
  }
  const isDirty = () => Object.keys(changes()).length > 0;

  const choiceButtons = RUNS.map(([value, label]) => el("button", {
    class: "choice", type: "button", "aria-pressed": String(runs === value), dataset: { value }, text: label,
    on: { click: () => { runs = value; markRuns(); refresh(); } },
  }));
  const markRuns = () => choiceButtons.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.value === runs)));

  const saveButton = el("button", { class: "btn btn-block", type: "button", disabled: true, on: { click: () => onSave() } },
    el("span", { text: "Save" }));
  const cancelButton = el("button", { class: "btn btn-secondary btn-block", type: "button", disabled: true,
    on: { click: () => resetEdits() } }, el("span", { text: "Cancel" }));
  const actions = el("div", { class: "profile-actions" }, [cancelButton, saveButton]);

  // Save and Cancel only light up once something has changed.
  function refresh() {
    const dirty = isDirty();
    saveButton.disabled = !dirty;
    cancelButton.disabled = !dirty;
  }

  function resetEdits() {
    clearFieldErrors(form);
    for (const [name] of NAME_FIELDS) inputs[name].value = current[name] || "";
    runs = current.runs;
    markRuns();
    refresh();
  }

  // First and last name are required; checked here so the message shows before anything is sent.
  function checkNames() {
    const fields = {};
    for (const [name, , message] of NAME_FIELDS) if (!inputs[name].value.trim()) fields[name] = message;
    return fields;
  }

  async function onSave() {
    const body = changes();
    if (!Object.keys(body).length) return true;
    const missing = checkNames();
    if (Object.keys(missing).length) { showFieldErrors(form, missing); return false; }
    setWorking(saveButton, true);
    try {
      accept(await updateMe(body));
      resetEdits();                         // fields now show what the server stored (it trims spaces)
      drawAvatar();                         // initials may have changed
      toast("Profile saved");
      return true;
    } catch (error) {
      if (error.fields) showFieldErrors(form, error.fields);
      else toast(error.message, { error: true });
      return false;
    } finally {
      setWorking(saveButton, false);
    }
  }

  // Closing with unsaved edits: ask before throwing them away.
  function confirmLeave() {
    const keep = el("button", { class: "btn btn-secondary", type: "button" }, el("span", { text: "Keep editing" }));
    const discard = el("button", { class: "btn", type: "button" }, el("span", { text: "Discard" }));
    const dialog = openModal({ title: "Discard your changes?", text: "Your edits to your profile haven't been saved.",
      actions: [keep, discard], alert: true });
    keep.addEventListener("click", () => dialog.close("button"));
    discard.addEventListener("click", () => { dialog.close("button"); resetEdits(); panel.close("force"); });
  }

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
    el("div", {}, [
      el("p", { class: "label", text: "Do you run cold, warm, or just right?" }),
      el("div", { class: "choices", role: "group", "aria-label": "Do you run cold, warm, or just right?" }, choiceButtons),
    ]),
    actions,
    el("button", { class: "btn btn-secondary btn-block profile-signout", type: "button", on: { click: signOutAndLeave } }, [
      icon("signout"), el("span", { text: "Sign out" }),
    ]),
  );

  const panel = openPanel({
    title: "Profile",
    variant: "narrow",
    body: form,
    // Escape, the X or a click outside: ask first if there are unsaved edits.
    beforeClose: () => { if (!isDirty()) return true; confirmLeave(); return false; },
  });
  panel.body.classList.add("profile-body");
  return panel;
}
