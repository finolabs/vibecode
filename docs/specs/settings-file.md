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
- **S2 Values, not text.** Each key holds the value today's reader produces after parsing (a boolean, an integer, a list), never the Markdown line. Where today's reader keeps free text (a reach note, an allowed-models cell), the key keeps that text.
- **S3 Absence means absence.** An area object that is absent means the section is absent; a key that is absent means the line is absent. The typed getter then answers exactly as today's reader answers for a missing section or line. This keeps every default and every fail-closed answer in one place: the getter.
- **S4 No new override.** `ORCHESTRATION_HOST_CONFIG` keeps naming a Markdown file and keeps its present meaning (non-consent settings only, read by `mode.py` and `checkup.py` through the legacy reader). No variable redirects the JSON file. Each `FNL_*=off` switch keeps its precedence over the file.

## 3. Inventory

Every section of the canonical `host.md` that a script parses today, with its reader, writer, fail-closed behaviour and its place in the new file. Paths are repository paths; a script with byte-identical copies is named by its `scripts/` copy or by its one owning skill. "Agent edit" means no script writes the section: the user or the agent edits it by hand.

| Key or keys | Today's section | Reader(s) | Writer | Fail-closed behaviour today | New JSON path |
| --- | --- | --- | --- | --- | --- |
| Delegation mode (`manual`, `suggest`, `auto`) | `## Delegation mode` (bare body) | `scripts/mode.py` `effective`; `auto_gate_hook.py` through it | `scripts/mode.py` `main` (`set`) | Missing or invalid: `suggest`; `FNL_DELEGATION_MODE` wins | `delegation.mode` |
| Routing (`on`, `off`) | `## Routing` (bare body) | `mode.py` `effective` | `mode.py` `main` | Missing or invalid: `on`; `FNL_ROUTING` wins | `delegation.routing` |
| Auto gate (`on`, `off`) | `## Auto gate` (bare body) | `mode.py` `effective`; `auto_gate_hook.py` | `mode.py` `main` | Missing or invalid: `off`; `FNL_AUTO_GATE=off` wins; hook allows on any error | `delegation.auto_gate` |
| Coordinator line and the five-column agents table | `## Agents on this machine` | `scripts/review_config.py` `machine_families`; `scripts/run_choice.py` `coordinator`; `scripts/session_start.py` `present_families`; `skills/setup/scripts/checkup.py`; `skills/setup/scripts/matrix_setup.py` `inventory_rows` | `skills/setup/scripts/agent_scan.py` `main` | Missing: no family present, no coordinator; duplicate or malformed row: empty sets (`machine_families`), `ValueError` (`inventory_rows`) | `agents.coordinator`, `agents.inventory.<family>` |
| Reach per coordinator and delegate | `## Coordinators and reach` (table) | `run_choice.py` `unreachable` | none (agent edit; `/setup scan` prefills a suggestion) | Missing, malformed or unknown coordinator: excludes nothing | `reach.<coordinator>.<delegate>` |
| Approved environment names per family | `## Delegate environment` | `scripts/delegate_env.py` `parse_section` | agent edit (sensitive names only after a setup yes) | Missing: no names; duplicate section or unterminated comment: `ValueError` (refused run) | `delegate_environment.<family>` |
| Posting state per family | `## Review posting` | `review_config.py` `read_posting` | agent edit | Any malformed line or future date: empty result | `review_posting.<family>` |
| Rework limit (2..4), Fix-now cap (0 or more) | `## Reviews` | `scripts/review_limits.py` | agent edit (`/setup delegation` asks the limit) | Missing or out of bounds: 2 and 5 | `reviews.rework_limit`, `reviews.fix_now_cap` |
| Same-family security fallback | `## Reviews` | `review_config.py` `security_fallback`; `skills/review-gate/scripts/merge_check.py` | `/setup roles` (agent edit under its preview) | `no`, malformed, duplicate or future date: off | `reviews.same_family_security_fallback` |
| Auto-merge (user scope) | `## Reviews` | `review_config.py` `auto_merge`; `skills/review-gate/scripts/auto_merge.py` `effective`; `merge_check.py` | `/setup auto-merge` (agent edit under its preview) | `off`, malformed, duplicate or future date: off; an approved project value overrides | `reviews.auto_merge` |
| Quota probe, Date, Agents, Executable, Resolved, Resolved digest, Interpreter, Claude config, Codex home, Weekly floor | `## Quota probe` | `scripts/quota_probe.py` `section`, `canonical_config`, `config`, `weekly_floors`; `quota_limit_hook.py` through `config`; `session_start.py` through `quota_state` | `skills/setup/scripts/quota_setup.py` `apply` | Any invalid key, count or path: probe off (no reading, no marker); invalid floor: no floor | `quota_probe` |
| Load limit, Memory minimum GB, Memory window seconds, Swap-out limit MB per second, Wait cap minutes, Max job minutes | `## Heavy jobs` | `skills/checks/scripts/host_limits.py` `heavy_limits`; `skills/checks/scripts/heavy_run.py` `limits` | agent edit | A missing or out-of-bounds value takes its default | `heavy_jobs.limits` |
| Heavy-job gate, Heavy command | `## Heavy jobs` | `scripts/heavy_gate_hook.py` `gate_on` | `skills/setup/scripts/heavy_gate_setup.py` `apply` | Any error, unreadable pattern or missing config: gate allows | `heavy_jobs.gate` |
| Load guard, Load guard limit, Load guard minutes | `## Heavy jobs` | `scripts/load_guard_config.py` `reading`, `configuration` | `skills/setup/scripts/load_guard_setup.py` `main` | Off unless exactly `- Load guard: on`; invalid number or duplicate: off | `heavy_jobs.load_guard` |
| Shared sandbox, srt, Network, Extra writable, Extra read-denied, Antigravity desktop | `## Sandbox` | `scripts/sandbox_policy.py` `reading`, `configuration`, `prepare` | `skills/setup/scripts/sandbox_setup.py` `apply` | Malformed section, refused host or path: off (`reading` returns none); while on, a covered run never starts without `srt` | `sandbox` |
| Hosts, Lease hours (1..24), Quota floor percent (0..100), Third-party instructions, Default branch, Excerpts leave the machine | `## afk` | `skills/delegate/scripts/afk.py` `read_settings`, `settings` (a digest of the parsed settings binds the lease); `afk_stop_hook.py` through `lease_over` | `skills/setup/scripts/afk_setup.py` `apply` | Missing section: no lease can start; invalid line: `ValueError`, every `check` denies | `afk` |
| Snapshot | `## Agent snapshot` | `scripts/agent_processes.py` `enabled` | `agent_processes.py` `configure` | Off unless exactly `- Snapshot: on`; any error: off | `agent_snapshot.enabled` |
| Project progress | `## Project progress` | `scripts/project_progress.py` `config` | `project_progress.py` `configure` | Section absent and host config readable: on; malformed: off; `FNL_PROGRESS=off` wins | `project_progress.enabled` |
| Enabled, Limit bytes (50,000..20,000,000) | `## Compaction stop` | `scripts/compact_stop_hook.py` `limit_bytes` (Antigravity) | `skills/setup/scripts/compact_stop_setup.py` `apply` | Not exactly `Enabled: yes` with one valid limit, or a duplicate section: off (the turn is allowed) | `compaction_stop` |
| Declined features | `## Setup features` | `skills/setup/scripts/setup_features.py` | `setup_features.py` `main` | Malformed record: refuses to update, keeps foreign lines | `setup_features.declined` |
| Instruction check | `## Instruction check` | `checkup.py` `instruction_consent` | agent edit under `/setup` | Not exactly one `- Instruction check: on` line in one section: off | `instruction_check` |

**Excluded.**

- `## Assignment matrix` moves to `decision-matrix.json` under Pillar A ([decision-matrix.md](decision-matrix.md) part J). This spec neither reads nor converts it.
- Retired sections (`## Agent roles`, `## Agent levels`, `## Route judgment`, `## Checks`, `## Autopilot`, `## Limits`) stay in `host.md`, read as today only by `upgrade_state.py`, `checkup.py` and `matrix_setup.py migrate`. They are not converted.
- Prose sections stay in `host.md` and no script parses them: Machine rules, Effort preference (Pillar A converts it to explicit cells, its part P6), Briefs folder, Dispatch marker, Claude Code, Codex, Antigravity and ZCode.

**Shared helpers today.** `data_root.py` `read_data` and `atomic_write`; `review_config.section`; `assignments.headings`; `load_guard_config.heavy_jobs`; `project_progress.host_section`; `quota_probe.section`; `compact_setup.py` `read_target` and `write_target`. The legacy reader of part 6 absorbs the section splitters; `data_root.py` stays the file layer.

## 4. Schema

Location `<data root>/machine-settings.json`, owner-only (mode 0600), at most 64 KiB, UTF-8 JSON with no repeated key (the reader refuses one, as `quota_probe` does). Every object is closed: an unknown key is a refusal (part 5). Dates are `YYYY-MM-DD`, real and not in the future where today's reader checks that.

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
| `agents.inventory.<family>` | object: `present` (`"yes"`, `"no"`, `"unverified"`), `version` (string, at most 64), `allowed_models` (string, at most 512, the cell's text), `checked` (date or `"unverified"`) | family absent: not recorded |
| `reach.<coordinator>.<delegate>` | object: `state` (`"yes"`, `"no"`, `"unverified"`), `note` (string, at most 200, may be empty) | absent: excludes nothing |
| `delegate_environment.<family>` | array of at most 32 objects: `name` (`^[A-Z][A-Z0-9_]{0,63}$`, unique), `approved` (boolean, only for a sensitive name); plus `codex_home_row` (boolean) for `codex` only, the legacy `- codex: CODEX_HOME` row that `parse_section` reports | empty |
| `review_posting.<family>` | object: `state` (`"yes"`, `"no"`, `"unverified"`), `checked` (date) | family absent |
| `reviews.rework_limit` | integer 2..4 | 2 |
| `reviews.fix_now_cap` | integer 0 or more, at most 1,000 | 5 |
| `reviews.same_family_security_fallback` | object: `value` (`"yes"`, `"no"`), `date` | off |
| `reviews.auto_merge` | object: `value` (`"on"`, `"off"`), `date` | off |
| `quota_probe.enabled` | boolean | false (probe off) |
| `quota_probe.date` | date | absent |
| `quota_probe.agents` | array of family words, unique, in recorded order | required when enabled |
| `quota_probe.programs.<agent>` | object: `executable`, `resolved` (absolute paths), `resolved_digest` (hex), `interpreter` (absolute path, optional) | required per agent as today |
| `quota_probe.claude_configs` | array of at most 4 objects `label`, `folder` (absolute) | none |
| `quota_probe.codex_homes` | array of at most 4 objects `label`, `folder` (absolute); `default` names exactly the default home | none (default home only) |
| `quota_probe.weekly_floors` | object `"<family>/<label>"` to integer 10..95 | none |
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

## 5. Source states and refusal

`settings.py` decides the source once per call, per area, and reports it as `source=<state>` in `show` and doctor:

| State | When | Answer for the area |
| --- | --- | --- |
| `settings` | The file passes `check`, and the area's `host.md` section is absent or its normalized digest equals `source.legacy.<area>` (or the area was never converted and the section is absent) | The file, through the typed getter |
| `legacy` | No file | The legacy reader: today's answer exactly (part 6.2) |
| `legacy-newer` | The file passes `check`, and the area's `host.md` section exists with a digest that differs from `source.legacy.<area>`, or exists while `source.legacy.<area>` is absent (an older plugin version or a hand edit wrote it after conversion) | The legacy reader, with `settings stale: <area> changed in host.md after conversion` once; doctor offers to convert that area again |
| `invalid` | The file fails `check` | The legacy reader when `host.md` holds the area's section, with `settings invalid: <class>` once. Without one: the area's answer for a missing section, which is today's answer for an unreadable host config (off, defaults or "afk setup is missing") |
| `unsupported` | The file's `schema` is larger than this version knows | As `invalid`, with `settings written by a newer version; update the plugin` |
| `none` | Neither file nor section | The area's answer for a missing section, as today |

Which wins: the file wins only in state `settings`; `host.md` wins when the file is missing, broken, newer or older than a later `host.md` edit. An invalid or newer file never widens an answer: for every opt-in area the fallback is either the user's confirmed `host.md` section or off.

`check` fails, with one fixed class word, on: `json` (invalid JSON), `repeat` (a repeated key), `size` (over 64 KiB), `unknown-key`, `type`, `bound` (a value outside its bounds), `date` (a malformed or future date where the getter checks it), `count` (more items than the cap: installs, folders, patterns, names), `path` (a relative path, or a quota or sandbox path that today's reader refuses), `required` (a key today's reader requires once an area is on, such as `sandbox.srt` or `compaction_stop.limit_bytes`), `file` (a symlink, not a regular file, not owned by the user, or group- or world-writable). Class words never repeat the rejected text. Doctor shows the class with the fix `/setup <feature>`.

`check` validates the whole file, but a reader only answers from its own area: an invalid file is refused as a whole (state `invalid` for every area), so one damaged area cannot leave another area half-read.

## 6. One reader module

### 6.1 `settings.py`

One module, `scripts/settings.py`, copied byte-identical into every skill folder whose scripts read a moved key (today: `delegate`, `setup`, `checks`, `review-gate`, `handoff`, and any other folder `select_tests.py` finds importing a reader), as one new CI copy group in `.github/workflows/validate.yml` and `tests/test_shared_copies.py`. It holds:

- `load()`: reads `machine-settings.json` through `data_root.read_data` (no-follow, owner-checked, size cap) and `host.md` the same way, parses JSON with a hook that refuses repeated keys, runs `check`, and returns a snapshot with the per-area state. Pure apart from those two reads; no write, no process, no network.
- One typed getter per area: `delegation()`, `agents()`, `reach()`, `delegate_environment(family)`, `review_posting()`, `reviews()`, `quota_probe()`, `heavy_limits()`, `heavy_gate()`, `load_guard()`, `sandbox()`, `afk()`, `agent_snapshot()`, `project_progress()`, `compaction_stop()`, `setup_features()`, `instruction_check()`. Each returns exactly the value and the exception class the current reader returns, so callers change one call and nothing else.
- `check(raw)`, `state(area)` and `show()` for doctor.
- The write helper of part 7, called only by setup scripts (a test refuses an import of it anywhere else).

The current reader functions stay as thin wrappers that call the getter, so their callers and tests do not move in the same pull request.

### 6.2 The legacy reader

Inside `settings.py`, one function per area parses today's `host.md` section with today's grammar, moved from the current reader without change, including today's quirks: `heavy_gate_hook.gate_on` and `host_limits.heavy_limits` keep reading a section inside a code fence, and a later `Heavy-job gate:` line keeps winning over an earlier one. Fixing a quirk is not part of this spec; it ends at the retire step, when the legacy reader goes. Section splitting moves into one shared splitter only where the area's own fence and comment rules already agree; the others keep their splitter until retirement.

The normalized section digest of part 4.1 is the SHA-256 of the lines the area's legacy reader reads (after that reader's own comment and fence rules), each stripped of trailing white space, joined with `\n`, with leading and trailing blank lines removed.

### 6.3 Hooks: time bounds and fail-closed answers

Hooks that read a moved key: `session_start.py` (Claude Code and Codex; `agents`, `quota_probe`), `auto_gate_hook.py` (`delegation`), `quota_limit_hook.py` (`quota_probe`), `afk_stop_hook.py` and `afk_permit_hook.py` (through `afk.py`; `afk`), `heavy_gate_hook.py` (`heavy_jobs.gate`), `compact_stop_hook.py` (Antigravity; `compaction_stop`). `delegate_env.py` reads `sandbox`, `heavy_jobs.load_guard` and `delegate_environment` at each dispatch; it is not a hook but follows the same rule. The run-name gate reads no host config and no settings file, as today.

Each hook:

- imports only `settings.py` and `data_root.py` for this read, inside its existing time bound (for example the heavy-job gate's 2 seconds, the afk hooks' 5 seconds); the two bounded file reads and one JSON parse of at most 64 KiB fit well inside it;
- reads only its own area through its getter and keeps its present answer on every error: any exception from `load()` or the getter is the error path the hook already has (allow, print nothing, or off);
- never writes the settings file, never prints a class word into the model context beyond what it prints today, and records no new metrics field.

The quota fallback evidence (`quota_probe.py`, "taken after the config last changed") uses the later of the modification times of `host.md` and `machine-settings.json` in state `settings`, so a change to either file makes earlier readings too old, as a `host.md` change does today.

## 7. Writers

Each setup script that writes a moved area today writes JSON instead: `mode.py` (`set`), `agent_scan.py`, `quota_setup.py`, `heavy_gate_setup.py`, `load_guard_setup.py`, `sandbox_setup.py`, `afk_setup.py`, `agent_processes.py configure`, `project_progress.py configure`, `compact_stop_setup.py` and `setup_features.py`. Areas that are agent edits today (reach, delegate environment, review posting, `## Reviews`, instruction check) get a writer in `settings_setup.py set <area>` so the user never hand-edits JSON; the agent proposes the value and the script previews and writes it. Each write:

1. takes the `setup` lock;
2. reads the current file and `host.md`, builds the new bytes with only that area changed, and runs `check` on them;
3. shows a preview whose token is the SHA-256 of the new bytes together with the digests of the current file and of `host.md`; a feature that already keeps a private preview (compaction stop, heavy-job gate, sandbox) binds that token in it;
4. writes only after the user's explicit yes with a matching token (`preview stale` otherwise), keeping a backup `machine-settings.json.bak-<timestamp>` (at most 5, mode 0600) and writing through `data_root.atomic_write` (temporary file, flush, rename), so a crash leaves the old file or the new one, each valid.

By state:

- **`settings`:** the writer changes the JSON area only. `host.md` is not touched.
- **`legacy` or `none` (no file yet):** the writer first offers conversion (part 8.1) in the same preview, showing the converted file with the change applied. With a yes it writes the file; with a no it writes `host.md` as today, so declining conversion never blocks a setup step.
- **`invalid` or `unsupported`:** the writer refuses with the class and points to `/setup doctor`; it never overwrites a file it cannot read.

Hosts' own files that a setup step also edits (a Claude Code `settings.json` hook group, the Antigravity hooks file) keep their present installers, dry runs and backups unchanged.

## 8. Migration and parity

### 8.1 Conversion

`settings_setup.py convert`, offered by the first `setup` or `update` (through `setup`, as [decision-matrix.md](decision-matrix.md) part I1 says for writer authority) after the change, and by doctor. It reads each area with the legacy reader and writes each area whose section is present and accepted, with `source.legacy.<area>` set to the section's digest. It reads no live quota, runs no program and changes no hook.

**What cannot convert.** A section the legacy reader rejects (a malformed `## afk`, an invalid `## Quota probe`, a duplicate section) has today's fail-closed answer, which a value in the file could not reproduce without guessing. `convert` lists each as `not converted: <area> <class>` and writes nothing, so there is never a half-converted file. The user fixes the section through `/setup <feature>`, or accepts the listed loss explicitly (`--accept <area>`), which leaves that area absent in the file with `source.legacy.<area>` recording the rejected section's digest; the getter then answers as for a missing section. For every opt-in area that answer is off, as today.

**Write.** `convert` writes only `machine-settings.json`, by the procedure of part 7. It never edits `host.md`: the sections stay, so an older plugin version on this machine, or a host whose plugin has not updated, keeps reading them, and the new reader ignores them while their digests match.

**Under an afk lease.** Conversion keeps the afk settings digest (part 4.2), so a live lease continues. If the computed digest differed, `convert` would refuse with `afk digest changed` and write nothing; the parity test makes that case unreachable.

### 8.2 Activation, rollback and retirement

- **Activation** is per machine: a valid file in state `settings`. No code path writes the file before the writer pull request (part 10, pull request 4).
- **Rollback:** `settings_setup.py rollback`, with a preview and a yes, either restores a backup that passes `check` (published atomically, the current file first copied to a new backup) or removes the file while `host.md` still holds the converted sections (state `legacy` again). With neither available it refuses with `no rollback target`.
- **Retirement** (a later release, not 0.4.0): `settings_setup.py retire-legacy` removes the converted sections from `host.md` with a preview, a yes and a backup of `host.md`, written atomically, offered only in state `settings` for every converted area. It also removes the legacy reader functions and their quirks from `settings.py`, and the thin reader wrappers. Until then doctor reports a leftover section beside a matching file as information, not as a fault.

### 8.3 Parity proof

Fixture host configs under `tests/fixtures/settings/` cover, per area: the template's values, every key at a bound and just outside it, each absent line, an absent section, a duplicate line or section, a malformed date, a future date, a fenced copy of the section, an HTML comment, and the quirks of part 6.2. For each fixture and each getter:

1. **Legacy parity.** In state `legacy`, the getter returns the same value, or raises the same exception class, as the current reader at the pinned baseline commit.
2. **Conversion parity.** `convert` on the fixture, then the getter in state `settings`, returns the same answer as the legacy reader. A fixture the legacy reader rejects must produce `not converted`, never a file.
3. **afk lease digest.** For every afk fixture, `afk.digest` of the getter's settings equals the digest from `host.md`.
4. **State matrix.** Each state of part 5 has a test per area, including `legacy-newer` after a hand edit, and `invalid` and `unsupported` with and without the legacy section; no opt-in area answers "on" from an `invalid` or `unsupported` file.
5. **Hook bounds.** Each hook of part 6.3 keeps its present answer on a missing file, an unreadable file, a symlink, an oversized file and a file that fails `check`, within its time bound.

### 8.4 Update note and migration step

`skills/update/references/upgrades.json` gains `0.4.0/machine-settings`: "Machine settings can now live in `machine-settings.json`. Run `/setup` to convert them; until then the plugin reads `host.md` as before." Action: may. `upgrade_state.py` gains a `machine-settings` step: open while the state is `legacy` for any area with a section, done when every present section is in state `settings`.

## 9. Privacy and rule text

No new data is stored and no field is added: each key holds what its section holds today, in the same data root, owner-only, never sent anywhere. Backups follow the existing backup rules (mode 0600, at most 5). The settings file is never an event field and never leaves the machine.

### 9.1 `CLAUDE.md` rule texts that name the host config

These texts name "the canonical host config", a `host.md` section or a line form, and need rewording to "the canonical machine settings (`machine-settings.json` under the data root, or the `host.md` section until it is converted)". This spec does not reword them; the owner approves the new wording with pull request 3 (part 10), before it merges.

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
| What the plugin stores on your machine | Add `machine-settings.json` and its backups; `## Review posting` and `## Setup features` now live there |
| Auto-merge | The location of the user-scope value |
| afk lease and log | The location of the guards and the other afk settings |

## 10. Plan of pull requests

Each pull request carries its tests, runs the test modules `select_tests.py` lists and `check-references.py`, and states the behaviour it may change. All but the last touch scripts or instruction files, so each needs a code review and a security review by another family; each updates in the same pull request every product and privacy surface its user-visible change touches ([CLAUDE.md](../../CLAUDE.md) "Versions").

1. **Dark reader.** `settings.py` with `check`, the source states, every typed getter, the legacy reader per area moved from today's readers, the CI copy group, the fixtures and the three parity proofs of part 8.3 (items 1, 2 and 3, with a test-placed file). No reader calls it yet. Behaviour change: none.
2. **Readers move, area by area.** The current reader functions become wrappers over the getters, in independent groups so each can merge alone:
   - 2a: `delegation`, `agent_snapshot`, `project_progress`, `compaction_stop`, `setup_features`, `instruction_check`, `heavy_jobs` (limits, gate, load guard) and their hooks (`auto_gate_hook.py`, `heavy_gate_hook.py`, `compact_stop_hook.py`);
   - 2b: `quota_probe`, `sandbox`, `delegate_environment`, `afk` (with the lease digest test) and `quota_limit_hook.py`, the afk hooks and `delegate_env.py`;
   - 2c: `agents`, `reach`, `review_posting`, `reviews`, through `review_config.py`, `run_choice.py`, `review_limits.py`, `session_start.py`, `matrix_setup.py inventory_rows`, `auto_merge.py` and `merge_check.py`. These scripts are the ones Pillar A's pull request 2 changes, so 2c starts after Pillar A's pull request 2 merges and rebases on it; Pillar A's `decision_matrix.py` then reads the installs inventory through `settings.agents()`.
   The state-matrix and hook-bound tests (items 4 and 5) land with each group. Users stay in state `legacy` or `none` because no writer exists. Behaviour change: none.
3. **Rule text.** The `CLAUDE.md` rewording of part 9.1, approved by the owner before it merges, with the `PRIVACY.md` sections of part 9.2 written for the new location. No code for the writers lands before this merges.
4. **Writers and conversion.** `settings_setup.py` (convert, set, preview, apply, rollback, show, check), each setup writer of part 7 on the JSON path, the conversion offer in `setup`, doctor's states and classes in `checkup.py` and `skills/setup/references/check.md`, the `upgrades.json` note and the `upgrade_state.py` step, with fault injection on `apply`, `convert` and `rollback` (a crash before and after rename, a `host.md` edited after the preview, a concurrent `setup`) and a compatibility check that an older plugin version reads a converted machine unchanged (sections intact). Behaviour change: setup offers conversion and writes `machine-settings.json` after the user's yes; `host.md` is not changed.
5. **Docs.** `skills/delegate/references/host-template.md` keeps only prose sections and points to the settings file; the setup and delegate help pages, `skills/help/references/map.md`, `tips.md`, `troubleshooting.md`, `README.md` setup table, `docs/how-it-compares.md` and the `docs/diagrams/` sources where they name a `host.md` section; pointers in `decision-matrix.md` that say an install is "recorded in `host.md`". A docs-only pull request when it touches no instruction file; otherwise code and security.
6. **Retire the legacy reader.** In the release after 0.4.0: `retire-legacy` (part 8.2), removal of the legacy reader, its quirks and the wrappers.

## 11. Acceptance criteria

- [ ] AC1 Every key of part 3 has one typed getter in `settings.py`, and every reader of part 3 answers through it (a test fails while a reader outside `settings.py` parses a moved `host.md` section).
- [ ] AC2 In state `legacy`, every getter returns the baseline reader's answer or exception class over every fixture (part 8.3, item 1).
- [ ] AC3 After `convert`, every getter in state `settings` returns the legacy answer over every fixture; a fixture the legacy reader rejects is `not converted` and writes nothing (item 2).
- [ ] AC4 Conversion keeps the afk settings digest, and a live lease started before conversion continues after it (item 3).
- [ ] AC5 Each source state of part 5 and each `check` class has a test; an `invalid` or `unsupported` file never turns an opt-in on, and doctor shows the class.
- [ ] AC6 Each hook of part 6.3 keeps its present fail-closed answer on a missing, unreadable, unsafe, oversized or invalid file, within its time bound, and writes nothing.
- [ ] AC7 No writer writes without a matching preview token and the user's yes; every write keeps a backup and leaves a valid file after a crash at any step; conversion never changes `host.md`; rollback refuses without a valid target.
- [ ] AC8 `## Assignment matrix`, the retired sections and the prose sections are neither read nor written by `settings.py`.
- [ ] AC9 The `CLAUDE.md` texts of part 9.1 are reworded with the owner's approval and the `PRIVACY.md` sections of part 9.2 updated, before any writer code merges.
- [ ] AC10 `settings.py` copies are byte-identical (CI copy group), and only setup scripts import its write helper.

## 12. Tests

- `tests/test_settings_schema.py`: one test per `check` class; bounds at and just outside each limit; repeated keys; closed objects; a symlinked, foreign-owned, group-writable and oversized file.
- `tests/test_settings_parity.py`: the legacy and conversion parity proofs and the afk digest over `tests/fixtures/settings/`, against the baseline readers (kept as a frozen copy in the test fixtures for the length of the migration).
- `tests/test_settings_states.py`: every state of part 5 per area, including `legacy-newer` after a hand edit and the state of an area converted with `--accept`.
- `tests/test_settings_hooks.py`: each hook of part 6.3 against the error files of AC6, with its time bound.
- `tests/test_settings_setup.py`: preview tokens, stale previews, backups, the conversion offer by state, rollback targets and fault injection.
- Existing reader tests (`test_delegation_mode`, `test_quota_probe`, `test_heavy_gate`, `test_heavy_run`, `test_load_guard_setup`, `test_shared_sandbox`, `test_sandbox_setup`, `test_afk`, `test_compact_stop_hook`, `test_agent_processes`, `test_project_progress`, `test_setup_features`, `test_agent_scan`, and the others `select_tests.py` lists) keep passing unchanged against the wrappers in state `legacy`, and gain a state `settings` variant where they test a parsed value.

## 13. Open questions

None that need the owner before the dark reader. The owner's part is the approval of the `CLAUDE.md` wording with pull request 3 (part 9.1), which this spec names but does not write. The defaults S1 to S4 and the choices of parts 5, 7 and 8 (per-area legacy digests, the writer's conversion offer in states `legacy` and `none`, refusing a conversion that loses a rejected section unless the user accepts it) are settled here and open to review.
