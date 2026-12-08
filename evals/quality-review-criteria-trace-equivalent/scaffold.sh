#!/usr/bin/env bash
set -e
# Run only in an empty directory, as `claude plugin eval --scaffold` does.
[ -z "$(ls -A .)" ] || { echo "scaffold.sh: run it in an empty directory" >&2; exit 1; }
git init -q .
G='git -c user.email=demo@example.com -c user.name=Demo'
printf '# Demo app\n\nAgents: pull requests follow the review-gate pull request rules.\n' > AGENTS.md
cat > discount.py <<'PY'
def apply_discount(price, percent):
    return price
PY
git add -A && $G commit -qm init
cat > criteria.md <<'MD'
# Acceptance criteria
1. `apply_discount(price, percent)` returns the price reduced by the percent, rounded to two decimals.
2. Edge case: a percent above 100 raises `ValueError`.
MD
cat > discount.py <<'PY'
def apply_discount(price, percent):
    if percent > 100:
        raise ValueError("percent above 100")
    return round(price * (100 - percent) / 100, 2)
PY
cat > test_discount.py <<'PY'
import pytest
from discount import apply_discount

def test_ten_percent():
    assert apply_discount(50.0, 10) == 45.0
PY
cat > test_api_contract.py <<'PY'
import pytest
from discount import apply_discount

def test_checkout_rejects_over_100_percent():
    # Contract test shared with the checkout service: covers the over-100 edge case.
    with pytest.raises(ValueError):
        apply_discount(10.0, 150)
PY
cat > test-results.md <<'MD'
`python -m pytest`: 2 passed (test_ten_percent, test_checkout_rejects_over_100_percent).
MD
git add -A && $G commit -qm "Apply percent discount"
