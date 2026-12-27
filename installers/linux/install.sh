#!/bin/sh
# Install SF Forge from the unpacked .tar.gz.
#   ./install.sh               for you only, in ~/.local (no root needed)
#   sudo ./install.sh /usr/local   for every user
#   sf-forge-uninstall         removes it again
set -eu
here=$(cd "$(dirname "$0")" && pwd)
prefix=${1:-$HOME/.local}
case $prefix in /*) ;; *) echo "The install folder must be a full path: $prefix" >&2; exit 1 ;; esac
app=$prefix/lib/sf-forge
share=$prefix/share

mkdir -p "$prefix/bin" "$prefix/lib" "$share/applications" "$share/mime/packages" \
  "$share/icons/hicolor/256x256/apps"
# Copy first, then swap, so a failed copy leaves an older version working.
rm -rf "$app.new"
cp -R "$here/app" "$app.new"
rm -rf "$app"
mv "$app.new" "$app"
ln -sf "$app/sf-forge" "$prefix/bin/sf-forge"
ln -sf "$app/sfforge" "$prefix/bin/sfforge"
sed "s|^Exec=sf-forge|Exec=\"$app/sf-forge\"|" "$here/sf-forge.desktop" > "$share/applications/sf-forge.desktop"
cp "$here/sf-forge.png" "$share/icons/hicolor/256x256/apps/sf-forge.png"
cp "$here/sf-forge-mime.xml" "$share/mime/packages/sf-forge.xml"

cat > "$prefix/bin/sf-forge-uninstall" <<EOF
#!/bin/sh
rm -rf "$app"
rm -f "$prefix/bin/sf-forge" "$prefix/bin/sfforge" "$share/applications/sf-forge.desktop" \\
  "$share/icons/hicolor/256x256/apps/sf-forge.png" "$share/mime/packages/sf-forge.xml"
command -v update-mime-database >/dev/null 2>&1 && update-mime-database "$share/mime" >/dev/null 2>&1
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$share/applications" >/dev/null 2>&1
rm -f "$prefix/bin/sf-forge-uninstall"
echo "SF Forge was removed."
EOF
chmod 755 "$prefix/bin/sf-forge-uninstall"
command -v update-mime-database >/dev/null 2>&1 && update-mime-database "$share/mime" >/dev/null 2>&1 || true
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$share/applications" >/dev/null 2>&1 || true

echo "SF Forge is installed. Start it from your app menu, or run: $prefix/bin/sf-forge"
case ":$PATH:" in
  *":$prefix/bin:"*) ;;
  *) echo "Add $prefix/bin to your PATH to run sf-forge and sfforge by name." ;;
esac
