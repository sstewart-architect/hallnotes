# Hallnotes - mastering live acoustic recordings
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bring older projects up to date with the current recommendations, without touching your own work.

What it does: a recording's analysis isn't stored in its project, so opening an old project works out the
recommendations again with today's rules and preferences. This module decides which of those suggestions are new or
have changed since the project was saved, so they can be taken without overwriting a value you set yourself. The
page does the same in app.js (newSuggestions); keep the two in step. `hallnotes update` uses it for many projects.

How the parts fit:
- A project records, in "suggestions", the value each suggested setting had when it was taken: applied (including
  when the project was made) or turned off. `take` records one.
- `seed` fills that record for a project saved before it existed, as far as the settings allow.
- `changes` sorts the current suggestions: "changed" (you have the old suggestion, the rule now suggests another
  value), "new" (not seen when the project was saved), "unknown" (an older project applied it, but whether today's
  difference is yours or the rule's isn't recorded). Anything else, including values you set yourself and
  suggestions you turned off, is left alone.
- `run_update` does it for project files: analyze, apply, save (the old version goes to history), report.

Known limits:
- Only suggested settings (Recommendations > Suggested settings) are taken; detected times, repairs and everything
  else in the project stay as they are.
- The recording is analyzed again, so detection changes can change a suggestion too (a new music start changes the
  fades): that is a changed suggestion like any other.
"""
import json
from pathlib import Path

from . import project
from .analysis import analyze
from .preferences import load_prefs, user_prefs_path
from .recommend import recommend


def _same(a, b):
    """Equal as the page compares them (as JSON), so 2 and 2.0 match and key order doesn't matter."""
    return json.dumps(a, sort_keys=True, default=float) == json.dumps(b, sort_keys=True, default=float)


def suggestions_of(recs):
    """The recommendations that set a value and are applied to a new project."""
    return [r for r in recs if r.get("setting") and r.get("level") == "suggest"]


def take(proj, r):
    """Record that suggestion r was taken (applied or turned off) with its current value."""
    proj.setdefault("suggestions", {})[r["id"]] = r["value"]


def seed(proj, recs):
    """For a project saved before suggestions were recorded: record what can be known from its settings.

    Applied and still the same value: taken with that value. Not applied, and its setting is in the project: it was
    seen and turned off. What stays unrecorded is sorted by `changes`: applied but different ("unknown"), or a
    setting the project doesn't have at all ("new"). Does nothing to a project that already has the record."""
    if "suggestions" in proj:
        return
    cfg, applied, rec = proj.get("settings", {}), set(proj.get("applied", [])), {}
    for r in suggestions_of(recs):
        if r["id"] in applied and _same(cfg.get(r["setting"]), r["value"]):
            rec[r["id"]] = r["value"]
        elif r["id"] not in applied and r["setting"] in cfg:
            rec[r["id"]] = r["value"]
    proj["suggestions"] = rec


def changes(proj, recs):
    """The suggestions to offer: [{id, setting, kind, old, new}], kind 'changed', 'new' or 'unknown'.
    Call `seed` first for a project that may be older."""
    cfg, applied, taken = proj.get("settings", {}), set(proj.get("applied", [])), proj.get("suggestions", {})
    out = []
    for r in suggestions_of(recs):
        v = cfg.get(r["setting"])
        if _same(v, r["value"]):
            continue
        if r["id"] in taken:
            old = taken[r["id"]]
            if r["id"] in applied and _same(v, old) and not _same(old, r["value"]):
                out.append(dict(id=r["id"], setting=r["setting"], kind="changed", old=old, new=r["value"]))
        else:
            out.append(dict(id=r["id"], setting=r["setting"], kind="unknown" if r["id"] in applied else "new",
                            old=v, new=r["value"]))
    return out


def apply(proj, recs, kinds=("changed", "new")):
    """Apply the offered suggestions of these kinds to proj. Returns those applied."""
    by_id = {r["id"]: r for r in recs}
    done = [c for c in changes(proj, recs) if c["kind"] in kinds]
    applied = list(proj.get("applied", []))
    for c in done:
        proj.setdefault("settings", {})[c["setting"]] = by_id[c["id"]]["value"]
        if c["id"] not in applied:
            applied.append(c["id"])
        take(proj, by_id[c["id"]])
    proj["applied"] = applied
    return done


def project_files(paths):
    """Project files named, or found under the folders named (in their hallnotes/ folders)."""
    out = []
    for p in map(Path, paths):
        if p.is_dir():
            out += sorted(f for f in p.rglob(f"*{project.SUFFIX}") if "history" not in f.parts)
        else:
            out.append(p)
    return out


def run_update(paths, dry_run=False, include_unknown=False, prefs=None):
    """Update each project with the new and changed suggestions, print what changed, and return the reports."""
    P = load_prefs(prefs or user_prefs_path())
    kinds = ("changed", "new", "unknown") if include_unknown else ("changed", "new")
    reports = []
    for pf in project_files(paths):
        try:
            src, proj = project.recording_from(pf)
            if proj.get("format") != project.FORMAT:
                raise ValueError("not a Hallnotes project")
            recs, _ = recommend(analyze(str(src)), P)
            seed(proj, recs)
            offered = changes(proj, recs)
            done = offered if dry_run else apply(proj, recs, kinds)
            done = [c for c in done if c["kind"] in kinds]
            skipped = [c for c in offered if c["kind"] not in kinds]
            if done and not dry_run:
                project.save(src, proj, base=proj.get("revision"))
            reports.append(dict(project=str(pf), applied=done, skipped=skipped, dry_run=dry_run))
            print(f"{src.name}: " + ("; ".join(f"{c['setting']} {_show(c['old'])} -> {_show(c['new'])} ({c['kind']})" for c in done)
                                     or "up to date") + ("" if not dry_run or not done else "  [dry run: not saved]"))
            for c in skipped:
                print(f"   left: {c['setting']} {_show(c['old'])}, suggested {_show(c['new'])} (may be yours; --include-unknown takes it)")
        except Exception as e:
            reports.append(dict(project=str(pf), error=str(e)))
            print(f"{pf}: skipped ({e})")
    return reports


def _show(v):
    return "off" if v is None else json.dumps(v, default=float) if isinstance(v, (dict, list)) else str(v)
