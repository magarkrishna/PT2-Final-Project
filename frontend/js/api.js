/*
 * SpeakerScore API helper.
 *
 * This is the only file in the frontend that calls fetch(). Every page goes
 * through these functions, so the base URL, the token header, error handling
 * and the 401 redirect live in one place.
 *
 * Endpoints (see docs/contract.md):
 *   POST /api/auth/register      public   { name, email, password } -> { token, user }
 *   POST /api/auth/login         public   { email, password }       -> { token, user }
 *   GET  /api/dashboard/stats    token    -> { total_sessions, average_score, best_score, subscore_averages }
 *   GET  /api/sessions           token    -> [ { id, status, overall_score, created_at } ]
 *   GET  /api/sessions/<id>      token    -> Session detail
 *   POST /api/sessions           token    multipart field "video" -> Session detail (201)
 */
(function (window) {
  "use strict";

  var API_BASE = String(window.API_BASE || "").replace(/\/+$/, "");
  var TOKEN_KEY = "speakerscore.token";
  var USER_KEY = "speakerscore.user";

  /* An error with a readable message and the HTTP status (0 = network failure). */
  function ApiError(message, status) {
    var error = new Error(message);
    error.name = "ApiError";
    error.status = status || 0;
    return error;
  }

  /* ------------------------------------------------------------------ */
  /* Saved login (localStorage)                                          */
  /* ------------------------------------------------------------------ */

  function getToken() {
    try {
      return window.localStorage.getItem(TOKEN_KEY) || "";
    } catch (error) {
      return "";
    }
  }

  function getUser() {
    try {
      var raw = window.localStorage.getItem(USER_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (error) {
      return null;
    }
  }

  function saveAuth(token, user) {
    try {
      window.localStorage.setItem(TOKEN_KEY, token);
      window.localStorage.setItem(USER_KEY, JSON.stringify(user || null));
    } catch (error) {
      /* Storage can be unavailable (private mode); the app still works for this page. */
    }
  }

  function clearAuth() {
    try {
      window.localStorage.removeItem(TOKEN_KEY);
      window.localStorage.removeItem(USER_KEY);
    } catch (error) {
      /* Ignore storage errors. */
    }
  }

  function isLoggedIn() {
    return Boolean(getToken());
  }

  /* ------------------------------------------------------------------ */
  /* Error messages                                                      */
  /* ------------------------------------------------------------------ */

  /* Pull the server's "detail" message out of an error body. */
  function messageFromBody(body, fallback) {
    if (body && typeof body === "object") {
      var detail = body.detail;
      if (typeof detail === "string" && detail.trim()) return detail.trim();
      if (Array.isArray(detail) && detail.length) return detail.join(" ");

      /* Defensive fallback: DRF field errors look like { field: ["msg"] }. */
      var parts = [];
      Object.keys(body).forEach(function (key) {
        var value = body[key];
        if (Array.isArray(value) && value.length) {
          parts.push(key + ": " + value.join(" "));
        } else if (typeof value === "string" && value.trim()) {
          parts.push(key + ": " + value.trim());
        }
      });
      if (parts.length) return parts.join(" ");
    }
    if (typeof body === "string") {
      var text = body.trim();
      if (text && text.length < 300 && text.charAt(0) !== "<") return text;
    }
    return fallback;
  }

  function fallbackForStatus(status) {
    if (status === 400 || status === 422) return "Some of the information you sent was not accepted. Please check it and try again.";
    if (status === 401) return "Your session has expired. Please sign in again.";
    if (status === 403) return "You do not have permission to do that.";
    if (status === 404) return "We could not find what you were looking for.";
    if (status === 413) return "That recording is too large. The maximum size is 200 MB.";
    if (status >= 500) return "The server ran into a problem. Please try again in a moment.";
    return "The request failed (error " + status + "). Please try again.";
  }

  /* ------------------------------------------------------------------ */
  /* Core request                                                        */
  /* ------------------------------------------------------------------ */

  /*
   * request(path, options)
   *   path:    starts with "/api/..."
   *   method:  "GET" (default), "POST", ...
   *   body:    plain object (sent as JSON) or FormData (sent as multipart)
   *   auth:    true (default) sends "Authorization: Token <token>" and
   *            redirects to login.html when the server answers 401.
   *            Pass false for public endpoints (register, login).
   */
  async function request(path, options) {
    options = options || {};
    var method = options.method || "GET";
    var needsAuth = options.auth !== false;
    var headers = {};

    if (needsAuth && getToken()) {
      headers["Authorization"] = "Token " + getToken();
    }

    var body;
    if (typeof window.FormData !== "undefined" && options.body instanceof window.FormData) {
      /* Let the browser set Content-Type with the multipart boundary. */
      body = options.body;
    } else if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(options.body);
    }

    var response;
    try {
      response = await window.fetch(API_BASE + path, {
        method: method,
        headers: headers,
        body: body
      });
    } catch (networkError) {
      throw ApiError("Could not reach the server. Check your connection and try again.", 0);
    }

    /* A successful media response is binary. Do not decode it as text or JSON. */
    if (response.ok && options.responseType === "blob") {
      try {
        return await response.blob();
      } catch (readError) {
        throw ApiError("Could not read the saved recording. Please try again.", 0);
      }
    }

    var data = null;
    var text = "";
    try {
      text = await response.text();
    } catch (readError) {
      text = "";
    }
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (parseError) {
        data = text;
      }
    }

    if (!response.ok) {
      if (response.status === 401 && needsAuth) {
        /* The saved token is no longer valid: forget it and sign in again. */
        clearAuth();
        window.location.href = "login.html";
      }
      throw ApiError(messageFromBody(data, fallbackForStatus(response.status)), response.status);
    }

    return data;
  }

  /* ------------------------------------------------------------------ */
  /* Endpoints                                                           */
  /* ------------------------------------------------------------------ */

  function register(payload) {
    return request("/api/auth/register", { method: "POST", body: payload, auth: false });
  }

  function login(payload) {
    return request("/api/auth/login", { method: "POST", body: payload, auth: false });
  }

  function getDashboardStats() {
    return request("/api/dashboard/stats");
  }

  function getSessions() {
    return request("/api/sessions");
  }

  function getSession(id) {
    return request("/api/sessions/" + encodeURIComponent(id));
  }

  /* Authenticated binary playback: same token and 401 handling as JSON requests. */
  function getSessionMedia(id) {
    return request("/api/sessions/" + encodeURIComponent(id) + "/media", { responseType: "blob" });
  }

  /* Bundled static sample assets, never sent with an Authorization token. */
  async function getBundledSample(path) {
    var response;
    try {
      response = await window.fetch(path, { method: "GET" });
    } catch (error) {
      throw ApiError("Could not load the sample recording. Please try again.", 0);
    }
    if (!response.ok) throw ApiError("Sample recording is unavailable.", response.status);
    try {
      return await response.blob();
    } catch (error) {
      throw ApiError("Could not read the sample recording.", 0);
    }
  }

  /* formData must contain the recording in the field named "video". */
  function createSession(formData) {
    return request("/api/sessions", { method: "POST", body: formData });
  }

  /* ------------------------------------------------------------------ */

  window.API = {
    register: register,
    login: login,
    getDashboardStats: getDashboardStats,
    getSessions: getSessions,
    getSession: getSession,
    getSessionMedia: getSessionMedia,
    getBundledSample: getBundledSample,
    createSession: createSession,
    getToken: getToken,
    getUser: getUser,
    saveAuth: saveAuth,
    clearAuth: clearAuth,
    isLoggedIn: isLoggedIn
  };
})(window);
