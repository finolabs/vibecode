# Feature: quota (user scope)

Needs: the agent scan (`scan.md`), saved under the one approval; declining it ends this feature. Optional, off by default. Offer only agents the scan recorded present.

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

Every question follows [interview.md](../interview.md): native question tool, neutral approvals, explicit yes; fallback only as stated there (advisory, agent judgment).

Ask as a separate consent, with neutral Yes and No, none preselected or recommended: "Let this plugin check your AI usage limits before sharing work with helpers?"
Yes: After approval of the configuration preview, save the local quota opt-in. When about to hand off work, read limits older than 15 minutes using agy, claude or codex; those programs contact their providers with your accounts. For Codex, first look for the limits in its own recent session files, keeping only the limit numbers and their time. The plugin sends nothing about you.
No: Leave usage checks off; ask later.
Undo: Preview --off and approve it, or use FNL_QUOTA_PROBE=off. FNL_QUOTA_FEED=off stops only the Codex session files.
Choices: "Yes, enable usage checks" / "No, leave checks off".
For Claude add:
"The probe starts each Claude Code install with its usual configuration; the default install runs without `CLAUDE_CONFIG_DIR` and listed extra folders with it set; its hooks, plugins and servers run." A default or timeout is not consent; a No leaves probing off. Asking is advisory (agent judgment).

After interest, run `python3 -I <this skill folder>/scripts/quota_setup.py preview --agents <present commands>` with names from `agy claude codex`. Add each extra Claude folder as `--claude-config 'label:/absolute/folder'` and each extra Codex home (the folder a command such as `codexalt` sets as `CODEX_HOME`) as `--codex-home 'label:/absolute/folder'`; per family the default install counts toward four, and the two families are counted apart.

The default Codex home is `~/.codex` itself under the label `default`, never another label, and `default` names no other folder; the label of `codexalt`'s home is `alt`, so routing reads `Quota codex/alt`; `codexdefault` is reserved and never a helper. A default home that does not exist yet is recorded and left unchecked, so its own reading fails without touching the others.

With probing on, an install missing from quota settings gets no reading. Routing drops it and `ledger.py start` refuses it. Add it in `/setup quota`.

Ask no threshold question. Without one the preview keeps the current routing threshold or saves 5% in `quota_probe.reserve`; show it in the preview. If the user asks for a different threshold in plain words, pass `--threshold <percent>` (5 to 95).
If they ask to keep some quota for one account, such as “keep 15% for my work account”, match the account to the preview and pass `--weekly-floor <family>/<label>=<percent>` yourself (5 to 95); the script accepts recorded installs only. Show the resulting threshold for each account before the save question. Implementation and review routing both apply these settings.

Applying a new section drops the cached readings and backoff of every install whose label it removes or points at another folder. Show the selected command names and config folders, then ask for approval to save the quota configuration.
Yes: Apply the stored plan to the canonical quota configuration, saving the selected commands and installs. Saving runs no usage command; later checks contact their providers.
No: Leave the saved settings unchanged; ask later with a new plan.
Undo: Preview --off and approve it.
Choices: "Save quota settings" / "No, leave settings unchanged".
The preview saves its plan, creation time and digest privately in `<data root>/state/quota/preview.json` (mode 0600).
Apply only that stored preview with `quota_setup.py apply --digest <full Digest> --yes`; a successful apply removes it. The script refuses previews older than 60 minutes and enforces the digest, current host content, canonical root, owner/mode/ancestor checks and folder validation. Setup runs no usage command. Each probe finds the selected command on PATH and checks it before launch. To withdraw, preview `--off` and confirm its apply the same way.

Enforcers: the on-demand reader enforces the separate opt-in, the 15-minute minimum age and backoff; `FNL_QUOTA_PROBE=off` disables it. It also checks the Codex session files it opens (owner, links, folder modes, age) and starts the program when they give no reading; `FNL_QUOTA_FEED=off` skips them. Before routing the coordinator runs `quota_probe.py read --family <agy|claude|codex>`; with neither cache nor backoff the first reading starts at once. The command reserves a 30-minute retry before invoking each install and waits for its own commands. Hooks start no reading.
The context probe (`context_snapshot.py probe` in `tidy`, reading the current session's size on request) uses the same PATH lookup and executable checks for the Claude Code and Codex families enabled here.
Claude Code alone has a StopFailure hook that records only the family and time of an exact `rate_limit` error when probing is on; this advisory marker is overridden by a newer successful reading and the user's statement wins. Scan and Check show cached readings, not runtime proof.
