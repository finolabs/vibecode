# Local receipt matching

Read for a merge check with local receipts on.

While any hosted check is queued or running it never consults the receipt and says so. It consults the receipt only when the checkout's effective `origin` names the repository given with `--repo`: `git remote get-url --all origin` and its `--push` form (which apply `insteadOf`, includes and worktree config) must each return exactly one github.com https or ssh URL, both for the same owner and name as `--repo`, compared case-insensitively. When they agree on another github.com repository, the mode belongs to that repository and does not apply to `--repo`: hosted checks decide. Otherwise, or when git fails, it reports `local receipt: checkout is not <owner/name>` and blocks.
It accepts the receipt only when the repository code, the pull request head and the current list digest all match, and then reports `checks: local receipt (<head>)`. In every other case it blocks.
