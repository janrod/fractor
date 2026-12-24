#!/bin/zsh
# Build Fractor.app (macOS arm64, unsigned: owner 2026-12-07) and a zip of it for the testers.
#   packaging/build_macos.sh            -> packaging/dist/Fractor.app, packaging/dist/Fractor-<version>-<commit>-macos-arm64.zip
set -e
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
mkdir -p packaging/build
commit=$(git rev-parse --short HEAD)
[ -n "$(git status --porcelain --untracked-files=no)" ] && commit="$commit+dirty" || true
echo "$commit" > packaging/build/BUILD_COMMIT
version=$($PY -c 'import tomllib;print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')
command -v rigctld >/dev/null || { echo "build_macos: Hamlib's rigctld not on PATH (brew install hamlib)" >&2; exit 1; }
$PY -m PyInstaller --noconfirm --log-level WARN --distpath packaging/dist --workpath packaging/build packaging/fractor.spec
out="packaging/dist/Fractor-${version}-${commit}-macos-arm64.zip"
rm -f "$out"
ditto -c -k --sequesterRsrc --keepParent packaging/dist/Fractor.app "$out"
du -sh packaging/dist/Fractor.app "$out"
echo "built $out"
