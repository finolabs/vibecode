# Release 0.4.7

Status: in progress

The four changes are merged into `main`. The release checks are open.

## Why 0.4.7

- **Stop asking what the owner already gave.** `/afk start` now treats a ticked repository as having full authority: agents merge, deploy and tag when the gates pass, and take more work from the backlog. You name only what to forbid.
- **Keep publishing in your hands.** A package, public release or post, or a tag or deploy that causes one, still needs your yes recorded in the lease. This is a rule agents follow; `afk.py check` does not enforce it.
- **No questions while you are away.** The Claude Code desktop wrap-up box could still ask you something. The question gate now denies that.
- **Post a review without a draft file.** A reviewer that cannot write files can pipe its report to the posting command.

## Pull requests

These four pull requests went straight into `main`. Each had its own code and security review and a full hosted test run.

| PR | Merge | What users see |
| --- | --- | --- |
| #772 | `79293d77` | A reviewer that cannot write files can pass its report straight to the posting command. |
| #773 | `c8e0db10` | During a lease on Claude Code, a desktop wrap-up with a question or answer buttons is denied. |
| #774 | `96eae78b` | A ticked repository has full authority by default; publishing needs a recorded yes; an empty queue is refilled from the backlog. |
| #775 | `5061bffc` | The `/setup` texts name the publishing exception, and the overlay draft keeps publishing rules. |

## Release gate

- [x] Merge the four implementation pull requests, each with code and security reviews and a full hosted test run.
- [x] Prepare the dated changelog, README, upgrade notes, release record and three manifests.
- [ ] Pass the drift check and confirm the README and manifests at the final release head.
- [ ] Record full-suite evidence and the required reviews at the release head.
- [ ] Merge the release pull request on the owner's go or under auto-merge.
- [ ] Record the backlog completeness assessment and obtain owner approval to tag and publish `v0.4.7`.

## Not proven

- The denial of a wrap-up question was tried on Claude Code with a stand-in server, not inside the desktop app.
- The new afk authority was not tried in a real lease.

## Drift review

The rows compare `main` with `v0.4.6`. Rows that name this pull request give the text checked before it has a merge number.

| Place | Result |
| --- | --- |
