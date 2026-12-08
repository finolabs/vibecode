# setup

Typed by the user only.

**What it does.** Configures the plugin for your user account, a project repository, or both, and drafts instruction files. A bare run asks the scope and offers the beginner path, Quick (confirm inert defaults once) or Advanced (ask each item). It writes only what you confirm and installs nothing.

**When to use it.** The first time on a machine or in a repository, to turn on one feature, to check what is set up, or to change Delegation mode.

**Type:** Claude Code `/finolabs-vibecode:setup` or `/setup`; Codex `$setup`; Antigravity `/setup`. Arguments: `[afk | auto-merge | checks | companions | compaction | delegation | metrics | project | quota | roles | instructions | doctor | scan | mode [args]]`.

## Tips

- When drafting instructions, defer a new orchestration layer without a baseline and an observed improvement tied to an acceptance criterion (advisory, agent judgment). Approve the preview for each file before setup writes it.

- `/setup doctor` changes no setting: run it to see what is set up and what happens automatically.
- The `/setup doctor` limits block shows where the effective values came from and flags approved check wrappers that appear to set their own load gate.
- Configuration is local by default. Plugin and agent settings go in the data root or untracked local files. Use a tracked file only when you name it.
- `/setup <feature>` opens one feature, for example `afk`, `checks` or `metrics`. The older `/setup add <feature>` and `/setup check` were removed in 0.3.5 with no alias: `/setup add <x>` answers in one line that the syntax is now `/setup <x>`, and the read-only check is `/setup doctor`.
- `/setup auto-merge` lets pull requests merge without asking you once `merge_check.py --auto-merge` passes with independent reviews and passing hosted checks, for your account or one repository (the repository's answer wins there). Both start off.
- A plain sentence such as "install everything" never answers a consent question; each grant keeps its own question.
- `/setup delegation` asks which helpers to use as one multiple-choice question built from the scan, then one picker per role. With no matrix set, `/setup roles` and `/setup delegation` first offer a recommended assignment: reviews on the strongest family other than the coordinator's, planning on the strongest planning model, levels 1-5 for each present family. Yes shows the preview and the usual save question, whose own yes writes it; no asks each role. It needs a current scan (`/setup scan` when the list is stale). Both ask which types of work (frontend, design, video, three-d, image-generation, transcription) go to which helper first, Quick mode included; an extra install such as `claudealt` may take them.
- On Claude Code, `/setup delegation` can also turn on the heavy-job gate after a shown preview: heavy commands such as `docker compose up` are then refused unless they run through `heavy_run.py`. Run it again after a plugin update.
- On macOS and Linux, `/setup delegation` offers the load guard in its own question after a preview, and `/setup doctor` shows its state.
- On macOS, `/setup delegation` also offers the shared sandbox: one set of limits (`srt`, which you install yourself) for every delegated Codex, Claude Code and Antigravity command-line run. It asks on its own whether runs may push to GitHub. Its preview shows the folders and hosts a run may use, and the exact Antigravity desktop command you allow outside it. Off by default; while it is on, a run it cannot wrap is refused.
- `/setup compaction` recommends an auto-compact threshold (300-500K for a coordinator on a 1M model, 600-800K for one task) and, on Claude Code, can write it for one repository only. The threshold is when the conversation is shortened, not the model's window. Settings cannot tell a coordinator from a task session, so the saved value is for task sessions, and setup shows a line to open a coordinator with its own value: `CLAUDE_CODE_AUTO_COMPACT_WINDOW=500000 claude` (hooks cannot see `--autocompact`, so the reminder before compaction would stay silent). It can also remove per-model values that would override the one you save.
- On Claude Code, `/setup compaction` can save the threshold for one model only, as `/autocompact` does, instead of for every model.
- `/setup quota` reads each Claude Code config folder and each Codex home you list (`--codex-home 'work:/absolute/folder'` for a second Codex account), at most four installs per family; it can record a weekly floor for one install, such as `claude/work=15` or `codex/work=20`: routing then stops handing each install work below its own threshold (15% and 20%, respectively), instead of the default 10%; review routing still uses it before a same-family review, and it never counts as out for the same-family fallback.
- `/setup roles` assigns `ui-review`, `docs-review` and `plan` along with the other roles. Its Review posting step can repair Antigravity reviewer allow-rules. It also asks the Rework limit (2 to 4 review rounds) and whether a same-family security review may count when no other family can review.
- `/setup scan` refreshes which agents and models are present, and proposes the model ids of the plugin's tier table for a family with none confirmed (not checked against your account; the save question confirms them). Ask it to refresh models to replace a confirmed list the same way; `/setup instructions` drafts instruction files with approval per file (a project file leads with one existing starting check when there is a clear one, and omits it otherwise), and first lists lines in your existing files that would stop `afk` or `delegate` (for example a merge allowed only where you approved it), with a proposed replacement for each.
