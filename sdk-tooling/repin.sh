#!/usr/bin/env bash
# Re-pin an SDK repo's workflows to one sdk-tooling sha (both `uses: ...@sha` and `tooling_ref:`).
# Usage (from an SDK repo root): <path>/sdk-tooling/repin.sh <40-char-sha>
set -euo pipefail
SHA="${1:?usage: repin.sh <40-char-sha>}"
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "not a full sha: $SHA" >&2; exit 1; }
sed -i -E \
  -e "s#(uses: FinaticORG/\.github/\.github/workflows/sdk-[A-Za-z0-9_.-]+\.yml@)[^[:space:]#]+#\1${SHA}#" \
  -e "s#^([[:space:]]*tooling_ref:[[:space:]]*)['\"]?[0-9a-f]{40}['\"]?#\1${SHA}#" \
  .github/workflows/*.yml
python3 "$(dirname "$0")/check_pin.py"
