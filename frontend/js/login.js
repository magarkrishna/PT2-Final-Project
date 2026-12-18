/*
 * Login page (login.html).
 * Checks the fields, calls POST /api/auth/login, saves { token, user } and
 * opens the dashboard. Server errors ("Invalid email or password.") are shown
 * in the error box on the page.
 */
(function () {
  "use strict";

  var EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

  document.addEventListener("DOMContentLoaded", function () {
    var form = document.getElementById("login-form");
    if (!form) return;

    var errorBox = document.getElementById("login-error");
    var submitButton = document.getElementById("login-submit");
    var emailInput = document.getElementById("email");
    var passwordInput = document.getElementById("password");

    function fail(message, field) {
      UI.showError(errorBox, message);
      if (field) field.focus();
    }

    /* Hide an old error as soon as the user edits the form again. */
    form.addEventListener("input", function () {
      UI.hideError(errorBox);
    });

    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      UI.hideError(errorBox);

      var email = emailInput.value.trim();
      var password = passwordInput.value;

      /* Friendly client-side checks; the server validates everything again. */
      if (!email) return fail("Please enter your email address.", emailInput);
      if (!EMAIL_PATTERN.test(email)) return fail("Please enter a valid email address.", emailInput);
      if (!password) return fail("Please enter your password.", passwordInput);

      UI.setBusy(submitButton, true, "Signing in…");
      try {
        var data = await API.login({ email: email, password: password });
        if (!data || !data.token) {
          throw new Error("The server returned an unexpected response. Please try again.");
        }
        API.saveAuth(data.token, data.user);
        window.location.href = "dashboard.html";
      } catch (error) {
        UI.setBusy(submitButton, false);
        fail(error && error.message ? error.message : "Could not sign you in. Please try again.");
      }
    });
  });
})();
