#!/bin/zsh
# Builds dist/GoyAlma-Image-<version>-Windows-Setup.exe (x64) with NSIS from macOS.
# Engine: the official Windows release of stable-diffusion.cpp (Vulkan for any GPU, CPU fallback),
# checked against the SHA-256 digests in vendor/SHA256SUMS-engines.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION=$(python3 -c "import json;print(json.load(open('$ROOT/app/manifest.json'))['version'])")
PYTGZ="$ROOT/vendor/cpython-3.12.16+20261211-x86_64-pc-windows-msvc-install_only.tar.gz"
STAGE="$ROOT/build/stage-win"
NSIS_SHARE="$(brew --prefix makensis)/share/nsis"
(cd "$ROOT/vendor" && shasum -a 256 -c SHA256SUMS-engines >/dev/null) || { echo "engine archive checksum mismatch"; exit 1; }
rm -rf "$STAGE"; mkdir -p "$STAGE"

mkdir -p "$ROOT/build/art"
rsvg-convert -w 2048 -h 2048 "$ROOT/app/ui/logo.svg" -o "$ROOT/build/art/logo-2048.png"  # brew install librsvg
swift "$ROOT/build/make_art.swift" "$ROOT/build/art" >/dev/null
"$ROOT/.build-venv/bin/python" - "$ROOT/build/art" "$STAGE" <<'PY'
import sys
from pathlib import Path
from PIL import Image
art, stage = Path(sys.argv[1]), Path(sys.argv[2])
sizes = [16, 24, 32, 48, 64, 128, 256]
imgs = [Image.open(art / f"win-icon-{s}.png").convert("RGBA") for s in sizes]
imgs[-1].save(stage / "goyalma-image.ico", format="ICO", sizes=[(s, s) for s in sizes], append_images=imgs[:-1])
Image.open(art / "nsis-welcome.png").convert("RGB").resize((164, 314), Image.LANCZOS).save(stage / "nsis-welcome.bmp", format="BMP")
Image.open(art / "nsis-header.png").convert("RGB").resize((150, 57), Image.LANCZOS).save(stage / "nsis-header.bmp", format="BMP")
PY
python3 "$ROOT/build/make_nsis_lang.py" "$NSIS_SHARE" "$STAGE/lang"
(printf "\xef\xbb\xbf"; cat "$ROOT/windows/notice.txt") > "$STAGE/notice.txt"

tar xzf "$PYTGZ" -C "$STAGE"
P="$STAGE/python"
find "$P" -name "*.pdb" -delete
rm -rf "$P/include" "$P/tcl" "$P/Lib/test" "$P/Lib/idlelib" "$P/Lib/tkinter" "$P/Lib/turtledemo" "$P/Lib/ensurepip" \
       "$P/Lib/site-packages/pip" "$P/DLLs/_tkinter.pyd" "$P/DLLs/tcl"*.dll "$P/DLLs/tk"*.dll "$P/libs"
find "$P" -name "__pycache__" -type d -prune -exec rm -rf {} +
mkdir -p "$STAGE/app"
rsync -a --exclude "__pycache__" --exclude "*.pyc" --exclude ".DS_Store" "$ROOT/app/" "$STAGE/app/"

# image engine (sd-server) as a Vulkan and a CPU build
E="$STAGE/engine"; mkdir -p "$E"
unpack() {  # zip, dest, keep-pattern
  local tmp="$STAGE/_x"; rm -rf "$tmp"; mkdir -p "$tmp"; unzip -q "$1" -d "$tmp"
  local src="$tmp"; [[ $(ls "$tmp" | wc -l) -eq 1 && -d "$tmp/$(ls "$tmp")" ]] && src="$tmp/$(ls "$tmp")"
  mkdir -p "$2"
  cp "$src"/*.dll "$2/"
  cp "$src/$3" "$2/"
  cp "$src"/*.txt "$2/" 2>/dev/null || true
  for f in "$src"/LICENSE*(N); do cp "$f" "$2/"; done
  rm -rf "$tmp"
}
SDV=$(python3 -c "import json;print(json.load(open('$ROOT/app/manifest.json'))['engine']['release'].split('-')[-1])")
unpack "$ROOT/vendor/sdcpp/sd-master-$SDV-bin-win-vulkan-x64.zip" "$E/vulkan" sd-server.exe
unpack "$ROOT/vendor/sdcpp/sd-master-$SDV-bin-win-cpu-x64.zip" "$E/cpu" sd-server.exe

# Microsoft Visual C++ 2015-2022 x64 runtime (the engine's DLLs need MSVCP140.dll)
VCREDIST="$ROOT/vendor/vcredist/vc_redist.x64.exe"
VCSHA="cc0ff0eb1dc3f5188ae6300faef32bf5beeba4bdd6e8e445a9184072096b713b"
[[ "$(shasum -a 256 "$VCREDIST" | cut -d' ' -f1)" == "$VCSHA" ]] || { echo "vc_redist.x64.exe checksum mismatch"; exit 1; }
mkdir -p "$STAGE/redist"
cp "$VCREDIST" "$STAGE/redist/"

mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/GoyAlma-Image-$VERSION-Windows-Setup.exe"
LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8 makensis -V2 -DVERSION="$VERSION" -DSTAGE="$STAGE" -DOUTFILE="$OUT" -DLANGDIR="$STAGE/lang" \
  "$ROOT/windows/installer.nsi"
echo "$OUT"
