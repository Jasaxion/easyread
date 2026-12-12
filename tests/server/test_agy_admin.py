"""Antigravity CLI administrative commands: official installer, login and status."""
import contextlib
import importlib.util
import io
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from easyread.server import terminal

spec = importlib.util.spec_from_file_location('agy_admin', Path(__file__).resolve().parents[2] / 'docker/cli.py')
admin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(admin)


class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._body


class AgyAdminTest(unittest.TestCase):
    def invoke(self, *args):
        with patch('sys.argv', ['easyread-cli', *args]), patch('easyread.app.proxy.apply_saved'), contextlib.redirect_stdout(io.StringIO()):
            admin.main()

    def test_install_downloads_official_script_and_cleans_temp_file(self):
        seen_paths = []

        def fake_run(cmd, check=False):
            if cmd[0] == 'bash':
                seen_paths.append(Path(cmd[1]))
                self.assertEqual(cmd[2], '--dir')
                self.assertTrue(Path(cmd[1]).is_file())
            return SimpleNamespace(returncode=0)

        with patch.object(admin.urllib.request, 'urlopen', return_value=_FakeResponse(b'#!/bin/bash\nexit 0\n')) as fetch, \
                patch.object(admin.subprocess, 'run', side_effect=fake_run) as run:
            self.invoke('install', 'agy')
        fetch.assert_called_once_with(admin.AGY_INSTALL_URL, timeout=30)
        self.assertEqual(run.call_args_list[0].args[0][0], 'bash')
        self.assertEqual(run.call_args_list[1].args[0], ['agy', '--version'])
        self.assertTrue(seen_paths and not seen_paths[0].exists())

    def test_login_uses_no_browser_and_auth_status_uses_login_status(self):
        with patch.object(admin.os, 'execvp') as execute:
            self.invoke('login', 'agy')
        execute.assert_called_once_with('agy', ['agy', 'login', '--no-browser'])
        with patch.object(admin.os, 'execvp') as execute:
            self.invoke('auth-status', 'agy')
        execute.assert_called_once_with('agy', ['agy', 'login', '--status'])

    def test_update_uses_native_updater_when_installed(self):
        with patch.object(admin.shutil, 'which', return_value='/home/easyread/.local/bin/agy'), \
                patch.object(admin.subprocess, 'run') as run:
            self.invoke('update', 'agy')
        self.assertEqual(run.call_args_list[0].args[0], ['agy', 'update'])
        self.assertEqual(run.call_args_list[1].args[0], ['agy', '--version'])

    def test_terminal_status_and_actions_include_agy(self):
        with patch.object(terminal.shutil, 'which', side_effect=lambda name: '/bin/agy' if name == 'agy' else None), \
                patch.object(terminal.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='1.5.30\n', stderr='')) as run:
            result = terminal.status()
        agy = next(item for item in result['items'] if item['id'] == 'agy')
        self.assertEqual(agy, {'id': 'agy', 'installed': True, 'version': '1.5.30'})
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ['/bin/agy', '--version'])
        self.assertTrue({'agy-login', 'agy-status', 'agy-install', 'agy-update'} <= terminal.ACTIONS)


if __name__ == '__main__':
    unittest.main()
