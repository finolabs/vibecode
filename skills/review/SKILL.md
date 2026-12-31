---
name: review
description: Review code, security, UI and docs. Use after a story, before merge, to brief reviewers, resolve findings, or for UI changes or sensitive boundaries (auth, permissions, tenancy, private data, secrets, untrusted input, payments, file/network). Also use for "make this screen better" and "design a new screen".
---

# Review

Use `/review` or `/review code|security|ui|docs`. Read matching rows.

| Request or change | Read |
| --- | --- |
| Code verdict, completed story, reviewer brief or findings | [Code review](references/code.md) |
| Security verdict or sensitive boundary | [Security review](references/security.md) and the applicable [diff review rules](references/code.md) |
| UI verdict or change | [UI review](references/ui/review.md) |
| Improve, fix or design UI | [UI review](references/ui/review.md), then only the applicable steps |
| Docs verdict | [Docs review](references/docs.md) |
| Pull request review, posting or merge | [Pull requests](references/pull-requests.md) and the required kinds it identifies |

Use the user’s language and keep technical names (advisory, agent judgment). Approve reviewed bytes only. Missing proof stays open. Give reasons and evidence for equivalent checks. Review grants no host, push, merge, deploy or publish authority.
