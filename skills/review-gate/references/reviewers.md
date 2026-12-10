# Reviewers, packet and scope

Detail behind `SKILL.md` "Instruments", "Who reviews" (with "Same family" below), "The reviewer packet" and "Review scope". The enforcers and triggers named in `SKILL.md` apply here unchanged.

## Routing

`review_route.py` reads canonical roles, presence, posting checks, commit authorship and quota status locally. The coordinator refreshes due candidate quota readings through `delegate` before routing. Pass the pull request arguments from [routing-and-posting.md](routing-and-posting.md) when routing for a pull request.

## Engines per family

Call the selected family directly (advisory, agent judgment); no reviewer routes for another:

- **Claude Code**: `reviewer` with `/code-review`, or `security-reviewer` with `/security-review`, as the engine. Start them by their namespaced names, `finolabs-vibecode:reviewer` and `finolabs-vibecode:security-reviewer`, so a user's or project's own agent with the same common name is never picked instead, and pass the Agent tool's `model` and `effort` that `route_pick.py pick --kind code-review` or `--kind security-review` prints for the reviewed work's level (advisory, agent judgment); where the host's Agent tool takes no effort, the agent files' `effort: medium` applies (host frontmatter, a host limit: a printed `high` then needs a headless `claude -p --model <model> --effort <effort>` review).
- **Codex**: a headless `codex exec review --ephemeral -m <model> -c model_reasoning_effort=<effort> --base <branch>` run, with the model and effort `route_pick.py` prints for Codex's line (or `--commit <sha>`), with the packet and the requested review kind; `--ephemeral` saves no session (`codex review` itself has no such flag in codex-cli 0.169.0).
- **Antigravity**: an `agybird` desktop run (`review_route.py` form `desktop`; owner decision, 28/11/2026) in the signed-in app, with the packet and the requested review kind in the brief and the diff exported into the worktree; it posts its own markers with `post_review.py <PR> --body-brief <file name>` from its worktree (a relay only when posting fails; the `delegate` skill's Antigravity page, "Reviews"). `agy -p` is used only when desktop cannot be, or when the router's form is `headless` (a higher-model review, which must run the model it names) (`delegate` `agents/antigravity.md`). `/diff` and the review pane are human tools, not AI review engines.
- **ZCode**: a headless run in `--mode plan` (the `delegate` ZCode form) whose brief holds the packet and the requested review kind; its `response` is the report, which the coordinator posts.
- **Companions**: `code-review` from [mattpocock/skills](https://github.com/mattpocock/skills) for standards and spec; `security-audit` from [cloudflare/security-audit-skill](https://github.com/cloudflare/security-audit-skill) when `security-review-gate` triggers. Name that requirement in the brief. A cloud multi-agent review needs the owner's approval before code leaves the checkout.

Delegated runs follow `delegate` for ledger, brief and hard cap (advisory, agent judgment). Every marker's second line names the reviewing family first: `Reviewer: <family> model=<model>` (a relay adds who relayed it after that; a same-family fallback uses the exact fallback line). Close a review dispatch once its marker is posted: `ledger.py finish <id> --outcome accepted --head <reviewed head> --review-url <comment URL>` (one `--review-url` per comment the run posted), which needs no verify receipt (script-enforced); a review that did not post gets another outcome. That record is the posting record `merge_check.py --independent` ties each counted marker to, on every required kind, `ui` included, for a fallback marker too and under an away lease: the dispatch must be of the family the marker names, accepted at the head, and must have recorded that marker's own comment, and when both name a model they must agree; the two models of the two-model rule need two dispatches. Without it the marker does not count (script; docs/specs/routing-resolver.md). A missing engine is disclosed; apply the packet and findings rules directly and tell the caller that `setup` guides installing it. A re-review is a new one-shot run on the new head whose brief carries the earlier findings (advisory, agent judgment).

## Who reviews

- **Independent**: `review_route.py` chooses an assigned present family with quota before the capability fallback, among the families the assignment matrix lists when it is usable; posting `yes` breaks ties only after independence and a valid assignment. A role or a present CLI grants no permission, reachability or model access.
- **Higher model of the author's family**: a review of any kind counts when its model ranks above every model of that family that wrote the change, and the marker and its dispatch both name that full id (`Reviewer: claude model=claude-opus-5-5`) (script; owner decisions, 03/12/2026). The order is Haiku, Sonnet, Opus, then Fable and Mythos together; Luna, Terra, Sol, Astra; Hydrogen, Neon, Carbon. The author's model is the one its dispatch or `ledger.py bind-head --model` recorded; with none recorded only Fable and Mythos count, and neither reviews the other. The router picks such a review (`assigned-higher-model`) only for the install that holds that review's own role, when its line pins the model, the pin is what would run at `--level`, and the install is reachable with quota left and not below its weekly floor (script; owner decisions, 04/12/2026); dispatch the install, model and effort its line names. In every other case it prefers another family: use a higher model when the user asks for it, and offer it when the router answers `same-family`; a higher model needs none of the fallback's conditions. Then run `route_pick.py pick --kind <kind>-review --level <n> --author <family> --author-model <full id of the highest model that wrote the change>`, which lists that family's installs whose printed model ranks higher, and dispatch one with the printed model in a fresh context, one run per model (advisory, agent judgment).
- **UI reviews**: `review_route.py --kind ui` routes a `ui-review-gate` review (`kind=ui` marker) to the `ui-review` role owner when that family is present, available and not the author, or is the author's with a higher model pinned for this role, else as a code review, never with the code role's higher-model exception (script; owner decisions, 28/11/2026 and 04/12/2026). `--kind both` stays code and security; `--kind code,security,ui` routes all three together.
- **Docs reviews**: `review_route.py --kind docs` routes a docs-only pull request's review (`kind=docs` marker) to the `docs-review` role owner on the same terms as a UI review (script; owner decisions, 29/11/2026 and 04/12/2026).
- **Both kinds on one family**: one run, one packet, two comments, each with its own marker, when the router adds `-one-run-two-comments`; two runs otherwise, because their installs or models differ. These are coordinator obligations, advisory (agent judgment).
- **Tier and effort**: follow `delegate`: the tier of the reviewed work, at least strong, and `medium` effort for code and security reviews alike (owner decision, 30/11/2026); `high` only when the reviewed work is very complex or complex UI, and a frontier model with the reason in the dispatch line. The Claude agent files set `effort: medium` in their frontmatter (enforcer: the host) and keep `model: inherit`, because Antigravity skips an agent whose model name it does not know; the dispatcher passes the model chosen for the work through the host (the Agent tool's `model`, `--model`, `-m`, the `-medium` suffix) (advisory, agent judgment).

## Same family

When the router prints `same-family`, pass `--security-trigger` when `security-review-gate` triggers: exit 1 means stop and ask the user before dispatch; no reviewer may silently waive it (advisory, agent judgment). Exception: when `## Reviews` of the host config records `- Same-family security fallback: yes (<date>)` (`/setup roles`), dispatch the same-family reviews without asking, each marker's second line starting with the exact fallback reviewer line, and disclose it; they count only when `merge_check.py --independent --fallback-family <family>` passes, which outside a lease needs every other present family positively out of quota, counting only the families the assignment matrix lists when it is usable. When it blocks, ask the user (enforcer: `merge_check.py`).

During an afk lease, `merge_check.py --independent` and `--fallback-family <family>` decide whether same-family reviews count: under a live lease the fallback needs only the lease, one of the author families and, on each kind, the exact fallback reviewer line or a marker naming another family with its posting record, with no quota evidence, router trigger or two-model condition (script; afk has one mode since 0.3.3). Follow the same-family fallback rule in the `afk` skill's `references/merge-gate.md`.

## The reviewer packet

Build the packet with `review_route.build_packet(checkout, base, head, criteria, decisions, known_consumers)` (script). It resolves the two git commits and computes diff statistics from local objects; known consumers are a starting list supplied by the coordinator. Keep the packet outside events and receipts. Add the test results, coverage and budget below (advisory, agent judgment). The packet is self-contained, with no whole-history fork:

- acceptance criteria and the decisions the change rests on; with Spec Kit, the story's acceptance criteria and the feature's `plan.md`;
- the exact binding: base and head SHAs or the commit range, and a fixed worktree when other writers are active;
- known consumers of the changed code, as a starting list the reviewer extends;
- tests and configuration run, with their results and limits;
- the requested coverage (correctness, security, performance) and the report format: each finding with file, line, severity and a concrete failure scenario, plus the round structure `post_review.py` checks ([routing-and-posting.md](routing-and-posting.md) "Post").

## Criteria trace

The independent reviewer maps each written acceptance criterion and each specified edge case to its proof: a test, a command result, a code path or a documented check. It lists every criterion or edge case with no proof as a finding, with the criterion quoted. Equivalent proof counts: an existing test, an enforcing script or a verified result that covers the case is accepted, and the reviewer does not ask for a duplicate test. When the packet has no written criteria, say so and trace what the change summary states. Enforcer: advisory (agent judgment) in the independent review; `merge_check.py` still checks only the posted verdict, and the marker format has no field for the trace.

## Impact set

The impact set, traced from the changed symbols rather than guessed:

- consumers of each changed function, type, endpoint, event, command, configuration key, schema or column (name search, language-server references, route and handler tables);
- what the change now depends on: functions called with new arguments or new assumptions, new packages, environment;
- contracts: public APIs, serialized formats, database schema and migrations, permissions;
- the tests covering the changed code, and whether they still exercise the new behavior.
