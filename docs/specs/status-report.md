# Status report in chat, dashboard removed

Status: implemented; for 0.4.0 (owner decision, 12/12/2026); replaces the local dashboard page.

## Why

The dashboard counts skill use, load cost and delegated runs. It does not answer what a user asks: how far is the project, and what is each piece waiting on. Its page, builder and hook refreshes are also about 200 KB of the plugin. `/status` becomes a progress report shown in the conversation, and the agent runs it when the user asks about progress.

## Settled decisions

1. **The report replaces the page** (owner, 12/12/2026). The dashboard page, its builder and every refresh from a hook are removed in 0.4.0, with no alias and no off switch.
2. **The agent may start it** (owner, 12/12/2026). `status` loses `disable-model-invocation`, and its description names questions about progress. `/status purge` still runs only when the user asks for it and confirms.
3. **Shown in chat, no file.** Where the host offers an inline widget tool the report is one widget. Elsewhere it is a Markdown table with the same numbers. Nothing is published or written to disk.
4. **Recorded usage events stay.** Consent, what hooks record, retention, purge and `docs/metrics/` do not change. Only the dashboard's reading of them goes.

## A. Report

`skills/status/scripts/status_report.py` reads, for the repository it runs in, the task lists `project_progress.collect` already reads and this repository's open dispatches in the ledger. It prints one bounded JSON document, or a Markdown table with `--table`:

- the date and the source read (`speckit`, `work-record`, `documents` or `none` with its reason);
- one row per feature: name, tasks done, tasks total (null when not split into tasks), state (`done`, `doing`, `todo`, `no-tasks`);
- open dispatches: id, label, agent, age against budget;
- totals, and the count of rows left out by the size limit.

A feature's name is its spec folder or record file name, control characters removed and cut to 60 characters. Done features come last and can be folded. The script needs no metrics consent, because it runs only on request, reads only this repository and the local ledger, writes nothing and sends nothing. `FNL_PROGRESS=off` and the saved project progress switch still stop the task reading. Any unreadable source is named, never guessed as zero.

The agent adds what the script cannot know: open pull requests (`gh pr list`, when `gh` works) and one line per unfinished row saying what it waits on, taken from evidence it read. It groups rows by the next release when the repository records one, else by doing, not started and done. The widget template is in `skills/status/references/report.md`. Its layout is the owner's (owner decision, 12/12/2026): four questions on top (how far, what is running, what the user must do, what is broken), then the boards Running, To do and Done, then plain lists for later work. The template counts the four numbers from the cards. A card has at most one bar, and its tooltip says what the bar counts, because a bar is not a share of effort. Enforcer: the script for the numbers; agent judgment for grouping and the waiting line, advisory.

## B. Removal

- Deleted: `refresh.py`, `assets/dashboard.html`, `assets/dashboard.js`, `references/dashboard.md`, their tests and `tests/page_runner.js`.
- `consent`, `purge` and `antigravity-hook` move unchanged from `refresh.py` to `skills/status/scripts/usage.py`. Purge still deletes `data.js`, `dashboard.html`, `dashboard.js` and `projects.json` left by older versions.
- `metrics_hook.py` records events as before and starts no rebuild.
- Code only the page used goes: repository naming for the page, the dashboard notice, and the process snapshot's dashboard reader. The load guard keeps its own reader. A setting another feature still reads stays.
- The settings schema keeps accepting keys that older versions wrote, so a converted install stays valid. A key nothing reads is listed as retired and setup no longer asks for it.

## C. Documents

`CLAUDE.md` (the process snapshot and folder name exceptions are marked removed), `PRIVACY.md`, `README.md`, `SECURITY.md`, `CONTRIBUTING.md`, `docs/how-it-compares.md`, the help pages, the setup references, `upgrades.json` (the old page files may be deleted or purged), `CHANGELOG.md` and the spec index. Older dashboard specs get a status line that says the page was removed in 0.4.0; their text stays as a record. Diagrams are listed in the release drift review, not edited here.

## Acceptance

1. `status_report.py` gives the right done and total counts for a Spec Kit fixture and a work-record fixture, names a missing source, and writes nothing.
2. No shipped file refers to `refresh.py` or tells a user to open a dashboard, except changelog, upgrade notes, purge and dated specs.
3. `usage.py consent`, `purge` and `antigravity-hook` pass the tests `refresh.py` had for them.
4. The metrics hook records the same events with no child process for a rebuild.
5. A settings file written before this change still validates.
6. The session-start load budget test passes with the new description.
