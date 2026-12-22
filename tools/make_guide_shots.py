# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Take the pictures in the app's guide (hallnotes/web/static/guide/) with a synthetic recording, so no real piece
appears in them. Run it again when the interface changes:

    pip install playwright      # drives the Google Chrome you already have
    python tools/make_guide_shots.py
"""
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
OUT = REPO / "hallnotes" / "web" / "static" / "guide"


def main():
    from playwright.sync_api import sync_playwright
    from hallnotes import server
    from hallnotes.desktop import free_port, start_server
    from hallnotes.synthetic import make

    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "recordings"
        root.mkdir()
        make(str(root / "Evening concert-RAW.wav"))
        server.STATE["root"] = root
        server.STATE["prefs"] = str(Path(tmp) / "preferences.json")   # never your own preferences
        port = free_port()
        start_server(port)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1360, "height": 900}, device_scale_factor=1.5)
            page.goto(f"http://127.0.0.1:{port}/")
            page.select_option("#file", "Evening concert-RAW.wav")
            page.click("#analyze")
            page.wait_for_selector(".rec", timeout=60000)
            page.wait_for_function("!document.querySelector('#status').classList.contains('busy')")
            page.set_viewport_size({"width": 1360, "height": 640})   # the first few cards are enough
            page.wait_for_timeout(300)
            page.locator(".right").screenshot(path=OUT / "recommendations.png")
            page.set_viewport_size({"width": 1360, "height": 900})
            # apply the detected times, so the waveform shows its markers
            page.evaluate("S.recs.filter((r) => r.level === 'option').forEach(apply); refresh()")
            page.locator(".wave-panel").screenshot(path=OUT / "waveform.png")
            page.click("[data-tab=noises]")
            page.mouse.move(0, 0)
            page.wait_for_timeout(400)   # the tab's underline slides in
            page.locator(".right").screenshot(path=OUT / "noises.png")
            page.evaluate("S.sel = [12, 20]; updateSel(); drawWave()")
            page.click("#btn-preview")
            page.wait_for_selector(".variant >> nth=2", timeout=60000)
            page.evaluate("document.querySelector('#player').pause()")
            page.wait_for_timeout(300)
            page.locator(".left .panel >> nth=1").screenshot(path=OUT / "variants.png")
            browser.close()
    for f in sorted(OUT.glob("*.png")):
        print(f"{f.relative_to(REPO)}  {f.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
