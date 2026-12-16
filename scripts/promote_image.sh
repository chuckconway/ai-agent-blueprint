#!/usr/bin/env bash
# Tag the image that was built and tested from this commit's code as the release.
#
# Usage: promote_image.sh <image>      e.g. ghcr.io/owner/app
#
# It doesn't use dev-latest, which is whatever was built last: older than this
# release if the dev build failed or is still running, newer if dev has moved on.
# It needs the full git history (fetch-depth: 0) and a login to the registry.
set -euo pipefail

image="${1:?usage: promote_image.sh <image>}"
release="$(git rev-parse HEAD)"

# The files whose changes don't start CI, so they never get an image of their own.
# Keep this the same as paths-ignore in the CI workflow.
ignored=(':(exclude)ui' ':(exclude,glob)*.md')
registry_error=""

# The release is usually a merge commit, so look for the dev commit with the same code.
for commit in $(git rev-list --max-count=200 HEAD origin/dev); do
  git diff --quiet "$commit" "$release" -- . "${ignored[@]}" || continue
  source="$image:dev-$commit"
  if ! output="$(docker buildx imagetools inspect "$source" 2>&1)"; then
    registry_error="$output"
    continue
  fi

  # Copies the tags inside the registry, so the released image is exactly the tested one.
  docker buildx imagetools create --tag "$image:latest" --tag "$image:$release" "$source"
  echo "Released $source"
  exit 0
done

echo "ERROR: no dev image was built from the code in $release." >&2
echo "Check that CI passed on dev and has finished, then run this job again." >&2
echo "Last answer from the registry: ${registry_error:-none}" >&2
exit 1
