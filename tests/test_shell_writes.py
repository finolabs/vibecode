"""Test the lexical reader with synthetic paths and no shell or file writes."""

import unittest
import warnings
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import PurePosixPath
from unittest.mock import patch

from scripts import shell_writes


READ_ONLY_CASES = (
    ("sed -n '1,4p; /write/p' input", "sed -ni '1,4p' input"),
    ("sed -ne 's/e/w/p' -e '/x/{p;d;}' input", "sed -n 's/x/y/w out' input"),
    ("sed --expression='s#x#y#g' input", "sed --expression='s#x#y#e' input"),
    ("sed -n '/write/p' -- input", "sed -n '/write/W out' input"),
    ("sed -n '1p' input", "sed -n '1e touch out' input"),
    ("sed -n '1p' -- \"$file\"", "sed -f commands input"),
    ("sed -n 's/^[[:space:]]*/_/p' input", "sed -n '/x/{p;w out;}' input"),
    ("for f in a b; do head \"$f\"; done", "for f in a b; do head \"$f\" >out; done"),
    ("for f in *.txt; do head \"$f\"; done", "for f in *.txt; do rm \"$f\"; done"),
    ("for f; do cat \"$f\"; done", "for f; do cp \"$f\" out; done"),
    ("if [ -f input ]; then head input; elif test -d dir; then ls dir; else pwd; fi",
     "if [ -f input ]; then head input; else touch out; fi"),
    ("file=input; cd /work && cat \"$file\"", "file=out; cd /work && printf x >\"$file\""),
    ('cd "$folder" && cat input', 'cd "$folder" || cp input out'),
    ('if cd "$folder"; then ls; else pwd; fi', 'if cd /work; then ls; else cp input out; fi'),
    ('head "$(git rev-parse --show-toplevel)/input"', 'head "$(touch out)"'),
    ('head "`git rev-parse --show-toplevel`/input"', 'head "`touch out`"'),
    ('file=$(head source); printf "%s\\n" "$file"', 'file=$(python3 script.py); head "$file"'),
    ("printf '%s\\n' \"$(date)\"", "printf '%s\\n' \"$(cat <(touch out))\""),
    ("uptime; date -u '+%F'; sleep 0; ps -o pid; pgrep -f worker",
     "uptime; pkill -f worker"),
    ("umask -S; cut -d, -f1 input | sort -u | uniq -c | head", "umask 077"),
    ("sort -k2,2 input", "sort -uoout input"),
    ("sort -- input", "sort --compress-program=helper input"),
    ('sort -- "$file"', "sort ./$inputs"),
    ("uniq -c input", "uniq -c input output"),
    ("awk -F, '{print $1}' input", "awk '{print $1 > \"out\"}' input"),
    ("awk '$1 > 2 || $2 == 1 {print ($1 > $2)}' input", "awk '{print ($1) > \"out\"}' input"),
    ("awk 'NR < 10 {printf \"%s\\n\", $1}' input", "awk '{print $1 | \"cat >out\"}' input"),
    ("awk '{ print \"system\" }' input", "awk 'BEGIN { system(\"touch out\") }' input"),
    ("awk '/term/ {print $1}' input", "awk '/term#mark/ {system(\"touch out\")}' input"),
    ("awk 'END {print NR}' input", 'awk "$program" input'),
    ("find . -type f -name '*.md' -print", "find . -type f -delete"),
    ("find . -name '-exec' -print", "find . -exec touch out {} +"),
    ("find . -name '*.md'", "find . -name $pattern"),
    ("find . -ls", "find . -ok touch out {} \\;"),
    ("find . -print0", "find . -fprint0 out"),
    ("find . -ls", "find . -fls out"),
    ("gh pr view 42 --json title", "gh pr edit 42 --title updated"),
    ("gh pr list --state open", "gh pr checkout 42"),
    ("gh api repos/group/project/pulls --paginate -X GET", "gh api -X PATCH repos/group/project"),
    ("gh api --method=GET repos/group/project", "gh api -X GET repos/group/project -f title=new"),
    ("gh api repos/group/project", "gh api repos/group/project --input data.json"),
    ("gh api repos/group/project", "gh api graphql"),
    ("git branch --show-current; git branch --list 'topic/*'", "git branch topic"),
    ("git worktree list --porcelain", "git worktree add sibling"),
    ("git fetch --all --prune", "git fetch --update-head-ok origin"),
    ("git -C /work grep -n term", "git -C /work grep --open-files-in-pager=helper term"),
    ("git grep -h term", "git grep -h -Ohelper term"),
    ("git grep -n -- term", 'git grep "$options" term'),
    ("git diff --no-ext-diff", "git diff --output=out"),
    ("git diff --no-ext-diff", "git diff --out=out"),
    ('git -C "$folder" status', "git -C $folder status"),
    ("GIT_OPTIONAL_LOCKS=0 git status", "PATH=./tools git status"),
    ("git diff --no-ext-diff", 'git diff "$options"'),
    ("git status >/dev/null 2>&1", "git status >/dev/other"),
    ("cat <input 2>&1", "cat <>input"),
    ("cat input", "python3 script.py"),
    ("head input", "node script.js"),
)


class ShellWritesTest(unittest.TestCase):
    def read(self, command, isdir=None):
        if isdir is None:
            isdir = {"/checkout/dir", "/checkout", "/output", "/work/dir"}.__contains__
        return shell_writes.read(command, "/checkout", "/fixture-home", isdir)

    def assert_writes(self, command, *targets, opaque=False):
        result = self.read(command)
        self.assertEqual(result.targets, sorted(targets))
        self.assertEqual(result.opaque, opaque)
        if targets or opaque:
            self.assertFalse(result.harmless)
        return result

    def test_file_compile_is_a_write(self):
        for command in ("file -C -m magic", "file -bC -m magic", "file --compile -m magic"):
            with self.subTest(command=command):
                self.assertTrue(self.read(command).unlisted)
        for command in ("file -b sample.txt", "file -FC sample.txt", "file -- -C"):
            with self.subTest(command=command):
                self.assertTrue(self.read(command).harmless)

    def test_git_trace_file_is_a_write(self):
        variables = ("GIT_TRACE", "GIT_TRACE_CURL", "GIT_TRACE_FSMONITOR", "GIT_TRACE_PACK_ACCESS",
                     "GIT_TRACE_PACKET", "GIT_TRACE_PERFORMANCE", "GIT_TRACE_REFS", "GIT_TRACE_SETUP",
                     "GIT_TRACE_SHALLOW", "GIT_TRACE2", "GIT_TRACE2_EVENT", "GIT_TRACE2_PERF")
        for name in variables:
            with self.subTest(name=name):
                self.assert_writes(f"{name}=/checkout/trace.log git status", "/checkout/trace.log")
                self.assertTrue(self.read(f"{name}=1 git status").harmless)
        self.assert_writes("export GIT_TRACE=/checkout/trace.log; git status", "/checkout/trace.log")
        self.assertFalse(self.read('GIT_TRACE="$log" git status').harmless)

    def test_git_branch_ref_options_include_all_long_prefixes(self):
        for option in ('--move', '--copy', '--delete'):
            for length in range(3, len(option) + 1):
                prefix = option[:length]
                with self.subTest(prefix=prefix):
                    self.assertTrue(self.read(f'git branch {prefix} topic').changes_refs)
        for args in ('--color --list', '--show-current', '-- --delete', '-- --mov'):
            with self.subTest(args=args):
                self.assertFalse(self.read(f'git branch {args}').changes_refs)

    def test_expression_operators_are_not_redirections(self):
        for command in (
            "(( count > 5 )) && echo big",
            "if (( $(wc -l < src/a.py) > 100 )); then echo long; fi",
            "[[ a > b ]] && echo y",
            "(( a >> 2 ))",
            'echo "$((count > 5))"',
        ):
            with self.subTest(command=command):
                self.assertTrue(self.assert_writes(command).harmless)
        for command in (
            "[[ a > b ]] > out.txt",
            "(( a > 1 )) && echo x > out.txt",
        ):
            with self.subTest(command=command):
                self.assert_writes(command, "/checkout/out.txt")

    def test_expression_writes_that_need_observation(self):
        for command in (
            "(( $(echo 1 | tee out.txt) > 0 ))",
            "((echo a) > out.txt)",
        ):
            with self.subTest(command=command):
                self.assert_writes(command, opaque=True)

    def test_arithmetic_command_body_quotes_are_unreadable(self):
        for command in (
            "(( 1 ' )) ; echo hi > src/a.py ; : ' ))  # '",
            "(( 1 $' )) ; : ' ))",
            '(( value"quoted" ))',
            r"(( 1 \' ))",
        ):
            with self.subTest(command=command):
                self.assert_writes(command, opaque=True)

    def test_quoted_words_in_other_expressions_keep_their_existing_read(self):
        self.assertTrue(self.assert_writes("echo $(( 1 '2' ))").harmless)
        self.assertTrue(self.assert_writes("[[ a == 'a' ]]").harmless)

    def test_sed_bsd_and_gnu_in_place(self):
        for options in (
            "-i ''", "-i .bak", "-i", "-i.bak", "--in-place", "--in-place=.bak", "-Eni.bak",
        ):
            with self.subTest(options=options):
                self.assert_writes(f"sed {options} 's/a/b/' b.py 'a b.py'",
                                   "/checkout/a b.py", "/checkout/b.py")
        self.assert_writes("sed -i '' -e 's/a/b/' -- '-x.py'", "/checkout/-x.py")
        self.assert_writes("sed -i -fscripts/rules.sed code.py", "/checkout/code.py")
        self.assert_writes("sed -i.bak --file scripts/rules.sed code.py", "/checkout/code.py")

    def test_perl_in_place(self):
        for options in ("-pi -e", "-pi.bak -e", "-p -i -e", "-i.bak -pe"):
            with self.subTest(options=options):
                self.assert_writes(f"perl {options} 's/a/b/g' old.py", "/checkout/old.py")
        self.assert_writes("perl -i -p -- rewrite.pl source.py", "/checkout/source.py")

    def test_copy_and_move_destinations(self):
        self.assert_writes("cp -- source.py 'new name.py'", "/checkout/new name.py")
        self.assert_writes("cp -p a.py dir; cp b.py dir/", "/checkout/dir/a.py", "/checkout/dir/b.py")
        self.assert_writes("cp a.py b.py /output", "/output/a.py", "/output/b.py")
        self.assert_writes("cp -t /output a.py b.py; cp --target-directory=/output c.py",
                           "/output/a.py", "/output/b.py", "/output/c.py")
        self.assert_writes("cp -T source.py dir", "/checkout/dir")
        self.assert_writes("mv -f source.py dir/; mv dir/a.py new.py",
                           "/checkout/source.py", "/checkout/dir/source.py",
                           "/checkout/dir/a.py", "/checkout/new.py")
        self.assert_writes("cp source.py /", "/source.py")
        self.assert_writes("cp /unknown.py destination", "/checkout/destination")

    def test_install_flags_and_numeric_names(self):
        self.assert_writes("install -m 0755 -o example -g staff 0444 dir",
                           "/checkout/dir/0444")
        self.assert_writes("install -Dm644 original out.txt", "/checkout/out.txt")
        self.assert_writes("install --mode=0644 --target-directory=/output original", "/output/original")

    def test_tee_dd_redirections_and_heredocs(self):
        self.assert_writes("echo text | tee -a -- a.txt b.txt >/dev/null",
                           "/checkout/a.txt", "/checkout/b.txt")
        self.assert_writes("dd if=/input of=old.img bs=512 of=~/disk.img", "/fixture-home/disk.img")
        self.assert_writes("echo data >a; echo more >>b; git status 2>errors",
                           "/checkout/a", "/checkout/b", "/checkout/errors")
        self.assert_writes("echo data 42>fd; echo argument 2 >&other; echo data &>>all; >|forced",
                           "/checkout/fd", "/checkout/other", "/checkout/all", "/checkout/forced")
        self.assert_writes("cat <>rw <input", "/checkout/rw")
        self.assert_writes("cat >new.py <<'EOF'\ntee decoy\nEOF\nprintf x >done\n",
                           "/checkout/new.py", "/checkout/done")
        self.assert_writes("cat <<-EOF >>tabs\n\ttee decoy\n\tEOF\n", "/checkout/tabs")
        self.assert_writes("echo 'literal' > './with space'; echo data > 'x*$y'",
                           "/checkout/with space", "/checkout/x*$y")

    def test_git_and_patch(self):
        result = self.assert_writes(
            "cd /work; git -C dir -C .. -c color.ui=never apply edits.diff; "
            "patch -d ./dir -p1 < edits.diff; patch --directory=/another --strip=1 -i input.diff"
        )
        self.assertEqual(result.applies, ["/another", "/work", "/work/dir"])
        self.assertFalse(result.harmless)
        for flag in ("--check", "--stat", "--numstat", "--summary", "--dry-run"):
            with self.subTest(flag=flag):
                self.assertEqual(self.assert_writes(f"git apply {flag} edits.diff").applies, [])
        for flags in ("--cached", "--stat --apply"):
            with self.subTest(flags=flags):
                self.assertEqual(self.assert_writes(f"git apply {flags} edits.diff").applies, ["/checkout"])
        for flag in ("-C", "--dry-run", "--check", "--stat"):
            with self.subTest(flag=flag):
                self.assertEqual(self.assert_writes(f"patch -d /work {flag} -p1 < edits.diff").applies, [])
        self.assert_writes("patch -d /work --output=out -i changes.diff", "/work/out")
        result = self.assert_writes("git -C /work mv old.py dir", "/work/old.py", "/work/dir/old.py")
        self.assertTrue(result.moves)
        self.assertFalse(self.assert_writes("git mv -nv old.py new.py").moves)

    def test_python_file_apis(self):
        self.assert_writes(
            """python3 -I -c 'from pathlib import Path as P
import os, shutil
from os import replace
p = P("generated")
with open(file=p / "text.txt", mode="w") as handle:
    handle.write("data")
(p / "a.py").write_text("text")
p.joinpath("b.bin").write_bytes(b"data")
(p / "append").open("a")
shutil.copy("source.py", "dir")
shutil.copy2("source.py", "copy.py")
shutil.copyfile("source.py", "copy-file.py")
shutil.move("source.py", "moved.py")
os.rename("old.py", "new.py")
replace("left.py", "right.py")
open("edit", "r+")
open("read-only")
'""",
            "/checkout/generated/text.txt", "/checkout/generated/a.py", "/checkout/generated/b.bin",
            "/checkout/generated/append", "/checkout/dir/source.py", "/checkout/copy.py", "/checkout/copy-file.py",
            "/checkout/source.py", "/checkout/moved.py", "/checkout/old.py", "/checkout/new.py",
            "/checkout/left.py", "/checkout/right.py", "/checkout/edit",
        )

    def test_python_literal_loops_and_local_calls(self):
        self.assert_writes(
            """python3 - <<'PYTHON'
from pathlib import Path
import os, sys
def emit(folder, name, suffix=".py"):
    Path(os.path.join(folder, f"{name}{suffix}")).write_text("data")
def unused():
    Path("unused").write_text("data")
items = ["one", "two"]
for name in items:
    emit("/output", name)
emit("dir", name="three", suffix=".txt")
PYTHON""",
            "/output/one.py", "/output/two.py", "/checkout/dir/three.txt",
        )
        self.assert_writes(
            """python3 -c 'import sys; open(sys.argv[1], "w")' ./direct.py""", "/checkout/direct.py"
        )

    def test_python_assertions_preserve_literal_targets(self):
        cases = (
            (
                """p='a.py'; s=open(p).read(); assert s.count('x')==1,'x'; open(p,'w').write(s)""",
                ("/checkout/a.py",),
            ),
            (
                """def rep(p,a,b):
    s=open(p).read(); assert s.count(a)==1,(p,a); open(p,'w').write(s.replace(a,b))
rep('a.py','x','y')
rep('b.py','x','y')""",
                ("/checkout/a.py", "/checkout/b.py"),
            ),
            (
                """p='a.py'
s=open(p).read()
def r(a,b):
    global s
    assert s.count(a)==1,a
    s=s.replace(a,b)
r('x','y')
r('y','z')
open(p,'w').write(s)""",
                ("/checkout/a.py",),
            ),
        )
        for source, targets in cases:
            with self.subTest(source=source):
                self.assert_writes(f"python3 - <<'E'\n{source}\nE", *targets, opaque=True)

    def test_python_visits_control_flow_and_unknown_loop_bodies(self):
        cases = (
            ("s=open('a.py').read()\nif 'x' in s:\n    open('a.py','w').write(s)", True),
            ("try:\n    open('a.py','w').write('x')\nexcept:\n    pass", False),
            ("while more():\n    open('a.py','w').write('x')", True),
            ("for p in paths():\n    open(p,'w')\n    open('a.py','w')", True),
        )
        for source, opaque in cases:
            with self.subTest(source=source):
                self.assert_writes(f"python3 - <<'E'\n{source}\nE", "/checkout/a.py", opaque=opaque)
        self.assert_writes(
            """python3 - <<'E'
if test():
    p = 'a.py'
    open(p, 'w')
else:
    open(p + '-sibling.py', 'w')
    p = 'b.py'
    open(p, 'w')
open(p + '-merged.py', 'w')
try:
    open('body.py', 'w')
except FirstError:
    open('first.py', 'w')
except SecondError:
    open('second.py', 'w')
else:
    open('else.py', 'w')
finally:
    open('finally.py', 'w')
E""",
            "/checkout/a.py", "/checkout/b.py", "/checkout/body.py", "/checkout/first.py",
            "/checkout/second.py", "/checkout/else.py", "/checkout/finally.py", opaque=True,
        )

    def test_python_literal_dict_items_and_lambda(self):
        self.assert_writes(
            """python3 - <<'E'
for p,a in {'a.py':'x','b.py':'y'}.items(): open(p,'w').write(a)
E""",
            "/checkout/a.py", "/checkout/b.py",
        )
        self.assert_writes(
            """python3 - <<'E'
w=lambda p,s: open(p,'w').write(s)
w('a.py','x')
E""",
            "/checkout/a.py",
        )

    def test_python_walks_unsupported_expressions_and_keeps_unknown_paths_opaque(self):
        self.assert_writes(
            """python3 - <<'E'
from pathlib import Path
import os
undefined = os.getenv('OUTPUT_PATH')
open(undefined, 'w')
assert verify(Path('a.py').write_text('x'))
sink[open('b.py', 'w')] = data
result = open('c.py', 'w') if condition else open('d.py', 'w')
E
>later.py""",
            "/checkout/a.py", "/checkout/b.py", "/checkout/c.py", "/checkout/d.py",
            "/checkout/later.py", opaque=True,
        )

    def test_python_parse_warnings_are_silent_and_local(self):
        stdout, stderr = StringIO(), StringIO()
        with warnings.catch_warnings(record=True) as emitted, redirect_stdout(stdout), redirect_stderr(stderr):
            warnings.simplefilter("always")
            self.assert_writes(
                r"""python3 - <<'E'
import re
re.compile("\.")
open('a.py', 'w')
E""",
                "/checkout/a.py", opaque=True,
            )
            self.assertEqual(emitted, [])
            warnings.warn("outer filter", SyntaxWarning)
            self.assertEqual(len(emitted), 1)
        self.assertEqual((stdout.getvalue(), stderr.getvalue()), ("", ""))

    def test_python_call_and_expansion_bounds_keep_partial_targets(self):
        self.assert_writes(
            """python3 - <<'E'
def repeat(p):
    repeat(p)
    open(p, 'w')
repeat('a.py')
open('b.py', 'w')
E""",
            "/checkout/a.py", "/checkout/b.py", opaque=True,
        )
        command = """python3 - <<'E'
for a in ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']:
    for b in ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']:
        for c in ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h']:
            open(a+b+c, 'w')
E"""
        with patch.object(shell_writes, "STEP_LIMIT", 160):
            result = self.read(command)
        self.assertTrue(result.opaque)
        self.assertIn("/checkout/aaa", result.targets)
        self.assertLess(len(result.targets), 8 ** 3)

    def test_each_inline_language_and_same_call_script(self):
        cases = (
            ("python3", "-c", "from pathlib import Path; Path(\"out.py\").write_text(\"x\")", "out.py"),
            ("node", "-e", "require(\"fs\").writeFileSync(\"out.js\", \"x\")", "out.js"),
            ("ruby", "-e", "File.write(\"out.rb\", \"x\")", "out.rb"),
            ("perl", "-e", 'open my $out, ">", "out.pl"; print {$out} "x";', "out.pl"),
        )
        for executable, flag, source, target in cases:
            with self.subTest(language=executable):
                self.assert_writes(f"{executable} {flag} '{source}'", f"/checkout/{target}")
                self.assert_writes(f"{executable} - <<'CODE'\n{source}\nCODE\n", f"/checkout/{target}")
                self.assert_writes(f"cat <<'CODE' > /output/create\n{source}\nCODE\n{executable} /output/create",
                                   "/output/create", f"/checkout/{target}")
        self.assert_writes(
            """tee /output/create >/dev/null <<'CODE'
require("fs").appendFileSync("out.js", "x")
CODE
node /output/create""",
            "/output/create", "/checkout/out.js",
        )
        self.assert_writes(
            """printf '%s\\n' 'from pathlib import Path' 'Path("out").write_text("x")' > make.py
python3 make.py""",
            "/checkout/make.py", "/checkout/out",
        )
        self.assert_writes(
            """cat <<'CODE' | python3
open("piped", "w")
CODE""",
            "/checkout/piped",
        )
        self.assert_writes(
            """cat <<'CODE' > ./make
#!/usr/bin/env python3
open("from-shebang", "w")
CODE
chmod +x ./make
./make""",
            "/checkout/make", "/checkout/from-shebang",
        )
        self.assert_writes("python3 /output/existing.py /checkout/argument.py")
        self.assert_writes("./existing.py /checkout/argument.py")

    def test_other_literal_calls(self):
        self.assert_writes(
            """node --eval 'fs.copyFileSync("old", "new"); fs.rename("a", "b", cb)'""",
            "/checkout/new", "/checkout/a", "/checkout/b",
        )
        self.assert_writes("""ruby -e 'File.open "new", "wb" do |f|; end'""", "/checkout/new")
        self.assert_writes("""perl -e 'open($out, ">>new");'""", "/checkout/new")
        self.assert_writes("""perl -e 'open($out, "+<", "edit");'""", "/checkout/edit")

    def test_read_only_text_is_never_a_target(self):
        commands = (
            "echo 'cd /other; sed -i bad x.py >a.py'",
            "grep \"sed -i\" named.py",
            "git commit -m 'mv a.py b.py; >decoy.py' README.md",
            "git status 2>&1 >/dev/null",
            "grep hello 2>&1-",
            "cat <<'EOF'\ncp source decoy.py\nEOF\n",
            "grep hello <<-'EOF'\n\ttee decoy.py\n\tEOF\n",
            "git apply --check changes.diff",
            "sed -n '1p' named.py",
            """python3 -c 'print("open(\\"decoy\\", \\"w\\")")'""",
            """node -e 'console.log("fs.writeFileSync(\\"decoy\\", data)"); // fs.writeFileSync("x", data)'""",
            """ruby -e 'puts "File.write(\\"decoy\\", data)" # File.write("x", data)'""",
            """perl -e 'print "open DATA, q(>), q(decoy)"; # open DATA, ">", "x"'""",
            """perl -e 'print q{open DATA, ">", "x"}'""",
            """ruby -e 'puts %q{File.write("x", data)}'""",
            """node -e 'const pattern = /fs.writeFileSync("x", data)/;'""",
            'echo $"quoted > decoy; echo > decoy"',
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_writes(command)

    def test_cwd_across_shell_links_and_subshells(self):
        actual = self.assert_writes(
            """M=/work; cd $M && cp a.py one.py; false || cd dir
( cd ~/ && tee two.py; (cd /nested; > three.py); >four.py ); >five.py
git -C .. -C sibling apply change.diff; >six.py
cd /output | cat; >seven.py
if-not-a-shell-keyword /outside/project/input
""",
            "/work/one.py", "/fixture-home/two.py", "/nested/three.py", "/fixture-home/four.py",
            "/work/dir/five.py", "/work/dir/six.py", "/work/dir/seven.py",
        )
        self.assertEqual(actual.applies, ["/work/sibling"])
        self.assertIn("/outside/project/input", actual.paths)
        self.assertIn("/work/sibling", actual.paths)
        self.assertNotIn("/work/dir/two.py", actual.paths)
        self.assert_writes("cd /output; (cd /work); cd dir; >one", "/output/dir/one")
        self.assert_writes("true || >skip; false && >skip; true && >actual", "/checkout/actual")
        self.assert_writes("git status || cd /other; >unknown-cwd; >/output/known", "/output/known", opaque=True)

    def test_assignments_tilde_and_loop_resolution(self):
        self.assert_writes(
            """M='/output/a b'; (M=/inside; > "$M"); > "${M}"
export BASE=~/work; cd "$BASE"
for x in 'one a' two; do printf x >"$x.py"; done
printf x >'~/literal'
""",
            "/inside", "/output/a b", "/fixture-home/work/one a.py",
            "/fixture-home/work/two.py", "/fixture-home/work/~/literal",
        )
        self.assert_writes("M=/work; M=/output echo text; >$M", "/work")
        self.assert_writes("for d in /output /work; do (cd \"$d\"; >file); done; >file",
                           "/output/file", "/work/file", "/checkout/file")
        self.assert_writes("printf -v M %s /real; >\"$M\"", opaque=True)
        result = shell_writes.read(">/repo/./a; >../repo/a; >~/b", PurePosixPath("/repo"), PurePosixPath("/home"))
        self.assertEqual(result.targets, ["/home/b", "/repo/a"])

    def test_opaque_forms_keep_other_literal_targets(self):
        result = self.assert_writes("fixture-script > log.md", "/checkout/log.md")
        self.assertFalse(result.complete_targets)
        self.assert_writes("rm /output/a; ln -s /output/b link; >known", "/checkout/known", opaque=True)
        self.assert_writes("tee $UNKNOWN known; dd of=${MISSING}", "/checkout/known", opaque=True)
        self.assert_writes("cp a.py *.py; echo x >\"$(choose_name)\"; >known",
                           "/checkout/known", opaque=True)
        self.assert_writes("mv source.py \"$UNKNOWN\"", "/checkout/source.py", opaque=True)
        self.assert_writes(
            """python3 -c 'import os; open(os.getenv("OUTPUT_PATH"), "w"); open("known", "w")'""",
            "/checkout/known", opaque=True,
        )
        self.assert_writes("""node -e 'fs.writeFileSync(process.argv[1], data)'""", opaque=True)
        self.assert_writes("cat 3<<EOF\n$(command)\nEOF\n>known", "/checkout/known", opaque=True)
        result = self.assert_writes(
            """python3 -c 'from pathlib import Path; Path("/outside/other").joinpath(name).write_text("x")'""",
            opaque=True,
        )
        self.assertIn("/outside/other", result.paths)

    def test_moves_and_harmless(self):
        for command, moves, harmless in (
            ("git merge main", True, False),
            ("git status", False, True),
            ("git status; git merge main", True, False),
            ("git -C /output status | grep 'modified'", False, True),
            ("git status | mystery", False, False),
            ("git commit -m 'Update'", False, False),
            ("git stash list", False, True),
            ("git stash push", True, False),
            ("git status >/dev/null 2>&1", False, True),
            ("git status >output", False, False),
        ):
            with self.subTest(command=command):
                result = self.read(command)
                self.assertEqual((result.moves, result.harmless), (moves, harmless))

    def test_function_definition_does_not_hide_a_later_git_move(self):
        for definition in ("m(){ echo a; }", "m ( )\n{\n  echo a\n}"):
            with self.subTest(definition=definition):
                result = self.read(definition + "\ngit merge --ff-only origin/x")
                self.assertTrue(result.moves)
                self.assertTrue(result.complete_targets)

        for command in ("m(){ echo a; }; m; git merge --ff-only origin/x",
                        "mystery; git merge main"):
            with self.subTest(command=command):
                self.assertTrue(self.read(command).moves)

    def test_function_call_forgets_folder_and_variables(self):
        for command in (
            "go(){ cd /tmp/out; }; go; printf x >tracked.txt",
            'OUT=tracked.txt; f(){ OUT=/tmp/out/x; }; f; printf x >"$OUT"',
        ):
            with self.subTest(command=command):
                result = self.read(command)
                self.assertEqual(result.targets, [])
                self.assertTrue(result.needs_observation)

    def test_function_call_carries_only_git_moves_without_writes(self):
        for command in (
            "m(){ git merge x; printf a >src.py; }; m",
            "m(){ git merge x; mystery; }; m",
            "m(){ git merge x; git apply patch.diff; }; m",
            'm(){ git merge x; echo "$(touch src.py)"; }; m',
        ):
            with self.subTest(command=command):
                result = self.read(command)
                self.assertEqual(result.targets, [])
                self.assertTrue(result.needs_observation)

        result = self.read("f(){ :; }; m(){ git merge main; }; f; m")
        self.assertTrue(result.moves)
        self.assertFalse(result.needs_observation)

    def test_function_definition_defers_effects_and_calls_are_unknown(self):
        self.assertTrue(self.read("echo() { :; }").harmless)
        result = self.read("echo() { :; }; echo a")
        self.assertFalse(result.harmless)
        self.assertFalse(result.complete_targets)
        self.assertFalse(result.moves)

        definition = "m() { cd /work; file=inner; printf x >body; git merge --ff-only origin/x; }"
        result = self.read("file=outer; " + definition + '\nprintf x >"$file"')
        self.assertEqual(result.targets, ["/checkout/outer"])
        self.assertEqual(result.paths, ["/checkout/outer"])
        self.assertFalse(result.complete_targets)
        self.assertFalse(result.moves)

        result = self.read(definition + "\nm")
        self.assertEqual(result.targets, [])
        self.assertFalse(result.complete_targets)
        self.assertTrue(result.needs_observation)

        for command in ("m() { git merge main; }; m() { :; }; m",
                        "(m() { git merge main; }); m",
                        "git() { :; }; git merge main"):
            with self.subTest(command=command):
                result = self.read(command)
                self.assertFalse(result.moves)
                self.assertFalse(result.complete_targets)

        for definition in ("m() { printf x >body; }", 'm() { echo "$(touch body)"; }',
                           "m() { :; } >body"):
            with self.subTest(definition=definition):
                result = self.read(definition)
                self.assertTrue(result.harmless)
                self.assertFalse(result.complete_targets)
                self.assertEqual(result.targets, [])

        for command in ("function m { :; }; git merge main", "m() ( : ); git merge main"):
            with self.subTest(command=command):
                result = self.read(command)
                self.assertTrue(result.opaque)
                self.assertFalse(result.moves)

    def test_read_only_commands_and_near_misses(self):
        for reading, near_miss in READ_ONLY_CASES:
            for command, expected in ((reading, True), (near_miss, False)):
                with self.subTest(command=command):
                    self.assertEqual(self.read(command).harmless, expected)

    def test_only_copy_destination_is_probed(self):
        probes = []
        def isdir(path):
            probes.append(path)
            if path == "/checkout/bad":
                raise OSError
            return path == "/output"

        result = self.read("cd dir; cp source /output; git -C /other apply p; "
                           "cp source /checkout/bad; >known", isdir)
        self.assertEqual(result.targets, ["/checkout/dir/known", "/output/source"])
        self.assertEqual(result.applies, ["/other"])
        self.assertTrue(result.opaque)
        self.assertEqual(probes, ["/output", "/checkout/bad"])

    def test_parse_failures_preserve_complete_links(self):
        self.assert_writes("tee /output/first; echo 'bad", "/output/first", opaque=True)
        self.assert_writes(">first\ncat <<'EOF'\nunterminated", "/checkout/first", opaque=True)
        self.assert_writes(">first; ( echo 'missing close'", "/checkout/first", opaque=True)
        self.assert_writes(">first; python3 -c 'open('", "/checkout/first", opaque=True)
        self.assert_writes('>first; node -e \'fs.writeFileSync("broken"\'', "/checkout/first", opaque=True)

    def test_input_and_nesting_bounds_count_parser_steps(self):
        with patch.object(shell_writes.Lexer, "scan", side_effect=AssertionError) as scan:
            self.assert_writes("a" * (shell_writes.INPUT_LIMIT + 1), opaque=True)
            self.assert_writes("é" * (shell_writes.INPUT_LIMIT // 2 + 1), opaque=True)
            scan.assert_not_called()
        command = shell_writes.Parser.command
        with patch.object(shell_writes.Parser, "command", autospec=True, side_effect=command) as parse:
            self.assert_writes("(" * 2000 + ">deep" + ")" * 2000, opaque=True)
            self.assertLessEqual(parse.call_count, shell_writes.DEPTH_LIMIT + 2)

    def test_nested_expansion_bounds_count_work(self):
        steps = []
        step = shell_writes.Budget.step

        def count(budget, amount=1):
            steps.append(amount)
            step(budget, amount)

        loop = "for {} in a b c d e f g h; do "
        command = "".join(loop.format(var) for var in "wxyz") + "tee \"$w$x$y$z\"; done; done; done; done"
        with patch.object(shell_writes.Budget, "step", count), patch.object(shell_writes, "STEP_LIMIT", 100):
            result = self.read(command)
        self.assertTrue(result.opaque)
        self.assertIn("/checkout/aaaa", result.targets)
        self.assertLess(len(result.targets), 8 ** 4)
        self.assertGreater(sum(steps), 100)
        self.assertLessEqual(sum(steps[:-1]), 100)

    def test_literal_list_limits(self):
        command = "for x in " + " ".join(str(i) for i in range(80)) + "; do >\"$x\"; done"
        result = self.read(command)
        self.assertTrue(result.opaque)
        self.assertEqual(result.targets, sorted(f"/checkout/{i}" for i in range(shell_writes.LIST_LIMIT)))

    def test_heredoc_expansion_spends_budget_before_building_text(self):
        command = "V='" + "x" * 10000 + "'; >first\ncat <<EOF\n" + "$V " * 20 + "\nEOF"
        with patch.object(shell_writes, "STEP_LIMIT", 500):
            self.assert_writes(command, "/checkout/first", opaque=True)
