"""Synthetic live quota replies, in this process and in the child processes `data_root_fixture.account` starts.

`replies(home, {...})` writes what each install's program answers; the seam replaces only the program start and the
parser, so selection, retries, the state folder and every decision run as shipped. A test that needs the parsers or a
real process uses `test_quota_probe`'s fake programs instead."""
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import threading
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
REPLIES, CALLS = "quota-replies.json", "quota-calls.txt"
NAMES = {"claude": (("session", "5h"), ("week-all", "weekly")), "codex": (("codex", "5h"), ("codex", "weekly"))}


def stamp(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def groups(agent, five=None, week=None, pool=None):
    """One reply's pools from remaining fractions; None leaves a window out."""
    current = datetime.now(timezone.utc)
    names = NAMES.get(agent) or ((pool or "gemini", "5h"), (pool or "gemini", "weekly"))
    return [{"name": name, "window": window, "remaining_fraction": left, "reset_time": stamp(current + wait)}
            for (name, window), left, wait in zip(names, (five, week), (timedelta(hours=2), timedelta(days=3)))
            if left is not None]


def replies(home, answers):
    """`answers`: {"<agent>/<label>": groups, "no-limits", or a failure word}. An install without one fails."""
    file = Path(home) / REPLIES
    file.write_text(json.dumps(answers))
    file.chmod(0o600)


def calls(home, *, clear=True):
    """The installs asked since the last look, in order."""
    file = Path(home) / CALLS
    found = file.read_text().split() if file.exists() else []
    if clear:
        file.unlink(missing_ok=True)
    return found


def seam(home, qp):
    def command(agent, entry, label, admit=None, *, models=False, renew=False):
        with admit() if admit else nullcontext():
            if not models:
                with open(Path(home) / CALLS, "a") as stream:
                    stream.write(f"{agent}/{label}{'+renew' if renew else ''}\n")
        answer = json.loads((Path(home) / REPLIES).read_text()).get(f"{agent}/{label}", "execution")
        if models or answer == "execution":
            raise OSError("execution")
        if answer == "timeout":
            raise TimeoutError("timeout")
        return json.dumps(answer).encode()

    def parse(agent, raw, measured=None):
        answer = json.loads(raw)
        if isinstance(answer, str):
            raise qp.NoLimitsError(answer)
        return answer

    return mock.patch.multiple(qp, command=command, parse=parse)


@contextmanager
def reset_passes(qp, early, late, wait=timedelta(hours=3)):
    """One command in which `early` answers first and the clock then moves by `wait` while `late` still answers, so a
    reset that lay ahead when `early`'s reply arrived has passed when the finished replies are used."""
    answered, passed = threading.Event(), threading.Event()
    ask, now = qp.ask, qp.now

    def slow(agent, label, entry, selected):
        if (agent, label) == late:
            answered.wait(10)
        reply = ask(agent, label, entry, selected)
        if (agent, label) == early:
            answered.set()
        if (agent, label) == late:
            passed.set()
        return reply

    with mock.patch.multiple(qp, ask=slow, now=lambda: now() + (wait if passed.is_set() else timedelta(0))):
        yield
    if not answered.is_set() or not passed.is_set():
        raise AssertionError("both installs must be asked")


@contextmanager
def resets_pass_after_replies(qp, wait=timedelta(hours=3)):
    """One command whose clock moves by `wait` once its set of replies is complete, so every later check of that set
    runs after a reset the replies still had ahead."""
    read, now, passed = qp.read_installs, qp.now, []

    def finished(wanted):
        found = read(wanted)
        passed.append(True)
        return found

    with mock.patch.multiple(qp, read_installs=finished, now=lambda: now() + (wait if passed else timedelta(0))):
        yield
    if not passed:
        raise AssertionError("no reply was asked for")


def nested(home):
    """Use the seam in a child process when the test wrote replies."""
    if (Path(home) / REPLIES).exists():
        sys.path.insert(0, str(ROOT / "scripts"))
        import quota_probe
        seam(home, quota_probe).start()
        if sys.argv[1].endswith("/quota_probe.py"):  # run_path would load an unpatched second copy
            sys.argv = sys.argv[1:]
            raise SystemExit(quota_probe.main())


def use(test, home):
    """Use the seam in this process. Returns `fresh`, which starts a new command: no reply is remembered."""
    import quota_probe
    test.enterContext(seam(home, quota_probe))
    quota_probe.forget()
    test.addCleanup(quota_probe.forget)
    return quota_probe.forget
