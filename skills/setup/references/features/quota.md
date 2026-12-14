# Feature: quota (user scope)

Needs: the agent scan (`scan.md`), saved under the one approval; declining it ends this feature. Optional, off by default. Offer only agents the scan recorded present.

Every question follows [interview.md](../interview.md): native question tool, neutral approvals, explicit yes; fallback only as stated there (advisory, agent judgment).

Ask as a separate consent, with neutral Yes and No, none preselected or recommended: "Let this plugin check your AI usage limits before sharing work with helpers?"
Yes: After separate path approval, save the local quota opt-in. When about to hand off work, read limits older than 15 minutes using agy, claude or codex; those programs contact their providers with your accounts. The plugin sends nothing about you.
No: Leave usage checks off; ask later.
Undo: Preview --off and approve it, or use FNL_QUOTA_PROBE=off.
Choices: "Yes, enable usage checks" / "No, leave checks off".
For Claude add:
"The probe starts each Claude Code install with its usual configuration; the default install runs without `CLAUDE_CONFIG_DIR` and listed extra folders with it set; its hooks, plugins and servers run." A default or timeout is not consent; a No leaves probing off. Asking is advisory (agent judgment).

After interest, run `python3 -I <this skill folder>/scripts/quota_setup.py preview --agents <present commands>` with names from `agy claude codex`. Add each extra Claude folder as `--claude-config 'label:/absolute/folder'` and each extra Codex home (the folder a command such as `codexalt` sets as `CODEX_HOME`) as `--codex-home 'label:/absolute/folder'`; per family the default install counts toward four, and the two families are counted apart.

The default Codex home is `~/.codex` itself under the label `default`, never another label, and `default` names no other folder; the label of `codexalt`'s home is `alt`, so routing reads `Quota codex/alt`; `codexdefault` is reserved and never a helper. A default home that does not exist yet is recorded and left unchecked, so its own reading fails without touching the others.
Applying a new section drops the cached readings and backoff of every install whose label it removes or points at another folder. Show the section with every confirmed executable path, its resolved target, interpreter and config folder, then ask: "Use the programs at the locations shown to check your AI usage limits?"
Yes: Apply the stored plan to the canonical quota configuration, saving the checked program locations. Saving runs no usage command; later checks contact their providers.
No: Leave the saved settings unchanged; ask later with a new plan.
Undo: Preview --off and approve it.
Choices: "Yes, use these programs" / "No, leave settings unchanged".
Then ask as optional free text, per install shown: "Stop handing work to an install once its weekly quota left falls below a percent? Give `<family>/<label>=<percent>` (10 to 95), or leave blank for the default 10%."
For example `claude/work=15` stops routing to that install once 85% of its week is used. Pass each answer as `--weekly-floor <family>/<label>=<percent>` to the same preview; the script accepts only recorded installs (a Claude label or a Codex home label from the preview, `default` for agy and for codex without listed homes) and writes one `- Weekly floor:` line.
A blank answer records no floor. Routing reads it from `quota_probe.py status`; honoring it when choosing an agent is advisory (agent judgment), and `review_route.py` and `route_pick.py` apply it.
The preview saves its plan, creation time and digest privately in `<data root>/state/quota/preview.json` (mode 0600).
Apply only that stored preview with `quota_setup.py apply --digest <full Digest> --yes`; a successful apply removes it. The script refuses previews older than 60 minutes and enforces the digest, current host content, canonical root, owner/mode/ancestor checks and folder validation; it resolves executables only in preview and runs no usage command. Resolution searches the session `PATH`; the confirmed path's basename must equal the agent name, and the preview shows its resolved target (possibly a versioned filename) for the user to confirm.
Both paths are recorded and execution uses the checked target. To withdraw, preview `--off` and confirm its apply the same way.

Enforcers: the on-demand reader enforces the separate opt-in, the 15-minute minimum age and backoff; `FNL_QUOTA_PROBE=off` disables it. Before routing the coordinator runs `quota_probe.py read --family <agy|claude|codex>`; with neither cache nor backoff the first reading starts at once. The command reserves a 30-minute retry before invoking each install and waits for its own commands. Hooks start no reading.
The context probe (`context_snapshot.py probe` in `tidy`, reading the current session's size on request) runs only the Claude Code or Codex program confirmed here, so it needs this setup. After a Claude Code or Codex update moves its program, the probe refuses it: run this setup again; `/setup doctor` names the family.
Claude Code alone has a StopFailure hook that records only the family and time of an exact `rate_limit` error when probing is on; this advisory marker is overridden by a newer successful reading and the user's statement wins. Scan and Check show cached readings, not runtime proof.
