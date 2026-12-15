# Tool choice

| Work | Tool |
| --- | --- |
| Rules, briefs, handovers and code about to be edited | File-read tool with a line range |
| Counting, filtering or searching logs, large JSON or long listings | `ctx_execute` when present, else a short script that prints only the answer |
| Tests, `delegate_env.py` dispatches and commands that write to Git | Bash only |

This guidance is advisory (agent judgment).
