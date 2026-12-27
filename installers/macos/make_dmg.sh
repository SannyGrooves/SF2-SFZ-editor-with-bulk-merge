#!/usr/bin/env bash
# Pack dist/SF Forge.app into a drag-to-Applications disk image.  Usage: make_dmg.sh VERSION ARCH
# Set CODESIGN_IDENTITY to a "Developer ID Application: ..." name to sign for real;
# without it the app keeps PyInstaller's ad-hoc signature.
set -euo pipefail
version=$1
case $2 in
  arm64) label=Apple-Silicon ;;
  x86_64) label=Intel ;;
  *) echo "unknown architecture $2" >&2; exit 1 ;;
esac
root=$(cd "$(dirname "$0")/../.." && pwd)
app="$root/dist/SF Forge.app"
dmg="$root/dist/installers/SF-Forge-$version-macOS-$label.dmg"

if [[ -n "${CODESIGN_IDENTITY:-}" ]]; then
  codesign --force --deep --options runtime --timestamp \
    --entitlements "$root/installers/macos/entitlements.plist" --sign "$CODESIGN_IDENTITY" "$app"
fi
codesign --verify --deep --strict "$app"

stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
ditto "$app" "$stage/SF Forge.app"
ln -s /Applications "$stage/Applications"
# hdiutil sometimes reports "Resource busy" while Spotlight looks at the new volume.
for try in 1 2 3 4 5; do
  if hdiutil create -volname "SF Forge" -srcfolder "$stage" -fs HFS+ -format UDZO -ov "$dmg"; then
    exit 0
  fi
  echo "hdiutil failed (try $try)" >&2
  sleep 5
done
exit 1
