/*
 * Register page (register.html).
 * Validates the fields, calls POST /api/auth/register with { name, email, password },
 * saves { token, user } and opens the dashboard. Server errors (for example a
 * duplicate email) are shown in the error box on the page.
 */
(function () {
  "use strict";

  var EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

  document.addEventListener("DOMContentLoaded", function () {
    var form = document.getElementById("register-form");
    if (!form) return;

    var errorBox = document.getElementById("register-error");
    var submitButton = document.getElementById("register-submit");
    var nameInput = document.getElementById("name");
    var emailInput = document.getElementById("email");
    var passwordInput = document.getElementById("password");
    var confirmInput = document.getElementById("confirm-password");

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

      var name = nameInput.value.trim();
      var email = emailInput.value.trim();
      var password = passwordInput.value;
      var confirm = confirmInput.value;

      /* Friendly client-side checks; the server validates everything again. */
      if (!name) return fail("Please enter your full name.", nameInput);
      if (!email) return fail("Please enter your email address.", emailInput);
      if (!EMAIL_PATTERN.test(email)) return fail("Please enter a valid email address.", emailInput);
      if (!password) return fail("Please enter a password.", passwordInput);
      if (password.length < 6) return fail("Password must be at least 6 characters.", passwordInput);
      if (!confirm) return fail("Please confirm your password.", confirmInput);
      if (password !== confirm) return fail("Passwords do not match.", confirmInput);

      UI.setBusy(submitButton, true, "Creating account…");
      try {
        var data = await API.register({ name: name, email: email, password: password });
        if (!data || !data.token) {
          throw new Error("The server returned an unexpected response. Please try again.");
        }
        API.saveAuth(data.token, data.user);
        window.location.href = "dashboard.html";
      } catch (error) {
        UI.setBusy(submitButton, false);
        fail(error && error.message ? error.message : "Could not create your account. Please try again.");
      }
    });
  });
})();
