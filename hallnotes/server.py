# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Local web server: `hallnotes serve --root ~/recordings` then open http://127.0.0.1:8765

Files are read from disk where they are (no uploads), so large concert files work. The server only
binds to 127.0.0.1 and only reads/writes inside --root.
"""
import io
import json
import os
import tempfile
import threading
import uuid
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import pipeline, measure, __version__
from .analysis import analyze
from .recommend import recommend, load_prefs
from .dsp.repair import PRESETS as REPAIR_PRESETS

AUDIO_EXT = {".wav", ".flac", ".aif", ".aiff", ".mp3", ".ogg"}
STATIC = Path(__file__).parent / "web" / "static"

app = FastAPI(title="Hallnotes", version=__version__)
STATE = {"root": Path(os.environ.get("HALLNOTES_ROOT", Path.cwd())).resolve(),
         "prefs": os.environ.get("HALLNOTES_PREFS"),
         "media": Path(tempfile.mkdtemp(prefix="hallnotes_media_"))}
_ANALYSIS = {}
_RENDER_SLOTS = threading.Semaphore(2)  # full renders are memory-hungry; at most 2 at once


def _np(o):
    if isinstance(o, dict):
        return {k: _np(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_np(v) for v in o]
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def _safe(rel):
    p = (STATE["root"] / rel).resolve()
    if STATE["root"] not in p.parents and p != STATE["root"]:
        raise HTTPException(400, "path outside root")
    if not p.exists():
        raise HTTPException(404, f"not found: {rel}")
    return p


def _config_path(src):
    return src.with_name(src.stem + ".hallnotes.json")


def _full_cfg(rel, cfg):
    c = dict(cfg or {})
    c["src"] = str(_safe(rel))
    for k in ("out_dir",):
        if c.get(k):
            out = (STATE["root"] / c[k]).resolve()
            if STATE["root"] not in out.parents and out != STATE["root"]:
                raise HTTPException(400, "out_dir outside root")
            c[k] = str(out)
    return c


def _media(y, sr, name):
    fn = f"{name}_{uuid.uuid4().hex[:8]}.wav"
    sf.write(STATE["media"] / fn, y, sr, subtype="PCM_24")
    return f"/media/{fn}"


class PathReq(BaseModel):
    path: str


class CfgReq(BaseModel):
    path: str
    config: dict = {}


class PreviewReq(BaseModel):
    path: str
    config: dict = {}
    excerpt: list  # [a, b] RAW seconds
    label: str = ""


class VerifyReq(BaseModel):
    path: str
    config: dict = {}
    event: list  # [a, b] RAW seconds


@app.get("/api/info")
def info():
    return {"version": __version__, "root": str(STATE["root"]),
            "repair_presets": {k: v["label"] for k, v in REPAIR_PRESETS.items()},
            "defaults": {k: v for k, v in pipeline.DEFAULTS.items() if k != "src"}}


@app.get("/api/files")
def files():
    out = []
    for p in sorted(STATE["root"].rglob("*")):
        if p.suffix.lower() in AUDIO_EXT and not any(part.startswith(".") for part in p.parts):
            rel = str(p.relative_to(STATE["root"]))
            if "samples" in p.parts or rel.endswith(("_320k.mp3", "_CD_16bit_44k.wav")) or "_master_24bit_" in rel:
                continue  # hide our own outputs
            out.append(rel)
        if len(out) >= 2000:
            break
    return {"root": str(STATE["root"]), "files": out}


@app.post("/api/analyze")
def api_analyze(req: PathReq):
    src = _safe(req.path)
    key = (str(src), src.stat().st_mtime)
    if key not in _ANALYSIS:
        _ANALYSIS[key] = analyze(str(src))
    a = dict(_ANALYSIS[key])
    recs, suggested = recommend(a, load_prefs(STATE["prefs"]))
    cp = _config_path(src)
    saved = json.loads(cp.read_text()) if cp.exists() else None
    return _np({"analysis": a, "recommendations": recs, "suggested": suggested, "saved": saved})


@app.post("/api/preview")
def api_preview(req: PreviewReq):
    cfg = _full_cfg(req.path, req.config)
    with _RENDER_SLOTS:
        y, sr, rep = pipeline.render(cfg)
    a, b = req.excerpt
    off = rep["offset"]
    i0, i1 = max(0, int((a - off) * sr)), max(0, int((b - off) * sr))
    exc = y[i0:i1]
    if len(exc) < sr * 0.2:
        raise HTTPException(400, "excerpt is outside the rendered (trimmed) piece")
    url = _media(exc, sr, "preview")
    # the original, same span, level-matched to the processed excerpt
    x, _ = pipeline.load(cfg["src"])
    orig = x[int(a * sr):int(b * sr)].copy()
    try:
        Ip, _, _ = measure.lufs(exc, sr)
        Io, _, _ = measure.lufs(orig, sr)
        g = 10 ** ((Ip - Io) / 20) if Io > -70 else 1.0
    except Exception:
        g = 1.0
    orig_url = _media(np.clip(orig * g, -1, 1), sr, "original")
    return _np({"url": url, "original_url": orig_url, "report": rep, "label": req.label})


@app.get("/api/clip")
def api_clip(path: str, a: float, b: float, gain_db: float = 0.0):
    """A raw excerpt, e.g. a 3 s noise candidate with the event in the middle, at a stated gain."""
    src = _safe(path)
    sr = sf.info(str(src)).samplerate
    y, _ = sf.read(str(src), start=max(0, int(a * sr)), stop=int(b * sr), dtype="float64", always_2d=True)
    y = np.clip(y * 10 ** (gain_db / 20), -1, 1)
    buf = io.BytesIO()
    sf.write(buf, y, sr, format="WAV", subtype="PCM_24")
    return Response(buf.getvalue(), media_type="audio/wav")


@app.post("/api/verify")
def api_verify(req: VerifyReq):
    """Band envelopes before/after the repairs around one event: the event's max per band should fall within
    its surroundings' range, and bands the noise is not in should be unchanged."""
    cfg = pipeline.normalize(_full_cfg(req.path, req.config))
    x, sr = pipeline.load(cfg["src"])
    r, _ = pipeline.stage_repair(cfg)
    a, b = req.event
    pad = 0.4
    o = measure.band_envelopes(x, sr, a - pad, b + pad)
    f = measure.band_envelopes(r, sr, a - pad, b + pad)
    i0, i1 = int(pad / 0.02), int((pad + b - a) / 0.02) + 1
    rows = []
    for band in o:
        sur = o[band][:max(1, i0 - 2)] + o[band][i1 + 2:]
        lo, hi = min(sur), max(sur)
        om, fm = max(o[band][i0:i1]), max(f[band][i0:i1])
        if om <= hi + 3.0:   # the noise did not reach this band: it should be unchanged
            state = "unchanged" if abs(fm - om) <= 1.5 else "changed"
        else:                # the noise was in this band: it should be back within its surroundings
            state = "fixed" if fm <= hi + 1.5 else "still high"
        rows.append(dict(band=band, orig_max=om, fixed_max=fm, sur_min=lo, sur_max=hi, state=state,
                         ok=state in ("unchanged", "fixed")))
    return {"rows": rows, "all_ok": all(r["ok"] for r in rows)}


@app.post("/api/export")
def api_export(req: CfgReq):
    cfg = _full_cfg(req.path, req.config)
    with _RENDER_SLOTS:
        rep = pipeline.master_and_export(cfg)
        if req.config.get("web_version"):
            rep["files"].append(pipeline.web_version(cfg))
    _config_path(Path(cfg["src"])).write_text(json.dumps(req.config, indent=2))
    rep["files"] = [str(Path(p).relative_to(STATE["root"])) if str(p).startswith(str(STATE["root"])) else p
                    for p in rep["files"]]
    return _np(rep)


@app.post("/api/config")
def api_save_config(req: CfgReq):
    src = _safe(req.path)
    _config_path(src).write_text(json.dumps(req.config, indent=2))
    return {"saved": str(_config_path(src).relative_to(STATE["root"]))}


@app.get("/api/spectrogram")
def api_spectrogram(path: str, a: float, b: float, stage: str = "raw", config: str = "{}", fmax: float = 12000):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        raise HTTPException(501, "pip install matplotlib for spectrograms")
    src = _safe(path)
    if stage == "repaired":
        cfg = pipeline.normalize(_full_cfg(path, json.loads(config)))
        y, _ = pipeline.stage_repair(cfg)
        sr = sf.info(str(src)).samplerate
        seg = y[int(a * sr):int(b * sr)].mean(1)
    else:
        sr = sf.info(str(src)).samplerate
        seg, _ = sf.read(str(src), start=int(a * sr), stop=int(b * sr), always_2d=True)
        seg = seg.mean(1)
    fig, ax = plt.subplots(figsize=(8, 3), dpi=100)
    ax.specgram(seg, NFFT=2048, Fs=sr, noverlap=1792, cmap="magma", vmin=-140, xextent=(a, b))
    ax.set_ylim(0, fmax)
    ax.set_xlabel("s")
    ax.set_ylabel("Hz")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return Response(buf.getvalue(), media_type="image/png")


@app.get("/media/{name}")
def media(name: str):
    p = (STATE["media"] / name).resolve()
    if p.parent != STATE["media"] or not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="audio/wav")


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")


def run(root=None, port=8765, prefs=None, open_browser=True):
    import uvicorn
    if root:
        STATE["root"] = Path(root).expanduser().resolve()
    if prefs:
        STATE["prefs"] = str(Path(prefs).expanduser())
    url = f"http://127.0.0.1:{port}"
    print(f"Hallnotes {__version__}: {url}  (root: {STATE['root']})")
    if open_browser:
        threading.Timer(1.0, lambda: __import__("webbrowser").open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
