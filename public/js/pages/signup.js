// Sign up (A1, A2). Field errors from the API's fields object; home on success.
import { getMe, signUp } from "../api.js";
import { setWorking, isWorking, showFieldErrors, clearFieldErrors, showFormError, setUpPasswordToggles } from "../ui.js";

const HOME = "/index.html";
const form = document.getElementById("signup-form");
const errorBox = document.getElementById("form-error");
const submit = form.querySelector('button[type="submit"]');
const FIELDS = ["first_name", "last_name", "username", "email", "password"];

setUpPasswordToggles(form);

getMe({ redirectOn401: false })
  .then(() => location.replace(HOME))
  .catch(() => {}); // only a check for an existing session: if it fails, just show the form

// A field's error goes away as soon as that field is edited.
form.addEventListener("input", (event) => {
  const input = event.target;
  if (input.getAttribute("aria-invalid") !== "true") return;
  document.getElementById(input.getAttribute("aria-describedby"))?.remove();
  input.removeAttribute("aria-invalid");
  input.removeAttribute("aria-describedby");
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (isWorking(submit)) return;
  clearFieldErrors(form);
  showFormError(errorBox, "");
  setWorking(submit, true);
  const values = Object.fromEntries(FIELDS.map((name) => [name, form.elements[name].value]));
  try {
    await signUp(values);
    location.assign(HOME);   // the welcome pop-up opens there (welcome_seen is false)
  } catch (error) {
    setWorking(submit, false);
    // Field problems go under their inputs; anything else ("Sign-ups are closed right now.") in the line.
    const leftOver = error.fields ? showFieldErrors(form, error.fields) : [];
    if (!error.fields || leftOver.length) showFormError(errorBox, leftOver.join(" ") || error.message);
  }
});
