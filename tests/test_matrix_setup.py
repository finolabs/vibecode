"""Assignment matrix writer: preview, digest, backup, section-only write, show and migrate with synthetic accounts."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import time
import unittest
from unittest import mock

from tests.data_root_fixture import account

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/setup/scripts/matrix_setup.py'
PREFIX = b'# Host\r\n\r\n## Other\r\nkeep \xc3\xa9  \r\n'
TODAY = '2026-11-09'
LINES = ('--line', 'claude: levels 1-5; works on frontend, design; model claude-opus-5-5',
         '--line', 'codex: levels 1-4; works on image-generation; roles security-review',
         '--line', 'antigravity: levels 1-3; roles code-review, advisor')
LEGACY = (b'## Agent roles\r\n\r\n- code review: antigravity\r\n- security review: codex\r\n- navigator: claude\r\n- judge: jev\r\n\r\n'
          b'## Agent levels\r\n\r\n- Consent: yes (2026-10-01)\r\n- claudealt: levels 3-5\r\n- codex: levels 1-4\r\n')


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MatrixSetupTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.home = account(self, base / 'home')
        ancestors = {p.stat().st_ino for p in base.parents if p.stat().st_mode & 0o022}
        original = os.fstat

        def fstat(fd):
            info = original(fd)
            if info.st_ino in ancestors and stat.S_ISDIR(info.st_mode):
                fields = list(info)
                fields[0] &= ~0o022
                return os.stat_result(fields)
            return info
        patch = mock.patch.object(os, 'fstat', side_effect=fstat)
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.dict(os.environ, {'HOME': str(self.home)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.host = self.home / '.finolabs/vibecode/host.md'
        self.host.parent.mkdir(parents=True, exist_ok=True)
        self.host.write_bytes(PREFIX)
        self.plan = self.host.parent / 'state/matrix-setup/preview.json'

    def cli(self, *args):
        self.assertTrue(SCRIPT.is_file(), 'matrix writer is missing')
        writer = load('matrix_setup_test', SCRIPT)
        writer.today = lambda: TODAY
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = writer.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def preview(self, *args):
        code, out, err = self.cli('preview', '--judge', 'jev', '--consent', 'yes', *(args or LINES))
        self.assertEqual(code, 0, err)
        return out.split('Digest: ')[1].splitlines()[0]

    def backups(self):
        return sorted(self.host.parent.glob('host.md.bak-*'))

    # validate and preview

    def test_validate_prints_the_section_and_writes_nothing(self):
        code, out, err = self.cli('validate', '--judge', 'jev', '--consent', 'yes', *LINES)
        self.assertEqual((code, err), (0, ''))
        self.assertIn('## Assignment matrix', out)
        self.assertIn(f'- Consent: yes ({TODAY})', out)
        self.assertIn('- claude: levels 1-5; works on frontend, design; model claude-opus-5-5', out)
        self.assertEqual(self.host.read_bytes(), PREFIX)
        self.assertFalse(self.plan.exists())

    def test_invalid_input_is_refused_and_writes_nothing(self):
        bad = ('gemini: levels 1-2', 'claude: levels 5-3', 'claude: levels 1-2; works on backend', 'claude: levels 1-2; model a b',
               'claude: levels 1-2; roles judge', 'claude', 'claude: levels 1-2\n- Judge: host', 'Consent: no', '- claude: levels 1-2')
        for line in bad:
            with self.subTest(line=line):
                self.assertEqual(self.cli('preview', '--judge', 'host', '--consent', 'yes', '--line', line)[0], 1)
                self.assertEqual(self.cli('validate', '--judge', 'host', '--consent', 'yes', '--line', line)[0], 1)
        self.assertEqual(self.cli('preview', '--judge', 'host', '--consent', 'yes', '--line', 'claude: levels 1-2', '--line', 'claude: levels 3-4')[0], 1)
        self.assertEqual(self.cli('preview', '--judge', 'host', '--consent', 'yes', '--line', 'claude: levels 1-2; roles navigator',
                                  '--line', 'codex: levels 1-2; roles navigator')[0], 1)
        self.assertEqual(self.cli('preview', '--judge', 'other', '--consent', 'yes', *LINES)[0], 1)
        self.assertEqual(self.cli('preview', '--judge', 'host', *LINES)[0], 1)
        self.assertEqual(self.cli('preview', '--judge', 'host', '--consent', 'maybe', *LINES)[0], 1)
        many = [x for i in range(9) for x in ('--line', f'claudex{i}: levels 1-2')]
        self.assertEqual(self.cli('preview', '--judge', 'host', '--consent', 'yes', *many)[0], 1)
        self.assertEqual(self.host.read_bytes(), PREFIX)
        self.assertFalse(self.plan.exists())

    def test_refusal_never_echoes_the_input(self):
        code, out, err = self.cli('preview', '--judge', 'host', '--consent', 'yes', '--line', 'claude: levels 1-2; model zzSECRETzz/x')
        self.assertEqual(code, 1)
        self.assertNotIn('zzSECRETzz', out + err)

    def test_preview_writes_only_a_private_plan(self):
        digest = self.preview()
        self.assertEqual(self.host.read_bytes(), PREFIX)
        self.assertEqual(stat.S_IMODE(self.plan.stat().st_mode), 0o600)
        self.assertRegex(digest, r'^[0-9a-f]{64}$')

    # apply

    def test_apply_writes_only_the_section_keeps_other_bytes_and_backs_up(self):
        digest = self.preview()
        code, _, err = self.cli('apply', '--digest', digest[:12])
        self.assertEqual(code, 0, err)
        raw = self.host.read_bytes()
        self.assertTrue(raw.startswith(PREFIX))
        section = raw[len(PREFIX):].decode().lstrip('\r\n')
        self.assertTrue(section.startswith('## Assignment matrix\r\n'))
        self.assertIn('- codex: levels 1-4; works on image-generation; roles security-review\r\n', section)
        self.assertNotIn('\n', section.replace('\r\n', ''))
        self.assertEqual([b.read_bytes() for b in self.backups()], [PREFIX])
        self.assertFalse(self.plan.exists())
        code, out, _ = self.cli('show')
        self.assertEqual(code, 0)
        self.assertIn('| claude | 1-5 | frontend, design | claude-opus-5-5 | none |', out)

    def test_apply_replaces_an_existing_section_and_nothing_else(self):
        old = PREFIX + b'## Assignment matrix\n- Consent: no\n- Judge: bogus\n## Tail\nafter\n'
        self.host.write_bytes(old)
        self.assertEqual(self.cli('apply', '--digest', self.preview())[0], 0)
        raw = self.host.read_bytes()
        self.assertTrue(raw.startswith(PREFIX))
        self.assertTrue(raw.endswith(b'## Tail\nafter\n'))
        self.assertEqual(raw.count(b'## Assignment matrix'), 1)
        self.assertNotIn(b'bogus', raw)
        self.assertEqual(self.backups()[0].read_bytes(), old)

    def test_legacy_sections_are_untouched_by_a_plain_apply(self):
        self.host.write_bytes(PREFIX + LEGACY)
        self.assertEqual(self.cli('apply', '--digest', self.preview())[0], 0)
        raw = self.host.read_bytes()
        self.assertTrue(raw.startswith(PREFIX + LEGACY))

    def test_apply_creates_a_missing_host_without_backup(self):
        self.host.unlink()
        self.assertEqual(self.cli('apply', '--digest', self.preview())[0], 0)
        self.assertTrue(self.host.read_text().startswith('## Assignment matrix\n'))
        self.assertEqual(self.backups(), [])

    def test_wrong_digest_missing_digest_and_changed_host_write_nothing(self):
        digest = self.preview()
        self.assertEqual(self.cli('apply', '--digest', '0' * 64)[0], 1)
        self.assertEqual(self.cli('apply', '--digest', 'abc')[0], 1)
        self.host.write_bytes(PREFIX + b'changed\r\n')
        self.assertEqual(self.cli('apply', '--digest', digest)[0], 1)
        self.assertNotIn(b'Assignment matrix', self.host.read_bytes())
        self.assertEqual(self.backups(), [])

    def test_expired_preview_is_refused(self):
        digest = self.preview()
        with mock.patch.object(time, 'time', return_value=time.time() + 3601):
            self.assertEqual(self.cli('apply', '--digest', digest)[0], 1)
        self.assertEqual(self.host.read_bytes(), PREFIX)
        self.assertEqual(self.cli('apply', '--digest', digest)[0], 0)

    def test_preview_is_single_use(self):
        digest = self.preview()
        self.assertEqual(self.cli('apply', '--digest', digest)[0], 0)
        self.assertEqual(self.cli('apply', '--digest', digest)[0], 1)

    def test_tampered_plan_is_refused(self):
        digest = self.preview()
        data = json.loads(self.plan.read_text())
        data['plan']['values']['judge'] = 'host'
        self.plan.write_text(json.dumps(data))
        os.chmod(self.plan, 0o600)
        self.assertEqual(self.cli('apply', '--digest', digest)[0], 1)
        self.assertEqual(self.host.read_bytes(), PREFIX)

    def test_symlinked_host_is_refused(self):
        target = self.host.parent / 'elsewhere.md'
        target.write_bytes(PREFIX)
        self.host.unlink()
        self.host.symlink_to(target)
        self.assertEqual(self.cli('preview', '--judge', 'host', '--consent', 'yes', *LINES[:2])[0], 1)
        self.assertEqual(target.read_bytes(), PREFIX)
        self.assertFalse(self.plan.exists())

    def test_symlinked_host_after_preview_is_refused_at_apply(self):
        digest = self.preview()
        target = self.host.parent / 'elsewhere.md'
        target.write_bytes(PREFIX)
        self.host.unlink()
        self.host.symlink_to(target)
        self.assertEqual(self.cli('apply', '--digest', digest)[0], 1)
        self.assertEqual(target.read_bytes(), PREFIX)

    # show

    def test_show_prints_table_then_judge(self):
        self.assertEqual(self.cli('apply', '--digest', self.preview())[0], 0)
        code, out, _ = self.cli('show')
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            '| Agent | Levels | Works on | Model | Roles |',
            '| --- | --- | --- | --- | --- |',
            '| claude | 1-5 | frontend, design | claude-opus-5-5 | none |',
            '| codex | 1-4 | image-generation |  | security-review |',
            '| antigravity | 1-3 |  |  | code-review, advisor |',
            'Judge: jev',
            'Review posting: not recorded',
            'Unverified: claude model claude-opus-5-5 is not among the allowed models on this machine'])
        self.assertNotIn(str(self.home), out)

    def test_show_reports_posting_words_and_accepts_an_allowed_model(self):
        self.assertEqual(self.cli('apply', '--digest', self.preview())[0], 0)
        extra = (b'\n## Agents on this machine\n\n| Agent | Present | Version | Allowed models | Checked |\n| --- | --- | --- | --- | --- |\n'
                 b'| Claude Code | yes | 1 | claude-opus-*,other | 2026-11-09 |\n'
                 b'\n## Review posting\n\n- codex: unverified (checked 2026-11-08)\n- antigravity: yes private note\n')
        self.host.write_bytes(self.host.read_bytes() + extra)
        out = self.cli('show')[1]
        self.assertIn('Review posting: codex unverified, antigravity yes', out)
        self.assertNotIn('Unverified', out)
        self.assertNotIn('private note', out)

    def test_show_ignores_fenced_posting_and_inventory_lines(self):
        self.assertEqual(self.cli('apply', '--digest', self.preview())[0], 0)
        # An info-string fence line inside a fence does not close it; only a bare closing fence does.
        extra = (b'\n## Agents on this machine\n\n| Agent | Present | Version | Allowed models | Checked |\n| --- | --- | --- | --- | --- |\n'
                 b'```md\n```text\n| Claude Code | yes | 1 | claude-opus-* | 2026-11-09 |\n```\n'
                 b'\n## Review posting\n\n- codex: no (checked 2026-11-08)\n~~~\n~~~md\n- antigravity: yes (checked 2026-11-08)\n~~~\n')
        self.host.write_bytes(self.host.read_bytes() + extra)
        code, out, _ = self.cli('show')
        self.assertEqual(code, 0)
        self.assertIn('Review posting: codex no\n', out)
        self.assertIn('Unverified: claude model claude-opus-5-5', out)

    def test_advisor_role_is_accepted_once(self):
        code, out, err = self.cli('validate', '--judge', 'host', '--consent', 'yes', '--line', 'claude: levels 1-5',
                                  '--line', 'codex: levels 1-5; roles advisor')
        self.assertEqual((code, err), (0, ''))
        self.assertIn('- codex: levels 1-5; roles advisor\n', out)
        self.assertEqual(self.cli('validate', '--judge', 'host', '--consent', 'yes', '--line', 'claude: levels 1-5; roles advisor',
                                  '--line', 'codex: levels 1-5; roles advisor')[0], 1)

    def test_show_lists_models_rules_in_order(self):
        owner = ('antigravity: levels 1-5; works on design, video, image-generation, transcription; models '
                 'gemini-4-argon-high then gemini-3.8-flash-high for security-review | gemini-4-hydrogen-high for design, '
                 'video, three-d, image-generation, levels 4-5 | gemini-4-argon-high for implement, levels 4-5 | '
                 'gemini-3.8-flash-high for code-review | gemini-3.8-flash-high for levels 3-4; roles security-review, '
                 'advisor')
        codex = 'codex: levels 1-5; models gpt-a then gpt-b for code-review; roles code-review'
        code, out, err = self.cli('validate', '--judge', 'host', '--consent', 'yes', '--line', owner, '--line', codex)
        self.assertEqual((code, err), (0, ''))
        self.assertIn('- ' + owner + '\n', out)
        self.assertEqual(self.cli('apply', '--digest', self.preview('--line', owner, '--line', codex))[0], 0)
        code, out, _ = self.cli('show')
        self.assertEqual(code, 0)
        rules = [line for line in out.splitlines() if line.startswith(('Models ', 'Note: '))]
        self.assertEqual(rules, [
            'Models antigravity 1: gemini-4-argon-high then gemini-3.8-flash-high for security-review',
            'Models antigravity 2: gemini-4-hydrogen-high for design, video, three-d, image-generation, levels 4-5',
            'Models antigravity 3: gemini-4-argon-high for implement, levels 4-5',
            'Models antigravity 4: gemini-3.8-flash-high for code-review',
            'Models antigravity 5: gemini-3.8-flash-high for levels 3-4',
            'Models codex 1: gpt-a then gpt-b for code-review',
            'Note: codex has one quota reading for the whole install, so its then never applies'])
        self.assertIn('Unverified: antigravity model gemini-4-hydrogen-high is not among the allowed models', out)
        self.assertEqual(self.cli('validate', '--judge', 'host', '--consent', 'yes',
                                  '--line', 'codex: levels 1-5; models gpt-a for reviewing')[0], 1)

    def test_setup_reference_asks_for_rules_and_reads_them_back(self):
        text = (ROOT / 'skills/setup/references/matrix.md').read_text()
        self.assertIn('"Should <helper> use different models for different kinds of work?"', text)
        self.assertIn('[; models <rule> | <rule> ...][; roles <role>, ...]', text)
        self.assertIn('Never add a rule, selector or fallback the user did not give', text)
        self.assertIn('Read the rules back to the user from the printed line', text)
        example = text.split('Example: `', 1)[1].split('`', 1)[0]
        writer = load('matrix_setup_example', SCRIPT)
        writer.today = lambda: TODAY
        rendered = writer.am.render(writer.build_values([example], 'host', 'yes'))
        self.assertIn('- ' + example + '\n', rendered)

    def test_show_absent_says_legacy_applies(self):
        code, out, _ = self.cli('show')
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), 'The assignment matrix is not set: no review roles, judge host; Agent roles is no longer read, and migrate converts it.')
        self.host.unlink()
        self.assertEqual(self.cli('show')[:2], (0, out))

    def test_show_reads_a_retired_navigator_role_as_advisor_once(self):
        # Retired in 0.4.0: the line still names navigator, the matrix stays valid and the role reads as advisor.
        self.host.write_bytes(PREFIX + b'## Assignment matrix\n- Consent: yes (2026-11-09)\n- Judge: host\n'
                              b'- codex: levels 1-5; roles code-review, navigator\n')
        code, out, _ = self.cli('show')
        self.assertEqual(code, 0)
        self.assertIn('| codex | 1-5 |  |  | code-review, advisor |', out)
        self.assertEqual(out.count('Retired: navigator role, read as advisor'), 1)
        self.assertNotIn('code-review, navigator', out)

    def test_show_invalid_lists_each_reason_and_no_table(self):
        self.host.write_bytes(PREFIX + b'## Assignment matrix\n- Consent: no\n- Judge: host\n- gemini: levels 1-2\n'
                              b'- claude: levels 1-2; roles navigator\n- codex: levels 1-2; roles navigator\n')
        code, out, _ = self.cli('show')
        self.assertEqual(code, 3)
        self.assertIn('Problem: unknown agent', out)
        self.assertIn('Problem: duplicate role', out)
        self.assertNotIn('| Agent', out)
        self.assertNotIn('gemini', out)

    def test_show_reports_unreadable_host(self):
        self.host.write_bytes(b'\xff\xfe## Assignment matrix\n')
        self.assertEqual(self.cli('show')[0], 3)

    # migrate

    def migrate(self, *extra):
        code, out, err = self.cli('migrate', *extra)
        self.assertEqual(code, 0, err)
        return out, out.split('Digest: ')[1].splitlines()[0]

    def test_migrate_preview_maps_roles_levels_judge_and_shows_new_yes(self):
        self.host.write_bytes(PREFIX + LEGACY)
        out, _ = self.migrate()
        self.assertIn('- Judge: jev', out)
        self.assertIn('- claudealt: levels 3-5', out)
        self.assertIn('- codex: levels 1-4; roles security-review', out)
        # The retired navigator role migrates to advisor (0.4.0).
        self.assertIn('- claude: levels 1-5; roles advisor', out)
        self.assertIn('- antigravity: levels 1-5; roles code-review', out)
        self.assertIn('claude: no levels recorded; levels 1-5 shown', out)
        self.assertIn('new yes is needed', out)
        self.assertNotIn('dropped', out)
        self.assertEqual(self.host.read_bytes(), PREFIX + LEGACY)

    def test_migrate_apply_needs_a_new_consent_and_removes_legacy_in_one_write(self):
        self.host.write_bytes(PREFIX + LEGACY + b'## Tail\r\nafter\r\n')
        _, digest = self.migrate()
        before = self.host.read_bytes()
        self.assertEqual(self.cli('apply', '--digest', digest)[0], 1)
        self.assertEqual(self.host.read_bytes(), before)
        self.assertEqual(self.cli('apply', '--digest', digest, '--consent', 'yes')[0], 0)
        raw = self.host.read_bytes()
        self.assertNotIn(b'## Agent roles', raw)
        self.assertNotIn(b'## Agent levels', raw)
        self.assertNotIn(b'2026-10-01', raw)
        self.assertTrue(raw.startswith(PREFIX))
        self.assertIn(b'## Tail\r\nafter\r\n', raw)
        self.assertIn(f'- Consent: yes ({TODAY})'.encode(), raw)
        self.assertEqual(self.backups()[0].read_bytes(), before)
        code, out, _ = self.cli('show')
        self.assertEqual(code, 0)
        self.assertIn('| claudealt | 3-5 |  |  | none |', out)
        self.assertIn('Judge: jev', out)

    def test_migrate_lists_dropped_lines_and_refuses_without_ack(self):
        legacy = (b'## Agent roles\n- code review: gemini\n- security review: codex\n- navigator: claude\n- judge: jev\n- note: zzSECRETzz hello\n'
                  b'## Agent levels\n- Consent: no\n')
        self.host.write_bytes(PREFIX + legacy)
        out, digest = self.migrate()
        self.assertEqual(len([l for l in out.splitlines() if l.startswith('dropped:')]), 2)
        self.assertIn('dropped: Agent roles line 1', out)
        self.assertNotIn('zzSECRETzz', out)
        before = self.host.read_bytes()
        code, _, err = self.cli('apply', '--digest', digest, '--consent', 'yes')
        self.assertEqual(code, 3)
        self.assertNotIn('zzSECRETzz', err)
        self.assertEqual(self.host.read_bytes(), before)
        self.assertEqual(self.cli('apply', '--digest', digest, '--consent', 'yes', '--ack-dropped')[0], 0)
        raw = self.host.read_bytes()
        self.assertNotIn(b'gemini', raw)
        self.assertNotIn(b'## Agent roles', raw)
        self.assertEqual(self.backups()[0].read_bytes(), before)

    def test_migrate_never_prints_the_text_of_a_dropped_line(self):
        secret = 'a' * 32
        self.host.write_bytes(PREFIX + b'## Agent roles\n- password: ' + secret.encode() + b'\n- code review: codex\n')
        out = self.cli('migrate')[1]
        self.assertIn('dropped: Agent roles line 1: unrecognized or repeated line', out)
        self.assertNotIn(secret, out)
        self.assertNotIn('password', out)
        self.assertNotIn(secret.encode(), self.plan.read_bytes())

    def test_migrate_unreadable_levels_section_is_dropped(self):
        self.host.write_bytes(PREFIX + b'## Agent levels\n- Consent: yes (2026-10-01)\n- claudealt: levels 9-9\n')
        out, digest = self.migrate()
        self.assertIn('dropped: Agent levels section unreadable', out)
        self.assertEqual(self.cli('apply', '--digest', digest, '--consent', 'yes')[0], 3)

    def test_migrate_reads_legacy_levels_strictly(self):
        """`migrate` is the only reader of `## Agent levels` left (0.3.1); anything ambiguous is dropped, never guessed."""
        cases = (
            b'## Agent levels\n- Consent: yes (2026-11-09)\n- claudealt: levels 3-5\n## Agent levels\n- Consent: no\n',
            b'## Agent levels\n- Consent: yes (2026-11-09)\n- claudealt: levels 3-5\n- claudealt: levels 1-2\n',
            b'## Agent levels\n- claudealt: levels 3-5\n',
            b'## Agent levels\n- Consent: yes (2026-11-09)\n- claudealt: levels 5-3\n',
            b'## Agent levels\n- Consent: yes (2026-11-09)\n- extra: note\n',
            b'## Agent levels\n- Consent: no\n- claudealt: levels 3-5\n',
        )
        for raw in cases:
            with self.subTest(raw=raw):
                self.host.write_bytes(PREFIX + b'## Agent roles\n- navigator: codex\n' + raw)
                code, out, _ = self.cli('migrate')
                if code == 0:
                    self.assertIn('dropped: Agent levels section unreadable', out)
                else:
                    self.assertEqual(code, 1)
                self.assertNotIn('claudealt', out)

    def test_migrate_skips_a_fenced_legacy_levels_heading(self):
        self.host.write_bytes(PREFIX + b'```text\n```md\n## Agent levels\n- Consent: no\n```\n\n'
                              b'## Agent levels\n\n- Consent: yes (2026-10-01)\n- codex: levels 1-4\n')
        out, _ = self.migrate()
        self.assertIn('codex: levels 1-4', out)
        self.assertNotIn('dropped', out)

    def test_migrate_refuses_when_matrix_exists_or_nothing_to_migrate(self):
        self.host.write_bytes(PREFIX + LEGACY + b'## Assignment matrix\n- Consent: no\n- Judge: host\n')
        before = self.host.read_bytes()
        self.assertEqual(self.cli('migrate')[0], 1)
        self.host.write_bytes(PREFIX)
        self.assertEqual(self.cli('migrate')[0], 1)
        self.host.write_bytes(PREFIX + b'## Agent roles\n- judge: host\n## Agent roles\n- judge: jev\n')
        self.assertEqual(self.cli('migrate')[0], 1)
        self.assertFalse(self.plan.exists())
        self.host.write_bytes(before)
        self.assertEqual(self.cli('migrate')[0], 1)

    def test_migrate_ignores_fenced_legacy_headings(self):
        self.host.write_bytes(PREFIX + b'```\n## Agent roles\n- judge: jev\n```\n')
        self.assertEqual(self.cli('migrate')[0], 1)

    def test_migrate_judge_defaults_to_host_and_agent_limit_is_dropped(self):
        levels = b''.join(f'- claudex{i}: levels 1-2\n'.encode() for i in range(8))
        self.host.write_bytes(PREFIX + b'## Agent roles\n- navigator: codex\n## Agent levels\n- Consent: yes (2026-10-01)\n' + levels)
        out, digest = self.migrate()
        self.assertIn('- Judge: host', out)
        self.assertIn('dropped: Agent roles line 1', out)
        self.assertEqual(self.cli('apply', '--digest', digest, '--consent', 'yes')[0], 3)

    def test_migrate_plan_cannot_be_applied_as_a_changed_host(self):
        self.host.write_bytes(PREFIX + LEGACY)
        _, digest = self.migrate()
        self.host.write_bytes(PREFIX + LEGACY + b'x\r\n')
        self.assertEqual(self.cli('apply', '--digest', digest, '--consent', 'yes')[0], 1)

    def test_migrate_moves_route_judgment_consent_beside_an_existing_matrix(self):
        matrix = b'## Assignment matrix\n- Consent: yes (2026-11-01)\n- Judge: host\n'
        route = b'## Route judgment\n\n- Judge: typesafe-ai\n- Instruction check: on (17/11/2026) zqSECRETzq\n\n'
        self.host.write_bytes(PREFIX + route + matrix)
        out, digest = self.migrate()
        self.assertIn('## Instruction check\n\n- Instruction check: on (17/11/2026)\n', out)
        self.assertIn('the judge line is not read', out)
        self.assertNotIn('dropped', out)
        self.assertNotIn('zqSECRETzq', out)
        self.assertNotIn(b'zqSECRETzq', self.plan.read_bytes())
        before = self.host.read_bytes()
        self.assertEqual(self.host.read_bytes(), PREFIX + route + matrix)
        code, out, err = self.cli('apply', '--digest', digest)
        self.assertEqual(code, 0, err)
        raw = self.host.read_bytes()
        self.assertTrue(raw.startswith(PREFIX))
        self.assertNotIn(b'## Route judgment', raw)
        self.assertNotIn(b'typesafe-ai', raw)
        self.assertIn(matrix, raw)
        self.assertTrue(raw.endswith(b'## Instruction check\r\n\r\n- Instruction check: on (17/11/2026)\r\n'))
        self.assertEqual(self.backups()[0].read_bytes(), before)
        checkup = load('checkup_route_test', ROOT / 'skills/setup/scripts/checkup.py')
        self.assertTrue(checkup.instruction_consent(raw.decode()))
        self.assertEqual(self.cli('migrate')[0], 1)

    def test_migrate_moves_route_judgment_with_the_legacy_sections_in_one_write(self):
        self.host.write_bytes(PREFIX + LEGACY + b'## Route judgment\r\n- Instruction check: off\r\n')
        out, digest = self.migrate()
        self.assertIn('- Instruction check: off', out)
        self.assertIn('Route judgment section is removed', out)
        self.assertEqual(self.cli('apply', '--digest', digest, '--consent', 'yes')[0], 0)
        raw = self.host.read_bytes()
        for heading in (b'## Agent roles', b'## Agent levels', b'## Route judgment'):
            self.assertNotIn(heading, raw)
        self.assertIn(b'## Assignment matrix', raw)
        self.assertIn(b'## Instruction check\r\n\r\n- Instruction check: off\r\n', raw)

    def test_migrate_never_carries_a_commented_out_consent(self):
        # Review of PR 337: a comment that opens mid-line hid the consent from checkup; migrate must not revive it.
        for case in (b'## Route judgment\n- Judge: host <!-- old\n- Instruction check: on (01/11/2026)\n-->\n',
                     b'## Notes\n<!-- retired\n## Route judgment\n- Instruction check: on (01/11/2026)\n## Later\n-->\n'):
            with self.subTest(case=case):
                self.host.write_bytes(PREFIX + case)
                out, digest = self.migrate()
                self.assertIn('dropped: Route judgment line', out)
                self.assertEqual(self.cli('apply', '--digest', digest, '--ack-dropped')[0], 0)
                self.assertNotIn(b'Instruction check: on', self.host.read_bytes())

    def test_migrate_route_judgment_drops_unclear_lines_and_needs_ack(self):
        cases = (b'## Route judgment\n- Instruction check: on\n- Instruction check: off\n',
                 b'## Route judgment\n```\n- Instruction check: on\n```\n',
                 b'## Route judgment\n- note: zqSECRETzq\n- Instruction check: on\n',
                 b'## Route judgment\n- Instruction check: on\n## Instruction check\n- Instruction check: off\n')
        for case in cases:
            with self.subTest(case=case):
                self.host.write_bytes(PREFIX + case)
                out, digest = self.migrate()
                self.assertIn('dropped: Route judgment line', out)
                self.assertNotIn('zqSECRETzq', out)
                before = self.host.read_bytes()
                self.assertEqual(self.cli('apply', '--digest', digest)[0], 3)
                self.assertEqual(self.host.read_bytes(), before)
                self.assertEqual(self.cli('apply', '--digest', digest, '--ack-dropped')[0], 0)
                raw = self.host.read_bytes()
                self.assertNotIn(b'## Route judgment', raw)
                self.assertNotIn(b'zqSECRETzq', raw)
                self.assertLessEqual(raw.count(b'## Instruction check'), 1)
                for backup in self.backups():
                    backup.unlink()

    def test_route_plan_cannot_be_tampered_into_a_matrix_write(self):
        self.host.write_bytes(PREFIX + b'## Route judgment\n- Instruction check: on\n')
        self.migrate()
        saved = json.loads(self.plan.read_text())
        writer = load('matrix_setup_tamper', SCRIPT)
        for change in ({'instruction': '- Instruction check: on; rm -rf'}, {'route': False}, {'kind': 'set'}):
            plan = dict(saved['plan'], **change)
            self.plan.write_text(json.dumps({'plan': plan, 'digest': writer.cs.digest(plan)}))
            self.assertEqual(self.cli('apply', '--digest', writer.cs.digest(plan))[0], 1)
        self.assertEqual(self.host.read_bytes(), PREFIX + b'## Route judgment\n- Instruction check: on\n')

    # candidates and isolation

    def test_candidates_lists_names_only_and_runs_nothing(self):
        bin_dir = self.home / 'bin'
        bin_dir.mkdir()
        for name, mode in (('claudealt', 0o755), ('claudelite', 0o755), ('claudenox', 0o644), ('claude', 0o755),
                           ('codexalt', 0o755), ('codex', 0o755), ('other', 0o755)):
            (bin_dir / name).write_text('#!/bin/sh\n')
            (bin_dir / name).chmod(mode)
        (self.home / '.claude-alt').mkdir()
        (self.home / '.codex-alt').mkdir()
        with mock.patch.dict(os.environ, {'PATH': f'{bin_dir}:relative/bin'}), \
                mock.patch('subprocess.run', side_effect=AssertionError('command run')), \
                mock.patch('subprocess.Popen', side_effect=AssertionError('command run')):
            code, out, _ = self.cli('candidates')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {'commands': ['claudealt', 'claudelite', 'codexalt'], 'folders': ['alt'],
                                            'codex_folders': ['alt']})
        self.assertNotIn(str(self.home), out)

    def inventory(self, rows, coordinator='Claude Code', checked='2026-11-01'):
        table = ''.join(f'| {name} | {present} | 1.0 | unverified | {checked} |\r\n' for name, present in rows)
        self.host.write_bytes(PREFIX + (f'## Agents on this machine\r\n\r\nCoordinator: {coordinator}\r\n\r\n'
                                        '| Agent | Present | Version | Allowed models (confirmed by user) | Checked |\r\n'
                                        '| --- | --- | --- | --- | --- |\r\n' + table).encode())

    def choices(self):
        with mock.patch('subprocess.run', side_effect=AssertionError('command run')), \
                mock.patch('subprocess.Popen', side_effect=AssertionError('command run')), \
                mock.patch('socket.socket', side_effect=AssertionError('network')):
            code, out, err = self.cli('choices')
        self.assertEqual(code, 0, err)
        self.assertNotIn(str(self.home), out)
        self.assertNotIn('/', out.replace('/setup scan', ''))
        return json.loads(out)

    def test_choices_lists_families_with_presence_and_the_coordinator(self):
        self.inventory([('Claude Code', 'yes'), ('Codex', 'no'), ('Antigravity', 'maybe')], coordinator='Codex')
        result = self.choices()
        self.assertEqual(result['inventory'], 'current')
        self.assertNotIn('advice', result)
        self.assertEqual(result['coordinator'], 'codex')
        self.assertEqual(result['roles'], ['code-review', 'security-review', 'advisor', 'ui-review',
                                            'docs-review', 'plan'])
        self.assertEqual(result['helpers'], [
            {'name': 'claude', 'family': 'claude', 'present': True, 'coordinator': False},
            {'name': 'codex', 'family': 'codex', 'present': False, 'coordinator': True},
            {'name': 'antigravity', 'family': 'antigravity', 'present': 'unverified', 'coordinator': False},
            {'name': 'zcode', 'family': 'zcode', 'present': 'unverified', 'coordinator': False}])

    def test_choices_adds_claude_config_folders_as_claude_helpers(self):
        self.inventory([('Claude Code', 'yes'), ('Codex', 'yes'), ('Antigravity', 'no'), ('ZCode', 'no')])
        for name in ('.claude-alt', '.claude-lite', '.claude-Bad', '.claude-'):
            (self.home / name).mkdir()
        (self.home / '.claude-file').write_text('x')
        (self.home / '.claude-link').symlink_to(self.home / '.claude-alt')
        result = self.choices()
        self.assertEqual(result['coordinator'], 'claude')
        extra = result['helpers'][4:]
        self.assertEqual(extra, [
            {'name': 'claudealt', 'family': 'claude', 'present': True, 'coordinator': True},
            {'name': 'claudelite', 'family': 'claude', 'present': True, 'coordinator': True}])
        writer = load('matrix_setup_names', SCRIPT)
        for helper in result['helpers']:
            self.assertRegex(helper['name'], writer.am.NAME)

    def test_choices_adds_codex_home_folders_as_codex_helpers(self):
        self.inventory([('Claude Code', 'yes'), ('Codex', 'no'), ('Antigravity', 'no'), ('ZCode', 'no')])
        for name in ('.codex-alt', '.codex-Bad', '.codex-'):
            (self.home / name).mkdir()
        (self.home / '.codex-link').symlink_to(self.home / '.codex-alt')
        result = self.choices()
        self.assertEqual(result['helpers'][4:], [
            {'name': 'codexalt', 'family': 'codex', 'present': False, 'coordinator': False}])

    def test_choices_reports_a_missing_unreadable_or_stale_inventory(self):
        result = self.choices()
        self.assertEqual((result['inventory'], result['coordinator']), ('missing', None))
        self.assertIn('/setup scan', result['advice'])
        self.assertEqual({h['present'] for h in result['helpers']}, {'unverified'})
        self.host.unlink()
        self.assertEqual(self.choices()['inventory'], 'missing')
        self.inventory([('Claude Code', 'yes')], checked='2026-09-01')
        result = self.choices()
        self.assertEqual(result['inventory'], 'stale')
        self.assertIn('/setup scan', result['advice'])
        self.assertTrue(result['helpers'][0]['present'])
        self.inventory([('Claude Code', 'yes')], checked='later')
        self.assertEqual(self.choices()['inventory'], 'stale')
        self.inventory([])
        result = self.choices()
        self.assertEqual(result['inventory'], 'missing')
        self.assertIn('/setup scan', result['advice'])
        self.host.write_bytes(PREFIX + b'## Agents on this machine\r\n\r\n## Agents on this machine\r\n')
        result = self.choices()
        self.assertEqual(result['inventory'], 'unreadable')
        self.assertIn('/setup scan', result['advice'])

    def test_choices_family_names_match_the_scan(self):
        scan = load('agent_scan_names', ROOT / 'skills/setup/scripts/agent_scan.py')
        writer = load('matrix_setup_families', SCRIPT)
        self.assertEqual(writer.FAMILIES, {name: key for key, name in scan.AGENTS.items()})

    def recommend(self):
        with mock.patch('subprocess.run', side_effect=AssertionError('command run')), \
                mock.patch('subprocess.Popen', side_effect=AssertionError('command run')), \
                mock.patch('socket.socket', side_effect=AssertionError('network')):
            code, out, err = self.cli('recommend')
        self.assertEqual(code, 0, err)
        self.assertNotIn(str(self.home), out)
        return json.loads(out)

    def test_recommend_gives_reviews_to_another_family_and_skips_extra_installs(self):
        self.inventory([('Claude Code', 'yes'), ('Codex', 'yes'), ('Antigravity', 'yes'), ('ZCode', 'no')])
        (self.home / '.claude-alt').mkdir()
        before = self.host.read_bytes()
        result = self.recommend()
        self.assertTrue(result['recommend'])
        self.assertEqual(result['judge'], 'host')
        reviews = 'code-review, security-review, advisor, ui-review, docs-review'
        self.assertEqual(result['lines'], ['claude: levels 1-5; roles plan', f'codex: levels 1-5; roles {reviews}',
                                           'antigravity: levels 1-5'])
        self.assertFalse(any(line.startswith(('claudealt', 'zcode')) for line in result['lines']))
        self.assertEqual(self.host.read_bytes(), before)
        self.assertFalse(self.plan.exists())
        self.inventory([('Claude Code', 'yes'), ('Codex', 'yes'), ('Antigravity', 'yes')], coordinator='Codex')
        self.assertEqual(self.recommend()['lines'], [f'claude: levels 1-5; roles {reviews}, plan', 'codex: levels 1-5',
                                                     'antigravity: levels 1-5'])
        args = [a for line in self.recommend()['lines'] for a in ('--line', line)]
        code, out, err = self.cli('preview', '--judge', 'host', '--consent', 'yes', *args)
        self.assertEqual(code, 0, err)

    def test_show_and_recommend_follow_a_decision_matrix_in_force(self):
        """Part E7: with `decision-matrix.json` in force, show renders the resolver's grid and recommend proposes no
        assignment matrix lines, so setup never reports the legacy roles as effective."""
        self.inventory([('Claude Code', 'yes'), ('Codex', 'yes'), ('Antigravity', 'yes')])
        data = json.loads((ROOT / 'tests/fixtures/decision-matrix-example.json').read_text())
        data['consent'] = '2026-11-01'
        matrix = self.host.parent / 'decision-matrix.json'
        matrix.write_text(json.dumps(data))
        matrix.chmod(0o600)
        code, out, _ = self.cli('show')
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], 'source=matrix')
        self.assertIn('| implement.fix | 3 | claude claude-opus-5-5 medium > codex gpt-6.2-sol medium |',
                      out.splitlines())
        self.assertNotIn('Judge:', out)
        result = self.recommend()
        self.assertFalse(result['recommend'])
        self.assertNotIn('lines', result)
        self.assertIn('decision-matrix.json', result['reason'])

    def test_recommend_adds_named_work_types_and_an_extra_install(self):
        self.inventory([('Claude Code', 'yes'), ('Codex', 'yes'), ('Antigravity', 'no')])
        (self.home / '.claude-alt').mkdir()
        with mock.patch('subprocess.run', side_effect=AssertionError('command run')):
            code, out, err = self.cli('recommend', '--works', 'claudealt=frontend,design,video,three-d',
                                      '--works', 'codex=transcription')
        self.assertEqual(code, 0, err)
        lines = json.loads(out)['lines']
        self.assertEqual(lines[0], 'claude: levels 1-5; roles plan')
        self.assertTrue(lines[1].startswith('codex: levels 1-5; works on transcription; roles code-review'))
        self.assertEqual(lines[2], 'claudealt: levels 1-5; works on frontend, design, video, three-d')
        args = [a for line in lines for a in ('--line', line)]
        self.assertEqual(self.cli('validate', '--judge', 'host', '--consent', 'yes', *args)[0], 0)
        for bad in ('antigravity=video', 'claudeother=video', 'claude=painting', 'claude=',
                    'claude=frontend,design,video,three-d,transcription'):
            code, out, _ = self.cli('recommend', '--works', bad)
            self.assertEqual((code, out), (1, ''), bad)

    def test_recommend_has_nothing_for_a_single_family_or_no_table(self):
        self.inventory([('Claude Code', 'yes'), ('Codex', 'no'), ('Antigravity', 'unverified')])
        (self.home / '.claude-alt').mkdir()
        result = self.recommend()
        self.assertFalse(result['recommend'])
        self.assertNotIn('lines', result)
        self.assertIn('nothing to recommend', result['reason'])
        self.inventory([('Claude Code', 'yes'), ('Codex', 'yes')])
        writer = load('matrix_setup_no_table', SCRIPT)
        writer.today = lambda: TODAY
        result = writer.recommend({})
        self.assertFalse(result['recommend'])
        self.assertIn('tier table is not available', result['reason'])
        self.host.unlink()
        result = self.recommend()
        self.assertFalse(result['recommend'])
        self.assertIn('/setup scan', result['advice'])

    def test_default_assignment_rows_or_keep_routing_without_a_write(self):
        for case in ('fresh', 'unavailable', 'saved'):
            with self.subTest(case=case):
                self.inventory([('Claude Code', 'yes'), ('Codex', 'no' if case == 'unavailable' else 'yes')])
                if case == 'saved':
                    self.host.write_bytes(self.host.read_bytes() + b'\r\n## Assignment matrix\r\n\r\n'
                                          b'- Consent: yes (2026-11-01)\r\n- Judge: host\r\n'
                                          b'- claude: levels 3-5; roles plan\r\n')
                before = self.host.read_bytes()
                code, out, err = self.cli('recommend', '--default')
                self.assertEqual(code, 0, err)
                result = json.loads(out)
                if case == 'fresh':
                    self.assertTrue(result['recommend'])
                    self.assertEqual(result['lines'], ['claude: levels 1-5; roles plan', 'codex: levels 1-5; roles '
                                                       'code-review, security-review, advisor, ui-review, docs-review'])
                    self.assertEqual(result['screen'], 'Routing to save:\n'
                                     '- claude: levels 1-5; roles plan\n'
                                     '- codex: levels 1-5; roles code-review, security-review, advisor, ui-review, '
                                     'docs-review\n'
                                     '- Judge: host')
                else:
                    self.assertFalse(result['recommend'])
                    self.assertNotIn('lines', result)
                    self.assertEqual(result['screen'], 'Current routing is kept. To change it, use `/setup delegation`.')
                self.assertEqual(self.host.read_bytes(), before)
                self.assertFalse(self.plan.exists())

    def test_recommend_needs_a_current_scan(self):
        self.inventory([('Claude Code', 'yes'), ('Codex', 'yes')], checked='2026-09-01')
        result = self.recommend()
        self.assertEqual(result['inventory'], 'stale')
        self.assertFalse(result['recommend'])
        self.assertNotIn('lines', result)
        self.assertIn('/setup scan', result['reason'])

    def test_recommend_reads_the_detected_families_before_a_scan_is_saved(self):
        """Fresh machine (docs/specs/setup-simple.md): the first table shows the assignment from the scan preview."""
        before = self.host.read_bytes()
        self.assertFalse(self.recommend()['recommend'])
        with mock.patch('subprocess.run', side_effect=AssertionError('command run')), \
                mock.patch('socket.socket', side_effect=AssertionError('network')):
            code, out, err = self.cli('recommend', '--detected', 'claude:claude,codex')
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result['inventory'], 'detected')
        reviews = 'code-review, security-review, advisor, ui-review, docs-review'
        self.assertEqual(result['lines'], ['claude: levels 1-5; roles plan', f'codex: levels 1-5; roles {reviews}'])
        self.assertEqual(self.host.read_bytes(), before)
        self.assertFalse(self.plan.exists())
        args = [a for line in result['lines'] for a in ('--line', line)]
        code, out, err = self.cli('preview', '--judge', 'host', '--consent', 'yes', *args)
        self.assertEqual(code, 0, err)
        for bad in ('claude:claude,gemini', 'gemini:claude', 'claude:claude,claude', 'claude',
                    'claude:claude,', 'claude:claudealt'):
            code, out, _ = self.cli('recommend', '--detected', bad)
            self.assertEqual((code, out), (1, ''), bad)

    def test_detected_coordinator_without_its_program_matches_a_saved_scan(self):
        # Round 4, code B3: a desktop coordinator need not have its program on PATH. Round 5, code B3: with no
        # family on PATH at all (`codex:`) the answer matches the saved inventory too.
        for spec, rows in (('codex:claude', [('Claude Code', 'yes'), ('Codex', 'no')]),
                           ('codex:', [('Claude Code', 'no'), ('Codex', 'no')])):
            with self.subTest(detected=spec):
                code, out, err = self.cli('recommend', '--detected', spec)
                self.assertEqual(code, 0, err)
                detected = json.loads(out)
                self.inventory(rows + [('Antigravity', 'no'), ('ZCode', 'no')], coordinator='Codex')
                saved = self.recommend()
                if spec == 'codex:':
                    self.assertFalse(detected['recommend'])
                    self.assertIn('reason', detected)
                self.assertEqual({k: v for k, v in detected.items() if k != 'inventory'},
                                 {k: v for k, v in saved.items() if k != 'inventory'})

    def test_matrix_reference_asks_native_multiple_choice_first(self):
        text = (ROOT / 'skills/setup/references/matrix.md').read_text()
        for words in ('matrix_setup.py choices', '"Which AI helpers should vibecode use?"', '`multiSelect: true`',
                      'At most 4 options per question', 'Other', 'code-review, security-review, advisor', '"None"',
                      '(Recommended)', 'gets no matrix line', 'levels 1-5', 'request_user_input', 'ask_question',
                      'numbered choices', 'when no helper is chosen, skip the role questions', '2 to 4 options',
                      'up to two other chosen helpers', 'only through "Other"', 'does not name a chosen helper counts as "None"',
                      'more than 8 helpers', 'offer the unverified ones too', 'reason first', 'one quoted `--line` argument',
                      'loses its line', 'keeps its current levels, types, model and models'):
            self.assertIn(words, text)
        writer = load('matrix_setup_pattern', SCRIPT)
        self.assertIn('fully matches the helper-name pattern `%s`' % writer.am.NAME.pattern, text)
        self.assertLess(text.index('"Which AI helpers should vibecode use?"'), text.index('1. Levels:'))

    def test_writer_runs_no_command_and_makes_no_network_call(self):
        self.host.write_bytes(PREFIX + LEGACY)
        with mock.patch('subprocess.run', side_effect=AssertionError('command run')), \
                mock.patch('subprocess.Popen', side_effect=AssertionError('command run')), \
                mock.patch('socket.socket', side_effect=AssertionError('network')):
            self.preview()
            _, digest = self.migrate()
            self.assertEqual(self.cli('apply', '--digest', digest, '--consent', 'yes')[0], 0)
        text = SCRIPT.read_text()
        for word in ('subprocess', 'socket', 'urllib', 'os.environ'):
            self.assertNotIn(word, text)

    def tie(self, items, cost):
        """Part D2 step 4 over one tie group: every candidate scores the same on one vendor-reported benchmark."""
        writer = load('matrix_setup_tie', SCRIPT)
        evidence = {'classes': ['vendor-reported'], 'tie_margin': 2, 'benchmarks': [
            {'name': 'Bench', 'class': 'vendor-reported', 'read': '2026-12-01', 'rows': ['implement.fix'],
             'scores': {item['model']: 80 for item in items}}]}
        ranked, lines = writer.evidence_order('implement.fix', items, {'claude': 0, 'claudealt': 1, 'codex': 2},
                                              evidence, cost)
        return [writer.name_of(item) for item in ranked], [lines[id(item)] for item in ranked]

    def test_best_breaks_a_tie_of_one_family_by_rank_then_lower_effort(self):
        items = [{'install': 'claude', 'model': 'claude-sonnet-5-5', 'effort': 'medium'},
                 {'install': 'claudealt', 'model': 'claude-opus-5-5', 'effort': 'high'},
                 {'install': 'claudealt', 'model': 'claude-opus-5-5', 'effort': 'medium'}]
        names, lines = self.tie(items, 'best')
        self.assertEqual(names, ['claudealt claude-opus-5-5 medium', 'claudealt claude-opus-5-5 high',
                                 'claude claude-sonnet-5-5 medium'])
        self.assertTrue(all(line == 'Bench (vendor-reported, read 2026-12-01) 80; '
                                    'tie, best: higher rank first, then lower effort' for line in lines))
        installs = ['claude claude-sonnet-5-5 medium', 'claudealt claude-opus-5-5 high', 'claudealt claude-opus-5-5 medium']
        for cost in ('economical', 'balanced', None):
            names, lines = self.tie(items, cost)
            self.assertEqual(names, installs, cost)
            self.assertTrue(all(line.endswith('80; tie, cost unknown') for line in lines), cost)

    def test_best_keeps_installs_order_across_families_or_an_unknown_rank(self):
        opus = {'install': 'claudealt', 'model': 'claude-opus-5-5', 'effort': 'medium'}
        cases = [({'install': 'claude', 'model': 'claude-haiku-5-5', 'effort': 'low'},  # one family ...
                  {'install': 'codex', 'model': 'gpt-6.2-sol', 'effort': 'medium'}),  # ... and another
                 ({'install': 'claude', 'model': 'model-x', 'effort': 'low'},)]  # a rank the catalog does not know
        for others in cases:
            names, lines = self.tie([opus, *others], 'best')
            installs = sorted([opus, *others], key=lambda item: ['claude', 'claudealt', 'codex'].index(item['install']))
            self.assertEqual(names, [f"{i['install']} {i['model']} {i['effort']}" for i in installs])
            self.assertTrue(all(line.endswith('80; tie, cost unknown') for line in lines))


from tests import test_matrix_writer as matrix_fixtures


class MachineSettingsDiscovery(matrix_fixtures.Base):
    def test_preview_and_apply_show_and_keep_local_gateway(self):
        self.set_host(matrix_fixtures.BARE)
        install = {'levels': [1, 5], 'gateway': ['vendor-test'], 'local': True}
        payload = {'installs': {'codex': {'levels': [1, 5]}, 'claudegw': install}, 'rows': {}}
        out, token = self.preview(payload)
        self.assertIn('local gateways: claudegw\n', out)
        code, _, err = self.cli('apply', '--cells', self.cells(payload), '--yes', token)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(self.matrix.read_bytes())['installs']['claudegw'], install)
        out, token = self.preview({'rows': {}})
        self.assertIn('local gateways: claudegw\n', out)
        code, _, err = self.cli('apply', '--cells', self.cells({'rows': {}}), '--yes', token)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(self.matrix.read_bytes())['installs']['claudegw'], install)

    def test_conversion_keeps_a_filed_local_gateway(self):
        from tests.decision_matrix_fixture import host

        self.set_host(host(['claude: levels 1-5', 'codex: levels 1-5', 'claudegw: levels 1-5']))
        install = {'levels': [1, 5], 'gateway': ['vendor-test'], 'local': True}
        self.matrix.write_text(json.dumps({'schema': 1, 'consent': matrix_fixtures.TODAY,
                                          'installs': {'claudegw': install}, 'rows': {}}))
        self.matrix.chmod(0o600)
        code, out, err = self.cli('convert')
        self.assertEqual(code, 0, err)
        self.assertIn('local gateways: claudegw\n', out)
        code, _, err = self.cli('convert', '--yes', self.token(out))
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(self.matrix.read_bytes())['installs']['claudegw'], install)

    def convert_settings_fixture(self):
        from datetime import date
        transaction = self.writer.writer.transact
        day = date.fromisoformat(matrix_fixtures.TODAY)
        plan = transaction('convert', day=day)
        transaction('convert', token=plan.token, day=day)
        return self.root / 'settings.json'

    def test_settings_conversion_preview_expires_after_matrix_migration(self):
        self.set_host(matrix_fixtures.BARE + '## Route judgment\n- Instruction check: off\n')
        transaction = self.writer.writer.transact
        plan = transaction('convert')
        code, out, err = self.cli('migrate')
        self.assertEqual(code, 0, err)
        digest = out.split('Digest: ')[1].split()[0]
        self.assertEqual(self.cli('apply', '--digest', digest)[0], 0)
        with self.assertRaisesRegex(ValueError, 'preview stale'):
            transaction('convert', token=plan.token)
        self.assertFalse((self.root / 'settings.json').exists())

    def test_json_only_matrix_apply_preserves_settings_preview(self):
        self.set_host(matrix_fixtures.BARE)
        transaction = self.writer.writer.transact
        plan = transaction('convert')
        _, token = self.preview(matrix_fixtures.DOCS)
        self.assertEqual(self.cli('apply', '--cells', self.cells(matrix_fixtures.DOCS), '--yes', token)[0], 0)
        transaction('convert', token=plan.token)
        self.assertEqual(json.loads(self.matrix.read_bytes())['rows'], matrix_fixtures.DOCS['rows'])
        self.assertEqual(self.writer.settings.load(canonical_only=True).state('agents'), 'settings')

    def test_matrix_apply_refuses_a_root_relocated_before_its_lock(self):
        import data_location

        self.set_host(matrix_fixtures.BARE)
        _, token = self.preview(matrix_fixtures.DOCS)
        target = self.home / 'moved'
        _, _, move_token = data_location.preview(target)
        lock = self.writer.lock
        def move_before_lock(folder, root):
            data_location.apply(target, move_token, True)
            lock(folder, root)

        with mock.patch.object(self.writer, 'lock', side_effect=move_before_lock):
            code, _, err = self.cli('apply', '--cells', self.cells(matrix_fixtures.DOCS), '--yes', token)
        self.assertEqual(code, 3)
        self.assertIn('data root moved', err)
        self.assertEqual(self.writer.dr.consent_root(), target)
        self.assertFalse(self.matrix.exists())
        self.assertFalse((target / self.matrix.name).exists())

    def test_route_migration_keeps_explicit_instruction_check_off(self):
        self.set_host(matrix_fixtures.BARE + '## Instruction check\n- Instruction check: on\n'
                      '## Route judgment\n- Instruction check: on\n')
        destination = self.convert_settings_fixture()
        code, out, err = self.cli('migrate')
        self.assertEqual(code, 0, err)
        old_token = out.split('Digest: ')[1].split()[0]
        transaction = self.writer.writer.transact
        change = dict(area='instruction_check', value={'enabled': False})
        transaction('set', token=transaction('set', **change).token, **change)
        self.assertNotEqual(self.cli('apply', '--digest', old_token)[0], 0)
        code, out, err = self.cli('migrate')
        self.assertEqual(code, 0, err)
        self.assertIn('Instruction check in settings.json: off', out)
        self.assertEqual(self.cli('apply', '--digest', out.split('Digest: ')[1].split()[0])[0], 0)
        self.assertFalse(json.loads(destination.read_bytes())['instruction_check']['enabled'])
        self.assertNotIn('## Route judgment', self.host.read_text())

    def test_migrating_absent_instruction_check_needs_its_own_approval(self):
        self.set_host(matrix_fixtures.BARE + '## Route judgment\n- Instruction check: on\n')
        path = self.convert_settings_fixture()
        before = self.host.read_bytes(), path.read_bytes()
        code, out, err = self.cli('migrate')
        self.assertEqual(code, 3)
        self.assertIn('Enable instruction check?', err)
        self.assertNotIn('Digest:', out)
        self.assertEqual((self.host.read_bytes(), path.read_bytes()), before)
        code, out, err = self.cli('migrate', '--approve-instruction-check')
        self.assertEqual(code, 0, err)
        self.assertIn('Instruction check in settings.json: on', out)
        self.assertEqual(self.cli('apply', '--digest', out.split('Digest: ')[1].split()[0])[0], 0)
        self.assertTrue(self.writer.settings.instruction_check())
        self.assertNotIn('## Route judgment', self.host.read_text())

    def test_migration_refuses_invalid_settings_before_asking_for_consent(self):
        self.set_host(matrix_fixtures.BARE + '## Route judgment\n- Instruction check: on\n')
        path = self.convert_settings_fixture()
        host = self.host.read_bytes()
        document = json.loads(path.read_bytes())
        for change, refusal in (({'schema': 2}, 'unsupported'), ({'extra': True}, 'invalid: unknown-key')):
            with self.subTest(refusal=refusal):
                raw = json.dumps({**document, **change}).encode()
                path.write_bytes(raw)
                for flags in ((), ('--approve-instruction-check',)):
                    code, out, err = self.cli('migrate', *flags)
                    self.assertEqual(code, 3)
                    self.assertIn('settings ' + refusal, err)
                    self.assertNotIn('Enable instruction check?', err)
                    self.assertNotIn('Digest:', out)
                self.assertEqual((self.host.read_bytes(), path.read_bytes()), (host, raw))

    def test_migration_refuses_settings_changed_after_its_value_was_read(self):
        self.set_host(matrix_fixtures.BARE + '## Route judgment\n- Instruction check: on\n')
        path = self.convert_settings_fixture()
        module = self.writer.writer
        original = module.source
        document = json.loads(path.read_bytes())
        self.assertNotIn('instruction_check', document)
        newer = module.encode({**document, 'instruction_check': {'enabled': False}})
        calls = []

        def off_after_first_read(folder, **kwargs):
            result = original(folder, **kwargs)
            calls.append(result[1])
            if len(calls) == 1:
                path.write_bytes(newer)
            return result

        host = self.host.read_bytes()
        with mock.patch.object(module, 'source', side_effect=off_after_first_read):
            code, out, err = self.cli('migrate', '--approve-instruction-check')
        self.assertNotEqual(code, 0)
        self.assertIn('preview stale', err)
        self.assertNotIn('Digest:', out)
        self.assertEqual(len(calls), 2)
        self.assertEqual((self.host.read_bytes(), path.read_bytes()), (host, newer))
        self.assertFalse(self.writer.settings.instruction_check())

    def test_both_conversion_orders_keep_discovery_answers(self):
        from tests.decision_matrix_fixture import host
        source = host(['claude: levels 1-5', 'codex: levels 1-5'], blocked=('codex',))
        source += ('## Quota probe\n- Quota probe: on\n- Date: 2026-11-09\n- Agents: claude\n'
                   '- Claude config: claudealt: /opt/synthetic/old\n')
        results = []
        for settings_first in (True, False):
            self.set_host(source)
            with self.subTest(settings_first=settings_first):
                if settings_first:
                    self.convert_settings_fixture()
                code, out, err = self.cli('convert')
                self.assertEqual(code, 0, err)
                self.assertEqual(self.cli('convert', '--yes', self.token(out))[0], 0)
                if not settings_first:
                    self.convert_settings_fixture()
                with mock.patch.object(self.writer.settings, 'load', wraps=self.writer.settings.load) as loader, \
                        mock.patch.object(self.writer.dm.quota_probe, 'read_installs', return_value={}):
                    code, out, err = self.cli('discover')
                    self.assertEqual(code, 0, err)
                    loader.assert_called_once_with(canonical_only=True)
                result = json.loads(out)
                settings = self.writer.settings
                snap = settings.load(canonical_only=True)
                rows = settings.agents(snap, inventory=True)
                for entry in result['installs']:
                    row = rows[entry['family']]
                    self.assertEqual(entry['present'], row['present'] == 'yes')
                self.assertEqual(result['coordinator'], settings.coordinator(snap))
                self.assertEqual(result['reach'], {family: sorted(settings.reach(snap, family)[1])
                                                   for family in settings.FAMILIES})
                self.assertEqual(result['quota_installs'], {family: sorted(record['configs']) for family, record
                                                           in settings.quota_probe(snap, inventory=True).items()})
                results.append(result)
                self.matrix.unlink()
                (self.root / 'settings.json').unlink()
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0]['reach']['claude'], ['codex'])
        self.assertIn('claudealt', results[0]['quota_installs']['claude'])

    def test_matrix_apply_refuses_changed_machine_answers(self):
        from copy import deepcopy
        from tests.test_settings_states import QUOTA

        self.set_host(matrix_fixtures.BARE)
        path = self.convert_settings_fixture()
        data = json.loads(path.read_bytes())
        agents = data['agents']
        agents['inventory']['codex']['allowed_models'] = 'gpt-5'
        reach = data['reach']
        reach['codex']['claude'] = 'no'
        floors = deepcopy(QUOTA)
        floors['weekly_floors']['claude/claudealt'] = 35
        for key, view, value in (('reach', 'exclusion', reach), ('quota_probe', 'inventory', QUOTA),
                                 ('quota_probe', 'weekly floors', floors), ('agents', 'allowlist', agents)):
            with self.subTest(view=view):
                _, token = self.preview(matrix_fixtures.DOCS)
                transaction = self.writer.writer.transact
                plan = transaction('set', area=key, value=value)
                transaction('set', area=key, value=value, token=plan.token, approvals=plan.consent)
                code, _, err = self.cli('apply', '--cells', self.cells(matrix_fixtures.DOCS), '--yes', token)
                self.assertEqual(code, 3, err)
                self.assertIn('preview stale', err)
                self.assertFalse(self.matrix.exists())


if __name__ == '__main__':
    unittest.main()
