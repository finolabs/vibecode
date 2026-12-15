"""One scan for saved output, its excerpt and the output reader."""
import re

from secret_patterns import MAX_BYTES, MAX_MATCHES, findings, normalized, redacted, redaction_spans

RANDOM = re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{24,}")
HEX = re.compile(r"[a-fA-F0-9]{7,128}")
GROUPED_HEX = re.compile(r"[a-fA-F0-9]+(?:[_-][a-fA-F0-9]+)+")
RECORD_ID = re.compile(r"(?:toolu|msg)_[A-Za-z0-9]+")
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


def random_spans(text):
    for match in RANDOM.finditer(text):
        value = match[0]
        if (not DIGIT.search(value) or digest(text, *match.span())
                or GROUPED_HEX.fullmatch(value) or RECORD_ID.fullmatch(value)):
            continue
        pairs = sum(len(run[0]) - 1 for run in ALNUM.finditer(value))
        if pairs >= 18 and sum(1 for _ in CLASS_CHANGE.finditer(value)) * 10 >= pairs * 3:
            yield match.span()


def scan(text, fragments=()):
    """Return located findings or fail closed if any scan cannot finish."""
    if len(text.encode()) > MAX_BYTES:
        raise ValueError("output scan size limit")
    hits = []
    for start, end in [(0, len(text)), *fragments]:
        part = text[start:end]
        for hit in findings(part):
            if hit["kind"] == "match_limit":
                raise ValueError("output scan match limit")
            if (hit["kind"] == "named_token" and hit["name"]
                    and digest(part, hit["start"], hit["end"], hit["name"])):
                continue
            hits.append(dict(start=start + hit["start"], end=start + hit["end"]))
        if "\x1b" in part:
            clean, offsets = normalized(part)
            spans = ((offsets[left], offsets[right - 1] + 1) for left, right in random_spans(clean))
        else:
            spans = random_spans(part)
        for left, right in spans:
            hits.append(dict(start=start + left, end=start + right))
            if len(hits) >= MAX_MATCHES:
                raise ValueError("output scan match limit")
        if len(hits) >= MAX_MATCHES:
            raise ValueError("output scan match limit")
    return hits


def mask(text, hits):
    return redacted(text, hits, keep_lines=True), len(redaction_spans(text, hits))
