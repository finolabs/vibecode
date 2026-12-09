# Compaction nudge: tell the agent before the host compacts

Status: accepted; rule recorded as the eighth scoped exception in `CLAUDE.md` (owner decision 2026-11-12, Codex clause 2026-11-15, per-model clause 2026-11-18, base clause 2026-11-28, assumed base under `auto` 2026-12-03, code for 0.3.6); code landed for 0.2.5, the Codex hook for 0.3.1 (`--host codex`) (`scripts/compact_nudge.py`, `tests/test_compact_nudge.py`; `precompact.py` reworded as the "During" row says).

## Why

A long session reaches the host's compaction threshold with no handover saved, so the summary is the only memory of the goal, the settled decisions and the work in flight. On 2026-11-12 a coordinator session reached 881k of 1M tokens before the user compacted by hand. Three facts make this a gap, not bad luck:

- `PreCompact` runs after compaction has started. Claude Code uses its stdout as summary instructions, not as model context, so the agent has no turn left to write a handover; Codex ignores plain PreCompact stdout.
- The context checks in `tidy` (about 60% to consider a boundary, `prepare` at the first band of the chosen threshold) and in `coding-router` are agent judgment: nothing starts them.
- A host setting can make the configured window inert (`autoCompactEnabled: false`, `DISABLE_AUTO_COMPACT`), and nothing tells the user.

## Three layers

| When | Mechanism | What it does |
| --- | --- | --- |
| Before (the two chosen bands of the base: the user's threshold, else an assumed 400,000 tokens or the context window) | the compaction nudge (this spec) | one fixed line tells the agent to run `tidy` now: save the handover, write back decisions and lessons, record the state of background runs and open pull requests, then offer compaction or a fresh session |
| During | `PreCompact` (`precompact.py`) | tells the summarizer what the summary must keep: goal and acceptance, settled decisions with dates, work in progress, open runs and pull requests, the next action, and whether a handover was saved |
| After | `SessionStart` with source `compact` | re-injects the saved handover (existing) |

## Design

- Hook: `UserPromptSubmit` in its own group of the Claude Code manifest, `python3 -I scripts/compact_nudge.py; exit 0`. Never in the metrics group.
- Used tokens: from the hook input's `transcript_path`, open the file only when it is a regular file, not a symlink, and its resolved path lies inside `<config dir>/projects/` (the default `~/.claude` or `CLAUDE_CONFIG_DIR`). Read at most the last 256 KiB, split on newlines, parse each complete line as JSON, and take the latest entry whose type is an assistant message with a `message.usage` object. Used tokens are `input_tokens + cache_creation_input_tokens + cache_read_input_tokens + output_tokens`, each a non-negative integer; anything else is skipped. From the same entry only the model id is also taken, as the per-model section below says; no other field is kept.
- Base, first match wins (the user-threshold part; section "Base" below gives the context-window fallback and `"auto"`): auto-compaction off (`DISABLE_AUTO_COMPACT` set to a true value, or `autoCompactEnabled` false in the most specific settings file that sets it) means print nothing; `CLAUDE_CODE_AUTO_COMPACT_WINDOW` when a valid integer; `autoCompactWindow` from local, project, then user settings (managed settings when readable win over all three), where a file's `modelSettings.<model>.autoCompactWindow` for the session's model wins over that file's top-level value (per-model section below); else, with no user threshold, the context window as section "Base" says (the host default is no longer needed), and print nothing when that is unknown. The assumed base (section "Assumed base under `auto`") comes first wherever its conditions hold, an unknown window included. `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`, when a valid percent, lowers the base to that share. Settings files are read with the plugin's bounded safe reader and only `autoCompactEnabled`, `autoCompactWindow` and the session model's `modelSettings.<model>.autoCompactWindow` are taken.
- Bands (owner decision, 08/12/2026, for 0.4.0): after the threshold question in `/setup compaction`, the user chooses two whole percentages between 50 and 99 inclusive, first below second. Setup previews the pair with the threshold and writes it to the canonical machine settings (`compaction_stop.nudge_bands`; `Nudge bands:` under `## Compaction stop` of the canonical host config before conversion) only after the save approval. Both hosts read the setting only from there and use 85% and 95% when it is missing, unreadable or invalid. The hook prints when the current band is higher than the stored band for this session. A band lower than the stored one resets the stored band to 0, and the current band then prints when it is the first band. A compaction can lower the band, and so can a change to a larger base, even while the used tokens rise (section "Assumed base under `auto`").
- Message, fixed text with a percent, the base's size and which base it is: "Context is at <n>% of the <size> <auto-compact threshold | assumed auto-compact threshold | context window>. Before the host compacts, run tidy now: save the handover, write back decisions and lessons, note background runs and open pull requests, then hand the user a ready /compact line that names the saved handover, or offer a fresh session." The size is the base in tokens rounded to thousands (`700K`) or, at a multiple of 100,000 from a million, millions (`1M`, `1.5M`); nothing about it is stored. Until 28/11/2026 the line said "of this session's compaction threshold", which an agent reported as "the session is 80% full". The skill was `session-hygiene` until its rename to `tidy` in 0.2.5.
- Mark: one integer, written atomically with mode 0600 in `<data root>/state/compaction-nudge/<sha256(session id)[:16]>`, at most 200 files, oldest removed first. The mark is written before printing; if it cannot be written, print nothing.
- Failure: any error, a missing or unsafe transcript, an unparsable count or an unresolved base prints nothing and exits 0. A missing or unsafe Claude Code settings file is skipped, and a rejected context snapshot only gives no window; the base then comes from what is left. `FNL_COMPACT_NUDGE=off` disables it.
- Not covered: Antigravity (keeps the opt-in compaction stop). Codex: section "Codex" below.

## Per-model threshold (Claude Code)

Owner decision 2026-11-18: follow Claude Code's own per-model threshold. `/autocompact <tokens>` saves `modelSettings.<model>.autoCompactWindow` in the user's `settings.json` (checked on 2.1.325 in a throwaway `CLAUDE_CONFIG_DIR`: after `/autocompact 500000` on Opus 5.5, `/context` showed 500k for Opus and the 700k top-level value for Sonnet), so a value set "for this session" applies to every later session on that model, and the nudge, reading only the top-level key, printed too late.

- Model id: hook input carries none on 2.1.325 (`SessionStart` and `UserPromptSubmit` keys were checked with a probe hook), so the nudge takes `message.model` from the same latest assistant entry that gives the usage counts, only when it fully matches `[a-z0-9][a-z0-9.\[\]-]{0,63}`; it is used only as an exact dictionary key of `modelSettings` (dots and brackets are literal key characters, never path syntax), in memory, and never stored, logged, printed or sent. No assistant entry yet, or no valid id, means no per-model lookup.
- Precedence, measured with `/context` on 2.1.325: as a threshold source `CLAUDE_CODE_AUTO_COMPACT_WINDOW` wins over every settings value (the off switches and the percent override still apply as Design says); otherwise the files are taken in the order managed, local, project, user, and the first file holding a value that applies wins; within one file the per-model value for the session's model wins over its top-level `autoCompactWindow`. (A local top-level 600000 beat a user per-model 500000; a local per-model 300000 for Sonnet applied to Sonnet only, and Opus then fell through to the user per-model 500000.)
- Setup: `compact_setup.py preview --model <id>` writes `modelSettings.<id>.autoCompactWindow` instead of the top-level key, after the same digest-bound approval; `--clear-model-overrides` stays. The preview still prints only the count of models that carry their own value, never a key: a key matching the pattern can still hold arbitrary text (`compaction-threshold.md`).
- `[1m]` keys: superseded by section "Base": the canonical key also matches the `[1m]` spelling, and the nudge tries both.

## Base (Claude Code)

Owner decision 2026-11-28: "if the window is 1M, run tidy only before 80% of 1M; if the user set up the agent's auto-compact, that threshold replaces 1M, and tidy runs at 80% of the threshold the user set" (translated). The base is the user's own auto-compact threshold for the session's model when one is set, else the model's context window. It replaces the rule of 2026-11-12, under which the base was always the compaction threshold and nothing was printed without a set window.

- Why: with `autoCompactWindow: 700000` at the top level and `/autocompact auto` for Opus 5.5, the nudge treated the per-model `"auto"` as absent, fell back to 700000 and fired at about 575K of a 1M window.
- `"auto"`: Claude Code 2.1.332's settings schema describes `modelSettings.<model>.autoCompactWindow` as "in tokens (at least 100000), or \"auto\" for the window tuned for the model. Within one settings file it replaces the top-level autoCompactWindow for the model", and `--autocompact <auto|tokens>` takes the same values. The nudge reads `"auto"`, per model or top level, as "no user threshold" in that file. It is still a value that applies, so it wins over less specific files as an integer would (a local per-model `"auto"` beats a user top-level 700000). `CLAUDE_CODE_AUTO_COMPACT_WINDOW` counts only as a valid integer, as before.
- Model key: the schema says the canonical model name as a key also matches its dated, `[1m]`, Bedrock and Vertex spellings. The nudge looks up the id as given, then without a `[1m]` suffix; the other spellings are not matched (unverified whether transcripts carry them).
- Context window: neither the `UserPromptSubmit` hook input nor the transcript carries it on 2.1.332 (the transcript's `message.model` and `requestedModel` were `claude-opus-5-5` in a 1M session, with no `[1m]`). Sources, first that resolves: the `window` of this session's own fresh context snapshot (`context_snapshot.read`, which the plugin's status line writes from Claude Code's `context_window.context_window_size`, or the context probe writes; at most one hour old, keyed by the hashed session id; no other field is used); else 1,000,000 for a model id ending in `[1m]`; else none, and the nudge prints nothing (section "Assumed base under `auto`" comes first below 400,000 used tokens). A snapshot that is missing, stale or rejected (malformed, unsafe or unreadable) does not resolve, so the next source counts; it is not a failed check that silences the hook. No table of model window sizes is kept: it would go stale and guess wrong.
- `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`: a valid percent lowers either base to that share, which the line then names as the auto-compact threshold.
- The host may compact before the first band of the window when `"auto"` tunes its window lower. The owner's rule of 28/11/2026 accepted that; section "Assumed base under `auto`" replaces that part.
- Codex keeps its rule (section "Codex"): its default base, 90% of the window, is where Codex itself compacts, so both chosen bands are measured against that base. The line names the base as Codex's auto-compact threshold with its size.

## Assumed base under `auto` (Claude Code)

Owner decision 2026-12-03, replacing for `auto` the part of the decision of 2026-11-28 that a 1M window is measured only against 1M.

- Why: from Claude Code 2.1.334, `auto` (also the default when nothing is set) is 400K on current models with a native 1M window, still rolling out, and compaction runs at about 367K. The nudge measured 80% of 1M, so it printed at 800K: after compaction, or never.
- Rule: with no user threshold and `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` not a valid percent, when the context window (section "Base") is unknown or above 400,000 and the used tokens are below 400,000, the base is an assumed 400,000. At the defaults the bands are then 340,000 and 380,000. The second can fall after host compaction near 367,000. The line names the base "assumed auto-compact threshold".
- Disproof: a session that holds 400,000 tokens or more was not compacted at 400K, so its base is the context window again. With an unknown window nothing more prints.
- Mark at the change of base (owner decision, 03/12/2026): the mark stays one integer, the last band, and does not say which base it came from. At the first prompt at 400,000 tokens or more the hook compares the window's band with that mark by the rule of "Design", with no compaction needed:

  | Mark from the assumed base | Window's band 0 | Window's first band | Window's second band |
  | --- | --- | --- | --- |
  | 0 or none | silent | prints | prints |
  | First | silent, mark reset | silent | prints |
  | Second | silent, mark reset | prints | silent |

  A 1M window is in the first column at 400,000, so its own lines come at 850,000 and 950,000 by default. The equal bands stay silent on purpose: the agent was already told to save the handover at that band, and nothing is stored to tell the bases apart.
- Cost: a session whose `auto` is still 1M gets at most two early lines for each time it grows from below the first band.
- Unchanged: the user's own threshold, auto-compaction off, a known window of 400,000 or less, and Codex. With the percent override the host does not lower `auto`, so the base stays that share of the window.
- A percent of `auto` (owner's idea, 03/12/2026; decided the same day: then keep the fixed bands, superseded by the setup decision of 08/12/2026). For the nudge, a percent of a size no hook can read gives no nudge, and both bands are already measured against the assumed `auto`; 100% would come after compaction, which runs at about 92% of 400,000. For the host, `autoCompactWindow` takes only tokens or `"auto"`: `"90%"` and `"90% of auto"` left `/context` at 1m on 2.1.333 and 2.1.334. `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` is no way to say it either: in 2.1.334's code a local session that sets it no longer gets the lowered `auto`, so 90 means about 882,000 (90% of 1M less the 20,000 reserve). `/context` does not show that point, so it is read from code, not observed.
- Not a table of models: one documented number, checked against the session itself. If the host changes it, the line comes early (a higher number) or late (a lower one) until the constant is updated.

Where the resolved size can be read (03/12/2026; CLI 2.1.333, desktop app's bundled 2.1.334):

| Source | Result |
| --- | --- |
| `UserPromptSubmit`, `SessionStart`, `PreCompact` input | no window or threshold field in the documented inputs |
| Status line input | `context_window.context_window_size` is the model's full window, not the auto-compact one |
| Settings files | the setting (`"auto"` or a number), never the resolved size |
| Environment | no resolved value is documented; a hook sees only what the user set |
| Transcript | the host's code writes trigger and token counts at a compaction, and no threshold was found; real transcripts were not scanned |
| `/context`, headless, in a throwaway config folder with no sign-in (2.1.334) | 1m under `auto` and with nothing set, 400k with 400000 saved, each with a 33k buffer, with and without `CLAUDE_CODE_ENTRYPOINT=claude-desktop` |
| Agent SDK `getContextUsage` | `autoCompactThreshold`, only for the process that hosts the session |

- Why the app showed 400K and headless `/context` 1m for the same install: the host decides the lower `auto` inside the process, behind a feature flag and conditions of the session. Which condition differed between those two sessions is not verified. A second process therefore cannot answer for this session, so the context probe is no source either.
- Buffer: the host reserves up to 20,000 tokens for the summary and 13,000 more, so it compacts about 33,000 below the window (read in 2.1.334's code; `/context` shows 33k, and the documentation gives about 367K for 400K and about 967K for 1M). A live compaction at that point was not observed. For a user threshold of 660,000 or less the default 95% band is therefore at or after compaction, and for 220,000 or less the default 85% band is too.

Sources: [model configuration](https://code.claude.com/docs/en/model-config), [hooks](https://code.claude.com/docs/en/hooks), [status line](https://code.claude.com/docs/en/statusline), [changelog](https://code.claude.com/docs/en/changelog) (2.1.334).

Tests with the code: a numeric threshold; `auto` with a known window of 1M and of 200K; `auto` with an unknown window; the crossing at 400,000 with a lower, an equal and a higher window band after it; the percent override; auto-compaction off.

## Codex

Owner decision 2026-11-15; the rule is the Codex clause of the eighth scoped exception in `CLAUDE.md`.

- Delivery: Codex 0.167's hook documentation lists `session_id`, `transcript_path`, `cwd`, `hook_event_name`, `model`, `turn_id` and `prompt` on stdin for `UserPromptSubmit`, and adds plain stdout of an exit-0 hook to the model's context as developer text. Exit 2 or `"decision": "block"` would block the prompt; the hook never uses either and always exits 0.
- Hook: `UserPromptSubmit` in its own group of `.codex-plugin/hooks.json`, `python3 -I scripts/compact_nudge.py --host codex; exit 0`. Never in the metrics group.
- Used tokens: open `transcript_path` only when it is a regular file, not a symlink, and its resolved path lies inside `<Codex home>/sessions/` (`CODEX_HOME`, else `~/.codex`). Read at most the last 256 KiB, parse each complete line as JSON, and take the latest entry whose `payload.type` is `token_count` with a non-null `payload.info`. Used tokens are `info.last_token_usage.total_tokens`, the window is `info.model_context_window`, each a positive integer within the existing bounds; nothing else is kept.
- Threshold: the top-level integer `model_auto_compact_token_limit` of `<Codex home>/config.toml`, read with the bounded safe reader and parsed with `tomllib`, the only key taken; a value above 90% of the window, or none, gives 90% of the window, which is how Codex resolves it (`ModelInfo::auto_compact_token_limit` in `codex-rs/protocol/src/openai_models.rs` on openai/codex main, read 2026-11-15: the smaller of the configured limit and 9/10 of the resolved context window; unverified on each installed version, and the transcript's `model_context_window` may differ from the resolved window). A value under a `[profiles.*]` table is not read. A file that cannot be parsed gives nothing (print nothing).
- Bands, message, mark (same folder, keyed by a hash of the Codex session id), failure and `FNL_COMPACT_NUDGE=off`: as for Claude Code.
- Unverified: live delivery in the Codex CLI and app; the `token_count` shape on later Codex versions (a changed shape prints nothing); whether a profile or project config changes the effective limit.

## Tests to write with the code

- Synthetic transcripts: latest assistant usage just below and at each default and custom band, and after a drop; a symlinked transcript; a path outside `projects`; a 10 MB file read only at its tail; a line carrying text content beside usage, asserting no content reaches output or the mark.
- Threshold resolution with synthetic settings files and synthetic environments (names and integers only): each precedence step, auto-compaction off, override percent, invalid values.
- Mark: written before print, unwritable mark prints nothing, reset on drop, eviction.
- Manifest: the hook sits in its own group and the script always exits 0.

## Unverified

- Live delivery of `UserPromptSubmit` stdout into the model context in the desktop app and the CLI.
- The transcript's `usage` field names on future Claude Code versions; a changed shape prints nothing rather than a wrong number.
- The host's tuned window under `"auto"` or no setting in a given session; the nudge assumes 400,000 (section "Assumed base under `auto`").
- Whether `CLAUDE_CODE_AUTO_COMPACT_WINDOW=auto` is accepted by the host; the nudge ignores it and falls through to the settings files.
