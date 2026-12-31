# axe-core

Read it before you run axe-core or add it to a repository. Enforcer: agent judgment (advisory).

axe-core runs only when both hold: the repository already declares `axe-core` (in its package manifest), and the exact command that runs it is one the user already authorized for this repository (a test command recorded in the host config or the repository's settings, or the user's yes to that exact command in this session). A declaration alone authorizes neither running nor installing anything, since a repository's own scripts run whatever code they contain. Its violations join the findings, marked `axe` as their source.

When the user says yes to adding it, add `axe-core` as a pinned dev dependency (an exact version, no range) through the repository's own package manager, so its lockfile updates in the same change; then ask for the command that runs it if none is authorized. The plugin itself downloads nothing.
