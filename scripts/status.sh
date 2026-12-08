#!/bin/bash
# Prints Medusa's current version. Docs never store it: run this instead.
#
#   scripts/status.sh
#
# Shows the version in app/build.gradle.kts, the version in the live latest.json and the top row of
# CHANGELOG.md (all written like v1.3.40), and warns if they differ.
set -uo pipefail
cd "$(dirname "$0")/.."
NAME=$(grep -E '^val MEDUSA_VERSION' app/build.gradle.kts | sed -E 's/.*"(.*)".*/\1/')
TOP=$(grep -m1 -E '^\|[[:space:]]*v[0-9]+\.[0-9]+\.[0-9]+[[:space:]]*\|' CHANGELOG.md | sed -E 's/^\|[[:space:]]*v([0-9.]+).*/\1/')
LIVE=$(python3 - <<'PY'
import json, urllib.request
url = "https://raw.githubusercontent.com/MysticalMayfly/medusa/updates/latest.json"
try:
    req = urllib.request.Request(url, headers={"User-Agent": "medusa-status"})
    print(json.load(urllib.request.urlopen(req, timeout=15))["versionName"])
except Exception as e:
    print("ERR")
PY
)
echo "app/build.gradle.kts : v${NAME:-?}"
MISMATCH=0
if [ "$LIVE" = "ERR" ]; then
  echo "live latest.json     : unreachable here"   # e.g. the Mac VM; not counted as a mismatch
else
  echo "live latest.json     : v$LIVE"
  [ "$NAME" != "$LIVE" ] && MISMATCH=1
fi
echo "CHANGELOG.md top row : v${TOP:-?}"
[ "$NAME" != "$TOP" ] && MISMATCH=1
if [ "$MISMATCH" = 1 ]; then
  echo
  echo "WARNING: these differ."
  echo "  The live latest.json cache may lag after a publish, see docs/updater.md Caching."
  echo "  Mid-release it is normal for build.gradle.kts and CHANGELOG.md to be one version ahead of the live file."
  echo "  (Versions published before v1.3.40 were all named \"1.3\" in latest.json.)"
fi
exit 0
