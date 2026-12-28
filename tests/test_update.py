# Hallnotes - mastering live acoustic recordings
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bringing older projects up to date: which suggestions are new or changed, and `hallnotes update`."""
import json

from hallnotes import project, update
from hallnotes.cli import main


def recs(**values):
    return [dict(id=k, setting=k, value=v, level="suggest", reason="") for k, v in values.items()] + [
        dict(id="music", setting="music", value=[1, 2], level="option", reason="")]   # a detected time: never offered


def test_changed_new_yours_and_turned_off():
    proj = {"settings": {"reverb_wet_db": -12, "air_db": 2.5, "widen_db": 0, "music": None},
            "applied": ["reverb_wet_db", "air_db"],
            "suggestions": {"reverb_wet_db": -12, "air_db": 1.5, "widen_db": 1.0}}
    now = recs(reverb_wet_db=-14, air_db=1.0, widen_db=1.5, reverb_hall="small")
    got = {c["id"]: (c["kind"], c["old"]) for c in update.changes(proj, now)}
    # reverb: you had the old suggestion, the rule changed; air: you set 2.5 yourself; width: turned off; hall: new
    assert got == {"reverb_wet_db": ("changed", -12), "reverb_hall": ("new", None)}
    done = update.apply(proj, now)
    assert {c["id"] for c in done} == {"reverb_wet_db", "reverb_hall"}
    assert proj["settings"]["reverb_wet_db"] == -14 and proj["settings"]["reverb_hall"] == "small"
    assert proj["settings"]["air_db"] == 2.5 and proj["settings"]["widen_db"] == 0
    assert proj["suggestions"]["reverb_hall"] == "small" and "reverb_hall" in proj["applied"]
    assert update.changes(proj, now) == []                     # up to date


def test_older_project_is_seeded_from_its_settings():
    # Saved before suggestions were recorded: loudness applied and different (unknown), width off (seen), hall absent (new).
    proj = {"settings": {"target_lufs": -16, "reverb_wet_db": -12, "widen_db": 0},
            "applied": ["target_lufs", "reverb_wet_db"]}
    now = recs(target_lufs=-18, reverb_wet_db=-12, widen_db=1.5, reverb_hall="church")
    update.seed(proj, now)
    assert proj["suggestions"] == {"reverb_wet_db": -12, "widen_db": 1.5}
    got = {c["id"]: c["kind"] for c in update.changes(proj, now)}
    assert got == {"target_lufs": "unknown", "reverb_hall": "new"}
    assert {c["id"] for c in update.apply(proj, now)} == {"reverb_hall"}      # unknown only when asked
    assert proj["settings"]["target_lufs"] == -16
    assert {c["id"] for c in update.apply(proj, now, ("changed", "new", "unknown"))} == {"target_lufs"}


def test_hallnotes_update_command(raw, tmp_path, capsys):
    import shutil
    src = tmp_path / "piece-RAW.wav"
    shutil.copy(raw, src)
    old = project.new(src, {"title": "Mine", "reverb_wet_db": -12, "reverb_hall": "concert"})
    old["applied"] = ["reverb_wet_db"]
    old["settings"]["repairs"] = [{"events": [[10, 10.2]], "kind": "decough"}]
    pf = project.save(src, old)
    before = pf.read_text()
    assert main(["update", "--dry-run", str(tmp_path)]) == 0
    assert pf.read_text() == before                            # a dry run saves nothing
    assert main(["update", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    p = json.loads(pf.read_text())
    assert p["settings"]["title"] == "Mine" and p["settings"]["repairs"] == old["settings"]["repairs"]
    assert "suggestions" in p
    assert list(project.history_dir(src).glob("*")), "the old version is kept in history"
    assert "piece-RAW.wav" in out
    main(["update", str(pf)])
    assert "up to date" in capsys.readouterr().out
