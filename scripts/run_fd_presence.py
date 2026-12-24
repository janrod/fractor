"""Falsifier 7 of the frame-driven receiver: coherent presence (instrument, `passband-sim`).

`docs/reference/prd_frame_driven_receiver_2026-11-22.md` §5, written before the build:

    Coherent presence (`passband-sim`, the R-anchor leg-2 instrument `scripts/run_r_anchor_step0.py`): rung 3, T/2,
    `good` and `moderate`, -2...+12 dB@4k, 256 blocks a cell. Wrong if the engine (expected-span decodes and detections
    together) misses more than 1% of the frames the ungated receiver decodes in any cell at or above the floor (the bar
    the CFAR gate failed), fires more than once an hour on 40 h of AWGN, or fires on the s244/s248/s250 idle recordings
    anywhere but their CONNECT.

The R-anchor leg-2 audio (`run_surface_through_chain.chain_audio`: one rung-3 burst of random bits, Watterson-faded,
+CFO, at a random offset in a window, AWGN at the 4 kHz SNR) is the input. Each block is preceded by NOISE_LEAD_S of
the same AWGN, so the detector's noise reference is primed as a continuous stream primes it. Leg ``presence``: the
ungated T/2 decode (`_decode_ok`, the reference) and the engine on the same array; the engine catches the frame when
its Schmidl-Cox trigger and PN confirmation (`StreamingReceiver._frame_driven_poll`, the deployable's idle window)
confirm a start within START_TOL_S of the frame's true start. An idle window has no expected span, so detection is
the engine's whole reach here; the random-bit burst carries no session frame, so the span decodes a detection
schedules would only fail their CRC: the link's decode is replaced by one that hears nothing, which leaves every
detection decision unchanged and saves their CPU. Leg ``noise``: the engine on AWGN alone, HOURS of audio in 60 s windows;
every confirmed start is a false alarm.

Usage: ``OMP_NUM_THREADS=1 ... python scripts/run_fd_presence.py presence|noise [--jobs N]``. Writes
``results/fd_presence_<leg>.json``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

CHANNELS = ("good", "moderate")
SNRS = (-2.0, 0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0)
BLOCKS = 256
NOISE_LEAD_S = 3.0
START_TOL_S = 0.1
NOISE_WINDOW_S = 60.0
TAIL_S = 120.0
FS = 48000.0


def _receiver():
    """The deployable's responder receiver, idle (the station's own build: T/2, the shipped ladder)."""
    import scripts.stations.station_v0_03 as station
    import arq.streaming_rx as srx
    a = argparse.Namespace(role="responder", message="", pinned=False, no_chase=False, t2=True, acq_gate=None,
                           acq_gate_audit=0, robust_establish=True, allow_cross_fs=True, session_id=42,
                           callsign="JA1CALL", max_burst=1, doppler=None)
    link, sess = station.build(a)
    sess.start()
    rx = srx.StreamingReceiver(link, sess)
    starts: list[tuple[float, float]] = []
    orig = rx._pn_confirm

    def spy(buf, t0_s):
        rho, st = orig(buf, t0_s)
        if st is not None and rho >= srx.PN_CONFIRM_RHO:
            starts.append((float(st), float(rho)))
        return rho, st

    rx._pn_confirm = spy
    # The grey-zone known-symbol check (`_known_score`, scheduled at the anchor frame's end) confirms on its own path,
    # not through `_pn_confirm`: count it too, or the instrument is blind to it (the first run on 780cd4c was).
    orig_k = rx._known_score

    def kspy(buf, start_s):
        score, st = orig_k(buf, start_s)
        if st is not None and score >= srx.KNOWN_CONFIRM:
            starts.append((float(st), float(score)))
        return score, st

    rx._known_score = kspy
    # The random-bit burst carries no session frame: a span decode can only fail its CRC. Hear nothing, at no cost;
    # the detection decisions are untouched (they never read a decode's result).
    link.receive = lambda span, n_slots, **kw: ([None] * max(1, int(n_slots)), float("nan"), None)
    return link, sess, rx, starts


def _engine(audio, link, sess, rx, starts):
    """Run one idle window of the deployable's loop over ``audio``; the confirmed starts (s from the window's open)."""
    import numpy as np
    from arq.turn import TurnAction
    from radio.streaming import MockStreamingCapture, ScriptedEmission
    starts.clear()
    # The capture runs TAIL_S past the audio (silence): a detection holds the window past its ceiling until the
    # detected frame's span is decoded, and a capture that ends at the ceiling stops the clock under that hold.
    cap = MockStreamingCapture(fs=FS, emissions=[ScriptedEmission(0.0, np.asarray(audio, float))],
                               duration_s=audio.size / FS + TAIL_S, noise_std=0.0)
    cap.start()
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    rx.receive_window(cap, TurnAction(frames=[], listen_s=audio.size / FS - 0.2))
    return list(starts)


def presence_job(job):
    channel, snr, b0, nb = job
    import numpy as np
    import run_surface_through_chain as rst
    from arq.phy import RungLink
    from channel_sim.awgn import add_snr4k_noise
    ref = RungLink(3, frac_spaced=True)
    link, sess, rx, starts = _receiver()
    out = {"channel": channel, "snr": snr, "n": 0, "ok_ungated": 0, "caught": 0, "missed_decodable": 0,
           "caught_undecodable": 0, "off_frame_fires": 0}
    for b in range(b0, b0 + nb):
        bits, noisy, off = rst.chain_audio(ref, channel, snr, b)
        good = rst._decode_ok(ref, noisy, bits)
        p_tx = rst.tx_power(ref.transmit_burst([bits]))
        lead, _ = add_snr4k_noise(np.zeros(int(NOISE_LEAD_S * FS)), p_tx, float(snr), FS,
                                  rng=np.random.default_rng(10_000_019 + b))
        audio = np.concatenate([lead, np.asarray(noisy, float)])
        true_start = (lead.size + off) / FS + float(ref.LEAD_SILENCE_S)
        got = _engine(audio, link, sess, rx, starts)
        hit = any(abs(s - true_start) <= START_TOL_S for s, _r in got)
        out["n"] += 1
        out["ok_ungated"] += good
        out["caught"] += hit
        out["missed_decodable"] += good and not hit
        out["caught_undecodable"] += hit and not good
        out["off_frame_fires"] += sum(1 for s, _r in got if abs(s - true_start) > START_TOL_S)
    return out


def noise_job(job):
    seed, n_windows = job
    import numpy as np
    from arq.phy import RungLink
    from channel_sim.awgn import add_snr4k_noise
    import run_surface_through_chain as rst
    ref = RungLink(3, frac_spaced=True)
    p_tx = rst.tx_power(ref.transmit_burst([np.zeros(ref.k, dtype=int)]))
    link, sess, rx, starts = _receiver()
    fires = []
    for w in range(n_windows):
        noise, _ = add_snr4k_noise(np.zeros(int(NOISE_WINDOW_S * FS)), p_tx, 0.0, FS,
                                   rng=np.random.default_rng(seed * 100_003 + w))
        for s, r in _engine(noise, link, sess, rx, starts):
            fires.append({"seed": seed, "window": w, "start_s": round(s, 3), "rho": round(r, 3)})
    return {"seed": seed, "windows": n_windows, "audio_h": n_windows * NOISE_WINDOW_S / 3600.0, "fires": fires}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("leg", choices=("presence", "noise"))
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--blocks", type=int, default=BLOCKS)
    ap.add_argument("--hours", type=float, default=40.0)
    a = ap.parse_args(argv)
    from multiprocessing import get_context
    if a.leg == "presence":
        chunk = 32
        jobs = [(c, s, b, min(chunk, a.blocks - b)) for c in CHANNELS for s in SNRS for b in range(0, a.blocks, chunk)]
        fn = presence_job
    else:
        per = 30                                    # 30 one-minute windows a job
        n = int(round(a.hours * 3600.0 / NOISE_WINDOW_S))
        jobs = [(k, min(per, n - k * per)) for k in range((n + per - 1) // per)]
        fn = noise_job
    with get_context("spawn").Pool(a.jobs, maxtasksperchild=4) as pool:
        res = pool.map(fn, jobs, chunksize=1)
    if a.leg == "presence":
        cells: dict = {}
        for r in res:
            c = cells.setdefault((r["channel"], r["snr"]), {k: 0 for k in r if k not in ("channel", "snr")})
            for k in c:
                c[k] += r[k]
        rows = [{"channel": ch, "snr": s, **v, "miss_rate": (v["missed_decodable"] / v["ok_ungated"]
                                                             if v["ok_ungated"] else None)}
                for (ch, s), v in sorted(cells.items())]
        for r in rows:
            print(f"{r['channel']:9s} {r['snr']:+5.1f} dB@4k  ungated {r['ok_ungated']:3d}/{r['n']}  caught {r['caught']:3d}"
                  f"  missed-decodable {r['missed_decodable']:3d} ({(r['miss_rate'] or 0) * 100:.1f}%)"
                  f"  off-frame fires {r['off_frame_fires']}")
        out = {"leg": "presence", "rows": rows}
    else:
        hours = sum(r["audio_h"] for r in res)
        fires = [f for r in res for f in r["fires"]]
        print(f"noise: {len(fires)} confirmed starts on {hours:.1f} h of AWGN ({len(fires) / hours:.2f}/h; bar 1/h)")
        out = {"leg": "noise", "hours": hours, "fires": fires}
    path = _REPO / "results" / f"fd_presence_{a.leg}.json"
    path.write_text(json.dumps(out, indent=1))
    print("wrote", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
