# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
import pytest


@pytest.fixture(autouse=True)
def own_prefs_file(tmp_path, monkeypatch):
    """Every test gets its own (empty) preferences file: never the real one in Application Support."""
    from hallnotes import recommend, server
    path = tmp_path / "preferences.json"
    monkeypatch.setattr(recommend, "user_prefs_path", lambda: path)
    monkeypatch.setattr(server, "user_prefs_path", lambda: path)
    monkeypatch.setitem(server.STATE, "prefs", None)
    return path
