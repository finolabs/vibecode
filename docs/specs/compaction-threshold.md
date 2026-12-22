# Checked compaction threshold setup

Status: implemented; checked setup writer (release 0.1.10, package 1, pull request 97); running-session effect and Codex default remain unverified.

Decision: 2026-11-06. Setup writes the chosen threshold after explicit approval.
Scope: one stdlib-only script, `skills/setup/scripts/compact_setup.py`;
no network, subprocess, hook invocation, environment writes or other settings.
## Verified host facts

Evidence supplied with the task, verified 2026-11-05 against Claude Code
settings documentation (code.claude.com) and installed binary, Codex configuration
reference and 0.166 binary, and Antigravity changelog and installed binary:
- Claude: `autoCompactWindow`, integer 100000–1000000 tokens, capped by the
  model window, in a config folder's `settings.json`; default account `.claude`.
  `/autocompact`, `--autocompact` and `CLAUDE_CODE_AUTO_COMPACT_WINDOW` override
  it; the variable wins over all. `/autocompact` (since 2.1.288) saves a per-model
  value `modelSettings.<model>.autoCompactWindow` that overrides the top-level
  `autoCompactWindow` in the same file, so a writer that edits only the top-level
  key can be silently overridden. Native 1M models compact late by default.
- Codex: top-level `model_auto_compact_token_limit` in `config.toml`, under
  absolute `CODEX_HOME`, otherwise account `.codex`, alongside keys
  `model_auto_compact_token_limit_scope` and
  `model_post_turn_compact_threshold_percent`; the range 1000 to 10000000 is the
  writer's own bound, not a host range.
- Antigravity: the writer refuses with the current message “no documented setting; /compact only”. Vendor docs and release notes through 1.5.3 (installed at research time, 07/11/2026) document automatic compaction but no threshold or off switch. `/compact` was not found and may not exist; use `/new` or `/fork`, with `/context` for usage. The writer's message is a code gap, unchanged by this docs-only package. Sources: [context commands](https://antigravity.google/docs/cli/commands/context/), [hooks](https://antigravity.google/docs/hooks).
These sources were named in the supplied evidence, not fetched for this change.
Codex 0.179.0 source confirms a default of 90% of the context window. The effect on a running session remains unverified.
## Consent and preview

Agent judgment (advisory): only a user request reaching `setup` invokes the
writer. Ask neutral Yes/No with no default via the native question tool when
available; after yes, ask a free-text token value and state the host's range.
Explain that a lower threshold compacts earlier. Since the owner decision of 17/11/2026, setup shows the advisory recommendation of [compaction-details.md](../../skills/setup/references/compaction-details.md) "Recommended threshold" before the question, never prefilled; the user picks the number. Claude Code also offers the project-local scope (`--project`).
Run `preview --host claude|codex --tokens N`, or `--off` for a requested removal.
Claude accepts up to four absolute `--folder` arguments instead of its default.
Config folders must already exist. The script refuses symlink components,
wrong owners, group/world-writable paths and folders inside git work trees.
Preview displays only paths, existence, the selected key's old/new value or
removal, and reserved backup names, never unrelated contents.
Warn by name only when `CLAUDE_CODE_AUTO_COMPACT_WINDOW`,
`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` or `DISABLE_AUTO_COMPACT` is set.
Say the new value applies to sessions started afterwards.
Resolve storage through the existing identical `data_root.py`; save only
`<data root>/state/compact/preview.json`, mode 0600, with creation time,
target content hashes, paths, modes, backup names and canonical SHA-256 digest.
Display `Digest:`. Host files are unchanged; missing private state folders may
be created. Ask a separate neutral Yes/No for this exact plan, even in quick mode.

## Apply and enforcement

Only after yes: `apply --digest <full 64-hex digest> --yes`.
The script enforces stored-plan-only application, digest integrity, 60-minute
expiry, safe paths and unchanged content/mode; it preflights every target.
Existing files get mode-preserved `.bak-YYYYMMDD` backups; preview chooses `-N`
when occupied. A collision after preview refuses; preview again, never overwrite.
Write with a same-folder temporary file, fsync and atomic replace. No unrelated
file is written; success removes the preview. I/O failure across several targets
can leave earlier targets applied; report the refusal and inspect before retrying.
Claude requires a JSON object; set/remove only `autoCompactWindow` (and, with
`--clear-model-overrides`, the same key inside each `modelSettings` entry), preserve
other keys and ordering, use 2-space indent and a trailing newline.
Codex replaces/removes the integer top-level key line, or inserts before the
first table (at end if none), preserving other bytes; validate with `tomllib`,
or report the skipped parse check when unavailable, refusing ambiguous key forms. Missing-key removal says
“No difference.” `--off` removes this override, not auto-compaction itself.
Refusals exit nonzero with one content-free line. The host enforces the threshold;
asking remains advisory. Tests cover previews, writes, backups, removals,
byte/order preservation, environment warnings and refusal boundaries.

## Session kind (owner decisions, 17/11/2026)

Input from a coordinator session at the owner's request, settled with the owner on 17/11/2026.

- Settings cannot tell a coordinator from a task session: both run in the same checkout and read the same files. The saved value serves task sessions (the owner runs 700000 at user scope); a coordinator gets its own value at launch (the owner uses 500000).
- Use `CLAUDE_CODE_AUTO_COMPACT_WINDOW=<tokens> claude` for a coordinator CLI session. The desktop app's new sessions use the saved settings. Setup shows the line and never writes the variable or a shell profile. As of 0.4.2, no compaction nudge reads the Claude Code settings or environment.
- A per-model `modelSettings.<model>.autoCompactWindow` overrides the top-level value, so a save could do nothing for that model. The preview prints how many entries carry one (never a model name or value: a non-integer value may hold any text) and `--clear-model-overrides` removes the key from each entry in the same digest-bound write; the flag is part of the stored plan and digest. Codex refuses the flag.
- Setup and help say the threshold is the point where the host compacts, not the model's context window.
