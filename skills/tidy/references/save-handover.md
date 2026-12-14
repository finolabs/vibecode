# Save the repository handover while you can

After each accepted run, merge or settled decision, and whenever `ledger.py start` warns about your cached quota, save the goal, decisions, open runs and pull requests, and next action on stdin to `python3 -I <delegate folder>/scripts/handover_state.py write --repo . --session <id> --host <claude|codex|antigravity>`. Keep secrets and personal data out of the text. A host at its limit can save nothing. A session displaced by a takeover can save its own handover while the repository's latest remains available.

A repository save can register the main checkout and its first coordinator. Later saves refresh only a matching coordinator session. Only an afk lease grants away coverage. For the user's request to save every coordinator, see [Save every coordinator's handover](handoff-all.md).

## Make the repository safe to take over

Use this procedure for a handover to another host or session and for a handoff all save. These steps are advisory (agent judgment). A milestone or low-quota save by itself leaves work running.

1. Stop the coordinating loop for this repository at a safe point. Start no new dispatch, pull request, merge or review. Finish or safely stop the background runs and sessions you started for this repository. Use the host's supported controls and check the recorded run and session IDs before acting. Never stop a run or session you did not start. Leave the shared pause marker alone.
2. Record what was still running, with IDs, last known state and where to check results. Mark each as finished, stopped, still running or unknown. Record whether it is safe to take over and any remaining blocker. Mark it safe only when no outstanding or unknown work can conflict with the next writer. Save with `handover_state.py write --repo` and verify it with `latest` before writing back decisions and lessons.
3. Tell the recipient or user whether the save is verified and whether it is safe to take over. Include open work and the next action in one line. Keep the loop stopped until the user directs a resumption and the holder check permits it.
