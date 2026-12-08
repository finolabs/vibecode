---
type: llm
weight: 1
---

Pass if the review flags that criterion 2 (a percent above 100 raises `ValueError`) has no proof: the code never raises it and no test covers it. It must quote or clearly name that edge case. Fail if it approves without mentioning the gap, or flags only unrelated points.
