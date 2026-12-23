## Where files go

Shared files (documentation and design notes with lasting value) go in the project's documentation folders and are committed. Local files go in `.finolabs/`, kept out of git through `.git/info/exclude` (the shared `.gitignore` changes only with the user's approval); never in temporary directories or session scratchpads. A repository that still has the older `.orchestration/` folder and no `.finolabs/` keeps using it; nothing is moved for the user. The full rule: [references/dispatch.md](dispatch.md) "Where files go".

- **Briefs, notes and captured state**: `.finolabs/briefs/` at the main checkout's root (`git rev-parse --path-format=absolute --git-common-dir`, then its parent).
- **Run logs and outputs**: the task checkout writes to its private `.finolabs/logs/` folder. A coordinator can run `ledger.py finish --log-path` or `log_scan.py scan`, `show` and `redact` from another worktree. Each command accepts a log directly inside the current checkout's, the named `--checkout` checkout's or the main checkout's private `.finolabs/logs/` folder. Host-config paths do not widen the log guard.
