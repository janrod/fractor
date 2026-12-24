"""The real operator page, driven by NiceGUI's user simulation (no browser, no radio).

What only an end-to-end page test can catch: a widget binding that recurses (the first
headless launch hit two), a timer that raises, the Start gate not following readiness, the
TX chip not following the station's telemetry, and a finished contact not reaching the
screen. The station is a fake process; readiness's CAT read and probe are fakes.
"""
from __future__ import annotations

import asyncio
import importlib
import sys
import time
from pathlib import Path

import pytest

GUI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GUI))

pytest.importorskip("nicegui")
from nicegui.testing.user_simulation import user_simulation  # noqa: E402

import datadir  # noqa: E402
import operator_views as ov  # noqa: E402
import readiness  # noqa: E402
import session_ctl  # noqa: E402
import station_options  # noqa: E402
from config_store import StationConfig  # noqa: E402

app = importlib.import_module("scripts.gui.app")


class FakeProc:
    last = None

    def __init__(self, argv, cwd, log_path, on_line, on_event, on_exit, env=None):
        self.argv, self.on_line, self.on_event, self.on_exit = argv, on_line, on_event, on_exit
        self._running = False
        FakeProc.last = self

    def start(self):
        self._running = True

    @property
    def running(self):
        return self._running

    def finish(self, rc=0):
        self._running = False
        self.on_exit(rc)

    def stop(self):
        self.finish(130)


@pytest.fixture
def shared(tmp_path, monkeypatch):
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(readiness, "read_dial",
                        lambda cfg: {"ok": True, "freq_hz": 21_090_000, "mode": "PKTUSB"})
    monkeypatch.setattr(readiness, "station_verdicts", lambda cfg, dial, mode, timeout=60.0: {
        k: {"ok": True, "text": "ok"} for k in ("callsign", "antenna", "band_plan", "data_mode")})
    ctl = session_ctl.SessionController(process_factory=FakeProc, ps_reader=lambda: "")
    sh = ov.Shared(ctl)
    sh.options_spec = station_options.load_spec()      # synchronously, so tests see it
    sh.cfg = StationConfig(callsign="JA1XYZ", antenna="15m", rig_model="3073",
                           rig_port="/dev/cu.fake", ptt_method="rig", set_mode="PKTUSB")
    datadir.save_state(ptt_tested_at=time.time(), ptt_tested_sig=readiness.rig_signature(sh.cfg))
    return sh


def _text(user, marker):
    el = next(iter(user.find(marker=marker).elements))
    if hasattr(el, "text"):
        return el.text
    import re
    return re.sub(r"<[^>]+>", "", getattr(el, "content", "") or "")   # an html element: its text


def test_wizard_shows_when_the_station_is_not_configured(shared):
    shared.cfg = StationConfig()

    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/")
            await user.should_see("Set up your station")
            await user.should_see("Identity")
            await asyncio.sleep(0.8)                      # let every timer run once
            assert _text(user, "chip-antenna") == "ANT —"
    asyncio.run(go())


def test_a_whole_contact_through_the_page(shared):
    """The always-on station (owner 2026-12-06, the WSJT-X model): it starts with the console, shows Starting until
    its capture is open, then Listening; Send calls through its API; the contact runs to Delivered and is filed."""
    import base64
    cmds = []
    shared.ctl.command_fn = lambda cmd, **f: cmds.append((cmd, f)) or {"ok": True}
    assert shared.start_station() is None
    p = FakeProc.last
    assert p is not None and "--radio" in p.argv and "--listen" in p.argv
    for flag in ("--api-port", "--inbox", "--drive-table"):
        assert flag in p.argv, flag

    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/")
            await user.should_see(marker="contact-station-head")
            await asyncio.sleep(0.4)
            assert "Starting" in _text(user, "contact-station-state")
            p.on_event({"event": "start", "role": "responder"})
            p.on_event({"event": "rx_mode"})
            await asyncio.sleep(0.4)
            assert "Listening" in _text(user, "contact-station-state")
            assert _text(user, "contact-station-detail").startswith("answering calls")

            user.find(marker="contact-message").type("hello over HF")
            user.find(marker="contact-target").type("ab1cd")
            user.find(marker="contact-start").click()
            await asyncio.sleep(0.4)
            call = [f for c, f in cmds if c == "call"]
            assert call and call[0]["target"] == "AB1CD" and base64.b64decode(call[0]["b64"]) == b"hello over HF"

            p.on_event({"event": "start", "role": "initiator"})
            p.on_event({"event": "tx", "n": 1, "rung": 3, "info_bps": 669.4,
                        "frames": ["CONNECT"], "airtime_s": 5.0})
            await asyncio.sleep(0.5)
            assert "Transmitting" in _text(user, "contact-station-state")
            assert _text(user, "chip-tx") == "● TX"
            p.on_event({"event": "turn_timing", "n": 1})
            p.on_event({"event": "peer", "peer_callsign": "AB1CD"})
            await asyncio.sleep(0.5)
            assert _text(user, "contact-phase") == "Connected"
            assert "Connected" in _text(user, "contact-station-state")
            p.on_event({"event": "tx", "n": 2, "rung": 3, "info_bps": 669.4, "frames": ["DATA"],
                        "airtime_s": 1.0, "stream_acked": 10, "stream_bytes": 40})
            p.on_event({"event": "turn_timing", "n": 2})
            await asyncio.sleep(0.5)
            await user.should_see("acknowledged · 10 / 40 bytes on air")
            p.on_event({"event": "session", "done": True, "delivery_complete": True,
                        "stream_crc": True, "keydowns": 3, "delivered_bytes": 0})
            await asyncio.sleep(0.5)
            assert _text(user, "contact-phase") == "Delivered ✓"
            assert "Listening" in _text(user, "contact-station-state"), "back to listening after the contact"
            sent = list((datadir.root() / "sent").glob("*.bin"))
            assert len(sent) == 1 and sent[0].read_bytes() == b"hello over HF"

            user.find(marker="contact-answer").click()          # Answer calls off
            await asyncio.sleep(0.3)
            assert ("listen", {"on": False}) in cmds
            assert _text(user, "contact-station-detail").startswith("not answering")
            p.finish(0)
    asyncio.run(go())


def test_dev_mode_adds_the_engineering_cockpit(shared):
    async def go():
        async with user_simulation(root=app.make_root(shared, dev=True, vline="v")) as user:
            await user.open("/")
            await user.should_see("·  engineering")
            await user.should_see("Hardware")   # the Setup tab's head (was "RUN A VALIDATION SWEEP")
            await asyncio.sleep(0.8)
    asyncio.run(go())


def test_options_tab_lists_every_group_and_a_change_reaches_the_station(shared):
    shared.options_values["whiten"] = True               # an opt-in switch turned on
    shared.options_values["t2"] = False                  # a default-ON switch turned off

    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/")
            for group in ("Link and rate", "Transmit", "Receiver", "Turn-taking",
                          "Channel courtesy", "Troubleshooting", "Log notes"):              # CSS uppercases them
                await user.should_see(group)
            await user.should_see("Slow down on weak signals")    # a title, not a flag
            await user.should_see("--allow-cross-fs")        # the flag, as a small chip
            await user.should_see("on by default")         # every Link and rate switch is on by default since A13
            await user.should_not_see("Bench and research")  # dev only
            await user.should_not_see("--fade-hold-s")
            # the right control per kind: a switch for on/off, a number input for numbers,
            # a segmented toggle for a small choice set
            from nicegui import ui as _ui
            assert isinstance(next(iter(user.find(marker="opt-allow_cross_fs").elements)),
                              _ui.switch)
            assert isinstance(next(iter(user.find(marker="opt-max_burst").elements)),
                              _ui.number)
            user.find(marker="opt-nav-receiver").trigger("click")     # the section list shows one section
            await asyncio.sleep(0.3)
            assert isinstance(next(iter(user.find(marker="opt-known_bits").elements)),
                              (_ui.toggle, _ui.select))
            await user.should_not_see(marker="opt-max_burst")         # Link and rate is now hidden
            await asyncio.sleep(0.8)
            assert "2 changed" in _text(user, "options-summary")
            note = _text(user, "contact-options")
            assert "Double-rate sampling" in note

            # the changed options reach the always-on station when it (re)starts, after the station's parser
            assert shared.start_station() is None
            argv = FakeProc.last.argv
            assert "--whiten" in argv and "--no-t2" in argv, argv
            assert "--allow-cross-fs" not in argv and "--no-allow-cross-fs" not in argv, argv
            FakeProc.last.finish(0)
    FakeProc.last = None
    asyncio.run(go())


def test_view_only_touches_no_hardware(shared, monkeypatch):
    """--view-only: no station is started, and Send reaches nothing."""
    shared.view_only = True

    def boom(*a, **k):
        raise AssertionError("view-only mode reached hardware")
    monkeypatch.setattr(readiness, "read_dial", boom)
    monkeypatch.setattr(readiness, "guarded_ptt_test", boom)

    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/")
            await user.should_see("·  view-only")
            assert shared.start_station() is not None, "view-only must refuse to start the station"
            user.find(marker="contact-message").type("x")
            user.find(marker="contact-target").type("ab1cd")
            user.find(marker="contact-start").click()
            await asyncio.sleep(0.8)
            assert FakeProc.last is None, "a station was started in view-only mode"
    FakeProc.last = None
    asyncio.run(go())


def test_choosing_the_radio_fills_the_connection_and_the_slider_sets_drive(shared):
    shared.cfg.rig_model = shared.cfg.rig_baud = shared.cfg.set_mode = ""

    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=station")
            next(iter(user.find(marker="rig-radio").elements)).set_value("3073")
            await asyncio.sleep(0.8)
            c = shared.cfg
            assert (c.rig_model, c.rig_baud, c.civaddr, c.set_mode) == \
                ("3073", "115200", "0x94", "PKTUSB")
            assert "115200 baud" in _text(user, "rig-summary")

            # UI review U7: the manual drive sits under Override and warns while on (it replaces every band's
            # calibration)
            await user.should_not_see(marker="tx-override-warning")
            next(iter(user.find(marker="tx-limit").elements)).set_value(True)
            next(iter(user.find(marker="tx-slider").elements)).set_value(6.5)
            await asyncio.sleep(0.4)
            assert shared.cfg.tx_peak == "0.065"
            await user.should_see(marker="tx-override-warning")
            assert "every band" in _text(user, "tx-override-warning")
            next(iter(user.find(marker="tx-limit").elements)).set_value(False)
            await asyncio.sleep(0.4)
            assert shared.cfg.tx_peak == "", "limit off = the station's own full scale"
            await user.should_not_see(marker="tx-override-warning")
    asyncio.run(go())


def test_the_frequency_selector_follows_the_band_plan_and_sets_through_the_station(shared, monkeypatch):
    """Owner 2026-12-06: a band and dial picked in the Rig card, one CAT "set to". The bands are the declared country's
    and antenna's; a dial the band plan refuses cannot be sent; Set goes through the station when it runs."""
    shared.cfg.antenna, shared.cfg.jurisdiction = "multiband", "US"
    shared.cfg.licence_class = "technician"
    direct, cmds = [], []
    monkeypatch.setattr(readiness, "set_dial", lambda cfg, hz: direct.append(hz) or {"ok": True, "dial_hz": hz})
    shared.ctl.command_fn = lambda cmd, **f: cmds.append((cmd, f)) or {"ok": True, "dial_hz": f.get("hz")}

    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=station")
            await asyncio.sleep(0.8)
            band = next(iter(user.find(marker="rig-band").elements))
            assert set(band.options) - {""} == {"10m", "6m"}, band.options      # a US Technician's data bands
            freq = next(iter(user.find(marker="rig-freq").elements))
            freq.set_value("28.400")                                            # US 10 m phone: no data
            await asyncio.sleep(0.3)
            assert _text(user, "rig-freq-note").startswith("✗")
            user.find(marker="rig-set-freq").click()
            await asyncio.sleep(0.3)
            assert direct == [] and cmds == []
            freq.set_value("28.120")
            await asyncio.sleep(0.3)
            assert _text(user, "rig-freq-note").startswith("✓")
            user.find(marker="rig-set-freq").click()
            await asyncio.sleep(0.5)
            assert direct == [28_120_000.0], "no station running: the UI sets the rig itself"
            assert shared.start_station() is None                               # now the station holds the rig
            user.find(marker="rig-set-freq").click()
            await asyncio.sleep(0.5)
            assert cmds and cmds[-1] == ("tune", {"hz": 28_120_000.0}) and direct == [28_120_000.0]
            assert (datadir.load_state().get("dial_by_band") or {}).get("10m") == 28_120_000
            FakeProc.last.finish(0)
    FakeProc.last = None
    asyncio.run(go())


def test_the_header_chips_are_links(shared):
    """Owner 2026-12-06 ("none of that is clickable"): the dial chip opens the frequency selector, the callsign chip
    goes to Station setup."""
    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=contact")
            await asyncio.sleep(0.6)
            user.find(marker="chip-dial").click()
            await asyncio.sleep(0.3)
            await user.should_see(marker="hdr-band")
            from nicegui import ui as _ui
            tabs = next(iter(user.find(kind=_ui.tabs).elements))
            assert "Contact" in str(tabs.value), tabs.value
            user.find(marker="chip-call").click()
            await asyncio.sleep(0.3)
            assert "Station" in str(tabs.value), tabs.value
    asyncio.run(go())


def test_the_palette_is_a_station_display_setting_not_a_band_card_control(shared):
    """Owner 2026-12-07: the palette crowded the Band card; it is chosen under Station -> Display, kept in the UI's own
    state, and the Band card has no palette control."""
    import monitor
    assert monitor.palette_choice() == "auto"

    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=contact")
            await asyncio.sleep(0.4)
            from nicegui import ui as _ui
            assert not [e for e in user.find(kind=_ui.select).elements
                        if "palette" in str(getattr(e, "props", {}).get("prefix", ""))]
            await user.open("/?tab=station")
            await asyncio.sleep(0.3)
            sel = next(iter(user.find(marker="station-palette").elements))
            assert sel.value == "auto"
            sel.set_value("turbo")
            await asyncio.sleep(0.1)
            assert monitor.palette_choice() == "turbo"
            assert datadir.load_state()["waterfall_palette"] == "turbo"
    asyncio.run(go())
    with pytest.raises(ValueError):
        monitor.set_palette_choice("rainbow")


def test_the_send_field_takes_capitals_remembers_calls_and_warns_on_the_peers_band_plan(shared):
    """Owner 2026-12-06: the call field writes capitals; the calls worked before are offered; and a dial that suits this
    station but not the called station's administration warns (N1CALL is a US call, 28.580 MHz no US data)."""
    import json as _json
    sent = datadir.path("sent")
    sent.mkdir(parents=True, exist_ok=True)
    (sent / "a.json").write_text(_json.dumps({"direction": "sent", "peer": "JA1CALL", "utc": "2026-12-06T01:00:00"}))
    (sent / "b.json").write_text(_json.dumps({"direction": "sent", "peer": "N1CALL", "utc": "2026-12-06T02:00:00"}))
    shared.dial = {"ok": True, "freq_hz": 28_580_000}

    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=contact")
            await asyncio.sleep(1.2)
            recent = [b.text for b in next(iter(user.find(marker="contact-recent").elements)).descendants()
                      if hasattr(b, "text") and b.text]
            assert recent[:2] == ["N1CALL", "JA1CALL"], recent           # most recent first
            field = next(iter(user.find(marker="contact-target").elements))
            field.set_value("n1call")
            await asyncio.sleep(1.2)
            assert field.value == "N1CALL"
            note = _text(user, "contact-peer-plan")
            assert note.startswith("⚠") and "US call" in note, note
            field.set_value("JA1CALL")
            await asyncio.sleep(1.2)
            assert _text(user, "contact-peer-plan").startswith("✓")
    asyncio.run(go())


def test_reset_slot_is_always_reserved_so_a_switch_never_moves(shared):
    """Owner 2026-10-07: turning a switch on made it jump, because the reset button appeared
    beside it. The button now always exists left of the control and is hidden by visibility
    (keeps its space), never by display."""
    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=options")
            await asyncio.sleep(0.6)
            sw = next(iter(user.find(marker="opt-top_rung").elements))      # on by default since A13
            card = sw.parent_slot.parent.parent_slot.parent      # opt-ctl -> opt-head
            undo = [c for c in card.default_slot.children if "opt-undo" in c.classes][0]
            assert "invisible" in undo.classes and undo.visible
            sw.set_value(False)
            await asyncio.sleep(0.3)
            assert "invisible" not in undo.classes and undo.visible
            sw.set_value(True)
            await asyncio.sleep(0.3)
            assert "invisible" in undo.classes
    asyncio.run(go())


def test_a_new_message_shows_unread_and_a_click_opens_it(shared):
    """Owner 2026-12-06: no checkbox to open a message; a received one is unread until opened. Messages already in
    the inbox on first run count as read."""
    from radio.inbox import write_delivery
    box = datadir.path("inbox")
    write_delivery(box, data=b"old news", delivered=True, peer_callsign="AB1CD", session_id=1, now=1_800_000_000)
    assert ov.unread_count(shared) == 0                       # the first run marks what is there as read
    write_delivery(box, data=b"Fraaaactaaaaaar!!!", delivered=True, peer_callsign="JA1CALL",
                          session_id=250, now=1_800_000_100)
    assert ov.unread_count(shared) == 1

    async def go():
        async with user_simulation(root=app.make_root(shared, dev=False, vline="v")) as user:
            await user.open("/?tab=messages")
            await user.should_see("JA1CALL")
            user.find(marker="msg-unread").trigger("click")   # a click on the row; there is no checkbox
            await user.should_see("Fraaaactaaaaaar!!!")
            assert ov.unread_count(shared) == 0
    asyncio.run(go())


def test_local_time_reads_a_utc_stamp_in_local_time(monkeypatch):
    import time as _t
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    _t.tzset()
    try:
        assert ov.local_time("2026-12-06T02:50:14Z") == "2026-12-06 11:50"
    finally:
        monkeypatch.delenv("TZ")
        _t.tzset()


def test_a_native_window_that_never_loads_the_page_is_reloaded_and_logged(tmp_path, monkeypatch):
    """Bench 2026-12-07: the bench-b's app window stayed white, WebKit holding no connection to the console. With
    no page connected after the wait, the window is asked to load the console again, and every step is logged."""
    import threading as _th
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path))
    loads, started = [], []

    class _Win:
        def load_url(self, url):
            loads.append(url)

    class _Native:
        main_window = _Win()

        def __init__(self):
            self.start_args = {}

    monkeypatch.setattr(app.app, "native", _Native(), raising=False)
    monkeypatch.setattr(app.app, "on_connect", lambda fn: None)
    monkeypatch.setattr(app.app, "on_startup", lambda fn: started.append(fn))
    app._watch_native_window(7399, wait_s=0.01, tries=2)
    started[0]()
    for t in _th.enumerate():
        if t.name == "native-window-watch":
            t.join(2.0)
    assert loads == ["http://127.0.0.1:7399/"] * 2
    log = (tmp_path / "native_window.log").read_text()
    assert "reloading the window" in log and "still no page" in log


def test_the_display_size_is_a_station_display_setting_and_the_head_scales_the_app_root(shared):
    """Owner 2026-12-07 (screens of every size): a Display size choice under Station -> Display, "auto" by default; the
    head script zooms the app's root (#app), never the document, so Quasar's menus (attached to body) still open on
    their field (a document zoom opened them 250 px low and 1.5x wide in WebKit), and it divides the shell's viewport
    units by the zoom only where the engine multiplies them."""
    import operator_views
    import theme
    assert "getElementById('app')" in theme._SCALE and "documentElement.style.zoom" not in theme._SCALE
    assert "var(--zc, 1)" in theme._CSS
    assert set(operator_views.DISPLAY_SIZES) >= {"auto", "1", "1.5", "2"}

    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=station")
            await asyncio.sleep(0.3)
            sel = next(iter(user.find(marker="station-display-size").elements))
            assert sel.value == "auto"
            assert set(sel.options) == set(operator_views.DISPLAY_SIZES)
    asyncio.run(go())


def test_only_the_native_windows_own_page_counts_as_loaded(tmp_path, monkeypatch):
    """Defect 2026-12-07: a browser tab on the same console (through an ssh tunnel) logged "page connected" while the
    bench-b's window stayed white. The window carries a User-Agent token; a browser's connection is not counted."""
    import threading as _th
    monkeypatch.setenv("FRACTOR_DATA_DIR", str(tmp_path))
    hooks, started, loads = [], [], []

    class _Win:
        def load_url(self, url):
            loads.append(url)

    class _Native:
        main_window = _Win()

        def __init__(self):
            self.start_args = {}

    class _Client:
        def __init__(self, ua):
            self.environ = {"HTTP_USER_AGENT": ua}

    native = _Native()
    monkeypatch.setattr(app.app, "native", native, raising=False)
    monkeypatch.setattr(app.app, "on_connect", lambda fn: hooks.append(fn))
    monkeypatch.setattr(app.app, "on_startup", lambda fn: started.append(fn))
    app._watch_native_window(7399, wait_s=0.05, tries=1)
    assert "FractorNative/" in native.start_args["user_agent"]
    hooks[0](_Client("Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/140 Safari/537.36"))
    started[0]()
    for t in _th.enumerate():
        if t.name == "native-window-watch":
            t.join(2.0)
    assert loads == ["http://127.0.0.1:7399/"], "a browser tab must not count as the window's page"
    assert app.is_native_client(_Client(app.NATIVE_USER_AGENT))
    assert not app.is_native_client(object())


def test_the_tx_chip_is_never_hidden_and_save_waits_for_a_contact_to_end(monkeypatch):
    """Fresh-eyes UI review 2026-12-08: at 1120 px and below the header hid the TX chip (the Station tab keys the rig
    too), and Save / Apply restarted the station in the middle of a contact without a word."""
    import re as _re
    import operator_views as ov
    import theme
    for rule in _re.findall(r"([^{}]*)\{[^}]*display:none[^}]*\}", theme._CSS):
        assert ".ck-tx" not in rule, rule
    notes = []
    monkeypatch.setattr(ov.ui, "notify", lambda msg, **kw: notes.append(msg))
    for key, blocked in (("contact", True), ("tx", True), ("listening", False), ("off", False)):
        monkeypatch.setattr(ov, "station_state", lambda s, v, key=key: (key, "", "", ""))
        stub = type("C", (), {"s": type("S", (), {"ctl": type("Ctl", (), {"view": None})()})()})()
        assert ov.OperatorConsole._in_contact(stub) is blocked, key
    assert notes and all("contact is in progress" in n for n in notes)


def test_the_drive_card_never_says_full_scale_when_the_drive_is_automatic():
    """Fresh-eyes UI review 2026-12-08: with Manual drive off the readout said "full scale" while the station keyed the
    stored per-band drive or the safe level, an operator's splatter worry."""
    from pathlib import Path as _P
    src = (_P(__file__).resolve().parents[1] / "views_station.py").read_text()      # the drive card (A5's split)
    assert 'read.text = "full scale"' not in src and 'read.text = "automatic"' in src


def test_unsaved_station_edits_are_announced_and_can_be_discarded(shared, tmp_path, monkeypatch):
    """Fresh-eyes UI review 2026-12-08: the Station tab's only Save sat below every card, and an edit took effect in the
    console before it was saved (and was lost on a restart). An unsaved edit raises a bar at the top; Discard restores
    the saved file."""
    import config_store
    monkeypatch.setenv("FRACTOR_ENV", str(tmp_path / "station.env"))
    config_store.save(shared.cfg)

    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=station")
            await asyncio.sleep(0.8)
            await user.should_not_see(marker="station-unsaved")
            shared.cfg.grid = "AA00"
            await asyncio.sleep(0.8)
            await user.should_see(marker="station-unsaved")
            user.find("Discard").click()
            await asyncio.sleep(0.8)
            assert shared.cfg.grid != "AA00"
            await user.should_not_see(marker="station-unsaved")
    asyncio.run(go())


def test_the_rig_dot_is_green_only_once_its_ptt_test_passed(shared, monkeypatch):
    """Owner GO 2026-12-08 (fresh-eyes UI review): the Station cards' green dot meant "filled in" and read as
    "working". The Rig card shows a hollow green ring while set but untested, and the green dot once a PTT test has
    passed for this rig's wiring (the readiness check's own record and window)."""
    import readiness
    from nicegui import ui as _ui

    async def go(tested: bool):
        datadir.save_state(ptt_tested_at=time.time() if tested else None,
                           ptt_tested_sig=readiness.rig_signature(shared.cfg) if tested else "")
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=station")
            await asyncio.sleep(0.8)
            heads = [e.content for e in user.find(kind=_ui.html).elements
                     if "Rig" in str(getattr(e, "content", "")) and "dot" in str(getattr(e, "content", ""))]
            assert heads, "the Rig card's head must carry a step dot"
            return heads[0]
    untested = asyncio.run(go(False))
    assert 'dot set' in untested and 'dot ok' not in untested, untested
    tested = asyncio.run(go(True))
    assert 'dot ok' in tested, tested


def test_the_band_cards_level_sliders_are_off_while_auto_sets_the_scale(shared):
    """Owner GO 2026-12-08 (fresh-eyes UI review): with Auto ticked the Floor and Range sliders looked live but did
    nothing; they are disabled while Auto level is on."""
    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=contact")
            await asyncio.sleep(0.5)
            user.find(marker="band-details").click()         # U6: behind the band card's toggle
            await user.should_see("Auto level")
            floor = next(iter(user.find(marker="band-floor").elements))
            return floor.enabled
    assert asyncio.run(go()) is False


def test_the_band_card_shows_the_waterfall_and_level_and_keeps_the_rest_behind_its_toggle(shared):
    """UI review U6: by default the band card is the waterfall and the input level; the level controls and the
    constellation appear on the toggle, and the operator's choice is remembered for the next page."""
    async def go(click: bool):
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=contact")
            await asyncio.sleep(0.5)
            await user.should_see("Input level")
            if click:
                user.find(marker="band-details").click()
                await asyncio.sleep(0.1)
            def shown(t: str) -> bool:
                try:
                    return bool(user.find(t).elements)       # the user simulation finds visible elements only
                except AssertionError:
                    return False
            return {t: shown(t) for t in ("Auto level", "Constellation")}
    assert asyncio.run(go(False)) == {"Auto level": False, "Constellation": False}
    assert asyncio.run(go(True)) == {"Auto level": True, "Constellation": True}
    assert datadir.load_state().get("band_details") is True
    assert asyncio.run(go(False)) == {"Auto level": True, "Constellation": True}, "the choice is kept"


def test_reply_fills_the_call_and_resend_fills_the_box_on_the_built_page(shared):
    """UI review U9: "Reply" on a received message opens Send with its sender's call in "to". The Contact view is
    built once per page, so what Messages hands it (Reply's call, Resend's bytes) must reach the built form; before
    this, Resend's text appeared only after a reload."""
    import json as _json
    from radio.inbox import write_delivery
    write_delivery(datadir.path("inbox"), data=b"hello", delivered=True, peer_callsign="ja1call",
                   session_id=7, now=1_800_000_000)
    sent = datadir.path("sent")
    sent.mkdir(parents=True, exist_ok=True)
    (sent / "s.bin").write_bytes(b"the same words again")
    (sent / "s.json").write_text(_json.dumps({"direction": "sent", "peer": "N1CALL", "bytes": 20,
                                              "utc": "2026-12-06T02:00:00", "outcome": "delivered"}))

    async def go():
        async with user_simulation(root=app.make_root(shared, dev=False, vline="v")) as user:
            await user.open("/?tab=messages")
            await user.should_see("JA1CALL")
            await user.should_not_see(marker="messages-reply")      # nothing selected yet
            user.find(marker="msg-row").trigger("click")      # read already: the first run marks the inbox read
            await user.should_see(marker="messages-reply")
            user.find(marker="messages-reply").click()
            await asyncio.sleep(0.8)
            assert next(iter(user.find(marker="contact-target").elements)).value == "JA1CALL"
            # Resend from the sent list reaches the same built form
            shared.pending_resend = (sent / "s.bin").read_bytes()
            await asyncio.sleep(0.8)
            assert next(iter(user.find(marker="contact-message").elements)).value == "the same words again"
    asyncio.run(go())


def test_reply_addresses_only_a_received_message_from_a_callsign():
    from inbox import Message
    assert ov.reply_call(Message(path=None, meta={"peer_callsign": " ja1xyz/p "})) == "JA1XYZ/P"
    assert ov.reply_call(Message(path=None, meta={"direction": "sent", "peer": "JA1XYZ"})) is None
    assert ov.reply_call(Message(path=None, meta={"peer_callsign": None})) is None
    assert ov.reply_call(Message(path=None, meta={"peer_callsign": "<b>x</b>"})) is None
    assert ov.reply_call(None) is None


def test_answer_calls_waits_for_a_passed_ptt_test_on_this_rig(shared):
    """UI review U11: with the switch on (the owner's default) a fresh install answered the first call before its PTT
    path was ever seen to key and release. The station now answers only once a PTT test has passed on this rig's
    wiring; the switch keeps the operator's choice, and the Listening line names the missing step."""
    datadir.save_state(ptt_tested_at=None, ptt_tested_sig="")
    assert shared.answering and not shared.answering_live()
    assert shared.start_station() is None
    assert "--listen" not in FakeProc.last.argv, "no PTT test yet: the station must not answer calls"
    shared.ctl.station_up = True
    assert "until a PTT test passes" in ov.station_state(shared, None)[2]
    datadir.save_state(ptt_tested_at=time.time(), ptt_tested_sig=readiness.rig_signature(shared.cfg))
    assert shared.answering_live()
    assert ov.station_state(shared, None)[2].startswith("answering calls")
    shared.cfg.rig_port = "/dev/cu.other"                    # a different rig: the old test no longer counts
    assert not shared.answering_live()
    shared.cfg.ptt_method = "vox"                            # VOX: nothing to test
    assert shared.answering_live()


def test_a_stopped_station_says_why_in_its_own_words(shared):
    """UI review U5: the Station line read "stopped with an error (exit 2); see the station log" while the station had
    printed its reason. Three of the station's refusals log no event (no callsign, no rig port, a calibration that
    needs an ALC meter) and neither does an option its parser rejects; each prints one line."""
    datadir.save_state(ptt_tested_at=time.time(), ptt_tested_sig=readiness.rig_signature(shared.cfg))
    assert shared.start_station() is None
    FakeProc.last.on_line("session-id not set -- using random 122")
    FakeProc.last.on_line("*** REFUSED: no rig port. Set FRACTOR_RIG_PORT (the console's Station tab) or --rig-port "
                          "to the rig's CAT serial device. Nothing was opened and nothing was keyed. ***")
    FakeProc.last.finish(2)
    key, _, det, dot = ov.station_state(shared, shared.ctl.view)
    assert (key, dot) == ("off", "bad")
    assert det.startswith("stopped: REFUSED: no rig port."), det
    # a structured refusal (the preflight's event) outranks the printed line
    assert shared.start_station() is None
    assert shared.ctl.last_refusal == "", "a new start forgets the last refusal"
    FakeProc.last.on_event({"event": "preflight", "blocked": True, "problems": ["the rig is in USB, not PKTUSB"]})
    FakeProc.last.on_line("*** PREFLIGHT: not transmitting ***")
    FakeProc.last.finish(2)
    assert ov.station_state(shared, shared.ctl.view)[2] == "stopped: preflight refused: the rig is in USB, not PKTUSB"
    # an operator's stop is not an error
    assert shared.start_station() is None
    FakeProc.last.finish(130)
    assert ov.station_state(shared, shared.ctl.view)[2] == "stopped"


def test_the_refusal_reader_reads_the_real_stations_refusals(tmp_path):
    """The station's own output, not a copy of it: a placeholder callsign (refused before anything is opened) and an
    option its parser rejects."""
    import subprocess
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "FRACTOR_ENV": str(tmp_path / "none.env"),
           "OMP_NUM_THREADS": "1"}
    station = str(GUI.parents[1] / "scripts" / "stations" / "station_v0_03.py")
    for args, want in ((["--role", "responder", "--callsign", "N0CALL"], "REFUSED: N0CALL is a placeholder"),
                       (["--bogus-flag"], "the station rejected an option: unrecognized arguments: --bogus-flag")):
        r = subprocess.run([sys.executable, station, *args], capture_output=True, text=True, env=env, timeout=180)
        assert r.returncode == 2, r.stderr[-500:]
        said = [session_ctl.refusal_text(ln) for ln in (r.stdout + r.stderr).splitlines()]
        said = [s for s in said if s]
        assert said and said[-1].startswith(want), said
    # a config file the station refuses, by name, on the same convention (owner 2026-12-11; it was a traceback, exit 1)
    r = subprocess.run([sys.executable, station, "--role", "responder"], capture_output=True, text=True,
                       env={**env, "FRACTOR_CONFIG": str(tmp_path / "nothere.toml")}, timeout=180)
    assert r.returncode == 2, r.stderr[-500:]
    assert "Traceback" not in r.stderr, r.stderr[-500:]
    said = [s for s in (session_ctl.refusal_text(ln) for ln in r.stderr.splitlines()) if s]
    assert said and said[-1].startswith("REFUSED: the config file ") and "nothere.toml: cannot be read" in said[-1], said


def test_the_station_cards_read_in_their_own_order_in_one_column(shared):
    """UI review U8: the Station tab's cards, top to bottom, 01 to 08 (two columns had read 01, 02, 04, 08 | 03, 05, 06,
    07)."""
    import re

    async def go():
        async with user_simulation(root=app.make_root(shared)) as user:
            await user.open("/?tab=station")
            await asyncio.sleep(0.3)
            col = next(iter(user.find(marker="station-cards").elements))
            nums = []

            def walk(el):
                m = re.match(r'<span class="n">(\d\d)</span>', str(getattr(el, "content", "") or ""))
                if m and "card-head" in el.classes:
                    nums.append(m.group(1))
                for child in el.default_slot.children:
                    walk(child)
            walk(col)
            return nums
    assert asyncio.run(go()) == ["01", "02", "03", "04", "05", "06", "07", "08"]
