# Release 0.4.8

Status: in progress; the seven changes are merged into `main`, not tagged or published.

## Why 0.4.8

- **Quota you can trust.** Stored readings were sometimes wrong: an install with quota left was skipped. Every decision now asks the program live.
- **Less asking about check lists.** With Check lists on, agents save and extend a repository's test commands from what it declares. A change that would weaken the list still asks you.
- **Fewer test runs.** A delegated task runs the tests its brief names, and a repository without hosted checks can merge on a passing run of its approved list.
- **Delegated runs in auto mode.** `/setup` can add one auto mode rule, so Claude Code may start the other agents through the plugin's wrapper.
- **Try before asking.** Agents are told to do setup and tests themselves before they ask you.
- **Smaller fixes.** A review is not finished with a comment link missing, and the merge check blocks when the hosted checks cannot be read.

## Pull requests

These seven pull requests went straight into `main`. Each had its own code and security review and a full hosted test run.

| PR | Merge | What users see |
| --- | --- | --- |
| #777 | `1d36a212` | The run-name gate checks delegated launches in desktop and Code Mode sessions and from background shell scripts. |
| #778 | `acf4bcbb` | `/setup` can add one auto mode rule for delegated runs; the shared sandbox denies writes to the `plugins` folders. |
| #779 | `17472b4a` | Agents try setup, runs and tests themselves before asking you. |
| #780 | `5ac82dac` | A review that names a model its host cannot run is not posted; one odd usage reply no longer means "no plan limits". |
| #781 | `cec938cc` | Automatic check lists, fewer test runs and merges without hosted checks; the merge-tree budget check is gone. |
| #782 | `08fdc351` | Quota is read live for every decision. |
| #783 | `446b7ff6` | `ledger.py finish` refuses a review that leaves out a comment link. |

## Release gate

- [x] Merge the seven implementation pull requests, each with code and security reviews and a full hosted test run.
- [x] Prepare the dated changelog, README, upgrade notes, release record and three manifests.
- [ ] Pass the drift check and confirm the README and manifests at the final release head.
- [ ] Update the diagrams that still describe stored quota readings (separate pull request).
- [ ] Record full-suite evidence and the required reviews at the release head.
- [ ] Merge the release pull request on the owner's go or under auto-merge.
- [ ] Obtain owner approval to tag and publish `v0.4.8`.

## Not proven

- A check list saved by an agent in a real repository.
- A real expired login renewed during a quota read.
- The auto mode rule on a second real install.

## Drift review

The rows compare `main` with `v0.4.7`. Rows that name this pull request give the text checked before it has a merge number.

| Place | Result |
| --- | --- |
