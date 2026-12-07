# A worked assignment matrix

This is one user's real `## Assignment matrix`, written by `/setup delegation` into the host config, with the install names replaced by fictional ones. It shows how the method reads, not what the plugin recommends: every choice below (which family implements what, who reviews, which model runs at which level) is that user's preference, not a product default. Your own matrix decides on your machine. The [example matrix diagram](diagrams/assignment-matrix-light.html) ([dark](diagrams/assignment-matrix-dark.html)) draws the same configuration as a table of work against families.

## The section

```
## Assignment matrix

- Consent: yes (2026-12-07)
- Judge: host
- claudealt: levels 1-5; works on frontend, design, video, three-d; models claude-sonnet-5-5 for levels 1-2 | claude-opus-5-5 for levels 3-5; roles plan
- claudelab: levels 1-2
- codex: levels 3-5; models gpt-6.2-astra for levels 4-5 | gpt-6.2-sol for levels 3-3; roles code-review, security-review, navigator, advisor, docs-review
- codexalt: levels 3-5; models gpt-6.2-astra for levels 4-5 | gpt-6.2-sol for levels 3-3
- antigravity: levels 1-5; works on image-generation; models gemini-4-carbon-medium for ui-review | gemini-4-neon-medium for levels 3-5 | gemini-4-hydrogen-medium for levels 1-2; roles ui-review
```

`claudealt` and `claudelab` are two extra Claude Code commands (each its own config folder and account), `codex` is the default Codex install, `codexalt` a second Codex home, and `antigravity` the default Antigravity install. This user has no line for the default `claude` install, so it takes no delegated work; it is where they coordinate.

## How each line reads

- **Consent and judge.** `Consent:` records the user's yes to sending task briefs and repository files to each listed install's account. `Judge: host` is the only judge since Jev was retired.
- **Levels.** `levels L-H` is the range of difficulty (1 trivial to 5 very hard, `delegate` `references/grade.md`) an install may take. `route_pick.py` drops an install whose range does not contain the task's level. Here the two Codex installs take only levels 3-5, and `claudelab` only levels 1-2.
- **Works on.** `works on` lists types of work from a closed list (`frontend`, `design`, `video`, `three-d`, `image-generation`, `transcription`). An implementation task of one of those types, picked with `--type`, is offered only to the lines that list it; when several do, the earlier line wins. Here graphics work goes to `claudealt` and image generation to `antigravity`.
- **Models.** `models <id> for <selector> | ...` pins a model per kind of work, type or level range; the first rule whose selectors all match wins, and a rule with no kind selector (such as `for levels 3-5`) matches only implementation, never a review, the navigator, the advisor or a plan. A pinned model stays, and its effort comes from the cell of [`models.md`](../skills/delegate/references/models.md) "Matrix" for the kind and level, or from the model id's own suffix (`-medium` on the Antigravity pins). A pin is still held to the effort ceiling (`medium` up to level 3, `high` at levels 4-5), and a pin of an excluded model, or of Fable or Mythos below their levels, is replaced by the cell. Without a pin, the cell decides both model and effort.
- **Roles.** `roles` names who holds a review or planning role; each role has at most one holder. Here Codex holds code, security and docs reviews, the navigator and the advisor; Antigravity holds UI review on Carbon; `claudealt` holds `plan`. A role holder still yields to `review_route.py`: a review never stays with the family that wrote the change unless a higher model of that family holds the role.
- **Order and quota.** Lines are read in order. Two installs of one family (`codex` and `codexalt`) share the work: new runs go to the first one that fits, and move to the next when its quota is out. A line with only levels (`claudelab`) is overflow capacity for easy work.

## What `route_pick.py` prints for some tasks

These follow from the lines above and the cells in [`models.md`](../skills/delegate/references/models.md). Each row is the first line `route_pick.py pick` prints for the arguments shown, assuming every listed install is reachable and has quota, no dispatch is open and no `--retry` is given; on the day, level, reachability or quota can drop a candidate.

| Task | `pick` arguments | First candidate | Why |
| --- | --- | --- | --- |
| Implement, level 2 | `--level 2` | `claudealt` Sonnet 5.5 / medium | pinned for levels 1-2; effort from the implement cell |
| Implement, level 4 | `--level 4` | `claudealt` Opus 5.5 / medium | pinned for levels 3-5; Codex and Antigravity follow as backup and overflow |
| Frontend, level 3 | `--type frontend --level 3` | `claudealt` Opus 5.5 / medium | the only line that works on frontend |
| Code review of a Claude change, level 4 | `--kind code-review --level 4 --author claude` | `codex` `gpt-6.2-sol` / high | role holder, another family; the level pin covers only implementation, so the code-review cell decides |
| UI review | `--kind ui-review --level 3` | `antigravity` Carbon / medium | role holder; the `-medium` suffix sets the effort |
| Plan, level 3 | `--kind plan --level 3` | `claudealt` Opus 5.5 / medium | holder of the `plan` role; model and effort from the plan cell |

## Where this user's lines differ from [`models.md`](../skills/delegate/references/models.md)

- **Image generation.** The `antigravity` line works on `image-generation`, but [`models.md`](../skills/delegate/references/models.md) "Strength overrides" sends image generation to Codex, because Antigravity's image model cannot be selected in `agy`, and the example diagram draws it on Codex. With this matrix, `pick --type image-generation` offers only `antigravity`; run `pick` without `--type` and choose Codex, or move the type to the `codex` line.
- **Pins beside the cells.** For implementation the level pins choose other models than the cells: Opus at level 3 (the implement cell is Sonnet; only graphics work takes Opus from level 3), Sonnet at level 1 (the cell is Haiku), `gpt-6.2-astra` at level 4 (the Codex cell is `gpt-6.2-sol` / high), and Neon instead of the orchestrators at levels 4-5 on Antigravity. Pins may do this. Because they name no kind, they do not reach Codex's reviews, which take the review cells; the diagram's "`gpt-6.2-sol` / astra" for reviews is that split.
