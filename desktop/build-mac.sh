#!/usr/bin/env bash
# Build the prepfix desktop app for Apple Silicon Macs: desktop/src-tauri/target/release/bundle/
#
# Needs: uv, Rust, the Tauri CLI (cargo install tauri-cli --version "^2" --locked),
# Xcode command line tools, and a tracedraw-cli 0.60.1+ build (see README) or TRACEDRAW_CLI.
# Ghostscript is built here from Artifex's source release with its own bundled libraries,
# so the app needs nothing from Homebrew.
set -euo pipefail

GS_VERSION="10.08.1"
GS_TAG="gs10081"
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
TD="${TRACEDRAW_CLI:-}"
if [ -z "$TD" ]; then
  TD="$(ls -t "$ROOT"/bin/tracedraw-cli "$ROOT"/tracedraw*/target/release/tracedraw-cli 2>/dev/null | head -1 || true)"
fi
[ -x "$TD" ] || { echo "tracedraw-cli not found. Build it (see README) or set TRACEDRAW_CLI."; exit 1; }
TD_VERSION=""
CARGO_TOML="$(cd "$(dirname "$TD")/../.." && pwd)/Cargo.toml"
if [ -f "$CARGO_TOML" ]; then
  TD_VERSION="$(sed -n 's/^version *= *"\(.*\)"/\1/p' "$CARGO_TOML" | head -1)"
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
echo "== Smoke test"
"$ROOT/.venv/bin/python" "$DESK/smoke_test.py" "$PAYLOAD"

# ---------------------------------------------------------------- 5. the app
echo "== Building the app"
cd "$DESK/src-tauri"
cargo tauri build --bundles app,dmg
echo
echo "Done:"
ls -1 "$DESK/src-tauri/target/release/bundle/macos/" "$DESK/src-tauri/target/release/bundle/dmg/"
