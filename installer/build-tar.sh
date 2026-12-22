#!/usr/bin/env bash
# Builds dist/OpenLP-Plugins-<version>.tar.gz, with install.sh for macOS and Linux and the plugins it installs.
# An output folder other than dist can be given as argument.
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "${1:-$repo/dist}"
out=$(cd "${1:-$repo/dist}" && pwd)
version=$(cat "$repo/installer/VERSION")
name=OpenLP-Plugins-$version
work=$(mktemp -d)
trap 'rm -rf "${work:?}"' EXIT

mkdir -p "$work/$name/plugins"
cp "$repo/installer/install.sh" "$repo/installer/VERSION" "$repo/LICENSE" "$work/$name/"
cp -R "$repo/songselect/songselect" "$repo/interactive-editor/interactiveeditor" "$repo/songsync/songsync" \
    "$work/$name/plugins/"
find "$work/$name" -name __pycache__ -type d -prune -exec rm -rf {} +
find "$work/$name" -name '*.pyc' -exec rm -f {} +
find "$work/$name" -type f -exec chmod 644 {} +
chmod 755 "$work/$name/install.sh"
# COPYFILE_DISABLE: without it, macOS adds ._ files
COPYFILE_DISABLE=1 tar -C "$work" -czf "$out/$name.tar.gz" "$name"
echo "$out/$name.tar.gz"
