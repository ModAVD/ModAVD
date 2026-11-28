#!/usr/bin/env bash
# Host-side driver (CI and local): resolve a target and build kernelsu.ko inside the DDK container.
# Usage: tools/ksu-lkm/build-target.sh <target-id> <ksu-repo-dir> <ksu-ref> <work-dir>
set -euo pipefail

TARGET=$1
KSU_REPO=$2
KSU_REF=$3
WORK=$4
ROOT=$(cd "$(dirname "$0")" && pwd)

TDIR=$WORK/$TARGET
mkdir -p "$TDIR"
python3 -I "$ROOT/fetch_kernel_source.py" --target "$TARGET" --out "$TDIR"

# shellcheck disable=SC1090,SC1091
source <(tr -d '\r' < "$TDIR/target.env")
read -r -a PATCH_LIST <<< "$PATCHES"

echo "== Building $TARGET @ $KSU_REF in $DDK_IMAGE (patches: ${PATCH_LIST[*]:-none})"
docker run --rm \
  -e KERNEL_RELEASE="$KERNEL_RELEASE" \
  -v "$TDIR:/in" \
  -v "$KSU_REPO:/ksu:ro" \
  -v "$ROOT/patches:/patches:ro" \
  -v "$ROOT/build-lkm.sh:/build-lkm.sh:ro" \
  "$DDK_IMAGE" bash /build-lkm.sh "$SRC_TGZ" "$KSU_REF" "out" ${PATCH_LIST[@]+"${PATCH_LIST[@]}"}
