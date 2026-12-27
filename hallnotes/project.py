# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Hallnotes projects: everything about one recording, kept in a `hallnotes` folder next to it.

    Concert/
      piece-RAW.wav
      hallnotes/
        piece.hallnotes-project.json      settings, applied recommendations, view, variants, exports
        piece/
          variants/excerpt-0012.57-0018.88/O.wav, A.wav, B.wav …
          exports/piece_master_24bit_48k.wav, piece_CD_16bit_44k.wav, piece_320k.mp3 …

One folder can hold several recordings: each has its own project file and working folder, named after the
recording without its -RAW suffix. Recordings that differ only in their extension (piece-RAW.wav and
piece-RAW.mp3) are told apart by adding it: piece.wav.hallnotes-project.json, piece.mp3/ (see name_of). Paths inside the project file are relative to the `hallnotes` folder, so
the whole recording folder can be moved or copied.
"""
import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

FOLDER = "hallnotes"
FORMAT = "hallnotes-project"
VERSION = 1
SUFFIX = ".hallnotes-project.json"
HISTORY_KEEP = 30   # earlier versions kept in <stem>/history/, newest first
AUDIO_EXT = {".wav", ".flac", ".aif", ".aiff", ".mp3", ".ogg"}


class Conflict(Exception):
    """The project file changed since this copy was opened (another window saved it)."""
    def __init__(self, current_modified, current_revision):
        super().__init__(f"the project was saved elsewhere at {current_modified}")
        self.current_modified = current_modified
        self.current_revision = current_revision


def stem_of(src):
    s = Path(src).stem
    for suf in ("-RAW", "_RAW", "-raw", "_raw"):
        if s.endswith(suf):
            return s[:-len(suf)]
    return s


def folder(src):
    """The `hallnotes` folder next to the recording."""
    return Path(src).parent / FOLDER


def inside(base, path):
    """Whether path, with ".." and links resolved, is base or inside it. Every path that comes from the page or from a
    project file is checked with this (or server._safe) before anything is read or written there."""
    base, p = Path(base).resolve(), Path(path).resolve()
    return p == base or base in p.parents


def item_path(src, rel):
    """The full path of a variant's file, as a project stores it (relative to the hallnotes folder), or None if it
    points outside that folder: a project file someone shares can't make Hallnotes read or write anywhere else."""
    if not isinstance(rel, str) or not rel:
        return None
    p = folder(src) / rel
    return p if inside(folder(src), p) else None


def _owner(pf):
    """The recording file name a project file belongs to ("../piece-RAW.wav" -> "piece-RAW.wav"), or None."""
    try:
        return Path(json.loads(Path(pf).read_text()).get("recording", "")).name or None
    except (OSError, ValueError):
        return None


def name_of(src):
    """What the recording's project file and working folder are called: its stem, or stem.ext when another
    recording in the same folder has the same stem (piece-RAW.wav and piece-RAW.mp3 each get a project).
    A project already saved under the plain stem keeps that name for the recording it names."""
    src = Path(src)
    s = stem_of(src)
    with_ext = f"{s}.{src.suffix.lstrip('.').lower()}" if src.suffix else s
    plain = folder(src) / f"{s}{SUFFIX}"
    if plain.exists():
        owner = _owner(plain)
        return s if owner in (None, src.name) else with_ext
    if with_ext != s and (folder(src) / f"{with_ext}{SUFFIX}").exists():
        return with_ext   # keep the name it was saved under, even if the other recording has gone
    try:
        twins = [f for f in src.parent.iterdir() if f.name != src.name and f.is_file()
                 and f.suffix.lower() in AUDIO_EXT and stem_of(f) == s]
    except OSError:
        twins = []
    return with_ext if twins else s


def project_file(src, stem=None):
    return folder(src) / f"{stem or name_of(src)}{SUFFIX}"


def work_dir(src, stem=None):
    return folder(src) / (stem or name_of(src))


def exports_dir(src, stem=None):
    return work_dir(src, stem) / "exports"


def excerpt_dir(src, a, b, stem=None):
    return work_dir(src, stem) / "variants" / f"excerpt-{a:07.2f}-{b:07.2f}"


def legacy_settings_file(src):
    """Settings saved by Hallnotes 0.1 before projects existed: <recording>.hallnotes.json next to it."""
    src = Path(src)
    return src.with_name(src.stem + ".hallnotes.json")


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def new(src, settings=None):
    t = now()
    return {"format": FORMAT, "version": VERSION, "recording": f"../{Path(src).name}", "created": t, "modified": t,
            "settings": dict(settings or {}), "applied": [], "view": None, "selection": None,
            "excerpts": [], "exports": []}


def load(src):
    """The recording's project, or None. Falls back to legacy settings (returned as a new, unsaved project
    with "imported_from" set) so nothing saved by 0.1 is lost."""
    pf = project_file(src)
    if pf.exists():
        p = json.loads(pf.read_text())
        if p.get("format") != FORMAT:
            raise ValueError(f"{pf} is not a Hallnotes project")
        return p
    lf = legacy_settings_file(src)
    if lf.exists():
        legacy = json.loads(lf.read_text())
        if legacy.get("src") and Path(legacy["src"]).name != Path(src).name:
            return None   # settings for the same-named recording with another extension
        p = new(src, legacy)
        p["imported_from"] = lf.name
        return p
    return None


def history_dir(src, stem=None):
    return work_dir(src, stem) / "history"


ARCHIVED = "archived-"   # projects set aside by Start fresh: never pruned


def _history_dest(src, pf, prefix=""):
    try:
        old = json.loads(pf.read_text()).get("modified", "")
    except (OSError, ValueError):
        old = ""
    h = history_dir(src)
    h.mkdir(parents=True, exist_ok=True)
    tag = prefix + (re.sub(r"[^0-9A-Za-z]+", "-", old).strip("-") or "unknown")
    dest = h / f"{tag}{SUFFIX}"
    n = 2
    while dest.exists():
        dest = h / f"{tag}-{n}{SUFFIX}"; n += 1
    return dest


def _keep_history(src, pf):
    """Copy the current project file into history/ before it is replaced, and prune old copies
    (archived projects are kept)."""
    shutil.copy2(pf, _history_dest(src, pf))
    saves = [f for f in history_dir(src).glob(f"*{SUFFIX}") if not f.name.startswith(ARCHIVED)]
    for f in sorted(saves, key=lambda p: p.stat().st_mtime, reverse=True)[HISTORY_KEEP:]:
        f.unlink()


def remove_variants(src):
    """Start fresh: delete the recording's preview variants (variants/ in its work folder). Exports stay.
    Returns how many audio files were removed."""
    d = work_dir(src) / "variants"
    if not d.is_dir() or d.parent.parent != folder(src):   # only this recording's own variants folder
        return 0
    n = sum(1 for _ in d.rglob("*.wav"))
    shutil.rmtree(d)
    return n


def remove_variant_files(src, rels):
    """Delete preview variants' audio: paths relative to the hallnotes folder, as the project stores them. Only .wav
    files inside this recording's own variants/ folder are touched; excerpt folders left empty go too. Returns how many
    files were removed."""
    base = (work_dir(src) / "variants").resolve()
    n = 0
    for r in rels:
        p = (folder(src) / str(r)).resolve()
        if base in p.parents and p.suffix.lower() == ".wav" and p.is_file():
            p.unlink()
            n += 1
    if base.is_dir():
        for d in base.glob("excerpt-*"):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
    return n


def archive(src):
    """Start fresh: move the project file into history/ as archived-<last saved>, kept for good.
    Exports stay where they are. Returns the archived path, or None if there was no project."""
    pf = project_file(src)
    if not pf.exists():
        return None
    dest = _history_dest(src, pf, ARCHIVED)
    os.replace(pf, dest)
    return dest


def save(src, proj, base=None, force=False):
    """Write the project atomically (a crash mid-write never leaves a half file). Returns its path.

    base: the "revision" of the version this copy was opened from (None for a project that did not exist
    yet). If the file on disk is a different revision, raise Conflict instead of overwriting it, unless force.
    The version being replaced is always kept in history/. Each save gets a new random revision, so two saves
    in the same second are still told apart."""
    pf = project_file(src)
    pf.parent.mkdir(parents=True, exist_ok=True)
    if pf.exists():
        try:
            cur = json.loads(pf.read_text())
        except (OSError, ValueError):
            cur = {}
        if not force and cur.get("revision") != base:
            raise Conflict(cur.get("modified"), cur.get("revision"))
        _keep_history(src, pf)
    p = dict(proj)
    p.update(format=FORMAT, version=VERSION, recording=f"../{Path(src).name}", modified=now(),
             revision=uuid.uuid4().hex[:12])
    p.setdefault("created", p["modified"])
    p.pop("imported_from", None)
    fd, tmp = tempfile.mkstemp(dir=pf.parent, prefix=".tmp-", suffix=SUFFIX)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(p, f, indent=1)
            f.write("\n")
        os.replace(tmp, pf)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return pf


def recording_from(project_path):
    """The RAW file a project file belongs to."""
    pp = Path(project_path)
    p = json.loads(pp.read_text())
    return (pp.parent / p["recording"]).resolve(), p


def rel(src, path):
    """A path inside the hallnotes folder, relative to it (how the project file stores paths)."""
    return Path(path).resolve().relative_to(folder(src).resolve()).as_posix()
