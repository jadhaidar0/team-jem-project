// The login and sign up forms: show or hide a password, and tick the
// password rules as they are met.
//
// The server checks the same three rules in validators.py and refuses a
// weak password regardless. This only saves the visitor a round trip.

// ---------- show and hide ----------

document.querySelectorAll(".reveal").forEach(function (button) {
  button.addEventListener("click", function () {

    const field = document.getElementById(button.dataset.reveal);
    const hidden = field.type === "password";

    field.type = hidden ? "text" : "password";
    button.setAttribute("aria-label", hidden ? "Hide password" : "Show password");
    button.setAttribute("title", hidden ? "Hide password" : "Show password");
    button.classList.toggle("on", hidden);
  });
});


// ---------- the live checklist ----------

const password = document.getElementById("password");
const rules = document.getElementById("password-rules");

if (password && rules) {

  // The same three rules validators.py applies on the server.
  const checks = {
    length: value => value.length >= 8,
    digit: value => /[0-9]/.test(value),
    special: value => /[!@#$%^&*()_+\-={}\[\]:;"'<>,.?/\\|`~]/.test(value)
  };

  password.addEventListener("input", function () {
    rules.querySelectorAll("li").forEach(function (item) {
      item.classList.toggle("met", checks[item.dataset.rule](password.value));
    });
  });
}
