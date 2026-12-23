#!/usr/bin/env bash
# Checks install.sh on macOS and Linux: choosing, updating, removing, backing up and uninstalling plugins.
#
# Everything happens in a temporary folder, from an archive built by build-tar.sh. HOME is moved there too, so a real
# OpenLP is never touched. OpenLP must not be running. Needs python3. With PyQt5 for it, the settings are also written
# by Qt itself; set REQUIRE_QT=1 to fail without it.
#
#   bash installer/install-test.sh
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
sandbox=$(mktemp -d "${TMPDIR:-/tmp}/openlp-toolbox-installer-test.XXXXXX")
sandbox=$(cd "$sandbox" && pwd -P)
failures=0
openlp_pid=''

cleanup() {
    if [ -n "$openlp_pid" ]; then kill "$openlp_pid" 2>/dev/null || true; fi
    if [ "$failures" -eq 0 ] && [ "${finished:-}" = 1 ]; then rm -rf "${sandbox:?}"
    else echo "Sandbox kept for inspection: $sandbox"; fi
}
trap cleanup EXIT

# check WHAT COMMAND...
check() {
    local what=$1
    shift
    if "$@"; then echo "  ok    $what"; else echo "  FAIL  $what"; failures=$((failures + 1)); fi
}
not() { if "$@"; then return 1; fi; }
same() { if [ "$1" != "$2" ]; then printf '        expected: %s\n        found:    %s\n' "$2" "$1"; return 1; fi; }
holds() { case $1 in *"$2"*) ;; *) printf '        no "%s" in: %s\n' "$2" "$1"; return 1 ;; esac; }

python=$(command -v python3)
unset XDG_DATA_HOME XDG_CONFIG_HOME DISPLAY WAYLAND_DISPLAY SUDO_USER
export HOME=$sandbox/home
mkdir -p "$HOME"
case $(uname -s) in
    Darwin) os=macos; data="$HOME/Library/Application Support/openlp/Data"; backups="${data%/Data}/songsync-backups" ;;
    *) os=linux; data=$HOME/.local/share/openlp; backups=$data/songsync-backups ;;
esac
contrib=$data/contrib
settings=$sandbox/settings/OpenLP.plist   # The same name for both: "defaults" wants a .plist
mkdir -p "$sandbox/settings"

archive=$(BUILD_DATE=2026.12.23.1 bash "$repo/installer/build-tar.sh" "$sandbox/dist")
tar -C "$sandbox" -xzf "$archive"
setup="$sandbox/OpenLP-Toolbox/install.sh"

# Runs the installer without a terminal. Leaves its output in $output and its exit code in $code.
run() {
    code=0
    output=$("$BASH" "$setup" --settings "$settings" "$@" </dev/null 2>&1) || code=$?
}
# Like run, but in a terminal in which $1 is typed
run_in_terminal() {
    local input=$1
    shift
    code=0
    output=$("$python" "$sandbox/terminal.py" "$input" "$BASH" "$setup" --settings "$settings" --no-dialogs "$@" 2>&1) ||
        code=$?
}
cat >"$sandbox/terminal.py" <<'PYTHON'
import os
import pty
import sys

pid, terminal = pty.fork()
if pid == 0:
    os.execv(sys.argv[2], sys.argv[2:])
os.write(terminal, sys.argv[1].encode())
output = b''
while True:
    try:
        block = os.read(terminal, 4096)
    except OSError:   # Linux: the other side was closed
        break
    if not block:
        break
    output += block
print(output.decode().replace('\r', ''))
status = os.waitpid(pid, 0)[1]
sys.exit(os.WEXITSTATUS(status) if os.WIFEXITED(status) else 99)
PYTHON

source_of() {
    case $1 in
        songselect) echo "$repo/songselect/songselect" ;;
        interactiveeditor) echo "$repo/interactive-editor/interactiveeditor" ;;
        songsync) echo "$repo/songsync/songsync" ;;
        serviceautomation) echo "$repo/service-automation/serviceautomation" ;;
        tweaks) echo "$repo/tweaks/tweaks" ;;
        toolboxupdates) echo "$repo/toolbox-updates/toolboxupdates" ;;
    esac
}
# Exactly these plugins and Toolbox Updates are there, each with exactly the files of the repository
has_exactly() {
    local name
    set -- "$@" toolboxupdates
    same "$(ls -A "$contrib/plugins" | sort | tr '\n' ' ')" "$(printf '%s\n' "$@" | sort | tr '\n' ' ')" || return 1
    same "$(ls -A "$contrib")" plugins || return 1
    for name in "$@"; do
        diff -r -x __pycache__ "$(source_of "$name")" "$contrib/plugins/$name" || return 1
        same "$(find "$contrib/plugins/$name" -name __pycache__)" '' || return 1
    done
}
add_leftovers() {
    mkdir -p "$contrib/plugins/$1/__pycache__" "$contrib/plugins/$1/lib/__pycache__"
    echo old >"$contrib/plugins/$1/dropped_module.py"
    echo old >"$contrib/plugins/$1/lib/dropped_module.py"
    echo old >"$contrib/plugins/$1/__pycache__/x.pyc"
    echo old >"$contrib/plugins/$1/lib/__pycache__/x.pyc"
}
# Toolbox Updates under its old name, as an earlier release installed it
add_old_updater() {
    cp -R "$(source_of toolboxupdates)" "$contrib/plugins/pluginupdates"
    mv "$contrib/plugins/pluginupdates/toolboxupdatesplugin.py" "$contrib/plugins/pluginupdates/pluginupdatesplugin.py"
    add_leftovers pluginupdates
}
add_data() {
    mkdir -p "$1/songsync" "$1/songs"
    printf 'songsync %s' "$2" >"$1/songsync/songsync.sqlite"
    printf 'songs %s' "$2" >"$1/songs/songs.sqlite"
    echo 'leave me' >"$1/songs/not-a-database.txt"
}
backup_count() { find "$backups" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | wc -l | tr -d ' '; }
last_backup() { find "$backups" -mindepth 1 -maxdepth 1 -type d | sort | tail -n 1; }
# macOS caches settings, also those of a removed file
clear_settings() {
    if [ "$os" = macos ]; then defaults delete "$settings" >/dev/null 2>&1 || true; fi
    rm -f "$settings"
}
# save_data_path JSON: as OpenLP does
save_data_path() {
    clear_settings
    if [ "$os" = macos ]; then
        defaults write "$settings" 'advanced.data path' -string "$1"
    else
        printf '[advanced]\nx=1\ndata%%20path="%s"\n\n[core]\ndata%%20path=/wrong\n' \
            "$(printf '%s' "$1" | sed 's/[\\"]/\\&/g')" >"$settings"
    fi
}
data_folder_shown() { run --show; printf '%s\n' "$output" | sed -n 's/^Data folder: //p'; }

echo 'First install, no OpenLP data yet'
run --unattended
check 'it succeeds' same "$code" 0
check 'all plugins are installed' has_exactly songselect interactiveeditor songsync serviceautomation tweaks
check 'nothing to back up, no backup made' same "$(backup_count)" 0

check 'it knows its build date' holds "$("$BASH" "$setup" --help)" 'OpenLP Toolbox (2026.12.23.1)'
check 'it also runs from the repository' holds "$("$BASH" "$repo/installer/install.sh" --help)" 'OpenLP Toolbox (the repo'

echo 'Newer and older plugins'
songsync_file=$contrib/plugins/songsync/songsyncplugin.py
songsync_version=$(sed -n "s/^__version__ = '\(.*\)'.*/\1/p" "$songsync_file")
set_version() {
    sed "s/^__version__ = .*/__version__ = '$1'/" "$songsync_file" >"$sandbox/plugin.py"
    cp "$sandbox/plugin.py" "$songsync_file"
}
for version in 99.0.0 "$songsync_version.1" "${songsync_version%.*}.100"; do
    set_version "$version"
    run --unattended
    check "$version is newer and kept" grep -qx "__version__ = '$version'" "$songsync_file"
    check 'it says so' holds "$output" "Kept: SongSync $version"
done
run_in_terminal $'q\n'
check 'the list shows the newer version' holds "$output" "SongSync ${songsync_version%.*}.100 -"
for version in 0.0.99 "$songsync_version" nonsense; do
    set_version "$version"
    run --unattended
    check "$version is replaced" has_exactly songselect interactiveeditor songsync serviceautomation tweaks
done
set_version 99.0.0
run --plugins songselect,interactiveeditor
check 'a newer one can still be removed' has_exactly songselect interactiveeditor
run --plugins songselect,interactiveeditor,songsync,serviceautomation,tweaks

echo 'Choosing plugins'
add_leftovers songsync
add_leftovers interactiveeditor
add_data "$data" v1
run --plugins songselect,songsync
check 'it succeeds' same "$code" 0
check 'the plugin left out is removed, stale files are gone' has_exactly songselect songsync
check 'the data folder is untouched' same "$(cat "$data/songsync/songsync.sqlite")" 'songsync v1'
check 'one backup made' same "$(backup_count)" 1
check 'the databases are backed up, and nothing else' same \
    "$(cd "$(last_backup)" && find . -type f | sort | tr '\n' ' ')" './README.txt ./songs/songs.sqlite ./songsync/songsync.sqlite '
check 'the backup is right' same "$(cat "$(last_backup)/songs/songs.sqlite")" 'songs v1'

echo 'Mistakes change nothing'
for arguments in '--plugins songsync,nonsense' '--plugins' '--nonsense' '--no-dialogs'; do
    # shellcheck disable=SC2086
    run $arguments
    check "'$arguments' is refused" same "$code" 1
done
code=0
SUDO_USER=someone "$BASH" "$setup" --unattended >/dev/null 2>&1 || code=$?
check 'sudo is refused' same "$code" 1
check 'the plugins are as they were' has_exactly songselect songsync
check 'no backup was made' same "$(backup_count)" 1

echo 'Moved data folder'
moved="$sandbox/Música da igreja 🎵/Open\"LP"
moved_json=$("$python" -c '
import json, pathlib, sys
print(json.dumps({"parts": pathlib.Path(sys.argv[1]).parts, "json_meta": {"class": "Path", "version": 1}}))' "$moved")
save_data_path "$moved_json"
check 'it is read from the settings' same "$(data_folder_shown)" "$moved"
add_data "$moved" moved
add_old_updater
run --unattended
check 'Toolbox Updates is removed under its old name' holds "$output" 'Removed: Plugin Updates'
check 'the same plugins are installed, in the usual place' has_exactly songselect songsync
check 'the backup is of the moved folder' same "$(cat "$(last_backup)/songs/songs.sqlite")" 'songs moved'
save_data_path '{"unknown": 1}'
run --unattended
check 'settings it cannot read are refused' same "$code" 1
if "$python" -c 'import PyQt5.QtCore' 2>/dev/null; then
    usual_settings=$settings
    settings=$sandbox/settings/Qt.plist
    "$python" - "$settings" "$moved_json" "$os" <<'PYTHON'
import sys
from PyQt5.QtCore import QSettings
file, value, os_name = sys.argv[1:]
settings = QSettings(file, QSettings.NativeFormat if os_name == 'macos' else QSettings.IniFormat)
settings.setValue('advanced/data path', value)
settings.setValue('core/x', 1)
PYTHON
    check 'it is read from settings written by Qt' same "$(data_folder_shown)" "$moved"
    settings=$usual_settings
    # As OpenLP's core/app.py does. Only asks for the name: on macOS, the settings are the real ones.
    qt_settings=$("$python" -c '
from PyQt5.QtCore import QCoreApplication, QSettings
app = QCoreApplication([])
app.setOrganizationName("OpenLP")
app.setApplicationName("OpenLP")
app.setOrganizationDomain("openlp.org")
print(QSettings().fileName())')
    shown=$("$BASH" "$setup" --show | sed -n 's/^Settings: //p')
    if [ "$os" = macos ]; then shown=Library/Preferences/$shown.plist; fi
    check 'Qt keeps the settings where the installer looks' holds "$qt_settings" "$shown"
elif [ "${REQUIRE_QT:-}" = 1 ]; then
    check 'PyQt5 is there' false
else
    echo '  skip  settings written by Qt: no PyQt5'
fi
clear_settings

echo 'OpenLP is running'
mkdir -p "$sandbox/bin-openlp"
echo 'import time; time.sleep(60)' >"$sandbox/bin-openlp/openlp"
kinds=script
if [ "$os" = macos ]; then
    kinds='script app'
    mkdir -p "$sandbox/My Apps/OpenLP.app/Contents/MacOS"
    cp /bin/sleep "$sandbox/My Apps/OpenLP.app/Contents/MacOS/OpenLP"
fi
for kind in $kinds; do
    case $kind in
        script) "$python" "$sandbox/bin-openlp/openlp" & ;;
        app) "$sandbox/My Apps/OpenLP.app/Contents/MacOS/OpenLP" 60 & ;;
    esac
    openlp_pid=$!
    sleep 1
    check "$kind: it is running" kill -0 "$openlp_pid"
    run --plugins songselect
    check "$kind: it is refused" same "$code" 1
    check "$kind: it says why" holds "$output" 'OpenLP is running'
    kill "$openlp_pid" 2>/dev/null || true
    wait "$openlp_pid" 2>/dev/null || true
    openlp_pid=''
done
check 'nothing was changed' has_exactly songselect songsync

echo 'Backup that fails'
echo 'a file' >"$sandbox/not-a-folder"
run --plugins songselect --backup-dir "$sandbox/not-a-folder/backups"
check 'it stops' same "$code" 1
check 'nothing was changed' has_exactly songselect songsync

echo 'Asking in the terminal'
run_in_terminal $'q\n'
check 'quitting changes nothing' has_exactly songselect songsync
run_in_terminal $'3\n\nn\n'
check 'not confirming a removal changes nothing' has_exactly songselect songsync
run_in_terminal $'2\n3\n\ny\n'
check 'it succeeds' same "$code" 0
check 'it starts from the installed plugins' holds "$output" '2 [ ] Interactive Editor'
check 'the choice is installed' has_exactly songselect interactiveeditor

echo 'Asking in windows'
# Stand-ins: they log what they are asked and answer with $ANSWER
mkdir -p "$sandbox/bin"
for name in zenity kdialog osascript; do
    # shellcheck disable=SC2016
    printf '#!/bin/sh\nprintf "%%s\\n" "$@" >>"$DIALOG_LOG"\nprintf "%%b" "$ANSWER"\nexit "${ANSWER_CODE:-0}"\n' \
        >"$sandbox/bin/$name"
    chmod +x "$sandbox/bin/$name"
done
export DIALOG_LOG=$sandbox/dialog.log
usual_path=$PATH
export PATH=$sandbox/bin:$PATH
unset SSH_CONNECTION
label=$(run --show; printf '%s\n' "$output" | sed -n 's/^SongSelect in Your Browser: /SongSelect in Your Browser /p')
label="$label - import songs from CCLI SongSelect"
if [ "$os" = macos ]; then
    asking='osascript'
else
    asking='zenity kdialog'
    export DISPLAY=:99
fi
for name in $asking; do
    run --plugins songselect,interactiveeditor
    if [ "$name" = kdialog ]; then rm "$sandbox/bin/zenity"; fi
    if [ "$name" = kdialog ] && command -v zenity >/dev/null; then echo '  skip  kdialog: zenity is installed'; continue; fi
    : >"$DIALOG_LOG"
    ANSWER='' ANSWER_CODE=1 run
    check "$name: cancelling is noticed" same "$code" 1
    check "$name: cancelling changes nothing" has_exactly songselect interactiveeditor
    case $name in
        osascript) answer=$label ;;
        *) answer='songselect\n' ;;
    esac
    ANSWER=$answer run
    check "$name: the choice is installed" has_exactly songselect
    check "$name: it was asked" holds "$(cat "$DIALOG_LOG")" "$label"
done
export PATH=$usual_path
unset DISPLAY
if [ "$os" = macos ]; then
    number=0
    # The scripts are only run by a person: check that they compile
    while IFS= read -r line; do
        case $line in
            *"<<'SCRIPT'") number=$((number + 1)); script=$sandbox/script$number.applescript; : >"$script" ;;
            SCRIPT) check "AppleScript $number compiles" osacompile -o "$sandbox/script$number.scpt" "$script"; script='' ;;
            *) if [ -n "${script:-}" ]; then printf '%s\n' "$line" >>"$script"; fi ;;
        esac
    done <"$setup"
    check 'both AppleScripts were found' same "$number" 2
fi

if [ "$os" = linux ]; then
    echo 'Linux folders'
    check 'XDG_DATA_HOME is used' holds "$(XDG_DATA_HOME=$sandbox/xdg "$BASH" "$setup" --show)" \
        "Plugins folder: $sandbox/xdg/openlp/contrib/plugins"
    flatpak=$sandbox/flatpak-home/.var/app/org.openlp.OpenLP
    mkdir -p "$flatpak"
    output=$(HOME=$sandbox/flatpak-home "$BASH" "$setup" --show --flatpak)
    check 'the Flatpak has its own plugins folder' holds "$output" "Plugins folder: $flatpak/data/openlp/contrib/plugins"
    check 'the Flatpak has its own settings' holds "$output" "Settings: $flatpak/config/OpenLP/OpenLP.conf"
    if ! command -v openlp >/dev/null; then
        output=$(HOME=$sandbox/flatpak-home "$BASH" "$setup" --show)
        check 'the Flatpak is found when it is the only one' holds "$output" "Data folder: $flatpak/data/openlp"
        mkdir -p "$sandbox/flatpak-home/.local/share/openlp"
        output=$(HOME=$sandbox/flatpak-home "$BASH" "$setup" --show)
        check 'the normal OpenLP goes first' holds "$output" "Data folder: $sandbox/flatpak-home/.local/share/openlp"
    fi
fi

echo 'Old backups'
for day in 1 2 3 4 5 6; do mkdir -p "$backups/2000-01-0$day-000000"; done
mkdir -p "$backups/my own copy"
run --unattended
check 'the newest 5 are kept' same "$(find "$backups" -mindepth 1 -maxdepth 1 -name '2*' | wc -l | tr -d ' ')" 5
check 'the oldest went first' not test -e "$backups/2000-01-01-000000"
check 'other folders are kept' test -d "$backups/my own copy"

echo 'A linked development checkout'
rm -rf "${contrib:?}/plugins/songsync"
mkdir -p "$sandbox/checkout"
cp -R "$repo/songsync/songsync" "$sandbox/checkout/"
ln -s "$sandbox/checkout/songsync" "$contrib/plugins/songsync"
run --plugins songselect
check 'the link is removed' has_exactly songselect
check 'the checkout is kept' test -f "$sandbox/checkout/songsync/songsyncplugin.py"

echo 'Uninstall'
run --plugins songselect,songsync
add_leftovers songsync
mkdir -p "$contrib/plugins/someone-elses" "$contrib/updates/previous/songsync"
echo '# replaced by an update' >"$contrib/updates/previous/songsync/songsyncplugin.py"
echo '# not ours' >"$contrib/plugins/someone-elses/plugin.py"
before=$(backup_count)
run --uninstall --unattended
check 'it succeeds' same "$code" 0
check "only another plugin's files are left" same "$(cd "$contrib" && find . -type f)" ./plugins/someone-elses/plugin.py
check 'our folders are gone' same "$(ls -A "$contrib/plugins")" someone-elses
check 'the databases are kept' same "$(cat "$data/songsync/songsync.sqlite" "$data/songs/songs.sqlite")" 'songsync v1songs v1'
check 'the backups are kept' same "$(backup_count)" "$before"
run --uninstall --unattended
check 'uninstalling again is harmless' same "$code" 0

finished=1
if [ "$failures" -gt 0 ]; then echo "$failures check(s) failed"; exit 1; fi
echo 'All installer checks passed'
