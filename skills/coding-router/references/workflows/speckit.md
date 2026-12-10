# Workflow: Spec Kit

Read this when the repository uses [Spec Kit](https://github.com/github/spec-kit). The router's depth, gates, proof, "Proportion" and checkpoint still apply.

## Detect

The repository has installed `speckit-*` skills that work. Check the setup and the skill files; a `.specify` folder is a signal, not proof of a working integration. Use the invocation the current agent exposes (Codex: `$speckit-<command>`).

A core skill that carries `disable-model-invocation: true` (Spec Kit 1.4 writes it with the integration option `--no-model-invocation`, to keep the skill list short) still works: the host's skill tool refuses it, so read that skill's `SKILL.md` and follow it with the same arguments instead of calling the tool (advisory, agent judgment). Extension skills stay model-invocable.

## Steps

Spec Kit's installed `speckit-*` skills own the development workflow: specify, clarify, plan, tasks, implement, converge. Resume from accepted artifacts and the current phase; never restart a completed phase to satisfy a generic skill trigger. Use clarify, checklist and analyze for real ambiguity or where the installed workflow or repository requires them; use convergence only where the installed version supports it, after implementation on the tasks path. When clarify runs, run that skill's interview, but put its questions through the host's native question tool (advisory, agent judgment). Evidence of a requirement or design change can send work back to its owning phase; a generic skill trigger cannot.

**Who runs a planning phase** (advisory, agent judgment): before handing specify, clarify, plan, tasks, analyze or checklist to another agent, run `delegate`'s `route_pick.py pick --kind plan --level <n>`: the helper holding the matrix `plan` role comes first, each line prints the model and effort to pass (`<agent> <model> effort=<level>`: a `models` rule `for plan` or a pinned model, else the `plan` row of the `delegate` capability map's "Matrix"), and without a holder the lines keep matrix order. Run the phase yourself when the first line is your own install, or on `no preference`. Clarify's questions still reach the user through the coordinator, and the coordinator accepts every artifact.

## Spec Kit depth gate

Tasks and implement only. Specify, clarify and plan are never skipped. After a plan or user story is accepted and before `speckit-tasks`, implement the story directly when all of these hold:

- it fits one implementation pass over one coherent seam, with known consumers;
- it needs no task ordering or parallel split;
- it hits none of `security-review-gate` "Triggers" beyond the contract change below, and crosses no migration, dependency or irreversible boundary; accepting new input, or exposing data to anyone who could not see it before, counts as a trigger;
- any contract change is small and contained: every consumer is known and updated in the same change, and `security-review-gate` reviews it before merge;
- the constitution and scoped rules do not require tasks.

Otherwise run `speckit-tasks`, then `speckit-implement`. When these conditions leave the fit unclear, decide it yourself, and run `speckit-tasks` when you still cannot tell: ambiguity is not evidence that the change is one seam.

A direct path records the chosen path and its reason in the feature's `plan.md` and meets every acceptance criterion and gate. Its story acceptance is `checks` against each acceptance criterion with fresh targeted tests; the next story starts with no review requested or awaited. The posted reviews of `review-gate` run once, when the unit's pull request is marked ready, and their packet carries every story's acceptance criteria and `plan.md` (the story gate of `delegate`'s `references/coordinator-sessions.md`; advisory, agent judgment). It runs no separate analyze or converge step.

Spec Kit owns the process and artifacts; no work record is created in a Spec Kit repository (advisory, agent judgment).

## Workflow runs

`specify workflow run <id>` (Specify CLI; bundled `speckit`, `bugfix` and `assess`) drives the phases from a YAML definition: agent `command` and `prompt` steps, `shell` steps, review `gate` steps and control flow, with a resumable run state. A run is one way to drive the phases above, never a way around this router (advisory, agent judgment):

- **Depth gate.** The bundled `speckit` workflow always runs `tasks` before `implement`, and `speckit-implement` itself requires `tasks.md`. When the depth gate allows direct implementation, take the direct path by hand after `plan` (a workflow run may stop there); an overlay that only removes `tasks` stops at `implement`. Record the path in `plan.md` as above.
- **Gate verdicts are the owner's.** A gate's verdict, typed at the prompt or passed as an input such as `speckit_review_spec_verdict=approve`, is the user's decision: ask it through the host's native question tool and pass only the answer given. Under an away lease it goes through `afk` "Decide" like any other decision; never pass `approve` on your own.
- **Dispatch.** Agent steps start agents headless (`claude -p`, `codex exec` and others) outside `delegate`, and each step may name its own integration and model. Prefer running the phases yourself or through `delegate`. A run that dispatches agents is allowed only when each agent step is a dispatch `delegate` would allow (Delegation mode, the route, consent for another family) and gets its own `ledger.py start` and `finish` with that step's agent and model; a run whose steps you cannot record one by one is not started. Accept its output as delegated work: `checks` against the acceptance criteria with fresh targeted tests; the posted reviews of `review-gate` run once, when the unit's pull request is marked ready, never after each run inside a draft. A run never merges.
- **Gates of this pack inside a run.** Add them through an overlay or a filled slot, for example a `shell` step that runs the targeted checks after `implement`; they add to the review gate, never replace it.
- **Source.** Read a workflow's definition, its overlays and any script it runs before the first run; installing a workflow, overlay or step package from a catalog needs the user's explicit authority (see "Gaps").

## What yields

Spec Kit replaces the overlapping generic process skills (brainstorming, writing-plans, executing-plans, subagent-driven-development, finishing-a-development-branch, and mattpocock/skills' `to-spec`, `to-tickets`, `implement`, `implement-spec`). Domain skills, debugging, testing, verification, review and security work still apply inside the active phase, each limited to its own responsibility: phase tools such as `grilling`, `shape`, `prototype`, `tdd` and `diagnosing-bugs` work inside Spec Kit phases, and `grilling` and `shape` yield to Spec Kit's own clarify step. Any nested instruction that duplicates Spec Kit planning, artifacts or execution yields to this rule.

## Gaps

A Spec Kit repository with a missing or broken required skill has an integration gap (a user-only skill is neither): report it and pause that step. Installing, migrating or substituting another workflow needs explicit authority.
