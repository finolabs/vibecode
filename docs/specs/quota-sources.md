# Codex quota from its own session files

Status: implemented; for 0.4.4, with local fixtures; rule text approved by the owner on 26/12/2026. Replaces the draft of pull request 602.

## Why

Before each delegation the coordinator needs a quota reading, and a reading starts `codex app-server`. Codex already writes the same numbers into its session files after every answer. Checked on 26/12/2026: the newest files of two Codex installs hold `rate_limits` with `limit_id`, `primary` and `secondary`, each with `used_percent`, `window_minutes` and `resets_at`; `secondary` can be null.

Dropped from the first draft: the Claude Code status line as a source (it needs a change to the user's status line, and nothing proves that it runs in the desktop app or in `claude -p`), a shorter time between readings, and the check for variable names.

## Rules

1. `quota_probe.py read` and `status`, and the readings that routing and dispatch start, look at the session files of a Codex install before they run the program.
2. They use only `<codex home>/sessions` of the homes the quota settings record and of the default one; the date folders of today and yesterday, by local time and UTC; at most the 3 newest `rollout-*.jsonl` files changed in the last 5 hours. Each file is regular, not a symlink, owned by the user, has one link, and sits in folders that the user owns and nobody else can write. It is opened no-follow and at most its last 256 KiB are read.
3. From the newest `token_count` line with a `rate_limits` object they keep `limit_id`, the three numbers of `primary` and `secondary`, and the line's `timestamp`. Group names and windows are those of today's Codex parser. Any other field is ignored. Any failed check gives no reading, never a partial one.
4. The reading is dated by the line's `timestamp`. It serves routing and dispatch while it is fresh by today's rules. A newer probe reading wins.
5. When it differs from the last probe reading by more than 10 minutes on the reset of one group whose reset has not passed, the program runs.
6. It never counts as evidence for the same-family security fallback, because a delegated run can write its own session folder.
7. `FNL_QUOTA_FEED=off` stops it. It is on with the quota probe. `quota.json` records the source `session`.
8. After a failed reading, `status` prints the last value as unknown with its time.

## Rule text for `CLAUDE.md`

In the quota probe exception, after the "Hook" item, add:

> - Codex session files (owner decision, 26/12/2026; design in `docs/specs/quota-sources.md`): while the probe is on and `FNL_QUOTA_FEED` is not `off`, a reading of a Codex install may come from that install's own session files instead of the program. It opens only the `sessions` date folders of today and yesterday under the recorded Codex homes and the default one, at most the 3 newest `rollout-*.jsonl` files changed in the last 5 hours, each a regular file owned by the user with one link, not a symlink, in folders only the user can write, and at most the last 256 KiB. It keeps only the limit id, used percent, window length and reset time in the latest `token_count` line's `rate_limits`, and that line's time, never any other content. A failed check gives no reading. It serves routing and dispatch only and is never evidence for the same-family security fallback. It starts no process and sends nothing.

In "Same-family security fallback", "has a successful reading measured within the last 15 minutes" becomes "has a successful reading of the program, never of session files, measured within the last 15 minutes".

The "Quota probe" section of `PRIVACY.md`, the help pages and `check.md` say the same in user words.

## Acceptance criteria

1. With a fresh session line, `read` for a Codex install starts no process and gives the same groups as the program's parser for the same numbers.
2. A symlink, a second link, a foreign owner, a folder others can write, a malformed line, a future time and an oversized line each give no reading, and the program runs as today.
3. A reset that differs by more than 10 minutes starts the program.
4. `merge_check.py` refuses a session reading as fallback evidence.
5. The off switch restores today's behavior. Nothing but the listed fields is stored.

## Implementation notes

- `scripts/quota_probe.py` holds the reader (`session_reading`) and `use_sessions`, which `read` and the `status` command call. `status_lines`, which hooks, Check and Scan use, reads only the cache and opens no session file.
- A `session` entry in `quota.json` keeps the last reading of the program under `probe`. Rule 5 compares with it, the fallback evidence uses only it, and `FNL_QUOTA_FEED=off` goes back to it.
- A group of the last program reading that is still live and has no counterpart in the session line also starts the program.
- A session line whose `limit_id` is not `codex` gives no reading, because another limit's numbers never stand for the plan's. A session file that others can write is refused, as its folders are.
- A last line without its newline is still being written and is passed over, as is a `token_count` line whose `rate_limits` is null.
- An install with an open dispatch in the ledger gives no session reading, because that run can write the install's session folder. An unreadable ledger counts as an open dispatch; a missing one, a finished dispatch and a stale one by the ledger's rule do not. A ledger is also unreadable when it holds an event that `ledger.py` and the away hooks do not write, or a start whose `id`, `agent` or `install` has a wrong type or whose budget is too large to compute with. An unknown install name is fine.
- The ledger is read right before an install's session files and again after them, and an open dispatch or an unreadable ledger at either moment drops the reading. So does a difference between the two in the ids of all dispatches of that install, finished and stale ones included. `ledger.py start` records a dispatch before its run launches and the ledger only grows, so a run that started in between shows even when it has already finished. No lock is shared with the ledger.
- For fallback evidence on Codex, run the reading with `FNL_QUOTA_FEED=off`, so that the program answers.
