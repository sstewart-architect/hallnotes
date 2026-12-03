#!/bin/bash
# Build Hallnotes.app: Python, the libraries and ffmpeg inside, nothing to install first.
#
#   python3 -m venv ~/.venvs/hallnotes-build && source ~/.venvs/hallnotes-build/bin/activate
#   pip install . pyinstaller pywebview
#   packaging/build_mac.sh [path/to/ffmpeg]
#
# ffmpeg must be self-contained (linked only to macOS's own libraries), e.g. a static build from
# https://evermeet.cx/ffmpeg/ ; Homebrew's ffmpeg links to many Homebrew libraries and won't work inside the app.
# It must include libmp3lame (MP3 export). The app is built for this Mac's processor.
#
# The build goes to ~/Library/Caches/hallnotes-build (or $HALLNOTES_BUILD_DIR), outside iCloud: iCloud's
# Desktop & Documents sync adds file attributes that stop macOS signing the app, and would upload ~400 MB.
set -euo pipefail
cd "$(dirname "$0")/.."

FFMPEG="${1:-$(command -v ffmpeg || true)}"
[ -x "$FFMPEG" ] || { echo "ffmpeg not found: pass its path as the first argument"; exit 1; }
FFMPEG="$(cd "$(dirname "$FFMPEG")" && pwd -P)/$(basename "$FFMPEG")"
if otool -L "$FFMPEG" | tail -n +2 | grep -v -E '^\s+/(System/Library|usr/lib)/' | grep -q .; then
  echo "$FFMPEG links to libraries outside macOS:"
  otool -L "$FFMPEG" | tail -n +2 | grep -v -E '^\s+/(System/Library|usr/lib)/'
  echo "Use a self-contained (static) ffmpeg build instead."
  exit 1
fi
"$FFMPEG" -hide_banner -encoders 2>/dev/null | grep -q libmp3lame || { echo "$FFMPEG has no libmp3lame (needed for MP3)"; exit 1; }
python -c "import PyInstaller, webview" 2>/dev/null || { echo "run: pip install . pyinstaller pywebview"; exit 1; }

ARCH="$(uname -m)"
FARCH="$(lipo -archs "$FFMPEG")"
[[ " $FARCH " == *" $ARCH "* ]] || { echo "ffmpeg is built for $FARCH, this Mac is $ARCH"; exit 1; }

OUT="${HALLNOTES_BUILD_DIR:-$HOME/Library/Caches/hallnotes-build}"
mkdir -p "$OUT"
NOTICE="$OUT/FFMPEG-NOTICE.txt"
{
  echo "This app includes ffmpeg (https://ffmpeg.org), used for loudness measurement and the CD WAV / MP3 exports."
  echo "ffmpeg is free software licensed under the GNU GPL; its source code is available from https://ffmpeg.org."
  echo "The build included here:"
  echo
  "$FFMPEG" -hide_banner -version
} > "$NOTICE"

export HALLNOTES_FFMPEG_SRC="$FFMPEG" HALLNOTES_FFMPEG_NOTICE="$NOTICE" HALLNOTES_ARCH="$ARCH"
(cd packaging && pyinstaller --noconfirm --clean --distpath "$OUT/dist" --workpath "$OUT/work" hallnotes.spec)

APP="$OUT/dist/Hallnotes.app"
rm -rf "$OUT/dist/Hallnotes"          # the unbundled copy; the .app has everything
xattr -cr "$APP"                      # signing refuses files with Finder/iCloud attributes
codesign --force --deep --sign - "$APP"   # ad-hoc: runs on this Mac; sharing needs a Developer ID
codesign --verify --deep --strict "$APP"
echo
echo "Built $APP ($(du -sh "$APP" | cut -f1), $ARCH)."
echo "Drag it into Applications:  open \"$OUT/dist\""
