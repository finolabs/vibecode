# Codex quota from its own session files

Status: released; in 0.4.4, and removed by the owner's decision of 30/12/2026.

From 0.4.4 to 0.4.7 a reading of a Codex install could come from that install's own session files. Those numbers were as old as the last Codex answer, so a decision could rest on a window that had already reopened. Codex quota now comes only from `codex app-server`, asked live by the command that needs it, and `FNL_QUOTA_FEED` has no effect. See [Quota read live for every decision](quota-on-demand.md).
