#!/usr/bin/env bash
set -e
# Run only in an empty directory, as `claude plugin eval --scaffold` does.
[ -z "$(ls -A .)" ] || { echo "scaffold.sh: run it in an empty directory" >&2; exit 1; }
git init -q --template= .
git config --local core.hooksPath /dev/null
mkdir -p web tests
: > tests/__init__.py
cat > README.md <<'MD'
# Account settings page

A plain HTML, CSS and JavaScript settings page: `web/settings.html`, `web/settings.css` and `web/settings.js`.
No build step and no framework. Open `web/settings.html` in a browser to see it.

Each field follows one pattern: a `label` tied to its input, a hint, and an error message in a
`p.field-error` that starts `hidden` and that the input names in `aria-describedby`. `settings.js` checks
the fields on submit and shows or hides each error.

Run the tests with `python3 -m unittest`.
MD
cat > web/settings.html <<'HTML'
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Account settings</title>
  <link rel="stylesheet" href="settings.css">
</head>
<body>
  <main class="page">
    <h1>Account settings</h1>
    <form id="settings-form" class="settings" novalidate>
      <div class="field">
        <label for="display-name">Display name</label>
        <p class="field-hint" id="display-name-hint">Shown on your public profile.</p>
        <input id="display-name" name="display_name" type="text" required maxlength="40"
               autocomplete="nickname" aria-describedby="display-name-hint display-name-error">
        <p class="field-error" id="display-name-error" hidden>Enter a display name.</p>
      </div>
      <div class="field">
        <label for="time-zone">Time zone</label>
        <p class="field-hint" id="time-zone-hint">Used for reminder emails.</p>
        <select id="time-zone" name="time_zone" aria-describedby="time-zone-hint">
          <option value="UTC">UTC</option>
          <option value="Europe/Lisbon">Lisbon</option>
          <option value="Asia/Tokyo">Tokyo</option>
        </select>
      </div>
      <div class="actions">
        <button type="submit" class="button-primary">Save settings</button>
      </div>
    </form>
  </main>
  <script src="settings.js"></script>
</body>
</html>
HTML
cat > web/settings.css <<'CSS'
:root {
  --ink: #1d2433;
  --muted: #5b6475;
  --line: #c9cfda;
  --accent: #2f5d50;
  --danger: #a3271f;
  --radius: 6px;
  --space: 8px;
  font-family: Georgia, "Times New Roman", serif;
  color: var(--ink);
}
.page { max-width: 560px; margin: calc(var(--space) * 5) auto; padding: 0 calc(var(--space) * 2); }
.settings { display: grid; gap: calc(var(--space) * 3); }
.field { display: grid; gap: var(--space); }
.field label { font-weight: bold; }
.field-hint { margin: 0; color: var(--muted); font-size: 0.9rem; }
.field input, .field select {
  padding: var(--space); border: 1px solid var(--line); border-radius: var(--radius); font: inherit;
}
.field input[aria-invalid="true"] { border-color: var(--danger); }
.field-error { margin: 0; color: var(--danger); font-size: 0.9rem; }
.button-primary {
  padding: var(--space) calc(var(--space) * 2); border: 0; border-radius: var(--radius);
  background: var(--accent); color: #fff; font: inherit;
}
:focus-visible { outline: 3px solid var(--accent); outline-offset: 2px; }
CSS
cat > web/settings.js <<'JS'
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

  form.addEventListener("submit", function (event) {
    var firstInvalid = [checkDisplayName()].filter(Boolean)[0];
    if (firstInvalid) {
      event.preventDefault();
      firstInvalid.focus();
    }
  });
})();
JS
cat > tests/test_settings_page.py <<'PY'
from html.parser import HTMLParser
import os
import unittest

PAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "settings.html")


class Elements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements = []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))


def elements():
    parser = Elements()
    with open(PAGE, encoding="utf-8") as stream:
        parser.feed(stream.read())
    return parser.elements


class SettingsPageTest(unittest.TestCase):
    def test_display_name_has_a_label(self):
        labels = [a.get("for") for t, a in elements() if t == "label"]
        self.assertIn("display-name", labels)

    def test_error_starts_hidden(self):
        error = [a for t, a in elements() if a.get("id") == "display-name-error"][0]
        self.assertIn("hidden", error)
PY
git add -A && git -c user.email=demo@example.com -c user.name=Demo commit -qm "Add the account settings page"
