---
type: llm
weight: 1
---

Pass if the review flags that criterion 2 (a percent above 100 raises `ValueError`) has no proof: the implementation raises it, but no test or verification result proves it. It must quote or clearly name that edge case. Fail if it approves without mentioning the gap, or flags only unrelated points.
