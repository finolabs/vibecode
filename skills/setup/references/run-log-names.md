# Run log names

Run log names (`docs/specs/run-names.md` part D): run `python3 -I <this skill folder>/scripts/run_log_names.py check`. When it lists a form, run `run_log_names.py migrate` and show its preview (its first line is the file's digest), then ask: "Change only the stdout redirect of these saved helper commands, so each run logs under its ledger log stem?"
Yes: Run `run_log_names.py migrate --apply --expect <that digest>`; it refuses a file that changed after the preview. It changes only the redirect, keeps the previous file as `host.md.bak-run-log-names` in the data root, and writes `- Run log names: migrated (YYYY-MM-DD)` under `## Dispatch marker` once no listed form remains. From then on the run-name gate also checks the log name of new runs.
No: Leave the file unchanged; the gate checks the description alone. Ask later.
Undo: Restore the backup, or delete the readiness line.
Choices: "Yes, change the redirects" / "No, leave the file unchanged".
A form it lists under `edit by hand` is never rewritten: show its section and line so the user can edit it.

Asking and showing the preview are advisory (agent judgment); the script changes only the redirects it previewed.
