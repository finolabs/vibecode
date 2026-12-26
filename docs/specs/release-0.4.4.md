# Release 0.4.4

Status: in progress; the release documents and diagrams cover every pull request on the release branch. The full suite and the reviews are open. The owner approved the merge and the tag on 26/12/2026 for when both pass.

## Why 0.4.4

0.4.4 lets agents do more on their own and makes it clearer why a run stops. The main additions:

- **More automation from the Default setup.** Its one yes also covers auto-merge, review posting, the same-family security fallback and the afk permissions ([Default means fast, cheap and autonomous](default-autonomy.md), owner decision, 26/12/2026). An upgrade turns nothing on.
- **Limits that follow the machine.** Heavy-job load limits and light slots follow the number of cores, and a second heavy job can run when memory allows ([Heavy memory slots](heavy-memory-slots.md)).
- **Light tests beside a heavy job.** Light test runs of another repository no longer have to wait for a long heavy job to end.
- **Model names in run titles.** A delegated run's name starts with a shape for its model, then the model.
- **Reasons for failed runs.** The ledger records why a run failed or was accepted without a receipt, and which model ran ([Ledger evidence](ledger-evidence.md)).
- **Owner exceptions in the hosted check.** The hosted `merge-check` status can count one ([Hosted exceptions](hosted-exceptions.md)).

Delegated runs also start on more macOS and Codex setups, and the release gate, review router and briefs agree about what the whole version still needs reviewed.

## Implementation pull requests

| PR | Merge | What users see |
| --- | --- | --- |
| #699 | `5c8ff887` | The three hosts report the 0.4.4 development build. |
| #700 | `7f901b8c` | The shared sandbox accepts the protected macOS Cryptex search path. |
| #701 | `2e9f6838` | A sandboxed Codex install can read a shared `config.toml` from another recorded install. The policy check identifies links it cannot read. |
| #702 | `4c11503b` | The auto gate loads on Python 3.9. The doctor checks whether it loads, and the dispatch wrapper names the cause of its own refusals. |
| #703 | `67f48e2a` | An accepted or rejected run can still record quota exhaustion. Advisor and committee routes skip recently blocked installs, ledger starts refuse a mismatched branch without an explicit checkout, and verification reports when it runs out of time. |
| #704 | `09404303` | The release gate, router and review briefs use the whole version’s review requirements. A qualifying release code approval can leave just the fix for the next round. Route evidence limits apply to candidates for the pull request. |
| #705 | `16ce8f53` | Setup writes instructions for additional recorded installs directly under the home directory. After a move, the sandbox names a missing Git folder and points to `git worktree repair`. |
| #706 | `908cb3aa` | Log scans and the output hook mask secrets split by invisible characters. Away-mode inputs screen control and format characters. The wrapper tightens brief and posting checks, and the Claude Code login check bounds its output and process lifetime. |
| #707 | `8ad5c41f` | Review routing and the gate reuse commit evidence during a run, helping long release histories fit within the same lookup budget. |
| #708 | `670a6e64` | Release documents and drift review. The hygiene test knows the doctor's gate probe. |
| #709 | `5b1e39b8` | Five diagram pairs say that the gate names the review kinds. |
| #711 | `4822f9cd` | Tests only: the gate check tests no longer depend on the machine's Python or on the first run of a new executable. |
| #712 | `67851db6` | Antigravity CLI 1.6.4 can run commands in the shared sandbox again. |
| #713 | `bc8a16eb` | An advisor the user named stays available after a recent login or sandbox block, whichever routing source is in use. |
| #714 | `d75b9ada` | A second heavy job can run when memory allows. Each gateway install has one machine-wide dispatch slot. |
| #715 | `92545909` | The release record is closed for the first scope of 0.4.4. |
| #716 | `c94055fd` | Three failures of the full suite are fixed. |
| #717 | `b92f10a2` | A second heavy job checks the record of the first one before it takes the second lock. |
| #718 | `f2da5a9e` | Small gaps in secret masking and in the sandbox are closed. |
| #719 | `2ab549ef` | The repository instructions hold the approved 0.4.4 rule texts. |
| #720 | `199ce8c3` | Codex quota can be read from Codex's own session files. |
| #721 | `315fc7ee` | Low findings in the gates and the pause are fixed. |
| #722 | `a31760b3` | Diagram and release rules follow each repository's own policy. |
| #723 | `a1c2e10f` | One yes to the Default setup covers more automation. |
| #724 | `475d8b42` | Delegated run names start with a shape for the model. |
| #725 | `3cae3958` | The hosted merge check can count an owner exception. |
| #726 | `8a3bae41` | Shipped guidance no longer assumes one user's machine. |
| #727 | `3bcb78f0` | Heavy-job limits follow the machine's cores, and command-line Antigravity runs need no desktop slot. |
| #728 | `ab302432` | The ledger records why a run failed and which model ran. |
| #729 | `4de8cbfd` | The release stage reads the repository's diagram policy. |
| #730 | `abf91de0` | Shortened output keeps session ids readable. |
| #731 | `eac94e10` | The default decision matrix follows the current models. |
| #732 | `5d0e5a01` | Light tests can start beside another repository's heavy job, and a run that asks for more than 15 minutes counts as heavy. |
| #733 | `1cbb64db` | The sandbox cleanup removes locked leftovers and waits before it removes fresh Antigravity files. |
| #734 | `d9e41163` | The version check of a development build no longer waits as a heavy job. |
| #735 | `4c56d1be` | `CLAUDE.md` is short, and the full rules live in `docs/rules/`. |
| #736 | `e9bec331` | Two diagram descriptions say that the Default setup lists review posting. |

## Release gate

- [x] Merge the last implementation pull request into the version branch.
- [x] Prepare the dated changelog, README, upgrade guidance, release record and three manifests.
- [ ] Merge the release preparation pull request into the version branch.
- [x] Resolve the diagram rows through the diagrams pull request. Its UI review is part of the version's reviews.
- [ ] Pass the drift check and confirm the README and manifests at the final release head.
- [ ] Record full-suite evidence and all required independent reviews at the release head.
- [ ] Record the backlog completeness assessment and obtain owner approval to merge and tag `v0.4.4`.

## Drift review

The rows compare the version branch with `v0.4.3`. Diagram rows cover both themes and their published descriptions. Release preparation is #708 and #737.

| Place | Result |
| --- | --- |
| `CLAUDE.md: ## Agent skills` | checked: the section is the same as at `v0.4.3`; it still names the router, the four review kinds and `merge_check.py --kinds`, which the diff keeps. |
| `PRIVACY.md` | changed in #735 |
| `README.md` | changed in #737 |
| `docs/diagrams/afk-mechanism.html` | checked: the text on the lease, the decision ladder, the quota grant threshold and review routing matches the code; input screening and the Default grant change none of it. |
| `docs/diagrams/assignment-matrix.html` | checked: the example shows tiers and no default models, and its skip rules for quota, login and sandbox blocks still hold. |
| `docs/diagrams/away-decision-sequence.html` | checked: the ladder, the one-time permission replay and the quota grant are unchanged since `v0.4.3`. |
| `docs/diagrams/delegation-sequence.html` | checked: `--blocked-by` still works, the label and log stem come from `ledger.py start --details`, and the release gate still requires security approval at the head. |
| `docs/diagrams/host-vs-vibecode.html` | checked: it names review kinds through the gate and owner approval for the release pull request, as the code does. |
| `docs/diagrams/request-to-merge.html` | checked: its release steps name the gate's kinds, earlier qualifying code approvals and your go. |
| `docs/diagrams/session-health.html` | checked: the title format, the handover, compaction and takeover steps are unchanged by the diff. |
| `docs/diagrams/settings-scopes.html` | changed in #736 |
| `docs/diagrams/skills-architecture.html` | changed in #736 |
| `docs/diagrams/task-lifecycle.html` | checked: the depth, gate, review stop, rework limit and release states match the head. |
| `docs/how-it-compares.md` | changed in #731 |
| `rules/AGENTS.md` | changed in #726 |
| `skills/delegate/references/host-template.md` | changed in #727 |
| `skills/help/references/map.md` | changed in #737 |
| `skills/help/references/skills/advisor.md` | checked: an advisor you name is still the advisor after a recent block, and otherwise the first candidate the resolver prints, as the page says. |
| `skills/help/references/skills/afk.md` | changed in #737 |
| `skills/help/references/skills/brief-review.md` | checked: the only skill change removes a decision date; the automatic advisor cases on the page are unchanged. |
| `skills/help/references/skills/coding-router.md` | changed in #722 |
| `skills/help/references/skills/delegate.md` | changed in #737 |
| `skills/help/references/skills/handoff.md` | checked: the skill text changes only the run name format in the dispatch report line, and the page names no format. |
| `skills/help/references/skills/help.md` | checked: `skills/help/SKILL.md` is unchanged since `v0.4.3`. |
| `skills/help/references/skills/plugin-packaging.md` | checked: the only skill change rewords two checklist items about your approval of names, which the page does not list. |
| `skills/help/references/skills/review-gate.md` | changed in #725 |
| `skills/help/references/skills/setup.md` | changed in #727 |
| `skills/help/references/skills/status.md` | changed in #728 |
| `skills/help/references/skills/tidy.md` | changed in #724 |
| `skills/help/references/skills/ui-review-gate.md` | changed in #722 |
| `skills/help/references/skills/update.md` | checked: `skills/update` changes only its upgrade notes and shared scripts; the page's checklist, arguments and tips still match. |
| `skills/help/references/skills/verify.md` | changed in #737 |
| `skills/help/references/skills/versioning.md` | changed in #722 |
| `skills/help/references/tips.md` | changed in #732 |
| `skills/help/references/troubleshooting.md` | changed in #737 |
| `skills/setup/references/check.md` | changed in #728 |
| `skills/setup/references/instructions/contract-template.md` | changed in #726 |
| `skills/setup/references/instructions/work-tracking-block.md` | checked: the file is unchanged since `v0.4.3`, and its block states repository facts that no 0.4.4 change touches. |
| `skills/update/references/upgrades.json` | changed in #737 |
