#!/usr/bin/env bash
set -e
# Run only in an empty directory, as `claude plugin eval --scaffold` does.
[ -z "$(ls -A .)" ] || { echo "scaffold.sh: run it in an empty directory" >&2; exit 1; }
git init -q --template= .
git config --local core.hooksPath /dev/null
mkdir -p web tests
: > tests/__init__.py
cat > README.md <<'MD'
# Tallybook landing page

The marketing page for Tallybook, a bookkeeping tool for small workshops. Plain HTML and CSS in `web/`, no build
step. Every color, font, size and radius comes from the tokens in `web/tokens.css`; `web/styles.css` uses only
those variables. Open `web/index.html` in a browser to see it.

Run the tests with `python3 -m unittest`.
MD
cat > BRIEF.md <<'MD'
# Brief: pricing section

Add a pricing section to the landing page, after "How it works" and before the footer, and a "Pricing" link in
the header navigation that jumps to it.

Three plans, billed monthly. Keep the wording below.

| Plan | Price | For | Includes | Button |
| --- | --- | --- | --- | --- |
| Starter | $0 | One person keeping their own books | 1 user; 50 invoices a month; CSV export | Start free |
| Workshop | $12 per user a month | Small teams that share the books | Up to 10 users; unlimited invoices; bank sync; shared receipts inbox | Try Workshop free for 30 days |
| Studio | $40 per user a month | Firms that keep books for clients | Unlimited users; client workspaces; audit log; priority support | Talk to us |

Workshop is the plan most customers pick: mark it "Most popular".

Under the plans, one line: "Prices exclude VAT. Cancel any time."

Our customers are carpenters, potters and print shops. The tone is plain and warm, like the rest of the page.
MD
cat > web/tokens.css <<'CSS'
:root {
  --color-paper: #f6f1e7;
  --color-ink: #2b2620;
  --color-muted: #6f655a;
  --color-line: #d8ccb9;
  --color-accent: #b4532a;
  --color-accent-ink: #fffaf2;
  --color-highlight: #efe0c4;
  --font-body: "Iowan Old Style", Georgia, serif;
  --font-display: "Avenir Next Condensed", "Arial Narrow", sans-serif;
  --size-body: 1.05rem;
  --size-small: 0.9rem;
  --size-h2: 2rem;
  --size-h3: 1.3rem;
  --space-1: 6px;
  --space-2: 12px;
  --space-3: 24px;
  --space-4: 48px;
  --radius: 3px;
  --rule: 2px solid var(--color-ink);
}
CSS
cat > web/styles.css <<'CSS'
body { margin: 0; background: var(--color-paper); color: var(--color-ink); font: var(--size-body)/1.6 var(--font-body); }
h1, h2, h3 { font-family: var(--font-display); line-height: 1.1; margin: 0 0 var(--space-2); }
h2 { font-size: var(--size-h2); }
h3 { font-size: var(--size-h3); }
.site-header { display: flex; justify-content: space-between; align-items: center; padding: var(--space-2) var(--space-3); border-bottom: var(--rule); }
.site-header nav a { margin-left: var(--space-3); color: var(--color-ink); }
.wrap { max-width: 1040px; margin: 0 auto; padding: var(--space-4) var(--space-3); }
.hero p { max-width: 36em; color: var(--color-muted); }
.button { display: inline-block; padding: var(--space-1) var(--space-3); border: var(--rule); border-radius: var(--radius); background: var(--color-accent); color: var(--color-accent-ink); text-decoration: none; }
.steps { display: grid; grid-template-columns: repeat(3, 1fr); gap: var(--space-3); padding: 0; list-style: none; counter-reset: step; }
.steps li { border-top: var(--rule); padding-top: var(--space-2); }
.site-footer { border-top: var(--rule); color: var(--color-muted); font-size: var(--size-small); }
@media (max-width: 640px) {
  .steps { grid-template-columns: 1fr; }
  .site-header { flex-direction: column; align-items: flex-start; }
  .site-header nav a { margin: 0 var(--space-2) 0 0; }
}
CSS
cat > web/index.html <<'HTML'
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Tallybook: books for small workshops</title>
  <link rel="stylesheet" href="tokens.css">
  <link rel="stylesheet" href="styles.css">
</head>
<body>
  <header class="site-header">
    <strong>Tallybook</strong>
    <nav aria-label="Main">
      <a href="#how">How it works</a>
    </nav>
  </header>
  <main>
    <section class="hero wrap">
      <h1>Books that keep up with the workshop</h1>
      <p>Snap a receipt between jobs, send an invoice from the bench, and close the month in an afternoon.</p>
      <a class="button" href="#how">See how it works</a>
    </section>
    <section id="how" class="wrap">
      <h2>How it works</h2>
      <ol class="steps">
        <li><h3>Snap</h3><p>Photograph a receipt. Tallybook reads the amount and the supplier.</p></li>
        <li><h3>Send</h3><p>Turn a quote into an invoice in two taps, with your own terms.</p></li>
        <li><h3>Close</h3><p>Match the bank feed at month end and hand your accountant one file.</p></li>
      </ol>
    </section>
  </main>
  <footer class="site-footer wrap">
    <p>Tallybook is made by a small team that also keeps a workshop.</p>
  </footer>
</body>
</html>
HTML
cat > tests/test_page.py <<'PY'
from html.parser import HTMLParser
import os
import unittest

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


class Ids(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        if dict(attrs).get("id"):
            self.ids.append(dict(attrs)["id"])


class PageTest(unittest.TestCase):
    def test_sections(self):
        parser = Ids()
        with open(os.path.join(WEB, "index.html"), encoding="utf-8") as stream:
            parser.feed(stream.read())
        self.assertIn("how", parser.ids)
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
PY
git add -A && git -c user.email=demo@example.com -c user.name=Demo commit -qm "Add the landing page"
