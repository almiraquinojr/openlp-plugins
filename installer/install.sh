#!/usr/bin/env bash
# OpenLP Toolbox - installer for macOS and Linux. The Windows one is openlp-toolbox.iss; they do the same job.
#
# It installs for the current user only, into the folder OpenLP 3.1.x loads community plugins from. Run it with --help
# for its options. It runs from an unpacked OpenLP-Toolbox.tar.gz (see build-tar.sh) or from the repository.
#
# macOS has bash 3.2 and no Python: keep to what those have (no associative arrays, mapfile, ${x,,} or "${empty[@]}").

[ -n "${BASH_VERSION:-}" ] || exec bash "$0" "$@"
set -euo pipefail

readonly PLUGINS='songselect interactiveeditor songsync serviceautomation tweaks'
# Comes with any choice: it offers updates of the plugins in OpenLP
readonly UPDATER=toolboxupdates
# What it was called before. With both, updates would be offered twice.
readonly OLD_UPDATER=pluginupdates
readonly MAX_BACKUPS=5
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
readonly HERE
# When the archive was built; the repository has no such file
BUILD_DATE=$(cat "$HERE/BUILD_DATE" 2>/dev/null || echo 'the repository')
readonly BUILD_DATE

usage() {
    cat <<USAGE
OpenLP Toolbox ($BUILD_DATE) - installs, updates and removes plugins for OpenLP 3.1.x

Usage: bash install.sh [options]

Without options it asks which plugins you want. Installed plugins that you leave out are removed; your songs and
settings are always kept.

  --plugins LIST     Have exactly these plugins, without asking: $(echo "$PLUGINS" | tr ' ' ',')
  --unattended       Ask nothing: update the installed plugins, or install all of them if there are none
  --uninstall        Remove the plugins. Songs, settings and backups are kept
  --show             Show the folders and the installed plugins, and change nothing
  --flatpak          Install into the Flatpak version of OpenLP, when there is another one too
  --no-dialogs       Ask in the terminal, not in windows
  --data-dir DIR     OpenLP's data folder, when it cannot be found on its own (portable mode)
  --backup-dir DIR   Where to put the backups of the song databases
  --contrib-dir DIR  OpenLP's "contrib" folder, instead of the usual one
  --settings FILE    OpenLP's settings, to read the data folder from
  --help             Show this help
USAGE
}

say() { printf '%s\n' "$*"; }
warn() { printf 'Warning: %s\n' "$*" >&2; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

# ---- The plugins ------------------------------------------------------------------------------------------------

title_of() {
    case $1 in
        songselect) echo 'SongSelect in Your Browser' ;;
        interactiveeditor) echo 'Interactive Editor' ;;
        songsync) echo 'SongSync' ;;
        serviceautomation) echo 'Service Automation' ;;
        tweaks) echo 'Tweaks' ;;
        "$UPDATER") echo 'Toolbox Updates' ;;
    esac
}

summary_of() {
    case $1 in
        songselect) echo 'import songs from CCLI SongSelect' ;;
        interactiveeditor) echo 'edit songs and custom slides next to how they look' ;;
        songsync) echo 'keep songs the same on several computers' ;;
        serviceautomation) echo 'start items at a time or after another one, and a countdown' ;;
        tweaks) echo 'small corrections of OpenLP, to choose from' ;;
    esac
}

source_of() {
    if [ -d "$HERE/plugins" ]; then
        echo "$HERE/plugins/$1"
        return
    fi
    case $1 in
        songselect) echo "$HERE/../songselect/songselect" ;;
        interactiveeditor) echo "$HERE/../interactive-editor/interactiveeditor" ;;
        songsync) echo "$HERE/../songsync/songsync" ;;
        serviceautomation) echo "$HERE/../service-automation/serviceautomation" ;;
        tweaks) echo "$HERE/../tweaks/tweaks" ;;
        "$UPDATER") echo "$HERE/../toolbox-updates/toolboxupdates" ;;
    esac
}

# The version in a plugin's folder
version_in() { sed -n "s/^__version__ = '\(.*\)'.*/\1/p" "$1/$2plugin.py"; }

is_installed() { [ -f "$contrib/plugins/$1/$1plugin.py" ]; }

# is_newer VERSION OTHER: a version that is not just numbers and dots is not newer
is_newer() {
    local version=$1. other=$2. number other_number
    if ! [[ $version$other =~ ^([0-9]+\.)+$ ]]; then return 1; fi
    while [ -n "$version$other" ]; do
        number=${version%%.*}
        other_number=${other%%.*}
        version=${version#*.}
        other=${other#*.}
        # 10#: a leading zero does not make it octal
        if [ $((10#${number:-0})) -ne $((10#${other_number:-0})) ]; then
            [ $((10#${number:-0})) -gt $((10#${other_number:-0})) ]
            return
        fi
    done
    return 1
}

# Whether the installed plugin is newer than the one here
is_newer_installed() {
    is_installed "$1" &&
        is_newer "$(version_in "$contrib/plugins/$1" "$1")" "$(version_in "$(source_of "$1")" "$1")"
}

# With the version the plugin will have, which is the installed one if that is newer
label_of() {
    local folder
    folder=$(source_of "$1")
    if is_newer_installed "$1"; then folder=$contrib/plugins/$1; fi
    echo "$(title_of "$1") $(version_in "$folder" "$1") - $(summary_of "$1")"
}

installed_plugins() {
    local name found=''
    for name in $PLUGINS; do
        if is_installed "$name"; then found="$found $name"; fi
    done
    echo "${found# }"
}

# contains "LIST" NAME
contains() { case " $1 " in *" $2 "*) return 0 ;; *) return 1 ;; esac; }

# ---- OpenLP's folders -------------------------------------------------------------------------------------------

# Prints the folder of OpenLP's Flatpak in ~/.var/app, if it is installed
flatpak_folder() {
    local folder id
    for folder in "$HOME"/.var/app/*[Oo]pen[Ll][Pp]*; do
        if [ -d "$folder" ]; then echo "$folder"; return; fi
    done
    if command -v flatpak >/dev/null 2>&1; then
        # Installed but never started: it has no folder yet
        id=$(flatpak list --app --columns=application 2>/dev/null | grep -i openlp | head -n 1) || true
        if [ -n "$id" ]; then echo "$HOME/.var/app/$id"; fi
    fi
}

find_openlp() {
    local base config flatpak=''
    if [ "$os" = macos ]; then
        base="$HOME/Library/Application Support/openlp"
        default_data="$base/Data"
        default_backups="$base/songsync-backups"
        default_settings='org.openlp.OpenLP'
        return
    fi
    base=${XDG_DATA_HOME:-$HOME/.local/share}
    config=${XDG_CONFIG_HOME:-$HOME/.config}
    if $use_flatpak || { [ ! -d "$base/openlp" ] && ! command -v openlp >/dev/null 2>&1; }; then
        flatpak=$(flatpak_folder)
        if $use_flatpak && [ -z "$flatpak" ]; then die "OpenLP's Flatpak was not found."; fi
    elif [ -n "$(flatpak_folder)" ]; then
        say "OpenLP's Flatpak is installed too. To install the plugins into that one, add --flatpak."
    fi
    if [ -n "$flatpak" ]; then
        use_flatpak=true
        base=$flatpak/data
        config=$flatpak/config
    fi
    default_data=$base/openlp
    default_backups=$base/openlp/songsync-backups
    default_settings=$config/OpenLP/OpenLP.conf
}

# Prints the version of the installed OpenLP, or nothing when that is not known
openlp_version() {
    if [ "$os" = macos ]; then
        defaults read /Applications/OpenLP.app/Contents/Info CFBundleShortVersionString 2>/dev/null || true
    elif ! $use_flatpak; then
        { dpkg-query -W -f '${Version}\n' openlp || rpm -q --qf '%{VERSION}\n' OpenLP || pacman -Q openlp; } 2>/dev/null |
            grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n 1 || true
    fi
}

check_version() {
    local version
    version=$(openlp_version)
    if [ -n "$version" ] && ! [[ $version =~ ^3\.1\.([7-9]|[1-9][0-9]) ]]; then
        warn "the plugins need OpenLP 3.1.7 or a later 3.1.x, and this computer seems to have $version."
    fi
}

# Decodes the string at the start of $rest, up to its closing quote, into $decoded; $rest is then what follows it.
# The strings of JSON and those of Qt's .conf files both work, as OpenLP's JSON is plain ASCII.
read_string() {
    local char code low format
    decoded=''
    while [ -n "$rest" ]; do
        char=${rest:0:1}
        rest=${rest:1}
        if [ "$char" = '"' ]; then return; fi
        if [ "$char" = "\\" ]; then
            char=${rest:0:1}
            rest=${rest:1}
            case $char in
                n) char=$'\n' ;;
                r) char=$'\r' ;;
                t) char=$'\t' ;;
                b) char=$'\b' ;;
                f) char=$'\f' ;;
                u)
                    [[ $rest =~ ^[0-9a-fA-F]{4} ]] || return 1
                    code=$((16#${rest:0:4}))
                    rest=${rest:4}
                    # Characters such as emoji are written as two halves
                    if [ $((code & 0xFC00)) -eq $((0xD800)) ] && [[ $rest =~ ^\\u[dD][c-fC-F][0-9a-fA-F]{2} ]]; then
                        low=$((16#${rest:2:4}))
                        rest=${rest:6}
                        code=$((0x10000 + ((code - 0xD800) << 10) + low - 0xDC00))
                    fi
                    # As UTF-8. bash 3.2's printf has no \u.
                    if [ $code -lt 128 ]; then
                        format=$(printf '\\%03o' $code)
                    elif [ $code -lt 2048 ]; then
                        format=$(printf '\\%03o' $((0xC0 | code >> 6)) $((0x80 | code & 63)))
                    elif [ $code -lt 65536 ]; then
                        format=$(printf '\\%03o' $((0xE0 | code >> 12)) $((0x80 | code >> 6 & 63)) \
                            $((0x80 | code & 63)))
                    else
                        format=$(printf '\\%03o' $((0xF0 | code >> 18)) $((0x80 | code >> 12 & 63)) \
                            $((0x80 | code >> 6 & 63)) $((0x80 | code & 63)))
                    fi
                    # shellcheck disable=SC2059
                    printf -v char "$format"
                    ;;
            esac
        fi
        decoded=$decoded$char
    done
}

# Prints a data folder that was moved in Settings > Advanced, or nothing. OpenLP saves it as JSON, such as
#   {"parts": ["/", "srv", "OpenLP"], "json_meta": {"class": "Path", "version": 1}}
moved_data_folder() {
    local value='' rest decoded path='' copy
    if [ "$os" = macos ]; then
        # Through a copy: "defaults" knows the latest settings, but its "read" escapes backslashes
        copy=$(mktemp "${TMPDIR:-/tmp}/openlp-settings.XXXXXX") || return 1
        if defaults export "$settings" - >"$copy" 2>/dev/null; then
            value=$(/usr/libexec/PlistBuddy -c 'Print ":advanced.data path"' "$copy" 2>/dev/null) || value=''
        fi
        rm -f "$copy"
    elif [ -f "$settings" ]; then
        value=$(sed -n '/^\[advanced\]/,/^\[/s/^data%20path=//p' "$settings" | head -n 1)
        if [ "${value:0:1}" = '"' ]; then
            rest=${value:1}
            read_string || return 1
            value=$decoded
        fi
    fi
    case $value in
        /*) printf '%s\n' "$value"; return ;;   # As older versions saved it
        *'"parts"'*'['*) ;;
        '') return ;;
        *) return 1 ;;
    esac
    rest=${value#*\"parts\"}
    rest=${rest#*[}
    while [ -n "$rest" ] && [ "${rest:0:1}" != ']' ]; do
        if [ "${rest:0:1}" = '"' ]; then
            rest=${rest:1}
            read_string || return 1
            if [ -z "$path" ]; then path=$decoded; else path=${path%/}/$decoded; fi
        else
            rest=${rest:1}
        fi
    done
    case $path in /*) printf '%s\n' "$path" ;; *) return 1 ;; esac
}

find_data_folder() {
    if [ -n "$data" ]; then return; fi
    if ! data=$(moved_data_folder); then
        die "could not read where OpenLP's data folder is. Give it with --data-dir."
    fi
    data=${data:-$default_data}
}

is_openlp_running() {
    # On macOS it is an app, on Linux a Python script. This must not match a path that merely has "openlp" in it, such as this one's.
    pgrep -u "$(id -u)" -x OpenLP >/dev/null 2>&1 ||
        pgrep -u "$(id -u)" -f '^([^ ]*/)?([Pp]ython[0-9.]* (-[^ ]+ )*)?([^ ]*/)?[Oo]pen[Ll][Pp]( |$)' >/dev/null 2>&1
}

# ---- Asking -----------------------------------------------------------------------------------------------------

# Prints how to ask: osascript, zenity, kdialog, terminal, or nothing when there is nobody to ask
find_asker() {
    if $dialogs; then
        if [ "$os" = macos ]; then
            if [ -z "${SSH_CONNECTION:-}" ] && command -v osascript >/dev/null 2>&1; then echo osascript; return; fi
        elif [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
            if command -v zenity >/dev/null 2>&1; then echo zenity; return; fi
            if command -v kdialog >/dev/null 2>&1; then echo kdialog; return; fi
        fi
    fi
    if [ -t 0 ]; then echo terminal; fi
}

# These scripts are not inside the $(...) that call them: bash 3.2 cannot read a here-document there.
ask_osascript() {
    osascript - "$@" <<'SCRIPT'
on run argv
    set {question, yes} to argv
    display dialog question with title "OpenLP Toolbox" buttons {"Cancel", yes} default button 2 cancel button 1
end run
SCRIPT
}

# choose_osascript QUESTION COUNT ITEM...: the first COUNT items are the list, the others are those ticked
choose_osascript() {
    osascript - "$@" <<'SCRIPT'
on run argv
    set question to (item 1 of argv) & " Hold Command to choose several."
    set listEnd to 2 + (item 2 of argv as integer)
    set choices to items 3 thru listEnd of argv
    set ticked to {}
    if (count of argv) > listEnd then set ticked to items (listEnd + 1) thru -1 of argv
    activate
    set answer to choose from list choices with prompt question default items ticked with multiple selections allowed and empty selection allowed
    if answer is false then error number -128
    set AppleScript's text item delimiters to linefeed
    return answer as text
end run
SCRIPT
}

# confirm QUESTION YES-BUTTON: whether the user agrees
confirm() {
    local answer
    case $asker in
        osascript)
            ask_osascript "$1" "$2" >/dev/null 2>&1
            ;;
        zenity) zenity --question --no-markup --title='OpenLP Toolbox' --text="$1" --ok-label="$2" \
            --cancel-label='Cancel' 2>/dev/null ;;
        kdialog) kdialog --title 'OpenLP Toolbox' --yes-label "$2" --no-label 'Cancel' --yesno "$1" 2>/dev/null ;;
        *)
            printf '%s\n%s? [y/N] ' "$1" "$2"
            read -r answer || return 1
            case $answer in [yY]*) return 0 ;; *) return 1 ;; esac
            ;;
    esac
}

# Lets the user tick plugins, starting from those in $chosen. Fails when cancelled.
choose_plugins() {
    local text='Which plugins do you want in OpenLP? Leaving out an installed plugin removes it.'
    local name answer number state args=()
    case $asker in
        osascript)
            for name in $PLUGINS; do args+=("$(label_of "$name")"); done
            for name in $chosen; do args+=("$(label_of "$name")"); done
            # The first items are the list, the others are those ticked
            answer=$(choose_osascript "$text" "$(echo "$PLUGINS" | wc -w | tr -d ' ')" "${args[@]}" 2>/dev/null) ||
                return 1
            chosen=''
            for name in $PLUGINS; do
                if printf '%s\n' "$answer" | grep -qxF "$(label_of "$name")"; then chosen="$chosen $name"; fi
            done
            ;;
        zenity)
            for name in $PLUGINS; do
                state=FALSE
                if contains "$chosen" "$name"; then state=TRUE; fi
                args+=("$state" "$name" "$(label_of "$name")")
            done
            chosen=$(zenity --list --checklist --title='OpenLP Toolbox' --text="$text" --width=640 --height=320 \
                --column='' --column='Id' --column='Plugin' --hide-column=2 --print-column=2 --separator=' ' \
                "${args[@]}" 2>/dev/null) || return 1
            ;;
        kdialog)
            for name in $PLUGINS; do
                state=off
                if contains "$chosen" "$name"; then state=on; fi
                args+=("$name" "$(label_of "$name")" "$state")
            done
            answer=$(kdialog --title 'OpenLP Toolbox' --separate-output --checklist "$text" "${args[@]}" 2>/dev/null) ||
                return 1
            chosen=$(printf '%s' "$answer" | tr '\n' ' ')
            ;;
        *)
            while true; do
                printf '\n%s\n\n' "$text"
                number=0
                for name in $PLUGINS; do
                    number=$((number + 1))
                    state=' '
                    if contains "$chosen" "$name"; then state=x; fi
                    printf '  %d [%s] %s\n' "$number" "$state" "$(label_of "$name")"
                done
                printf '\nType a number to tick or untick, Enter to continue, q to quit: '
                read -r answer || return 1
                case $answer in
                    '') break ;;
                    q | Q) return 1 ;;
                esac
                number=0
                for name in $PLUGINS; do
                    number=$((number + 1))
                    if [ "$answer" != "$number" ]; then continue; fi
                    if contains "$chosen" "$name"; then
                        state=''
                        for answer in $chosen; do
                            if [ "$answer" != "$name" ]; then state="$state $answer"; fi
                        done
                        chosen=$state
                    else
                        chosen="$chosen $name"
                    fi
                    break
                done
            done
            ;;
    esac
}

wait_until_closed() {
    while is_openlp_running; do
        if [ -z "$asker" ]; then die 'OpenLP is running. Close OpenLP and run the installer again.'; fi
        confirm 'OpenLP is running. Close OpenLP, then try again.' 'Try again' ||
            die 'OpenLP is still running. Close OpenLP and run the installer again.'
    done
}

# ---- Backup -----------------------------------------------------------------------------------------------------

has_databases() { [ -f "$data/songsync/songsync.sqlite" ] || [ -f "$data/songs/songs.sqlite" ]; }

# Copies the databases to a new folder, and removes the oldest backups. Errors are returned, not left to "set -e":
# that is off in a function whose result is tested.
back_up() {
    local file folder count
    backup=$backups/$(date +%Y-%m-%d-%H%M%S)
    while [ -e "$backup" ]; do
        sleep 1
        backup=$backups/$(date +%Y-%m-%d-%H%M%S)
    done
    # The same layout as the data folder, so restoring means copying these folders back over it
    mkdir -p "$backup/songsync" "$backup/songs" || return 1
    for file in "$data"/songsync/* "$data"/songs/songs.sqlite*; do
        if [ ! -f "$file" ]; then continue; fi
        folder=$(basename "$(dirname "$file")")
        cp -p "$file" "$backup/$folder/" || return 1
    done
    rmdir "$backup/songsync" "$backup/songs" 2>/dev/null || true   # Only goes when empty
    cat >"$backup/README.txt" <<README || return 1
Backup made by the OpenLP Toolbox installer of $BUILD_DATE, before it changed the plugins.
Data folder: $data

To restore: close OpenLP, then copy the songsync and songs folders here over the ones in the data folder.
README
    # The names sort by age
    count=0
    for folder in "$backups"/[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]-*/; do count=$((count + 1)); done
    for folder in "$backups"/[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]-*/; do
        if [ "$count" -le "$MAX_BACKUPS" ]; then break; fi
        rm -rf "${folder:?}" || warn "could not remove the old backup $folder"
        count=$((count - 1))
    done
}

make_backup() {
    if ! has_databases; then
        # SongSync was in use, so its database should exist: the data folder is probably elsewhere (portable mode)
        if is_installed songsync; then
            warn "no OpenLP song database was found in $data. If OpenLP keeps its data elsewhere, use --data-dir."
            if [ -n "$asker" ]; then
                confirm "No OpenLP song database was found in $data, so it cannot be backed up." 'Continue' ||
                    die 'cancelled, nothing was changed.'
            fi
        fi
        return
    fi
    if back_up; then
        say "The song databases were backed up to: $backup"
        return
    fi
    if [ -z "$asker" ]; then die "could not back up the song databases to $backups. No plugin was changed."; fi
    confirm "Could not back up the song databases to $backups." 'Install without a backup' ||
        die 'cancelled, no plugin was changed.'
}

# ---- Installing -------------------------------------------------------------------------------------------------

# Removes a plugin's code, and its folder unless something else is in it
remove_plugin() {
    local folder=$contrib/plugins/$1
    if [ -L "$folder" ]; then
        rm "$folder"   # A link to a development checkout: that is not ours to empty
        return
    fi
    if [ ! -d "$folder" ]; then return; fi
    rm -f "${folder:?}"/*.py "${folder:?}/.DS_Store"
    rm -rf "${folder:?}/lib" "${folder:?}/__pycache__"
    rmdir "$folder" 2>/dev/null || true
}

install_plugin() {
    local folder=$contrib/plugins/$1
    remove_plugin "$1"
    mkdir -p "$folder"
    mv "$staging/$1"/* "$folder/"
}

apply_choice() {
    local name wanted=''
    if [ -n "${chosen// /}" ]; then wanted="$chosen $UPDATER"; fi
    mkdir -p "$contrib/plugins"
    # Copy everything first, so that a full disk does not leave half a plugin
    staging=$(mktemp -d "$contrib/.openlp-toolbox-new.XXXXXX")
    trap 'rm -rf "${staging:?}"' EXIT
    for name in $wanted; do
        cp -R "$(source_of "$name")" "$staging/$name"
        find "$staging/$name" -name __pycache__ -type d -prune -exec rm -rf {} +
        find "$staging/$name" \( -name '*.pyc' -o -name .DS_Store -o -name '._*' \) -exec rm -f {} +
    done
    for name in $PLUGINS $UPDATER; do
        if contains "$wanted" "$name" && is_newer_installed "$name"; then
            say "Kept: $(title_of "$name") $(version_in "$contrib/plugins/$name" "$name"), newer than in this installer"
        elif contains "$wanted" "$name"; then
            install_plugin "$name"
            say "Installed: $(title_of "$name") $(version_in "$contrib/plugins/$name" "$name")"
        elif is_installed "$name"; then
            remove_plugin "$name"
            say "Removed: $(title_of "$name")"
        fi
    done
    if is_installed "$OLD_UPDATER"; then
        remove_plugin "$OLD_UPDATER"
        say 'Removed: Plugin Updates, the old name of Toolbox Updates'
    fi
    # Downloaded updates, and what they replaced
    if [ -z "$wanted" ]; then rm -rf "${contrib:?}/updates"; fi
}

show_state() {
    local name version
    say "Plugins folder: $contrib/plugins"
    say "Data folder: $data"
    say "Settings: $settings"
    say "Backups: $backups"
    for name in $PLUGINS $UPDATER; do
        version='not installed'
        if is_installed "$name"; then version=$(version_in "$contrib/plugins/$name" "$name"); fi
        say "$(title_of "$name"): $version"
    done
}

show_next_steps() {
    if [ -z "${chosen// /}" ]; then
        say 'Your songs and settings were kept.'
        return
    fi
    say ''
    say 'Start OpenLP to use the plugins. It will tell you when there are updates.'
    if contains "$chosen" songselect; then say '- SongSelect: choose File > Import > CCLI SongSelect.'; fi
    if contains "$chosen" interactiveeditor; then
        say '- Interactive Editor: edit a song or custom slides, and choose Interactive at the top right.'
    fi
    if contains "$chosen" songsync; then
        say '- SongSync, the first time: enter the server in Settings > Configure OpenLP > SongSync.'
    fi
    if contains "$chosen" serviceautomation; then
        say '- Service Automation: right-click an item in the service, and choose Start at Time of Day or'
        say '  When It Ends.'
    fi
    if contains "$chosen" tweaks; then say '- Tweaks: choose them in Settings > Configure OpenLP > Tweaks.'; fi
}

# ---- Main -------------------------------------------------------------------------------------------------------

main() {
    local action=install choice_given=false unattended=false use_flatpak=false dialogs=true
    local os contrib='' data='' backups='' settings='' chosen='' asker='' backup='' name removed=''
    local default_data default_backups default_settings

    while [ $# -gt 0 ]; do
        case $1 in
            --plugins | --data-dir | --backup-dir | --contrib-dir | --settings)
                if [ $# -lt 2 ] || [ -z "$2" ]; then die "$1 needs a value. See --help."; fi
                case $1 in
                    --plugins) choice_given=true; chosen=$(printf '%s' "$2" | tr ',' ' ') ;;
                    --data-dir) data=$2 ;;
                    --backup-dir) backups=$2 ;;
                    --contrib-dir) contrib=$2 ;;
                    --settings) settings=$2 ;;
                esac
                shift
                ;;
            --unattended) unattended=true ;;
            --uninstall) action=uninstall ;;
            --show) action=show ;;
            --flatpak) use_flatpak=true ;;
            --no-dialogs) dialogs=false ;;
            --help | -h) usage; return ;;
            *) die "unknown option $1. See --help." ;;
        esac
        shift
    done
    for name in $chosen; do
        contains "$PLUGINS" "$name" || die "there is no plugin called $name. The plugins are: $PLUGINS"
    done
    if $choice_given && [ -z "${chosen// /}" ]; then
        die '--plugins needs at least one plugin. To remove all, use --uninstall.'
    fi

    case $(uname -s) in
        Darwin) os=macos ;;
        Linux) os=linux ;;
        *) die 'this installer is for macOS and Linux. On Windows, use OpenLP-Toolbox-Setup.' ;;
    esac
    if $use_flatpak && [ "$os" != linux ]; then die '--flatpak is for Linux.'; fi
    # It would install for root, or leave files the user cannot change
    if [ -n "${SUDO_USER:-}" ]; then die 'run this without sudo: it installs for the current user only.'; fi

    find_openlp
    contrib=${contrib:-$default_data/contrib}
    backups=${backups:-$default_backups}
    settings=${settings:-$default_settings}
    if [ "$action" != uninstall ]; then find_data_folder; fi
    if ! $choice_given && ! $unattended; then asker=$(find_asker); fi

    case $action in
        show) show_state; return ;;
        uninstall)
            chosen=''
            if [ -z "$(installed_plugins)" ]; then say 'None of the plugins is installed.'; return; fi
            ;;
        install)
            check_version
            if ! $choice_given; then
                chosen=$(installed_plugins)
                chosen=${chosen:-$PLUGINS}
                if [ -z "$asker" ] && ! $unattended; then
                    die 'there is no terminal to ask in. Use --plugins or --unattended.'
                fi
                if [ -n "$asker" ]; then choose_plugins || die 'cancelled, nothing was changed.'; fi
            fi
            ;;
    esac

    for name in $(installed_plugins); do
        if ! contains "$chosen" "$name"; then removed="$removed, $(title_of "$name")"; fi
    done
    if [ -n "$removed" ] && [ -n "$asker" ]; then
        confirm "These plugins will be removed: ${removed#, }. Your songs and settings are kept." 'Remove' ||
            die 'cancelled, nothing was changed.'
    fi
    if [ -z "${chosen// /}" ] && [ -z "$removed" ]; then say 'No plugins chosen, nothing to do.'; return; fi

    wait_until_closed
    if [ "$action" = install ]; then make_backup; fi
    apply_choice
    show_next_steps
}

main "$@"
