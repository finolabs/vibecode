## Where files go

Commit shared documentation and lasting design notes in the project's documentation folders. Keep local files in `.finolabs/`, excluded via `.git/info/exclude` (shared `.gitignore` changes need user approval), never in temporary directories or session scratchpads. A repository with `.orchestration/` and no `.finolabs/` keeps using it; move nothing for the user. Full rule: [dispatch.md](dispatch.md) "Where files go".

- **Briefs, notes and captured state**: `.finolabs/briefs/` at the main checkout root (`git rev-parse --path-format=absolute --git-common-dir`, then its parent).
- **Generated and rendered files**: write to a git-ignored folder such as `.finolabs/`; an untracked checkout file refuses the receipt (script-enforced).
- **Run logs and outputs**: the wrapper opens `<id>-<slug>.json` (or `.log` for Codex) and `<id>-<slug>.err` with mode 0600 in the main checkout's private `.finolabs/logs/` named by `ledger.py start --details`; it refuses existing files. From another worktree, a coordinator can run `ledger.py finish --log-path` or `log_scan.py scan`, `show` and `redact`. Each command accepts a log directly inside the private `.finolabs/logs/` of the current, named `--checkout` or main checkout. Host-config paths do not widen the log guard. For an outside path, `log_scan.py` reports `refused: the log is outside this repository's run-log folders`.
