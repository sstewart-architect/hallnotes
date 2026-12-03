# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Hallnotes as a Mac app: the local server runs inside the app and the page opens in a native window.

The app keeps its settings in ~/Library/Application Support/Hallnotes/:
  settings.json     {"root": "/Users/you/Music/recordings"}   (the recordings folder you chose)
  preferences.json  optional, the same preferences file `hallnotes serve --prefs` takes

On first launch it asks for your recordings folder (only that folder is read and written, as with
`hallnotes serve --root`). Change it later from the menu: Hallnotes > Choose Recordings Folder…

Run it without building the app: python -m hallnotes.desktop   (needs `pip install pywebview`)
"""
import json
import socket
import sys
import threading
import time
from pathlib import Path

SUPPORT = Path.home() / "Library" / "Application Support" / "Hallnotes"
SETTINGS = SUPPORT / "settings.json"
PREFS = SUPPORT / "preferences.json"


def load_settings():
    try:
        return json.loads(SETTINGS.read_text())
    except (OSError, ValueError):
        return {}


def save_settings(d):
    SUPPORT.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(d, indent=1))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(port):
    """Run the web server on a background thread; return once it accepts connections."""
    import uvicorn
    from .server import app
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(200):
        if server.started:
            return server
        time.sleep(0.05)
    raise RuntimeError("the Hallnotes server didn't start")


def main():
    import webview
    from webview.menu import Menu, MenuAction
    from . import __version__
    from .server import STATE

    settings = load_settings()
    root = Path(settings.get("root", "")).expanduser() if settings.get("root") else None
    first_run = not (root and root.is_dir())
    STATE["root"] = (root if not first_run else Path.home() / "Music").resolve()
    if PREFS.exists():
        STATE["prefs"] = str(PREFS)

    port = free_port()
    start_server(port)
    url = f"http://127.0.0.1:{port}/"
    window = webview.create_window("hallnotes", url, width=1440, height=900, min_size=(900, 600),
                                   background_color="#1c1a18")
    folder_dialog = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG

    def choose_folder():
        picked = window.create_file_dialog(folder_dialog, directory=str(STATE["root"]))
        if not picked:
            return False
        STATE["root"] = Path(picked[0]).resolve()
        settings["root"] = str(STATE["root"])
        save_settings(settings)
        window.load_url(url)   # the page lists the recordings in the new folder
        return True

    def on_start():
        if first_run and not choose_folder():
            # cancelled: keep ~/Music for now and remember it, so the app doesn't ask on every launch
            settings["root"] = str(STATE["root"])
            save_settings(settings)

    menu = [Menu("Hallnotes", [MenuAction("Choose Recordings Folder…", choose_folder)])]
    print(f"Hallnotes {__version__}: {url}  (root: {STATE['root']})", file=sys.stderr)
    webview.start(on_start, menu=menu)


if __name__ == "__main__":
    main()
