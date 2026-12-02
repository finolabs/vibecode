"""Read pull requests and their posted review markers for routing and merging."""
import json
import re
import subprocess

MARKER = re.compile(
    r"<!-- fnl-review kind=(code|security|docs|ui) head=([0-9a-f]{40}) verdict=(APPROVE|REWORK)( lane=yes)? -->"
)
PAGE = 100  # `gh pr view` returns at most this many comments or reviews
TIMEOUT = 60  # seconds for each gh call
WRITE = {"admin", "maintain", "write"}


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
    return json.loads(read("pr", "view", number, "--repo", repo, "--json", fields))


def login(node):
    return ((node or {}).get("author") or {}).get("login")


def permission(repo, who):
    """Write access for a login; GitHub's 404 means no access, any other failure is unknown."""
    result = run_gh("api", f"repos/{repo}/collaborators/{who}/permission", "--jq", ".permission")
    if result.returncode == 0:
        return result.stdout.strip() in WRITE
    if "(HTTP 404)" in result.stderr:
        return False
    raise Unknown(f"permission lookup for {who} failed: {result.stderr.strip()[:200]}")


def writer_check(repo, lookup=permission):
    cache = {}

    def can_write(who):
        if not who:
            return False
        if who not in cache:
            cache[who] = lookup(repo, who)
        return cache[who]

    return can_write


def check_review_pages(*pages):
    if any(not isinstance(page, list) for page in pages):
        raise Unknown("incomplete pull request data")
    if any(len(page) >= PAGE for page in pages):
        raise Unknown(f"{PAGE} or more comments or reviews; a later verdict may be cut off")


def comment_marker(comment):
    first = (comment.get("body") or "").split("\n", 1)[0].strip()
    return MARKER.fullmatch(first) if comment.get("includesCreatedEdit") is False else None


def rework_rounds(comments, can_write):
    """Count each head with an eligible REWORK marker once, across all review kinds."""
    return len({match[2] for comment in comments if (match := comment_marker(comment))
                and match[3] == "REWORK" and can_write(login(comment))})
