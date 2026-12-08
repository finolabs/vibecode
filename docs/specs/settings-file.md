# Machine settings file: machine-read configuration out of `host.md`

Status: draft; spec only (no code); owner decision 08/12/2026; proposed for 0.4.0.

This spec moves every setting that a script parses from the canonical host config `host.md` (under the plugin's data root) into one structured JSON file with a schema and a version, `machine-settings.json`. `host.md` stays prose for the host agent only. It is Pillar E of [release 0.4.0](release-0.4.0.md). It follows the migration pattern of [decision-matrix.md](decision-matrix.md) parts E7 (source states and refusal), I (setup conversation), J (migration and parity) and L (plan of pull requests), and it moves keys only: no new setting, no new field, no new behaviour.

## 1. Why

`host.md` mixes two audiences. The host agent reads its prose (machine rules, command forms, effort preference, briefs folder). About thirty scripts parse its `## ...` sections with their own line grammars:

1. **One grammar per reader.** Each area has its own line form (`- Key: value`, `Key: value`, bare bodies, five-column tables, dated values such as `yes (YYYY-MM-DD)`), parsed by its own function. Section splitting and code-fence handling are reimplemented in about twelve functions, and two readers (`heavy_gate_hook.gate_on`, `host_limits.heavy_limits`) do not skip fenced blocks at all.
2. **Fragile writes.** Setup scripts rewrite a section inside a Markdown file the user also edits by hand. Each writer has to preserve foreign lines, comments and fences, and a malformed neighbour can make a write refuse.
3. **Silent failure modes.** A typo in a line (a missing date, a duplicate key, an extra space) turns a consent off, or a limit back to its default, with no class word that doctor can show. A schema-checked file can name the fault.
4. **No version.** Nothing tells a reader that a section was written by a newer plugin.

A JSON file with a schema and a version gives each area one typed reader, one writer path and one refusal vocabulary, while the hooks keep their fail-closed answers.

## 2. Settled owner decisions

- **E1 (08/12/2026).** Machine-read configuration moves out of `host.md` into a structured JSON file with a schema and a version. `host.md` stays prose instructions for the host agent only.
- **E2 (08/12/2026).** It ships in release 0.4.0 as Pillar E.
- **E3 (08/12/2026).** The migration follows `decision-matrix.md`: a legacy reader from today's `host.md` sections; `setup` converts after a preview and the user's yes; conversion never edits `host.md` until a later retire step; a parity proof that every reader returns the same answer from the converted file as from `host.md`.
- **E4 (08/12/2026).** `decision-matrix.json` (Pillar A) stays its own file. The new file holds everything else that scripts parse. `## Assignment matrix` moves to `decision-matrix.json` under Pillar A, so this spec excludes it.

Defaults this spec settles without an owner question (each can be revisited in review):

- **S1 File name.** `<data root>/machine-settings.json`, beside `host.md` and `decision-matrix.json`. Not `settings.json`, which already names a repository's project settings file (`.finolabs/vibecode/settings.json`) and Claude Code's own settings.
- **S2 Values, not text.** Each key holds the value today's reader produces after parsing (a boolean, an integer, a list), never the Markdown line. Where today's reader keeps free text (a reach cell, an allowed-models cell), the key keeps that text. Where today's reader checks a value against other state or per view (a quota executable's digest and absolute path, a Codex default home, a weekly floor against the recorded installs), the file keeps the value and the getter applies today's check at read time, so `check` never refuses a value one of today's views accepts. The schema accepts every value today's readers accept (part 4.2); the parity baseline is commit `e5cec10ec54d2daccfdc0655384c5fe80c1fb515`.
- **S3 Absence means absence.** An area object that is absent means the section is absent; a key that is absent means the line is absent. The typed getter then answers exactly as today's reader answers for a missing section or line. This keeps every default and every fail-closed answer in one place: the getter.
- **S4 No new override.** `ORCHESTRATION_HOST_CONFIG` keeps naming a Markdown file and keeps its present meaning (non-consent settings only, read by `mode.py` and `checkup.py` through the legacy reader). No variable redirects the JSON file. Each `FNL_*=off` switch keeps its precedence over the file.
- **S5 Conversion is one way per area.** Once an area has been converted, `host.md` is never again its authority: a missing, invalid or unsupported settings file leaves that area's opt-in and consent keys off, never the old section's value (part 5). Only an explicit `rollback` after its own preview and yes returns an area to `host.md` (part 8.2). The record of which areas were converted lives in the data root's private state (part 4.3), so it survives the loss of the settings file.

## 3. Inventory

Every section of the canonical `host.md` that a script parses today, with its reader, writer, fail-closed behaviour and its place in the new file. Paths are repository paths; a script with byte-identical copies is named by its `scripts/` copy or by its one owning skill. "Agent edit" means no script writes the section: the user or the agent edits it by hand.

| Key or keys | Today's section | Reader(s) | Writer | Fail-closed behaviour today | New JSON path |
| --- | --- | --- | --- | --- | --- |
| Delegation mode (`manual`, `suggest`, `auto`) | `## Delegation mode` (bare body) | `scripts/mode.py` `effective`; `auto_gate_hook.py` and `session_start.py` `delegation_word` through it | `scripts/mode.py` `main` (`set`) | Missing or invalid: `suggest`; `FNL_DELEGATION_MODE` wins | `delegation.mode` |
| Routing (`on`, `off`) | `## Routing` (bare body) | `mode.py` `effective`; `session_start.py` `main` through it | `mode.py` `main` | Missing or invalid: `on`; `FNL_ROUTING` wins | `delegation.routing` |
| Auto gate (`on`, `off`) | `## Auto gate` (bare body) | `mode.py` `effective`; `auto_gate_hook.py` | `mode.py` `main` | Missing or invalid: `off`; `FNL_AUTO_GATE=off` wins; hook allows on any error | `delegation.auto_gate` |
| Coordinator line and the five-column agents table | `## Agents on this machine` | `scripts/review_config.py` `machine_families` (and `present_families`, `review_families`, consumed by `scripts/review_route.py` `route`); `scripts/run_choice.py` `coordinator`; `scripts/session_start.py` `present_families`; `skills/setup/scripts/matrix_setup.py` `inventory_rows` | `skills/setup/scripts/agent_scan.py` `main` | Missing: no family present, no coordinator; a duplicate family row, a row with a `present` cell other than `yes`, `no` or `unverified`, or a row of other than five cells: empty sets (`machine_families`); a duplicate family row is marked `unverified` and an unknown `present` cell reads `unverified` (`inventory_rows`, which raises `ValueError` only on a duplicate section) | `agents.coordinator`, `agents.inventory.<family>` |
| Reach per coordinator and delegate | `## Coordinators and reach` (table) | `run_choice.py` `unreachable` (also through `run_choice.runs` in `review_route.py` `route`) | none (agent edit; `/setup scan` prefills a suggestion) | Missing, malformed, no `Coordinator` header or unknown coordinator: excludes nothing; a cell whose text starts with the word `no` (any letter case) excludes that delegate | `reach.<coordinator>.<delegate>` |
| Approved environment names per family | `## Delegate environment` | `scripts/delegate_env.py` `parse_section` | agent edit (sensitive names only after a setup yes) | Missing: no names; a malformed line, a duplicate or reserved name, `none` beside a name, or a sensitive name without `; approved: yes`: `ValueError` (refused run); a legacy `FNL_STATE_DIR` row is skipped | `delegate_environment.<family>` |
| Posting state per family | `## Review posting` | `review_config.py` `read_posting`, consumed by `session_start.py` `roles_words` and `review_route.py` `route` | agent edit | Any malformed line or future date: empty result | `review_posting.<family>` |
| Rework limit (2..4), Fix-now cap (0 or more, no upper bound) | `## Reviews` | `scripts/review_limits.py`; the rework limit is consumed by `review_route.py` (round cap) | agent edit (`/setup delegation` asks the limit) | Missing, out of bounds, duplicate, or more digits than `int()` converts: 2 and 5 | `reviews.rework_limit`, `reviews.fix_now_cap` |
| Same-family security fallback | `## Reviews` | `review_config.py` `security_fallback`; `skills/review-gate/scripts/merge_check.py` | `/setup roles` (agent edit under its preview) | `no`, malformed, duplicate or future date: off | `reviews.same_family_security_fallback` |
| Auto-merge (user scope) | `## Reviews` | `review_config.py` `auto_merge`; `skills/review-gate/scripts/auto_merge.py` `effective`; `merge_check.py` | `/setup auto-merge` (agent edit under its preview) | `off`, malformed, duplicate or future date: off; an approved project value overrides | `reviews.auto_merge` |
| Quota probe, Date, Agents, Executable, Resolved, Resolved digest, Interpreter, Claude config, Codex home, Weekly floor | `## Quota probe` | `scripts/quota_probe.py` `section`, `canonical_config`, `config`, `weekly_floors`; `quota_limit_hook.py` through `config`; `session_start.py` through `quota_state` | `skills/setup/scripts/quota_setup.py` `apply` | Any invalid key, count, path or weekly floor: probe off (no reading, no marker) | `quota_probe` |
| (two views of the same section) | `## Quota probe` | `quota_probe.py` `canonical_config(inventory=True)`: every listed agent with its installs, also one whose executable is not confirmed, used by `live_evidence` (the same-family fallback evidence) and routing; `canonical_config()` and `config()`: only agents with a confirmed executable (a `Resolved` line whose `Resolved digest` matches), the only view that authorizes a run | as above | `strict=True` raises `ValueError` where the default view reads as none | `quota_probe` (one area; both views are getters over it) |
| Load limit, Memory minimum GB, Memory window seconds, Swap-out limit MB per second, Wait cap minutes, Max job minutes | `## Heavy jobs` | `skills/checks/scripts/host_limits.py` `heavy_limits`; `skills/checks/scripts/heavy_run.py` `limits` | agent edit | A missing or out-of-bounds value takes its default | `heavy_jobs.limits` |
| Heavy-job gate, Heavy command | `## Heavy jobs` | `scripts/heavy_gate_hook.py` `gate_on` | `skills/setup/scripts/heavy_gate_setup.py` `apply` | Any error, unreadable pattern or missing config: gate allows | `heavy_jobs.gate` |
| Load guard, Load guard limit, Load guard minutes | `## Heavy jobs` | `scripts/load_guard_config.py` `reading`, `configuration` | `skills/setup/scripts/load_guard_setup.py` `main` | Off unless exactly `- Load guard: on`; invalid number or duplicate: off | `heavy_jobs.load_guard` |
| Shared sandbox, srt, Network, Extra writable, Extra read-denied, Antigravity desktop | `## Sandbox` | `scripts/sandbox_policy.py` `reading`, `configuration`, `prepare` | `skills/setup/scripts/sandbox_setup.py` `apply` | Malformed section, refused host or path: off (`reading` returns none); while on, a covered run never starts without `srt` | `sandbox` |
| Hosts, Lease hours (1..24), Quota floor percent (0..100), Third-party instructions, Default branch, Excerpts leave the machine | `## afk` | `skills/delegate/scripts/afk.py` `read_settings`, `settings` (a digest of the parsed settings binds the lease); `afk_stop_hook.py` through `lease_over`; `scripts/project_progress.py` `user_away` reads `Third-party instructions` and `Default branch` on its own for the setup preview only (an unknown value reads `not set`) | `skills/setup/scripts/afk_setup.py` `apply` | Missing section: no lease can start; invalid line: `ValueError`, every `check` denies | `afk` |
| Snapshot | `## Agent snapshot` | `scripts/agent_processes.py` `enabled` | `agent_processes.py` `configure` | Off unless exactly `- Snapshot: on`; any error: off | `agent_snapshot.enabled` |
| Project progress | `## Project progress` | `scripts/project_progress.py` `config` | `project_progress.py` `configure` | Section absent and host config readable: on; malformed: off; `FNL_PROGRESS=off` wins | `project_progress.enabled` |
| Enabled, Limit bytes (50,000..20,000,000) | `## Compaction stop` | `scripts/compact_stop_hook.py` `limit_bytes` (Antigravity) | `skills/setup/scripts/compact_stop_setup.py` `apply` | Not exactly `Enabled: yes` with one valid limit, or a duplicate section: off (the turn is allowed) | `compaction_stop` |
| Declined features | `## Setup features` | `skills/setup/scripts/setup_features.py` | `setup_features.py` `main` | Malformed record: refuses to update, keeps foreign lines | `setup_features.declined` |
| Instruction check | `## Instruction check` | `checkup.py` `instruction_consent` | agent edit under `/setup` | Off unless, after HTML comments and fenced blocks are removed, there is exactly one `## Instruction check` section holding exactly one `- Instruction check:` line that reads `on`, optionally followed by a space or a dot and any text (a date or a note) | `instruction_check` |
| Required headings (doctor) | `Briefs folder`, `Coordinators and reach`, `Instruction check`, `Dispatch marker`, `Claude Code`, `Codex`, `Antigravity`, `Review posting`, `Delegate environment` | `checkup.py` `HEADINGS` (presence only; values not validated) | none | A missing heading: `host config missing` with the list | Not a key. Doctor counts a heading of a converted area as present while that area is in state `settings`; the prose headings stay required in `host.md` |

**Excluded.**

- `## Assignment matrix` moves to `decision-matrix.json` under Pillar A ([decision-matrix.md](decision-matrix.md) part J). This spec neither reads nor converts it.
- Retired sections (`## Agent roles`, `## Agent levels`, `## Route judgment`, `## Checks`, `## Autopilot`, `## Limits`) stay in `host.md`, read as today only by `upgrade_state.py`, `checkup.py`, `matrix_setup.py migrate` and `scripts/parallel_slots.py` `legacy_limits` (which only reports that a `## Limits` heading exists outside fences). They are not converted.
- Prose sections stay in `host.md` and no script parses them: Machine rules, Effort preference (Pillar A converts it to explicit cells, its part P6), Briefs folder, Dispatch marker, Claude Code, Codex, Antigravity and ZCode.

**Shared helpers today.** `data_root.py` `read_data` and `atomic_write`; `review_config.section`; `assignments.headings`; `load_guard_config.heavy_jobs`; `project_progress.host_section`; `quota_probe.section`; `compact_setup.py` `read_target` and `write_target`. The legacy reader of part 6 absorbs the section splitters; `data_root.py` stays the file layer.

## 4. Schema

Location `<data root>/machine-settings.json`, mode exactly 0600, at most 256 KiB (the cap under which today's readers read `host.md`, so every section they accept fits), UTF-8 JSON with no repeated key (the reader refuses one, as `quota_probe` does). Every object is closed: an unknown key is a refusal (part 5). Dates are `YYYY-MM-DD`, real and not in the future where today's reader checks that. The mode check is the reader's own, on top of `data_root.read_data` (which refuses only group- or world-writable files): any group or other permission bit, 0644 and 0640 included, is class `file`.

### 4.1 Top level

```json
{
  "schema": 1,
  "source": {"converted": "2026-12-20", "legacy": {"afk": "<sha256>", "reviews": "<sha256>"}},
  "delegation": {},
  "agents": {},
  "reach": {},
  "delegate_environment": {},
  "review_posting": {},
  "reviews": {},
  "quota_probe": {},
  "heavy_jobs": {},
  "sandbox": {},
  "afk": {},
  "agent_snapshot": {},
  "project_progress": {},
  "compaction_stop": {},
  "setup_features": {},
  "instruction_check": {}
}
```

- `schema`: integer, required, `1` for this spec. A larger number is state `unsupported` (part 5).
- `source`: written only by `convert` and by a writer that converts first (part 7). `converted` is the date of the first conversion. `legacy` maps an area name to the SHA-256 of that area's normalized `host.md` section text at conversion (part 6.2), or `null` when the section was absent. It is how a reader notices a section edited after conversion.
- Every other key is an area. Each is optional (assumption S3).

### 4.2 Areas, keys, types and bounds

Defaults are the getter's answer when the key is absent; they equal today's defaults.

| Path | Type and bounds | Default when absent |
| --- | --- | --- |
| `delegation.mode` | `"manual"`, `"suggest"`, `"auto"` | `"suggest"` |
| `delegation.routing` | `"on"`, `"off"` | `"on"` |
| `delegation.auto_gate` | `"on"`, `"off"` | `"off"` |
| `agents.coordinator` | family word (`claude`, `codex`, `antigravity`, `zcode`) or `null` | `null` |
| `agents.inventory.<family>` | object: `present` (`"yes"`, `"no"`, `"unverified"`), `version`, `allowed_models` and `checked` (strings, the cells' text, no cap beyond the file's) | family absent: not recorded |
| `reach.<coordinator>.<delegate>` | string, the cell's text (no cap beyond the file's); the getter applies today's rule (a cell starting with the word `no` excludes) | absent: excludes nothing |
| `delegate_environment.<family>` | array of objects (no count cap, as today): `name` (`^[A-Z][A-Z0-9_]{0,63}$`, unique), `approved` (boolean); an empty array is today's `none` row; plus `codex_home_row` (boolean) for `codex` only, the legacy `- codex: CODEX_HOME` row that `parse_section` reports. Beyond the pattern, `check` and the getter apply every rule `parse_section` applies today: `run_env.validate_name`, the reserved names (`run_env.BASE_NAMES`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`), a sensitive name (`run_env.SENSITIVE`) only with `approved: true`, and `codex_home_row` never beside an empty array; a refused name is class `bound` and the dispatch is refused as today. A legacy `FNL_STATE_DIR` row is not converted (today's reader skips it) | empty |
| `review_posting.<family>` | object: `state` (`"yes"`, `"no"`, `"unverified"`), `checked` (date) | family absent |
| `reviews.rework_limit` | integer 2..4 | 2 |
| `reviews.fix_now_cap` | integer 0 or more, no upper bound (as today) | 5 |
| `reviews.same_family_security_fallback` | object: `value` (`"yes"`, `"no"`), `date` | off |
| `reviews.auto_merge` | object: `value` (`"on"`, `"off"`), `date` | off |
| `quota_probe.enabled` | boolean | false (probe off) |
| `quota_probe.date` | date | absent |
| `quota_probe.agents` | array of family words, unique, in recorded order | required when enabled |
| `quota_probe.programs.<agent>` | optional per listed agent; object with optional strings `executable`, `resolved`, `resolved_digest`, `interpreter`, kept as recorded. `check` validates types only. The getters apply today's rules at read time: the inventory view lists every agent of `agents` whether or not it has a record; the executable view takes an agent only when `resolved` is present and `resolved_digest` matches it, and then a missing `executable` or a relative `executable` or `interpreter` turns the whole probe off, as today | agent without a record: in the inventory view, not in the executable view |
| `quota_probe.claude_configs` | array of at most 4 objects `label`, `folder` (absolute) | none |
| `quota_probe.codex_homes` | array of at most 4 objects `label`, `folder` (absolute); the getter checks at read time, as today, that `default` names exactly the account's default home | none (default home only) |
| `quota_probe.weekly_floors` | object `"<family>/<label>"` to integer 10..95; the getter checks at read time, as today, that each names a recorded agent and install, and an invalid floor turns the whole probe off | none |
| `heavy_jobs.limits` | object with `load` (1..256), `memory_gb` (0..64), `memory_window_seconds` (1..900), `swapout_mb_per_second` (0..10,000), `wait_minutes` (1..720), `max_minutes` (1..720); numbers with at most three decimals | 25, 4, 60, 5, 40, 90 |
| `heavy_jobs.gate.enabled` | boolean | false |
| `heavy_jobs.gate.commands` | array of at most 64 arrays of words (each a non-empty `shlex` split of one `Heavy command` line) | built-in default list |
| `heavy_jobs.load_guard.enabled` | boolean | false |
| `heavy_jobs.load_guard.limit` | number greater than 0, or `null` for 4 x cores | `null` |
| `heavy_jobs.load_guard.minutes` | number greater than 0 | 3 |
| `sandbox.enabled` | boolean, with `sandbox.date` (date, optional) | false |
| `sandbox.srt` | object `path` (absolute), `version` (SemVer with an optional suffix) | required when enabled |
| `sandbox.network` | array of host names (the policy's host pattern) | `["api.github.com"]` |
| `sandbox.extra_writable`, `sandbox.extra_read_denied` | arrays of absolute folders | empty |
| `sandbox.antigravity_desktop` | array of exactly two absolute paths, `node` then `desktop.mjs` | absent |
| `afk.hosts` | array of `"Claude Code"`, `"Codex"`, `"Antigravity"`, unique, in recorded order | `["Claude Code"]` |
| `afk.lease_hours` | integer 1..24 | 8 |
| `afk.quota_floor_percent` | integer 0..100 | 15 |
| `afk.third_party_instructions`, `afk.default_branch` | `"guard"`, `"open"` | `"guard"` |
| `afk.excerpts_leave_the_machine` | `"yes"`, `"no"` | `"no"` |
| `agent_snapshot.enabled` | boolean | false |
| `project_progress.enabled` | boolean | true when the area is absent and the file is readable, as today |
| `compaction_stop.enabled` | boolean | false |
| `compaction_stop.limit_bytes` | integer 50,000..20,000,000 | required when enabled |
| `setup_features.declined` | array of feature words from `setup_features.FEATURES`, unique | empty |
| `instruction_check.enabled` | boolean, with `instruction_check.date` (date, optional) | false |

The afk getter returns the same dictionary `afk.read_settings` returns today (`Hosts` joined with `", "` in recorded order, the same key names and value types), so `afk.digest` of the converted settings equals the digest of the `host.md` settings and a live lease is not ended by conversion. The parity test asserts this digest (part 8.3).

### 4.3 Conversion record and backups

The settings file alone cannot say that an area was converted once the file is missing or unreadable. So:

- **Conversion record.** `<data root>/state/machine-settings/converted.json`, mode exactly 0600, at most 4 KiB: `{"schema": 1, "areas": {"<area>": "YYYY-MM-DD"}}`, the areas ever converted and the date of each. It holds area names and dates only. `convert` and a writer that converts an area write it, atomically, before they publish the settings file, so no settings file exists whose converted areas the record lacks; only `rollback` to `host.md` (part 8.2) removes an area from it, after its own preview and yes. An area counts as converted when the record lists it or a settings file that passes `check` lists it in `source.legacy`. If the record itself is missing, unsafe or invalid, every area a readable settings file lists counts as converted; with neither readable, an area counts as converted unless both the record and the settings file are absent (a present but unreadable record or file means converted for every area, so the loss of a file never restores a `host.md` value). Metrics `purge` removes only its own named files and never this folder (a test asserts it).
- **Backups.** `<data root>/state/machine-settings/backups/<timestamp>.json`, mode 0600, at most 5, oldest removed first.

Both live under `state/`, which the data-root relocation already copies (part 10, pull request 4, adds the settings file itself to the copied root files).

## 5. Source states and refusal

`settings.py` decides the source once per call, per area, and reports it as `source=<state>` in `show` and doctor. "Converted" is defined by part 4.3. Only an area that was never converted reads `host.md`; once converted, `host.md` is never again that area's authority, whatever happens to the settings file, until an explicit `rollback` (part 8.2):

| State | When | Answer for the area |
| --- | --- | --- |
| `legacy` | The area was never converted and `host.md` holds its section (whether or not a settings file exists) | The legacy reader: today's answer exactly (part 6.2) |
| `none` | The area was never converted and `host.md` has no section for it | The area's answer for a missing section, as today |
| `settings` | The area was converted, the file passes `check`, and the area's `host.md` section is absent or its normalized digest equals `source.legacy.<area>` | The file, through the typed getter |
| `legacy-newer` | The area was converted, the file passes `check`, and the area's `host.md` section exists with a digest that differs from `source.legacy.<area>`, or exists while `source.legacy.<area>` is absent (an older plugin version or a hand edit changed it after conversion) | The file, through the typed getter, with `settings stale: <area> changed in host.md after conversion` once; the `host.md` change has no effect. Doctor offers to convert that area again, with a preview that lists each value that would change |
| `missing` | The area was converted and there is no settings file | Today's answer for an unreadable host config: every opt-in and consent key of the area off (auto gate, quota probe, heavy-job gate, load guard, shared sandbox, agent snapshot, project progress, compaction stop, instruction check, same-family fallback, auto-merge, approved environment names, posting states), defaults for limits, "afk setup is missing" for `afk` (no lease can start). Never the `host.md` section. `settings missing: <area>` once; doctor offers `/setup` to write the area again or `rollback` |
| `invalid` | The area was converted and the file fails `check` | As `missing`, with `settings invalid: <class>` once |
| `unsupported` | The area was converted and the file's `schema` is larger than this version knows | As `missing`, with `settings written by a newer version; update the plugin` |

Which wins: the file wins for every converted area; `host.md` wins only for an area never converted. A missing, invalid or newer file, or a `host.md` edit after conversion, never widens an answer and never restores a value the user changed in the file: for a converted area the fallback is off, never the old section. Example: auto-merge `on` in `## Reviews`, converted, then set `off` through `settings_setup.py set reviews`; with the old `on` line still in `host.md`, removing the file, damaging it, writing a newer `schema` or editing `## Reviews` by hand all leave auto-merge off (part 8.3, item 4).

**Legacy-only mode until the rule text merges.** The `CLAUDE.md` scoped exceptions say what the quota hook and the heavy-job gate read (the canonical host config). Until pull request 3 (part 10) changes that wording, `settings.py` runs in legacy-only mode: `load()` never opens `machine-settings.json` or the conversion record, and every area is `legacy` or `none`, whatever files exist. A constant in `settings.py` holds the mode; pull request 4, which merges only after pull request 3, turns the JSON read path on. Tests reach the JSON path only through a test-only injection, and one test places a valid settings file and conversion record beside a `host.md` that says otherwise and asserts that, in legacy-only mode, every getter and hook answers from `host.md` and never opens either file.

`check` fails, with one fixed class word, on: `json` (invalid JSON), `repeat` (a repeated key), `size` (over 256 KiB), `unknown-key`, `type`, `bound` (a value outside its bounds), `date` (a malformed or future date where the getter checks it), `count` (more items than the cap: installs, folders, patterns, names), `path` (a relative path, or a quota or sandbox path that today's reader refuses), `required` (a key today's reader requires once an area is on, such as `sandbox.srt` or `compaction_stop.limit_bytes`), `file` (a symlink, not a regular file, not owned by the user, or any mode other than exactly 0600). Class words never repeat the rejected text. Doctor shows the class with the fix `/setup <feature>`.

Diagnostics carry class words only: doctor, `check`, the hooks, the ledger, metrics and every error line show the area, the state and the class, never a value, path, label or the rejected text. Only three local surfaces may show values, including paths and labels: `settings_setup.py show`, the write previews of part 7 and the rollback preview of part 8.2, each printed in the user's own terminal or agent session as today's setup previews are (the quota and sandbox setup previews already show their paths).

`check` validates the whole file, but a reader only answers from its own area: an invalid file is refused as a whole (state `invalid` for every converted area), so one damaged area cannot leave another area half-read.

## 6. One reader module

### 6.1 `settings.py`

One module, `scripts/settings.py`, copied byte-identical into every skill folder whose scripts read a moved key (today: `delegate`, `setup`, `checks`, `review-gate`, `handoff`, and any other folder `select_tests.py` finds importing a reader), as one new CI copy group in `.github/workflows/validate.yml` and `tests/test_shared_copies.py`. It holds:

- `load()`: reads `machine-settings.json` and the conversion record (part 4.3) through `data_root.read_data` (no-follow, owner-checked, size cap) plus its own exact 0600 mode check, and `host.md` the same way as today, parses JSON with a hook that refuses repeated keys, runs `check`, and returns a snapshot with the per-area state. In legacy-only mode (part 5) it reads `host.md` only. Pure apart from those reads; no write, no process, no network.
- One typed getter per area: `delegation()`, `agents()`, `reach()`, `delegate_environment(family)`, `review_posting()`, `reviews()`, `quota_probe(inventory=False, strict=False)` (both of today's views and today's strict mode, part 3), `heavy_limits()`, `heavy_gate()`, `load_guard()`, `sandbox()`, `afk()`, `agent_snapshot()`, `project_progress()`, `compaction_stop()`, `setup_features()`, `instruction_check()`. Each returns exactly the value and the exception class the current reader returns, so callers change one call and nothing else.
- `check(raw)`, `state(area)` and `show()` for doctor.
- The write helper of part 7, called only by setup scripts (a test refuses an import of it anywhere else).

The current reader functions stay as thin wrappers that call the getter, so their callers and tests do not move in the same pull request.

### 6.2 The legacy reader

Inside `settings.py`, one function per area parses today's `host.md` section with today's grammar, moved from the current reader without change, including today's quirks: `heavy_gate_hook.gate_on` and `host_limits.heavy_limits` keep reading a section inside a code fence, and a later `Heavy-job gate:` line keeps winning over an earlier one. Fixing a quirk is not part of this spec; it ends at the retire step, when the legacy reader goes. Section splitting moves into one shared splitter only where the area's own fence and comment rules already agree; the others keep their splitter until retirement.

The normalized section digest of part 4.1 is the SHA-256 of the lines the area's legacy reader reads (after that reader's own comment and fence rules), each stripped of trailing white space, joined with `\n`, with leading and trailing blank lines removed.

### 6.3 Hooks: time bounds and fail-closed answers

Hooks that read a moved key: `session_start.py` (Claude Code and Codex; `delegation`, `agents`, `review_posting`, `quota_probe`), `auto_gate_hook.py` (`delegation`), `quota_limit_hook.py` (`quota_probe`), `afk_stop_hook.py` (through `afk.py` `lease_over`; `afk`), `heavy_gate_hook.py` (`heavy_jobs.gate`), `compact_stop_hook.py` (Antigravity; `compaction_stop`). `delegate_env.py` reads `sandbox`, `heavy_jobs.load_guard` and `delegate_environment` at each dispatch; it is not a hook but follows the same rule. The run-name gate reads no host config and no settings file, as today. The afk permission hook (`afk_permit_hook.py`) reads the live lease and its permit state through `away_lease`, not the `afk` settings, and does not change.

Each hook:

- imports only `settings.py` and `data_root.py` for this read, inside its existing time bound (for example the heavy-job gate's 2 seconds, the afk hooks' 5 seconds); the three bounded file reads and one JSON parse of at most 256 KiB fit well inside it;
- reads only its own area through its getter and keeps its present answer on every error: any exception from `load()` or the getter is the error path the hook already has (allow, print nothing, or off);
- adds no write and no output: it never writes the settings file or the conversion record, never prints a class word into the model context beyond what it prints today, and records no new metrics field. The writes the scoped exceptions already allow stay exactly as today: the quota hook's rate-limit marker (`quota_limit_hook.py`, written only while the probe is on) and the heavy-job gate's one `heavy_job` denial event (written only after a denial). On every error path of the settings read the hook takes its existing error answer, so the quota hook writes no marker, the heavy-job gate allows and records no event, and neither prints anything it does not print today.

The quota fallback evidence (`quota_probe.py`, "taken after the config last changed") uses the later of the modification times of `host.md` and `machine-settings.json` once the `quota_probe` area is converted, so a change to either file makes earlier readings too old, as a `host.md` change does today.

## 7. Writers

Each setup script that writes a moved area today writes JSON instead: `mode.py` (`set`), `agent_scan.py`, `quota_setup.py`, `heavy_gate_setup.py`, `load_guard_setup.py`, `sandbox_setup.py`, `afk_setup.py`, `agent_processes.py configure`, `project_progress.py configure`, `compact_stop_setup.py` and `setup_features.py`. Areas that are agent edits today (reach, delegate environment, review posting, `## Reviews`, instruction check) get a writer in `settings_setup.py set <area>` so the user never hand-edits JSON; the agent proposes the value and the script previews and writes it. Every write of the settings file, the conversion record or `host.md` has its own preview and its own yes: one yes never covers two different sets of bytes. Each write of the settings file:

1. takes the `setup` lock;
2. reads the current file, the conversion record and `host.md`, builds the new bytes with only that area changed, and runs `check` on them;
3. shows a preview whose token is the SHA-256 of the new bytes together with the digests of the current file (or the word `none`), the conversion record and `host.md`; a feature that already keeps a private preview (compaction stop, heavy-job gate, sandbox) binds that token in it;
4. writes only after the user's explicit yes with a matching token (`preview stale` otherwise), through `data_root.atomic_write` (temporary file, flush, rename), so a crash leaves the old file or the new one, each valid.

The three kinds of write differ:

- **First conversion** (no settings file yet): no backup, since there is nothing to back up; the preview shows the whole new file and the areas it marks converted; the conversion record is written before the file (part 4.3), so a crash between the two leaves those areas in state `missing` (off), never back on `host.md`.
- **Update** (a valid file exists): the current file is first copied to a backup (part 4.3), then the new file is published; the preview shows the area's change only.
- **Rollback** (part 8.2): its own preview of what it restores, a backup of the current file, then the restore.

By state of the area being written:

- **`settings` or `legacy-newer`:** the writer changes the JSON area only. `host.md` is not touched.
- **`legacy` or `none` (never converted):** the writer asks first, as its own question, whether to convert. Yes: the conversion preview and yes (part 8.1), then this step's JSON preview and yes. No: this step's `host.md` preview and yes, exactly as today, so declining conversion never blocks a setup step. A writer writes `host.md` only for an area that was never converted.
- **`missing`:** the writer writes the area anew as a first conversion would (preview of the whole new file), after its preview and yes; it never reads the old `host.md` value back into it without showing it in that preview.
- **`invalid` or `unsupported`:** the writer refuses with the class and points to `/setup doctor`; it never overwrites a file it cannot read.

Hosts' own files that a setup step also edits (a Claude Code `settings.json` hook group, the Antigravity hooks file) keep their present installers, dry runs and backups unchanged.

## 8. Migration and parity

### 8.1 Conversion

`settings_setup.py convert`, offered by the first `setup` or `update` (through `setup`, as [decision-matrix.md](decision-matrix.md) part I1 says for writer authority) after the change, and by doctor. It reads each area with the legacy reader and writes each area whose section is present and accepted, with `source.legacy.<area>` set to the section's digest. It reads no live quota, runs no program and changes no hook.

**What cannot convert.** A section the legacy reader rejects (a malformed `## afk`, an invalid `## Quota probe`, a duplicate section), and a section one of its readers rejects although another reads it (a duplicate family row in `## Agents on this machine`, which `machine_families` reads as empty sets and `inventory_rows` as `unverified`), has today's fail-closed answer, which a value in the file could not reproduce without guessing. `convert` lists each as `not converted: <area> <class>` and writes nothing, so there is never a half-converted file. Without `--accept`, that is the whole outcome. The user fixes the section through `/setup <feature>` and converts again, or accepts the listed loss explicitly with `--accept <area>`: then `convert` writes the file, after a preview that names each accepted area and the answer it will have, with that area absent, recorded as converted, and `source.legacy.<area>` holding the rejected section's digest. An accepted area answers as in state `missing` (part 5: every opt-in and consent key off), not as a missing section, so no value is widened by accepting: for example a rejected `## Project progress` stays off, where an absent section would read on.

**Write.** `convert` writes only `machine-settings.json`, by the procedure of part 7. It never edits `host.md`: the sections stay, so an older plugin version on this machine, or a host whose plugin has not updated, keeps reading them, and the new reader ignores them once their area is converted (a later edit only raises `legacy-newer`, part 5).

**Under an afk lease.** Conversion keeps the afk settings digest (part 4.2), so a live lease continues. If the computed digest differed, `convert` would refuse with `afk digest changed` and write nothing; the parity test makes that case unreachable.

### 8.2 Activation, rollback and retirement

- **Activation** is per machine: the first conversion of an area. No code path reads or writes the file before pull request 4 (part 10), which turns legacy-only mode off.
- **Rollback** is an explicit user step, `settings_setup.py rollback`, with its own preview and yes; nothing else returns an area to `host.md`. Its preview shows, for each area it touches, the effective answer now and the answer after the rollback, and lists first every opt-in or consent key that the rollback would turn on (for example `reviews.auto_merge: off -> on, from host.md`), so a revoked consent can come back only through a yes to a preview that names it. Two targets:
  - **A backup** (part 4.3) that passes `check`: the current file is first copied to a new backup, then the backup is published atomically; the conversion record does not change.
  - **Back to `host.md`** for the areas the user names (`--area <area>`, or all): the areas leave the conversion record (written atomically, before anything else), and the file is removed when no converted area remains, or rewritten without those areas after a backup. Those areas are `legacy` or `none` again and read their current `host.md` sections.
  With neither target it refuses with `no rollback target`.
- **Retirement** (a later release, not 0.4.0): `settings_setup.py retire-legacy` removes the converted sections from `host.md` with a preview, a yes and a backup of `host.md`, written atomically, offered only in state `settings` for every converted area. It also removes the legacy reader functions and their quirks from `settings.py`, and the thin reader wrappers. Until then doctor reports a leftover section beside a matching file as information, not as a fault.

### 8.3 Parity proof

Fixture host configs under `tests/fixtures/settings/` cover, per area: the template's values, every key at a bound and just outside it, each absent line, an absent section, a duplicate line or section, a malformed date, a future date, a fenced copy of the section, an HTML comment, and the quirks of part 6.2. They also hold the values only one view or no upper bound accepts: `- Fix-now cap: 1001` and a cap with more digits than `int()` converts; a `## Quota probe` with an agent whose executable is not confirmed (no `Resolved` line, and a `Resolved digest` that does not match), which the inventory view lists and the executable view omits, checked through `live_evidence`; a reach cell `No (blocked)`; a delegate environment with a reserved name, a sensitive name without approval, a `none` row and a legacy `FNL_STATE_DIR` row; a duplicate family row in the agents table; and an `- Instruction check: on (2026-12-01)` line. The baseline is commit `e5cec10ec54d2daccfdc0655384c5fe80c1fb515`, whose readers are kept as a frozen copy in the test fixtures. For each fixture and each getter:

1. **Legacy parity.** In state `legacy`, the getter returns the same value, or raises the same exception class, as the reader at the baseline commit, for each of today's views (quota's inventory, executable and strict views separately).
2. **Conversion parity.** `convert` on the fixture, then the getter in state `settings`, returns the same answer as the legacy reader for each view. A fixture a legacy reader rejects produces `not converted` and no file without `--accept`; with `--accept`, a file whose accepted area answers as in state `missing`.
3. **afk lease digest.** For every afk fixture, `afk.digest` of the getter's settings equals the digest from `host.md`.
4. **State matrix.** Each state of part 5 has a test per area. For every opt-in and consent key: on in `host.md`, converted, set off through the writer, then each of these with the old `on` section still in `host.md`: the file removed, the file invalid (each `check` class), the file `unsupported`, the section edited by hand (`legacy-newer`), the conversion record removed while the file stays, and the record unreadable while the file is missing. The key stays off in every case, and only `rollback` with a yes to a preview naming it turns it on again. A never-converted area beside an invalid file still reads its `host.md` section. In legacy-only mode a valid file and record are never opened (part 5).
5. **Hook bounds.** Each hook of part 6.3 keeps its present answer on a missing file, an unreadable file, a symlink, a file of mode 0644 or 0640, an oversized file and a file that fails `check`, within its time bound; on each, the quota hook writes no marker and the heavy-job gate records no event, and with a valid file the marker and the event are written exactly as today.
6. **Relocation.** Convert, change a value, then move the data root with `data_location.py preview` and `apply`: every getter in the new root returns the same answers, and the conversion record and backups are present there, so a rollback target survives the move.
7. **Pillar A discovery, both orders.** On one fixture machine, convert the settings and then the decision matrix, and the other way round: `matrix_setup.py discover` reports the same installs, reach and quota installs in both orders and from the same settings snapshot as the getters.

### 8.4 Update note and migration step

`skills/update/references/upgrades.json` gains `0.4.0/machine-settings`: "Machine settings can now live in `machine-settings.json`. Run `/setup` to convert them; until then the plugin reads `host.md` as before." Action: may. `upgrade_state.py` gains a `machine-settings` step: open while any area is `legacy`, done when no area is `legacy` (every present section converted).

## 9. Privacy and rule text

No new data is stored and no field is added: each key holds what its section holds today, in the same data root, owner-only, never sent anywhere. The conversion record holds area names and dates only. Backups follow the existing backup rules (mode 0600, at most 5). The settings file, the record and the backups are never an event field and never leave the machine. Diagnostics carry class words only; values, paths and labels appear only on the local surfaces part 5 names.

### 9.1 `CLAUDE.md` rule texts that name the host config

These texts name "the canonical host config", a `host.md` section or a line form, and need rewording to "the canonical machine settings (`machine-settings.json` under the data root, with its conversion record in the data root's private state, or the `host.md` section of an area never converted)", and to say that a converted area whose settings file is missing or unreadable is off. This spec does not reword them; the owner approves the new wording with pull request 3 (part 10), before it merges.

| Rule in `CLAUDE.md` | Text that names the host config | Change |
| --- | --- | --- |
| Second scoped exception (compaction stop) | "recorded in the canonical host config under the data root" | Name the settings file and the `compaction_stop` area |
| Quota probe, "Opt-in" | "the host config in the data root records it, read only from that canonical file" | Name the settings file; the pointer and invalid-file rule stays |
| Quota probe, "Hook" | "the probe is on in the canonical host config" | Same |
| Fifth scoped exception (heavy-job gate) | "recorded as `Heavy-job gate: on` in `## Heavy jobs` of the canonical host config"; "it reads only the canonical host config"; "on a missing or unreadable config" | Name `heavy_jobs.gate`; the allow-on-error rule stays word for word |
| Eleventh scoped exception (afk stop hook) | "the setup `check` reads"; "a setup change after the lease started counts" | No change in meaning; the setup `check` reads is the `afk` area. Listed so the reviewer confirms it |
| Thirteenth scoped exception (load guard) | "recorded as `Load guard: on` in `## Heavy jobs` of the canonical host config"; "`--remove` in `setup` takes the line out" | Name `heavy_jobs.load_guard`; "the line" becomes "the setting" |
| Fourteenth scoped exception (shared sandbox) | "recorded as `Shared sandbox: on` in `## Sandbox` of the canonical host config"; "from `## Sandbox` and the run's worktree"; "`--remove` in `setup` takes the section out" | Name the `sandbox` area |
| Fifteenth scoped exception (run-name gate) | "No repository file, git metadata, host config or redirect target." | Add the settings file to what it never reads |
| Reviews, "Same-family security fallback" | "the canonical host config records `- Same-family security fallback: yes (YYYY-MM-DD)` under `## Reviews`"; "every install the canonical quota config records" | Name `reviews.same_family_security_fallback` and the `quota_probe` area |
| Reviews, "Auto-merge" | "`- Auto-merge: on (YYYY-MM-DD)` under `## Reviews` of the canonical host config" | Name `reviews.auto_merge` |

The data-root bullet ("The plugin's own data and config live under the data root ... which only `setup` changes") already covers the new file and does not change.

### 9.2 `PRIVACY.md` sections

| Section | What changes |
| --- | --- |
| Opening paragraphs (agent scan) | The scan stores its results in the settings file's `agents` area, or in `host.md` before conversion |
| Compaction stop | The setting's location (`compaction_stop`) |
| Agent snapshot | The setting's location (`agent_snapshot`) |
| Project settings | "`host.md` is never read or written for these settings": add the settings file |
| Project progress | The setting's location; "an absent or ambiguous host config" reads "absent or invalid machine settings" |
| Quota probe | The location of the opt-in, programs, folders and floors (`quota_probe`) |
| Heavy-job gate | The location of `Heavy-job gate` and `Heavy command`; what the hook reads |
| Run-name gate | Add the settings file to what it never reads |
| Load guard | The location of the three settings |
| Shared sandbox | The location of the section's values (`sandbox`) |
| Repository checks | Doctor reads the settings file as well as the host config |
| What the plugin stores on your machine | Add `machine-settings.json`, its conversion record (area names and dates) and its backups; `## Review posting` and `## Setup features` now live there |
| Auto-merge | The location of the user-scope value |
| afk lease and log | The location of the guards and the other afk settings |

## 10. Plan of pull requests

Each pull request carries its tests, runs the test modules `select_tests.py` lists and `check-references.py`, and states the behaviour it may change. All but the last touch scripts or instruction files, so each needs a code review and a security review by another family; each updates in the same pull request every product and privacy surface its user-visible change touches ([CLAUDE.md](../../CLAUDE.md) "Versions").

1. **Dark reader.** `settings.py` in legacy-only mode (part 5), with `check`, the conversion record reader, the source states, every typed getter, the legacy reader per area moved from today's readers, the CI copy group, the fixtures and the parity proofs of part 8.3 (items 1, 2 and 3, with a test-placed file through the test-only injection). No reader calls it yet. Behaviour change: none.
2. **Readers move, area by area.** The current reader functions become wrappers over the getters, in independent groups so each can merge alone. `settings.py` stays in legacy-only mode, so every reader and hook still reads `host.md` only, as the current `CLAUDE.md` text says; the legacy-only test of part 5 lands with 2a.
   - 2a: `delegation`, `agent_snapshot`, `project_progress`, `compaction_stop`, `setup_features`, `instruction_check`, `heavy_jobs` (limits, gate, load guard) and their hooks (`auto_gate_hook.py`, `heavy_gate_hook.py`, `compact_stop_hook.py`), and the `session_start.py` delegation reads;
   - 2b: `quota_probe` (all three views), `sandbox`, `delegate_environment`, `afk` (with the lease digest test, and `project_progress.py` `user_away`), `quota_limit_hook.py`, `afk_stop_hook.py` and `delegate_env.py`;
   - 2c: `agents`, `reach`, `review_posting`, `reviews`, through `review_config.py`, `run_choice.py`, `review_limits.py`, `review_route.py`, `session_start.py`, `matrix_setup.py inventory_rows`, `auto_merge.py`, `merge_check.py` and doctor's heading check in `checkup.py`. These scripts are the ones Pillar A's pull request 2 changes, so 2c starts after Pillar A's pull request 2 merges and rebases on it.
   The state-matrix and hook-bound tests (items 4 and 5, through the test-only injection) land with each group. Behaviour change: none.
3. **Rule text.** The `CLAUDE.md` rewording of part 9.1, approved by the owner before it merges, with the `PRIVACY.md` sections of part 9.2 written for the new location. No code that reads or writes the settings file outside tests lands before this merges.
4. **Activation: writers and conversion.** Only after pull request 3, all of 2, and the Pillar A integration below have merged. Turns legacy-only mode off. `settings_setup.py` (convert, set, preview, apply, rollback, show, check), each setup writer of part 7 on the JSON path, the conversion offer in `setup`, doctor's states and classes in `checkup.py` and `skills/setup/references/check.md`, the `upgrades.json` note and the `upgrade_state.py` step. `skills/setup/scripts/data_location.py` adds `machine-settings.json` to its copied root files (`FILES`), together with Pillar A's `decision-matrix.json`: whichever of this pull request and Pillar A's pull request 4 merges first adds both names, and the other keeps them; the conversion record and backups already move with `state/` (part 4.3). Pillar A's own backups (`decision-matrix.json.bak-<timestamp>` at the root) are not in `FILES`, which Pillar A's pull request 4 must settle. Tests: fault injection on `apply`, `convert` and `rollback` (a crash before and after rename, between the record and the file, a `host.md` edited after the preview, a concurrent `setup`), the relocation test (part 8.3, item 6), and a compatibility check that an older plugin version reads a converted machine unchanged (sections intact). Behaviour change: setup offers conversion and writes `machine-settings.json` after the user's yes; `host.md` is not changed.
5. **Docs.** After Pillar A's pull request 3, which also changes `host-template.md`. `skills/delegate/references/host-template.md` keeps only prose sections and points to the settings file; the setup and delegate help pages, `skills/help/references/map.md`, `tips.md`, `troubleshooting.md`, `README.md` setup table, `docs/how-it-compares.md` and the `docs/diagrams/` sources where they name a `host.md` section; pointers in `decision-matrix.md` that say an install is "recorded in `host.md`". A docs-only pull request when it touches no instruction file; otherwise code and security.
6. **Retire the legacy reader.** In the release after 0.4.0: `retire-legacy` (part 8.2), removal of the legacy reader, its quirks and the wrappers.

**Pillar A integration.** Pillar A's discovery (`matrix_setup.py discover`, its pull request 4) takes installs, reach and quota installs from `host.md` ([decision-matrix.md](decision-matrix.md) parts D1 and I2). Whichever of this spec's pull request 2c and Pillar A's pull request 4 merges second wires those three inputs, and `decision_matrix.py`'s installs inventory, to `settings.agents()`, `settings.reach()` and `settings.quota_probe(inventory=True)` from one `load()` snapshot, with the both-orders test of part 8.3, item 7. Pull request 4 here waits on that wiring.

## 11. Acceptance criteria

- [ ] AC1 Every key of part 3 has one typed getter in `settings.py`, and every reader and consumer of part 3 answers through it: a test lists every module that reads `host.md` (`read_data("host.md"` or a `host_text` helper) and fails while any of them, outside `settings.py`, parses a moved section, and the consumer list of part 3 (including `review_route.py`, `session_start.py`, `project_progress.py` `user_away` and doctor's heading check) is asserted, not only the named wrappers.
- [ ] AC2 In state `legacy`, every getter returns the baseline reader's answer or exception class (baseline `e5cec10ec54d2daccfdc0655384c5fe80c1fb515`), for each of today's views, over every fixture, including `Fix-now cap: 1001` and a quota agent without a confirmed executable (part 8.3, item 1).
- [ ] AC3 After `convert`, every getter in state `settings` returns the legacy answer over every fixture and view; a fixture a legacy reader rejects is `not converted` and writes nothing without `--accept`, and with `--accept` writes a file whose accepted area answers as in state `missing` (item 2).
- [ ] AC4 Conversion keeps the afk settings digest, and a live lease started before conversion continues after it (item 3).
- [ ] AC5 Each source state of part 5 and each `check` class has a test; once an area is converted, a missing, invalid or unsupported file, a lost conversion record or a later `host.md` edit never turns an opt-in or consent key on, whatever the old section says (item 4); doctor shows the class only.
- [ ] AC6 Each hook of part 6.3 keeps its present fail-closed answer on a missing, unreadable, unsafe (including mode 0644), oversized or invalid file, within its time bound, and adds no write or output: on those paths the quota hook writes no marker and the heavy-job gate records no event, and with a valid file both write exactly as today (item 5).
- [ ] AC7 Writes, by kind, each with its own preview and yes and no write without a matching token: first conversion writes the record and then the file, with no backup and no `host.md` change; an update backs up the current file and then publishes the new one; rollback shows the answers it restores, names first every consent key it would turn on, backs up the current file and refuses without a valid target; declining conversion leads to the step's own `host.md` preview and yes, only for a never-converted area. A crash at any step leaves a valid file or none, and never an area answered from `host.md` after conversion.
- [ ] AC8 `## Assignment matrix`, the retired sections and the prose sections are neither read nor written by `settings.py`.
- [ ] AC9 The `CLAUDE.md` texts of part 9.1 are reworded with the owner's approval and the `PRIVACY.md` sections of part 9.2 updated before pull request 4 turns the JSON read path on; until then a test shows that no reader or hook opens the settings file or the conversion record.
- [ ] AC10 `settings.py` copies are byte-identical (CI copy group), and only setup scripts import its write helper.
- [ ] AC11 The settings file, the conversion record and the backups are mode exactly 0600; a file with any group or other bit is class `file` (tested with 0644 and 0640).
- [ ] AC12 A verified data-root move keeps every effective setting, the conversion record and the backups (item 6), and Pillar A's discovery reads the same snapshot in both migration orders (item 7).

## 12. Tests

- `tests/test_settings_schema.py`: one test per `check` class; bounds at and just outside each limit; values with no upper bound (`fix_now_cap` 1001); repeated keys; closed objects; the delegate environment's reserved and unapproved sensitive names; a symlinked, foreign-owned, mode 0644, mode 0640 and oversized file.
- `tests/test_settings_parity.py`: the legacy and conversion parity proofs and the afk digest over `tests/fixtures/settings/`, against the baseline readers (kept as a frozen copy in the test fixtures for the length of the migration).
- `tests/test_settings_states.py`: every state of part 5 per area, the on, converted, off, then missing, invalid, unsupported, hand-edited and lost-record cases of part 8.3 item 4 for every consent key, the legacy-only mode test, an area converted with `--accept`, and metrics `purge` leaving the conversion record.
- `tests/test_settings_hooks.py`: each hook of part 6.3 against the error files of AC6, with its time bound.
- `tests/test_settings_setup.py`: preview tokens, stale previews, first conversion, update and rollback as separate cases, the declined-conversion path with its own `host.md` preview, the rollback preview naming the consent keys it turns on, backups, rollback targets, fault injection, and the relocation test of part 8.3 item 6.
- `tests/test_matrix_setup.py` (Pillar A's) gains the both-orders discovery test of part 8.3 item 7 in the pull request that wires it (part 10).
- Existing reader tests (`test_delegation_mode`, `test_quota_probe`, `test_heavy_gate`, `test_heavy_run`, `test_load_guard_setup`, `test_shared_sandbox`, `test_sandbox_setup`, `test_afk`, `test_compact_stop_hook`, `test_agent_processes`, `test_project_progress`, `test_setup_features`, `test_agent_scan`, and the others `select_tests.py` lists) keep passing unchanged against the wrappers in state `legacy`, and gain a state `settings` variant where they test a parsed value.

## 13. Open questions

For the owner:

- **Q1 A section too large to keep.** The settings file's cap is 256 KiB, the cap under which today's readers read `host.md`, so every accepted section fits as text; but JSON escaping can make a section just under the cap larger than it. No real configuration comes near this. Proposal: `convert` lists such an area as `not converted: <area> size`, as for any other section it cannot keep, and the user shortens it through `/setup <feature>`. The owner decides whether that is acceptable or whether the cap should be larger.

Otherwise none before the dark reader. The owner's part is the approval of the `CLAUDE.md` wording with pull request 3 (part 9.1), which this spec names but does not write. The defaults S1 to S5 and the choices of parts 4.3, 5, 7 and 8 (per-area legacy digests and the conversion record, converted areas failing closed, rollback as the only way back, the writer's conversion question in states `legacy` and `none`, refusing a conversion that loses a rejected section unless the user accepts it) are settled here and open to review.
