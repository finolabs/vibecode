"""Read pull requests and their posted review markers for routing and merging.

Review rounds (docs/specs/review-rounds.md 4.3, 5.3, 6.1). The marker's first line is unchanged. A report body has:

- Count line: a `REWORK` has `<!-- fnl-review-blocking <n> -->` (n 1 to 99, no leading zero) as its third line, right
  after the `Reviewer:` line. An `APPROVE` has no such line anywhere.
- Blocker ids: under the heading `### Blocking findings` (to the next heading of level 1 to 3), every top-level list
  item (`-`, `*`, `+` or `<digits>.`/`<digits>)` then a space) is one blocker, `- B<k>: <finding>` (k 1 to 99, no
  leading zero, finding non-empty). A `REWORK` lists exactly `B1..Bn` once each, n its count; an `APPROVE` lists no
  item there. Any other item there makes the ids unreadable.
- Rulings: under the heading `### Earlier findings`, every list item is one ruling,
  `- <comment-id>#B<k>: <ruling>; <severity>; <disposition>; <evidence>`, where comment-id is the source report's
  GitHub issue-comment number, ruling one of `fixed`, `not fixed`, `partly fixed`, `does not hold` (only when the
  source report's head is the reviewed head), severity `Critical`, `High`, `Medium` or `Low`, disposition `blocking`
  or `deferrable`, evidence any non-empty text. Tokens are case-sensitive. An `APPROVE` may not leave an id
  `not fixed` or `partly fixed` and `blocking`.
- Open ids per marker kind, over its counted reports in creation order, then comment order: a report whose rulings
  are exactly the open set, each line valid, retires every open id except those it rules `not fixed` or
  `partly fixed` and `blocking`, which stay open (5.3); otherwise none. A `REWORK` then adds `<cid>#B1..B<n>`, or,
  when its count or ids cannot be read, an unresolved source `<cid>`, which fails every later exact-set check until
  the owner reconciles it.
- Reconciliation: an unedited comment by the owner (admin access to the repository; a writer is not enough) whose
  first line is exactly `<!-- fnl-review-reconcile source=<comment-id> blocking=<n> -->` (n 1 to 99), followed by list
  items `- B<k>: <text>` for exactly `B1..Bn`, gives an unreadable counted `REWORK` source the ids `<cid>#B1..B<n>`.
  A malformed one, or two that disagree, leave the source unresolved. It enumerates ids only and never rules on them.
- Attempts are counted markers of a kind (docs: docs markers, and code markers only while the docs kind has no open or
  unresolved earlier findings, as `decide` reads them), ordered by creation time then comment order;
  an `APPROVE` whose structure or rulings fail is not counted and is no attempt. A stop fires at attempt i when it and
  attempt i-1 are both `REWORK` and either count is unknown or the later is not lower, or when attempt i is a `REWORK`
  and the third or later attempt at its head. Its checkpoint is `<kind>:<comment id of attempt i>`.
"""
import hashlib
import json
import re
import subprocess

MARKER = re.compile(
    r"<!-- fnl-review kind=(code|security|docs|ui) head=([0-9a-f]{40}) verdict=(APPROVE|REWORK)( lane=yes)? -->"
)
PAGE = 100  # `gh pr view` returns at most this many comments or reviews
TIMEOUT = 60  # seconds for each gh call
WRITE = {"admin", "maintain", "write"}
OWNER = "admin"  # the repository role that may reconcile a legacy report (docs/specs/review-rounds.md 3.1, 5.3)


# The former low-risk lane's strict conditions (owner decisions 15/11 and 17/11/2026), now the docs class of
# `required_kinds` (docs/specs/review-kinds.md decision 6): a plugin manifest is docs only when modified in its
# top-level "version", a plugin catalog only as `catalog_pin_only` says.
LANE_VERSION_ONLY = {".claude-plugin/plugin.json", ".codex-plugin/plugin.json", ".antigravity-plugin/plugin.json"}
# A catalog pin (owner decision, 17/11/2026): a plugin catalog may change only an
# existing entry's `source.ref`, to a release tag vX.Y.Z, and its `description`;
# no entry is added, removed or moved and no source, repository or URL changes.
LANE_CATALOG = {".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json"}

# Review kinds by content (docs/specs/review-kinds.md, owner decisions 29/11/2026). The first class that matches wins.
CODE = frozenset(("code", "security"))
UI_EXTENSIONS = {".tsx", ".jsx", ".vue", ".svelte", ".astro", ".html", ".htm", ".css", ".scss", ".sass", ".less"}
TOKEN_EXTENSIONS = {".css", ".scss", ".sass", ".less", ".json", ".js", ".mjs", ".cjs", ".ts", ".tsx",
                    ".yaml", ".yml", ".toml"}
TOKEN_FILE = re.compile(r"(?:design-)?tokens(?:\.[a-z0-9]+)+|.+\.tokens\.json")
DOC_EXTENSIONS = {".md", ".mdx", ".markdown", ".rst", ".adoc", ".txt", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
DOC_ROOT_NAMES = {"license", "notice", "authors"}
INSTRUCTION_NAMES = {"skill.md", "claude.md", "agents.md", "gemini.md"}
INSTRUCTION_FOLDERS = {".claude", ".codex", ".agents", ".specify", ".cursor", ".gemini", ".github", "agents", "commands",
                       "prompts"}
INSTRUCTION_FILE = re.compile(r"(?:claude|agents)\..+\.md|.+\.(?:instructions|prompt|agent|chatmode)\.md|copilot-instructions\.md")
# A file in these folders runs or configures a tool, whatever its extension (Codex review of PR 411).
CODE_FOLDERS = {"scripts", "hooks", "bin"}
TEST_FOLDERS = {"tests", "test", "evals"}


def instruction_path(name):
    """Whether the review floor classes `name` as an instruction, or its file name is an instruction name wherever it
    sits (a nested `AGENTS.md` under `scripts/` too): the two-model rule's scope (routing-resolver.md 12)."""
    if not isinstance(name, str) or not name:
        return False
    parts = name.casefold().split("/")
    base, folders = parts[-1], parts[:-1]
    # Instruction names and folders are checked first, so a code or test folder elsewhere in the path never masks
    # them (`rules/scripts/review.md`, `scripts/AGENTS.md`).
    return (base in INSTRUCTION_NAMES or bool(INSTRUCTION_FILE.fullmatch(base)) or "rules" in folders
            or any(part in INSTRUCTION_FOLDERS for part in folders) or path_class(name)[0] == "instruction")


def path_class(name, *, static_diagrams=False):
    """(class, kinds) for one path by name alone; manifests and catalogs return their class for a content check."""
    if not isinstance(name, str) or not name or name.startswith("/") or "\\" in name:
        return "code", CODE
    folded = name.casefold()
    parts = folded.split("/")
    base, folders = parts[-1], parts[:-1]
    extension = "." + base.rsplit(".", 1)[1] if "." in base.lstrip(".") else ""
    if name in LANE_VERSION_ONLY:
        return "manifest", CODE
    if name in LANE_CATALOG:
        return "catalog", CODE
    if any(part in TEST_FOLDERS for part in folders):
        return "tests", CODE
    if any(part in CODE_FOLDERS for part in folders):
        return "code", CODE
    if (base in INSTRUCTION_NAMES or INSTRUCTION_FILE.fullmatch(base) or "rules" in folders
            or any(part in INSTRUCTION_FOLDERS for part in folders)
            or ("skills" in folders and extension in {".md", ".mdx", ".markdown"}
                and not folded.startswith("skills/help/references/"))):
        return "instruction", CODE
    if static_diagrams and folders == ["docs", "diagrams"] and extension in {".html", ".htm"}:
        return "diagram", frozenset(("docs", "ui"))
    if extension in UI_EXTENSIONS or base.startswith("tailwind.config."):
        return "UI", CODE | {"ui"}
    if TOKEN_FILE.fullmatch(base) or any(part in {"tokens", "design-tokens"} for part in folders):
        return ("UI", CODE | {"ui"}) if extension in TOKEN_EXTENSIONS else ("code", CODE)
    if extension in DOC_EXTENSIONS or (not folders and base in DOC_ROOT_NAMES):
        return "docs", frozenset(("docs",))
    return "code", CODE


def carry_path_is_docs(name, *, static_diagrams=False):
    # A .txt file can be a tool's input (requirements.txt, CMakeLists.txt).
    return "docs" in path_class(name, static_diagrams=static_diagrams)[1] and not name.casefold().endswith(".txt")


class Unknown(Exception):
    """The check cannot be decided from what GitHub returned."""


def run_gh(*args):
    try:
        return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=TIMEOUT)
    except FileNotFoundError:
        raise Unknown("gh is not installed")
    except subprocess.TimeoutExpired:
        raise Unknown(f"gh {args[0]} timed out")


def gh(*args):
    result = run_gh(*args)
    if result.returncode != 0:
        raise Unknown(f"gh {args[0]} failed: {result.stderr.strip()[:200]}")
    return result.stdout


def read_pull_request(number, repo, fields, read):
    """The pull request's `fields`. Each owner exception comment also carries what `mark_exceptions` read about it."""
    pr = json.loads(read("pr", "view", number, "--repo", repo, "--json", fields))
    if isinstance(pr, dict):
        mark_exceptions(pr, number, repo, read)
    return pr


def login(node):
    return ((node or {}).get("author") or {}).get("login")


def role(repo, who):
    """A login's repository role (`.permission`); GitHub's 404 means none (""), any other failure is unknown."""
    result = run_gh("api", f"repos/{repo}/collaborators/{who}/permission", "--jq", ".permission")
    if result.returncode == 0:
        return result.stdout.strip()
    if "(HTTP 404)" in result.stderr:
        return ""
    raise Unknown(f"permission lookup for {who} failed: {result.stderr.strip()[:200]}")


def permission(repo, who):
    """Write access for a login; GitHub's 404 means no access, any other failure is unknown."""
    return role(repo, who) in WRITE


def writer_check(repo, lookup=permission, owner_lookup=None):
    """`can_write(login)`, with `can_write.owner(login)` for the owner's role (admin) that a reconciliation needs."""
    cache, owners = {}, {}
    owner_lookup = owner_lookup or (lambda repo, who: role(repo, who) == OWNER)

    def can_write(who):
        if not who:
            return False
        if who not in cache:
            cache[who] = lookup(repo, who)
        return cache[who]

    def owner(who):
        if not who:
            return False
        if who not in owners:
            owners[who] = owner_lookup(repo, who)
        return owners[who]

    can_write.owner = owner
    return can_write


def owner_check(can_write):
    """The owner check a writer check carries, or one that answers no: without it no reconciliation counts."""
    check = getattr(can_write, "owner", None)
    return check if callable(check) else (lambda who: False)


def check_review_pages(*pages):
    if any(not isinstance(page, list) for page in pages):
        raise Unknown("incomplete pull request data")
    if any(len(page) >= PAGE for page in pages):
        raise Unknown(f"{PAGE} or more comments or reviews; a later verdict may be cut off")


RELAYED = re.compile(r"\brelay(?:ed)?\b", re.I)


def relayed(body):
    """Whether a report's second line says another family posted it. Such a comment counts for no kind: the family
    that wrote a review posts it (owner decision, 23/12/2026)."""
    return bool(RELAYED.search((body_lines(body) + [""])[1]))


def raw_marker(comment):
    """The review marker of an unedited comment, a relayed one included."""
    first = (comment.get("body") or "").split("\n", 1)[0].strip()
    return MARKER.fullmatch(first) if comment.get("includesCreatedEdit") is False else None


def comment_marker(comment):
    """The review marker of an unedited comment that its own reviewer posted, or None."""
    return None if relayed(comment.get("body")) else raw_marker(comment)


# One review pass may post several kinds (docs/specs/review-scope.md I6): code, security and docs share one dispatch;
# ui stays its own pass.
SHARED_KINDS = ("code", "security", "docs")


def review_kinds(value):
    """The kinds a `--review-kind` value names, in marker order: one kind, `both` (code and security) or a comma list
    of distinct kinds from code, security and docs. Raises ValueError for anything else."""
    names = ["code", "security"] if value == "both" else value.split(",") if isinstance(value, str) else []
    if len(names) == 1 and names[0] in ("code", "security", "docs", "ui"):
        return tuple(names)
    if len(names) < 2 or len(set(names)) != len(names) or not set(names) <= set(SHARED_KINDS):
        raise ValueError("review kind")
    return tuple(kind for kind in SHARED_KINDS if kind in names)


def routed_kinds(start):
    """The review kinds a review dispatch's start record says it was routed for: its `review_kinds` list, else the
    `review_kind` of its `pick_query` (`ledger.py start --review-kind`). None when it recorded neither (a dispatch
    started before routed kinds were recorded, which counts as before); an empty set when the value is malformed."""
    if not isinstance(start, dict):
        return frozenset()
    if "review_kinds" not in start:
        query = start.get("pick_query")
        value = query.get("review_kind") if isinstance(query, dict) else None
        if value is None:
            return None
        try:
            return frozenset(review_kinds(value))
        except ValueError:
            return frozenset()
    listed = start["review_kinds"]  # present: anything but a well-formed list fails closed
    # Each stored element is one literal kind: the `both` alias and comma lists are CLI and `pick_query` syntax only.
    if (not isinstance(listed, list) or not listed or len(set(map(repr, listed))) != len(listed)
            or any(kind not in ("code", "security", "docs", "ui") for kind in listed)
            or ("ui" in listed and len(listed) > 1)):
        return frozenset()
    return frozenset(listed)


def routed_for(routed, kind):
    """Whether a marker whose literal kind is `kind` may count for, or be posted by, a dispatch routed for `routed`
    (`routed_kinds`): a legacy dispatch (None) counts as before. A code marker that serves the docs kind is checked as
    code (its literal kind, `candidates`)."""
    return routed is None or kind in routed


# Owner exceptions (docs/specs/review-scope.md part D): an unedited comment by the account the user's own host CLI is
# logged into, whose first line is exactly this, lets that family review that kind at that head, never independently.
EXCEPTION = re.compile(r"<!-- fnl-exception kind=(code|security|docs|ui) head=([0-9a-f]{40}) "
                       r"reviewer=(claude|codex|antigravity|zcode) -->")
# The `exception=<comment id>` field a review marker's second line names; any spelling of the field is read.
EXCEPTION_FIELD = re.compile(r"(?<![A-Za-z0-9_.:-])exception=([^\s;,()]*)")
LOGIN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")


def host_login(run=None):
    """The login the user's own host CLI reports (`gh api user`, the login field only), or None when it cannot be read.
    No token or other field is read, printed or kept."""
    try:
        result = (run or run_gh)("api", "user", "--jq", ".login")
    except Unknown:
        return None
    name = result.stdout.strip() if result.returncode == 0 and isinstance(result.stdout, str) else ""
    return name if LOGIN_NAME.fullmatch(name) else None


def exception_comments(comments):
    """[(comment, match)]: unedited comments whose first line is an exception marker, whoever wrote them."""
    found = []
    for comment in comments if isinstance(comments, list) else []:
        if isinstance(comment, dict) and comment.get("includesCreatedEdit") is False:
            match = EXCEPTION.fullmatch((comment.get("body") or "").split("\n", 1)[0].strip())
            if match:
                found.append((comment, match))
    return found


# The one account whose exceptions the hosted check counts (docs/specs/hosted-exceptions.md): a GitHub user ID in this
# file on the default branch. `HEAD:` names that branch whatever the pull request holds, so its own copy is never read.
OWNER_FILE = ".github/merge-check-owner"
OWNER_ID = re.compile(r"([1-9][0-9]{0,19})\n")
OWNER_QUERY = """query($owner: String!, $name: String!, $number: Int!) { repository(owner: $owner, name: $name) {
  defaultBranchRef { name }
  object(expression: "HEAD:%s") { __typename ... on Blob { byteSize text } }
  pullRequest(number: $number) { state baseRefName headRefOid comments(last: %d) { nodes {
    url body includesCreatedEdit lastEditedAt author { __typename login ... on User { databaseId } } } } } } }""" % (
    OWNER_FILE, PAGE)
EVIDENCE = re.compile(r"([1-9][0-9]{0,19}(?:,[1-9][0-9]{0,19})*):[0-9a-f]{64}")


def owner_snapshot(number, repo, read):
    """One read of OWNER_FILE on the default branch and of the pull request's comments with their authors' IDs.
    `owner` is the ID the file names, None without the file and False when the file is malformed. Any other answer
    raises Unknown."""
    owner, name = repo.split("/")[-2:]
    answer = read("api", "graphql", "-F", f"number={number}", "-f", f"owner={owner}", "-f", f"name={name}",
                  "-f", f"query={OWNER_QUERY}")
    try:
        data = json.loads(answer)
        found = data["data"]["repository"]
        pull, blob = found["pullRequest"], found["object"]
        facts = {"default": found["defaultBranchRef"]["name"], "base": pull["baseRefName"], "head": pull["headRefOid"],
                 "state": pull["state"]}
        if data.get("errors") or not all(isinstance(value, str) and value for value in facts.values()):
            raise ValueError("incomplete answer")
        named = None
        if blob is not None:
            text = blob.get("text")
            match = OWNER_ID.fullmatch(text) if isinstance(text, str) else None
            named = int(match[1]) if match and blob.get("byteSize") == len(text) else False
        comments = {cid: node for node in pull["comments"]["nodes"] if (cid := comment_id(node)) is not None}
        return {**facts, "owner": named, "comments": comments}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Unknown(f"{OWNER_FILE} and the comments' authors could not be read") from None


def same_comment(node, comment):
    """Whether the snapshot's comment is still the unedited `comment`."""
    return (isinstance(node, dict) and node.get("includesCreatedEdit") is False and node.get("lastEditedAt") is None
            and isinstance(node.get("body"), str) and node["body"] == comment.get("body")
            and login(node) == login(comment))


def mark_exceptions(pr, number, repo, read):
    """Record on each exception comment (`exceptionOwner`) whether the account OWNER_FILE names wrote it, whether that
    is required (a pull request into a default branch that holds the file) and why it did not count. It reads GitHub
    only when some comment is an exception marker and never raises: a failed read counts for nothing."""
    marked = exception_comments(pr.get("comments"))
    if not marked:
        return
    snapshot = failed = None
    try:
        snapshot = owner_snapshot(number, repo, read)
    except Unknown as error:
        failed = str(error)
    pr["exceptionSnapshot"] = snapshot
    for comment, _ in marked:
        named, required, reason = False, True, failed
        if snapshot is not None:
            node = snapshot["comments"].get(comment_id(comment))
            author = (node or {}).get("author") or {}
            if snapshot["base"] != snapshot["default"]:
                required, reason = False, "the pull request is not into the default branch"
            elif snapshot["owner"] is None:
                required, reason = False, f"the default branch has no {OWNER_FILE}"
            elif snapshot["owner"] is False:
                reason = f"{OWNER_FILE} on the default branch does not hold one GitHub user ID"
            elif not same_comment(node, comment):
                reason = "it changed while it was read"
            elif (author.get("__typename") != "User" or type(author.get("databaseId")) is not int
                  or author["databaseId"] != snapshot["owner"]):
                reason = f"its author is not the account {OWNER_FILE} names"
            else:
                named = True
        comment["exceptionOwner"] = {"named": named, "required": required, "reason": reason}


def exception_evidence(snapshot, ids):
    """`<ids>:<digest>` over the owner ID, the pull request's head, base and state, and the comments `ids`; None when
    one of them is missing or edited or the file names no account. Two equal values mean that nothing changed."""
    ids = sorted(set(ids))
    if not ids or not snapshot or not snapshot["owner"]:
        return None
    rows = [snapshot["comments"].get(cid) for cid in ids]
    if not all(row and same_comment(row, row) for row in rows):
        return None
    facts = [[snapshot[key] for key in ("owner", "default", "base", "head", "state")],
             [[cid, row["body"], row["author"]] for cid, row in zip(ids, rows)]]
    digest = hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()
    return ",".join(map(str, ids)) + ":" + digest


def exception_unchanged(evidence, number, repo, read):
    """Read GitHub again: whether `evidence` still describes it. A malformed value or a failed read is no."""
    match = EVIDENCE.fullmatch(evidence)
    if not match:
        return False
    try:
        return exception_evidence(owner_snapshot(number, repo, read), map(int, match[1].split(","))) == evidence
    except Unknown:
        return False


UNCHECKED = {"named": False, "required": True, "reason": f"the account {OWNER_FILE} names was not checked"}


def owner_exceptions(comments, owner):
    """{comment id: (kind, head, family)} of the counted exceptions: unedited comments by `owner` whose first line is
    an exception marker, also by the account OWNER_FILE names where that is required (a comment `mark_exceptions` did
    not read never counts). With no owner login, none counts."""
    if not isinstance(owner, str) or not owner:
        return {}
    return {cid: match.groups() for comment, match in exception_comments(comments)
            if login(comment) == owner and (cid := comment_id(comment)) is not None
            and ((mark := comment.get("exceptionOwner", UNCHECKED))["named"] or not mark["required"])}


def hosted_exceptions(comments):
    """The exceptions the hosted status counts: by the account OWNER_FILE names; there is no host CLI login to read."""
    return {cid: match.groups() for comment, match in exception_comments(comments)
            if comment.get("exceptionOwner", UNCHECKED)["named"] and (cid := comment_id(comment)) is not None}


def exception_refusal(comments, cid, kinds, head, reviewer, hosted=False):
    """Why comment `cid` is no counted exception for one of `kinds`, for `head` and for `reviewer`."""
    comment = next((item for item in comments if comment_id(item) == cid), None)
    if comment is None:
        return "the pull request has no such comment"
    if comment.get("includesCreatedEdit") is not False:
        return "it was edited"
    match = next((found for _, found in exception_comments([comment])), None)
    if match is None:
        return "its first line is no exception marker"
    mark = comment.get("exceptionOwner", UNCHECKED)
    if not mark["named"] and (hosted or mark["required"]):
        return mark["reason"]
    if match[1] not in kinds:
        return f"it names kind {match[1]}"
    if match[2] != head:
        return f"it names head {match[2][:12]}"
    if match[3] != reviewer:
        return f"it names reviewer {match[3]}"
    return "its author is not that login, or the login could not be read"


def counted_exceptions(comments, read_login=None):
    """`owner_exceptions` with the host CLI's login, read only when some comment is an exception marker."""
    if not exception_comments(comments):
        return {}
    return owner_exceptions(comments, (read_login or host_login)())


def exception_field(second):
    """(comment id or None, problem or None) of the `exception=` field on a marker's second line."""
    fields = EXCEPTION_FIELD.findall(second) if isinstance(second, str) else []
    if not fields:
        return None, None
    if len(fields) > 1 or not re.fullmatch(r"[1-9][0-9]{0,19}", fields[0]):
        return None, "its exception= field is malformed or repeated"
    return int(fields[0]), None


PART_FIELD = re.compile(r"(?<![\w.-])part=([^\s;,()]*)")


def review_part(second, kind):
    """(index, total) for a code or security part, or None for a whole review."""
    fields = PART_FIELD.findall(second)
    if not fields:
        return None
    match = re.fullmatch(r"([1-9][0-9]?)/([1-9][0-9]?)", fields[0]) if len(fields) == 1 else None
    if kind not in ("code", "security") or match is None or int(match[1]) > int(match[2]):
        raise ValueError("part= must name one code or security review part as i/n, with 1 <= i <= n <= 99")
    return int(match[1]), int(match[2])


COUNT_LINE = re.compile(r"<!-- fnl-review-blocking ([1-9][0-9]?) -->")
COUNT_ANY = re.compile(r"<!--\s*fnl-review-blocking\b")
BLOCKER_ITEM = re.compile(r"- B([1-9][0-9]?): \S.*")
LIST_ITEM = re.compile(r"([-*+]|[0-9]+[.)])( *)$|([-*+]|[0-9]+[.)])( +)")
UNRESOLVED = ("not fixed", "partly fixed")
STATUSES = ("fixed", "not fixed", "partly fixed", "does not hold")
SEVERITIES = ("Critical", "High", "Medium", "Low")
DISPOSITIONS = ("blocking", "deferrable")
RULING_ID = r"- ([1-9][0-9]{0,19})#B([1-9][0-9]?)"
RULING = re.compile(rf"{RULING_ID}: ({'|'.join(STATUSES)}); ({'|'.join(SEVERITIES)}); ({'|'.join(DISPOSITIONS)}); (\S.*)")
RECONCILE = re.compile(r"<!-- fnl-review-reconcile source=([1-9][0-9]{0,19}) blocking=([1-9][0-9]?) -->")
RECONCILE_ITEM = re.compile(r"- B([1-9][0-9]?): \S.*")
HEADING = re.compile(r" {0,3}(#{1,3})(?: |$)")
# A marker comment's own number, from the comment URL GitHub returns; it ties the marker to its dispatch.
COMMENT_URL = re.compile(r"https://github\.com/[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}/pull/[1-9][0-9]{0,9}"
                         r"#issuecomment-([1-9][0-9]{0,19})")


def comment_id(comment):
    url = comment.get("url")
    match = COMMENT_URL.fullmatch(url) if isinstance(url, str) else None
    return int(match[1]) if match else None


def body_lines(body):
    return [line.rstrip("\r") for line in (body or "").split("\n")]


def list_item(line):
    """(indent, content column) of a Markdown list item line, tabs expanded to 4-column stops; None for any other line."""
    text = line.expandtabs(4)
    rest = text.lstrip(" ")
    match = LIST_ITEM.match(rest)
    if not match:
        return None
    indent = len(text) - len(rest)
    mark, spaces = (match[1], match[2]) if match[1] else (match[3], match[4])
    return indent, indent + len(mark) + (len(spaces) if 1 <= len(spaces) <= 4 else 1)


def section(body, title):
    return [item for _, item in numbered_section(body, title)]


def numbered_section(body, title):
    """(line number below its heading, item) for the top-level list items under every heading `title` (up to 3 leading spaces), up to the next heading of level
    1-3, each as written: any item indented less than 4 columns and less than the open top-level item's content, so
    leading spaces or a tab cannot hide a visible entry while nested explanation stays out (security review B3 of
    PR 530)."""
    items, inside, column, blank, number = [], False, None, False, 0
    for line in body_lines(body):
        number += 1
        if HEADING.match(line):
            inside, column, number = line.strip() == title, None, 0
        elif inside:
            item = list_item(line)
            indent = len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip(" "))
            if item and item[0] <= 3 and (column is None or item[0] < column):
                items.append((number, line.rstrip()))
                column = item[1]
            elif not item and line.strip() and blank and column is not None and indent < column:
                column = None
            blank = not line.strip()
    return items


def blocker_ids(body):
    """The `B<k>` numbers listed under `### Blocking findings`, in order; None when any item there is not a numbered,
    non-empty finding."""
    found = []
    for item in section(body, "### Blocking findings"):
        match = BLOCKER_ITEM.fullmatch(item)
        if not match:
            return None
        found.append(int(match[1]))
    return found


def blocking_count(verdict, body):
    """A report's blocking count: 0 for a well-formed APPROVE, n for a REWORK whose count line and ids `B1..Bn` agree,
    None (unknown) otherwise."""
    lines, ids = body_lines(body), blocker_ids(body)
    if verdict == "APPROVE":
        return 0 if ids == [] and not any(COUNT_ANY.search(line) for line in lines) else None
    match = COUNT_LINE.fullmatch(lines[2]) if len(lines) > 2 else None
    if not match or ids is None or sorted(ids) != list(range(1, int(match[1]) + 1)):
        return None
    return int(match[1])


def structure_problem(verdict, body):
    """None for a well-formed report, else a fixed reason naming the rule (never body text)."""
    if blocking_count(verdict, body) is not None:
        return None
    if verdict == "APPROVE":
        return "an APPROVE carries no blocking count line and no B<k> blocker ids"
    return ("a REWORK needs `<!-- fnl-review-blocking <n> -->` as its third line and exactly B1..Bn under "
            "`### Blocking findings`")


def rulings(body):
    """{(source comment id, k): (ruling, severity, disposition)} under `### Earlier findings`; None when an item there
    is malformed or an id repeats."""
    found = {}
    for item in section(body, "### Earlier findings"):
        match = RULING.fullmatch(item)
        if not match:
            return None
        key = (int(match[1]), int(match[2]))
        if key in found:
            return None
        found[key] = (match[3], match[4], match[5])
    return found


def ruling_faults(body):
    """([fault], {readable id}) for the items under `### Earlier findings` that `rulings` cannot read. A fault names the
    id, else the line below the heading, and the wrong fields, never the report's text."""
    faults, named = [], set()
    for number, item in numbered_section(body, "### Earlier findings"):
        match = re.match(RULING_ID + r"(?![0-9])", item)
        if not match:
            faults.append(f"line {number} (wrong id)")
            continue
        key, label = (int(match[1]), int(match[2])), f"{match[1]}#B{match[2]}"
        if key in named:
            faults.append(f"{label} repeated")
        named.add(key)
        if RULING.fullmatch(item):
            continue
        rest = item[match.end():]
        if not rest.startswith(": "):
            faults.append(f"{label} (wrong id)")
            continue
        parts = rest[1:].split(";", 3) + [""] * 3
        wrong = [name for name, words, part in zip(("status", "severity", "disposition"),
                                                   (STATUSES, SEVERITIES, DISPOSITIONS), parts)
                 if part not in {f" {word}" for word in words}]
        if not re.match(r" \S", parts[3]):
            wrong.append("evidence")
        faults.append(f"{label} (wrong {', '.join(wrong)})")
    return faults, named


def rulings_problem(body, head, state, verdict="REWORK"):
    """None when the report at `head` rules exactly the open ids of `state` (`kind_state`), each line valid,
    `does not hold` only for a source at the same head and, for an `APPROVE`, no id left blocking; else a reason
    with only validated ids from the report or its history."""
    if state["unresolved"]:
        return "an earlier REWORK of this kind has no readable blocker ids; the owner must reconcile it first"
    found = rulings(body)
    faults, named = ruling_faults(body) if found is None else ([], found.keys())
    expected = state["open"].keys()
    if faults or named != expected:
        reason = ("an item under `### Earlier findings` is malformed or repeated: " + "; ".join(faults) if faults else
                  "the rulings under `### Earlier findings` are not exactly the open earlier ids")
        for label, ids in (("missing", expected - named), ("extra", named - expected)):
            if ids:
                reason += f"; {label}: " + ", ".join(f"{cid}#B{k}" for cid, k in sorted(ids))
        return reason
    if any(ruling == "does not hold" and state["open"][key] != head for key, (ruling, _, _) in found.items()):
        return "`does not hold` is allowed only on a same-head retry"
    if understated(verdict, body, found):
        return "a REWORK numbers fewer blockers than the earlier findings it leaves blocking"
    if verdict == "APPROVE" and still_blocking(found):
        return "an APPROVE leaves an earlier finding `not fixed` or `partly fixed` and blocking"
    return None


def still_blocking(found):
    """The ruled ids a report leaves open: `not fixed` or `partly fixed` with a blocking disposition (5.3)."""
    return {key for key, (ruling, _, disposition) in found.items()
            if ruling in UNRESOLVED and disposition == "blocking"}


def understated(verdict, body, found=None):
    """Whether a well-formed REWORK numbers fewer blockers than the earlier findings it rules still blocking, which
    4.3 counts among its `B1..Bn` (security review B2 of PR 530)."""
    count = blocking_count(verdict, body) if verdict == "REWORK" else None
    found = rulings(body) if found is None else found
    return count is not None and found is not None and len(still_blocking(found)) > count


def reconciliations(comments, can_write):
    """{source comment id: ([B numbers] or None (ambiguous or malformed), position)} from the owner's unedited
    reconcile comments, `position` being the first one's (creation time, comment index) as `reports` orders comments;
    a writer without the owner's role reconciles nothing (`owner_check`). Two enumerations that assign any id a
    different finding are ambiguous (security review B4 of PR 530)."""
    found, assigned, is_owner = {}, {}, owner_check(can_write)
    for index, comment in enumerate(comments):
        lines = body_lines(comment.get("body"))
        match = RECONCILE.fullmatch(lines[0])
        if not match or comment.get("includesCreatedEdit") is not False or not is_owner(login(comment)):
            continue
        source, count = int(match[1]), int(match[2])
        items = [line.rstrip() for line in lines[1:] if line.startswith("- ")]
        numbers = [int(m[1]) for item in items if (m := RECONCILE_ITEM.fullmatch(item))]
        ids = numbers if len(numbers) == len(items) and sorted(numbers) == list(range(1, count + 1)) else None
        assignment = sorted(items) if ids is not None else None
        position = (comment.get("createdAt") or "", index)
        if source in found:
            if assigned[source] != assignment:
                ids = None
            position = min(position, found[source][1])
        found[source] = (ids, position)
        assigned[source] = assignment if ids is not None else ()
    return found


def reports(comments, can_write, kind):
    """Counted reports of one marker kind ordered by creation time, then comment order, as `attempts` orders them:
    [{index, cid, head, verdict, created, body, count}]."""
    found = []
    for index, comment in enumerate(comments):
        match = comment_marker(comment)
        if not match or match[1] != kind or not can_write(login(comment)):
            continue
        body = comment.get("body") or ""
        try:
            part = review_part((body_lines(body) + [""])[1], kind)
        except ValueError:
            if match[3] == "APPROVE":
                continue
            part = None
        found.append({"index": index, "kind": kind, "cid": comment_id(comment), "head": match[2], "verdict": match[3],
                      "created": comment.get("createdAt") or "", "body": body,
                      "count": blocking_count(match[3], body), **({"part": part} if part else {})})
    return sorted(found, key=lambda report: (report["created"], report["index"]))


def apply_reconciliations(state, reconciled, before=None):
    """Open the ids of each unresolved source whose unambiguous enumeration was posted before `before` (a report's
    (creation time, comment index); None: any), so an enumeration counts only for reports after it (code and security
    review B1 of PR 530: it names what must be ruled on, never a ruling an earlier report made)."""
    for cid, head in list(state["unresolved"].items()):
        ids, position = reconciled.get(cid, (None, None))
        if ids is not None and (before is None or position < before):
            del state["unresolved"][cid]
            state["open"].update({(cid, k): head for k in ids})


def admitted(eligible, report, kind):
    """Whether `eligible(report, literal kind, head)` lets the report count: True, or "pending" (no dispatch recorded
    yet) for a REWORK, which keeps blocking. Without `eligible`, every report is admitted."""
    answer = True if eligible is None else eligible(report, kind, report["head"])
    return answer is True or (answer == "pending" and report["verdict"] == "REWORK")


def part_state(state, reports, head, part):
    """A part rules on its own retries and earlier heads. Its siblings' findings stay open."""
    if part is None:
        return state
    siblings = {report["cid"] for report in reports if report["head"] == head and report.get("part")
                and report["part"] != part and report["cid"] is not None}
    return {"open": {key: source for key, source in state["open"].items() if key[0] not in siblings},
            "unresolved": {cid: source for cid, source in state["unresolved"].items() if cid not in siblings}}


def kind_history(comments, can_write, kind, reconciled=None, eligible=None):
    """Walk one marker kind's counted reports in creation order (`reports`). Each report gets `counted` (an APPROVE only when its
    structure is valid and its rulings retire exactly the open ids) and `ids` it opened; returns (reports, final
    state). State: {"open": {(cid, k): source head}, "unresolved": {cid: source head}}. An owner's enumeration takes
    effect at its own place in that order (`apply_reconciliations`). A report `eligible` refuses (`admitted`) gets
    `counted` False and `refused` True and opens or retires nothing (owner decision, 11/12/2026)."""
    reconciled = reconciliations(comments, can_write) if reconciled is None else reconciled
    state = {"open": {}, "unresolved": {}}
    found = reports(comments, can_write, kind)
    for report in found:
        apply_reconciliations(state, reconciled, (report["created"], report["index"]))
        scope = part_state(state, found, report["head"], report.get("part"))
        matched = rulings_problem(report["body"], report["head"], scope, report["verdict"]) is None
        if report["verdict"] == "APPROVE":
            matched = matched and report["count"] == 0
        report["ruled"] = matched and report["count"] is not None
        report["counted"] = report["verdict"] == "REWORK" or matched
        if report["counted"] and not admitted(eligible, report, kind):
            report["counted"], report["refused"] = False, True
            continue
        if matched:
            kept = still_blocking(rulings(report["body"]))
            state["open"] = {key: head for key, head in state["open"].items() if key not in scope["open"] or key in kept}
        if report["verdict"] != "REWORK":
            continue
        cid = report["cid"]
        if report["count"] is not None and cid is not None:
            state["open"].update({(cid, k): report["head"] for k in range(1, report["count"] + 1)})
        else:
            state["unresolved"][cid] = report["head"]
        if understated("REWORK", report["body"]):
            report["count"] = None  # its B1..Bn stay open, but the stop rule sees an unknown count
    apply_reconciliations(state, reconciled)
    return found, state


def kind_state(comments, can_write, kind, eligible=None):
    """The open ids and unresolved sources a new report of marker kind `kind` must rule on now."""
    return kind_history(comments, can_write, kind, eligible=eligible)[1]


def report_problem(body, comments, can_write, eligible=None):
    """Why posting `body` (marker first line) on a pull request with `comments` breaks the round rules, or None."""
    lines = body_lines(body)
    match = MARKER.fullmatch(lines[0])
    if not match:
        return "the first line is not a review marker"
    problem = structure_problem(match[3], body)
    if problem:
        return problem
    part = review_part((lines + [""])[1], match[1])
    reports, state = kind_history(comments, can_write, match[1], eligible=eligible)
    return rulings_problem(body, match[2], part_state(state, reports, match[2], part), match[3])


def uncounted_approvals(comments, can_write, eligible=None):
    """Indexes into `comments` of eligible APPROVE markers that do not count: malformed, or not ruling exactly the
    open ids of their marker kind at their position."""
    reconciled = reconciliations(comments, can_write)
    skipped = set()
    for kind in ("code", "security", "docs", "ui"):
        found, _ = kind_history(comments, can_write, kind, reconciled, eligible)
        skipped.update(report["index"] for report in found if not report["counted"])
    return skipped


def code_serves_docs(state):
    """Whether code markers decide the docs kind: only while docs has no open or unresolved earlier finding, the rule
    `candidates` applies (docs/specs/review-rounds.md 3.1)."""
    return not state["open"] and not state["unresolved"]


def attempts(comments, can_write, kind, eligible=None):
    """Counted attempts of a review kind (docs: docs markers, and code markers when `code_serves_docs`), ordered by
    creation time then comment order: [{kind, cid, head, verdict, created, count}] with count None when unknown."""
    reconciled = reconciliations(comments, can_write)
    found, marker_kinds = [], (kind,)
    if kind == "docs":
        docs, state = kind_history(comments, can_write, "docs", reconciled, eligible)
        found.extend(report for report in docs if report["counted"])
        marker_kinds = ("code",) if code_serves_docs(state) else ()
    for marker_kind in marker_kinds:
        found.extend(report for report in kind_history(comments, can_write, marker_kind, reconciled, eligible)[0]
                     if report["counted"])
    return sorted(found, key=lambda report: (report["created"], report["index"]))


def candidates(comments, can_write, kind, heads, eligible=None, walk=None):
    """(kept, refused): every counted report that may decide `kind` at a head in `heads` (newest first), each a copy
    with `steps`, its head's place in `heads`, filtered by every eligibility rule before any choice (owner decisions,
    11/12/2026). Counted means a writer's marker whose structure and rulings hold (`kind_history`); for docs, code
    markers join while code may serve docs (`code_serves_docs`), each keeping its literal `kind`. A marker that names an
    owner exception is refused at a carried head. `eligible(report, literal kind, head)` answers True, False or
    "pending" (no dispatch recorded yet); a pending REWORK is kept and blocks, a pending or ineligible APPROVE and an
    ineligible REWORK are refused, so none displaces, retires or stops the carry of an eligible one. `walk` (default
    `eligible`) filters inside the history walk (`kind_history`), so a refused report opens and retires nothing, the
    docs state that admits code markers included; a different `eligible` then filters only the choice."""
    walk = eligible if walk is None else walk
    reconciled = reconciliations(comments, can_write)
    history, state = kind_history(comments, can_write, kind, reconciled, walk)
    found = [report for report in history if report["counted"] or report.get("refused")]
    # Whether code serves docs is part of the choice: a docs REWORK `eligible` refuses keeps no code marker out
    # (security review B1 of PR 552, round 5), though the walk lets it open ids.
    served = state if walk is eligible or kind != "docs" else kind_history(
        comments, can_write, "docs", reconciled, eligible)[1]
    if kind == "docs" and code_serves_docs(served):
        found += [report for report in kind_history(comments, can_write, "code", reconciled, walk)[0]
                  if report["counted"] or report.get("refused")]
    place = {}
    for steps, head in enumerate(heads):
        place.setdefault(head, steps)
    order = ("docs", "code", "security", "ui")  # on a full tie the docs marker decides, then comment order
    kept, refused = [], []
    for report in sorted(found, key=lambda item: (order.index(item["kind"]), item["index"])):
        if report["head"] not in place:
            continue
        report = {**report, "steps": place[report["head"]]}
        if report["steps"] and report.get("part"):
            continue  # A part counts only at the exact head it reviewed.
        second = (body_lines(report["body"]) + [""])[1]
        if report["steps"] and exception_field(second) != (None, None):
            keep = False  # an owner exception counts only at its own head (docs/specs/review-scope.md D1 rule 5)
        else:
            keep = not report.get("refused") and (walk is eligible or admitted(eligible, report, report["kind"]))
        if keep:
            kept.append(report)
        else:
            refused.append(report)
    return kept, refused


def latest(found):
    """The report that decides among `found`: the newest head (fewest `steps`) with one decides, any REWORK there
    included (docs/specs/review-carry.md); there the latest by creation time, a REWORK winning a tie and otherwise the
    first in `candidates` order. None when `found` is empty."""
    if not found:
        return None
    steps = min(report["steps"] for report in found)
    return max((report for report in found if report["steps"] == steps),
               key=lambda report: (report["created"], report["verdict"] == "REWORK"))


def latest_review(found):
    """Select the latest report, keeping an unfinished split ahead of a whole approval at the same head."""
    chosen = latest(found)
    if chosen is None or chosen["verdict"] != "APPROVE" or chosen.get("part", (1, 1))[1] > 1:
        return chosen
    split = [report for report in found if report["head"] == chosen["head"] and report["kind"] == chosen["kind"]
             and report.get("part", (1, 1))[1] > 1]
    previous = latest(split)
    if previous is not None:
        total = previous["part"][1]
        for index in range(1, total + 1):
            slot = latest([report for report in split if report["part"] == (index, total)])
            if slot is None or slot["verdict"] != "APPROVE":
                return previous
    return chosen


def decide(comments, can_write, kind, heads, eligible=None, walk=None):
    """The report that decides `kind` over `heads` (newest first): the latest of `candidates`' kept reports, with
    `survived` True; when none survives, the latest refused one with `survived` False, so its refusal is reported as
    before. None when no counted report names a head in `heads`. Without `eligible`, every report is eligible."""
    kept, refused = candidates(comments, can_write, kind, heads, eligible, walk)
    chosen = latest_review(kept)
    if chosen is not None:
        return {**chosen, "survived": True}
    chosen = latest_review(refused)
    return None if chosen is None else {**chosen, "survived": False}


def review_rounds(comments, can_write, kind):
    """The distinct reviewed heads of a kind, in order of their first attempt; a head only carried to is none."""
    return list(dict.fromkeys(report["head"] for report in attempts(comments, can_write, kind)))


def stops(comments, can_write, kind):
    """Every stop checkpoint of a kind in attempt order: [{checkpoint, head, previous: (ordinal, count),
    current: (ordinal, count)}], ordinals 1-based within the kind and counts None when unknown."""
    found, seen = [], {}
    history = attempts(comments, can_write, kind)
    for index, current in enumerate(history):
        seen[current["head"]] = seen.get(current["head"], 0) + 1
        if not index:
            continue
        previous = history[index - 1]
        both = previous["verdict"] == current["verdict"] == "REWORK"
        stalled = both and (previous["count"] is None or current["count"] is None
                            or current["count"] >= previous["count"])
        if stalled or (current["verdict"] == "REWORK" and seen[current["head"]] >= 3):
            found.append({"checkpoint": f"{kind}:{current['cid']}", "head": current["head"],
                          "previous": (index, previous["count"]), "current": (index + 1, current["count"])})
    return found


def due_stops(comments, can_write, kind, head):
    """The stops of a kind whose checkpoint head is `head`, in attempt order; a new head clears them."""
    return [stop for stop in stops(comments, can_write, kind) if stop["head"] == head]


def stop_line(kind, stop):
    def count(value):
        return "unknown" if value is None else str(value)
    (p, pc), (i, ic) = stop["previous"], stop["current"]
    return (f"stop due: {kind} attempt {p} {count(pc)} blocking, attempt {i} {count(ic)} blocking "
            f"checkpoint={stop['checkpoint']}")


def rework_rounds(comments, can_write):
    """Count each head with an eligible REWORK marker once, across all review kinds."""
    return len({match[2] for comment in comments if (match := comment_marker(comment))
                and match[3] == "REWORK" and can_write(login(comment))})
