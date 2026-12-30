---
name: advisor
description: Get a second opinion, convene two contrasting model families for root cause and a plan, or check work against its goal (`/advisor goal`). Use when the user wants an advisor or another model's view, before a risky change, when stuck or looping, on a hard plan, or to ask whether work is still on track for its goal.
user-invocable: true
argument-hint: "<question>"
---

# Advisor

The coordinator runs this skill; a delegated run leaves it to the coordinator (enforcer: `delegate`'s `route_pick.py` and `ledger.py start` refuse in worker mode).

## Modes

Pick the mode first; each reference replaces the open procedure below.

- **Committee** of two contrasting families, only for stuck or looping work or a very hard planning or design problem: load [references/committee.md](references/committee.md).
- **Choose** among given options while an away lease is live (`afk` "Decide"): load [references/choose.md](references/choose.md). It returns exactly one option with its reason, or `none`, and there the advisor decides, not you.
- **Goal** for `goal`, or a question whether the work is on track for its goal or criteria (including the proportion question `coding-router` sends on an over signal): load [references/goal.md](references/goal.md). That course check reports drift against the confirmed anchors with up to three options and their costs, and you and the user decide.
- **Open**, one second opinion, for everything else: the procedure below. One agent reads the situation and gives a judgement. You stay the decider; the advisor does not drive the work.

**User's request:** $ARGUMENTS

## When to run

Propose an advisor and wait for the user's yes, because each run spends quota. Propose it when the decision cannot be undone or changes a contract, or when your own analysis leaves you unsure. A user who asks for one needs no proposal. During a live away lease use the choose mode. When the user is away without a lease, run one without the yes when a decision would otherwise wait for them, as `delegate` says for an absent user, and record who settled it.

**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged.

## Picking the advisor

1. Run `python3 -I <delegate scripts>/decision_matrix.py resolve --row advisor --level <n> --coordinator <your family>` (`decision_matrix.py resolve --row advisor.goal` for `/advisor goal`; `<n>` is the question's difficulty, the level `delegate` `references/grade.md` gives it). An agent the user names wins: add it as `decision_matrix.py resolve --named <install>`. Take the first runnable line and use its install, model and effort as printed; the resolver keeps a family other than yours first, then contrast, and prints a `drop` line for each candidate it skipped. An answer with no runnable line names no one: say so. When the line is your own family, say so. All read-only. Advisory (agent judgment); the resolver only orders candidates and grants nothing, and `ledger.py start` enforces the survivor set. Change the candidates through `setup`.
2. When the picked install's run ends on quota or a rate limit, or the ledger refuses its start for quota, run the same command again and pass no `decision_matrix.py resolve --out` for it: it asks for quota live, and that reply decides. When its dispatch fails for another cause, add `decision_matrix.py resolve --out failed:<install>:<model>:<cause>`, with the cause `unreachable`, `login`, `sandbox`, `permission`, `launch` or `environment`, and take the next line. Use a subagent of your own host with fresh context only when no line remains, and say that the opinion comes from the same family.

Load the `delegate` skill and the host config for the invocation commands and read-only flags. Requires the `delegate` skill installed beside this one. When it is missing, tell the user to add it (`npx skills add https://github.com/finolabs/vibecode/tree/<release tag> --skill delegate`, or install the whole plugin) and stop.

## The briefing

The advisor has zero context:

- the question, sharply;
- what you have considered and ruled out;
- relevant files by path, for the advisor to read itself;
- the ask: "Give me a recommendation, with reasoning and the evidence you used."

If the arguments reference another skill (`/name` or `$name`), tell the advisor: "Invoke the `<name>` skill against this task before anything else," and pass the remaining arguments as that skill's input.

End every briefing with:

```
This is analysis only. Do NOT edit, create, or delete any files. Do NOT write code.
```

## Run and synthesize

Dispatch with a budget and hard cap from `delegate` "Budget and liveness" and record it in the ledger with `--kind advise` and the question's difficulty as `--grade` and numeric `--level`. Read the answer, check its claims against the code where they matter, then give the user the advisor's verdict and your own recommendation, saying where you agree and where you differ. Where you differ on a point that changes direction, give the user both arguments and let them decide. When the user is away without a lease, take the option that can be undone, record who settled it, and hold the part of the work that depends on a point you cannot undo until the user answers; never settle it by weighing the two opinions.

For ongoing input, send follow-ups to the same advisor: a session or a resumable run keeps its context; a one-shot headless run gets a new prompt that carries the earlier question and answer. Start fresh when the topic shifts.
