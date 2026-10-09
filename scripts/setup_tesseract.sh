#!/bin/bash
# Vendor tesseract into the workspace (the sandbox's /usr is ephemeral; only
# /home/user persists). Downloads the full Debian dependency closure of
# tesseract-ocr + Hebrew/English/OSD language data and extracts it under
# vendor/tessroot. Idempotent.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEBS="$ROOT/vendor/debs"
TROOT="$ROOT/vendor/tessroot"
mkdir -p "$DEBS" "$TROOT"

echo "== refreshing apt lists"
sudo apt-get update -qq 2>&1 | tail -1 || true

cd "$DEBS"
echo "== resolving dependency closure"
PKGS=$(apt-cache depends --recurse --no-recommends --no-suggests --no-conflicts \
        --no-breaks --no-replaces --no-enhances \
        tesseract-ocr tesseract-ocr-heb tesseract-ocr-eng tesseract-ocr-osd 2>/dev/null \
        | grep -E '^[a-zA-Z0-9]' | sed 's/[[:space:]]//g' | sort -u)
echo "   packages: $(echo "$PKGS" | wc -l)"

echo "== downloading"
for p in $PKGS; do
  apt-get download "$p" >/dev/null 2>&1 || echo "   (skip $p)"
done
echo "   debs: $(ls "$DEBS"/*.deb 2>/dev/null | wc -l)"

echo "== extracting into vendor/tessroot"
for d in "$DEBS"/*.deb; do
  dpkg -x "$d" "$TROOT"
done

echo "== testing vendored tesseract"
export LD_LIBRARY_PATH="$TROOT/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export TESSDATA_PREFIX="$TROOT/usr/share/tesseract-ocr/5/tessdata"
"$TROOT/usr/bin/tesseract" --list-langs
echo "== done. Vendored tesseract at $TROOT/usr/bin/tesseract"
