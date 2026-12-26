# Use the development build

After a pull request lands on `dev/vX.Y.Z`, check that its checks are green. With `dev-build` on, update the release checkout to the landed commit and run `dev_build.py apply` from it on the user's own machine. The approved commands are the standing yes. This timing and the decision to run are advisory (agent judgment).

Run `python3 -I <the verify skill folder>/scripts/dev_build.py <command>` from inside the checkout. `show` reads the effective switches, sources and approved commands. `apply` requires an approved command file, `dev-build` on, a clean `dev/vX.Y.Z` checkout and a run outside worker mode. It runs `backup` first if present. A failed backup stops the build. A failed apply keeps the previous good commit in the record and points to `return`. If `current` prints the first seven characters of the commit, the result is `confirmed`. Otherwise it is `unconfirmed`. `return` restores stable on any branch, even with `dev-build` off. Workers cannot apply or return. `dev_build.py` enforces these rules. It runs the approved arrays without a shell through `heavy_run.py`, in the checkout root, with the checks environment allowlist and a 30-minute limit per command, 15 for `current`. A command with the 30-minute limit runs as a heavy job, because that is above 15 minutes.

For evidence from using the build, report the acceptance criterion, the commit used and what you observed. A build record alone proves no criterion. Run the targeted tests too. Evidence selection is advisory (agent judgment).

After the version is tagged, the coordinator session on the user's machine runs `dev_build.py return` or installs the release with the repository's normal procedure (`/update` for this plugin's installs). Advisory (agent judgment).
