#!/bin/zsh
# Builds the macOS image engine (stable-diffusion.cpp sd-server, Metal, arm64, macOS 13.3+) into vendor/engine-mac/
# from the pinned commit. The upstream macOS release needs macOS 26, so the app ships its own build.
# Needs: Xcode Command Line Tools, git, cmake (brew install cmake).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
COMMIT=$(python3 -c "import json;print(json.load(open('$ROOT/app/manifest.json'))['engine']['commit'])")
SRC="${SDCPP_SRC:-$ROOT/build/sdcpp-src}"
OUT="$ROOT/vendor/engine-mac"
if [[ ! -d "$SRC/.git" ]]; then
  git clone -q --recursive https://github.com/leejet/stable-diffusion.cpp "$SRC"
fi
git -C "$SRC" fetch -q origin "$COMMIT" 2>/dev/null || true
git -C "$SRC" checkout -q "$COMMIT"
git -C "$SRC" submodule update --init --recursive -q
rm -rf "$SRC/build-goyalma"
cmake -S "$SRC" -B "$SRC/build-goyalma" -DCMAKE_BUILD_TYPE=Release -DSD_METAL=ON -DGGML_METAL_EMBED_LIBRARY=ON \
  -DCMAKE_OSX_DEPLOYMENT_TARGET=13.3 -DCMAKE_OSX_ARCHITECTURES=arm64 -DGGML_NATIVE=OFF \
  -DSD_OPENSSL=OFF -DSD_SERVER_BUILD_FRONTEND=OFF -DSD_BUILD_SHARED_LIBS=OFF -DBUILD_SHARED_LIBS=OFF >/dev/null
cmake --build "$SRC/build-goyalma" --config Release -j "$(sysctl -n hw.ncpu)" --target sd-server >/dev/null
BIN="$SRC/build-goyalma/bin/sd-server"
# only system libraries may be linked
if otool -L "$BIN" | tail -n +2 | grep -v -E "^\s*(/usr/lib/|/System/Library/)" | grep -q .; then
  otool -L "$BIN"; echo "engine links non-system libraries"; exit 1
fi
mkdir -p "$OUT"
cp "$BIN" "$OUT/sd-server"
cp "$SRC/LICENSE" "$OUT/LICENSE-stable-diffusion.cpp.txt"
cp "$SRC/ggml/LICENSE" "$OUT/LICENSE-ggml.txt" 2>/dev/null || true
echo "$COMMIT" > "$OUT/COMMIT"

echo "$OUT/sd-server"
