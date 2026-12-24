#!/usr/bin/env python
"""Fractor station GUI — browser-served operator console (NiceGUI).

Run:  ./fractor ui                     # the operator console (opens a browser tab)
      ./fractor ui --dev               # + the engineering cockpit below
      ./fractor ui --host 0.0.0.0      # serve to the LAN, behind a one-time access token

The operator console (Station · Contact · Messages · History) is `operator_views.py`, built
for `prd_alpha_operator_ui_and_installer.md`. With --dev the original engineering cockpit
is added — two tabs:
- Setup    — Scan the machine (audio devices, serial ports, Hamlib), get a
             suggested config, confirm it; live input level meter; CAT probe
             and PTT key test.
- Harness  — launch any scripts/*.py sweep with arguments, stream its output.
The station itself is the console's (``SessionController.start_daemon``); the cockpit's own
Operate tab, a second way to launch a station, was retired 2026-12-11 (UI review A4).
"""

from __future__ import annotations

import argparse
import os
import shlex
import sys
import threading
from collections import deque
from pathlib import Path

GUI_DIR = Path(__file__).resolve().parent
REPO = GUI_DIR.parent.parent
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(GUI_DIR))
sys.path.insert(0, str(REPO))   # so monitor.py can import modem/ when run as a script

import discovery  # noqa: E402
import theme  # noqa: E402
from procs import ProcRunner  # noqa: E402

from nicegui import app, run, ui  # noqa: E402
from starlette.requests import Request  # noqa: E402


# --------------------------------------------------------------------------- #
# Session state (bound into widgets; argv is built from this at Start)
# --------------------------------------------------------------------------- #
class State:
    audio_mode: str = "auto"          # 'auto' = station's signal-based resolve
    audio_device: int | None = None
    # PTT method: rig=CAT via rigctld · rts/dtr/cm108=Hamlib hardware PTT (+live CAT) ·
    # serial-rts/serial-dtr=raw pyserial (no CAT, drops on process death) · vox
    ptt: str = "rig"
    ptt_port: str = ""                # separate hardware-PTT port (Y-cable); blank = rig_port
    civaddr: str = ""                 # Icom CI-V (e.g. 0x94)
    set_mode: str = ""                # data mode at bring-up (e.g. PKTUSB)
    caps: object = None               # discovery.RigCaps for the selected model
    # From the station's own config, never a person's: the cockpit used to default to the
    # project owner's callsign and rig (PRD §1.2).
    rig_model: int = int(os.environ.get("FRACTOR_RIG_MODEL", "") or 3073)
    rig_port: str = ""
    rig_baud: str = ""
    callsign: str = os.environ.get("FRACTOR_CALLSIGN", "")


state = State()
report: discovery.DiscoveryReport | None = None


# --------------------------------------------------------------------------- #
# Cross-thread feeds: subprocess threads append, a UI timer drains
# --------------------------------------------------------------------------- #
class Feed:
    def __init__(self, log_widget: ui.log):
        self.widget = log_widget
        self.pending: deque[str] = deque(maxlen=5000)
        ui.timer(0.25, self._drain)

    def push(self, line: str) -> None:      # any thread
        self.pending.append(line)

    def _drain(self) -> None:               # UI context
        while self.pending:
            self.widget.push(self.pending.popleft())


class Meter:
    """Live RMS/peak on the selected input — catches dead cables, TCC denials,
    and the wrong-device pick before a session ever keys the radio."""

    def __init__(self):
        self.stream = None
        self.rms = 0.0
        self.peak = 0.0

    def start(self, device: int | None) -> None:
        import numpy as np
        import sounddevice as sd

        def cb(indata, _frames, _time, _status):
            self.rms = float(np.sqrt(np.mean(indata[:, 0] ** 2)))
            self.peak = max(self.peak * 0.9, float(np.max(np.abs(indata))))

        self.stream = sd.InputStream(device=device, channels=1, samplerate=48000,
                                     callback=cb)
        self.stream.start()

    def stop(self) -> None:
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
            finally:
                self.stream = None
        self.rms = self.peak = 0.0


meter = Meter()
harness_proc: ProcRunner | None = None


def shutdown_processes(runners, say=print) -> None:
    """Stop the supervised subprocesses when the cockpit quits — SIGINT, SIGTERM, stop.

    Quitting the GUI must never SIGKILL a station: the browser tab closing is not evidence
    that the radio is un-keyed, and the handler SIGKILL removes is the one that un-keys it
    (engineering review 2026-09-05 R2). A station that survives both signals is left running
    and its pid logged, so the operator can deal with the radio first and reap it after.

    A plain function, not a closure, so the shutdown path is testable without a UI server.
    """
    for p in runners:
        if not (p and p.running):
            continue
        res = p.stop()
        if res.outcome == "unresponsive":
            say(f"[shutdown] pid {p._proc.pid} did not exit on SIGINT/SIGTERM and was LEFT "
                f"RUNNING — check the transmitter, then `kill -9 {p._proc.pid}` by hand: "
                f"{res.detail}")


# --------------------------------------------------------------------------- #
# Setup tab
# --------------------------------------------------------------------------- #
def build_setup_tab() -> None:
    global report

    with ui.row().classes("items-baseline gap-2 no-wrap w-full"):
        ui.html('<i class="ph ph-wrench"></i>Hardware', sanitize=False).classes("card-head shrink-0")
    with ui.row().classes("items-center gap-4 no-wrap"):
        scan_btn = ui.button("Scan", icon="ph-magnifying-glass").classes("btn-primary") \
            .tooltip("Audio devices, serial ports and Hamlib rigs; ★ marks a suggested pick")
        scan_status = ui.label("Not scanned").classes("text-gray-500 text-xs")
    notes_col = ui.column().classes("gap-0")
    # Two columns, not one stack: scanned, the single stack ran 1443 px on a
    # 720 px screen with the right half of a 1280 px display empty — the PTT
    # test, the one control that keys a transmitter, sat 650 px below the fold.
    with ui.row().classes("w-full gap-3 no-wrap items-start mt-1"):
        with ui.column().classes("flex-1 min-w-0 gap-3"):
            audio_area = ui.column().classes("w-full")
            serial_area = ui.column().classes("w-full")
        rig_area = ui.column().classes("flex-1 min-w-0")

    async def do_scan() -> None:
        global report
        scan_btn.disable()
        scan_status.text = "Scanning…"
        report = await run.io_bound(discovery.scan_all)
        scan_status.text = (f"{len(report.audio)} audio devices, "
                            f"{len(report.serial)} serial ports, "
                            f"{report.rigctl_version or 'no rigctl'}")
        notes_col.clear()
        with notes_col:
            for n in report.notes:
                ui.label(f"• {n}").classes("text-amber-700 text-xs")
        render_audio()
        render_serial()
        render_rig()
        scan_btn.enable()

    scan_btn.on_click(do_scan)

    # ---- audio ----
    def render_audio() -> None:
        audio_area.clear()
        assert report
        sug = report.suggested_audio_in
        with audio_area, ui.card().classes("w-full"):
            ui.html('<span class="n">01</span><i class="ph ph-speaker-simple-high"></i>Audio', sanitize=False).classes("card-head")
            rows = [{"index": d.index,
                     "name": ("★ " if d.index == sug else "") + d.name,
                     "in": d.inputs, "out": d.outputs, "score": d.score}
                    for d in report.audio]
            ui.table(rows=rows, row_key="index", columns=[
                {"name": "index", "label": "#", "field": "index", "align": "left"},
                {"name": "name", "label": "device", "field": "name", "align": "left"},
                {"name": "in", "label": "in", "field": "in"},
                {"name": "out", "label": "out", "field": "out"},
                {"name": "score", "label": "score", "field": "score"},
            ]).classes("w-full").props("dense").style("max-height:190px; overflow:auto")
            with ui.row().classes("items-center gap-3 no-wrap w-full"):
                ui.radio({"auto": "Auto", "device": "This device:"},
                         value=state.audio_mode).props("inline") \
                    .bind_value(state, "audio_mode")
                opts = {d.index: f"{d.index}: {d.name}" for d in report.audio
                        if d.inputs > 0}
                if sug is not None and state.audio_device is None:
                    state.audio_device = sug
                ui.select(opts, label="input device") \
                    .bind_value(state, "audio_device").classes("flex-1 min-w-0")
            with ui.row().classes("items-center gap-3 no-wrap w-full"):
                meter_btn = ui.button("Level", icon="ph-waveform") \
                    .classes("shrink-0 whitespace-nowrap")
                bar = ui.linear_progress(value=0, show_value=False).classes("grow")
                db_label = ui.label("—").classes("font-mono text-xs shrink-0")
                probe_btn = ui.button("Signal probe", icon="ph-broadcast").classes("shrink-0") \
                    .tooltip("Find the input that hears the radio")

            def meter_tick() -> None:
                if not meter.stream:
                    return
                import math
                db = 20 * math.log10(meter.rms + 1e-9)
                bar.value = max(0.0, min(1.0, (db + 60) / 60))
                db_label.text = f"{db:6.1f} dBFS"

            ui.timer(0.15, meter_tick)

            def toggle_meter() -> None:
                if meter.stream:
                    meter.stop()
                    meter_btn.text = "Level meter"
                    db_label.text = "—"
                    bar.value = 0
                else:
                    dev = state.audio_device if state.audio_mode == "device" else None
                    try:
                        meter.start(dev)
                        meter_btn.text = "Stop meter"
                    except Exception as e:
                        ui.notify(f"meter failed: {e}", type="negative")

            meter_btn.on_click(toggle_meter)

            async def signal_probe() -> None:
                """v0.01's trick: the codec that hears the radio has RMS on it."""
                assert report
                probe_btn.disable()
                targets = [d for d in report.audio if d.inputs > 0 and d.score > 0]
                results = []
                for d in targets:
                    rms = await run.io_bound(discovery.probe_input_rms, d.index)
                    results.append((d, rms))
                    ui.notify(f"dev {d.index} {d.name}: rms "
                              f"{'—' if rms is None else f'{rms:.5f}'}")
                live = [(d, r) for d, r in results if r]
                if live:
                    best = max(live, key=lambda x: x[1])[0]
                    state.audio_mode, state.audio_device = "device", best.index
                    ui.notify(f"picked dev {best.index}: {best.name}", type="positive")
                probe_btn.enable()

            probe_btn.on_click(signal_probe)

    # ---- serial / PTT ----
    def render_serial() -> None:
        serial_area.clear()
        assert report
        with serial_area, ui.card().classes("w-full"):
            ui.html('<span class="n">02</span><i class="ph ph-plugs"></i>Serial and PTT', sanitize=False).classes("card-head")
            # scroll the port list rather than let a laptop's Bluetooth ports
            # push the CAT/PTT selectors out of the column
            with ui.column().classes("w-full gap-0") \
                    .style("max-height:120px; overflow:auto"):
                for p in report.serial:
                    mark = "★ " if p.device == report.suggested_serial else ""
                    ui.label(f"{mark}{p.device} — {p.description} "
                             f"[{p.manufacturer}] (score {p.score})") \
                        .classes("font-mono text-xs")
            if report.suggested_serial and not state.rig_port:
                state.rig_port = report.suggested_serial
            with ui.row().classes("items-center gap-4"):
                ui.select({p.device: p.device for p in report.serial},
                          label="serial port", new_value_mode="add-unique") \
                    .bind_value(state, "rig_port").classes("flex-1 min-w-0")
                ui.input(label="separate PTT port") \
                    .bind_value(state, "ptt_port").classes("flex-1 min-w-0")

    # ---- rig / hamlib ----
    def _baud() -> int | None:
        return int(state.rig_baud) if state.rig_baud.strip() else None

    def _civ() -> int | None:
        return int(state.civaddr, 0) if state.civaddr.strip() else None

    def render_rig() -> None:
        rig_area.clear()
        assert report
        with rig_area, ui.card().classes("w-full"):
            with ui.row().classes("items-baseline gap-2 no-wrap w-full"):
                ui.html('<span class="n">03</span><i class="ph ph-radio"></i>Rig', sanitize=False).classes("card-head shrink-0")
                # the full rigctl banner is two display-face lines in a half-width
                # column — keep the fact, spend one line on it
                ui.label(report.rigctl_version or "rigctl not found") \
                    .classes("text-xs text-gray-400 truncate font-mono") \
                    .tooltip(report.rigctl_version or "rigctl not found")
            opts = {m.number: f"{m.number} — {m.mfg} {m.model}"
                    for m in sorted(report.rig_models, key=lambda m: (m.mfg, m.model))}
            with ui.row().classes("items-center gap-4"):
                ui.select(opts or {3073: "3073"}, label="model", with_input=True) \
                    .bind_value(state, "rig_model").classes("grow min-w-0")
                ui.input(label="baud").bind_value(state, "rig_baud") \
                    .classes("w-24 shrink-0").props('placeholder="default"')
                ui.input(label="CI-V addr") \
                    .bind_value(state, "civaddr").classes("w-28 shrink-0") \
                    .props('placeholder="0x94"')
            with ui.row().classes("items-center gap-4"):
                ui.select({"rig": "CAT", "rts": "RTS + CAT", "dtr": "DTR + CAT",
                           "cm108": "CM108 + CAT", "serial-rts": "RTS, no CAT",
                           "serial-dtr": "DTR, no CAT", "vox": "VOX"},
                          label="PTT method").bind_value(state, "ptt") \
                    .classes("grow min-w-0")
                mode_sel = ui.select([""], label="data mode",
                                     new_value_mode="add-unique", with_input=True) \
                    .bind_value(state, "set_mode").classes("w-40 shrink-0")
            with ui.row().classes("items-center gap-4"):
                caps_btn = ui.button("Probe caps", icon="ph-list-checks")
                cat_btn = ui.button("Probe CAT", icon="ph-cell-tower")
                ptt_btn = ui.button("PTT test", icon="ph-broadcast").classes("btn-danger")
                info = ui.label("").classes("font-mono text-sm")

            async def do_caps() -> None:
                caps_btn.disable()
                caps = await run.io_bound(discovery.dump_caps, str(state.rig_model))
                state.caps = caps
                if caps is None:
                    info.text = "No caps: rigctl not found?"
                else:
                    if caps.modes:
                        mode_sel.options = [""] + caps.modes
                        mode_sel.update()
                    if caps.civ_default is not None and not state.civaddr.strip():
                        state.civaddr = hex(caps.civ_default)
                    info.text = (f"set freq={'Y' if caps.can_set_freq else 'N'} "
                                 f"mode={'Y' if caps.can_set_mode else 'N'} "
                                 f"ptt={'Y' if caps.can_set_ptt else 'N'} "
                                 f"| {len(caps.modes)} modes")
                caps_btn.enable()

            async def do_probe() -> None:
                cat_btn.disable()
                r = await run.io_bound(discovery.probe_cat, str(state.rig_model),
                                       state.rig_port, _baud(), _civ())
                if r["ok"]:
                    f = r.get("freq_hz")
                    info.text = (f"{f:,} Hz  {r.get('mode') or ''}" if f else r["detail"])
                    ui.notify("CAT OK", type="positive")
                else:
                    info.text = r["detail"]
                    ui.notify("CAT failed", type="negative")
                cat_btn.enable()

            with ui.dialog() as confirm, ui.card():
                ui.label("Key the transmitter for 0.5 s?").classes("font-bold")
                ui.label("Into a dummy load or a clear frequency.").classes("text-xs")
                with ui.row():
                    ui.button("Key it", icon="ph-broadcast",
                              on_click=lambda: confirm.submit(True)).classes("btn-danger")
                    ui.button("Cancel", on_click=lambda: confirm.submit(False))

            async def do_ptt() -> None:
                if not await confirm:
                    return
                ptt_btn.disable()
                # A keying path, so it goes through the station's own interlock on the dial
                # the rig reads back (readiness.guarded_ptt_test) — this button used to key
                # with no band-plan or antenna check at all (PRD §4.7.2).
                import readiness  # noqa: PLC0415
                from config_store import StationConfig, load  # noqa: PLC0415
                saved = load()
                cfg = StationConfig(
                    callsign=state.callsign, antenna=saved.antenna,
                    rig_model=str(state.rig_model), rig_port=state.rig_port,
                    rig_baud=state.rig_baud, ptt_port=state.ptt_port, ptt_method=state.ptt,
                    civaddr=state.civaddr, set_mode=state.set_mode)
                try:
                    ok, msg = await run.io_bound(readiness.guarded_ptt_test, cfg)
                finally:
                    ptt_btn.enable()
                ui.notify(msg, type="positive" if ok else "negative")

            caps_btn.on_click(do_caps)
            cat_btn.on_click(do_probe)
            ptt_btn.on_click(do_ptt)


# --------------------------------------------------------------------------- #
# Harness tab
# --------------------------------------------------------------------------- #
def build_harness_tab() -> None:
    scripts = sorted(p.name for p in SCRIPTS.glob("*.py"))
    sel = {"script": "run_station_sim.py" if "run_station_sim.py" in scripts
           else (scripts[0] if scripts else ""), "args": ""}
    with ui.column().classes("w-full gap-1 pane-fill"):
        ui.html('<i class="ph ph-test-tube"></i>Harness', sanitize=False).classes("card-head")
        with ui.row().classes("items-center gap-3 w-full no-wrap"):
            ui.select(scripts, label="harness", with_input=True) \
                .bind_value(sel, "script").classes("w-72 shrink-0")
            ui.input(label="arguments", placeholder="--seeds 100 --snr -6") \
                .bind_value(sel, "args").classes("grow min-w-0 font-mono")
            run_btn = ui.button("Run", icon="ph-play").classes("btn-primary")
            stop_btn = ui.button("Stop", icon="ph-stop")
        # fill the panel rather than the old fixed 36 rem (576 px), which alone
        # overflowed a 720 px screen once the header and the controls were counted
        feed = Feed(ui.log(max_lines=2000)
                    .classes("w-full font-mono flex-1 min-h-0 h-auto"))

    def start() -> None:
        global harness_proc
        if harness_proc and harness_proc.running:
            ui.notify("A harness is already running", type="warning")
            return
        argv = [sys.executable, str(SCRIPTS / sel["script"]),
                *shlex.split(sel["args"])]
        feed.push("$ " + " ".join(shlex.quote(a) for a in argv))
        harness_proc = ProcRunner(argv, REPO, on_line=feed.push)
        harness_proc.start()

    async def stop() -> None:
        if harness_proc and harness_proc.running:
            await run.io_bound(harness_proc.stop)

    run_btn.on_click(start)
    stop_btn.on_click(stop)


# --------------------------------------------------------------------------- #
def make_root(shared, dev: bool = False, vline: str = ""):
    """The NiceGUI root page function, built per client over one process-wide ``shared``
    (``operator_views.Shared``). Separate from ``main`` so the UI test drives the real page
    (`tests/test_operator_ui.py`, NiceGUI's user simulation)."""
    import operator_views as ov

    def root(request: Request) -> None:
        theme.apply_dark()
        tab_ids: dict = {}

        def _tabs():
            with ui.tabs().props("inline-label dense no-caps align=left") as t:
                tab_ids["station"] = ui.tab("Station", icon="ph-radio")
                tab_ids["contact"] = ui.tab("Contact", icon="ph-broadcast")
                tab_ids["options"] = ui.tab("Options", icon="ph-sliders-horizontal")
                tab_ids["messages"] = ui.tab("Messages", icon="ph-envelope-simple")
                tab_ids["history"] = ui.tab("History", icon="ph-clock-counter-clockwise")
                if dev:
                    tab_ids["setup"] = ui.tab("Setup", icon="ph-wrench")
                    tab_ids["harness"] = ui.tab("Harness", icon="ph-test-tube")
            return t

        chips, tabs = theme.status_header(_tabs, chip_specs=(
            ("call", "—"), ("antenna", "ANT —"), ("dial", "DIAL —"),
            ("tx", "TX off"), ("contact", "idle")))
        first = "station" if shared.cfg.needs_wizard else "contact"
        wanted = request.query_params.get("tab", "")       # ?tab=options deep-links a view
        if wanted in tab_ids:
            first = wanted
        console = ov.OperatorConsole(shared, tabs, tab_ids)
        with ui.tab_panels(tabs, value=tab_ids[first]).classes("w-full"):
            with ui.tab_panel(tab_ids["station"]):
                console.build_station()
            with ui.tab_panel(tab_ids["contact"]):
                console.build_contact()
            with ui.tab_panel(tab_ids["options"]):
                console.build_options()
            with ui.tab_panel(tab_ids["messages"]):
                console.build_messages()
            with ui.tab_panel(tab_ids["history"]):
                console.build_history()
            if dev:
                with ui.tab_panel(tab_ids["setup"]):
                    build_setup_tab()
                with ui.tab_panel(tab_ids["harness"]):
                    build_harness_tab()
        with ui.footer().classes("py-0 px-3").style("background:var(--surface);"
                                                    "border-top:1px solid var(--border)"):
            ui.label(vline + ("  ·  engineering" if dev else "")
                     + ("  ·  view-only" if shared.view_only
                        else "")) \
                .classes("text-xs text-gray-400 font-mono")
        ui.timer(0.2, lambda: ov.header_tick(shared, chips))
        # the header chips are links (owner 2026-12-06: "none of that is clickable"): the dial opens the frequency
        # selector, the callsign and the antenna their Station cards, TX and the contact phase the Contact page
        with ui.dialog() as freq_dlg, ui.card().classes("w-full").style("max-width:460px"):
            ui.html('<i class="ph ph-wave-sine"></i>Frequency', sanitize=False).classes("card-head")
            console._freq_row(mark="hdr", heading=False)
            with ui.row().classes("w-full justify-end"):
                ui.button("Close", on_click=freq_dlg.close).props("flat")
        chips["dial"].on("click", freq_dlg.open)
        chips["dial"].tooltip("Set the radio's frequency")
        for key, tab, tip in (("call", "station", "Station setup"), ("antenna", "station", "Station setup"),
                              ("tx", "contact", "Contact"), ("contact", "contact", "Contact")):
            chips[key].on("click", lambda _e=None, t=tab: tabs.set_value(tab_ids[t]))
            chips[key].tooltip(tip)
        # the unread count on the Messages tab (owner 2026-12-06: a received message shows as unread)
        with tab_ids["messages"]:
            unread_badge = ui.badge("").mark("messages-unread")
        unread_badge.visible = False

        def unread_tick() -> None:
            n = ov.unread_count(shared)
            unread_badge.text = str(n)
            unread_badge.visible = n > 0
        unread_tick()
        ui.timer(2.0, unread_tick)

    return root


CONTROLLER = None          # operator console's SessionController (one per process)
SHARED = None              # operator_views.Shared


#: The native window's User-Agent: WebKit's own on macOS, plus a token the console counts its window by.
NATIVE_USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
                     "FractorNative/1")


def client_user_agent(client) -> str:
    """A connected NiceGUI client's User-Agent: from its socket's environment (set at the handshake, before the
    connect handlers run), else its page request; "" when neither carries one."""
    env = getattr(client, "environ", None) or {}
    ua = env.get("HTTP_USER_AGENT", "")
    if not ua:
        for k, v in (env.get("asgi.scope") or {}).get("headers") or []:
            if k in (b"user-agent", "user-agent"):
                ua = v.decode("latin-1") if isinstance(v, bytes) else str(v)
                break
    if not ua:
        try:
            ua = client.request.headers.get("user-agent", "")
        except (AttributeError, RuntimeError):     # NiceGUI raises RuntimeError when the request is not set
            ua = ""
    return ua


def is_native_client(client) -> bool:
    """Whether a connected NiceGUI client is the app's own window (its User-Agent carries ``FractorNative``)."""
    return "FractorNative/" in client_user_agent(client)


def _watch_native_window(port: int, wait_s: float = 10.0, tries: int = 3) -> None:
    """Reload the native window if no page ever connects, and leave a record of it.

    Bench 2026-12-07: on the bench-b the app's window stayed white while the console answered on its port, and the
    window's WebKit held no connection to it (the mini's held one): the page was never loaded, and with no menu a reload
    keystroke had nothing to reload. The cause is not known yet (a hypothesis: a load issued while the first-launch
    permission prompts were up). So: if no page connects within ``wait_s`` of start-up, ask the window to load the
    console again, up to ``tries`` times, and log each step to ``native_window.log`` in the data directory."""
    import time  # noqa: PLC0415
    import datadir  # noqa: PLC0415
    url = f"http://127.0.0.1:{port}/"
    seen = {"n": 0}
    # Only the window's own page counts (defect 2026-12-07: a browser tab on the same console, through an ssh tunnel,
    # logged "page connected" while the bench-b's window stayed white). The window identifies itself by its
    # User-Agent, set below; a browser never carries the token.
    app.native.start_args["user_agent"] = NATIVE_USER_AGENT

    def note(msg: str) -> None:
        try:
            with open(datadir.ensure() / "native_window.log", "a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
        except OSError:
            pass

    def counted(client) -> None:      # no default: NiceGUI passes the client only to a handler that requires it
        if is_native_client(client):
            seen["n"] += 1
        else:
            note(f"a page connected that is not this window: {client_user_agent(client)[:120] or '?'}")
    app.on_connect(counted)

    def watch() -> None:
        note(f"window opening on {url}")
        for k in range(1, tries + 1):
            time.sleep(wait_s)
            if seen["n"]:
                note(f"page connected ({seen['n']} connection(s))")
                return
            note(f"no page after {k * wait_s:.0f} s: reloading the window")
            try:
                app.native.main_window.load_url(url)
            except Exception as e:  # noqa: BLE001 -- a record, never a crash
                note(f"reload failed: {e!r}")
        if not seen["n"]:
            note(f"still no page: the console is at {url} in any browser")

    app.on_startup(lambda: threading.Thread(target=watch, name="native-window-watch", daemon=True).start())


def main() -> None:
    global CONTROLLER, SHARED
    import auth
    import operator_views as ov
    import version as fversion
    from session_ctl import SessionController

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="127.0.0.1",
                    help="127.0.0.1 (default) = this machine only. 0.0.0.0 serves the LAN "
                         "and requires the access token printed at launch")
    ap.add_argument("--port", type=int, default=7373)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--native", action="store_true",
                    help="open the console in its own window (pywebview) instead of a browser tab; closing the "
                         "window stops the console and its station (the packaged app's default)")
    ap.add_argument("--token", action="store_true",
                    help="require the access token even on 127.0.0.1 (a shared machine)")
    ap.add_argument("--view-only", action="store_true",
                    help="look without touching hardware: scan, meters, CAT, PTT, Check, Start, "
                         "monitor and self-test are disabled (safe beside a running bench)")
    ap.add_argument("--dev", action="store_true",
                    help="add the engineering cockpit (Setup / Harness)")
    args = ap.parse_args()
    if args.view_only and args.dev:
        ap.error("--view-only cannot be combined with --dev: the engineering cockpit's controls "
                 "touch hardware and are not gated")

    # ONE controller for the process, created before any page: NiceGUI's script mode re-runs
    # the whole script for every page load, which used to reset a page-held station on a browser
    # reload and leave a running (possibly keyed) station with no Stop button attached.
    CONTROLLER = SessionController()
    SHARED = ov.Shared(CONTROLLER, view_only=args.view_only, dev=args.dev)
    vline = fversion.line()
    # The always-on station (owner 2026-12-06, the WSJT-X model): it starts with the console and listens; opening
    # the console keys nothing (the drive is stored per band, no ramp at start).
    if not args.view_only:
        def _start_station() -> None:
            import station_options  # noqa: PLC0415
            try:
                SHARED.options_spec = SHARED.options_spec or station_options.load_spec()
            except Exception:  # noqa: BLE001 -- options at their defaults
                pass
            err = SHARED.start_station()
            if err:
                print(f"station not started: {err}", flush=True)
        app.on_startup(lambda: threading.Thread(target=_start_station, daemon=True).start())

    root = make_root(SHARED, dev=args.dev, vline=vline)

    def shutdown() -> None:
        meter.stop()
        SHARED.meter.stop()
        shutdown_processes((harness_proc, CONTROLLER.proc))

    app.on_shutdown(shutdown)

    show: bool | str = not args.no_browser
    if args.token or not auth.is_loopback(args.host):
        token = auth.new_token()
        app.add_middleware(auth.TokenGate, token=token)
        where = "<this-machine>" if not auth.is_loopback(args.host) else args.host
        print(f"This console can key a transmitter, so it needs the access token:\n"
              f"    http://{where}:{args.port}/?token={token}", flush=True)
        show = f"/?token={token}" if show else False
    if args.native and not args.no_browser:
        # The same page in its own window (NiceGUI native mode, pywebview). Loopback only: a LAN console is a
        # browser's job, behind the token above.
        _watch_native_window(args.port)
        ui.run(root=root, host="127.0.0.1", port=args.port, title="Fractor", reload=False, native=True,
               window_size=(1280, 820), show_welcome_message=False)
        return
    ui.run(root=root, host=args.host, port=args.port, title="Fractor",
           reload=False, show=show, show_welcome_message=auth.is_loopback(args.host))


if __name__ in {"__main__", "__mp_main__"}:
    main()
