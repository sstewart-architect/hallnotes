# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""The interface in a real browser: the waveform (selecting, zooming, dragging edges) and Compare profiles.

They drive the Google Chrome you already have, through Playwright (in the dev extras), on the synthetic recording.
Without Playwright or Chrome they are skipped, except on GitHub, where they must run. Only these:

    pytest -q tests/test_interface.py
"""
import json
import os
import shutil

import pytest

from hallnotes import server

if os.environ.get("CI"):
    import playwright.sync_api as pw
else:
    pw = pytest.importorskip("playwright.sync_api", reason="needs playwright: pip install -e '.[dev]'")

NAME = "Evening-RAW.wav"
SHORT = [[[20, 20.2]]]   # a repair only a few pixels wide until you zoom in


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome")
        except pw.Error as e:
            if os.environ.get("CI"):
                raise
            pytest.skip(f"needs Google Chrome: {e.message.splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture(scope="module")
def site(raw, tmp_path_factory):
    """The app's address, and a recordings folder of its own (the other tests leave projects beside theirs)."""
    from hallnotes.desktop import free_port, start_server
    root = tmp_path_factory.mktemp("interface").resolve()
    shutil.copy(raw, root / NAME)
    port = free_port()
    running = start_server(port)
    yield f"http://127.0.0.1:{port}/", root
    running.should_exit = True


class App:
    """The page with the recording open, and what a person does to it. Times are seconds in the recording."""

    def __init__(self, page, url, root):
        self.page, self.url, self.root = page, url, root

    def open(self):
        self.page.goto(self.url)
        self.page.select_option("#file", NAME)
        self.page.click("#analyze")
        # The recommendations exist once it is open, but the project reopens on the tab the last test saved, so they
        # may be hidden: wait for them to be there, not seen.
        self.page.wait_for_selector(".rec", state="attached")
        self.page.wait_for_function("!document.querySelector('#status').classList.contains('busy')")
        box = self.page.locator("#wave").bounding_box()
        self.left, self.right, self.y = box["x"], box["x"] + box["width"], box["y"] + 120

    def js(self, code):
        return self.page.evaluate(code)

    def x(self, t):
        """Where time t is on the screen."""
        v0, v1 = self.js("S.view")
        return self.left + (t - v0) / (v1 - v0) * (self.right - self.left)

    def drag(self, x0, x1):
        self.page.mouse.move(x0, self.y)
        self.page.mouse.down()
        self.page.mouse.move((x0 + x1) / 2, self.y)
        self.page.mouse.move(x1, self.y)
        self.page.mouse.up()

    def regions(self, noise=None, repairs=()):
        """Start from these regions and no selection."""
        self.js(f"S.cfg.noise_region = {json.dumps(noise)}; S.cfg.repairs = []; S.sel = null; refresh()")
        for a, b in repairs:
            self.js(f"addRepair({a}, {b}, 'burst')")

    @property
    def sel(self):
        return self.js("S.sel")

    @property
    def noise(self):
        return self.js("S.cfg.noise_region")

    @property
    def repairs(self):
        return self.js("S.cfg.repairs.map((r) => r.events)")

    def saved(self):
        """The project file, once the changes made so far are in it."""
        self.page.wait_for_function("!S.dirty && S.savedAt")
        return json.loads(next(self.root.rglob("*.hallnotes-project.json")).read_text())

    def pause(self):
        self.js("document.querySelector('#player').pause()")

    # Compare profiles
    def compare(self, a, b):
        self.js(f"S.sel = [{a}, {b}]; updateSel(); drawWave()")
        self.page.click("#btn-compare")

    def ticked(self):
        return self.page.eval_on_selector_all("#compare-dlg input", "(e) => e.filter((x) => x.checked).map((x) => x.value)")

    def button(self, text):
        self.page.click(f"#compare-dlg button:text-is('{text}')")

    def render(self, *only):
        if only:
            self.button("None")
            for i in only:
                self.page.check(f'#compare-dlg input[value="{i}"]')
        self.js("document.querySelector('#sel-status').textContent = ''")
        self.button("Render selected")
        self.page.wait_for_function("document.querySelector('#sel-status').textContent.startsWith('Rendered')", timeout=120000)
        self.pause()
        return self.page.inner_text("#sel-status")


@pytest.fixture
def app(browser, site, monkeypatch):
    url, root = site
    monkeypatch.setitem(server.STATE, "root", root)
    shutil.rmtree(root / "hallnotes", ignore_errors=True)   # no project left by the test before
    page = browser.new_page(viewport={"width": 1360, "height": 900})
    page.set_default_timeout(60000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    a = App(page, url, root)
    a.open()
    yield a
    page.close()
    assert not errors


def near(got, want, tol=0.1):
    """Within tol seconds: a pixel is about 0.05 s with the whole recording in view."""
    return got == pytest.approx(want, abs=tol)


def test_running_version_in_header_and_guide(browser, site, monkeypatch):
    """The version in Help and the header follows the running server, not a copied release number."""
    from hallnotes import __version__
    url, root = site
    monkeypatch.setitem(server.STATE, "root", root)
    version = f"Hallnotes {__version__}"
    page = browser.new_page()
    try:
        page.goto(url)
        page.wait_for_function("document.querySelector('#btn-help').onclick !== null")
        assert page.get_attribute(".brand", "title") == version
        page.click("#btn-help")
        page.wait_for_selector("#help-dlg[open]")
        assert page.inner_text("#guide-version") == f"version {__version__}"
        page.evaluate("document.querySelector('#help-dlg').scrollTop = 4000")   # the header and its × stay in view
        box = page.locator("#help-dlg .dlg-close").bounding_box()
        dlg = page.locator("#help-dlg").bounding_box()
        assert dlg["y"] <= box["y"] <= dlg["y"] + 40
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2 + 400)   # inside: stays open
        assert page.is_visible("#help-dlg[open]")
        page.mouse.click(5, 5)                                                # outside, on the dimmed page
        page.wait_for_selector("#help-dlg:not([open])", state="attached")
    finally:
        page.close()


# ---------- selecting and zooming ----------
def test_drag_selects_and_click_selects_20_s(app):
    app.regions()
    app.drag(app.x(12), app.x(15))
    assert near(app.sel, [12, 15])
    app.drag(app.x(15), app.x(12))                     # right to left is the same
    assert near(app.sel, [12, 15])
    app.drag(app.x(30), app.right + 200)               # past the end stops at the end
    assert near(app.sel, [30, 42])
    app.page.mouse.click(app.x(12), app.y)
    assert near(app.sel, [12, 32])


def test_zoom_and_move(app):
    app.page.mouse.move(app.x(20), app.y)
    for _ in range(5):
        app.page.mouse.wheel(0, -100)
    app.page.wait_for_function("S.view[1] - S.view[0] < 20")
    v0, v1 = app.js("S.view")
    assert near((20 - v0) / (v1 - v0), 20 / 42, 0.01)   # the moment under the mouse stays there
    app.page.mouse.wheel(100, 0)                        # sideways moves, keeping the zoom
    app.page.wait_for_function(f"S.view[0] > {v0}")
    assert near(app.js("S.view[1] - S.view[0]"), v1 - v0, 0.001)
    app.page.focus("#wave-scroll")
    app.page.keyboard.press("End")
    assert near(app.js("S.view[1]"), 42, 0.001)
    app.page.click("#btn-zoomall")
    assert app.js("S.view") == [0, 42]


def test_double_click_plays_from_there(app):
    app.page.mouse.dblclick(app.x(25), app.y)
    app.page.wait_for_function("playheadTime() > 24.5")
    assert 24.5 < app.js("playheadTime()") < 30
    app.pause()


# ---------- dragging the edges of regions ----------
def test_dragging_an_edge_changes_the_setting_and_saves(app):
    app.regions(noise=[2, 5])
    app.drag(app.x(5) + 4, app.x(7) + 4)                # taken 4 px beside it: moves by the distance dragged
    assert near(app.noise, [2, 7], 0.05)
    assert app.saved()["settings"]["noise_region"] == app.noise


def test_edges_stay_in_order_and_inside_the_recording(app):
    app.regions(noise=[2, 5])
    app.drag(app.x(2), app.x(9))
    assert near(app.noise, [4.98, 5], 0.001)
    app.regions(noise=[2, 5])
    app.drag(app.x(5), app.right + 200)
    assert app.noise == [2, 42]
    app.regions(noise=[2, 5])
    app.drag(app.x(2), app.left - 200)
    assert app.noise == [0, 5]


@pytest.mark.parametrize("wobble", [0, 2])
def test_a_click_on_an_edge_is_still_a_click(app, wobble):
    app.regions(noise=[2, 5])
    app.page.mouse.move(app.x(5), app.y)
    app.page.mouse.down()
    app.page.mouse.move(app.x(5) + wobble, app.y)
    app.page.mouse.up()
    assert app.noise == [2, 5]
    assert near(app.sel, [5, 25])


def test_a_short_repair_is_never_changed_by_accident(app):
    """Zoomed out, both its edges are within reach of the mouse: clicks and selections beside it leave it alone."""
    app.regions(repairs=SHORT[0])
    app.drag(app.x(20.2) + 3, app.x(22))
    assert app.repairs == SHORT and near(app.sel[1], 22)
    app.drag(app.x(20) - 5, app.x(16))
    assert app.repairs == SHORT and near(app.sel[0], 16)
    app.drag(app.x(20) - 5, app.x(20) - 4)
    assert app.repairs == SHORT


def test_a_short_repair_can_be_dragged_after_zoom(app):
    app.regions(repairs=SHORT[0])
    app.page.click("[data-tab=repairs]")
    app.page.click("#tab-repairs button:text-is('Zoom')")
    app.page.mouse.move(app.x(20.2), app.y)
    assert app.js("W.cv.style.cursor") == "ew-resize"
    app.drag(app.x(20.2), app.x(20.5))
    app.drag(app.x(20), app.x(19.8))
    assert near(app.repairs[0][0], [19.8, 20.5], 0.02)
    shown = app.page.eval_on_selector_all("#tab-repairs .repair > .row:first-child input:not([type=checkbox])", "(e) => e.map((x) => parseT(x.value))")
    assert near(shown, app.repairs[0][0], 0.01)         # the Repairs tab follows


# ---------- Compare profiles ----------
def test_compare_cancel_leaves_earlier_previews_playing(app):
    app.js("S.sel = [12, 14]; updateSel()")
    app.page.click("#btn-preview")
    app.page.wait_for_selector(".variant >> nth=2")
    app.pause()
    app.compare(16, 18)
    assert app.ticked() == app.js("presetList().map(([id]) => id)")   # nothing chosen yet: every profile
    app.button("None")
    assert app.page.is_disabled("#compare-dlg button.primary")
    app.button("Cancel")
    assert app.js("S.excerpts.length") == 1
    app.page.locator(".variant button.play").last.click()
    app.page.wait_for_function("document.querySelector('#player').currentTime > 0")


def test_compare_renders_and_remembers_the_chosen_profiles(app):
    app.compare(12, 13)
    two = app.ticked()[:2]
    assert app.render(*two).startswith("Rendered 2 profiles.")
    assert app.js("S.variants.filter((v) => !v.original).map((v) => v.set)") == two
    assert app.saved()["compare_profiles"] == two
    app.open()                                          # the project again, in a fresh page
    app.compare(12, 13)
    assert app.ticked() == two


def test_compare_all_includes_profiles_made_later_and_ignores_deleted_ones(app):
    app.compare(12, 12.5)
    app.button("All")
    app.render()
    assert "compare_profiles" not in app.saved()
    app.js("api('/api/pref-sets', { name: 'Later', values: S.prefs.prefs }).then((r) => { S.prefs.presets = r.presets; })")
    app.compare(12, 12.5)
    assert "u:Later" in app.ticked()
    app.render("u:Later", "natural")
    app.js("api('/api/pref-sets/delete', { path: 'Later' }).then((r) => { S.prefs.presets = r.presets; })")
    app.compare(12, 12.5)
    assert app.ticked() == ["natural"]


def test_compare_only_custom(app):
    app.js("customizeSound()")
    app.compare(12, 12.5)
    assert app.render("custom").startswith("Rendered your Custom settings.")


def test_changing_a_profile_value_switches_to_custom(app):
    """The sound settings can be changed while a profile is in use: the piece then uses Custom, starting from the
    profile's values with the change, and the profile itself stays as it was."""
    assert app.js("S.sound.set") == "defaults"
    app.page.click('nav.tabs button[data-tab="settings"]')
    before = app.js("JSON.stringify(S.prefs.presets.defaults)")
    air = app.page.locator(".sound-box .field", has_text="Air shelf").locator("input")
    assert air.is_enabled()
    air.fill("2.5")
    air.press("Tab")
    assert app.js("S.sound.set") == "custom"
    assert app.js("S.cfg.air_db") == 2.5 and app.js("S.sound.custom.air_db") == 2.5
    assert 'now uses Custom, starting from "My defaults"' in app.js("document.querySelector('#status').textContent")
    assert app.js("JSON.stringify(S.prefs.presets.defaults)") == before
    assert app.saved()["sound"]["set"] == "custom"


def test_repair_times_to_the_millisecond(app):
    """A repair's times can be typed to the millisecond, and show as they were typed; whole hundredths stay short."""
    app.regions(repairs=[(14.9, 15.1)])
    app.page.click('nav.tabs button[data-tab="repairs"]')
    start, end = app.page.locator("#tab-repairs input.time").all()[:2]
    start.fill("0:14.945")
    start.press("Tab")
    assert app.repairs == [[[14.945, 15.1]]]
    assert start.input_value() == "0:14.945" and end.input_value() == "0:15.10"


def test_hear_what_was_removed(app):
    """The button plays what the repairs and room reduction take out of the selection, and says how much it is raised."""
    app.regions(repairs=[(14.95, 15.05)])
    app.js("S.sel = [12, 18]; updateSel(); drawWave()")
    app.page.click("#btn-removed")
    app.page.wait_for_function("(document.querySelector('#player').getAttribute('src') || '').startsWith('/api/removed-clip')")
    assert "turned up" in app.page.locator("#sel-status").text_content()


def test_engineer_exports_start_unticked(app):
    """The float master and the cleaned WAV are there to tick, and not ticked to start with."""
    assert app.js("[...document.querySelectorAll('input[name=fmt]')].map((b) => b.value)") == \
        ["master", "cd", "mp3", "web", "master_float", "cleaned"]
    assert app.js("showFormats(null); chosenFormats()") == ["master", "cd", "mp3", "web"]
    assert "48 kHz" in app.page.locator("#fmt-master-float").text_content()


def test_show_more_noises(app):
    """Show more adds the next candidates to the list and the waveform, with their ranks."""
    app.js("S.a.more_candidates = S.a.noise_candidates.sort((a, b) => a.rank - b.rank).splice(1); renderNoises()")
    assert app.page.locator("#tab-noises tr").count() == 2            # the header and one candidate
    app.js("showTab('noises')")
    app.page.click("#btn-more-noises")
    assert app.page.locator("#tab-noises tr").count() == 1 + app.js("S.a.noise_candidates.length")
    assert app.js("S.a.noise_candidates.length") >= 2 and app.page.locator("#btn-more-noises").count() == 0


def test_adjust_a_repair_and_reset_it(app):
    """Changing a value under Adjust writes the repair's values into it (an aggressive one becomes adjusted, with
    Aggressive's values and its wider times); Reset puts the repair back as it was."""
    app.regions(repairs=[(14.95, 15.05)])
    app.js("S.cfg.repairs[0].preset = 'burst'; S.cfg.repairs[0].aggressive = true; showTab('repairs'); refresh()")
    app.page.click("#tab-repairs details.adjust summary")
    app.page.fill("#tab-repairs input[aria-label='Range to']", "6000")
    app.page.locator("#tab-repairs input[aria-label='Range to']").dispatch_event("change")
    r = app.js("S.cfg.repairs[0]")
    assert r["adjusted"] and not r.get("aggressive") and r["below_hz"] == 6000
    assert r["params"]["refmode"] == "min" and r["params"]["n"] == 4096 and r["params"]["lowcut"] == 20   # Aggressive's
    assert near(r["events"][0][0], 14.75, 0.001) and near(r["events"][0][1], 15.25, 0.001)
    assert "Adjust (changed)" in app.page.locator("#tab-repairs details.adjust summary").text_content()
    app.page.click("#tab-repairs button:has-text('Reset to burst')")
    r = app.js("S.cfg.repairs[0]")
    assert r.get("aggressive") and "adjusted" not in r and "below_hz" not in r and "params" not in r
    assert near(r["events"][0][0], 14.95, 0.001) and near(r["events"][0][1], 15.05, 0.001)


def test_repairs_are_numbered_in_time_order_on_cards_and_waveform(app):
    """Each repair has a number on its card and a tag on the waveform ("2+3" for the same span); repairs stay in time
    order after their times change; a card under the mouse lights up its region, and a click on a tag shows its card."""
    app.regions(repairs=[(20.0, 20.3), (14.9, 15.1)])
    app.js("repairAgain(0); showTab('noises'); refresh()")
    assert app.js("W.tags.map((t) => t.ris.map((r) => r + 1).join('+'))") == ["1+2", "3"]
    nums = app.page.locator("#tab-repairs .repair .rnum").all_text_contents()
    assert nums == ["1", "2", "3"]
    app.js("S.cfg.repairs[2].events[0] = [10, 10.2]; refresh()")      # moved before the others: now first
    assert app.repairs[0] == [[10, 10.2]] and app.js("W.tags[0].ris") == [0]
    app.js("showTab('repairs')")
    app.page.hover("#tab-repairs .repair[data-i='2']")
    assert app.js("S.hiRepair") == 2
    app.js("showTab('noises')")
    t = app.js("W.tags[1]")
    box = app.page.locator("#wave").bounding_box()
    app.page.mouse.click(box["x"] + (t["x0"] + t["x1"]) / 2, box["y"] + (t["y0"] + t["y1"]) / 2)
    assert app.js("document.querySelector('#tab-repairs').offsetParent !== null") and app.js("S.hiRepair") == 1


def test_repair_again_here(app):
    """Repair again here adds a second repair on the same span, right after the first, from the same preset and with
    nothing adjusted; its card says it runs on what the first left."""
    app.regions(repairs=[(14.95, 15.05), (20.9, 21.1)])
    app.js("S.cfg.repairs[0].preset = 'room_clamp'; S.cfg.repairs[0].aggressive = true; showTab('repairs'); refresh()")
    app.page.locator("#tab-repairs .repair").nth(0).locator("button:has-text('Repair again here')").click()
    reps = app.js("S.cfg.repairs")
    assert len(reps) == 3 and reps[1]["events"] == reps[0]["events"] and reps[1]["preset"] == "room_clamp"
    assert not reps[1].get("aggressive") and "params" not in reps[1] and reps[2]["events"][0][0] == 20.9
    cards = app.page.locator("#tab-repairs .repair")
    assert "on what it left" in cards.nth(1).text_content() and "on what it left" not in cards.nth(0).text_content()


def test_set_range_and_add_a_narrow_second_pass(app):
    """Set range to the noise sets Range from/to from where the noise stands out; Add a narrow second pass adds a repair
    on the same span in that range, comparing with the quieter side, after the first."""
    app.regions(repairs=[(14.95, 15.05)])
    app.js("S.cfg.repairs[0].preset = 'room_clamp'; showTab('repairs'); refresh()")
    app.page.click("#tab-repairs details.adjust summary")
    app.page.click("#tab-repairs button:has-text('Set range to the noise')")
    app.page.wait_for_selector("#tab-repairs p[role=status]:has-text('Found')")
    r = app.js("S.cfg.repairs[0]")
    assert r["adjusted"] and r["params"]["lowcut"] > 1000 and r["below_hz"] > 8000
    app.page.locator("#tab-repairs .repair").nth(0).locator("button:has-text('Add a narrow second pass')").click()
    app.page.wait_for_function("S.cfg.repairs.length === 2")
    two = app.js("S.cfg.repairs[1]")
    assert two["events"] == r["events"] and two["params"]["refmode"] == "min" and two["below_hz"] == r["below_hz"]
    second = app.page.locator("#tab-repairs .repair").nth(1).text_content()
    assert "on what it left" in second and "compares with the quieter side" in second and "Hz only" in second


def test_range_only_filters_before_and_after_to_the_range(app):
    """Range only appears on a repair limited to part of the range; ticking it plays Before with only that range left
    in (high- and low-passes after any EQ), and the filters go when another sound plays."""
    app.regions(repairs=[(14.95, 15.05)])
    app.js("S.cfg.repairs[0].preset = 'room_clamp'; showTab('repairs'); refresh()")
    assert app.page.locator("#tab-repairs input[aria-label='Range only']").count() == 0   # a full-range preset
    app.js("adjustRepairTo(0, {lowcut: 640, below_hz: 806}); renderRepairs()")
    box = app.page.locator("#tab-repairs input[aria-label='Range only']")
    assert "640–806 Hz" in app.page.locator("#tab-repairs label:has(input[aria-label='Range only'])").text_content()
    box.check()
    app.page.wait_for_function("S.ab && S.ab.which === 'before'")
    assert app.js("rangeSections(48000).length") == 4
    app.js("S.ab = null")
    assert app.js("rangeSections(48000).length") == 0


def test_set_range_gives_no_guess_and_advice_when_nothing_stands_out(app):
    """On a span with only music in it, Set range to the noise leaves Range alone and says how to try again."""
    app.regions(repairs=[(8.0, 8.6)])
    app.js("S.cfg.repairs[0].preset = 'room_clamp'; showTab('repairs'); refresh()")
    app.page.click("#tab-repairs details.adjust summary")
    app.page.click("#tab-repairs button:has-text('Set range to the noise')")
    note = app.page.wait_for_selector("#tab-repairs p[role=status]:has-text('No guess')").text_content()
    assert "0.60 s long" in note and "by hand" in note
    assert not app.js("S.cfg.repairs[0].adjusted")
    app.page.click("#tab-repairs button:has-text('Add a narrow second pass')")
    app.page.wait_for_selector("#tab-repairs p[role=status]:has-text('No guess')")
    assert app.js("S.cfg.repairs.length") == 1


def test_save_a_repair_preset_use_it_propose_and_delete(app, monkeypatch):
    """Save as repair preset keeps an adjusted repair's values under a name; the repair then uses it, and so can a new
    one. Propose to Hallnotes opens a filled-in issue. Deleting the preset in Defaults leaves the repairs' values."""
    import webbrowser
    from urllib.parse import urlparse, parse_qs
    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    app.page.on("dialog", lambda d: d.accept())
    app.regions(repairs=[(14.95, 15.05)])
    app.js("showTab('repairs')")
    app.page.click("#tab-repairs details.adjust summary")
    app.page.fill("#tab-repairs input[aria-label='Range to']", "6000")
    app.page.locator("#tab-repairs input[aria-label='Range to']").dispatch_event("change")
    app.page.click("#tab-repairs button:has-text('Save as repair preset')")
    app.page.fill("#tab-repairs input[aria-label='Preset name']", "Page turn")
    app.page.fill("#tab-repairs input[aria-label=\"What it's for\"]", "rustle above 4 kHz")
    app.page.click("#tab-repairs button:has-text('Save preset')")
    app.page.wait_for_function("S.cfg.repairs[0].saved === 'Page turn'")
    r = app.js("S.cfg.repairs[0]")
    assert not r.get("adjusted") and r["below_hz"] == 6000 and r["preset"] == "burst"
    assert app.js("S.repairSaved['Page turn'].about") == "rustle above 4 kHz"
    assert 'Your preset "Page turn": rustle above 4 kHz, based on burst' in app.page.inner_text("#tab-repairs .repair")
    assert app.js("fetch('/api/info').then((r) => r.json()).then((i) => Object.keys(i.repair_saved))") == ["Page turn"]
    app.js("addRepair(20, 20.1, 'u:Page turn')")
    s = app.js("S.cfg.repairs.find((x) => x.events[0][0] === 20)")
    assert s["saved"] == "Page turn" and s["params"] == r["params"] and s["below_hz"] == 6000
    app.js("showTab('repairs')")
    app.page.locator("#tab-repairs button:has-text('Propose to Hallnotes')").first.click()
    app.page.wait_for_function("document.querySelector('.adjust-out p')")
    q = parse_qs(urlparse(opened[0]).query)
    assert q["template"] == ["repair-preset.yml"] and q["name"] == ["Page turn"] and q["base"] == ["burst"]
    assert json.loads(q["values"][0])["below_hz"] == 6000 and " Hz: " in q["verify"][0]
    app.js("openPrefs()")
    app.page.click("#prefs-dlg .repair-presets button:has-text('Delete')")
    app.page.wait_for_function("Object.keys(S.repairSaved).length === 0")
    app.js("document.querySelector('#prefs-dlg').close()")
    assert app.js("S.cfg.repairs[0].params")["lowcut"] == r["params"]["lowcut"]
    assert "Page turn" in app.page.inner_text("#tab-repairs select")   # still named on the repairs made with it


def test_eq_tab_live_listening_and_reset(app):
    import numpy as np
    """The EQ tab: the low cut and bands change the piece's settings (gains kept to -6..+6 dB), outside the sound
    profile; the curve and live filters use the formulas the render uses; a variant made with the same EQ needs no live
    filter; Bypass plays none; Reset to flat takes it all back."""
    from scipy.signal import sosfreqz
    from hallnotes.dsp import master as M
    app.js("showTab('eq')")
    app.page.select_option("#tab-eq select[aria-label='Low cut']", "40")
    fader = "#tab-eq input[aria-label='High gain']"
    app.page.fill(fader, "6")
    app.page.locator(fader).dispatch_event("change")
    c = app.js("S.cfg")
    assert c["low_cut_hz"] == 40 and [b["gain_db"] for b in c["eq"]] == [0, 0, 0, 0, 6]
    assert app.page.locator("#tab-eq .eq-fader").count() == 5
    app.page.locator("#tab-eq input[aria-label='Low mid gain']").dblclick()      # a double-click: back to 0
    assert app.js("S.cfg.eq[1].gain_db") == 0
    hz = "#tab-eq input[aria-label='Middle frequency']"
    app.page.fill(hz, "1200")
    app.page.locator(hz).dispatch_event("change")
    assert app.js("S.cfg.eq[2].hz") == 1200
    app.page.fill(hz, "1000")
    app.page.locator(hz).dispatch_event("change")
    assert "low cut 40 Hz" in app.js("summary(S.cfg)") and "EQ high +6" in app.js("summary(S.cfg)")
    assert "eq" not in app.js("Object.keys(soundOf(S.cfg))") and "low_cut_hz" not in app.js("Object.keys(soundOf(S.cfg))")
    assert app.page.locator("#eq-curve").count() == 1
    assert "Shaded behind the curve" in app.page.inner_text("#tab-eq")      # the music's spectrum is drawn
    # the page's filters are the render's: same response at a few frequencies
    f = [30.0, 100.0, 1000.0, 6000.0, 15000.0]
    js = app.js(f"(() => {{ const s = eqSections(48000, S.cfg); return {f}.map((x) => eqGainDb(s, x, 48000)); }})()")
    _, h = sosfreqz(M.eq_sos(48000, 40, c["eq"]), worN=np.array(f), fs=48000)
    assert np.allclose(js, 20 * np.log10(np.abs(h)), atol=1e-6)
    assert app.js("liveSections(48000).sections.length") == 2       # the original: low cut and the high band
    assert app.js("eqLevelDb(liveSections(48000).sections, 48000)") > 0.5   # turned down by what it adds
    app.js("S.variants = [{ label: 'A', cfg: clone(S.cfg) }]; S.active = 0")
    assert app.js("liveSections(48000).sections.length") == 0       # a variant with this EQ already has it
    app.js("S.variants[0].cfg.eq[4].gain_db = 2; S.variants[0].cfg.low_cut_hz = 60")
    assert app.js("liveSections(48000).sections.length") == 3       # +6 played, its +2 undone, our low cut
    assert "60 Hz low cut" in app.js("liveSections(48000).note")
    app.js("S.active = -1; S.variants = []; renderVariants(); renderEq()")
    app.page.click("#eq-bypass")
    assert app.js("S.eqBypass") and app.js("liveSections(48000).sections.length") == 0
    app.page.click("#eq-bypass")
    app.page.click("#tab-eq button:text-is('Reset to flat')")
    c = app.js("S.cfg")
    assert c["low_cut_hz"] is None and c["eq"] == [] and app.js("isFlatEq(S.cfg)")
    assert app.page.is_disabled("#tab-eq button:text-is('Reset to flat')")
    old = app.js("eqBands({ tone_high_db: 2 })")       # a project from 0.6.6: its 3 bands, on the five faders
    assert [b["hz"] for b in old] == [150, 300, 1000, 3000, 5000] and old[4]["gain_db"] == 2
    assert old[2]["q"] == 0.7 and [b["gain_db"] for b in old[:4]] == [0] * 4
    three = [{"type": "low_shelf", "hz": 150, "gain_db": -2}, {"type": "bell", "hz": 1000, "gain_db": 1.5}]
    s = app.js(f"(() => {{ const f = [40, 150, 1000, 8000]; const a = eqSections(48000, {{ eq: {three} }}); "
               f"const b = fitBands({three}).filter((x) => x.gain_db).map((x) => bandSection(48000, x)); "
               f"return f.map((x) => eqGainDb(a, x, 48000) - eqGainDb(b, x, 48000)); }})()")
    assert np.allclose(s, 0, atol=1e-9)                # fitted onto the faders, it sounds the same
    app.js("S.variants = [{ label: 'A', cfg: { eq: " + str(three).replace("'", '"') + " } }]; S.active = 0; S.cfg.eq = clone(S.variants[0].cfg.eq)")
    assert app.js("liveSections(48000).sections.length") == 0    # an older variant with the same EQ: nothing to add


def test_spectrogram_lane_follows_the_view_and_can_be_hidden(app):
    """The lane under the waveform shows the part in view, follows a zoom, and hiding it is remembered."""
    p = app.page
    assert p.locator("#spec-lane").is_visible()
    p.wait_for_function("LANE.imgView && Math.abs(LANE.imgView[1] - S.view[1]) < 1e-3")
    app.js("setView(14, 16)")
    p.wait_for_function("LANE.imgView && Math.abs(LANE.imgView[0] - 14) < 1e-3 && Math.abs(LANE.imgView[1] - 16) < 1e-3")
    assert app.js("LANE.img.naturalWidth") > 100
    box = p.locator("#spec-lane").bounding_box()
    wave = p.locator("#wave").bounding_box()
    assert abs(box["x"] - wave["x"]) < 1 and abs(box["width"] - wave["width"]) < 1   # lined up with the waveform
    p.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    assert app.js("LANE.hover !== null")
    p.uncheck("#spec-toggle")
    assert not p.locator("#spec-lane").is_visible()
    p.wait_for_function("S.ui.hide_spectrogram === true")
    app.open()                                         # remembered for next time
    assert not p.locator("#spec-lane").is_visible()
    assert not p.locator("#spec-toggle").is_checked()
    p.check("#spec-toggle")
    p.wait_for_function("S.ui.hide_spectrogram === false")


def test_box_on_the_spectrogram_makes_a_repair_and_its_edges_drag(app):
    """Dragging a box on the spectrogram selects its time span and pitch range; Repair this box adds a Room clamp
    repair with that Range; its top edge drags on the spectrogram; a click clears a drawn box."""
    p = app.page
    app.js("setView(14, 16)")
    lane = p.locator("#spec-lane").bounding_box()
    at = lambda t, hz: (lane["x"] + app.js(f"timeToX({t}, LANE.cv.clientWidth)"),
                        lane["y"] + app.js(f"hzToY({hz}, LANE.cv.clientHeight)"))
    def drag(a, b):
        p.mouse.move(*a); p.mouse.down(); p.mouse.move((a[0] + b[0]) / 2, (a[1] + b[1]) / 2); p.mouse.move(*b); p.mouse.up()

    drag(at(14.3, 4000), at(14.9, 1000))
    box = app.js("laneBox()")
    assert box and abs(box["t0"] - 14.3) < 0.02 and abs(box["t1"] - 14.9) < 0.02
    assert abs(box["lo"] / 1000 - 1) < 0.06 and abs(box["hi"] / 4000 - 1) < 0.06
    assert p.locator("#btn-repair").inner_text() == "Repair this box"
    assert "kHz" in p.locator("#selinfo").inner_text()

    n = app.js("(S.cfg.repairs || []).length")
    p.click("#btn-repair")
    reps = app.js("S.cfg.repairs")
    assert len(reps) == n + 1
    r = next(r for r in reps if abs(r["events"][0][0] - box["t0"]) < 0.002)
    assert r["preset"] == "room_clamp" and r["adjusted"]
    assert r["params"]["lowcut"] == box["lo"] and r["below_hz"] == box["hi"]
    assert app.js("laneBox()") is None and p.locator("#btn-repair").inner_text() == "Add repair here"
    i = reps.index(r)
    lo, hi = r["params"]["lowcut"], r["below_hz"]
    app.js(f"chooseRepairPreset(S.cfg.repairs[{i}], {i}, 'cough_fill')")   # another recipe keeps the box's Range
    r = app.js(f"S.cfg.repairs[{i}]")
    assert r["preset"] == "cough_fill" and r["params"]["lowcut"] == lo and r["below_hz"] == hi
    app.js(f"chooseRepairPreset(S.cfg.repairs[{i}], {i}, 'room_clamp')")
    r = app.js(f"S.cfg.repairs[{i}]")

    p.wait_for_function(f"LANE.boxes.some((b) => b.ri === {i} && b.ranged)")
    top = at(14.6, r["below_hz"])
    drag(top, at(14.6, 3000))                          # the top edge down to 3 kHz
    r2 = app.js(f"S.cfg.repairs[{i}]")
    assert abs(r2["below_hz"] / 3000 - 1) < 0.06 and r2["params"]["lowcut"] == box["lo"]

    tag = app.js(f"LANE.tags.find((t) => t.ris.includes({i}))")
    p.mouse.click(lane["x"] + tag["x0"] + 3, lane["y"] + tag["y0"] + 7)   # its number opens its card
    assert app.js("S.hiRepair") == i

    drag(at(15.3, 8000), at(15.7, 2000))
    assert app.js("laneBox()") is not None
    p.mouse.click(*at(15.5, 500))                      # a click clears it
    assert app.js("laneBox()") is None


def test_a_short_selection_is_widened_to_hear_it(app):
    """A selection under a second (a box around a beep) is widened to one second around its middle for Hear what was
    removed, instead of the server refusing it for being under 0.2 s."""
    p = app.page
    app.js("S.sel = [15.0, 15.15]; updateSel(); drawWave()")
    assert app.js("listenSpan(S.sel)") == [15.075 - 0.5, 15.075 + 0.5]
    assert app.js("listenSpan([0.05, 0.2])") == [0, 1]   # kept inside the recording
    p.click("#btn-removed")
    p.wait_for_function("S.clip && S.clip.a > 14")       # the removed clip, not the whole recording's player
    assert abs(app.js("S.clip.a") - 14.575) < 0.01 and abs(app.js("S.clip.b") - 15.575) < 0.01


def test_stereo_waveform_is_a_remembered_tickbox(app):
    """Stereo shows the waveform's two channels (left above, right below), is off at first and is remembered."""
    p = app.page
    assert not p.locator("#stereo-toggle").is_checked() and not p.locator("#stereo-toggle").is_disabled()
    assert not app.js("stereoShown()")
    p.check("#stereo-toggle")
    p.wait_for_function("S.ui.stereo_wave === true")
    assert app.js("stereoShown()")
    app.js("setView(14, 16)")                          # the zoomed-in data has both channels too
    p.wait_for_function("S.detail && S.detail.ch && S.detail.ch.length === 2")
    app.open()
    assert p.locator("#stereo-toggle").is_checked() and app.js("stereoShown()")
    p.uncheck("#stereo-toggle")
    p.wait_for_function("S.ui.stereo_wave === false")


def test_a_new_repair_is_shown_at_the_top_of_the_repairs_tab(app):
    """Adding a repair opens the Repairs tab with the new card at the top of the panel and lit up."""
    p = app.page
    for t in (3, 8, 12, 20, 25, 30):                   # enough repairs that the panel has to scroll
        app.js(f"addRepair({t}, {t + 0.3}, 'burst')")
    app.js("S.sel = [27.0, 27.4]; updateSel(); drawWave()")
    p.click("#btn-repair")
    i = app.js("S.cfg.repairs.findIndex((r) => r.events[0][0] === 27)")
    assert app.js("S.hiRepair") == i and i == 5
    card = p.locator(f'#tab-repairs .repair[data-i="{i}"]').bounding_box()
    tabs = p.locator(".right .tabs").bounding_box()
    assert 0 <= card["y"] - (tabs["y"] + tabs["height"]) < 20   # just under the tabs


def test_undo_and_redo_take_back_and_put_back_changes(app):
    """⌘Z / Ctrl+Z and the Undo button take back a change to the piece and Redo puts it back; quick changes of one
    kind are one step, and a new recording starts with no history."""
    p = app.page
    assert p.locator("#btn-undo").is_disabled() and p.locator("#btn-redo").is_disabled()
    before = app.js("S.cfg.reverb_wet_db")
    app.js("S.cfg.reverb_wet_db = -8; markDirty()")
    for db in (-7.5, -7, -6.5):                        # a slider being dragged: one step
        app.js(f"S.cfg.reverb_wet_db = {db}; markDirty()")
    assert "Reverb changed" in p.locator("#btn-undo").get_attribute("title")
    p.locator("body").press("Control+z")
    assert app.js("S.cfg.reverb_wet_db") == before
    assert "Undid: Reverb changed" in p.locator("#status").text_content()
    p.click("#btn-redo")
    assert app.js("S.cfg.reverb_wet_db") == -6.5
    n = app.js("S.cfg.repairs.length")
    app.js("addRepair(12, 12.3, 'click')")
    assert app.js("S.cfg.repairs.length") == n + 1
    assert "click repair added" in p.locator("#btn-undo").get_attribute("title")
    p.click("#btn-undo")
    assert app.js("S.cfg.repairs.length") == n
    assert not p.locator("#btn-redo").is_disabled()
    app.js("S.cfg.air_db = 2; markDirty()")           # a new change clears what could be redone
    assert p.locator("#btn-redo").is_disabled()
    app.open()                                         # opening a recording starts a new history
    assert p.locator("#btn-undo").is_disabled() and p.locator("#btn-redo").is_disabled()


def test_choosing_a_hall(app):
    """Settings > Hall lists the four halls with their decay times and starts on the suggested one; choosing another is
    saved for the piece without turning the sound profile into Custom. The decay time is the hall's own until
    'override' is ticked: then a box starts from the hall's own decay, and unticking clears it again."""
    app.page.click('nav.tabs button[data-tab="settings"]')
    box = app.page.locator(".sound-box .field", has=app.page.locator("option[value=church]"))
    hall = box.locator("select")
    assert hall.locator("option").all_text_contents() == ["Small hall (1.4 s)", "Concert hall (2 s)", "Large hall (2.6 s)",
                                                          "Church (3.5 s)"]
    assert hall.input_value() == app.js("S.cfg.reverb_hall")
    assert app.js("S.recs.find((r) => r.id === 'hall').value") == app.js("S.cfg.reverb_hall")
    hall.select_option("church")
    assert app.js("S.cfg.reverb_hall") == "church" and app.js("S.sound.set") == "defaults"
    assert app.saved()["settings"]["reverb_hall"] == "church"
    override = app.page.locator(".sound-box label.chk", has_text="override the hall's decay time")
    assert app.page.locator(".sound-box input[type=number][step='0.1']").count() == 0 or app.js("S.cfg.reverb_rt60") is None
    assert not override.locator("input").is_checked()
    override.locator("input").check()
    assert app.js("S.cfg.reverb_rt60") == 3.5
    rt = app.page.locator(".sound-box .field", has_text="decay (RT60)").locator("input")
    assert rt.input_value() == "3.5"
    rt.fill("2.8"); rt.dispatch_event("change")
    assert app.js("S.cfg.reverb_rt60") == 2.8 and app.saved()["settings"]["reverb_rt60"] == 2.8
    app.page.locator(".sound-box label.chk", has_text="override the hall's decay time").locator("input").uncheck()
    assert app.js("S.cfg.reverb_rt60") is None
    assert app.page.locator(".sound-box .field", has_text="decay (RT60)").count() == 0


def test_compare_halls_renders_each_hall_and_names_it(app):
    """Compare halls renders the selection once per hall, at each hall's own decay; each variant names its hall, and
    'use this hall' sets only the piece's Hall."""
    app.js("S.cfg.reverb_rt60 = 1.8; S.cfg.reverb_wet_db = -12; markDirty()")
    app.js("S.sel = [12, 13]; updateSel(); drawWave()")
    app.page.click("#btn-halls")
    app.page.wait_for_function("S.variants.filter((v) => v.hall).length === 4", timeout=240000)
    rows = app.js("S.variants.filter((v) => v.hall).map((v) => [v.hall, v.sum, v.cfg.reverb_rt60])")
    assert [r[0] for r in rows] == ["small", "concert", "large", "church"]
    assert all(r[2] is None for r in rows)                                   # each at its own decay time
    assert "reverb -12 Church" in rows[3][1] and "1.8 s" not in rows[3][1]
    assert [r[1].split(":")[0] for r in rows] == ["Small hall, 1.4 s", "Concert hall, 2 s", "Large hall, 2.6 s", "Church, 3.5 s"]
    app.page.screenshot(path=os.environ["HALL_SHOT"]) if os.environ.get("HALL_SHOT") else None
    app.page.wait_for_function("document.querySelector('#sel-status').textContent.includes('Rendered the 4 halls')")
    assert "not your RT60 of 1.8 s" in app.js("document.querySelector('#sel-status').textContent")
    app.page.locator(".variant", has_text="Church").get_by_text("use this hall").click()
    assert app.js("S.cfg.reverb_hall") == "church" and app.js("S.cfg.reverb_rt60") is None
    assert app.saved()["settings"]["reverb_hall"] == "church"


def test_a_variant_names_its_hall_and_own_decay(app):
    app.js("S.cfg.reverb_hall = 'large'; S.cfg.reverb_rt60 = 2.2; S.cfg.reverb_wet_db = -12")
    assert "reverb -12 Large hall 2.2 s" in app.js("summary(S.cfg)")
    app.js("S.cfg.reverb_hall = null; S.cfg.reverb_rt60 = null")
    assert "reverb -12 Concert hall" in app.js("summary(S.cfg)")
    app.js("S.cfg.reverb_wet_db = null")
    assert "no reverb" in app.js("summary(S.cfg)") and "hall" not in app.js("summary(S.cfg)")


METER_CHECK = """async ([kind]) => {
  const sr = 48000, n = sr * 4, ctx = new OfflineAudioContext(2, n, sr);
  await ctx.audioWorklet.addModule("meter-worklet.js");
  const buf = ctx.createBuffer(2, n, sr);
  for (let c = 0; c < 2; c++) {
    const d = buf.getChannelData(c);
    for (let i = 0; i < n; i++)
      d[i] = kind === "1k" ? 0.1 * Math.sin(2 * Math.PI * 1000 * i / sr)        // -20 dBFS peak, 1 kHz
                           : 0.5 * Math.sin(2 * Math.PI * (sr / 4) * i / sr + Math.PI / 4);   // samples at 0.354, peak 0.5
  }
  const src = ctx.createBufferSource(); src.buffer = buf;
  const node = new AudioWorkletNode(ctx, "hallnotes-meter", { numberOfOutputs: 0 });
  const got = []; node.port.onmessage = (e) => got.push(e.data);
  src.connect(node); src.start();
  await ctx.startRendering();
  await new Promise((r) => setTimeout(r, 300));
  const last = got[got.length - 1];
  return { lufs: last.lufs, tp: Math.max(...got.map((m) => Math.max(...m.tp))), n: got.length };
}"""


def test_meter_measures_known_signals(app):
    """The live meter's numbers on signals whose answers are known: a 1 kHz sine at -20 dBFS on both channels is
    -20.0 LUFS (BS.1770) and -20 dBTP; a sine at a quarter of the sample rate with its samples at 45 degrees has sample
    peaks 3 dB below its true peak of -6 dBTP, which the 4x interpolation must find."""
    one_k = app.page.evaluate(METER_CHECK, ["1k"])
    assert one_k["n"] >= 30
    assert abs(one_k["lufs"] - -20.0) < 0.1
    assert abs(one_k["tp"] - -20.0) < 0.1
    quarter = app.page.evaluate(METER_CHECK, ["quarter"])
    assert abs(quarter["tp"] - -6.02) < 0.5


def test_meters_show_while_playing(app):
    assert app.js("document.querySelector('#meters').hidden")
    app.page.click("#variants .variant .play")
    app.page.wait_for_function("METER.last && Number.isFinite(METER.last.lufs)", timeout=20000)
    text = app.js("document.querySelector('#meters').textContent")
    assert "LUFS" in text and "target" in text and "highest" in text
    assert app.js("METER.held.length") >= 1
    app.pause()
    app.page.wait_for_function("document.querySelector('#meters').classList.contains('paused')")
    app.page.click("#meters .meter-row:nth-child(2)")       # clicking the peaks resets the highest
    assert app.js("METER.held.length") == 0
    assert "highest −∞ dBTP" in app.js("document.querySelector('#meters').textContent")


# ---------- the live EQ in the audio thread ----------
EQ_CHECK = """async () => {
  const sr = 48000, n = sr, mk = () => new OfflineAudioContext(2, n, sr);
  const secs = [shelfSection(sr, 100, 4, false, 0.7), bellSection(sr, 300, -3, 1), bellSection(sr, 3000, 2.5, 1),
                shelfSection(sr, 8000, -2, true, 0.7), lowCutSection(sr, 60)];
  const noise = (ctx) => { const b = ctx.createBuffer(2, n, sr); let x = 1;
    for (let c = 0; c < 2; c++) { const d = b.getChannelData(c);
      for (let i = 0; i < n; i++) { x = (x * 16807) % 2147483647; d[i] = (x / 2147483647 - 0.5) * 0.5; } }
    const s = ctx.createBufferSource(); s.buffer = b; return s; };
  const a = mk(); await a.audioWorklet.addModule("eq-worklet.js");
  const w = new AudioWorkletNode(a, "hallnotes-eq"); w.port.postMessage(secs);
  await new Promise((r) => setTimeout(r, 100));
  const sa = noise(a); sa.connect(w); w.connect(a.destination); sa.start();
  const b = mk(), sb = noise(b);
  const chain = secs.map(([b0, b1, b2, , a1, a2]) => b.createIIRFilter([b0, b1, b2], [1, a1, a2]));
  [sb, ...chain, b.destination].reduce((p, q) => (p.connect(q), q)); sb.start();
  const [ra, rb] = [await a.startRendering(), await b.startRendering()];
  let diff = 0, peak = 0;
  for (let c = 0; c < 2; c++) { const x = ra.getChannelData(c), y = rb.getChannelData(c);
    for (let i = 0; i < n; i++) { diff = Math.max(diff, Math.abs(x[i] - y[i])); peak = Math.max(peak, Math.abs(y[i])); } }
  return { diff, peak };
}"""


def test_eq_worklet_matches_the_iir_filters(app):
    """The audio-thread EQ gives the same sound as Web Audio's own IIR filters with the same sections (well below the
    16-bit step, 3e-5), so moving the filters there changes nothing you hear."""
    r = app.page.evaluate(EQ_CHECK)
    assert r["peak"] > 0.1
    assert r["diff"] < 1e-5


def test_moving_a_fader_while_playing_keeps_the_chain(app):
    """Faders moved while something plays send the worklet new filters; the chain itself (its nodes) stays."""
    app.page.click("#variants .variant .play")
    app.page.wait_for_function("LIVE.eq && METER.node && performance.now() - METER.heard < 1000", timeout=20000)
    app.js("window._eq = LIVE.eq; window._src = LIVE.src")
    for g in (1, 2, 3, -2, 0.5):
        app.js(f"setBand(1, 'gain_db', {g}, false)")
    assert app.js("LIVE.eq === window._eq && LIVE.src === window._src && LIVE.nodes.length === 0")
    assert app.js("!document.querySelector('#player').paused")
    app.pause()


# ---------- when the speakers or earphones change ----------
REBUILT = "LIVE.ctx && LIVE.ctx !== window._oldCtx && !LIVE.rebuilding"
SOUNDING = "!document.querySelector('#player').paused && METER.node && performance.now() - METER.heard < 1000"


def test_sound_follows_a_change_of_output(app):
    """A paused chain is woken; a change of output (devicechange) or the Reconnect button builds a new chain on a new
    player holding the same sound, which carries on playing, with its listeners (the meters) set up again."""
    app.page.click("#variants .variant .play")
    app.page.wait_for_function(SOUNDING, timeout=20000)
    assert app.js("!document.querySelector('#audio-reconnect').hidden")
    app.js("LIVE.ctx.suspend()")                                        # paused by the system: woken, not rebuilt
    app.page.wait_for_function("LIVE.ctx.state === 'running'", timeout=10000)
    src = app.js("(() => { window._oldPlayer = document.querySelector('#player'); window._oldCtx = LIVE.ctx;"
                 " return window._oldPlayer.getAttribute('src'); })()")
    app.js("navigator.mediaDevices.dispatchEvent(new Event('devicechange'))")
    app.page.wait_for_function(REBUILT, timeout=10000)
    assert app.js("document.querySelector('#player') !== window._oldPlayer")
    assert app.js("document.querySelector('#player').getAttribute('src')") == src
    assert app.js("window._oldCtx.state") == "closed"
    app.page.wait_for_function(SOUNDING, timeout=20000)                 # still playing, through the new chain
    app.pause()
    app.page.wait_for_function("document.querySelector('#meters').classList.contains('paused')")
    app.js("window._oldCtx = LIVE.ctx")
    app.page.click("#audio-reconnect")
    app.page.wait_for_function(REBUILT, timeout=10000)
    assert app.js("document.querySelector('#player').paused")           # it was paused: it stays paused


# ---------- suggestions new or changed since the project was saved ----------
def test_use_the_new_suggestions(app):
    """A suggestion whose rule changed, and one new since the project was saved, are offered together; your own
    value isn't. The project records the suggestions it has taken."""
    assert app.js("Object.keys(newSuggestions()).length") == 0          # a new project starts up to date
    ids = app.js("""(() => { const rs = S.recs.filter((r) => r.setting && r.level === 'suggest' && r.setting !== 'target_lufs');
      const [a, b, c] = rs;
      S.taken[a.id] = 'older'; S.cfg[a.setting] = 'older';               // you have the old suggestion: changed
      delete S.taken[b.id]; S.applied.delete(b.id); S.cfg[b.setting] = null;   // never seen: new
      S.cfg[c.setting] = 'mine';                                          // set yourself: left alone
      refresh(); return [a.id, b.id, c.id, a.setting, b.setting, c.setting]; })()""")
    a, b, c, sa, sb, sc = ids
    assert app.page.inner_text("#btn-new-suggestions") == "Use the new suggestions (2)"
    assert "it was older" in app.page.inner_text("#tab-recs")
    app.page.click("#btn-new-suggestions")
    assert app.js("Object.keys(newSuggestions()).length") == 0
    assert app.js(f"same(S.cfg['{sa}'], S.recs.find((r) => r.id === '{a}').value)")
    assert app.js(f"same(S.cfg['{sb}'], S.recs.find((r) => r.id === '{b}').value)")
    assert app.js(f"S.cfg['{sc}']") == "mine"
    assert app.page.query_selector("#btn-new-suggestions") is None
    assert b in app.saved()["suggestions"]


def test_live_chain_is_kept_when_the_sound_changes(app):
    """The live audio chain runs at the recording's rate and isn't rebuilt when another sound loads or the EQ changes
    (a rebuild while playing can be heard as a rise in speed and pitch): the EQ's worklet takes the new filters."""
    app.page.click("#variants .variant .play")
    app.page.wait_for_function("LIVE.ctx && LIVE.eq && LIVE.key !== null", timeout=20000)
    assert app.js("LIVE.ctx.sampleRate") == app.js("S.a.sr")
    app.js("window._eq = LIVE.eq; window._key = LIVE.key")
    app.js("liveEq(); document.querySelector('#player').dispatchEvent(new Event('loadstart'))")
    assert app.js("LIVE.eq === window._eq && LIVE.key === window._key")
    app.js("S.cfg.low_cut_hz = 60; liveEq()")
    assert app.js("LIVE.key !== window._key && LIVE.eq === window._eq && LIVE.nodes.length === 0")
    app.js("S.cfg.low_cut_hz = null; liveEq()")
    assert app.js("LIVE.key === window._key")
    app.pause()


def test_repair_as_sniff_from_the_noises_list(app):
    """A noise labelled sniff or breath has Repair as sniff, which adds a Sniff or breath repair reaching 0.4 s past
    its start; other noises don't have the button. An analysis from before suggestions (no "suggest") does the same."""
    for js in ("delete c.suggest", "c.suggest = i ? { preset: null, why: 'no preset' } : { preset: 'sniff', why: 'a hiss' }"):
        app.js("S.cfg.repairs = []; S.a.noise_candidates.forEach((c, i) => { c.guess = i ? 'burst or click' : 'sniff or breath'; "
               + js + "; }); renderNoises(); showTab('noises')")
        assert app.page.locator("#tab-noises button:has-text('Repair as sniff')").count() == 1
        c = app.js("S.a.noise_candidates[0]")
        app.page.click("#tab-noises button:has-text('Repair as sniff')")
        r = app.js("S.cfg.repairs[0]")
        assert r["preset"] == "sniff"
        assert near(r["events"][0][0], c["t0"] - 0.05, 0.002) and near(r["events"][0][1], max(c["t1"] + 0.05, c["t0"] + 0.4), 0.002)


def test_suggested_preset_from_the_noises_list(app):
    """Each listed noise has a Repair as button for its suggested preset, giving the reason when the mouse is over it,
    which adds that repair over the noise and 0.05 s each side; a noise with no suggestion says so, with the reason."""
    app.js("S.cfg.repairs = []; S.a.noise_candidates.forEach((c, i) => c.suggest = i ? { preset: null, why: 'may be a note' } :"
           " { preset: 'cough_fill', why: 'tried on this noise' }); renderNoises(); showTab('noises')")
    b = app.page.locator("#tab-noises button:has-text('Repair as cough')")
    assert b.count() == 1 and "tried on this noise" in b.get_attribute("title")
    n = app.js("S.a.noise_candidates.length")
    assert app.page.locator("#tab-noises .no-suggest").count() == n - 1
    assert app.page.locator("#tab-noises .no-suggest").first.get_attribute("title") == "may be a note"
    c = app.js("S.a.noise_candidates[0]")
    b.click()
    r = app.js("S.cfg.repairs[0]")
    assert r["preset"] == "cough_fill"
    assert near(r["events"][0][0], c["t0"] - 0.05, 0.002) and near(r["events"][0][1], c["t1"] + 0.05, 0.002)


def test_fresh_player_keeps_place_and_chain(app):
    """freshPlayer (used in WebKit after a jump, so its leftover sound isn't played) swaps in a new player at the same
    place, still playing, plugged into the same chain: the meter keeps hearing it."""
    app.js("playFrom(20)")
    app.page.wait_for_function("!$('#player').paused && $('#player').currentTime > 20.2", timeout=20000)
    app.js("window._old = $('#player'); window._ctx = LIVE.ctx; freshPlayer()")
    app.page.wait_for_function("$('#player') !== window._old && !LIVE.rebuilding && !$('#player').paused", timeout=20000)
    assert app.js("LIVE.ctx === window._ctx && $('#player').currentTime >= 20")
    app.js("window._heard = METER.heard")
    app.page.wait_for_function("METER.heard > window._heard", timeout=5000)
    app.pause()


def test_click_a_noise_triangle(app):
    """Pressing a noise's triangle at the top of the waveform plays that noise, even zoomed out and with the mouse
    moving a little; a press elsewhere that moves a few pixels is still a click, which selects 20 s."""
    app.js("S.view = [0, S.a.duration]; S.hlCand = null; drawWave()")
    c = app.js("S.a.noise_candidates[0]")
    box = app.page.locator("#wave").bounding_box()
    x = box["x"] + app.js(f"timeToX({(c['t0'] + c['t1']) / 2})")
    app.page.mouse.move(x + 3, box["y"] + 6)
    app.page.mouse.down(); app.page.mouse.move(x + 5, box["y"] + 7); app.page.mouse.up()
    assert app.js("S.hlCand && S.hlCand.t0") == c["t0"]
    assert app.js("S.tab") == "noises" and app.page.locator("#tab-noises tr.hl").count() == 1
    app.pause()
    far = box["x"] + app.js("timeToX(2.0)")
    app.page.mouse.move(far, box["y"] + box["height"] / 2)
    app.page.mouse.down(); app.page.mouse.move(far + 2, box["y"] + box["height"] / 2); app.page.mouse.up()
    sel = app.js("S.sel")
    assert sel and near(sel[1] - sel[0], 20, 0.5)


def test_find_more_like_this(app):
    """Find more like this lists noises shaped like the repaired one under its card; Repair the same way copies the
    repair (preset, Range, adjustments) onto one, with the same margins, and it then drops out of the list."""
    app.js("S.cfg.repairs = [{ preset: 'click', events: [[14.9, 15.1]], enabled: true, below_hz: 9000, adjusted: true }]; refresh(); showTab('repairs')")
    app.page.click("#tab-repairs .repair button:has-text('Find more like this')")
    app.page.wait_for_selector("#tab-repairs .similar", timeout=60000)
    app.js("S.similar.set(S.cfg.repairs[0], { ref: [14.95, 15.0], found: [{ t0: 30.0, t1: 30.05, guess: 'click or sharp attack', distance: 0.6 }] }); renderRepairs()")
    row = app.page.locator("#tab-repairs .similar tr")
    assert row.count() == 1 and "very alike" in row.inner_text()
    row.locator("button:has-text('Repair the same way')").click()
    r = app.js("S.cfg.repairs[1]")
    assert r["preset"] == "click" and r["below_hz"] == 9000 and r["adjusted"]
    assert near(r["events"][0][0], 29.95, 0.002) and near(r["events"][0][1], 30.15, 0.002)
    assert "has a repair now" in app.page.locator("#tab-repairs .similar").first.inner_text()


def test_start_fresh_keeps_repairs_when_ticked(app):
    """Start fresh with keep repairs ticked (the default) brings the repairs and the noises marked as not a noise into
    the new project, and nothing else; unticked, the new project has none."""
    app.page.on("dialog", lambda d: d.accept())
    app.js("S.cfg.repairs = [{ preset: 'burst', events: [[10, 10.2]], enabled: true, below_hz: 6000, adjusted: true }];"
           "S.notNoise = [12.3]; S.cfg.reverb_wet_db = -30; refresh()")
    assert app.js("document.querySelector('#fresh-keep').checked")
    app.page.click("#btn-fresh")
    app.page.wait_for_function("document.querySelector('#status').textContent.includes('Kept 1 repair')")
    assert app.js("S.cfg.repairs.map((r) => [r.preset, r.events, r.below_hz])") == [["burst", [[10, 10.2]], 6000]]
    assert app.js("S.notNoise") == [12.3] and app.js("S.cfg.reverb_wet_db") != -30
    assert app.saved()["settings"]["repairs"][0]["below_hz"] == 6000
    app.page.uncheck("#fresh-keep")
    app.page.click("#btn-fresh")
    app.page.wait_for_function("document.querySelector('#status').textContent.startsWith('Analyzed again') && !document.querySelector('#status').textContent.includes('Kept')")
    assert app.js("S.cfg.repairs || []") == [] and app.js("S.notNoise") == []
