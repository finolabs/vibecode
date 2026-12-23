# Context pressure

Loaded from `tidy` "Context pressure", which names when.

The **host** compacts at its own threshold: a host setting, not this plugin. The skill adds what the host cannot know: which decisions and next action to write back before compaction. The **agent** performs that writeback; it is advisory, not automatically enforced.

**Context check.** With counts from a fresh snapshot or probe and a chosen threshold, `context_steward.py check` can help identify when to save a handover near that threshold. Its output is advisory. The host compacts automatically.

**Prepare the handover.** Save it at milestones and when the Codex handover reminder fires. Use [Handover content](handover.md) and the plugin's `handover_state.py write --session <id>` with the text on stdin (add `--host codex` or `--host antigravity` on those hosts). Write back decisions and lessons, then continue work and let the host compact. The script stores a private UTF-8 handover up to 8 KiB, with a 24-hour read lifetime and a limit of 20 files. On source `compact`, the session-start hook shows the handover or its read command. A standalone skill install uses the manual procedure in [handover.md](handover.md).

An agent reads its own context percentage only from a fresh snapshot or probe of its own session. **About 60% is advisory (agent judgment)**: a point to consider a boundary, not the host's compaction threshold, which is usually later (below); never invent a percentage. At task boundaries, use host-exposed usage if available and judge pressure from the work. The following choices are advisory, enforced by agent judgment:

- Only when the user wants a manual compaction, hand them the command ready to copy, alone in a fenced block; the plugin's `handover_state.py write --focus` prints it, and the agent copies that output unchanged, composing it by hand only on a standalone skill install without the script: on Claude Code `/compact <focus>`, where the focus is one line in the user's language naming what this workstream's summary must keep (the goal, the current task, open runs and pull requests by number, the next action) and ending with the saved handover by name: the exact read command `python3 -I <plugin folder>/scripts/handover_state.py read --session <Session id>`, so the session reads it after the compaction even when the session-start hook does not add it; when no handover was saved, save one first; on Codex a bare `/compact`, since it documents no focus text (unverified on each version), followed by a second block for the user to send right after it: `Read the handover: python3 -I <plugin folder>/scripts/handover_state.py read --session <Session id>`; on Antigravity, whose `/compact` may not exist ([context-settings.md](context-settings.md)), `/new` or `/fork` with the short handover instead, ending with the same read command. The user sends this text to the agent, so write it in the user's voice: the user speaks in the first person and addresses the agent, so a step waiting on the user's approval reads "waits for my go", never "waits for your go". The focus holds no secrets or personal data (advisory, agent judgment).
- A wholly new, independent task starts in a fresh, correctly named session in the matching checkout, with a short verified handover.
- A finished user story (review gate closed) or release is a natural boundary: prefer a fresh session for the next one with a short handover. A coordinator session whose context is still light may continue (`delegate`).
- Delegated agents follow the same rule: start a fresh run with a short handover brief rather than resuming a run that has used much of its window.
- Read counts per [context-reading.md](context-reading.md): a fresh status-line snapshot, else `probe` with your own session id. Without a reading, say so; never invent counts, a threshold or a percentage, or interrupt active work (advisory, agent judgment).

Before a compaction, a fresh session or the end of the work, write back a decision or lesson that would change what an agent does next time, through the knowledge-base procedure ([knowledge.md](knowledge.md)). A compaction with nothing new to keep carries only the handover.

Read [context-settings.md](context-settings.md) before suggesting native settings, the Antigravity compaction stop, the compaction nudge or PreCompact.

For a repository handover that another coordinating host can find, see [save-handover.md](save-handover.md).
