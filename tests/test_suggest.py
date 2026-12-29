# SPDX-License-Identifier: GPL-3.0-or-later
"""The preset suggested for each listed noise (suggest.py): the detector's guess decides it where the right preset is
clear, a cough or rustle is tried with Cough fill and Click, and where no preset is reliable none is suggested, with
the reason."""
import numpy as np

from hallnotes import analysis, suggest, synthetic
from tests.test_sniff import _scene


def _cand(guess, t0=1.0, t1=1.1, rank=1):
    return dict(t0=t0, t1=t1, guess=guess, rank=rank)


def test_the_guess_decides_where_the_preset_is_clear():
    x = np.zeros((48000 * 3, 2))
    pick = lambda g: suggest.suggest(x, 48000, _cand(g))
    assert pick("thump / knock")["preset"] == "low_thud"
    assert pick("sniff or breath")["preset"] == "sniff"
    assert pick("click or sharp attack")["preset"] == "click"
    for g in ("burst or click", "likely a strong accent (coincides with a loud peak)",
              "click or sharp attack; the level stays up after it, so it may be a note entering"):
        s = pick(g)
        assert s["preset"] is None and s["why"]


def test_a_cough_is_tried_with_both_presets():
    x, sr = _scene()
    lv, F = analysis._features(x, sr)
    hits = analysis.noise_candidates(x, sr, F, lv, 0.0, len(x) / sr, np.zeros(len(lv), bool), None)
    c = next(h for h in hits if h["t0"] - 0.3 <= 5.1 <= h["t1"] + 0.3)
    assert c["guess"].startswith("cough")
    s = suggest.suggest(x, sr, c)
    assert "Cough fill leaves" in s["why"] and "Click leaves" in s["why"]
    assert s["preset"] in ("cough_fill", "click", None)
    far = suggest.suggest(x, sr, c, measure=False)
    assert far["preset"] is None and "not measured" in far["why"]


def test_measure_repair_of_no_repair_leaves_the_whole_noise():
    x, sr = _scene()
    a, b = 5.0, 5.35
    off = 4.0
    seg = x[int(off * sr):int(6.5 * sr)]
    left, cut, rise = suggest.measure_repair(seg, seg, sr, off, (a, b), [(a - 0.45, a - 0.05), (b + 0.05, b + 0.45)])
    assert rise > suggest.NOISE_RISE and abs(left - rise) < 0.01 and cut == 0.0


def test_every_listed_noise_has_a_suggestion(tmp_path):
    p = tmp_path / "s.wav"
    synthetic.make(p)
    a = analysis.analyze(str(p))
    for c in a["noise_candidates"] + a["more_candidates"]:
        assert set(c["suggest"]) == {"preset", "why"} and c["suggest"]["why"]
