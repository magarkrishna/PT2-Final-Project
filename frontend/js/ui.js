/*
 * SpeakerScore shared UI helpers.
 *
 * Everything that is common to several pages lives here:
 *   - the header/nav login state, the signed-in user name/email and Sign out
 *   - showing/hiding error boxes and busy submit buttons
 *   - small number/date formatters used by the dashboard and report pages
 */
(function (window, document) {
  "use strict";

  var DASH = "\u2013"; /* en dash shown when a value is missing */

  function $(selector, root) {
    return (root || document).querySelector(selector);
  }

  function $all(selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
  }

  /* Create an element safely: text is always inserted with textContent. */
  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function toNumber(value) {
    if (value === null || value === undefined || value === "") return null;
    var number = typeof value === "number" ? value : Number(value);
    return Number.isFinite(number) ? number : null;
  }

  /* Fixed decimals, e.g. fixed(78.44, 1) -> "78.4"; missing -> "–". */
  function fixed(value, digits) {
    var number = toNumber(value);
    return number === null ? DASH : number.toFixed(digits);
  }

  /* Up to the given decimals without trailing zeros, e.g. compact(31.0, 1) -> "31". */
  function compact(value, digits) {
    var number = toNumber(value);
    if (number === null) return DASH;
    return String(Number(number.toFixed(digits)));
  }

  /* Seconds -> "mm:ss" (used by the recorder timer and durations). */
  function formatClock(seconds) {
    var total = Math.max(0, Math.round(toNumber(seconds) || 0));
    var minutes = Math.floor(total / 60);
    var rest = total % 60;
    return String(minutes).padStart(2, "0") + ":" + String(rest).padStart(2, "0");
  }

  /* ISO timestamp -> friendly local date and time. */
  function formatDate(isoString) {
    if (!isoString) return DASH;
    var date = new Date(isoString);
    if (isNaN(date.getTime())) return String(isoString);
    return date.toLocaleString(undefined, {
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit"
    });
  }

  /* Same thresholds as the explanation items: 80+ positive, 60+ neutral, below negative. */
  function scoreBand(score) {
    var number = toNumber(score);
    if (number === null) return "neutral";
    if (number >= 80) return "positive";
    if (number >= 60) return "neutral";
    return "negative";
  }

  function showError(element, message) {
    if (!element) return;
    element.textContent = message || "Something went wrong. Please try again.";
    element.hidden = false;
  }

  function hideError(element) {
    if (!element) return;
    element.hidden = true;
    element.textContent = "";
  }

  /* Disable a button while its request is running and swap its label. */
  function setBusy(button, busy, busyText) {
    if (!button) return;
    if (busy) {
      if (!button.dataset.idleText) button.dataset.idleText = button.textContent;
      if (busyText) button.textContent = busyText;
      button.disabled = true;
      button.setAttribute("aria-busy", "true");
    } else {
      if (button.dataset.idleText) {
        button.textContent = button.dataset.idleText;
        delete button.dataset.idleText;
      }
      button.disabled = false;
      button.removeAttribute("aria-busy");
    }
  }

  /* ------------------------------------------------------------------ */
  /* Header / navigation                                                 */
  /* ------------------------------------------------------------------ */

  function initHeader() {
    var loggedIn = window.API.isLoggedIn();
    var user = window.API.getUser();

    /* Public links (Sign in / Create account) vs private links (Dashboard, Record, user, Sign out). */
    $all("[data-nav-public]").forEach(function (node) { node.hidden = loggedIn; });
    $all("[data-nav-private]").forEach(function (node) { node.hidden = !loggedIn; });

    /* Fill the user name/email (textContent only, never innerHTML). */
    $all("[data-nav-user]").forEach(function (node) {
      node.textContent = "";
      if (!loggedIn) return;
      var name = user && user.name ? String(user.name) : "";
      var email = user && user.email ? String(user.email) : "";
      node.appendChild(el("span", "nav-user-name", name || email || "Account"));
      if (name && email) node.appendChild(el("span", "nav-user-email", email));
      node.title = name && email ? name + " (" + email + ")" : (name || email);
    });

    /* Highlight the current page in the nav; reports belong to the Dashboard section. */
    var active = document.body.getAttribute("data-page") || "";
    if (active === "report") active = "dashboard";
    $all(".site-nav [data-nav]").forEach(function (link) {
      var isActive = link.getAttribute("data-nav") === active;
      link.classList.toggle("is-active", isActive);
      if (isActive) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });

    /* Sign out: clear the saved login and return to login.html. */
    $all("[data-nav-signout]").forEach(function (button) {
      button.addEventListener("click", function () {
        window.API.clearAuth();
        window.location.href = "login.html";
      });
    });
  }

  /* On login.html / register.html: if a token is already saved, say so clearly
     and offer the dashboard, so nobody wonders why they still see these pages. */
  function initAuthNotice() {
    var box = document.getElementById("auth-signed-in");
    if (!box) return;
    if (!window.API.isLoggedIn()) {
      box.hidden = true;
      return;
    }

    var user = window.API.getUser();
    var who = user && (user.name || user.email) ? String(user.name || user.email) : "your account";

    box.textContent = "";
    box.appendChild(document.createTextNode("You're already signed in as " + who + ". "));
    var link = el("a", null, "Open your dashboard");
    link.href = "dashboard.html";
    box.appendChild(link);
    box.appendChild(document.createTextNode(" or sign out from the menu to use another account."));
    box.hidden = false;
  }

  function initPasswordToggles() {
    $all("[data-password-toggle]").forEach(function (button) {
      var input = document.getElementById(button.getAttribute("aria-controls"));
      if (!input) return;
      button.addEventListener("click", function () {
        var reveal = input.type === "password";
        input.type = reveal ? "text" : "password";
        button.textContent = reveal ? "Hide" : "Show";
        button.setAttribute("aria-label", reveal ? "Hide password" : "Show password");
        button.setAttribute("aria-pressed", reveal ? "true" : "false");
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    initHeader();
    initAuthNotice();
    initPasswordToggles();
  });

  window.UI = {
    $: $,
    $all: $all,
    el: el,
    toNumber: toNumber,
    fixed: fixed,
    compact: compact,
    formatClock: formatClock,
    formatDate: formatDate,
    scoreBand: scoreBand,
    showError: showError,
    hideError: hideError,
    setBusy: setBusy
  };
})(window, document);
