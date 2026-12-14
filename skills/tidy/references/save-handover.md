# Save the repository handover while you can

After each accepted run, merge or settled decision, and whenever `ledger.py start` warns about your cached quota, save the goal, decisions, open runs and pull requests, and next action on stdin to `python3 -I <delegate folder>/scripts/handover_state.py write --repo . --session <id> --host <claude|codex|antigravity>`. Keep secrets and personal data out of the text. A host at its limit can save nothing. A session displaced by a takeover can save its own handover while the repository's latest remains available.

A repository save records the main checkout and coordinator in the shared registry when possible. Only an afk lease grants away coverage. For the user's request to save every coordinator, see [Save every coordinator's handover](handoff-all.md).
