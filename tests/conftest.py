# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
import pytest

from tests.synthetic import make


@pytest.fixture(autouse=True)
def own_prefs_file(tmp_path, monkeypatch):
    """Every test gets its own (empty) preferences file: never the real one in Application Support."""
    from hallnotes import preferences, server
    path = tmp_path / "preferences.json"
    monkeypatch.setattr(preferences, "user_prefs_path", lambda: path)
    monkeypatch.setattr(server, "user_prefs_path", lambda: path)
    monkeypatch.setitem(server.STATE, "prefs", None)
    return path


@pytest.fixture(scope="session")
def raw(tmp_path_factory):
    """The synthetic recording, shared by the whole run."""
    from hallnotes import pipeline
    d = tmp_path_factory.mktemp("rec")
    pipeline._CACHE_DIR = d / "cache"   # keep test renders out of the user cache
    return make(str(d / "synthetic-RAW.wav"))
