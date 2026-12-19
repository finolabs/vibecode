# Verify setup details

The agent passes preview tokens and digests between commands. Never ask the user to type one. If the host denies the approved write, give the user one complete command to copy, with all paths and values filled in.

## Cloud workflow (optional, its own question)

Only after a list is saved, for a GitHub repository; never during an away lease, as CI configuration is a shared setting (advisory). Run `checks_setup.py ci preview [--branch <default branch>]`, show it, then ask: "Write this workflow file to the repository?"
Yes: A new file in `.github/workflows` runs the checks on pull requests, default-branch pushes and weekly, skipping document-only changes. What could go wrong: it runs the repository's code in the cloud; a required check on a skipped document-only pull request may stay pending. You review and commit it.
No: Write no workflow.
Undo: Delete the file, or restore the backup shown.
Choices: "Yes, write the workflow" / "No, leave CI unchanged".
On yes run `checks_setup.py ci apply --yes --digest <Digest>`; an existing file needs a second yes ("Replace the existing workflow file? A backup is kept.") and `--replace-existing`. Limits and `checks.py usage`: `verify`'s `references/ci.md`.
