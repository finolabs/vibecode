#!/usr/bin/env python3
"""Merge check for a GitHub pull request under the review gate.

Reads the pull request with `gh` and applies "Pull requests" rules 4 and 7 of
`review`: it computes the review kinds the pull request needs from its
changed files (docs/specs/review-kinds.md), and for the current head the latest
unedited `fnl-review` marker of each required kind from an author with write
access must be APPROVE; a pull request from an author without write access also
needs an owner's approving review on the head; checks must pass. When the
pull request's base commit has adopted the gate (its `CLAUDE.md` or
`AGENTS.md` has a `## Agent skills` section naming `review` with finolabs-vibecode, or a legacy gate name), the body
must also carry one router marker line, whose `add=` suffix (or older `ui=yes`)
may add review kinds but never removes one. Prints one line per condition and exits 0 when the
merge may go ahead, 1 when it is blocked, 2 when it cannot tell.

Usage:
  merge_check.py <number> --repo owner/name          the merge check
  merge_check.py <number> --repo owner/name --kinds  the review kinds the changed files need
  merge_check.py <number> --repo owner/name --lane   alias of --kinds; exits 0 only for docs alone
  merge_check.py <number> --repo owner/name --independent  require other-family reviews
  merge_check.py <number> --repo owner/name --independent --preflight
                                                       report blockers without recording a verdict or receipt
  merge_check.py <number> --repo owner/name --independent --fallback-family <family>
                                                       same-family reviews while away, no other family reachable
  merge_check.py <number> --repo owner/name --ci-context <name>
                                                       the merge check as a hosted status named <name>
  merge_check.py <number> --repo owner/name --auto-merge
                                                       the merge check, then whether the host may merge
                                                       without asking (docs/specs/auto-merge.md)

Comment bodies are data: the first line is read as a marker, and beyond it only the review-round structure
(docs/specs/review-rounds.md, grammar in review_pr.py): an APPROVE counts only when it rules exactly the open earlier
ids of its kind (an approval considered for carry included), else it is skipped as if absent; while the docs kind has
open ids only a docs marker decides it. For each required kind the first stop due at the current head prints a
`stop due:` line in every mode; it never changes the verdict or exit status, and `checkpoint due` stays separate.
The pull request body is data too: only whole lines are matched as a marker.
Adoption is read through the GitHub contents API pinned to the base commit,
never from the head; the ordinary check needs no local clone.

When the current checkout's repository has the local-receipt mode on (in its
approved check file, set only by setup), Lightweight CI's receipt written by
verify's `checks.py run` is required (review-merge-throughput part C3): it
matches only when its repository code, head and check-list digest all match
this checkout's repository, the pull request head and the current list. A receipt
with checks that failed before also requires the pull request's current base. A
missing or mismatched receipt blocks even when hosted checks passed (the line
names why); a matching one stands in for hosted checks that are missing or not
passing, except while they are still running and for a carried review (with
--auto-merge only where no hosted check is reported or due, and with no check
that failed before: `auto_receipt_problem`); the line then reads
`checks: local receipt (<head>)`. The receipt is consulted only when the
checkout's `origin` remote (read with git; a github.com https or ssh URL) names
the `--repo` repository; when it names another github.com repository the mode
does not apply to `--repo` and hosted checks decide, and when it is missing,
ambiguous or unreadable the line says `local receipt: checkout is not
<owner/name>`. The receipt is self-reported. With the mode off nothing changes.

Deferred tests (docs/specs/review-scope.md I2, I4.4): when the current checkout's `origin` names `--repo` and its
project settings leave `deferred-tests` on (absent means on, but then a head with no batch receipt keeps the hosted
rule; an unreadable or unapproved file means off), the checks
line takes the newest batch receipt `heavy_run.py run --batch` kept for this repository at the pull request head. It
matches when the checkout was clean before and after, every module ran, every failure is in the baseline (a baseline
that masks one must be the pull request's merge base), and its modules cover those `select_tests.py` picks for the
changed files at the head (every test module for a head branch `dev/vX.Y.Z`); the line then reads
`checks: batch <id> (<head>)` and lists the baseline-masked test ids after `baseline-masked:`. A present hosted check
that failed blocks whatever `hosted-ci` says, and one still running holds the line; without a matching receipt,
hosted checks stand in only where `hosted-ci` is on. A carried review takes the receipt at the final head the same
way; --auto-merge still needs a hosted SUCCESS or that local receipt; a required local receipt must still match. --ci-context reads no
receipt, so the hosted rule stands there.

With --independent during a live away lease, MERGE OK also writes a receipt
(repository, number, head, time) to the lease's private state folder. Since
0.3.3 afk has one mode and `afk.py check` no longer reads it
(docs/specs/afk-one-mode.md).
A light unit with open review findings needs the owner's go: the plain check withholds LIGHT UNIT MERGE OK,
--auto-merge prints AUTO-MERGE NO, and explicit --independent prints MERGE OWNER ONLY instead of MERGE OK (exit 1, no
away receipt; also with --preflight).
With --preflight the plain or independent check keeps its exit codes and
blockers, prints PREFLIGHT OK on success, and writes no metrics event or receipt.

With --independent (docs/specs/routing-resolver.md), independent_families reads the
pull request's author families from review_route.author_families: every family the
local ledger binds to a commit in base..head (an implementation finish with --head or
`ledger.py bind-head`), the head bound, each commit's trailers inside that set. Each
counted marker's second line must name its reviewing family (`Reviewer: <family>`),
the local ledger must hold an accepted review dispatch of that family whose
`reviewed_head` is the head and whose finish recorded `review_posted`, on every
required kind (ui included), and that family must be none of the author families.
The family and model a dispatch counts for are its evidence family and model
(docs/specs/decision-matrix.md part E8): the model the host reported at finish, else
model unknown and family the transport's own only on a single-family program; an
`unknown` family never counts, and a marker's model= must equal the observed model.
One exception (docs/specs/higher-model-reviews.md): a review of any kind by a model that ranks
above every model of its family that wrote the change (the catalog ladder, decision_matrix.model_rank)
counts when the marker and its dispatch both name that full model id and each binding of that family in the range
names its model. Claude Fable and Mythos need no such record, unless one of them is known to have
written part of the change.
No family is inferred from a GitHub login (agents may share a login), a PR body, a
comment's prose or the family routing would pick now, so quota recovery or a role
change never flips the verdict for an unchanged comment. Missing or conflicting
authorship, a marker that names no family and a review with no posting record
refuse. This flag does not establish trusted authors, local test results or Tier 3
path eligibility; those are the afk caller's separate gates.

With --fallback-family <family> as well, under a live away lease the fallback
needs only the lease, <family> as one of the author families, and for each kind either a
counted marker whose second line starts with the exact fallback reviewer line or a
marker naming another family (`Reviewer: <family>`) that has a posted, accepted
review dispatch at the head and is none of the author families; no quota evidence,
router trigger or two-model condition applies (docs/specs/afk-autonomy.md D; afk
has one mode since 0.3.3, docs/specs/afk-one-mode.md).

Outside a lease, current-head markers from the author's own family count only
when the canonical host config's `## Reviews` section records
`- Same-family security fallback: yes (YYYY-MM-DD)` (set in setup; owner decision
17/11/2026, `review` "Who reviews") and all of these hold
(docs/specs/afk-per-project.md D): <family> is one of the author families; every other present
family has positive evidence of being out from replies its programs give during this command
(quota_probe.live_evidence and live_out: a reading for every configured install with a pool its
review of that kind would spend below 10%; a failed reading, no reading or a partial
one supplies no evidence, and a weekly floor supplies no evidence); and each counted
marker's second line starts with the exact fallback reviewer line. When an
enforcer script or instruction file changed, each kind also needs approvals at
the head from two different models, each named as ` model=<name>` right after
the fallback reviewer line; every counted marker of that kind must name its
model, and the latest marker of each model must be APPROVE. The flag runs these checks on both reviews
whatever routing would pick now. Without the flag, a counted marker carrying a
fallback reviewer line blocks. Anything unknown refuses. The ok line then starts
with "outside a lease, by the recorded same-family security fallback". Without
that line, or with `no`, outside a lease the flag refuses.

Review carry (docs/specs/review-carry.md): when a required kind has no counted verdict for the current head, the
review of an earlier head counts if only base merges that change nothing of the pull request lie between them
(review_carry.py proves it from the local clone's objects). The newest head with a marker of that kind decides, the
hosted checks must then have passed on the current head with at least one SUCCESS and no local receipt stands in,
and a carried marker's posting record is looked up at the head it names. Nothing carries with --fallback-family or
for an author without write access; an owner's approving review stays bound to the head. With --independent, the
base merges that walk proves count toward no author family, neither by binding nor by trailer, and a head reached
only through them after the last bound head needs no binding (owner decision, 09/12/2026); any other merge counts
for whoever made it, and with --fallback-family or for an author without write access every merge counts.

With --ci-context <name> (the repository's merge-check workflow, which posts
the result as the commit status <name>), the status named <name> is left out of
the checks, so the check never waits on itself; merge state BLOCKED is accepted,
because a required status that has not passed yet makes GitHub report it, and
GitHub keeps enforcing its own rules; no local receipt is consulted; and while
another hosted check is still running it prints MERGE PENDING and exits 3.

With --auto-merge (docs/specs/auto-merge.md), a MERGE OK is followed by the effective auto-merge setting that
`auto_merge.py` reads for --repo from the working folder (an approved project key whose origin is --repo, else the
user line in the canonical host config's `## Reviews`): on prints AUTO-MERGE OK and exits 0, off prints AUTO-MERGE NO
and exits 1. It implies --independent (--fallback-family still applies), never lets a local receipt stand in for hosted
checks (a required one must still match), needs at least
one check that concluded SUCCESS (skipped or neutral checks alone block), and treats a changed-file list it cannot
read in full as UNKNOWN, never code + security. A blocked or unknown check keeps its own lines and exit
code and the setting is not read. The answer is advisory: nothing here runs or blocks a merge.
A plain or independent MERGE OK notes when auto-merge is on and tells the caller to rerun with --auto-merge, except for light units, a live away lease that covers the repository and recorded away receipts.
Before AUTO-MERGE OK it prints one `note` per other open pull request into the same base branch (at most 20 read)
holding a counted approval, not under an owner exception, that this merge may cost its carry, because both change the
same code or instruction file (docs/specs/review-scope.md Q4); the note is advisory, since that approval's own carry
evidence is not read. A list it cannot read prints one `note` instead. Notes never change the verdict or the exit
status.

Owner exceptions (docs/specs/review-scope.md part D): a marker whose second line names `exception=<comment id>`
counts only at the head it names, only when that comment is an unedited exception marker for that kind, head and
reviewer family written by the login the user's own host CLI reports (`gh api user`, read once, only when some
comment is an exception marker; unreadable means none counts). It prints `ok    <kind> review: owner exception <id>
at <head12>`, never counts as independent (with --independent its dispatch must have recorded that exception; the
family may be an author family, Q7), never carries to a later head, and is manual-only: with --independent or
--auto-merge it prints `MERGE OWNER ONLY` instead of MERGE OK (exit 1, no away receipt), and --auto-merge adds
AUTO-MERGE NO.
With --independent a marker that names no exception, whose dispatch recorded one, counts for nothing.
Owner file (docs/specs/hosted-exceptions.md): for a pull request into a default branch that holds
`.github/merge-check-owner` (one GitHub user ID), the comment's author must also have that ID; a malformed file or a
failed read counts none. The hosted status (--ci-context) reads no login and counts by that ID alone: it notes that the
dispatch is unverified, prints one `exception evidence <ids>:<digest>` line and exits 4, and the workflow posts success
only after `--recheck <ids>:<digest>` reads the same facts again (exit 0; 3 for any change or failed read). Without the
file it counts none and a `note` says so. With
`Diagram sources: static` at the base, every deciding mode and --kinds print a `note` when the pull request changes
`docs/diagrams/` outside the release's diagram pull request (every changed file under `docs/diagrams/`,
`assets/*.png`, `README.md` or `docs/specs/release-*.md`; Q5).
"""

import argparse
import base64
from contextlib import redirect_stdout
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_output import LIMIT as REPORT_LIMIT, bounded_lines
from review_limits import host_text, rework_limit
from review_pr import (CODE, PAGE, TIMEOUT, Unknown, candidates, carry_path_is_docs, check_review_pages, comment_id,
                       comment_marker, counted_exceptions, decide, due_stops, exception_evidence, exception_field,
                       exception_refusal, exception_unchanged, gh, hosted_exceptions, instruction_path, latest, login,
                       path_class, permission, raw_marker, read_pull_request, relayed, review_part, rework_rounds,
                       routed_for, run_gh, same_comment, stop_line, writer_check)

KIND_ORDER = ("code", "security", "docs", "ui")
REVIEW_STATES = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}
CHECK_OK = {"SUCCESS", "NEUTRAL", "SKIPPED"}
MERGEABLE = {"CLEAN", "HAS_HOOKS", "UNSTABLE"}
FIELDS = "author,headRefOid,comments,reviews,statusCheckRollup,mergeStateStatus,state,body"

# The router marker: the values `delegate`'s `record.py router` accepts.
DEPTHS = ("MIN", "NORMAL", "DEEP")
TRIGGERS = ("none", "contract", "security", "privacy", "permission", "migration", "dependency",
            "uncertainty", "consumers", "irreversible", "calculation", "prediction", "input")
# `ui=` is the older UI suffix and `add=` names review kinds the agent adds to the floor (docs/specs/review-kinds.md).
ROUTER = re.compile(r"<!-- fnl-router depth=(%s) trigger=(%s)(?: ui=(yes|no))?(?: add=((?:%s)(?:,(?:%s))*))? -->"
                    % ("|".join(DEPTHS), "|".join(TRIGGERS), "|".join(KIND_ORDER), "|".join(KIND_ORDER)))
ADOPTION_FILES = ("CLAUDE.md", "AGENTS.md")
ADOPTION_TOKEN = re.compile(r"(?<![\w-])(?:fnl-)?review-gate(?![\w-])")
# Until 29/11/2026 naming `ui-review-gate` there opted in to the UI review marker; the floor now asks for a UI review
# from the changed files (docs/specs/review-kinds.md decision 4), and this token is no longer read by the check.
UI_ADOPTION_TOKEN = re.compile(r"(?<![\w-])ui-review-gate(?![\w-])")
REVIEW_TOKEN = re.compile(r"(?<!`)`review`(?!`)")
PLUGIN_TOKEN = re.compile(r"(?<![\w-])finolabs-vibecode(?![\w-])", re.I)
ADOPTION_CAP = 256 * 1024  # maximum size in bytes of one adoption file
SHA = re.compile(r"[0-9a-f]{40}")

# Same-family fallback outside a lease (docs/specs/afk-per-project.md D): a change to one of these enforcer scripts
# needs two models of the family. The list `afk.py` in `delegate` kept until 0.3.3, frozen here since its strict
# classification was removed (docs/specs/afk-one-mode.md).
ENFORCERS = {'afk.py', 'data_root.py', 'parallel_slots.py', 'secret_patterns.py', 'merge_check.py',
             'review_carry.py', 'review_config.py', 'review_limits.py', 'review_pr.py', 'review_route.py', 'run_choice.py',
             'post_review.py',
             'heavy_gate.py', 'run_env.py', 'ledger.py', 'route_pick.py',
             'record.py', 'verify_claim.py', 'git_metadata.py', 'quota_probe.py', 'heavy_run.py', 'delegate_env.py',
             'auto_gate.py', 'mode.py', 'judge.py', 'log_scan.py', 'route_task.py', 'brief_check.py', 'assignments.py',
             'away_lease.py', 'away_gate_hook.py', 'afk_stop_hook.py', 'afk_permit_hook.py',
             'project_store.py', 'project_progress.py', 'afk_overlay.py',
             # The resolver and the trusted defaults it reads decide role pins, evidence family and model rank, and
             # the reachability candidates this gate examines (docs/specs/decision-matrix.md E8).
             'decision_matrix.py', 'matrix_defaults.json'}


def fallback_line(family):
    return f"Reviewer: {family} (same family as the author; no other family reachable)"


# The model a fallback marker names: ` model=<name>` right after the exact fallback line (owner decision 15/11/2026).
FALLBACK_MODEL = re.compile(r" model=([A-Za-z0-9][A-Za-z0-9._:-]{0,79})(?: |$)")


def fallback_model(second, family):
    """The model named on a fallback reviewer line, in lower case, or None when the line or the model is missing."""
    expected = fallback_line(family)
    if not isinstance(second, str) or not second.startswith(expected):
        return None
    match = FALLBACK_MODEL.match(second, len(expected))
    return match[1].casefold() if match else None


# A marker comment's own number (`review_pr.comment_id`, from the comment URL) ties the marker to its dispatch.
# The model a marker's second line names: one ` model=<name>` field on it.
MARKER_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,79}")
# A `model=` field after any boundary (start, whitespace or punctuation), so no spelling hides one.
MODEL_FIELD = re.compile(r"(?<![A-Za-z0-9_.:-])model=([^\s;,()]*)")


def marker_model(second):
    """(model in lower case or None, refusal or None): no ` model=` field is a valid omission; a malformed value or
    more than one field is ambiguous evidence and refuses."""
    fields = MODEL_FIELD.findall(second) if isinstance(second, str) else []
    if not fields:
        return None, None
    if len(fields) > 1 or not MARKER_MODEL.fullmatch(fields[0]):
        return None, "its model= field is malformed or repeated"
    return fields[0].casefold(), None


def tied(families, cid, family, second, model_required=False, kind=None):
    """(dispatch id, None) when the counted marker's own comment `cid` was recorded by an accepted, posted review
    dispatch of `family` at the head (`review_route.posted_reviews`) whose model, when the marker names one and the
    dispatch recorded one, is the marker's; with `model_required` (the two-model rule) both must name the same model.
    With `kind`, the dispatch must also have been routed for that kind (`review_route.dispatch_kinds`, read through
    `families["kinds_of"]`; docs/specs/review-scope.md I6). Else (None, the refusal) (routing-resolver.md decision 9)."""
    reviews = families.get("reviews") if isinstance(families, dict) else None
    record = reviews.get((cid, family)) if reviews is not None and cid is not None else None
    if record is None:
        return None, f"no accepted {family} review dispatch at this head"
    if families.get("subagent_of", lambda dispatch: False)(record[1]):
        if family in families["authors"]:
            return None, "same family as the pull request author"
        model_required = True
    named, refusal = marker_model(second)
    if refusal:
        return None, refusal
    recorded = record[0].casefold() if isinstance(record[0], str) and record[0] else None
    if model_required and (named is None or recorded is None):
        return None, f"the {family} dispatch or its marker names no model"
    # The dispatch's evidence model (decision-matrix.md part E8): a marker that names a model the dispatch did not
    # observe is refused, a requested model never stands in for the one that answered.
    if named and recorded != named:
        return None, (f"the {family} dispatch that recorded it ran another model" if recorded else
                      f"the {family} dispatch that recorded it reported no model")
    kinds_of = families.get("kinds_of") if kind is not None else None
    if callable(kinds_of) and not routed_for(kinds_of(record[1]), kind):
        return None, f"the {family} dispatch that recorded it was not routed for {kind}"
    return record[1], None


def head_markers(pr, can_write, eligible=None, walk=None):
    """Every counted marker for the head, by its literal kind: [(verdict, createdAt, second line, comment id)], in
    comment order, from the candidates `review_pr.candidates` keeps under `eligible` and the history `walk` (the
    filters `counted_verdicts` applies)."""
    found = {kind: [] for kind in KIND_ORDER}
    for kind in KIND_ORDER:
        kept, _ = candidates(pr["comments"], can_write, kind, [pr["headRefOid"]], eligible, walk)
        for report in sorted(kept, key=lambda item: item["index"]):
            if report["kind"] == kind:
                second = (report["body"].split("\n") + ["", ""])[1].rstrip("\r")
                found[kind].append((report["verdict"], report["created"], second, report["cid"]))
    return found


def two_models(markers, family, kinds=("code", "security"), families=None):
    """(granted, detail): each kind has head approvals from two different models, every counted marker of the kind
    names its model on the fallback line, and the latest marker of each model is APPROVE (on a tie, REWORK wins) and
    is tied to its own dispatch of that model (`tied`); the two models' markers never share a dispatch."""
    for kind in kinds:
        latest = {}
        for verdict, created, second, cid in markers.get(kind, []):
            model = fallback_model(second, family)
            if model is None:
                return False, f"a {kind} fallback marker names no model"
            current = latest.get(model)
            if current is None or created > current[1] or (created == current[1] and verdict == "REWORK"):
                latest[model] = (verdict, created, second, cid)
        if any(item[0] != "APPROVE" for item in latest.values()):
            return False, f"a {kind} model's latest verdict is not APPROVE"
        if len(latest) < 2:
            return False, f"an enforcer script or instruction file changed; {kind} needs approvals from two models"
        dispatches = set()
        for verdict, created, second, cid in latest.values():
            dispatch, refusal = tied(families, cid, family, second, model_required=True, kind=kind)
            if refusal:
                return False, f"a {kind} model's marker: {refusal}"
            dispatches.add(dispatch)
        if len(dispatches) < len(latest):
            return False, f"the {kind} models' markers share one dispatch"
    return True, "two models approved each kind"

RELEASE_TAG = re.compile(r"v\d+\.\d+\.\d+")
REGULAR = "100644"  # the only git mode a docs file may have on each side: no symlink, executable or submodule
STATUSES = {"added", "modified", "removed", "renamed"}
FLOOR_CAP = 3  # files named per class on the kinds line


def regular_file(entry, name, mode):
    """Whether `name` is a regular, non-executable file (git mode 100644) on each side the entry has it."""
    status = entry.get("status")
    if name == entry.get("filename"):
        sides = {"added": ("head",), "removed": ("base",), "renamed": ("head",)}.get(status, ("base", "head"))
    else:  # a rename's old name exists at the base only
        sides = ("base",)
    try:
        return mode is not None and all(mode(name, side) == REGULAR for side in sides)
    except Exception:  # an unreadable mode is not proof of a regular file
        return False


def file_kinds(entry, read, mode=None, *, static_diagrams=False):
    """(class, kinds) for one compare entry; a renamed file is classified under both names, and anything uncertain is
    code + security. Manifests and catalogs are docs only under the former lane's strict conditions, and a docs or
    diagram file only as a regular file: `mode(path, side)` gives its git mode, and without it nothing is docs."""
    if not isinstance(entry, dict) or entry.get("status") not in STATUSES:
        return "code", CODE
    names = [entry.get("filename")]
    if entry.get("status") == "renamed":
        names.append(entry.get("previous_filename"))
    found, kinds = [], set()
    for name in names:
        label, more = path_class(name, static_diagrams=static_diagrams)
        if entry["status"] == "removed" and "ui" in more:
            label, more = "code", CODE
        if label in ("manifest", "catalog"):
            check = version_only if label == "manifest" else catalog_pin_only
            try:
                strict = entry.get("status") == "modified" and check(read(name, "base"), read(name, "head"))
            except (Unknown, OSError, ValueError, TypeError):
                strict = False
            label, more = ("docs", frozenset(("docs",))) if strict else (label, CODE)
        if "docs" in more and not regular_file(entry, name, mode):
            label, more = "mode", (more - {"docs"}) | CODE
        found.append(label)
        kinds |= more
    label = next((item for item in found if item not in ("docs", "diagram")), found[0] if found else "docs")
    return label, frozenset(kinds)


def required_kinds(files, read, mode=None, *, static_diagrams=False):
    """(kinds, reasons): the floor of review kinds for a changed-file list (docs/specs/review-kinds.md). `read(path,
    side)` returns a manifest's or catalog's text at "base" or "head", `mode(path, side)` a file's git mode there.
    The docs kind stands only without code."""
    if not isinstance(files, list) or not files:
        return set(CODE), ["unknown: no changed files listed"]
    kinds, by_class = set(), {}
    for entry in files:
        label, more = file_kinds(entry, read, mode, static_diagrams=static_diagrams)
        kinds |= more
        if label != "docs":
            name = entry.get("filename") if isinstance(entry, dict) else None
            by_class.setdefault(label, []).append(name if isinstance(name, str) and name else "?")
    if "code" in kinds:
        kinds.discard("docs")
    reasons = [f"{label}: {', '.join(names[:FLOOR_CAP])}" + (f" and {len(names) - FLOOR_CAP} more" if len(names) > FLOOR_CAP else "")
               for label, names in by_class.items()]
    return kinds, reasons


def kinds_line(kinds, reasons):
    words = " ".join(kind for kind in KIND_ORDER if kind in kinds)
    return f"kinds: {words} ({'; '.join(reasons) if reasons else 'every changed file is documentation'})"


def verdict_tuple(pr, report):
    """A `review_pr.decide` report as (verdict, createdAt, lane, second line, comment id, place in the heads, literal
    marker kind, survived); None for none."""
    if report is None:
        return None
    match = comment_marker(pr["comments"][report["index"]])
    second = (report["body"].split("\n") + ["", ""])[1].rstrip("\r")
    return (report["verdict"], report["created"], bool(match and match[4]), second, report["cid"], report["steps"],
            report["kind"], report["survived"])


def counted_verdicts(pr, can_write, heads, eligible=None, walk=None):
    """{kind: verdict tuple} over the heads a review may name, newest first, each kind decided by `review_pr.decide`:
    every candidate is filtered by every eligibility rule first, then the newest head with a survivor decides and
    there the latest survivor; with none, the latest refused one (owner decisions, 11/12/2026). An APPROVE that does
    not rule exactly the open earlier ids of its kind is never a candidate (docs/specs/review-rounds.md 5.3). For docs,
    code markers join while code may serve docs (decision 5, review-rounds.md 3.1). `walk` filters the history walk
    (`review_route.history_eligibility`, the same in every mode); `eligible` then filters only the choice."""
    found = {}
    for kind in KIND_ORDER:
        verdict = verdict_tuple(pr, decide(pr["comments"], can_write, kind, heads, eligible, walk))
        if verdict is not None:
            found[kind] = verdict
    return found


def metric_rework_rounds(pr, can_write):
    """Count distinct eligible REWORK heads in the comments, capped at the metrics limit of 20."""
    comments = pr.get("comments") if isinstance(pr, dict) else None
    if can_write is None or not isinstance(comments, list) or len(comments) >= PAGE:
        return 0
    return min(rework_rounds(comments, can_write), 20)


def literal_kind(kind, verdict):
    """The literal kind of the marker that decides `kind`: a docs verdict a code marker serves is that code marker's,
    so its dispatch must have been routed for code (docs/specs/review-scope.md I6)."""
    return verdict[6] if verdict is not None and len(verdict) > 6 else kind


def owner_review(pr, can_write):
    """True when an owner other than the author approved the head and none asked for changes."""
    head, author = pr["headRefOid"], login(pr)
    latest = {}
    for review in pr["reviews"]:
        who = login(review)
        if review.get("state") not in REVIEW_STATES or who == author:
            continue
        if who not in latest or (review.get("submittedAt") or "") > (latest[who].get("submittedAt") or ""):
            latest[who] = review
    approved = blocked = False
    for who, review in latest.items():
        if not can_write(who):
            continue
        if review["state"] == "CHANGES_REQUESTED":
            blocked = True
        elif review["state"] == "APPROVED" and (review.get("commit") or {}).get("oid") == head:
            approved = True
    return approved and not blocked


HOSTED_STATUS = "merge-check"  # the name the plugin's docs give the status a hosted run of this check posts


def hosted_rollup(pr):
    """The reported list of hosted checks, or Unknown when GitHub's answer is incomplete."""
    rollup = pr.get("statusCheckRollup")
    if not isinstance(rollup, list) or any(not isinstance(check, dict) for check in rollup):
        raise Unknown("the hosted checks could not be read")
    return rollup


def checks(pr, need_success=False, carried=False):
    """(ok, detail) for the status check rollup; no checks at all blocks, and with `need_success` (auto-merge) so
    does a rollup in which no check concluded SUCCESS (every check skipped or neutral). For a carried review this
    gate's own hosted status is no such SUCCESS: it tests nothing of the merged tree."""
    rollup = hosted_rollup(pr)
    if not rollup:
        return False, "none reported"
    if need_success and not any((check.get("conclusion") or check.get("state") or "").upper() == "SUCCESS"
                                for check in rollup
                                if not (carried and (check.get("name") or check.get("context")) == HOSTED_STATUS)):
        return False, "no check succeeded (at least one SUCCESS is required)"
    bad = []
    for check in rollup:
        name = check.get("name") or check.get("context") or "?"
        result = check.get("conclusion") or check.get("state") or check.get("status")
        if (result or "").upper() not in CHECK_OK:
            bad.append(f"{name}={result}")
    return (not bad, ", ".join(bad) or "all passed")


PENDING = {"QUEUED", "IN_PROGRESS", "PENDING", "WAITING", "REQUESTED", "EXPECTED"}


def checks_pending(pr):
    """True when any hosted check has not finished: a run that is queued or in progress, or a status still pending."""
    for check in hosted_rollup(pr):
        if check.get("conclusion"):
            continue
        if (check.get("status") or check.get("state") or "").upper() in PENDING:
            return True
    return False


def strict_object(text):
    """Parse a JSON object, refusing duplicate keys; None when it is not one."""
    def pairs(items):
        keys = [key for key, _ in items]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate key")
        return dict(items)
    try:
        value = json.loads(text, object_pairs_hook=pairs)
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def same_json(left, right):
    """Equal as JSON values, types included (true is not 1, 1.0 is not 1)."""
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def version_only(base_text, head_text):
    """True when two manifests differ in nothing but their top-level "version"."""
    base, head = strict_object(base_text), strict_object(head_text)
    if base is None or head is None or not isinstance(head.get("version"), str):
        return False
    base.pop("version", None)
    head.pop("version")
    return same_json(base, head)


def catalog_pin_only(base_text, head_text):
    """True when two catalogs differ only in entries' source refs, moved to a
    release tag, and their descriptions."""
    base, head = strict_object(base_text), strict_object(head_text)
    if base is None or head is None:
        return False
    old, new = base.pop("plugins", None), head.pop("plugins", None)
    if not same_json(base, head) or not isinstance(old, list) or not isinstance(new, list) or len(old) != len(new):
        return False
    for before, after in zip(old, new):
        if not isinstance(before, dict) or not isinstance(after, dict):
            return False
        before, after = dict(before), dict(after)
        if "description" in after and not isinstance(after["description"], str):
            return False
        before.pop("description", None)
        after.pop("description", None)
        source_before, source_after = before.get("source"), after.get("source")
        if (isinstance(source_before, dict) and isinstance(source_after, dict) and "ref" in source_after
                and not same_json(source_before.get("ref"), source_after["ref"])):
            ref = source_after["ref"]
            if not isinstance(ref, str) or not RELEASE_TAG.fullmatch(ref):
                return False
            source_before, source_after = dict(source_before), dict(source_after)
            source_before.pop("ref", None)
            source_after.pop("ref")
            before["source"], after["source"] = source_before, source_after
        if not same_json(before, after):
            return False
    return True


def adopts(text, token=ADOPTION_TOKEN):
    """Check each Agent skills section independently, preserving legacy token matching."""
    inside = fenced = named = plugin_named = False
    for line in text.splitlines():
        if re.match(r" {0,3}(```|~~~)", line):
            fenced = not fenced
        elif not fenced and re.match(r"#{1,2}(\s|$)", line):
            inside = line.rstrip() == "## Agent skills"
            named = plugin_named = False
            continue
        if not inside:
            continue
        if token.search(line):
            return True
        if token is ADOPTION_TOKEN and not fenced:
            named = named or bool(REVIEW_TOKEN.search(line))
            plugin_named = plugin_named or bool(PLUGIN_TOKEN.search(line))
            if named and plugin_named:
                return True
    return False


def router_marker(body):
    """(ok, detail) for the router marker in the pull request body; never echoes body text."""
    if not isinstance(body, str):
        raise Unknown("the pull request body could not be read")
    lines = [line[:-1] if line.endswith("\r") else line for line in body.split("\n")]
    found = [line for line in lines if ROUTER.fullmatch(line)]
    malformed = [line for line in lines if "<!-- fnl-router" in line and not ROUTER.fullmatch(line)]
    if malformed:
        return False, f"{len(malformed)} malformed fnl-router line(s); the marker must be one exact line"
    if not found:
        return False, "missing; the body needs one line <!-- fnl-router depth=... trigger=... -->"
    if len(found) > 1:
        return False, "multiple fnl-router lines; keep exactly one"
    depth, trigger, ui, add = ROUTER.fullmatch(found.pop()).groups()
    return True, f"depth={depth} trigger={trigger}" + (f" ui={ui}" if ui else "") + (f" add={add}" if add else "")


def ui_declared(body):
    """`yes`, `no` or None: the router marker's `ui=` value, read only from a valid single marker line."""
    match = single_router(body)
    return match.group(3) if match else None


def single_router(body):
    lines = [line[:-1] if line.endswith("\r") else line for line in body.split("\n")] if isinstance(body, str) else []
    found = [ROUTER.fullmatch(line) for line in lines if ROUTER.fullmatch(line)]
    return found[0] if len(found) == 1 else None


def added_kinds(body):
    """The kinds a valid single router marker adds: its `add=` list, and `ui` for the older `ui=yes`."""
    match = single_router(body)
    if not match:
        return set()
    added = set(match.group(4).split(",")) if match.group(4) else set()
    return added | ({"ui"} if match.group(3) == "yes" else set())


def independent_families(pr, kinds=("code", "security"), carry=None, *, root=None, ledger_text=None):
    """{"authors": the pull request's verified author families, "posted": families with an accepted review dispatch at
    the head}, from the local ledger and the commits (docs/specs/routing-resolver.md decisions 8 and 9); None when
    either cannot be read. Never a routing pick: who would review now is not who reviewed.
    `carry()` is the review carry walk (`carry_heads`); the base merges it proves add no author family and need no
    binding (owner decision, 09/12/2026). None, where no review may carry, leaves every merge counted."""
    from pathlib import Path
    # Standard-library modules load first, so a new sibling file can never shadow them inside this gate.
    import struct
    import zlib
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import review_route
        import review_config
        # One ledger snapshot for both checks, so a line appended between them cannot pair an older author set with a
        # newer review (round 15 of PR 418).
        if ledger_text is None:
            ledger_text = review_route.read_ledger()
        carried = carry()[0] if carry is not None else ()
        authors, ranks = review_route.author_evidence(root or Path.cwd(), ledger_text, base=pr.get("baseRefOid"),
                                                      head=pr["headRefOid"], carried=carried)
        # Keyed by each dispatch's evidence family and model (`review_route.dispatch_evidence`, part E8), the same
        # reading the round baseline uses: a review whose evidence family is `unknown` matches no marker.
        reviews = review_route.posted_reviews(pr["headRefOid"], ledger_text)
        posted = {family for _, family in reviews if family != "unknown"}
        if not authors or any(f not in review_config.FAMILIES for f in (*authors, *posted)):
            raise ValueError("unknown family")
        return {"authors": tuple(authors), "ranks": ranks, "posted": posted, "reviews": reviews,
                "reviews_at": lambda head: review_route.posted_reviews(head, ledger_text),
                "exception_of": lambda dispatch: review_route.dispatch_exception(dispatch, ledger_text),
                "kinds_of": lambda dispatch: review_route.dispatch_kinds(dispatch, ledger_text),
                "subagent_of": lambda dispatch: review_route.dispatch_is_host_subagent(dispatch, ledger_text)}
    except (ImportError, OSError, ValueError, KeyError, TypeError, IndexError, struct.error, zlib.error):
        return None


# The reviewing family a counted marker names on its second line: the first word after `Reviewer: `, exactly one of
# the known families in lower case and ASCII, followed by the end, a space or punctuation (routing-resolver.md 9).
RECORDED_REVIEWER = re.compile(r"Reviewer: (claude|codex|antigravity|zcode)(?=$|[ ;,(])")


def reviewer_family(second):
    """The family a marker's second line names as its reviewer, or None."""
    if not isinstance(second, str) or not second.isascii():
        return None
    match = RECORDED_REVIEWER.match(second)
    return match[1] if match else None


def out_families(evidence, text=None, kinds=("code", "security"), source=None):
    """Families shown out for every review kind in `kinds` at every level by live evidence (`quota_probe.live_out`
    over a `quota_probe.live_evidence` snapshot; routing-resolver.md decision 12): a live
    reading of every install the config records, with a pool the review would
    spend below 10%. The merge check does not know the reviewed work's level, so a family counts as out only when it
    is out at every level, for every install and model the row could run (`decision_matrix.py potential`). A
    docs or ui review can route as a code review, so it needs the family out on both routes. Anything else is not
    out; a ledger login or sandbox block supplies no quota evidence."""
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import decision_matrix as dm
    import quota_probe
    import review_route
    # `decision_matrix.py potential` (part E8): every (install, pool, model) the review row could route at any level,
    # before quota, author and reachability filters, docs and ui with their code route. Every such install must itself
    # be shown out, on every pool its models spend: a depleted default never stands in for an extra install
    # (`codex<suffix>`, `claude<suffix>`) that has no live reading. A family with no potential candidate is judged as
    # a whole.
    if text is None:
        text = ""
    source = source or dm.load_source(text)  # the caller's snapshot, so the family set and quota agree
    if source.state in ("invalid", "unsupported") and "## Assignment matrix" not in text:
        return set()  # no route: nothing is shown out
    ctx = dm.Context(text, source.data, source.state)
    out = None
    for kind in kinds:
        installs = {family: [] for family in review_route.ORDER}
        pools = {family: set() for family in review_route.ORDER}
        for install, _, model in dm.potential(ctx, source, f"review.{kind}"):
            family = dm.family_of(install)
            if family not in installs:
                continue
            labels = dm.install_labels(install)
            if labels and labels not in installs[family]:
                installs[family].append(labels)
            pools[family].add(dm.quota_pool(family, model))
        # The legacy reader routes a review to every line of a family that fits the level, not only the role holder
        # (`review_route.review_states`), so each such install must be shown out too.
        if source.state != "matrix":
            for route in ((kind, "code") if kind in ("ui", "docs") else (kind,)):
                for level in (None, 1, 2, 3, 4, 5):
                    for family, lined in dm.legacy_review_installs(text, f"{route}-review", level).items():
                        for install, _ in lined:
                            labels = dm.install_labels(install)
                            if family in installs and labels and labels not in installs[family]:
                                installs[family].append(labels)
        found = {family for family in review_route.ORDER
                 if all(quota_probe.live_out(evidence, family, pool, installs[family])
                        for pool in (pools[family] or {None}))}
        out = found if out is None else out & found
    return out or set()


def fallback(pr, family, families, files, verdicts_found, markers=None, kinds=("code", "security"), repo=None):
    """(granted, detail) for the same-family fallback; every unknown refuses and the detail never echoes text.
    `markers` is `head_markers` of the pull request; without it a changed enforcer or instruction file refuses.
    Under a live lease only `open_fallback` applies (afk has one mode since 0.3.3). Outside a lease it applies only
    with the recorded same-family security fallback."""
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import away_lease
        import quota_probe
        import review_config
        target = f"github.com/{repo.casefold().removesuffix('.git')}" if repo else None
        leased = away_lease.covered_lease(os.getcwd(), time.time(), target) is not None
        # Outside a lease only the recorded `## Reviews` choice opens the fallback (owner decision 17/11/2026).
        machine = review_config.host_text()
        if not leased and not review_config.security_fallback(machine):
            return False, "no live away lease"
        if not isinstance(families, dict) or family not in (families.get("authors") or ()):
            return False, f"{family} is not one of the pull request author's families"
        if leased:
            return open_fallback(family, verdicts_found, kinds, families)
        # Only a family routing could pick for review counts (`review_config.review_families`, as `review_route` uses),
        # read from the one resolver source the quota evidence below reads too (part E7); no route grants nothing.
        import decision_matrix as dm
        source = dm.load_source(machine)
        if source.state in ("invalid", "unsupported") and not source.legacy:
            return False, "the decision matrix gives no route"
        present = set(review_config.review_families(machine, source))
        if family not in present:
            return False, f"{family} is not a present family"
        others = present - set(families["authors"])
        out = out_families(quota_probe.live_evidence(others), text=machine, kinds=tuple(kinds), source=source)
        reachable = sorted(others - out)
        if reachable:
            return False, f"no evidence that {', '.join(reachable)} is out"
        listed = files()
        if not isinstance(listed, list) or not listed or any(
                not isinstance(entry, dict) or not isinstance(entry.get("filename"), str) or not entry["filename"]
                for entry in listed):
            return False, "changed files could not be read"
        names = [entry["filename"] for entry in listed] + [str(entry.get("previous_filename") or "") for entry in listed]
        # An enforcer script, or any path the review floor classes as an instruction (`path_class`, rename sources
        # included: `rules/`, agent definitions, skill text), needs two models.
        sensitive = any(name and (name.rsplit("/", 1)[-1].casefold() in ENFORCERS or instruction_path(name))
                        for name in names)
        expected = fallback_line(family)
        for kind in kinds:
            found = verdicts_found.get(kind)
            second = found[3] if found and len(found) > 3 else ""
            if not (second == expected or second.startswith(expected + " ")):
                return False, f"{kind} marker lacks the fallback reviewer line"
        # Every counted fallback marker needs its own posting record at the head (routing-resolver.md 9-10).
        for kind in kinds:
            found = verdicts_found.get(kind)
            _, refusal = tied(families, found[4] if len(found) > 4 else None, family, found[3],
                              kind=literal_kind(kind, found))
            if refusal:
                return False, f"{kind} marker has {refusal}" if refusal.startswith("no ") else f"{kind} marker: {refusal}"
        reachable = ("outside a lease, by the recorded same-family security fallback: "
                     f"no other family reachable ({', '.join(sorted(others)) or 'none present'})")
        if sensitive:
            # An enforcer script or instruction file changed: two different models of the family must approve each
            # kind at the head (owner decision 15/11/2026, docs/specs/afk-per-project.md D).
            if markers is None:
                return False, "an enforcer script or instruction file changed"
            granted, detail = two_models(markers, family, kinds, families)
            return (True, f"{reachable}; {detail}") if granted else (False, detail)
        return True, reachable
    except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError, Unknown):
        return False, "fallback evidence cannot be read"


def open_fallback(family, verdicts_found, kinds=("code", "security"), families=None):
    """(granted, detail) under a live lease (docs/specs/afk-autonomy.md D): each kind's counted head marker either
    starts its second line with the exact fallback reviewer line of `family`, or names another family on its second
    line (`Reviewer: <family>`) that is none of the author families, as the Independence rule requires everywhere
    (routing-resolver.md decision 9; the role no longer supplies a family). Either way the family the marker names
    needs its posting record at the head (decision 10).
    No quota evidence, router trigger or two-model condition applies."""
    import review_config
    authors = set((families or {}).get("authors") or ())
    expected, parts = fallback_line(family), []
    for kind in kinds:
        found = verdicts_found.get(kind)
        second = found[3] if found and len(found) > 3 else ""
        if not isinstance(second, str):
            return False, f"{kind} marker cannot be read"
        cid = found[4] if found and len(found) > 4 else None
        if second == expected or second.startswith(expected + " "):
            _, refusal = tied(families, cid, family, second, kind=literal_kind(kind, found))
            if refusal:
                return False, f"{kind} marker has {refusal}" if refusal.startswith("no ") else f"{kind} marker: {refusal}"
            parts.append(f"{kind} same family")
            continue
        if any(second.startswith(fallback_line(other)) for other in review_config.FAMILIES):
            return False, f"{kind} marker has a malformed or another family's fallback line"
        reviewer = reviewer_family(second)
        if reviewer is None:
            return False, f"{kind} marker names no reviewing family"
        if reviewer in authors:
            return False, f"{kind} marker names an author family without the fallback reviewer line"
        _, refusal = tied(families, cid, reviewer, second, kind=literal_kind(kind, found))
        if refusal:
            return False, f"{kind} marker has {refusal}" if refusal.startswith("no ") else f"{kind} marker: {refusal}"
        parts.append(f"{kind} by {reviewer}")
    return True, "open lease: " + "; ".join(parts)


GITHUB_REMOTE = re.compile(
    r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?", re.IGNORECASE)


def origin_repository(url):
    """(owner, name) in lower case for a github.com https or ssh remote URL; None for any other form."""
    match = GITHUB_REMOTE.fullmatch(url) if isinstance(url, str) else None
    if not match or not match.group(2).strip(".") or match.group(2).lower() == ".git":
        return None
    return match.group(1).lower(), match.group(2).lower()


def checkout_origin(root):
    """(owner, name) of the checkout's effective `origin`, as git resolves it for a fetch and for a push
    (`insteadOf`, includes and worktree config applied). Each must be exactly one URL and both must name the
    same github.com repository; None on any failure, ambiguity or disagreement."""
    import os
    env = {name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ}
    found = set()
    for mode in ([], ["--push"]):
        try:
            done = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(root), "remote", "get-url", *mode,
                                   "--all", "origin"], capture_output=True, text=True, encoding="utf-8",
                                  timeout=TIMEOUT, check=False, env=env, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError, UnicodeError):
            return None
        urls = done.stdout.splitlines()
        if done.returncode != 0 or len(urls) != 1:
            return None
        parsed = origin_repository(urls[0].strip())
        if parsed is None:
            return None
        found.add(parsed)
    return found.pop() if len(found) == 1 else None


def local_receipt(head, repo, *, base=None):
    """None when the current checkout's repository has the local-receipt mode off (or it cannot be read), or when
    its effective `origin` names another github.com repository (the mode is that repository's, not `repo`'s);
    else (matched, reason). The receipt is consulted only when the checkout's `origin` is `repo` (owner/name,
    case-insensitive); a missing, ambiguous or unreadable origin is (False, 'checkout is not <repo>'). Any error is a
    non-match, never a pass."""
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import checks_list
        import project_progress
        root = project_progress.find_root(Path.cwd())
        if root is None:
            return None
        code = project_progress.repository_code(root)
        if not checks_list.receipt_mode(code, root=root):
            return None
        target = tuple(repo.lower().split("/")) if isinstance(repo, str) and re.fullmatch(r"[\w.-]+/[\w.-]+", repo) else None
        origin = checkout_origin(root)
        if target is not None and origin is not None and origin != target:
            return None  # another repository's checkout: its mode does not apply to `repo`; hosted checks decide
        if target is None or origin is None:
            return False, f"checkout is not {repo}"
        return checks_list.receipt_status(code, head, root=root, base=base)
    except (ImportError, OSError, ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        return None


RELEASE_BRANCH = re.compile(r"dev/v[0-9]+\.[0-9]+\.[0-9]+")
TEST_ID = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", re.ASCII)
NO_RECEIPT = "no batch receipt at this head"
BATCH_RESULTS = {"passed", "failed", "timeout", "stopped", "not-run"}
PR_SCOPE = ",baseRefOid,baseRefName,headRefName"


def release_checkout(repo=None):
    """The matching checkout and its effective release settings."""
    import project_progress
    import project_store
    root = project_progress.find_root(Path.cwd())
    origin = checkout_origin(root) if root is not None else None
    if origin is None or (repo is not None and tuple(repo.lower().split("/")) != origin):
        raise Unknown("the checkout origin cannot be matched to the repository")
    stored = project_store.release_project_settings(root)
    settings = project_progress.release_flow(root, stored=stored)
    settings.update(project_store.release_settings(root, stored=stored))
    return root, "/".join(origin), settings


def release_context(repo):
    """The gate changes modes only for the matching checkout with release-branch on."""
    try:
        root, _, settings = release_checkout(repo)
        if settings["release-branch"][0] == "on":
            return root, settings["hosted-ci"][0] == "on"
    except (Unknown, ImportError, OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return None


def default_branch(repo):
    branch = gh("repo", "view", repo, "--json", "defaultBranchRef", "--jq", ".defaultBranchRef.name").strip()
    if not branch or any(c.isspace() for c in branch):
        raise Unknown("the default branch could not be read")
    return branch


def version_mode(pr, repo, context):
    """"version", "unit" or None for the ordinary gate. Raises Unknown when a release branch is involved and the default
    branch cannot be read: the ordinary gate would skip the release checks and accept evidence a unit may not use."""
    if context is None:
        return None
    base, head = pr.get("baseRefName"), pr.get("headRefName")
    unit = isinstance(base, str) and RELEASE_BRANCH.fullmatch(base)
    version = isinstance(head, str) and RELEASE_BRANCH.fullmatch(head) and pr.get("isCrossRepository") is False
    if unit or version:
        try:
            default = default_branch(repo)
        except Unknown as error:
            raise Unknown("the default branch could not be read, so the checks of a release branch cannot be "
                          "chosen") from error
        if base == default:
            return "version" if version else None
        if unit:
            return "unit"
    return None


def deferred_receipt(pr, repo, files, merge_base):
    """The deferred checks line's evidence (docs/specs/review-scope.md I2, I4.4): None when deferred tests are off for
    the current checkout's repository (`project_store.release_settings`), when they are on only by default and
    the head has no batch receipt (the runner starts only Python unittest modules, so most repositories cannot have
    one), when its `origin` is not `repo`, or when it cannot be read,
    so the hosted rule stands; else (hosted CI on, matched, reason, baseline-masked test ids).

    The newest batch `heavy_run.py run --batch` kept for this repository at the pull request head decides. It
    matches when the checkout was clean before and after, the modules ran at its top level with the standard
    environment, every module ran (passed with at least one passing test, or failed), every failure is in the
    baseline, a baseline that masks a failure is the pull request's merge base, and its modules cover those
    `select_tests.selected_at` picks for `files` at the head (every test module at the head for a release branch
    `dev/vX.Y.Z`, where a baseline failure in a module `files` select blocks). The receipt is self-reported, like the
    local receipt."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import project_progress
        import project_store
        import test_summary
        root = project_progress.find_root(Path.cwd())
        target = tuple(repo.lower().split("/")) if isinstance(repo, str) and re.fullmatch(r"[\w.-]+/[\w.-]+", repo) else None
        if root is None or target is None or checkout_origin(root) != target:
            return None
        release = project_store.release_settings(root)
        if release["deferred-tests"][0] != "on":
            return None
        hosted = release["hosted-ci"][0] == "on"
        code = test_summary.checkout_code(str(root))
        if code is None:
            return None
    except (ImportError, OSError, ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        return None
    try:
        status = batch_status(root, code, pr, files, merge_base)
        # Only a repository that set the key itself must have the receipt; a receipt that exists always decides.
        return None if status[1] == NO_RECEIPT and release["deferred-tests"][1] == "default" else (hosted, *status)
    except (ImportError, OSError, ValueError, TypeError, KeyError, AttributeError, UnicodeError, RecursionError):
        return hosted, False, "the batch receipt could not be checked", []


def batch_status(root, code, pr, files, merge_base, *, full=False):
    """(matched, reason, masked ids) for the newest batch receipt at the pull request head; matched is None when the
    receipt evidence blocks whatever hosted checks say (such as a tie or a release's baseline failure in a module it
    touched)."""
    import select_tests
    import test_summary
    head = pr["headRefOid"]
    try:
        receipt = test_summary.batch_at(code, head, strict=True) if full else test_summary.batch_at(code, head)
    except test_summary.BatchTie:
        return None, "two batch receipts share the latest completion time at this head", []
    except test_summary.StoreOverflow:
        # An overfull store decides nothing and hosted checks never stand in for it (PR 557, code round 5, B1).
        return None, "the batch store holds more receipts than it keeps; run `heavy_run.py run --batch` at this head", []
    if receipt is None:
        return False, NO_RECEIPT, []
    batch = f"batch {receipt['id']}"
    modules = receipt.get("modules")
    if not isinstance(modules, list) or not modules or not all(
            isinstance(m, dict) and isinstance(m.get("name"), str) and TEST_ID.fullmatch(m["name"])
            and m.get("result") in BATCH_RESULTS for m in modules):
        return False, f"{batch}: unreadable", []
    if receipt.get("clean_before") is not True or receipt.get("clean_after") is not True:
        return False, f"{batch}: the checkout was not clean", []
    if receipt.get("at_top") is not True or receipt.get("extra_env") is not False:
        # Only a run at the checkout's top level with the standard environment counts (security review B3 of PR 557).
        return False, f"{batch}: not run at the checkout's top level with the standard environment", []
    masked = set()
    for m in modules:
        known = m.get("known_ids") or []
        if not isinstance(known, list) or not all(isinstance(t, str) and TEST_ID.fullmatch(t) for t in known):
            return False, f"{batch}: unreadable", []
        masked.update(known)
    changed = []
    for entry in files:
        changed += [name for name in (entry.get("filename"), entry.get("previous_filename")) if isinstance(name, str)]
    touched = None
    release = RELEASE_BRANCH.fullmatch(pr.get("headRefName") or "")
    if release and masked and isinstance(merge_base, str) and receipt.get("baseline") == merge_base:
        # A pre-existing failure in a module the release touched blocks the release (review-scope.md I5.5, R4), and
        # hosted checks never stand in for it (None; code B5, security B2 of PR 557). Once the receipt is bound to
        # the head and the merge base, this recorded failure outranks every coverage gap or other fallback-eligible
        # mismatch, so a partial receipt cannot hand the decision to green hosted checks (security round 2 B2).
        touched = set(select_tests.selected_at(root, head, changed)[0])
        blocked = sorted(m["name"] for m in modules if m.get("known_ids") and m["name"] in touched)
        if blocked:
            return None, f"{batch}: baseline failures in {', '.join(blocked[:3])}, which the release touches", []
    idle = [m["name"] for m in modules if m["result"] not in ("passed", "failed")]
    if idle:
        return False, f"{batch}: {', '.join(idle[:3])} did not run", []
    empty = [m["name"] for m in modules if m["result"] == "passed" and (
        m.get("complete") is not True or type(m.get("passed_tests")) is not int or m["passed_tests"] < 1)]
    if empty:
        # A zero exit with no summary, no test or only skips proves nothing (code B1, security B1 of PR 557).
        return False, f"{batch}: no test passed in {', '.join(empty[:3])}", []
    new = [m["name"] for m in modules if m["result"] == "failed" and (
        m.get("complete") is not True or m.get("failed_ids") or (full and not m.get("known_ids")))]
    if new:
        return False, f"{batch}: new failures in {', '.join(new[:3])}", []
    if masked and (not isinstance(merge_base, str) or receipt.get("baseline") != merge_base):
        return False, f"{batch}: its baseline is not the merge base", []
    if touched is None:
        touched = set(select_tests.selected_at(root, head, changed)[0])
    wanted = set(select_tests.modules_at(root, head)) if release else touched
    if full and not wanted:
        return False, f"{batch}: no test modules at this head", []
    missing = sorted(wanted - {m["name"] for m in modules})
    if missing:
        return False, f"{batch}: does not cover {', '.join(missing[:3])}" + (
            f" and {len(missing) - 3} more" if len(missing) > 3 else ""), []
    return True, batch, sorted(masked)


def hosted_blocks(pr):
    """Why a present hosted check blocks while deferred tests are on (one failed, or one still running), else None."""
    bad = [f"{check.get('name') or check.get('context') or '?'}="
           f"{check.get('conclusion') or check.get('state') or check.get('status')}"
           for check in hosted_rollup(pr)
           if (check.get("conclusion") or check.get("state") or "").upper() not in CHECK_OK
           and (check.get("conclusion") or (check.get("status") or check.get("state") or "").upper() not in PENDING)]
    if bad:
        return ", ".join(bad) + " (a failing hosted check blocks)"
    return "hosted checks are still running" if checks_pending(pr) else None


def deferred_checks(pr, found, auto, carried):
    """(ok, detail) of the checks line while deferred tests are on: a failing or running hosted check blocks; else a
    matching batch receipt passes (auto-merge still needs a hosted SUCCESS or `auto_receipt_problem`'s local receipt), and without one hosted checks stand in
    only where hosted CI is on."""
    hosted, matched, reason, masked = found
    blocked = hosted_blocks(pr)
    if blocked:
        return False, blocked
    if matched is None:  # the receipt itself blocks (R4): hosted checks never stand in for it
        return False, f"batch receipt: {reason}"
    if matched:
        if auto:
            passed, detail = checks(pr, True, carried)  # a carried review never counts the gate's own status (B2)
            if not passed:
                return False, f"{reason} ({pr['headRefOid'][:12]}); {detail}"
        return True, f"{reason} ({pr['headRefOid'][:12]})" + (f"; baseline-masked: {' '.join(masked)}" if masked else "")
    if hosted:
        passed, detail = checks(pr, auto or carried, carried)
        return passed, f"{detail}; batch receipt: {reason}"
    return False, f"batch receipt: {reason} (hosted checks stand in only where hosted CI is on" + (
        "; in any language, `checks.py run` with the local receipt on also counts)" if reason == NO_RECEIPT else ")")


def unit_checks(pr, auto=False, carried=False):
    rollup = hosted_rollup(pr)
    if not (rollup or auto or carried):
        return True, "no hosted checks reported"
    passed, detail = checks(pr)
    return checks(pr, True, carried) if passed else (passed, detail)


def receipt_baseline_note(reason):
    return "" if reason == "matches" else f"; {reason}"


def writer_receipt(head):
    """Whether an accepted implementation run proved `head`: `ledger.py finish` records `verified_head` only after it
    checked that run's receipt (dispatch, checkout, head, passing tests and mechanics). Any doubt is no proof."""
    try:
        import review_route
        records = review_route.ledger_index(review_route.ledger_records())
        return any(start["kind"] == "implement" and records[position]["outcome"] == "accepted"
                   and records[position].get("verified_head") == head
                   for position, start in review_route.ledger_pairs(records).items())
    except (ImportError, OSError, ValueError, TypeError, RecursionError):
        return False


def hosted_expected(root, base):
    """Why hosted checks are still due although none is reported yet, or None. Doubt counts as due."""
    import project_store
    try:
        value, source = project_store.release_settings(root)["hosted-ci"]
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        value, source = None, "unreadable"
    if value == "on":
        return "`hosted-ci` is on"
    if value != "off" or source in ("unreadable", "unapproved"):
        return "the `hosted-ci` setting could not be read"
    try:
        if not isinstance(base, str) or not SHA.fullmatch(base):
            raise Unknown("no base commit")
        with release_objects(root) as git:
            found = git.run("ls-tree", "-r", "-z", "--name-only", "--full-tree", base, "--",
                            ":(literal).github/workflows")[1]
    except Unknown:
        return "the workflow files of the base commit could not be read"
    return "the base commit holds files under .github/workflows" if found else None


def auto_receipt_problem(pr, found, batch=None, root=None):
    """Why the local receipt `found` (matched, reason) is no test proof for --auto-merge, or None when it is: no hosted
    check besides this gate's own status is reported or due, the receipt matches with no failure, not even one that
    failed before, and no `batch` evidence (matched, reason, masked ids) at the head says otherwise."""
    rollup = hosted_rollup(pr)
    if found[0] is not True:
        return found[1]
    if found[1] != "matches":
        return f"{found[1]}, and auto-merge accepts no failure"
    if any((check.get("name") or check.get("context")) != HOSTED_STATUS for check in rollup):
        return "hosted checks are reported, so they decide"
    if batch is not None and batch[1] != NO_RECEIPT and (batch[0] is not True or batch[2]):
        return "the batch receipt at this head is not clean"
    if root is None:
        import project_progress
        root = project_progress.find_root(Path.cwd())
    return hosted_expected(root, pr.get("baseRefOid")) if root is not None else "the checkout could not be read"


def light_unit_checks(pr, repo, root, level, files, merge_base, receipt_reader, *, hosted_only=False):
    """Require positive evidence and keep a failing or pending hosted check blocking."""
    rollup = hosted_rollup(pr)
    checks_pr = dict(pr, statusCheckRollup=[check for check in rollup
                                          if (check.get("name") or check.get("context")) != HOSTED_STATUS])
    blocked = hosted_blocks(checks_pr)
    if blocked:
        return False, blocked
    hosted, detail = checks(checks_pr, need_success=True)
    if hosted or hosted_only:
        return hosted, detail
    head = pr["headRefOid"]
    receipt = receipt_reader(head, repo, base=pr.get("baseRefOid")) if receipt_reader is not None else None
    if receipt is not None and receipt[0] is True:
        return True, f"local receipt ({head[:12]}) of the approved check list" + receipt_baseline_note(receipt[1])
    if not checks_pr["statusCheckRollup"] and writer_receipt(head):
        due = hosted_expected(root, pr.get("baseRefOid"))
        if due is None:
            return True, f"the writer's verification receipt ({head[:12]})"
        detail += f"; the writer's verification receipt does not count: {due}"
    if level != "Tiny":
        from test_summary import checkout_code
        code = checkout_code(str(root))
        if code is not None:
            matched, reason, masked = batch_status(root, code, pr, files, merge_base)
            if matched is True and not masked:
                return True, f"{reason} ({head[:12]})"
            detail += f"; {reason}" + (": contains baseline-masked failures" if masked else "")
    if receipt is not None:
        detail += f"; local receipt: {receipt[1]}"
    return False, f"{level} light unit needs a receipt or a passed hosted check ({detail})"


def version_tests(root, hosted, pr, files, merge_base, *, auto=False):
    """(clean, missing, failed or unknown, detail) for the full run at the reported head."""
    import checks_list
    import test_summary
    try:
        rollup = hosted_rollup(pr)
    except Unknown as error:
        return "unknown", str(error)
    code = test_summary.checkout_code(str(root))
    if code is None:
        return "unknown", "the repository code could not be read"
    # The merge gate's own status proves no tests and may wait for the security review.
    tests = dict(pr, statusCheckRollup=[item for item in rollup if (item.get("name") or item.get("context")) != HOSTED_STATUS])
    try:
        matched, reason, masked = batch_status(root, code, pr, files, merge_base, full=True)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return "unknown", "the batch receipt could not be read"
    if ": new failures in " in reason or ": baseline failures in " in reason:
        return "failed", f"batch receipt: {reason}"
    if matched is None or reason.endswith(": unreadable"):
        return "unknown", f"batch receipt: {reason}"
    blocked = hosted_blocks(tests)
    if blocked:
        return ("missing" if blocked == "hosted checks are still running" else "failed"), blocked
    if matched or hosted:
        # A hosted alternative must include a real success. All skipped checks prove no full run.
        passed, detail = deferred_checks(tests, (hosted, matched, reason, masked), auto or not matched, False)
        if passed:
            return "clean", detail
    else:
        detail = f"batch receipt: {reason}"
    if auto or reason == NO_RECEIPT:
        head = pr["headRefOid"]
        try:
            local = checks_list.receipt_status(code, head, root, base=pr.get("baseRefOid"))
        except (OSError, ValueError, TypeError, RecursionError):
            return "unknown", "the local check list receipt could not be read"
        if local is not None:
            problem = (auto_receipt_problem(tests, local, (matched, reason, masked), root) if auto
                       else None if local[0] else local[1])
            if problem is None:
                return "clean", f"local receipt ({head[:12]}) of the approved check list" + receipt_baseline_note(local[1])
            detail += f"; local receipt: {problem}"
    return "missing", detail


def at_head(families, named, head):
    """`families` with the posting records of `named`, the head a counted marker names; none when they cannot be read."""
    if named == head:
        return families
    try:
        return {**families, "reviews": families["reviews_at"](named)}
    except (KeyError, TypeError, ValueError):
        return {**families, "reviews": {}}


def carry_heads(pr, root=None):
    """The heads a review of `pr` may name, from the clone in the working folder (`review_carry.carried_heads`)."""
    try:
        import review_carry
        root = root or Path.cwd()
        base = pr.get("baseRefOid")
        policy = []

        def is_docs(name):
            if path_class(name, static_diagrams=True)[0] != "diagram":
                return carry_path_is_docs(name)
            if not policy:
                with release_objects(root) as git:
                    policy.append(diagram_policy_at(base, git=git))
            return policy[0]

        return review_carry.carried_heads(root, pr["headRefOid"], base, is_docs)
    except Exception:  # noqa: BLE001 - a broken install or a removed working folder carries nothing
        return [pr["headRefOid"]], f"{pr['headRefOid'][:12]}: the local clone or review_carry.py could not be read"


def behind_observation(pr):
    """The reported merge state alone says nothing about branch protection."""
    state = pr.get("mergeStateStatus")
    return None if not state or state == "UNKNOWN" else state == "BEHIND"


def valid_families(families):
    """Whether `independent_families`' answer can be read: known author families and the posting records."""
    authors = families.get("authors") if isinstance(families, dict) else None
    return (isinstance(authors, (tuple, list)) and bool(authors)
            and all(f in {"claude", "codex", "antigravity", "zcode"} for f in authors)
            and isinstance(families.get("posted"), (set, frozenset)) and isinstance(families.get("reviews"), dict))


def eligibility(families, head, fallback_family=None):
    """`eligible(report, literal kind, named head)` for `review_pr.decide`'s choice under --independent (the history
    walk uses `history_walk`, the same in every mode): True when the marker
    passes every independence rule the loop in `evaluate` checks, "pending" when no dispatch recorded it yet, else
    False (owner decisions, 11/12/2026; review-scope.md I6, routing-resolver.md decision 9). A marker that names an
    owner exception is judged at its own head by the exception checks. Under --fallback-family the fallback's own
    checks follow; here only the tie to a dispatch routed for the literal kind. An unreadable record is left to the
    independence check, which refuses it there."""
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import review_config
    import review_route
    authors = families["authors"]
    exception_of = families.get("exception_of") or (lambda dispatch: None)
    records = {}  # the posting records per named head, read once: the history walk asks for every report

    def eligible(report, literal, named):
        try:
            second = (report["body"].split("\n") + ["", ""])[1].rstrip("\r")
            if exception_field(second) != (None, None):
                return True
            fallback_marker = fallback_family is not None and (
                second == fallback_line(fallback_family) or second.startswith(fallback_line(fallback_family) + " "))
            if fallback_family is None and any(second == fallback_line(f) or second.startswith(fallback_line(f) + " ")
                                               for f in review_config.FAMILIES):
                return False
            family = fallback_family if fallback_marker else reviewer_family(second)
            if family is None:
                return False
            recorded = records[named] if named in records else records.setdefault(named, at_head(families, named, head))
            dispatch, refusal = tied(recorded, report["cid"], family, second, kind=literal)
            if dispatch is None:
                return "pending" if refusal.startswith("no accepted") else False
            if exception_of(dispatch) is not None:
                return False
            if fallback_family is None and family in authors:
                return bool(review_route.higher_model(family, marker_model(second)[0], families.get("ranks"))
                            and tied(recorded, report["cid"], family, second, model_required=True,
                                     kind=literal)[1] is None)
            return True
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            return True
    return eligible


def history_walk(families, head):
    """The mode-independent history walk filter, `review_route.history_eligibility` over this check's own posting
    records (owner decision, 11/12/2026): a fallback, author-family or other refused-for-the-choice report still opens
    and retires ids when its dispatch recorded it."""
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import review_route
    return review_route.history_eligibility(None, None, None, head,
                                            reviews_at=lambda named: at_head(families, named, head)["reviews"])


def ledger_walk(repo):
    """The history walk filter from the local ledger alone, for the plain check (code review B3 of PR 557): the same
    `review_route.history_eligibility` that posting uses; None when the ledger is missing or cannot be read, or when
    the working folder is not a checkout whose `origin` is `repo` (as for `deferred_receipt`)."""
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import project_progress
        import review_route
        root = project_progress.find_root(Path.cwd())
        if root is None or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or checkout_origin(root) != tuple(
                repo.lower().split("/")):
            return None
        ledger = review_route.local_ledger()
        return None if ledger is None else review_route.history_eligibility(None, ledger, None, None)
    except Exception:  # noqa: BLE001 - an unreadable ledger leaves the walk unfiltered, as before
        return None


def standalone_approval(pr, verdict, walk, kind, heads):
    """True for a deciding APPROVE the plain check's ledger walk refused only because no review dispatch recorded it
    ("pending": a reviewer outside the plugin posting through the documented no-dispatch path, merge-check.md rule 6)
    and that closes no earlier finding (no rulings). The walk still decides which approvals may close earlier blockers;
    it no longer rejects every standalone reviewer (security review of PR 557, round 2)."""
    import review_pr
    if verdict[0] != "APPROVE" or verdict[4] is None:
        return False
    bodies = [comment.get("body") or "" for comment in pr["comments"] if comment_id(comment) == verdict[4]]
    if len(bodies) != 1 or review_pr.rulings(bodies[0]) != {}:
        return False
    try:
        named = heads[verdict[5]]
        return walk({"body": bodies[0], "cid": verdict[4]}, literal_kind(kind, verdict), named) == "pending"
    except Exception:  # noqa: BLE001 - any doubt keeps the refusal
        return False


def unit_open_reviews(pr, can_write, history):
    """Kinds with counted findings still open on a light unit, whether or not the level needs that kind."""
    from review_pr import kind_state

    check_review_pages(pr.get("comments"), pr.get("reviews"))
    return [kind for kind in KIND_ORDER
            if any(kind_state(pr["comments"], can_write, kind, history).values())]


def version_fix_problem(pr, can_write, root, cid):
    """Require a qualified baseline and independent posting for an unsplit security fix round."""
    import review_pr
    import review_route

    head = pr["headRefOid"]
    comments = pr["comments"]
    rounds = review_pr.review_rounds(comments, can_write, "security")
    earlier = rounds[:rounds.index(head)] if head in rounds else rounds
    # An unsplit APPROVE may itself be a fix round, even if it was refused. Locate the split or
    # REWORK that began the chain and let kind_round qualify every link back to it.
    if not any(review_route.version_fix_round(comments, can_write, named) for named in reversed(earlier)):
        return None
    try:
        ledger = review_route.local_ledger()
        view = review_route.kind_round(comments, can_write, "security", head, pr["baseRefOid"], root, ledger,
                                      fetch=False, version=True)
        if view["baseline"] is None:
            return f"fix round has no baseline ({view['scope'].removeprefix('whole:')}); review the whole version in parts"
        report = next(report for report in review_pr.reports(comments, can_write, "security") if report["cid"] == cid)
        reviews = review_route.posted_reviews(head, ledger)
        tied = review_route.round_eligibility(
            ledger, reviews, lambda: review_route.author_evidence(root, ledger, base=view["base"], head=head)[0])
        if tied(report, "security", head) is not True:
            return "fix round needs an independent reviewer recorded in the local ledger"
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration, review_route.Whole):
        return "fix round evidence could not be read"
    return None


def review_parts(pr, can_write, kind, total, eligible=None, walk=None):
    """The latest verdict in each slot of the split at the pull request head."""
    kept, refused = candidates(pr["comments"], can_write, kind, [pr["headRefOid"]], eligible, walk)
    for index in range(1, total + 1):
        slot = index, total
        chosen = latest([report for report in kept if report.get("part") == slot])
        survived = chosen is not None
        if chosen is None:
            chosen = latest([report for report in refused if report.get("part") == slot])
        verdict = verdict_tuple(pr, {**chosen, "survived": survived}) if chosen else None
        yield slot, verdict, bool(chosen and chosen["ruled"])


def security_progress(pr, can_write, root, history=None):
    """(missing part, rework) at the current head. Rework requires a complete review."""
    heads = [pr["headRefOid"]]
    report = decide(pr["comments"], can_write, "security", heads, walk=history)
    if report is None:
        return None, False
    if part := report.get("part"):
        rework = False
        for (index, total), verdict, ruled in review_parts(pr, can_write, "security", part[1], walk=history):
            if not ruled or (not verdict[7] and not standalone_approval(pr, verdict, history, "security", heads)):
                return f"missing part {index}/{total}", False
            rework |= verdict[0] == "REWORK"
        return None, rework
    return None, (report["survived"] and report["ruled"] and report["verdict"] == "REWORK"
                  and version_fix_problem(pr, can_write, root, report["cid"]) is None)


def release_fix_unit(pr, branch, kind):
    stem = kind + "-fix/" + branch.removeprefix("dev/")
    head = pr.get("headRefName", "")
    return isinstance(head, str) and (head == stem or head.startswith(stem + "/"))


def test_fix_unit(pr, branch):
    return release_fix_unit(pr, branch, "test")


def security_fix_unit(pr, branch):
    return release_fix_unit(pr, branch, "security")


def evaluate_reviews(pr, can_write, kinds, *, independent=False, families=None, fallback_family=None,
                     changed_files=None, repo=None, carry=None, owner_exceptions=None, history=None, version_root=None,
                     hosted=False):
    """Apply the review rules and return the reviewed heads of the counted approvals."""
    head = pr["headRefOid"]
    ok, lines = True, []
    # One selection, eligibility first (owner decisions, 11/12/2026): under --independent every candidate is filtered
    # by every independence rule before the latest is chosen, so the carry walk sees the same eligibility.
    eligible = eligibility(families, head, fallback_family) if independent and valid_families(families) else None
    # Without the independence records (the plain check), `history` is the ledger's own walk filter (`ledger_walk`).
    walk = history_walk(families, head) if eligible is not None else history
    heads, stopped = [head], None
    found = counted_verdicts(pr, can_write, heads, eligible, walk)
    if (carry is not None and fallback_family is None and can_write(login(pr))
            and any(found.get(kind) is None or not found[kind][7] for kind in kinds)):
        heads, stopped = carry()
        found = counted_verdicts(pr, can_write, heads, eligible, walk)
    selections, split_kinds = [], {}
    for kind in KIND_ORDER:
        if kind not in kinds:
            continue
        verdict = found.get(kind)
        if verdict and (part := review_part(verdict[3], verdict[6])):
            literal = verdict[6]
            split_kinds[kind] = literal
            selections.extend((kind, slot, review)
                              for slot, review, _ in review_parts(pr, can_write, literal, part[1], eligible, walk))
        else:
            selections.append((kind, None, verdict))
    carried, excepted, granted_cache = False, {}, []

    def granted():
        if not granted_cache:
            granted_cache.append((owner_exceptions or (lambda: (hosted_exceptions if hosted else counted_exceptions)(
                pr["comments"])))())
        return granted_cache[0]
    for kind, part, verdict in selections:
        label = f"{kind} part {part[0]}/{part[1]}" if part else kind
        if verdict is None:
            ok = False
            lines.append(f"BLOCK {kind} review: missing part {part[0]}/{part[1]}" if part else
                         f"BLOCK {label} review: no counted verdict for this head")
        elif (eligible is None and walk is not None and not verdict[7]
              and not standalone_approval(pr, verdict, walk, kind, heads)):
            # The plain check's ledger walk refused it, as posting would (code review B3 of PR 557).
            ok = False
            lines.append(f"BLOCK {label} review: no counted verdict for this head; the latest ({verdict[1]}) is not "
                         "recorded by a review dispatch in the local ledger")
        elif verdict[0] != "APPROVE":
            ok = False
            lines.append(f"BLOCK {label} review: latest verdict is {verdict[0]} ({verdict[1]})")
        elif verdict[2] and kind != "docs":
            # One pass posting both markers was the low-risk lane, folded into the docs kind (decision 6).
            ok = False
            lines.append(f"BLOCK {label} review: took the low-risk lane, which no longer applies; post a full {kind} review")
        elif (version_root is not None and kind == "security" and part is None
              and (problem := version_fix_problem(pr, can_write, version_root, verdict[4]))):
            ok = False
            lines.append(f"BLOCK security review: {problem}")
        elif exception_field(verdict[3]) != (None, None):
            # An owner exception counts only at its own head, never carried (docs/specs/review-scope.md D1 rule 5).
            exc, problem = exception_field(verdict[3])
            found_exception = granted().get(exc) if exc is not None else None
            reviewer = reviewer_family(verdict[3])
            accepted = {kind, "code"} if kind == "docs" else {kind}
            by_login = "" if hosted else " by the host CLI's login"
            if problem:
                ok = False
                lines.append(f"BLOCK {label} review: {problem}")
            elif verdict[5]:
                ok = False
                lines.append(f"BLOCK {label} review: a review under owner exception {exc} at {heads[verdict[5]][:12]} "
                             "does not carry to this head")
            elif (found_exception is None or found_exception[1] != head or found_exception[2] != reviewer
                  or found_exception[0] not in accepted):
                ok = False
                lines.append(f"BLOCK {label} review: comment {exc} is no owner exception for this kind, head and "
                             f"reviewer{by_login}: "
                             + exception_refusal(pr["comments"], exc, accepted, head, reviewer, hosted))
            else:
                excepted[kind, part] = exc
                lines.append(f"ok    {label} review: owner exception {exc} at {head[:12]}")
        else:
            steps = verdict[5]
            carried = carried or steps > 0
            lines.append(f"ok    {label} review: APPROVE ({verdict[1]})" + (
                f" at {heads[steps][:12]}, carried over {steps} base merge{'s' if steps > 1 else ''}" if steps else ""))
    if ok:
        for kind, literal in split_kinds.items():
            from review_pr import kind_state
            state = kind_state(pr["comments"], can_write, literal, walk)
            if state["open"] or state["unresolved"]:
                ok = False
                lines.append(f"BLOCK {kind} review: the split leaves earlier findings open")
    if stopped:
        lines.append(f"note  no review carries past {stopped}")
    # A due stop is a notice only: it never changes the verdict or exit status (docs/specs/review-rounds.md 6.2). It is
    # shown for every kind reviewed on the pull request, inside the floor or not (decision C).
    reviewed_kinds = {match[1] for comment in pr["comments"] if (match := comment_marker(comment))
                      and can_write(login(comment))}
    for kind in KIND_ORDER:
        if kind in kinds or kind in reviewed_kinds:
            lines.extend(stop_line(kind, stop) for stop in due_stops(pr["comments"], can_write, kind, head)[:1])
    dropped = {match[1] for comment in pr["comments"] if relayed(comment.get("body"))
               and (match := raw_marker(comment)) and match[2] in heads and can_write(login(comment))}
    if dropped:
        lines.append(f"note  relayed reviews do not count ({', '.join(k for k in KIND_ORDER if k in dropped)}): "
                     "the family that wrote a review posts it")
    # Every required kind, ui included, needs an independent reviewer (routing-resolver.md decision 9).
    reviewed = selections
    if independent:
        authors = families.get("authors") if isinstance(families, dict) else None
        if not valid_families(families):
            ok = False
            lines.append("BLOCK independent reviews: the author families or the posting records cannot be determined")
            reviewed, valid = [], False
        else:
            valid = True
        # Exception provenance comes from the ledger as well as the marker: a review whose dispatch recorded an owner
        # exception counts only as that exception, so a marker that does not name it counts for nothing, ordinary,
        # higher-model, fallback or carried (docs/specs/review-scope.md D1 rule 5).
        provenance = set()
        exception_of = (families.get("exception_of") if isinstance(families, dict) else None) or (lambda dispatch: None)
        for kind, part, verdict in reviewed:
            label = f"{kind} part {part[0]}/{part[1]}" if part else kind
            counted = verdict or ("", "", None, "", None, 0, kind, False)
            if (kind, part) in excepted or exception_field(counted[3]) != (None, None):
                continue
            reviewer = reviewer_family(counted[3])
            dispatch = (tied(at_head(families, heads[counted[5]], head), counted[4], reviewer, counted[3],
                             kind=literal_kind(kind, counted))[0]
                        if reviewer else None)
            recorded = exception_of(dispatch) if dispatch is not None else None
            if recorded is not None:
                ok = False
                provenance.add((kind, part))
                lines.append(f"BLOCK independent {label} review: its review dispatch recorded owner exception {recorded}, "
                             "which the marker does not name")
        reviewed = [(kind, part, verdict) for kind, part, verdict in reviewed if (kind, part) not in provenance]
        if valid and fallback_family is not None:
            # A fallback request treats every review as same-family, whatever family a marker names.
            markers = head_markers(pr, can_write, eligible, walk)
            whole = [kind for kind, part, _ in reviewed if part is None]
            groups = [(whole, found, markers)] if whole or not any(part for _, part, _ in reviewed) else []
            for kind, part, verdict in reviewed:
                if part:
                    literal = split_kinds[kind]
                    matching = [row for row in markers[literal] if review_part(row[2], literal) == part]
                    groups.append(([kind], {kind: verdict}, {kind: matching}))
            for grouped, verdicts, matching in groups:
                granted, detail = fallback(pr, fallback_family, families, changed_files or (lambda: []),
                                           verdicts, matching, tuple(grouped), repo=repo)
                lines.append(f"{'ok   ' if granted else 'BLOCK'} same-family review: {detail}")
                ok = ok and granted
                for kind in grouped:
                    if granted:
                        lines.append(f"ok    independent {kind} review: same family, allowed by the fallback")
                    else:
                        lines.append(f"BLOCK independent {kind} review: same family as the pull request author")
        elif valid:
            from pathlib import Path
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import review_config
            import review_route
            for kind, part, verdict in reviewed:
                label = f"{kind} part {part[0]}/{part[1]}" if part else kind
                counted = verdict or ("", "", None, "", None, 0, kind, False)
                second, cid, named = counted[3], counted[4], heads[counted[5]]
                reviewer = reviewer_family(second)
                literal = literal_kind(kind, counted)
                dispatch, refusal = (tied(at_head(families, named, head), cid, reviewer, second, kind=literal) if reviewer
                                     else (None, None))
                if (kind, part) in excepted:
                    if refusal:
                        ok = False
                        lines.append(f"BLOCK independent {label} review: {refusal}")
                    elif exception_of(dispatch) != excepted[kind, part]:
                        ok = False
                        lines.append(f"BLOCK independent {label} review: its review dispatch recorded no owner "
                                     f"exception {excepted[kind, part]}")
                    else:  # an author family included (Q7, owner decision 10/12/2026)
                        lines.append(f"ok    {label} reviewer: {reviewer} under owner exception {excepted[kind, part]}, "
                                     "not independent")
                elif exception_field(second) != (None, None):
                    continue  # an exception marker that does not count is already blocked above
                elif any(second == fallback_line(f) or second.startswith(fallback_line(f) + " ")
                       for f in review_config.FAMILIES):
                    ok = False
                    lines.append(f"BLOCK independent {label} review: a same-family fallback marker needs --fallback-family")
                elif reviewer is None:
                    ok = False
                    lines.append(f"BLOCK independent {label} review: the marker's second line names no reviewing family "
                                 "(Reviewer: <family>)")
                elif refusal:
                    ok = False
                    lines.append(f"BLOCK independent {label} review: {refusal}"
                                 + (" in the local ledger for this marker" if refusal.startswith("no ") else ""))
                elif (reviewer in authors and review_route.higher_model(reviewer, marker_model(second)[0],
                                                                             families.get("ranks"))
                      and tied(at_head(families, named, head), cid, reviewer, second, model_required=True,
                               kind=literal)[1] is None):
                    lines.append(f"ok    independent {label} review: higher model of the author's family ({marker_model(second)[0]})")
                elif reviewer in authors:
                    ok = False
                    lines.append(f"BLOCK independent {label} review: same family as the pull request author")
                else:
                    lines.append(f"ok    independent {label} review: different family ({reviewer})")
    approved_heads = {heads[verdict[5]] for _, _, verdict in selections} if ok else set()
    return ok, lines, carried, approved_heads


def review_kinds(pr, floor, allow_add, *, light=False, version=False):
    kinds = floor | (added_kinds(pr.get("body")) if allow_add else set())
    return kinds - {"docs"} if not (light or version) and "code" in kinds else kinds


def owner_exception_approval(lines):
    return any(line.startswith("ok    ") and " review: owner exception " in line for line in lines)


def hosted_evidence(pr, can_write, lines):
    """What the workflow reads again right before it posts success (docs/specs/hosted-exceptions.md rule 4): the
    counted exception comments and every counted marker at the head that names one. None when any of them changed
    since the pull request was read."""
    counted = {int(found[1]) for line in lines
               if (found := re.match(r"ok    [a-z]+(?: part \d+/\d+)? review: owner exception (\d+) at ", line))}
    comments = [comment for comment in pr["comments"] if comment_id(comment) in counted
                or ((found := comment_marker(comment)) and found[2] == pr["headRefOid"] and can_write(login(comment))
                    and exception_field((comment["body"].split("\n") + [""])[1])[0] in counted)]
    snapshot = pr.get("exceptionSnapshot")
    if not snapshot or not all(same_comment(snapshot["comments"].get(comment_id(comment)), comment)
                               for comment in comments):
        return None
    return exception_evidence(snapshot, [comment_id(comment) for comment in comments])


def light_review_problem(pr, can_write, kinds):
    if not kinds:
        return None
    families = independent_families(pr, kinds)
    ok, lines, _, _ = evaluate_reviews(pr, can_write, kinds, independent=True, families=families)
    if not ok:
        blocked = [line.removeprefix("BLOCK ") for line in lines if line.startswith("BLOCK ")]
        return next((line for line in blocked if line.startswith("independent ")), blocked[0])
    if owner_exception_approval(lines):
        return "a review counts only as an owner exception"
    return None


def evaluate(pr, can_write, lane_ok=None, *, adopted, independent=False, families=None, local_receipt=None,
             repo=None, fallback_family=None, changed_files=None, blocked_ok=False, ui_adopted=False,
             required=None, reasons=None, need_success=False, carry=None,
             owner_exceptions=None, deferred=None, history=None, mode=None, full_run=None, version_root=None,
             light_check=None, hosted=False):
    """Return (ok, lines). `can_write(login)` answers write access; `lane_ok` and `ui_adopted` are read no
    more (the low-risk lane and the UI opt-in became review kinds, docs/specs/review-kinds.md).
    `required` is the floor of review kinds from `required_kinds` (code + security when None, the floor
    for a file list that cannot be read) and `reasons` its per-class lines.
    `adopted` whether the base commit adopted the gate, which makes the router marker required; a valid
    marker may add kinds, never remove one.
    `local_receipt(head, repo)` is required when it answers (the mode is on) and stands in for hosted checks only when
    they are missing or not passing and `need_success` is off, or under `need_success` where `auto_receipt_problem`
    finds none; `repo` is the owner/name the pull request was fetched from.
    `carry()` gives (the heads a review may name, why the walk stopped); it is asked only when the head lacks a
    verdict the pull request needs (docs/specs/review-carry.md).
    `owner_exceptions()` gives the counted owner exceptions, {comment id: (kind, head, family)}; by default it reads
    them with the host CLI's login, only when a counted marker names one (docs/specs/review-scope.md D); `hosted`
    counts those of the account the owner file names instead (docs/specs/hosted-exceptions.md).
    `deferred(pr)` is `deferred_receipt` bound to the changed files: None leaves the hosted rule, else its answer
    decides the checks line (`deferred_checks`; docs/specs/review-scope.md I2).
    `history` is the history walk filter of the plain check (`ledger_walk`), used when no independence records are
    read; a verdict it refuses counts as none, as posting refuses it."""
    auto = need_success
    if pr.get("state") != "OPEN":
        raise Unknown(f"pull request is {pr.get('state')}")
    head = pr.get("headRefOid")
    if not head:
        raise Unknown("incomplete pull request data")
    hosted_rollup(pr)
    check_review_pages(pr.get("comments"), pr.get("reviews"))
    lines = [f"head {head}"]
    floor = set(CODE) if required is None else set(required)
    kinds = review_kinds(pr, floor, mode is not None or adopted, light=light_check is not None, version=mode == "version")
    lines.append(kinds_line(kinds, list(reasons or [])
                            + ([f"added by the router marker: {','.join(k for k in KIND_ORDER if k in kinds - floor)}"]
                               if kinds - floor else [])))
    ok, reviews, carried, _ = evaluate_reviews(
        pr, can_write, kinds, independent=independent, families=families, fallback_family=fallback_family,
        changed_files=changed_files, repo=repo, carry=carry, owner_exceptions=owner_exceptions, history=history,
        version_root=version_root, hosted=hosted)
    lines.extend(reviews)
    if mode == "unit":
        lines.append("security: at the version")
    if carried:
        need_success = True  # A carried review needs hosted proof of the final head.
    if adopted:
        marked, detail = router_marker(pr.get("body"))
        ok = ok and marked
        lines.append(f"{'ok   ' if marked else 'BLOCK'} router marker: {detail}")
    if can_write(login(pr)):
        lines.append("ok    author has write access")
    elif owner_review(pr, can_write):
        lines.append("ok    owner approved this head")
    else:
        ok = False
        lines.append("BLOCK author lacks write access and no owner approved this head")
    found = None
    if mode == "unit":
        passed, detail = light_check() if light_check is not None else unit_checks(pr, auto, carried)
    elif mode == "version":
        state, detail = full_run
        passed = state == "clean"
        found = local_receipt(head, repo) if passed and local_receipt is not None else None
        if found is not None and found[0] is not True:
            passed, detail = False, detail + f"; local receipt: {found[1]}"
    else:
        evidence = deferred(pr) if deferred is not None else None
        if evidence is not None:
            # Deferred tests (docs/specs/review-scope.md I2): the batch receipt at the head is the test evidence.
            passed, detail = deferred_checks(pr, evidence, auto, carried)
            found = local_receipt(head, repo) if local_receipt is not None else None
            if found is not None and found[0] is not True:
                passed, detail = False, detail + f"; local receipt: {found[1]}"  # Lightweight CI's receipt stays required
            elif (found is not None and evidence[1] is False and evidence[2] == NO_RECEIPT and not (passed or auto or carried)
                    and not hosted_blocks(pr)):
                # The approved check list ran whole at this head: the same proof as a batch, for any language or runner.
                passed, detail = True, f"local receipt ({head[:12]}) of the approved check list"
            elif found is not None and passed:
                detail += f"; local receipt ({head[:12]})"
        else:
            passed, detail = checks(pr, need_success, carried)
        if evidence is not None:
            pass
        elif carried and not passed:
            pass  # hosted checks already block a carried review, and a receipt never stands in for them
        elif not passed and not auto and local_receipt is not None and checks_pending(pr):
            detail += "; local receipt: not used while hosted checks are still running"
        elif local_receipt is not None:
            found = local_receipt(head, repo)  # None: the mode is off, so nothing changes
            if found is not None:
                matched, reason = found
                if matched is not True:
                    # Lightweight CI's receipt is required: a green hosted rollup never makes missing proof pass.
                    passed, detail = False, detail + f"; local receipt: {reason}"
                elif passed:
                    detail += f"; local receipt ({head[:12]})"
                elif not need_success:
                    passed, detail = True, f"local receipt ({head[:12]})"
        if auto and not passed and not carried and found is not None and found[0] is True:
            problem = auto_receipt_problem(pr, found, evidence and evidence[1:])
            passed = problem is None
            detail = (f"local receipt ({head[:12]}) of the approved check list" if passed
                      else detail + f"; local receipt: {problem}")
    ok = ok and passed
    if found is not None and found[0] is True and found[1] not in detail:
        detail += receipt_baseline_note(found[1])
    lines.append(f"{'ok   ' if passed else 'BLOCK'} checks: {detail}")
    state = pr.get("mergeStateStatus")
    if blocked_ok and state == "BLOCKED":
        lines.append("ok    merge state: BLOCKED (accepted for the hosted status; GitHub enforces its own rules)")
    elif state not in MERGEABLE:
        if state in (None, "UNKNOWN"):
            raise Unknown(f"merge state is {state}; GitHub has not computed it yet")
        ok = False
        lines.append(f"BLOCK merge state: {state}")
        if behind_observation(pr):
            lines.append("note  BEHIND: the base moved since this head; it alone does not prove a strict up-to-date "
                         "rule; the setup skill's uptodate_doctor.py reads the branch's rules on request")
    return ok, lines


# The release's diagram pull request (docs/specs/review-scope.md part B, Q5): every changed file is one of these.
DIAGRAM_PR = re.compile(r"docs/diagrams/.+|assets/[^/]+\.png|README\.md|docs/specs/release-[^/]+\.md")
MERGE_ORDER_CAP = 20  # other open pull requests the merge-order note reads (Q4)
PR_FILES_CAP = 100  # `gh pr view --json files` lists at most this many


def entry_names(entry):
    names = [entry.get("filename"), entry.get("previous_filename")] if isinstance(entry, dict) else []
    return [name for name in names if isinstance(name, str) and name]


def changes_diagrams(files):
    return isinstance(files, list) and any(name.casefold().startswith("docs/diagrams/")
                                           for entry in files for name in entry_names(entry))


def diagram_note(files, *, static_diagrams=False):
    """Advisory for a static-diagram change outside the release's diagram pull request."""
    if not static_diagrams or not isinstance(files, list):
        return None
    names = [name for entry in files for name in entry_names(entry)]
    if any(name.startswith("docs/diagrams/") for name in names) and not all(DIAGRAM_PR.fullmatch(n) for n in names):
        return ("note  this pull request changes docs/diagrams/; diagrams change only in the release's diagram pull "
                "request, so record the drift in the release record (docs/specs/review-scope.md part B)")
    return None


def release_flow_note(pr, repo):
    """A release-branch advisory for this pull request, independent of the review verdict."""
    head, base = pr.get('headRefName'), pr.get('baseRefName')
    if not isinstance(base, str) or not base or not isinstance(head, str) or not head:
        return None
    if RELEASE_BRANCH.fullmatch(head) or head.startswith('hotfix/'):
        return None
    try:
        import project_progress as pp
        root = pp.find_root(os.getcwd())
        if root is not None and checkout_origin(root) != tuple(repo.lower().split('/')):
            root = None
        if pp.release_flow(root)['release-branch'][0] == 'on':
            default = gh('repo', 'view', repo, '--json', 'defaultBranchRef', '--jq', '.defaultBranchRef.name').strip()
            if default == base:
                return 'note: release flow is on; target the release branch for version work.'
    except (Unknown, OSError, ValueError, ImportError):
        pass
    return None


def unit_note(pr, repo, number):
    """Remind the author about pull request units when another open, non-draft pull request shares the base."""
    try:
        author, base = login(pr), pr.get("baseRefName")
        if not author or not base:
            return None
        # The current pull request can occupy one result.
        listed = json.loads(gh("pr", "list", "--repo", repo, "--state", "open", "--base", base, "--author", author,
                               "--draft=false", "--limit", "2", "--json", "number,isDraft"))
        if any(type(item["number"]) is int and item["number"] != int(number) and item["isDraft"] is False
               for item in listed):
            return "note: one unit takes one pull request. Check whether the other open pull requests share this unit."
    except (Unknown, OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def merge_order_notes(repo, number, files, can_write, base, *, static_diagrams=False):
    """`note` lines for the other open pull requests into the same base branch `base` (at most MERGE_ORDER_CAP read)
    holding a counted approval that may carry over a base merge, when both change the same code or instruction file,
    so that after this merge that approval may no longer carry (review carry). An approval under an owner exception
    never carries and is left out; whether the rest would carry (ledger ties, the carry walk) is not read here, so each
    note is advisory. Never blocking; a list that cannot be read gives one note."""
    failed = ["note  merge order: the other open pull requests could not be read; the merge-order check did not run"]
    try:
        if not isinstance(base, str) or not base:
            return failed
        listed = json.loads(gh("pr", "list", "--repo", repo, "--state", "open", "--base", base, "--json", "number",
                               "--limit", str(MERGE_ORDER_CAP + 2)))
        others = [item["number"] for item in listed if item["number"] != int(number)]
        if any(type(other) is not int or other < 1 for other in others):
            return failed
        mine = {name for entry in files for name in entry_names(entry)
                if not carry_path_is_docs(name, static_diagrams=static_diagrams)}
        notes = []
        for other in others[:MERGE_ORDER_CAP]:
            data = json.loads(gh("pr", "view", str(other), "--repo", repo, "--json",
                                 "headRefOid,baseRefName,comments,files"))
            check_review_pages(data.get("comments"))
            if data.get("baseRefName") != base:
                continue
            if not any(found[0] == "APPROVE" and exception_field(found[3]) == (None, None)
                       for found in counted_verdicts(data, can_write, [data["headRefOid"]]).values()):
                continue
            theirs = data.get("files")
            if not isinstance(theirs, list) or len(theirs) >= PR_FILES_CAP:
                notes.append(f"note  merge order: #{other} holds an approval, but its changed files could not be read "
                             "in full")
                continue
            shared = sorted(mine & {item.get("path") for item in theirs if isinstance(item, dict)})
            if shared:
                notes.append(f"note  merge order: merging this first may cost #{other} the carry of its approval "
                             f"(advisory: its carry evidence is not read); both change "
                             f"{shared[0]}" + (f" and {len(shared) - 1} more" if len(shared) > 1 else ""))
        if len(others) > MERGE_ORDER_CAP:
            notes.append(f"note  merge order: read only {MERGE_ORDER_CAP} of the other open pull requests")
        return notes
    except (Unknown, ValueError, KeyError, TypeError, AttributeError):
        return failed


COMPARE_CAP = 300  # GitHub's compare API lists at most this many files


def compare(repo, base, head, number=None):
    """Files changed from the merge base to `head`, bound to those SHAs, and the merge base."""
    files, merge_base, _ = compare_data(repo, base, head, number)
    return files, merge_base


def compare_data(repo, base, head, number):
    """Share the complete-file comparison with the review brief, which also needs commit subjects."""
    data = json.loads(gh("api", f"repos/{repo}/compare/{base}...{head}"))
    files = data.get("files")
    if not isinstance(files, list):
        raise Unknown("the compare API did not list every changed file")
    commits = data.get("commits")
    commits = commits if isinstance(commits, list) else None
    if len(files) >= COMPARE_CAP:
        local = compare_local_if_present(base, head)
        if local is not None:
            files, merge_base = local
            return files, merge_base, commits
    merge_base = (data.get("merge_base_commit") or {}).get("sha")
    if not isinstance(merge_base, str) or not SHA.fullmatch(merge_base):
        raise Unknown("the compare API gave no merge base")
    if len(files) >= COMPARE_CAP:
        if number is None:
            raise Unknown("the compare API did not list every changed file")
        files = pull_files(repo, number, base, head)
    return files, merge_base, commits


def pull_files(repo, number, base, head):
    endpoint = f"repos/{repo}/pulls/{number}"

    def snapshot():
        pull = json.loads(gh("api", endpoint))
        if not isinstance(pull, dict) or any(
                not isinstance(pull.get(side), dict) or pull[side].get("sha") != oid
                for side, oid in (("base", base), ("head", head))):
            raise Unknown("the pull request's head or base changed during the file read")
        count = pull.get("changed_files")
        if type(count) is not int or count < COMPARE_CAP:
            raise Unknown("the pull request's changed file count could not be established")
        return count

    count = snapshot()
    pages = json.loads(gh("api", f"{endpoint}/files?per_page=100", "--paginate", "--slurp"))
    if not isinstance(pages, list) or any(not isinstance(page, list) for page in pages):
        raise Unknown("the pull request files API did not list every changed file")
    files = [entry for page in pages for entry in page]
    if (len(files) != count or any(
            not isinstance(entry, dict) or not isinstance(entry.get("filename"), str) or not entry["filename"]
            or not isinstance(entry.get("status"), str)
            or (entry["status"] == "renamed" and len(entry_names(entry)) != 2) for entry in files)
            or len({entry["filename"] for entry in files}) != count or snapshot() != count):
        raise Unknown("the pull request files API did not list every changed file")
    return files


def compare_local_if_present(base, head):
    from review_route import has_commit

    pr = {"baseRefOid": base, "headRefOid": head}
    release_refs(pr)
    present = False
    try:
        with release_objects(Path.cwd()) as git:
            present = has_commit(git, base) and has_commit(git, head)
            if present:
                return local_compare(git, pr)
    except (Unknown, ValueError):
        if present:
            raise
    return None


@contextmanager
def release_objects(root):
    """Use the same offline, config-free object access as review carry."""
    import review_carry
    try:
        _, common = review_carry.git_metadata.git_dirs(root)
        with tempfile.TemporaryDirectory(prefix="fnl-version-") as folder:
            git = review_carry.Objects(Path(folder), Path(common) / "objects")
            git.env["GIT_ALLOW_PROTOCOL"] = ""
            yield git
    except review_carry.DeadlineExceeded as error:
        raise Unknown("comparing the local release commits took too long") from error
    except (review_carry.Unreadable, OSError) as error:
        raise Unknown("the local release objects could not be read") from error


def release_refs(pr):
    base, head = pr.get("baseRefOid"), pr.get("headRefOid")
    if not all(isinstance(oid, str) and SHA.fullmatch(oid) for oid in (base, head)):
        raise Unknown("the release head or base could not be read")
    return base, head


def local_compare(git, pr):
    """Complete file comparison against the local merge base, including both sides' modes and blob IDs."""
    base, head = release_refs(pr)
    bases = git.words("merge-base", "--all", base, head)
    if len(bases) != 1:
        raise Unknown("the pull request has no single merge base")
    diff = git.run("diff-tree", "-r", "-z", "--raw", "--no-commit-id", "--find-renames", bases[0], head)[1]
    rows = iter(diff.split(b"\0")[:-1])
    files = []
    for meta in rows:
        old_mode, new_mode, old_blob, new_blob, status = meta[1:].decode("ascii").split()
        name = os.fsdecode(next(rows))
        entry = {"filename": name, "status": {"A": "added", "D": "removed", "R": "renamed"}.get(status[0], "modified"),
                 "base": (old_mode, old_blob), "head": (new_mode, new_blob)}
        if entry["status"] == "renamed":
            entry.update(previous_filename=name, filename=os.fsdecode(next(rows)))
        files.append(entry)
    return files, bases[0]


def local_sides(files):
    sides = {}
    for entry in files:
        head = entry["filename"]
        for path, side in ((entry.get("previous_filename", head), "base"), (head, "head")):
            if entry[side][0] != "000000":
                sides[path, side] = entry[side]
    return sides


def comparison_mode(repo, files, refs):
    if files and all(isinstance(entry, dict) and "base" in entry and "head" in entry for entry in files):
        local = local_sides(files)
        return lambda path, side: local.get((path, side), (None, None))[0]
    modes = {}

    def file_mode(path, side):
        if side not in modes:
            modes[side] = tree_modes(repo, refs[side])
        return modes[side].get(path)

    return file_mode


def unit_merge_base(git, pr):
    base, head = release_refs(pr)
    bases = git.words("merge-base", "--all", base, head)
    if len(bases) != 1:
        raise Unknown("the unit has no single merge base")
    return bases[0], head


UNIT_POLICY = re.compile(r"^(?:Unit reviews|Unit review level|Sensitive unit path|Test policy):")


def local_context(git, tree, *, linked=True):
    """Root instruction text by file, from the local Git object database.

    An exact link to the other instruction file gives that file's text under its own name too; `linked=False` leaves
    the link out, so each text comes once, as in `hosted_context`."""
    def size(blob):
        return int(git.words("cat-file", "-s", blob)[0])

    entries = [entry for entry in git.root(tree) if os.fsdecode(entry[1]) in ADOPTION_FILES]
    for mode, name, blob in entries:
        link = mode == b"120000"
        if link:
            targets = [entry for entry in entries if entry[1] != name]
            if (len(targets) != 1 or size(blob) != len(targets[0][1])
                    or git.run("cat-file", "blob", blob)[1] != targets[0][1]):
                raise Unknown("a root unit instruction file links elsewhere")
            mode, _, blob = targets[0]
        if mode not in (b"100644", b"100755") or size(blob) > ADOPTION_CAP:
            raise Unknown("the root unit instructions could not be read")
        if link and not linked:
            continue
        yield name, git.run("cat-file", "blob", blob)[1].decode("utf-8")


def unit_context(git, tree):
    """Policy lines by root instruction file, preserving duplicates for the removal check."""
    return {name: Counter(line for line in text.splitlines() if UNIT_POLICY.match(line))
            for name, text in local_context(git, tree)}


def unit_level(git, pr, can_write=None, *, history=None, reasons=None):
    """None keeps the full policy when instructions or comments cannot be read."""
    from review_carry import Unreadable
    from review_pr import kind_history

    if not isinstance(pr.get("body"), str):
        return None
    branch = pr.get("baseRefName")
    if isinstance(branch, str) and (test_fix_unit(pr, branch) or security_fix_unit(pr, branch)):
        return None
    try:
        check_review_pages(pr.get("comments"))
        base, _ = release_refs(pr)
        context = unit_context(git, base)
        rules = {line for lines in context.values() for line in lines}
        if not context or {"Unit reviews: full", "Test policy: on request"} & rules:
            return None
        merge_base, head = unit_merge_base(git, pr)
        original = context if merge_base == base else unit_context(git, merge_base)
        if any(original.values()):
            proposed = unit_context(git, head)
            if any(lines - proposed.get(name, Counter()) for name, lines in original.items()):
                return None
    except (Unreadable, Unknown, OSError, ValueError, IndexError, StopIteration):
        return None
    if re.search(r"^Unit review level: Large\r?$", pr["body"], re.MULTILINE):
        if reasons is not None:
            reasons.append("pull request body")
        return "Large"
    if can_write is not None:  # Release stage checks open unit findings separately.
        for kind in KIND_ORDER:
            reports, _ = kind_history(pr["comments"], can_write, kind, eligible=history)
            latest = max((report for report in reports if report["counted"]),
                         key=lambda report: (report["created"], report["verdict"] == "REWORK"), default=None)
            if latest and latest["verdict"] == "REWORK":
                if reasons is not None:
                    reasons.append(f"counted {kind} REWORK")
                return "Large"
    return "Tiny"


def local_floor(git, files, *, static_diagrams=False):
    sides = local_sides(files)

    def read(path, side):
        try:
            return git.run("cat-file", "blob", sides[path, side][1])[1].decode("utf-8")
        except UnicodeError:
            return None

    return required_kinds(files, read, lambda path, side: sides[path, side][0], static_diagrams=static_diagrams)


def version_floor(file_kinds, uncovered):
    """Security at the release head, file kinds, and code for gaps in coverage."""
    kinds = file_kinds - ({"code", "docs"} if uncovered or "code" in file_kinds else set())
    return kinds | ({"code", "security"} if uncovered else {"security"})


PULL_LIST_LIMIT = 1000
OPEN_PULL_FIELDS = "number,baseRefName,headRefName,isDraft,isCrossRepository"


def listed_pulls(repo, state, fields, base=None):
    ref = [] if base is None else ["--base", base]
    data = json.loads(gh("pr", "list", "--repo", repo, "--state", state, *ref, "--json", fields,
                         "--limit", str(PULL_LIST_LIMIT)))
    if (not isinstance(data, list) or len(data) >= PULL_LIST_LIMIT
            or not all(isinstance(item, dict) and type(item.get("number")) is int and item["number"] > 0
                       for item in data)
            or len({item["number"] for item in data}) != len(data)):
        raise Unknown("the pull requests could not be listed in full")
    return data


def open_pulls(repo, base=None):
    data = listed_pulls(repo, "open", OPEN_PULL_FIELDS, base)
    if not all(isinstance(item.get("baseRefName"), str) and isinstance(item.get("headRefName"), str)
               and type(item.get("isDraft")) is bool and type(item.get("isCrossRepository")) is bool
               and (base is None or item["baseRefName"] == base) for item in data):
        raise Unknown("the open pull requests could not be read")
    return data


def unit_reviews(pr, repo, root, git, can_write, *, independent=False, history=None, level=None):
    """Count the unit's reviews by the same rules for an open or a landed unit."""
    check_review_pages(pr.get("comments"), pr.get("reviews"))
    if not isinstance(pr.get("body"), str):
        raise Unknown("the unit pull request body could not be read")
    if adoption_at(repo, pr["baseRefOid"])[0] and not router_marker(pr["body"])[0]:
        return set(), []
    floor = set()
    if level in (None, "Large"):
        files, _ = local_compare(git, pr)
        static_diagrams = changes_diagrams(files) and diagram_policy_at(pr["baseRefOid"], git=git)
        floor, _ = local_floor(git, files, static_diagrams=static_diagrams)
    kinds = review_kinds(pr, floor - {"security"}, True, light=level is not None)
    cached = []

    def carry():
        if not cached:
            cached.append(carry_heads(pr, root))
        return cached[0]

    carry = carry if level is None else None
    families = (independent_families(pr, kinds, carry=carry if can_write(login(pr)) else None)
                if independent else None)
    ok, lines, carried, heads = evaluate_reviews(pr, can_write, kinds, independent=independent, families=families,
                                                carry=carry, history=None if independent else history)
    if not ok or (carried and not unit_checks(pr, carried=True)[0]):
        return set(), lines
    return heads, lines


def version_review_base(git, root, pr, can_write, ledger_text=None):
    """An independently approved earlier code round on this release PR, or None."""
    from review_carry import Unreadable
    from review_pr import attempts

    base, head = release_refs(pr)
    check_review_pages(pr.get("comments"))
    earlier = max((item for item in attempts(pr["comments"], can_write, "code")
                   if item["head"] != head or item["verdict"] == "REWORK"),
                  key=lambda item: (item["created"], item["verdict"] == "REWORK", item["index"]), default=None)
    if earlier is None or earlier["verdict"] != "APPROVE":
        return None
    named = earlier["head"]
    try:
        # The current base must already be in the reviewed history. A main update after the
        # review supplies no carry, even before the release branch merges it.
        if not git.is_ancestor(named, head) or not git.is_ancestor(base, named):
            return None
    except Unreadable:
        return None
    if named == base:
        return None
    previous = dict(pr, headRefOid=named)
    carry = (lambda: carry_heads(previous, root)) if can_write(login(pr)) else None
    families = independent_families(previous, {"code"}, carry=carry, root=root, ledger_text=ledger_text)
    if not valid_families(families):
        return None
    ok, lines, _, _ = evaluate_reviews(previous, can_write, {"code"}, independent=True, families=families)
    return named if ok and not owner_exception_approval(lines) else None


def version_coverage(git, root, repo, pr, can_write, *, independent=False, history=None):
    """Shortfall in base..head and any independent-merge conditions attached to the unit evidence."""
    import review_carry
    base, head = release_refs(pr)
    branch = pr["headRefName"]
    commits = [line.split() for line in git.run("rev-list", "--topo-order", "--reverse", "--parents",
                                               f"{base}..{head}")[1].decode("ascii").splitlines()]
    by_oid = {commit[0]: commit[1:] for commit in commits}
    covered, multiple_bases, notes, non_independent = set(), set(), [], []
    for oid, parents in by_oid.items():
        if len(parents) == 2:
            try:
                bases = git.words("merge-base", "--all", *parents)
                if len(bases) > 1:
                    multiple_bases.add(oid)
                review_carry.check_merge_tree(git, oid, *parents, bases, landing=True)
            except review_carry.Stop:
                continue
            covered.add(oid)

    def reviewed_range(base, heads):
        ranges = [set(git.words("rev-list", f"{base}..{named}")) for named in sorted(heads)]
        return set.intersection(*ranges) if ranges else set()

    for item in listed_pulls(repo, "merged", "number,mergeCommit", branch):
        git.renew_deadline()
        merged = (item.get("mergeCommit") or {}).get("oid")
        if not isinstance(merged, str) or not SHA.fullmatch(merged):
            raise Unknown("a merged unit has no merge commit")
        parents = by_oid.get(merged, [])
        if len(parents) != 2:
            continue  # A squash, rebase or merge outside base..head proves no reviewed range here.
        number = str(item["number"])
        unit = read_pull_request(number, repo, FIELDS + PR_SCOPE + ",mergeCommit", gh)
        if (unit.get("state") != "MERGED" or unit.get("baseRefName") != branch
                or (unit.get("mergeCommit") or {}).get("oid") != merged):
            raise Unknown("the merged unit changed during the coverage read")
        landed_base, landed_head = parents
        if unit.get("headRefOid") != landed_head:
            continue
        if merged in multiple_bases:
            notes.append(f"note  unit #{number} has multiple merge bases and supplies no review coverage")
            continue
        # A merged PR can report the branch's current base. Its landing commit pins the historical base.
        unit = dict(unit, baseRefOid=landed_base)
        heads, lines = unit_reviews(unit, repo, root, git, can_write, independent=independent, history=history)
        evidence = reviewed_range(landed_base, heads) & by_oid.keys()
        if independent and evidence - covered:
            notes.extend(f"{line} (unit #{number})" for line in lines if " review: owner exception " in line)
        if independent and not heads:
            plain, _ = unit_reviews(unit, repo, root, git, can_write, history=history)
            non_independent.append((number, reviewed_range(landed_base, plain) & by_oid.keys()))
        covered.update(oid for oid in evidence if len(by_oid[oid]) < 2)

    git.renew_deadline()
    if covered != by_oid.keys() and (named := version_review_base(git, root, pr, can_write)):
        covered.update(reviewed_range(base, {named}))
    uncovered = [oid for oid in by_oid if oid not in covered]
    notes.extend(f"BLOCK independent unit reviews: #{number} has coverage without independent approval"
                 for number, commits in non_independent if (commits - covered) & by_oid.keys())
    return uncovered, notes


def tree_modes(repo, ref):
    """{path: git mode} for every file at `ref`; a truncated tree is unknown."""
    data = json.loads(gh("api", f"repos/{repo}/git/trees/{ref}?recursive=1"))
    tree = data.get("tree") if isinstance(data, dict) else None
    if data.get("truncated") is not False or not isinstance(tree, list):
        raise Unknown("the git tree API did not list every file")
    return {item["path"]: item.get("mode") for item in tree if isinstance(item, dict) and isinstance(item.get("path"), str)}


def file_at(repo, path, ref):
    return gh("api", "-H", "Accept: application/vnd.github.raw+json", f"repos/{repo}/contents/{path}?ref={ref}")


def adopted_at(repo, base):
    """Whether the base commit adopted the gate (see `adoption_at`)."""
    return adoption_at(repo, base)[0]


def hosted_context(repo, base):
    """Root instruction text at the base SHA. A clean 404 means absent; other failures are Unknown.

    An exact link to the other instruction file is read on that file's own turn.
    """
    if not isinstance(base, str) or not SHA.fullmatch(base):
        raise Unknown("the pull request has no base commit")
    for path in ADOPTION_FILES:
        result = run_gh("api", f"repos/{repo}/contents/{path}?ref={base}")
        if result.returncode != 0:
            if "(HTTP 404)" in result.stderr:
                continue
            raise Unknown(f"{path} at the base commit could not be read")
        data = strict_object(result.stdout)
        if data is not None and data.get("type") == "symlink":
            if data.get("target") == next(other for other in ADOPTION_FILES if other != path):
                continue
        if data is None or data.get("type") != "file":
            raise Unknown(f"{path} at the base commit is not a regular file")
        size = data.get("size")
        if type(size) is not int or not 0 <= size <= ADOPTION_CAP:
            raise Unknown(f"{path} at the base commit could not be read")
        content = data.get("content")
        if data.get("encoding") != "base64" or not isinstance(content, str):
            raise Unknown(f"{path} at the base commit could not be read")
        try:
            blob = base64.b64decode("".join(content.split()), validate=True)
        except ValueError:
            raise Unknown(f"{path} at the base commit could not be read")
        if len(blob) != size:
            raise Unknown(f"{path} at the base commit could not be read")
        try:
            yield path, blob.decode("utf-8")
        except UnicodeDecodeError:
            raise Unknown(f"{path} at the base commit is not UTF-8")


def adoption_at(repo, base):
    """(review gate adopted, UI marker adopted) in the hosted base context."""
    adopted = ui = False
    for _, text in hosted_context(repo, base):
        adopted = adopted or adopts(text)
        ui = ui or adopts(text, UI_ADOPTION_TOKEN)
    return adopted, adopted and ui


DIAGRAM_POLICY = "Diagram sources: static"
DIAGRAM_DECLARATION = re.compile(r"^ {0,3}Diagram sources[ \t]*:", re.IGNORECASE)
CONTEXT_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def diagram_declarations(text):
    """Standalone declarations outside Markdown examples and comments."""
    fence = None
    in_comment = False
    for line in text.splitlines():
        mark = CONTEXT_FENCE.fullmatch(line)
        if fence is not None:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = None
        elif not in_comment and mark:
            fence = mark[1]
        else:
            if not in_comment and DIAGRAM_DECLARATION.match(line):
                yield line
            for token in re.findall(r"<!--|-->", line):
                in_comment = token == "<!--"


def diagram_policy_at(base, *, repo=None, git=None):
    """Enable static diagrams only with one exact declaration in the pull request's base context."""
    from review_carry import Unreadable

    if not isinstance(base, str) or not SHA.fullmatch(base):
        return False
    try:
        context = hosted_context(repo, base) if git is None else local_context(git, base, linked=False)
        return [line for _, text in context for line in diagram_declarations(text)] == [DIAGRAM_POLICY]
    except (Unknown, Unreadable, OSError, ValueError, IndexError):
        return False


def main(argv=None):
    from run_env import refuse_in_worker_mode  # docs/specs/worker-mode.md B1
    refuse_in_worker_mode()
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("number")
    parser.add_argument("--repo", required=True, help="owner/name of the repository the pull request belongs to")
    parser.add_argument("--kinds", action="store_true", help="only report the review kinds the changed files need")
    parser.add_argument("--lane", action="store_true", help="alias of --kinds that exits 0 only when docs alone is needed")
    parser.add_argument("--independent", action="store_true", help="require each review to come from another family than the author's, or from a higher model of it")
    parser.add_argument("--preflight", action="store_true",
                        help="preview the plain or independent check without recording metrics or an away receipt")
    parser.add_argument("--fallback-family", choices=("claude", "codex", "antigravity"),
                        help="with --independent, during an away lease or with the recorded same-family security fallback: accept the author's own family when no other is reachable")
    parser.add_argument("--auto-merge", action="store_true",
                        help="after MERGE OK, say whether the recorded auto-merge setting lets the host merge without asking")
    parser.add_argument("--ci-context", metavar="NAME",
                        help="run as the hosted status NAME: ignore that status, accept merge state BLOCKED, exit 3 while checks run")
    parser.add_argument("--recheck", metavar="EVIDENCE",
                        help="with --ci-context: read an owner exception's evidence again; exit 0 unchanged, 3 otherwise")
    parser.add_argument("--full", action="store_true", help="print every report line")
    args = parser.parse_args(argv)
    # The hosted workflow reads the original head line and uses the original exit code.
    if args.full or args.ci_context is not None or args.recheck is not None or args.kinds or args.lane:
        return run_gate(args)
    output = io.StringIO()
    with redirect_stdout(output):
        result = run_gate(args)
    report = output.getvalue()
    if len(report.encode()) <= REPORT_LIMIT:
        print(report, end="")
    else:
        lines = report.removesuffix("\n").split("\n")
        verdict = next(index for index in range(len(lines) - 1, -1, -1)
                       if lines[index].startswith(("MERGE ", "PREFLIGHT ", "AUTO-MERGE ", "LIGHT UNIT MERGE ", "UNKNOWN ")))
        items = [(lines.pop(verdict), True)]
        items.extend((line, not line.startswith(("note  merge order: merging this first may cost ",
                                                "ok    author has write access",
                                                "ok    checks: all passed",
                                                "ok    merge state: CLEAN"))) for line in lines)
        for line in bounded_lines(items):
            print(line)
    return result


def run_gate(args):
    if args.preflight and (args.lane or args.kinds or args.fallback_family or args.auto_merge
                           or args.ci_context is not None):
        print("UNKNOWN --preflight takes only the plain check or --independent")
        return 2
    if (args.lane or args.kinds) and args.independent:
        print("UNKNOWN --kinds and --lane cannot verify independent merge reviews")
        return 2
    if args.auto_merge and (args.lane or args.kinds or args.ci_context is not None):
        print("UNKNOWN --auto-merge takes no --kinds, --lane or --ci-context")
        return 2
    # Auto-merge always checks reviewer independence (docs/specs/auto-merge.md); the away receipt stays explicit.
    explicit_independent = args.independent
    args.independent = args.independent or args.auto_merge
    if args.fallback_family and not args.independent:
        print("UNKNOWN --fallback-family needs --independent")
        return 2
    if args.ci_context is not None and (args.lane or args.kinds or args.independent
                                        or not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", args.ci_context)):
        print("UNKNOWN --ci-context takes a lowercase status name and no --lane or --independent")
        return 2
    if not args.number.isdigit() or not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo):
        print("UNKNOWN expected a pull request number and --repo owner/name")
        return 2
    if args.recheck is not None:
        if args.ci_context is None:
            print("UNKNOWN --recheck needs --ci-context")
            return 2
        same = exception_unchanged(args.recheck, args.number, args.repo, gh)
        print("owner exception: unchanged" if same else "owner exception: it or its review changed or could not be read")
        return 0 if same else 3
    print(f"repo {args.repo} pull request #{args.number}")
    gate_mode = "auto-merge" if args.auto_merge else "independent" if args.independent else "plain"
    pr = None
    can_write = None
    try:
        context = release_context(args.repo)
        fields = FIELDS + PR_SCOPE + (",isCrossRepository,isDraft" if context else "")
        pr = read_pull_request(args.number, args.repo, fields, gh)

        def receipt_at_base(head, repo):
            return local_receipt(head, repo, base=pr.get("baseRefOid"))

        mode = version_mode(pr, args.repo, context)
        if not (args.kinds or args.lane) and args.ci_context is None:
            flow_note = release_flow_note(pr, args.repo) if mode is None else None
            if flow_note:
                print(flow_note)
            note = unit_note(pr, args.repo, args.number)
            if note:
                print(note)
        if args.ci_context is not None and isinstance(pr.get("statusCheckRollup"), list):
            pr["statusCheckRollup"] = [check for check in pr["statusCheckRollup"] if not isinstance(check, dict)
                                       or (check.get("name") or check.get("context")) != args.ci_context]
        files_cache = []
        coverage_lines = []
        full_run = None
        light_level = None
        level_reasons = []
        light_check = None
        static_diagrams = False
        history = None if args.ci_context is not None else ledger_walk(args.repo) if mode else None
        if mode == "version":
            root, hosted = context
            can_write = writer_check(args.repo, permission)
            with release_objects(root) as git:
                files_cache.append(local_compare(git, pr))
                static_diagrams = (changes_diagrams(files_cache[0][0])
                                   and diagram_policy_at(pr["baseRefOid"], git=git))
                uncovered, coverage_lines = version_coverage(git, root, args.repo, pr, can_write,
                                                             independent=args.independent, history=history)
                file_kinds, file_reasons = local_floor(git, files_cache[0][0], static_diagrams=static_diagrams)
            coverage_lines.extend(f"note  uncovered commit: {oid[:12]}" for oid in uncovered)
            if not (args.lane or args.kinds):
                units = open_pulls(args.repo, pr["headRefName"])
                if units:
                    coverage_lines.append(f"BLOCK checks: {len(units)} open unit pull request(s); merge the units first")
                full_run = version_tests(root, hosted, pr, *files_cache[0], auto=args.auto_merge)
        elif mode == "unit":
            from project_progress import unit_review

            root = context[0]
            if unit_review(root)[0] == "light":
                can_write = writer_check(args.repo, permission)
                with release_objects(root) as git:
                    light_level = unit_level(git, pr, can_write, history=history, reasons=level_reasons)
                    if light_level:
                        files_cache.append(local_compare(git, pr))
                        static_diagrams = (changes_diagrams(files_cache[0][0])
                                           and diagram_policy_at(pr["baseRefOid"], git=git))
                        light_floor = (local_floor(git, files_cache[0][0], static_diagrams=static_diagrams)
                                       if light_level == "Large" else (set(), []))
            if light_level:
                def light_check():
                    return light_unit_checks(pr, args.repo, root, light_level, *files_cache[0], local_receipt,
                                             hosted_only=args.auto_merge)

        def changed_files():
            if not files_cache:
                files_cache.append(compare(args.repo, pr["baseRefOid"], pr["headRefOid"], args.number))
            return files_cache[0][0]

        def floor():
            """The review kinds the changed files need; a list that cannot be read is code + security (decision 1),
            except under --auto-merge, where an incomplete inventory is unknown (docs/specs/auto-merge.md)."""
            nonlocal static_diagrams
            if mode == "version":
                return version_floor(file_kinds, uncovered), ["version coverage", *file_reasons]
            if light_level:
                kinds, reasons = light_floor
                level = f"{light_level} light unit"
                if level_reasons:
                    level += f" ({level_reasons[0]})"
                return kinds - {"security"}, [level, *reasons]
            try:
                files = changed_files()
            except (Unknown, KeyError, ValueError, TypeError):
                if args.auto_merge:
                    raise Unknown("auto-merge needs every changed file listed") from None
                if mode == "unit":
                    raise Unknown("unit review needs every changed file listed") from None
                return set(CODE), ["unknown: the changed files could not be listed"]
            refs = {"base": files_cache[0][1], "head": pr["headRefOid"]}
            static_diagrams = changes_diagrams(files) and diagram_policy_at(pr.get("baseRefOid"), repo=args.repo)
            file_mode = comparison_mode(args.repo, files, refs)
            kinds, reasons = required_kinds(files, lambda path, side: file_at(args.repo, path, refs[side]), file_mode,
                                            static_diagrams=static_diagrams)
            return kinds - {"security"} if mode == "unit" else kinds, reasons

        if args.lane or args.kinds:
            print(f"head {pr['headRefOid']}")
            kinds, reasons = floor()
            if mode:
                kinds = review_kinds(pr, kinds, True, light=bool(light_level), version=mode == "version")
            print(kinds_line(kinds, reasons))
            if mode == "unit":
                print("security: at the version")
            for line in coverage_lines:
                print(line)
            note = diagram_note(files_cache[0][0], static_diagrams=static_diagrams) if files_cache else None
            if note:
                print(note)
            if args.kinds:
                return 0
            docs = kinds == {"docs"}
            print("LANE OK: docs review only" if docs else "LANE NO: " + " and ".join(k for k in KIND_ORDER if k in kinds))
            return 0 if docs else 1
        if can_write is None:
            can_write = writer_check(args.repo, permission)
        if not isinstance(pr.get("body"), str):
            raise Unknown("the pull request body could not be read")
        adopted = adoption_at(args.repo, pr.get("baseRefOid"))[0]
        required, reasons = floor()
        kinds = review_kinds(pr, required, mode is not None or adopted, light=bool(light_level),
                             version=mode == "version")
        reviewed = [kind for kind in ("code", "security", "docs") if kind in kinds]
        walk = []

        def carry():  # one walk serves the author families and the carried reviews
            if not walk:
                walk.append(carry_heads(pr))
            return walk[0]
        def deferred(data):  # the deferred checks line (docs/specs/review-scope.md I2); None leaves the hosted rule
            try:
                files = changed_files()
            except (Unknown, KeyError, ValueError, TypeError):
                files = None
            if files is None:
                found = deferred_receipt(data, args.repo, [], None)
                if found is None or found[1] is None:
                    return found
                return found[0], False, "the changed files could not be listed", []
            return deferred_receipt(data, args.repo, files, files_cache[0][1])
        # Nothing carries with --fallback-family or for an author without write access, so no merge is left out there.
        families = independent_families(pr, reviewed, carry=carry if not light_level and args.fallback_family is None
                                        and can_write(login(pr)) else None) if args.independent else None

        ok, lines = evaluate(pr, can_write, adopted=adopted, required=required, reasons=reasons,
                             independent=args.independent, families=families,
                             local_receipt=None if mode == "unit" or args.ci_context is not None else receipt_at_base,
                             repo=args.repo, fallback_family=args.fallback_family, changed_files=changed_files,
                             blocked_ok=args.ci_context is not None, need_success=args.auto_merge,
                             carry=None if mode == "version" or light_level else carry,
                             deferred=None if mode or args.ci_context is not None else deferred,
                             history=None if args.independent or args.ci_context is not None else
                             history if mode else ledger_walk(args.repo), mode=mode, full_run=full_run,
                             version_root=root if mode == "version" else None, light_check=light_check,
                             hosted=args.ci_context is not None)
        if coverage_lines:
            lines[2:2] = coverage_lines
            ok = ok and not any(line.startswith("BLOCK ") for line in coverage_lines)
        light_merge = (ok and light_level and pr.get("isDraft") is False
                       and not (args.independent or args.ci_context or args.preflight)
                       and not owner_exception_approval(lines))
        light_held = False
        if light_merge or (ok and light_level and args.independent):  # --auto-merge implies --independent
            open_kinds = unit_open_reviews(pr, can_write, history)
            problem = (f"open review findings ({', '.join(open_kinds)})" if open_kinds
                       else None if args.independent  # the independent check above already judged the reviews
                       else light_review_problem(pr, can_write, kinds))
            if problem:
                lines.append(f"note  light unit: {problem}. The merge needs the owner's go.")
                light_merge, light_held = False, True
        note = diagram_note(files_cache[0][0], static_diagrams=static_diagrams) if files_cache else None
        if note:
            lines.append(note)
        if args.ci_context is None:  # the hosted status has no local ledger
            note = route_evidence_note(pr)
            if note:
                lines.append(note)
        evidence = None
        if args.ci_context is not None:
            snapshot = pr.get("exceptionSnapshot")
            if ok and owner_exception_approval(lines):
                evidence = hosted_evidence(pr, can_write, lines)
                lines.append("note  the hosted status cannot see the local ledger, so the review's dispatch is unverified; "
                             "the owner runs the local merge check right before merging by hand")
                lines.append(f"exception evidence {evidence}" if evidence else
                             "BLOCK owner exception: it or its review changed during the check")
            elif (snapshot and snapshot["owner"] is None
                  and any(line.startswith("BLOCK ") and " owner exception " in line for line in lines)):
                # The workflow's token names no owner, so without the owner file it counts no exception.
                lines.append("note  the hosted status cannot read the owner's login, so it counts no owner exception; "
                             "the owner merges by hand after the local merge check")
        pending = not ok and args.ci_context is not None and checks_pending(pr)
        if not ok and not pending:
            count = rework_rounds(pr["comments"], can_write)
            limit = rework_limit(host_text())
            if count >= limit:
                lines.append(f"checkpoint due: {count}/{limit}")
    except (Unknown, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"UNKNOWN {error}")
        if not (args.lane or args.kinds or args.preflight) and args.ci_context is None:
            record_gate(args.repo, args.number, False, ["unknown"], [], gate_mode, pr, can_write)
        return 2
    print("\n".join(lines))
    if pending:
        print("MERGE PENDING: hosted checks are still running")
        return 3
    if args.ci_context is not None and ok and owner_exception_approval(lines):
        if evidence is None:
            print("MERGE PENDING: the owner exception or its review changed during the check")
            return 3
        # Its own exit code: the workflow posts success only after `--recheck` (docs/specs/hosted-exceptions.md).
        print("MERGE OWNER ONLY: a review counts only as an owner exception; the owner merges by hand")
        return 4
    # A review that counts only as an owner exception is manual-only evidence: under --independent (the away merge
    # gate) and --auto-merge it is never MERGE OK and records no away receipt (docs/specs/review-scope.md D1 rule 4).
    # A light unit held by open findings gets the same answer under explicit --independent.
    owner_only = None
    if ok and args.independent and owner_exception_approval(lines):
        owner_only = "a review counts only as an owner exception; the owner merges by hand"
    elif light_held and explicit_independent:
        owner_only = "a light unit has open review findings; the owner merges by hand"
    if ok and args.preflight and not owner_only:
        print("PREFLIGHT OK: run the merge gate again before merging")
        return 0
    if owner_only:
        print(f"MERGE OWNER ONLY: {owner_only}")
    else:
        print("MERGE OK: merge pinned to the head above" if ok else "MERGE BLOCKED")
    if args.ci_context is None and not args.preflight:
        record_gate(args.repo, args.number, ok, [] if ok else gate_reasons(lines) or ["unknown"],
                    [kind for kind in KIND_ORDER if kind in kinds],
                    gate_mode, pr, can_write)
    if owner_only:
        if args.auto_merge:
            print(f"AUTO-MERGE NO: {owner_only}")
        return 1
    recorded_away = ok and explicit_independent and away_receipt(args.repo, args.number, pr["headRefOid"])
    if recorded_away:
        print("receipt: recorded for the away lease (afk.py allows this merge for 15 minutes)")
    if ok and args.auto_merge:
        value, source = auto_merge_setting(args.repo)
        print(f"auto-merge: {value} ({source})")
        if value != "on" or light_held:
            print("AUTO-MERGE NO: ask the owner")
            return 1
        for note in merge_order_notes(args.repo, args.number, changed_files(), can_write, pr.get("baseRefName"),
                                      static_diagrams=static_diagrams):
            print(note)
        print("AUTO-MERGE OK: merge pinned to the head above without asking")
    if light_merge:
        print("LIGHT UNIT MERGE OK: merge into the release branch pinned to the head above without asking")
    if ok and not (args.auto_merge or args.ci_context is not None or args.preflight or light_level or recorded_away):
        value, source = auto_merge_setting(args.repo)
        if value == "on" and not away_covered(args.repo):
            print(f"note  auto-merge: on ({source}); before asking the owner, run this check again with --auto-merge")
    return 0 if ok else 1


ROUTE_COMMITS = 500
ROUTE_RECORDS = 2000
ROUTE_OUTPUT = 8 * 1024 * 1024  # bytes one Git call of the note may return
NOT_CHECKED = "note  route evidence: not checked (%s)"


class RouteUnknown(Exception):
    """The note cannot know; its argument is the fixed cause."""


def route_evidence_note(pr):
    """One advisory `note` naming the pull request's agent commits that no implementation dispatch range or keep line
    of the local ledger ties (docs/specs/route-evidence.md part C), or None when all are tied. It reads only the local
    ledger and local Git, sends nothing, never raises and changes no verdict, exit code or auto-merge answer."""
    try:
        return route_evidence(pr)
    except RouteUnknown as cause:
        return NOT_CHECKED % cause.args[0]
    except Exception:  # noqa: BLE001 - an unreadable input is reported, never a block
        return NOT_CHECKED % "missing object"


def route_evidence(pr):
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import review_carry
    import review_route
    _, common = review_route.git_dirs(Path.cwd())
    with review_route.private_folder() as folder:
        return tied_commits(pr, review_route, review_carry.Objects(Path(folder).resolve(), Path(common) / "objects"))


def route_git(objects, argv, codes=(0,)):
    """(exit code, text) of one Git call over review carry's isolated repository, reading at most ROUTE_OUTPUT bytes
    incrementally; review carry's own calls are unchanged. Raises RouteUnknown."""
    import select
    import time
    try:
        process = subprocess.Popen(["git", f"--git-dir={objects.folder}", "-c", "core.commitGraph=false", *argv],
                                   cwd=objects.folder, env=objects.env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        raise RouteUnknown("missing object") from None
    chunks, size = [], 0
    try:
        until = time.monotonic() + objects.left()
        while True:
            left = until - time.monotonic()
            if left <= 0 or not select.select([process.stdout], [], [], left)[0]:
                raise RouteUnknown("missing object")
            chunk = os.read(process.stdout.fileno(), 65536)
            if not chunk:
                break
            size += len(chunk)
            if size > ROUTE_OUTPUT:
                raise RouteUnknown("git output too large")
            chunks.append(chunk)
        code = process.wait(timeout=max(0.1, until - time.monotonic()))
    except Exception as error:
        process.kill()
        process.wait()
        if isinstance(error, RouteUnknown):
            raise
        raise RouteUnknown("missing object") from None
    finally:
        process.stdout.close()
    if code not in codes:
        raise RouteUnknown("missing object")
    return code, b"".join(chunks).decode("utf-8", "replace")


def tied_commits(pr, review_route, objects):
    """`route_evidence` over review carry's isolated Git: the clone's objects, none of its configuration."""
    import hashlib
    base, head = pr["baseRefOid"], pr["headRefOid"]

    def git(*argv, codes=(0,)):
        return route_git(objects, argv, codes)

    merge_base = git("merge-base", base, head)[1].strip()
    raw = git("log", "-z", "--format=%H%x00%P%x00%ct%x00%B", "--max-count=%d" % (ROUTE_COMMITS + 1),
              f"{base}..{head}")[1]
    fields = raw.split("\0")
    if fields.pop() or len(fields) % 4:
        raise RouteUnknown("invalid commit listing")
    parents, times, agent = {}, {}, []
    for oid, listed, stamp, message in zip(*[iter(fields)] * 4):
        ancestors = listed.split()
        if (not SHA.fullmatch(oid) or oid in parents or not all(SHA.fullmatch(parent) for parent in ancestors)
                or not re.fullmatch(r"-?[0-9]+", stamp)):
            raise RouteUnknown("invalid commit listing")
        parents[oid], times[oid] = ancestors, int(stamp)
        if len(parents[oid]) >= 2:
            continue  # merge commits, base merges included, are not named
        try:
            block = review_route.trailer_block(message.replace("\r\n", "\n").rstrip())
            trailer = any(review_route.COAUTHOR.match(line) for line in block)
        except ValueError:
            trailer = True  # a co-author line in an ambiguous block still marks agent work
        if trailer:
            agent.append(oid)
    if len(parents) > ROUTE_COMMITS:
        return NOT_CHECKED % "more than 500 commits"
    if not agent:
        return None
    try:
        records = review_route.ledger_records()
    except Exception:  # noqa: BLE001
        return NOT_CHECKED % "unreadable ledger"
    project = ledger_project()
    if project is None:
        return NOT_CHECKED % "unknown project"  # never other projects' records
    def below(oid):
        """`oid` and its ancestors inside the range, with the commits just outside it that they reach."""
        seen, pending = set(), [oid]
        while pending:
            current = pending.pop()
            if current not in seen:
                seen.add(current)
                pending.extend(parents.get(current, ()))
        return seen

    outside = {}

    def in_range(oid):
        """The range commits `oid` reaches (itself included); RouteUnknown when its object is missing or the
        listing is cut."""
        if oid in parents:
            return below(oid) & parents.keys()
        if oid not in outside:
            listed = git("rev-list", "--max-count=%d" % (ROUTE_COMMITS + 1), oid, "--not", base)[1].split()
            if len(listed) > ROUTE_COMMITS:
                raise RouteUnknown("more than 500 commits")
            outside[oid] = set(listed) & parents.keys()
        return outside[oid]

    def epoch(value):
        try:
            return datetime.fromisoformat(value).timestamp()
        except (TypeError, ValueError):
            return None

    oldest = min(times.values())
    branch = pr.get("headRefName")
    branch = (hashlib.sha256(("refs/heads/" + branch).encode("utf-8")).hexdigest()[:12]
              if isinstance(branch, str) else None)
    dispatches, keeps = [], []
    # Pair against the whole bounded ledger so a repeated start or finish cannot turn into
    # valid evidence after filtering. Only candidates for this PR spend the Git work budget.
    for position, start in review_route.ledger_pairs(records).items():
        finish = records[position]
        end = finish.get("head")
        if (start.get("kind") != "implement" or start.get("project") != project
                or not isinstance(end, str) or not re.fullmatch(r"[0-9a-f]{40}", end)):
            continue
        head0 = start.get("head0")
        if not isinstance(head0, str) or not SHA.fullmatch(head0):
            head0 = None
        finished = epoch(finish.get("ts"))
        anchored = (head0 is not None and (end in parents or head0 in parents
                                           or (branch is not None and start.get("branch") == branch)))
        if not anchored and finished is not None and finished < oldest:
            continue
        dispatches.append((end, head0, start.get("ts")))
        if 2 * len(dispatches) > ROUTE_RECORDS:
            return NOT_CHECKED % "more than 2,000 ledger records"
    for keep in records:
        start = keep.get("head")
        if (keep.get("event") == "keep" and keep.get("project") == project
                and isinstance(start, str) and re.fullmatch(r"[0-9a-f]{40}", start)
                and (start in parents or start == merge_base or (branch is not None and keep.get("branch") == branch))):
            keeps.append(start)
            if 2 * len(dispatches) + len(keeps) > ROUTE_RECORDS:
                return NOT_CHECKED % "more than 2,000 ledger records"

    tied = set()
    for end, head0, started in dispatches:
        if head0 is not None:
            covered = in_range(end)
            if covered:
                tied |= covered - in_range(head0)
            continue
        began = epoch(started)
        tied |= {oid for oid in in_range(end) if began is not None and times[oid] >= began}
    reach = {oid: below(oid) - {oid} for oid in agent}
    frontier = set().union(*reach.values()) - parents.keys()
    ancestry = {}

    def under(keep_head, commit):
        """Whether `keep_head` is `commit` or one of its ancestors, for a commit outside the range."""
        if keep_head == commit:
            return True
        if (keep_head, commit) not in ancestry:
            ancestry[keep_head, commit] = git("merge-base", "--is-ancestor", keep_head, commit, codes=(0, 1))[0] == 0
        return ancestry[keep_head, commit]

    for start in keeps:
        if start in parents:
            tied |= {oid for oid in agent if start in reach[oid]}
        else:  # a proper ancestor through a commit just outside the range
            above = {commit for commit in frontier if under(start, commit)}
            tied |= {oid for oid in agent if reach[oid] & above}
    untied = [oid for oid in agent if oid not in tied]
    if not untied:
        return None
    return (f"note  route evidence: {len(untied)} agent commits have neither a dispatch nor a keep: "
            + " ".join(oid[:12] for oid in untied[:10]))


def ledger_project():
    """This repository's ledger project as `ledger.py` resolves it, or None (unknown or a broken setting)."""
    import os
    try:
        import project_store as store
        found, ident = store.identity(os.getcwd())
        if found != "found":
            return None
        state, values = store.settings_state(ident.checkout)
        if state == "broken":
            return None
        name = values.get("ledger", ident.main.name)
        return name if isinstance(name, str) and name else None
    except Exception:  # noqa: BLE001
        return None


# The block reasons of a `merge_gate` usage event, in `fnl_metrics.BLOCK_REASONS` order, and the line prefixes that
# map to them (docs/specs/dashboard-metrics.md, metric 3); any other BLOCK line is `unknown`.
GATE_REASONS = ("no-review", "rework-verdict", "independence", "fallback", "router-marker", "checks", "write-access",
                "merge-state", "unknown")
GATE_PREFIXES = (
    (re.compile(r"BLOCK [a-z]+ review: no counted verdict"), "no-review"),
    (re.compile(r"BLOCK [a-z]+ review: took the low-risk lane"), "no-review"),
    (re.compile(r"BLOCK [a-z]+ review: latest verdict is"), "rework-verdict"),
    (re.compile(r"BLOCK independent"), "independence"),
    (re.compile(r"BLOCK same-family review"), "fallback"),
    (re.compile(r"BLOCK router marker"), "router-marker"),
    (re.compile(r"BLOCK author lacks write access"), "write-access"),
    (re.compile(r"BLOCK checks"), "checks"),
    (re.compile(r"BLOCK merge state"), "merge-state"),
)


def gate_reasons(lines):
    """The distinct block reasons of the gate's output lines, in `GATE_REASONS` order; never raises."""
    try:
        found = set()
        for line in lines:
            if not isinstance(line, str) or not line.startswith("BLOCK"):
                continue
            found.add(next((reason for pattern, reason in GATE_PREFIXES if pattern.match(line)), "unknown"))
        return [reason for reason in GATE_REASONS if reason in found]
    except Exception:  # noqa: BLE001 - an unreadable output is an unknown block
        return ["unknown"]


def record_gate(repo, number, passed, reasons, kinds, mode, pr, can_write):
    """With metrics consent, from a checkout of `repo`, append one `merge_gate` usage event. Prints nothing, never
    raises and never changes the gate's output or exit code."""
    import os
    from pathlib import Path
    try:
        # No bytecode cache beside the scripts before consent is known (round-1 review of PR 423).
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import fnl_metrics
        if not fnl_metrics.enabled() or fnl_metrics.command_writes_off():
            return
        import auto_merge
        cwd = os.getcwd()
        if not auto_merge.merge_binding(repo, cwd):
            return
        try:
            rounds = metric_rework_rounds(pr, can_write)
        except (Unknown, TypeError, AttributeError):
            if kinds:
                raise
            # An UNKNOWN run can still be recorded when its round count is unavailable.
            rounds = 0
        fnl_metrics.record_command("merge_gate", cwd, pr=int(number), passed=passed, reasons=list(reasons),
                                   kinds=list(kinds), mode=mode, rounds=rounds)
    except Exception:  # noqa: BLE001 - a recording failure changes nothing
        pass


def auto_merge_setting(repo):
    """The effective auto-merge setting for `repo` from `auto_merge.py`; off on any error (never on)."""
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import auto_merge
        return auto_merge.effective(repo)
    except Exception:  # noqa: BLE001 - an unreadable setting is off
        return "off", "unknown"


def away_target(repo):
    owner, name = repo.split("/")
    return "/".join(("github.com", owner.casefold(), name.casefold().removesuffix(".git")))


def away_covered(repo):
    """Whether a live away lease covers this checkout and `repo`, so the away merge gate decides; an error is no lease."""
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import away_lease
        return away_lease.covered_lease(os.getcwd(), time.time(), away_target(repo)) is not None
    except (ImportError, OSError, ValueError, TypeError):
        return False


def away_receipt(repo, number, head):
    """Record MERGE OK for afk.py during a live away lease; False without one or on any error (never a pass)."""
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import away_lease
        return away_lease.record_merge_ok(away_target(repo), int(number), head, time.time())
    except (ImportError, OSError, ValueError, TypeError):
        return False


if __name__ == "__main__":
    sys.exit(main())
