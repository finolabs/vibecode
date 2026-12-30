# Feature: auto-merge (user and project scope)

Needs: nothing. Optional; off at both scopes until a yes here or the one yes of the [Default setup](../default.md), whose screen lists it at user scope when a second model family can review. In Advanced, asked only on an explicit request, `/setup auto-merge` or a sentence asking for auto-merge, at either scope (advisory, agent judgment). Run it from inside the repository for the project question.

Outside Default, every question follows [interview.md](../interview.md): native question tool, neutral Yes and No with none preselected or marked recommended, explicit yes; fallback only as stated there (advisory, agent judgment). A default, timeout or auto-selected option never counts as the yes, and a yes at one scope grants nothing at the other.

What it does, said first in plain words: while auto-merge is on, the coordinator or the session that wrote a pull request merges it without asking you whenever `merge_check.py ... --auto-merge`, run right before from a checkout of that repository, prints `AUTO-MERGE OK` (every review kind the change needs independently approving the current head or satisfying the recorded fallback, passing hosted checks with at least one `SUCCESS` or, where the repository has none, a passing run of its approved check list, the complete changed-file list and the router marker present).
There is no exception by content: a pull request that changes the merge check or this setting merges the same way once its reviews approve. After each merge the agent posts one line in chat and keeps one local record (pull request number, head, merge commit, review kinds; a hash of the repository name, no names or text). The answer is advisory: it is the authority the agent reads, not a lock, and your host's own permission rules or auto mode may still ask or refuse.

## User scope

On a converted install, preview the existing `reviews` area with only `auto_merge` changed to the requested value and today's ISO date, then follow [Write converted settings](../machine-settings.md#write-converted-settings). On a legacy install, show the exact line the answer writes in `## Reviews` of local host.md, with today's date: `- Auto-merge: on (YYYY-MM-DD)` or `- Auto-merge: off (YYYY-MM-DD)`. Ask: "Merge your pull requests without asking you, whenever every review and check the merge check reads has passed, in every repository that has no setting of its own?"
Yes: Save the on line. Every repository without a project setting merges without asking once its merge check passes. Nothing is sent.
No: Save the off line; merges keep waiting for your go.
Undo: Change the line to `off` through `/setup auto-merge`, or delete it.
Choices: "Yes, merge without asking" / "No, ask me each time".
For legacy settings, `review_config.auto_merge` reads the line strictly: one exact line, a real date not in the future; anything else is off. Writing it is advisory (agent judgment).

## Project scope

From inside the repository, show the exact value and where it goes: `"auto-merge": "on"` (or `"off"`) in this repository's own settings file (`.finolabs/vibecode/settings.json` of the main checkout), and that it overrides the user line in this repository, both ways, for pull requests of the GitHub repository its `origin` fetches from and pushes to, which the approval binds (a later change of origin reads as off until setup runs again).
Say the current value when that file holds one, else "not set". Ask: "For this repository only, merge pull requests without asking you whenever the merge check passes?"
Yes: Save `on` for this repository; it wins over the user line here. Nothing is sent.
No: Ask a second question only when the user line is on: "Keep asking before merges in this repository, even though auto-merge is on for your account?" Yes saves `off`; No leaves the key unset, so the user line decides.
Undo: `python3 -I <this skill folder>/scripts/project_progress.py settings --clear auto-merge`, so the user line decides again.
Choices: "Yes, merge without asking here" / "No, do not turn it on here".
On a yes run `python3 -I <this skill folder>/scripts/project_progress.py settings --set auto-merge=on` (or `=off`) from inside the repository. It needs no metrics consent, writes owner-only, adds `.finolabs/` to `.git/info/exclude` and records the approved digest; a file a repository ships, or a hand edit, is never approved and so never turns auto-merge on. Enforcers: `project_progress.py` for the write and its grammar; `auto_merge.py` and `merge_check.py --auto-merge` for the read; the interview is advisory (agent judgment).

## Check

`auto_merge.py state --repo <owner/name>` of the `review-gate` skill prints the effective value and its source; `auto_merge.py log` lists the records.
