# A worked assignment matrix

This is one user's real `## Assignment matrix`, written by `/setup delegation` into the host config, with the install names replaced by fictional ones and each model id by its tier (the ids live in the resolver's catalog, which the generated block of [`models.md`](../skills/delegate/references/models.md) shows). It shows how the method reads, not what the plugin recommends: every choice below (which family implements what, who reviews, which model runs at which level) is that user's preference, not a product default. Your own matrix decides on your machine. The [example matrix diagram](diagrams/assignment-matrix-light.html) ([dark](diagrams/assignment-matrix-dark.html)) draws the same configuration as a table of work against families.

## The section

```
## Assignment matrix

- Consent: yes (2026-12-07)
- Judge: host
- claudealt: levels 1-5; works on frontend, design, video, three-d; models <strong model> for levels 1-2 | <frontier model> for levels 3-5; roles plan
- claudelab: levels 1-2
- codex: levels 3-5; models <frontier model> for levels 4-5 | <strong model> for levels 3-3; roles code-review, security-review, navigator, advisor, docs-review
- codexalt: levels 3-5; models <frontier model> for levels 4-5 | <strong model> for levels 3-3
- antigravity: levels 1-5; works on image-generation; models <frontier vision model>-<effort> for ui-review | <frontier model>-<effort> for levels 3-5 | <strong model>-<effort> for levels 1-2; roles ui-review
```

`claudealt` and `claudelab` are two extra Claude Code commands (each its own config folder and account), `codex` is the default Codex install, `codexalt` a second Codex home, and `antigravity` the default Antigravity install. This user has no line for the default `claude` install, so it takes no delegated work; it is where they coordinate.

## How each line reads

- **Consent and judge.** `Consent:` records the user's yes to sending task briefs and repository files to each listed install's account. `Judge: host` is the only judge since Jev was retired.
- **Levels.** `levels L-H` is the range of difficulty (1 trivial to 5 very hard, `delegate` `references/grade.md`) an install may take. `route_pick.py` drops an install whose range does not contain the task's level. Here the two Codex installs take only levels 3-5, and `claudelab` only levels 1-2.
- **Works on.** `works on` lists types of work from a closed list (`frontend`, `design`, `video`, `three-d`, `image-generation`, `transcription`). An implementation task of one of those types, picked with `--type`, is offered only to the lines that list it; when several do, the earlier line wins. Here graphics work goes to `claudealt` and image generation to `antigravity`.
- **Models.** `models <id> for <selector> | ...` pins a model per kind of work, type or level range; the first rule whose selectors all match wins, and a rule with no kind selector (such as `for levels 3-5`) matches only implementation, never a review, the navigator, the advisor or a plan. A pinned model stays, and its effort comes from the resolver's default cell for the kind and level (`decision_matrix.py defaults`), or from the model id's own suffix (on the Antigravity pins). The resolver still holds a pin to its effort ceiling, and replaces a pin of an excluded model, or of a model below its level floor, by the cell. Without a pin, the cell decides both model and effort.
- **Roles.** `roles` names who holds a review or planning role; each role has at most one holder. Here Codex holds code, security and docs reviews, the navigator and the advisor; Antigravity holds UI review on its frontier vision model; `claudealt` holds `plan`. A role holder still yields to `review_route.py`: a review never stays with the family that wrote the change unless a higher model of that family holds the role.
- **Order and quota.** Lines are read in order. Two installs of one family (`codex` and `codexalt`) share the work: new runs go to the first one that fits, and move to the next when its quota is out. A line with only levels (`claudelab`) is overflow capacity for easy work.

## What `route_pick.py` prints for some tasks

These follow from the lines above and the resolver's default cells. Each row is the first line `route_pick.py pick` prints for the arguments shown, assuming every listed install is reachable and has quota, no dispatch is open and no `--retry` is given; on the day, level, reachability or quota can drop a candidate. The printed line also carries the exact model and effort.

| Task | `pick` arguments | First candidate | Why |
| --- | --- | --- | --- |
| Implement, level 2 | `--level 2` | `claudealt`, strong model | pinned for levels 1-2; the effort is the implement cell's |
| Implement, level 4 | `--level 4` | `claudealt`, frontier model | pinned for levels 3-5; Codex and Antigravity follow as backup and overflow |
| Frontend, level 3 | `--type frontend --level 3` | `claudealt`, frontier model | the only line that works on frontend |
| Code review of a Claude change, level 4 | `--kind code-review --level 4 --author claude` | `codex`, strong model | role holder, another family; the level pin covers only implementation, so the code-review cell decides model and effort |
| UI review | `--kind ui-review --level 3` | `antigravity`, frontier vision model | role holder; the model id's suffix sets the effort |
| Plan, level 3 | `--kind plan --level 3` | `claudealt`, frontier model | holder of the `plan` role; model and effort from the plan cell |

## Where this user's lines differ from the default cells

- **Image generation.** The `antigravity` line works on `image-generation`, but the resolver's default `image` row sends image generation to Codex until a live `agy` image run is recorded (`decision_matrix.py defaults`), and the example diagram draws it on Codex. With this matrix, `pick --type image-generation` offers only `antigravity`; run `pick` without `--type` and choose Codex, or move the type to the `codex` line.
- **Pins beside the cells.** For implementation the level pins choose other models than the default cells: a frontier model at level 3 where the cell is a strong one (only graphics work takes the frontier model there), a strong model at level 1 where the cell is a fast one, Codex's frontier model at level 4 where the cell is its strong one, and a frontier model instead of the orchestrators at levels 4-5 on Antigravity. Pins may do this. Because they name no kind, they do not reach Codex's reviews, which take the review cells; the diagram's "strong / frontier" for reviews is that split.
