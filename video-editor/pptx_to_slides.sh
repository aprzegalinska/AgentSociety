#!/usr/bin/env bash
# Convert a .pptx to per-slide PNGs using LibreOffice + pdftoppm.
# Use this LOCALLY for pixel-accurate slides matching your deck design.
# (LibreOffice doesn't run in the cloud sandbox, so render_slides.py is the fallback there.)
#
# Usage: ./pptx_to_slides.sh deck.pptx slides/

set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "usage: $0 deck.pptx slides_dir/"
  exit 1
fi

PPTX="$1"
OUT="$2"
mkdir -p "$OUT"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "Converting $PPTX → PDF ..."
soffice --headless --convert-to pdf "$PPTX" --outdir "$TMP" >/dev/null

PDF="$TMP/$(basename "${PPTX%.*}").pdf"
[[ -f "$PDF" ]] || { echo "PDF not produced"; exit 1; }

echo "Rasterizing PDF → PNG (150 dpi) ..."
pdftoppm -png -r 150 "$PDF" "$OUT/slide"

# Normalize filenames to zero-padded for correct sort order
cd "$OUT"
for f in slide-*.png; do
  n=$(echo "$f" | sed -E 's/slide-([0-9]+)\.png/\1/')
  printf -v padded "%02d" "$n"
  mv -n "$f" "slide-${padded}.png" 2>/dev/null || true
done

echo "Done: $(ls "$OUT" | wc -l) slides in $OUT"
