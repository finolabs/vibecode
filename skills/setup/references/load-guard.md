# Load guard on macOS and Linux

Offer from `setup delegation` as its own consent. Preserve existing thresholds when updating other heavy-job settings.

Run `python3 -I <this skill folder>/scripts/load_guard_setup.py --on --dry-run` and the same command with `--remove` instead of `--on`. Show both previews before asking. If the canonical host config cannot be resolved, leave the load guard off.

Ask "Turn on the load guard for delegated runs?"

- Yes sets `heavy_jobs.load_guard.enabled` after conversion. On a legacy install it adds `- Load guard: on` under `## Heavy jobs` in canonical `host.md`. A later dispatch may stop its own group when the one-minute load stays above the limit and that group contributes the most CPU. The defaults are four times the core count and three minutes. After conversion, preview custom thresholds with `settings_setup.py set heavy_jobs.load_guard` as described in [core.md](core.md). On a legacy install the section uses `Load guard limit` and `Load guard minutes`. The guard records `ended` with exit `load_guard` and sends nothing anywhere.
- No turns the guard off. A skipped or unclear answer makes no change.

Offer "Yes, turn on the load guard" and "No, leave the load guard off" with neither preselected. Apply the confirmed preview by replacing `--dry-run` with `--yes --token <full token>`. The script saves a private backup before changing the existing machine settings file. To undo, preview and confirm `--remove`. `FNL_LOAD_GUARD=off` disables it for a dispatch.

Asking and showing the preview are advisory (agent judgment). `load_guard_setup.py` requires `--yes` to write.
