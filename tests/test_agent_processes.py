"""The load guard reads only its fixed process-table columns."""
import importlib.util
import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('agent_processes_test', ROOT / 'scripts/agent_processes.py')
ap = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ap)


class ProcessTest(unittest.TestCase):
    def test_ps_path_checks_disable_without_spawning(self):
        for mode, uid in ((stat.S_IFLNK | 0o755, 0), (stat.S_IFREG | 0o775, 0),
                          (stat.S_IFREG | 0o757, 0), (stat.S_IFREG | 0o755, 42)):
            with self.subTest(mode=mode, uid=uid), mock.patch.object(ap.os, 'lstat', return_value=SimpleNamespace(st_mode=mode, st_uid=uid)), \
                    mock.patch.object(ap.subprocess, 'Popen') as spawn:
                with self.assertRaisesRegex(OSError, 'ps unavailable'):
                    ap.group_load(4)
                spawn.assert_not_called()

    def test_execution_contract_and_bounded_output(self):
        # A local Python stand-in exercises pipes, cap, timeout, nonzero exit and
        # process-group cleanup without reading the machine's process table.
        real_popen = subprocess.Popen
        for program, error in (("print('4 80.0 S')", None),
                               ('import sys; sys.exit(3)', OSError),
                               ("print('x' * 300000)", ValueError),
                               ('import time; time.sleep(10)', TimeoutError)):
            calls = []
            def spawn(argv, **kwargs):
                calls.append((argv, kwargs))
                return real_popen([sys.executable, '-I', '-c', program], **kwargs)
            with mock.patch.object(ap, 'resolve_ps', return_value='/usr/bin/ps'), \
                    mock.patch.object(ap.subprocess, 'Popen', side_effect=spawn), \
                    mock.patch.object(ap.os, 'killpg', wraps=os.killpg) as kill:
                if error:
                    with self.assertRaises(error):
                        ap.group_load(4)
                else:
                    self.assertEqual(ap.group_load(4), (80.0, 0))
                if error is OSError or error is None:
                    kill.assert_not_called()  # wait() reaped the child and freed its group id
                else:
                    kill.assert_called_once()
            argv, kwargs = calls[0]
            self.assertEqual(argv, ['/usr/bin/ps', '-ax', '-o', 'pgid=', '-o', 'pcpu=', '-o', 'state='])
            self.assertEqual(set(kwargs['env']), {'PATH', 'LC_ALL'})
            self.assertTrue(kwargs['start_new_session'])
            self.assertFalse(kwargs.get('shell', False))
            self.assertEqual(kwargs['cwd'], '/')

    def test_load_guard_ps_has_only_fixed_numeric_and_state_columns(self):
        real_popen = subprocess.Popen

        def spawn(argv, **kwargs):
            self.assertEqual(argv, ['/usr/bin/ps', '-ax', '-o', 'pgid=', '-o', 'pcpu=', '-o', 'state='])
            self.assertEqual(set(kwargs['env']), {'PATH', 'LC_ALL'})
            self.assertEqual(kwargs['cwd'], '/')
            self.assertTrue(kwargs['start_new_session'])
            self.assertFalse(kwargs.get('shell', False))
            return real_popen([sys.executable, '-I', '-c', 'print("4 350.0 S\\n5 200.0 R\\n5 40.0 S")'], **kwargs)

        with mock.patch.object(ap, 'resolve_ps', return_value='/usr/bin/ps'), \
                mock.patch.object(ap.subprocess, 'Popen', side_effect=spawn):
            self.assertEqual(ap.group_load(4), (350.0, 240.0))


if __name__ == '__main__':
    unittest.main()
