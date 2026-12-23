"""
Prints the build date for the installers, and whether to publish a release, as lines for GitHub's $GITHUB_OUTPUT.

A release is due when a plugin's ``__version__`` is higher than in the last release, or when there is no release yet.
Releases are tagged with their build date: 2026.12.23, and 2026.12.23.1 for the second one on a day.
"""
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

PLUGIN_FILES = [
    'songselect/songselect/songselectplugin.py',
    'interactive-editor/interactiveeditor/interactiveeditorplugin.py',
    'songsync/songsync/songsyncplugin.py',
    'wps-office/wpsoffice/wpsofficeplugin.py',
    'service-automation/serviceautomation/serviceautomationplugin.py',
    'tweaks/tweaks/tweaksplugin.py',
    'toolbox-updates/toolboxupdates/toolboxupdatesplugin.py',
]
RELEASE_TAG = re.compile(r'\d{4}\.\d\d\.\d\d(\.\d+)?')
VERSION_LINE = re.compile(r"^__version__ = '(\d+(?:\.\d+)*)'", re.MULTILINE)


def git(*arguments):
    return subprocess.run(['git', *arguments], check=True, capture_output=True, encoding='utf-8').stdout


def as_numbers(version):
    return [int(number) for number in version.split('.')]


def read_version(code, path):
    match = VERSION_LINE.search(code)
    if not match:
        raise SystemExit(f'No __version__ like 1.2.3 in {path}')
    return match.group(1)


def next_build_date(today, tags):
    """
    The date, with a number behind it when there is a release of that date.
    """
    build_date = today
    number = 0
    while build_date in tags:
        number += 1
        build_date = f'{today}.{number}'
    return build_date


def raised_plugins(last_tag):
    """
    The plugins with a higher version than in a release, and those it did not have, such as 'songsyncplugin 0.4.1'.
    """
    released_files = git('ls-tree', '-r', '--name-only', last_tag).splitlines()
    raised = []
    for path in PLUGIN_FILES:
        version = read_version(Path(path).read_text(encoding='utf-8'), path)
        if path in released_files:
            released = read_version(git('show', f'{last_tag}:{path}'), path)
            if as_numbers(version) <= as_numbers(released):
                continue
        raised.append(f'{Path(path).stem} {version}')
    return raised


def main():
    tags = [tag for tag in git('tag', '--list').splitlines() if RELEASE_TAG.fullmatch(tag)]
    is_due = not tags or bool(raised_plugins(max(tags, key=as_numbers)))
    print('build_date=' + next_build_date(datetime.now(timezone.utc).strftime('%Y.%m.%d'), tags))
    print('is_due=' + str(is_due).lower())


if __name__ == '__main__':
    main()
