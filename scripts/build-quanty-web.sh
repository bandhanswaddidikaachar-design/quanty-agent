#!/usr/bin/env bash
# Reproducible build + brand-v2/overlay patch of the Quanty webapp.
#
# Run inside a COPY of the repo (never against the live OCI checkout):
#   bash scripts/build-quanty-web.sh [STAGE_DIR]
#
# Requires Node >= 26 (engines.node) and pnpm 12.15.0 (pm/lock.json pin) on PATH.
# On the Quanty OCI host the pinned toolchain lives under:
#   /opt/quanty-agent/.hermes/tools/node-26.15.1-linux-arm64/bin
#   /opt/quanty-agent/.hermes/tools/pnpm-12.15.0-linux-arm64
# Output: apps/desktop/dist-webapp (and copied to STAGE_DIR/dist-webapp when given).
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
STAGE="${1:-}"
OUT="$ROOT/apps/desktop/dist-webapp"
PUBLIC="$ROOT/web/public"

if [ -d /opt/quanty-agent/.hermes/tools/node-26.15.1-linux-arm64/bin ]; then
  export PATH="/opt/quanty-agent/.hermes/tools/node-26.15.1-linux-arm64/bin:/opt/quanty-agent/.hermes/tools/pnpm-12.15.0-linux-arm64:$PATH"
fi

cd "$ROOT"
node -v
pnpm -v
node apps/desktop/scripts/build-webapp.mjs

# Hand patches the Vite build does not emit: brand v2 PWA assets + account overlay.
for f in icon.svg favicon.ico icon-192.png icon-512.png apple-touch-icon.png manifest.webmanifest quantos-account.js quantos-account.css; do
  if [ ! -f "$PUBLIC/$f" ]; then
    echo "missing $PUBLIC/$f" >&2
    exit 1
  fi
  cp -a "$PUBLIC/$f" "$OUT/$f"
done

python3 - "$OUT/index.html" <<'PY'
import sys
p = sys.argv[1]
s = open(p, encoding='utf-8').read()
s = s.replace('href="./apple-touch-icon.png"', 'href="/apple-touch-icon.png"')
s = s.replace('content="width=device-width, initial-scale=1.0, interactive-widget=resizes-content"', 'content="width=device-width, initial-scale=1.0, interactive-widget=resizes-content, viewport-fit=cover"')
s = s.replace('href="./icon.svg"', 'href="/icon.svg"')
s = s.replace('href="./manifest.webmanifest"', 'href="/manifest.webmanifest"')
s = s.replace('href="./icon-192.png"', 'href="/icon-192.png"')
if 'href="/quantos-account.css?v=48a"' not in s:
    s = s.replace('  </head>', '      <link rel="stylesheet" href="/quantos-account.css?v=48a" />\n  </head>', 1)
if 'src="/quantos-account.js?v=48a"' not in s:
    s = s.replace('  </body>', '      <script src="/quantos-account.js?v=48a" defer></script>\n  </body>', 1)
open(p, 'w', encoding='utf-8', newline='\n').write(s)
PY

# Sanity: bundles parse as ES modules and carry the Wave 37A error-surface classifier.
for asset in "$OUT"/assets/main-*.js "$OUT"/assets/index-*.js; do
  tmp=$(mktemp /tmp/quanty-js-check-XXXXXX.mjs)
  cp "$asset" "$tmp"
  node --check "$tmp"
  rm -f "$tmp"
done

if grep -rqF 'out of credits' "$OUT/assets"; then
  echo "ERROR_SURFACE_BUNDLE=present"
else
  echo "ERROR_SURFACE_BUNDLE=missing" >&2
  exit 1
fi

# Wave 48: Team Playbooks catalog for Quanty Market
if [ -d "$ROOT/extensions/playbooks" ]; then
  rm -rf "$OUT/playbooks"
  cp -a "$ROOT/extensions/playbooks" "$OUT/playbooks"
fi

# Wave 39A: Quanty rebrand + friendly rate-limit card must be in the built bundle.
if grep -q '<title>Quanty' "$OUT/index.html" &&
   grep -rqF 'Quanty Market' "$OUT/assets"; then
  echo "QUANTY_BRAND_BUNDLE=present"
else
  echo "QUANTY_BRAND_BUNDLE=missing" >&2
  exit 1
fi

# Wave 43A/48/51: no pre-rebrand visible phrases may remain in any emitted asset (assets + playbooks).
for phrase in "Hermes Market" "Hermes Agent" "Hermes agent" "Welcome to Hermes" "Talk to Hermes" "Message Hermes" "Hermes Portal" "Hermes Bench" "Share with Nous" "Your Nous plan" "What should Hermes look at?" "hey hermes" "Nous account" "Nous Research"; do
  if grep -rqF "$phrase" "$OUT/assets"; then
    echo "REBRAND_RESIDUE=missing phrase=$phrase" >&2
    exit 1
  fi
done
echo "QUANTY_REBRAND_V2_BUNDLE=ok"

if grep -q 'viewport-fit=cover' "$OUT/index.html" &&
   grep -q 'name="theme-color" content="#070812"' "$OUT/index.html" &&
   grep -q 'rel="icon" type="image/svg+xml" href="/icon.svg"' "$OUT/index.html" &&
   grep -q 'rel="alternate icon" type="image/x-icon" href="/favicon.ico"' "$OUT/index.html" &&
   grep -q 'rel="manifest" href="/manifest.webmanifest"' "$OUT/index.html" &&
   grep -q 'href="/quantos-account.css?v=48a"' "$OUT/index.html" &&
   grep -q 'src="/quantos-account.js?v=48a" defer' "$OUT/index.html"; then
  echo "INDEX_HEAD_PATCHES=ok"
else
  echo "INDEX_HEAD_PATCHES=missing" >&2
  exit 1
fi

if [ -n "$STAGE" ]; then
  mkdir -p "$STAGE"
  rm -rf "$STAGE/dist-webapp"
  cp -a "$OUT" "$STAGE/dist-webapp"
  ( cd "$STAGE/dist-webapp" && find . -type f -print0 | sort -z | xargs -0 sha256sum ) > "$STAGE/MANIFEST.sha256"
  tar -C "$STAGE" -czf "$STAGE/dist-webapp.tar.gz" dist-webapp
  sha256sum "$STAGE/dist-webapp.tar.gz" "$STAGE/dist-webapp/index.html"
fi

echo "built $OUT"
