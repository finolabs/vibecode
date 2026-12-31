# Router marker in a pull request

Detail behind `SKILL.md` "3. Choose the depth". Read it when the work goes into a pull request.

The pull request's body carries the same depth and trigger as the router receipt, as one line with nothing else on it: `<!-- fnl-router depth=<MIN|NORMAL|DEEP> trigger=<trigger> -->`, for example `<!-- fnl-router depth=NORMAL trigger=consumers -->`. Write it when you open the pull request and update it before merge if the depth changed; keep one such line only.

`merge_check.py` blocks a missing, malformed or conflicting line, including on docs-only and bot pull requests, when the base's `CLAUDE.md` or `AGENTS.md` has `review` in backticks and finolabs-vibecode in one `## Agent skills` section, or a legacy adoption token in that section.

The review kinds a pull request needs come from its changed files (`review` rule 7, script: `merge_check.py`). When context shows a kind the files do not, add it with an `add=` suffix before ` -->`, a comma-separated list of `code`, `security`, `docs` and `ui`: `<!-- fnl-router depth=NORMAL trigger=input add=security -->`, for a docs-only change that describes a security boundary, or `add=ui` for interface copy held in a script. The suffix adds; nothing in the line removes a kind. The older ` ui=yes` suffix still reads as `add=ui`, and ` ui=no` changes nothing.

The depth and trigger are for the reviewers to compare with the diff; they never change which reviews a change needs.
