---
name: review
description: Review code, security, UI and docs, and improve or design screens, slides or charts ("make it look better", "AI slop"). Use after a story, before merge, to brief a reviewer, resolve findings, or for UI changes or sensitive boundaries (auth, permissions, tenancy, private data, secrets, untrusted input, payments, files).
---

# Review

Use `/review [code|security|ui|docs]`. Read matching rows. Name runs as `tidy` "Titles" says.

| Request | Read |
| --- | --- |
| Code, completed story, reviewer brief or findings | [Code review](references/code.md) |
| Security or sensitive boundary | [Security review](references/security.md) and applicable [diff rules](references/code.md) |
| Review, improve, fix or design UI | [UI review](references/ui/review.md) |
| Docs | [Docs review](references/docs.md) |
| Pull request review, posting or merge | [Pull requests](references/pull-requests.md) and required kinds |

**Advisory (agent judgment):** Talk to the user in the language they are using, including questions and option labels; keep command names, flags, file paths, skill names and other technical names unchanged.

Approval binds to reviewed bytes. Changes to affected code reopen the gate. Missing proof stays open. Give reasons and evidence for equivalent checks. Review grants no host access or push, merge, deploy or publish authority.
