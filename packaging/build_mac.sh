#!/bin/bash
# Build Hallnotes.app, and optionally a DMG: Python, the libraries and ffmpeg inside, nothing to install first.
#
#   python3 -m venv ~/.venvs/hallnotes-build && source ~/.venvs/hallnotes-build/bin/activate
#   pip install ".[app]"
#   packaging/build_ffmpeg.sh                 # once: a small ffmpeg built from source (about 2 minutes)
#   packaging/build_mac.sh [--dmg] [path/to/ffmpeg]
#
# ffmpeg defaults to the one build_ffmpeg.sh made, else the ffmpeg on PATH. It must be self-contained (linked
# only to macOS's own libraries; Homebrew's ffmpeg isn't) and include libmp3lame. The app is built for this Mac's
# processor. --dmg also writes Hallnotes-<version>-<intel|apple-silicon>.dmg (drag the app to Applications).
#
# The build goes to ~/Library/Caches/hallnotes-build (or $HALLNOTES_BUILD_DIR), outside iCloud: iCloud's
# Desktop & Documents sync adds file attributes that stop macOS signing the app, and would upload ~400 MB.
set -euo pipefail
cd "$(dirname "$0")/.."

DMG=0
if [ "${1:-}" = "--dmg" ]; then DMG=1; shift; fi
OUT="${HALLNOTES_BUILD_DIR:-$HOME/Library/Caches/hallnotes-build}"
DEFAULT_FFMPEG="$OUT/ffmpeg/ffmpeg"
[ -x "$DEFAULT_FFMPEG" ] || DEFAULT_FFMPEG="$(command -v ffmpeg || true)"
FFMPEG="${1:-$DEFAULT_FFMPEG}"
[ -x "$FFMPEG" ] || { echo "ffmpeg not found: run packaging/build_ffmpeg.sh, or pass an ffmpeg's path"; exit 1; }
FFMPEG="$(cd "$(dirname "$FFMPEG")" && pwd -P)/$(basename "$FFMPEG")"
if otool -L "$FFMPEG" | tail -n +2 | grep -v -E '^\s+/(System/Library|usr/lib)/' | grep -q .; then
  echo "$FFMPEG links to libraries outside macOS:"
  otool -L "$FFMPEG" | tail -n +2 | grep -v -E '^\s+/(System/Library|usr/lib)/'
  echo "Use packaging/build_ffmpeg.sh or another self-contained (static) ffmpeg build instead."
  exit 1
fi
"$FFMPEG" -hide_banner -encoders 2>/dev/null | grep -q libmp3lame || { echo "$FFMPEG has no libmp3lame (needed for MP3)"; exit 1; }
python -c "import PyInstaller, webview" 2>/dev/null || { echo 'run: pip install ".[app]"'; exit 1; }

ARCH="$(uname -m)"
FARCH="$(lipo -archs "$FFMPEG")"
[[ " $FARCH " == *" $ARCH "* ]] || { echo "ffmpeg is built for $FARCH, this Mac is $ARCH"; exit 1; }
VERSION="$(python -c 'import hallnotes; print(hallnotes.__version__)')"
echo "Building Hallnotes $VERSION for $ARCH with $FFMPEG"

mkdir -p "$OUT"
NOTICE="$OUT/FFMPEG-NOTICE.txt"
{
  echo "This app includes ffmpeg (https://ffmpeg.org), used for loudness measurement and the CD WAV / MP3 exports."
  echo "ffmpeg is free software under the GNU LGPL or GPL, depending on how it was built (see the configuration"
  echo "below); LAME, its MP3 encoder, is under the LGPL. Their source code is available from https://ffmpeg.org"
  echo "and https://lame.sourceforge.io."
  if [ -f "$(dirname "$FFMPEG")/SOURCES.txt" ]; then
    echo
    echo "The exact sources of this build:"
    cat "$(dirname "$FFMPEG")/SOURCES.txt"
  fi
  echo
  "$FFMPEG" -hide_banner -version
} > "$NOTICE"

export HALLNOTES_FFMPEG_SRC="$FFMPEG" HALLNOTES_FFMPEG_NOTICE="$NOTICE" HALLNOTES_ARCH="$ARCH"
(cd packaging && pyinstaller --noconfirm --clean --log-level WARN --distpath "$OUT/dist" --workpath "$OUT/work" \
   hallnotes.spec)

APP="$OUT/dist/Hallnotes.app"
rm -rf "$OUT/dist/Hallnotes"          # the unbundled copy; the .app has everything
xattr -cr "$APP"                      # signing refuses files with Finder/iCloud attributes
codesign --force --deep --sign - "$APP"   # ad-hoc: runs on this Mac; sharing needs a Developer ID
codesign --verify --deep --strict "$APP"
echo "Built $APP ($(du -sh "$APP" | cut -f1), $ARCH)."

if [ "$DMG" = 1 ]; then
  LABEL="$([ "$ARCH" = arm64 ] && echo apple-silicon || echo intel)"
  DMGFILE="$OUT/dist/Hallnotes-$VERSION-$LABEL.dmg"
  STAGE="$OUT/dmg"
  rm -rf "$STAGE" "$DMGFILE"
  mkdir -p "$STAGE"
  ditto "$APP" "$STAGE/Hallnotes.app"
  ln -s /Applications "$STAGE/Applications"   # drag the app onto this
  for try in 1 2 3; do   # hdiutil sometimes reports "Resource busy" right after a build; it passes on a retry
    hdiutil create -quiet -volname "Hallnotes $VERSION" -srcfolder "$STAGE" -fs HFS+ -format UDZO -ov "$DMGFILE" \
      && break
    [ "$try" = 3 ] && exit 1
    sleep 5
  done
  rm -rf "$STAGE"
  echo "Built $DMGFILE ($(du -h "$DMGFILE" | cut -f1))."
else
  echo "Drag it into Applications:  open \"$OUT/dist\""
fi
