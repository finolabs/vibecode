"""One scan for saved output, its excerpt and the output reader."""
import re

from secret_patterns import MAX_BYTES, MAX_MATCHES, SENSITIVE, findings, normalized, redacted, redaction_spans, without_format

RANDOM = re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{24,}")
HEX = re.compile(r"[a-fA-F0-9]{7,128}")
GROUPED_HEX = re.compile(r"[a-fA-F0-9]+(?:[_-][a-fA-F0-9]+)+")
RECORD_ID = re.compile(r"(?:toolu|msg)_[A-Za-z0-9]+")
SESSION_ID = re.compile(r"local_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
NAME_BEFORE = re.compile(r"""([^\s=:,'"{}\[\]]+)['"]?[ \t]*[=:][ \t]*['"]?\Z""")
NAME_WINDOW = 256
SESSION_WORD = re.compile(r"SESSION", re.I)
ALNUM = re.compile(r"[A-Za-z0-9]+")
DIGIT = re.compile(r"[0-9]")
CLASS_CHANGE = re.compile(r"(?<=[a-z])[A-Z0-9]|(?<=[A-Z])[a-z0-9]|(?<=[0-9])[A-Za-z]")
HASH_NAME = re.compile(r"(?:^|_)(?:DIGEST|HASH|SHA[0-9]*|COMMIT)(?:_|$)")
INTEGRITY = re.compile(r"(sha1|sha256|sha384|sha512)-([A-Za-z0-9+/]+)")
INTEGRITY_LENGTH = {"sha1": 27, "sha256": 43, "sha384": 64, "sha512": 86}
TAGGED_HEX = re.compile(r"(sha1|sha256|sha384|sha512):([a-fA-F0-9]+)")
HEX_LENGTH = {"sha1": 40, "sha256": 64, "sha384": 96, "sha512": 128}


def digest(text, start, end, name=""):
    value = text[start:end].rstrip("=")
    integrity = INTEGRITY.fullmatch(value)
    tagged = TAGGED_HEX.fullmatch(value)
    return ((integrity is not None and len(integrity[2]) == INTEGRITY_LENGTH[integrity[1]])
            or (tagged is not None and len(tagged[2]) == HEX_LENGTH[tagged[1]])
            or (len(value) == 43 and text[max(0, start - 3):start] == "h1:")
            or (HEX.fullmatch(value) and (not name or HASH_NAME.search(name))))


def names_a_session(text, start):
    """Whether the name before the value at `start` is sensitive only for its word "session". An unread name is not."""
    left = max(0, start - NAME_WINDOW)
    view, offsets = normalized(text[left:start])
    match = NAME_BEFORE.search(without_format(view, offsets)[0])
    return (match is not None and (match.start() > 0 or left == 0)
            and SENSITIVE.search(SESSION_WORD.sub("", match[1])) is None)


def random_spans(text):
    for match in RANDOM.finditer(text):
        value = match[0]
        if (not DIGIT.search(value) or digest(text, *match.span())
                or GROUPED_HEX.fullmatch(value) or RECORD_ID.fullmatch(value)
                or SESSION_ID.fullmatch(value)):
            continue
        pairs = sum(len(run[0]) - 1 for run in ALNUM.finditer(value))
        if pairs >= 18 and sum(1 for _ in CLASS_CHANGE.finditer(value)) * 10 >= pairs * 3:
            yield match.span()


def located_random_spans(text):
    """Random tokens in the text without ANSI, then also without the characters shown as nothing, each span once."""
    view, offsets = normalized(text) if "\x1b" in text else (text, range(len(text)))
    forms = [(view, offsets)]
    if not view.isascii():
        clean, mapped = without_format(view, offsets)
        if len(clean) != len(view):
            forms.append((clean, mapped))
    seen = set()
    for view, offsets in forms:
        for left, right in random_spans(view):
            span = offsets[left], offsets[right - 1] + 1
            if span not in seen:
                seen.add(span)
                yield span


def scan(text, fragments=()):
    """Return located findings or fail closed if any scan cannot finish."""
    if len(text.encode()) > MAX_BYTES:
        raise ValueError("output scan size limit")
    hits = []
    for start, end in [(0, len(text)), *fragments]:
        part = text[start:end]
        for hit in findings(part, allow_format=True):
            if hit["kind"] == "match_limit":
                raise ValueError("output scan match limit")
            if (hit["kind"] == "named_token"
                    and ((SESSION_ID.fullmatch(part[hit["start"]:hit["end"]])
                          and names_a_session(part, hit["start"]))
                         or (hit["name"]
                             and digest(part, hit["start"], hit["end"], hit["name"])))):
                continue
            hits.append(dict(start=start + hit["start"], end=start + hit["end"]))
        for left, right in located_random_spans(part):
            hits.append(dict(start=start + left, end=start + right))
            if len(hits) >= MAX_MATCHES:
                raise ValueError("output scan match limit")
        if len(hits) >= MAX_MATCHES:
            raise ValueError("output scan match limit")
    return hits


def mask(text, hits):
    return redacted(text, hits, keep_lines=True), len(redaction_spans(text, hits))
