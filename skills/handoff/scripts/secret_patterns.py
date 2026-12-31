"""Rule 4 thresholds and locatable spans, shared by brief lint and log scanning."""
import re
import unicodedata
from bisect import bisect_right
from array import array
from collections import Counter
from datetime import datetime

MAX_BYTES = 8 * 1024 * 1024
NAME = re.compile(r'^[A-Z][A-Z0-9_]{0,63}$')
# Split the literals so the scanner's own source does not resemble a key or token.
SENSITIVE = re.compile(r'KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|SESSIONID|SESSID|_OTP$|'
                       r'(?:^|_)(?:PASS|PASSWD|PASSPHRASE|AUTH|COOKIE|COOKIES|SESSION|PRIVATE)(?:_|$)', re.I)
ANSI = re.compile(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))')
NON_ASCII = re.compile(r'[^\x00-\x7f]')
# Shown as nothing, yet outside category Cf: the combining grapheme joiner, the Hangul fillers, two Khmer vowels
# and variation selectors.
INVISIBLE = frozenset(map(chr, (0x034f, 0x115f, 0x1160, 0x3164, 0xffa0, 0x17b4, 0x17b5, 0x180b, 0x180c, 0x180d, 0x180f,
                                *range(0xfe00, 0xfe10), *range(0xe0100, 0xe01f0))))
NEWLINE = re.compile(r'\n')
TOKEN = r'[A-Za-z0-9+/_=.-]'
PREFIX = re.compile(r'(?:sk-ant-|sk-|sk_live_|sk_test_|ghp_|gho_|ghu_|ghs_|github_pat_|glpat-|xoxb-|xoxp-|npm_|AKIA|ASIA|AIza)' + TOKEN + r'{16,}')
# A path or run name, not a key: a letter of the same word comes before `sk-` and only short groups follow. A longer
# group, or one that mixes upper case with digits, keeps the finding.
GROUP = re.compile(r'[A-Z][a-z]{1,15}|[a-z]{1,15}|[A-Z]{1,10}|[a-z0-9]{1,10}|[0-9]{1,14}')
SEPARATORS = re.compile(r'[-._/]+')
# The names npm gives every script, with a value too plain to be a key.
NPM = re.compile(r'npm_(?:config|package|lifecycle)(?P<name>(?:_[a-z]{1,20}){1,6})(?:\\?["\'])?[ \t]*[=:][ \t]*'
                 r'(?:\\?["\'])?(?:true|false|(?P<number>[0-9]{1,8})(?:\.[0-9]{1,8}){0,2})(?=\.?(?!' + TOKEN + r'))')
BEARER = re.compile(r'Authorization[ \t]*:[ \t]*Bearer[ \t]+' + TOKEN + r'{16,}', re.I)
SECRET_NAME = re.compile(r'(?:[A-F0-9]{20,}|[A-Z2-7]{20,})')
MAX_MATCHES = 1000
MAX_PAIRS = 250000
# Fixed header windows bound work at each marker on hostile single-line input.
PRIVATE = re.compile('-----' r'BEGIN[^\r\n]{0,80}?PRIVATE KEY[^\r\n]{0,80}?-----')
# What may follow a header: a first body line at once (`LEADIN`), an armor field, or a full-width line close by.
WINDOW = 400
LEADIN = re.compile(r'(?:\\+[nrt]|[0-9]{1,6}(?=[\s:|.)\\])|[^A-Za-z0-9/=])*')
BREAK = re.compile(r'[\r\n]|\\+[nr]')
ARMOR = re.compile(r'(?:Proc-Type|DEK-Info):')
RUN = re.compile(r'[A-Za-z0-9+/=]{16,}')
WIDE = re.compile(r'[A-Za-z0-9+/=]{41,}')
LAST = re.compile(r'[A-Za-z0-9+/=]+(?:\s|\\+[nrt]|["\',+])*(?:-----' r'END|\Z)')
PRIVATE_END = re.compile('-----' r'END[^\r\n]{0,80}?PRIVATE KEY[^\r\n]{0,80}?-----')
# Keep the complete candidate name, so an attacker cannot cause a valid suffix to be printed.
PAIR = re.compile(r'''(?<![^\s=:,'"{}\[\]])(?P<quote>['"]?)(?P<name>[^\s=:,'"{}\[\]]+)(?P=quote)[ \t]*[=:][ \t]*(?:"(?P<double>(?:\\.|[^"\\\r\n])*)"|'(?P<single>(?:\\.|[^'\\\r\n])*)'|(?P<bare>[^\s,}\]'" ]*))''')


UUID = re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')
ISO_TIMESTAMP = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'
                           r'(?:[.,][0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})')


def known_log_metadata(name, value):
    if name == 'session_id':
        return UUID.fullmatch(value) is not None
    if name != 'credential_expires_at' or ISO_TIMESTAMP.fullmatch(value) is None:
        return False
    try:
        datetime.fromisoformat(value.removesuffix('Z') + ('+00:00' if value.endswith('Z') else ''))
    except ValueError:
        return False
    return True


def value_group(match):
    return next(group for group in ('double', 'single', 'bare') if match[group] is not None)

DUMP_MIN = 10
DUMP_LINES = 200
# Only skip clear source forms. Compact NAME=value and structured pairs remain dump candidates.
SOURCE_CONSTANT = re.compile(
    r'^[ \t]*(?:const[ \t]+(?P<declared>[A-Z][A-Z0-9_]*)[ \t]*=[ \t]*[+-]?[0-9]+[ \t]*;'
    r'|(?P<spaced>[A-Z][A-Z0-9_]*)[ \t]+=[ \t]+[+-]?[0-9]+)[ \t]*\r?$', re.M)


def normalized(text):
    """Strip ANSI while retaining an index back to every original character."""
    chunks, offsets, pos = [], array('I'), 0
    for match in ANSI.finditer(text):
        chunks.append(text[pos:match.start()])
        offsets.extend(range(pos, match.start()))
        pos = match.end()
    chunks.append(text[pos:])
    offsets.extend(range(pos, len(text)))
    return ''.join(chunks), offsets


def without_format(text, offsets):
    """Remove format characters and the others shown as nothing, and carry forward the raw offsets."""
    chunks, mapped, pos = [], array('I'), 0
    for match in NON_ASCII.finditer(text):
        if match[0] in INVISIBLE or unicodedata.category(match[0]) == 'Cf':
            chunks.append(text[pos:match.start()])
            mapped.extend(offsets[pos:match.start()])
            pos = match.end()
    if not pos:
        return text, offsets
    chunks.append(text[pos:])
    mapped.extend(offsets[pos:])
    return ''.join(chunks), mapped


def safe_name(name):
    return name if NAME.fullmatch(name) and not PREFIX.search(name) and not SECRET_NAME.fullmatch(name) else None


def short_groups(text):
    return all(not group or GROUP.fullmatch(group) for group in SEPARATORS.split(text))


def plain_words(text, match):
    """True for a match of `PREFIX` that is a public npm setting, or a path or run name such as a task folder."""
    start = match.start()
    if match[0].startswith('npm_'):
        public = NPM.match(text, start)
        # A number under a name such as `_password` may be the secret itself.
        return public is not None and not (public['number'] and SENSITIVE.search(public['name']))
    before = text[max(0, start - 2):start]
    return (match[0].startswith('sk-') and before[-1:].isascii() and before[-1:].isalpha()
            and before[:-1] != '\\' and short_groups(match[0][3:]))


def key_body(text, start):
    """True when a key body follows the private key header that ends at `start`; in doubt, True."""
    end = start + WINDOW
    first = LEADIN.match(text, start, end).end()
    if ARMOR.match(text, first, end):
        return True
    marker = text.find('-----', start, end)  # a full-width line past the next marker belongs to that one
    runs = [RUN.match(text, first, end), *WIDE.finditer(text, start, end if marker < 0 else marker)]
    if any(run and not ('/' in run[0] and short_groups(run[0])) for run in runs):
        return True
    # A shorter line is a body only as the last one: on its own line, before the end marker or the end of the text.
    last = LAST.match(text, first, end) if BREAK.search(text, start, first) else None
    return last is not None and (last.end() < end or len(text) <= end)


class MatchLimit(Exception):
    pass


def findings(text, *, allow_format=False, log_metadata=False):
    # Skip a leading UTF-8 BOM in the raw scan; spans still address raw input.
    start = 1 if text.startswith('\ufeff') else 0
    # Unknown escapes and C1 controls always cause a refusal.
    pos = start
    for match in ANSI.finditer(text):
        if '\x1b' in text[pos:match.start()]:
            raise ValueError('unsupported escape')
        pos = match.end()
    if '\x1b' in text[pos:] or (not text.isascii() and any(
            0x80 <= ord(m[0]) <= 0x9f or (not allow_format and unicodedata.category(m[0]) == 'Cf')
            for m in NON_ASCII.finditer(text, start))):
        raise ValueError('unsupported control')
    hits, seen = [], set()
    # Lines always refer to raw input, even when an OSC contains newlines.
    newlines = [m.start() for m in NEWLINE.finditer(text)]

    def scan(clean, offsets):
        count = 0  # for each form, so scanning a second one never spends the first one's budget
        def candidate():
            nonlocal count
            count += 1
            if count >= MAX_MATCHES:
                raise MatchLimit()

        def matches(pattern):
            for match in pattern.finditer(clean):
                if pattern is PREFIX and plain_words(clean, match):
                    continue
                candidate()
                yield match

        def add(kind, start, end, name=None):
            if end <= start:
                return
            start, end = offsets[start], offsets[end - 1] + 1
            name = safe_name(name) if name else None
            identity = (kind, start, end, name)
            if identity not in seen:
                seen.add(identity)
                hits.append(dict(kind=kind, line=bisect_right(newlines, start) + 1,
                                 name=name, start=start, end=end))
        for pattern, kind in ((PREFIX, 'key'), (BEARER, 'bearer')):
            for match in matches(pattern):
                add(kind, *match.span())
        private_end = 0
        end_markers_exhausted = False
        for match in matches(PRIVATE):
            if match.start() < private_end:
                continue
            end = match.end()
            # Once the remaining text has no footer, later headers cannot have one either.
            end_match = None if end_markers_exhausted else PRIVATE_END.search(clean, end)
            end_markers_exhausted = end_match is None
            if end_match:
                end = end_match.end()
            elif key_body(clean, end):
                end = len(clean)
            add('private_key', match.start(), end)
            private_end = end
        constants = {m.start(m.lastgroup) for m in SOURCE_CONSTANT.finditer(clean)}
        named = []
        for pair_count, match in enumerate(PAIR.finditer(clean), 1):
            # A plain-pair budget is a refusal, never a whole-file secret finding.
            if pair_count > MAX_PAIRS:
                raise ValueError('pair limit')
            name = match['name']
            group = value_group(match)
            # Prefer false positives; quoted values may include spaces or punctuation.
            if (SENSITIVE.search(name) and len(match[group]) >= 16
                    and not (log_metadata and known_log_metadata(name, match[group]))):
                candidate()
                add('named_token', *match.span(group), name)
            if '_' in name and NAME.fullmatch(name) and match.start('name') not in constants:
                named.append((bisect_right(newlines, offsets[match.start()]) + 1, match))
        left, windows, names = 0, [], Counter()
        for right, (line, match) in enumerate(named):
            names[match['name']] += 1
            while line - named[left][0] >= DUMP_LINES:
                old_name = named[left][1]['name']
                names[old_name] -= 1
                if not names[old_name]:
                    del names[old_name]
                left += 1
            if len(names) >= DUMP_MIN:
                if windows and left <= windows[-1][1] + 1:
                    windows[-1] = (windows[-1][0], right)
                else:
                    windows.append((left, right))
        for index in (i for start, end in windows for i in range(start, end + 1)):
            match = named[index][1]
            candidate()
            add('environment_dump', *match.span(), match['name'])

    def scan_forms(view, offsets):
        scan(view, offsets)
        if not view.isascii():
            clean, mapped = without_format(view, offsets)
            if len(clean) != len(view):
                scan(clean, mapped)

    try:
        # Scan both forms so secrets inside OSC payloads remain detectable.
        scan_forms(text[start:], range(start, len(text)))
        if '\x1b' in text:
            clean, offsets = normalized(text)
            scan_forms(clean[start:], offsets[start:])
    except MatchLimit:
        # The unexamined tail must never reach show/redact as apparently safe text.
        return [dict(kind='match_limit', line=1, name=None, start=0, end=len(text))]
    return sorted(hits, key=lambda h: (h['line'], h['start'], h['kind']))


def redaction_spans(text, hits):
    spans = []
    for hit in hits:
        start, end = hit.get('start'), hit.get('end')
        if not isinstance(start, int) or not isinstance(end, int) or not 0 <= start < end <= len(text):
            raise ValueError('unlocatable finding')
    for start, end in sorted((h['start'], h['end']) for h in hits):
        if spans and start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(end, spans[-1][1]))
        else:
            spans.append((start, end))
    return spans


def redacted(text, hits, *, keep_lines=False):
    pieces, previous = [], 0
    for start, end in redaction_spans(text, hits):
        replacement = '[REDACTED]' + ('\n' * text.count('\n', start, end) if keep_lines else '')
        pieces.extend((text[previous:start], replacement))
        previous = end
    pieces.append(text[previous:])
    return ''.join(pieces)
