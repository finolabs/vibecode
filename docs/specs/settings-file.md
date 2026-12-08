# Machine settings file: machine-read configuration out of `host.md`

Status: draft; spec only (no code); owner decisions 08/12/2026; proposed for 0.4.0.

This spec moves every setting that a script parses from the canonical host config `host.md` (under the plugin's data root) into one structured JSON file with a schema and a version, `machine-settings.json`. The move is one way: `setup` converts after a preview and the user's yes, and moves the converted sections out of `host.md` in the same step. In 0.4.0 an install that has not converted keeps its sections in `host.md` and is read as today; a prose-only `host.md`, read by the host agent alone, is what conversion leaves and what a new install starts with. It is Pillar E of [release 0.4.0](release-0.4.0.md). It follows the migration pattern of [decision-matrix.md](decision-matrix.md) parts E7 (source states and refusal), I (setup conversation), J (migration and parity) and L (plan of pull requests), and it moves keys only: no new setting, no new field, no new behaviour.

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
- **E3 (08/12/2026, amended by E5).** The migration follows `decision-matrix.md`: a legacy reader from today's `host.md` sections for an install that has not converted; `setup` converts after a preview and the user's yes; a parity proof that every reader returns the same answer from the converted file as from `host.md`. Its earlier clause that conversion never edits `host.md` until a later retire step is replaced by E5.
- **E4 (08/12/2026).** `decision-matrix.json` (Pillar A) stays its own file. The new file holds everything else that scripts parse. `## Assignment matrix` moves to `decision-matrix.json` under Pillar A, so this spec excludes it.
- **E5 (08/12/2026, replacing E3's clause that conversion never edits `host.md` until a retire step).** The migration is one way. On the user's yes after a preview, `setup` moves each converted area's sections out of `host.md` into `machine-settings.json` in one locked step, keeping a backup of both files; from then on the JSON file is the only source for that area. There is no mixed-version support: an older plugin reading the converted `host.md` finds no section and answers as for a missing section (every opt-in off). A missing, invalid or unsupported JSON file, or a converted area absent from it, means off for every opt-in and consent key; nothing falls back to `host.md` for a converted area. Returning to `host.md` is only an explicit rollback step with its own preview, which names every consent key it would turn on, and its own yes. Retiring the legacy reader stays for the release after 0.4.0, because it still reads installs that never converted.

Defaults this spec settles without an owner question (each can be revisited in review):

- **S1 File name.** `<data root>/machine-settings.json`, beside `host.md` and `decision-matrix.json`. Not `settings.json`, which already names a repository's project settings file (`.finolabs/vibecode/settings.json`) and Claude Code's own settings.
- **S2 Values, not text.** Each key holds the value today's reader produces after parsing (a boolean, an integer, a list), never the Markdown line. Where today's reader keeps free text (a reach cell, an allowed-models cell), the key keeps that text. Each of today's views of an area (part 3) is a function of the area's one stored value, and `check` applies today's cross-checks to it (a quota agent's resolved digest, the Codex default home, a weekly floor against the executable view). The parity baseline is commit `e5cec10ec54d2daccfdc0655384c5fe80c1fb515`.
- **S3 Absence inside an area.** Inside an area object that is present, an absent key means the line is absent, and the typed getter answers exactly as today's reader answers for that missing line. An area object absent from a converted file is E5's "converted area absent from it" (part 5, state `missing`).
- **S4 No new override.** `ORCHESTRATION_HOST_CONFIG` keeps naming a Markdown file and keeps its present meaning (non-consent settings only: Delegation mode in `mode.py`, and doctor in `checkup.py`), read through the legacy reader. It is an explicit variable, not a fallback, so E5 does not remove it. No variable redirects the JSON file. Each `FNL_*=off` switch keeps its precedence over the file.
- **S5 One conversion per machine.** `convert` converts every area in one step, so "converted" is a property of the install, not of an area. That removes per-area source states and lets one marker carry it (part 4.3).
- **S6 Parity where the Markdown is unambiguous.** Conversion reproduces today's answer, for every view, for every input that today's readers accept, whose section boundaries are unambiguous Markdown (the legacy reader's section and Markdown's fenced-code and HTML-comment structure agree), and that one stored value can express for every view. It does not emulate a legacy parser past that: such an area is reported `not converted` and the conversion writes nothing (part 8.1).
- **S7 `host.md` is not read after conversion.** A converted install never reads a moved section from `host.md`. A section that appears there after conversion (an older plugin's setup, a hand edit, a crash between the conversion's two writes) changes no answer; doctor reports it as `stale section: <area>` so the user can remove it.

## 3. Inventory

Every section of the canonical `host.md` that a script parses today, with its readers and consumers, writer, fail-closed behaviour and its place in the new file. Paths are repository paths; a script with byte-identical copies is named by its `scripts/` copy or by its one owning skill, and part 6.1 lists the skill folders that carry copies. "Agent edit" means no script writes the section: the user or the agent edits it by hand.

| Key or keys | Today's section | Reader(s) and consumers | Writer | Fail-closed behaviour today | New JSON path |
| --- | --- | --- | --- | --- | --- |
| Delegation mode (`manual`, `suggest`, `auto`) | `## Delegation mode` (bare body) | `scripts/mode.py` `effective`; `auto_gate_hook.py` and `session_start.py` `delegation_word` through it | `scripts/mode.py` `main` (`set`) | Missing or invalid: `suggest`; `FNL_DELEGATION_MODE` wins | `delegation.mode` |
| Routing (`on`, `off`) | `## Routing` (bare body) | `mode.py` `effective`; `session_start.py` `main` through it | `mode.py` `main` | Missing or invalid: `on`; `FNL_ROUTING` wins | `delegation.routing` |
| Auto gate (`on`, `off`) | `## Auto gate` (bare body) | `mode.py` `effective`; `auto_gate_hook.py` | `mode.py` `main` | Missing or invalid: `off`; `FNL_AUTO_GATE=off` wins; hook allows on any error | `delegation.auto_gate` |
| Coordinator line and the five-column agents table | `## Agents on this machine` | `scripts/review_config.py` `machine_families` (and `present_families`, `review_families`, consumed by `scripts/review_route.py` `route`); `scripts/run_choice.py` `coordinator`; `scripts/session_start.py` `present_families`; `skills/setup/scripts/matrix_setup.py` `inventory_rows` and `show` (`allowed_models`, the fourth column); `skills/setup/scripts/checkup.py` `agents_evidence` (doctor's own parse of the rows' Checked dates and their freshness) | `skills/setup/scripts/agent_scan.py` `main` | Missing: no family present, no coordinator; a duplicate family row, a row with a `present` cell other than `yes`, `no` or `unverified`, or a row of other than five cells: empty sets (`machine_families`); a duplicate family row is marked `unverified` and an unknown `present` cell reads `unverified` (`inventory_rows`, which raises `ValueError` only on a duplicate section) | `agents.coordinator`, `agents.inventory.<family>` |
| Reach per coordinator and delegate | `## Coordinators and reach` (table) | `run_choice.py` `unreachable` (also through `run_choice.runs` in `review_route.py` `route`) | none (agent edit; `/setup scan` prefills a suggestion) | Missing, malformed, no `Coordinator` header or unknown coordinator: excludes nothing; a cell whose text starts with the word `no` (any letter case) excludes that delegate | `reach.<coordinator>.<delegate>` |
| Approved environment names per family | `## Delegate environment` | `scripts/delegate_env.py` `parse_section` | agent edit (sensitive names only after a setup yes) | Missing: no names; a malformed line, a duplicate or reserved name, `none` beside a name, or a sensitive name without `; approved: yes`: `ValueError` (refused run); a legacy `FNL_STATE_DIR` row is skipped | `delegate_environment.<family>` |
| Posting state per family | `## Review posting` | `review_config.py` `read_posting`, consumed by `session_start.py` `roles_words` and `review_route.py` `route`; `matrix_setup.py` `show` `posting_summary` (a looser grammar of its own) | agent edit | Any malformed line or future date: empty result | `review_posting.<family>` |
| Rework limit (2..4), Fix-now cap (0 or more, no upper bound) | `## Reviews` | `scripts/review_limits.py` `review_settings`, `rework_limit`, `fix_now_cap`; consumed by `review_route.py` (round cap), `skills/delegate/scripts/ledger.py` `rework_limit` (finish validation), `scripts/brief_check.py` (rule 5, the Fix-now count of a rework brief) and `skills/setup/scripts/checkup.py` `effective_limits` (value and its provenance, `host config line N` or `built-in default`) | agent edit (`/setup delegation` asks the limit) | Missing, out of bounds, duplicate, or more digits than `int()` converts: 2 and 5 | `reviews.rework_limit`, `reviews.fix_now_cap` |
| Same-family security fallback | `## Reviews` | `review_config.py` `security_fallback`; `skills/review-gate/scripts/merge_check.py` | `/setup roles` (agent edit under its preview) | `no`, malformed, duplicate or future date: off | `reviews.same_family_security_fallback` |
| Auto-merge (user scope) | `## Reviews` | `review_config.py` `auto_merge`; `skills/review-gate/scripts/auto_merge.py` `effective`; `merge_check.py` | `/setup auto-merge` (agent edit under its preview) | `off`, malformed, duplicate or future date: off; an approved project value overrides | `reviews.auto_merge` |
| Quota probe, Date, Agents, Executable, Resolved, Resolved digest, Interpreter, Claude config, Codex home, Weekly floor | `## Quota probe` | `scripts/quota_probe.py` `section`, `canonical_config`, `config`, `weekly_floors`; `quota_limit_hook.py` through `config`; `session_start.py` through `quota_state`; `checkup.py` `quota_config` (doctor's program check, which parses `Quota probe` and `Agents` itself and then uses `canonical_config()`) | `skills/setup/scripts/quota_setup.py` `apply` | Any invalid key, count, path or weekly floor: probe off (no reading, no marker) | `quota_probe` |
| (four views of the same section) | `## Quota probe` | `canonical_config(inventory=True)`: every listed agent with its installs, also one whose executable is not confirmed, used by `live_evidence` (the same-family fallback evidence) and routing; `canonical_config()` and `config()`: only agents with a confirmed executable (a `Resolved` line whose `Resolved digest` matches), the only view that authorizes a run; `strict=True`, which raises `ValueError` where the default view reads as none; `weekly_floors()`, which requires `config()` and checks each floor again against the executable view, so a floor naming an install outside it empties every floor while the probe stays on | as above | as above | `quota_probe` (one area; each view is a getter over it) |
| Load limit, Memory minimum GB, Memory window seconds, Swap-out limit MB per second, Wait cap minutes, Max job minutes | `## Heavy jobs` | `skills/checks/scripts/host_limits.py` `heavy_limits`; `skills/checks/scripts/heavy_run.py` `limits`; `checkup.py` `effective_limits` (value and provenance) | agent edit | A missing or out-of-bounds value takes its default | `heavy_jobs.limits` |
| Heavy-job gate, Heavy command | `## Heavy jobs` | `scripts/heavy_gate_hook.py` `gate_on` | `skills/setup/scripts/heavy_gate_setup.py` `apply` | Any error, unreadable pattern or missing config: gate allows; no count cap on `Heavy command` lines beyond the file's size | `heavy_jobs.gate` |
| Load guard, Load guard limit, Load guard minutes | `## Heavy jobs` | `scripts/load_guard_config.py` `reading`, `configuration`; `checkup.py` `effective_limits` (on or off and provenance) | `skills/setup/scripts/load_guard_setup.py` `main` | Off unless exactly `- Load guard: on`; invalid number or duplicate: off | `heavy_jobs.load_guard` |
| Shared sandbox, srt, Network, Extra writable, Extra read-denied, Antigravity desktop | `## Sandbox` | `scripts/sandbox_policy.py` `reading`, `configuration`, `prepare`; `checkup.py` `sandbox_evidence` (`sandbox_policy.malformed` on the section text) | `skills/setup/scripts/sandbox_setup.py` `apply` | Malformed section, refused host or path: off (`reading` returns none); while on, a covered run never starts without `srt` | `sandbox` |
| Hosts, Lease hours (1..24), Quota floor percent (0..100), Third-party instructions, Default branch, Excerpts leave the machine; retired `Mode` and limit lines | `## afk` | `skills/delegate/scripts/afk.py` `read_settings`, which returns a pair (the settings dictionary and the fixed notices `start` prints for retired lines it found: `strict` removed, limits removed), and `settings` (its first item; a digest of it binds the lease); `afk_stop_hook.py` through `lease_over`; `scripts/project_progress.py` `user_away` reads `Third-party instructions` and `Default branch` on its own for the setup preview only (an unknown value reads `not set`); `skills/setup/scripts/upgrade_state.py` steps `afk` (heading present), `afk-decisions` (an `Excerpts leave the machine` line) and `afk-section` | `skills/setup/scripts/afk_setup.py` `apply` | Missing section: no lease can start; invalid line: `ValueError`, every `check` denies | `afk` |
| Snapshot | `## Agent snapshot` | two readers with different fence rules: `scripts/agent_processes.py` `enabled` (the dashboard; a fence closes on a marker run even with text after it) and `pause.py` `host_section_on` in `skills/checks` and `skills/delegate` (process counts in a pause; a fence closes only on a bare marker run) | `agent_processes.py` `configure` | Off unless exactly `- Snapshot: on` in the one real heading; any error: off | `agent_snapshot.enabled` |
| Project progress | `## Project progress` | `scripts/project_progress.py` `config` | `project_progress.py` `configure` | Section absent, or present without the line, and host config readable: on; malformed: off; `FNL_PROGRESS=off` wins | `project_progress.enabled` |
| Enabled, Limit bytes (50,000..20,000,000) | `## Compaction stop` | `scripts/compact_stop_hook.py` `limit_bytes` (Antigravity) | `skills/setup/scripts/compact_stop_setup.py` `apply` | Not exactly `Enabled: yes` with one valid limit, or a duplicate section: off (the turn is allowed) | `compaction_stop` |
| Declined features | `## Setup features` | `skills/setup/scripts/setup_features.py` | `setup_features.py` `main` | Malformed record: refuses to update, keeps foreign lines | `setup_features.declined` |
| Instruction check | `## Instruction check` | `checkup.py` `instruction_consent` | agent edit under `/setup`; `matrix_setup.py` `migrate`, which carries an `- Instruction check:` line over from the retired `## Route judgment` (`build_route`, `transform`) | Off unless, after HTML comments and fenced blocks are removed, there is exactly one `## Instruction check` section holding exactly one `- Instruction check:` line that reads `on`, optionally followed by a space or a dot and any text (a date or a note) | `instruction_check` |
| Required headings (doctor) | `Briefs folder`, `Coordinators and reach`, `Instruction check`, `Dispatch marker`, `Claude Code`, `Codex`, `Antigravity`, `Review posting`, `Delegate environment` | `checkup.py` `HEADINGS` (presence only; values not validated) | none | A missing heading: `host config missing` with the list | Not a key. On a converted install doctor requires only the prose headings (`Briefs folder`, `Dispatch marker`, `Claude Code`, `Codex`, `Antigravity`) in `host.md` and checks the moved ones as areas of the file |

**Excluded.**

- `## Assignment matrix` moves to `decision-matrix.json` under Pillar A ([decision-matrix.md](decision-matrix.md) part J). This spec neither reads nor converts it.
- Retired sections (`## Agent roles`, `## Agent levels`, `## Route judgment`, `## Checks`, `## Autopilot`, `## Limits`, `## Project settings`, `## Project labels`, and the global `Ledger project:` and `Task file:` lines) stay in `host.md`, read as today only by `upgrade_state.py` (`legacy`, `LEGACY`), `checkup.py`, `matrix_setup.py migrate` and `scripts/parallel_slots.py` `legacy_limits` (which only reports that a `## Limits` heading exists outside fences). They are not converted and not moved.
- Prose sections stay in `host.md` and no script parses them: Machine rules, Effort preference (Pillar A converts it to explicit cells, its part P6), Briefs folder, Dispatch marker, Claude Code, Codex, Antigravity and ZCode.

**Shared helpers today.** `data_root.py` `read_data` and `atomic_write`; `review_config.section`; `assignments.headings`; `load_guard_config.heavy_jobs`; `project_progress.host_section`; `quota_probe.section`; `compact_setup.py` `read_target` and `write_target`. The legacy reader of part 6 absorbs the section splitters; `data_root.py` stays the file layer.

## 4. Schema

Location `<data root>/machine-settings.json`, mode exactly 0600, at most 256 KiB (the cap under which today's readers read `host.md`; see Q1), UTF-8 JSON with no repeated key (the reader refuses one, as `quota_probe` does). Every object is closed: an unknown key is a refusal (part 5). Dates are `YYYY-MM-DD`, real and not in the future where today's reader checks that. The mode, owner and file-type checks are made on the descriptor the bytes are read from (part 6.1), not on the path: any group or other permission bit, 0644 and 0640 included, is class `file`.

### 4.1 Top level

```json
{
  "schema": 1,
  "converted": "2026-12-20",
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
- `converted`: date of the conversion, required, for doctor only.
- Every other key is an area. `convert` writes an area for each section it moves and always writes `project_progress` (part 8.1); an area absent from the file answers as state `missing` (part 5).

### 4.2 Areas, keys, types and bounds

"Absent key" is the getter's answer for a key absent inside a present area; it equals today's answer for the missing line.

| Path | Type and bounds | Absent key |
| --- | --- | --- |
| `delegation.mode` | `"manual"`, `"suggest"`, `"auto"` | `"suggest"` |
| `delegation.routing` | `"on"`, `"off"` | `"on"` |
| `delegation.auto_gate` | `"on"`, `"off"` | `"off"` |
| `agents.coordinator` | family word (`claude`, `codex`, `antigravity`, `zcode`) or `null` | `null` |
| `agents.inventory.<family>` | object: `present` (`"yes"`, `"no"`, `"unverified"`), `version`, `allowed_models` and `checked` (strings, the cells' text, no cap beyond the file's) | family absent: not recorded |
| `reach.<coordinator>.<delegate>` | string, the cell's text (no cap beyond the file's); the getter applies today's rule (a cell starting with the word `no` excludes) | excludes nothing |
| `delegate_environment.<family>` | array of objects (no count cap, as today): `name` (`^[A-Z][A-Z0-9_]{0,63}$`, unique), `approved` (boolean); an empty array is today's `none` row; plus `codex_home_row` (boolean) for `codex` only, the legacy `- codex: CODEX_HOME` row that `parse_section` reports. Beyond the pattern, `check` and the getter apply every rule `parse_section` applies today: `run_env.validate_name`, the reserved names (`run_env.BASE_NAMES`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`), a sensitive name (`run_env.SENSITIVE`) only with `approved: true`, and `codex_home_row` never beside an empty array; a refused name is class `bound` and the dispatch is refused as today. A legacy `FNL_STATE_DIR` row is not converted (today's reader skips it) | empty |
| `review_posting.<family>` | object: `state` (`"yes"`, `"no"`, `"unverified"`), `checked` (date) | family absent |
| `reviews.rework_limit` | integer 2..4 | 2 |
| `reviews.fix_now_cap` | integer 0 or more, no upper bound (as today) | 5 |
| `reviews.same_family_security_fallback` | object: `value` (`"yes"`, `"no"`), `date` | off |
| `reviews.auto_merge` | object: `value` (`"on"`, `"off"`), `date` | off |
| `quota_probe.enabled` | boolean | false (probe off) |
| `quota_probe.date` | date | absent |
| `quota_probe.agents` | array of family words, unique, in recorded order | required when enabled |
| `quota_probe.programs.<agent>` | optional per listed agent; object with optional strings `executable`, `resolved`, `resolved_digest`, `interpreter`. The inventory view lists every agent of `agents`; the executable view takes an agent only when `resolved_digest` is the SHA-256 of `resolved`, as today. `check` refuses an agent of the executable view without an absolute `executable`, or with a relative `interpreter` (class `path`); conversion never writes one (part 8.1) | agent without a record: in the inventory view, not in the executable view |
| `quota_probe.claude_configs` | array of at most 4 objects `label`, `folder` (absolute) | none |
| `quota_probe.codex_homes` | array of at most 4 objects `label`, `folder` (absolute); `check` refuses, as today's reader does, a `default` that does not name exactly the account's default home (class `path`) | none (default home only) |
| `quota_probe.weekly_floors` | object `"<family>/<label>"` to integer 10..95; `check` refuses a floor that names an install outside the executable view (class `bound`), and conversion never writes one (part 8.1), so the weekly-floor view is every floor while the probe is on | none |
| `heavy_jobs.limits` | object with `load` (1..256), `memory_gb` (0..64), `memory_window_seconds` (1..900), `swapout_mb_per_second` (0..10,000), `wait_minutes` (1..720), `max_minutes` (1..720); numbers with at most three decimals | 25, 4, 60, 5, 40, 90 |
| `heavy_jobs.gate.enabled` | boolean | false |
| `heavy_jobs.gate.commands` | array of arrays of words, each a non-empty `shlex` split of one `Heavy command` line, in recorded order; no count cap beyond the file's size, as `gate_on` today | built-in default list |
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
| `afk.notices` | array of the fixed words `strict-removed`, `limits-removed`, unique: the notices today's reader returns for retired lines, which conversion keeps so `start` prints the same lines | empty |
| `agent_snapshot.enabled` | boolean | false |
| `project_progress.enabled` | boolean | true (as a section without the line today); `convert` always writes it |
| `compaction_stop.enabled` | boolean | false |
| `compaction_stop.limit_bytes` | integer 50,000..20,000,000 | required when enabled |
| `setup_features.declined` | array of feature words from `setup_features.FEATURES`, unique | empty |
| `instruction_check.enabled` | boolean, with `instruction_check.date` (date, optional) | false |

The afk getter returns the same pair `afk.read_settings` returns today: the dictionary (`Hosts` joined with `", "` in recorded order, the same key names and value types) and the notices list. So `afk.digest` of the converted settings equals the digest of the `host.md` settings, a live lease is not ended by conversion, and `start` prints the same notice lines. The parity test asserts both (part 8.3).

### 4.3 Conversion marker and backups

- **Marker.** `convert` replaces the moved sections of `host.md` with one fixed section, `## Machine settings`, holding one fixed line: `Converted on YYYY-MM-DD: machine-read settings live in machine-settings.json; this file keeps prose only.` It takes the place of the first section removed, or is appended at the end of the file after one blank line when no section is removed (a prose-only `host.md`). The host agent reads it as prose; the reader reads only its heading.
- **Converted.** An install counts as converted when `machine-settings.json` exists (whatever its state) or a line of `host.md` is exactly `## Machine settings` (fenced or not; any doubt counts as converted). Losing either file therefore leaves the install converted. Losing both is losing the whole configuration, which answers as today's missing host config: every opt-in and consent key off. Only a hand edit that leaves `host.md` without the marker while the settings file is also gone returns an install to reading `host.md` without `rollback`; that is the same act that sets these keys today.
- **Backups.** `<data root>/state/machine-settings/backups/`, mode 0600 in a 0700 folder: `<timestamp>-settings.json` copies of the settings file before each update, at most 5, oldest removed first; and `<timestamp>-host.md` copies of the whole `host.md` before each conversion and each rollback to `host.md`, at most 5, kept apart so settings updates never evict them. Metrics `purge` removes only its own named files and never this folder (a test asserts it).

The backups live under `state/`, which the data-root relocation copies; pull request 4 adds the settings file itself to the copied root files and refuses to move one the reader would refuse (parts 8.2 and 10).

## 5. Source states and refusal

`settings.py` decides the state once per call, per area, and reports it as `source=<state>` in `show` and doctor. "Converted" is defined by part 4.3. An install that has not converted reads `host.md` exactly as today; a converted install never reads a moved section from `host.md` (S7).

| State | When | Answer for the area |
| --- | --- | --- |
| `legacy` | Not converted, and `host.md` holds the area's section | The legacy reader: today's answer exactly (part 6.2) |
| `none` | Not converted, and `host.md` has no section for the area | Today's answer for a missing section |
| `settings` | Converted, the file passes `check`, and the area is in it | The file, through the typed getter |
| `missing` | Converted, and there is no settings file, or the file passes `check` without this area | Every opt-in and consent key of the area off (auto gate, quota probe, heavy-job gate, load guard, shared sandbox, agent snapshot, project progress, compaction stop, instruction check, same-family fallback, auto-merge, approved environment names, posting states); defaults for limits and modes; "afk setup is missing" for `afk` (no lease can start); no family, coordinator or reach exclusion recorded. `settings missing: <area>` once; doctor offers `/setup <feature>` or `rollback` |
| `invalid` | Converted, and the file fails `check` (including class `file`) | As `missing`, with `settings invalid: <class>` once |
| `unsupported` | Converted, and the file's `schema` is larger than this version knows | As `missing`, with `settings written by a newer version; update the plugin` |

Which wins: for a converted install the file is the only source, and nothing in `host.md` changes an answer. Example: auto-merge `on` in `## Reviews`, converted (the section leaves `host.md`), then set `off` through `settings_setup.py set reviews`. Removing the file, damaging it or writing a newer `schema` leaves auto-merge off; an older plugin reads no `## Reviews` and answers off; a `## Reviews` written back into `host.md`, on or off, changes nothing, and losing `host.md` or the marker afterwards changes nothing either (part 8.3, item 4). To change a value the user runs `/setup`; the marker line and the update note say so.

**Stale sections.** On a converted install doctor reports each moved section it finds in `host.md`, by the heading rules of part 8.1, as `stale section: <area>`, and offers no value from it. Nothing reads it; the user removes it.

The only area whose missing answer differs from its never-converted missing-section answer is `project_progress` (absent section reads on today). `convert` therefore always writes `project_progress.enabled`, so conversion changes no answer, and a lost area reads off.

**Legacy-only mode until the rule text merges.** The `CLAUDE.md` scoped exceptions say what the quota hook and the heavy-job gate read (the canonical host config). Until pull request 3 (part 10) changes that wording, `settings.py` runs in legacy-only mode: `load()` never opens `machine-settings.json`, ignores the marker, and every area is `legacy` or `none`, whatever files exist. A constant in `settings.py` holds the mode; pull request 4, which merges only after pull request 3, turns the JSON read path on. Tests reach the JSON path only through a test-only injection, and one test places a valid settings file beside a `host.md` that says otherwise and asserts that, in legacy-only mode, every getter and hook answers from `host.md` and never opens the file.

`check` fails, with one fixed class word, on: `json` (invalid JSON), `repeat` (a repeated key), `size` (over 256 KiB), `unknown-key`, `type`, `bound` (a value outside its bounds), `date` (a malformed or future date where the getter checks it), `count` (more items than a cap that exists today: quota installs), `path` (a relative path, or a quota or sandbox path that today's reader refuses), `required` (a key today's reader requires once an area is on, such as `sandbox.srt` or `compaction_stop.limit_bytes`), `file` (a symlink, not a regular file, not owned by the user, or any mode other than exactly 0600, judged on the descriptor read). Class words never repeat the rejected text. Doctor shows the class with the fix `/setup <feature>`.

`check` validates the whole file, but a reader only answers from its own area: an invalid file is refused as a whole (state `invalid` for every area), so one damaged area cannot leave another area half-read.

Settings diagnostics carry class words only: every state, `check`, `not converted` and `stale section` line, in doctor, the hooks, the ledger, metrics and error output, shows the area, the state and the class, never a value, path, label or the rejected text. Output that prints bounded values today (doctor's `effective_limits`, session start's roles words, `matrix_setup.py show`) prints the same values from the getter, no more. Every other value, including paths and labels, appears only in `settings_setup.py show` and in the previews of parts 7 and 8 (part 9).

## 6. One reader module

### 6.1 `settings.py`

One module, `scripts/settings.py`, copied byte-identical into every skill folder whose scripts read a moved key (today `checks`, `delegate`, `handoff`, `review-gate`, `setup`, `status` (`agent_processes.py`, `project_progress.py`), `tidy` and `update` (`quota_probe.py`)), as one new CI copy group in `.github/workflows/validate.yml` and `tests/test_shared_copies.py`. It holds:

- `load()`: reads `host.md` the same way as today and, unless in legacy-only mode, `machine-settings.json`; returns a snapshot with the per-area state. The settings file is read through a `data_root` helper that opens it once with no-follow and returns the bytes together with the `fstat` of that same descriptor (a small addition beside `read_file`, which today returns bytes only); `load()` checks regular file, owner and exact mode 0600 on that `fstat`. JSON is parsed with a hook that refuses repeated keys, then `check` runs. Pure apart from those reads; no write, no process, no network.
- One typed getter per area and view: `delegation()`, `agents()`, `reach()`, `delegate_environment(family)`, `review_posting()`, `reviews()`, `quota_probe(inventory=False, strict=False)` and `weekly_floors()` (today's four views, part 3), `heavy_limits()`, `heavy_gate()`, `load_guard()`, `sandbox()`, `afk()` (the pair), `agent_snapshot(view)` (`dashboard` or `pause`, the two fence rules in state `legacy`; one value once converted), `project_progress()`, `compaction_stop()`, `setup_features()`, `instruction_check()`. Each returns exactly the value and the exception class the current reader returns (consumers that parse their own view today, part 3, compute it from the getter's value), and a `provenance` companion for doctor's `effective_limits` (`host config line N`, `built-in default`, or `machine settings` once converted), so callers change one call and nothing else.
- `check(raw)`, `state(area)` and `show()` for doctor.
- The write helper of part 7, called only by setup scripts (a test refuses an import of it anywhere else).

The current reader functions stay as thin wrappers that call the getter, so their callers and tests do not move in the same pull request.

### 6.2 The legacy reader

Inside `settings.py`, one function per area parses today's `host.md` section with today's grammar, moved from the current reader without change, including today's quirks: `heavy_gate_hook.gate_on` and `host_limits.heavy_limits` keep reading a section inside a code fence, a later `Heavy-job gate:` line keeps winning over an earlier one, and the two snapshot readers keep their two fence rules. Fixing a quirk is not part of this spec; it ends at the retire step, when the legacy reader goes. Section splitting moves into one shared splitter only where the area's own fence and comment rules already agree; the others keep their splitter until retirement. Conversion takes a value from these readers only for an area whose boundaries are unambiguous (part 8.1).

### 6.3 Hooks: time bounds and fail-closed answers

Hooks that read a moved key: `session_start.py` (Claude Code and Codex; `delegation`, `agents`, `review_posting`, `quota_probe`), `auto_gate_hook.py` (`delegation`), `quota_limit_hook.py` (`quota_probe`), `afk_stop_hook.py` (through `afk.py` `lease_over`; `afk`), `heavy_gate_hook.py` (`heavy_jobs.gate`), `compact_stop_hook.py` (Antigravity; `compaction_stop`). `delegate_env.py` reads `sandbox`, `heavy_jobs.load_guard` and `delegate_environment` at each dispatch; it is not a hook but follows the same rule. The run-name gate reads no host config and no settings file, as today. The afk permission hook (`afk_permit_hook.py`) reads the live lease and its permit state through `away_lease`, not the `afk` settings, and does not change.

Each hook:

- imports only `settings.py` and `data_root.py` for this read, inside its existing time bound (for example the heavy-job gate's 2 seconds, the afk hooks' 5 seconds); two bounded file reads and one JSON parse of at most 256 KiB fit well inside it;
- reads only its own area through its getter and keeps its present answer on every error: any exception from `load()` or the getter is the error path the hook already has (allow, print nothing, or off);
- adds no write and no output: it never writes the settings file or `host.md`, never prints a class word into the model context beyond what it prints today, and records no new metrics field. The private writes the scoped exceptions already allow keep today's order and conditions, on valid and error paths alike: the quota hook's rate-limit marker (only while the probe is on, so none on a settings error); the heavy-job gate's `heavy_job` event (only after a denial, so none on a settings error, where it allows); the compaction stop's mark (its setting is read before its mark folder, so none on a settings error, where it allows); and the afk stop hook's session mark, which it writes before it reads the settings and so writes on a settings error as today.

The quota fallback evidence (`quota_probe.py`, "taken after the config last changed") uses the later of the modification times of `host.md` and `machine-settings.json`, so a change to either file (conversion included) makes earlier readings too old, as a `host.md` change does today.

## 7. Writers

Each setup script that writes a moved area today writes JSON instead on a converted install: `mode.py` (`set`), `agent_scan.py`, `quota_setup.py`, `heavy_gate_setup.py`, `load_guard_setup.py`, `sandbox_setup.py`, `afk_setup.py`, `agent_processes.py configure`, `project_progress.py configure`, `compact_stop_setup.py`, `setup_features.py`, and `matrix_setup.py migrate` for the instruction-check value it carries over from `## Route judgment` (written through the write helper in the same transaction as its own writes, under one token). Areas that are agent edits today (reach, delegate environment, review posting, `## Reviews`, instruction check) get a writer in `settings_setup.py set <area>` so the user never hand-edits JSON; the agent proposes the value and the script previews and writes it.

Every write is one transaction with one preview, one token and one yes; the token covers every byte the transaction writes, and a yes covers that transaction only. Each write:

1. takes the data root lock: an exclusive `flock` on the data root's directory descriptor, the lock today's `host.md` writers and Pillar A's `matrix_setup.py` already take, and the one the data-root relocation takes (part 8.2); after taking it the writer resolves the data root again and refuses with `data root moved; run again` if the pointer changed;
2. reads the current settings file and `host.md`, builds every output (the new settings bytes, and the new `host.md` bytes when the transaction changes `host.md`), and runs `check` on the settings bytes;
3. shows a preview whose token is the SHA-256 of all outputs' new bytes together with the digests of the current settings file (or the word `none`) and of the current `host.md`; a feature that already keeps a private preview (compaction stop, heavy-job gate, sandbox) binds that token in it;
4. writes only after the user's explicit yes with a matching token (`preview stale` otherwise), each file through `data_root.atomic_write` (temporary file, flush, rename), and holds the lock until the last rename.

The kinds of write:

- **Conversion** (part 8.1): backs up `host.md` and any existing settings file, writes the settings file, then writes `host.md` without the moved sections and with the marker. A crash after the settings file and before `host.md` leaves a converted install whose file holds the converted values, so every answer is today's; the sections left in `host.md` are stale (S7).
- **Update** (a converted install, state `settings` or `missing`): backs up the current settings file, then publishes the new one; the preview shows the area's change, or the whole new file when there was none. It never reads or writes `host.md`.
- **Never converted** (state `legacy` or `none`): the writer asks first, as its own question, whether to convert. Yes: the conversion transaction, then this step as an update, each with its own preview and yes. No: this step's `host.md` preview and yes, exactly as today, so declining conversion never blocks a setup step.
- **`invalid` or `unsupported`:** the writer refuses with the class and points to `/setup doctor` or `rollback`; it never overwrites a file it cannot read.
- **Rollback** (part 8.2).

Hosts' own files that a setup step also edits (a Claude Code `settings.json` hook group, the Antigravity hooks file) keep their present installers, dry runs and backups unchanged.

## 8. Migration and parity

### 8.1 Conversion

`settings_setup.py convert`, offered by the first `setup` or `update` (through `setup`, as [decision-matrix.md](decision-matrix.md) part I1 says for writer authority) after the change, and by doctor. It reads each area with the legacy reader, builds the settings file (an area for each section present, plus `project_progress`), and builds the new `host.md`: the same bytes with each moved section's lines removed, from its heading to the line before the next level-1 or level-2 heading outside fenced blocks and HTML comments, and the marker of part 4.3. Because conversion runs only when that span equals the span the legacy reader reads (below), the removal never cuts a fence or a comment. Prose, retired sections and `## Assignment matrix` keep their bytes. It reads no live quota, runs no program and changes no hook. The preview shows the whole new settings file and the lines that leave `host.md`, with the conversion's one token (part 7).

**What cannot convert.** Conversion refuses, rather than emulates, every area outside S6's parity. `convert` lists each as `not converted: <area> <class>`, with one of these classes:

- `rejected`: the legacy reader rejects the section (a malformed `## afk`, an invalid `## Quota probe`, a duplicate section);
- `ambiguous`: the section's boundaries are not unambiguous Markdown: a moved area's heading line inside a fenced block or an HTML comment (a `## Heavy jobs` example under Machine rules), or a legacy span that differs from the Markdown span above (a `## Heavy jobs` block that `gate_on` or `heavy_limits` extends past a fence or into one);
- `views`: no one stored value reproduces every view of today (a duplicate family row, which `machine_families` reads as empty sets and `inventory_rows` as `unverified`; an `## Agent snapshot` fence that the dashboard and the pause reader close differently; a posting line that `read_posting` and `posting_summary` read differently; a weekly floor naming an install outside the executable view; a confirmed quota agent with a relative executable);
- `size`: the area's value would take the settings file over its cap (Q1).

While any area is listed, the conversion writes nothing, and `host.md` keeps its bytes. The user fixes the section through `/setup <feature>` (which writes `host.md`, since the install is not converted) or by hand, and converts again. There is no partial conversion and no way to accept a loss: S5 holds.

**An older plugin after conversion.** It reads the converted `host.md`, finds no moved section and answers as for a missing section: every opt-in and consent key off, no afk lease, defaults for limits and modes, and project progress on (its missing-section answer; Q2). Its doctor reports the moved headings as missing. A section its setup writes back changes no answer of this version, which reports it as stale (S7). Mixed versions are not supported (E5); the update note says so.

**Under an afk lease.** Conversion keeps the afk settings digest and notices (part 4.2), so a live lease continues. If the computed digest differed, `convert` would refuse with `afk digest changed` and write nothing; the parity test makes that case unreachable.

### 8.2 Activation, rollback and retirement

- **Activation** is per machine: the conversion. No code path reads or writes the settings file before pull request 4 (part 10), which turns legacy-only mode off.
- **Rollback** is an explicit user step, `settings_setup.py rollback`, with its own preview and yes; nothing else returns an install to `host.md`. Its preview shows, for each area, the effective answer now and after, and lists first every opt-in or consent key that the rollback would turn on (for example `reviews.auto_merge: off -> on, from host.md backup <timestamp>`), so a revoked consent comes back only through a yes to a preview that names it. Two targets:
  - **A settings backup**, on a converted install, that passes `check`: the current file is backed up, then the backup is published. `host.md` does not change.
  - **Back to `host.md`**, from a chosen `host.md` backup (by default the one taken at conversion): the machine sections of that backup replace the marker and any stale sections in the current `host.md` (prose keeps its current bytes), and the settings file is moved into a backup. The install is then not converted, and every area is `legacy` or `none`.
  With neither target it refuses with `no rollback target`.
- **Relocation.** A data-root move (`data_location.py`) carries the settings file, `host.md` and the backups together. Under the source lock, `apply` copies the settings file only from a descriptor that passes the reader's own file rule (a regular file, not a symlink, owned by the user, mode exactly 0600); anything else, a symlink or other non-regular entry included, makes it refuse with `settings file refused: file` and leave both roots unchanged, rather than skip or normalize it. The content is copied byte for byte, so a file the reader refuses for its content stays refused. The effective answers are therefore the same before and after a move (part 8.3, item 7).
- **Supported restores.** The backups above, through `rollback`, are the only supported restore. A hand copy of a settings file onto any install is read as that file, as today a hand copy of `host.md` is; it makes the install converted, and any sections in `host.md` stale.
- **Retirement** (the release after 0.4.0): removes the legacy reader functions, their quirks and the thin reader wrappers from `settings.py`. That release settles how an install that never converted is converted before its reader goes.

### 8.3 Parity proof

Fixture host configs under `tests/fixtures/settings/` cover, per area: the template's values, every key at a bound and just outside it, each absent line, an absent section, a duplicate line or section, a malformed date, a future date, a fenced copy of the section, an HTML comment, and the quirks of part 6.2. They also hold the values only one view or no upper bound accepts: `- Fix-now cap: 1001` and a cap with more digits than `int()` converts; a `## Quota probe` with an agent whose executable is not confirmed (no `Resolved` line, and a `Resolved digest` that does not match), which the inventory view lists and the executable view omits, checked through `live_evidence`; a reach cell `No (blocked)`; a delegate environment with a reserved name, a sensitive name without approval, a `none` row and a legacy `FNL_STATE_DIR` row; 65 `Heavy command` lines; an `## afk` with a retired `- Mode: strict` and a retired limit line; and an `- Instruction check: on (2026-12-01)` line. The refusal fixtures, one per case named in part 8.1 "What cannot convert", include: a `## Heavy jobs` heading inside a fenced example under Machine rules; a `## Heavy jobs` block whose legacy span runs past a fence; a fenced or commented copy of a moved section; a duplicate family row in the agents table; an `## Agent snapshot` inside a fence whose closing marker carries an info string; a posting line the two posting grammars read differently; one confirmed quota agent beside an unconfirmed install with a recorded weekly floor; a confirmed quota agent with a relative executable; and a file over the cap. The baseline is commit `e5cec10ec54d2daccfdc0655384c5fe80c1fb515`, whose readers are kept as a frozen copy in the test fixtures. For each fixture and each getter:

1. **Legacy parity.** In state `legacy`, the getter returns the same value, or raises the same exception class, as the reader at the baseline commit, for each of today's views (quota's inventory, executable, strict and weekly-floor views, afk's pair, both snapshot views, and doctor's provenance) separately.
2. **Conversion parity.** For every fixture that converts, `convert`, then the getter in state `settings`, returns the same answer as the legacy reader for each view; the new `host.md` holds the marker and no moved section, every other line keeps its bytes, and the remaining Markdown (fences, comments, the untouched `## Assignment matrix`) parses as before. For every refusal fixture, `convert` prints `not converted: <area> <class>` with the expected class, writes no file, and leaves `host.md` byte-identical; the legacy answers are unchanged.
3. **afk lease digest.** For every afk fixture, `afk.digest` of the getter's settings equals the digest from `host.md`, and the notices are equal.
4. **State matrix.** Each state of part 5 has a test per area. For every opt-in and consent key: on in `host.md`, converted, set off through the writer, then each of: the file removed; the file invalid (each `check` class); the file `unsupported`; the area removed from a valid file; the old `on` section written back into `host.md`; `host.md` removed while the file stays; the marker removed while the file stays. The key stays off in every case, and only `rollback` with a yes to a preview naming it turns it on again. A section written back into `host.md`, on or off, beside a file that says on or off, never changes the file's answer, also after `host.md` or the marker is then lost, and doctor reports it as `stale section`. A prose-only `host.md` converts with the marker appended. A never-converted install beside no file reads `host.md` as today. In legacy-only mode a valid file is never opened (part 5).
5. **Older reader.** The frozen baseline readers, run on each converted fixture's `host.md`, answer off for every opt-in and consent key and raise or refuse as for a missing section; project progress reads on (Q2).
6. **Hook bounds.** Each hook of part 6.3 keeps its present answer on a missing file, an unreadable file, a symlink, a file of mode 0644 or 0640 (including a file whose path is replaced between a path check and the open, so that only the descriptor's mode can catch it), an oversized file and a file that fails `check`, within its time bound. The four private writes of part 6.3 are checked on each of those paths and with a valid file: the quota marker, the heavy-job event and the compaction mark are not written on an error path, the afk stop hook's session mark is, and with a valid file each is written exactly as at the baseline.
7. **Relocation.** Convert, change a value, then move the data root with `data_location.py preview` and `apply`: every getter in the new root returns the same answers, and `rollback` to the latest settings backup and to the conversion `host.md` backup in the new root each yields the answers its preview states. A settings file of mode 0644 or 0640, one changed to such a mode after the preview, a symlinked one, and one replaced by another entry type, each holding `reviews.auto_merge` on, make `apply` refuse with `settings file refused: file` and leave both roots unchanged, so the effective answer (off) is the same before and after. A concurrent write: a settings writer started while `apply` holds the source lock (between the copy and the pointer publication) refuses as busy and leaves both roots unchanged, so the destination never carries an older value than the source's last confirmed write; a writer that took the old root's lock before `apply` makes `apply` refuse (lock busy, or `source changed during copy`); and a writer that resolved the old root before the move refuses with `data root moved`.
8. **Pillar A, both orders.** On one fixture machine, convert the settings and then the decision matrix, and the other way round: `matrix_setup.py discover` reports the same installs, reach and quota installs in both orders and from the same settings snapshot as the getters. Stale previews, both orders: a matrix preview, then a settings write that changes `agents`, `reach` or `quota_probe`, then the matrix `apply`, refuses with `preview stale`; on a never-converted install, a settings conversion preview, then `matrix_setup.py migrate` (the Pillar A writer that rewrites `host.md`), then the conversion's apply, refuses with `preview stale`. Pillar A's `apply` writes only `decision-matrix.json` (its part J2), which no settings token binds, so a settings preview, then a matrix `apply`, then the settings apply, succeeds, and both writes stand.

### 8.4 Update note and migration step

`skills/update/references/upgrades.json` gains `0.4.0/machine-settings`: "Machine settings can now live in `machine-settings.json`. Run `/setup` to convert them: conversion moves those sections out of `host.md`, with a backup, and older plugin versions on this machine then read them as not set up, so update every host first. After conversion, edits to those sections in `host.md` have no effect; change them through `/setup`. Until you convert, the plugin reads `host.md` as before." Action: may. `upgrade_state.py` gains a `machine-settings` step: open while the install is not converted and any area is `legacy`, done once converted. Its `afk`, `afk-decisions` and `afk-section` steps read the `afk` area through the getter once converted.

## 9. Privacy and rule text

No new data is stored and no field is added: each key holds what its section holds today, in the same data root, owner-only, never sent anywhere by the plugin. The marker holds a date. The backups hold copies of the settings file and of the whole `host.md` (prose included), mode 0600, at most 5 of each. The settings file and the backups are never an event field and never leave the machine through the plugin.

`settings_setup.py show` and every preview of parts 7 and 8 (conversion, update, rollback) print values, including paths and labels, as today's setup previews do (the quota and sandbox previews already print their paths). Where they print decides who sees them, as `PRIVACY.md` already says of setup output and the instruction check: run by the agent, or pasted into an agent session, their output enters the host's model context and is processed by its provider under that provider's policy; run in the user's own terminal outside an agent session, it stays local. `setup` therefore says so before it runs any of them in the agent session, and offers the terminal command instead. Settings diagnostics carry class words only, and output that prints bounded values today prints no more (part 5); a test asserts that the settings diagnostics on every fixture hold no value, path or label of the fixture.

### 9.1 `CLAUDE.md` rule texts that name the host config

These texts name "the canonical host config", a `host.md` section or a line form, and need rewording to "the canonical machine settings (`machine-settings.json` under the data root once the install has converted, else the `host.md` section)", and to say that on a converted install a missing, unreadable or invalid settings file means off and that `host.md` is not read for these keys. This spec does not reword them; the owner approves the new wording with pull request 3 (part 10), before it merges.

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
| Opening paragraphs (agent scan) | The scan stores its results in the settings file's `agents` area once converted, or in `host.md` before |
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
| What the plugin stores on your machine | Add `machine-settings.json` and its backups (copies of the settings file and of the whole `host.md`); `## Review posting` and `## Setup features` live there once converted; setup and `show` output in an agent session enters the host's model context (part 9) |
| Auto-merge | The location of the user-scope value |
| afk lease and log | The location of the guards and the other afk settings |

## 10. Plan of pull requests

Each pull request carries its tests, runs the test modules `select_tests.py` lists and `check-references.py`, and states the behaviour it may change. All but the last touch scripts or instruction files, so each needs a code review and a security review by another family; each updates in the same pull request every product and privacy surface its user-visible change touches ([CLAUDE.md](../../CLAUDE.md) "Versions"). `select_tests.py` selects tests; it does not prove the consumer inventory complete, which AC1's test does.

1. **Dark reader.** `settings.py` in legacy-only mode (part 5), with `check`, the marker rule, the source states, the boundary and view checks that decide `not converted` (part 8.1), every typed getter and view, the legacy reader per area moved from today's readers, the `data_root` descriptor-stat helper, the CI copy group, the fixtures and the parity proofs of part 8.3 (items 1, 2, 3 and 5, with a test-placed file through the test-only injection). No reader calls it yet. Behaviour change: none.
2. **Readers move, area by area.** The current reader functions become wrappers over the getters, in independent groups so each can merge alone. `settings.py` stays in legacy-only mode, so every reader and hook still reads `host.md` only, as the current `CLAUDE.md` text says; the legacy-only test of part 5 lands with 2a.
   - 2a: `delegation`, `agent_snapshot` (`agent_processes.py` in `scripts`, `setup`, `delegate` and `status`, and `pause.py` in `checks` and `delegate`), `project_progress` (with the `status` copy), `compaction_stop`, `setup_features`, `instruction_check`, `heavy_jobs` (limits, gate, load guard) and their hooks (`auto_gate_hook.py`, `heavy_gate_hook.py`, `compact_stop_hook.py`), and the `session_start.py` delegation reads;
   - 2b: `quota_probe` (all four views, with the `tidy` and `update` copies, and `checkup.py` `quota_config`), `sandbox`, `delegate_environment`, `afk` (the pair, with the lease digest test, `project_progress.py` `user_away` and the `upgrade_state.py` afk steps), `quota_limit_hook.py`, `afk_stop_hook.py` and `delegate_env.py`;
   - 2c: `agents`, `reach`, `review_posting`, `reviews`, through `review_config.py`, `run_choice.py`, `review_limits.py` (all copies), `review_route.py`, `ledger.py` `rework_limit`, `brief_check.py`, `session_start.py`, `matrix_setup.py inventory_rows`, `auto_merge.py`, `merge_check.py`, and doctor's heading check and `effective_limits` in `checkup.py`. These scripts are the ones Pillar A's pull request 2 changes, so 2c starts after Pillar A's pull request 2 merges and rebases on it.
   The state-matrix and hook-bound tests (items 4 and 6, through the test-only injection) land with each group. Behaviour change: none.
3. **Rule text.** The `CLAUDE.md` rewording of part 9.1, approved by the owner before it merges, with the `PRIVACY.md` sections of part 9.2 written for the new location. No code that reads or writes the settings file outside tests lands before this merges.
4. **Activation: writers and conversion.** Only after pull request 3, all of 2, and the Pillar A integration below have merged. Turns legacy-only mode off. `settings_setup.py` (convert, set, preview, apply, rollback, show, check), each setup writer of part 7 on the JSON path (including `matrix_setup.py migrate`'s instruction-check value), the conversion offer in `setup`, doctor's states and classes in `checkup.py` and `skills/setup/references/check.md`, the `upgrades.json` note and the `upgrade_state.py` step. `skills/setup/scripts/data_location.py`: adds `machine-settings.json` to its copied root files (`FILES`), together with Pillar A's `decision-matrix.json` (whichever of this pull request and Pillar A's pull request 4 merges first adds both names, and the other keeps them; Pillar A's own root backups `decision-matrix.json.bak-<timestamp>` are for Pillar A's pull request 4 to settle), and makes `apply` take the source data root lock of part 7 before its final inventory and hold it until the pointer is published. `apply` also refuses a settings file the reader would refuse (part 8.2, "Relocation"). Tests: fault injection on conversion, update and both rollbacks (a crash before and after each rename, between the settings file and `host.md`, a `host.md` edited after the preview, a concurrent `setup`), the relocation and concurrent-write tests (part 8.3, item 7), the stale-preview tests (item 8). Behaviour change: setup offers conversion, which after the user's yes writes `machine-settings.json` and moves the converted sections out of `host.md`, with backups.
5. **Docs.** After Pillar A's pull request 3, which also changes `host-template.md`. `skills/delegate/references/host-template.md` keeps only prose sections and points to the settings file (a new install starts prose-only; an existing install keeps its sections until it converts); the setup and delegate help pages, `skills/help/references/map.md`, `tips.md`, `troubleshooting.md`, `README.md` setup table, `docs/how-it-compares.md` and the `docs/diagrams/` sources where they name a `host.md` section; pointers in `decision-matrix.md` that say an install is "recorded in `host.md`". A docs-only pull request when it touches no instruction file; otherwise code and security.
6. **Retire the legacy reader.** In the release after 0.4.0 (part 8.2).

**Pillar A integration.** Pillar A's discovery (`matrix_setup.py discover`, its pull request 4) takes installs, reach and quota installs from `host.md` ([decision-matrix.md](decision-matrix.md) parts D1 and I2), and its preview token binds the matrix bytes and the `host.md` digest (part I2, step 5). Whichever of this spec's pull requests 2b and 2c and Pillar A's pull request 4 merges last (the wiring needs the `quota_probe` views of 2b as well as the getters of 2c): wires those three inputs, and `decision_matrix.py`'s installs inventory, to `settings.agents()`, `settings.reach()` and `settings.quota_probe(inventory=True)` from one `load()` snapshot; and adds to Pillar A's preview token the digest of the effective answers of that snapshot that discovery and the matrix depend on (`agents`, `reach`, and `quota_probe` in its inventory, executable and weekly-floor views; weekly floors stay on the executable view, not the discovery view), recomputed at `apply`. This spec's writer token already binds `host.md` (part 7). Both get the tests of part 8.3, item 8. Pull request 4 here waits on that wiring.

## 11. Acceptance criteria

- [ ] AC1 Every key of part 3 has one typed getter in `settings.py`, and every reader and consumer of part 3 answers through it: a test lists every module that reads `host.md` (`read_data("host.md"` or a `host_text` helper) and fails while any of them, outside `settings.py`, parses a moved section; and the consumer list of part 3 is asserted with each distinct view (both snapshot readers, quota's four views, afk's pair and `user_away`, the review limits in `review_route.py`, `ledger.py` and `brief_check.py`, doctor's headings, `effective_limits` with provenance, `quota_config`, `agents_evidence` and `sandbox_evidence`, `matrix_setup.py show`'s `allowed_models` and `posting_summary`, the `upgrade_state.py` afk steps, and the `status`, `tidy` and `update` copies), not only the named wrappers.
- [ ] AC2 In state `legacy`, every getter returns the baseline reader's answer or exception class (baseline `e5cec10ec54d2daccfdc0655384c5fe80c1fb515`), for each of today's views, over every fixture, refusal fixtures included, including `Fix-now cap: 1001`, a quota agent without a confirmed executable, 65 `Heavy command` lines, afk retired lines and the snapshot fence case (part 8.3, item 1).
- [ ] AC3 After `convert`, every getter in state `settings` returns the legacy answer over every converting fixture and view, and `host.md` holds the marker, no moved section and every other line unchanged; every refusal fixture (rejected, ambiguous, views, size) prints `not converted: <area> <class>`, writes nothing and leaves `host.md` byte-identical (item 2).
- [ ] AC4 Conversion keeps the afk settings digest and notices, and a live lease started before conversion continues after it (item 3).
- [ ] AC5 Each source state of part 5 and each `check` class has a test; on a converted install a missing, invalid or unsupported file, an area absent from the file, or a lost `host.md` or marker never turns an opt-in or consent key on, and a moved section written back into `host.md` (on or off) changes no answer and is reported as `stale section` (item 4); the baseline readers on a converted `host.md` answer every opt-in and consent key off (item 5); doctor shows the class only.
- [ ] AC6 Each hook of part 6.3 keeps its present fail-closed answer on a missing, unreadable, unsafe (including mode 0644 on the descriptor read), oversized or invalid file, within its time bound, and adds no write or output: the quota marker, the heavy-job event, the compaction mark and the afk session mark keep the baseline's order and conditions on every path (item 6).
- [ ] AC7 Every write is one transaction under the data root lock, with one preview whose token covers every byte it writes, and no write without a matching token: conversion backs up `host.md` and any existing settings file, writes the settings file, then `host.md` with the marker; an update backs up the settings file and never reads or writes `host.md`; rollback shows the answers it restores, names first every consent key it would turn on, backs up what it replaces and refuses without a valid target; declining conversion leads to the step's own `host.md` preview and yes, only on an install never converted. A crash at any step leaves each file old or new, and never an area answered from `host.md` after conversion.
- [ ] AC8 `## Assignment matrix`, the retired sections (including `## Project settings` and `## Project labels`) and the prose sections are neither read, moved nor written by `settings.py`.
- [ ] AC9 The `CLAUDE.md` texts of part 9.1 are reworded with the owner's approval and the `PRIVACY.md` sections of part 9.2 updated before pull request 4 turns the JSON read path on; until then a test shows that no reader or hook opens the settings file.
- [ ] AC10 `settings.py` copies are byte-identical (CI copy group), and only setup scripts import its write helper.
- [ ] AC11 The settings file and the backups are mode exactly 0600; a file with any group or other bit is class `file`, judged on the `fstat` of the descriptor read (tested with 0644, 0640 and a swap between check and open); diagnostics on every fixture hold no value, path or label.
- [ ] AC12 A data-root move keeps every effective setting and every rollback target (item 7), and refuses a settings file the reader would refuse (mode other than 0600, wrong owner or type, symlink), also when the mode changes after the preview; `apply` holds the source lock through pointer publication, and a concurrent settings write never leaves the destination older than the source's last confirmed write; Pillar A's discovery reads the same snapshot in both migration orders, and a stale Pillar A or settings preview refuses in both orders, while a JSON-only Pillar A `apply` leaves a settings preview valid (item 8).

## 12. Tests

- `tests/test_settings_schema.py`: one test per `check` class; bounds at and just outside each limit; values with no upper bound (`fix_now_cap` 1001, 65 heavy commands); repeated keys; closed objects; the delegate environment's reserved and unapproved sensitive names; a symlinked, foreign-owned, mode 0644, mode 0640, swapped and oversized file.
- `tests/test_settings_parity.py`: the legacy and conversion parity proofs, the refusal fixtures, the afk digest and notices, and the older-reader check, over `tests/fixtures/settings/`, against the baseline readers (kept as a frozen copy in the test fixtures for the length of the migration).
- `tests/test_settings_states.py`: every state of part 5 per area, the cases of part 8.3 item 4 for every consent key, the legacy-only mode test, stale sections, class-only settings diagnostics, and metrics `purge` leaving the backups.
- `tests/test_settings_hooks.py`: each hook of part 6.3 against the error files of AC6, with its time bound.
- `tests/test_settings_setup.py`: preview tokens over whole transactions, stale previews, conversion, update and both rollbacks as separate cases, the declined-conversion path with its own `host.md` preview, a conversion crash between the two writes, the rollback preview naming the consent keys it turns on, backups, fault injection, and the relocation and concurrent-write tests of part 8.3 item 7.
- `tests/test_data_root.py` (which holds today's `data_location.py` tests) gains the source-lock, concurrent-write and refused-file cases; `tests/test_matrix_setup.py` (Pillar A's) gains the both-orders discovery and stale-preview tests of part 8.3 item 8 in the pull request that wires them (part 10).
- Existing reader tests (`test_delegation_mode`, `test_quota_probe`, `test_heavy_gate`, `test_heavy_run`, `test_load_guard_setup`, `test_shared_sandbox`, `test_sandbox_setup`, `test_afk`, `test_compact_stop_hook`, `test_agent_processes`, `test_project_progress`, `test_setup_features`, `test_agent_scan`, and the others `select_tests.py` lists) keep passing unchanged against the wrappers in state `legacy`, and gain a state `settings` variant where they test a parsed value.

## 13. Open questions

For the owner:

- **Q1 A section too large to keep.** The settings file's cap is 256 KiB, the cap under which today's readers read `host.md`, so every accepted section fits as text; but JSON escaping can make a section just under the cap larger than it. No real configuration comes near this. Proposal: `convert` refuses with `not converted: <area> size`, as for any other section it cannot keep (part 8.1; S6 already limits parity to what conversion accepts), and the user shortens it through `/setup <feature>`. The owner decides whether that is acceptable or whether the cap should be larger.
- **Q2 Project progress under an older plugin.** E5 accepts that an older plugin reads a converted `host.md` as not set up. For every opt-in and consent key that means off, but project progress is on by default, so an older plugin reads it on even when the user turned it off in the settings file (also Routing `on` and Delegation mode `suggest`, which are not consents). Proposal: accept it as part of "no mixed-version support", with the update note's advice to update every host before converting. The alternative is to leave a `## Project progress` section with the user's value in `host.md`, which E5's one-source rule would then have to except.

The owner's part beyond these is the approval of the `CLAUDE.md` wording with pull request 3 (part 9.1), which this spec names but does not write. The defaults S1 to S7 and the choices of parts 4.3, 5, 7 and 8 (one conversion per machine with a marker in `host.md`, a section in a converted `host.md` read by nothing and reported stale, rollback as the only way back, the writer's conversion question on a never-converted install, refusing the whole conversion while any area is outside parity, relocation refusing a file the reader refuses) are settled here and open to review.
