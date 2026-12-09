# Accepting someone else's work

The procedure that `SKILL.md` "Accepting someone else's work" points to: the coordinator's check of a delegated report, the delegate's receipt, `verify_claim.py` and its brief, and the ledger gate.

Testing happens once per layer. The delegate writes a failing test first, turns it green on the modules it touches, and its single local run writes the receipt that is the acceptance evidence. The coordinator checks the branch and base, every hunk's acceptance-criterion trace, and the delegate's test output and receipt before accepting a delegated report, and runs none of the delegate's tests again (advisory, agent judgment; the receipt itself is script-enforced, see the ledger gate below). A spec's integrated check (an owner rehearsal, a verification table) runs once, after the spec's last pull request lands.

With no approved check list, the delegate runs the brief's tests with the self-contained command:

```text
python3 -I <this skill folder>/scripts/verify_claim.py --brief <json> --base <full commit id> --head <reported full commit id> --ledger-id <dispatch id> --checkout <task checkout> --requests-out <new private local file>
```

The JSON brief is an explicit execution contract approved by the coordinator (advisory, agent judgment): `scope` is a list of relative file names or glob patterns; `tests` is a nonempty list of argv arrays, never shell command strings; `criteria` is a list of objects with identifiers `C1` through `C9999` and an English `question`. For example:

```json
{"scope":["src/parser.py","tests/test_parser.py"],"tests":[["python3","-I","tests/test_parser.py"]],"criteria":[{"id":"C1","question":"The supplied evidence shows the parser rejects empty input."}]}
```

List whole test modules and their traced consumers; never list a full suite (advisory, agent judgment). The script refuses shells and full-suite discovery, runs exactly the listed argv arrays with no shell, each launched through `heavy_run.py` so it takes the machine-wide heavy-job lock (it waits for a held lock, and a wait that ends at the cap reports the holder), limits each command to 300 seconds of run time (exit 124) and 64 KiB combined output, and stops the test's process group past either limit. The coordinator confirms that any custom test command is targeted; a script cannot infer its coverage (advisory, agent judgment).

`verify_claim.py` checks the reported head, ancestor base, clean checkout before and after testing, changed-file scope and test exits. It prints `PASS`/`FAIL` plus the evidence, then writes a metadata-only `verify` receipt through `record.py` (script-enforced). Exits: 0 for passing mechanics, 1 for failed mechanics, 2 for invalid input or unavailable evidence/storage. Exit 0 grants no acceptance. The receipt holds head, checkout hash, test/mechanical results, an evidence-packet digest and each criterion's identifier, answer, source and fallback flag; no criterion text,
commands, output or paths.

For a criterion comparing two documents, use `{"id":"C2","documents":[{"path":"docs/first.md","question":"The document states the reset interval is fifteen minutes."},{"path":"docs/second.md","question":"The document states the reset interval is fifteen minutes."}]}`. The coordinator splits the criterion into equivalent positive statements per document (advisory, agent judgment); the script reads each independently at the reported head, asks once per document and compares answers in code. Both must be `yes` for support; either `no` is reported as `no`, otherwise
`insufficient`. Two `no` answers never prove agreement.

Read [judgments.md](judgments.md) for each semantic check, host-answer completion, fallback and validation.

After the coordinator decides to accept, `delegate`'s `ledger.py finish --outcome accepted --checkout <task checkout>` requires a passing receipt of that dispatch for that checkout and its current head; a missing receipt, one of another dispatch or checkout, one for an older head and a checkout changed since the run are refused (script-enforced). The delegate's own run writes it on one of two paths. With an approved check list, `checks.py run --dispatch <dispatch id>` on the clean committed task checkout runs the whole list, every check through the heavy-job lock: only a whole-list pass on a clean tree whose head and list did not move writes the receipt, and every run with `--dispatch` first removes the dispatch's earlier receipt (script-enforced). Without a list, the delegate's `verify_claim.py` run over the brief's tests writes it. Either way the coordinator reads the receipt and the report and starts no test; no hosted run is required for it.
`verify_claim.py` verifies an implementation head and its test receipt; it does not read the dispatch kind. A review dispatch produces a posted review, not a receipt: after reading the posted marker (advisory, agent judgment), accept it with `ledger.py finish <id> --outcome accepted --head <reviewed head> --review-url <comment URL>`, which needs no receipt, checks the URL by pattern only and records `review_posted` (script-enforced).
This gate covers delegated work in the ledger only; the coordinator's own work stays under the review gate and an agent bypassing the ledger is not blocked.
