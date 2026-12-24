"""A two-station exchange over REAL radios with the wall clock removed.

Ten timed exchanges on 2026-09-13 delivered 0 bytes, and every cause found was a scheduling one:
half-duplex collisions, turnaround overruns, and decode cost that scales with the listen window
(corr(span, slots) = +0.716). None of that tests the thing we actually need confidence in before a
Phase 3 port -- the WAVEFORM, the FEC, the framing, the ARQ state machine and the ACK accounting --
and a port would replace the timing layer anyway. So this harness keeps the radios and throws the
clock away: each turn begins when the previous turn has finished decoding, exactly as
`arq.two_station_sim.run_turn_session` does in simulation.

WHAT THIS VALIDATES: the real TX chain, the real RX chain, the real waveform through two real
radios, and the whole protocol above it -- and crucially whether the session layer DELIVERS. In the
timed runs the responder decoded 35 DATA frames and the sender still reported 0 bytes; if a
session-layer fault (sequence window, re-chunk guard, session id, frame CRC) is hiding behind the
timing noise, this exposes it with nothing to blame it on.

WHAT THIS DOES NOT VALIDATE, and must never be read as validating: the turn protocol's REAL-TIME
behaviour. Listen windows, recovery ceilings and the role-asymmetric anti-collision design are all
bypassed here. A pass means "the waveform and the protocol logic are sound", never "the timing works".

Why not reuse `run_turn_session` directly: its channel is called once PER FRAME
(`channel.deliver(f, ...)` inside a loop), so a real-radio adapter behind that interface would key
once per frame and destroy the property Stage 1 proved -- one acquisition per key-down carrying
several frames. This drives the PHY BURST-WISE instead, with the same calls station_v0_03 makes:
`link.transmit(frames)` -> one keyed capture -> `link.receive(...)` -> `sess.on_burst(...)`.

`build()` from the station is reused rather than reconstructed, so the ladder, TurnConfig and
session wiring are byte-identical to the deployable's. It is pure (hardware fields are read through
getattr defaults), which is why a hand-built Namespace works -- the same pattern
radio/tests/test_station_serve.py already uses.

Env: INIT / RESP (rig names, default tx500 / ic7300), MSG_FILE, SESSION_ID (default 91),
MAX_TURNS (default 80), MAX_BURST (default 6), T2=1, PINNED=1, RUNG (pin the anchor when PINNED),
TX_PEAK_<RIG>, AIRSPY=1, OUTDIR, DRY=1 (default) to print the plan without keying.
Fail-closed PTT; every captured burst saved.
"""
from __future__ import annotations
import argparse, os, sys, json, time
import numpy as np

from pathlib import Path  # noqa: E402
REPO = str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists()))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, keyed_capture, FS                      # noqa: E402
sys.path.insert(0, os.path.join(REPO, "scripts", "stations"))
import station_v0_03 as STN                                        # noqa: E402

INIT = os.environ.get("INIT", "tx500")
RESP = os.environ.get("RESP", "ic7300")
SESSION_ID = int(os.environ.get("SESSION_ID", "91"))
MAX_TURNS = int(os.environ.get("MAX_TURNS", "80"))
MAX_BURST = int(os.environ.get("MAX_BURST", "6"))
T2 = os.environ.get("T2") == "1"
PINNED = os.environ.get("PINNED") == "1"
DRY = os.environ.get("DRY", "1") == "1"
# Durable by default (see the note in two_station_exchange.py): captures cannot be regenerated.
OUT = os.environ.get("OUTDIR", os.path.expanduser("~/fractor-bench-data/lockstep"))
CALLS = {"tx500": "JA1CALL", "ic7300": "JH3QRS", "ftx1f": "JA2CALL"}


def ns(role: str, msg: str) -> argparse.Namespace:
    """The Namespace build() needs. Hardware fields are omitted deliberately: build() reads them
    through getattr defaults and constructs only the link and the session, so it never touches a
    radio -- the same reason radio/tests/* can hand-build one."""
    return argparse.Namespace(
        role=role, message=msg, callsign=CALLS.get(INIT if role == "initiator" else RESP, "N0CALL"),
        session_id=SESSION_ID, max_burst=MAX_BURST, pinned=PINNED, no_chase=False,
        acq_gate=None, acq_gate_audit=0, t2=T2, turnaround=None, listen_guard=None,
        doppler=None, whiten=False, allow_cross_fs=False, robust_establish=False,
    )


def peak_for(name: str):
    v = os.environ.get(f"TX_PEAK_{name.upper()}")
    return float(v) if v else None


def key(tx: Rig, rx: Rig, audio: np.ndarray, fs_tx: float, tag: str):
    """One key-down: scale to the rig's staged drive, transmit, capture. No timing budget."""
    a = np.asarray(audio, float)
    pk = peak_for(tx.name)
    if pk and np.abs(a).max() > 0:
        a = a * (pk / float(np.abs(a).max()))
    rx_audio, _ = keyed_capture(tx, rx, a.astype(np.float32))
    np.save(os.path.join(OUT, f"{tag}.npy"), rx_audio)
    return rx_audio


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    mf = os.environ.get("MSG_FILE")
    msg = open(mf).read() if mf else f"CQ CQ DE {CALLS.get(INIT,'N0CALL')} FRACTOR V0.03"
    link_a, sess_a = STN.build(ns("initiator", msg))
    link_b, sess_b = STN.build(ns("responder", msg))
    want = msg.encode()
    print(f"lockstep {INIT} -> {RESP}: {len(want)} bytes, session {SESSION_ID}, "
          f"max_burst {MAX_BURST}, t2={T2}, pinned={PINNED}")
    print(f"  ladder {link_a.rungs}, anchor {link_a.anchor}, k={link_a.k}")
    print("  NO TIMING: each turn starts when the previous decode finishes.\n")
    if DRY:
        print("  DRY=1 -- not transmitting. Set DRY=0 to run.")
        sys.exit(0)

    ra, rb = Rig(INIT), Rig(RESP)
    for r in (ra, rb):
        r.assert_power_safe()
        if r.keyed():
            sys.exit(f"DANGER: {r.name} already keyed -- refusing to start")

    tx_rig, rx_rig, tx_link, rx_link, tx_s, rx_s = ra, rb, link_a, link_b, sess_a, sess_b
    action = sess_a.start()
    log, turns, keydowns = [], 0, 0
    t0 = time.monotonic()
    try:
        while turns < MAX_TURNS and not (sess_a.done and sess_b.done):
            turns += 1
            heard, meas, used = [], 0.0, None
            if action.frames:
                keydowns += 1
                audio, rung = tx_link.transmit(action.frames, built_k=action.built_k)
                fs_tx = tx_link.link(rung).fs
                tag = f"t{turns:03d}_{tx_rig.name}_r{rung}_n{len(action.frames)}"
                rx_audio = key(tx_rig, rx_rig, audio, fs_tx, tag)
                cap_fs = rx_link.capture_fs
                block_s = max(rx_link.link(rx_link.rx_rung).frame_airtime_s, 1e-6)
                n_slots = max(1, int(rx_audio.size / cap_fs / block_s) + 1)
                heard, meas, used = rx_link.receive(rx_audio, n_slots, idle=rx_s.is_idle,
                                                    expect_control=rx_s.expects_control, fs=cap_fs)
                got = [h for h in heard if h is not None]
                print(f"  turn {turns:>3} {tx_rig.name:>6} TX rung {rung} x{len(action.frames)} "
                      f"[{','.join(f.type.name for f in action.frames)}] -> "
                      f"{rx_rig.name} heard {len(got)} {[f.type.name for f in got]} "
                      f"SNR {meas:+.1f}", flush=True)
                log.append({"turn": turns, "tx": tx_rig.name, "rung": rung,
                            "sent": [f.type.name for f in action.frames],
                            "heard": [f.type.name for f in got], "snr": round(float(meas), 1)})
            else:
                print(f"  turn {turns:>3} {tx_rig.name:>6} nothing to send (empty listen)", flush=True)
            action = rx_s.on_burst(heard, meas, used if isinstance(used, float) else None)
            tx_rig, rx_rig = rx_rig, tx_rig
            tx_link, rx_link = rx_link, tx_link
            tx_s, rx_s = rx_s, tx_s
    finally:
        for r in (ra, rb):
            if not r.unkey_verified():
                print(f"DANGER: {r.name} still keyed", file=sys.stderr)
        json.dump(log, open(os.path.join(OUT, "lockstep_log.json"), "w"), indent=1)

    got = sess_b.received_data()
    ok = got == want
    print(f"\n=== lockstep result, {time.monotonic()-t0:.0f}s wall, {turns} turns, {keydowns} key-downs")
    print(f"  delivered {len(got)}/{len(want)} bytes, bit-exact={ok}")
    print(f"  initiator done={sess_a.done} responder done={sess_b.done} "
          f"retransmits={sess_a.retransmits}")
    if not ok and got:
        print(f"  first divergence at byte {next((i for i,(x,y) in enumerate(zip(got,want)) if x!=y), len(got))}")
    print("  NOTE: this validates waveform/FEC/ARQ only. Timing is deliberately removed, so it")
    print("  says NOTHING about listen windows, recovery ceilings or collision avoidance.")
    print(f"  PTT down: " + " ".join(f"{r.name}={'KEYED!' if r.keyed() else 'ok'}" for r in (ra, rb)))
