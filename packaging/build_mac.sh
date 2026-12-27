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
#
# Signing: by default the app gets an ad-hoc signature (it runs on the Mac that built it; elsewhere macOS asks to
# allow it in Privacy & Security). To sign for distribution, set
#   HALLNOTES_SIGN_IDENTITY    "Developer ID Application: Your Name (TEAMID)" (or its SHA-1) from your keychain
# and, to notarize too (needs --dmg), an App Store Connect API key:
#   HALLNOTES_NOTARY_KEY       path to AuthKey_XXXXXXXXXX.p8
#   HALLNOTES_NOTARY_KEY_ID    its Key ID
#   HALLNOTES_NOTARY_ISSUER    the Issuer ID
# The release workflow sets these from the repository's secrets.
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
IDENTITY="${HALLNOTES_SIGN_IDENTITY:-}"
NOTARIZE=0
if [ -n "${HALLNOTES_NOTARY_KEY:-}" ]; then
  [ -n "$IDENTITY" ] || { echo "notarizing needs HALLNOTES_SIGN_IDENTITY (a Developer ID)"; exit 1; }
  [ "$DMG" = 1 ] || { echo "notarizing needs --dmg"; exit 1; }
  NOTARIZE=1
fi

# Each Developer ID signature carries a timestamp from Apple's timestamp server, which now and then doesn't answer
# or gives one codesign rejects ("A timestamp was expected but was not found", "The timestamp was not trusted";
# twice in the 0.7.5 builds). Signing again replaces the signature, so a failed step is simply tried again, up to
# three times, half a minute apart.
retry() {
  local try
  for try in 1 2 3; do
    "$@" && return 0
    [ "$try" = 3 ] && return 1
    echo "signing failed (try $try of 3), trying again in 30 s"
    sleep 30
  done
}

machos() {   # every compiled program and library inside the app (not the links to them)
  find "$APP/Contents" -type f -print0 | xargs -0 file --no-pad | grep -E ': +Mach-O' | sed -E 's/: +Mach-O.*$//'
}
if [ -z "$IDENTITY" ]; then
  codesign --force --deep --sign - "$APP"   # ad-hoc: runs on this Mac
  SIGNED="ad hoc"
else
  # Developer ID, inside out: every library and program in the app, the Python framework, then the app itself,
  # with the hardened runtime and a secure timestamp (both required for notarization). Entitlements go only on
  # the app's main program.
  SIGN=(codesign --force --timestamp --options runtime --sign "$IDENTITY")
  sign_libraries() {
    machos | grep -v -x "$APP/Contents/MacOS/Hallnotes" | tr '\n' '\0' \
      | xargs -0 -n 20 -P 4 "${SIGN[@]}" 2>"$OUT/sign.log"
  }
  sign_frameworks() {
    find "$APP/Contents/Frameworks" -type d -name '*.framework' -prune -print0 | xargs -0 -n 1 "${SIGN[@]}"
  }
  retry sign_libraries || { cat "$OUT/sign.log"; exit 1; }
  retry sign_frameworks
  retry "${SIGN[@]}" --entitlements packaging/entitlements.plist "$APP"
  TEAM="$(codesign -dv "$APP" 2>&1 | sed -n 's/^TeamIdentifier=//p')"
  # PyInstaller signs the libraries ad hoc, so check each one now carries this team's signature
  wrong="$(machos | while read -r f; do
             codesign -dv "$f" 2>&1 | grep -x "TeamIdentifier=$TEAM" >/dev/null || echo "$f"; done)"
  [ -z "$wrong" ] || { echo "not signed with the Developer ID:"; echo "$wrong"; exit 1; }
  SIGNED="with the Developer ID of team $TEAM"
fi
codesign --verify --deep --strict "$APP"
echo "Built $APP ($(du -sh "$APP" | cut -f1), $ARCH, signed $SIGNED)."

notarize() {   # submit a zip or DMG to Apple's notary service and wait; on rejection, print Apple's log
  local result id status
  result="$(xcrun notarytool submit "$1" --key "$HALLNOTES_NOTARY_KEY" --key-id "$HALLNOTES_NOTARY_KEY_ID" \
              --issuer "$HALLNOTES_NOTARY_ISSUER" --wait --timeout 1h --output-format json)" || true
  id="$(python -c 'import json,sys; print(json.loads(sys.argv[1]).get("id",""))' "$result" 2>/dev/null || true)"
  status="$(python -c 'import json,sys; print(json.loads(sys.argv[1]).get("status",""))' "$result" 2>/dev/null || true)"
  echo "notarization of $(basename "$1"): ${status:-no answer} ${id:+(submission $id)}"
  if [ "$status" != Accepted ]; then
    echo "$result"
    [ -n "$id" ] && xcrun notarytool log "$id" --key "$HALLNOTES_NOTARY_KEY" --key-id "$HALLNOTES_NOTARY_KEY_ID" \
                      --issuer "$HALLNOTES_NOTARY_ISSUER"
    exit 1
  fi
}

if [ "$NOTARIZE" = 1 ]; then
  # the app first, so its ticket can be stapled to it: then it opens without asking even when offline or once
  # copied out of the DMG
  ZIP="$OUT/Hallnotes-notarize.zip"
  ditto -c -k --keepParent "$APP" "$ZIP"
  notarize "$ZIP"
  rm -f "$ZIP"
  xcrun stapler staple -q "$APP"
  spctl --assess --type execute -vv "$APP"
fi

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
  if [ -n "$IDENTITY" ]; then retry codesign --force --timestamp --sign "$IDENTITY" "$DMGFILE"; fi
  if [ "$NOTARIZE" = 1 ]; then
    notarize "$DMGFILE"
    xcrun stapler staple -q "$DMGFILE"
    spctl --assess --type open --context context:primary-signature -vv "$DMGFILE"
  fi
  echo "Built $DMGFILE ($(du -h "$DMGFILE" | cut -f1)$([ "$NOTARIZE" = 1 ] && echo ', notarized'))."
else
  echo "Drag it into Applications:  open \"$OUT/dist\""
fi
