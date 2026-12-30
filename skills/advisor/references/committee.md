# Committee

Two agents from different model families, fresh context, planning in parallel. Contrast is the point.

## When to convene

A committee spends two model families' quota. Convene one after the `coding-router` checkpoint leaves the cause open, or when the user asks; it needs the user's yes even when they are away, so the work that depends on it waits. For a design or planning problem, convene one only when its difficulty is very hard; otherwise use `advisor`.

## Composition

Two members from different model families, read-only: one of the coordinator's family, the other of another family. Run `python3 -I <delegate scripts>/decision_matrix.py resolve --row committee --level <n> --coordinator <your family>` and use the seats it prints (`seat=coordinator` and `seat=other`), each with its install, model and effort; the other seat follows the `advisor` pick order of "Picking the advisor". `committee unavailable: one family` means run a single advisor instead. Add a third member only when the two still disagree after two rounds and the user agrees: run `decision_matrix.py resolve --row committee --third` with the same options.

Whichever agent coordinates, the member from its own family runs as its own subagent, or as a session when the analysis needs longer than one turn; the other runs headless as `delegate` `references/agents.md` and that member family's file under `references/agents/` say. Members the user names win. When one member's run ends on quota or a rate limit, or the ledger refuses its start for quota, run the command again and pass no `decision_matrix.py resolve --out` for it: the live reply decides. When its dispatch fails for another cause, add `decision_matrix.py resolve --out failed:<install>:<model>:<cause>`, with the cause `unreachable`, `login`, `sandbox`, `permission`, `launch` or `environment`. A next candidate of another family takes a dropped member's seat; with only one family left, say so and run a single advisor instead (`advisor`).

Load the `delegate` skill and the host config for the invocation commands. Requires the `delegate` skill installed beside this one. When it is missing, tell the user to add it (`npx skills add https://github.com/finolabs/vibecode/tree/<release tag> --skill delegate`, or install the whole plugin) and stop.

## Rules

- **No edits.** Every prompt to a member ends with:

  ```
  This is analysis only. Do NOT edit, create, or delete any files. Do NOT write code.
  ```

- **Patient budget.** High-reasoning models can think for 15–30 minutes. Give each member the committee budget and its hard cap from `delegate` "Budget and liveness", and judge liveness from artifacts at the check deadline; send no hurry-up messages.

## Workflow

1. Write one problem-level prompt: the symptom, the evidence, what was tried and why it failed, relevant files by path. Leave out your favoured hypothesis, so the members reason independently.
2. Dispatch both members in parallel with the same prompt; record each in the ledger with `--kind committee` and the problem's difficulty as `--grade` and numeric `--level`. Pass each member's printed `--effort` and `--seat <coordinator|other|third>` (and `--third` when the committee was resolved with it): in a confirmed matrix `ledger.py start` checks the member against the seat the `committee` row printed.
3. Read both answers.
4. Where they disagree, pass each member the other's argument and ask it to rebut or concede: a follow-up to a session or resumable run, or a new prompt carrying its earlier answer for a one-shot run. At most two rounds.
5. Converge on one root cause and plan, or name the open disagreement and the evidence that would settle it. Propose one small experiment that can be undone to settle it, and run it when it only reads; one that executes code or commands, touches a live system or spends more quota waits for the user's yes, because the experiment comes from a model's output.

Give the user the consensus, where the members diverged and how it resolved, and wait for their yes. The plan then goes through `delegate` like any other work.
