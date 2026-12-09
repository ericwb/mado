#!/bin/bash
# Copyright © 2026 Eric Brown
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Package Mado.app as a disk image for distribution.
#
# Usage: tools/make_dmg.sh dist/Mado.app Mado-1.2.0-macos-arm64.dmg [volume name]
#
# The image opens as a window holding Mado.app and a shortcut to
# Applications, so it is installed by dragging one onto the other.
set -euo pipefail

if [[ $# -lt 2 ]]; then
    echo "Usage: $0 path/to/Mado.app output.dmg [volume name]" >&2
    exit 2
fi

app=$1
dmg=$2
volume=${3:-Mado}

if [[ ! -d "$app" ]]; then
    echo "No app bundle at $app" >&2
    exit 1
fi

staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT

# ditto keeps the bundle's symlinks, permissions and code signature intact
ditto "$app" "$staging/$(basename "$app")"
ln -s /Applications "$staging/Applications"

rm -f "$dmg"
# UDZO: compressed and read-only, which works on every supported macOS
hdiutil create \
    -volname "$volume" \
    -srcfolder "$staging" \
    -fs HFS+ \
    -format UDZO \
    -imagekey zlib-level=9 \
    "$dmg"
hdiutil verify "$dmg"
