#!/usr/bin/env python3
# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Score the noise detector against noises you know about.

    python tools/noise_eval.py private/configs/*.hallnotes.json [--truth private/noise_truth.json] [--top 15]

Known noises come from each settings file's repairs (every repaired event was a real noise), and from an
optional truth file for recordings without one:

    {"recordings/my_compositions/Piece/piece-RAW.wav": {"noises": [[11.55, 11.95]], "music": [[211.0, 211.1]]}}

"music" lists events that look like noises but were confirmed as music. For each recording it prints how
many known noises are among the top candidates, the rank of each, and how many confirmed-music events made
the list. Run it after changing analysis.noise_candidates, NOISE_SCORE or NOISE_EDGE.

It also prints how well the found noises are covered by the repair the app makes from a candidate (its span and
0.05 s each side): "covered" is the share of each known noise inside that repair, and "beyond" the time the repair
reaches past the noise, both summed over the found noises. A repair that misses part of a noise (a breath's start)
leaves it audible; one that reaches far past it changes music that needed nothing.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hallnotes import analysis  # noqa: E402


PAD = 0.05   # the app's repair from a candidate reaches this far past its span on each side (app.js)


def overlaps(c, e, slack=0.15):
    return c["t0"] <= e[1] + slack and c["t1"] >= e[0] - slack


def coverage(c, e):
    """Seconds of the known noise e inside the repair made from candidate c, and seconds of that repair outside e."""
    a, b = c["t0"] - PAD, c["t1"] + PAD
    inside = max(0.0, min(b, e[1]) - max(a, e[0]))
    return inside, (b - a) - inside


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("configs", nargs="*")
    ap.add_argument("--truth", help="JSON file of known noises for recordings without settings files")
    ap.add_argument("--top", type=int, default=15, help="candidates per recording (as the app shows)")
    args = ap.parse_args(argv)
    cases = {}
    for p in args.configs:
        c = json.loads(Path(p).read_text())
        ev = [e for r in c.get("repairs", []) for e in r.get("events", [])]
        cases.setdefault(str(Path(c["src"]).expanduser()), {"noises": [], "music": []})["noises"] += ev
    if args.truth:
        for src, t in json.loads(Path(args.truth).read_text()).items():
            s = str(Path(src).expanduser() if src.startswith(("/", "~")) else Path.home() / src)
            d = cases.setdefault(s, {"noises": [], "music": []})
            d["noises"] += t.get("noises", []); d["music"] += t.get("music", [])
    tot = found = cands = music = 0
    n_len = n_in = n_out = 0.0
    for src, t in cases.items():
        a = analysis.analyze(src, max_candidates=10_000)
        ranked = sorted(a["noise_candidates"], key=lambda c: c["rank"])
        top = ranked[:args.top]
        ranks = [next((c["rank"] for c in ranked if overlaps(c, e)), None) for e in t["noises"]]
        f = sum(r is not None and r <= args.top for r in ranks)
        m = sum(any(overlaps(c, e) for c in top) for e in t["music"])
        tot += len(t["noises"]); found += f; cands += len(top); music += m
        for e, r in zip(t["noises"], ranks):
            if r is not None and r <= args.top:
                c = next(c for c in ranked if c["rank"] == r)
                i, o = coverage(c, e)
                n_len += e[1] - e[0]; n_in += i; n_out += o
        print(f"{Path(src).name}: {f}/{len(t['noises'])} known noises in the top {args.top}, "
              f"{m} confirmed-music events listed; ranks {ranks}")
    print(f"TOTAL {found}/{tot} known noises in {cands} candidates, {music} confirmed-music events listed")
    if n_len:
        print(f"Repairs from the found candidates: {100 * n_in / n_len:.0f}% of those noises covered, "
              f"{n_out:.2f} s beyond them")


if __name__ == "__main__":
    main()
