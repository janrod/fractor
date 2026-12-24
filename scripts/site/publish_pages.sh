#!/usr/bin/env bash
# Build the GitHub Pages tree for fractor.app from site/, and push it only when asked.
#
#   scripts/site/publish_pages.sh https://github.com/<owner>/<repo>            # build into dist/pages, print what it would push
#   scripts/site/publish_pages.sh https://github.com/<owner>/<repo> --push     # force-push dist/pages to that repo's gh-pages
#
# Publishing is the owner's call (CLAUDE.md: going public). The script refuses a tree whose data is stale against the
# code, whose repository link is unset, or which fails the public snapshot's identity audit (scripts/tests/test_site.py).
set -euo pipefail
cd "$(dirname "$0")/../.."
REPO_URL="${1:?usage: publish_pages.sh <public repository URL> [--push]}"
PUSH="${2:-}"
case "$REPO_URL" in https://*) ;; *) echo "repository URL must be https://..." >&2; exit 2 ;; esac

python scripts/site/export_site_data.py --check
python -m pytest scripts/tests/test_site.py -p no:cacheprovider

OUT=dist/pages
rm -rf "$OUT"; mkdir -p "$OUT"
cp -R site/. "$OUT/"
python - "$OUT/js/common.js" "$REPO_URL" <<'PY'
import sys, pathlib
p = pathlib.Path(sys.argv[1]); s = p.read_text()
assert "'__REPO_URL__'" in s, "placeholder missing"
p.write_text(s.replace("'__REPO_URL__'", repr(sys.argv[2].rstrip('/'))))
PY
if grep -rq "__REPO_URL__" "$OUT"; then echo "placeholder left in $OUT" >&2; exit 1; fi
touch "$OUT/.nojekyll"
echo "built $OUT ($(du -sh "$OUT" | cut -f1)), CNAME $(cat "$OUT/CNAME")"

if [ "$PUSH" != "--push" ]; then
  echo "not pushed (pass --push to publish to ${REPO_URL}, branch gh-pages)"; exit 0
fi
cd "$OUT"
git init -q -b gh-pages
git add -A
git commit -q -m "Publish the site from $(git -C ../.. rev-parse --short HEAD)"
git push -f "${REPO_URL}.git" gh-pages
echo "pushed; in the repository's Settings > Pages: branch gh-pages, custom domain fractor.app"
