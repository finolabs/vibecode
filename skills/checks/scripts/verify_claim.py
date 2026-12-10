#!/usr/bin/env python3
"""Verify an authorized JSON brief against a checkout; never accept work itself.

Brief: {"scope": ["relative/file"], "tests": [["executable", "arg"]],
"criteria": [{"id": "C1", "question": "English statement"}]}.
For document comparisons replace question with documents: two objects containing
path and question; compare their independently judged answers in code.
"""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_root
import judge
import record
import run_env

LIMIT = 65536
HEAVY = Path(__file__).resolve().parent / "heavy_run.py"  # the heavy-job lock checks.py also launches through
TRUSTED = HEAVY  # the wrapper a brief may name: this one, or the checkout's own scripts/heavy_run.py
LABEL = re.compile(r"[A-Za-z0-9 ._-]{1,40}")  # heavy_run.py's label rule
GRACE = 10  # seconds of reading after the wrapper exits, and of margin past its own deadline handling
HEAVY_GRACE = 20  # heavy_run.py's own wait after its deadline: TERM to KILL, then KILL to giving up
NO_TEST_RAN = re.compile(r"(?:\A|\n)no test ran: [^\n]*\n?\Z")  # heavy_run.py's last line when its wait cap ends
PYTHON = re.compile(r"python(?:[0-9]+(?:\.[0-9]+)*)?t?")


def relative(value):
    return (isinstance(value, str) and bool(value) and not Path(value).is_absolute()
            and ".." not in Path(value).parts and not value.startswith("-") and "\x00" not in value)


def full_suite(argv):
    """Recognize direct and Python module runners; require explicit test selectors."""
    runner, args = Path(argv[0]).name, argv[1:]
    if re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)*)?t?", runner):
        for index, arg in enumerate(args):
            if arg == "-m":
                runner, args = (args[index + 1], args[index + 2:]) if index + 1 < len(args) else ("", [])
                break
            module_flag = re.fullmatch(r"-[IBEOqsuUvVbPdiR]*m(.*)", arg)
            if module_flag:
                module = module_flag[1]
                runner, args = ((module, args[index + 1:]) if module else
                                ((args[index + 1], args[index + 2:]) if index + 1 < len(args) else ("", [])))
                break
            if arg in ("-c", "--"):
                return False  # custom commands remain the coordinator's coverage responsibility
    if runner not in ("pytest", "py.test", "unittest") and not runner.startswith("unittest."):
        return False
    if runner.startswith("unittest.") or "discover" in args:
        return True
    targets, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg in ("-k", "-m", "--maxfail", "--tb", "--durations", "-p"):
            skip = True
        elif not arg.startswith("-"):
            targets.append(arg)
    return not targets or any(not re.search(r"(?:^|[/.])test_[A-Za-z0-9_]", arg) for arg in targets)


def trusted(script, checkout):
    """The wrapper beside this script, or the checkout's own scripts/heavy_run.py with the same bytes; never a
    look-alike elsewhere or a changed copy."""
    path, root = (Path(checkout) / script).resolve(), Path(checkout).resolve()
    if path == TRUSTED.resolve():
        return True
    try:
        return path == root / "scripts" / "heavy_run.py" and path.is_file() and path.read_bytes() == TRUSTED.read_bytes()
    except OSError:
        return False


def interpreter(name):
    """A bare python name, or a path to the interpreter running this script; never another program named python."""
    if "/" not in name and os.sep not in name:
        return PYTHON.fullmatch(name) is not None
    try:
        return os.path.realpath(name) == os.path.realpath(sys.executable)
    except (OSError, ValueError):
        return False


def valid_option(option, value):
    """The value check heavy_run.py applies before it starts anything."""
    if option == "--label":
        return LABEL.fullmatch(value) is not None
    if option == "--max-minutes":
        try:
            return 0 < float(value) < 10 ** 7
        except ValueError:
            return False
    try:
        run_env.validate_name(value)
        return True
    except ValueError:
        return False


def wrapped(argv, checkout="."):
    """(command, options): one leading launch of the trusted heavy_run.py stripped, which inside our own launch would
    wait on the lock its parent holds, with its valid options kept for our launch; (argv, []) for a test that names no
    heavy_run.py; None when the argv names a heavy_run.py any other way, through another interpreter or with an option
    value it would refuse. The command after `--` stays as given."""
    if Path(argv[0]).name == "heavy_run.py":
        return None
    if not PYTHON.fullmatch(Path(argv[0]).name):
        return argv, []
    flags, rest = [], argv[1:]
    while rest and re.fullmatch(r"-[IBEOqsuUvVbPdR]+", rest[0]):
        flags, rest = flags + rest[:1], rest[1:]
    if not rest or Path(rest[0]).name != "heavy_run.py":
        return argv, []
    if (flags not in ([], ["-I"]) or rest[1:2] != ["run"] or not interpreter(argv[0])
            or not trusted(rest[0], checkout)):
        return None
    rest, seen, names, options = rest[2:], set(), [], []
    while rest and rest[0] != "--":
        option = rest[0]
        if (option not in ("--label", "--pass-env", "--max-minutes") or len(rest) < 2
                or (option != "--pass-env" and option in seen) or not valid_option(option, rest[1])):
            return None
        if option == "--pass-env":
            names.append(rest[1])
        seen.add(option)
        options += rest[:2]
        rest = rest[2:]
    if len(set(names)) != len(names) or len(rest) < 2:
        return None
    return rest[1:], options


def unwrap(argv, checkout="."):
    """The command `wrapped` would launch, or None when it refuses the argv."""
    found = wrapped(argv, checkout)
    return found[0] if found else None


def load_brief(path, checkout="."):
    brief = json.loads(judge.read_text(path))
    if not isinstance(brief, dict) or set(brief) != {"scope", "tests", "criteria"}:
        raise ValueError("brief needs scope, tests and criteria")
    if not isinstance(brief["scope"], list) or not brief["scope"] or not all(relative(p) for p in brief["scope"]):
        raise ValueError("invalid scope")
    if not isinstance(brief["tests"], list) or not brief["tests"] or len(brief["tests"]) > 50:
        raise ValueError("list the targeted tests explicitly")
    for argv in brief["tests"]:
        if (not isinstance(argv, list) or not argv or
                not all(isinstance(a, str) and a and "\x00" not in a for a in argv)):
            raise ValueError("tests must be argv arrays")
        for command in (argv, unwrap(argv, checkout) or argv):
            if Path(command[0]).name in ("sh", "bash", "zsh", "fish", "cmd", "powershell") or full_suite(command):
                raise ValueError("shells and full-suite discovery are refused")
    if not isinstance(brief["criteria"], list) or len(brief["criteria"]) > 50:
        raise ValueError("invalid criteria")
    seen = set()
    for criterion in brief["criteria"]:
        if (not isinstance(criterion, dict) or not isinstance(criterion.get("id"), str)
                or not re.fullmatch(r"C[0-9]{1,4}", criterion["id"]) or criterion["id"] in seen):
            raise ValueError("invalid or duplicate criterion id")
        seen.add(criterion["id"])
        if set(criterion) == {"id", "question"}:
            judge.payload(criterion["question"], "")
        elif set(criterion) == {"id", "documents"}:
            docs = criterion["documents"]
            if not isinstance(docs, list) or len(docs) != 2:
                raise ValueError("a comparison needs two documents")
            for doc in docs:
                if not isinstance(doc, dict) or set(doc) != {"path", "question"} or not relative(doc["path"]):
                    raise ValueError("invalid document")
                judge.payload(doc["question"], "")
        else:
            raise ValueError("invalid criterion")
    return brief


def signal_group(pid, number):
    try:
        os.killpg(pid, number)
    except ProcessLookupError:
        pass


def run_test(argv, checkout, timeout, label="verify test", options=()):
    """Launch one test through heavy_run.py's machine-wide lock, in the form checks.py uses, with `timeout` seconds as
    its maximum run time. No shell. Past the combined output cap the wrapper's process group gets TERM, which the
    wrapper forwards to the test's own group while it stays the test's deadline supervisor; reading goes on and
    discards the output until the wrapper exits, and the wrapper gets KILL only when it outlives `timeout` plus its own
    deadline handling (HEAVY_GRACE) plus GRACE after the cap. Reading never blocks: at end of output it waits for the
    wrapper, and it stops GRACE seconds after the wrapper exited even when a stray descendant still holds the pipe."""
    options = list(options)
    for index in range(0, len(options), 2):  # a brief's own wrapper options: its label, a shorter limit, its names
        if options[index] == "--label":
            label = options[index + 1]
        elif options[index] == "--max-minutes":
            timeout = min(timeout, float(options[index + 1]) * 60)
    passed_env = [item for index in range(0, len(options), 2) if options[index] == "--pass-env"
                  for item in options[index:index + 2]]
    launch = [sys.executable, "-I", str(HEAVY), "run", "--label", label, "--max-minutes", repr(timeout / 60),
              *passed_env, "--", *argv]
    process = subprocess.Popen(launch, cwd=checkout, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               start_new_session=True, env=run_env.environment())
    chunks, total, over, kill_at, exited_at, ended = [], 0, False, None, None, False
    selector = selectors.DefaultSelector()
    try:
        selector.register(process.stdout, selectors.EVENT_READ)
        # Read on past the cap, so neither the wrapper nor the test blocks on a full pipe.
        while True:
            now = time.monotonic()
            if exited_at is None and process.poll() is not None:
                exited_at = now
            if exited_at is not None and (ended or now >= exited_at + GRACE):
                break  # the wrapper is gone; a descendant outside its group may keep the pipe open
            if over and exited_at is None and now >= kill_at:
                signal_group(process.pid, signal.SIGKILL)  # the wrapper outlived its own deadline handling
            if ended:
                time.sleep(0.05)  # end of output: a child can close stdout and keep running under the wrapper
                continue
            if not selector.select(timeout=0.05):
                continue
            chunk = os.read(process.stdout.fileno(), 4096)
            if not chunk:
                ended = True
                selector.unregister(process.stdout)
                continue
            total += len(chunk)
            if total > LIMIT and not over:
                over, kill_at = True, now + timeout + HEAVY_GRACE + GRACE
                signal_group(process.pid, signal.SIGTERM)
            if not over:
                chunks.append(chunk)
        process.wait()
    finally:
        if process.poll() is None:
            signal_group(process.pid, signal.SIGTERM)
            process.wait()
        selector.close()
        process.stdout.close()
    output = b"".join(chunks).decode("utf-8", errors="replace")
    return process.returncode == 0 and not over, output, "limit" if over else str(process.returncode)


def ask(question, evidence, identifier, source, answers):
    """The small host judge's saved answer, bound to this exact question and current evidence."""
    packet = answers.get(identifier)
    if (not isinstance(packet, dict) or "evidence_sha256" not in packet or "question" not in packet):
        out = judge.result()
    else:
        out = judge.check_host(packet, evidence, question)
    return dict(id=identifier, answer=out["answer"], source=out["source"], fallback=False)


def verify(brief, base, head, dispatch, checkout, source, answers, timeout=300):
    record.dispatch_id(dispatch)
    for rev in (base, head):
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", rev):
            raise ValueError("base and head must be full commit ids")
    mechanical = True
    def check(label, passed, detail):
        nonlocal mechanical
        mechanical &= passed
        print(f"{'PASS' if passed else 'FAIL'} {label}: {detail}")
    check("head", record.current_head(checkout) == head, head)
    # Only an ancestor base gives the coordinator's intended change range.
    try:
        record.git(checkout, "merge-base", "--is-ancestor", base, head)
        ancestor = True
    except subprocess.CalledProcessError:
        ancestor = False
    check("base", ancestor, base)
    def clean():
        return not record.git(checkout, "status", "--porcelain", "--untracked-files=all")
    check("clean checkout", clean(), "committed bytes only")
    changed = record.git(checkout, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-only", "-z", base, head, "--")
    paths = [p for p in changed.split("\x00") if p]
    outside = [p for p in paths if not any(fnmatch.fnmatchcase(p, pattern) for pattern in brief["scope"])]
    check("scope", not outside, json.dumps(outside if outside else paths))
    diff = record.git(checkout, "diff", "--no-ext-diff", "--no-textconv", "--stat", base, head, "--")
    outputs, tests_passed, waited = [], True, False
    for index, argv in enumerate(brief["tests"], 1):
        found = wrapped(argv, checkout)
        try:
            passed, output, code = (run_test(found[0], checkout, timeout, f"verify test {index}", found[1]) if found
                                    else (False, "Test is not a heavy_run.py launch form; refused", "refused"))
        except OSError:
            passed, output, code = False, "Test executable unavailable", "unavailable"
        wait = code == "75" and NO_TEST_RAN.search(output) is not None
        if wait:  # heavy_run.py's lock wait reached its cap: no test ran, which is not a pass; a test's own 75 fails
            mechanical, waited = False, True
            print(f"WAIT test {index}: no test ran (heavy-job lock wait cap)")
        else:
            check(f"test {index}", passed, f"exit={code}")
            tests_passed &= passed
        print(output, end="" if output.endswith("\n") else "\n")
        outputs.append(f"Test {index}: {'WAIT' if wait else 'PASS' if passed else 'FAIL'}\n{output}")
    check("final head", record.current_head(checkout) == head, head)
    check("final checkout", clean(), "no test-induced changes")
    evidence = json.dumps({"head": head, "diff_summary": diff, "test_results": outputs}, ensure_ascii=False)
    requests, criteria = {}, []
    for criterion in brief["criteria"]:
        cid = criterion["id"]
        pieces = [(cid, criterion["question"], evidence)] if "question" in criterion else []
        if "documents" in criterion:
            for i, doc in enumerate(criterion["documents"], 1):
                # Read each document independently from the named commit, never a working file.
                blob = f"{head}:{doc['path']}"
                size = int(record.git(checkout, "cat-file", "-s", blob))
                try:
                    text = record.git(checkout, "show", blob) if size <= LIMIT else None
                except UnicodeDecodeError:
                    text = None  # Invalid UTF-8 is unavailable evidence, never a partial judgment.
                pieces.append((f"{cid}.{i}", doc["question"], text))
        judged = []
        for identifier, question, supplied in pieces:
            if supplied is None or len(supplied.encode()) > LIMIT:
                # Never judge truncated evidence or lose the run's failure receipt.
                check(f"{identifier} evidence", False, "unavailable or exceeds byte limit; judgment insufficient")
                answer = dict(id=identifier, answer="insufficient", source="host", fallback=False)
            else:
                requests[identifier] = {"question": question, "evidence": supplied,
                                        "evidence_sha256": hashlib.sha256(supplied.encode()).hexdigest()}
                answer = ask(question, supplied, identifier, source, answers)
            judged.append(answer)
            criteria.append(answer)
            print(f"{identifier}: {answer['answer']} source={answer['source']} fallback={str(answer['fallback']).lower()}")
        if len(judged) == 2:
            values = [a["answer"] for a in judged]
            # Two yes answers support alignment; two no answers do not prove agreement.
            combined = "yes" if values == ["yes", "yes"] else "no" if "no" in values else "insufficient"
            criteria.append(dict(id=cid, answer=combined, source="host", fallback=any(a["fallback"] for a in judged)))
            print(f"{cid}: {combined} (document answers compared in code)")
    record.write_verification(dispatch, head, "failed" if not tests_passed else "not-run" if waited else "passed",
                              "passed" if mechanical else "failed", criteria, checkout, evidence_id(requests))
    print("judge validation: unvalidated; coordinator reads every no/insufficient", file=sys.stderr)
    print("PASS verification mechanics" if mechanical else "FAIL verification mechanics")
    return mechanical, requests




def write_packet(path, requests):
    """Publish an owner-only local artifact atomically, without replacing a file."""
    path = Path(path)
    folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temporary = ".verify-" + os.urandom(12).hex()
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=folder)
        with os.fdopen(fd, "w") as stream:
            json.dump(requests, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path.name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
        os.fsync(folder)
    finally:
        try:
            os.unlink(temporary, dir_fd=folder)
        except FileNotFoundError:
            pass
        os.close(folder)

def evidence_id(requests):
    return hashlib.sha256(json.dumps(requests, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def complete_host(requests, answers, dispatch, head, checkout):
    """Attach checked host judgments to the exact test run without rerunning tests."""
    receipt = record.read_verification(dispatch)
    if (receipt["head"] != head or record.current_head(checkout) != head
            or receipt["checkout_id"] != record.checkout_identity(checkout)
            or not isinstance(requests, dict) or receipt["evidence_id"] != evidence_id(requests)
            or record.git(checkout, "status", "--porcelain", "--untracked-files=all")):
        raise ValueError("stale host evidence")
    criteria = []
    for item in receipt["criteria"]:
        identifier = item["id"]
        if identifier in requests and item["source"] == "host":
            request = requests[identifier]
            out = ask(request["question"], request["evidence"], identifier, "host", answers)
            out["fallback"] = item["fallback"]
            criteria.append(out)
        else:
            criteria.append(item.copy())
    indexed = {item["id"]: item for item in criteria}
    for item in criteria:
        first, second = indexed.get(item["id"] + ".1"), indexed.get(item["id"] + ".2")
        if first and second:
            values = [first["answer"], second["answer"]]
            item["answer"] = "yes" if values == ["yes", "yes"] else "no" if "no" in values else "insufficient"
        print(f"{item['id']}: {item['answer']} source={item['source']} fallback={str(item['fallback']).lower()}")
    record.write_verification(dispatch, head, receipt["tests"], receipt["mechanical"], criteria,
                              checkout, receipt["evidence_id"])
    print("judge validation: unvalidated; coordinator reads every no/insufficient", file=sys.stderr)
    return receipt["mechanical"] == "passed"

def retire(dispatch):
    """Retire the dispatch's earlier receipt as checks.py run --dispatch does: one unlink, or, where the folder is
    read-only (inside the shared sandbox), the run's own receipt emptied in place, which reads as no receipt. A missing
    one is fine."""
    record.dispatch_id(dispatch)
    with data_root.data_folder("state/verification", create=True, private=True) as folder:
        try:
            os.unlink(dispatch + ".json", dir_fd=folder)
        except FileNotFoundError:
            pass
        except PermissionError:
            record.write_own_file(folder, dispatch + ".json", b"")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--brief")
    parser.add_argument("--base")
    parser.add_argument("--head")
    parser.add_argument("--ledger-id", required=True)
    parser.add_argument("--checkout", default=".")
    parser.add_argument("--judge", choices=("jev", "host"), help="jev is retired and reads as host")
    parser.add_argument("--host-answers", help="JSON object keyed by criterion id")
    parser.add_argument("--requests-out", help="private local host request packet; contains evidence, never a receipt")
    parser.add_argument("--complete-host", help="complete the exact saved request packet without rerunning tests")
    early = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    early.add_argument("--ledger-id")
    early.add_argument("--complete-host")
    known, _ = early.parse_known_args()
    try:
        if known.ledger_id and not known.complete_host:
            retire(known.ledger_id)  # before any refusal, the parser's included: none leaves an earlier receipt
    except (OSError, ValueError):
        print("verify_claim: refused; invalid brief, evidence, checkout or receipt storage", file=sys.stderr)
        return 2
    args = parser.parse_args()
    try:
        if not args.head:
            raise ValueError("head required")
        answers = json.loads(judge.read_text(args.host_answers, 8 * 1024 * 1024)) if args.host_answers else {}
        if not isinstance(answers, dict):
            raise ValueError("invalid answer packet")
        if args.complete_host:
            if not args.host_answers or args.requests_out or args.brief or args.base or args.judge:
                raise ValueError("invalid host completion options")
            requests = json.loads(judge.read_text(args.complete_host, 8 * 1024 * 1024))
            return 0 if complete_host(requests, answers, args.ledger_id, args.head, args.checkout) else 1
        if not args.brief or not args.base:
            raise ValueError("brief and base required")
        brief = load_brief(args.brief, args.checkout)
        passed, requests = verify(brief, args.base, args.head, args.ledger_id, args.checkout,
                                  judge.judge_source(args.judge), answers)
        if args.requests_out:
            write_packet(args.requests_out, requests)
        return 0 if passed else 1
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        print("verify_claim: refused; invalid brief, evidence, checkout or receipt storage", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
