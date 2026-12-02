// Sign in (A3, A4). One error line for a wrong password or too many tries; home on success.
import { getMe, signIn } from "../api.js";
import { setWorking, isWorking, showFormError, setUpPasswordToggles } from "../ui.js";

const HOME = "/index.html";
const form = document.getElementById("signin-form");
const errorBox = document.getElementById("form-error");
const submit = form.querySelector('button[type="submit"]');

setUpPasswordToggles(form);

// Already signed in? Go straight home. A 401 here just means "show the form".
getMe({ redirectOn401: false })
  .then(() => location.replace(HOME))
  .catch(() => {}); // only a check for an existing session: if it fails, just show the form

// The error line goes away as soon as either field is edited.
form.addEventListener("input", () => showFormError(errorBox, ""));

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (isWorking(submit)) return;   // Enter pressed twice
  showFormError(errorBox, "");
  setWorking(submit, true);
  try {
    await signIn({ email: form.email.value, password: form.password.value });
    location.assign(HOME);
  } catch (error) {
    // 401 "Email or password is wrong. Try again.", 429 "Too many tries...", or a server problem.
    showFormError(errorBox, error.message);
    setWorking(submit, false);
    form.password.focus();
  }
});
