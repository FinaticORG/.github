#!/usr/bin/env bash
# Point an ECR tag at an existing image digest without pulling or pushing layers.
# Usage: ecr_tag_digest.sh <repository> <sha256:digest> <tag>
# Used for the lane tag (staging/production) and the protected rollback tag, for
# images built in this run and for staging-tested images promoted unchanged.
set -uo pipefail
REPOSITORY="$1" DIGEST="$2" TAG="$3"
[[ "$DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "invalid digest '$DIGEST'"; exit 1; }
workdir="$(mktemp -d)" || exit 1
trap 'rm -rf "$workdir"' EXIT
# batch-get-image by digest returns one entry per existing tag; every entry
# carries the same manifest bytes, so use the first.
aws ecr batch-get-image \
  --repository-name "$REPOSITORY" \
  --image-ids imageDigest="$DIGEST" \
  --accepted-media-types \
    application/vnd.oci.image.index.v1+json \
    application/vnd.oci.image.manifest.v1+json \
    application/vnd.docker.distribution.manifest.list.v2+json \
    application/vnd.docker.distribution.manifest.v2+json \
  --output json > "$workdir/image.json" || exit 1
jq -e --arg d "$DIGEST" '(.images | length) >= 1 and all(.images[]; .imageId.imageDigest == $d)' \
  "$workdir/image.json" > /dev/null || { echo "ECR returned no image for $DIGEST"; exit 1; }
jq -j '.images[0].imageManifest' "$workdir/image.json" > "$workdir/manifest.json" || exit 1
media_type="$(jq -r '.images[0].imageManifestMediaType' "$workdir/image.json")" || exit 1
if ! aws ecr put-image \
  --repository-name "$REPOSITORY" \
  --image-tag "$TAG" \
  --image-digest "$DIGEST" \
  --image-manifest "file://$workdir/manifest.json" \
  --image-manifest-media-type "$media_type" > /dev/null 2> "$workdir/put.err"; then
  grep -q ImageAlreadyExistsException "$workdir/put.err" || { cat "$workdir/put.err"; exit 1; }
fi
[ "$(aws ecr describe-images \
  --repository-name "$REPOSITORY" \
  --image-ids imageTag="$TAG" \
  --query 'imageDetails[0].imageDigest' --output text)" = "$DIGEST" ] \
  || { echo "$TAG does not point at $DIGEST"; exit 1; }
