# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""The demo: the whole app on a few chosen recordings, for people trying Hallnotes without installing it
(`hallnotes serve --demo`, and the container in packaging/demo/).

How it fits together:
  - setup() runs once, when the server starts. It gets the demo recordings, downloaded from URLs ($HALLNOTES_DEMO_URL:
    one or more WAVs, separated by spaces; each keeps its file name, which visitors see) or, without any, the synthetic
    recording (hallnotes/synthetic.py), and analyses them in the background. status() says when they are ready, for a
    website that waits for the container to start.
  - Each visitor (a browser, known by a cookie) gets a folder of their own under <dir>/visitors/, holding a hard link
    to each recording. The server's recordings folder is that visitor's folder for each of their requests
    (VISITOR_ROOT, set by Visitors), so their projects, previews and exports are theirs alone and the rest of the code
    is unchanged. pipeline.canonical() treats each link as its recording, so the analyses and the render caches are
    shared: a setting one visitor has rendered plays at once for the next.
  - A visitor's folder is deleted after IDLE_S without a request ($HALLNOTES_DEMO_KEEP_MINUTES, else an hour; a
    website that stops the container sooner sets it to match, as the page tells visitors), or by Start over (reset()). At most MAX_VISITORS
    folders are kept; past that, the longest idle goes first.
  - The server refuses what would change things for everyone (defaults, profiles, repair presets) and exports only
    the MP3 (see server.py, "demo").
  - Limits, because anyone can reach it: previews of at most PREVIEW_MAX_S, at most MAX_VARIANTS kept per visitor, all
    visitors' own files within MAX_VISITOR_BYTES (the longest idle go first), a render cache of DEMO_CACHE_BYTES, and
    requests of at most server.DEMO_MAX_BODY. A folder is made only when a visitor's page first uses the API. Limiting
    how many requests one address may send belongs in front of the container (the website's load balancer).

Known limits: visitors are told apart by a cookie only, so clearing it starts over; one container keeps its visitors
on its own disk, so a website should run one instance (or sticky sessions).
"""
import contextvars
import os
import secrets
import shutil
import threading
import time
import urllib.request
from pathlib import Path

NAME = "hallnotes-demo.wav"        # the synthetic recording's name, when no URL is given
COOKIE = "hallnotes_demo"
IDLE_S = 3600                      # a visitor's project is deleted after this long without a request (see keep_s)
MAX_VISITORS = 300
MAX_VISITOR_BYTES = 2 * 1024 ** 3  # all visitors' own files together; past this, the longest idle go first
PREVIEW_MAX_S = 60                 # the longest preview a visitor can render, in seconds
MAX_VARIANTS = 12                  # previews a visitor can keep at once (their originals to compare with don't count)
MAX_DOWNLOAD = 2 * 1024 ** 3       # the largest recording setup() will download, in bytes
DEMO_CACHE_BYTES = 2 * 1024 ** 3   # the render cache's size in the demo (pipeline.CACHE_MAX_BYTES)

VISITOR_ROOT = contextvars.ContextVar("hallnotes_visitor_root", default=None)
STATE = {"on": False, "dir": None, "recordings": [], "source": None, "ready": False, "error": None}
_LOCKS = {}                        # visitor id -> lock: one render at a time per visitor
_GUARD = threading.Lock()


def keep_s(value=None):
    """How long a visitor's work is kept without a request, in seconds: $HALLNOTES_DEMO_KEEP_MINUTES (whole minutes,
    at least 1), else an hour. A value that isn't a number is refused, so a typo doesn't silently keep the default."""
    value = os.environ.get("HALLNOTES_DEMO_KEEP_MINUTES") if value is None else value
    if value in (None, ""):
        return 3600
    try:
        minutes = int(float(value))
    except ValueError:
        raise ValueError(f"HALLNOTES_DEMO_KEEP_MINUTES must be a number of minutes, not {value!r}") from None
    return max(1, minutes) * 60


def setup(folder, urls=None, warm=None):
    """Get the recordings into `folder`, mark the demo on, and analyse them in the background with warm(path) (the
    server's analysis, so its cache is filled). urls: a list, or one string of URLs separated by spaces. Returns the
    recordings' paths, in the order given."""
    global IDLE_S
    IDLE_S = keep_s()
    folder = Path(folder).expanduser().resolve()
    (folder / "visitors").mkdir(parents=True, exist_ok=True)
    urls = urls.split() if isinstance(urls, str) else list(urls or [])
    if urls:
        names = file_names(urls)
        recs = [folder / n for n in names]
        for url, rec in zip(urls, recs):
            _download(url, rec)
        STATE["source"] = "url"
    else:
        from .synthetic import make
        recs = [folder / NAME]
        make(str(recs[0]))
        STATE["source"] = "synthetic"
    STATE.update(on=True, dir=folder, recordings=recs, ready=False, error=None)
    from . import pipeline
    pipeline.CANONICAL[:] = [str(r) for r in recs]
    if not os.environ.get("HALLNOTES_CACHE_MAX_GB"):   # the container's disk is small and shared by every visitor
        pipeline.CACHE_MAX_BYTES = DEMO_CACHE_BYTES

    def run():
        try:
            for rec in recs:
                if warm:
                    warm(rec)
            STATE["ready"] = True
        except Exception as e:   # shown by status(), so a website can say what went wrong
            STATE["error"] = f"{type(e).__name__}: {e}"
    threading.Thread(target=run, daemon=True, name="demo-analysis").start()
    threading.Thread(target=_tidy_forever, daemon=True, name="demo-tidy").start()
    return recs


def file_names(urls):
    """What each recording is called for visitors: the file name at the end of its URL, with characters that don't
    belong in a file name replaced, ".wav" added if it has no audio extension, and a number added to a repeat."""
    from urllib.parse import unquote, urlparse
    from .project import AUDIO_EXT
    names = []
    for url in urls:
        n = unquote(urlparse(url).path.rsplit("/", 1)[-1]).strip() or "demo"
        n = "".join(c if c.isalnum() or c in " -_.,()'&" else "-" for c in n).lstrip(".") or "demo"
        if Path(n).suffix.lower() not in AUDIO_EXT:
            n += ".wav"
        stem, ext, k = Path(n).stem, Path(n).suffix, 2
        while n in names:
            n, k = f"{stem} {k}{ext}", k + 1
        names.append(n)
    return names


def _download(url, dest):
    """Fetch the recording to dest (through a temporary name, so a broken download leaves nothing behind), and check
    that it can be read as audio."""
    import soundfile as sf
    if not url.startswith("https://"):
        raise ValueError(f"The demo recording's URL must start with https:// ({url!r}).")
    tmp = dest.with_suffix(".part")
    req = urllib.request.Request(url, headers={"User-Agent": "Hallnotes demo"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        got = 0
        while chunk := r.read(1 << 20):
            got += len(chunk)
            if got > MAX_DOWNLOAD:
                raise ValueError("The demo recording is larger than 2 GB.")
            f.write(chunk)
    sf.info(str(tmp))   # raises if it isn't audio
    tmp.replace(dest)


def status():
    """Whether the demo can be used yet: what a website checks while the container starts."""
    return {"ready": STATE["ready"], "error": STATE["error"], "recordings": names(), "source": STATE["source"],
            "keep_minutes": IDLE_S // 60}


def names():
    """The recordings' names, as visitors see them, in the order they were given."""
    return [r.name for r in STATE["recordings"]]


def new_id():
    return secrets.token_urlsafe(16)


def visitor_folder(vid):
    """The visitor's own folder, made the first time (a hard link to each recording, or a copy if the disk can't link),
    and marked as just used."""
    d = STATE["dir"] / "visitors" / vid
    if not d.exists():
        d.mkdir(parents=True, exist_ok=True)
        tidy()   # a new visitor: keep to MAX_VISITORS and MAX_VISITOR_BYTES now, not only at the next round
    for src in STATE["recordings"]:
        rec = d / src.name
        if not rec.exists():
            try:
                os.link(src, rec)
            except OSError:
                shutil.copy2(src, rec)
    os.utime(d)
    return d


def valid_id(vid):
    """A cookie value that can name a folder: what new_id() makes, nothing else."""
    return bool(vid) and len(vid) <= 64 and all(c.isalnum() or c in "-_" for c in vid)


def reset(vid):
    """Start over: delete the visitor's projects, previews and exports. Their next request gets a fresh folder."""
    shutil.rmtree(STATE["dir"] / "visitors" / vid, ignore_errors=True)


def render_lock(vid):
    """One render at a time for each visitor: Compare profiles and a preview from the same browser take turns."""
    with _GUARD:
        return _LOCKS.setdefault(vid, threading.Lock())


def variant_count(folder):
    """How many previews a visitor keeps: their variants' audio, without the level-matched originals (O.wav)."""
    return sum(1 for p in Path(folder).rglob("variants/*/*.wav") if p.name != "O.wav")


def own_bytes(folder):
    """The size of a visitor's own files: the recordings are hard links shared by everyone, so they don't count."""
    total = 0
    for p in Path(folder).rglob("*"):
        try:
            st = p.stat()
        except OSError:
            continue
        if p.is_file() and st.st_nlink == 1:
            total += st.st_size
    return total


def tidy(now=None):
    """Delete visitors' folders unused for IDLE_S, then the longest idle ones past MAX_VISITORS, then the longest idle
    ones until all visitors' own files fit in MAX_VISITOR_BYTES (the newest visitor is always kept). Returns how many."""
    now = now or time.time()
    folders = sorted((p for p in (STATE["dir"] / "visitors").iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
    gone = [p for p in folders if now - p.stat().st_mtime > IDLE_S]
    rest = [p for p in folders if p not in gone]
    gone += rest[:max(0, len(rest) - MAX_VISITORS)]
    rest = [p for p in rest if p not in gone]
    sizes = {p: own_bytes(p) for p in rest}
    total = sum(sizes.values())
    for p in rest[:-1]:
        if total <= MAX_VISITOR_BYTES:
            break
        gone.append(p)
        total -= sizes[p]
    for p in gone:
        shutil.rmtree(p, ignore_errors=True)
        _LOCKS.pop(p.name, None)
    return len(gone)


def _tidy_forever():
    while True:
        time.sleep(min(300, max(30, IDLE_S // 5)))   # often enough that a short keep time is kept to
        if STATE.get("dir") is None:   # the demo was stopped (as the tests do): nothing to tidy
            continue
        try:
            tidy()
        except OSError:
            pass


class Visitors:
    """ASGI middleware: tells visitors apart by a cookie (giving a new one its own), and makes each request's
    recordings folder that visitor's (VISITOR_ROOT). Only used in the demo."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not STATE["on"] or scope.get("path") == "/api/demo/status":
            return await self.app(scope, receive, send)   # a website checking on the demo is not a visitor
        cookies = {}
        for k, v in scope.get("headers", []):
            if k == b"cookie":
                for part in v.decode("latin-1").split(";"):
                    name, _, val = part.strip().partition("=")
                    cookies[name] = val
        vid = cookies.get(COOKIE)
        fresh = not valid_id(vid)
        if fresh:
            vid = new_id()
        scope.setdefault("state", {})["visitor"] = vid
        # the page itself (and the guide, the fonts) needs only the cookie; a folder is made for the API's requests
        token = VISITOR_ROOT.set(visitor_folder(vid)) if scope.get("path", "").startswith("/api/") else None

        async def send_with_cookie(msg):
            if fresh and msg["type"] == "http.response.start":
                secure = "; Secure" if scope.get("scheme") == "https" or _forwarded_https(scope) else ""
                msg.setdefault("headers", []).append(
                    (b"set-cookie", f"{COOKIE}={vid}; Path=/; Max-Age={IDLE_S * 24}; HttpOnly; SameSite=Lax{secure}".encode()))
            await send(msg)
        try:
            await self.app(scope, receive, send_with_cookie)
        finally:
            if token is not None:
                VISITOR_ROOT.reset(token)


def _forwarded_https(scope):
    """Behind a load balancer (App Runner), the browser's connection is https even though this one is not."""
    return any(k == b"x-forwarded-proto" and v == b"https" for k, v in scope.get("headers", []))
