# Proportion

Enforcer: agent judgment (advisory), with script pointers below.

- **Test count.** Cover each fixed defect or new behavior once.
- **No artificial load.** Use deterministic signals, injected clocks or events for timing tests. Artificial CPU or memory load, stress tools and parallel repeat runs are forbidden. Run any one file at most ten times, in sequence. Script: `heavy_run.py`.
- **A class of inputs.** When the fixed bug belongs to a class of inputs (a numeric boundary or format family), sweep that class in one property test.
- **UI iteration.** Serve the build and run at most one targeted check. Run a full suite once, after the owner approves the look and asks for the suite.
- **Browsers.** Use one browser unless the change depends on the browser engine.
- **Fixtures.** Use personal-scale fixtures (about 1,000 items). Run at larger scales only at the owner's request.
- **A wait that gives up is not a test result.** Report "no test ran". Script: `heavy_run.py`.
