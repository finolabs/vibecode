# Session title hook

Status: implemented; Claude Code applies an agent-requested title once on the next prompt in the same session. Live desktop delivery with this build is unverified.

## Problem and decision

Agents rename their sessions as work changes. In a Claude Code desktop Code Mode session that has been in auto mode, the title tool can refuse a rename and tell the agent to ask the user to do it by hand. A temporary hook renamed such a session on 27/12/2026. The owner approved going around the app's refusal through the documented `sessionTitle` output on 28/12/2026. The agent's request can replace a title the user set.

Only after that refusal, the agent can run `python3 -I <plugin root>/skills/tidy/scripts/session_title.py set --session <own session id> --title <title>`. It uses its own Claude Code session ID and chooses a single line of 1 to 80 printable characters. Emoji joiners are allowed within emoji. If the hook is off or the agent cannot queue or apply the request, give the user `/rename <title>`. See the [scoped exception](../rules/exceptions.md#session-title-hook).

## Delivery and storage

One synchronous `UserPromptSubmit` group uses the [fixed launcher](hook-launch-boundary.md#claude-code), with a three-second host timeout and continuation on failure. It is on by default. `FNL_SESSION_TITLE=off` disables the script and hook. Delegated workers cannot queue or deliver a title. Codex and Antigravity have no handler.

The request script replaces one file under `<data root>/state/session-titles/` atomically. The private directory is mode 0700, the file is mode 0600 and its name is a SHA-256 digest of the validated session ID. The file holds the request time and title. The hook bounds the event JSON to less than 64 KiB, uses only its session ID, and opens only that session's request. It does not inspect the prompt or open the transcript. The hook uses an internal two-second deadline.

On the next accepted hook input for the same session, it checks the file and title again, deletes the request before emitting `hookSpecificOutput.sessionTitle`, and exits 0. A request older than one day or an unsafe or malformed entry is deleted on that session's next eligible prompt where removal is safe. An abandoned session's pending file can be deleted from the title folder. The request timestamp preserves the age limit across a data-root copy. The request script and hook serialize replacement and removal using a lock on the directory descriptor. Errors yield no output or denial, and the hook makes no network call and starts no program.

Claude Code documents this output under [UserPromptSubmit decision control](https://code.claude.com/docs/en/hooks#userpromptsubmit-decision-control). The local tests exercise the request and hook entry points with synthetic account state. They verify one-time delivery, session isolation, replacement of a supplied current title, privacy and fail-open behavior. This build has not been run live in the Claude Code desktop app.
