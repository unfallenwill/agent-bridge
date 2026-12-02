#!/usr/bin/env sh
# Install the Yifang executable for this skill from GitHub Releases.
#
# Usage: ./scripts/install.sh [version]
# The version defaults to the value embedded below. The script downloads the
# archive for the current platform, verifies its checksum, and extracts the
# binary into ./bin.

set -eu

DEFAULT_VERSION="v0.1.0"
REPO="unfallenwill/yifang"
VERSION="${1:-$DEFAULT_VERSION}"
RELEASE_BASE_URL="${YIFANG_RELEASE_BASE_URL:-https://github.com/${REPO}/releases/download}"

# Normalize: accept both "0.1.0" and "v0.1.0".
case "$VERSION" in
  v*) ;;
  *) VERSION="v$VERSION" ;;
esac

OS="$(uname -s)"
ARCH="$(uname -m)"
case "$OS" in
  Linux) GOOS=linux ;;
  Darwin) GOOS=darwin ;;
  *) echo "error: unsupported operating system: $OS" >&2; exit 1 ;;
esac
case "$ARCH" in
  x86_64|amd64) GOARCH=amd64 ;;
  aarch64|arm64) GOARCH=arm64 ;;
  *) echo "error: unsupported architecture: $ARCH" >&2; exit 1 ;;
esac

ARCHIVE_NAME="yifang_${GOOS}_${GOARCH}"
EXT="tar.gz"
if [ "$GOOS" = "windows" ]; then
  EXT="zip"
fi

ASSET="${ARCHIVE_NAME}.${EXT}"
URL="${RELEASE_BASE_URL}/${VERSION}/${ASSET}"
CHECKSUMS_URL="${RELEASE_BASE_URL}/${VERSION}/checksums.txt"

WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

echo "Downloading $URL"
if command -v curl >/dev/null 2>&1; then
  curl -fsSL -o "$WORK_DIR/$ASSET" "$URL"
else
  wget -q -O "$WORK_DIR/$ASSET" "$URL"
fi

if command -v curl >/dev/null 2>&1; then
  curl -fsSL -o "$WORK_DIR/checksums.txt" "$CHECKSUMS_URL"
else
  wget -q -O "$WORK_DIR/checksums.txt" "$CHECKSUMS_URL"
fi

EXPECTED="$(grep "${ASSET}$" "$WORK_DIR/checksums.txt" | awk '{print $1}')"
if [ -z "$EXPECTED" ]; then
  echo "error: checksum for $ASSET not found in checksums.txt" >&2
  exit 1
fi

if command -v sha256sum >/dev/null 2>&1; then
  ACTUAL="$(sha256sum "$WORK_DIR/$ASSET" | awk '{print $1}')"
elif command -v shasum >/dev/null 2>&1; then
  ACTUAL="$(shasum -a 256 "$WORK_DIR/$ASSET" | awk '{print $1}')"
else
  echo "error: no sha256 checksum tool found (need sha256sum or shasum)" >&2
  exit 1
fi

if [ "$EXPECTED" != "$ACTUAL" ]; then
  echo "error: checksum mismatch for $ASSET" >&2
  echo "  expected: $EXPECTED" >&2
  echo "  actual:   $ACTUAL" >&2
  exit 1
fi

mkdir -p bin
if [ "$EXT" = "tar.gz" ]; then
  tar -xzf "$WORK_DIR/$ASSET" -C "$WORK_DIR"
else
  unzip -q "$WORK_DIR/$ASSET" -d "$WORK_DIR"
fi
if [ ! -f "$WORK_DIR/yifang" ] && [ -f "$WORK_DIR/yifang.exe" ]; then
  cp "$WORK_DIR/yifang.exe" bin/yifang.exe
else
  cp "$WORK_DIR/yifang" bin/yifang
fi
chmod +x bin/yifang 2>/dev/null || true

echo "Installed $(bin/yifang --help 2>&1 | head -1 || echo 'bin/yifang')"
echo "Yifang is ready at $(pwd)/bin/yifang"
