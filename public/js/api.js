// api.js: one function per backend endpoint (backend spec, section 4).
//
// Accounts
//   signUp({first_name, last_name, email, password}) -> {user, closet}
//   signIn({email, password})                                  -> {user, closet}
//   signOut()                                                  -> {ok}
//   getMe({redirectOn401 = true} = {})                         -> {user, closet}
//   updateMe(changes)                                          -> {user, closet}
//   uploadAvatar(file)                                         -> {user, closet}   (step 4)
//   deleteAvatar()                                             -> {user, closet}   (step 4)
// Closet
//   getLabels()                    -> {types, warmth, waterproof, runs}
//   uploadPiece(file)              -> {piece}           (file = File or Blob, sent as the raw body)
//   listPieces(status = "saved")   -> {pieces, counts}  (status "saved" or "draft")
//   updatePiece(id, changes)       -> {piece}
//   deletePiece(id)                -> {ok}
//   saveDrafts()                   -> {saved, closet}
// Trips
//   searchPlaces(q)                         -> {places, outside_us?}  (US cities only)
//   createTrip({place, start, end})         -> {trip}
//   listTrips()                             -> {trips}
//   getTrip(id)                             -> {trip}
//   refreshTrip(id)                         -> {trip}
//   deleteTrip(id)                          -> {ok}
//   addTripItems(id, pieceIds)              -> {trip}
//   updateTripItem(id, pieceId, changes)    -> {trip}   (changes: {packed} and/or {removed})
//   answerForecastChange(id, action)        -> {trip}   (action "keep" or "remove", step 4)
//
// Every function throws an ApiError on failure: {status, message, retry, fields}.
// A 401 sends the browser to the sign-in page, except from signIn and getMe({redirectOn401: false}).

export const SIGNIN_PAGE = "/signin.html";
export const WELCOME_PAGE = "/welcome.html";

// Shown when the answer is not JSON (a platform timeout page) or the network is down. Our wording.
const NOT_JSON_MESSAGE = "The server took too long to answer. Please try again.";
const OFFLINE_MESSAGE = "Couldn't reach ClosetCast. Check your connection and try again.";
// Spec section 5 wording. Used when the platform itself refuses a big upload with a non-JSON 413.
const TOO_LARGE_MESSAGE = "That photo is too large. Try a smaller one.";

// Give up after this long so a hung request cannot leave a button working forever.
const TIMEOUT_MS = 30000;
// Uploads wait on the tagger, so they get past Vercel's 60 s function limit.
const UPLOAD_TIMEOUT_MS = 70000;
const REFRESH_TIMEOUT_MS = 90000;

export class ApiError extends Error {
  constructor(status, message, retry = false, fields = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;   // HTTP status, or 0 when the request never got an answer
    this.retry = retry;     // true when trying again may work
    this.fields = fields;   // {field_name: message} for form errors, else null
  }
}

// The one place that talks to the server. Options:
//   json: an object sent as JSON; body: a File or Blob sent as raw bytes;
//   redirectOn401: false to handle "signed out" yourself; timeout: milliseconds before giving up.
async function request(method, path, { json, body, redirectOn401 = true, timeout = TIMEOUT_MS } = {}) {
  const init = {
    method, credentials: "same-origin", headers: { Accept: "application/json" },
    signal: AbortSignal.timeout(timeout),   // a timeout rejects fetch, so it shows the offline message
  };
  if (json !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(json);
  } else if (body !== undefined) {
    // HEIC files often have an empty type in the browser; the server reads the bytes, not this header.
    init.headers["Content-Type"] = body.type || "application/octet-stream";
    init.body = body;
  }

  let response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new ApiError(0, OFFLINE_MESSAGE, true);
  }

  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;   // not JSON: handled below
  }

  if (response.status === 401 && redirectOn401) {
    // Signed out on the home page: show the landing page. Anywhere else: sign in.
    const home = ["/", "/index.html"].includes(window.location.pathname);
    window.location.assign(home ? WELCOME_PAGE : SIGNIN_PAGE);
    // Never settle, so the page shows no error while the browser leaves.
    return new Promise(() => {});
  }
  if (data === null || typeof data !== "object") {
    if (response.status === 413) throw new ApiError(413, TOO_LARGE_MESSAGE, false);
    throw new ApiError(response.status, NOT_JSON_MESSAGE, true);
  }
  if (!response.ok) {
    throw new ApiError(response.status, data.error || NOT_JSON_MESSAGE, Boolean(data.retry), data.fields || null);
  }
  return data;
}

// Ids come from the server, but are encoded anyway so a stray character cannot change the path.
const id = (value) => encodeURIComponent(value);

// ---- Accounts ----
export const signUp = (values) => request("POST", "/api/auth/signup", { json: values });
export const signIn = ({ email, password }) =>
  request("POST", "/api/auth/signin", { json: { email, password }, redirectOn401: false });
export const signOut = () => request("POST", "/api/auth/signout", { redirectOn401: false });
export const getMe = ({ redirectOn401 = true } = {}) => request("GET", "/api/me", { redirectOn401 });
export const updateMe = (changes) => request("PATCH", "/api/me", { json: changes });
export const uploadAvatar = (file) => request("PUT", "/api/me/avatar", { body: file, timeout: UPLOAD_TIMEOUT_MS });
export const deleteAvatar = () => request("DELETE", "/api/me/avatar");

// ---- Closet ----
export const getLabels = () => request("GET", "/api/labels");
export const uploadPiece = (file) => request("POST", "/api/pieces", { body: file, timeout: UPLOAD_TIMEOUT_MS });
export const listPieces = (status = "saved") =>
  request("GET", "/api/pieces?status=" + encodeURIComponent(status));
export const updatePiece = (pieceId, changes) => request("PATCH", "/api/pieces/" + id(pieceId), { json: changes });
export const deletePiece = (pieceId) => request("DELETE", "/api/pieces/" + id(pieceId));
export const saveDrafts = () => request("POST", "/api/pieces/save");

// ---- Trips ----
export const searchPlaces = (q) => request("GET", "/api/places?q=" + encodeURIComponent(q));
// A place from searchPlaces also has label, today and forecast_until; the server refuses unknown keys.
export const createTrip = ({ place, start, end }) => {
  const { name, admin1, latitude, longitude, timezone } = place;
  return request("POST", "/api/trips", { json: { place: { name, admin1, latitude, longitude, timezone }, start, end } });
};
export const listTrips = () => request("GET", "/api/trips");
export const getTrip = (tripId) => request("GET", "/api/trips/" + id(tripId));
// A real weather fetch can take over a minute (API doc), so refresh waits longer than other calls.
export const refreshTrip = (tripId) => request("POST", "/api/trips/" + id(tripId) + "/refresh", { timeout: REFRESH_TIMEOUT_MS });
export const deleteTrip = (tripId) => request("DELETE", "/api/trips/" + id(tripId));
export const addTripItems = (tripId, pieceIds) =>
  request("POST", "/api/trips/" + id(tripId) + "/items", { json: { piece_ids: pieceIds } });
export const updateTripItem = (tripId, pieceId, changes) =>
  request("PATCH", "/api/trips/" + id(tripId) + "/items/" + id(pieceId), { json: changes });
export const answerForecastChange = (tripId, action) =>
  request("POST", "/api/trips/" + id(tripId) + "/forecast-change", { json: { action } });
