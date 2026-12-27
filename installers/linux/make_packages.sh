#!/usr/bin/env bash
# Pack dist/SF-Forge into a .deb and a .tar.gz with install.sh.  Usage: make_packages.sh VERSION
set -euo pipefail
version=$1
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
app="$root/dist/SF-Forge"
out="$root/dist/installers"
icon="$here/../assets/sfforge.png"
[[ $(uname -m) == x86_64 ]] || { echo "only x86_64 is supported" >&2; exit 1; }

stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT

# ---- .deb (Debian, Ubuntu, Mint, ...)
deb="$stage/deb"
install -d "$deb/DEBIAN" "$deb/opt" "$deb/usr/bin"
cp -a "$app" "$deb/opt/sf-forge"
ln -s /opt/sf-forge/sf-forge "$deb/usr/bin/sf-forge"
ln -s /opt/sf-forge/sfforge "$deb/usr/bin/sfforge"
install -Dm644 "$here/sf-forge.desktop" "$deb/usr/share/applications/sf-forge.desktop"
install -Dm644 "$here/sf-forge-mime.xml" "$deb/usr/share/mime/packages/sf-forge.xml"
install -Dm644 "$icon" "$deb/usr/share/icons/hicolor/256x256/apps/sf-forge.png"
install -Dm644 "$here/../THIRD-PARTY-NOTICES.txt" "$deb/usr/share/doc/sf-forge/copyright"
cat > "$deb/DEBIAN/control" <<EOF
Package: sf-forge
Version: $version
Architecture: amd64
Maintainer: SannyGrooves <89635644+SannyGrooves@users.noreply.github.com>
Installed-Size: $(du -sk "$deb" | cut -f1)
Depends: libc6 (>= 2.35), libegl1, libgl1, libfontconfig1, libdbus-1-3, libpulse0, fonts-dejavu-core | fonts-freefont-ttf | fonts-liberation
Section: sound
Priority: optional
Homepage: https://github.com/SannyGrooves/SF2-SFZ-editor-with-bulk-merge
Description: SF2 / SFZ soundfont editor and bulk bank combiner
 SF Forge opens whole folders of SF2, SF3 and SFZ soundfonts, edits them, and
 combines the presets you tick into one SF2 or SFZ bank.
EOF
chmod -R u+rwX,go+rX,go-w "$deb"
dpkg-deb --build --root-owner-group -Zxz "$deb" "$out/sf-forge_${version}_amd64.deb"

# ---- .tar.gz (any other distribution)
name="SF-Forge-$version-Linux-x86_64"
mkdir "$stage/$name"
cp -a "$app" "$stage/$name/app"
install -m755 "$here/install.sh" "$stage/$name/install.sh"
install -m644 "$here/sf-forge.desktop" "$here/sf-forge-mime.xml" "$stage/$name/"
install -m644 "$icon" "$stage/$name/sf-forge.png"
tar -C "$stage" --owner=0 --group=0 -czf "$out/$name.tar.gz" "$name"
