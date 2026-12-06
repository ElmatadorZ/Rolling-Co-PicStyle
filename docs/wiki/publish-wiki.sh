#!/usr/bin/env bash
# Push docs/wiki/*.md to the GitHub Wiki of this repo.
# Run from the repo root on a machine logged in to GitHub as the repo owner.
set -euo pipefail
TMP=$(mktemp -d)
git clone https://github.com/ElmatadorZ/Rolling-Co-PicStyle.wiki.git "$TMP/wiki"
cp docs/wiki/*.md "$TMP/wiki/"
cd "$TMP/wiki"
git add -A
git commit -m "Update wiki from docs/wiki" || echo "Nothing to update"
git push
echo "Done: https://github.com/ElmatadorZ/Rolling-Co-PicStyle/wiki"
