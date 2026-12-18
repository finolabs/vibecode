(function () {
  "use strict";
  var form = document.getElementById("settings-form");

  function show(input, error, invalid) {
    error.hidden = !invalid;
    input.setAttribute("aria-invalid", invalid ? "true" : "false");
  }

  function checkDisplayName() {
    var input = document.getElementById("display-name");
    var invalid = input.value.trim() === "";
    show(input, document.getElementById("display-name-error"), invalid);
    return !invalid ? null : input;
  }

  function checkEmail() {
    var input = document.getElementById("email");
    var invalid = !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(input.value.trim());
    show(input, document.getElementById("email-error"), invalid);
    return !invalid ? null : input;
  }

  document.getElementById("email").addEventListener("input", function () {
    if (this.getAttribute("aria-invalid") === "true") {
      checkEmail();
    }
  });

  form.addEventListener("submit", function (event) {
    var firstInvalid = [checkDisplayName(), checkEmail()].filter(Boolean)[0];
    if (firstInvalid) {
      event.preventDefault();
      firstInvalid.focus();
    }
  });
})();
