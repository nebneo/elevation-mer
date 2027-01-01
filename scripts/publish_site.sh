#!/usr/bin/env bash
# Synchronise web/ (copie de dev locale) -> docs/ (source publiée par GitHub Pages).
# Usage : bash scripts/publish_site.sh   puis   git add docs web scripts README.md && git commit && git push
set -euo pipefail
cd "$(dirname "$0")/.."

rm -rf docs
mkdir -p docs
cp web/index.html web/app.js web/style.css docs/
cp -r web/vendor web/tiles docs/
touch docs/.nojekyll
touch .nojekyll

echo "docs/ synchronisé : $(du -sh docs | cut -f1), $(find docs -type f | wc -l) fichiers"
echo "Pensez à : git add docs web scripts README.md .gitignore .nojekyll && git commit && git push"
