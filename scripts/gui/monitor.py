"""The Monitor view — a WSJT-X-style waterfall plus a VARA-style I/Q constellation,
served in the browser via NiceGUI.

Phase 1 (this module) is **monitor mode**: the GUI owns a live audio input stream
when no station session is running, so you can watch the band before keying — the
FT8 "is anything there?" use. The audio callback stays light (copy a block into a
deque); the FFT, colour-mapping, JPEG encode and analysis all happen in NiceGUI
timers on the event loop, off the audio thread (the Feed/Meter pattern in app.py).

The improvement over a generic waterfall is the overlay: Fractor's own carrier
(1500 Hz) and occupied band come straight from ``PassbandModem`` and are drawn as a
crisp SVG layer on top of the spectrogram. The constellation panel downconverts and
matched-filters the monitored audio (``PassbandModem.from_audio``) into a raw
pre-equaliser symbol scatter — a smear on noise, tightening when a real Fractor
signal is present and roughly aligned.

Deferred to Phase 2 (fed by station telemetry, not guessed from mic audio): the
live Schmidl-Cox detection tick and the post-equaliser constellation for the
decoded rung. See docs/reference (the waterfall plan) and WS7.3.
"""

from __future__ import annotations

import base64
import io
from collections import deque

import numpy as np
from nicegui import ui

import spectro as sp
from modem.passband import PassbandModem
from modem.spectrum import occupied_bandwidth

FS = 48000
BLOCK = 2048
_PLACEHOLDER = ("data:image/gif;base64,"
               "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")



def configured_input():
    """The Monitor's input in "auto" mode: the device the station's own `.env` names (FRACTOR_AUDIO_DEVICE; the input
    half of an ``IN,OUT`` pair), else the OS default. Bench 2026-12-06 (6a M4): "auto" opened the OS default, the
    Mac's microphone, so the Monitor heard nothing of the IC-7300 while the station's contact would have used its
    codec. A device index stays an int; a name goes to PortAudio as a name."""
    try:
        from config_store import load  # noqa: PLC0415
        name = (load().audio_device or "").split(",")[0].strip()
    except Exception:                         # noqa: BLE001 -- no config: the OS default, as before
        return None
    if not name:
        return None
    return int(name) if name.isdigit() else name

def _jpeg_uri(img, quality: int = 80) -> str:
    """PIL image → base64 JPEG data URI (5× smaller than PNG for noisy spectra —
    measured 97 KB vs 482 KB at 600×320; artefacts are invisible in a waterfall)."""
    b = io.BytesIO()
    img.save(b, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


class AudioMonitor:
    """Owns the input stream and the rolling spectrogram; analysis reads its buffers."""

    def __init__(self, fs: int = FS, nfft: int = 4096, history: int = 320,
                 f_hi: float = 4000.0):
        self.fs = fs
        self.f_lo, self.f_hi = 0.0, f_hi
        self.sg = sp.RollingSpectrogram(fs=fs, nfft=nfft, f_hi=f_hi, history=history)
        self.pm = PassbandModem(audio_fs=float(fs))
        self.blocks: deque[np.ndarray] = deque(maxlen=64)   # callback → timer
        self._raw = np.zeros(0, dtype=np.float32)           # rolling window for analysis
        self.rms = 0.0
        self.peak = 0.0
        self.stream = None
        self.remote = None          # the station API client while a session owns the card
        self.remote_events = 0

    def _take(self, b: np.ndarray) -> None:
        """One block of audio, from the card or from the station (audio thread / client thread: stay light)."""
        self.blocks.append(b)
        self.rms = float(np.sqrt(np.mean(b ** 2))) if b.size else 0.0
        self.peak = max(self.peak * 0.85, float(np.max(np.abs(b))) if b.size else 0.0)

    def start_remote(self, port: int, host: str = "127.0.0.1") -> None:
        """Follow the station's own capture over its local API (PRD ui_design_system §2.10a step 4) instead of opening
        the card: a second stream on a combined codec stops the station's capture. Retries until the station's API is
        up (bring-up takes seconds) and after it goes away (the next serve session)."""
        import json  # noqa: PLC0415
        import socket  # noqa: PLC0415
        import threading  # noqa: PLC0415

        self.stop()
        stop = threading.Event()

        def run() -> None:
            while not stop.is_set():
                try:
                    with socket.create_connection((host, int(port)), timeout=1.0) as sk:
                        sk.settimeout(1.0)
                        sk.sendall(b'{"cmd": "watch", "id": 1}\n')
                        buf = b""
                        while not stop.is_set():
                            try:
                                chunk = sk.recv(262144)
                            except socket.timeout:
                                continue
                            if not chunk:
                                break
                            buf += chunk
                            while b"\n" in buf:
                                line, buf = buf.split(b"\n", 1)
                                if b'"audio"' not in line:
                                    continue
                                rec = json.loads(line).get("rec") or {}
                                if rec.get("event") != "audio":
                                    continue
                                x = np.frombuffer(base64.b64decode(rec["pcm16"]), dtype="<i2") \
                                    .astype(np.float32) / 32768.0
                                fs = int(rec.get("fs") or self.fs)
                                if fs != self.fs and x.size:      # the display's rate; linear is enough to look at
                                    t = np.arange(int(x.size * self.fs / fs)) * (fs / self.fs)
                                    x = np.interp(t, np.arange(x.size), x).astype(np.float32)
                                self._take(x)
                                self.remote_events += 1
                except (OSError, ValueError):
                    pass
                stop.wait(0.5)

        self.remote = stop
        threading.Thread(target=run, name="monitor-remote", daemon=True).start()

    def start(self, device: int | None = None) -> None:
        import sounddevice as sd

        def cb(indata, _frames, _time, _status):            # audio thread: stay light
            self._take(indata[:, 0].copy())

        self.stream = sd.InputStream(device=device, channels=1, samplerate=self.fs,
                                     blocksize=BLOCK, callback=cb)
        self.stream.start()

    def stop(self) -> None:
        if self.remote is not None:
            self.remote.set()
            self.remote = None
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            finally:
                self.stream = None
        self.rms = self.peak = 0.0
        self.blocks.clear()

    @property
    def running(self) -> bool:
        return self.stream is not None or self.remote is not None

    def drain(self) -> int:
        """Move queued blocks into the spectrogram + analysis buffer; return #columns."""
        n = 0
        keep = self.fs * 2                                  # ~2 s for analysis
        while self.blocks:
            b = self.blocks.popleft()
            n += self.sg.push(b)
            self._raw = np.concatenate([self._raw, b])[-keep:]
        return n

    # -- analysis (robust, no preamble assumptions) ------------------------- #
    def measured_bw_hz(self) -> float | None:
        if self._raw.size < self.fs // 2:
            return None
        try:
            return float(occupied_bandwidth(self._raw[-self.fs:], self.fs)["bw99_hz"])
        except Exception:
            return None

    def symbols(self, max_symbols: int = 600) -> np.ndarray:
        """Raw pre-equaliser symbol scatter from the recent window (downconvert +
        matched filter + symbol-rate decimation via the modem's own RX front end)."""
        if self._raw.size < self.fs // 2:
            return np.zeros(0, dtype=complex)
        win = self._raw[-self.fs // 2:]
        n = min(max_symbols, win.size // self.pm.sps - 2 * self.pm.span)
        if n <= 0:
            return np.zeros(0, dtype=complex)
        try:
            sym = self.pm.from_audio(win, n)
        except Exception:
            return np.zeros(0, dtype=complex)
        rms = np.sqrt(np.mean(np.abs(sym) ** 2))
        return sym / rms if rms > 0 else sym               # normalise to ~unit energy


# --------------------------------------------------------------------------- #
# On-brand amber palette for the monitor's vector marks (drawn on the black image
# backgrounds, so they read the same in either app theme). Matches theme.py tokens.
AMBER = "#d4a017"        # accent
GOLD = "#f0d050"         # bright emphasis
AMBER_DIM = "#7a6a20"    # muted
WATERFALL_PALETTE = "uv-dark"   # evo2: graphite to chartreuse (the theme picks uv-light in light)


def _waterfall_overlay(mon: AudioMonitor) -> str:
    """SVG (in the spectrogram's native pixel space) — carrier, occupied band, axis."""
    w, h = mon.sg.n_bins, mon.sg.history
    lo, hi = mon.pm.occupied_band_hz()
    lo, hi = max(lo, mon.f_lo), min(hi, mon.f_hi)
    xlo = sp.freq_to_x(lo, mon.f_lo, mon.f_hi, w)
    xhi = sp.freq_to_x(hi, mon.f_lo, mon.f_hi, w)
    xc = sp.freq_to_x(mon.pm.carrier_hz, mon.f_lo, mon.f_hi, w)
    parts = [f'<rect x="{xlo:.1f}" y="0" width="{max(xhi - xlo, 0.5):.1f}" height="{h}" '
             f'fill="{AMBER}" opacity="0.10"/>',
             f'<line x1="{xc:.1f}" y1="0" x2="{xc:.1f}" y2="{h}" stroke="{GOLD}" '
             f'stroke-width="0.6" opacity="0.7"/>']
    # NOTE: no <text> here — interactive_image scales the overlay to the image's
    # (non-uniform) display aspect, which stretches glyphs horizontally. The frequency
    # labels are a separate HTML ruler under the waterfall (build_monitor). Vertical
    # lines/rects are stretch-safe, so ticks stay.
    hz = 0
    while hz <= mon.f_hi:
        x = sp.freq_to_x(hz, mon.f_lo, mon.f_hi, w)
        parts.append(f'<line x1="{x:.1f}" y1="0" x2="{x:.1f}" y2="6" stroke="{AMBER_DIM}" '
                     f'stroke-width="0.4" opacity="0.9"/>')
        hz += 1000
    return "".join(parts)


def _constellation_overlay(size: int = 200) -> str:
    """Unit reference for the I/Q scatter: axes + unit circle (on-brand amber)."""
    c = size / 2
    r = size / 2 * 0.62                                     # unit radius in display units
    return (f'<line x1="{c}" y1="0" x2="{c}" y2="{size}" stroke="{AMBER_DIM}" '
            f'stroke-width="0.5" opacity="0.5"/>'
            f'<line x1="0" y1="{c}" x2="{size}" y2="{c}" stroke="{AMBER_DIM}" '
            f'stroke-width="0.5" opacity="0.5"/>'
            f'<circle cx="{c}" cy="{c}" r="{r:.1f}" fill="none" stroke="{AMBER}" '
            f'stroke-width="0.7" opacity="0.7"/>')


#: The waterfall palettes an operator may pick (Station -> Display, owner 2026-12-07: off the Band card, which it crowded).
#: ``auto`` follows the app theme: uv-dark in dark, uv-light in light (amber reads badly on paper white).
PALETTES = {"auto": "follow the theme", "uv-dark": "uv dark", "uv-light": "uv light", "afmhot": "amber",
            "viridis": "viridis", "turbo": "turbo", "gray": "gray"}


def palette_choice() -> str:
    """The operator's saved palette choice (``datadir`` UI state), ``auto`` when none or unknown."""
    import datadir  # noqa: PLC0415
    c = str(datadir.load_state().get("waterfall_palette") or "auto")
    return c if c in PALETTES else "auto"


def set_palette_choice(choice: str) -> None:
    """Save the operator's palette; every open band display applies it within a second."""
    import datadir  # noqa: PLC0415
    if choice not in PALETTES:
        raise ValueError(f"unknown palette {choice!r}")
    datadir.save_state(waterfall_palette=choice)


def build_monitor(state, on_needs_audio=None, remote_port=None, always_on: bool = False) -> AudioMonitor:
    """Construct the Monitor view and its update timers; return the AudioMonitor so
    the app can stop it before a session takes the audio device (contention)."""
    import datadir  # noqa: PLC0415
    mon = AudioMonitor()
    # The palette is the operator's choice (Station -> Display), "auto" following the app theme.
    cfg = {"palette": WATERFALL_PALETTE, "lut": sp.colormap_lut(WATERFALL_PALETTE),
           "auto": True, "ref": -60.0, "span": 60.0,
           # UI review U6: the waterfall and the input level by default; the level controls and the constellation, an
           # engineer's views, behind one toggle the operator's choice keeps
           "details": bool(datadir.load_state().get("band_details", False))}

    def _palette_for_theme(t: str) -> str:
        return "uv-dark" if t == "dark" else "uv-light"

    # pane-fill + flex: on a 720 px screen the old fixed stack (58 px spectrum +
    # 320 px waterfall + 160 px I/Q + controls) was ~700 px on its own, so the
    # I/Q panel and the level readout sat below the fold. Everything is fixed and
    # small now except the waterfall, which absorbs whatever height is left.
    with ui.column().classes("w-full gap-1 pane-fill no-wrap"):
        with ui.row().classes("items-baseline gap-2 no-wrap w-full"):
            ui.html('<span class="n">03</span><i class="ph ph-waveform"></i>Band', sanitize=False) \
                .classes("card-head shrink-0")

        # controls, row 1: transport + status (the palette is a Station -> Display setting)
        with ui.row().classes("items-center gap-2 w-full no-wrap shrink-0"):
            start_btn = ui.button("Start", icon="ph-waveform")
            stop_btn = ui.button("Stop", icon="ph-stop") \
                .tooltip("Stop")
            status = ui.html("", sanitize=False).classes("shrink-0")   # a live dot; the device on hover
            ui.space()

            def toggle_details() -> None:
                cfg["details"] = not cfg["details"]
                datadir.save_state(band_details=cfg["details"])
            ui.button(icon="ph-sliders-horizontal", on_click=toggle_details).props("flat dense round") \
                .mark("band-details").tooltip("Level controls and constellation")
        # controls, row 2: level (behind the toggle)
        with ui.row().classes("items-center gap-2 w-full no-wrap shrink-0").bind_visibility_from(cfg, "details"):
            # Operator words (fresh-eyes UI review 2026-12-08, owner GO): "ref"/"span" were the plot's own terms, and the
            # sliders looked live while Auto set the scale; they are disabled under Auto.
            ui.checkbox("Auto level").bind_value(cfg, "auto").classes("shrink-0 nowrap-label") \
                .tooltip("Set the waterfall's colour scale automatically")
            ui.label("Floor").classes("text-xs text-gray-400")
            ui.slider(min=-120, max=-20, value=-60).bind_value(cfg, "ref") \
                .bind_enabled_from(cfg, "auto", backward=lambda a: not a).mark("band-floor") \
                .tooltip("The level drawn as darkest") \
                .classes("grow min-w-0").props("dense")
            ui.label("Range").classes("text-xs text-gray-400")
            ui.slider(min=10, max=120, value=60).bind_value(cfg, "span") \
                .bind_enabled_from(cfg, "auto", backward=lambda a: not a) \
                .tooltip("dB from darkest to brightest") \
                .classes("grow min-w-0").props("dense")

        # spectrum strip — full width, no axes so it aligns pixel-for-pixel with the
        # waterfall below (the frequency scale is the HTML ruler)
        spec = ui.echart({
            "grid": {"left": 0, "right": 0, "top": 2, "bottom": 0},
            "xAxis": {"type": "value", "min": 0, "max": mon.f_hi, "show": False},
            "yAxis": {"type": "value", "show": False},
            "series": [{"type": "line", "showSymbol": False,
                        "lineStyle": {"width": 1.2, "color": AMBER},
                        "areaStyle": {"color": "rgba(212,160,23,0.10)"}, "data": []}],
        }).classes("w-full shrink-0").style("height:44px")
        # the one elastic element in the pane (min 120 px so it stays a waterfall
        # and not a stripe when the browser's own chrome eats into the 720)
        wf = ui.interactive_image(_PLACEHOLDER).classes("w-full img-stretch") \
            .style("flex:1 1 auto; min-height:120px; background:var(--track); border-radius:14px; overflow:hidden;")
        # frequency ruler — plain HTML, so labels never stretch with the image
        with ui.row().classes("w-full justify-between px-0 shrink-0"):
            for hz in range(0, int(mon.f_hi) + 1, 1000):
                ui.label(f"{hz // 1000}k").classes("text-xs text-gray-400 font-mono")

        # I/Q + input level, below the waterfall (fits a narrow column)
        with ui.row().classes("w-full gap-3 items-end shrink-0"):
            with ui.column().classes("gap-0 shrink-0").bind_visibility_from(cfg, "details"):
                ui.label("Constellation").classes("text-xs text-gray-400") \
                    .tooltip("The received symbols before the equalizer (I/Q)")
                iq = ui.interactive_image(_PLACEHOLDER, content=_constellation_overlay()) \
                    .classes("img-stretch") \
                    .style("width:112px; height:112px; background:var(--track); border-radius:12px; overflow:hidden;")
            with ui.column().classes("grow gap-0 min-w-0"):
                ui.label("Input level").classes("text-xs text-gray-400")
                meter = ui.linear_progress(value=0, show_value=False).classes("w-full")
                readout = ui.label("—").classes("font-mono text-xs text-gray-400")

    # idle state: clean black canvas, no overlay (the overlay band on empty black read as
    # "two colours"); overlay is drawn only while monitoring (see start()).

    def render_tick() -> None:
        if not mon.running or mon.drain() <= 0:
            return
        ref, span = sp.auto_levels(mon.sg.buf) if cfg["auto"] else (cfg["ref"], cfg["span"])
        wf.set_source(_jpeg_uri(sp.waterfall_image(mon.sg.buf, ref, span, cfg["lut"])))
        col = mon.sg.last_column
        spec.options["series"][0]["data"] = [[float(f), float(v)]
                                              for f, v in zip(mon.sg.freqs[::2], col[::2])]
        spec.update()

    def meter_tick() -> None:
        if not mon.running:
            return
        import math
        db = 20 * math.log10(mon.rms + 1e-9)
        meter.value = max(0.0, min(1.0, (db + 60) / 60))

    def iq_tick() -> None:
        # 5 a second, the station API's audio cadence (owner 2026-12-07: the scatter refreshed too slowly at 2 a second)
        if not mon.running or not cfg["details"]:
            return                                   # hidden: the receive front end is the band card's dearest timer
        sym = mon.symbols()
        if sym.size:
            iq.set_source(_jpeg_uri(sp.constellation_image(sym, size=200, lut=cfg["lut"])))

    def analysis_tick() -> None:
        if not mon.running:
            return
        bw = mon.measured_bw_hz()
        readout.text = (f"peak {20 * np.log10(mon.peak + 1e-9):5.0f} dBFS   "
                        f"BW99 {bw:.0f} Hz" if bw else f"peak "
                        f"{20 * np.log10(mon.peak + 1e-9):5.0f} dBFS")

    async def theme_tick() -> None:
        # the operator's palette, or the app theme's under "auto"
        want = palette_choice()
        if want == "auto":
            try:
                t = await ui.run_javascript("document.documentElement.dataset.theme||'dark'")
            except Exception:
                return
            want = _palette_for_theme(t)
        if cfg["palette"] != want:
            cfg.update(palette=want, lut=sp.colormap_lut(want))

    render_timer = ui.timer(1 / 12, render_tick, active=False)
    ui.timer(0.15, meter_tick)
    analysis_timer = ui.timer(0.5, analysis_tick, active=False)
    iq_timer = ui.timer(0.2, iq_tick, active=False)
    ui.timer(1.0, theme_tick)

    def start() -> None:
        if mon.running:
            return
        if on_needs_audio and not on_needs_audio():        # e.g. a session owns the device
            port = remote_port() if remote_port else None
            if port is None:
                ui.notify("Paused: a session has the sound card", type="warning")
                return
            mon.start_remote(port)                          # the station's own capture, over its API
            dev = "station"
        else:
            dev = state.audio_device if state.audio_mode == "device" else configured_input()
            try:
                mon.start(dev)
            except Exception as e:
                ui.notify(f"monitor failed: {e}", type="negative")
                return
        render_timer.active = analysis_timer.active = iq_timer.active = True
        wf.content = _waterfall_overlay(mon)                 # show band/carrier while running
        status.content = '<span class="dot ok"></span>'
        status.tooltip("the station's capture" if dev == "station"
                       else f"input {dev if dev is not None else 'default'}")

    def stop() -> None:
        render_timer.active = analysis_timer.active = iq_timer.active = False
        mon.stop()
        wf.content = ""                                      # clean idle canvas (no overlay)
        wf.set_source(_PLACEHOLDER)
        status.content = ""

    start_btn.on_click(start)
    if always_on:                                     # the band runs with the station; nothing to start or stop
        start_btn.visible = stop_btn.visible = False
    mon.ui_start, mon.ui_stop = start, stop          # the console re-sources the display when a session starts
    stop_btn.on_click(stop)
    return mon
