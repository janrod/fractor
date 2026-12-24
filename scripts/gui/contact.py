"""The station's telemetry, reduced to what an operator needs to see — and nothing it doesn't.

`prd_alpha_operator_ui_and_installer.md` §4.4. The station emits ~15 JSONL event types with
~40 fields; VARA's TNC window shows four facts (who, state, S/N, speed). This module is the
reduction: a pure function of the event stream (plus the station's stdout lines), so the
operator view is testable without a UI server, a radio or a station process.

**Measured numbers only.** Rate is the keyed rung's *information* rate, labelled as such. Progress
is the station's own acknowledged byte frontier (the `tx` record's ``stream_acked`` /
``stream_bytes``, O10 S3). The outcome is delivered bytes and the station's own integrity verdict. "They hear you" is shown
only when the station has said it (`peer_snr_final`, at session end) — the live stream carries
our receive SNR only, and inventing the other direction would be the fabricated-value class
this project keeps retracting.

**The TX indicator** (§4.3) is driven by the station's `tx` record, which is written
immediately *before* the key-down (`station_v0_03.py`: `print("TX n")`, `log("tx")`, then
`run_transaction`), and cleared by `turn_timing`, written immediately *after* it. Between the
two the indicator is TX. If the expected end of the key-down (airtime + the 0.4 s keying
bracket) passes by more than :data:`TX_GRACE_S` with no `turn_timing`, the indicator goes
**unknown** — amber, never green: a stalled stream is not evidence of an un-keyed rig.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field

#: Seconds past a key-down's expected end before the TX indicator stops trusting the stream. 1.0 since the bench of
#: 2026-12-06 (6a M4 F4): the expected end is timed from when the UI READS the `tx` record, which on the bench lagged
#: the station by up to ~0.5 s (log poll and view tick, both shortened then), so 2.0 s went amber 2.9 s after the
#: rig's real expected end against F4's 2 s. The release is verified before `turn_timing` is written (~0.1-0.3 s).
TX_GRACE_S = 1.0
#: The keying bracket around every burst: 0.3 s lead + 0.1 s tail (README §3.1).
KEY_BRACKET_S = 0.4

#: The activity list's words for a frame (UI review U10, 2026-12-06: "Heard X: DATA", "KEEPALIVE" were the wire's names).
#: CONNECT keeps its name: it is the word an operator dials with, as in VARA's and Pat's own lines.
FRAME_WORDS = {"CONNECT": "CONNECT", "CONNECT_ACK": "the answer", "DATA": "data", "ACK": "an acknowledgement",
               "NAK": "a repeat request", "DISCONNECT": "the close", "KEEPALIVE": "a keep-alive", "BREAK": "a break-in"}


def plain_frames(frames: list[str]) -> str:
    """The distinct frames of one burst in plain words, in order of first appearance."""
    return ", ".join(FRAME_WORDS.get(f, f.lower()) for f in sorted(set(frames), key=frames.index))


#: The robust (M-FSK) rungs of the shipped ladder; every other rung is coherent single-carrier.
#: The v5 renumbering (2026-10-21) interleaves the families, so this is a set, not a bound.
#: Pinned against `arq.rate_control.DEFAULT_LADDER` by `test_operator_core.py`; a literal keeps the UI
#: process from importing the PHY.
ROBUST_RUNGS = frozenset({4, 5, 6, 7, 8, 9, 14})

PHASES = ("idle", "starting", "listening", "calling", "connected", "sending", "receiving",
          "closing", "delivered", "received", "failed", "refused", "stopped")


def rung_family(rung: int | None) -> str:
    if rung is None:
        return ""
    return "robust" if rung in ROBUST_RUNGS else "coherent"


@dataclass
class ContactView:
    """One contact, as the operator sees it. Rebuilt event by event."""

    role: str = ""
    phase: str = "idle"
    detail: str = ""                 # one sentence: why we are in this phase
    session_id: int | None = None
    peer: str = ""
    rung: int | None = None
    info_bps: float | None = None
    snr_rx_db: float | None = None   # our receive SNR@4k, last decoded window
    snr_peer_db: float | None = None # what the peer last reported about our signal (end only)
    keydowns: int = 0
    retransmits: int | None = None
    dial_hz: float | None = None
    mode: str = ""
    delivered_bytes: int | None = None
    goodput_bps: float | None = None
    integrity: str = ""              # "verified" | "failed" | ""
    target: str = ""                 # the partner an initiator calls (--target); "" = anyone listening
    stream_acked: int | None = None  # sender: acknowledged byte frontier at the last key-down
    stream_bytes: int | None = None  # sender: the send stream's length
    rx_frontier: int | None = None   # receiver: bytes received in order
    turns: list = field(default_factory=list)   # [("TX"|"RX", rung, ok)], newest last
    tx_since: float | None = None    # monotonic time the current key-down was announced
    tx_until: float | None = None    # its expected end (airtime + bracket)
    ptt_alarm: str = ""              # watchdog / unverified release, verbatim
    ptt_released: bool = False       # the station logged a VERIFIED release (`ptt_release`, confirmed) since the alarm
    keyed: bool = False              # this station keyed the transmitter in this run (a key-down, an ID, a ramp, a test)
    rig_silent: bool = False         # the release could not be verified, but nothing was ever keyed: the rig is not answering
    data_rungs: list = field(default_factory=list)   # the rungs DATA key-downs flew (the robust-only note reads them)
    started_mono: float | None = None
    finished: bool = False

    # ------------------------------------------------------------------ TX indicator
    def tx_state(self, now: float | None = None, running: bool = True) -> str:
        """``"tx"`` / ``"rx"`` / ``"unknown"`` / ``"off"``. See the module docstring."""
        if self.ptt_alarm:
            # An alarm holds the indicator amber until the station is gone AND it logged a verified release (bench
            # 2026-12-06: amber persisted after a watchdog trip's confirmed release and the process exit).
            return "off" if (not running and (self.ptt_released or self.rig_silent)) else "unknown"
        if not running:
            return "off"
        if self.tx_until is None:
            return "rx"
        now = time.monotonic() if now is None else now
        if now <= self.tx_until + TX_GRACE_S:
            return "tx"
        return "unknown"

    @property
    def progress(self) -> float | None:
        """0..1 of the send stream acknowledged (sender), None before the first DATA."""
        if self.role == "initiator" and self.stream_bytes:
            return min(1.0, max(0.0, (self.stream_acked or 0) / self.stream_bytes))
        return None

    @property
    def robust_only(self) -> bool:
        """Every DATA key-down so far on the robust rungs: the moment to show the antenna note (§4.4). The opening
        CONNECT is robust by design (`--robust-establish`), so it says nothing about the path (bench 2026-12-06: the
        note showed during every call's CONNECT)."""
        return bool(self.data_rungs) and all(rung_family(r) == "robust" for r in self.data_rungs)


def _frames(rec: dict) -> list[str]:
    fr = rec.get("frames")
    return [str(f) for f in fr] if isinstance(fr, list) else []


class ContactReducer:
    """Feed it station events and stdout lines; read ``.view``.

    ``serve`` mode runs several sessions in one process: a ``session`` record closes the
    current contact into :attr:`history` and the next ``peer`` record opens a fresh one, so
    the screen never shows the last contact's numbers under the next contact's callsign.
    """

    def __init__(self, role: str = "", session_id: int | None = None, target: str = ""):
        self.view = ContactView(role="" if role == "tnc" else role, session_id=session_id,
                                target=target, phase="starting" if role else "idle",
                                started_mono=time.monotonic() if role else None)
        self.history: list[ContactView] = []
        self._role = role
        self._session_id = session_id
        self._target = target
        # The activity list (owner 2026-12-06: "a step by step log where we are saying what's happening"): one line
        # per thing the station did or heard, station-wide (it outlives each contact), and the step under way with
        # the instant it began, so the console shows a live clock on it.
        self.activity: deque = deque(maxlen=200)
        self._drive_warned: set[str] = set()   # bands whose uncalibrated drive was said once (U10)
        self.current: dict | None = None
        self.next_target: str = ""           # the always-on station's Send: who the next call is to

    # ------------------------------------------------------------------ events
    def on_event(self, rec: dict, now: float | None = None) -> ContactView:
        now = time.monotonic() if now is None else now
        ev = rec.get("event")
        v = self.view
        if self._role == "tnc" and ev == "start":
            # Pat mode: the TNC runs one station session per CONNECT or LISTEN, all into one log; each
            # `start` opens a contact with the role every record carries.
            if v.started_mono is not None and (v.keydowns or v.peer or v.finished):
                self.history.append(v)
            role = str(rec.get("role") or "")
            tgt = self.next_target if role == "initiator" else ""
            if role == "initiator":
                self.next_target = ""
            v = self.view = ContactView(role=role, session_id=self._session_id, target=tgt, started_mono=now)
        elif v.finished and ev in ("peer", "tx", "rx"):
            # serve mode: a new contact after a closed one
            self.history.append(v)
            v = self.view = ContactView(role=v.role if self._role == "tnc" else self._role,
                                        session_id=self._session_id, target=self._target,
                                        phase="listening", started_mono=now)
        handler = getattr(self, f"_ev_{ev}", None)
        if handler:
            handler(v, rec, now)
        self._narrate(v, rec, now)
        return v

    # ------------------------------------------------------------------ activity
    def _log(self, text: str, kind: str = "info", wall: float | None = None) -> None:
        self.activity.append({"wall": time.time() if wall is None else wall, "text": text, "kind": kind})

    def _doing(self, text: str, now: float, *, bound_s: float | None = None) -> None:
        self.current = {"text": text, "since": now, "bound_s": bound_s}

    def _narrate(self, v, rec: dict, now: float) -> None:
        """One plain line per step (the station's own records, in order). Listening between contacts is one line,
        not one per receive window."""
        ev = rec.get("event")
        who = v.peer or v.target or "the other station"
        last = self.activity[-1]["text"] if self.activity else ""
        if ev == "start":
            if rec.get("role") == "initiator":
                self._log(f"Calling {v.target}" if v.target else "Calling", "step")
                self._doing("Getting ready to call", now)
            elif last != "Listening for calls":
                self._log("Listening for calls", "idle")
                self.current = None
        elif ev == "listen_before_call":
            waited = float(rec.get("waited_s") or 0.0)
            self._log(f"Channel busy; waited {waited:.0f} s for it to clear" if waited >= 1
                      else "Channel clear", "info")
        elif ev == "limp_mode":
            band = rec.get("band") or "this band"
            if v.role == "initiator" and band not in self._drive_warned:
                # once per band in a station's run: the station logs it on every call (U10; A13's limp mode)
                self._drive_warned.add(band)
                self._log(f"Limp mode on {band}: not calibrated, so the safe level and no fastest modes. "
                          f"Calibrate drive for full output", "warn")
        elif ev == "drive_calibration":
            self._log("Drive calibrated" + (": natural drive" if rec.get("uncapped")
                                            else f": peak {rec.get('peak')}" if rec.get("peak") is not None
                                            else ": no safe drive found"), "step")
        elif ev == "tx":
            frames = _frames(rec)
            what = ("CONNECT" if "CONNECT" in frames else "the answer" if "CONNECT_ACK" in frames
                    else f"{rec.get('stream_bytes') or ''} B of data".strip() if "DATA" in frames
                    else "the close" if "DISCONNECT" in frames else "an acknowledgement" if "ACK" in frames
                    else plain_frames(frames) or "a frame")
            bps = rec.get("info_bps")
            air = float(rec.get("airtime_s") or 0.0)
            rung = rec.get("rung")
            how = " · ".join(x for x in (
                f"rung {rung}{' (robust)' if rung is not None and rung_family(rung) == 'robust' else ''}"
                if rung is not None else "", f"{bps:,.0f} bps" if bps and bps >= 10 else
                (f"{bps:.1f} bps" if bps else ""), f"{air:.1f} s" if air else "") if x)
            self._log(f"Transmitting {what}" + (f" · {how}" if how else ""), "tx")
            self._doing(f"Transmitting {what}", now, bound_s=air or None)
        elif ev == "turn_timing":
            self._doing(f"Waiting for {who}'s reply", now)
        elif ev == "rx":
            frames = [f for f in _frames(rec) if f]
            if rec.get("heard") and frames:
                snr = rec.get("snr4k_db")
                rung = rec.get("rung_used")
                tail = " · ".join(x for x in (f"rung {rung}" if rung is not None else "",
                                              f"{float(snr):+.1f} dB" if snr is not None else "") if x)
                self._log(f"Heard {who}: {plain_frames(frames)}"
                          + (f" · {tail}" if tail else ""), "rx")
                self.current = None
            elif v.role == "initiator" or v.peer:
                self._log(f"Nothing heard from {who} in {float(rec.get('listen_s') or 0):.0f} s", "warn")
        elif ev == "peer":
            self._log(f"Connected to {v.peer}", "ok")
        elif ev == "station_id" and rec.get("keyed"):
            self._log(f"Identifying: CW \"{rec.get('text') or 'DE ' + str(rec.get('callsign') or '')}\""
                      f" · {float(rec.get('keyed_s') or 0):.1f} s", "tx")
        elif ev == "session":
            self.current = None
            if v.phase == "delivered":
                self._log(f"Delivered to {who} ✓", "ok")
            elif v.phase == "received":
                self._log(f"Received {rec.get('delivered_bytes') or 0} B from {who} ✓", "ok")
            elif v.peer or v.role == "initiator":
                self._log(f"Contact ended: {v.detail or v.phase}", "bad")
        elif ev == "ptt_unverified" and v.rig_silent:
            self._log("The rig is not answering CAT: nothing was transmitted", "warn")
        elif ev in ("ptt_unverified", "ptt_watchdog_trip"):
            self._log("PTT hazard: check the transmitter", "bad")

    def _calling(self, v) -> str:
        return (f"calling {v.target}" if v.target
                else "calling whoever is listening on this frequency")

    def _ev_start(self, v, rec, now):
        if v.finished and self._role != "tnc":
            # serve mode: the next session's start follows the last one's close at once; keep the verdict on
            # screen until the next contact opens (bench 2026-12-06: "Received" was never seen)
            v.detail = (v.detail + " · " if v.detail else "") + "listening for the next call"
            return
        v.phase = "calling" if v.role == "initiator" else "listening"
        if self._role == "tnc":
            v.detail = ("calling" + (f" {v.target}" if v.target else "") if v.role == "initiator"
                        else "waiting for a call")
        else:
            v.detail = self._calling(v) if v.role == "initiator" else "waiting for a call"

    def _ev_antenna(self, v, rec, now):
        if rec.get("blocked"):
            v.phase, v.detail = "refused", f"antenna interlock: {rec.get('reason') or 'blocked'}"
        if rec.get("dial_hz"):
            v.dial_hz = float(rec["dial_hz"])

    def _ev_tune(self, v, rec, now):
        # the API's one CAT "set to" (owner 2026-12-06): the dial the rig read back is the station's dial now
        if rec.get("ok") and rec.get("dial_hz"):
            v.dial_hz = float(rec["dial_hz"])

    def _ev_check(self, v, rec, now):
        if rec.get("dial_hz"):
            v.dial_hz = float(rec["dial_hz"])

    def _ev_preflight(self, v, rec, now):
        if rec.get("freq_hz"):
            v.dial_hz = float(rec["freq_hz"])
        v.mode = str(rec.get("mode") or v.mode or "")
        if rec.get("blocked"):
            probs = rec.get("problems") or []
            v.phase = "refused"
            v.detail = "preflight refused: " + ("; ".join(map(str, probs)) or "see the feed")

    def _ev_peer(self, v, rec, now):
        v.peer = str(rec.get("peer_callsign") or "") or "(no callsign)"
        v.phase = "connected"
        v.detail = f"connected to {v.peer}"

    def _ev_tx(self, v, rec, now):
        v.keyed = True
        v.keydowns = int(rec.get("n") or v.keydowns + 1)
        if rec.get("rung") is not None:
            v.rung = int(rec["rung"])
        if rec.get("info_bps") is not None:
            v.info_bps = float(rec["info_bps"])
        for k in ("stream_acked", "stream_bytes", "rx_frontier"):
            if rec.get(k) is not None:
                setattr(v, k, int(rec[k]))
        air = float(rec.get("airtime_s") or 0.0)
        v.tx_since, v.tx_until = now, now + air + KEY_BRACKET_S
        frames = _frames(rec)
        if "DATA" in frames and v.rung is not None:
            v.data_rungs.append(v.rung)
            del v.data_rungs[:-24]
        if "DISCONNECT" in frames:
            v.phase, v.detail = "closing", "closing the session"
        elif "DATA" in frames:
            v.phase, v.detail = "sending", f"sending — {frames.count('DATA')} data frame(s)"
        elif v.phase in ("starting", "listening", "calling") and "CONNECT" in frames:
            v.phase, v.detail = "calling", self._calling(v)
        v.turns.append(("TX", v.rung, True))
        del v.turns[:-24]

    def _ev_turn_timing(self, v, rec, now):
        v.tx_since = v.tx_until = None

    def _ev_rx(self, v, rec, now):
        v.tx_since = v.tx_until = None       # we are listening, so we are not keyed
        heard = int(rec.get("heard") or 0)
        if rec.get("snr4k_db") is not None and heard:
            v.snr_rx_db = float(rec["snr4k_db"])
        frames = _frames(rec)
        if "DATA" in frames and v.phase not in ("closing",):
            v.phase, v.detail = "receiving", f"receiving — {frames.count('DATA')} data frame(s)"
        v.turns.append(("RX", rec.get("rung_used"), bool(heard)))
        del v.turns[:-24]

    # The bring-up and the call's first seconds (bench 2026-12-06: "the UI froze when I pressed START" -- STARTING
    # with nothing else for 20-70 s while the station calibrated, identified and listened before its call).
    def _starting(self, v) -> bool:
        return v.phase in ("starting", "calling", "listening") and not v.peer

    def _ev_ramp_lbt(self, v, rec, now):
        if self._starting(v):
            clear = rec.get("clear")
            v.detail = ("drive calibration: the channel is clear, keying the ramp" if clear
                        else "drive calibration: the sound card would not record; trying once more" if clear is None
                        else "drive calibration: waiting for the channel to clear before the ramp")

    def _ev_station_id(self, v, rec, now):
        if rec.get("keyed"):
            v.keyed = True
        if self._starting(v) and rec.get("keyed"):
            pos = rec.get("position")
            v.detail = ("identifying in CW before the drive ramp" if pos == "calibration"
                        else "identifying in CW")

    def _ev_drive_calibration(self, v, rec, now):
        v.keyed = True                       # the calibration ramp keys
        if self._starting(v):
            v.detail = "drive calibrated" + ("; " + self._calling(v) if v.role == "initiator"
                                            else "; waiting for a call")

    def _ev_listen_before_call(self, v, rec, now):
        if self._starting(v):
            v.detail = ("the channel is busy: the call waits for it to clear" if rec.get("busy")
                        else self._calling(v))

    def _ev_ptt(self, v, rec, now):
        # A key-down outside the data loop's `tx` / `turn_timing` bracket: a CW ID keyed on its own, a drive-ramp step
        # (UI review A2, 2026-12-11). On, with its expected end for the stall guard; off only after a verified release.
        if rec.get("on"):
            v.keyed = True
            v.tx_since, v.tx_until = now, now + float(rec.get("airtime_s") or 0.0) + KEY_BRACKET_S
        else:
            v.tx_since = v.tx_until = None

    def _ev_ptt_release(self, v, rec, now):
        if str(rec.get("verdict")) == "confirmed":
            v.tx_since = v.tx_until = None
            v.ptt_released = True

    def _ev_ptt_watchdog_trip(self, v, rec, now):
        v.ptt_alarm = "Transmission cut off — it ran too long; check the transmitter"
        v.ptt_released = False

    def _ev_ptt_test(self, v, rec, now):
        v.keyed = True

    def _ev_ptt_unverified(self, v, rec, now):
        if not v.keyed:
            # Bench 2026-12-07: the app started with the rig switched off, and the station's PTT-off check found
            # `rigctld` silent before anything had been keyed. Nothing was transmitted; the rig is off or unplugged.
            where = f" on {rec['device']}" if rec.get("device") else ""
            v.rig_silent = True
            v.ptt_alarm = (f"The rig is not answering CAT{where}. Nothing was transmitted. Switch it on or check its "
                           f"cable, then start the station.")
            return
        v.ptt_alarm = "Transmitter may still be keyed — switch the radio to receive now"
        v.ptt_released = False

    def _ev_session(self, v, rec, now):
        v.finished = True
        v.tx_since = v.tx_until = None
        v.keydowns = int(rec.get("keydowns") or v.keydowns)
        v.retransmits = rec.get("retransmits")
        v.delivered_bytes = rec.get("delivered_bytes")
        v.goodput_bps = rec.get("goodput_bps")
        if rec.get("peer_snr_final") is not None:
            try:
                v.snr_peer_db = float(rec["peer_snr_final"])
            except (TypeError, ValueError):
                pass
        failed = bool(rec.get("integrity_failed") or rec.get("peer_integrity_abort"))
        v.integrity = "failed" if failed else ("verified" if rec.get("stream_crc") else "")
        if v.role == "responder":
            ok = bool(rec.get("delivered_bytes")) and not failed
            v.phase = "received" if ok else "failed"
        else:
            ok = bool(rec.get("delivery_complete") or (rec.get("done") and not rec.get("gave_up")))
            v.phase = "delivered" if ok and not failed else "failed"
        v.detail = _outcome_sentence(v, rec)

    # ------------------------------------------------------------------ stdout
    def on_line(self, line: str) -> ContactView:
        """Stdout is shown raw in the details feed and never parsed for state (§4.1)."""
        return self.view

    def on_exit(self, rc: int) -> ContactView:
        v = self.view
        v.tx_since = v.tx_until = None
        if v.phase in ("delivered", "received", "failed", "refused"):
            return v
        if rc == 2:
            v.phase, v.detail = "refused", v.detail or "preflight refused"
        elif rc in (3, 4):
            v.phase = "failed"
            v.ptt_alarm = v.ptt_alarm or "PTT hazard: check the transmitter"
        elif rc < 0 or rc in (130, 143):
            v.phase, v.detail = "stopped", "stopped"
        else:
            v.phase = "failed" if rc else "stopped"
            v.detail = v.detail or f"station exited (rc={rc})"
        return v


def _outcome_sentence(v: ContactView, rec: dict) -> str:
    if rec.get("integrity_failed"):
        return "integrity check failed; data rejected"
    if rec.get("peer_integrity_abort"):
        return "the peer's integrity check failed"
    if v.phase == "delivered":
        return "the peer confirmed every byte"
    if v.phase == "received":
        n = rec.get("delivered_bytes") or 0
        return f"{n} B" + (", verified" if v.integrity == "verified" else "")
    if rec.get("gave_up"):
        return "gave up: path too weak, or no peer"
    if v.role == "responder":
        return "no data received"
    return "not delivered"
