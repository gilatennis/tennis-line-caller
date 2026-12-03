#!/usr/bin/env bash
# Build uvgRTP once per Pi, outside cameras_cpp/build, so changes to our
# CMakeLists.txt never trigger a uvgRTP rebuild (~4 min on a Pi Zero 2 W).
# CMakeLists.txt picks it up from $UVGRTP_ROOT when libuvgrtp.a exists.
# Idempotent: exits immediately if this version is already built.
set -euo pipefail

UVGRTP_TAG="v4.0.1"
UVGRTP_ROOT="${UVGRTP_ROOT:-$HOME/uvgrtp-$UVGRTP_TAG}"
SRC="$UVGRTP_ROOT/src"
BUILD="$UVGRTP_ROOT/build"

if [[ -f "$BUILD/libuvgrtp.a" && -f "$UVGRTP_ROOT/.built" ]]; then
  echo "  uvgRTP $UVGRTP_TAG already built at $UVGRTP_ROOT"
  exit 0
fi

mkdir -p "$UVGRTP_ROOT"
if [[ ! -f "$SRC/CMakeLists.txt" ]]; then
  # Reuse the copy FetchContent already downloaded, if present (no network).
  OLD="$HOME/cameras_cpp/build/_deps/uvgrtp-src"
  if [[ -f "$OLD/CMakeLists.txt" ]]; then
    echo "  uvgRTP: copying source from $OLD"
    cp -a "$OLD" "$SRC"
  else
    echo "  uvgRTP: cloning $UVGRTP_TAG"
    git clone --quiet --depth 1 --branch "$UVGRTP_TAG" \
      https://github.com/ultravideo/uvgRTP.git "$SRC"
  fi
fi

echo "  uvgRTP: building $UVGRTP_TAG (one-time, a few minutes)"
# -include algorithm: uvgRTP v4.0.1 uses std::find_if without <algorithm>,
# which GCC 14's libstdc++ rejects.
cmake -S "$SRC" -B "$BUILD" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_FLAGS="-include algorithm" \
  -DUVGRTP_DISABLE_TESTS=ON \
  -DUVGRTP_DISABLE_EXAMPLES=ON \
  -DUVGRTP_DISABLE_INSTALL=ON \
  -DUVGRTP_DISABLE_WERROR=ON >/dev/null
ninja -C "$BUILD" -j 2 uvgrtp
touch "$UVGRTP_ROOT/.built"
echo "  uvgRTP: done"
