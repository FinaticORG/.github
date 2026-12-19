#!/usr/bin/env bash
# Pin a FinaticAPI artifact: copy the spec and write provenance with sha256.
# Usage: scripts/tooling.sh pull_spec [ref-or-sha]   (default ref: develop)
# GH_TOKEN needs contents:read on the private FinaticORG/FinaticAPI repo.
set -euo pipefail
ROOT="$(pwd)"; REF="${1:-develop}"
SHA=$(gh api "repos/FinaticORG/FinaticAPI/commits/$REF" -q .sha)
gh api -H "Accept: application/vnd.github.raw" \
  "repos/FinaticORG/FinaticAPI/contents/artifacts/openapi/finaticapi-v1.json?ref=$SHA" > "$ROOT/spec/finaticapi-v1.json"
python3 - "$ROOT/spec" "$SHA" "$REF" <<'PY'
import hashlib, json, sys, pathlib
d, sha, ref = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
spec = d / "finaticapi-v1.json"
prov = d / "finaticapi-v1.provenance.json"
# Keep SDK-specific provenance keys (e.g. generator_library) already in the file.
data = json.loads(prov.read_text()) if prov.exists() else {
    "generator": "openapitools/openapi-generator-cli", "generator_version": "7.18.0"}
data.update({
    "source_repo": "FinaticORG/FinaticAPI", "source_ref": ref, "source_sha": sha,
    "artifact_path": "artifacts/openapi/finaticapi-v1.json",
    "sha256": hashlib.sha256(spec.read_bytes()).hexdigest()})
prov.write_text(json.dumps(data, indent=2) + "\n")
PY
echo "pinned FinaticAPI@$SHA"
