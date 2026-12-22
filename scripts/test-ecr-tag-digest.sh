#!/usr/bin/env bash
# Offline test of actions/ecr-tag-digest/ecr_tag_digest.sh with a fake `aws` on PATH.
set -uo pipefail
SCRIPT="$(cd "$(dirname "$0")/.." && pwd)/actions/ecr-tag-digest/ecr_tag_digest.sh"
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
D="sha256:$(printf 'a%.0s' $(seq 64))"
mkdir "$work/bin"
cat > "$work/bin/aws" <<FAKE
#!/usr/bin/env bash
echo "\$*" >> "$work/aws.log"
case "\$2" in
  batch-get-image) printf '{"images":[{"imageId":{"imageDigest":"%s"},"imageManifest":"{}","imageManifestMediaType":"application/vnd.oci.image.manifest.v1+json"}]}' "\${FAKE_DIGEST:-$D}" ;;
  put-image) [ -n "\${FAKE_EXISTS:-}" ] && { echo ImageAlreadyExistsException >&2; exit 1; }; exit 0 ;;
  describe-images) echo "\${FAKE_TAG_DIGEST:-$D}" ;;
esac
FAKE
chmod +x "$work/bin/aws"
export PATH="$work/bin:$PATH"
fail=0
expect() { local want=$1 name=$2; shift 2; "$@" > "$work/out" 2>&1; local got=$?; if { [ "$want" = ok ] && [ $got -eq 0 ]; } || { [ "$want" = fail ] && [ $got -ne 0 ]; }; then echo "ok   $name"; else echo "FAIL $name (exit $got)"; cat "$work/out"; fail=1; fi; }
expect fail "rejects a malformed digest" bash "$SCRIPT" repo notadigest tag
expect ok   "tags an existing digest" bash "$SCRIPT" repo "$D" tag
grep -q "put-image --repository-name repo --image-tag tag --image-digest $D" "$work/aws.log" || { echo "FAIL put-image arguments"; fail=1; }
FAKE_EXISTS=1 expect ok "an existing identical tag is fine" bash "$SCRIPT" repo "$D" tag
FAKE_TAG_DIGEST="sha256:$(printf 'b%.0s' $(seq 64))" expect fail "fails when the tag points elsewhere" bash "$SCRIPT" repo "$D" tag
FAKE_DIGEST="sha256:$(printf 'c%.0s' $(seq 64))" expect fail "fails when ECR returns another digest" bash "$SCRIPT" repo "$D" tag
exit $fail
