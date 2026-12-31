---
name: review
description: Review code, security, UI and docs, or improve and design screens. Use when a story or increment is done, before merge, to brief a reviewer or resolve findings, for UI changes or sensitive boundaries (auth, permissions, tenancy, private data, secrets, untrusted input, payments, file or network access), or for requests like "make this screen better" and "design a new screen".
---

# Review

Use `/review` or `/review code|security|ui|docs`. Open only the matching references.

| Request or change | Read |
| --- | --- |
| Code verdict, completed story, reviewer brief or findings | [Code review](references/code.md) |
| Security verdict or sensitive boundary | [Security review](references/security.md) and the applicable [diff review rules](references/code.md) |
| UI verdict or user-facing change | [UI review](references/ui/review.md) |
| Improve, fix or design a screen | [UI review](references/ui/review.md), then only the applicable steps |
| Docs verdict | [Docs review](references/docs.md) |
| Pull request review, posting or merge | [Pull requests](references/pull-requests.md) and the required kinds it identifies |

Use the user's language, keeping technical names unchanged (advisory, agent judgment). Approval binds to the reviewed bytes. Missing required proof stays open. An equivalent check needs its reason and evidence. Review grants no host, push, merge, deploy or publish authority.
