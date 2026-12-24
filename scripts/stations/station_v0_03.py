#!/usr/bin/env python3
"""Station v0.03 — the consolidated station. One file, both roles, the whole ladder.

Generation v0.03 of the live-station lineage (``docs/reference/station_versions.md``). Where v0.01 was
stop-and-wait behind a fixed listen window and v0.02 added the burst-mode turn protocol, this
one closes the last gap: **it flies the rate ladder instead of a hand-built waveform.**

What that consolidation buys, all of it previously unreachable from the field:

* **Rate adaptation on air.** The rung comes from the SNR the *peer* measured and reported;
  both ends derive the same rung from the same report, so no new wire field is needed
  (``arq/frame.py`` already specifies ``snr_q`` as "so the peer adapts its TX rate").
* **Real telemetry.** v0.01 and v0.02 reported a hardcoded 10.0 dB on the wire and never
  measured Doppler, so adaptive burst sizing was inert and the field log's SNR was fiction.
  The SNR here is measured by the receiver and matches the channel to ~0.1 dB in sim.
* **One PHY.** ``arq.phy.RungLink`` builds every rung; the station never picks a waveform.
  The ~16% gap between the ladder and the deployed BPSK framing closes by construction.
* **Chase combining that actually runs**, the wide 6/20 equalizer, and a ``--t2`` switch —
  all of which reach the air for the first time because they hang off the ladder.

Bounded by construction: rate selection cannot open a session on an hour-long frame
(``selectable_rungs``), and cannot pick a rung whose block size would re-cut chunks already
in flight (``session_rungs``). Both were real defects (``docs/reference/prd_turn_protocol.md`` §9).

  --role initiator --message TEXT   connect and send
  --role responder                  listen, receive, acknowledge
  --dry-run                         prove the whole stack on a mock loopback, no hardware
  --dry-run-snr DB                  loopback SNR@4k; lower it to exercise the failure paths
  --allow-voice-mode                the override for the bring-up check's mode checks, which
                                    otherwise REFUSE to transmit on a rig that is not set
                                    up to modulate from the sound card (todo 0.8)
  --t2                              receiver-side switch, safe to set at one end only
  --no-crawl-detector               turn off the split-baud preamble detector that resolves a crawl
                                    burst at its detected end, not the ceiling (default on, every
                                    window; --crawl-detector-scope idle limits it to idle windows)

Audio: --audio-device N or --auto-audio. PTT: --rig-model/--rig-port (Hamlib) or --vox.

Architecture of this generation: ``docs/reference/station_v0_03.md`` — paired with this code
by ``radio/tests/test_station_v0_03_doc.py``, which asserts its pinned facts against the live
modules. Change a constant here and that test fails until the doc is updated.
"""
import argparse
import contextlib
import dataclasses
import json
import os
import shutil
import sys
import threading
import time

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

from arq.frame import FRAME_VERSION, FrameType, quantize_doppler, quantize_snr
from arq.link import AdaptiveLink, DeliveryFeed, absorb_window, feed_outer_loop
from arq.link import refit_for_rung
from modem.channel_busy import ChannelBusyDetector
from modem.passband import PassbandModem
from arq.phy import RungLink, cap_natural_drive, session_rungs
from arq.stack import StackSettings, build_stack   # the one wiring (owner GO 2026-11-25)
from arq.rate_control import DEFAULT_LADDER
from arq.streaming_rx import KEYUP_GUARD_S, StreamingReceiver, commanded_listen_floor_s, gapless_lookback_s
from arq.turn import DEFAULT_FADE_HOLD_S, DetectedAckRx, TurnConfig, TurnRole, TurnSession, TurnState
from radio.band_plan import check_transmit     # the keying interlock — EVERY path (2026-09-21)
from radio.antenna import DUMMY, AntennaGuard, antenna_setting, check_antenna  # 2026-09-28
from radio.hardware import _classify_preflight   # the shared preflight classifier (todo 0.8)
import radio.station_config as station_config
from radio.station_env import load_dotenv, station_default, station_default_int
from radio.station_id import (CW_WPM, ID_INTERVAL_S, IdTimer, NoCallsignError, cw_duration_s,
                              excise_cw_tone, id_text, leading_id_end_s, normalise_callsign,
                              render_cw)
from radio.hardware import (TEARDOWN_BUDGET_S, PreflightReport, PttNotReleased, PttRelease,
                            PttWatchdog, TxArmError, ptt_hazard_fields, release_ptt)

STATION_VERSION = "0.03"   # see docs/reference/station_versions.md; the wire is `arq.frame` v9 (version nibble 10)

# Process exit codes, assigned once for the whole station (todo 0.2/0.4/0.8; the GUI
# imports these). 0 = clean, 1 = session failure (gave up / truncated receive), and:
EXIT_PREFLIGHT = 2        # usage error, or the bring-up preflight refused to transmit
EXIT_PTT_UNVERIFIED = 3   # teardown could not verify the transmitter is un-keyed
EXIT_WATCHDOG = 4         # the PTT watchdog tripped and latched
EXIT_AUDIO = 5            # the sound card stopped and will not come back by itself (2af): terminal, as 3 and 4
# Re-exported from radio.hardware so the station's teardown and the GUI's SIGINT grace
# are derived from ONE number (radio/hardware.py: 12.0 release + 6.0 close + 2.0 = 20.0).
# scripts/gui/procs.SIGINT_GRACE_S must stay >= this + 1.0; a test in each half pins it.
TEARDOWN_BUDGET_S = TEARDOWN_BUDGET_S

# CFO-wrap guidance (WS6.8). The Schmidl-Cox acquisition pulls in a carrier frequency offset
# only within ~±75 Hz at the deployed baud; past that the estimator wraps and decode collapses.
# Warn once the measured |CFO| crosses this margin so a dial mistune or rig drift is named in
# the log as an operator fault, not lost as a silent decode failure. Dial discipline: both ends
# on the same USB dial to <10 Hz keeps CFO far from the edge.
CFO_WRAP_WARN_HZ = 60.0

#: The session log's schema version, carried on every record as ``schema`` (BACKLOG O6). Bump it when
#: a field is removed or renamed or its meaning changes; adding a field or an event does not bump it.
#: The events and their fields are documented in `docs/reference/station_v0_03.md` "The session log",
#: and `radio/tests/test_station_v0_03_doc.py` fails if a logged event is missing there.
LOG_SCHEMA_VERSION = 1


#: Callables handed every session-log record as it is written, with its wall time (``sink(rec, wall)``): the TNC
#: daemon's own bookkeeping. A sink never sees a raise and never delays the record. Empty in a station run from the
#: command line.
LOG_SINKS: list = []
#: The same, with the record's end offset in the log file (``sink(rec, wall, off)``; ``off`` None without a file): the
#: station daemon's live event stream (`station_api.py`, `prd_ui_design_system_2026-12-06.md` §2.10a), whose ``watch``
#: replays the file from an offset (UI review A1, owner 2026-12-12). A list of its own, so a two-argument sink is never
#: handed a third (the TNC's `_note` was, and the swallowed raise left its inbox filing blind, the console e2e).
LOG_OFFSET_SINKS: list = []
#: One record at a time, file and sinks: the stream's order is the file's, so an offset names one place in both.
_LOG_LOCK = threading.Lock()


class SessionLog:
    """Append-only JSONL record of one on-air session.

    A field campaign is a sweep -- power, distance, mode -- and a sweep whose results live in
    terminal scrollback cannot be tabulated, overlaid on the sim curve, or re-read six months
    later to settle an argument. Every record carries its own operating point (``tag``,
    ``watts``, ``distance_m``), so a row is self-describing and the campaign is just a
    concatenation of runs. Never raises: a logging fault must not take a station off the air.
    """

    def __init__(self, path: str | None, meta: dict):
        self.path, self.meta = path, meta
        self.t0 = time.time()

    def __call__(self, event: str, **fields) -> None:
        wall = time.time()
        rec = {"t": round(wall - self.t0, 3), "event": event, "schema": LOG_SCHEMA_VERSION,
               **self.meta, **fields}
        with _LOG_LOCK:
            off = None
            if self.path:
                try:
                    with open(self.path, "a") as fh:
                        fh.write(json.dumps(rec, default=str) + "\n")
                        off = fh.tell()          # the record's end: a client that has it resumes from here
                except Exception:
                    off = None
            for sink in list(LOG_SINKS):
                try:
                    sink(rec, wall)
                except Exception:                # noqa: BLE001 -- a client's fault never reaches the station
                    pass
            for sink in list(LOG_OFFSET_SINKS):
                try:
                    sink(rec, wall, off)
                except Exception:                # noqa: BLE001
                    pass


def _progress_fields(sess) -> dict:
    """Byte progress at a key-down, for the `tx` record (O10 S3, `prd_alpha_operator_ui_and_installer.md`
    §4.2): ``stream_acked`` / ``stream_bytes`` are the send stream's acknowledged frontier and its length
    (framing, seal and padding included, so their ratio is the transfer's progress, not a payload count),
    ``rx_frontier`` the received byte frontier. Read-only; a session without them logs nothing."""
    try:
        return {"stream_acked": int(sess.stream_acked), "stream_bytes": int(sess.stream_appended),
                "rx_frontier": int(sess.rx_frontier)}
    except Exception:  # noqa: BLE001 - an instrument never takes a station off the air
        return {}


def _payload(args) -> bytes:
    """What the initiator sends: ``--message-file``'s bytes (read once in ``main``) or the ``--message`` text."""
    payload = getattr(args, "payload", None)
    return payload if payload is not None else (args.message or "").encode()


def _record_inbox(args, sess, log_path=None) -> None:
    """H-file: the responder's durable record of a session in ``--inbox`` (`radio.inbox`).

    Only a verified delivery is written as a payload (``received_data`` is the stream-CRC-checked message); a
    session that heard a peer and did not deliver leaves a sidecar saying why; one that heard no peer writes
    nothing (`docs/reference/prd_file_send_2026-11-06.md` §3)."""
    inbox = getattr(args, "inbox", None)
    if not inbox or sess.role is not TurnRole.RESPONDER:
        return
    from radio.inbox import write_delivery
    peer = getattr(sess, "peer_callsign", "") or ""
    data = sess.received_data()
    # 4g: a stream a plain station adopted (`TurnSession.adopted_stream`) never carries a completion marker; its records
    # are each CRC-verified as they arrive, and the caller closing the session cleanly ends the transfer.
    stream_done = bool(getattr(sess, "adopted_stream", False) and sess.done and not sess.gave_up)
    delivered = bool((sess.delivery_complete or stream_done) and data)
    if not (delivered or peer or sess.integrity_failed):
        return
    try:
        side = write_delivery(inbox, data=data, delivered=delivered,
                              reason="integrity_failed" if sess.integrity_failed else "incomplete",
                              peer_callsign=peer, session_id=getattr(sess, "session_id", None),
                              extra={"log": log_path})
    except OSError as e:
        # The session is over and its PTT released; a full disk must not turn a delivery into a crash. The
        # `received:` line above is still on stdout.
        print(f"*** INBOX WRITE FAILED ({inbox}): {e} ***", file=sys.stderr, flush=True)
        return
    print(f"  inbox -> {os.path.join(str(inbox), side['payload'] or side['sidecar'])}"
          f"{'' if delivered else ' (nothing delivered: ' + side['reason'] + ')'}", flush=True)


def _auto_log_path(args) -> str:
    """Default forensic log path for a real outing (WS6.3): a failed outing must be
    debuggable without a second outing, so logging is ON by default — a self-describing,
    timestamped JSONL under results/, never scrollback. Explicit --log overrides; a dry run
    (mock loopback, no radio) does not auto-log."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    call = (getattr(args, "callsign", None) or "N0CALL").replace("/", "-")
    os.makedirs("results", exist_ok=True)
    return os.path.join("results", f"field_{call}_{stamp}_s{args.session_id}.jsonl")


_CRAWL_COUNTS = ("crawl_detections", "crawl_detect_decodes", "crawl_detect_hits", "crawl_detect_stale",
                 "crawl_detect_refused", "crawl_detect_suppressed", "crawl_detect_replaced", "crawl_detect_outscored",
                 "crawl_detect_rescheduled", "keydown_defers", "keydown_defers_heard", "held_resolutions",
                 # Rule 5's look: a CFAR crossing in it raises the ceiling by a coherent first frame (stack-sim 2026-11-13:
                 # windows with a defer overrun their ceiling by a median 12-23 s, those without by 0.7 s).
                 "coherent_look_probes", "stuck_carrier_resolutions")


def _crawl_counts(streamer) -> dict | None:
    """The streaming receiver's detection counters for the `rx` record, or None before the first streaming turn."""
    acct = getattr(streamer, "acct", None)
    if acct is None:
        return None
    return {k: int(getattr(acct, k, 0) or 0) for k in _CRAWL_COUNTS}


def _dump_rx_audio(rec, fs: float, path_stem: str, n: int, tag: str = "rxfail") -> str | None:
    """Dump one raw RX-audio window to results/ on a decode failure (WS6.3 ring dump).

    A window that should have carried a reply but decoded nothing is the single most useful
    thing to have off-air: it lets acquisition/CFO/SNR be re-run offline without a second
    outing. Bounded per session by the caller. Never raises — forensics must not take the
    station off the air."""
    try:
        import numpy as _np
        out = f"{path_stem}_{tag}_{n}.npy"
        _np.save(out, _np.asarray(rec, dtype=_np.float32))
        return out
    except Exception:
        return None


#: Differential-harness switch (instrument, 2026-11-23): with it set, every streaming receive window's raw audio is
#: dumped beside the log together with the link as it stood when the window opened, so ``scripts/fd_diff.py`` can
#: decode each window offline with the ungated whole-window receiver from the same state and diff the result against
#: what the live receiver logged. Off by default: a pickle per window costs CPU a Pi does not have.
DUMP_ALL_RX_ENV = "FRACTOR_DUMP_ALL_RX"


#: Arrays this large are pickled by reference (``<stem>_const_<key>.npy``, written once per array and content): the
#: LDPC parity-check and generator matrices, ~30 MB each and repeated across every rung's code and decoder objects,
#: made a whole link 340 MB a window (stack-sim mpp15 s2, 2026-11-23); at 1 MB a window still pickled 30 MB of the
#: modems' sub-megabyte reference tables, at 64 KB about 4 MB (~0.1 s on an M2 Pro). A content checksum keys them, so an
#: array that changed (a chase accumulator) is written again, never served stale.
SNAPSHOT_CONST_BYTES = 1 << 16
_SNAPSHOT_CONSTS: dict = {}


def _const_key(arr) -> str:
    """A key for one large array: identity, shape, dtype and a strided checksum of its content."""
    flat = arr.reshape(-1)
    probe = flat[:: max(1, flat.size // 4096)]
    chk = float(np.sum(probe.astype(np.float64))) if probe.size else 0.0
    return f"{id(arr):x}_{'x'.join(map(str, arr.shape))}_{arr.dtype.str.strip('<>|=')}_{abs(hash(chk)) % 10**10}"


def _snapshot_link(link, sess, path_stem: str | None = None) -> tuple[bytes | None, dict]:
    """The link pickled as the window opens, and what an offline receive needs that the pickle cannot carry.

    ``build`` attaches two closures over the session (the detected-ACK arming test and the peer-ID excision); they are
    detached for the pickle and restored at once, and the window's values for them saved instead (``fd_diff`` rebuilds
    the excision from ``peer_id``). The session's two receive arguments (``idle``, ``expect_control``) ride along.
    With ``path_stem``, arrays of :data:`SNAPSHOT_CONST_BYTES` or more are saved once beside it and pickled by key.
    Never raises: forensics must not take the station off the air."""
    meta: dict = {}
    try:
        import io as _io
        import pickle as _pickle

        class _Pickler(_pickle.Pickler):
            def persistent_id(self, obj):            # noqa: D401 -- the pickle hook
                if path_stem is None or not isinstance(obj, np.ndarray) or obj.nbytes < SNAPSHOT_CONST_BYTES:
                    return None
                key = _const_key(obj)
                if key not in _SNAPSHOT_CONSTS:
                    np.save(f"{path_stem}_const_{key}.npy", obj)
                    _SNAPSHOT_CONSTS[key] = True
                return ("const", key)

        fns = (getattr(link, "detected_ack_armed_fn", None), getattr(link, "pre_receive", None))
        meta = dict(detected_ack_armed=(bool(fns[0]()) if callable(fns[0]) else None),
                    peer_id=peer_id_text(sess), expect_control=bool(sess.expects_control),
                    idle=bool(sess.is_idle))
        # The short CONNECT's address closure (4b) rides as its window's value, so a replay parses as the station did.
        from arq.frame import FixedAddress  # noqa: PLC0415
        addr_fn = getattr(link, "connect_address_fn", None)
        link.detected_ack_armed_fn, link.pre_receive = None, None
        link.connect_address_fn = FixedAddress(addr_fn()) if callable(addr_fn) else None
        try:
            t0 = time.perf_counter()
            buf = _io.BytesIO()
            _Pickler(buf, protocol=5).dump(link)
            blob = buf.getvalue()
            meta["pickle_s"] = round(time.perf_counter() - t0, 4)
        finally:
            link.detected_ack_armed_fn, link.pre_receive = fns
            link.connect_address_fn = addr_fn
        return blob, meta
    except Exception as e:  # noqa: BLE001 -- an instrument
        meta["error"] = f"{type(e).__name__}: {e}"[:200]
        return None, meta


def _dump_window(rec, snapshot: tuple[bytes | None, dict], path_stem: str, n: int, fs: float) -> str | None:
    """Write one window's audio (``_win_<n>.npy``), its opening link (``.pkl``) and the metadata (``.json``); the
    stem, or None. Never raises."""
    try:
        blob, meta = snapshot
        stem = f"{path_stem}_win_{n}"
        np.save(stem + ".npy", np.asarray(rec, dtype=np.float32))
        if blob is not None:
            with open(stem + ".pkl", "wb") as fh:
                fh.write(blob)
        with open(stem + ".json", "w") as fh:
            json.dump(dict(meta, n=int(n), fs=float(fs)), fh)
        return stem
    except Exception:  # noqa: BLE001 -- an instrument
        return None


def _dump_doppler_record(link, path_stem: str, n: int) -> str | None:
    """Save the Doppler tracker's input, the buffered per-frame channel snapshots, beside the log (2p, 2026-11-21).

    The power estimator read 1.07 Hz on the bench's static FTX-1F -> IC-7300 path and 0.00 the other way
    (`doppler_power_f4_2026-11-21.md`); the snapshots say whether the received power moves with the transmitter, the
    receiver's AGC or the frame boundaries, which no log field can. Both estimators' answers are saved with it, so a
    record re-scores offline under either. Bounded by the caller; never raises (forensics must not take the station
    off the air)."""
    try:
        import numpy as _np
        from modem.doppler import (estimate_doppler_spread_hz, estimate_doppler_power_hz,
                                   calibrate_power_doppler_hz)
        tr = link._doppler_tracker
        frames = [_np.asarray(f) for f in tr._buf]
        if not frames or tr._dt_s is None:
            return None
        bursts = _np.asarray(list(tr._burst_of), dtype=int)
        recs = [_np.vstack([f for f, b in zip(frames, bursts) if b == u]) for u in _np.unique(bursts)]
        raw = estimate_doppler_power_hz(recs, tr._dt_s)
        out = f"{path_stem}_dopsnaps_{n}.npz"
        _np.savez(out, snaps=_np.vstack(frames), frame_len=_np.array([f.shape[0] for f in frames]), burst_of=bursts,
                  dt_s=tr._dt_s,
                  complex_hz=_np.nan if (v := estimate_doppler_spread_hz(_np.vstack(frames), tr._dt_s)) is None else v,
                  power_raw_hz=_np.nan if raw is None else raw,
                  power_hz=_np.nan if (c := calibrate_power_doppler_hz(
                      raw, float(_np.median([r.shape[0] * tr._dt_s for r in recs])))) is None else c)
        return out
    except Exception:
        return None


def _state_label(sess: TurnSession) -> str:
    """The station's turn-state label for the log: ``listening`` / ``idle`` / ``active``.

    This is what makes :class:`~arq.turn.TurnState`'s LISTENING member load-bearing on the
    deployable rather than merely assigned (register row `turn_state_listening`, P2 D-14
    row 15): the station *branches* on ``sess.is_listening``, so an operator reading the log
    can tell a station waiting out a lost handoff (a session exists, the peer owns the turn)
    from one that has heard nothing at all (no session). A line that merely printed the state
    name would satisfy neither the operator nor the register.
    """
    if sess.is_listening:
        return "listening"
    if sess.is_idle:
        return "idle"
    return "active"


def _log_peer_once(log: SessionLog, sess: TurnSession, seen: set, echo: bool = True) -> None:
    """Log the peer's frame-v4 identity once, at the CONNECT / CONNECT_ACK transition.

    Frame v4 carries the peer's callsign, its capability byte and its declared Doppler
    operand, and until now **nothing on the deployed path read any of them** (register rows
    `v4_peer_callsign`, `v4_peer_capabilities`, `v4_negotiated_doppler`; review 2026-09-05
    R8 r5). A field log that cannot say who answered, what they can do, or which Doppler
    operand the pair agreed on cannot settle those questions after the outing.

    One record per session, fired on the first burst that carries the handshake — the
    callsign may legitimately be empty (a peer that sent none), so the capability byte is
    part of the trigger.

    The field is ``peer_callsign``, not ``callsign``: every record already carries OUR
    callsign from ``SessionLog.meta``, so a ``callsign`` key here would silently overwrite it
    in this one record (invisible on a loopback where both ends share a call, wrong on air),
    and ``scripts/gui/procs.format_event`` strips ``callsign`` as session meta — the peer's
    identity would never reach the operator's feed. The other two keys are as specified.
    """
    if id(sess) in seen or not (sess.peer_callsign or sess.peer_capabilities):
        return
    seen.add(id(sess))
    # `stream_crc` (owner gate 2026-09-28): whether the peer's own capability byte agreed the
    # end-to-end message check. False means this pair runs unchecked -- a pre-gate peer -- and
    # that has to be visible in the log, not inferred from a missing field.
    log("peer", peer_callsign=sess.peer_callsign, caps=sess.peer_capabilities,
        negotiated_doppler_hz=sess.negotiated_doppler_hz,
        stream_crc=bool(sess.stream_crc_confirmed))
    if echo:
        print(f"  peer: {sess.peer_callsign or '(no callsign)'} "
              f"caps=0x{sess.peer_capabilities:02x} "
              f"negotiated doppler={sess.negotiated_doppler_hz} Hz "
              f"end-to-end crc={'on' if sess.stream_crc_confirmed else 'OFF'}", flush=True)


RX_FAIL_DUMP_CAP = 3        # bound the ring: a few failed windows, not the whole outing
DOPPLER_RECORD_DUMP_CAP = 8  # the tracker's input, one per decoded burst fed (2p instrument, ~0.1 MB each)
#: Dump the window too when its decode ran at least this long, even though it decoded: the slow case
#: is the one to replay (Q-reply, `decode_cost_2026-10-19.md`: a 64-QAM burst's 3 s decode made the
#: reply late and its audio was not kept). Owner 2026-10-19: "yes". Bounded like the miss dumps.
SLOW_DECODE_DUMP_S = 1.5
SLOW_DECODE_DUMP_CAP = 3
#: A window that resolved this long after its decoded burst went off the air is dumped for offline replay (stack-sim
#: 2026-11-11: idle CONNECTs resolved 24-78 s after their end, and no harness reproduced it).
LATE_RESOLVE_DUMP_S = 10.0
LATE_RESOLVE_DUMP_CAP = 3
#: The window a CONNECT decoded in is dumped, once a session, when it ran at least this long: it may hold earlier CONNECTs
#: it missed (stack-sim 2026-11-11, -2 dB@4k: three rung-3 CONNECTs unheard before the rung-7 one, 22.7 s; an idle
#: replay of the same burst heard it in 16 of 16 seeds, so only the real window can say why).
CONNECT_WINDOW_DUMP_S = 15.0
# Wall bound on closing the session's streaming capture. The close runs AFTER the PTT release and
# rig close (serve()'s cleanup order), never inside `_safe_off`, so it cannot delay an un-key and
# is not a term of TEARDOWN_BUDGET_S; the bound only stops a wedged PortAudio stop() from hanging
# serve() between sessions.
CAPTURE_CLOSE_BUDGET_S = 2.0


def _window_stamps(t_open: float, t_close: float, t_open_wall: float, key_t0: dict, *,
                   rx_mode: str, burst_end_mono: float | None = None,
                   burst_end_reason: str | None = None,
                   elapsed_at_stop_s: float | None = None,
                   onset=None, capture_fs: float | None = None) -> dict:
    """The ``rx`` record's window fields, one shape for both receive modes (2026-09-13).

    ``window_close_mono`` is the instant capture STOPPED: the end of the fixed record under
    ``--legacy-rx``, the burst-end resolution under streaming. ``burst_end_mono`` is the
    window's open stamp plus the capture's ``carrier_drop_elapsed_s`` (the start of the sustained
    quiet that ended the burst), ``None`` when no drop was confirmed or under ``--legacy-rx``.

    ``onset_s`` / ``onset_cfar`` / ``span_start_s`` / ``span_anchor`` (streaming only, from the
    burst's ``OnsetEstimate``): where the CFAR localized the burst and where the decoded span
    actually began, in capture seconds. Two strong bursts were lost on air to a late span start
    (2026-09-14 s2b) with nothing in the log that could show it; these make it visible.
    ``span_anchor`` is ``frame`` since the frame-driven receiver (2026-11-22): every decode spans one detected or
    expected frame (the earlier ``cfar`` / ``energy`` / ``carrier_edge`` / ``whole`` anchors went with onset
    localization).
    """
    fs = float(capture_fs) if capture_fs else None
    sample = getattr(onset, "sample", None)
    start = getattr(onset, "span_start", None)
    return dict(
        onset_s=(round(sample / fs, 4) if fs and sample is not None else None),
        onset_cfar=(round(float(onset.cfar), 1) if onset is not None else None),
        span_start_s=(round(start / fs, 4) if fs and start is not None else None),
        span_anchor=getattr(onset, "span_anchor", None),
        window_open_mono=round(t_open, 4),
        window_close_mono=round(t_close, 4),
        window_open_wall=round(t_open_wall, 4),
        last_key_down_mono=(round(key_t0["last_down"], 4) if key_t0.get("last_down") else None),
        last_key_up_mono=(round(key_t0["last_up"], 4) if key_t0.get("last_up") else None),
        rx_mode=rx_mode,
        burst_end_mono=(round(burst_end_mono, 4) if burst_end_mono is not None else None),
        burst_end_reason=burst_end_reason,
        elapsed_at_stop_s=(round(elapsed_at_stop_s, 4) if elapsed_at_stop_s is not None
                           else None))


def turn_timing_record(rx: dict | None, tx: dict, *, airtime_s: float) -> dict:
    """One key-down's turnaround, stage by stage — the ``turn_timing`` record (2026-09-14).

    The ``timing`` record's ``span_s`` is burst end → reply built **plus a fixed 0.3 s**
    (``PTT_ALLOWANCE_S``) that nothing measured, so "SLOT EXCEEDED" could not say where the time
    went, and the key-down's real length was unmeasured too. This record stamps every stage on
    the monotonic clock instead.

    ``rx`` (``None`` for a key-down with no receive before it) carries the peer burst's end
    (``burst_end_mono``), the resolving decode's stamps from ``StreamingReceiver``
    (``resolve_mono``, ``localize_s``, ``decode_s``, ``decode_passes``, ``n_slots``,
    ``speculative_decodes``, ``speculative_s``, ``stop_s``), when capture stopped
    (``window_close_mono``) and when the post-decode body finished
    (``after_decode_done_mono``). ``tx`` carries ``tx_built_mono``, ``run_transaction``'s
    stamps, and the device's ``play`` timing.

    ``reply_latency_s`` — peer burst end to this transmitter confirmed keyed — is the turnaround
    the peer actually waits for. The record is pure arithmetic over those stamps, so it is unit
    tested without hardware; a missing stamp yields ``None``, never a guess.
    """
    def d(a, b):
        return round(float(b) - float(a), 4) if a is not None and b is not None else None

    rx = rx or {}
    play = tx.get("play") or {}
    burst_end, resolve = rx.get("burst_end_mono"), rx.get("resolve_mono")
    close, after = rx.get("window_close_mono"), rx.get("after_decode_done_mono")
    built = tx.get("tx_built_mono")
    on0, on1 = tx.get("ptt_on_start"), tx.get("ptt_on_done")
    played, released = tx.get("play_done"), tx.get("release_done")
    play_s = d(on1, played)
    rec = dict(
        burst_end_to_resolve_s=d(burst_end, resolve),
        localize_s=rx.get("localize_s"), decode_s=rx.get("decode_s"),
        decode_passes=rx.get("decode_passes"), decode_slots=rx.get("n_slots"),
        pass_costs=rx.get("pass_costs"),
        **{k: v for k, v in rx.items() if k.startswith("budget_")},
        speculative_decodes=rx.get("speculative_decodes"), speculative_s=rx.get("speculative_s"),
        stop_s=rx.get("stop_s"),
        resolve_to_close_s=d(resolve, close),
        after_decode_s=d(close, after),
        tx_build_s=d(after, built),
        to_ptt_s=d(built, on0),
        ptt_on_s=d(on0, on1),
        play_s=play_s,
        airtime_s=round(float(airtime_s), 4),
        play_overhead_s=(round(play_s - float(airtime_s), 4) if play_s is not None else None),
        release_s=d(played, released),
        keyed_s=d(on0, released),
        release_verdict=tx.get("release_verdict"), release_attempts=tx.get("release_attempts"),
        play_path=play.get("path"), first_feed_delay_s=play.get("first_feed_delay_s"),
        out_xruns=play.get("out_xruns"),
        dac_wait_s=play.get("dac_wait_s"),
        reply_latency_s=d(burst_end, on1),
        stamps_mono={k: (round(float(v), 4) if v is not None else None) for k, v in (
            ("burst_end", burst_end), ("resolve", resolve), ("window_close", close),
            ("after_decode_done", after), ("tx_built", built), ("ptt_on_start", on0),
            ("ptt_on_done", on1), ("play_done", played), ("release_done", released))},
    )
    return rec


def _feed_busy_detector(busy, rec, cap_fs) -> None:
    """Hand one listen window's audio to the A8 sensor. Never raises into the receive loop.

    ``rec`` is an ndarray on the blocking path and a zero-argument callable (the streaming
    capture's ``stop``) on the streaming one — resolved here rather than at the call site so
    both receive paths bill the sensor identically. A sample rate that disagrees with the
    detector's is a re-bind, not a resample: the floor EMA and every threshold are per-band
    power figures and carrying them across a rate change would compare two different statistics.

    Silent on every failure. A sensor fault must not break receive — the same reasoning as
    ``TurnSession._channel_is_busy``'s fail-open, one layer out.
    """
    try:
        audio = rec() if callable(rec) else rec
        if audio is None:
            return
        audio = np.asarray(audio, dtype=float).ravel()
        if audio.size == 0 or not np.all(np.isfinite(audio)):
            return
        if cap_fs is not None and abs(float(cap_fs) - float(busy.fs)) > 1.0:
            busy.fs = float(cap_fs)
            busy.reset()
        busy.update(audio)
    except Exception:
        return


def crawl_detector_setting(args) -> bool | str:
    """The receiver's ``crawl_detector`` value from ``--crawl-detector`` and its scope."""
    if not getattr(args, "crawl_detector", True):
        return False
    return "idle" if getattr(args, "crawl_detector_scope", "all") == "idle" else True


#: Consecutive receive windows of exactly-zero audio after which the station stops rather than
#: run a session deaf. macOS hands a capture opened outside the GUI session, or one disturbed while
#: devices re-enumerate, exact zeros with no error (`RF-bench` 2026-10-07: a whole 1267 s session
#: heard nothing, `acq_peak` None in every window, and nothing on the console said why).
DEAD_INPUT_ABORT_WINDOWS = 2
#: A span shorter than this is not judged: every real window is seconds long.
DEAD_INPUT_MIN_S = 0.5


class DeadInput(SystemExit):
    """The capture delivered exact zeros for :data:`DEAD_INPUT_ABORT_WINDOWS` windows running."""


def log_peer_version_once(holder, link, log) -> None:
    """W-v5 B3 (T2's `version_mismatch_log`): a CRC-valid frame of another version is a real peer that has not
    upgraded; its fields differ, so nothing it sends is parsed. Said once a session (``holder`` keeps the flag)."""
    if link.peer_version_mismatch is None or getattr(holder, "_version_logged", False):
        return
    seen = link.peer_version_mismatch
    holder._version_logged = True
    log("peer_version_mismatch", seen=int(seen), ours=int(FRAME_VERSION))
    print(f"  !! a peer is speaking frame v{seen}; this station speaks v{FRAME_VERSION}. "
          f"Its frames are ignored: both ends must run the same version.", flush=True)


class RxTurn:
    """Everything the live loop does with a window AFTER the decode — one turn's post-decode body.

    Factored out of :func:`live` (WS2 wiring prep) so the sim gate (``scripts/run_station_sim.py``)
    runs the station's own post-decode path rather than a re-implementation of it, and so the
    streaming receive hands its ``(heard, meas, used)`` to the same code the blocking record does.
    Since WS2 step 3 ``live()`` receives through :meth:`receive_streaming` by default and through
    ``dev.record`` + :meth:`after_decode` under ``--legacy-rx``.

    The per-SESSION state the body carries across turns lives here: the OLLA feed's high-water
    mark, the once-per-session peer record, and the bounded RX-fail dump counter.
    ``verbose=False`` silences the operator prints only (a sim harness); the JSONL record, the
    session update and the OLLA feed are identical either way.

    A plain class, not a dataclass: several tests load this station by FILE PATH via importlib
    without registering it in ``sys.modules``, and ``dataclasses`` resolves field annotations
    through ``sys.modules[cls.__module__]`` — which is absent there.
    """

    _DEFAULT_FEED = object()

    def __init__(self, link: AdaptiveLink, sess: TurnSession, log: SessionLog, *,
                 verbose: bool = True, feed=_DEFAULT_FEED, scheduled_end: bool | None = None,
                 crawl_detector: bool | str = True, continuous_rx: bool = True):
        self.link = link
        # Gapless receive (prd_frame_driven_receiver_2026-11-22.md §3.2, `arq.streaming_rx.gapless_lookback_s`): a
        # window that follows no key-down of ours opens where the last one's search stopped -- ARDOP demodulates
        # continuously except while it keys. `--no-continuous-rx` turns it off.
        self.continuous_rx = bool(continuous_rx)
        self._idle_empty_prev = False   # the previous window was idle and decoded nothing
        # The frame-driven receiver (prd_frame_driven_receiver_2026-11-22.md §3.2): where the last window's search for
        # new frames stopped, on the monotonic clock. The next window opens there unless this station keyed since.
        self._searched_to_mono: float | None = None
        self._dead_windows = 0          # consecutive windows of exact-zero audio (`_check_dead_input`)
        self.scheduled_end = scheduled_end    # None = the receiver's default (env, else off)
        # The split-baud burst detector (`modem/crawl_burst_detector.py`; owner gate 12, landed
        # opt-in 2026-10-05): `"idle"` (the default since 2026-10-06, continuous receive) runs it on
        # idle windows only, `True` on every window that may decode a crawl burst, `False` never.
        # Handed to the StreamingReceiver; `--no-crawl-detector` is the on-air A/B and kill switch.
        self.crawl_detector = crawl_detector if crawl_detector == "idle" else bool(crawl_detector)
        self.sess = sess
        self.log = log
        self.verbose = verbose
        # `feed=None` disables the OLLA feed (a harness control); the default is a live one.
        self.feed: DeliveryFeed | None = DeliveryFeed() if feed is RxTurn._DEFAULT_FEED else feed
        self.peer_logged: set = set()   # one `peer` record per session (frame v4 identity)
        self.rx_fail_dumps = 0
        self.slow_decode_dumps = 0
        self.late_resolve_dumps = 0
        self.doppler_record_dumps = 0
        self._doppler_burst_dumped = 0
        self.connect_window_dumped = False
        self.streamer: StreamingReceiver | None = None   # built on the first streaming turn
        # A8: the listen-before-talk sensor, or None. Set by `_build` under `--lbt`; fed from
        # `after_decode` only while the session is still opening, which is the only phase the
        # FSM gate consults it in (ARDOP's own scope: "only called while searching for leader").
        self.busy: "ChannelBusyDetector | None" = None
        self.host = None              # a TNC host told BUSY ON / OFF as the verdict changes (set by run_session)
        self._busy_said = False
        # A8: handed to the StreamingReceiver (`StreamingReceiver.ceiling_extension`); set by
        # `live()` to `peer_id_ceiling_extension`. None = the receiver's own ceiling, unchanged.
        self.ceiling_extension = None
        # BACKLOG 4d D1c: handed to the StreamingReceiver (`StreamingReceiver.idle_abort`); set by `run_session` on a
        # TNC-hosted responder to its host's `dial_pending`. None = an idle window runs to its ceiling, unchanged.
        self.idle_abort = None
        # H-file's durable record, written the moment the message completes rather than at the session's end: a
        # responder that had decoded all 20 frames died in its linger (stack-sim 2026-11-10, a stalled capture) and
        # its inbox stayed empty. Set by `live()`; called once.
        self.on_delivered = None
        self.delivered_recorded = False

    def _report_busy(self) -> None:
        """VARA's ``BUSY ON`` / ``BUSY OFF`` to a host, once per change of the listen-before-talk detector's verdict
        (Pat waits while the modem reports BUSY ON before it dials; station PRD §2 item 2). Never raises."""
        host = getattr(self, "host", None)
        now_busy = bool(getattr(self.busy, "busy", False))
        if host is None or now_busy == getattr(self, "_busy_said", False):
            return
        self._busy_said = now_busy
        try:
            host.on_event("busy_on" if now_busy else "busy_off", "")
        except Exception:                         # noqa: BLE001 — a status line must not take the station down
            pass

    def receive_streaming(self, cap, action: "TurnAction", *, n: int, key_t0: dict | None = None,
                          cap_fs: float | None = None, dump_stem: str | None = None,
                          clock=time.monotonic, wall=time.time):
        """One streaming receive window: start the ring, capture to burst end, decode, act.

        The deployable's receive (WS2 step 3). ``cap`` is the session's
        :class:`~radio.streaming.StreamingCapture`, started HERE — the caller has just dropped
        PTT — and ``action.listen_s`` is the timeout CEILING, not a record length: capture stops
        when the peer's burst ends (``end_of_turn`` decoded on a carrier-drop hint), so the reply
        keys a turnaround after the burst instead of after a worst-case window. The decode then
        goes through :meth:`after_decode`, the same body ``--legacy-rx`` uses.

        The onset prior mirrors the wall-clock sim (``arq.wallclock_sim``): ``turnaround`` after
        our key-down in-session, none while idle. The v4 announced count is NOT passed
        (reachability row ``announced_count_stop``). A failed-receive dump writes ``cap.stop()``'s
        FULL record, not the decoded span, so the whole window can be re-run offline.

        Returns ``(next_action, burst, t_stop, burst_end_mono)`` — the monotonic stop instant and
        the burst-end instant the caller's slot check measures from.
        """
        if self.streamer is None:
            self.streamer = StreamingReceiver(self.link, self.sess,
                                              scheduled_end=self.scheduled_end,
                                              crawl_detector=self.crawl_detector,
                                              final_decode_budget=getattr(self, "final_decode_budget", None),
                                              # The real-time budget's detection loop and decode worker (BACKLOG 4c):
                                              # the capture is read and the detectors run while a decode is pending.
                                              decode_worker=True)
            self.streamer.ceiling_extension = self.ceiling_extension
            self.streamer.idle_abort = self.idle_abort
            self.streamer.expected_end_decode = bool(getattr(self, "expected_end_decode", True))
        keyed = bool(action.frames)
        # A reply is expected only after a key-down of ours: a window that follows none (idle, or listening on after a
        # deferred reply) waits for whatever the detectors hear.
        reply_at = None if (self.sess.is_idle or not keyed) else float(self.sess.turnaround_s)
        was_idle = bool(self.sess.is_idle)
        lookback = 0.0
        if self.continuous_rx and not keyed and self._searched_to_mono is not None:
            # Gapless (ARDOP never stops listening except to transmit): open where the last search stopped, never
            # before our own last key-up, within the capture's history ring.
            start = float(self._searched_to_mono)
            last_up = (key_t0 or {}).get("last_up")
            if last_up:
                start = max(start, float(last_up) + KEYUP_GUARD_S)
            lookback = gapless_lookback_s(clock() - start)
        t_open, t_open_wall = clock(), wall()
        if lookback > 0.0:
            cap.start(lookback_s=lookback)
            # The window's clock starts in the past by what the capture granted; back-date the
            # open stamps by the same amount so every logged instant stays on the wall clock.
            granted = float(getattr(cap, "lookback_s", 0.0) or 0.0)
            t_open, t_open_wall = t_open - granted, t_open_wall - granted
        else:
            cap.start()
        self._win_snapshot = (_snapshot_link(self.link, self.sess, dump_stem)
                              if os.environ.get(DUMP_ALL_RX_ENV) and dump_stem is not None else None)
        _rx_c0 = time.process_time()      # instrument 2026-11-23: receive CPU a window (falsifier 5)
        burst = self.streamer.capture_burst(cap, action, reply_at)
        self._rx_cpu_s = time.process_time() - _rx_c0
        _searched = getattr(burst, "searched_to_elapsed_s", None)
        self._searched_to_mono = t_open + float(_searched if _searched is not None else burst.elapsed_at_stop_s)
        self._check_dead_input(burst.span, n)
        self._idle_empty_prev = was_idle and not any(h is not None for h in burst.heard)
        t_stop = clock()
        # The burst-end instant: the decoded burst's off-air end (the frame-driven receiver has no carrier tracker; a
        # carrier drop, where a backend still reports one, wins).
        _end_el = (burst.carrier_drop_elapsed_s if burst.carrier_drop_elapsed_s is not None
                   else getattr(burst, "decoded_end_elapsed_s", None))
        burst_end = (t_open + float(_end_el)) if _end_el is not None else None
        # The decoded burst's off-air instant, from its frames: R's lateness when the carrier tracker
        # confirmed no drop, which at depth is every window (deep re-fly 4, `RF-bench` 2026-10-25).
        _dec_end = getattr(burst, "decoded_end_elapsed_s", None)
        _dec_start = getattr(burst, "decoded_start_elapsed_s", None)
        burst.timing = dict(getattr(burst, "timing", None) or {}, decoded_end_mono=(
            t_open + float(_dec_end) if _dec_end is not None else None),
            peer_burst_s=(float(_dec_end) - float(_dec_start)
                          if _dec_end is not None and _dec_start is not None else None))
        window = _window_stamps(t_open, t_stop, t_open_wall, key_t0 or {}, rx_mode="streaming",
                                burst_end_mono=burst_end,
                                burst_end_reason=burst.burst_end_reason,
                                elapsed_at_stop_s=float(burst.elapsed_at_stop_s),
                                onset=burst.onset, capture_fs=self.streamer.fs)
        window["qrm_gap_line"] = self.streamer.last_gap_line
        # The streaming capture's own input over/underflows this window (the `xrun` field reads the legacy device, so on
        # this path it was always None): a decode failure with one flagged is a card fault (bench 2026-11-29, s325's slip).
        window["cap_xruns"] = getattr(cap, "xruns", None)
        # Audio the card delivered and nobody read before its ring filled (BACKLOG 2t): the blocking ring's overflow flag,
        # counted per read. Until 2026-12-12 the callback form lost a block at any 10.7 ms stall (`CAPTURE GAP`, ADC stamps).
        # A duplex station keeps the callback form (owner 2026-12-12), whose loss is a block the card never delivered: a
        # jump in the blocks' ADC timestamps (s334), counted only where the stream stamps them.
        gaps = cap.adc_gap_summary() if (hasattr(cap, "adc_gap_summary") and getattr(cap, "out_device", None)
                                         is not None) else None
        window["cap_adc_gaps"] = None if gaps is None else gaps[0]
        window["cap_adc_gap_max_s"] = None if gaps is None else round(gaps[1], 4)
        if gaps is not None and gaps[0]:
            print(f"  CAPTURE GAP: {gaps[0]} block(s) missing from the capture this window, the largest "
                  f"{gaps[1] * 1000:.1f} ms (ADC timestamps)", flush=True)
        ovf = cap.overflow_summary() if hasattr(cap, "overflow_summary") else None
        window["cap_overflows"] = None if ovf is None else ovf[0]
        if ovf is not None and ovf[0]:
            print(f"  CAPTURE OVERFLOW: {ovf[0]} read(s) found the capture ring overflowed this window "
                  f"(a stall longer than the ring; audio lost)", flush=True)
        # A card that stopped calling back for 2 s and was reopened this window, its dead time zero-filled
        # (`SoundCardStreamingCapture._recover_stall`; RF-bench 2026-12-03 s365 died on one instead).
        window["cap_stall_reopens"] = getattr(cap, "stall_reopens", None)
        window["cap_pa_reinits"] = getattr(cap, "portaudio_reinits", None)   # of them, after a daemon restart (2ab)
        # A stream that kept calling back with only zeros, re-initialised this window (2ab's second mode, RF-bench
        # 2026-12-04 s385: a coreaudiod restart left the capture deaf without a stall).
        window["cap_dead_content"] = getattr(cap, "dead_content_reopens", None)
        if window["cap_dead_content"]:
            print(f"  CAPTURE DEAD: the sound card delivered only zeros in window {n}; PortAudio was re-initialised "
                  f"and the card reopened {window['cap_dead_content']}x", flush=True)
        if window["cap_stall_reopens"]:
            print(f"  CAPTURE STALL: the sound card stopped delivering in window {n}; its stream was reopened "
                  f"{window['cap_stall_reopens']}x and the dead time zero-filled", flush=True)
        window["lookback_s"] = round(float(getattr(cap, "lookback_s", 0.0) or 0.0), 3) \
            if lookback > 0.0 else 0.0
        next_action = self.after_decode(
            burst.heard, burst.meas, burst.used, keyed=keyed, n=n,
            slots=self.streamer._decode_slots(burst.span), listen_s=action.listen_s,
            window=window, rec=cap.stop, cap_fs=cap_fs, dump_stem=dump_stem, dev=cap,
            decode_s=(getattr(burst, "timing", None) or {}).get("decode_s"))
        return next_action, burst, t_stop, burst_end

    def _check_dead_input(self, span, n: int) -> None:
        """Fail loud on a dead capture: log and print every exact-zero window, stop after
        :data:`DEAD_INPUT_ABORT_WINDOWS` in a row. Band noise is never exactly zero, so this cannot
        fire on a quiet channel; it fires on the macOS silent-capture failure, which otherwise looks
        like a station that simply hears nothing."""
        x = np.asarray(span) if span is not None else np.zeros(0)
        if x.size < int(DEAD_INPUT_MIN_S * float(self.streamer.fs)) or np.any(x):
            self._dead_windows = 0
            return
        self._dead_windows += 1
        self.log("dead_input", n=n, consecutive=self._dead_windows, samples=int(x.size))
        print(f"  DEAD INPUT: window {n} captured exact zeros ({x.size} samples, "
              f"{self._dead_windows} in a row) -- the audio input is not delivering", flush=True)
        if self._dead_windows >= DEAD_INPUT_ABORT_WINDOWS:
            raise DeadInput(
                f"DEAD INPUT: {self._dead_windows} receive windows of exact zeros. The capture is "
                f"not live: on macOS start the station inside the GUI session's tmux (an "
                f"ssh-started process records silence), and keep the input device list stable.")

    def after_decode(self, heard: list, meas: float, used, *, keyed: bool, n: int, slots: int,
                     listen_s: float, window: dict | None = None, rec=None,
                     cap_fs: float | None = None, dump_stem: str | None = None,
                     dev=None, decode_s: float | None = None) -> "TurnAction":
        """Log the window, update the session (station order), feed OLLA; return the next action.

        ``keyed`` — this station keyed a burst before the window (a decode miss is then worth a
        raw-audio dump). ``n`` / ``slots`` / ``listen_s`` / ``window`` — the ``rx`` record's
        caller-side fields (``window`` holds the open/close/key stamps, already rounded, in
        record order). ``rec`` / ``cap_fs`` / ``dump_stem`` — the raw window for the WS6.3 dump;
        ``dump_stem=None`` disables it. ``rec`` may be a zero-argument callable (the streaming
        capture's ``stop``), evaluated only when a dump is actually written. ``dev`` — the audio
        device (or the streaming capture), read for its xrun flags.
        """
        link, sess, log = self.link, self.sess, self.log
        log_peer_version_once(self, link, log)
        got = [h for h in heard if h is not None]
        if got:
            if self.verbose:
                print(f"  RX rung {used}: {len(got)} frames "
                      f"[{', '.join(f.type.name for f in got)}]  SNR {meas:+.1f} dB "
                      f"(combines {link.combines})", flush=True)
            # CFO-wrap guidance (WS6.8): a decode near the ±75 Hz Schmidl-Cox pull-in edge is
            # one dial nudge from silent loss. Name it while the link still works.
            cfo = link.last_cfo_hz
            if self.verbose and cfo is not None and abs(cfo) > CFO_WRAP_WARN_HZ:
                print(f"  !! CFO {cfo:+.0f} Hz nears the ±75 Hz pull-in edge — check the dial "
                      f"(both ends same USB freq); drift past ±75 Hz drops decode.", flush=True)
        elif keyed and dump_stem is not None and self.rx_fail_dumps < RX_FAIL_DUMP_CAP:
            # We keyed a burst and the reply window decoded nothing (WS6.3): dump the raw RX
            # audio so acquisition/CFO/SNR can be re-run offline — the failure a second outing
            # would otherwise be needed to reproduce. Bounded per session.
            dumped = _dump_rx_audio(rec() if callable(rec) else rec, cap_fs, dump_stem,
                                    self.rx_fail_dumps + 1)
            if dumped:
                self.rx_fail_dumps += 1
                if self.verbose:
                    print(f"  RX decode miss on the reply window — dumped to {dumped} "
                          f"({self.rx_fail_dumps}/{RX_FAIL_DUMP_CAP})", flush=True)
        if (got and decode_s is not None and float(decode_s) >= SLOW_DECODE_DUMP_S
                and dump_stem is not None and self.slow_decode_dumps < SLOW_DECODE_DUMP_CAP):
            dumped = _dump_rx_audio(rec() if callable(rec) else rec, cap_fs, dump_stem,
                                    self.slow_decode_dumps + 1, tag="slow")
            if dumped:
                self.slow_decode_dumps += 1
                log("slow_decode_dump", n=n, decode_s=round(float(decode_s), 3), path=dumped)
                if self.verbose:
                    print(f"  slow decode ({float(decode_s):.2f} s) — window dumped to {dumped} "
                          f"({self.slow_decode_dumps}/{SLOW_DECODE_DUMP_CAP})", flush=True)
        w = window or {}
        late = None
        if None not in (w.get("burst_end_mono"), w.get("window_open_mono"), w.get("elapsed_at_stop_s")):
            late = float(w["elapsed_at_stop_s"]) - (float(w["burst_end_mono"]) - float(w["window_open_mono"]))
        elif got and all(isinstance(h, DetectedAckRx) for h in got) and w.get("elapsed_at_stop_s") is not None:
            # A detected ACK has no burst-end stamp, and should end long before its window's ceiling: one that resolved
            # past it lost the time (stack-sim 2026-11-11: 35.2 s against ~3.5 s, layer arm only, untraced).
            late = float(w["elapsed_at_stop_s"]) - float(listen_s)
        if got and dump_stem is not None and self.late_resolve_dumps < LATE_RESOLVE_DUMP_CAP and late is not None:
            if late >= LATE_RESOLVE_DUMP_S:
                dumped = _dump_rx_audio(rec() if callable(rec) else rec, cap_fs, dump_stem,
                                        self.late_resolve_dumps + 1, tag="late")
                if dumped:
                    self.late_resolve_dumps += 1
                    log("late_resolve_dump", n=n, late_s=round(late, 2), path=dumped)
        stop_s = w.get("elapsed_at_stop_s")
        if (got and dump_stem is not None and not self.connect_window_dumped and stop_s is not None
                and float(stop_s) >= CONNECT_WINDOW_DUMP_S
                and any(getattr(f, "type", None) is FrameType.CONNECT for f in got)):
            dumped = _dump_rx_audio(rec() if callable(rec) else rec, cap_fs, dump_stem, 1, tag="connect")
            if dumped:
                self.connect_window_dumped = True
                log("connect_window_dump", n=n, stop_s=round(float(stop_s), 2), path=dumped)
        win_dump = None
        snap = getattr(self, "_win_snapshot", None)
        if snap is not None and dump_stem is not None and rec is not None:
            self._win_snapshot = None
            self._win_dumps = int(getattr(self, "_win_dumps", 0)) + 1    # its own count: idle windows repeat ``n``
            win_dump = _dump_window(rec() if callable(rec) else rec, snap, dump_stem, self._win_dumps,
                                    cap_fs or 48000.0)
        acq = link.last_acq
        # Sound-card over/underrun FLAGS for this window (todo 0.5) — PortAudio
        # OR-accumulates them across callbacks, so this is "at least one of kind K
        # happened somewhere in this call", never a count and never a position. A
        # decode failure with an xrun flagged is a card fault, not a path fault, and
        # that distinction was previously unavailable off-air.
        _status = getattr(dev, "status_dict", None)
        log("rx", n=n, rung_used=used, slots=slots, heard=len(got),
            olla_db=(round(float(link._ctl.snr_offset_db), 3) if getattr(link, "_ctl", None) is not None else None),
            listen_s=round(float(listen_s), 3),
            **(window or {}),
            # Which of the three things this station was doing when the window closed
            # ("listening" / "idle" / "active") — a branch on `sess.is_listening`, see
            # `_state_label`. A silent window means something different in each.
            state=_state_label(sess),
            xrun=((_status() or None) if callable(_status) else None),
            frames=[f.type.name for f in got],
            # The streaming receiver's detection accounting, cumulative for the session (instrument, 2026-11-11).
            crawl=_crawl_counts(self.streamer),
            snr4k_db=(round(float(meas), 2) if np.isfinite(meas) else None),
            cfo_hz=(round(link.last_cfo_hz, 1) if link.last_cfo_hz is not None else None),
            clock_ppm=(round(link.last_clock_ppm, 1) if getattr(link, "last_clock_ppm", None) is not None else None),
            doppler_meas_hz=(round(link.last_doppler_hz, 3)
                             if link.last_doppler_hz is not None else None),
            combines=link.combines, anchor_rescues=link.anchor_rescues,
            # Conditional whitening (opt-in): cumulative second decodes and wins. The window's
            # own reply-gap verdict rides `window` as `qrm_gap_line` (streaming path only).
            whiten_fb_runs=getattr(link, "whiten_fallback_runs", None),
            whiten_fb_won=getattr(link, "whiten_fallback_won", None),
            control_rung_rescues=link.control_rung_rescues,
            short_control_rxs=link.short_control_rxs,
            gated=(acq[2] if acq else None),
            acq_peak=(round(acq[0], 4) if acq and np.isfinite(acq[0]) else None),
            acq_median=(round(acq[1], 5) if acq and np.isfinite(acq[1]) else None),
            gate_skips=link.gate_skips, gate_audit_wrong=link.gate_audit_wrong,
            # Passive scheduled-listen instrument (prd_scheduled_listen.md, PARKED):
            # where in the window the reply actually began vs the naive prediction.
            # Caveat: sample-indexed within the recording; the recording origin itself
            # jitters by ~PTT_ALLOWANCE_S -- measuring that mixture is the point.
            reply_at_s=(round(link.last_reply_at_s, 3)
                        if link.last_reply_at_s is not None else None),
            reply_pred_s=round(sess.turnaround_s, 3),
            # The frame-driven receiver's per-window decode trace (instrument, 2026-11-23).
            reply_trace=getattr(self.streamer, "last_reply_trace", None),
            # The differential harness's window dump (FRACTOR_DUMP_ALL_RX, instrument 2026-11-23), else None.
            win_dump=win_dump,
            # The frame-driven receiver's whole accounting, cumulative for the session (instrument 2026-11-23: the CPU
            # of detection, crawl detection and span decodes, for falsifier 5's attribution).
            rx_acct=(dataclasses.asdict(self.streamer.acct)
                     if getattr(self.streamer, "acct", None) is not None
                     and dataclasses.is_dataclass(self.streamer.acct) else None),
            # Receive CPU inside capture_burst this window (instrument 2026-11-23, falsifier 5), else None.
            rx_cpu_s=(round(self._rx_cpu_s, 4) if getattr(self, "_rx_cpu_s", None) is not None else None))
        _tr = getattr(link, "_doppler_tracker", None)
        if (_tr is not None and dump_stem is not None and _tr._burst != self._doppler_burst_dumped
                and self.doppler_record_dumps < DOPPLER_RECORD_DUMP_CAP):
            self._doppler_burst_dumped = _tr._burst
            _dumped = _dump_doppler_record(link, dump_stem, self.doppler_record_dumps + 1)
            if _dumped:
                self.doppler_record_dumps += 1
                log("doppler_record_dump", n=n, path=_dumped, snapshots=_tr.n_snapshots)
        # ON_BURST SNR CONTRACT: pass the measured SNR to the session UNCHANGED, including NaN
        # from a silent window. TurnSession must ignore (not store, not report) any measurement
        # that is non-finite OR comes from a window where zero frames decoded; wire frames then
        # carry the last REAL measurement. No layer may fabricate a numeric SNR that was not
        # measured (review T4: the fabricated snr_q=0.0 collapsed the peer's rate).
        # Live Doppler (integration): use the fading rate the receiver MEASURED once its tracker
        # has converged (~15 frames of coherent decode), else the DECLARED operand. Conservative:
        # unknown → declared/moderate, never opens the good rungs on a guess. Reciprocity makes
        # this path's value the right fallback for the peer-report direction.
        #
        # DECLARED is the NEGOTIATED operand (frame v4 §1.5), not our own `--doppler`: both ends
        # min() the same wire-grid value, so a pair that declared 0.1 and None no longer predicts
        # two different rungs from the same SNR (the `--doppler` pair-mismatch trap). It falls
        # back to our own declaration when the peer never advertised the capability.
        declared = sess.negotiated_doppler_hz
        eff_doppler = link.last_doppler_hz if link.last_doppler_hz is not None else declared
        # ingest -> on_peer_report -> rechunk -> advance, then the OLLA feed: the ONE shared
        # implementation (`arq.link.absorb_window`) the wall-clock sim and the streaming receiver
        # call too. Re-cutting BEFORE advance builds the burst is what lets the first DATA burst
        # fly at the reported rung instead of the anchor (cold-start anchor-burst fix,
        # `arq/turn.py` issue 1); the reads that need an advanced handshake (peer identity,
        # robust-establish) stay after it.
        # A8: bill this window to the busy sensor BEFORE the session advances, and only while
        # the link is still opening. Two reasons for the scope. The gate only ever fires on the
        # opening CONNECT and its retries, so tracking the band through a live session would cost
        # a full-record materialisation per turn for a verdict nobody reads; and `rec` is a
        # callable here on the streaming path (`cap.stop`), so resolving it is not free.
        # Owner gate 2026-09-27: the time-bounded hold's key-downs also consult the gate, so the
        # sensor is fed while the hold governs too -- otherwise the gate would read a floor last
        # updated before the session opened. `hold_active` is False in any session in which S2
        # never arms, so the steady-state session keeps the old scope and cost.
        if self.busy is not None and (not sess.in_session
                                      or getattr(sess, "hold_active", False)):
            _feed_busy_detector(self.busy, rec, cap_fs)
            self._report_busy()
        action = absorb_window(link, sess, heard, meas, eff_doppler, self.feed,
                               burst_over=((window or {}).get("burst_end_reason")
                                           == "announced_end"))
        if (self.on_delivered is not None and not self.delivered_recorded
                and getattr(sess, "delivery_complete", False) and sess.received_data()):
            self.delivered_recorded = True
            self.on_delivered()
        # The peer's v4 identity, once, as soon as the handshake carries it.
        _log_peer_once(log, sess, self.peer_logged, echo=self.verbose)
        return action


def stack_settings(args) -> StackSettings:
    """The parsed arguments as :class:`arq.stack.StackSettings` (the one wiring, owner GO 2026-11-25,
    `prd_harnesses_2026-11-25.md` §6). Every attribute is read with the default this station has always used for a
    hand-built Namespace (radio/tests, scripts/tests, the TNC): a missing flag is off, which for `--allow-cross-fs`
    and `--robust-establish` is not the parser's default."""
    return StackSettings(
        t2=bool(args.t2),
        taps=getattr(args, "taps", None),
        ceiling_upshift_db=float(getattr(args, "ceiling_upshift", 5.0) or 0.0),
        allow_cross_fs=bool(getattr(args, "allow_cross_fs", False)),
        acq_gate_k=args.acq_gate,
        acq_gate_audit_n=args.acq_gate_audit,
        robust_establish=bool(getattr(args, "robust_establish", False)),
        whiten=bool(getattr(args, "whiten", False)),
        whiten_fallback=bool(getattr(args, "whiten_fallback", False)),
        whiten_fallback_trigger=getattr(args, "whiten_fallback_trigger", "none"),
        known_bits=getattr(args, "known_bits", "crawl"),
        robust_dd_retry=bool(getattr(args, "robust_dd_retry", True)),
        max_burst=args.max_burst,
        turnaround_s=(float(args.turnaround) if getattr(args, "turnaround", None) else TURNAROUND_COLD_S),
        listen_guard_s=(float(args.listen_guard) if getattr(args, "listen_guard", None) else None),
        fade_hold_s=(float(args.fade_hold_s) if getattr(args, "fade_hold_s", None) is not None else None),
        no_progress_s=(float(args.no_progress_s) if getattr(args, "no_progress_s", None) is not None else None),
        detected_ack=bool(getattr(args, "detected_ack", True)),
        reply_sized_search=bool(getattr(args, "reply_sized_search", True)),
        anchor_slot_cap=getattr(args, "anchor_slot_cap", 2) or None,
    )


def build(args, *, link_cls=None) -> tuple[AdaptiveLink, TurnSession]:
    """The whole stack: adaptive ladder link + burst-mode turn protocol, through the one wiring (`arq.stack`).

    This function maps the arguments to settings, builds the station's own sensors (the listen-before-talk detector,
    the turnaround history) and wires the station-side hooks (the CW-ID excision, the session clock); the link, its
    `TurnConfig` and its `TurnSession` are `arq.stack.build_stack`'s, the same door every harness uses. ``link_cls``
    is an instrument's link factory (`scripts/run_station_id_tolerance.py` pins a ladder with one), passed through."""
    settings = stack_settings(args)
    role = TurnRole.INITIATOR if args.role == "initiator" else TurnRole.RESPONDER
    data = _payload(args) if role is TurnRole.INITIATOR else b""
    # A8: the FSM gate (`TurnConfig.channel_busy`, `arq/tests/test_listen_before_talk.py`) now
    # has a detector bound to it (`modem/channel_busy.py`). The notice below is no longer "this
    # flag does nothing" but "here is exactly what it can and cannot hear", which is the same
    # obligation: a detector whose sensitivity the operator cannot see is how this station once
    # called a radiating neighbour NOT ON THE AIR.
    # Default ON since the owner gate of 2026-10-13 (CONNECT and its retries only, ARDOP's shape);
    # `getattr` falls back to the parser's default so a hand-built Namespace flies the shipped one.
    busy_holder: list = []

    def _listen_before_talk(link):
        # The band is OURS, not a fixed audio passband: the question is "would I be keying on
        # top of somebody", so a carrier we would not sit on is not our business -- and,
        # symmetrically, a neighbour inside our own emission must not fall outside the window.
        # Taken from the emitter (`PassbandModem.occupied_band_hz`, 150-2850 Hz at the shipped
        # geometry) rather than written down here, so it follows the waveform if that moves.
        # The low edge is clamped at 200 Hz: below it the RRC skirt carries almost no power
        # while mains hum and its first harmonics carry a great deal, and folding those into
        # the in-band figure would make the floor a property of the shack rather than the band.
        anchor = link.link(link.anchor)
        pb_lo, pb_hi = PassbandModem().occupied_band_hz()
        lo = max(200.0, float(pb_lo))
        hi = min(float(pb_hi), 0.5 * float(anchor.fs) - 100.0)
        busy = ChannelBusyDetector(fs=float(anchor.fs), band_hz=(lo, hi))
        print("*** --listen-before-talk is ACTIVE. Scope: the opening CONNECT and its retries, "
              "and the time-bounded hold's key-downs into a silent peer -- never live in-session "
              "data. Reach, measured on rung 3 over 32 seeds per point: "
              "32/32 at +1 dB@4k, 31/32 at 0, ~half at -1, 1/32 at -2, 0/32 at -3, so the 50% "
              "point is about -1 dB@4k and the whole transition is ~2 dB wide. It WILL hear an SSB over, a PACTOR/VARA/ARDOP session or a coherent "
              "Fractor station. It will NOT hear a weak-signal occupant -- FT8, WSPR, or a "
              "Fractor crawl rung, whose floors are 11-20 dB below its reach. An energy detector "
              "has no processing gain; this is a limit of the method, not a setting. "
              "Fails OPEN. ***", file=sys.stderr, flush=True)
        gate = _CallGate(busy)
        busy_holder.append(gate)
        return gate

    # O5-2 (owner 2026-10-23): a host behind the TNC (`scripts/stations/fractor_tnc.py`) makes this a stream session --
    # the host's bytes both ways, open until the host closes or it idles out.
    host = getattr(args, "stream_host", None)
    link, sess = build_stack(
        settings, role=role, data=data, session_id=args.session_id, callsign=args.callsign,
        target=getattr(args, "target", None) or "", declared_doppler=getattr(args, "doppler", None),
        stream=host is not None, idle_close_s=float(getattr(args, "idle_close_s", 0.0) or 0.0),
        channel_busy_for=(_listen_before_talk if getattr(args, "lbt", True) else None), link_cls=link_cls)
    # Say so when a flag the operator passed cannot do anything: the default ladder filter keeps rung 6 off the live
    # station, and without it there is no robust control path to engage (final review should-fix).
    if getattr(args, "robust_establish", False) and not link.robust_control_available:
        print("*** --robust-establish is INERT on this ladder: the crawl rungs (16-18) are "
              "filtered off unless --allow-cross-fs is also passed, so there is no robust "
              "control path to fall back to. ***", file=sys.stderr, flush=True)
    gate = busy_holder[0] if busy_holder else None
    # The sensor rides on the session so every `_build` caller reaches it without a signature
    # change -- several tests and `run_station_sim.py` unpack exactly two values here. The gate too (4f): a long-lived
    # station swaps its kept detector into it (`run_session`).
    sess.busy_detector = gate.det if gate is not None else None
    sess.call_gate = gate
    # A8: the peer keys its CW station ID in front of a burst (as this station does), and a
    # keyed tone anywhere in a decode span defeats coherent acquisition -- measured 0/N with the
    # ID in the span, before or after the burst. So every window this station decodes has the
    # peer's ID removed first, found by the keying pattern of "DE <peer call>" (the callsign
    # frame v4 delivered), never by the tone alone: an unscrambled padded frame codes to a
    # 1500 Hz carrier, and tone-only excision cost every rung-0 DATA frame of the dry run at
    # +25 dB (2026-09-28). Inert (the same array) on a window without the peer's ID, and before
    # the peer's callsign is known. Not a flag: a station that cannot hear through its peer's
    # ID loses the turn after every identification.
    link.pre_receive = lambda audio, fs: excise_cw_tone(
        audio, fs, peer_id_text(sess), STATION_ID_TONE_HZ, trim_leading_id=True)
    # The time-bounded hold's clock (`TurnSession.clock`): the environment's, so the FSM stays
    # clock-free. Inert unless a fade fallback arms and `fade_hold_s > 0` (default 900 s).
    sess.clock = time.monotonic
    return link, sess


def _banner(link: AdaptiveLink, args) -> str:
    return (f"station v{STATION_VERSION} (ladder-native, burst-mode turn protocol)\n"
            f"  callsign={args.callsign} role={args.role} session={args.session_id} k={link.k}\n"
            f"  ladder: rungs {link.rungs} (anchor {link.anchor} = "
            f"{DEFAULT_LADDER[link.anchor].name}, {DEFAULT_LADDER[link.anchor].info_bps:.0f} bps)\n"
            f"  rx={'T/2' if args.t2 else 'symbol-spaced'}")


def dry_run(args) -> int:
    """Prove the whole v0.03 stack on a mock loopback: ladder + turn protocol + PTT."""
    from radio.hardware import MockAudio, MockRig, run_transaction
    from radio.tnc import make_hf_channel

    a_link, A = build(args)
    b_args = argparse.Namespace(**{**vars(args), "role": "responder", "message": "", "payload": None})
    b_link, B = build(b_args)

    rig = MockRig()
    snr = args.dry_run_snr
    # The mock models the CARD, not a rung: it runs at one device rate (48 kHz, what a USB
    # codec actually does) and resamples around each play/record, so ONE channel at that rate
    # is correct for both PHY families. Building the channel at a rung's rate instead is what
    # mis-scaled the noise by 10.8 dB and the CFO by 12x on a crawl rung (R1 / D-9,
    # docs/reference/engineering_review_2026-09-05).
    cap_fs = a_link.capture_fs
    dev = MockAudio(device_fs=48000.0,
                    channel=make_hf_channel(48000.0, cfo_hz=8.0, snr4k_db=snr, seed=1))

    log = SessionLog(getattr(args, "log", None),
                     {"callsign": getattr(args, "callsign", "N0CALL"),
                      "tag": getattr(args, "tag", "") or "dry-run",
                      "watts": getattr(args, "watts", None),
                      "distance_m": getattr(args, "distance_m", None),
                      "role": args.role, "pinned": False, "t2": bool(args.t2),
                      "chase": True, "doppler_declared": args.doppler})
    print(f"=== station v{STATION_VERSION} DRY RUN (mock loopback, CFO 8 Hz, {snr:+.1f} dB) ===")
    print(_banner(a_link, args))
    log("start", ladder=a_link.rungs, anchor=a_link.anchor, k=a_link.k, dry_run=True)
    action, tx, rx = A.start(), (A, a_link), (B, b_link)
    keydowns, rungs = 0, []
    peer_logged: set = set()      # one `peer` record per session, both ends (see live())
    _feeds = {id(A): DeliveryFeed(), id(B): DeliveryFeed()}   # receive-side OLLA, one per end
    for _step in range(40):
        if A.done and B.done:
            break
        heard = []
        # H6: the ladder can move between the turn that BUILT this burst and this one, leaving
        # more frames than the rung can key. `transmit` refuses that burst -- correctly -- and
        # the refusal used to escape into the session loop. Re-cut first; a no-op when it fits.
        action = refit_for_rung(tx[1], tx[0], action)
        if action.frames:
            # built_k pins the encode rung to the block the burst was CUT at: on_burst may
            # move tx_rung across the 972<->1458 boundary after this burst was built, and the
            # session's re-cut lags to the ack-synced safe point, so tx_rung's k can differ
            # from the burst's. Without this a downshift off rung 0 crashes to_bits and an
            # upshift onto it pads silently (review 2026-08-29, burst-k transition hole).
            audio, rung = tx[1].transmit(action.frames, built_k=action.built_k)
            rungs.append(rung)
            fs_tx = tx[1].link(rung).fs     # the KEYED rung's rate, not the anchor's
            got = run_transaction(audio, fs_tx, rig, dev,
                                  record_seconds=audio.size / fs_tx + 0.5,
                                  record_fs=cap_fs)
            heard, meas, _used = rx[1].receive(got, len(action.frames),
                                               idle=rx[0].is_idle,
                                               expect_control=rx[0].expects_control,
                                               fs=cap_fs)
            keydowns += 1
            print(f"  key-down {keydowns}: rung {rung} "
                  f"({DEFAULT_LADDER[rung].info_bps:.0f} bps), {len(action.frames)} frames "
                  f"[{', '.join(f.type.name for f in action.frames)}] -> heard "
                  f"{sum(h is not None for h in heard)}  SNR {meas:+.1f} dB")
            log("tx", n=keydowns, rung=rung, info_bps=DEFAULT_LADDER[rung].info_bps,
                frames=[f.type.name for f in action.frames],
                airtime_s=round(audio.size / fs_tx, 3), **_progress_fields(tx[0]))
            log("rx", n=keydowns, rung_used=rung, slots=len(action.frames),
                heard=sum(h is not None for h in heard),
                state=_state_label(rx[0]),      # the live rx record's field, same place
                snr4k_db=(round(float(meas), 2) if np.isfinite(meas) else None),
                combines=a_link.combines + b_link.combines,
                anchor_rescues=a_link.anchor_rescues + b_link.anchor_rescues)
            # Correct-quantity genie, as in run_station_sim: the transmitter absorbs the receiver's
            # measurement of ITS path and the command it maps to (delivered out of band in a sim; on
            # air the same bytes arrive on the wire, frame v9, which the live loop reads).
            if np.isfinite(meas):
                tx[1].on_peer_report(meas, rx[1].command_for(quantize_snr(meas), quantize_doppler(args.doppler)))
        else:
            meas = float("nan")
        # ON_BURST SNR CONTRACT (see live()): the measurement passes through UNCHANGED,
        # including NaN from a window that decoded nothing; TurnSession guards it. Mirroring
        # the live shape here keeps the sim measuring what the station transmits (review T4).
        # The DECLARED fallback is the NEGOTIATED operand, not our own `--doppler` — same
        # line, same reason, as live(); mirroring it here is what keeps the dry run measuring
        # the station's own wiring.
        declared = rx[0].negotiated_doppler_hz
        eff_doppler = rx[1].last_doppler_hz if rx[1].last_doppler_hz is not None else declared
        # ingest -> re-cut -> advance: the first DATA burst is cut at the peer-reported rung's
        # block before it is built, not left at the anchor (cold-start anchor-burst fix,
        # `arq/turn.py` issue 1). The three rung facts travel together (todo 0.6). `_log_peer`
        # and any state read stay AFTER advance, which is where the handshake advances.
        in_sess = rx[0].in_session              # read BEFORE ingest (silence rule, WS2.y)
        rx[0].ingest(heard, meas, eff_doppler)
        # Same-fs (coherent) block change re-cuts before the build (cold-start fix); a cross-fs
        # downshift keeps the old post-build order (`arq.link.AdaptiveLink.tx_on_anchor_fs`).
        if rx[1].tx_on_anchor_fs:
            rx[0].rechunk(rx[1].tx_k, rx[1].tx_max_burst_frames, rx[1].tx_frame_airtime_s)
            action = rx[0].advance()
        else:
            action = rx[0].advance()
            rx[0].rechunk(rx[1].tx_k, rx[1].tx_max_burst_frames, rx[1].tx_frame_airtime_s)
        _log_peer_once(log, rx[0], peer_logged)
        # OLLA, receive side (WS2.y): bill the burst we just decoded (or the in-session silence)
        # and fold the offset into what we report — the same `feed_outer_loop` absorb_window runs.
        feed_outer_loop(rx[1], rx[0], in_sess, _feeds[id(rx[0])])
        rx[0].snr_report_offset_db = rx[1].olla_offset_db
        tx, rx = rx, tx

    delivered = B.received_data()
    want = _payload(args)
    _record_inbox(args, B)             # the dry run plays both ends, so it proves the inbox too
    ok = delivered == want
    ok_ptt = rig.events[:2] == [("ptt", True), ("ptt", False)]
    print(f"  PTT keyed: {ok_ptt}   key-downs: {keydowns}   rungs used: {sorted(set(rungs))}")
    print(f"  Chase combines: {a_link.combines + b_link.combines}   "
          f"anchor rescues: {a_link.anchor_rescues + b_link.anchor_rescues}")
    print(f"  delivered: {len(delivered)}/{len(want)} bytes, bit-exact={ok}")
    print(f"  closed cleanly: initiator={A.done} responder={B.state.name}")
    log("session", done=bool(A.done and B.done), keydowns=keydowns,
        retransmits=A.retransmits + B.retransmits,
        rung_changes=a_link.rung_changes + b_link.rung_changes,
        combines=a_link.combines + b_link.combines,
        anchor_rescues=a_link.anchor_rescues + b_link.anchor_rescues,
        delivered_bytes=len(delivered), rungs_used=sorted(set(rungs)),
        goodput_bps=0.0, tx_rung_final=a_link.tx_rung, peer_snr_final=a_link._peer_snr)
    print("  " + ("WIRING OK" if ok and ok_ptt else "FAILED"))
    return 0 if ok and ok_ptt else 1


def _listen_guard(s):
    """``--listen-guard`` value: extra patience before seizing the turn, in seconds, 0 < v <= 10.

    Unlike ``--turnaround`` this is purely LOCAL -- it appears only in the listen-window
    computation and never in ``_timing_payload``, so there is no wire encoding to clamp it and no
    negotiation to desynchronise. It therefore has to be set on BOTH ends: it is the LISTENER's
    patience that catches a late reply, and the roles swap between the two directions of a pair.

    Bounded anyway, because it costs cycle time directly: every turn waits this much longer before
    giving up, so an unreasonable value stalls the session rather than fixing it.
    """
    v = float(s)
    if not (0.0 < v <= 10.0):
        raise argparse.ArgumentTypeError(
            f"--listen-guard must be in (0, 10] seconds; got {v}. It is local config with no wire "
            f"limit, but it is paid on every turn -- a large value stalls the cycle.")
    return v


#: The station's turnaround before it has measured its peer's (frame v9, owner 2026-11-28: "measure, don't declare").
#: The old wire byte's top, 2.55 s, so a first window's ceiling covers the slowest keying chain the protocol allowed
#: (the bench seeded 2.5 s by hand, 2q: a declared 0.8 s slot against a 1.2-2.1 s turnaround); two measured replies
#: replace it (`arq.link.absorb_window`). `--turnaround` sets it.
TURNAROUND_COLD_S = 2.55

#: 4b's strong-path improvement (owner 2026-11-28, "win back the strong path"): how old a peer's last measured path may
#: be for a caller to trust it and call that peer coherent first. One HF path fell 6.9 dB in 54 min while another rose
#: 2.5 dB (`docs/bench_results/sky_tests_2026-09-21.md`), so half an hour; a stale or weak entry calls robust.
PEER_PATH_MAX_AGE_S = 1800.0


def _peer_path_record(store: dict, sess, link, now: float) -> None:
    """Keep this session's last measurement of its peer's path (the peer memory): the last decoded frame's SNR and its
    waveform family, by the peer's callsign. A session that never heard a named peer records nothing."""
    peer = (getattr(sess, "peer_callsign", "") or "").upper()
    rung, snr = getattr(link, "_last_rx_rung", None), getattr(link, "_last_rx_snr", None)
    if not peer or rung is None or snr is None or not np.isfinite(snr):
        return
    from arq.rate_control import DEFAULT_LADDER
    store[peer] = {"snr_db": round(float(snr), 2), "family": DEFAULT_LADDER[int(rung)].mode, "t": float(now)}


def _peer_path_says_coherent(store: dict, target: str, now: float) -> bool:
    """Call ``target`` coherent first? Only on a fresh (``PEER_PATH_MAX_AGE_S``) coherent-family reading at or above the
    line a callee answers coherent on (`arq.link.ANSWER_COHERENT_ABOVE_DB`)."""
    from arq.link import ANSWER_COHERENT_ABOVE_DB
    e = store.get((target or "").upper())
    return bool(e and e.get("family") != "robust" and now - float(e.get("t", -1e18)) <= PEER_PATH_MAX_AGE_S
                and float(e.get("snr_db", -1e9)) >= ANSWER_COHERENT_ABOVE_DB)


def _peer_paths(st, args) -> dict:
    """The station's peer memory: held on the bring-up for a long-lived station, loaded from ``--peer-paths`` when one
    is named (and saved there at each session's end). Without the flag it lives only in this process, so harness runs,
    each a fresh process, never inherit one another's paths (A5's shared history file did, 2026-11-21)."""
    store = getattr(st, "peer_paths", None)
    if store is None:
        store = {}
        path = getattr(args, "peer_paths", None)
        if path and os.path.exists(path):
            try:
                store = dict(json.load(open(path)))
            except (OSError, ValueError):
                store = {}
        st.peer_paths = store
    return store


def _turnaround(s):
    """``--turnaround`` value: the cold turnaround, in seconds, 0 < v <= 10, until the peer's is measured (frame v9).

    No wire limit since v9 deleted the declared byte; the bound only refuses a value that would hold a first window open
    for a quarter of a minute past its reply."""
    v = float(s)
    if not (0.0 < v <= 10.0):
        raise argparse.ArgumentTypeError(f"--turnaround must be in (0, 10] seconds; got {v}.")
    return v


def _taps(s):
    """Equalizer span override for the coherent rungs; `None` keeps each rung's shipped value.

    Bounded on purpose. 2560 paired trials (McNemar, 2026-09-13) put T/2 at 12 taps free against
    the shipped 6 (p=0.136, gaining on ccir_good and QPSK) and 20 taps measurably WORSE
    (-50, p=1.65e-13) -- wider is not monotonically better, so a value far outside that band is
    far more likely a typo than an experiment, and it would cost decode time on every frame to
    buy a measured loss.
    """
    try:
        n = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"--taps wants an integer, got {s!r}")
    if not 2 <= n <= 64:
        raise argparse.ArgumentTypeError(
            f"--taps {n} is outside 2..64 — the measured band is 6 (shipped) to 12 (best); "
            "12 -> 20 already costs -50 paired (p=1.65e-13)")
    return n


def taps_pilot_warning(n_taps: int | None, rungs=None) -> str | None:
    """The warning ``--taps N`` earns when N is too wide for some rungs' pilot runs, or ``None``.

    Least squares needs a pilot run of ``2N - 1`` symbols (`modem.turbo_qam` ``_min_run_for``); a
    rung whose runs are shorter is tracked from its preamble alone. Measured (BACKLOG L1-w,
    `ladder_floors_2026-10-09.md`): at 12 taps the calm rungs' 12-symbol runs are skipped, every
    floor rises 0.2-1.7 dB on `moderate`, and on `ccir_poor` rungs 0-1 never reach FER 0.10.
    Derived from each rung's own ``pilot_len``, so it follows the ladder rather than a constant."""
    if n_taps is None:
        return None
    from arq.rate_control import DEFAULT_LADDER
    from arq.phy import selectable_rungs
    from modem.turbo_qam import QAMTurboLink
    need = QAMTurboLink._min_run_for(int(n_taps))
    idx = sorted(selectable_rungs()) if rungs is None else sorted(rungs)
    skipped = [i for i in idx if DEFAULT_LADDER[i].turbo_config is not None
               and DEFAULT_LADDER[i].turbo_config.pilot_len < need]
    if not skipped:
        return None
    return (f"WARNING: --taps {n_taps} needs pilot runs of {need} symbols; rungs "
            f"{', '.join(map(str, skipped))} carry shorter ones, so their equalizer tracks a fading "
            f"channel from the preamble alone (measured: floors +0.2...+1.7 dB on moderate, the calm "
            f"rungs never reach FER 0.10 on ccir_poor; docs/bench_results/ladder_floors_2026-10-09.md). "
            f"The opt-in exists for a static bench path (the FTX-1F receive case).")


def _tx_peak(s):
    """``--tx-peak`` value: a digital peak in (0, 1.0].

    Validated at parse time rather than trusted, because both out-of-range answers fail quietly.
    Above 1.0 the sound card clips every key-down -- the waveform is scaled *to* the peak, so a
    value of 2.0 does not mean "louder", it means half the samples saturate. And 0 is falsy, so it
    would skip the scaling branch entirely and key at the natural amplitude while the forensic log
    recorded a drive setting that never happened -- an unlogged operating point is the exact defect
    class this project keeps rediscovering.
    """
    v = float(s)
    if not (0.0 < v <= 1.0):
        raise argparse.ArgumentTypeError(
            f"--tx-peak must be in (0, 1.0]; got {v}. Above 1.0 clips the sound card (the burst is "
            f"scaled TO this peak, not multiplied by it); 0 or negative would key the natural "
            f"amplitude while logging a drive that was never applied.")
    return v


def _audio_dev(s):
    """``--audio-device`` value: an index, or ``"IN,OUT"`` for a split codec.

    A bare integer parses exactly as before. The pair form exists because some radios enumerate
    capture and playback as two separate CoreAudio devices (the IC-7300: 2-in/0-out and 0-in/2-out),
    which PortAudio addresses as a ``[in, out]`` sequence. :func:`pick_audio` already returns that
    shape under ``--auto-audio``, but auto resolves by probing for the loudest USB codec, which is
    not deterministic when two radios are attached -- so assigning two stations to two specific
    radios on one machine needs the explicit form.

    A device NAME (anything that is not an index or an index pair) is kept as a string and resolved
    inside this process, per direction, against the device list PortAudio snapshotted when the
    station started. Prefer it whenever another process chose the device. Indices are only valid
    in the process that read them: on 2026-09-14 a phone microphone left the CoreAudio table between
    the bench harness resolving "3" and "2,1" and the stations opening them, every index shifted
    down one, and both stations opened the wrong devices. A name that matches more than one device
    in a direction fails closed when opened.
    """
    t = s.strip()
    if not t:
        raise ValueError("empty --audio-device")
    if "," in t:
        a, b = (p.strip() for p in t.split(",", 1))
        if not (a.lstrip("-").isdigit() and b.lstrip("-").isdigit()):
            raise ValueError(f"--audio-device pair must be two indices, got {s!r}")
        return [int(a), int(b)]
    if t.lstrip("-").isdigit():
        return int(t)
    return t


def _audio_resolution(dev) -> dict | None:
    """What THIS process will open for ``dev``: index, name and channels per direction.

    Read from this process's own PortAudio device list, which is the one the streams open against;
    a resolution done by another process may be stale (see :func:`_audio_dev`). ``None`` for an
    audio device that is not a live sound card (the test mocks)."""
    if type(dev).__name__ != "SoundDeviceAudio":
        return None
    import sounddevice as sd
    spec = dev.device
    pair = isinstance(spec, (list, tuple))
    out: dict = {"spec": spec}
    for kind, sub in (("input", spec[0] if pair else spec), ("output", spec[-1] if pair else spec)):
        try:
            d = sd.query_devices(sub, kind=kind)
            out[kind] = {"index": int(d["index"]), "name": str(d["name"]),
                         "channels": int(d[f"max_{kind}_channels"])}
        except Exception as exc:  # noqa: BLE001 - recorded; the open that follows fails loud
            out[kind] = {"error": str(exc)}
    return out


def pick_audio(auto, dev_arg):
    """Find the USB codec that actually hears the radio (v0.01's signal-based resolve)."""
    import sounddevice as sd
    if not auto:
        return dev_arg
    devs = sd.query_devices()
    best = (None, -1.0)
    for i, d in enumerate(devs):
        if d["max_input_channels"] > 0 and "USB Audio" in d["name"]:
            try:
                r = sd.rec(int(48000), samplerate=48000, channels=1, dtype="float32", device=i)
                sd.wait()
                rms = float(np.sqrt(np.mean(r[:, 0] ** 2)))
                print(f"  probe dev {i}: rms {rms:.5f}", flush=True)
                if rms > best[1]:
                    best = (i, rms)
            except Exception as e:
                print(f"  dev {i} err {e}")
    if best[0] is None:
        sys.exit("no live USB codec")
    in_idx = best[0]
    out_idx = in_idx
    if devs[in_idx]["max_output_channels"] == 0:      # split codec (IC-7300): pair adjacent
        for j in (in_idx - 1, in_idx + 1):
            if 0 <= j < len(devs) and devs[j]["max_output_channels"] > 0 \
                    and "USB Audio" in devs[j]["name"]:
                out_idx = j
                break
    print(f"--> audio in={in_idx} out={out_idx} (rms {best[1]:.4f})")
    return [in_idx, out_idx]


class VoxRig:
    """No CAT PTT — the rig's VOX keys on the audio."""

    def ptt(self, on): pass
    def set_frequency(self, hz): pass
    def set_mode(self, m): pass


class SerialPttRig:
    """PTT on a Digirig serial control line (RTS or DTR) — v0.01's proven TX-500 path.

    The TX-500's CAT (TS-2000 emulation over the same Digirig serial) proved unreliable at
    first field bring-up (2026-08-28: freq readback garbage, PTT dead) while the RTS line
    keyed every bench run that day. No CAT means no preflight readback — dial settings are
    the operator's responsibility.
    """

    def __init__(self, port, line="rts"):
        import serial
        self._s = serial.Serial(port)
        self._line = line
        self.ptt(False)   # never come up keyed (some ports assert RTS/DTR on open)

    def ptt(self, on):
        if self._line == "dtr":
            self._s.dtr = bool(on)
        else:
            self._s.rts = bool(on)

    def set_frequency(self, hz): pass
    def set_mode(self, m): pass


# What each problem code means for the operator, in the one sentence the block prints.
# Codes come from radio.hardware.PreflightReport; the policy (which block, which flag
# excuses which) lives here because it is a station decision, not a rig fact.
_PREFLIGHT_REASONS = {
    "cat-dead": "the CAT link is dead (no readback) — check --rig-port/--rig-baud/--rig-model",
    "no-freq": "the rig returned no frequency — CAT is answering but the radio is not",
    "already-keyed": "the transmitter reads KEYED and would not clear — un-key it first",
    "mode-mismatch": "--set-mode did not take; the rig is in a different mode",
    "voice-mode": "the rig is in a VOICE mode, so USB/line audio never reaches the "
                  "modulator (this is the 2026-08-28 failure: 17 s of keyed silence)",
}


#: The emission's 99% width and span above the dial: one home, `radio.band_plan` (moved 2026-12-06 for the UI's
#: frequency selector); the names stay here for the station's callers and tests.
from radio.band_plan import STATION_EMISSION_SPAN_HZ, STATION_OBW_HZ  # noqa: E402


def _band_plan_problem(freq_hz: float | None, jurisdiction: str | None = None,
                       licence_class: str | None = None) -> str | None:
    """Is the dial the rig REPORTS somewhere this station may key? Pure; no I/O.

    **Why this is here and not only in the sounding driver.** On 2026-09-21 a throwaway
    diagnostic keyed 14.050 (CW-exclusive), 14.300 (Maritime Mobile Service Net) and
    7.100 (IARU Region 3 emergency centre of activity), then stuck keyed on the second.
    The band-plan research existed and `radio.band_plan` was written the same day — but
    it was wired into `run_active_sounding.py` **only**, and a guard that protects one
    entry point protects one entry point. This is the deployable: the program an operator
    actually runs, and the one most likely to meet a mistyped dial.

    The check runs on ``report.freq_hz``, which is **read back from the rig**, never on a
    value the caller intended — the other half of the same lesson, where a band-plan check
    cleared 14.118 while the transmitter sat on 14.074.

    Returns the reason to refuse, or ``None``. A rig that reports no frequency is already
    the ``no-freq`` problem and is not this function's to judge.
    """
    if freq_hz is None:
        return None
    problems = check_transmit(float(freq_hz), STATION_OBW_HZ,
                              emission_span_hz=STATION_EMISSION_SPAN_HZ,
                              jurisdiction=jurisdiction, licence_class=licence_class)
    return "; ".join(problems) if problems else None


# --- station identification (A8 ID half, owner gate 2026-09-27 item 4) ----------------- #
#
# `docs/reference/prd_station_identification.md` option C-cw. A CW identifier, "DE <CALL>",
# rendered by `radio/station_id.py` exactly as the sounding harness renders it. No wire change:
# `FrameType` is 3 bits with all eight codepoints used, and a CW ID is readable by ear and by
# any skimmer, which a Fractor frame is not.
#
# Cadence, the US 97.119(a) / ARDOP shape ("at the end of each communication, and at least
# every 10 minutes during it"):
# * the FIRST key-down is not preceded by a CW ID. It is a CONNECT or CONNECT_ACK whose frame-v4
#   payload carries the callsign (WS6.7), and it is the most fragile receive in the protocol
#   (an idle peer acquiring cold). It ANCHORS the 600 s interval instead (`IdTimer.anchor`).
# * a later key-down that would END more than `ID_INTERVAL_S` after the last ID (or the
#   anchor) carries the ID in FRONT of its burst, in the same PTT key-down. It therefore keys
#   only while this station holds the turn, only where the burst itself was allowed to key --
#   the FSM's listen-before-talk gate and the preflight band-plan interlock already approved
#   that key-down -- and never after the burst, where a peer that decoded our end-of-turn
#   would key its reply over the rest of the ID.
# * a session that keyed anything ends with a CLOSING ID: its own key-down after the loop
#   finishes, when no reply is owed to anyone. It re-reads the dial where the rig can report
#   it and runs `check_transmit` on that value. An abort (Ctrl-C, SIGTERM, an exception) keys
#   no closing ID -- an abort means stop transmitting, the harness's rule.
#
# There is deliberately NO flag that disables any of this, and no flag for the interval: an
# interval flag set to a day would be a disable switch by another name. The station refuses
# to start with no callsign or a placeholder (`N0CALL`), so a key-down is never unidentified.
# Not a ruling on the law: whether this satisfies a jurisdiction is the licensee's call.

#: The ID's audio tone: the coherent family's own carrier (`PassbandModem.carrier_hz`), so the
#: ID sits inside the passband the data already occupies and its band-plan check is never
#: looser than the data's. Outside every crawl rung's acquisition preamble (300/420 Hz).
STATION_ID_TONE_HZ = float(PassbandModem.carrier_hz)
#: Silence between the ID and the burst it precedes. Shorter than the peer's carrier-tracker
#: patience (`_CarrierTracker.gone_s`, floored at 0.4 s) so the peer's streaming receiver holds
#: the ID and the burst as ONE carrier, and long enough that the CW's last key-up edge is well
#: clear of the burst's leading edge.
STATION_ID_GAP_S = 0.25
#: The interval. A module constant, not a flag (see above); tests monkeypatch it.
STATION_ID_INTERVAL_S = ID_INTERVAL_S


class StationId:
    """The deployable's CW identifier: what it sends, when it is due, and the audio.

    Built from the operator's callsign through :func:`radio.station_id.normalise_callsign`,
    so constructing one IS the no-callsign refusal: an empty, placeholder (``N0CALL``) or
    unsendable callsign raises :class:`~radio.station_id.NoCallsignError`.
    """

    def __init__(self, callsign: str | None, *, interval_s: float | None = None,
                 clock=time.monotonic, wpm: float = CW_WPM,
                 tone_hz: float = STATION_ID_TONE_HZ, gap_s: float = STATION_ID_GAP_S):
        self.callsign = normalise_callsign(callsign)
        self.text = id_text(self.callsign)
        # The rules the ID's own key-down is checked against: the station's (`--jurisdiction`).
        self.jurisdiction: str | None = None
        self.licence_class: str | None = None
        self.wpm = float(wpm)
        self.tone_hz = float(tone_hz)
        self.gap_s = float(gap_s)
        self.timer = IdTimer(STATION_ID_INTERVAL_S if interval_s is None else interval_s,
                             clock=clock)

    @property
    def duration_s(self) -> float:
        """Airtime of one ID, key edges included (``DE JA1CALL`` at 20 WPM: 5.59 s)."""
        return cw_duration_s(self.text, self.wpm)

    def render(self, fs: float, peak: float) -> np.ndarray:
        return render_cw(self.text, fs, self.tone_hz, wpm=self.wpm, peak=peak)

    def due_before(self, burst_s: float) -> bool:
        """Must the key-down about to go out, ``burst_s`` long, carry the ID in front?

        The first call anchors the interval and answers no (see the block comment above). A
        burst longer than the interval cannot be covered by any schedule; it is clamped, so
        such a key-down simply always carries the ID rather than raising in the live loop.
        """
        if self.timer.last is None:
            self.timer.anchor()
            return False
        upcoming = min(self.duration_s + self.gap_s + float(burst_s), self.timer.interval_s)
        return self.timer.due(upcoming)

    #: How far ahead a station that keys detected ACKs takes its periodic ID onto a full frame (defect 2026-12-01).
    EARLY_ID_HORIZON_S = 300.0

    def on_this_keydown(self, burst_s: float, *, detected_ack: bool, keys_detected_acks: bool) -> bool:
        """Does the key-down about to go out carry the periodic ID?

        Strictly due (:meth:`due_before`): always, whatever the key-down. Otherwise a station that keys detected ACKs
        takes it early, up to :attr:`EARLY_ID_HORIZON_S` ahead, on a full frame: an ID in front of a detected ACK puts
        the code ~6 s into the peer's window, past its 3 s search, and the peer misses it (defect 2026-12-01: on
        real-time stack-sim at -12.5 dB@4k the IC's detected ACK behind its ID was missed on both arms of the same cell,
        code 0 found at lag 6.65 s by a 12 s search and by no 3 s one; on the bench, s354 lost one the same way, each a
        resend). A full frame is located by its preamble behind the ID, as every ID'd DATA frame is. The station's ID
        stays within the interval; a station keying no detected ACKs identifies as before."""
        if self.due_before(burst_s):
            return True
        if detected_ack or not keys_detected_acks:
            return False
        return self.due_before(float(burst_s) + self.EARLY_ID_HORIZON_S)

    def prepend(self, audio: np.ndarray, fs: float) -> np.ndarray:
        """``[ID][gap][burst]`` at the burst's own peak, so the key-down's PEP is unchanged.

        Marks the timer: the ID starts now. The caller's drive scaling (``--tx-peak``) then
        applies to the whole key-down, ID included.
        """
        pk = float(np.max(np.abs(audio))) if np.size(audio) else 1.0
        self.timer.mark()
        return np.concatenate([self.render(fs, pk if pk > 0.0 else 1.0),
                               np.zeros(int(round(self.gap_s * fs))), np.asarray(audio)])

    def closing(self, fs: float, peak: float) -> np.ndarray:
        """The session-end ID, its own key-down. Marks the timer."""
        self.timer.mark()
        return self.render(fs, peak)

    def emission_problems(self, dial_hz: float, fs: float = 48000.0) -> list[str]:
        """`check_transmit` for the ID alone: its measured 99% width, reaching tone + half it."""
        from modem.spectrum import occupied_bandwidth
        obw = float(occupied_bandwidth(self.render(fs, 1.0), fs)["bw99_hz"])
        return check_transmit(float(dial_hz), obw, emission_span_hz=self.tone_hz + obw / 2.0,
                              jurisdiction=self.jurisdiction, licence_class=self.licence_class)


#: Slack on top of the peer's ID airtime when a listen ceiling is widened for it: PTT settle
#: and the tracker's latency, generous because over-estimating costs only a later timeout.
STATION_ID_RX_SLACK_S = 0.5


def peer_id_allowance_s(sess, sid: StationId) -> float:
    """How much a listen ceiling must widen so the peer's burst still fits after its CW ID.

    The peer keys ``[ID][gap][burst]`` when its own interval runs out, which pushes its burst
    one ID later than the ceiling (`TurnSession._listen_for`) was priced for -- measured, a
    rung-3 burst behind the ID was lost to the ceiling under fading at +3 dB@4k when the
    carrier tracker let go during the ID.

    Priced on the peer's callsign as frame v4 delivered it, else on our own and never less than
    8 s (a typical call at 20 WPM is 5-6 s).
    """
    peer = (getattr(sess, "peer_callsign", "") or "").strip()
    try:
        peer_s = cw_duration_s(id_text(peer), sid.wpm)
    except (NoCallsignError, ValueError):
        peer_s = max(sid.duration_s, 8.0)
    return max(sid.duration_s, peer_s) + sid.gap_s + STATION_ID_RX_SLACK_S


def peer_id_text(sess) -> str | None:
    """What the peer's CW ID will send (``DE <CALL>``), from the callsign frame v4 delivered;
    ``None`` while it is unknown or not a sendable callsign -- then nothing is excised."""
    try:
        return id_text(getattr(sess, "peer_callsign", "") or "")
    except (NoCallsignError, ValueError):
        return None


def peer_id_ceiling_extension(sess, sid: StationId):
    """The streaming receiver's ceiling hook: one peer ID longer, only if the window opened on one.

    Consulted once, when the ceiling is about to fire (`StreamingReceiver.ceiling_extension`),
    so a window with no ID in it resolves exactly as before -- measured, an UNconditional
    widening delayed every ceiling-resolved reply by ~6.4 s, which at rung 3 +3 dB@4k and on
    every crawl-rung turn is most turns, not only lost ones. The evidence is the keying
    pattern of the peer's own ``DE <CALL>`` at the head of the window
    (`radio.station_id.leading_id_end_s`).
    """
    def extend(buf, fs: float) -> float:
        if sess.is_idle:
            return 0.0
        found = leading_id_end_s(buf, float(fs), peer_id_text(sess), sid.tone_hz)
        return peer_id_allowance_s(sess, sid) if found is not None else 0.0
    return extend


def rx_action_for_peer_id(action, sess, sid: StationId):
    """``action`` with its listen ceiling widened by :func:`peer_id_allowance_s`, in session.

    For ``--legacy-rx`` only: a blocking record cannot be lengthened once it has started, so
    there the widening is unconditional and every legacy in-session window (and, the legacy
    path keying at window end, every legacy turn) is one peer ID longer. The default streaming
    receive widens only a window that opened on an ID (:func:`peer_id_ceiling_extension`).
    An IDLE window is left alone: a peer never identifies before its first key-down.
    """
    if sess.is_idle or not action.listen_s:
        return action
    return dataclasses.replace(action, listen_s=float(action.listen_s)
                               + peer_id_allowance_s(sess, sid))


#: Listen-before-talk ahead of the drive-calibration ramp: one window must hear no other station before the first
#: ramp key-down (`modem.channel_busy.busy_in_window`), re-listening while it does, up to the bound, then keying anyway
#: (fail open, the CONNECT path's rule: a station that can never transmit is the worse failure).
RAMP_LBT_WINDOW_S = 6.0
RAMP_LBT_MAX_WAIT_S = 180.0


def _ramp_listen_before_talk(dev, busy, fs: float, log, *, window_s: float = RAMP_LBT_WINDOW_S,
                             max_wait_s: float = RAMP_LBT_MAX_WAIT_S, clock=time.monotonic,
                             sleep=time.sleep) -> bool:
    """Wait for a clear window before keying the calibration ramp; ``True`` if one was heard clear.

    ``busy`` is the session's A8 sensor (`--lbt`, default on), read here only for its band; ``None`` (`--no-lbt`)
    skips the listen, as `--no-lbt` skips the CONNECT's.

    A record that raises is not a clear channel (2af, `prd_output_stall_2026-12-11.md` §3 item 3, owner GO
    2026-12-11): s450 logged ``clear=True reason="record failed"`` and keyed its CW ID into a dead card. It re-tries
    once after 2 s, then raises :class:`~radio.streaming.SoundCardDead`, which ends the station on exit 5. The fail-open
    rule stays for its intent, a channel still busy at the bound."""
    if busy is None:
        return True
    from modem.channel_busy import busy_in_window
    from radio.streaming import SoundCardDead
    t0 = clock()
    failed = 0
    while True:
        try:
            audio = dev.record(window_s, fs)
        except Exception as e:                      # noqa: BLE001 -- a sensor fault: once more, then a dead card
            failed += 1
            log("ramp_lbt", clear=None, waited_s=round(clock() - t0, 2), reason=f"record failed: {e!r}",
                attempt=failed)
            if failed >= 2:
                raise SoundCardDead(f"the sound card would not record ({e!r})") from e
            sleep(2.0)
            continue
        dump = os.environ.get("FRACTOR_RAMP_LBT_DUMP")      # an instrument: each listen window, for the record
        if dump:
            try:
                np.save(f"{dump}_{int(round((clock() - t0) * 10)):05d}.npy", np.asarray(audio, dtype=np.float32))
            except Exception:                    # noqa: BLE001 -- a debug dump never stops the station
                pass
        if not busy_in_window(audio, fs, busy.band_hz):
            log("ramp_lbt", clear=True, waited_s=round(clock() - t0, 2))
            return True
        if clock() - t0 >= max_wait_s:
            log("ramp_lbt", clear=False, waited_s=round(clock() - t0, 2), reason="still busy at the bound; keying")
            print("  drive calibration: channel still busy after the wait -- keying the ramp anyway", flush=True)
            return False
        print("  drive calibration: channel busy -- waiting before the ramp", flush=True)


#: 4f (`prd_listen_before_call_2026-11-26.md` §3 item 2): the longest an opening CONNECT waits for a warm detector,
#: seconds of audio. A cold detector reads clear by design (A8 fails open), so a fresh session's first call keyed over
#: whoever was there: on stack-sim a caller keyed 0.18 s after reaching the medium, into a responder's closing CW ID.
#: ARDOP's and VARA's busy detectors listen for the life of the modem; ours listens before the call, from the capture's
#: history first, then live, for at most this long. A warm station pays nothing.
LISTEN_BEFORE_CALL_MAX_S = 5.0


class _CallGate:
    """The session's A8 callback (`TurnConfig.channel_busy`), reading the station's busy detector.

    A callable object rather than the detector's own bound callback, because `TurnConfig` is frozen and the detector
    is the station's (4f §3 item 1): a long-lived station hands the session's gate its kept detector (`run_session`).
    ``cold`` is set by :func:`_listen_before_call` when the listen heard audio but the detector never warmed in its
    bound, which 4f reads as a busy channel: the call defers as A8's busy verdict defers it, until a receive window has
    warmed the detector. A gate that heard no audio at all stays clear (A8 fails open)."""

    def __init__(self, det):
        self.det = det
        self.cold = False

    def __call__(self) -> bool:
        if self.cold and not self.det.warm:
            return True
        self.cold = False
        return bool(self.det.busy)


def _listen_before_call(cap, gate, log, *, max_s: float = LISTEN_BEFORE_CALL_MAX_S, poll_s: float = 0.1) -> dict:
    """Warm the station's busy detector before an opening CONNECT (4f §3 item 2); the record logged.

    The capture's history before the call is heard first (`start(lookback_s)`: a long-lived station has been
    listening the whole time, which is ARDOP's and VARA's always-on detector at no new cost), then live audio until the
    detector is warm or ``max_s`` of audio has passed. Not warm by then reads as busy (`_CallGate.cold`). Never raises:
    a sensor fault must not stop a call (A8's fail-open, one layer out).

    A warm detector hears the history too (BACKLOG 4d, defect fix 2026-12-06). A long-lived station keeps its
    detector across sessions, and nothing feeds it while the station idles, so its verdict is the one it held when the
    last session's last window ended. On the bench (`RF-bench`, 2026-12-01 r6 and 2026-12-06) a back-to-back dial read
    that stale BUSY with 0 s listened, and the call waited out one ~88 s listen window (the detector is fed once per
    window) before it keyed: 89.6 s from Pat's CONNECT to the first key-down on a quiet channel. The history's quiet
    releases a stale BUSY in ``hang_s``, and its occupant still holds one, at no cost in time."""
    det = getattr(gate, "det", None)
    rec = {"warm_before": bool(getattr(det, "warm", True))}
    if det is None or cap is None:
        rec.update(listened_s=0.0, warm=True, busy=bool(getattr(det, "busy", False)))
        log("listen_before_call", **rec)
        return rec
    heard = 0
    muted0 = int(getattr(det, "muted_polls", 0))
    try:
        cap.start(lookback_s=float(max_s))
        try:
            x = np.asarray(cap.read_new(), dtype=float)
            if x.size and np.all(np.isfinite(x)):
                det.update(x)
                heard += x.size
            while not det.warm and heard / float(det.fs) < float(max_s):
                cap.advance(float(poll_s))
                x = np.asarray(cap.read_new(), dtype=float)
                if x.size and np.all(np.isfinite(x)):
                    det.update(x)
                    heard += x.size
        finally:
            cap.stop()
    except Exception as e:                          # noqa: BLE001 -- fail open, as A8 does
        rec["error"] = repr(e)
    # Audio the detector dropped as muted (digital silence, our own muted receiver) is no audio: fail open on it.
    counted = heard - (int(getattr(det, "muted_polls", 0)) - muted0) * int(det.poll_n)
    gate.cold = counted > 0 and not det.warm
    rec.update(listened_s=round(heard / float(det.fs), 2), counted_s=round(max(0, counted) / float(det.fs), 2), warm=bool(det.warm), busy=bool(det.busy),
               cold_defers=gate.cold, floor_db=(None if det.floor_db is None else round(float(det.floor_db), 2)))
    log("listen_before_call", **rec)
    return rec


#: The closing ID listens before it keys (owner 2026-11-29, `prd_closing_id_listen_2026-11-28.md`, found by 4b's
#: falsifier 4: a `--serve` responder keyed its closing ID over the next caller's CONNECT on 9 of 9 sessions). It hears
#: this much of the capture's history first, as the call's listen does, and while the channel is busy defers at most
#: CLOSING_ID_DEFER_MAX_S (the owner's bound). A long-lived station owes it to its next session instead: keyed there
#: once the channel clears or the bound passes, unless a CONNECT is heard first, whose session's own IDs (the periodic
#: 600 s timer, its closing ID) then cover the station.
CLOSING_ID_LISTEN_S = 1.5
CLOSING_ID_DEFER_MAX_S = 60.0


def _closing_id_busy(cap, det, log, *, listen_s: float = CLOSING_ID_LISTEN_S) -> bool:
    """Is the channel busy before the closing ID? The busy detector hears the capture's last ``listen_s`` (a streaming
    capture; without one, its last window's verdict stands). Never raises: a sensor fault keys the ID as before (fail
    open, A8's rule one layer out)."""
    if det is None:
        return False
    try:
        if cap is not None:
            cap.start(lookback_s=float(listen_s))
            try:
                x = np.asarray(cap.read_new(), dtype=float)
                if x.size and np.all(np.isfinite(x)):
                    det.update(x)
            finally:
                cap.stop()
        return bool(det.busy)
    except Exception as e:                          # noqa: BLE001 -- fail open
        log("closing_id_listen", error=repr(e))
        return False


def _wait_until_clear(cap, det, log, *, max_s: float = CLOSING_ID_DEFER_MAX_S, poll_s: float = 0.5) -> float:
    """Re-listen until the busy detector reads clear or ``max_s`` of audio has passed; the seconds waited. A one-shot
    station's closing ID (no next session to owe it to). Never raises."""
    if det is None or cap is None:
        return 0.0
    waited = 0.0
    try:
        cap.start()
        try:
            while waited < float(max_s):
                cap.advance(float(poll_s))
                waited += float(poll_s)
                x = np.asarray(cap.read_new(), dtype=float)
                if x.size and np.all(np.isfinite(x)):
                    det.update(x)
                if not det.busy:
                    break
        finally:
            cap.stop()
    except Exception as e:                          # noqa: BLE001 -- fail open
        log("closing_id_listen", error=repr(e))
    return waited


def _owed_id_due(owed_until: float | None, sess, action, now: float) -> str | None:
    """What a session does this turn about the closing ID the previous one owed: ``None`` nothing owed or not yet,
    ``"drop"`` a CONNECT came first (this session's own IDs cover the station), ``"key"`` key it now (still idle, no
    reply to send, and the channel reads clear or the bound has passed)."""
    if owed_until is None:
        return None
    if not sess.is_idle:
        return "drop"
    if action.frames:
        return None
    det = getattr(sess, "busy_detector", None)
    return "key" if (not bool(getattr(det, "busy", False)) or now >= float(owed_until)) else None


#: The largest measured drop in radiated power (dB) at rung 15's own drive for which bit 6 is sent (A13, the per-rung
#: drive, `prd_calibrated_default_2026-12-11.md` §3 items 1-2): rung 15 keys its own drive (R1's linear pick) and the
#: rest of the coherent family keeps R3's. The receiver prices rung 15 on the SNR it measured on the family's drive;
#: rung 15's step-up margin is 1 dB, so a drop within it cannot make the receiver command a rung 15 the sender's drive
#: cannot carry by more than that margin (§5 L2).
TOP_RUNG_MAX_DROP_DB = 1.0


def _drive_is_calibrated(args, source: str | None) -> bool:
    """A13 §3 item 3: this station keys at a calibrated drive on this band: an operator's `--tx-peak`, a stored
    calibration (``source`` `table`) or a ramp this session (`ramp`). Anything else (DRIVE_SAFE_PEAK on a band with no
    stored calibration, `safe`; `--no-calibrate-drive` with no table, ``None``) is limp mode (§3 item 4): CONNECT
    bit 3 cleared, so neither end maps rung 0 or rung 15 for this station's transmissions."""
    return bool(getattr(args, "tx_peak", None)) or source in ("table", "ramp")


def _flies_top_rung(args, source: str | None, top: dict | None = None) -> bool:
    """Whether this station advertises CONNECT bit 6 and flies rung 15 in its transmit direction (A13 Step 2: on by
    default, `--no-top-rung` the opt-out): only at a calibrated drive (:func:`_drive_is_calibrated`), and on a ramped
    or stored drive only where rung 15's own drive (``top["top_peak"]``) costs at most :data:`TOP_RUNG_MAX_DROP_DB` of
    radiated power against the family's (``top["d_db"]``, measured by the ramp). `--tx-peak` keys every rung at one
    drive, so it qualifies. A table written before the per-rung drive has no ``top_peak``: rung 15 off until the band
    is calibrated again (L0 and §3, `prd_calibrated_default_2026-12-11.md`)."""
    if not getattr(args, "top_rung", True) or not _drive_is_calibrated(args, source):
        return False
    if getattr(args, "tx_peak", None):
        return True
    t = top or {}
    d = t.get("d_db")
    return bool(t.get("top_peak")) and d is not None and float(d) <= TOP_RUNG_MAX_DROP_DB


def _coherent_drive(cal) -> tuple[float | None, bool]:
    """``(peak, natural_ok)`` for the coherent rungs from an R3 calibration that found a drive: R3's decision, the
    natural drive on a rig whose ALC rises gradually (the IC-7300), the cap where a limiter switches in (the FTX-1F).
    Rung 15 keys its own drive (R1's linear pick, A13), so the family is never capped for it (SP-4's whole-family cap,
    2026-10-19 to 2026-12-11, retired: on the IC-7300 it cost every coherent rung 17-20 dB of drive)."""
    if getattr(cal, "uncapped", False):
        return None, True
    return cal.peak, False


def _key_closing_id(sid: StationId, rig, dev, last_keyed: tuple[float, float],
                    run_transaction, log, *, key_t0: dict | None = None,
                    position: str = "closing") -> float | None:
    """Key the session-end CW ID as its own key-down; return its seconds, or None if refused.

    Same PTT path as the data (``run_transaction``: watchdog, ``release_ptt``, fail-closed on
    an unverified release). Same interlock as the harness's ``key_station_id``: where the rig
    can report its dial, it is **read back now** and ``check_transmit`` runs on that value with
    the ID's own width; a rig that can report and does not, or a dial the plan forbids, keys
    nothing. A rig with no CAT readback (VOX, raw-serial PTT) stands exactly where its data
    key-downs stand: on the preflight. Rendered at the last data key-down's keyed peak, so
    the ID's PEP is the data's.
    """
    fs, peak = last_keyed
    dial = None
    getf = getattr(rig, "get_frequency", None)
    if callable(getf):
        try:
            dial = getf()
        except Exception as e:                  # noqa: BLE001 -- refusing is the safe answer
            dial, why = None, f"dial read-back failed: {e!r}"
        else:
            why = "the rig would not report its dial"
        problems = ([why] if dial is None else sid.emission_problems(float(dial)))
        if problems:
            log("station_id", position=position, keyed=False, reason="; ".join(problems))
            print(f"*** closing station ID NOT keyed: {'; '.join(problems)} ***",
                  file=sys.stderr, flush=True)
            return None
    audio = sid.closing(fs, peak if peak > 0.0 else 1.0)
    secs = audio.size / fs
    expect = getattr(rig, "expect_key", None)
    if callable(expect):
        expect(secs)
    if key_t0 is not None:
        key_t0["t"] = key_t0["last_down"] = time.monotonic()
    # The operator UI's TX indicator turns on here, before the key-down, and off only after the release verified
    # (`run_transaction` raises on an unverified one, and the alarm records take over). The data key-down's own
    # bracket is `tx` / `turn_timing`; an ID keyed on its own had none, so the indicator read RX while it keyed.
    log("ptt", on=True, what="id", airtime_s=round(secs, 3))
    try:
        run_transaction(audio, fs, rig, dev)
    finally:
        if key_t0 is not None:
            key_t0["last_up"] = time.monotonic()
            key_t0["t"] = None
    log("ptt", on=False, what="id")
    log("station_id", position=position, keyed=True, text=sid.text, mode="CW", wpm=sid.wpm,
        tone_hz=sid.tone_hz, dial_hz=(int(dial) if dial is not None else None),
        keyed_s=round(secs, 3), count=sid.timer.count)
    print(f"  ID: CW '{sid.text}' {secs:.1f}s ({'session end' if position == 'closing' else position})", flush=True)
    return secs


def _preflight_block(args, report: PreflightReport | None) -> str | None:
    """Should this bring-up refuse to transmit, and why? Pure; no I/O (todo 0.8).

    Fails **closed**: a station that cannot verify its radio is set up to transmit
    does not transmit. One named override, ``--allow-voice-mode``, for the mode checks (a
    rig whose data mode Hamlib cannot name, or a deliberate voice-mode bench run). A rig
    with no data mode at all (TX-500/TS-2000) is a *note* and needs none. ``--no-preflight``
    was deleted 2026-11-25 (owner): it skipped this whole block, and with it the band plan
    for every data key-down (the station-layer research, BACKLOG 4d).

    The **band plan is not excusable**. `--allow-voice-mode` is about modulation; it is no
    reason to key a frequency this station may not use. The only way past it is to tune the
    radio somewhere legal.

    Every argument is read with ``getattr(..., False)``: callers build the Namespace
    by hand (``radio/tests/test_station_serve.py``) and the station's own convention
    is that a missing flag is off, not an AttributeError.
    """
    if report is not None:
        band = _band_plan_problem(report.freq_hz, getattr(args, "jurisdiction", None) or None,
                                  getattr(args, "licence_class", None))
        if band is not None:
            return f"band-plan ({band})"
    if report is None:
        return None
    excused = {"voice-mode", "mode-mismatch"} if getattr(args, "allow_voice_mode", False) else set()
    blocking = [p for p in report.problems if p not in excused]
    if not blocking:
        return None
    return "; ".join(f"{p} ({_PREFLIGHT_REASONS.get(p, 'unknown problem')})"
                     for p in blocking)


#: O5-buf: how long an idle stream turn waits for the host's next writes after BUFFER fell. Pat
#: reacts to a BUFFER line over TCP in milliseconds; 0.3 s covers an ssh tunnel with margin.
STREAM_WRITE_GRACE_S = 0.3


def _ptt_reporting(transact, host):
    """``transact`` with the host told ``ptt_on`` before each key-down and ``ptt_off`` after its verified release, even
    when keying fails: the TNC turns them into VARA's ``PTT ON`` / ``PTT OFF`` lines (`prd_station_ops_2026-11-25.md`
    §2 item 2; Pat keys its own rig on them only when its ``ptt_ctrl`` is set, and the modem keys regardless). Without a
    host it is ``transact`` itself."""
    if host is None or not callable(getattr(host, "on_event", None)):
        return transact

    def _tx(*a, **k):
        host.on_event("ptt_on", "")
        try:
            return transact(*a, **k)
        finally:
            host.on_event("ptt_off", "")
    return _tx


def stream_exchange(sess, host) -> None:
    """One turn's host traffic on a stream session (O5-2): the host's new bytes in, the verified
    received bytes out, the host's close request through, and the session's state reported once
    when it first changes. ``host`` is the TNC's adapter (`fractor_tnc.RadioEngine`)."""
    if getattr(host, "sess", False) is None:
        host.sess = sess                  # the host counts BUFFER from this session's acks (bench 2026-10-23)
    data = host.pull()
    if data:
        sess.append(data)
        if callable(getattr(host, "mark", None)):
            host.mark(sess.stream_appended)
    got = sess.take_received()
    if got:
        host.push(got)
    if host.close_requested():
        sess.request_close()
    state = "connected" if sess.in_session else "idle"
    if getattr(host, "_last_state", None) != state:
        host._last_state = state
        host.on_event(state, getattr(sess, "peer_callsign", "") or "")
    if callable(getattr(host, "tick", None)):
        host.tick()


def serve(args) -> int:
    """Run sessions forever on one bring-up — v0.01's responder duty cycle, restored, and one long-lived station.

    v0.03 originally exited after one session, which ended the 2026-08-28 field day at one
    contact: a field operator cannot relaunch the home end. Until 2026-11-25 each pass re-ran the
    full bring-up (rigctld, the PTT guard, the preflight, the drive ramp, the capture); now the
    bring-up is kept (`prd_station_ops_2026-11-25.md` §8, step 3b): each session ends with the PTT
    release VERIFIED and the rig and the capture left open, and the next session re-reads the dial
    and runs the antenna interlock and the preflight on it (the band plan, as every pass did), the
    drive ramp only on a new band. Any fault drops the bring-up -- its cleanups run, the next pass
    brings the station up again from nothing, which is the re-verify loop that kept v0.01 alive
    unattended for hours. Ctrl-C stops the service; a session error re-listens rather than dying.

    Three faults are NOT re-listened on, because re-listening would key a transmitter
    whose state is unknown: an unverified PTT release (exit 3) and a latched watchdog
    (exit 4) both stop the service outright, and a blocked preflight (exit 2) waits
    15 s rather than 2 -- an operator fault (wrong mode, dead CAT) does not fix itself
    in two seconds, and the fast retry would print the same failure five times a
    minute for hours.
    """
    n = 0
    st = None
    # OUR OWN cleanup bookkeeping for the bring-up held: its `_release` (PTT-off verified + port and rigctld closed) and
    # its capture close, in that order. Run when the bring-up is dropped, never through the process atexit registry
    # (review T2: `atexit._run_exitfuncs()` also cleared sounddevice's Pa_Terminate, and from session 2 on every
    # capture silently returned nothing).
    cleanups: list = []
    while True:
        n += 1
        print(f"=== serve: session {n} (Ctrl-C stops the service) ===", flush=True)
        keep = False
        try:
            st, _rc = run_held(st, args, cleanups, n=n)
            keep = True
        except KeyboardInterrupt:
            raise                                 # Ctrl-C at the serve level stops the service
        except PttNotReleased as e:
            # The transmitter may be latched. release_ptt has already printed the hazard
            # banner naming both recovery routes; the service STOPS rather than keying
            # again over a radio in an unknown state (todo 0.2, exit 3).
            print(f"*** STOPPING: {e} ***", file=sys.stderr, flush=True)
            raise SystemExit(EXIT_PTT_UNVERIFIED) from e
        except TxArmError as e:
            # The PTT watchdog tripped and latched: a key-down ran past its bound with
            # the main thread unable to stop it. Re-listening would spin against the latch
            # forever, so the service stops and says what to check (todo 0.4, exit 4).
            print(f"*** STOPPING: {e} Restart the station once the transmitter is "
                  f"verified un-keyed. ***", file=sys.stderr, flush=True)
            raise SystemExit(EXIT_WATCHDOG) from e
        except SystemExit as e:
            # A device/audio fault raises SystemExit, not Exception: pick_audio() does
            # `sys.exit("no live USB codec")` when the USB codec vanishes (unplugged, power
            # nap, brownout). That must NOT kill an unattended station — the codec often comes
            # back and the next pass re-resolves it (WS6.2). But the SIGINT/SIGTERM handler in
            # the bring-up also raises SystemExit(0) for a CLEAN stop; distinguish by code so Ctrl-C
            # still stops the service while a hardware fault re-listens.
            #
            # Two codes are TERMINAL (the exit-code table, engineering_review_2026-09-05):
            # 3 (PTT release unverified) and 4 (watchdog latched) both mean the transmitter
            # is in an unknown state, and the catch-all below would otherwise re-key it in
            # 2 s. A blocked preflight (2) re-listens, but slowly: the fault is an operator
            # one (wrong mode, dead CAT), it will not fix itself in 2 s, and a 2 s retry
            # prints the same failure five times a minute for hours.
            if e.code in (0, None, EXIT_PTT_UNVERIFIED, EXIT_WATCHDOG, EXIT_AUDIO):
                raise                             # clean shutdown, a PTT hazard or a dead card -> stop
            wait = 15.0 if e.code == EXIT_PREFLIGHT else 2.0
            print(f"  hardware/audio fault: {e} — re-resolving devices, re-listening "
                  f"in {wait:.0f} s", flush=True)
            _drop(cleanups)
            st = None
            time.sleep(wait)
        except Exception as e:                    # noqa: BLE001 — service must outlive faults
            print(f"  session error: {e!r} — re-listening in 2 s", flush=True)
            _drop(cleanups)
            st = None
            time.sleep(2.0)
        finally:
            # A session that did not end cleanly leaves nothing held: the PTT un-keyed and the port and the capture
            # released NOW (E1/C2), so the next pass opens a free port.
            if not keep:
                _drop(cleanups)
                st = None


@contextlib.contextmanager
def _exit_on_dead_card():
    """A dead sound card ends the station on exit 5 with one line (2af, `prd_output_stall_2026-12-11.md` §3 item 2,
    owner GO 2026-12-11): it does not come back until coreaudiod restarts or the codec is replugged, so a re-listen
    would find it dead again. The key-down's ``finally`` has already released PTT."""
    from radio.streaming import SoundCardDead
    try:
        yield
    except SoundCardDead as e:
        print(f"*** STOPPING: the sound card stopped ({e}); restart the audio service (macOS: sudo killall "
              f"coreaudiod) or replug the codec, then restart the station ***", file=sys.stderr, flush=True)
        raise SystemExit(EXIT_AUDIO) from e


def _collect_finished_session() -> tuple[int, float]:
    """A full cyclic collection between sessions; returns (objects collected, seconds).

    A finished session's link stack is unreachable but cyclic: the link hands its rungs bound methods of itself
    (``RungLink.frame_ok``) and the turn session a bound method of the link (``command_of``) while the link's
    ``pre_receive`` closes over the turn session. CPython frees cycles only in a collection, scheduled on object
    counts, not bytes, so a long-lived station kept every finished session's ~19 MB of rung arrays until a full
    collection happened to run: on the mini's soak a `--serve` responder climbed ~15 MB a session between full
    collections, a sawtooth of 0.64-1.32 GB over 80 sessions (2026-12-14, `session_gc_rigctld_loopback_2026-12-14.md`).
    Collecting here, between one session's end and the next one's build, frees them while nothing is decoding or
    keyed, and leaves the automatic full collection less to do mid-session."""
    import gc
    t0 = time.perf_counter()
    collected = gc.collect()
    return collected, time.perf_counter() - t0


@_exit_on_dead_card()
def run_held(st, args, cleanups: list, *, n: int = 0):
    """One session on the bring-up a long-lived station holds (`serve()`, the TNC's engine), bringing the station up
    first when ``st`` is None; returns ``(st, rc)``. A later session re-reads the dial and runs the antenna interlock and
    the preflight on it, the drive ramp only on a new band (`prd_station_ops_2026-11-25.md` §8). It raises as a session
    does, and the caller drops the bring-up on any raise (:func:`_drop`); a bring-up made for another callsign is
    dropped here, since the station ID it keys is the callsign's."""
    if st is not None:
        try:
            same_call = st.sid.callsign == normalise_callsign(getattr(args, "callsign", None))
        except Exception:                         # noqa: BLE001 — an unusable callsign is _station_id's to refuse
            same_call = False
        if not same_call:
            _drop(cleanups)
            st = None
    sid = st.sid if st is not None else _station_id(args)
    collected, gc_s = _collect_finished_session()
    link, sess = build(args)
    log_path, log = _session_log(args)
    log("session_gc", session=n, collected=collected, s=round(gc_s, 4))
    if st is None:
        st = bring_up(args, link, sess, sid, log, log_path, cleanups)
    else:
        st.log_box[0] = log
        log("bring_up_kept", session=n, daemon_pid=st.daemon_pid)
        st.start(link, log_path)
        st.gates(link, sess, first=False)
    rc = run_session(st, args, link, sess, log, log_path, keep=True)
    return st, rc


@_exit_on_dead_card()
def bring_up_idle(args, cleanups: list):
    """Bring the station up with no session to run (BACKLOG 4d D1b, owner 2026-12-06: "bring up at TNC start"); returns
    the bring-up :func:`run_held` keeps. The TNC calls it when it starts, so the first dial keys within the listen
    before the call, as every later one does, instead of carrying the rig, the preflight and the drive calibration
    (`RF-bench` 2026-12-06: 39-73 s); VARA's TNC is ready when it starts. The calibration keys its ramp, CW ID
    first, at start. A later session for another callsign drops this bring-up and makes its own (:func:`run_held`)."""
    sid = _station_id(args)
    link, sess = build(args)
    log_path, log = _session_log(args)
    return bring_up(args, link, sess, sid, log, log_path, cleanups)


def _drop(cleanups: list) -> None:
    """Run and forget a bring-up's cleanups (idempotent: each is once-only)."""
    for cb in list(cleanups):
        try:
            cb()
        except Exception:
            pass
    cleanups.clear()


def _station_id(args) -> StationId:
    """The station's identifier, or the refusal before anything is opened."""
    # A8 station ID -- FIRST, before any hardware is opened: with no usable callsign there is
    # no identifier, and this station does not key unidentified. `main()` refuses the same
    # thing earlier; this is the guard for a caller that reaches live() directly.
    try:
        sid = StationId(getattr(args, "callsign", None))
        sid.jurisdiction = getattr(args, "jurisdiction", None) or None
        sid.licence_class = getattr(args, "licence_class", None)
    except NoCallsignError as e:
        print(f"*** REFUSED: {e}. The station keys a CW identifier (DE <CALL>) every "
              f"{STATION_ID_INTERVAL_S:.0f} s and at session end, and will not transmit "
              f"without a real callsign. Set --callsign or FRACTOR_CALLSIGN (.env). Nothing "
              f"was opened and nothing was keyed. ***", file=sys.stderr, flush=True)
        raise SystemExit(EXIT_PREFLIGHT) from e
    return sid


def _session_log(args):
    """``(path, SessionLog)`` for one session."""
    # Forensics ON by default for a real outing (WS6.3): resolve an auto path unless --log or
    # --no-log was given. A failed outing must be debuggable without a second outing.
    # Resolved BEFORE the rig is opened because the teardown path (_safe_off) and the
    # preflight gate both write to it: a station that refuses to transmit, or one whose
    # un-key could not be verified, is exactly the session that must leave a record.
    log_path = None if getattr(args, "no_log", False) else (args.log or _auto_log_path(args))
    log = SessionLog(log_path, {"callsign": args.callsign, "tag": args.tag,
                                "watts": args.watts,
                                "distance_m": args.distance_m, "role": args.role,
                                "pinned": False, "t2": bool(args.t2),
                                "chase": True,
                                "crawl_detector": crawl_detector_setting(args),
                                "doppler_declared": args.doppler})
    return log_path, log


@_exit_on_dead_card()
def live(args, session_cleanups: list | None = None) -> int:
    """One session on real hardware, rate-adapting from measured SNR.

    ``session_cleanups`` is serve()'s per-session cleanup registry: when given, this
    session's ``_safe_off`` (PTT-off + serial-port close) is appended to it so serve()
    can release the port before the next pass WITHOUT calling ``atexit._run_exitfuncs``,
    which would clear the whole process atexit stack including sounddevice's Pa_Terminate
    (review T2 — audio died from session 2 on). A crash before serve gets to it is still
    covered by the atexit registration below.

    Since 2026-11-25 (`prd_station_ops_2026-11-25.md` §8, step 3a) it is the bring-up (:func:`bring_up`: the
    hardware, the interlocks, the calibration, the capture) and one session on it (:func:`run_session`), called in
    order; a long-lived station keeps the bring-up across sessions.
    """
    sid = _station_id(args)
    link, sess = build(args)
    log_path, log = _session_log(args)
    st = bring_up(args, link, sess, sid, log, log_path, session_cleanups)
    try:
        return run_session(st, args, link, sess, log, log_path)
    except TxArmError as e:
        # The PTT watchdog tripped and latched mid-session, as `serve()` handles it (exit 4): a one-shot station (the
        # operator UI's) ended in a TxArmError traceback on its next key-down (bench 2026-12-06, 6a M4 F4).
        print(f"*** STOPPING: {e} Restart the station once the transmitter is verified un-keyed. ***",
              file=sys.stderr, flush=True)
        raise SystemExit(EXIT_WATCHDOG) from e


def bring_up(args, link, sess, sid, log, log_path, session_cleanups: list | None = None):
    """Everything a station does once before its first session: the audio device, the rig and its rigctld, the PTT
    guard and watchdog, the teardown and signal handlers, the antenna interlock, the preflight, the drive calibration and
    the streaming capture (`prd_station_ops_2026-11-25.md` §8). Returns what a session keys and listens with. A refusal
    releases what it opened and raises ``SystemExit`` with the code `serve()` reads, as before the split."""
    import atexit
    import signal
    from types import SimpleNamespace

    from radio.hardware import SoundDeviceAudio, run_transaction
    from radio.antenna import band_of

    log_box = [log]

    def blog(event: str, **fields) -> None:
        # The bring-up's records, its watchdog's and its teardown's, go to the session running now.
        log_box[0](event, **fields)

    # ONE RATE PER PURPOSE (R1, docs/reference/engineering_review_2026-09-05). There is no
    # single `fs` for a station: audio goes OUT at the rate of the rung actually keyed
    # (`link.link(rung).fs`) and comes IN at `link.capture_fs`, the ladder's maximum, so a
    # rung misprediction across the family boundary is still recoverable from one recording
    # (a 4 kHz capture would irreversibly destroy the top half of every coherent burst).
    # The single `fs = link.fs` this replaces was the anchor's 48000 handed to every rung,
    # including a 4 kHz one — a fabricated number of the class CLAUDE.md names. Under the
    # default (anchor-rate) ladder both are 48000 and this is a no-op.
    cap_fs = link.capture_fs
    dev = SoundDeviceAudio(device=pick_audio(args.auto_audio, args.audio_device))
    # Rig selection. The raw-serial paths (--ptt-rts/--ptt-dtr) and --vox are the
    # station-holds-the-line escape hatches (proven; drop PTT when the process dies).
    # Otherwise HamlibRig:
    # one wrapper over a station-owned rigctld covering every model and PTT wiring,
    # with live CAT readback even under hardware PTT (docs/reference/prd_hamlib_rig.md).
    if args.ptt_rts:
        rig = SerialPttRig(args.ptt_rts, line="rts")
    elif args.ptt_dtr:
        rig = SerialPttRig(args.ptt_dtr, line="dtr")
    elif args.vox:
        rig = VoxRig()
    else:
        if not args.rig_port and str(args.rig_model) != "1":
            print("*** REFUSED: no rig port. Set FRACTOR_RIG_PORT (the console's Station tab) or --rig-port to the "
                  "rig's CAT serial device. Nothing was opened and nothing was keyed. ***", file=sys.stderr, flush=True)
            raise SystemExit(EXIT_PREFLIGHT)
        from radio.hardware import HamlibRig
        rig = HamlibRig(model=str(args.rig_model), device=args.rig_port,
                        baud=args.rig_baud, ptt_type=args.ptt_type,
                        ptt_device=args.ptt_port or None, civaddr=args.civaddr,
                        set_mode_on_start=args.set_mode,
                        set_conf=getattr(args, "rig_conf", None),
                        # O1 (owner gate 2026-10-18): a guard process un-keys and stops rigctld if
                        # this station dies uncleanly (`prd_ptt_guard_2026-10-18.md`).
                        ptt_guard=True)
    if hasattr(rig, "start"):
        from radio.hardware import HamlibTooOld
        try:
            rig.start()   # spawn+own rigctld; raises (and self-cleans) on failure
        except HamlibTooOld as e:
            # Refused before rigctld or the port: a start refusal like the others (exit 2), not a traceback (A6).
            print(f"*** REFUSED: {e}. Nothing was opened and nothing was keyed. ***", file=sys.stderr, flush=True)
            raise SystemExit(EXIT_PREFLIGHT)

    # ANNOUNCE THE DAEMON (todo 0.3, D-3 rule 5). rigctld is spawned with
    # start_new_session=True, so it is DETACHED: no signal that kills this station
    # reaps it, and an orphan holding the serial port blocks both the operator's own
    # `rigctl ... T 0` and the next Start. One stdout line and four JSONL fields are
    # what make the printed recovery command runnable and let the GUI reap the orphan
    # after a force-kill; scripts/gui/procs._RIG_ANNOUNCE parses exactly this format.
    daemon_pid = getattr(rig, "daemon_pid", None)
    daemon_port = getattr(rig, "daemon_port", None)
    ptt_type = getattr(args, "ptt_type", None)
    if daemon_pid:
        print(f"rigctld pid={daemon_pid} tcp={daemon_port} device={args.rig_port} "
              f"ptt_type={ptt_type} conf={getattr(rig, 'effective_conf', None)} "
              f"readback_fresh={getattr(rig, 'ptt_readback_fresh', None)}", flush=True)
        guard_pid = getattr(rig, "guard_pid", None)
        print(f"  PTT guard: pid={guard_pid} log={getattr(rig, 'guard_log_path', None)}" if guard_pid
              else "  PTT guard: NOT running -- a hard kill can latch PTT (the rig's TX timer is the backstop)",
              flush=True)

    # PTT WATCHDOG (todo 0.4). The hazard is a main thread BLOCKED — inside dev.play()
    # (PortAudio has no timeout) or inside HamlibRig._send (measured 13.44 s on a mute
    # rig) — with the transmitter keyed. A deadline checked in this loop cannot fire in
    # either case, so the watchdog is a thread that un-keys on its own rigctld
    # connection. The bound is DERIVED from what the configured ladder can actually key
    # (D-8): every burst's airtime is capped by cfg.max_burst_s, and a single frame by
    # the worst rung on the live ladder — 27.5 s on the default coherent-only ladder,
    # 73.7 s with --allow-cross-fs, 147.1 s adding --robust-establish. The 1.5x + 5 s
    # margin covers PTT settle, card start latency and host load; it is a BOUND, not a
    # measurement, and the no-false-trip soak is what justifies it.
    worst_frame_s = max(link.rung_worst_frame_airtime_s(r) for r in link.rungs)
    # A key-down can now carry the CW station ID in front of its burst, so the worst key-down
    # is the worst burst plus one ID and its gap (A8) -- counted, not left to the margin.
    max_key_s = 1.5 * (max(sess.cfg.max_burst_s, worst_frame_s)
                       + sid.duration_s + sid.gap_s) + 5.0
    key_t0: dict = {"t": None}

    def _on_trip(why: str) -> None:
        keyed = (time.monotonic() - key_t0["t"]) if key_t0["t"] else None
        print(f"*** PTT WATCHDOG: {why} ***", file=sys.stderr, flush=True)
        # The bound the watchdog actually holds, read off the wrapper -- not the local
        # seed -- so the record cannot claim a bound the watchdog was not running.
        blog("ptt_watchdog_trip", reason=why,
            max_key_s=round(getattr(rig, "max_key_s", max_key_s), 1),
            keyed_s=(round(keyed, 2) if keyed is not None else None))

    rig = PttWatchdog(rig, max_key_s=max_key_s, on_trip=_on_trip)
    print(f"  PTT watchdog: un-key at {max_key_s:.1f}s "
          f"(burst cap {sess.cfg.max_burst_s:.0f}s, worst frame {worst_frame_s:.1f}s)",
          flush=True)

    teardown: dict = {"done": False, "unverified": False}

    def _safe_off(*_a):
        # ONCE per session, and inside TEARDOWN_BUDGET_S. Once-only because serve()
        # calls this after live() has already run it, and a second pass would spend
        # another release budget on a rig that is already closed and then report a
        # PTT hazard that does not exist.
        if teardown["done"]:
            return
        teardown["done"] = True
        deadline = time.monotonic() + TEARDOWN_BUDGET_S
        # release_ptt (todo 0.2) replaces a bare `rig.ptt(False)` whose RigError was
        # swallowed: it retries inside a hard deadline, reconnects around a timed-out
        # command, VERIFIES with a readback where the wiring can supply one, and prints
        # the hazard banner itself on UNVERIFIED. ASSUMED is the honest verdict for a
        # VOX/raw-serial rig that cannot read PTT back; only UNVERIFIED is a hazard.
        try:
            verdict = release_ptt(rig, log=lambda ev, fields: blog(ev, **fields))
        except Exception:                       # noqa: BLE001 — release_ptt never raises
            verdict = PttRelease.UNVERIFIED
        if verdict is PttRelease.UNVERIFIED:
            teardown["unverified"] = True
            blog("ptt_unverified", **ptt_hazard_fields(rig))
        # serve() re-enters live() per session; the previous session's port/daemon must
        # be RELEASED, not merely un-keyed, or session 2 opens against a busy port and
        # the service spins on 'session error' forever with dead PTT (review: E1/C2).
        # PttWatchdog.close() stops its thread then delegates to the rig's close();
        # HamlibRig.close() drops PTT then stops its daemon (the T2/E1 ordering); the
        # raw-serial rigs expose their pyserial handle at _s and have no close(), so
        # BOTH are attempted — the watchdog wrapper always has a close(), which would
        # otherwise mask the serial release the fd-leak fix depends on.
        closer = getattr(rig, "close", None)
        if callable(closer):
            try:
                closer()
            except Exception:
                pass
        s_close = getattr(getattr(rig, "_s", None), "close", None)
        if s_close:
            try:
                s_close()
            except Exception:
                pass
        over = time.monotonic() - deadline
        if over > 0:
            print(f"*** teardown overran its {TEARDOWN_BUDGET_S:.0f}s budget by "
                  f"{over:.1f}s — PTT MAY STILL BE KEYED; un-key the radio ***",
                  file=sys.stderr, flush=True)

    atexit.register(_safe_off)

    def _release(*_a):
        # Idempotent: serve() may call this, then a signal/atexit may fire it again.
        _safe_off()
        atexit.unregister(_safe_off)   # don't grow the atexit list one fd per session

    if session_cleanups is not None:
        session_cleanups.append(_release)

    # NON-RE-ENTRANT (todo 0.3): a second SIGTERM arriving while _release() is mid-ladder
    # (release_ptt can legitimately spend seconds retrying) must not restart the retry
    # in progress — an operator pressing Stop twice would otherwise reset the un-key
    # attempt it is waiting on. The second signal is dropped, not queued.
    tearing_down = {"v": False}

    def _on_signal(*_a):
        if tearing_down["v"]:
            return
        tearing_down["v"] = True
        _release()
        sys.exit(0)

    for _s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(_s, _on_signal)

    def _start(link, log_path) -> None:
        """The session's banner and `start` record (a long-lived station writes one per session)."""
        print(_banner(link, args), flush=True)
        if log_path:
            print(f"  forensic log -> {log_path}", flush=True)
        # Absolute wall-clock at session start (WS6.3): the JSONL 't' is relative seconds; a start
        # record with the real time lets a row be aligned to WWV/propagation/logbook after the fact.
        blog("start", ladder=link.rungs, anchor=link.anchor, k=link.k,
            started_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"), station_version=STATION_VERSION,
            daemon_pid=daemon_pid, daemon_port=daemon_port, rig_device=args.rig_port,
            ptt_type=ptt_type, ptt_max_key_s=round(max_key_s, 1))

    _start(link, log_path)

    drive = {"peak": None, "natural_ok": False, "band": None, "source": None, "top_peak": None, "d_db": None}
    # One antenna guard for the bring-up's life: its state is the band the ATU last matched, so a held station tunes
    # once per band, not once per session (`radio.antenna.AntennaGuard`, per-process by design).
    antenna_guard = AntennaGuard()

    def _gates(link, sess, *, first: bool, force_ramp: bool = False) -> None:
        """The antenna interlock, the preflight (the band plan on the dial the rig reads back) and the drive
        calibration: run at bring-up and before every later session, since the dial may have moved between them;
        a refusal releases the station and raises the exit `serve()` reads, as before."""
        # ANTENNA INTERLOCK (owner gate 2026-09-28, `radio.antenna`) -- independent of the
        # preflight and not excused by any override: the connected antenna must be declared
        # (FRACTOR_ANTENNA_BAND) and the dial the rig reads back must be on its band. A
        # `multiband` antenna gets its ATU tune here, before the session's first key-down. The
        # station never retunes mid-session, so one check covers the session.
        _antenna_refusal = None
        _dial = None
        try:
            _dial = rig.get_frequency() if hasattr(rig, "get_frequency") else None
        except Exception:                                            # noqa: BLE001
            _dial = None
        _setting = antenna_setting()
        if not _setting:
            _antenna_refusal = "; ".join(check_antenna(_dial if _dial else 0.0))
        elif _dial is None and _setting != DUMMY:
            _antenna_refusal = (f"the rig would not report its dial, so the band the "
                                f"{_setting} antenna is declared for cannot be verified")
        elif _dial is not None:
            # The band plan first: a multiband antenna's ATU tune radiates a carrier on this dial, so it is a key-down
            # and must not run where the plan forbids this station (14.074 MHz is on 20 m, so the antenna check alone
            # passed it; the tune keyed FT8's sub-band before the preflight refused, found 2026-11-26).
            _plan = _band_plan_problem(float(_dial), getattr(args, "jurisdiction", None) or None,
                                       getattr(args, "licence_class", None))
            if _plan is not None:
                _antenna_refusal = f"band-plan ({_plan}); not tuning or keying"
            else:
                try:
                    antenna_guard.before_key(rig, float(_dial))
                except RuntimeError as e:
                    _antenna_refusal = str(e)
        blog("antenna", setting=_setting or None, dial_hz=_dial, blocked=bool(_antenna_refusal),
            reason=_antenna_refusal)
        if _antenna_refusal:
            print(f"*** ANTENNA INTERLOCK: {_antenna_refusal} — not transmitting. ***",
                  file=sys.stderr, flush=True)
            _release()
            if teardown["unverified"]:
                raise SystemExit(EXIT_PTT_UNVERIFIED)
            raise SystemExit(EXIT_PREFLIGHT)

        # PREFLIGHT GATE (todo 0.8) — runs AFTER the teardown is armed and after the start
        # record, so a refusal still releases PTT and still leaves a forensic row; nothing
        # between those points transmits. It FAILS CLOSED: the 2026-08-28 field day lost its
        # session to a radio left in voice USB, which modulates from MIC, and the check that
        # existed printed a warning into a scrollback nobody was watching.
        report = rig.preflight() if hasattr(rig, "preflight") else None
        if report is not None:
            blocking = _preflight_block(args, report)
            # A8: the CW ID keys on this same read-back dial, so it passes the same interlock
            # with its own width. Inside the data's passband it cannot fail where the data
            # passes; checked anyway, because "cannot" is a claim and this is the guard.
            if blocking is None and report.freq_hz is not None:
                id_problems = sid.emission_problems(report.freq_hz)
                if id_problems:
                    blocking = "band-plan (station ID: " + "; ".join(id_problems) + ")"
            blog("preflight", freq_hz=report.freq_hz, mode=report.mode,
                ptt_on=report.ptt_on,
                data_modes=(list(report.data_modes)
                            if report.data_modes is not None else None),
                problems=list(report.problems), notes=list(report.notes),
                blocked=bool(blocking), skipped=False,
                overrides=[f for f in ("allow_voice_mode",) if getattr(args, f, False)])
            if blocking:
                print(f"*** PREFLIGHT FAILED: {blocking} — not transmitting. ***",
                      file=sys.stderr, flush=True)
                _release()
                # `already-keyed` is one of the blocking codes, so the release just run may
                # itself have failed to verify. That is the terminal exit, not the
                # re-listen-in-15-s one -- `serve()` must not re-key over a transmitter in an
                # unknown state (final review should-fix).
                if teardown["unverified"]:
                    raise SystemExit(EXIT_PTT_UNVERIFIED)
                raise SystemExit(EXIT_PREFLIGHT)
        # DRIVE CALIBRATION (P-drive, owner gate 2026-10-18, `prd_drive_calibration_2026-10-18.md`).
        # With no --tx-peak the coherent rungs keyed at their natural peak, and the FTX-1F's ALC splattered
        # them past the US 2800 Hz (`p_emit_ftx1f_2026-10-18.md`). `--calibrate-drive` keys a CW ID, then a
        # short anchor-rung burst at each step of `radio.drive_calibration.LADDER`, reads the rig's ALC during
        # each, and keeps the last step whose ALC is still at its floor (rule R1, owner 2026-10-18). Only after
        # the band-plan, antenna and preflight gates above; every burst through `run_transaction` under the
        # watchdog. Listen-before-talk gated since 2026-10-21 (`_ramp_listen_before_talk`); default on since
        # 2026-10-22 (owner A1, after every P-drive leg flew). A ramp that finds no safe drive keys nothing more: fail closed.
        # R3: calibrated, and the rig's ALC rises gradually -> the natural drive, uncapped. Kept across sessions; the
        # ramp runs again only on a new band (the P-drive PRD's promise, prd_station_ops_2026-11-25.md §2 item 3).
        coherent_peak, natural_ok = drive["peak"], drive["natural_ok"]
        _band = band_of(float(_dial)) if _dial else None
        _table_path = getattr(args, "drive_table", None)
        if _table_path and not force_ramp and not getattr(args, "tx_peak", None):
            # The incumbents' way (owner 2026-12-06): the drive is calibrated once per band on demand (the API's
            # `calibrate`, the operator UI's button) and stored; every session keys at the stored drive, and a band
            # with none keys at DRIVE_SAFE_PEAK. Nothing ramps at runtime.
            entry = load_drive_table(_table_path).get(str(_band)) if _band else None
            if entry:
                coherent_peak, natural_ok = entry.get("peak"), bool(entry.get("natural_ok"))
            else:
                coherent_peak, natural_ok = DRIVE_SAFE_PEAK, False
            _top = {"top_peak": (entry or {}).get("top_peak"), "d_db": (entry or {}).get("d_db")}
            blog("drive", band=_band, peak=coherent_peak, natural_ok=natural_ok,
                 source="table" if entry else "safe", **_top)
            drive.update(peak=coherent_peak, natural_ok=natural_ok, band=_band or drive["band"],
                         source="table" if entry else "safe", **_top)
            return
        if (force_ramp or first or _band != drive["band"]) and (
                force_ramp or getattr(args, "calibrate_drive", False)) and not getattr(args, "tx_peak", None):
            from radio.drive_calibration import calibrate
            if not callable(getattr(rig, "get_level", None)):
                print("*** DRIVE CALIBRATION needs a rig whose ALC meter reads over CAT; set --tx-peak "
                      "instead -- not transmitting. ***", file=sys.stderr, flush=True)
                _release()
                raise SystemExit(EXIT_PREFLIGHT)
            _cal_link = link.link(link.anchor)
            _cal_fs = float(_cal_link.fs)
            _rng = np.random.default_rng(0xD71)
            _raw = np.asarray(_cal_link.transmit_burst([_rng.integers(0, 2, _cal_link.k) for _ in range(2)]),
                              dtype=np.float64)
            _base = _raw / (float(np.max(np.abs(_raw))) or 1.0)
            # Listen before the ramp (P-drive's open step; bench 2026-10-21 session 184: a ramp keyed into the peer's
            # CONNECT cost a CONNECT retry, and on air it would key over another station). Fails open, as the CONNECT
            # path's listen-before-talk does.
            _ramp_listen_before_talk(dev, getattr(sess, "busy_detector", None), _cal_fs, blog)
            _key_closing_id(sid, rig, dev, (_cal_fs, 0.05), run_transaction, blog, key_t0=key_t0,
                            position="calibration")

            def _cal_transact(audio, fs, r, d):
                r.expect_key(audio.size / fs)
                key_t0["t"] = key_t0["last_down"] = time.monotonic()
                blog("ptt", on=True, what="ramp", airtime_s=round(audio.size / fs, 3))   # as `_key_closing_id`
                try:
                    run_transaction(audio, fs, r, d)
                finally:
                    key_t0["last_up"] = time.monotonic()
                    key_t0["t"] = None
                blog("ptt", on=False, what="ramp")

            from radio.drive_calibration import pick_r3
            # R3 is the one rule (owner B2, 2026-10-21): cap only where the ALC jumps abruptly.
            # A13: read the output power too, and on a gradual rig key the family's natural drive once more, so rung 15's
            # own drive carries its measured price (`radio.drive_calibration.power_drop_db`).
            cal = calibrate(rig, dev, lambda p: _base * p, _cal_fs, transact=_cal_transact, rule=pick_r3,
                            read_power=True, natural_audio=cap_natural_drive(_raw))
            blog("drive_calibration", peak=cal.peak, readings=[[p, a] for p, a in cal.readings],
                reason=cal.reason, rule="R3", uncapped=bool(getattr(cal, "uncapped", False)))
            from radio.drive_calibration import power_drop_db, top_rung_peak  # noqa: PLC0415
            _top = {"top_peak": top_rung_peak(cal), "d_db": power_drop_db(cal)}
            blog("drive_top_rung", power_w=list(cal.power), natural_w=cal.natural_power, **_top,
                 max_drop_db=TOP_RUNG_MAX_DROP_DB)
            if cal.peak is None and not getattr(cal, "uncapped", False):
                from radio.drive_calibration import no_safe_drive_advice  # noqa: PLC0415
                print(f"*** DRIVE CALIBRATION found no safe drive ({cal.reason}); "
                      f"{no_safe_drive_advice(cal.reason)} -- not transmitting. ***", file=sys.stderr, flush=True)
                _release()
                if teardown["unverified"]:
                    raise SystemExit(EXIT_PTT_UNVERIFIED)
                raise SystemExit(EXIT_PREFLIGHT)
            coherent_peak, natural_ok = _coherent_drive(cal)
            if _table_path and _band:
                save_drive_entry(_table_path, str(_band), peak=coherent_peak, natural_ok=natural_ok,
                                 uncapped=bool(getattr(cal, "uncapped", False)), reason=cal.reason,
                                 **{k: v for k, v in _top.items() if v is not None})
            if natural_ok:
                print(f"  drive calibration: coherent rungs key at the natural drive ({cal.reason})", flush=True)
            else:
                print(f"  drive calibration: coherent rungs key at peak {coherent_peak:.3f} ({cal.reason})", flush=True)
            drive.update(**_top)
        drive.update(peak=coherent_peak, natural_ok=natural_ok,
                     band=(band_of(float(_dial)) if _dial else drive["band"]),
                     source="ramp" if (coherent_peak or natural_ok) else drive.get("source"))

    _gates(link, sess, first=True)

    # STREAMING RECEIVE (WS2 step 3, the default). ONE persistent ring capture per session on the
    # same input device and card rate as the blocking record, opened only now -- after the
    # preflight gate, so a session that refuses to transmit never opens it. Its close is
    # registered AFTER `_release` (serve() runs cleanups in order), so PTT is always un-keyed and
    # the rig closed first; it is never part of `_safe_off` and adds nothing to TEARDOWN_BUDGET_S.
    # A device with no streaming backend (the test mocks) falls back to the blocking record, and
    # says so -- in the log and on the console -- rather than silently changing receive timing.
    audio = _audio_resolution(dev)
    if audio is not None:
        blog("audio_devices", **audio)
        print(f"  audio: in {audio['input']}  out {audio['output']}", flush=True)
    cap = None
    rx_mode = "legacy"
    opener = getattr(dev, "streaming_capture", None)
    if callable(opener):
        cap = opener(cap_fs)
        rx_mode = "streaming"
    else:
        print(f"  audio device {type(dev).__name__} has no streaming capture -- receiving "
              f"with the blocking record", flush=True)
    blog("rx_mode", rx_mode=rx_mode, audio_duplex=(getattr(cap, "out_device", None) is not None),
        requested="streaming")

    def _close_capture() -> None:
        c = cap
        if c is None or getattr(c, "_station_closed", False):
            return
        c._station_closed = True
        import threading
        th = threading.Thread(target=c.close, name="capture-close", daemon=True)
        th.start()
        th.join(CAPTURE_CLOSE_BUDGET_S)

    if session_cleanups is not None:
        session_cleanups.append(_close_capture)
    def _session_off():
        # A long-lived station's session end: PTT released and VERIFIED, the rig and the capture left open for the next
        # session (`release_ptt` logs `ptt_release`). An unverified release marks the teardown, and the session's exit
        # verdict stops the service (exit 3), as a full teardown's does.
        try:
            verdict = release_ptt(rig, log=lambda ev, fields: blog(ev, **fields))
        except Exception:                       # noqa: BLE001 — release_ptt never raises
            verdict = PttRelease.UNVERIFIED
        if verdict is PttRelease.UNVERIFIED:
            teardown["unverified"] = True
            blog("ptt_unverified", **ptt_hazard_fields(rig))
        return verdict

    def _check() -> dict:
        """Read-only readiness for the station API's `check` (`prd_ui_design_system_2026-12-06.md` §2.10a): the dial the
        rig reads back, the antenna interlock, the band plan and the station ID's emission checks on that dial, and the
        rig's preflight -- `_gates` without the ATU tune or the drive calibration, so nothing keys. Run only between
        sessions (the daemon's main thread): never a CAT query during a session."""
        problems: list[str] = []
        try:
            dial = rig.get_frequency() if hasattr(rig, "get_frequency") else None
        except Exception:                                            # noqa: BLE001
            dial = None
        setting = antenna_setting()
        if not setting:
            problems += list(check_antenna(dial if dial else 0.0))
        elif dial is None and setting != DUMMY:
            problems.append(f"the rig would not report its dial, so the {setting} antenna's band cannot be verified")
        elif dial is not None:
            plan = _band_plan_problem(float(dial), getattr(args, "jurisdiction", None) or None,
                                      getattr(args, "licence_class", None))
            if plan is not None:
                problems.append(f"band-plan ({plan})")
        mode = None
        try:
            report = rig.preflight() if hasattr(rig, "preflight") else None
        except Exception as e:                                       # noqa: BLE001
            report = None
            problems.append(f"preflight failed: {e!r}")
        if report is not None:
            mode = report.mode
            block = _preflight_block(args, report)
            if block is None and report.freq_hz is not None:
                idp = sid.emission_problems(report.freq_hz)
                if idp:
                    block = "band-plan (station ID: " + "; ".join(idp) + ")"
            if block:
                problems.append(block)
        out = {"ok": not problems, "dial_hz": dial, "mode": mode, "antenna": setting or None, "problems": problems}
        blog("check", **out)
        return out

    def _calibrate() -> dict:
        """The station API's `calibrate` (owner 2026-12-06, the incumbents' Tune): the drive ramp on demand, on the
        read-back dial, after :func:`_check` passes; the result is stored per band in ``--drive-table``. A ramp that
        finds no safe drive, or a refusal, ends the bring-up (``dropped``): the gates release the station on any
        refusal, so the daemon brings it up again for the next session."""
        c = _check()
        if not c["ok"]:
            return {"ok": False, "error": "not keyed: " + "; ".join(c["problems"]), "check": c}
        try:
            _gates(link, sess, first=False, force_ramp=True)
        except SystemExit as e:
            return {"ok": False, "error": f"calibration refused (exit {e.code}); see the log", "dropped": True}
        return {"ok": True, "band": drive["band"], "peak": drive["peak"], "natural_ok": drive["natural_ok"],
                "top_peak": drive["top_peak"], "d_db": drive["d_db"],
                "limp": not _drive_is_calibrated(args, drive.get("source"))}

    def _ptt_test(seconds: float = 0.5) -> dict:
        """The station API's `ptt_test`: key for ``seconds`` only if :func:`_check` passes on the read-back dial, through
        the watchdog-wrapped rig, and release with :func:`release_ptt`'s verification."""
        c = _check()
        if not c["ok"]:
            return {"ok": False, "error": "not keyed: " + "; ".join(c["problems"]), "check": c}
        seconds = max(0.1, min(float(seconds), 2.0))
        if hasattr(rig, "expect_key"):
            rig.expect_key(seconds)
        try:
            rig.ptt(True)
            time.sleep(seconds)
        finally:
            verdict = release_ptt(rig, log=lambda ev, fields: blog(ev, **fields))
        ok = verdict is PttRelease.CONFIRMED
        blog("ptt_test", seconds=seconds, dial_hz=c["dial_hz"], verdict=verdict.value)
        return {"ok": ok, "dial_hz": c["dial_hz"], "verdict": verdict.value,
                **({} if ok else {"error": f"PTT release {verdict.value}"})}

    def _tune(hz: float) -> dict:
        """The station API's `tune` (owner 2026-12-06): set the rig's dial once over CAT, between sessions. Nothing
        keys, and the station keeps transmitting on whatever dial the rig reads back afterwards, set here or by hand.
        Refused, with no CAT command sent, where the antenna interlock or the declared jurisdiction's band plan would
        refuse a key-down (`radio.antenna.AntennaGuard.before_tune`: a rig is not even retuned to a band its antenna
        is not for); then the dial is read back and must match within 10 Hz."""
        want = float(hz)
        problems = list(check_antenna(want))
        plan = _band_plan_problem(want, getattr(args, "jurisdiction", None) or None,
                                  getattr(args, "licence_class", None))
        if plan is not None:
            problems.append(f"band-plan ({plan})")
        if problems:
            blog("tune", ok=False, requested_hz=want, problems=problems)
            return {"ok": False, "requested_hz": want, "error": "not tuned: " + "; ".join(problems)}
        if not hasattr(rig, "set_frequency"):
            return {"ok": False, "requested_hz": want, "error": "this rig has no CAT frequency control"}
        try:
            rig.set_frequency(want)
            dial = rig.get_frequency() if hasattr(rig, "get_frequency") else None
        except Exception as e:                                       # noqa: BLE001 -- the answer, not a crash
            blog("tune", ok=False, requested_hz=want, error=repr(e))
            return {"ok": False, "requested_hz": want, "error": f"CAT: {e!r}"}
        ok = dial is not None and abs(float(dial) - want) <= 10.0
        blog("tune", ok=ok, requested_hz=want, dial_hz=dial)
        return {"ok": ok, "requested_hz": want, "dial_hz": dial,
                **({} if ok else {"error": f"the rig reads back {dial} Hz, not {want:.0f}"})}

    return SimpleNamespace(sid=sid, dev=dev, rig=rig, key_t0=key_t0, teardown=teardown, safe_off=_safe_off,
                           release=_release, cap=cap, cap_fs=cap_fs, rx_mode=rx_mode, close_capture=_close_capture,
                           drive=drive, max_key_s=max_key_s, daemon_pid=daemon_pid, daemon_port=daemon_port,
                           log_box=log_box, start=_start, gates=_gates, session_off=_session_off,
                           check=_check, ptt_test=_ptt_test, calibrate=_calibrate, tune=_tune)


def run_session(st, args, link, sess, log, log_path, *, keep: bool = False) -> int:
    """One session on a bring-up (:func:`bring_up`): the calibrated drive advertised, the receive state, the key-down
    and listen loop, the closing ID, the summary and the exit verdict (`prd_station_ops_2026-11-25.md` §8).

    ``keep`` (a long-lived station, `serve()`): the session ends with the PTT release verified and the rig and the
    capture left open for the next session; without it the session tears the station down, as one `live()` does."""
    from radio.hardware import run_transaction

    sid, dev, rig, key_t0, teardown = st.sid, st.dev, st.rig, st.key_t0, st.teardown
    cap, cap_fs = st.cap, st.cap_fs
    coherent_peak, natural_ok = st.drive["peak"], st.drive["natural_ok"]
    _safe_off, _close_capture = st.safe_off, st.close_capture
    st.log_box[0] = log
    if keep:
        # ARDOP's close (owner 2026-12-06): a held station ends a session as soon as it has acknowledged the peer's
        # DISCONNECT, and its next listening session answers a duplicate of it (`TurnConfig.close_at_once`).
        import dataclasses as _dc  # noqa: PLC0415
        if not sess.cfg.close_at_once:
            sess.cfg = _dc.replace(sess.cfg, close_at_once=True)
        sess.prior_close = getattr(st, "prior_close", None)
    st.passes = int(getattr(st, "passes", 0)) + 1      # sessions run on this bring-up, this one included
    _pass = st.passes
    # The coherent trigger's noise history belongs to the station's audio stream, which runs on across sessions, not to
    # the session: a long-lived station hands it from one session's link to the next. Built fresh, every later session's
    # first idle window ran with no history while the caller's next station came up (10-20 s), the trigger fired on
    # ~92% of its hops, and the PN confirmations behind real time missed the caller's coherent CONNECT, then its
    # robust ones (stack-sim 2026-11-25, sessions 2-5 of a --serve responder).
    if getattr(st, "noise_ref", None):
        link._fd_noise_ref = list(st.noise_ref)
    # 4f §3 item 1: the busy detector is the station's too, made at bring-up and kept across sessions, so a later
    # session's call reads a detector that has listened since the station came up (ARDOP's and VARA's, per process).
    _gate = getattr(sess, "call_gate", None)
    if _gate is not None and getattr(st, "busy", None) is not None:
        _gate.det = st.busy
        sess.busy_detector = st.busy

    # Rung 15, the 64-QAM top rung (owner gate 2026-10-18): only a calibrated drive may key it, and since the
    # owner's B2 (2026-10-21) only when the operator asks for it (`--top-rung`). Say so in our CONNECT
    # (CAP_CALIBRATED_DRIVE) so the peer's rung map for our direction matches ours.
    top_peak = st.drive.get("top_peak")
    if _flies_top_rung(args, st.drive.get("source"), top=st.drive):
        link.drive_calibrated = True
        sess.advertise_calibrated_drive(True)
        log("calibrated_drive", source="tx-peak" if getattr(args, "tx_peak", None) else "calibrate-drive",
            uncapped=natural_ok)
    # Limp mode (A13 §3 item 4, owner 2026-12-11): no calibration on this band, so this station's transmissions fly
    # neither rung 0 nor rung 15 (CONNECT bit 3 cleared, bit 6 never set) and it says so once a session.
    if not _drive_is_calibrated(args, st.drive.get("source")):
        link.family_calibrated = False
        sess.advertise_calibrated_family(False)
        log("limp_mode", band=st.drive.get("band"), source=st.drive.get("source"),
            peak=coherent_peak, withheld=[0, 15])
        print(f"  limp mode: not calibrated on {st.drive.get('band') or 'this band'}; rungs 0 and 15 withheld "
              f"until it is (Calibrate, or --calibrate-drive)", flush=True)
    # The post-decode body of each turn, and the per-session state it carries (RX-fail dump
    # count, the once-per-session peer record, the OLLA high-water) -- shared with the sim gate.
    rx_turn = RxTurn(link, sess, log, scheduled_end=getattr(args, "scheduled_end", None),
                     crawl_detector=crawl_detector_setting(args),
                     continuous_rx=getattr(args, "continuous_rx", True))
    rx_turn.expected_end_decode = bool(getattr(args, "expected_end_decode", True))
    rx_turn.final_decode_budget = getattr(args, "final_decode_budget", None)   # B4, off; None reads the env
    # A8: the sensor `_build` made, if any. `getattr` because several tests build a session by
    # hand and never pass through `_build`.
    rx_turn.busy = getattr(sess, "busy_detector", None)
    rx_turn.host = getattr(args, "stream_host", None)     # BUSY lines to a TNC host
    # BACKLOG 4d D1c (defect fix 2026-12-06): a listening responder whose host dials ends its idle listen at once, so the
    # host's CONNECT runs on this bring-up instead of waiting until a call is heard (VARA's contract; `RF-bench`
    # 2026-12-06: 287 s). Only before any CONNECT: a session in progress is never cut.
    # The host may also end the listen itself (LISTEN OFF, the station API's `stop`): `listen_should_end` covers both.
    _end_listen = getattr(rx_turn.host, "listen_should_end", None) or getattr(rx_turn.host, "dial_pending", None)
    if callable(_end_listen) and sess.role is TurnRole.RESPONDER:
        rx_turn.idle_abort = lambda: bool(sess.is_idle and _end_listen())
    # A8: a window that opens on the peer's CW ID waits one ID longer before its ceiling fires.
    rx_turn.ceiling_extension = peer_id_ceiling_extension(sess, sid)
    rx_turn.on_delivered = lambda: _record_inbox(args, sess, log_path)
    # One definition of the opening window, both roles. `start()` used to return
    # `TurnAction()` for a responder — listen_s = 0.0 against a real recovery ceiling — and
    # this line carried a local `_recovery_listen()` workaround around it, a private reach
    # into the session for a number the session owns. P2's 2.9(4) fixed it at the source.
    # B4 (owner GO 2026-11-24, prd_final_decode_budget_2026-11-24.md): `t_symiter` is measured once, here, before the
    # first key-down (SP-3 §7.1: measured inside the first window it cost the CONNECT_ACK's preamble, stack-sim 2026-11-14).
    _budget_on = rx_turn.final_decode_budget if rx_turn.final_decode_budget is not None else (
        os.environ.get("FRACTOR_FINAL_DECODE_BUDGET", "") == "1")
    if _budget_on:
        from arq.streaming_rx import _T_SYMITER_MEASURED, calibrate_t_symiter  # noqa: PLC0415
        _t0 = time.monotonic()
        calibrate_t_symiter(link)
        log("final_decode_budget_calibration", t_symiter_s=_T_SYMITER_MEASURED.get("s"),
            how=_T_SYMITER_MEASURED.get("how"), wall_s=round(time.monotonic() - _t0, 3))
    # 4f §3 item 2: the opening CONNECT keys only on a warm detector (the capture's history first, then up to
    # LISTEN_BEFORE_CALL_MAX_S live); `sess.start()` reads the gate.
    # 4b: a caller that knows this peer's path is strong calls it coherent first (the peer memory, owner 2026-11-28).
    _paths = _peer_paths(st, args)
    if sess.role is TurnRole.INITIATOR:
        _tgt = getattr(sess, "target_callsign", "") or ""
        if _peer_path_says_coherent(_paths, _tgt, time.time()):
            link.call_coherent_first = True
        log("peer_path", target=_tgt, coherent_first=bool(link.call_coherent_first),
            entry=_paths.get(_tgt.upper()) if _tgt else None)
    if sess.role is TurnRole.INITIATOR and _gate is not None:
        _listen_before_call(cap if getattr(st, "rx_mode", "legacy") == "streaming" else None, _gate, log)
    action = sess.start()
    keydowns = 0
    airtime_s = 0.0
    last_keyed: tuple[float, float] | None = None   # (fs, keyed peak) of the last key-down
    # THE SLOT IS THE BUDGET (design stance, 2026-08-28 -- PACTOR's branch): the turnaround
    # is a fixed protocol constant, and processing must FIT it. The station therefore
    # measures its real record-end -> key-up span every turn and POLICES the slot -- it never
    # widens a window to accommodate slow code. A violation is an engineering defect with two
    # named fixes: --max-burst (decode of fewer frames fits) now, the port later. The
    # peer's guard (listen_guard_s) absorbs a small overrun; past slot+guard the reply is
    # genuinely late and will cost a bounded retransmit. PTT_ALLOWANCE_S covers what the
    # span cannot see: CAT/relay latency and the audio device starting.
    PTT_ALLOWANCE_S = 0.3
    slot = sess.turnaround_s
    guard = sess.cfg.listen_guard_s
    worst_span = 0.0
    t_listen_end = None
    # What the slot check's span is measured FROM (logged with every `timing` record): under
    # streaming the peer's burst end ("burst_end"; "capture_stop" when no carrier drop was
    # confirmed, e.g. a ceiling), under --legacy-rx the end of the fixed record ("record_end").
    # Either way the span is this station's processing + PTT allowance before it keys again.
    span_from = None
    rx_timing: dict | None = None      # the receive half of the next key-down's `turn_timing`
    last_window_heard = False          # R: only a reply to something heard can be late
    host = getattr(args, "stream_host", None)
    _tx = _ptt_reporting(run_transaction, host)      # VARA's PTT ON/OFF lines to a host (the TNC)
    keydown_cap = getattr(args, "max_keydowns", None)     # not `cap`: that name is the capture device (above)
    while not sess.done and (keydown_cap is None or keydowns < keydown_cap):
        if rx_turn.idle_abort is not None and rx_turn.idle_abort():
            _why = "the host dialled" if callable(getattr(host, "dial_pending", None)) and host.dial_pending() \
                else "the host stopped listening"
            log("listen_ended", reason=_why)      # BACKLOG 4d D1c: a queued CONNECT runs next, or the listen ends
            break
        if host is not None:
            stream_exchange(sess, host)
            # O5-buf (owner option A): when the peer has just acknowledged our bytes the host is told
            # BUFFER fell and writes its next ones within milliseconds; an idle turn waits up to
            # STREAM_WRITE_GRACE_S for them, then carries them (`TurnSession.refill_idle`) instead of
            # a KEEPALIVE round trip (bench 2026-10-23: 27.3 s per 889-byte window, 4 s of it data).
            acked = sess.stream_acked
            if (acked > getattr(host, "acked_seen", 0) and sess.refill_idle_candidate(action)
                    and callable(getattr(host, "pending_bytes", None))):
                t_grace = time.monotonic()
                while (not host.pending_bytes()
                       and time.monotonic() - t_grace < STREAM_WRITE_GRACE_S):
                    time.sleep(0.02)
                stream_exchange(sess, host)
            host.acked_seen = acked
            action = sess.refill_idle(action)
        # H6: re-cut a burst the transmit rung can no longer carry (see dry_run). A no-op
        # whenever it already fits, which is nearly every turn.
        action = refit_for_rung(link, sess, action)
        # R (H-overlap, owner 2026-10-24; `TurnConfig.defer_late_reply`): a reply to a burst we heard,
        # keyed after the peer's ceiling for it, is withdrawn -- the peer has re-keyed or is about to,
        # and we answer that. Lateness runs from the resolved burst end to now.
        # The carrier tracker's drop when it saw one, else the decoded burst's off-air instant: at depth
        # the tracker confirms no drop and R was blind (deep re-fly 4, `RF-bench` 2026-10-25).
        _burst_end = None
        if last_window_heard:
            _burst_end = (rx_timing or {}).get("burst_end_mono")
            if _burst_end is None:
                _burst_end = (rx_timing or {}).get("decoded_end_mono")
        if _burst_end is not None:
            _deferred = sess.late_replies_deferred
            action = sess.late_reply_rule(action, time.monotonic() - float(_burst_end),
                                          (rx_timing or {}).get("peer_burst_s"))
            if sess.late_replies_deferred > _deferred:
                log("late_reply_deferred", lateness_s=round(time.monotonic() - float(_burst_end), 3))
        # The closing ID the previous session owed (`prd_closing_id_listen_2026-11-28.md` §3): keyed while this session is
        # still idle, once the channel reads clear or the bound has passed; a CONNECT heard first takes it over.
        _due = _owed_id_due(getattr(st, "id_owed_until", None), sess, action, time.monotonic())
        if _due == "drop":
            log("station_id", position="deferred", keyed=False, reason="a CONNECT came first")
            st.id_owed_until = None
        elif _due == "key":
            _owed = _key_closing_id(sid, rig, dev, st.id_owed_keyed, _tx, log, key_t0=key_t0, position="deferred")
            st.id_owed_until = None
            if _owed is not None:
                airtime_s += _owed
        if action.frames:
            keydowns += 1
            # built_k pins the encode rung to the block the burst was CUT at (see dry_run):
            # a burst built on rung 0 (k=1458) then transmitted after the peer report drops
            # us to a k=972 rung would crash `to_bits`; built_k keeps the encode rung's block
            # equal to what the frames were cut at (review 2026-08-29, burst-k transition hole).
            _dack_txs_before = getattr(link, "detected_ack_txs", 0)
            audio, rung = link.transmit(action.frames, built_k=action.built_k)
            # A CONNECT's window is priced for the CONNECT just keyed (deep re-fly 6, `RF-bench`).
            action = sess.reprice_connect(action)
            # Whether THIS key-down was a detected ACK. `sess.last_dack_reason` is the most recent
            # DECISION, which a recovery KEEPALIVE never consults, so on its own it labelled
            # robust recovery frames "keyed" (0 dB robust bench, 2026-09-29).
            _dack_this = getattr(link, "detected_ack_txs", 0) > _dack_txs_before
            # A8 STATION ID: when this key-down would end past the 600 s interval, the CW ID
            # rides IN FRONT of the burst in the same key-down -- approved by the same LBT gate
            # and band-plan interlock as the burst, keyed only while we hold the turn.
            id_s = 0.0
            if sid.on_this_keydown(audio.size / link.link(rung).fs, detected_ack=_dack_this,
                                   keys_detected_acks=getattr(link, "detected_ack_txs", 0) > 0):
                audio = sid.prepend(audio, link.link(rung).fs)
                id_s = sid.duration_s + sid.gap_s
                log("station_id", position="periodic", n=keydowns, text=sid.text,
                    mode="CW", wpm=sid.wpm, tone_hz=sid.tone_hz, keyed_s=round(id_s, 3),
                    count=sid.timer.count)
            # TRANSMIT DRIVE (--tx-peak, 2026-09-13). The whole TX path passes the waveform
            # through untouched -- AdaptiveLink.transmit -> RungLink.transmit_burst ->
            # SoundDeviceAudio.play -- so before this the station had NO drive control at all and
            # keyed at the modem's natural peak. Opt-in, so default behaviour is byte-identical.
            # Scale here, after the rung is chosen and before the airtime print and
            # run_transaction(), so every downstream consumer sees the array that is actually keyed.
            tx_peak = getattr(args, "tx_peak", None)
            if not tx_peak and top_peak and DEFAULT_LADDER[rung].needs_calibrated_drive:
                tx_peak = top_peak           # A13: rung 15 at its own linear drive, the family at R3's
            if not tx_peak and coherent_peak and not link.link(rung).is_robust:
                tx_peak = coherent_peak      # --calibrate-drive: the coherent family only; FSK is clean natural
            if tx_peak:
                pk = float(np.max(np.abs(audio))) if audio.size else 0.0
                if pk > 0.0:
                    audio = audio * (float(tx_peak) / pk)
            else:
                # No drive set: a robust burst's natural peak (1.414, ~1.8 at the card's rate)
                # clips the sound card; key it at the top of the coherent family's peak range.
                audio = cap_natural_drive(audio)
            tx_stamps: dict = {"tx_built_mono": time.monotonic()}
            if t_listen_end is not None:
                # The session's turnaround (frame v9: what this end allows its peer, cold until measured on the
                # peer's replies). A diagnostic of our own reply span against it: the peer measures ours the same way,
                # so between like stations it is the slot our reply is judged by.
                slot = sess.turnaround_s
                span = time.monotonic() - t_listen_end + PTT_ALLOWANCE_S
                worst_span = max(worst_span, span)
                fits = span <= slot
                # `gated` keeps worst_span honest: a fleet of gated (near-free) windows
                # must not read as "the port debt is paid" — only spans from windows
                # that ran the full decode name that debt (prd_acquisition_gate.md F13).
                log("timing", n=keydowns, span_s=round(span, 3), slot_s=slot,
                    fits=fits, gated=(link.last_acq[2] if link.last_acq else None),
                    span_from=span_from)
                if not fits:
                    sev = ("reply LATE -- will cost a retransmit"
                           if span > slot + guard else "eating the guard margin")
                    print(f"  !! SLOT EXCEEDED: {span:.2f}s > {slot:.2f}s budget "
                          f"({sev}). Fix: --max-burst lower, or faster processing.",
                          flush=True)
            fs_tx = link.link(rung).fs      # the KEYED rung's rate, not the anchor's
            secs = audio.size / fs_tx
            airtime_s += secs
            # The drive the closing ID must match: this key-down's rate and its KEYED peak
            # (after --tx-peak), so the ID goes out at the data's own PEP.
            last_keyed = (fs_tx, float(np.max(np.abs(audio))) if audio.size else 0.0)
            print(f"  TX {keydowns}: rung {rung} "
                  f"({DEFAULT_LADDER[rung].info_bps:.0f} bps) x{len(action.frames)} "
                  f"[{', '.join(f.type.name for f in action.frames)}] "
                  f"{secs:.1f}s" + (f" (incl. CW ID {id_s:.1f}s)" if id_s else ""),
                  flush=True)
            log("tx", n=keydowns, rung=rung, info_bps=DEFAULT_LADDER[rung].info_bps,
                frames=[f.type.name for f in action.frames], airtime_s=round(secs, 3),
                station_id_s=round(id_s, 3),
                # Detected ACK instrument (PRD 2026-09-29): whether this key-down WAS a code, and
                # the latest decision's reason (meaningful only on an acknowledgement-only reply).
                dack_keyed=_dack_this,
                dack=getattr(sess, "last_dack_reason", None),
                dack_sent=getattr(sess, "detected_acks_sent", 0),
                dack_accepted=getattr(sess, "detected_acks_accepted", 0),
                # A detection the session refused (guard, tag or state): the on-air false-alarm
                # evidence the 2026-09-30 kill rule is judged on, with dack_rx and the peer's dack_sent.
                dack_rejected=getattr(sess, "detected_acks_rejected", 0),
                dack_rx=getattr(link, "detected_ack_rxs", 0),
                scl_rescues=getattr(link, "short_control_last_rescues", 0),
                short_rx=getattr(link, "short_control_rxs", 0),
                # The drive this key-down actually flew at. An operating point that is not in the
                # log becomes a wrong number in a later comparison -- this project's own history.
                tx_peak=(float(tx_peak) if tx_peak else None),
                **_progress_fields(sess))
            # Declare this key-down's length so the watchdog's bound can TIGHTEN to it
            # (min(max_key_s, 1.5*secs + 5); it can never be loosened by a wrong number),
            # and stamp the key-up time so a trip can report how long PTT was down.
            rig.expect_key(secs)
            key_t0["t"] = time.monotonic()
            key_t0["last_down"] = key_t0["t"]
            _tx(audio, fs_tx, rig, dev, stamps=tx_stamps)
            key_t0["last_up"] = time.monotonic()
            key_t0["t"] = None
            tx_stamps["play"] = getattr(dev, "last_play", None)
            _tt = turn_timing_record(rx_timing, tx_stamps, airtime_s=secs)
            log("turn_timing", n=keydowns, **_tt)
            rx_timing = None
        # Window instrumentation (2026-09-13). The turn-protocol fault diagnosed that day -- the
        # initiator's window closing a fixed ~1.05 s before the responder's reply began -- was
        # INVISIBLE to the `timing {span_s, fits}` record, which polices record-end -> key-up only
        # and reported `fits` on the very turns whose replies were structurally late. It had to be
        # reconstructed at +/-0.5 s by overlaying an SDR capture on two logs. These stamps make
        # lateness measurable directly: window open/close and the last key-down/up on this
        # process's monotonic clock (for durations), plus a wall-clock stamp at window open so two
        # stations' logs can be put on one axis (monotonic clocks are per-process).
        dump_stem = (os.path.splitext(log_path)[0] if log_path
                     else os.path.join("results", f"field_s{args.session_id}"))
        if _pass > 1:
            # A long-lived station's later sessions write beside the first, under one log stem: each pass its own
            # names, or session 2's window 1 overwrote session 1's (2026-11-25). The rx record names the file it wrote.
            dump_stem = f"{dump_stem}_p{_pass}"
        if cap is not None:
            # STREAMING (default): the ring starts now that PTT is down, capture stops at the
            # peer's burst end, and `listen_s` is only the ceiling. Same post-decode body.
            action, _burst, t_listen_end, burst_end = rx_turn.receive_streaming(
                cap, action, n=keydowns, key_t0=key_t0, cap_fs=cap_fs, dump_stem=dump_stem)
            last_window_heard = any(h is not None for h in (getattr(_burst, "heard", None) or []))
            rx_timing = dict(getattr(_burst, "timing", None) or {}, burst_end_mono=burst_end,
                             window_close_mono=t_listen_end,
                             after_decode_done_mono=time.monotonic())
            span_from = "burst_end" if burst_end is not None else "capture_stop"
            if burst_end is not None:
                t_listen_end = burst_end
            continue
        # --legacy-rx: the blocking full-window record, exactly as before WS2 step 3 -- except
        # that in session the record also covers the peer's CW ID (A8), so it is longer by
        # `peer_id_allowance_s` and, this path keying at window END, so is every legacy turn.
        action = rx_action_for_peer_id(action, sess, sid)
        t_window_open = time.monotonic()
        t_window_open_wall = time.time()
        # The record must hold one frame of the rung our just-keyed report COMMANDED; the action's
        # listen_s was priced before that report went on the wire (`commanded_listen_floor_s`).
        rec = dev.record(max(float(action.listen_s), commanded_listen_floor_s(link, sess)), cap_fs)
        t_listen_end = time.monotonic()
        span_from = "record_end"
        # Size the decode attempt from how much audio the window could hold at the rung we
        # expect; frames past the end come back as misses.
        block_s = max(link.link(link.rx_rung).frame_airtime_s, 1e-6)
        n_slots = max(1, int(rec.size / cap_fs / block_s) + 1)
        heard, meas, used = link.receive(rec, n_slots, idle=sess.is_idle,
                                         expect_control=sess.expects_control, fs=cap_fs,
                                         slots_at=link.slots_for_span(rec.size / cap_fs))
        # Everything after the decode -- RX print, CFO warning, RX-fail dump, the `rx` record, the
        # session update in station order, the OLLA feed, the peer record, robust-establish --
        # is `RxTurn.after_decode`, the same code the sim gate (`scripts/run_station_sim.py`) runs.
        action = rx_turn.after_decode(
            heard, meas, used, keyed=bool(action.frames), n=keydowns, slots=n_slots,
            listen_s=action.listen_s,
            window=_window_stamps(t_window_open, t_listen_end, t_window_open_wall, key_t0,
                                 rx_mode="legacy"),
            rec=rec, cap_fs=cap_fs, dump_stem=dump_stem, dev=dev)
        rx_timing = dict(window_close_mono=t_listen_end, after_decode_done_mono=time.monotonic())
    if host is not None:
        stream_exchange(sess, host)                # the last turn's received bytes
        host.on_event("closed", getattr(sess, "peer_callsign", "") or "")
    # A8 CLOSING ID: the session is over and no reply is owed. Only if this session keyed anything -- a responder that
    # never heard a CONNECT stays silent, as `session_closed` requires. It listens first (owner 2026-11-29): the next
    # caller may already be keying, and on stack-sim the blind ID landed on its CONNECT 9 times in 9.
    closing_id = None
    if last_keyed is not None:
        _cap = cap if getattr(st, "rx_mode", "legacy") == "streaming" else None
        _det = getattr(sess, "busy_detector", None)
        if _closing_id_busy(_cap, _det, log) and keep:
            st.id_owed_until = time.monotonic() + CLOSING_ID_DEFER_MAX_S
            st.id_owed_keyed = last_keyed
            log("station_id", position="closing", keyed=False, deferred=True, defer_max_s=CLOSING_ID_DEFER_MAX_S)
        else:
            if _det is not None and bool(getattr(_det, "busy", False)):
                log("station_id", position="closing", keyed=False, deferred=True,
                    waited_s=round(_wait_until_clear(_cap, _det, log), 2))
            closing_id = _key_closing_id(sid, rig, dev, last_keyed, _tx, log,
                                         key_t0=key_t0)
            if closing_id is not None:
                airtime_s += closing_id
    st.noise_ref = list(getattr(link, "_fd_noise_ref", None) or [])
    st.busy = getattr(sess, "busy_detector", None)    # 4f: the station's detector, for the next session's call
    _peer_path_record(_paths, sess, link, time.time())
    if getattr(args, "peer_paths", None):
        try:
            with open(args.peer_paths, "w") as fh:
                json.dump(_paths, fh)
        except OSError as e:                     # a full disk must not turn a session into a crash
            log("peer_paths_write_failed", error=repr(e))
    if keep:
        st.session_off()      # PTT released and verified; the rig and the capture stay open for the next session
    else:
        _safe_off()
        _close_capture()      # after the PTT release and rig close, never before
    if sess.role is TurnRole.RESPONDER:
        print(f"received: {sess.received_data()!r}", flush=True)
        if not rx_turn.delivered_recorded:
            _record_inbox(args, sess, log_path)
    delivered = len(sess.received_data()) if sess.role is TurnRole.RESPONDER else 0
    print(f"  slot check: worst span {worst_span:.2f}s vs {slot:.2f}s budget "
          f"(+{guard:.1f}s guard) -> "
          f"{'FITS' if worst_span <= slot else 'EXCEEDS -- reduce --max-burst'}", flush=True)
    print(f"session done: {sess.done}  key-downs: {keydowns}  "
          f"retransmits: {sess.retransmits}  rung changes: {link.rung_changes}  "
          f"chase combines: {link.combines}", flush=True)
    if keep and getattr(sess, "closed_ack", None) is not None:
        _csid, _cack = sess.closed_ack
        st.prior_close = (_csid, _cack, time.monotonic() + sess.cfg.linger_turns * sess._listen_for(1))
    log("session", done=bool(sess.done), keydowns=keydowns, airtime_s=round(airtime_s, 3),
        dup_closes_answered=int(getattr(sess, "dup_closes_answered", 0) or 0),
        # `gave_up` decides this process's EXIT CODE (`ok_exit` below) and was absent from this
        # record until 2026-09-13, which made a nonzero exit unexplainable after the fact: two
        # bench sessions logged identical `done=True, delivered_bytes=0` yet exited 0 and 1, and
        # the only discriminator lived in memory. A summary that omits the field driving the
        # verdict forces the reader to re-derive it, or to guess -- both were tried, at length.
        gave_up=bool(sess.gave_up),
        delivery_complete=bool(getattr(sess, "delivery_complete", False)),
        # Integrity (owner gate 2026-09-28, item 3): the end-to-end check's verdict at each end
        # (`integrity_failed` receiver-side, `peer_integrity_abort` sender-side -- both mean the
        # message was NOT delivered and exits nonzero through the verdicts above), how often the
        # completing frame was rejected, and what the two receive-side rules removed.
        stream_crc=bool(sess.stream_crc_agreed),
        integrity_failed=bool(sess.integrity_failed),
        integrity_rejections=int(sess.integrity_rejections),
        peer_integrity_abort=bool(sess.peer_integrity_abort),
        unconverged_drops=int(link.unconverged_drops),
        known_bits_idle_skips=int(link.known_bits_idle_skips),
        retransmits=sess.retransmits, rung_changes=link.rung_changes,
        announced_end_replies=int(getattr(sess, "announced_end_replies", 0)),
        # who keys after silence (Yr, prd_silent_turn_2026-12-02.md): windows this end let pass, recovery polls
        silent_yields=int(getattr(sess, "silent_yields", 0)), silence_polls=int(getattr(sess, "silence_polls", 0)),
        combines=link.combines, anchor_rescues=link.anchor_rescues,
        control_rung_rescues=link.control_rung_rescues,
        short_control_txs=link.short_control_txs, short_control_rxs=link.short_control_rxs,
        delivered_bytes=delivered,
        goodput_bps=(round(delivered * 8 / airtime_s, 1) if airtime_s > 0 else 0.0),
        tx_rung_final=link.tx_rung, peer_snr_final=link._peer_snr,
        # play/record calls in which >=1 over/underrun was flagged -- NOT a count of
        # xruns (the blocking PortAudio API cannot give one). See the rx record above.
        xrun_flagged_calls=getattr(dev, "xruns", None),
        tx_total_s=round(getattr(rig, "tx_total_s", 0.0), 2),
        station_ids=sid.timer.count, closing_id_s=closing_id,
        # This process's monotonic clock at the session's end (after the closing ID and the PTT release), the same
        # clock as the rx records' window stamps: a long-lived station's turnaround between sessions reads off it.
        ended_mono=round(time.monotonic(), 4))
    if log_path:
        print(f"  logged -> {log_path}", flush=True)
    # Honest exit (WS6.4): success is DELIVERY, not merely reaching DONE — retry exhaustion also
    # sets done=True. The receiver's verdict is delivery_complete (the whole stream arrived, not
    # a truncated prefix); the sender's is a clean close (done and not gave_up). A give-up or a
    # truncated receive exits nonzero so a failed outing is visible to the shell / --serve caller
    # and the analyzer, not silently logged as success.
    if sess.role is TurnRole.RESPONDER:
        ok_exit = sess.delivery_complete
    else:
        ok_exit = sess.done and not sess.gave_up
    if teardown["unverified"]:
        # The transmitter may be latched (release_ptt already printed the banner naming
        # both recovery routes). This is terminal: serve() must not re-listen and key
        # again over a radio in an unknown state (todo 0.2, exit 3).
        raise SystemExit(EXIT_PTT_UNVERIFIED)
    return 0 if ok_exit else 1



#: A band with no stored calibration keys its coherent rungs at this audio peak (owner 2026-12-06): clean on both bench
#: rigs, the IC-7300 2520-2550 Hz at 5-100 W and the FTX-1F within 2800 Hz at 5 and 10 W (`RF-bench`,
#: `p_emit_ic7300_2026-10-18.md`, `drive_calibration_landing_2026-10-18.md`).
DRIVE_SAFE_PEAK = 0.066


def load_drive_table(path) -> dict:
    """``--drive-table``: the stored drive per band, ``{band: {"peak", "natural_ok", "uncapped", "reason", "at"}}``."""
    import json as _json  # noqa: PLC0415
    try:
        with open(path, encoding="utf-8") as f:
            t = _json.load(f)
        return t if isinstance(t, dict) else {}
    except (OSError, ValueError):
        return {}


def save_drive_entry(path, band: str, **entry) -> dict:
    """Store one band's calibration (atomic replace)."""
    import json as _json  # noqa: PLC0415
    import os as _os  # noqa: PLC0415
    t = load_drive_table(path)
    t[band] = {**entry, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        _json.dump(t, f, indent=1, sort_keys=True)
    _os.replace(tmp, path)
    return t


def _start_station_api(port: int, log_path: str | None = None):
    """The local API for a station the operator UI launched (§2.10a): the session-log sink and the audio tap. A port
    already in use (another station) leaves this one without an API; the station itself carries on."""
    import importlib.util  # noqa: PLC0415
    try:
        from pathlib import Path as _Path  # noqa: PLC0415
        spec = importlib.util.spec_from_file_location("station_api", _Path(__file__).with_name("station_api.py"))
        station_api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(station_api)
        api = station_api.StationApi(port=int(port), version=f"station {STATION_VERSION}",
                                     log_path=str(log_path) if log_path else None).start()
    except OSError as e:
        print(f"station API not started on port {port}: {e}", file=sys.stderr, flush=True)
        return None
    LOG_OFFSET_SINKS.append(api.log_sink)
    station_api.AudioTap(api).start()
    return api


def _refuse_config(e: Exception) -> int:
    """The station's config file refused (`radio/station_config.py` names the file and the setting): one ``*** REFUSED``
    line and exit 2 before anything is opened, the convention every start refusal keeps (owner 2026-12-11)."""
    print(f"*** REFUSED: the config file {e}. Nothing was opened and nothing was keyed. ***", file=sys.stderr, flush=True)
    return EXIT_PREFLIGHT


def main(argv=None) -> int:
    # Operator- and machine-specific settings (callsign, rig port, audio device)
    # come from a git-ignored `.env` -- see `radio/station_env.py` and
    # `.env.example`. It never overwrites an already-set variable, so an explicit
    # flag still wins and a real environment variable still wins over the file.
    # Loaded before the parser is built because the defaults below read it.
    load_dotenv()
    # The station's config file (`radio/station_config.py`, owner 2026-11-25): its identity fills the environment where
    # nothing (a real variable, `.env`) has, before the parser reads it; its protocol settings become the parser's
    # defaults just before parsing, so a flag still wins. No file, no change. A bad file refuses to start, by name, as
    # every other start refusal does (`*** REFUSED`, exit 2; owner 2026-12-11), not on a traceback.
    try:
        config_path = station_config.default_path()
        config_values = station_config.load(config_path) if config_path is not None else {}
        station_config.apply_identity(config_values)
    except station_config.ConfigError as e:
        return _refuse_config(e)

    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--role", choices=["initiator", "responder"], default="initiator")
    ap.add_argument("--callsign", default=station_default("FRACTOR_CALLSIGN", "N0CALL"),
                    help="station callsign for identification (default: $FRACTOR_CALLSIGN, "
                         "else N0CALL, which is REFUSED: the station will not key without a real "
                         "callsign). Keyed as a CW ID (DE <CALL>) every 600 s of a session and at "
                         "its end -- no flag disables that. Also rides the frame-v4 CONNECT/CONNECT_ACK "
                         "payload on the wire (WS6.7) and tags the forensic log.")
    ap.add_argument("--message", default=None,
                    help="text to send (initiator). Default: 'CQ CQ DE {callsign} FRACTOR V0.03'.")
    ap.add_argument("--message-file", default=None, metavar="PATH",
                    help="send this file's bytes instead of --message (initiator; at most 200000 bytes, "
                         "the largest transfer proven on the bench). The file name does not travel: the "
                         "receiving station names what it stores (--inbox).")
    ap.add_argument("--inbox", default=station_default("FRACTOR_INBOX"), metavar="DIR",
                    help="write each delivered payload to DIR/<UTC>_<PEER>_<sid>.bin with a .json sidecar "
                         "(integrity verdict, size, SHA-256); a session that heard a peer but did not "
                         "deliver leaves only the sidecar (responder; default: $FRACTOR_INBOX).")
    ap.add_argument("--session-id", type=int, default=None,
                    help="turn-protocol session id 1..255, the caller's (a responder adopts the id its caller sends; PROTOCOL.md §5). "
                         "Default: a random id chosen at launch and logged -- a fixed default "
                         "(was 42) collides with every other Fractor pair and our own restarts "
                         "on a shared frequency (review 6.5). Sims/tests pass an explicit id "
                         "for determinism.")
    ap.add_argument("--audio-device", type=_audio_dev,
                    default=(_audio_dev(station_default("FRACTOR_AUDIO_DEVICE"))
                             if station_default("FRACTOR_AUDIO_DEVICE") else None),
                    metavar="DEV",
                    help="sound-card index, or 'IN,OUT' for a split codec that enumerates capture "
                         "and playback separately (IC-7300). --auto-audio resolves the pair by "
                         "probing for the loudest USB codec, which is not deterministic with two "
                         "radios attached, so a two-station run on one machine wants the explicit "
                         "form.")
    ap.add_argument("--auto-audio", action="store_true")
    # The model falls back to the IC-7300 (3073). The port has no fallback: it fell back to the author's own USB
    # serial device, which no other machine has (O-pub scrub, 2026-12-08); a CAT station without one refuses at
    # bring-up and says where to set it.
    ap.add_argument("--rig-model",
                    default=station_default("FRACTOR_RIG_MODEL") or "3073")
    ap.add_argument("--rig-port",
                    default=station_default("FRACTOR_RIG_PORT") or None,
                    help="the rig's CAT serial device (FRACTOR_RIG_PORT; the console's Station tab sets it). "
                         "Not needed with --ptt-rts, --ptt-dtr, --vox or the Hamlib dummy (model 1)")
    ap.add_argument("--rig-baud", type=int,
                    default=station_default_int("FRACTOR_RIG_BAUD"))
    ap.add_argument("--rig-conf", default=None, metavar="PARM=VAL[,...]",
                    help="rigctld --set-conf. Default: the model's entry in "
                         "radio.hardware.RIGCTLD_CONF_DEFAULTS (FTX-1 1051: post_write_delay=0). "
                         "Pass '' to run rigctld with none.")
    ap.add_argument("--vox", action="store_true")
    ap.add_argument("--ptt-type", choices=["rig", "rts", "dtr", "cm108"], default="rig",
                    help="Hamlib PTT wiring for the default rigctld path: 'rig' = CAT PTT "
                         "(IC-7300/FT-991); 'rts'/'dtr' = hardware PTT on a modem line WITH "
                         "CAT freq/mode readback still live (the common Digirig config); "
                         "'cm108' = sound-chip GPIO. See docs/reference/prd_hamlib_rig.md.")
    ap.add_argument("--ptt-port", metavar="PORT",
                    default=station_default("FRACTOR_PTT_PORT") or None,
                    help="separate serial port for hardware PTT (Y-cable); defaults to "
                         "--rig-port (one-port Digirig)")
    ap.add_argument("--civaddr", type=lambda s: int(s, 0), default=None, metavar="ADDR",
                    help="Icom CI-V address (e.g. 0x94); needed off-default or with two Icoms")
    ap.add_argument("--set-mode", metavar="MODE", default=None,
                    help="put the rig in MODE at bring-up (e.g. PKTUSB = IC-7300 USB-D) so "
                         "USB/line audio reaches the modulator; else it is front-panel procedure")
    ap.add_argument("--ptt-rts", metavar="PORT", default=None,
                    help="RAW-serial PTT on RTS (bypasses Hamlib, no CAT readback) — the "
                         "proven TX-500 path for a CAT-dead radio; also drops the line when "
                         "the station process dies (safer on kill-9 than the daemon)")
    ap.add_argument("--ptt-dtr", metavar="PORT", default=None,
                    help="RAW-serial PTT on DTR (bypasses Hamlib, no CAT readback)")
    ap.add_argument("--acq-gate", type=float, default=None, metavar="K",
                    help="CFAR acquisition gate: skip demodulation when the Schmidl-Cox "
                         "peak < K x trace median (receiver-only; see "
                         "docs/reference/prd_acquisition_gate.md; run both ends gated or "
                         "neither)")
    ap.add_argument("--serve", action="store_true",
                    help="responder service mode: run sessions forever (re-resolves audio "
                         "and re-runs the CAT preflight between sessions); Ctrl-C stops")
    ap.add_argument("--acq-gate-audit", type=int, default=0, metavar="N",
                    help="with --acq-gate: run every Nth window ungated and log whether "
                         "the gate would have erred (0 = off)")
    ap.add_argument("--t2", action=argparse.BooleanOptionalAction, default=True,
                    help="fractionally-spaced (T/2) receive; receiver-only, safe at one end. "
                         "DEFAULT ON since 2026-09-13 (owner gate). Two of three bench radios "
                         "REQUIRE it somewhere and a station cannot choose what the far end "
                         "transmits: the FTX-1F's receiver has an error floor no SNR clears "
                         "(0/4 at 23.2 dB where another pair took 15.6), and the IC-7300's "
                         "TRANSMISSION needs it — re-decoding a fixed-gain SDR capture of its own "
                         "bursts four ways gives every rung 1/1 on T/2 against 0/3 on symbol-spaced "
                         "at 4344 and 5554 bps. Across ~70 earlier real captures plus the 2026-09-13 "
                         "ladder sweeps there is no real capture where symbol-spaced decoded and T/2 "
                         "did not. Use --no-t2 to disable: the sim gate measured a real cost on "
                         "ccir_moderate fading (-26 paired, p<0.0001), which this project has never "
                         "yet checked against a real ionospheric path. Tap count is NOT part of this "
                         "default and stays at the shipped turbo_config value — see --taps.")
    ap.add_argument("--taps", type=_taps, default=None, metavar="N",
                    help="equalizer SPAN override for the coherent rungs (turbo_config.n_taps). "
                         "Receiver-only and safe at one end, the same shape as --t2. **DEFAULT "
                         "UNSET = the ladder's shipped 6 taps, since the 2026-09-27 owner gate** "
                         "(docs/devlog.md 'Owner gates taken 2026-09-27' item 2), which reversed "
                         "the 2026-09-13 gate that had defaulted the station to 12: on the real "
                         "coherent captures the 12-tap receiver LOST 12/0 frames to 6 taps at "
                         "T/2 (p=0.00049, docs/bench_results/adaptive_alignment_2026-09-27.md "
                         "leg 2) and was the worst arm on every sky flight of 2026-09-27. "
                         "`--taps 12` stays available as the opt-in for the FTX-1F RECEIVE case, "
                         "the reason the override exists: on the IC-7300 -> FTX-1F path the "
                         "shipped 6 taps score 0/3 on rungs v4-2 and v4-1 while 12 score 3/3, two "
                         "independent impairments stacked (that transmitter needs T/2 SPACING, "
                         "which 6 taps already give; that receiver additionally needs the SPAN). "
                         "Wider is NOT monotonically better: 2560 paired sim trials put 6 -> 12 "
                         "free (p=0.136) and 12 -> 20 at -50 (p=1.65e-13), and the real captures "
                         "now put 6 ahead of 12.")
    ap.add_argument("--jurisdiction", default=station_default("FRACTOR_JURISDICTION", None),
                    help="whose band plan the keying interlock applies (radio/jurisdictions.py; "
                         "docs/reference/jurisdiction_survey_2026-10-17.md): JA (the JARL plan), "
                         "US, CA, AU or DE; any other code refuses to key. Unset: only where all "
                         "five plans allow it (radio.band_plan.COMMON). Also FRACTOR_JURISDICTION "
                         "in .env.")
    ap.add_argument("--licence-class", default=station_default("FRACTOR_LICENCE_CLASS", None),
                    help="the operator's licence class for --jurisdiction other than JA: US "
                         "extra/advanced/general/technician/novice, CA basic/basic_honours/"
                         "basic_morse/advanced, AU foundation/standard/advanced, DE a/e/n. "
                         "Unset or unknown refuses to key. Also FRACTOR_LICENCE_CLASS in .env.")
    ap.add_argument("--target", default=None, metavar="CALL",
                    help="the station an initiator's CONNECT calls (default: anyone, a CQ-style call). "
                         "A responder answers only a CONNECT naming its --callsign or no one "
                         "(the v5 addressed CONNECT, prd_wire_v5_2026-10-13.md item 4).")
    ap.add_argument("--known-bits", choices=("off", "crawl", "structural", "session"),
                    default="crawl",
                    help="a-priori (known-bit) decoding on the robust rungs "
                         "(arq/known_frame.py, fec/known_bits.py): the Viterbi payload decoder "
                         "is told the header bits the receiver already knows, on in-session "
                         "windows only (never while IDLE). DEFAULT 'crawl' (owner gate 15, "
                         "2026-09-28): the 'structural' claim (version, the zero top bits of "
                         "length and burst_len, rate_idx) on rungs 4/5/6's 96-bit blocks -- "
                         "real-HF 9 won / 0 lost on rung 4, 0 false accepts "
                         "(docs/bench_results/known_bits_real_captures_2026-09-28.md). "
                         "'structural' extends it to every robust rung; 'session' adds the "
                         "session id, spending the session-id filter's noise rejection -- a "
                         "CRC-valid noise decode then reaches session state at ~2^-16 per "
                         "robust window (docs/bench_results/known_bits_rung16_2026-09-27.md). "
                         "'off' disables it. Receiver-only and safe at one end.")
    ap.add_argument("--ceiling-upshift", dest="ceiling_upshift", type=float, default=5.0,
                    metavar="DB",
                    help="rate control: on a ROBUST rung whose reported SNR is within DB of that "
                         "rung's measured estimator ceiling, a clean decode steps the outer-loop "
                         "offset up (C3 remedy U1c, owner gate 2026-10-04: opt-in at 5). The "
                         "split-baud SNR estimator saturates on a dispersive path, so after a deep "
                         "fade a link recovering to +8..+10 dB@4k sat on rung 8; in protosim this "
                         "takes those sessions to 0.44-0.50x the delivery time, standing matrix "
                         "unchanged (c3_session_cost_2026-10-04.md). DEFAULT 5 since 2026-10-06 (audit A4: VARA's "
                         "ACK2 and PACTOR's CS4/CS5 upshift on delivery alone); 0 = off.")
    ap.add_argument("--no-progress-s", dest="no_progress_s", type=float, default=None,
                    metavar="SECONDS",
                    help="an established session gives up only after this many SECONDS without "
                         "forward progress AND its silent-window budget (audit A2, owner gate "
                         "2026-10-06: Mercury 180 s, ARDOP 120 s; the window count alone was a "
                         "budget of 15 s to 5 min by rung). Default 180; 0 restores the "
                         "window-only rule.")
    ap.add_argument("--fade-hold-s", dest="fade_hold_s", type=float,
                    default=DEFAULT_FADE_HOLD_S,
                    help="the time-bounded hold (owner gate 2026-09-27, "
                         "docs/reference/prd_time_bounded_hold.md): while C1 S2 has armed a fade "
                         "fallback, give up after this many SECONDS without forward progress "
                         "instead of after max_burst_retries silent WINDOWS -- Mercury's "
                         "no-progress budget. A window is as long as whatever was keyed, so the "
                         "window count gave up inside a survivable fade with cheap control and "
                         "let a survivor outlive a dead peer by ~10x with S2's credit. Hold "
                         "key-downs pass through --lbt's busy gate when --lbt is on. Accepted "
                         "cost: a peer that dies mid-fade is keyed at for up to this long. "
                         "Default %(default)g s; 0 = off (the pre-gate window budget).")
    ap.add_argument("--detected-ack", action=argparse.BooleanOptionalAction, default=True,
                    help="PRD ack/IR 2026-09-29: answer a wholly-received data burst with a known "
                         "chip sequence instead of a coded KEEPALIVE (0.54 s instead of 1.99 s at "
                         "rung 3), and detect the peer's. Used only when BOTH stations advertise "
                         "it (a capability bit). DEFAULT ON since 2026-09-30 (owner gate; `sim` "
                         "44/0, RF-bench 6 of 8 pairings; a false ACK suppresses, never retires). "
                         "Kill rule: off again if real-HF sessions show false alarms above ~1%% "
                         "per armed window or a delivered-goodput loss. --no-detected-ack disables.")
    ap.add_argument("--listen-before-talk", "--lbt", dest="lbt", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="A8 (owner gate 2026-09-25): yield a session-OPENING transmission -- the "
                         "first CONNECT and its retries -- to an occupied channel. ARDOP's scope, "
                         "plus (owner gate 2026-09-27) the time-bounded hold's key-downs, when the "
                         "peer has been silent under an armed fade fallback. Never live in-session "
                         "data, because breaking a live ARQ exchange to yield is worse for both "
                         "stations than the collision it avoids. Fails "
                         "OPEN: a detector that errors, or reports anything but a clean busy, is "
                         "treated as clear, since a station that cannot transmit is a worse "
                         "failure than one that occasionally doubles. DEFAULT ON since the owner gate of 2026-10-13 "
                         "(CONNECT only, ARDOP's shape); --no-lbt disables.")
    ap.add_argument("--scheduled-end", action=argparse.BooleanOptionalAction, default=None,
                    help="end a coherent receive window at the burst's ANNOUNCED end, found by a "
                         "probe decode of its first frame, without relying on the energy tracker "
                         "(which a co-channel carrier blinds); implies --announced-end "
                         "(docs/reference/prd_late_reply_2026-10-02.md part c2). Receiver-only, no "
                         "wire change. DEFAULT ON since 2026-10-06 (audit A3: start + announced "
                         "length, the incumbents' rule); --no-scheduled-end turns it off.")
    ap.add_argument("--robust-dd-retry", action=argparse.BooleanOptionalAction, default=True,
                    help="robust rungs 4-9: when a frame fails its CRC after the timing retry, "
                         "re-decode it coherently with the channel fitted across the tone comb from "
                         "the failed decision, accepting a pass only on a valid CRC "
                         "(prd_fst4_robust_rung_2026-10-12.md 5a). Receiver-only; cannot lose a frame. "
                         "Measured: floors 0.8-2.7 dB deeper on rungs 4/7/8/9 (sim), +17%% frames "
                         "on the real-HF corpus. DEFAULT ON (owner gate 2026-10-13); --no-robust-dd-retry disables.")
    ap.add_argument("--whiten-fallback", action="store_true",
                    help="CRC-gated conditional whitening (prd_conditional_whitening_2026-10-03.md): "
                         "when a co-channel line was seen in the reply gap (this window or the "
                         "last), decode through the --whiten front end FIRST and retry with the "
                         "shipped front end if that yields no CRC-valid frame, keeping the attempt "
                         "with more CRC-valid frames. Receiver-only, coherent rungs, streaming receive. "
                         "DEFAULT OFF (owner gate 2026-10-04: opt-in until bench V3). No-op "
                         "with --whiten, which always whitens.")
    ap.add_argument("--whiten-fallback-trigger", choices=("any", "none"), default="none",
                    help="armed windows decode whitened first; this picks which of those earn the "
                         "shipped retry: 'none' (default -- no CRC-valid frame at all, so a partial "
                         "decode never pays a second decode on the reply path) or 'any' (a slot "
                         "without a CRC-valid frame).")
    ap.add_argument("--whiten", action="store_true",
                    help="prewhitening front end for co-channel-carrier (QRM) robustness: flatten "
                         "the interferer's spectral spike before ACQUISITION + decode "
                         "(modem/otalink.py, OTALinkConfig.whiten_qrm), so the Schmidl-Cox timing "
                         "detector stops locking on the carrier. Receiver-only and safe at one "
                         "end, same shape as --t2/--excise. DEFAULT OFF: real-carrier cliff "
                         "−3 dB → ≤−15 dB SIR in bench+sim, but it also flattens channel "
                         "selectivity the equalizer estimates (untested on a fading HF path).")
    ap.add_argument("--robust-establish", action=argparse.BooleanOptionalAction, default=True,
                    help="advertise robust_control and fall the CONNECT back onto the deep crawl "
                         "waveform (rung 6) when the coherent CONNECT keeps failing — "
                         "establishment-at-depth, the incumbents' open-on-the-robust-mode. "
                         "A negotiated capability, so it acts only when both ends advertise it. "
                         "DEFAULT ON since the owner gate of 2026-10-06 (the default session "
                         "must open on a DX path, measured at -9…-22 dB@4k, where rung 3's 0 dB "
                         "floor cannot); --no-robust-establish turns it off.")
    ap.add_argument("--allow-cross-fs", action=argparse.BooleanOptionalAction, default=True,
                    help="keep the ladder rungs whose sample rate differs from the anchor's (the "
                         "4 kHz robust rungs 4-9 against the coherent 48 kHz). DEFAULT ON since "
                         "the owner gate of 2026-10-06: real paths measured -9…-22 dB@4k sit below "
                         "rung 3's 0 dB floor, so without the robust rungs a default session "
                         "delivers nothing on them. Evidence: every robust rung decoded on real HF "
                         "(sounding harness), and a cross-rate two-station session completed on "
                         "the bench (f5_crossfs_on_radios_2026-09-25.md). --no-allow-cross-fs "
                         "keeps only anchor-rate rungs (the 48 kHz rungs 0-3 and 10).")
    ap.add_argument("--allow-voice-mode", action="store_true",
                    help="proceed even though the rig is not in a data mode (or the "
                         "requested --set-mode did not take). The preflight otherwise "
                         "REFUSES to transmit: an IC-7300 in voice USB modulates from "
                         "MIC, so a whole key-down is silence (2026-08-28). Use this "
                         "only when you know the audio routing is right — e.g. a rig "
                         "whose data mode Hamlib cannot name.")
    ap.add_argument("--doppler", type=float, default=None,
                    help="Doppler-spread SEED/FALLBACK (Hz). The receiver now MEASURES the fading "
                         "rate live (DopplerTracker over the coherent decode, converging in ~15 "
                         "frames) and uses that once ready; this value applies only until then. "
                         "Unknown + unmeasured keeps the good rungs locked (conservative). On a "
                         "groundwave path pass 0.1 so the good rungs open before the tracker warms up.")
    ap.add_argument("--max-burst", type=int, default=16,
                    help="frames per key-down cap. THE fit knob for the slot budget: the "
                         "turnaround slot is a fixed constant and decode time grows with "
                         "burst size, so if the slot check reports EXCEEDS, lower this "
                         "until it fits. Caps the Doppler-adaptive sizing too.")
    ap.add_argument("--calibrate-drive", action=argparse.BooleanOptionalAction, default=True,
                    help="at bring-up, key a CW ID and a short ramp of coherent test bursts, read the rig's "
                         "ALC over CAT and key the coherent rungs at the last drive with the ALC at rest "
                         "(rule R3: capped only where the ALC jumps abruptly, a limiter switching in; "
                         "prd_drive_calibration_2026-10-18.md); refuses to transmit if no drive qualifies. "
                         "--tx-peak overrides it. DEFAULT ON since 2026-10-22 (owner A1; bench "
                         "ftx1f_10w_ramp_2026-10-22.md); --no-calibrate-drive keys the natural drive.")
    ap.add_argument("--top-rung", action=argparse.BooleanOptionalAction, default=True,
                    help="fly rung 15 (64-QAM, 6750 bps from +23.7 dB@4k) in this station's transmit "
                         "direction: ON by default in a calibrated station (A13, owner 2026-12-11; "
                         "prd_calibrated_default_2026-12-11.md). Rung 15 keys its own linear drive (R1's pick) "
                         "and the rest of the family keeps R3's; CONNECT bit 6 is sent only where that costs at "
                         "most 1 dB of radiated power (the ramp measures it), or with --tx-peak. "
                         "--no-top-rung is the opt-out. A band with no calibration is limp mode: no rung 0 or 15.")
    ap.add_argument("--tx-peak", type=_tx_peak, default=None, metavar="PEAK",
                    help="normalise every key-down to this digital peak (0 < PEAK <= 1.0), the "
                         "transmit DRIVE control. Default off = the modem's natural amplitude, "
                         "which is what shipped before. Nothing else in the TX path scales the "
                         "waveform, so without this the station keys at peak 0.35-0.43 across the "
                         "ladder and cannot be gain-staged to a radio: measured 2026-09-13, that "
                         "is ~8 dB under the 0.90 the bench sweeps use, and it is why a "
                         "two-station exchange delivered 0 bytes (the reverse link's CONNECT_ACK "
                         "arrived at 2.27 dB where the same path measures 11.4 dB driven at 0.90). "
                         "Stage it like any transmitter: raise until the radio's ALC/OOB says stop, "
                         "then back off. A burst carries ~8.4 dB PAPR, so a tone-based setting "
                         "understates the backoff by ~5 dB.")
    ap.add_argument("--expected-end-decode", action=argparse.BooleanOptionalAction, default=True,
                    help="H-ceil (default on since the owner's GO of 2026-10-21; --no-expected-end-decode turns it off; built 2026-10-19): in an in-session DATA window, schedule the crawl "
                         "detector's decode at the commanded rung's frame end only, so a deep rung-14 burst "
                         "resolves at its end rather than at the window ceiling (crawl_expected_end_2026-10-18.md).")
    ap.add_argument("--reply-sized-search", action=argparse.BooleanOptionalAction, default=True,
                    help="H-dack20 (default on since the owner's GO of 2026-10-21; --no-reply-sized-search turns it off; built 2026-10-19): size the detected-ACK search from the measured "
                         "reply time (SRTT + 4 RTTVAR, at least 3 s, doubled per armed window that heard nothing, "
                         "capped at 12 s) instead of the fixed 3 s, so a deep reply 3.2 s in is heard "
                         "(crawl_expected_end_2026-10-18.md).")
    ap.add_argument("--anchor-slot-cap", type=int, default=2, metavar="N",
                    help="R-anchor (default 2 since its protosim leg held, owner C1 2026-10-21): in control and idle "
                         "windows decode the anchor pass over at most N slots (2 = one control burst) instead of every "
                         "rung-3 slot the window spans; 41-53%% less deep-session receive CPU with outcomes unchanged "
                         "(r_anchor_rerun_2026-10-21.md). 0 decodes every slot.")
    ap.add_argument("--peer-paths", default=None, metavar="PATH",
                    help="keep the peer memory (each peer's last measured path, for calling a strong peer coherent "
                         "first) in this JSON file across processes; without it the memory lives only in this process")
    ap.add_argument("--turnaround", type=_turnaround, default=None, metavar="SECONDS",
                    help=f"the turnaround this station allows its peer before it has measured the peer's "
                         f"(default {TURNAROUND_COLD_S} s, TURNAROUND_COLD_S). Frame v9 declares nothing: from the "
                         f"second reply it decodes, the receiver's measured reply start (its 90th percentile plus "
                         f"the guard) replaces it. Local, no negotiation.")
    ap.add_argument("--listen-guard", type=_listen_guard, default=None, metavar="SECONDS",
                    help="extra margin past the expected reply before this station seizes the turn "
                         "(default 1.0 s, the TurnConfig value). PURELY LOCAL -- it is not in the "
                         "CONNECT payload and has no negotiation; set it at BOTH ends, because it is the LISTENER's "
                         "patience that matters and the roles swap per direction. Raise it when "
                         "replies are arriving just after the peer gives up: measured 2026-09-13 on "
                         "the bench, 3 of 9 replies began 0.2-0.6 s INTO the peer's retransmission "
                         "and were unhearable however strong they were. It buys correctness with "
                         "cycle time and masks slow processing rather than fixing it -- the real "
                         "answer is the port.")
    ap.add_argument("--continuous-rx", action=argparse.BooleanOptionalAction, default=True,
                    help="continuous receive (2026-10-06): an idle window that follows an idle "
                         "window which decoded nothing opens one longest-robust-preamble in the "
                         "past (from the capture's history ring), so a robust frame straddling the "
                         "boundary is not lost -- ARDOP/VARA demodulate continuously. Receiver-only. "
                         "DEFAULT ON; --no-continuous-rx turns it off. The rx record's lookback_s "
                         "shows when it applied.")
    ap.add_argument("--final-decode-budget", action=argparse.BooleanOptionalAction, default=None,
                    help="streaming receive (B4, owner GO 2026-11-24, prd_final_decode_budget_2026-11-24.md; SP-3's "
                         "per-window turbo budget ported): a decode that resolves the window spends at most 0.8 of the "
                         "reply slot (turnaround + listen guard) at the station's measured t_symiter, at least one full "
                         "frame, so a burst whose slots fail no longer delays the reply past the peer's ceiling; a cut "
                         "frame fails as any failed frame does. Receiver-only, no wire change. Default OFF pending its "
                         "falsifiers; FRACTOR_FINAL_DECODE_BUDGET=1 also sets it")
    ap.add_argument("--crawl-detector", action=argparse.BooleanOptionalAction, default=True,
                    help="streaming receive, windows that may decode a CRAWL burst: run the "
                         "split-baud preamble correlator incrementally on the capture as a burst "
                         "detector (O2, owner gate 12, 2026-09-28; modem/crawl_burst_detector.py). "
                         "A detection gives the burst's start, the candidate rung's own frame "
                         "length its end, and the window resolves at that end instead of at its "
                         "ceiling (an idle robust responder's 150+ s). DEFAULT ON since "
                         "2026-10-06, on every window since 2026-10-10 (--crawl-detector-scope): with continuous "
                         "receive it decodes every straddling 84 s CONNECT 0.28 s after it ends, and "
                         "at a true -15 dB@4k no full-ladder session establishes without it (0/8) "
                         "(continuous_receive_true_level_2026-10-09.md). Receiver-only, safe at one end; never "
                         "shortens a window. Coherent-only windows build no detector and are "
                         "byte-identical. --no-crawl-detector is the on-air A/B and the kill switch "
                         "if real band noise fires it more often than the calibrated "
                         "one-per-hundred-minutes (results/crawl_detector_calibration.json).")
    ap.add_argument("--crawl-detector-scope", choices=("idle", "all"), default="all",
                    help="which windows run the crawl burst detector: 'all' (DEFAULT since the "
                         "2026-10-10 owner gate, G12-r) or 'idle' -- only the idle listen for a deep "
                         "CONNECT. At the true signal level (robust frames had run 16.6 dB hot in the "
                         "2026-10-06 sim) 'all' finishes full-ladder sessions 22-25%% sooner with "
                         "14-17%% less total receive CPU and half the reply latency from -12 dB@4k "
                         "down, neutral at -9 (gate12_revisit_2026-10-10.md).")
    ap.add_argument("--max-keydowns", type=int, default=None,
                    help="an explicit cap on this session's key-downs; none by default. A session is bounded by its "
                         "own clocks (the time-bounded hold, no progress for 900 s), as the TNC's and protosim's are: "
                         "the old default of 40 ended deep sessions still delivering (BACKLOG 4h, "
                         "docs/bench_results/crash_hunt_2026-11-27.md)")
    ap.add_argument("--log", default=None,
                    help="append a JSONL record of this session (one line per key-down plus a "
                         "summary). A power/distance sweep whose results live in scrollback "
                         "cannot be tabulated -- see scripts/analyze_field_campaign.py. "
                         "Forensics are ON BY DEFAULT for a real outing (WS6.3): with no --log, "
                         "a timestamped results/field_<call>_<time>_s<id>.jsonl is written and a "
                         "raw RX-audio window is dumped on a reply-decode miss. --no-log opts out.")
    ap.add_argument("--drive-table", default=None,
                    help="the drive calibrated once per band and stored here (JSON), as VARA's Tune and WSJT-X's "
                         "Pwr are set once: every session keys at the stored drive, a band with none at "
                         f"{0.066} peak, and nothing ramps at runtime (owner 2026-12-06); the API's calibrate "
                         "command fills it. Without it the ramp runs at start and on a band change, as before")
    ap.add_argument("--api-port", type=int, default=None,
                    help="serve the station's local API on 127.0.0.1:PORT for the operator UI: every session-log "
                         "record as it is written, and the station's own capture as audio events, so the band "
                         "display follows a contact without opening the sound card twice (PRD "
                         "ui_design_system_2026-12-06 §2.10a). Off by default; the UI passes it")
    ap.add_argument("--no-log", action="store_true",
                    help="disable the default-on forensic log (WS6.3); use for a quiet run")
    ap.add_argument("--tag", default="", help="campaign label, e.g. s2-300m-4w")
    ap.add_argument("--watts", type=float, default=None, help="TX power for the log")
    ap.add_argument("--distance-m", type=float, default=None, help="path length for the log")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--dry-run-snr", type=float, default=8.0,
                    help="SNR@4k for the mock loopback; lower it to exercise the failure paths")
    if config_values:
        try:
            station_config.apply_protocol(config_values, ap)
        except station_config.ConfigError as e:
            return _refuse_config(e)
        print(f"config: {config_path} ({len(config_values)} settings)", flush=True)
    args = ap.parse_args(argv)
    if args.api_port is not None:
        _start_station_api(args.api_port, getattr(args, "log", None))
    if args.serve and args.role != "responder":
        ap_err = "--serve is the responder duty cycle; the initiator drives sessions explicitly"
        print(ap_err, file=sys.stderr)
        return EXIT_PREFLIGHT
    # --set-mode is silently INERT off the default rigctld path:
    # VoxRig.set_mode and SerialPttRig.set_mode are both `pass`, so the operator would
    # believe the radio had been put in a data mode when nothing was sent (todo 0.8).
    # Reject the combination rather than accepting an instruction we cannot carry out.
    if args.set_mode and (args.vox or args.ptt_rts or args.ptt_dtr):
        print("--set-mode only works on the default HamlibRig path (rigctld); the "
              "vox and raw-serial paths cannot set a mode — set it on the "
              "front panel", file=sys.stderr)
        return EXIT_PREFLIGHT
    taps_note = taps_pilot_warning(getattr(args, "taps", None))
    if taps_note:
        print(taps_note, file=sys.stderr, flush=True)
    # Release checklist 7a, option A (owner 2026-10-24): undeclared keys only where every plan allows.
    if not (args.jurisdiction or "").strip():
        print("jurisdiction not declared: keying only where the JA, US, CA, AU and DE plans all allow "
              "data (each at its full licence class). Set --jurisdiction or FRACTOR_JURISDICTION "
              "(.env) for your own country's plan.", file=sys.stderr, flush=True)
    # A fixed session id collides with every other pair on a shared frequency and with our
    # own restarts (review 6.5). Default to a random 1..255 chosen ONCE at launch and logged
    # so both ends can be told which id to use; tests/sims pass an explicit id for
    # determinism, so this only fires when the operator left it unset.
    if args.session_id is None:
        import random
        args.session_id = random.randint(1, 255)
        print(f"session-id not set -- using random {args.session_id} "
              f"(tell the other end to pass --session-id {args.session_id})", flush=True)
    # Default message carries the callsign too. It is no longer what identifies the station:
    # the CW ID does, whatever `--message` says (A8, owner gate 2026-09-27).
    # H-file (`docs/reference/prd_file_send_2026-11-06.md`): a file payload and the inbox are both checked here,
    # before any radio opens, so a bad file or an unwritable inbox refuses the start rather than failing later.
    from radio.inbox import InboxError, prepare_inbox, read_message_file
    args.payload = None
    try:
        if args.message_file is not None:
            if args.message is not None:
                raise InboxError("--message and --message-file are exclusive: send one or the other")
            if args.role != "initiator":
                raise InboxError("--message-file is what an initiator sends; a responder's session sends nothing")
            args.payload = read_message_file(args.message_file)
            print(f"  payload: {args.message_file} ({len(args.payload)} bytes; the name stays here)", flush=True)
        if args.inbox:
            if args.role == "initiator" and not args.dry_run:
                # $FRACTOR_INBOX is shared by both roles in one .env, so this is a note, not a refusal.
                print("  note: --inbox is unused on an initiator (it receives no message)", flush=True)
                args.inbox = None
            else:
                args.inbox = str(prepare_inbox(args.inbox))
    except InboxError as e:
        print(f"*** REFUSED: {e}. Nothing was opened and nothing was keyed. ***", file=sys.stderr, flush=True)
        return EXIT_PREFLIGHT
    if args.message is None:
        args.message = f"CQ CQ DE {args.callsign} FRACTOR V0.03"
    # A8: REFUSE, not warn (owner gate 2026-09-27). The station keys a CW identifier built from
    # this callsign; with none, or the N0CALL placeholder, there is nothing to identify with
    # and it does not transmit. Before any radio is opened. A dry run keys a mock loopback,
    # so it only notes it.
    try:
        normalise_callsign(args.callsign)
    except NoCallsignError as e:
        if not args.dry_run:
            print(f"*** REFUSED: {e}. The station identifies in CW (DE <CALL>) every "
                  f"{STATION_ID_INTERVAL_S:.0f} s and at session end and will not transmit "
                  f"without a real callsign. Set --callsign or FRACTOR_CALLSIGN (.env). "
                  f"Nothing was opened and nothing was keyed. ***", file=sys.stderr, flush=True)
            return EXIT_PREFLIGHT
        print(f"  note: {e}; the dry run keys only a mock loopback", file=sys.stderr, flush=True)
    if args.dry_run:
        return dry_run(args)
    return serve(args) if args.serve else live(args)


if __name__ == "__main__":
    sys.exit(main())
