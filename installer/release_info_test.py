"""
Checks release_info.py in a temporary git repository. Run it with: python installer/release_info_test.py
"""
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import release_info


class ReleaseInfoTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.git('init', '--quiet')
        for path in release_info.PLUGIN_FILES:
            self.set_version(path, '0.9.0')
        self.commit()

    def git(self, *arguments):
        subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.org', '-c',
                        'commit.gpgsign=false', '-c', 'tag.gpgsign=false', *arguments], check=True, capture_output=True)

    def commit(self):
        self.git('add', '--all')
        self.git('commit', '--quiet', '--allow-empty', '--message', 'Change')

    def set_version(self, path, version):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(f"import logging\n\n__version__ = '{version}'\n", encoding='utf-8')

    def output(self):
        script = Path(release_info.__file__).resolve()
        lines = subprocess.run([sys.executable, script], check=True, capture_output=True, encoding='utf-8').stdout
        return dict(line.split('=') for line in lines.splitlines())

    def test_first_release(self):
        self.git('tag', 'v1.0.0')   # Not one of these releases
        today = datetime.now(timezone.utc).strftime('%Y.%m.%d')
        self.assertEqual(self.output(), {'build_date': today, 'is_due': 'true'})

    def test_nothing_raised(self):
        self.git('tag', '2026.01.02')
        self.commit()
        self.assertEqual(self.output()['is_due'], 'false')

    def test_raised(self):
        self.git('tag', '2026.01.02')
        self.set_version(release_info.PLUGIN_FILES[2], '0.10.0')
        self.assertEqual(self.output()['is_due'], 'true')
        self.assertEqual(release_info.raised_plugins('2026.01.02'), ['songsyncplugin 0.10.0'])

    def test_lowered(self):
        self.git('tag', '2026.01.02')
        self.set_version(release_info.PLUGIN_FILES[2], '0.8.9')
        self.assertEqual(self.output()['is_due'], 'false')

    def test_compares_with_the_last_release(self):
        self.git('tag', '2026.01.02.2')
        self.set_version(release_info.PLUGIN_FILES[0], '1.0.0')
        self.commit()
        self.git('tag', '2026.01.02.10')
        self.assertEqual(self.output()['is_due'], 'false')

    def test_new_plugin(self):
        Path(release_info.PLUGIN_FILES[3]).unlink()
        self.commit()
        self.git('tag', '2026.01.02')
        self.set_version(release_info.PLUGIN_FILES[3], '0.1.0')
        self.assertEqual(release_info.raised_plugins('2026.01.02'), ['wpsofficeplugin 0.1.0'])

    def test_version_that_cannot_be_read(self):
        self.git('tag', '2026.01.02')
        self.set_version(release_info.PLUGIN_FILES[0], '1.0-beta')
        with self.assertRaises(SystemExit):
            release_info.raised_plugins('2026.01.02')

    def test_several_releases_on_a_day(self):
        tags = ['2026.12.23', '2026.12.23.1', '2026.12.22']
        self.assertEqual(release_info.next_build_date('2026.12.23', tags), '2026.12.23.2')
        self.assertEqual(release_info.next_build_date('2026.12.24', tags), '2026.12.24')


if __name__ == '__main__':
    unittest.main()
