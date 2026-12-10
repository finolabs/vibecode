# Accepting someone else's work

The procedure for `SKILL.md` "Accepting someone else's work": the coordinator's check, the delegate's receipt, `verify_claim.py`, its brief and the ledger gate.

Testing happens once per layer. The delegate writes a failing test first, turns it green on the modules it touches, and its single local run writes the receipt, which is the acceptance evidence. The coordinator checks the branch and base, every hunk's acceptance-criterion trace, and the delegate's test output and receipt, and reruns no test (advisory, agent judgment). A spec's integrated check runs once, after its last pull request lands.

With no approved check list, the delegate runs the brief's tests with the self-contained command:

```text
python3 -I <this skill folder>/scripts/verify_claim.py --brief <json> --base <full commit id> --head <reported full commit id> --ledger-id <dispatch id> --checkout <task checkout> --requests-out <new private local file>
```

The JSON brief is an explicit execution contract approved by the coordinator (advisory, agent judgment): `scope` is a list of relative file names or glob patterns; `tests` is a nonempty list of argv arrays, never shell command strings; `criteria` is a list of objects with identifiers `C1` through `C9999` and an English `question`. For example:

```json
{"scope":["src/parser.py","tests/test_parser.py"],"tests":[["python3","-I","tests/test_parser.py"]],"criteria":[{"id":"C1","question":"The supplied evidence shows the parser rejects empty input."}]}
```

List whole test modules and their traced consumers, never a full suite; the coordinator confirms a custom command is targeted (advisory, agent judgment). The script refuses shells and full-suite discovery, runs exactly the listed argv arrays with no shell, each under the heavy-job lock (a capped wait prints `WAIT`, records `not-run`), and limits each to 300 seconds (exit 124) and 64 KiB output (the run fails; the rest is discarded until the wrapper's own deadline ends the test). List each test as its bare command: an argv that names `heavy_run.py` is refused, since the script adds the lock itself. Every invocation that names a dispatch first removes that dispatch's old receipt, a refused one included (script-enforced). Run `verify_claim.py` directly, never under an outer `heavy_run.py run`: it takes the lock per test.

**Worker test receipts.** In a worker run, `verify_claim.py` counts the worker's full-pass `heavy_run.py` test receipts at the same clean head and checkout instead of running those tests again (script-enforced; `docs/specs/worker-mode.md`).

`verify_claim.py` checks the reported head, ancestor base, clean checkout before and after testing, changed-file scope and test exits. It prints `PASS`/`FAIL` plus the evidence, then writes a metadata-only `verify` receipt through `record.py` (script-enforced). Exits: 0 for passing mechanics, 1 for failed mechanics, 2 for invalid input or unavailable evidence/storage. Exit 0 grants no acceptance. The receipt holds head, checkout hash, results, an evidence-packet digest and each criterion's identifier, answer, source and fallback flag; no text, commands, output or paths.

For a criterion comparing two documents, use `{"id":"C2","documents":[{"path":"docs/first.md","question":"The document states the reset interval is fifteen minutes."},{"path":"docs/second.md","question":"The document states the reset interval is fifteen minutes."}]}`. The coordinator splits the criterion into equivalent positive statements per document (advisory, agent judgment); the script reads each independently at the reported head, asks once per document and compares answers in code. Both must be `yes` for support; either `no` is reported as `no`, otherwise
`insufficient`. Two `no` answers never prove agreement.

Read [judgments.md](judgments.md) for each semantic check, host-answer completion, fallback and validation.

After the coordinator decides to accept, `delegate`'s `ledger.py finish --outcome accepted --checkout <task checkout>` requires a passing receipt of that dispatch for that checkout and its current head; a missing, foreign, older-head or changed-checkout receipt is refused (script-enforced). The delegate writes it with `checks.py run --dispatch <dispatch id>` (approved check list) or else `verify_claim.py`; `delegate` `references/accept.md` has the full gate.
`verify_claim.py` verifies an implementation head and its test receipt; it does not read the dispatch kind. A review dispatch produces a posted review, not a receipt: after reading the posted marker (advisory, agent judgment), accept it with `ledger.py finish <id> --outcome accepted --head <reviewed head> --review-url <comment URL>`, which needs no receipt, checks the URL by pattern only and records `review_posted` (script-enforced).
This gate covers delegated work in the ledger only; the coordinator's own work stays under the review gate and an agent bypassing the ledger is not blocked.
