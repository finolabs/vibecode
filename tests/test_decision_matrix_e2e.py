"""The end-to-end test of docs/specs/decision-matrix.md part G5 for the consumers moved onto the resolver.

A temporary data root holds `host.md` (three standard installs and one extra Codex install, synthetic names), a quota
cache and a `decision-matrix.json` the test places itself. Changing one cell (the first candidate of `review.code` at
level 3, and separately of `implement.fix` at level 4) is reflected, with no other edit, by `route_pick.py pick`,
`review_route.py`'s row and the doctor grid (`decision_matrix.py show`). Synthetic data only: no real install name,
no network, no environment read or printed.
"""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.data_root_fixture import account
from tests.decision_matrix_fixture import ROOT, machine, reach, rr, section, stamp

dm = rr.dm  # the resolver the consumers import
qp = rr.quota_probe
PICK = ROOT / "skills/delegate/scripts/route_pick.py"


def C(install, model, effort):
    return {"install": install, "model": model, "effort": effort}


EXTRA = C("codexalt", "gpt-6.2-sol", "medium")  # the extra Codex install, out of quota in the cache
REVIEW_3 = [C("antigravity", "gemini-4-carbon", "medium"), C("codex", "gpt-6.2-sol", "medium"), EXTRA]
FIX_4 = [C("claude", "claude-opus-5-5", "high"), C("codex", "gpt-6.2-astra", "medium")]


def matrix(text, review_3=REVIEW_3, fix_4=FIX_4):
    """A confirmed file for this host: converted from its section (state `matrix`), with the two cells under test."""
    review_other = [C("codex", "gpt-6.2-sol", "medium"), C("antigravity", "gemini-4-carbon", "medium")]
    return {"schema": 1, "consent": "2026-12-07",
            "source": {"legacy_digest": dm.legacy_digest(text), "converted": "2026-12-08"},
            "installs": {name: {"levels": [1, 5]} for name in ("claude", "codex", "codexalt", "antigravity")},
            "rows": {"review.code": {"1-2": review_other, "3": review_3, "4-5": review_other},
                     "implement.fix": {"1-3": [C("claude", "claude-sonnet-5-5", "medium"), C("codex", "gpt-6.2-sol", "medium")],
                                       "4": fix_4,
                                       "5": {"plan": True, "run": FIX_4}}}}


class OneCellEveryConsumer(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = account(self, Path(folder.name) / "home")
        self.root = self.home / ".finolabs/vibecode"
        (self.root / "state/quota").mkdir(parents=True)
        for path in (self.home / ".finolabs", self.root, self.root / "state", self.root / "state/quota"):
            path.chmod(0o700)
        # Three standard installs and one extra Codex install (`codexalt`), recorded in the legacy section the file
        # was converted from, so the digest matches and the source is the file.
        self.text = machine() + reach() + section(["claude: levels 1-5", "codex: levels 1-5", "codexalt: levels 1-5",
                                                   "antigravity: levels 1-5"])
        self.write("host.md", self.text.encode())
        self.quota()
        self.place()

    def write(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        path.chmod(0o600)

    def quota(self):
        """A fresh cache: the default Codex login has quota, the extra install is out."""
        now = datetime.now(timezone.utc)
        def entry(fraction):
            return {"measured": stamp(now - timedelta(minutes=5)), "source": qp.SOURCES["codex"],
                    "groups": [{"name": "codex", "window": "5h", "remaining_fraction": fraction,
                                "reset_time": stamp(now + timedelta(hours=2))}]}
        self.write("state/quota/quota.json", json.dumps({"codex": {"default": entry(0.8), "alt": entry(0.0)}}).encode())

    def place(self, **cells):
        self.write("decision-matrix.json", json.dumps(matrix(self.text, **cells)).encode())

    def consumers(self, kind, level, author="claude", review=("code",)):
        """What each consumer answers now, read from the data root alone."""
        done = subprocess.run([sys.executable, "-I", str(PICK), "pick", "--kind", kind, "--level", str(level),
                               "--author", author], capture_output=True, text=True, env={"HOME": str(self.home)},
                              timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        text = dm.host_text()
        source = dm.load_source(text)
        self.assertEqual(source.state, "matrix")
        rows = rr.route(author, text, qp.status_lines(), kinds=review, level=level, source=source)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(dm.main(["show"]), 0)
        grid = [line for line in out.getvalue().splitlines() if line.startswith(f"| {self.row(kind)} | {level} |")]
        # Later tasks add here: the advisor pick (an `advisor` cell change) and `ledger.py start`'s recorded rank.
        return {"pick": done.stdout.splitlines(), "review_route": rows, "grid": grid}

    @staticmethod
    def row(kind):
        return "review.code" if kind == "review.code" else "implement.fix"

    def test_review_code_level_3(self):
        before = self.consumers("review.code", 3)
        self.assertTrue(before["pick"][0].startswith("antigravity gemini-4-carbon-medium effort=medium "), before)
        self.assertEqual(before["review_route"], [("antigravity", "desktop", "assigned")])
        self.assertEqual(before["grid"], ["| review.code | 3 | antigravity gemini-4-carbon-medium medium > "
                                          "codex gpt-6.2-sol medium > codexalt gpt-6.2-sol medium |"])
        self.assertIn("drop codexalt: out of quota", before["pick"])  # the quota cache is read
        self.place(review_3=[C("codex", "gpt-6.2-sol", "medium"), C("antigravity", "gemini-4-carbon", "medium"), EXTRA])
        after = self.consumers("review.code", 3)
        self.assertTrue(after["pick"][0].startswith("codex gpt-6.2-sol effort=medium "), after)
        self.assertEqual(after["review_route"], [("codex", "headless", "assigned")])
        self.assertEqual(after["grid"], ["| review.code | 3 | codex gpt-6.2-sol medium > "
                                         "antigravity gemini-4-carbon-medium medium > codexalt gpt-6.2-sol medium |"])
        # Level 2 is another cell: unchanged.
        self.assertEqual(self.consumers("review.code", 2)["review_route"], [("codex", "headless", "assigned")])

    def test_implement_fix_level_4(self):
        before = self.consumers("implement.fix", 4, author="antigravity")
        self.assertTrue(before["pick"][0].startswith("claude claude-opus-5-5 effort=high "), before)
        self.assertEqual(before["grid"], ["| implement.fix | 4 | claude claude-opus-5-5 high > codex gpt-6.2-astra medium |"])
        self.place(fix_4=[C("codex", "gpt-6.2-astra", "medium"), C("claude", "claude-opus-5-5", "high")])
        after = self.consumers("implement.fix", 4, author="antigravity")
        self.assertTrue(after["pick"][0].startswith("codex gpt-6.2-astra effort=medium "), after)
        self.assertEqual(after["grid"], ["| implement.fix | 4 | codex gpt-6.2-astra medium > claude claude-opus-5-5 high |"])
        # Review routing does not read implementation rows: its row is the same before and after.
        self.assertEqual(after["review_route"], before["review_route"])


if __name__ == "__main__":
    unittest.main()
