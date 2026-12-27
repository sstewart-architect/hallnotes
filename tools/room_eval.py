#!/usr/bin/env python3
# Hallnotes - mastering live acoustic recordings
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check analysis.room_decay, and the halls of dsp/master, against rooms that were measured.

    python tools/room_eval.py [--cache DIR]

In plain words: the recording's own hall can't be measured directly, so this makes recordings whose hall is known.
Orchestra parts recorded in an anechoic chamber (a room with no echo at all) are played through impulse responses
measured in real rooms (what each room does to a single clap), at the room's own seat and again with the direct sound
10 dB stronger, as close microphones give. For each one it prints the room's true decay and what room_decay reads, and
then how the decay changes with pitch in the real rooms next to the four synthetic halls.

Technically: the true decay is the T30 (the fall from -5 to -35 dB of the backward-integrated energy, x 2) averaged over
the 500 Hz, 1 kHz and 2 kHz octave bands, from the impulse response itself. The music is the sum of the parts, mono,
convolved with the room's two channels; the "close" version adds the dry sum at 10 dB over the convolved sound's RMS.
Room noise at -70 dBFS is added. Each reading is shown as decay/falls; the summary counts readings from 30 or more falls.
Run it after changing analysis.room_decay or ROOM_DECAY. The files are downloaded once (about 200 MB, most of it the
music), into the cache.

The data, none of it in the repository:
  Impulse responses, CC BY 4.0, from Zenodo (only the files used are read out of each archive):
    Open Database of Spatial Room Impulse Responses at Detmold University of Music (doi:10.5281/zenodo.4116247):
      the Brahmssaal (a chamber hall), the Sommertheater and the Konzerthaus, dummy-head (two-ear) microphone
    ChurchIR, the church of Saints Marcellino and Pietro, Cremona (doi:10.5281/zenodo.14901751): omnidirectional
    The Arvedi Auditorium, Cremona (doi:10.5281/zenodo.20098848): omnidirectional source, two seats
  Music: anechoic recordings of symphonic music by Paetynen, Pulkki and Lokki, Aalto University (Acta Acustica united
    with Acustica 94(6), 2008): "free for academic research"; Mozart's Don Giovanni aria (strings) and Beethoven's
    Symphony no. 7, first movement (orchestra).
"""
import argparse
import glob
import io
import os
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, oaconvolve, resample_poly, sosfilt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hallnotes import analysis, measure  # noqa: E402
from hallnotes.dsp import master  # noqa: E402

SR = 48000
ZENODO = "https://zenodo.org/api/records/{}/files/{}/content"
ROOMS = {   # name: (record, archive, file in it)
    "Detmold Sommertheater": (4116247, "DetmoldSRIR_v01.zip", "SetA_SingleSources/Data/SommerTheater/DummyHead/C1S1R1.wav"),
    "Detmold Brahmssaal": (4116247, "DetmoldSRIR_v01.zip", "SetA_SingleSources/Data/Brahmssaal/DummyHead/C1S1R2.wav"),
    "Detmold Konzerthaus R10": (4116247, "DetmoldSRIR_v01.zip", "SetC_DenseKH_LSOrchestra/Data/DummyHead/S1R10.wav"),
    "Detmold Konzerthaus R290": (4116247, "DetmoldSRIR_v01.zip", "SetC_DenseKH_LSOrchestra/Data/DummyHead/S1R290.wav"),
    "Arvedi Auditorium A108": (20098848, "arvedi_auditorium_dataset.zip", "arvedi_auditorium_dataset/rirs/rir-S0-A108.wav"),
    "Arvedi Auditorium A309": (20098848, "arvedi_auditorium_dataset.zip", "arvedi_auditorium_dataset/rirs/rir-S0-A309.wav"),
    "Cremona church SC_MR_10": (14901751, "ChurchIR.zip", "OMNI/SC_MR_OMNI_10.wav"),
    "Cremona church SL_MC_5": (14901751, "ChurchIR.zip", "OMNI/SL_MC_OMNI_5.wav"),
}
AALTO = "https://mediatech.aalto.fi/images/research/virtualacoustics/recordings/{}_mp3.zip"
MUSIC = {"Mozart, strings": ("mozart", ["vl1", "vl2", "vla", "vc", "kb"]),
         "Beethoven 7, orchestra": ("beethoven", ["vl1a", "vl2a", "vlaa", "vc", "kb", "fl1", "ob1", "cl1", "bsn1",
                                                  "corno1", "tr1", "timp"])}


class _Remote(io.RawIOBase):
    """A file on a web server, read with HTTP range requests, so one file can be taken out of a large zip."""
    def __init__(self, url):
        self.url, self.pos = url, 0
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60) as r:
            self.size = int(r.headers["Content-Length"])

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = {0: off, 1: self.pos + off, 2: self.size + off}[whence]
        return self.pos

    def readinto(self, b):
        if self.pos >= self.size or not len(b):
            return 0
        end = min(self.size, self.pos + len(b)) - 1
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={self.pos}-{end}"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        b[:len(data)] = data
        self.pos += len(data)
        return len(data)


def fetch(cache):
    """Download what isn't in the cache yet: one impulse response per room, and the two pieces' parts."""
    (cache / "rooms").mkdir(parents=True, exist_ok=True)
    for name, (rec, archive, member) in ROOMS.items():
        out = cache / "rooms" / (name + ".wav")
        if not out.exists():
            print("downloading", name)
            z = zipfile.ZipFile(io.BufferedReader(_Remote(ZENODO.format(rec, archive)), buffer_size=1 << 20))
            out.write_bytes(z.read(member))
    for piece, _ in MUSIC.values():
        d = cache / piece
        if not d.exists():
            print("downloading", piece)
            data = urllib.request.urlopen(AALTO.format(piece), timeout=600).read()
            zipfile.ZipFile(io.BytesIO(data)).extractall(d)


def load_ir(path):
    """An impulse response as (samples, 2) at SR, from its direct sound on."""
    x, sr = sf.read(path, always_2d=True, dtype="float64")
    if sr != SR:
        x = resample_poly(x, SR, sr, axis=0)
    x = x[:, :2] if x.shape[1] >= 2 else np.repeat(x, 2, 1)
    k = np.argmax(np.abs(x).max(1) > 0.5 * np.abs(x).max())
    return x[max(0, k - 48):]


def decay(ir, fc):
    """T30 in the octave band at fc, in seconds (T20 if the response doesn't fall 35 dB)."""
    y = sosfilt(butter(3, [fc / 2 ** 0.5, min(fc * 2 ** 0.5, 0.45 * SR)], "band", fs=SR, output="sos"), ir.mean(1))
    e = np.cumsum((y ** 2)[::-1])[::-1]
    e = 10 * np.log10(e / e[0] + 1e-30)
    i5, i35 = np.argmax(e < -5), np.argmax(e < -35)
    return 2 * (i35 - i5) / SR if i35 else 3 * (np.argmax(e < -25) - i5) / SR


def dry(cache, piece, parts):
    """The parts of a piece, summed in mono and normalized, decoded from the MP3s with Hallnotes' ffmpeg."""
    xs = []
    for f in sorted(glob.glob(str(cache / piece / f"{piece}_*_6.mp3"))):
        if any(f"_{p}_" in os.path.basename(f) for p in parts):
            r = subprocess.run([measure.ffmpeg(), "-v", "error", "-i", f, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                               capture_output=True, check=True)
            xs.append(np.frombuffer(r.stdout, np.float32).astype(np.float64))
    y = np.zeros(max(len(x) for x in xs))
    for x in xs:
        y[:len(x)] += x
    return y / np.abs(y).max()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cache", type=Path, default=Path.home() / ".cache" / "hallnotes" / "room_eval")
    args = ap.parse_args()
    fetch(args.cache)
    music = {k: dry(args.cache, *v) for k, v in MUSIC.items()}
    rng = np.random.default_rng(0)
    ratios = []
    print(f"\n{'room':26s} {'true':>5s}   " + "   ".join(f"{k + ': seat, close':>32s}" for k in music))
    irs = {}
    for name in ROOMS:
        ir = irs[name] = load_ir(args.cache / "rooms" / (name + ".wav"))
        true = np.mean([decay(ir, fc) for fc in (500, 1000, 2000)])
        cells = []
        for d in music.values():
            wet = np.stack([oaconvolve(d, ir[:, c])[:len(d)] for c in range(2)], 1)
            out = []
            for close in (False, True):
                x = wet + (d[:, None] * np.sqrt((wet ** 2).mean() / (d ** 2).mean()) * 10 ** 0.5 if close else 0)
                x = x / np.abs(x).max() * 0.5 + rng.standard_normal(x.shape) * 10 ** (-70 / 20)
                r = analysis.room_decay(x, SR, 0, len(d) / SR)
                out.append(f"{r['rt60_s'] or 0:4.2f} s/{r['falls']:<4d}")
                if r["falls"] >= 30:
                    ratios.append(r["rt60_s"] / true)
            cells.append("  ".join(out))
        print(f"{name:26s} {true:5.2f}   " + "   ".join(f"{c:>32s}" for c in cells))
    r = np.array(ratios)
    print(f"\nreading / true decay, {len(r)} readings from 30 or more falls: median {np.median(r):.2f}, "
          f"8 in 10 between {np.percentile(r, 10):.2f} and {np.percentile(r, 90):.2f}")
    print("\nHow the decay changes with pitch (x the 500 Hz-2 kHz decay):")
    print(f"{'':26s} {'mid s':>6s} {'bass':>5s} {'4 kHz':>6s} {'8 kHz':>6s}")
    rows = list(irs.items()) + [(f"synthetic {master.HALLS[h]['label']}", master.hall_ir(SR, h)) for h in master.HALLS]
    for name, ir in rows:
        rt = {fc: decay(ir, fc) for fc in (125, 250, 500, 1000, 2000, 4000, 8000)}
        mid = np.mean([rt[500], rt[1000], rt[2000]])
        print(f"{name:26s} {mid:6.2f} {(rt[125] + rt[250]) / 2 / mid:5.2f} {rt[4000] / mid:6.2f} {rt[8000] / mid:6.2f}")


if __name__ == "__main__":
    main()
