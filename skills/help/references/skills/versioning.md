# versioning

Typed by the user, or loaded by the agent when the task matches.

**What it does.** Versions and tags releases by SemVer: `0.y.z` until you declare a stable release, one bump per release, immutable annotated `vX.Y.Z` tags, a Keep a Changelog file and release notes.

**When to use it.** Before any version bump, release tag, changelog entry, release notes, pre-release or manifest version change, and when adopting the scheme in a repository that already has versions.

**Type:** Claude Code `/finolabs-vibecode:versioning` or `/versioning`; Codex `$versioning`; Antigravity `/versioning`.

## Tips

- An agent never cuts a release on its own: it proposes one when a spec is merged and you decide.
- In phase 0, compatible changes bump the last digit; MINOR only when something breaks.
- When you start preparing a version, the agent first checks everything planned for it (`/advisor goal`) and shows you each item as met, not met or deferred.
- If the repository declares `Diagram sources: static`, feature pull requests record diagram drift and one pull request updates the diagrams before release. The release waits for that pull request or your deferral of the open rows.
- Between releases, builds report the next version with `-dev` (`0.4.0-dev`).
- Published tags are never moved, deleted or reused; a bad release is superseded by a new version.
- When a release is done, the agent runs `tidy`: handover, the release's decisions written back, then a fresh session.

- With release branches on, check `dev/vX.Y.Z` and land its one release pull request before tagging. After the tag, return to stable with `dev_build.py return` or install the release. The release gate checks unit coverage, full-suite evidence and security approval at the release head. The owner gives the go for merge and tag.
