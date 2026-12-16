# Tips

Read the shared rules in [map.md](map.md#rules). Give the tips that fit the question.

- **Open a new session after installing or updating.** Plugins load when a session starts.
- **Ask whether the work is still on track.** `/advisor goal` checks the work against its confirmed goal and criteria; when work grows past what the goal needs, the agent asks it the proportion question and you choose `continue`, `narrow` or `stop`. Before closing a story or spec or preparing a release, the agent asks which planned items are met, missing or deferred.
- **Check before you change.** Use `/setup doctor` to see what is configured.
- **Set away coverage.** Tick repositories in `/afk start`. `/afk repos` lists defaults.
- **Convert machine settings once.** `/setup doctor` offers to move the settings that scripts read from `host.md` into `settings.json` in the data folder, after a preview and with backups; update the plugin on every host first. Afterwards change them through `/setup`, and keep only prose in `host.md`.
- **See repository progress.** Ask about progress or run `/status` for task counts, open pull requests and delegated runs. With usage metrics on, the seven-day delegation line also counts kept tasks. For run results by model and effort, use the `delegate` skill’s `ledger.py summary --scorecard`, or use `--quota` for quota spent per dispatch. Add `--full` for all summary rows.
- **Type the full name when a host command shares it.** On Claude Code, `/finolabs-vibecode:help` and `/finolabs-vibecode:status` reach this plugin; on Codex type `$` instead of `/`.
- **Keep the main checkout on the default branch.** Every branch gets its own worktree. After a merge, `worktree_sweep.py list` shows which ones can go (`commit-messages`). For delegated work, `tidy` cleans up its repository's worktrees and archives the coordinator's eligible sessions.
- **Shape before you build.** Say "let's brainstorm" or "let's discuss" and `shape` interviews you; nothing is acted on until you confirm.
- **Ask for proof, not a summary.** "Did the tests pass?" makes the agent run `verify` and report what ran, what skipped and what was filtered out.
- **Ask for the test level.** When an agent proposes many tests, paid evals or a trial by you, ask "what level is this, and what does it answer that we do not know yet?" `verify` makes it take the lowest level that fits.
- **Ask for a UI review with evidence.** "Review the slides" or "Check this dashboard for AI slop" runs `ui-review-gate` on images of the real output and its source. Supply a spec or moodboard if available. For web pages, the gate still reports measured contrast, target sizes and overflow at four widths, plus a keyboard pass.
- **Give every helper the same limits.** On macOS, `/setup delegation` can turn on the shared sandbox: delegated runs write only where the preview shows, and connect only to the hosts it lists and to services on your own machine. They can commit and use `gh` by themselves, and push when you answer yes to that question. Install `srt` yourself first, with the command setup prints.
- **Let Claude Code stop unqueued heavy jobs.** `/setup delegation` can turn on the heavy-job gate: a command like `docker compose up` must then run through `heavy_run.py`, one heavy job at a time on the machine.
- **Review the assignment before saving it.** Setup shows the recommended assignment in the settings table. After your yes and the scan save, it prepares the writer preview and applies the agreed rows. `/setup delegation` shows the decision matrix as a grid and writes nothing until you say yes to that exact preview; `/setup doctor` says which source routes and which rows have fewer than two candidates.
- **Save before quota runs out.** Save a repository handover after each accepted run, merge or settled decision and at the ledger's low-quota warning.
- **Save every coordinator.** Type `/handoff all` while recipients still have quota. It costs a turn per recipient. If a host has already run out, use `/handoff takeover all` from a fresh session to choose repositories based on recorded evidence.
- **Hand over one repository.** Ask its coordinator to hand over before switching hosts or sessions. The coordinator uses the advisory stop procedure and records whether it is safe to take over.
- **Wrap up instead of losing context.** Ask `handoff` to save progress or hand over. It saves the handover through `tidy` so the next session can continue.
- **One pull request per spec.** The agent opens a draft pull request before the first task and reviews it once, when every task has landed; ask follow-ups to join the open pull request instead of a new one.
- **Join the unit’s open integration branch.** Check before branching or opening a pull request, so the unit’s tasks land through one draft.
- **Let a stalled review stop.** When a review kind's blocking count stops falling, routing stops for you with a checkpoint and the merge check prints `stop due`; continue with `--owner-scope` and `--checkpoint`, or change the plan.
- **Merge the base without a new review.** When the pull request is behind, merge the base branch and change nothing else in that commit: the posted reviews still count once the hosted checks pass, unless both sides changed the same code or instruction file.
- **Try each green landing.** With local development builds enabled, use the updated release checkout on your machine. Record the criterion, commit and observation if using it as evidence. Run the targeted tests too (advisory, agent judgment). `dev_build.py return` brings back stable.
