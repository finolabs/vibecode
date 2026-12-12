# Delegation setup details

## Project routing override

A repository may reorder or remove, for itself only, the `implement.*` and `plan` candidates the user's confirmed file already has (approved project settings, key `decision-matrix`); it never adds a candidate and never touches another row, and the resolver ignores a refused override, which doctor flags. Offer it only inside the repository and only when the user asks. Show the exact JSON object, ask "Use this routing order for this repository only?" with neutral Yes and No, and only after a clear yes run `python3 -I <this skill folder>/scripts/project_progress.py settings --set 'decision-matrix=<JSON object>'` from inside the repository (clear with `--clear decision-matrix`). It needs a validated repository, records the approved digest and needs no metrics consent; a hand edit of the settings file is never approved (enforcer: `project_progress.py` for the write, the resolver for the rows).

## Legacy host configuration

On a legacy install create the prose from `delegate`'s `references/host-template.md`, preserving the scan section byte for byte, and fill how this computer invokes the present agents and the durable folder for briefs and logs. The template holds prose only, so write the two machine sections below by hand in canonical `host.md`, in exactly these shapes:

- `## Coordinators and reach`: one table whose header row is `| Coordinator | Claude Code | Codex | Antigravity | ZCode |`, then the separator row, then one row per agent that may coordinate, named as in the header, with `—` in its own column and `yes` or `no: <reason>` in each other column. A row of another width, or a header that does not start with `Coordinator`, is ignored, so every `no` in it is lost.
- `## Heavy jobs`: `- Load limit: <n>`, `- Memory minimum GB: <n>`, `- Unit test memory minimum GB: <n>`, `- Unit test memory ceiling GB: <n>`, `- Memory window seconds: <n>`, `- Swap-out limit MB per second: <n>`, `- Wait cap minutes: <n>`, `- Max job minutes: <n>`, `- Light slots: <n>` and `- Light load: <n>`. A missing line takes its default (25, 4, 0.5, 2, 60, 5, 40, 90, 3 and 15); these are starting values, not measured safe limits.

## Routing sources

Then record what each helper takes with the assignment matrix in [matrix.md](matrix.md): helpers and roles by multiple choice, then levels, types and model for those, and the judge. Routing reads it only while no confirmed `decision-matrix.json` is in force: `decision_matrix.py summary` reports `source=` once per call. In state `matrix` the file decides levels, roles and order and the assignment matrix is not read; in state `legacy` (or `legacy-newer`, `invalid` or `unsupported` beside a usable section) the assignment matrix is the source of levels and roles (`migrate` converts the unread `## Agent roles` and `## Agent levels`); in state `invalid` or `unsupported` without one there is no route until the file is fixed, rolled back or the plugin updated; the judge is always `host`. When `matrix_setup.py show` prints a `source=` line, say it before anything else and do not ask the assignment matrix questions as if nothing were set. Then offer the decision matrix in [matrix.md](matrix.md) "Decision matrix": convert an assignment matrix to `decision-matrix.json`, or build one with `matrix_setup.py discover`, `propose`, `preview` and `apply`; `rollback` and `drift` are offered there too.

## Converted host configuration

After conversion keep invocation instructions and the briefs folder in prose. Save reach with `settings_setup.py set reach` and heavy-job limits, the light-slot limits and the unit-test memory limits with `settings_setup.py set heavy_jobs.limits` (`load`, `memory_gb`, `unit_test_memory_gb`, `unit_test_ceiling_gb`, `memory_window_seconds`, `swapout_mb_per_second`, `wait_minutes`, `max_minutes`, `light_slots`, `light_load`), and the review brief's limits with `settings_setup.py set reviews` (`review_test_modules`, `pr_size_limit`, keeping the other review keys).
For each change use [Write converted settings](machine-settings.md#write-converted-settings). Preserve the scanned inventory.
