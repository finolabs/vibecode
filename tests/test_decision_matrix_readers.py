"""Reader tests of docs/specs/decision-matrix.md part G2 for the ledger and the merge check (pull request 2).

Each reader moved onto the resolver is checked with no source (`none`), every other source state of part E7 and an
ineligible candidate; part E8's evidence family and model and part E9's opaque gateway key are checked at the ledger
and at the merge check. Synthetic installs, models and readings only; no environment value is read or printed.
"""
import argparse
import contextlib
import copy
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.data_root_fixture import account
from tests.decision_matrix_fixture import ROOT, host, load, machine, reach, rr
from tests.merge_check_fixture import WRITERS, comment, ev, marker, mc, pr

LEDGER_PATH = ROOT / "skills/delegate/scripts/ledger.py"
ledger = load(LEDGER_PATH, "ledger_readers_under_test")
import decision_matrix as dm  # noqa: E402  the copy ledger.py and merge_check.py import by name

TODAY = date(2026, 12, 8)
BARE = machine() + reach()
LEGACY = host(["claude: levels 1-5", "codex: levels 1-5"])
GATEWAY_ID = "vendor/large-1"


def C(install, model, effort):
    return {"install": install, "model": model, "effort": effort}


def matrix(**changes):
    data = {"schema": 1, "consent": "2026-12-07", "source": {"legacy_digest": None, "converted": None},
            "installs": {"claude": {"levels": [1, 5]}, "codex": {"levels": [1, 5]},
                         "antigravity": {"levels": [1, 5]}},
            "rows": {"implement.fix": {
                "1-4": [C("claude", "claude-sonnet-5-5", "medium"), C("codex", "gpt-6.2-sol", "medium")],
                "5": {"plan": True, "run": [C("claude", "claude-opus-5-5", "high")]}}}}
    data.update(changes)
    return data


def with_gateway(data=None):
    data = copy.deepcopy(data or matrix())
    data["installs"]["claudegw"] = {"levels": [1, 5], "gateway": [GATEWAY_ID, "claude-opus-5-5"]}
    data["rows"]["implement.fix"]["1-4"].insert(0, C("claudegw", GATEWAY_ID, "medium"))
    return data


# Each E7 state: (host text, file or None). The file of `invalid` carries an unknown key.
STATES = {
    "none": (BARE, None),
    "legacy": (LEGACY, None),
    "legacy-newer": (LEGACY, dict(matrix(), source={"legacy_digest": "0" * 64, "converted": "2026-12-07"})),
    "invalid": (LEGACY, dict(matrix(), bogus=1)),
    "unsupported": (LEGACY, dict(matrix(), schema=2)),
    "matrix": (BARE, matrix()),
}


@contextlib.contextmanager
def source(text, data):
    """The resolver reads `text` as the host config and `data` as `decision-matrix.json`, on a fixed date."""
    raw = (None, None) if data is None else (json.dumps(data).encode(), None)
    real = dm.source_state
    with mock.patch.object(dm, "host_text", return_value=text), mock.patch.object(dm, "read_file", return_value=raw), \
            mock.patch.object(dm, "source_state", side_effect=lambda t, r, today=None, **k: real(t, r, TODAY, **k)):
        yield


def start_args(**changes):
    values = {"model": "gpt-6.2-sol", "kind": "implement", "shape": None, "level": 3, "effort": "medium",
              "coordinator": "claude"}
    values.update(changes)
    return argparse.Namespace(**values)


def resolver_fields(args, pick_kind, runner):
    """`ledger.resolver_fields` on the one snapshot its entry point (`pick_fields`) loads and passes down."""
    text = dm.host_text()
    return ledger.resolver_fields(args, pick_kind, runner, text, dm.load_source(text))


class StartRank(unittest.TestCase):
    """`ledger.py start` records the row key, shape, resolver rank, quota and requested family (part G2)."""

    def fields(self, state, runner="codex", pick_kind="implement", **changes):
        text, data = STATES[state]
        with source(text, data):
            return resolver_fields(start_args(**changes), pick_kind, runner)

    def test_each_source_state(self):
        expected = {"none": 0, "legacy": 2, "legacy-newer": 2, "invalid": 2, "unsupported": 2, "matrix": 2}
        for state, rank in expected.items():
            with self.subTest(state=state):
                fields, model = self.fields(state, shape="fix")
                self.assertEqual(fields, {"quota": "codex", "family": "codex", "shape": "fix",
                                          "row": "implement.fix", "row_rank": rank})
                self.assertEqual(model, "gpt-6.2-sol")
        with source(BARE, dict(matrix(), bogus=1)):  # invalid with no legacy section: no route, so no rank
            fields, _ = resolver_fields(start_args(shape="fix"), "implement", "codex")
        self.assertEqual(fields["row_rank"], 0)

    def test_one_changed_cell_moves_the_recorded_rank(self):
        data = matrix()
        data["rows"]["implement.fix"]["1-4"].reverse()
        with source(BARE, data):
            fields, _ = resolver_fields(start_args(shape="fix"), "implement", "codex")
        self.assertEqual(fields["row_rank"], 1)

    def test_an_ineligible_candidate_ranks_zero(self):
        data = matrix()
        data["rows"]["implement.fix"]["1-4"].insert(0, C("claude", "claude-fable-5-2", "medium"))  # below its floor
        with source(BARE, data):
            fields, _ = resolver_fields(start_args(model="claude-fable-5-2", shape="fix"), "implement",
                                               "claude")
        self.assertEqual(fields["row_rank"], 0)

    def test_rows_of_other_pick_kinds_and_base_merge(self):
        # The `navigator` pick kind was retired in 0.4.0 (advisor-goal-and-verify.md): `/advisor goal` records `advisor`.
        for pick_kind, kind, row in (("code-review", "review", "review.code"), ("advisor", "advise", "advisor"),
                                     ("advisor", "committee", "committee"), ("plan", "implement", "plan")):
            fields, _ = self.fields("legacy", pick_kind=pick_kind, kind=kind)
            self.assertEqual(fields["row"], row)
            self.assertNotIn("shape", fields)
        fields, _ = self.fields("legacy", pick_kind="implement")
        self.assertEqual((fields["row"], fields["shape"]), ("implement.feature", "feature"))
        fields, _ = self.fields("legacy", pick_kind="base-merge")
        self.assertNotIn("row", fields)
        with self.assertRaises(SystemExit):
            self.fields("legacy", pick_kind="code-review", kind="review", shape="fix")

    def test_requested_family_is_the_models_not_the_programs(self):
        fields, _ = self.fields("legacy", runner="antigravity", model="claude-opus-5-5")
        self.assertEqual((fields["quota"], fields["family"]), ("antigravity", "claude"))
        fields, _ = self.fields("legacy", runner="antigravity", model="app")
        self.assertEqual(fields["family"], "unknown")

    def test_a_gateway_id_is_stored_as_its_opaque_key(self):
        key = "gw-claudegw-" + hashlib.sha256(GATEWAY_ID.encode()).hexdigest()[:12]
        for model in (GATEWAY_ID, "claude-opus-5-5"):  # a catalog id served by a gateway is still opaque
            with self.subTest(model=model), source(BARE, with_gateway()):
                fields, stored = resolver_fields(start_args(model=model, shape="fix"), "implement",
                                                        "claudegw")
            self.assertEqual(stored, "gw-claudegw-" + hashlib.sha256(model.encode()).hexdigest()[:12])
            self.assertTrue(ledger.EVIDENCE_ID.fullmatch(stored))
            self.assertEqual((fields["family"], fields["gateway"]), ("unknown", True))
        self.assertTrue(key.startswith("gw-claudegw-"))
        with source(BARE, with_gateway()):
            fields, _ = resolver_fields(start_args(model=GATEWAY_ID, shape="fix"), "implement", "claudegw")
        self.assertEqual(fields["row_rank"], 1)
        with source(LEGACY, None), self.assertRaises(SystemExit):  # a slash is no model id off a gateway
            resolver_fields(start_args(model=GATEWAY_ID), "implement", "claude")


class FinishEvidence(unittest.TestCase):
    """Part E8: the evidence model and family fixed at finish."""

    def test_observed_and_unreported_models(self):
        cases = [
            ({"agent": "antigravity"}, "claude-opus-5-5", ("claude-opus-5-5", "claude")),  # AC12
            ({"agent": "antigravity"}, None, ("unknown", "unknown")),
            ({"agent": "antigravity", "model": "app"}, None, ("unknown", "unknown")),
            ({"agent": "codex", "model": "gpt-6.2-astra"}, None, ("unknown", "codex")),  # single-family program
            ({"agent": "claude-session", "model": "claude-opus-5-5"}, None, ("unknown", "claude")),
            ({"agent": "subagent", "model": "claude-opus-5-5"}, None, ("unknown", "unknown")),  # host-managed
            ({"agent": "zcode"}, None, ("unknown", "unknown")),
            ({"agent": "codex", "model": "gpt-6.2-astra"}, "gpt-6.2-sol", ("gpt-6.2-sol", "codex")),  # actual wins
            ({"agent": "claude", "install": "claudegw", "gateway": True}, None, ("unknown", "unknown")),
        ]
        for start, actual, (model, family) in cases:
            with self.subTest(start=start, actual=actual):
                found = ledger.finish_evidence(start, actual)
                self.assertEqual((found["evidence_model"], found["evidence_family"]), (model, family))
                self.assertEqual(found.get("actual_model"), actual)

    def test_a_gateway_actual_model_is_opaque_and_unknown(self):
        start = {"agent": "claude", "install": "claudegw", "gateway": True}
        for actual in (GATEWAY_ID, "claude-opus-5-5"):
            found = ledger.finish_evidence(start, actual)
            self.assertTrue(found["actual_model"].startswith("gw-claudegw-"))
            self.assertEqual(found["evidence_model"], found["actual_model"])
            self.assertEqual(found["evidence_family"], "unknown")
        with self.assertRaises(SystemExit):
            ledger.finish_evidence({"agent": "codex"}, GATEWAY_ID)


class LedgerCli(unittest.TestCase):
    """The new options and subcommand through the command line, against a temporary data root."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.home = account(self, Path(self.dir.name) / "home")
        self.path = self.home / ".finolabs/vibecode/ledger.jsonl"
        self.path.parent.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "FNL_WORKTREE_CLEAN": "manual"}

    def tearDown(self):
        self.dir.cleanup()

    def run_ledger(self, *args, check=True, cwd=None):
        result = subprocess.run([sys.executable, "-I", str(LEDGER_PATH), *args], capture_output=True, text=True,
                                env=self.env, cwd=cwd)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def write(self, *records):
        with self.path.open("a", encoding="utf-8") as stream:
            for record in records:
                stream.write(json.dumps(record) + "\n")
        self.path.chmod(0o600)

    def records(self):
        return [json.loads(line) for line in self.path.read_text().splitlines()]

    def start(self, ident, agent="codex", model="gpt-6.2-sol", kind="implement", **extra):
        return {"event": "start", "id": ident, "ts": "2026-12-08T01:00:00+00:00", "project": "demo", "task": "t",
                "kind": kind, "grade": "medium", "agent": agent, "model": model, "reason": "routing", **extra}

    def test_start_records_the_resolver_fields_and_old_records_still_read(self):
        self.write(self.start("d-old"), {"event": "finish", "id": "d-old", "ts": "2026-12-08T01:10:00+00:00",
                                         "outcome": "accepted", "rework_rounds": 0})
        dispatch = self.run_ledger("start", "--project", "demo", "--task", "t", "--kind", "implement", "--grade",
                                   "medium", "--agent", "codex", "--model", "m1", "--budget", "10", "--level", "2",
                                   "--shape", "fix").stdout.strip()
        record = self.records()[-1]
        self.assertEqual((record["id"], record["row"], record["shape"], record["quota"], record["family"]),
                         (dispatch, "implement.fix", "fix", "codex", "unknown"))
        self.assertIs(type(record["row_rank"]), int)
        self.run_ledger("finish", dispatch, "--outcome", "error", "--cause", "other")
        cards = json.loads(self.run_ledger("summary", "--scorecard", "--json").stdout)
        self.assertEqual(sorted((c["row"], c["family"]) for c in cards), [("-", "-"), ("implement.fix", "unknown")])
        self.assertIn("implement.fix", self.run_ledger("summary", "--scorecard").stdout)
        self.assertEqual(len(json.loads(self.run_ledger("summary", "--json").stdout)), 2)

    def test_finish_records_the_actual_model_and_never_a_gateway_id(self):
        self.write(self.start("d-gw", agent="claude", model="gw-claudegw-000000000000", kind="review",
                              install="claudegw", gateway=True),
                   self.start("d-agy", agent="antigravity", model="claude-opus-5-5", kind="review"))
        self.run_ledger("finish", "d-gw", "--outcome", "error", "--cause", "other", "--actual-model", GATEWAY_ID)
        self.run_ledger("finish", "d-agy", "--outcome", "error", "--cause", "other", "--actual-model", "claude-opus-5-5")
        gw, agy = self.records()[-2:]
        self.assertEqual(gw["evidence_family"], "unknown")
        self.assertTrue(gw["actual_model"].startswith("gw-claudegw-"))
        self.assertNotIn(GATEWAY_ID, self.path.read_text())
        self.assertEqual((agy["actual_model"], agy["evidence_model"], agy["evidence_family"]),
                         ("claude-opus-5-5", "claude-opus-5-5", "claude"))

    def git(self, repo, *args):
        env = {"HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x", "PATH": "/usr/bin:/bin"}
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env,
                              check=True).stdout.strip()

    def repo(self, commits, trailers=()):
        # The git metadata reader refuses a symlink in the path (macOS `/var` and `/tmp` are links): use the real path.
        # `trailers[n - 1]` is commit n's co-author (the first commit is the base and needs none).
        repo = Path(self.dir.name).resolve() / "repo"
        repo.mkdir()
        self.git(repo, "init", "-q")
        heads = []
        for n in range(commits):
            trailer = trailers[n - 1] if 0 < n <= len(trailers) else None
            message = f"c{n}" + (f"\n\nCo-Authored-By: {trailer} <noreply@example.com>" if trailer else "")
            self.git(repo, "commit", "-q", "--allow-empty", "-m", message)
            heads.append(self.git(repo, "rev-parse", "HEAD"))
        return repo, heads

    def finish(self, ident, head, **extra):
        return {"event": "finish", "id": ident, "ts": "2026-12-08T01:10:00+00:00", "outcome": "deferred",
                "rework_rounds": 0, "head": head, **extra}

    def test_authors_reads_bindings_only(self):
        repo, (base, one, two, three) = self.repo(4, ("Claude Opus 5.5", "Codex", "Claude Sonnet 5.5"))
        self.write({"event": "bind", "ts": "2026-12-08T01:00:00+00:00", "head": one, "agent": "claude-session",
                    "model": "claude-opus-5-5"},
                   self.start("d-cx", agent="codex", model="gpt-6.2-sol"),
                   self.finish("d-cx", two, agent="codex", evidence_family="codex", evidence_model="unknown"),
                   self.start("d-ag", agent="antigravity", model="claude-sonnet-5-5"),
                   self.finish("d-ag", three, agent="antigravity", actual_model="claude-sonnet-5-5",
                               evidence_family="claude", evidence_model="claude-sonnet-5-5"))
        # Security B1: an implementation finish counts its evidence model only; Codex observed none, so its author
        # model is not recorded, whatever the start requested.
        out = self.run_ledger("authors", f"{base}..{three}", "--checkout", str(repo)).stdout.strip()
        self.assertEqual(out, "claude=claude-opus-5-5,codex=unknown,antigravity=unknown")
        out = self.run_ledger("authors", f"{base}..{two}", "--checkout", str(repo)).stdout.strip()
        self.assertEqual(out, "claude=claude-opus-5-5,codex=unknown")
        out = self.run_ledger("authors", f"{one}..{two}", "--checkout", str(repo)).stdout.strip()
        self.assertEqual(out, "codex=unknown")

    def test_both_gates_read_the_e8_author_evidence(self):
        """Security B1: `author_evidence`, which `review_route.py` and `merge_check.py` read, counts each binding's
        quota and evidence families and its evidence model only."""
        import review_route
        _, (_, one, two, three) = self.repo(4)
        # The observed model must be one the Antigravity catalog lists (security B2 of PR 529); Haiku is not.
        self.write(self.start("d-ag", agent="antigravity", model="gemini-4-neon"),
                   self.finish("d-ag", one, agent="antigravity", actual_model="claude-sonnet-5-5",
                               evidence_family="claude", evidence_model="claude-sonnet-5-5"))
        records = review_route.ledger_records(self.path.read_text())
        bound, _ = review_route.bindings(records)
        self.assertEqual(bound[one], {("antigravity", None), ("claude", "claude-sonnet-5-5")})
        self.write(self.start("d-cl", agent="claude", model="claude-haiku-5-5"),
                   self.finish("d-cl", two, agent="claude", actual_model="claude-opus-5-5",
                               evidence_family="claude", evidence_model="claude-opus-5-5"),
                   self.start("d-cx", agent="codex", model="gpt-6.2-luna"),
                   self.finish("d-cx", three, agent="codex"))
        bound, _ = review_route.bindings(review_route.ledger_records(self.path.read_text()))
        self.assertEqual(bound[two], {("claude", "claude-opus-5-5")})  # the substituted model, not the requested
        # No observed model: an author model not recorded, which no other binding of the head completes.
        self.assertEqual(bound[three], {("codex", review_route.UNRECORDED)})

    def test_an_unknown_dispatch_keeps_its_head_incomplete(self):
        """Security B1 of round 2: a ranked binding of the same head never completes an implementation dispatch with
        unknown evidence, in `author_evidence` and in `ledger.py authors` alike."""
        import review_route
        repo, (base, one) = self.repo(2, ("Claude Haiku 5.5",))
        self.write({"event": "bind", "ts": "2026-12-08T01:00:00+00:00", "head": one, "agent": "claude-session",
                    "model": "claude-haiku-5-5"},
                   self.start("d-cl", agent="claude", model="claude-haiku-5-5"),
                   self.finish("d-cl", one, agent="claude"))
        families, ranks = review_route.author_evidence(repo, self.path.read_text(), base=base, head=one, carried=())
        self.assertEqual((families, ranks), (("claude",), {"claude": (1, False)}))
        self.assertFalse(dm.higher_model("claude", "claude-opus-5-5", ranks))
        out = self.run_ledger("authors", f"{base}..{one}", "--checkout", str(repo)).stdout.strip()
        self.assertEqual(out, "claude=unknown")

    def test_authors_unknown_evidence_family_and_refusals(self):
        repo, (base, one, two) = self.repo(3, ("Antigravity", "Claude Opus 5.5"))
        self.write(self.start("d-ag", agent="antigravity", model="claude-opus-5-5"),
                   self.finish("d-ag", one, agent="antigravity"),  # written before part E8: no observed model
                   self.start("d-sub", agent="subagent", model="claude-opus-5-5"),
                   self.finish("d-sub", two, agent="subagent"))
        out = self.run_ledger("authors", f"{base}..{two}", "--checkout", str(repo)).stdout.strip()
        self.assertEqual(out, "claude=unknown,antigravity=unknown")
        empty = self.run_ledger("authors", f"{two}..{two}", "--checkout", str(repo), check=False)
        self.assertEqual(empty.returncode, 1)
        self.assertIn("empty review range", empty.stderr)
        self.assertEqual(self.run_ledger("authors", base, "--checkout", str(repo), check=False).returncode, 1)
        self.write({"event": "bind", "ts": "not a time", "head": one, "agent": "codex"})
        doubtful = self.run_ledger("authors", f"{base}..{two}", "--checkout", str(repo), check=False)
        self.assertIn("unverified ledger author", doubtful.stderr)


class CatalogReaders(unittest.TestCase):
    """`display_model` and the quota pool read the catalog through the resolver, in every source state."""

    def test_display_model_and_pool_ignore_the_source(self):
        for state, (text, data) in STATES.items():
            with self.subTest(state=state), source(text, data):
                self.assertEqual(ledger.display_model("gpt-6.2-sol-high"), "gpt-6.2-sol")
                self.assertEqual(ledger.display_model("gw-claudegw-0123456789ab"), "other")
                self.assertEqual(ledger.primary_pool("antigravity", "claude-opus-5-5", {}), "claude-gpt/weekly")
                self.assertEqual(ledger.primary_pool("antigravity", "app", {}), "other/weekly")
                self.assertEqual(ledger.primary_pool("antigravity", "gemini-4-neon-high", {"gemini/5h": {}}),
                                 "gemini/5h")


class ReviewReaders(unittest.TestCase):
    def test_config_roles_counts_and_families_follow_the_resolver_source(self):
        legacy = host(["claude: levels 1-5; roles code-review"])
        data = matrix(installs={"codex": {"levels": [1, 5]}}, rows={
            "review.code": {"1-5": [C("codex", "gpt-6.2-sol", "medium")]}})
        for text, value, state, status, owner, count, families in (
                (BARE, None, "none", "absent", None, None, {"claude", "codex", "antigravity"}),
                (legacy, None, "legacy", "valid", "claude", 1, {"claude"}),
                (legacy, data, "legacy-newer", "valid", "claude", 1, {"claude"}),
                (legacy, dict(data, bogus=1), "invalid", "valid", "claude", 1, {"claude"}),
                (legacy, dict(data, schema=2), "unsupported", "valid", "claude", 1, {"claude"}),
                (BARE, data, "matrix", "valid", "codex", 1, {"codex"}),
                (BARE, dict(data, bogus=1), "invalid", "unset", None, None, {"claude", "codex", "antigravity"}),
                (BARE, dict(data, schema=2), "unsupported", "unset", None, None, {"claude", "codex", "antigravity"})):
            with self.subTest(state=state, status=status), source(text, value):
                snapshot = dm.load_source(text)
                self.assertEqual(snapshot.state, state)
                self.assertEqual(dm.config.matrix_state(text, snapshot), status)
                self.assertEqual(dm.config.read_roles(text, snapshot).get("code review"), owner)
                self.assertEqual(dm.config.matrix_agents(text, snapshot), count)
                self.assertEqual(dm.config.review_families(text, snapshot), families)
                if status == "unset":
                    with self.assertRaisesRegex(ValueError, "assignment matrix unset"):
                        rr.route("antigravity", text, [], kinds=("code",), level=3, source=snapshot)
                else:
                    row, = rr.route("antigravity", text, [], kinds=("code",), level=3, source=snapshot)
                    if owner:
                        self.assertEqual(row[0], owner)
                    else:
                        self.assertIn(row[0], ("claude", "codex"))

    def test_review_metadata_uses_the_filtered_row_and_model_pool(self):
        data = matrix()
        data["rows"]["review.docs"] = {"1-5": [C("claude", "claude-fable-5-2", "medium"),
                                               C("antigravity", "gemini-4-neon", "medium")]}
        with source(BARE, data):
            snapshot = dm.load_source(BARE)
            self.assertEqual(snapshot.state, "matrix")
            self.assertEqual(rr.review_states(BARE, [], "docs-review", 3, source=snapshot)["claude"], "out")
            self.assertNotEqual(rr.review_states(BARE, [], "docs-review", 4, source=snapshot)["claude"], "out")
            self.assertEqual(rr.review_pools(BARE, "antigravity", "docs", 3, source=snapshot), ["gemini"])
            self.assertEqual(rr.effective_kind(BARE, [], "docs", ["codex"], 3, source=snapshot), "docs")
            self.assertEqual(rr.effective_kind(BARE, [], "docs", ["antigravity"], 3, source=snapshot), "code")


def review_records(head, *dispatches):
    """Ledger records of accepted, posted review dispatches at `head`: (id, start fields, finish fields, comment)."""
    records = []
    for ident, start, finish, cid in dispatches:
        records.append({"event": "start", "id": ident, "ts": "2026-12-08T01:00:00+00:00", "project": "p",
                        "task": "t", "kind": "review", "grade": "medium", "reason": "routing", **start})
        records.append({"event": "finish", "id": ident, "ts": "2026-12-08T01:10:00+00:00", "outcome": "accepted",
                        "rework_rounds": 0, "reviewed_head": head, "review_posted": True, "review_comments": [cid],
                        **finish})
    return records


class MergeEvidence(unittest.TestCase):
    """Part E8 at the merge check: AC5 and AC12."""

    HEAD = "a" * 40

    def families(self, authors, *dispatches):
        import review_route
        records = review_records(self.HEAD, *dispatches)
        text = "\n".join(json.dumps(r) for r in records) + "\n"
        reviews = review_route.posted_reviews(self.HEAD, text)
        return {"authors": authors, "posted": {f for _, f in reviews if f != "unknown"}, "reviews": reviews}

    def evaluate(self, families, second):
        data = pr(comments=[comment(marker("code", "APPROVE") + "\n" + second, cid=1),
                            comment(marker("security", "APPROVE") + "\nReviewer: codex", cid=2)])
        data["headRefOid"] = self.HEAD
        return mc.evaluate(data, lambda who: who in WRITERS, adopted=False, independent=True, families=families)

    def line(self, families, second):
        ok, lines = self.evaluate(families, second)
        return next(line for line in lines if "independent code review" in line)

    def codex(self):
        return ("d-cx", {"agent": "codex", "model": "gpt-6.2-sol"},
                {"evidence_family": "codex", "evidence_model": "gpt-6.2-sol"}, 2)

    def test_a_claude_model_through_antigravity_counts_as_claude_when_reported(self):
        families = self.families(("antigravity",), ("d-ag", {"agent": "antigravity", "model": "claude-opus-5-5"},
                                                    {"actual_model": "claude-opus-5-5", "evidence_family": "claude",
                                                     "evidence_model": "claude-opus-5-5"}, 1), self.codex())
        self.assertEqual(self.line(families, "Reviewer: claude model=claude-opus-5-5"),
                         "ok    independent code review: different family (claude)")
        self.assertTrue(self.line(families, "Reviewer: antigravity").startswith("BLOCK"))

    def test_an_unreported_model_on_a_multi_family_transport_earns_nothing(self):
        for start, finish in (({"agent": "antigravity", "model": "claude-opus-5-5"}, {}),  # before part E8
                              ({"agent": "antigravity", "model": "app"},
                               {"evidence_family": "unknown", "evidence_model": "unknown"}),
                              ({"agent": "subagent", "model": "claude-opus-5-5"}, {})):
            families = self.families(("codex",), ("d-x", start, finish, 1), self.codex())
            for second in ("Reviewer: claude", "Reviewer: antigravity", "Reviewer: claude model=claude-opus-5-5"):
                with self.subTest(start=start, second=second):
                    self.assertTrue(self.line(families, second).startswith("BLOCK"))

    def test_a_single_family_run_counts_by_family_only(self):
        start = {"agent": "claude", "model": "claude-fable-5-2"}
        for finish in ({}, {"evidence_family": "claude", "evidence_model": "unknown"}):
            families = self.families(("codex",), ("d-cl", start, finish, 1), self.codex())
            self.assertEqual(self.line(families, "Reviewer: claude"),
                             "ok    independent code review: different family (claude)")
            self.assertEqual(self.line(families, "Reviewer: claude model=claude-fable-5-2"),
                             "BLOCK independent code review: the claude dispatch that recorded it reported no model")
            # Never a higher model of the author's own family without an observed model.
            same = dict(families, authors=("claude",), ranks={"claude": (3, True)})
            self.assertTrue(self.line(same, "Reviewer: claude model=claude-fable-5-2").startswith("BLOCK"))

    def test_an_unreported_substitution_earns_no_credit_on_either_account(self):
        # One program version, one requested model, two accounts: neither run reports an actual model.
        for agent, family in (("codex", "codex"), ("antigravity", "unknown")):
            first = self.families(("claude",), ("d-1", {"agent": agent, "model": "gpt-6.2-astra"}, {}, 1),
                                  self.codex())
            second = self.families(("claude",), ("d-2", {"agent": agent, "model": "gpt-6.2-astra"}, {}, 1),
                                   self.codex())
            for families in (first, second):
                self.assertTrue(self.line(families, f"Reviewer: {agent} model=gpt-6.2-astra").startswith("BLOCK"))
                self.assertEqual({f for (_, f) in families["reviews"] if _ == 1}, {family})

    def test_an_actual_model_that_differs_from_the_request_counts(self):
        families = self.families(("codex",), ("d-cl", {"agent": "claude", "model": "claude-fable-5-2"},
                                              {"actual_model": "claude-opus-5-5", "evidence_family": "claude",
                                               "evidence_model": "claude-opus-5-5"}, 1), self.codex())
        self.assertTrue(self.line(families, "Reviewer: claude model=claude-opus-5-5").startswith("ok"))
        self.assertEqual(self.line(families, "Reviewer: claude model=claude-fable-5-2"),
                         "BLOCK independent code review: the claude dispatch that recorded it ran another model")

    def test_a_gateway_review_never_counts_and_its_id_never_shows(self):  # AC5
        key = "gw-claudegw-" + hashlib.sha256(b"claude-mythos-5-2").hexdigest()[:12]
        families = self.families(("claude",), ("d-gw", {"agent": "claude", "install": "claudegw", "gateway": True,
                                                        "model": key},
                                               {"actual_model": key, "evidence_family": "unknown",
                                                "evidence_model": key}, 1), self.codex())
        families["ranks"] = {"claude": (0, False)}
        for second in ("Reviewer: claude", f"Reviewer: claude model={key}", "Reviewer: claude model=claude-mythos-5-2"):
            ok, lines = self.evaluate(families, second)
            self.assertFalse(ok)
            self.assertFalse(any("claude-mythos" in line or key in line for line in lines), lines)
        self.assertIsNone(dm.model_rank("claude", key))

    def test_stored_evidence_that_disagrees_with_the_observation_earns_nothing(self):
        """Security B3: the evidence is derived from the observed model and the start, never taken as stored."""
        for start, finish in (({"agent": "codex", "model": "gpt-6.2-sol"},
                               {"actual_model": "gpt-6.2-sol", "evidence_family": "claude",
                                "evidence_model": "claude-fable-5-2"}),
                              ({"agent": "codex", "model": "gpt-6.2-sol"},
                               {"evidence_family": "claude", "evidence_model": "claude-fable-5-2"}),
                              ({"agent": "claude", "install": "claudegw", "gateway": True,
                                "model": "gw-claudegw-0123456789ab"},
                               {"actual_model": "gw-claudegw-0123456789ab", "evidence_family": "claude",
                                "evidence_model": "gw-claudegw-0123456789ab"}),
                              ({"agent": "claude", "model": "claude-opus-5-5"},
                               {"actual_model": "claude opus", "evidence_family": "claude",
                                "evidence_model": "claude opus"})):
            with self.subTest(finish=finish):
                families = self.families(("codex",), ("d-x", start, finish, 1), self.codex())
                self.assertEqual({f for (c, f) in families["reviews"] if c == 1}, {"unknown"})
                for second in ("Reviewer: claude", "Reviewer: claude model=claude-fable-5-2"):
                    self.assertTrue(self.line(families, second).startswith("BLOCK"))

    def test_an_explicitly_unverified_finish_backs_no_review(self):
        """Security B4: `--accept-unverified` accepts the run, never review credit."""
        import review_route
        start = {"agent": "claude", "model": "claude-opus-5-5"}
        finish = {"actual_model": "claude-opus-5-5", "evidence_family": "claude", "evidence_model": "claude-opus-5-5",
                  "accept_unverified": True}
        families = self.families(("codex",), ("d-cl", start, finish, 1), self.codex())
        self.assertNotIn("claude", families["posted"])
        self.assertTrue(self.line(families, "Reviewer: claude").startswith("BLOCK"))
        text = "\n".join(json.dumps(r) for r in review_records(self.HEAD, ("d-cl", start, finish, 1))) + "\n"
        self.assertEqual(review_route.posted_reviewers(self.HEAD, text), set())

    def test_an_inconsistent_start_identity_earns_nothing(self):
        """Security B2 of round 2: the single-family exception needs the start's agent, install and quota to agree."""
        for start in ({"agent": "antigravity", "install": "claudealt", "model": "claude-opus-5-5"},
                      {"agent": "claude", "install": "codexalt", "model": "gpt-6.2-sol"},
                      {"agent": "claude", "install": "claudealt", "quota": "antigravity", "model": "claude-opus-5-5"}):
            with self.subTest(start=start):
                families = self.families(("codex",), ("d-x", start, {}, 1), self.codex())
                self.assertEqual({f for (c, f) in families["reviews"] if c == 1}, {"unknown"})
                for second in ("Reviewer: claude", "Reviewer: codex", "Reviewer: antigravity"):
                    self.assertTrue(self.line(families, second).startswith("BLOCK"))

    def test_an_uncatalogued_observation_earns_no_family_or_rank(self):
        """Security B2 of round 2: an id that only fits a family's id grammar is no evidence."""
        import review_route
        start = {"agent": "claude", "model": "claude-opus-5-5"}
        for actual in ("claude-mythos-9-9", "claude-opus-7"):
            with self.subTest(actual=actual):
                self.assertIsNotNone(dm.model_rank("claude", actual))  # the grammar alone would rank it
                self.assertEqual(review_route.dispatch_evidence(start, {"actual_model": actual}), ("unknown", None))
                families = self.families(("claude",), ("d-x", start, {"actual_model": actual}, 1), self.codex())
                families["ranks"] = {"claude": (0, False)}
                for second in ("Reviewer: claude", f"Reviewer: claude model={actual}"):
                    self.assertTrue(self.line(families, second).startswith("BLOCK"))


class OutFamilies(unittest.TestCase):
    """`merge_check.out_families` reads `decision_matrix.py potential` (part E8), in every source state."""

    def lines(self, current, codex=2, alt=None):
        def reading(label, left):
            return (f"Quota codex/{label}: measured {(current - timedelta(minutes=5)).isoformat()}; "
                    f"session 5h: {left}% remaining, resets {(current + timedelta(hours=2)).isoformat()}; "
                    f"week weekly: {left}% remaining, resets {(current + timedelta(days=1)).isoformat()}")
        return [reading("default", codex)] + ([reading("alt", alt)] if alt is not None else [])

    def out(self, text, data, lines, configured, current):
        with source(text, data):
            return mc.out_families(ev(lines, current, configured), text=text)

    def test_each_source_state(self):
        current = datetime.now(timezone.utc)
        spent = self.lines(current)
        for state, (text, data) in STATES.items():
            with self.subTest(state=state):
                self.assertEqual(self.out(text, data, spent, {"codex": {"default"}}, current), {"codex"})
        # An invalid file with no legacy section is no route: nothing is shown out.
        self.assertEqual(self.out(BARE, dict(matrix(), bogus=1), spent, {"codex": {"default"}}, current), set())

    def test_recent_block_excludes_a_review_install_without_proving_quota(self):
        current = datetime.now(timezone.utc)
        data = matrix()
        data["rows"]["review.code"] = {"1-5": [C("codex", "gpt-6.2-sol", "medium")]}
        lines = ['Recorded block codex login']
        configured = {"codex": {"default"}}
        with source(BARE, data):
            active = dm.load_source(BARE)
            self.assertNotEqual(dm.review_states(BARE, [], 'code-review', 3, source=active)['codex'], 'out')
            self.assertEqual(dm.review_states(BARE, lines, 'code-review', 3, source=active)['codex'], 'out')
            self.assertNotIn('codex', mc.out_families(ev(lines, current, configured), text=BARE, source=active))

    def test_every_potential_install_must_be_out(self):
        current = datetime.now(timezone.utc)
        data = matrix()
        data["installs"]["codexalt"] = {"levels": [1, 5]}
        data["rows"]["review.code"] = {"1-5": [C("codexalt", "gpt-6.2-sol", "medium"), C("claude", "claude-opus-5-5",
                                                                                         "medium")]}
        configured = {"codex": {"default", "alt"}}
        self.assertEqual(self.out(BARE, data, self.lines(current, alt=2), configured, current), {"codex"})
        self.assertEqual(self.out(BARE, data, self.lines(current, alt=60), configured, current), set())
        # An ineligible candidate (a model the catalog marks unavailable) is dropped and adds no install.
        data["rows"]["review.code"]["1-5"].append(C("codexalt", "gpt-6-sol", "medium"))
        self.assertEqual(self.out(BARE, data, self.lines(current, alt=2), configured, current), {"codex"})


if __name__ == "__main__":
    unittest.main()
