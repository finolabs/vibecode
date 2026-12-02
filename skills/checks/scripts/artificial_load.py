"""Match the artificial-load command forms listed in the heavy-job spec."""
import os
import re
import shlex

SHELLS = {'bash', 'sh', 'zsh'}
EVALUATORS = SHELLS | {'node', 'python', 'python3', 'perl', 'ruby'}
STRESS_TOOLS = {'stress', 'stress-ng', 'yes', 'cpuburn'}
BUSY_LOOP = re.compile(
    r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|'''
    r'''(?P<loop>\bwhile\s*(?:\(\s*true\s*\)|\s+true\s*:|\s+:(?=\s|;|$))|\bfor\s*\(\s*;\s*;\s*\))''', re.I)
SEQ_SUBSTITUTION = re.compile(r'\$\(\s*(?:[./\w-]+/)?seq[ \t]+([0-9]+)\s*\)')
SEQ_LOOP = re.compile(
    r'for[ \t]+[A-Za-z_][A-Za-z0-9_]*[ \t]+in[ \t]+'
    + SEQ_SUBSTITUTION.pattern + r'[ \t]*[;\n]\s*do\s+([^;\n]+)[;\n]\s*done')
XARGS_REPEAT = r'(?:-I[ \t]*\{\}|-[nL][ \t]*1)'
XARGS_PARALLEL = r'(?:-P[ \t]*[0-9]+[ \t]+)?'
SEQ_PIPE = re.compile(
    r'(?:[./\w-]+/)?seq[ \t]+([0-9]+)\s*\|\s*(?:[./\w-]+/)?xargs\s+'
    + XARGS_PARALLEL + XARGS_REPEAT + r'[ \t]+' + XARGS_PARALLEL + r'([^;\n]+)')
TEST_SUBCOMMANDS = {'cargo', 'go', 'make', 'npm', 'playwright', 'pnpm', 'yarn'}


def repeated_tests(command):
    """A literal seq loop or xargs pipeline that repeats a recognizable test command more than ten times."""
    match = SEQ_LOOP.fullmatch(command.strip()) or SEQ_PIPE.fullmatch(command.strip())
    if not match or re.search(r'[#\\\x60|&<>()]', match[2]):
        return False
    count = match[1].lstrip('0')
    if len(count) < 2 or (len(count) == 2 and count <= '10'):
        return False
    try:
        words = shlex.split(match[2])
    except ValueError:
        return False
    if not words:
        return False
    name, *args = words
    name = os.path.basename(name)
    return (name in {'pytest', 'unittest', 'test.sh'}
            or (name in {'python', 'python3'} and args[:1] == ['-m'] and args[1:2] in (['unittest'], ['pytest']))
            or (name in TEST_SUBCOMMANDS and args[:1] == ['test'])
            or (name == 'npx' and args[:2] == ['playwright', 'test']))


def artificial_load(words):
    """Inspect the program word and inline code. A program file or module ends interpreter option parsing."""
    if not words:
        return False
    name, *args = words
    name = os.path.basename(name)
    if name in STRESS_TOOLS:
        return True
    if name not in EVALUATORS:
        return False
    for index, flag in enumerate(args):
        if flag in {'--', '-m', '-'} or not flag.startswith('-'):
            break
        if flag in {'-e', '-c', '--eval'}:
            code = args[index + 1] if index + 1 < len(args) else ''
        elif flag.startswith('--eval='):
            code = flag[len('--eval='):]
        else:
            continue
        return (any(match['loop'] for match in BUSY_LOOP.finditer(code))
                or (name in SHELLS and repeated_tests(code)))
    return False
