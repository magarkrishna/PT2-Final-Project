/*
 * Landing page (index.html).
 * If the visitor is already signed in, the two hero buttons (and the bottom
 * call-to-action) point into the app instead of the login/register pages.
 */
(function () {
  "use strict";

  function updateSampleLink() {
    var sampleLink = document.getElementById("hero-sample");
    if (sampleLink) sampleLink.hidden = window.API.isLoggedIn();
  }

  window.addEventListener("pageshow", updateSampleLink);
  document.addEventListener("DOMContentLoaded", function () {
    updateSampleLink();
    if (!window.API.isLoggedIn()) return;

    var primary = document.getElementById("hero-primary");
    var secondary = document.getElementById("hero-secondary");
    var cta = document.querySelector("[data-index-cta]");

    if (primary) {
      primary.href = "dashboard.html";
      primary.textContent = "Open your dashboard";
    }
    if (secondary) {
      secondary.href = "record.html";
      secondary.textContent = "Record a talk";
    }
    if (cta) {
      cta.href = "dashboard.html";
      cta.textContent = "Open your dashboard";
    }
  });
})();
