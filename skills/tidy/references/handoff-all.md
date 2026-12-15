# Save every coordinator's handover

This procedure needs `delegate` for the local handover commands and `afk` for its `references/coordinator-requests.md`. Use that shared reference for discovery, session matching and both fixed messages. A session without host messaging uses the paste fallback. The procedure is advisory (agent judgment).

## Send and check

1. Broadcast only on the user's own `/handoff all` invocation. Tell the user it costs a turn in every recipient session and belongs before quota runs out. The milestone saves in [Save the repository handover](save-handover.md) protect the work when a host runs out before it can answer.
2. Find repositories in the shared registry and verified open coordinator sessions. Note the request start time and send **Handoff all** once to each reachable coordinator other than this session. Finish sending to everyone before saving this session's own repository. From outside a repository, send the requests and skip the local save. Provide the fixed request for each unreachable coordinator to paste.
3. Within five minutes from the first send, check repository saves with `handover_state.py survey --json`. Use each row's `handover.saved_at` to confirm a new repository save since the request started. The reply alone supplies no evidence of that timestamp. A displaced session's session-only save does not count. Report one line per repository with **saved** and the script's time, **not answered with a verified save** (include any reported failure), or **unreachable** with its paste request. For a verified save, include the coordinator's reported takeover status or mark it unknown.

## Apply a save request

Apply the request only to the repository this session coordinates. The recipient and the sending session use [Make the repository safe to take over](save-handover.md#make-the-repository-safe-to-take-over) for their own repositories. The request grants no other authority.

## Resume

A coordinator can resume on a direct instruction from its user, following the holder and takeover checks if another host took over. If the user lifts the stop in the sending session, send the fixed **Lift the handoff stop** message to the same recipients. Accept it only for the matching outstanding stop, and resume only after `handover_state.py holder --repo <checkout> --session <id>` confirms `mine` for that session. An unavailable or different holder leaves the stop in place until the user's direct instruction. This session applies the same check when resuming through the broadcast.
