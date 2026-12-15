#!/usr/bin/env python3
"""Post a bounded review comment through a single GitHub-only path.

Usage: post_review.py PR creates a private run folder and an empty body.md and
prints its absolute filename. Fill that file, then run post_review.py PR
--body-file FILE. An agent that cannot write outside its workspace runs
post_review.py PR --body-brief NAME instead: the bounded body is read from
.finolabs/briefs/NAME in the working folder into a fresh private run and posted
the same way. --body-stdin reads it from stdin; a command with a redirection
does not match an Antigravity allow-rule. PR is the only positional argument. A relayed review adds
--relay-reviewer FAMILY --relayed-by FAMILY --relay-authority RECORD, all three or
none; its second line must say it was relayed. No repository argument, browser,
editing or generic gh command is allowed.
The repository comes only from the checkout's origin remote.

One report may carry several kinds (docs/specs/review-scope.md I6): every line that is exactly a review marker starts
the next comment, so a report of code, security and docs reviews posts as one comment per kind, each with its own
marker, all at one head; ui posts alone, and so does a relay. Every comment is checked before the first is posted.
In worker mode, and with --dispatch ID, each marker's kind must be one the review dispatch was routed for (its
`ledger.py start --review-kind`); without a dispatch id that check is left to merge_check.py.

Beyond the first line, only the review-round structure is read (docs/specs/review-rounds.md 4.3, 5.3, grammar in
review_pr.py): a REWORK's count line and blocker ids, an APPROVE's lack of both, and the rulings under
`### Earlier findings`, which must be exactly the open earlier ids of the kind on this pull request (read from its
comments by writers, whose access is looked up with `gh api`). A second line naming `exception=<comment id>` posts only
when that comment is a counted owner exception for this kind, head and reviewer family by the login `gh api user`
reports (docs/specs/review-scope.md part D). A refusal prints one fixed reason naming the rule and
exits 2. A comment in a public repository
is public. This wrapper narrows commands, not the credential's underlying powers;
it never reads, stores or searches for a token. Credential injection belongs to
the user's approved host setup. Preparing a file is not permission to post.

Exit 0: prepared or posted and observed; 1: cannot-post; 2: invalid/unsafe input.
A failed or unobserved post is never retried automatically. The coordinator calls
posting_verified before setup records posting=yes; this script writes no host
settings, event or verification receipt. After an observed relayed post it leaves
one relay receipt through record.py (four enum fields, only with metrics consent);
a failed receipt never changes the result.
"""
import argparse
import configparser
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time
import urllib.parse

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import away_lease
import data_root as dr
import fnl_metrics as fm
import git_metadata as metadata
import record
import review_pr

CAP = 64 * 1024
SYSTEM_ROOTS = "/etc/ssl/cert.pem"
# The low-risk lane's `lane=yes` was retired with the review kinds (docs/specs/review-kinds.md); no new marker carries it.
MARKER = re.compile(r"<!-- fnl-review kind=(code|security|docs|ui) head=([0-9a-f]{40}) verdict=(APPROVE|REWORK) -->")
RUN = re.compile(r"post-[0-9a-f]{32}")
BRIEF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.md")
ROOT = Path("state/review-posting")
REASONS = {"no-cli", "no-network", "no-auth", "no-permission", "other"}


class Refused(ValueError):
    """The report breaks a review-round rule; the reason is a fixed text from review_pr, never body text."""


class CannotPost(Exception):
    def __init__(self, reason):
        if reason not in REASONS:
            raise ValueError("invalid cannot-post reason")
        self.reason = reason


def marker_line(body):
    # Exact first line; no trimming, leading whitespace, BOM or CR accepted.
    line = body.split("\n", 1)[0]
    if not MARKER.fullmatch(line):
        raise ValueError("invalid marker")
    return line


def posting_verified(comments, expected_identity, expected_marker):
    """A setting or a marker alone never proves the expected reviewer posted it.

The coordinator supplies the marker bound to this family's run and expected
identity from the user's posting setup. It also verifies the PR being observed.
No identity is inferred from the comment's claims or from a relay attribution.
"""
    if not isinstance(expected_identity, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*(?:\[bot\])?", expected_identity):
        return False
    if not isinstance(expected_marker, str) or not MARKER.fullmatch(expected_marker):
        return False
    if not isinstance(comments, list):
        return False
    return any(isinstance(comment, dict) and isinstance(comment.get("author"), dict)
               and isinstance(comment["author"].get("login"), str)
               and comment["author"]["login"].casefold() == expected_identity.casefold()
               and comment.get("includesCreatedEdit") is False
               and isinstance(comment.get("body"), str)
               and comment["body"].split("\n", 1)[0] == expected_marker
               and not re.search(r"\brelay(?:ed)?\b", (comment["body"].splitlines() + ["", ""])[1], re.I)
               for comment in comments)


def checkout_remote(checkout):
    """Read origin without invoking git, credential helpers, includes or hooks."""
    _, common = metadata.git_dirs(checkout)
    content = metadata.bounded(common / "config", 262144).decode()
    parser = configparser.RawConfigParser(strict=True)
    parser.read_string(content)
    remote = parser.get('remote "origin"', "url", fallback="")
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9_.-]+?)(?:\.git)?", remote)
    if not match or match[2] in {".", ".."}:
        raise ValueError("github.com origin required")
    return "github.com/" + match[1] + "/" + match[2]


def create_run_folder(content=b""):
    """Use the canonical data root and atomically create an owner-only body."""
    name = "post-" + secrets.token_hex(16)
    with dr.data_folder(ROOT, create=True, private=True) as parent:
        os.mkdir(name, 0o700, dir_fd=parent)
        with dr.descend(parent, name, private=True) as folder:
            dr.atomic_write(folder, "body.md", content)
    root = dr.consent_root()
    if root is None:
        raise ValueError("invalid root")
    return root / ROOT / name / "body.md"


def read_regular(folder, name, safe):
    """One bounded regular file of this user in an open folder, judged by `safe` on its open descriptor."""
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > CAP or not safe(info):
            raise ValueError("private bounded body required")
        chunks, size = [], 0
        while size <= CAP:
            chunk = os.read(fd, min(4096, CAP + 1 - size))
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
            size += len(chunk)
        raise ValueError("body too large")
    finally:
        os.close(fd)


def read_body(path):
    """Resolve-check and then descriptor-walk with no-follow on every component."""
    root = dr.consent_root()
    if root is None:
        raise ValueError("invalid root")
    path = Path(os.path.abspath(path))
    base = root / ROOT
    relative = path.relative_to(base)
    if len(relative.parts) != 2 or not RUN.fullmatch(relative.parts[0]) or relative.name != "body.md":
        raise ValueError("not a run body")
    if path.resolve(strict=True) != path or not path.is_relative_to(base.resolve(strict=True)):
        raise ValueError("redirected body")
    with dr.data_folder(ROOT, private=True) as parent:
        with dr.descend(parent, relative.parts[0], private=True) as folder:
            body = read_regular(folder, "body.md", lambda info: stat.S_IMODE(info.st_mode) == 0o600)
    text = body.decode("utf-8")
    marker_line(text)
    return text


def body_from_brief(checkout, name):
    """The report an agent wrote in its worktree's briefs folder, as `body_from_data` takes it; no link is followed, and a
    hard link to another file is refused."""
    if not BRIEF.fullmatch(name):
        raise ValueError("a file name in .finolabs/briefs required")
    fd = os.open(checkout, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with dr.descend(fd, ".finolabs/briefs") as folder:
            return body_from_data(read_regular(folder, name, lambda info: not info.st_mode & 0o022 and info.st_nlink == 1))
    finally:
        os.close(fd)


def body_from_data(data):
    """A bounded, marked UTF-8 body, written to a fresh private run (owner decision, 28/11/2026).

    Checked before any folder is created, so a refused body leaves nothing behind."""
    if not data or len(data) > CAP:
        raise ValueError("bounded body required")
    marker_line(data.decode("utf-8"))
    return create_run_folder(data)


def shared_sandbox():
    """Whether `delegate_env.py` started this run inside the shared sandbox (`srt`)."""
    return os.environ.get("SANDBOX_RUNTIME") == "1" and "FNL_SHARED_SANDBOX_RUN" in os.environ


def sandbox_proxy():
    """The sandbox's network proxy as `HTTPS_PROXY`, or None.

    Inside a Codex sandbox with its network proxy on, and inside the shared sandbox (`shared_sandbox`),
    direct connections fail and only the sandbox's own loopback proxy reaches the allowed hosts. Keep
    exactly that: `http://` to a loopback address with a port, no query or path beyond a bare `/`, no
    whitespace or control character, and credentials only for the shared sandbox, whose proxy asks for
    its own per-run ones. TLS still runs end to end through the tunnel.
    """
    value = os.environ.get("HTTPS_PROXY", "")
    shared = shared_sandbox()
    allowed, limit = (r"[A-Za-z0-9.:/\[\]@%_~=-]+", 1024) if shared else (r"[A-Za-z0-9.:/\[\]]+", 64)
    if (not (shared or os.environ.get("CODEX_NETWORK_PROXY_ACTIVE")) or len(value) > limit
            or not re.fullmatch(allowed, value)):  # urlsplit strips whitespace; gh would not
        return None
    try:
        parts = urllib.parse.urlsplit(value)
        port = parts.port
        host = parts.hostname or ""
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return None
    if (parts.scheme != "http" or not loopback or port is None
            or not shared and (parts.username is not None or parts.password is not None) or parts.path not in ("", "/") or parts.query or parts.fragment):
        return None
    return value


def gh_environment():
    # Only approved github.com token injection and canonical account auth survive.
    # No ambient host/repo, proxy, socket, config, browser or loader overrides, except the
    # sandbox's own loopback proxy (sandbox_proxy), without which a sandboxed reviewer cannot post.
    env = {key: os.environ[key] for key in ("GH_TOKEN", "GITHUB_TOKEN", "LANG", "LC_ALL") if key in os.environ}
    env.update(HOME=str(dr.account_home()), PATH="/usr/bin:/bin", GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")
    proxy = sandbox_proxy()
    if proxy:
        env["HTTPS_PROXY"] = proxy
        if shared_sandbox() and os.path.isfile(SYSTEM_ROOTS):
            env["SSL_CERT_FILE"] = SYSTEM_ROOTS  # the sandbox blocks macOS's certificate service
    return env


def homebrew_gh(candidate, prefix, uid, stat_path=Path.stat):
    """Check a Homebrew path; injectable root/stat keep fixtures outside real installs.

    Walk symlink destinations as well as the final path: even an intermediate
    link leaving the prefix and returning through another link is refused.
    """
    if not prefix.is_absolute() or prefix.resolve(strict=True) != prefix:
        raise ValueError("unsafe gh installation")
    for parent in prefix.parents:
        marker = parent / ".git"
        if marker.exists() or marker.is_symlink():
            raise ValueError("unsafe gh installation")
    pending = list(candidate.relative_to(prefix).parts)
    current, links = prefix, 0
    while True:
        info = stat_path(current)
        if (info.st_uid not in {0, uid} or info.st_mode & 0o002
                or (info.st_mode & 0o020 and info.st_gid != 80)):
            raise ValueError("unsafe gh installation")
        marker = current / ".git"
        if current != prefix and (marker.exists() or marker.is_symlink()):
            raise ValueError("unsafe gh installation")
        if not pending:
            return current
        part = pending.pop(0)
        path = current / part
        if part == "..":
            if current == prefix:
                raise ValueError("unsafe gh installation")
            current = current.parent
        elif path.is_symlink():
            links += 1
            if links > 40:
                raise ValueError("unsafe gh installation")
            target = path.readlink()
            if target.is_absolute():
                # relative_to refuses targets outside this exact prefix.
                target = target.relative_to(prefix)
                current = prefix
            pending = list(target.parts) + pending
        else:
            current = path


def trusted_gh():
    # Search fixed installation locations, never workspace/relative PATH entries.
    for folder in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        candidate = Path(folder) / "gh"
        try:
            if folder == "/opt/homebrew/bin":
                resolved = homebrew_gh(candidate, Path("/opt/homebrew"), os.getuid())
                if stat.S_ISREG(resolved.stat().st_mode) and os.access(resolved, os.X_OK):
                    return str(resolved)
                continue
            resolved = candidate.resolve(strict=True)
            # Other fixed locations retain the strict ancestor checks.
            if not any(resolved.is_relative_to(root) for root in (Path("/opt/homebrew"), Path("/usr/local"), Path("/usr/bin"))):
                continue
            for path in (candidate.parent, resolved, *resolved.parents):
                info = path.stat()
                if info.st_uid not in {0, os.getuid()} or info.st_mode & 0o022 or (path / ".git").exists():
                    raise ValueError("unsafe gh installation")
            if not stat.S_ISREG(resolved.stat().st_mode) or not os.access(resolved, os.X_OK):
                continue
            return str(resolved)
        except FileNotFoundError:
            continue
    raise CannotPost("no-cli")


def gh_call(executable, args, body=None, not_found=None):
    """Only the four fixed call sites in this file supply argv; never a shell. With `not_found`, a 404 returns it."""
    try:
        result = subprocess.run([executable, *args], input=body, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=30, shell=False, env=gh_environment(),
                                **({"stdin": subprocess.DEVNULL} if body is None else {}))
    except FileNotFoundError:
        raise CannotPost("no-cli") from None
    except subprocess.TimeoutExpired:
        raise CannotPost("no-network") from None
    except OSError:
        raise CannotPost("other") from None
    if result.returncode:
        if not_found is not None and "(HTTP 404)" in result.stderr:
            return not_found
        error = result.stderr.lower()
        if any(word in error for word in ("authentication", "not logged", "http 401", "gh auth login")):
            reason = "no-auth"
        elif any(word in error for word in ("http 403", "permission", "not accessible")):
            reason = "no-permission"
        elif any(word in error for word in ("connect", "network", "timed out", "resolve host")):
            reason = "no-network"
        else:
            reason = "other"
        raise CannotPost(reason)
    return result.stdout


def view(executable, pr, repo):
    try:
        result = gh_call(executable, ["pr", "view", str(pr), "--repo", repo, "--json", "headRefOid,baseRefOid,comments"])
        if len(result.encode()) > 4 * 1024 * 1024:
            raise ValueError("oversized view")
        data = json.loads(result)
        if (not isinstance(data, dict) or not isinstance(data.get("headRefOid"), str)
                or not re.fullmatch(r"[0-9a-f]{40}", data["headRefOid"])
                or not isinstance(data.get("comments"), list)):
            raise ValueError("invalid view")
        return data
    except (ValueError, TypeError):
        raise CannotPost("other") from None


LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}(?:\[bot\])?")


def writer_check(executable, repo):
    """Write access of a comment author, looked up once per login; 404 means none, any other failure cannot post.
    `can_write.owner(login)` answers the owner's role (admin) that a reconciliation needs."""
    owner, name = repo.split("/")[1:]
    cache = {}

    def role(who):
        if not isinstance(who, str) or not LOGIN.fullmatch(who):
            return ""
        if who not in cache:
            answer = gh_call(executable, ["api", f"repos/{owner}/{name}/collaborators/{who}/permission",
                                          "--jq", ".permission"], not_found="")
            cache[who] = answer.strip()
        return cache[who]

    def can_write(who):
        return role(who) in review_pr.WRITE

    can_write.owner = lambda who: role(who) == review_pr.OWNER
    return can_write


def split_report(body):
    """The report's comments, in order: each starts at a line that is exactly a review marker; text between two of them
    belongs to the earlier one, without its trailing newlines but one. One section keeps the body byte for byte. Raises
    ValueError when the kinds repeat, the heads differ, or ui shares the report with another kind."""
    lines, starts, offset = body.split("\n"), [], 0
    for line in lines:
        if MARKER.fullmatch(line):
            starts.append(offset)
        offset += len(line) + 1
    if not starts or starts[0] != 0:
        raise ValueError("invalid marker")
    if len(starts) == 1:
        return [body]
    sections = [body[start:end].rstrip("\n") + "\n" for start, end in zip(starts, starts[1:])] + [body[starts[-1]:]]
    markers = [MARKER.fullmatch(marker_line(section)) for section in sections]
    kinds = [marker[1] for marker in markers]
    if len(set(kinds)) != len(kinds) or "ui" in kinds or len({marker[2] for marker in markers}) != 1:
        raise ValueError("one report posts distinct code, security and docs reviews of one head")
    return sections


def dispatch_start(dispatch):
    """The one start record of a review dispatch, read only from the local ledger."""
    found = []
    for line in dr.read_data("ledger.jsonl", 16 * 1024 * 1024).decode("utf-8").split("\n"):
        if line.strip():
            rec = json.loads(line)
            if isinstance(rec, dict) and rec.get("id") == dispatch and rec.get("event") == "start":
                found.append(rec)
    if len(found) != 1 or found[0].get("kind") != "review":
        raise ValueError("no review dispatch")
    return found[0]


def history_eligibility(checkout, base, head):
    """The merge check's tie for the history walk (`review_route.history_eligibility`), from the local ledger read
    only; None when the ledger or the base cannot be read."""
    try:
        import review_route
        ledger = review_route.local_ledger()
        if ledger is None or not isinstance(base, str) or not re.fullmatch(r"[0-9a-f]{40}", base):
            return None
        return review_route.history_eligibility(checkout, ledger, base, head)
    except Exception:  # noqa: BLE001 - unreadable evidence is handled by the conservative rule in `post_locked`
        return None


def check_relay(body, relay, checkout, repo):
    """The relay receipt's fields, refused when they or the record do not fit this body's review kind; None when not relayed."""
    if relay is None:
        return None
    reviewer, by, authority = relay
    fields = {"reviewer": reviewer, "kind": MARKER.fullmatch(marker_line(body))[1], "by": by, "authority": authority}
    second = (body.split("\n") + ["", ""])[1]
    if (not all(check(fields[key]) for key, check in fm.SCHEMA["relay"].items())
            or not fm.valid_relay_pairs(fields) or not re.search(r"\brelay(?:ed)?\b", second, re.I)):
        raise ValueError("invalid relay")
    # The one record this script can check: a lease relay needs a live away lease. The standing record and
    # the owner's yes are labels the coordinator declares, not proof (agent-roles.md part D).
    if authority == "lease-security" and away_lease.covered_lease(checkout, time.time(), repo.casefold()) is None:
        raise ValueError("no live away lease covering this repository")
    return fields


def check_exception(executable, body, comments):
    """A second line naming `exception=<comment id>` posts only when that comment is a counted owner exception for this
    kind, head and reviewer family, written by the login the host CLI reports (docs/specs/review-scope.md D1 rule 4)."""
    second = (body.split("\n") + ["", ""])[1]
    cid, problem = review_pr.exception_field(second)
    if problem:
        raise Refused(problem)
    if cid is None:
        return

    def read_login():
        try:
            answer = gh_call(executable, ["api", "user", "--jq", ".login"]).strip()
        except CannotPost:
            return None
        return answer if LOGIN.fullmatch(answer) and not answer.endswith("[bot]") else None
    marker = MARKER.fullmatch(marker_line(body))
    reviewer = re.match(r"Reviewer: (claude|codex|antigravity|zcode)(?=$|[ ;,(])", second)
    granted = review_pr.counted_exceptions(comments, read_login).get(cid)
    if granted is None or granted != (marker[1], marker[2], reviewer[1] if reviewer else None):
        raise Refused(f"exception {cid} is no owner exception for this kind, head and reviewer by the host CLI's login")


class PartlyPosted(Exception):
    """A several-kind report stopped after some of its comments were verified (code review B2 of PR 552): `done` holds
    (kind, comment id or None) of each verified comment, `unverified` the kind whose write may have landed, `pending`
    the kinds not sent, and `error` the CannotPost or Refused that stopped it. The draft stays; a rerun of the same
    command skips every comment already on the pull request, so nothing is posted twice."""

    def __init__(self, error, done, unverified, pending):
        super().__init__(str(error))
        self.error, self.done, self.unverified, self.pending = error, done, unverified, pending

    def status(self):
        parts = ["posted " + ", ".join(kind + (f" (comment {cid})" if cid else "") for kind, cid in self.done)
                 if self.done else "posted nothing"]
        if self.unverified:
            parts.append(f"{self.unverified} sent but not verified")
        if self.pending:
            parts.append("not posted " + ", ".join(self.pending))
        return "; ".join(parts) + "; rerun the same command: comments already posted are skipped"


def second_line(section):
    return (section.split("\n") + ["", ""])[1]


def find_posted(comments, section, login, cid=None):
    """(True, comment id) when an unedited comment by the posting `login`, with a comment id (`cid` when given), holds
    exactly `section`; else (False, None). A comment by another account never stands in for a post (code review B2 and
    security review B1 of PR 552)."""
    for comment in comments:
        found = review_pr.comment_id(comment) if isinstance(comment, dict) else None
        author = comment.get("author") if isinstance(comment, dict) else None
        if (found is not None and (cid is None or found == cid) and isinstance(author, dict)
                and author.get("login") == login and comment.get("body") == section
                and comment.get("includesCreatedEdit") is False):
            return True, found
    return False, None


def posting_login(executable):
    """The login the host CLI posts as; without it no post's provenance can be established, so nothing is posted."""
    try:
        answer = gh_call(executable, ["api", "user", "--jq", ".login"]).strip()
    except CannotPost:
        raise CannotPost("no-auth") from None
    if not LOGIN.fullmatch(answer):
        raise CannotPost("no-auth")
    return answer


def written_id(output):
    """The comment id in the URL `gh pr comment` prints, or None."""
    lines = output.strip().split("\n") if isinstance(output, str) else []
    match = review_pr.COMMENT_URL.fullmatch(lines[-1].strip()) if lines else None
    return int(match[1]) if match else None


def hold(path):
    """An exclusive lock on the draft, so two runs of one report never post it at once; refused when held."""
    import fcntl
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise Refused("another run is posting this report") from None
    return fd


LOCKS = ROOT / "locks"


def hold_report(repo, pr, sections):
    """Exclusive locks shared by every run that posts the same review (code review B2 of PR 552 round 4): one per
    target and report identity (repository, pull request, kind, head) for each section, in the data root's private
    state, so two drafts of one report (two `--body-brief` or `--body-stdin` runs, each with its own staging copy)
    never both read the comments before either posts. Refused when another run holds one. The lock files hold
    nothing; each is named by a digest of its identity."""
    import fcntl
    import hashlib
    keys = sorted({hashlib.sha256(f"{repo}\0{pr}\0{match[1]}\0{match[2]}".encode()).hexdigest()
                   for match in (MARKER.fullmatch(marker_line(section)) for section in sections)})
    held = []
    try:
        with dr.data_folder(LOCKS, create=True, private=True) as folder:
            for key in keys:
                fd = os.open(key + ".lock", os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600,
                             dir_fd=folder)
                held.append(fd)
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                    raise ValueError("unsafe posting lock")
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    raise Refused("another run is posting this report") from None
    except BaseException:
        for fd in held:
            os.close(fd)
        raise
    return held


def post(pr, path, checkout, relay=None, dispatch=None):
    repo = checkout_remote(checkout)
    body = read_body(path)
    sections = split_report(body)
    several = len(sections) > 1
    if relay is not None and several:
        raise ValueError("a relay posts one kind")
    relayed = check_relay(body, relay, checkout, repo)
    # An owner exception covers one kind at one head (docs/specs/review-scope.md D1): it never rides in a batch.
    if several and any(review_pr.exception_field(second_line(section)) != (None, None) for section in sections):
        raise Refused("a review under an owner exception posts its one kind alone")
    start = dispatch_start(dispatch) if dispatch is not None else None
    for section in sections:
        marker = MARKER.fullmatch(marker_line(section))
        review_pr.review_part(second_line(section), marker[1])
        if start is not None:
            if not review_pr.routed_for(review_pr.routed_kinds(start), marker[1]):
                raise Refused(f"the review dispatch was not routed for {marker[1]}")
            recorded = start.get("exception") if type(start.get("exception")) is int else None
            named, _ = review_pr.exception_field(second_line(section))
            if recorded != named:
                raise Refused("the marker must name exactly the owner exception its review dispatch recorded")
        problem = review_pr.structure_problem(marker[3], section)
        if problem:
            raise Refused(problem)
    lock = hold(path)
    try:
        # Held from the first read of the comments through the last verification.
        shared = hold_report(repo, pr, sections)
        try:
            return post_locked(pr, path, repo, sections, several, relayed, checkout)
        finally:
            for fd in shared:
                os.close(fd)
    finally:
        os.close(lock)


def post_locked(pr, path, repo, sections, several, relayed, checkout=None):
    body = "".join(sections)
    executable = trusted_gh()
    current = view(executable, pr, repo)
    head = current["headRefOid"]
    if MARKER.fullmatch(marker_line(body))[2] != head:
        raise ValueError("reviewed head changed")
    login = posting_login(executable)

    def kinds(items):
        return [MARKER.fullmatch(marker_line(section))[1] for section in items]
    done, pending = [], []
    for section in sections:
        found, cid = find_posted(current["comments"], section, login)
        (done.append((kinds([section])[0], cid)) if found else pending.append(section))
    if len(current["comments"]) + len(pending) > review_pr.PAGE:
        raise Refused(f"{review_pr.PAGE} or more comments; an earlier report may be cut off")
    can_write = writer_check(executable, repo)
    # The open ids come from the merge check's own history walk, so a REWORK no dispatch tied opens none (owner
    # decision, 11/12/2026). Without it, a kind with an earlier REWORK is refused: its open ids could differ from the merge check's.
    walk = history_eligibility(checkout or Path.cwd(), current.get("baseRefOid"), head)

    def validate(section, comments):
        kind = MARKER.fullmatch(marker_line(section))[1]
        if walk is None and any(item["verdict"] == "REWORK" for item in review_pr.reports(comments, can_write, kind)):
            raise Refused("the local ledger cannot be read to tell which earlier REWORKs "
                          "count; post from the pull request's checkout")
        problem = review_pr.report_problem(section, comments, can_write, walk)
        if problem:
            raise Refused(problem)
        check_exception(executable, section, comments)
    for section in pending:  # every comment is checked before the first write
        validate(section, current["comments"])
    sent = 0

    def stop(error, index, unverified=None):
        if not several:
            raise error
        raise PartlyPosted(error, done, unverified, kinds(pending[index + (unverified is not None):])) from None
    for index, section in enumerate(pending):
        kind = kinds([section])[0]
        if index:
            # Reconcile with the latest read first: a section another attempt already posted is not sent again.
            found, cid = find_posted(current["comments"], section, login)
            if found:
                done.append((kind, cid))
                continue
            # Revalidate against the refreshed head and round history the last read returned.
            try:
                validate(section, current["comments"])
            except (Refused, CannotPost) as error:
                stop(error, index)
        # Supply the already verified bytes on stdin, so gh never reopens a swapped
        # body pathname. Beyond the round structure checked above, the body is opaque.
        try:
            written = written_id(gh_call(executable, ["pr", "comment", str(pr), "--repo", repo, "--body-file", "-"],
                                         section))
            failed = None
        except CannotPost as error:
            written, failed = None, error  # the write may have landed: reconcile with one read before reporting
        sent += 1
        try:
            after = view(executable, pr, repo)
        except CannotPost as error:
            stop(failed or error, index, kind)  # unverified; a rerun finds it if it landed
        found, cid = find_posted(after["comments"], section, login, written)
        if failed is not None and not found:
            stop(failed, index)
        if after["headRefOid"] != head or not found:
            stop(CannotPost("other"), index, kind)
        done.append((kind, cid))
        current = after
    # Delete only this validated run's draft, after observing every comment.
    root = dr.consent_root()
    relative = Path(os.path.abspath(path)).relative_to(root / ROOT)
    with dr.data_folder(ROOT, private=True) as parent:
        with dr.descend(parent, relative.parts[0], private=True) as folder:
            os.unlink("body.md", dir_fd=folder)
        os.rmdir(relative.parts[0], dir_fd=parent)
    if relayed and sent:
        try:
            return record.write_relay(relative.parts[0][len("post-"):], **relayed)
        except Exception as error:
            fm.bump_errors(error)  # counted like a hook failure; a receipt never changes an observed post
            return False
    return False


def positive_pr(value):
    if not re.fullmatch(r"[1-9][0-9]{0,9}", value):
        raise argparse.ArgumentTypeError("positive PR number required")
    return int(value)


def review_dispatch(dispatch):
    """True when the dispatch has exactly one ledger start record, of kind `review`, and no finish: an open review
    dispatch (docs/specs/worker-mode.md B1); read only."""
    kinds, finishes = [], 0
    for line in dr.read_data("ledger.jsonl", 16 * 1024 * 1024).decode("utf-8").split("\n"):
        if line.strip():
            rec = json.loads(line)
            if isinstance(rec, dict) and rec.get("id") == dispatch:
                if rec.get("event") == "start":
                    kinds.append(rec.get("kind"))
                finishes += rec.get("event") == "finish"
    return kinds == ["review"] and finishes == 0


def main(argv=None):
    import run_env  # docs/specs/worker-mode.md B1: in worker mode only a review dispatch posts
    dispatch = None
    if run_env.worker_mode():
        dispatch = os.environ.get("FNL_DISPATCH_ID")
        try:
            allowed = review_dispatch(os.environ["FNL_DISPATCH_ID"])
        except Exception:
            allowed = False
        if not allowed:
            run_env.refuse_in_worker_mode()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False, add_help=False)
    parser.add_argument("pr", type=positive_pr)
    parser.add_argument("--body-file")
    parser.add_argument("--body-stdin", action="store_true")
    parser.add_argument("--body-brief", metavar="NAME")
    parser.add_argument("--relay-reviewer")
    parser.add_argument("--relayed-by")
    parser.add_argument("--relay-authority")
    parser.add_argument("--dispatch", metavar="ID", help="the review dispatch whose routed kinds each marker must match")
    args = parser.parse_args(argv)
    if args.dispatch is not None:
        if not run_env.DISPATCH_ID.fullmatch(args.dispatch) or dispatch not in (None, args.dispatch):
            parser.error("--dispatch needs this run's dispatch id")
        dispatch = args.dispatch
    relay = (args.relay_reviewer, args.relayed_by, args.relay_authority)
    if any(value is not None for value in relay) and (not all(relay) or args.body_file is None):
        parser.error("a relay needs --body-file and all three relay options")
    if args.body_stdin + (args.body_file is not None) + (args.body_brief is not None) > 1:
        parser.error("--body-stdin, --body-brief and --body-file exclude each other")
    try:
        if args.body_stdin or args.body_brief is not None:
            body = (body_from_data(sys.stdin.buffer.read(CAP + 1)) if args.body_stdin
                    else body_from_brief(Path.cwd(), args.body_brief))
            receipt = post(args.pr, body, Path.cwd(), dispatch=dispatch)
            print("posted" + ("; relay receipt recorded" if receipt else ""))
        elif args.body_file is None:
            checkout_remote(Path.cwd())
            print(create_run_folder())
        else:
            receipt = post(args.pr, args.body_file, Path.cwd(), relay if all(relay) else None, dispatch=dispatch)
            print("posted" + ("; relay receipt recorded" if receipt else ""))
        return 0
    except PartlyPosted as partly:
        print(partly.status())
        if isinstance(partly.error, CannotPost):
            print("cannot-post: " + partly.error.reason)
            return 1
        print("refused: " + str(partly.error), file=sys.stderr)
        return 2
    except CannotPost as error:
        print("cannot-post: " + error.reason)
        return 1
    except Refused as error:
        print("refused: " + str(error), file=sys.stderr)
        return 2
    except (OSError, ValueError, UnicodeError, configparser.Error):
        print("invalid or unsafe review input", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
