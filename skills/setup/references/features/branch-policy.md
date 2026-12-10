# Change one branch's up-to-date requirement

Needs: your existing GitHub administration permission, your own `gh` login and one explicitly named github.com repository and branch. Apply and undo also need a local desktop confirmation dialog (macOS, or Linux with Zenity). This feature opens only on a direct request. The bare setup, doctor, merge gate, hooks and workers never start the writer.

For a diagnosis, follow [the up-to-date doctor](../check.md#up-to-date-doctor). For a change, give the user the commands below to run directly. The user chooses the target and whether to require an up-to-date head. A delegate must never operate or automate the confirmation dialog (advisory, agent judgment).

## Preview and apply

1. Run `python3 -I <this skill folder>/scripts/uptodate_writer.py OWNER/REPO --branch BASE --set off` to preview relaxing strictness. Use `--set on` to require an up-to-date head. The preview reads policy through `gh api` and prints the source, field, old and new values, protections to preserve, integration risk and SHA-256 digest.
2. Review that output. Relaxing strictness can save repeated updates, but two individually green changes can fail together. The merged-tree preflight covers configured budgets only. A later base advance or a merge outside the plugin can escape it.
3. To proceed, repeat the same command with `--apply-preview SHA256`, using the full printed digest. The writer shows the exact preview in a local dialog. **Yes** authorizes this change once. **Cancel**, a closed or unavailable dialog, and timeout stop the operation.
4. Keep the printed backup ID. The writer revalidates identity, authority, exclusive scope and settings, saves a private rollback record, then changes only the identified rule's `requiresStrictStatusChecks` field. It compares the effective setting and all other observed protections after the write. GitHub enforces the login's actual write permission.

The writer accepts a single exact classic rule with existing required checks. An overlapping or inherited status-check rule, unreadable policy, wildcard or ambiguous target stops the operation. A ruleset update would replace a rules collection, so those targets support diagnosis only. Another administrator can edit policy between requests. A failed or uncertain verification leaves the backup available and reports failure. Inspect the current policy before taking further action.

## Undo

Run `python3 -I <this skill folder>/scripts/uptodate_writer.py OWNER/REPO --branch BASE --undo BACKUP_ID`. The writer compares the current target and protection settings with the expected result of the backed-up change. Drift or a superseding verified change refuses undo.

Review the reverse preview, then repeat the undo command with its own `--apply-preview SHA256`. The same desktop confirmation, backup and read-back apply. The backup holds only rollback metadata under the data root's private `state/branch-policy/` folder. Removing it gives up that undo.
