# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Local web server: `hallnotes serve --root ~/recordings` then open http://127.0.0.1:8765

Files are read from disk where they are (no uploads), so large concert files work. The server only
binds to 127.0.0.1 and only reads/writes inside --root. Everything it writes for a recording (project file,
variants, exports) goes in the `hallnotes` folder next to that recording; see project.py.

In plain words: the app is a web page, but it never leaves your computer. This file is the part behind the page. When you
click something, the page asks this program for it ("analyze this file", "play these three seconds"), and it answers.
The work on the sound is done elsewhere: analysis.py listens, recommend.py advises, pipeline.py masters.

Technically: a FastAPI app served by uvicorn. Requests and answers are JSON, except audio and pictures. Each function
under an @app line answers one address; app.js calls them with api(). A function that isn't `async` runs in a thread of
its own, so a long render doesn't stop the page from asking for other things.

How it fits together:
  answers and file paths    what every request uses; _safe() keeps all of them inside --root
  project helpers           originals to compare with, and links to play the previews
  what a request holds      the shape of the data the page sends (...Req)
  recordings, preferences, analysis    choosing a recording, your defaults and profiles, measuring and advising
  previews, listening, export, projects, files    the rest, in the order you meet them in the app

Every time is in seconds in the RAW recording. Errors are HTTPException(status, message), and the page shows the message,
so write it for the person using the app.
"""
import io
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path, PurePosixPath, PureWindowsPath

import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel

from . import pipeline, measure, project, demo, limits, __version__
from . import analysis, similar, spectrum
from .analysis import analyze
from .preferences import (load_prefs, save_prefs, user_prefs_path, DEFAULT_PREFS, SOUND_PRESETS, load_sets, save_set,
                          delete_set, load_ui, save_ui, load_repair_presets, save_repair_preset,
                          delete_repair_preset)
from .recommend import recommend, preset_settings
from .dsp import master
from .dsp.repair import PRESETS as REPAIR_PRESETS, AGGRESSIVE as REPAIR_AGGRESSIVE, apply_repair, decough

AUDIO_EXT = project.AUDIO_EXT
STATIC = Path(__file__).parent / "web" / "static"

app = FastAPI(title="Hallnotes", version=__version__)
# Only requests addressed to this machine by name. The server listens on 127.0.0.1 only, but a web page can
# point its own domain at 127.0.0.1 (DNS rebinding) and would then be treated as the same site; its requests
# carry its own host name, so they are refused here.
# The demo (hallnotes serve --demo) is reached by its website's name and holds nothing of anyone's, so it allows any.
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
MAX_BODY = 50 * 1024 ** 2        # the largest request the server reads, in bytes (a project with many excerpts is < 1 MB)
DEMO_MAX_BODY = 2 * 1024 ** 2    # the same in the demo, which anyone can reach


class Guard:
    """ASGI middleware in front of everything: refuses the API's requests that come from another website, and
    requests larger than MAX_BODY (DEMO_MAX_BODY in the demo).

    In plain words: Hallnotes runs on your computer, and any web page you visit could try to send it requests, for
    example to start heavy work or to guess which recordings you have. The browser says where each request comes from,
    so the server answers only its own page.

    Technically: browsers send Sec-Fetch-Site with every request; "cross-site" and "same-site" (another port of
    localhost counts as the same site) are refused with 403 for /api/, as is an Origin header that isn't this server's
    own. Requests without them (curl, older browsers) pass, since only a browser is a way in for another site. The
    demo's /api/demo/status is meant for its website and is open. Bodies: 413 when Content-Length is over the limit;
    a body sent without one (chunked) is read here first, up to the limit, and then handed on.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        path = scope.get("path", "")
        if path.startswith("/api/") and path != "/api/demo/status" and self._foreign(headers):
            return await self._answer(send, 403, "Hallnotes only answers its own page.")
        limit = DEMO_MAX_BODY if demo.STATE["on"] else MAX_BODY
        try:
            if int(headers.get("content-length") or 0) > limit:
                return await self._answer(send, 413, f"The request is larger than {limit // 1024 ** 2} MB.")
        except ValueError:
            return await self._answer(send, 400, "Bad Content-Length.")
        if "content-length" in headers or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)   # its length was checked above, or it has no body
        # A body sent without its length (chunked): read it here, up to the limit, then hand it on.
        chunks, got = [], 0
        while True:
            msg = await receive()
            if msg["type"] != "http.request":
                return
            got += len(msg.get("body", b""))
            if got > limit:
                return await self._answer(send, 413, f"The request is larger than {limit // 1024 ** 2} MB.")
            chunks.append(msg.get("body", b""))
            if not msg.get("more_body"):
                break
        body, sent = b"".join(chunks), False

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await self.app(scope, replay, send)

    @staticmethod
    def _foreign(headers):
        if headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return True
        origin = headers.get("origin")
        if origin is None:
            return False
        from urllib.parse import urlparse
        return origin == "null" or urlparse(origin).netloc != headers.get("host")

    @staticmethod
    async def _answer(send, status, text):
        body = json.dumps({"detail": text}).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


app.add_middleware(demo.Visitors)   # in the demo, each visitor's requests work in their own folder
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
app.add_middleware(Guard)           # outermost: other sites' requests and oversized ones go no further
# What the server was started with: the recordings folder and the preferences file (None = the usual one).
STATE = {"root": Path(os.environ.get("HALLNOTES_ROOT", Path.cwd())).resolve(),
         "prefs": os.environ.get("HALLNOTES_PREFS")}
_ANALYSIS = {}   # measurements already made, by (file, time it was last changed), because analyzing takes a while
_RENDER_SLOTS = threading.Semaphore(2)  # full renders are memory-hungry; at most 2 at once
_JOBS = {}   # a render's job name -> {"stage", "since"}: what it is doing now, for /api/progress


def _root():
    """The recordings folder for this request: the one the server was started with, or in the demo the visitor's own."""
    return demo.VISITOR_ROOT.get() or STATE["root"]


def _not_in_demo(what):
    """Refuse something that would change Hallnotes for every visitor of the demo (their defaults, profiles, presets)."""
    if demo.STATE["on"]:
        raise HTTPException(403, f"{what} isn't available in the demo. Download Hallnotes to use it with your recordings.")


@contextmanager
def _render_slot(job=""):
    """One of the render slots, and, if the page named the job, its progress for /api/progress while it waits and works.

    In plain words: lets the page say what a long render is doing ("room reduction", "writing the MP3") instead of only
    that it is busy, including while it waits for another render to finish.

    Technically: pipeline.on_progress points this thread's stages at _JOBS[job]. The listener is removed afterwards,
    since the thread serves other requests later. The job is forgotten when the render ends, finished or not.
    """
    def set_stage(stage):
        _JOBS[job] = {"stage": stage, "since": time.time()}
    if job:
        pipeline.on_progress(set_stage)
    mine = demo.render_lock(_root().name) if demo.STATE["on"] else None   # the demo: one render per visitor
    if mine:
        mine.acquire()
    try:
        if not _RENDER_SLOTS.acquire(blocking=False):
            if job:
                set_stage("waiting for another render to finish")
            _RENDER_SLOTS.acquire()
        try:
            if job:
                set_stage("starting")
            yield
        finally:
            _RENDER_SLOTS.release()
    finally:
        if mine:
            mine.release()
        pipeline.on_progress(None)
        _JOBS.pop(job, None)


# ---------- answers and file paths ----------
def _np(o):
    """Turn numpy's numbers into ordinary ones, all the way down, because JSON can't hold numpy types."""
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
    """The full path of a file the page asked for, if it may have it.

    In plain words: the page can only reach files in your recordings folder, whatever it asks for.

    Technically: refuses an absolute path, a Windows drive or network share (\\\\server\\share, which Windows would try
    to reach while resolving it) and "..", before touching the disk; then resolves links and requires the result to be
    inside the recordings folder (_root()). 400 if it is outside, 404 if it doesn't exist. Every path that comes from
    the page must go through here.
    """
    root = _root()
    win = PureWindowsPath(str(rel))
    if (not isinstance(rel, str) or PurePosixPath(rel).is_absolute() or win.drive or win.root
            or ".." in PurePosixPath(rel.replace("\\", "/")).parts):
        raise HTTPException(400, "path outside root")
    p = (root / rel).resolve()
    if not project.inside(root, p):
        raise HTTPException(400, "path outside root")
    if not p.exists():
        raise HTTPException(404, f"not found: {rel}")
    return p


def _full_cfg(rel, cfg):
    """The settings from the page, with the full path of the recording as "src", checked (limits.check_config): an
    output folder must be inside the recordings folder, and the files' name ("stem") can't name a folder, so exports
    are always written there. A project file someone shares could hold either."""
    c = dict(cfg or {})
    c["src"] = str(_safe(rel))
    try:
        limits.check_config(c)
    except ValueError as e:
        raise HTTPException(400, f"Settings refused: {e}")
    if c.get("out_dir"):
        out = (_root() / c["out_dir"]).resolve()
        if not project.inside(_root(), out):
            raise HTTPException(400, "out_dir outside root")
        c["out_dir"] = str(out)
    try:
        out_dir, stem = pipeline.output_paths(c)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not project.inside(_root(), out_dir / f"{stem}_x"):
        raise HTTPException(400, "Exports must be written inside the recordings folder.")
    return c


def _shown_root():
    """The recordings folder as the page shows it: its full path, or in the demo just "the demo"."""
    return "the demo" if demo.STATE["on"] else str(_root())


def _rel_root(p):
    """A path as the page knows it: relative to the recordings folder, with / on every system."""
    return Path(p).resolve().relative_to(_root()).as_posix()


def _file_url(p):
    """URL for a file in a recording's hallnotes folder (served by /api/file)."""
    from urllib.parse import quote
    return "/api/file?path=" + quote(_rel_root(p))


# ---------- project helpers ----------
def _write_original(src, a, b, of, target_lufs):
    """The RAW excerpt a..b, level-matched to target_lufs (the processed excerpt's loudness), as 24-bit WAV.

    In plain words: louder tends to sound better, so a fair comparison needs both versions equally loud.

    Technically: one gain for the whole excerpt, from its integrated loudness. No gain if it is near silence (-70 LUFS or
    less) or can't be measured. Samples that would go over full scale are clipped.
    """
    x, sr = pipeline.load(str(src))
    orig = x[int(a * sr):int(b * sr)].copy()
    try:
        Io, _, _ = measure.lufs(orig, sr)
        g = 10 ** ((target_lufs - Io) / 20) if Io > -70 and target_lufs is not None else 1.0
    except Exception:
        g = 1.0
    sf.write(of, np.clip(orig * g, -1, 1), sr, subtype="PCM_24")


def _repair_excerpt(src, ex):
    """Projects saved before selections were kept inside the recording can hold an excerpt that starts just
    before 0, whose original was written empty. Clamp the excerpt and write the original again, matched to
    the excerpt's first variant."""
    dur = sf.info(str(src)).duration
    a, b = (min(max(float(t), 0.0), dur) for t in ex["excerpt"])
    ex["excerpt"] = [a, b]
    items = ex.get("items", [])
    path = lambda v: project.item_path(src, v.get("file"))   # None for a file outside the hallnotes folder
    orig = next((v for v in items if v.get("original")), None)
    var = next((v for v in items if not v.get("original") and path(v) and path(v).is_file()), None)
    if not orig or not var or b - a < 0.05 or not path(orig):
        return
    of = path(orig)
    if of.is_file() and sf.info(str(of)).frames > 0:
        return
    y, vsr = sf.read(str(path(var)), dtype="float64", always_2d=True)
    _write_original(src, a, b, of, measure.lufs(y, vsr)[0])


def _with_urls(src, proj):
    """Add playable URLs to the project's variants (paths in the file are relative to the hallnotes folder);
    a variant whose file has gone, or that points outside the hallnotes folder, is marked missing rather than dropped."""
    for ex in proj.get("excerpts", []):
        try:
            _repair_excerpt(src, ex)
        except Exception:
            pass   # a damaged excerpt shouldn't stop the project opening
        for v in ex.get("items", []):
            f = project.item_path(src, v.get("file"))
            v["missing"] = not (f and f.is_file())
            if not v["missing"]:
                v["url"] = _file_url(f)
    return proj


# ---------- what a request holds ----------
class PathReq(BaseModel):
    path: str


class FilesReq(BaseModel):
    path: str
    files: list[str] = []


class CfgReq(BaseModel):
    path: str
    config: dict = {}
    job: str = ""    # a name the page chose for this render, to ask /api/progress about it


class ProjectReq(BaseModel):
    path: str
    project: dict
    base: str | None = None   # "revision" of the version this window opened; None = it had no project
    force: bool = False       # overwrite even if another window saved since (the old version goes to history)


class PreviewReq(BaseModel):
    path: str
    config: dict = {}
    excerpt: list  # [a, b] RAW seconds
    label: str = ""
    job: str = ""


class VerifyReq(BaseModel):
    path: str
    config: dict = {}
    event: list  # [a, b] RAW seconds


# ---------- recordings ----------
@app.get("/api/info")
def info():
    """What the page needs once, when it opens: the version, the repair presets, the default settings, and what the
    interface remembers."""
    return {"version": __version__, "root": _shown_root(), "demo": _demo_info(),
            "repair_presets": {k: v["label"] for k, v in REPAIR_PRESETS.items()},
            "repair_values": _repair_values(),
            "repair_saved": load_repair_presets(_repair_presets_path()),
            "eq": {"bands": master.EQ_BANDS, "tone_066": master.TONE_066_BANDS, "slope": master.EQ_SLOPE, "q": master.EQ_Q,
                   "low_cuts": master.LOW_CUTS},
            "halls": {k: {"label": v["label"], "rt60": v["rt60"]} for k, v in master.HALLS.items()},
            "defaults": {k: v for k, v in pipeline.DEFAULTS.items() if k != "src"},
            "ui": load_ui(_ui_path())}


REPAIR_ADJUSTABLE = ("lowcut", "thr_db", "ramp", "refmode", "mode")   # the repair values the Adjust controls show


def _repair_values():
    """What the Adjust controls of a repair start from. For each preset: the values it uses (decough's defaults where it
    sets none), the top of its frequency range (below_hz, None for none) and its analysis window n. And Aggressive: all
    the values it sets and how far it extends the times, so that adjusting an aggressive repair keeps its sound."""
    import inspect
    base = {k: p.default for k, p in inspect.signature(decough).parameters.items() if k in REPAIR_ADJUSTABLE}
    return {"presets": {k: dict(base, **{p: v["params"][p] for p in REPAIR_ADJUSTABLE if p in v["params"]},
                                 below_hz=v.get("below_hz"), n=v["params"].get("n", 2048))
                        for k, v in REPAIR_PRESETS.items()},
            "aggressive": REPAIR_AGGRESSIVE["params"], "extend_s": REPAIR_AGGRESSIVE["extend_s"],
            "adjustable": list(REPAIR_ADJUSTABLE)}


@app.get("/api/files")
def files():
    """The recordings to choose from, and which of them have a project.

    Looks in every folder under the root, skipping hidden ones, anything Hallnotes made itself, and folders called
    "samples". Stops at 2000."""
    out, projects = [], []
    root = _root()
    for p in sorted(root.rglob("*")):
        if p.suffix.lower() in AUDIO_EXT and not any(part.startswith(".") for part in p.parts):
            rel = p.relative_to(root).as_posix()
            if (project.FOLDER in p.relative_to(root).parts or "samples" in p.parts
                    or rel.endswith(("_320k.mp3", "_CD_16bit_44k.wav")) or "_master_24bit_" in rel):
                continue  # hide our own outputs (project folders, exports, approved masters)
            out.append(rel)
            if project.project_file(p).exists():
                projects.append(rel)
        if len(out) >= 2000:
            break
    if demo.STATE["on"]:   # the demo's recordings, in the order they were given
        order = {n: i for i, n in enumerate(demo.names())}
        out.sort(key=lambda f: order.get(f, len(order)))
    return {"root": _shown_root(), "files": out, "projects": projects}


# ---------- preferences and profiles ----------
def _prefs_path():
    """The preferences file: --prefs (or $HALLNOTES_PREFS) if given, else the one the Preferences dialog saves to."""
    return Path(STATE["prefs"]) if STATE["prefs"] else user_prefs_path()


def _analysis(src):
    """The measurements of a recording, made once and kept until the file changes. Returns a copy, so that filling in a
    value doesn't change what is kept. The Noises tab lists the preference noise_list_first's number of noises first."""
    first = int(load_prefs(_prefs_path())["noise_list_first"])
    same = Path(pipeline.canonical(str(src)))   # in the demo, every visitor's link to the recording is the one file
    key = (str(same), same.stat().st_mtime, first)
    if key not in _ANALYSIS:
        _ANALYSIS[key] = analyze(str(same), max_candidates=first)
    return dict(_ANALYSIS[key], path=str(src))


def _sets_path():
    """Named preference sets live next to the preferences file in use."""
    return _prefs_path().with_name("preference-sets.json")


def _all_sets():
    """My defaults (the saved preferences: what new pieces start with), the built-in presets, then your named sets:
    {id: {label, about, prefs, builtin}}. Your sets' ids start with 'u:'; My defaults is 'defaults'."""
    out = {"defaults": {"label": "My defaults", "about": "What new pieces start with: the values saved with Save as my defaults.",
                        "prefs": load_prefs(_prefs_path()), "builtin": False, "defaults": True}}
    out |= {k: {"label": v["label"], "about": v["about"], "prefs": v["prefs"], "builtin": True} for k, v in SOUND_PRESETS.items()}
    for name, values in load_sets(_sets_path()).items():
        out["u:" + name] = {"label": name, "about": "", "prefs": values, "builtin": False}
    return out


def _repair_presets_path():
    """Your repair presets live next to the preferences file in use."""
    return _prefs_path().with_name("repair-presets.json")


def _ui_path():
    """What the interface remembers (the steps hidden), next to the preferences file. Kept here, not in browser
    storage: the Mac app uses a new port each time it opens, and the browser would treat that as a new site."""
    return _prefs_path().with_name("interface.json")


class UiReq(BaseModel):
    hide_steps: bool = False
    hide_spectrogram: bool = False
    stereo_wave: bool = False


class PrefsReq(BaseModel):
    values: dict


class SetReq(BaseModel):
    name: str
    values: dict


class RepairPresetReq(BaseModel):
    name: str
    preset: dict   # {"base", "params", "below_hz", "about"}


class OpenReq(BaseModel):
    url: str


class SoundPresetReq(BaseModel):
    path: str
    preset: str


@app.get("/api/prefs")
def api_prefs():
    """Everything the Defaults dialog and the Profile menu show."""
    path = _prefs_path()
    hide = demo.STATE["on"]   # the demo's folders say nothing a visitor needs, and show how the server is laid out
    return {"prefs": load_prefs(path), "defaults": DEFAULT_PREFS, "path": "the demo" if hide else str(path),
            "sets_path": "the demo" if hide else str(_sets_path()),
            "presets": _all_sets(), "repair_saved": load_repair_presets(_repair_presets_path())}


@app.post("/api/pref-sets")
def api_save_set(req: SetReq):
    """Save the values in the dialog as a named profile."""
    _not_in_demo("Saving a sound profile")
    try:
        name, _ = save_set(_sets_path(), req.name, req.values)
    except ValueError as e:
        raise HTTPException(400, f"Profile not saved: {e}.")
    return {"id": "u:" + name, "presets": _all_sets()}


@app.post("/api/pref-sets/delete")
def api_delete_set(req: PathReq):   # path: the set's name
    """Delete one of your profiles. Built-in ones can't be deleted."""
    _not_in_demo("Deleting a sound profile")
    try:
        delete_set(_sets_path(), req.path)
    except ValueError as e:
        raise HTTPException(400, f"Profile not deleted: {e}.")
    return {"presets": _all_sets()}


@app.post("/api/repair-presets")
def api_save_repair_preset(req: RepairPresetReq):
    """Save an adjusted repair's values as one of your repair presets, for every recording."""
    _not_in_demo("Saving a repair preset")
    try:
        name, presets = save_repair_preset(_repair_presets_path(), req.name, req.preset)
    except ValueError as e:
        raise HTTPException(400, f"Repair preset not saved: {e}.")
    return {"name": name, "repair_saved": presets}


@app.post("/api/repair-presets/delete")
def api_delete_repair_preset(req: PathReq):   # path: the preset's name
    """Delete one of your repair presets. Repairs already made with it keep their values."""
    _not_in_demo("Deleting a repair preset")
    try:
        presets = delete_repair_preset(_repair_presets_path(), req.path)
    except ValueError as e:
        raise HTTPException(400, f"Repair preset not deleted: {e}.")
    return {"repair_saved": presets}


# Pages the app may open in the web browser: only a new issue on the Hallnotes project, which you then read and submit
# yourself. The Mac app's window can't open links itself, so the server opens them.
OPEN_URL_PREFIX = "https://github.com/sstewart-architect/hallnotes/issues/new?"


@app.post("/api/open-url")
def api_open_url(req: OpenReq):
    """Open a prefilled new issue in the web browser (Propose to Hallnotes). Nothing is sent: GitHub shows the form."""
    _not_in_demo("Proposing a preset")
    if not req.url.startswith(OPEN_URL_PREFIX) or len(req.url) > 8000:
        raise HTTPException(400, "Only a new Hallnotes issue can be opened from here.")
    import webbrowser
    webbrowser.open(req.url)
    return {"opened": True}


@app.put("/api/prefs")
def api_save_prefs(req: PrefsReq):
    """Save My defaults. Values the page doesn't send keep what they were."""
    _not_in_demo("Changing the defaults")
    path = _prefs_path()
    try:
        prefs = save_prefs(dict(load_prefs(path), **req.values), path)
    except ValueError as e:
        raise HTTPException(400, f"Defaults not saved: {e}.")
    return {"prefs": prefs, "path": str(path), "presets": _all_sets()}


@app.put("/api/ui")
def api_save_ui(req: UiReq):
    """Save what the interface remembers. The demo keeps nothing: each visitor starts as a new user."""
    if demo.STATE["on"]:
        return req.model_dump()
    return save_ui(req.model_dump(), _ui_path())


# ---------- analysis and advice ----------
@app.post("/api/recommend")
def api_recommend(req: PathReq):
    """The recommendations again (after the preferences changed), without touching the project."""
    recs, suggested = recommend(_analysis(_safe(req.path)), load_prefs(_prefs_path()))
    return _np({"recommendations": recs, "suggested": suggested})


@app.post("/api/sound-preset")
def api_sound_preset(req: SoundPresetReq):
    """What a sound profile means for this recording: its values, after the rules have looked at the measurements (a
    profile that widens leaves a recording alone if it is already wide)."""
    sets = _all_sets()
    if req.preset not in sets:
        raise HTTPException(400, f"Unknown sound profile {req.preset!r}.")
    return _np({"settings": preset_settings(_analysis(_safe(req.path)), load_prefs(_prefs_path()), sets[req.preset]["prefs"])})


@app.post("/api/analyze")
def api_analyze(req: PathReq):
    """Open a recording: its measurements, the advice, the suggested settings, and its project if it has one."""
    src = _safe(req.path)
    a = _analysis(src)
    recs, suggested = recommend(a, load_prefs(_prefs_path()))
    proj = project.load(src)
    return _np({"analysis": a, "recommendations": recs, "suggested": suggested,
                "project": _with_urls(src, proj) if proj else None,
                "project_file": _rel_root(project.project_file(src)) if (_root() in src.parents) else None})


# ---------- previews ----------
@app.post("/api/preview")
def api_preview(req: PreviewReq):
    """Render the selection with the current settings: one variant (A, B, C...), and the original to compare it with.

    In plain words: you hear exactly the passage as it will be in the finished master, without waiting for the whole
    piece to be saved. The original is made equally loud, so you compare the sound and not the volume.

    Technically: pipeline.render_excerpt measures the loudness gain on the whole piece, and runs the limiter only around
    the excerpt. Both are written as 24-bit WAV in the variants folder. The original is matched to the excerpt's first
    variant and then kept, so later variants with another loudness target play at their own level. Earlier variants are
    never overwritten.
    """
    cfg = _full_cfg(req.path, req.config)
    dur = sf.info(str(cfg["src"])).duration
    a, b = (min(max(float(t), 0.0), dur) for t in req.excerpt)   # a selection can't start before the recording
    if b - a < 0.2:
        raise HTTPException(400, f"The selection is too short to preview ({b - a:.2f} s): select at least 0.2 s.")
    if demo.STATE["on"]:   # the demo's disk is shared by everyone: previews are kept short and few
        if b - a > demo.PREVIEW_MAX_S:
            raise HTTPException(400, f"In the demo a preview can be at most {demo.PREVIEW_MAX_S} s: select a shorter "
                                     "passage. Download Hallnotes to preview whole pieces.")
        if demo.variant_count(_root()) >= demo.MAX_VARIANTS:
            raise HTTPException(409, f"The demo keeps up to {demo.MAX_VARIANTS} previews: remove some under Variants "
                                     "(Remove these) to make more.")
    with _render_slot(req.job):
        res = pipeline.render_excerpt(cfg, a, b)
    if res is None:
        head = float((pipeline.normalize(cfg)["trim"] or [0])[0] or 0)
        raise HTTPException(400, f"Less than 0.2 s of the selection is in the master, which starts at {head:.2f} s "
                                 "(just before the music span): select from there on.")
    exc, sr, rep = res
    a, b = rep["span"]   # only the part in the master: the original must cover exactly what the variant does
    src = Path(cfg["src"])
    d = project.excerpt_dir(src, a, b)
    d.mkdir(parents=True, exist_ok=True)
    label = re.sub(r"[^A-Za-z0-9]", "", req.label)[:8] or "A"
    vf = d / f"{label}.wav"
    if vf.exists():   # never replace a variant's audio (e.g. rendered from another window): take the next letter
        free = [c for c in "ABCDEFGHIJKLMNPQRSTUVWXYZ" if not (d / f"{c}.wav").exists()]
        label = free[0] if free else f"V{len(list(d.glob('*.wav')))}"
        vf = d / f"{label}.wav"
    sf.write(vf, exc, sr, subtype="PCM_24")
    # the original, same span, level-matched to the processed excerpt
    of = d / "O.wav"
    if not of.exists() or sf.info(str(of)).frames == 0:   # the original is matched to the first variant of this excerpt, and kept
        _write_original(src, a, b, of, rep.get("lufs"))
    return _np({"url": _file_url(vf), "original_url": _file_url(of), "file": project.rel(src, vf),
                "original_file": project.rel(src, of), "report": rep, "label": label,
                "excerpt": [a, b]})


# ---------- listening ----------
def _bytes_response(request, data, media_type):
    """In-memory audio that browsers can seek in: answers Range requests with 206 Partial Content. Without
    this, moving the player's position in a clip makes Chrome start it again from the beginning."""
    n = len(data)
    head = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", (request.headers.get("range") or "").strip())
    if not m or (not m.group(1) and not m.group(2)):
        return Response(data, media_type=media_type, headers=head)
    if m.group(1):
        start, end = int(m.group(1)), int(m.group(2)) if m.group(2) else n - 1
    else:                                   # "bytes=-500": the last 500 bytes
        start, end = max(0, n - int(m.group(2))), n - 1
    end = min(end, n - 1)
    if start >= n or start > end:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{n}", **head})
    return Response(data[start:end + 1], status_code=206, media_type=media_type,
                    headers={"Content-Range": f"bytes {start}-{end}/{n}", **head})


_CLIPS = {}   # the last few clips, so the range requests of one playback don't decode it again each time


@app.get("/api/clip")
def api_clip(request: Request, path: str, a: float, b: float, gain_db: float = 0.0):
    """A raw excerpt, e.g. a 3 s noise candidate with the event in the middle, at a stated gain.

    Technically: for a noise the page sends the gain to master level, so it is judged as loud as it will be. Samples over
    full scale are clipped. Sent as 24-bit WAV from memory; nothing is written.
    """
    src = _safe(path)
    key = (str(src), src.stat().st_mtime, a, b, gain_db)
    data = _CLIPS.get(key)
    if data is None:
        sr = sf.info(str(src)).samplerate
        y, _ = sf.read(str(src), start=max(0, int(a * sr)), stop=int(b * sr), dtype="float64", always_2d=True)
        y = np.clip(y * 10 ** (gain_db / 20), -1, 1)
        buf = io.BytesIO()
        sf.write(buf, y, sr, format="WAV", subtype="PCM_24")
        data = buf.getvalue()
        while len(_CLIPS) >= 4:
            _CLIPS.pop(next(iter(_CLIPS)))
        _CLIPS[key] = data
    return _bytes_response(request, data, "audio/wav")


REPAIR_PAD_S = 3.0   # audio either side that a repair reads for its reference and texture


@app.get("/api/repair-clip")
def api_repair_clip(request: Request, path: str, repairs: str, a: float, b: float, gain_db: float = 0.0):
    """a..b of the RAW with the given repairs applied (a JSON list, in order; those that don't reach this
    span are skipped), at a stated gain: the "after" of a repair, without rendering a variant. Only the
    repairs run, on a few seconds, so it plays back at once.

    Technically: reads REPAIR_PAD_S more at each side, because a repair compares the noise with what is around it, and
    moves the repairs' times to match. It can differ slightly from the full render if a repair reads further than that.
    """
    src = _safe(path)
    key = ("repair", str(src), src.stat().st_mtime, repairs, a, b, gain_db)
    data = _CLIPS.get(key)
    if data is None:
        try:
            entries = json.loads(repairs)
            limits.check_repairs(entries)
        except ValueError as e:
            raise HTTPException(400, f"Repairs refused: {e}")
        if not 0 <= b - a <= REMOVED_MAX_S:
            raise HTTPException(400, f"A repair's clip can be at most {REMOVED_MAX_S:g} s long.")
        sr = sf.info(str(src)).samplerate
        s0 = max(0, int((a - REPAIR_PAD_S) * sr))
        y, _ = sf.read(str(src), start=s0, stop=int((b + REPAIR_PAD_S) * sr), dtype="float64", always_2d=True)
        off, lo, hi = s0 / sr, a - REPAIR_PAD_S, b + REPAIR_PAD_S
        sh = lambda pair: [pair[0] - off, pair[1] - off]
        for e in entries:
            evs = [ev for ev in e.get("events", []) if ev[1] > lo and ev[0] < hi]
            if not evs or e.get("enabled") is False:
                continue
            e2 = dict(e, events=[sh(ev) for ev in evs])
            if e.get("windows"):
                e2["windows"] = [sh(w) for w in e["windows"]]
            y = apply_repair(y, sr, e2)
        y = y[int(a * sr) - s0:int(b * sr) - s0]
        y = np.clip(y * 10 ** (gain_db / 20), -1, 1)
        buf = io.BytesIO()
        sf.write(buf, y, sr, format="WAV", subtype="PCM_24")
        data = buf.getvalue()
        while len(_CLIPS) >= 4:
            _CLIPS.pop(next(iter(_CLIPS)))
        _CLIPS[key] = data
    return _bytes_response(request, data, "audio/wav")


REMOVED_MAX_S = 120.0   # the longest passage "what was removed" renders: a minute or two is enough to judge by ear
REMOVED_PEAK_DBFS = -12.0   # what was removed is raised until its loudest moment is here...
REMOVED_MAX_GAIN_DB = 40.0  # ...by at most this much


class RemovedReq(BaseModel):
    path: str
    config: dict = {}
    excerpt: list  # [a, b] RAW seconds
    job: str = ""


@app.post("/api/removed")
def api_removed(req: RemovedReq):
    """Make "what was removed" for the selection: the original minus the repaired and cleaned sound, raised so it can be
    heard. Returns where to play it and by how much it was raised.

    In plain words: you hear only what the repairs and room reduction take out. Coughs, clicks and hiss are right;
    music means something takes too much. It is usually very quiet, so it is turned up, and the page says by how much.

    Technically: pipeline.removed(), then a gain that brings its peak to REMOVED_PEAK_DBFS, between 0 and
    REMOVED_MAX_GAIN_DB. Kept in memory as 24-bit WAV for /api/removed-clip. silent: the difference is exactly zero
    (no repairs reach the passage and room reduction is off).
    """
    cfg = _full_cfg(req.path, req.config)
    dur = sf.info(str(cfg["src"])).duration
    a, b = (min(max(float(t), 0.0), dur) for t in req.excerpt)
    if b - a < 0.2:
        raise HTTPException(400, f"The selection is too short ({b - a:.2f} s): select at least 0.2 s.")
    if b - a > REMOVED_MAX_S:
        raise HTTPException(400, f"Select at most {REMOVED_MAX_S:.0f} s to hear what was removed "
                                 f"(the selection is {b - a:.0f} s).")
    with _render_slot(req.job):
        d, sr = pipeline.removed(cfg, a, b)
    peak = float(np.abs(d).max()) if len(d) else 0.0
    peak_db = 20 * np.log10(peak) if peak > 0 else None
    gain_db = 0.0 if peak_db is None else float(np.clip(REMOVED_PEAK_DBFS - peak_db, 0.0, REMOVED_MAX_GAIN_DB))
    buf = io.BytesIO()
    sf.write(buf, np.clip(d * 10 ** (gain_db / 20), -1, 1), sr, format="WAV", subtype="PCM_24")
    token = f"{time.time_ns():x}"
    while len(_CLIPS) >= 4:
        _CLIPS.pop(next(iter(_CLIPS)))
    _CLIPS[("removed", token)] = buf.getvalue()
    return {"url": f"/api/removed-clip?id={token}", "a": a, "b": b, "gain_db": round(gain_db, 1),
            "peak_dbfs": None if peak_db is None else round(peak_db, 1), "silent": peak_db is None}


@app.get("/api/removed-clip")
def api_removed_clip(request: Request, id: str):
    """The sound /api/removed made, while it is still kept (the last few clips are)."""
    data = _CLIPS.get(("removed", id))
    if data is None:
        raise HTTPException(404, "That sound is no longer kept: click Hear what was removed again.")
    return _bytes_response(request, data, "audio/wav")


@app.get("/api/peaks")
def api_peaks(path: str, a: float, b: float, n: int = 2000):
    """A detailed min/max envelope of a..b (RAW seconds) for the zoomed-in waveform, where the overview's
    4000 points are too coarse to see where a note or the applause starts."""
    src = _safe(path)
    sr = sf.info(str(src)).samplerate
    i0, i1 = max(0, int(a * sr)), max(0, int(b * sr))
    y, _ = sf.read(str(src), start=i0, stop=i1, dtype="float32", always_2d=True)
    return analysis.peaks(y, sr, max(1, min(int(n), 20000, len(y))), t0=i0 / sr)


class RangeReq(BaseModel):
    path: str
    event: list  # [a, b] RAW seconds


@app.post("/api/noise-range")
def api_noise_range(req: RangeReq):
    """Where in pitch the noise from a to b is, for a repair's Range (analysis.noise_range): {lo, hi, over_db}, or
    {found: false} if nothing there stands out clearly from the sound beside it."""
    src = _safe(req.path)
    with _render_slot():   # it reads the whole recording: shares the render slots, like the other whole-piece tools
        x, sr = pipeline.load(str(src))
        r = analysis.noise_range(x, sr, *req.event)
    return dict(r, found=True) if r else {"found": False}


@app.post("/api/similar")
def api_similar(req: RangeReq):
    """Find more like this: the noises the detector found that are shaped most like the one repaired from a to b
    (similar.py), at most the preference similar_n of them within similar_max. Returns {ref: [t0, t1], found: [...]},
    found being noise candidates with their distance, closest first."""
    src = _safe(req.path)
    ev = req.event
    if len(ev) != 2 or not all(isinstance(v, (int, float)) for v in ev) or not 0 <= ev[0] < ev[1]:
        raise HTTPException(400, "event must be [start, end] in seconds")
    P = load_prefs(_prefs_path())
    a = _analysis(src)
    with _render_slot():   # it reads the whole recording: shares the render slots, like the other whole-piece tools
        x, sr = pipeline.load(str(src))
        ref, found = similar.similar(x, sr, ev, a["noise_candidates"] + a["more_candidates"],
                                     n=int(P["similar_n"]), max_d=float(P["similar_max"]))
    return {"ref": [round(ref[0], 3), round(ref[1], 3)], "found": found}


@app.post("/api/verify")
def api_verify(req: VerifyReq):
    """Band envelopes before/after the repairs around one event: the event's max per band should fall within
    its surroundings' range, and bands the noise is not in should be unchanged.

    In plain words: checks a repair with numbers. For each range of pitch it asks: was the noise here, is it gone, and if it
    wasn't here, was the music left alone?

    Technically: levels every 20 ms in six bands (measure.band_envelopes), for the event and 0.4 s at each side, or as
    much as the recording has. The frames next to the event are left out of the surroundings. For each band, with
    `hi` the loudest surrounding frame:
      the event was at most 3 dB over hi    the noise wasn't in this band: "unchanged" if its maximum moved by 1.5 dB or
                                            less, else "changed"
      otherwise                             the noise was here: "fixed" if it is now at most 1.5 dB over hi, else
                                            "still high"
    It measures levels, not artifacts, so listen too.
    """
    cfg = pipeline.normalize(_full_cfg(req.path, req.config))
    with _render_slot():   # the repairs over the whole recording: one of the render slots
        x, sr = pipeline.load(cfg["src"])
        r, _ = pipeline.stage_repair(cfg)
    a, b = req.event
    pad = 0.4
    o = measure.band_envelopes(x, sr, a - pad, b + pad)
    f = measure.band_envelopes(r, sr, a - pad, b + pad)
    lead = min(pad, a)   # the sound there is before the event: less than 0.4 s at the start of a recording
    count = len(next(iter(o.values())))
    i0, i1 = min(int(lead / 0.02), count - 1), int((lead + b - a) / 0.02) + 1
    rows = []
    for band in o:
        sur = o[band][:max(0, i0 - 2)] + o[band][i1 + 2:]
        if not sur:
            raise HTTPException(400, "There is no sound beside this repair to compare it with.")
        lo, hi = min(sur), max(sur)
        om, fm = max(o[band][i0:i1]), max(f[band][i0:i1])
        if om <= hi + 3.0:   # the noise did not reach this band: it should be unchanged
            state = "unchanged" if abs(fm - om) <= 1.5 else "changed"
        else:                # the noise was in this band: it should be back within its surroundings
            state = "fixed" if fm <= hi + 1.5 else "still high"
        rows.append(dict(band=band, orig_max=om, fixed_max=fm, sur_min=lo, sur_max=hi, state=state,
                         ok=state in ("unchanged", "fixed")))
    return {"rows": rows, "all_ok": all(r["ok"] for r in rows)}


# ---------- export ----------
@app.get("/api/progress")
def api_progress(job: str):
    """What the render the page named `job` is doing: its stage and for how many seconds, or stage None if it isn't
    running (not started yet, or finished)."""
    j = _JOBS.get(job)
    return {"stage": j["stage"], "for_s": round(time.time() - j["since"], 1)} if j else {"stage": None}


@app.post("/api/export")
def api_export(req: CfgReq):
    """Render the whole piece and write the files you ticked. Returns the final measurements and where the files are.

    Waits for a free render slot first. The website MP3 is a render of its own, with its own loudness and ceiling.
    """
    cfg = _full_cfg(req.path, req.config)
    formats = req.config.get("formats")
    if formats is None:   # older pages: everything, plus the website MP3 if asked
        formats = list(pipeline.EXPORT_FORMATS) + (["web"] if req.config.get("web_version") else [])
    if not formats:
        raise HTTPException(400, "Choose at least one file to export.")
    if demo.STATE["on"] and set(formats) - set(DEMO_FORMATS):
        raise HTTPException(403, "The demo exports the MP3 only. Download Hallnotes for the WAV masters.")
    with _render_slot(req.job):
        rep = pipeline.master_and_export(cfg, [f for f in formats if f != "web"])
        if "web" in formats:
            rep["files"].append(pipeline.web_version(cfg))
            rep["checks"].append(pipeline.check_file(rep["files"][-1], pipeline.normalize(cfg)["ceiling_db"]))
    src = Path(cfg["src"])
    rep["project_files"] = [project.rel(src, p) if project.folder(src).resolve() in Path(p).resolve().parents else p
                            for p in rep["files"]]
    rep["files"] = [_rel_root(p) if _root() in Path(p).resolve().parents else p for p in rep["files"]]
    return _np(rep)


# ---------- projects ----------
@app.post("/api/project")
def api_save_project(req: ProjectReq):
    """Save the recording's project file (hallnotes/<recording>.hallnotes-project.json).

    409 if another window has saved since this one opened it (see project.save); the page then asks what to do."""
    src = _safe(req.path)
    proj = dict(req.project)
    for ex in proj.get("excerpts", []):          # URLs and flags are for the browser, not the file
        for v in ex.get("items", []):
            v.pop("url", None); v.pop("missing", None)
            if v.get("file") is not None and not project.item_path(src, v.get("file")):
                raise HTTPException(400, "A variant's file must be inside the recording's hallnotes folder.")
    try:
        pf = project.save(src, proj, base=req.base, force=req.force)
    except project.Conflict as c:
        raise HTTPException(409, {"message": str(c), "current_modified": c.current_modified})
    saved = json.loads(pf.read_text())
    return {"saved": _rel_root(pf), "modified": saved["modified"], "revision": saved["revision"]}


@app.post("/api/variants/delete")
def api_delete_variants(req: FilesReq):
    """Remove preview variants (their audio in the recording's variants folder). The project itself is saved by the page."""
    return {"removed": project.remove_variant_files(_safe(req.path), req.files)}


@app.post("/api/project/start-fresh")
def api_start_fresh(req: PathReq):
    """Move the recording's project into its history folder (kept, never pruned), so the next save starts a
    new project, and delete its preview variants. Exports stay on disk. The cached analysis is dropped, so the
    page analyzes the recording again (with the current detectors and preferences)."""
    src = _safe(req.path)
    dest = project.archive(src)
    removed = project.remove_variants(src)
    for k in [k for k in _ANALYSIS if k[0] == str(src) and not demo.STATE["on"]]:   # the demo's is everyone's
        del _ANALYSIS[k]
    return {"archived": _rel_root(dest) if dest else None, "variants_removed": removed}


# ---------- the demo ----------
DEMO_FORMATS = ("mp3",)   # what a demo visitor can export: their own MP3 master


def _demo_info():
    """What the page needs to know in the demo (None outside it): the recordings' names, how long a visitor's projects
    are kept, and where to download Hallnotes and send feedback ($HALLNOTES_DEMO_FEEDBACK_URL, else a GitHub issue)."""
    if not demo.STATE["on"]:
        return None
    return {"recordings": demo.names(), "idle_minutes": demo.IDLE_S // 60, "formats": list(DEMO_FORMATS),
            "download_url": "https://github.com/sstewart-architect/hallnotes/releases/latest",
            "feedback_url": os.environ.get("HALLNOTES_DEMO_FEEDBACK_URL")
            or "https://github.com/sstewart-architect/hallnotes/issues/new?template=recording.yml"}


@app.get("/api/demo/status")
def api_demo_status():
    """Whether the demo is ready: what a website checks, from its own page, while the container starts. Allowed from
    any site; it says nothing about visitors."""
    if not demo.STATE["on"]:
        raise HTTPException(404, "not a demo")
    return Response(json.dumps(dict(demo.status(), version=__version__)), media_type="application/json",
                    headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"})


@app.post("/api/demo/reset")
def api_demo_reset():
    """Start over: delete this visitor's project, previews and exports."""
    if not demo.STATE["on"]:
        raise HTTPException(404, "not a demo")
    demo.reset(_root().name)
    return {"reset": True}


# ---------- pictures ----------
@app.get("/api/spectrogram")
def api_spectrogram(path: str, a: float, b: float, stage: str = "raw", config: str = "{}", fmax: float = 16000,
                    t0: float = None, t1: float = None, lo: float = None, hi: float = None):
    """A picture of the sound from a to b, before or after the repairs (stage "raw" or "repaired").

    In plain words: time from left to right, pitch from bottom to top, brighter is louder. Notes are thin horizontal
    lines, a click is a vertical one, and a cough is a cloud. Pitch is on a musical scale, each octave the same height,
    as on a keyboard, so a beep in the middle of the range shows as clearly as a hiss at the top. A repair that works in
    only part of the range is outlined: from t0 to t1 seconds, lo to hi Hz.

    Technically: matplotlib's specgram of the mono mix, 4096 samples per frame, 256 apart (fine enough in pitch for the
    low octaves), colours from -140 dB up, on a log axis from 50 Hz to fmax Hz (at most half the sample rate). The
    outline is drawn when t0, t1 and lo or hi are given. Returned as PNG.
    """
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        raise HTTPException(501, "pip install matplotlib for spectrograms")
    src = _safe(path)
    if not 0 < b - a <= 600:
        raise HTTPException(400, "A spectrogram can show at most 10 minutes.")
    if stage == "repaired":
        try:
            settings = json.loads(config)
        except ValueError:
            raise HTTPException(400, "config must be JSON")
        cfg = pipeline.normalize(_full_cfg(path, settings))
        with _render_slot():   # the repairs over the whole recording: one of the render slots
            y, _ = pipeline.stage_repair(cfg)
        sr = sf.info(str(src)).samplerate
        seg = y[int(a * sr):int(b * sr)].mean(1)
    else:
        sr = sf.info(str(src)).samplerate
        seg, _ = sf.read(str(src), start=int(a * sr), stop=int(b * sr), always_2d=True)
        seg = seg.mean(1)
    fig, ax = plt.subplots(figsize=(8, 3), dpi=100)
    ax.specgram(seg, NFFT=4096, Fs=sr, noverlap=4096 - 256, cmap="magma", vmin=-140, xextent=(a, b))
    top = min(fmax, sr / 2)
    ax.set_yscale("log")
    ax.set_ylim(50, top)
    ticks = [t for t in (100, 200, 500, 1000, 2000, 5000, 10000) if t < top]
    ax.set_yticks(ticks, [f"{t // 1000}k" if t >= 1000 else str(t) for t in ticks])
    ax.minorticks_off()
    if t0 is not None and t1 is not None and (lo or hi):
        from matplotlib.patches import Rectangle
        y0, y1 = max(50.0, lo or 50.0), min(top, hi or top)
        ax.add_patch(Rectangle((t0, y0), t1 - t0, y1 - y0, fill=False, edgecolor="white", linestyle="--", linewidth=1.2))
    ax.set_xlabel("s")
    ax.set_ylabel("Hz")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return Response(buf.getvalue(), media_type="image/png")


@app.get("/api/lane")
def api_lane(path: str, a: float, b: float, w: int = 1200, h: int = 200):
    """The spectrogram lane under the waveform: the original recording from a to b seconds, w × h pixels, as PNG.
    See spectrum.py; it reads only what the picture needs, so it stays quick on a long recording."""
    src = _safe(path)
    if not src.is_file() or b <= a:
        raise HTTPException(404, "no such recording or span")
    return Response(spectrum.lane(src, a, b, w, h), media_type="image/png",
                    headers={"Cache-Control": "private, max-age=600"})


# ---------- files ----------
@app.get("/api/recording")
def api_recording(path: str):
    """The recording itself, so the page can play it from any point (double-click on the waveform). Served as a
    file, which the browser streams and seeks in with range requests, instead of building a clip in memory."""
    p = _safe(path)
    types = {".wav": "audio/wav", ".flac": "audio/flac", ".mp3": "audio/mpeg", ".aif": "audio/aiff", ".aiff": "audio/aiff", ".ogg": "audio/ogg"}
    if not p.is_file() or p.suffix.lower() not in types:
        raise HTTPException(404, "not a recording")
    return FileResponse(p, media_type=types[p.suffix.lower()])


@app.get("/api/file")
def api_file(path: str):
    """Audio from a recording's hallnotes folder (variants, the matched original, exports)."""
    p = _safe(path)
    if project.FOLDER not in p.relative_to(_root()).parts or not p.is_file():
        raise HTTPException(404, "only files in a hallnotes folder are served")
    types = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".flac": "audio/flac"}
    if p.suffix.lower() not in types:
        raise HTTPException(404, "not an audio file")
    return FileResponse(p, media_type=types[p.suffix.lower()])


class PageFiles(StaticFiles):
    """The interface's files. The browser must ask whether its copy is current each time: after an update, a new page
    with an old script kept from before wouldn't start."""
    def file_response(self, *args, **kwargs):
        r = super().file_response(*args, **kwargs)
        r.headers["Cache-Control"] = "no-cache"
        return r


app.mount("/", PageFiles(directory=STATIC, html=True), name="static")


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def run(root=None, port=8765, prefs=None, open_browser=True, host="127.0.0.1", demo_dir=None, allow_network=False):
    """Start the server and open the page: what `hallnotes serve` does. Runs until you stop it (Ctrl+C).

    With demo_dir, the demo (demo.py): the recordings from $HALLNOTES_DEMO_URL (or the synthetic one) in that folder, a
    folder per visitor, the built-in defaults, and any host name allowed.

    Another address than this machine's own (0.0.0.0, a network address) is refused outside the demo unless
    allow_network: anyone who can reach it could then read and change the recordings, since the server has no
    password."""
    import uvicorn
    if host not in LOOPBACK and not demo_dir and not allow_network:
        raise SystemExit(f"Refusing to listen on {host}: anyone on that network could read and change the recordings "
                         f"in your folder. Use --allow-network to do it anyway.")
    if root:
        STATE["root"] = Path(root).expanduser().resolve()
    if prefs:
        STATE["prefs"] = str(Path(prefs).expanduser())
    if demo_dir:
        start_demo(demo_dir, os.environ.get("HALLNOTES_DEMO_URL"))
    url = f"http://127.0.0.1:{port}"
    print(f"Hallnotes {__version__}: {url}  " + (f"(demo: {demo.STATE['source']})" if demo_dir else f"(root: {STATE['root']})"))
    if open_browser:
        threading.Timer(1.0, lambda: __import__("webbrowser").open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning", proxy_headers=bool(demo_dir),
                forwarded_allow_ips="*" if demo_dir else None)


def start_demo(folder, urls=None):
    """Turn the server into the demo: get the recordings (see demo.setup), use only the built-in defaults (a preferences
    file in the demo's folder that is never written), and allow any host name."""
    folder = Path(folder).expanduser().resolve()
    STATE["root"] = folder
    STATE["prefs"] = str(folder / "preferences.json")
    ALLOWED_HOSTS[:] = ["*"]
    app.middleware_stack = None   # built at the first request with a copy of the host list: build it again
    return demo.setup(folder, urls, warm=_analysis)


@app.exception_handler(ValueError)
def _repair_without_surrounding_sound(request: Request, exc: ValueError):
    if "sound before or after" not in str(exc):
        raise exc
    detail = (
        "A repair needs some sound before or after it to learn from. "
        "Shorten the repair so it does not cover the whole recording."
    )
    return Response(
        json.dumps({"detail": detail}),
        status_code=400,
        media_type="application/json",
    )
