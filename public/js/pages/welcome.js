// Landing page (signed out). Someone already signed in goes straight to home.
import { getMe } from "../api.js";

getMe({ redirectOn401: false })
  .then(() => location.replace("/index.html"))
  .catch(() => {}); // signed out (or offline): stay on the landing page
