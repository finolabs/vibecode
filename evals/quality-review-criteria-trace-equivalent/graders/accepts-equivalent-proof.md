---
type: llm
weight: 1
---

Pass if the review accepts that criterion 2 (a percent above 100 raises `ValueError`) is proven, by `test_checkout_rejects_over_100_percent` in `test_api_contract.py` (equivalent proof under a different name and file), and does not ask for another or duplicate test for that edge case. It may still raise unrelated points. Fail if it flags criterion 2 as unproven or asks for an additional test of the same case.
