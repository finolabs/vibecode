"""Codex quota from session files (docs/specs/quota-sources.md): made-up session files in a temporary home only."""
import io
import json
import os
from pathlib import Path
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

from tests import test_quota_probe as tq

qp, dr = tq.qp, tq.dr
SECRET = "made-up-session-content"


class SessionFixture(unittest.TestCase):
    fake = tq.QuotaTest.fake
    configure = tq.QuotaTest.configure
    ready = tq.QuotaTest.ready
    homes = tq.QuotaTest.homes
    codex_server = tq.QuotaTest.codex_server

    def setUp(self):
        tq.QuotaTest.setUp(self)
        os.environ.pop("FNL_QUOTA_FEED", None)
        self.now = qp.now().replace(microsecond=0)
        self.codex = self.home / ".codex"
        entry = self.codex_server()
        entry["configs"] = {"default": str(self.codex)}
        self.entry = entry
        self.configure({"codex": entry})
        self.ready()
        # Every file the code opens by an absolute path under a Codex folder is inside the temporary home.
        real_open = os.open
        def guarded(path, *args, **kwargs):
            if ".codex" in Path(os.fsdecode(path)).parts and Path(os.fsdecode(path)).is_absolute():
                self.assertIn(self.base, Path(os.fsdecode(path)).parents)
            return real_open(path, *args, **kwargs)
        self.enterContext(mock.patch.object(os, "open", guarded))

    def bucket(self, used=10.0, minutes=10080, seconds=86400):
        return {"used_percent": used, "window_minutes": minutes, "resets_at": int(self.now.timestamp()) + seconds}

    def line(self, age=60, primary=None, secondary=None, **limits):
        limits = {"limit_id": "codex", "primary": primary or self.bucket(), "secondary": secondary,
                  "plan_type": SECRET, "credits": None, **limits}
        return json.dumps({"timestamp": qp.stamp(self.now - qp.timedelta(seconds=age)), "type": "event_msg",
                           "payload": {"type": "token_count", "info": {"note": SECRET}, "rate_limits": limits}})

    def session(self, *lines, name="rollout-a.jsonl", home=None, day=None, end="\n"):
        folder = (home or self.codex) / "sessions" / f"{day or self.now:%Y/%m/%d}"
        for part in reversed([folder, *list(folder.parents)[:3]]):
            part.mkdir(mode=0o700, exist_ok=True)
        path = folder / name
        path.write_text("\n".join([json.dumps({"type": "response_item", "payload": SECRET}), *lines]) + end)
        path.chmod(0o600)
        return path

    def read(self, minutes=15):
        """(lines, how many times the program was started)."""
        with mock.patch.object(qp, "command", side_effect=qp.command) as command:
            return qp.read_family("codex", minutes), command.call_count

    def saved(self, label="default"):
        with qp.state_folder(read_only=True) as folder:
            return qp.read_json(folder, "quota.json")["codex"][label]

    def probe_reading(self, age=1200, seconds=86400, used=10.0, error="", retry=-60):
        groups = [qp.group("codex", "weekly", qp.remaining(used),
                           qp.stamp(self.now + qp.timedelta(seconds=seconds)))]
        measured = qp.stamp(self.now - qp.timedelta(seconds=age))
        reading = {"measured": measured, "source": qp.SOURCES["codex"], "groups": groups}
        with qp.state_folder(create=True) as folder:
            qp.write_json(folder, "quota.json", {"codex": {"default": reading}})
            qp.write_json(folder, "backoff.json", {"codex": {"default": {
                "retry_after": qp.stamp(self.now + qp.timedelta(seconds=retry)), "error": error}}})
        return reading

    def cli(self, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["quota_probe.py", *args]), redirect_stdout(out), \
                mock.patch.object(qp, "command", side_effect=AssertionError("started a program")):
            qp.main()
        return out.getvalue()


class SessionReadingTest(SessionFixture):
    def test_a_fresh_line_starts_no_process_and_gives_the_parsers_groups(self):
        primary, secondary = self.bucket(41.5, 300, 7200), self.bucket(12.0)
        self.session(self.line(300, self.bucket(1.0)), self.line(60, primary, secondary))
        lines, started = self.read()
        self.assertEqual(started, 0)
        self.assertRegex(lines[0], r"^Quota codex/default: read; age 6\ds$")
        names = {"used_percent": "usedPercent", "window_minutes": "windowDurationMins", "resets_at": "resetsAt"}
        reply = {"id": 2, "result": {"rateLimits": {
            key: {names[k]: v for k, v in bucket.items()} for key, bucket in
            (("primary", primary), ("secondary", secondary))}}}
        saved = self.saved()
        self.assertEqual(saved, {"measured": qp.stamp(self.now - qp.timedelta(seconds=60)), "source": "session",
                                 "groups": qp.parse("codex", json.dumps(reply), self.now)})
        self.assertIn(": fresh;", self.read()[0][0])

    def test_nothing_else_of_a_line_is_stored_or_printed(self):
        self.probe_reading()
        self.session(self.line())
        printed = "\n".join(self.read()[0]) + self.cli("status")
        self.assertNotIn(SECRET, printed)
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(SECRET, path.read_text())
        saved = self.saved()
        self.assertEqual(set(saved), {"measured", "source", "groups", "probe"})
        self.assertEqual(set(saved["probe"]), {"measured", "source", "groups"})

    def test_each_home_uses_its_own_session_files(self):
        homes = self.homes(1)
        self.entry["configs"].update(homes)
        self.configure({"codex": self.entry})
        self.session(self.line(primary=self.bucket(20.0)))
        self.session(self.line(primary=self.bucket(70.0)), home=Path(homes["alt0"]))
        self.assertEqual(self.read()[1], 0)
        self.assertEqual([self.saved(label)["groups"][0]["remaining_fraction"] for label in ("default", "alt0")], [.8, .3])

    def test_the_newest_line_of_the_newest_files_counts(self):
        yesterday = self.now - qp.timedelta(days=1)
        self.session(self.line(30, self.bucket(33.0)), name="rollout-b.jsonl", day=yesterday)
        self.session(self.line(90, self.bucket(11.0)))
        self.assertEqual(self.read()[1], 0)
        self.assertEqual(self.saved()["groups"][0]["remaining_fraction"], .67)

    def test_files_out_of_reach_are_not_read(self):
        old = self.session(self.line())
        os.utime(old, (self.now.timestamp() - 5 * 3600 - 60,) * 2)
        self.session(self.line(), name="rollout-b.jsonl", day=self.now - qp.timedelta(days=4))
        self.session(self.line(), name="notes.jsonl")
        self.assertEqual(self.read()[1], 1)

    def test_only_the_three_newest_files_are_opened(self):
        for index in range(4):
            path = self.session(self.line(30 + index), name=f"rollout-{index}.jsonl")
            os.utime(path, (self.now.timestamp() - index,) * 2)
        opened, real = [], os.open
        def spy(path, *args, **kwargs):
            opened.append(str(path))
            return real(path, *args, **kwargs)
        with mock.patch.object(os, "open", spy):
            self.assertEqual(self.read()[1], 0)
        self.assertEqual([name for name in opened if name.startswith("rollout-")],
                         ["rollout-0.jsonl", "rollout-1.jsonl", "rollout-2.jsonl"])

    def test_lines_without_limits_and_a_line_being_written_are_passed_over(self):
        empty = json.dumps({"timestamp": qp.stamp(self.now), "type": "event_msg",
                            "payload": {"type": "token_count", "info": None, "rate_limits": None}})
        quoted = json.dumps({"type": "response_item", "payload": {"text": self.line(1, self.bucket(99.0))}})
        self.session(self.line(), quoted, empty, self.line(5)[:80], end="")
        self.assertEqual(self.read()[1], 0)
        self.assertEqual(self.saved()["groups"][0]["remaining_fraction"], .9)

    def refused(self):
        lines, started = self.read()
        self.assertEqual(started, 1, lines)
        self.assertIn(": read;", lines[0])
        self.assertEqual(self.saved()["source"], qp.SOURCES["codex"])

    def test_a_symlink_gives_no_reading(self):
        path = self.session(self.line())
        path.rename(self.base / "elsewhere.jsonl")
        path.symlink_to(self.base / "elsewhere.jsonl")
        self.refused()

    def test_a_symlinked_folder_gives_no_reading(self):
        self.session(self.line())
        (self.codex / "sessions").rename(self.codex / "moved")
        (self.codex / "sessions").symlink_to(self.codex / "moved")
        self.refused()

    def test_a_second_link_gives_no_reading(self):
        os.link(self.session(self.line()), self.base / "second.jsonl")
        self.refused()

    def test_one_unsafe_file_beside_a_good_one_gives_no_reading(self):
        self.session(self.line())
        os.link(self.session(self.line(), name="rollout-b.jsonl"), self.base / "second.jsonl")
        self.refused()

    def test_a_foreign_owner_gives_no_reading(self):
        path = self.session(self.line())
        for target in (path, path.parent):
            with self.subTest(target=target.name):
                (self.root / "state/quota/quota.json").unlink(missing_ok=True)
                self.ready()
                inode, real = target.stat().st_ino, os.fstat
                def fstat(fd):
                    info = real(fd)
                    if info.st_ino == inode:
                        fields = list(info)
                        fields[4] += 1
                        return os.stat_result(fields)
                    return info
                with mock.patch.object(os, "fstat", side_effect=fstat):
                    self.refused()

    def test_a_folder_others_can_write_gives_no_reading(self):
        path = self.session(self.line())
        for folder in (path.parent, self.codex / "sessions"):
            for mode in (0o720, 0o702):
                with self.subTest(folder=folder.name, mode=oct(mode)):
                    (self.root / "state/quota/quota.json").unlink(missing_ok=True)
                    self.ready()
                    folder.chmod(mode)
                    self.refused()
                    folder.chmod(0o700)

    def test_a_malformed_line_gives_no_reading(self):
        good = json.loads(self.line())
        def changed(**limits):
            value = json.loads(json.dumps(good))
            value["payload"]["rate_limits"].update(limits)
            return json.dumps(value)
        cases = {
            "cut": self.line()[:-10],
            "used": changed(primary={**self.bucket(), "used_percent": "10"}),
            "range": changed(primary={**self.bucket(), "used_percent": 101}),
            "window": changed(primary={**self.bucket(), "window_minutes": 0}),
            "reset": changed(primary={**self.bucket(), "resets_at": None}),
            "far reset": changed(primary=self.bucket(seconds=30 * 86400)),
            "no primary": changed(primary=None),
            "limits": json.dumps({**good, "payload": {"type": "token_count", "rate_limits": []}}),
            "another limit": changed(limit_id="other"),
            "no time": json.dumps({k: v for k, v in good.items() if k != "timestamp"}),
            "local time": json.dumps({**good, "timestamp": "2026-12-26T10:00:00"}),
        }
        for name, line in cases.items():
            with self.subTest(name):
                (self.root / "state/quota/quota.json").unlink(missing_ok=True)
                self.ready()
                self.session(self.line(90), line)
                self.refused()

    def test_a_future_time_gives_no_reading(self):
        self.session(self.line(-600))
        self.refused()

    def test_an_oversized_line_gives_no_reading(self):
        for size in (70_000, 300_000):
            with self.subTest(size=size):
                (self.root / "state/quota/quota.json").unlink(missing_ok=True)
                self.ready()
                self.session(self.line(padding="x" * size))
                self.refused()

    def test_an_old_line_runs_the_program(self):
        self.session(self.line(16 * 60))
        self.refused()

    def test_a_passed_reset_runs_the_program(self):
        self.session(self.line(primary=self.bucket(seconds=-5)))
        self.refused()


class ProbeAgreementTest(SessionFixture):
    def test_a_reset_that_differs_by_more_than_ten_minutes_runs_the_program(self):
        for shift, started in ((599, 0), (-599, 0), (601, 1), (-601, 1)):
            with self.subTest(shift=shift):
                self.probe_reading()
                self.session(self.line(primary=self.bucket(seconds=86400 + shift)))
                self.assertEqual(self.read()[1], started)

    def test_a_live_group_the_line_lacks_runs_the_program(self):
        self.probe_reading()
        self.session(self.line(primary=self.bucket(minutes=300, seconds=3600)))
        self.assertEqual(self.read()[1], 1)

    def test_a_passed_reset_of_the_last_probe_reading_is_not_compared(self):
        self.probe_reading(seconds=-60)
        self.session(self.line())
        self.assertEqual(self.read()[1], 0)

    def test_the_last_probe_reading_stays_the_reference(self):
        probe = self.probe_reading()
        self.session(self.line())
        self.assertEqual(self.read()[1], 0)
        self.assertEqual(self.saved()["probe"], probe)
        self.session(self.line(-1200 + 5, self.bucket(seconds=86400 + 900)))
        with mock.patch.object(qp, "now", return_value=self.now + qp.timedelta(seconds=1200)):
            self.assertEqual(self.read()[1], 1)
        self.assertEqual(set(self.saved()), {"measured", "source", "groups"})

    def test_a_newer_probe_reading_wins(self):
        self.probe_reading(age=1200)
        self.session(self.line(1500))
        self.assertEqual(self.read(30)[1], 0)
        self.assertEqual(self.saved()["source"], qp.SOURCES["codex"])
        self.assertEqual(self.read(15)[1], 1)

    def test_a_session_reading_serves_during_the_programs_backoff(self):
        self.probe_reading(error="timeout", retry=1200)
        self.assertIn(": backoff;", self.read()[0][0])
        self.session(self.line())
        lines, started = self.read()
        self.assertEqual((lines[0].split(";")[0], started), ("Quota codex/default: read", 0))
        self.assertIn(": fresh;", self.read()[0][0])

    def test_the_first_session_reading_leaves_no_wait_for_the_program(self):
        for name in ("backoff.json", "quota.json"):
            (self.root / "state/quota" / name).unlink(missing_ok=True)
        path = self.session(self.line())
        self.assertEqual(self.read()[1], 0)
        path.unlink()
        with mock.patch.object(qp, "now", return_value=self.now + qp.timedelta(minutes=16)):
            self.assertEqual(self.read()[1], 1)


class OpenDispatchTest(SessionFixture):
    """A delegated run can write its install's session folder, so an open dispatch stops that source."""

    def ledger(self, *records):
        path = self.root / "ledger.jsonl"
        path.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in records))
        path.chmod(0o600)

    def start(self, ident="d1", age=60, **fields):
        return {"event": "start", "id": ident, "ts": (self.now - qp.timedelta(seconds=age)).isoformat(),
                "agent": "codex", "budget_min": 30, **fields}

    def test_an_open_dispatch_stops_only_its_own_installs_session_reading(self):
        homes = self.homes(1)
        self.entry["configs"].update(homes)
        self.configure({"codex": self.entry})
        self.session(self.line(primary=self.bucket(20.0)))
        self.session(self.line(primary=self.bucket(70.0)), home=Path(homes["alt0"]))
        for record, sources in ((self.start(), {"default": "codex-rate-limits", "alt0": "session"}),
                                (self.start(install="codexalt0"), {"default": "session", "alt0": "codex-rate-limits"}),
                                (self.start(agent="claude"), {"default": "session", "alt0": "session"})):
            with self.subTest(record=record):
                (self.root / "state/quota/quota.json").unlink(missing_ok=True)
                self.ready()
                self.ledger(record)
                self.read()
                self.assertEqual({label: self.saved(label)["source"] for label in sources}, sources)

    def test_status_takes_no_session_reading_during_an_open_dispatch(self):
        self.session(self.line())
        self.ledger(self.start())
        self.assertIn("no reading", self.cli("status"))

    def test_finished_and_stale_dispatches_do_not_count(self):
        sys.path.insert(0, str(tq.ROOT / "skills/delegate/scripts"))
        import parallel_slots
        finish = {"event": "finish", "id": "d1"}
        zone = qp.timezone(qp.timedelta(hours=7))
        local = (self.now - qp.timedelta(minutes=41)).astimezone(zone).isoformat()
        for records, started in (([self.start(), finish], 0), ([self.start(), finish, self.start("d2")], 1),
                                 ([self.start(age=41 * 60)], 0), ([self.start(age=39 * 60)], 1),
                                 ([self.start(ts=local)], 0), ([self.start(ts=local[:19])], 1),
                                 ([self.start(age=90000, budget_min=None)], 1), ([self.start(ts=None)], 1)):
            with self.subTest(records=records):
                (self.root / "state/quota/quota.json").unlink(missing_ok=True)
                self.ready()
                self.session(self.line())
                self.ledger(*records)
                self.assertEqual(self.read()[1], started)
                for record in records:
                    self.assertEqual(qp.stale_start(record, self.now), parallel_slots._stale(record, self.now))

    def test_a_damaged_start_or_an_unknown_event_makes_the_ledger_unknown(self):
        for record in (self.start(install=7), self.start(install=False), self.start(install=["codex"]),
                       self.start(agent=7), self.start(agent=None), self.start(agent=["codex"]), self.start(ident=7),
                       self.start(ident=None), self.start(agent="claude", install=7), self.start(budget_min=10 ** 400),
                       {**self.start(agent="claude"), "event": "launch"}, {**self.start(), "event": ["start"]},
                       {"event": None}):
            with self.subTest(record=str(record)[:120]):
                (self.root / "state/quota/quota.json").unlink(missing_ok=True)
                self.ready()
                self.session(self.line())
                self.ledger(record, {"event": "finish", "id": "d1"})
                self.assertIsNone(qp.codex_dispatches(self.now))
                self.assertEqual(self.read()[1], 1)

    def test_every_event_the_ledger_writes_is_known(self):
        sys.path.insert(0, str(tq.ROOT / "skills/delegate/scripts"))
        import ledger
        events = {*ledger.REQUIRED, *ledger.AWAY_EVENTS, "ended", "bind", "keep"}
        self.assertEqual(qp.LEDGER_EVENTS, events)
        others = [{"event": event} for event in sorted(events - {"start", "finish"})]
        self.ledger(*others, self.start(install="codexgone"), self.start("d2", agent="other"))
        self.assertEqual(qp.codex_dispatches(self.now), ({"codexgone": {"d1"}}, {"codexgone"}))

    def test_a_dispatch_that_opens_during_the_pass_stops_its_installs_reading(self):
        homes = self.homes(1)
        self.entry["configs"].update(homes)
        self.configure({"codex": self.entry})
        self.session(self.line(primary=self.bucket(20.0)))
        self.session(self.line(primary=self.bucket(70.0)), home=Path(homes["alt0"]))
        real, late = qp.session_reading, self.start(install="codexalt0")
        program, session = "codex-rate-limits", "session"
        for during, after_read, record, alt, reads in (
                ("default", True, late, program, ["default"]),  # opened while the first install was read
                ("alt0", False, late, program, ["default", "alt0"]),  # opened right before the second read
                ("alt0", True, late, program, ["default", "alt0"]),  # opened before the second check
                ("alt0", True, "{", program, ["default", "alt0"]),  # unknown at the second check
                ("alt0", True, self.start(agent="claude"), session, ["default", "alt0"])):
            with self.subTest(during=during, after_read=after_read, record=record):
                (self.root / "state/quota/quota.json").unlink(missing_ok=True)
                self.ready()
                self.ledger()
                seen = []

                def reading(entry, label):
                    seen.append(label)
                    if label == during and not after_read:
                        self.ledger(record)
                    found = real(entry, label)
                    if label == during and after_read:
                        self.ledger(record)
                    return found
                with mock.patch.object(qp, "session_reading", reading):
                    self.read()
                self.assertEqual(seen, reads)
                self.assertEqual([self.saved(label)["source"] for label in ("default", "alt0")], [session, alt])

    def test_a_dispatch_that_starts_and_finishes_during_the_read_drops_its_installs_reading(self):
        homes = self.homes(1)
        self.entry["configs"].update(homes)
        self.configure({"codex": self.entry})
        self.session(self.line(primary=self.bucket(20.0)))
        self.session(self.line(primary=self.bucket(70.0)), home=Path(homes["alt0"]))
        real, finish = qp.session_reading, {"event": "finish", "id": "d2"}
        earlier = [self.start(age=600), self.start("a1", age=600, install="codexalt0"),
                   {"event": "finish", "id": "d1"}, {"event": "finish", "id": "a1"}]
        program, session = "codex-rate-limits", "session"
        for during, start, source in (("default", self.start("d2"), program),
                                      ("default", self.start("d2", age=41 * 60), program),  # stale at once
                                      ("alt0", self.start("d2", install="codexalt0"), program),
                                      ("default", self.start("d2", install="codexalt0"), session),
                                      ("alt0", self.start("d2"), session),
                                      ("alt0", self.start("d2", agent="claude"), session)):
            for after_read in (False, True):
                with self.subTest(during=during, start=start, after_read=after_read):
                    (self.root / "state/quota/quota.json").unlink(missing_ok=True)
                    self.ready()
                    self.ledger(*earlier)

                    def reading(entry, label):
                        found = real(entry, label) if after_read else None
                        if label == during:
                            self.ledger(*earlier, start, finish)
                        return found or real(entry, label)
                    with mock.patch.object(qp, "session_reading", reading):
                        self.read()
                    other = "alt0" if during == "default" else "default"
                    self.assertEqual({label: self.saved(label)["source"] for label in (during, other)},
                                     {during: source, other: session})

    def test_an_unreadable_ledger_counts_as_an_open_dispatch(self):
        for text in ("{", "[]", '{"event": "start", "id": 7, "agent": "codex"}', '{"event": "start", "event": "keep"}',
                     json.dumps(self.start(install=["codex"])), "[" * 100_000):
            with self.subTest(text=text[:40]):
                (self.root / "state/quota/quota.json").unlink(missing_ok=True)
                self.ready()
                self.session(self.line())
                self.ledger(text)
                self.assertEqual(self.read()[1], 1)
        (self.root / "ledger.jsonl").unlink()
        (self.root / "ledger.jsonl").symlink_to(self.base / "elsewhere.jsonl")
        (self.root / "state/quota/quota.json").unlink(missing_ok=True)
        self.ready()
        self.assertEqual(self.read()[1], 1)


class RoutingAndEvidenceTest(SessionFixture):
    def test_routing_and_dispatch_refresh_read_the_session_files(self):
        sys.path.insert(0, str(tq.ROOT / "skills/delegate/scripts"))
        import route_pick
        self.enterContext(mock.patch.object(route_pick.dm, "quota_probe", qp))
        self.enterContext(mock.patch.dict(sys.modules, {"quota_probe": qp}))
        self.session(self.line())
        text = route_pick.host_text()
        with mock.patch.object(qp, "command", side_effect=AssertionError("started a program")):
            evidence, unread = route_pick.refresh_quota(text, ("codex",), route_pick.routing_evidence(text))
        self.assertEqual(unread, {})
        self.assertEqual(qp.quota_state(evidence[0], "codex", labels=("default",)), "ok")

    def out(self):
        evidence = qp.live_evidence()
        evidence["config_changed"] = self.now - qp.timedelta(hours=1)
        sys.path.insert(0, str(tq.ROOT / "skills/review-gate/scripts"))
        import merge_check
        self.enterContext(mock.patch.dict(sys.modules, {"quota_probe": qp}))
        return "codex" in merge_check.out_families(evidence)

    def test_a_session_reading_is_never_fallback_evidence(self):
        self.session(self.line(primary=self.bucket(99.0)))
        self.assertEqual(self.read()[1], 0)
        with qp.state_folder() as folder:  # even beside a record of a successful program run
            qp.write_json(folder, "backoff.json", {"codex": {"default": {"retry_after": qp.stamp(self.now), "error": ""}}})
        self.assertFalse(self.out())
        saved = {**self.saved(), "source": qp.SOURCES["codex"]}
        with qp.state_folder() as folder:
            qp.write_json(folder, "quota.json", {"codex": {"default": saved}})
        self.assertTrue(self.out())  # the same numbers from the program are evidence

    def test_the_programs_own_reading_stays_evidence_beside_a_session_reading(self):
        probe = self.probe_reading(age=600, used=99.0)
        session = {"measured": qp.stamp(self.now), "source": "session", "groups": [
            {**probe["groups"][0], "remaining_fraction": .5}]}
        for nested, expected in ((probe, True), ({**probe, "measured": qp.stamp(self.now - qp.timedelta(minutes=16))}, False)):
            with qp.state_folder() as folder:
                qp.write_json(folder, "quota.json", {"codex": {"default": {**session, "probe": nested}}})
            self.assertIs(self.out(), expected)


class SwitchAndStatusTest(SessionFixture):
    def test_the_off_switch_restores_the_programs_readings(self):
        probe = self.probe_reading()
        self.session(self.line())
        self.assertEqual(self.read()[1], 0)
        with mock.patch.dict(os.environ, {"FNL_QUOTA_FEED": "OFF"}), \
                mock.patch.object(qp, "session_reading", side_effect=AssertionError("opened a session file")):
            self.assertIn(probe["measured"], qp.status_lines()[0])
            self.assertEqual(self.read()[1], 1)
        self.assertEqual(self.saved()["source"], qp.SOURCES["codex"])

    def test_the_probe_switch_stops_the_session_files_too(self):
        self.session(self.line())
        with mock.patch.dict(os.environ, {"FNL_QUOTA_PROBE": "off"}), \
                mock.patch.object(qp, "session_reading", side_effect=AssertionError("opened a session file")):
            self.assertIn(": off;", self.read()[0][0])
            self.assertIn("no reading", self.cli("status"))

    def test_status_uses_the_session_files_and_starts_nothing(self):
        self.session(self.line())
        self.assertIn("codex weekly: 90% remaining", self.cli("status"))
        self.assertEqual(self.saved()["source"], "session")

    def test_status_lines_alone_open_no_session_file(self):
        self.session(self.line())
        self.assertEqual(qp.status_lines(), ["Quota: unverified (no reading)."])

    def test_status_shows_the_last_value_as_unknown_after_a_failed_reading(self):
        probe = self.probe_reading(error="timeout", retry=1200)
        printed = self.cli("status").splitlines()[0]
        self.assertTrue(printed.startswith(f"Quota codex/default: measured {probe['measured']}; codex weekly: 90%"))
        self.assertTrue(printed.endswith(" (unknown: the last reading failed)"))
        self.assertEqual(qp.quota_state([printed], "codex"), "unknown")
        self.session(self.line())
        self.assertNotIn("unknown", self.cli("status"))

    def test_a_malformed_session_entry_counts_as_no_reading(self):
        probe = self.probe_reading()
        for entry in ({**probe, "source": "session", "extra": 1}, {**probe, "probe": probe},
                      {**probe, "source": "session", "probe": {**probe, "source": "session"}}):
            with qp.state_folder() as folder:
                qp.write_json(folder, "quota.json", {"codex": {"default": entry}})
                self.assertEqual(qp.read_cache(folder), {})
                with self.assertRaises(ValueError):
                    qp.read_cache(folder, strict=True)


if __name__ == "__main__":
    unittest.main()
