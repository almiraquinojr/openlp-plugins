#!/usr/bin/env bash
# Builds dist/OpenLP-Toolbox.tar.gz, with install.sh for macOS and Linux and the plugins it installs.
# An output folder other than dist can be given as argument. The environment variable BUILD_DATE sets another date than
# today's, such as 2026.12.23.1 for a second release on a day.
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "${1:-$repo/dist}"
out=$(cd "${1:-$repo/dist}" && pwd)
name=OpenLP-Toolbox
work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT

mkdir -p "$work/$name/plugins"
cp "$repo/installer/install.sh" "$repo/LICENSE" "$work/$name/"
echo "${BUILD_DATE:-$(date +%Y.%m.%d)}" >"$work/$name/BUILD_DATE"
cp -R "$repo/songselect/songselect" "$repo/interactive-editor/interactiveeditor" "$repo/songsync/songsync" \
    "$repo/service-automation/serviceautomation" "$repo/tweaks/tweaks" "$repo/toolbox-updates/toolboxupdates" "$work/$name/plugins/"
find "$work/$name" -name __pycache__ -type d -prune -exec rm -rf {} +
find "$work/$name" -name '*.pyc' -exec rm -f {} +
find "$work/$name" -type f -exec chmod 644 {} +
chmod 755 "$work/$name/install.sh"
# COPYFILE_DISABLE: without it, macOS adds ._ files
COPYFILE_DISABLE=1 tar -C "$work" -czf "$out/$name.tar.gz" "$name"
echo "$out/$name.tar.gz"
