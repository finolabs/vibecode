# Proportion

In `auto`, delegate writing and running tests at the chosen level. The host reads receipts and follows `verify` "Accepting someone else's work" for a check the delegate's sandbox cannot run (advisory, agent judgment).

Enforcer: agent judgment (advisory), with script pointers below.

- **Test count.** Cover each fixed defect or new behavior once.
- **Release unit test plans.** Use the release scale in the brief and the affected modules `select_tests.py` picks. When `release_stage.py` prints a test-plan advisory, revisit the planned scope once. Tests the repository requires and the full release test point still run.
- **No artificial load.** Use deterministic signals, injected clocks or events for timing tests. Artificial CPU or memory load, stress tools and parallel repeat runs are forbidden. Run any one file at most ten times, in sequence. Script: `heavy_run.py`.
- **A class of inputs.** When the fixed bug belongs to a class of inputs (a numeric boundary or format family), sweep that class in one property test.
- **UI iteration.** Serve the build and run at most one targeted check. Run a full suite once, after the owner approves the look and asks for the suite.
- **Browsers.** Use one browser unless the change depends on the browser engine.
- **Fixtures.** Use personal-scale fixtures (about 1,000 items). Run at larger scales only at the owner's request.
- **A wait that gives up is not a test result.** Report "no test ran". Script: `heavy_run.py`.

## Test levels

Owner decision, 04/12/2026. A level covers every way to verify: automated tests, paid evals, real runs, a trial by the user. Take the lowest one that fits.

| Level | What runs | When |
| --- | --- | --- |
| 0 | Nothing more | The evidence at hand already answers it, or a mistake is cheap to see and undo |
| 1 | One targeted test of the change | The default |
| 2 | Level 1 plus the traced consumers | Shared code, a contract or a data format changed |
| 3 | One real run of the main new behavior, each case once | Code tests cannot show it: an agent following instructions, a host, a real service |
| 4 | Repeats, a full suite, several environments or a wide case list | A failure could lose data or money, open a security hole or be hard to undo; or the owner asked |

- **Before you propose level 3 or 4**, write three things: the question it answers that tests, reviews and earlier runs did not; its cost in money, time and the user's attention; and when it stops. No such question means no proposal.
- **One pass first.** Run each case once. A failure is read before anything runs again, and only that case repeats. Ask for repeats to measure a rate only when the decision depends on the rate.
- **Choose cases by risk.** Take the main path and the cases whose failure would hurt, not every case that exists. Rare cases that review already covered stay out.
- **Not a release condition by default.** A paid run or a trial by the user holds a release only at level 4 or when the owner says so. Otherwise name what was not tried and go on.
- **The level is set by the change**, not by the host, the model or how long the session has run. A list someone wrote earlier (a spec, a checklist, another agent's plan) is graded again before it is proposed; a check that a repository's rules or the owner require still runs.
