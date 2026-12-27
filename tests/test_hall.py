# Hallnotes - mastering live acoustic recordings
# SPDX-License-Identifier: GPL-3.0-or-later
"""The synthetic halls (dsp/master.hall_ir), measuring a recording's own room (analysis.room_decay), and the hall the
recommendations suggest from it (recommend._hall)."""
import numpy as np
import pytest
from scipy.signal import butter, oaconvolve, sosfilt

from hallnotes import analysis, recommend
from hallnotes.dsp import master as M
from hallnotes.preferences import DEFAULT_PREFS

SR = 48000


def _t20(ir, fc):
    """The decay time in an octave band, from the fall from -5 to -25 dB of the backward-integrated energy."""
    y = sosfilt(butter(3, [fc / 2 ** 0.5, fc * 2 ** 0.5], "band", fs=SR, output="sos"), ir.mean(1))
    e = np.cumsum((y ** 2)[::-1])[::-1]
    e = 10 * np.log10(e / e[0] + 1e-30)
    return 3 * (np.argmax(e < -25) - np.argmax(e < -5)) / SR


def _coherence(ir, lo, hi):
    sos = butter(3, [lo, hi], "band", fs=SR, output="sos")
    a, b = sosfilt(sos, ir[:, 0]), sosfilt(sos, ir[:, 1])
    return (a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum())


@pytest.mark.parametrize("hall", list(M.HALLS))
def test_each_hall_decays_as_named_with_centred_bass(hall):
    p = M.HALLS[hall]
    ir = M.hall_ir(SR, hall)
    assert len(ir) / SR >= p["rt60"] * p["bass"]                     # the tail is never cut off
    assert abs(_t20(ir, 1000) / p["rt60"] - 1) < 0.15                  # middle pitches die away at the named rate
    assert _t20(ir, 8000) < 0.8 * _t20(ir, 1000)                       # the highs die away first (real rooms: 0.53-0.73)
    assert _coherence(ir, 60, 150) > 0.9                               # the bass alike in both channels
    assert _coherence(ir, 1000, 4000) < 0.6                            # the highs not
    assert np.isclose((ir ** 2).sum(0).mean(), 1.0)


def test_rt60_overrides_the_halls_decay_and_names_are_checked():
    assert _t20(M.hall_ir(SR, "concert", rt60=1.0), 1000) < 0.6 * _t20(M.hall_ir(SR, "concert"), 1000)
    assert np.array_equal(M.hall_ir(SR, "small"), M.hall_ir(SR, "small"))   # the same hall every time
    with pytest.raises(ValueError, match="unknown hall"):
        M.hall_ir(SR, "cathedral")


def _in_hall(rt60, seconds=60, seed=3):
    """Dry notes that stop within 10 ms, with rests, played in a Small hall of decay rt60, with a little room noise."""
    rng = np.random.default_rng(seed)
    n = seconds * SR
    dry = np.zeros(n)
    t = 0.5
    while t < seconds - 3:
        d, f0 = rng.uniform(0.3, 1.5), rng.uniform(150, 700)
        k = np.arange(int(d * SR))
        note = sum(np.sin(2 * np.pi * f0 * h * k / SR) / h for h in range(1, 12))
        note *= np.minimum(1, k / (0.03 * SR)) * np.minimum(1, (len(k) - k) / (0.01 * SR))
        dry[int(t * SR):int(t * SR) + len(k)] += note * rng.uniform(0.05, 0.2)
        t += d + rng.choice([0.0, 0.0, 0.4, 1.2])
    ir = M.hall_ir(SR, "small", rt60=rt60)
    wet = np.stack([oaconvolve(dry, ir[:, c])[:n] for c in range(2)], 1)
    x = 0.6 * dry[:, None] + wet * np.sqrt((dry ** 2).mean() / (wet ** 2).mean()) * 0.7
    return x + rng.standard_normal((n, 2)) * 3e-4


def test_room_decay_finds_a_known_halls_decay():
    for rt60 in (1.0, 1.4):
        d = analysis.room_decay(_in_hall(rt60), SR, 0, 60)
        assert d["falls"] >= 100
        assert abs(d["rt60_s"] / rt60 - 1) < 0.15, d


def test_room_decay_with_nothing_to_measure():
    x = np.random.default_rng(0).standard_normal((10 * SR, 2)) * 0.01   # steady noise: no note ever dies away
    assert analysis.room_decay(x, SR, 0, 10) == {"rt60_s": None, "falls": 0,
                                                  "bands": {500: [0, None], 1000: [0, None], 2000: [0, None]}}


def _suggest(decay):
    (r,) = recommend._hall({"room_decay": decay}, dict(DEFAULT_PREFS))
    return r


def test_the_hall_suggestion_always_comes_and_says_how_sure_it_is():
    sure = _suggest({"rt60_s": 1.3, "falls": 400, "bands": {500: [100, 1.25], 1000: [150, 1.3], 2000: [150, 1.35]}})
    assert sure["value"] == "small" and "Fairly sure" in sure["reason"] and "1.3 s" in sure["reason"]
    assert "Long halls" not in sure["reason"]
    split = _suggest({"rt60_s": 1.77, "falls": 204, "bands": {500: [36, 2.31], 1000: [64, 1.62], 2000: [104, 2.09]}})
    assert split["value"] == "concert" and "Less sure" in split["reason"] and "disagree" in split["reason"]
    few = _suggest({"rt60_s": 2.6, "falls": 50, "bands": {500: [10, 2.5], 1000: [20, 2.6], 2000: [20, 2.6]}})
    assert few["value"] == "large" and "Less sure" in few["reason"] and "fewer than usual" in few["reason"]
    assert "Long halls" in few["reason"]
    none = _suggest({"rt60_s": 3.9, "falls": 25, "bands": {}})
    assert none["value"] == "concert" and "couldn't be measured" in none["reason"] and "only 25" in none["reason"]
    assert _suggest({})["value"] == "concert"
