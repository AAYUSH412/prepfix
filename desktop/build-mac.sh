#!/usr/bin/env bash
# Build the prepfix desktop app for Apple Silicon Macs: desktop/src-tauri/target/release/bundle/
#
# Needs: uv, Rust, the Tauri CLI (cargo install tauri-cli --version "^2" --locked) and the
# Xcode command line tools. Ghostscript is built here from Artifex's source release with its
# own bundled libraries, and tracedraw-cli comes from TraceDraw's official release, so the
# app needs nothing from Homebrew. Both downloads are checked against pinned checksums.
# Windows: desktop/build-win.ps1 (run by .github/workflows/desktop.yml).
set -euo pipefail

GS_VERSION="10.08.1"
GS_TAG="gs10081"
TD_VERSION="0.60.2"
TD_MAC_SHA256="b0b79104512b1b38d3dbd105321e8952f331b610c1dbeacd765bb051da6c03d0"   # tracedraw-0.60.2-macos-arm64.dmg
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DESK="$ROOT/desktop"
DEPS="$ROOT/build-deps"
BUILD="$DESK/build"
PAYLOAD="$BUILD/payload"
GS_PREFIX="$DEPS/gs-$GS_VERSION-macos-arm64"
CLEAN_PATH="/usr/bin:/bin:/usr/sbin:/sbin"

[ "$(uname -m)" = "arm64" ] || { echo "This script builds for Apple Silicon (arm64) only."; exit 1; }

# ---------------------------------------------------------------- 1. Ghostscript
if [ ! -x "$GS_PREFIX/bin/gs" ]; then
  echo "== Building Ghostscript $GS_VERSION (about 3 minutes)"
  mkdir -p "$DEPS/src"
  cd "$DEPS/src"
  if [ ! -d "ghostscript-$GS_VERSION" ]; then
    curl -fL -o "ghostscript-$GS_VERSION.tar.xz" \
      "https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/download/$GS_TAG/ghostscript-$GS_VERSION.tar.xz"
    curl -fL -o SHA512SUMS \
      "https://github.com/ArtifexSoftware/ghostpdl-downloads/releases/download/$GS_TAG/SHA512SUMS"
    grep "ghostscript-$GS_VERSION.tar.xz" SHA512SUMS | shasum -a 512 -c -
    tar xf "ghostscript-$GS_VERSION.tar.xz"
  fi
  cd "ghostscript-$GS_VERSION"
  # A clean PATH and no pkg-config, so nothing from Homebrew gets linked in.
  env -i HOME="$HOME" PATH="$CLEAN_PATH" MACOSX_DEPLOYMENT_TARGET=12.0 PKG_CONFIG=false \
    ./configure --prefix="$GS_PREFIX" \
      --without-tesseract --without-x --disable-cups --disable-gtk --disable-dbus \
      --disable-fontconfig --without-libidn --without-libpaper --without-ijs \
      --without-pdftoraster --without-urf > "$DEPS/gs-configure.log"
  env -i HOME="$HOME" PATH="$CLEAN_PATH" MACOSX_DEPLOYMENT_TARGET=12.0 make -j"$(sysctl -n hw.ncpu)" > "$DEPS/gs-make.log" 2>&1
  env -i HOME="$HOME" PATH="$CLEAN_PATH" make install > "$DEPS/gs-install.log" 2>&1
fi
# The app's gs may use only macOS's own libraries.
if otool -L "$GS_PREFIX/bin/gs" | tail -n +2 | grep -v -E '^\s*/usr/lib/|^\s*/System/' ; then
  echo "Ghostscript links to libraries outside macOS (above). Stop."; exit 1
fi

# ---------------------------------------------------------------- 2. tracedraw-cli
# From TraceDraw's official release (Apache-2.0); its tracedraw-cli uses only macOS's own
# libraries. Set TRACEDRAW_CLI (and TRACEDRAW_VERSION) to bundle your own build instead.
TD="${TRACEDRAW_CLI:-}"
if [ -z "$TD" ]; then
  TD="$DEPS/tracedraw-$TD_VERSION-macos-arm64/tracedraw-cli"
  if [ ! -x "$TD" ]; then
    echo "== Downloading TraceDraw $TD_VERSION"
    mkdir -p "$DEPS/src" "$(dirname "$TD")"
    DMG="$DEPS/src/tracedraw-$TD_VERSION-macos-arm64.dmg"
    curl -fL -o "$DMG" \
      "https://github.com/tracedraw/tracedraw/releases/download/v$TD_VERSION/tracedraw-$TD_VERSION-macos-arm64.dmg"
    echo "$TD_MAC_SHA256  $DMG" | shasum -a 256 -c -
    MNT="$(mktemp -d)"
    hdiutil attach -nobrowse -readonly -mountpoint "$MNT" "$DMG" >/dev/null
    cp "$MNT/TraceDraw.app/Contents/MacOS/tracedraw-cli" "$TD"
    hdiutil detach "$MNT" >/dev/null
  fi
else
  TD_VERSION="${TRACEDRAW_VERSION:-}"
fi
[ -x "$TD" ] || { echo "tracedraw-cli not found: $TD"; exit 1; }
if otool -L "$TD" | tail -n +2 | grep -v -E '^\s*/usr/lib/|^\s*/System/' ; then
  echo "tracedraw-cli links to libraries outside macOS (above). Stop."; exit 1
fi

# ---------------------------------------------------------------- 3. the server (PyInstaller)
echo "== Freezing the prepfix server"
cd "$ROOT"
[ -x .venv/bin/python ] || uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -q -e . pyinstaller
rm -rf "$BUILD/pyi" "$BUILD/pyi-work"
.venv/bin/pyinstaller --noconfirm --clean --log-level WARN \
  --onedir --name prepfix-server \
  --distpath "$BUILD/pyi" --workpath "$BUILD/pyi-work" --specpath "$BUILD" \
  --add-data "$ROOT/prepfix/static:prepfix/static" \
  --exclude-module tkinter --exclude-module mcp \
  "$DESK/server_entry.py"

# ---------------------------------------------------------------- 4. payload
rm -rf "$PAYLOAD"
mkdir -p "$PAYLOAD/bin"
cp -R "$BUILD/pyi/prepfix-server" "$PAYLOAD/server"
cp "$GS_PREFIX/bin/gs" "$PAYLOAD/bin/gs"
cp "$TD" "$PAYLOAD/bin/tracedraw-cli"
[ -n "$TD_VERSION" ] && echo "$TD_VERSION" > "$PAYLOAD/bin/tracedraw-cli.version"
chmod +x "$PAYLOAD/bin/gs" "$PAYLOAD/bin/tracedraw-cli" "$PAYLOAD/server/prepfix-server"

# Smoke test: the frozen server, with the bundled gs, fixes a file before we package it.
if [ ! -f "$ROOT/testset/pdfs/01-control-normal.pdf" ]; then
  echo "== Making the test files"
  uv run --no-project --with pymupdf --with pillow python "$ROOT/testset/make_testset.py" "$ROOT/testset/pdfs" > /dev/null
fi
echo "== Smoke test"
"$ROOT/.venv/bin/python" "$DESK/smoke_test.py" "$PAYLOAD"

# ---------------------------------------------------------------- 5. the app
echo "== Building the app"
cd "$DESK/src-tauri"
cargo tauri build --bundles app,dmg
echo
echo "Done:"
ls -1 "$DESK/src-tauri/target/release/bundle/macos/" "$DESK/src-tauri/target/release/bundle/dmg/"
