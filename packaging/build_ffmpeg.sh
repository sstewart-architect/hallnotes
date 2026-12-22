#!/bin/bash
# Build a small, self-contained ffmpeg with only what Hallnotes uses, from pinned and checksummed sources:
#   loudness   ebur128 (with true peak) on 32-bit float WAV, output to the null muxer
#   CD WAV     24-bit WAV in, aresample to 44.1 kHz with triangular dither, 16-bit WAV out
#   MP3        24-bit WAV in, aresample, libmp3lame, ID3 tags
#
#   packaging/build_ffmpeg.sh [out_dir]      -> out_dir/ffmpeg (default: ~/Library/Caches/hallnotes-build/ffmpeg)
#
# It links only to the system's own libraries, so it can go inside the app (macOS) or the demo image (Linux, see
# packaging/demo/Dockerfile). About 3 MB instead of ~80 MB for a full static build. The licence is LGPL 2.1 or later (no GPL-only parts enabled); LAME is LGPL. The source tarballs
# are kept next to the binary (sources/), so a release can ship them with the app.
set -euo pipefail

FFMPEG_VERSION=9.1
FFMPEG_SHA256=1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433
LAME_VERSION=3.100
LAME_SHA256=ddfe36cab873794038ae2c1210557ad34857a4b6bdc515785d1da9e175b1da1e

OUT="${1:-$HOME/Library/Caches/hallnotes-build/ffmpeg}"
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd -P)"
WORK="$OUT/work"
SRC="$OUT/sources"
PREFIX="$WORK/prefix"
mkdir -p "$WORK" "$SRC" "$PREFIX"
export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-11.0}"
JOBS="$(sysctl -n hw.ncpu 2>/dev/null || nproc)"
if [ "$(uname -m)" = x86_64 ] && ! command -v nasm >/dev/null; then
  # without it ffmpeg leaves out its x86 assembly; the reference loudness numbers were measured with it
  echo "Intel processors need nasm to build ffmpeg: brew install nasm (Mac), apt-get install nasm (Linux)"; exit 1
fi
sha256() { if command -v shasum >/dev/null; then shasum -a 256 -c -; else sha256sum -c -; fi; }
LOG="$OUT/build.log"
: > "$LOG"
quiet() {   # run a step with its output in build.log; on failure show the end of it
  "$@" >>"$LOG" 2>&1 || { echo "failed: $*"; tail -30 "$LOG"; exit 1; }
}

fetch() {   # url file sha256
  if [ ! -f "$SRC/$2" ]; then
    curl -fsSL --retry 3 -o "$SRC/$2.part" "$1"
    mv "$SRC/$2.part" "$SRC/$2"
  fi
  echo "$3  $SRC/$2" | sha256 >/dev/null || { echo "checksum mismatch: $2"; rm -f "$SRC/$2"; exit 1; }
}
fetch "https://ffmpeg.org/releases/ffmpeg-$FFMPEG_VERSION.tar.xz" "ffmpeg-$FFMPEG_VERSION.tar.xz" "$FFMPEG_SHA256"
fetch "https://downloads.sourceforge.net/project/lame/lame/$LAME_VERSION/lame-$LAME_VERSION.tar.gz" \
      "lame-$LAME_VERSION.tar.gz" "$LAME_SHA256"

# LAME, static
rm -rf "$WORK/lame-$LAME_VERSION"
tar -xzf "$SRC/lame-$LAME_VERSION.tar.gz" -C "$WORK"
# lame 3.100 exports a symbol that no longer exists; newer linkers refuse the export list
sed -i.bak '/lame_init_old/d' "$WORK/lame-$LAME_VERSION/include/libmp3lame.sym"
cd "$WORK/lame-$LAME_VERSION"
quiet ./configure --prefix="$PREFIX" --disable-shared --enable-static --disable-frontend --disable-decoder \
  --disable-dependency-tracking
quiet make -j"$JOBS"
quiet make install

# ffmpeg, only the parts Hallnotes uses
rm -rf "$WORK/ffmpeg-$FFMPEG_VERSION"
tar -xJf "$SRC/ffmpeg-$FFMPEG_VERSION.tar.xz" -C "$WORK"
cd "$WORK/ffmpeg-$FFMPEG_VERSION"
quiet ./configure \
  --prefix="$PREFIX" --enable-static --disable-shared \
  --disable-everything --disable-autodetect --disable-network --disable-doc --disable-debug \
  --disable-ffplay --disable-ffprobe --disable-avdevice --disable-swscale \
  --enable-swresample --enable-avfilter --enable-libmp3lame \
  --enable-protocol=file,pipe \
  --enable-demuxer=wav \
  --enable-muxer=wav,mp3,null \
  --enable-decoder=pcm_s16le,pcm_s24le,pcm_s32le,pcm_f32le,pcm_f64le \
  --enable-encoder=pcm_s16le,pcm_s24le,pcm_f32le,libmp3lame \
  --enable-filter=abuffer,abuffersink,aformat,anull,aresample,ebur128 \
  --extra-cflags="-I$PREFIX/include" --extra-ldflags="-L$PREFIX/lib"
quiet make -j"$JOBS"
cp ffmpeg "$OUT/ffmpeg"
strip "$OUT/ffmpeg"
{
  echo "ffmpeg $FFMPEG_VERSION: https://ffmpeg.org/releases/ffmpeg-$FFMPEG_VERSION.tar.xz (sha256 $FFMPEG_SHA256)"
  echo "LAME $LAME_VERSION: https://downloads.sourceforge.net/project/lame/lame/$LAME_VERSION/lame-$LAME_VERSION.tar.gz (sha256 $LAME_SHA256)"
  echo "Built by packaging/build_ffmpeg.sh in the Hallnotes repository (https://github.com/sstewart-architect/hallnotes)."
} > "$OUT/SOURCES.txt"
cd "$OUT"
rm -rf "$WORK"
echo "Built $OUT/ffmpeg ($(du -h "$OUT/ffmpeg" | cut -f1), $(lipo -archs "$OUT/ffmpeg" 2>/dev/null || uname -m))"
