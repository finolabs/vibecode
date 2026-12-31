# Accepting someone else's work

Test once per layer (advisory). The delegate proves red then green on touched modules and writes the scoped receipt. The host reads it and reruns verification only for sandbox blocks. Run one integrated check after the last PR lands.

The delegate runs the brief's own tests with the self-contained command, also when the repository has a check list:

```text
python3 -I <this skill folder>/scripts/verify_claim.py --brief <json> --base <full commit id> --head <reported full commit id> --ledger-id <dispatch id> --checkout <task checkout> --requests-out <new private local file>
```

The coordinator approves the JSON brief (advisory). Use relative file names or globs for `scope`, a nonempty list of argv arrays for `tests`, and objects with IDs `C1` through `C9999` and English questions for `criteria`.

```json
{"scope":["src/parser.py","tests/test_parser.py"],"tests":[["python3","-I","tests/test_parser.py"]],"criteria":[{"id":"C1","question":"The supplied evidence shows the parser rejects empty input."}]}
```

List targeted, bare argv arrays for whole modules and traced consumers. In the shared sandbox, list at most two unittest modules per command. Larger groups are refused before testing. The verifier refuses shells, discovery and lock wrappers. It reuses matching clean-head passes and runs the rest under the lock (300 seconds, 64 KiB output per test; a capped wait records `not-run`). Invoke it directly. `--head HEAD` resolves the current commit. A valid `FNL_DISPATCH_ID` supplies the dispatch by default. A passing receipt at the same clean checkout and head skips tests. Use `--again` to rerun or generate a fresh packet. A refusal gives its reason and retires the receipt.

**Worker test receipts.** In a worker run, `verify_claim.py` counts the worker's full-pass `heavy_run.py` test receipts at the same clean head and checkout instead of running those tests again. A whole-module command can also reuse matching passing modules from a standard batch (`docs/specs/worker-mode.md`).

`verify_claim.py` checks the reported head, ancestor base, clean checkout before and after testing, changed-file scope and test exits. It reports `PASS`/`FAIL` (`--full` for detail) and, for a named dispatch, writes a metadata-only `verify` receipt through `record.py` (script-enforced). Exits: 0 passing mechanics, 1 failed mechanics, 2 invalid input or unavailable evidence/storage. Exit 0 grants no acceptance. Tests and their waits share 9 minutes. A WAIT names its cause and exits 1: rerun without `--again`. After the third WAIT in a row, commit, report the receipt as pending and leave the check to the coordinator (advisory). The receipt holds head, checkout hash, results, an evidence-packet digest and each criterion's identifier, answer, source and fallback flag; no text, commands, output or paths.

For a two-document criterion, use `{"id":"C2","documents":[{"path":"docs/first.md","question":"The document states the reset interval is fifteen minutes."},{"path":"docs/second.md","question":"The document states the reset interval is fifteen minutes."}]}`. Split into equivalent positive statements (advisory, agent judgment). The script reads each at the reported head, asks once per document and compares in code. Both must be `yes` for support; either `no` is reported as `no`, otherwise
`insufficient`. Two `no` answers never prove agreement.

Read [judgments.md](judgments.md) for each semantic check, host-answer completion, fallback and validation.

After the coordinator decides to accept, `delegate`'s `ledger.py finish --outcome accepted --checkout <task checkout>` requires a passing receipt of that dispatch for that checkout and its current head; a missing, foreign, older-head or changed-checkout receipt is refused (script-enforced). The delegate writes it with `verify_claim.py`, or with `checks.py run --dispatch <dispatch id>` when its task is the version check; `delegate` `references/accept.md` has the full gate.
`verify_claim.py` verifies an implementation head and its test receipt; it does not read the dispatch kind. A review dispatch produces a posted review, not a receipt: after reading the posted marker (advisory, agent judgment), accept it with `ledger.py finish <id> --outcome accepted --head <reviewed head> --review-url <comment URL>`, which needs no receipt, checks the URL by pattern only and records `review_posted` (script-enforced).
This gate covers delegated work in the ledger only; the coordinator's own work stays under the review gate and an agent bypassing the ledger is not blocked.
