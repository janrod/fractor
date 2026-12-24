#!/bin/sh
# Build the Linux package (unsigned, owner 2026-12-07): the frozen app as a .deb and a tarball.
#   packaging/build_linux.sh   -> packaging/dist/fractor_<version>+<commit>_<arch>.deb
#                                 packaging/dist/fractor-<version>-<commit>-linux-<arch>.tar.gz
# The .deb installs the app in /opt/fractor, `fractor` on PATH and a desktop entry that opens the console in the
# browser; PortAudio and Hamlib come from the distribution (Depends), as a clone's install already asks.
set -e
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
mkdir -p packaging/build packaging/dist
commit=$(git rev-parse --short HEAD 2>/dev/null || cat packaging/build/BUILD_COMMIT_SOURCE 2>/dev/null || echo unknown)
[ -n "$(git status --porcelain --untracked-files=no 2>/dev/null)" ] && commit="$commit+dirty" || true
echo "$commit" > packaging/build/BUILD_COMMIT
version=$($PY -c 'import tomllib;print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')
arch=$(dpkg --print-architecture)
$PY -m PyInstaller --noconfirm --log-level WARN --distpath packaging/dist --workpath packaging/build packaging/fractor.spec

tar -C packaging/dist -czf "packaging/dist/fractor-${version}-${commit}-linux-${arch}.tar.gz" fractor

root=packaging/build/deb
rm -rf "$root"
mkdir -p "$root/DEBIAN" "$root/opt" "$root/usr/bin" "$root/usr/share/applications"
cp -a packaging/dist/fractor "$root/opt/fractor"
ln -s /opt/fractor/fractor "$root/usr/bin/fractor"
cat > "$root/usr/share/applications/fractor.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Fractor
Comment=HF data station (the console opens in the browser)
Exec=/opt/fractor/fractor
Terminal=false
Categories=HamRadio;Network;
EOF
size=$(du -sk "$root/opt" | cut -f1)
debver=$(echo "$version" | sed 's/\.dev/~dev/')
# no backticks below: this heredoc expands, so a backtick would run its text on the build machine
cat > "$root/DEBIAN/control" <<EOF
Package: fractor
Version: ${debver}+${commit}
Architecture: ${arch}
Maintainer: Fractor <noreply@invalid>
Installed-Size: ${size}
Depends: libportaudio2, libhamlib-utils
Section: hamradio
Priority: optional
Description: Fractor HF data station (alpha, unsigned)
 The station and its operator console in one frozen app. Run "fractor" to open the
 console in the browser; "fractor station --dry-run" checks the wiring with no radio.
EOF
out="packaging/dist/fractor_${debver}+${commit}_${arch}.deb"
dpkg-deb --root-owner-group --build "$root" "$out" >/dev/null
du -sh packaging/dist/fractor "$out"
echo "built $out"
