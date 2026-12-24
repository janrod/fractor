"""FFT receive convolution changes no decision (validation harness, `passband-sim`, 2026-09-29).

`modem.passband.rx_convolve` computes the receive matched filter by overlap-add FFT instead of
directly -- the same sum to floating-point rounding, not bit-identical. This decodes one corpus
twice (`--direct` sets `modem.passband.FAST_RX_CONVOLVE = False`, the direct form, in-process; it was an
environment switch until 2026-11-25), and compares every decision the receiver makes: the decoded bits of every slot,
the frame start, the CFO estimate and the SNR report. Usage: run with `--dump out.json` under each
setting, then `--compare a.json b.json`.
"""
from __future__ import annotations

import os
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(v, "1")
import argparse, json, sys, time
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arq.frame import Frame, FrameType  # noqa: E402
from arq.link import AdaptiveLink  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402

FS = 48000.0


def corpus():
    if os.environ.get("CORPUS") == "shipped":
        # 2026-10-20 (the Woodbury equalizer pass): the shipped coherent ladder, T/2 (the station
        # default), flat and a 1.1 ms second path at 0.5 -- the equalizer has work to do only on the latter.
        for rung in (3, 10, 13, 11, 2, 1, 12, 0, 15):   # v5 (the v4 8, 22, 25, 23, 6, 3, 24, 0, 27)
            for snr in (20.0, 10.0, 4.0, 0.0, -3.0):
                for path2 in (False, True):
                    for seed in range(2):
                        yield rung, snr, True, seed, path2
        return
    if os.environ.get("CORPUS") == "wide":
        # 2026-11-06 (the WS-R algorithms-first pass): a second corpus the changes were not tuned on --
        # other seeds and an SNR grid between the shipped one's points, every coherent rung.
        for rung in (3, 10, 13, 11, 2, 1, 12, 0, 15):
            for snr in (15.0, 7.0, 2.0, -1.0):
                for path2 in (False, True):
                    for seed in (2, 3):
                        yield rung, snr, True, seed, path2
        return
    # The 2026-09-29 corpus. v4 rungs 8 and 0 are v5 3 and 0; v4 rungs 4 and 5 were retired in v5.
    for rung in (3, 0):
        for snr in (20.0, 6.0, 0.0, -3.0):
            for t2 in (True, False):
                for seed in range(3):
                    yield rung, snr, t2, seed


def run_one(rung, snr, t2, seed, path2=False, n=4, pad_s=2.0):
    tx = AdaptiveLink()
    link = tx.link(rung)
    frames = [Frame(type=FrameType.DATA, rate_idx=rung, session_id=7, seq=i, burst_len=n,
                    end_of_turn=(i == n - 1),
                    payload=bytes(np.random.default_rng([seed, i, _v4(rung)]).integers(0, 256, 60,
                                                                                  dtype=np.uint8)))
              for i in range(n)]
    audio = link.transmit_burst([f.to_bits(link.k) for f in frames])
    rng = np.random.default_rng([seed, _v4(rung), int(snr * 10) + 1000])
    pad = np.zeros(int(pad_s * FS))
    if path2:
        d = int(round(0.0011 * FS))
        audio = audio.copy()
        audio[d:] += 0.5 * audio[:-d].copy()
    x = np.concatenate([pad, audio, pad])
    y, _ = add_snr4k_noise(x, tx_power(audio), snr, FS, rng=rng)
    rx = AdaptiveLink(frac_spaced=t2, n_taps=12 if t2 else None)
    slot_s = y.size / FS
    t0 = time.process_time()
    # Decode at the window's own rung. `receive` would plan its passes from rate reports this
    # standalone link never made (the anchor only), so rungs 0/v4-4/v4-5 decoded nothing at +20 dB in the
    # first version of this harness and the comparison covered rung 3 alone.
    n_slots = rx.link(rung).slots_in_span(slot_s)
    heard, meas, used, info = rx._decode_at(rung, y, n_slots)
    dt = time.process_time() - t0
    rx.last_decode_slots, rx.last_decode_passes = (n_slots,), 1
    bits = [None if h is None else h.to_bits(link.k).tolist() for h in heard]
    return {"key": [rung, snr, t2, seed, path2], "bits": bits, "used": used,
            "meas": None if meas is None or not np.isfinite(meas) else round(float(meas), 6),
            "slots": list(rx.last_decode_slots), "passes": rx.last_decode_passes, "t": dt}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump")
    ap.add_argument("--compare", nargs=2)
    ap.add_argument("--direct", action="store_true", help="decode with the direct convolution (the reference)")
    a = ap.parse_args()
    if a.direct:
        import modem.passband as _pb
        _pb.FAST_RX_CONVOLVE = False
    if a.dump:
        out = [run_one(*k) for k in corpus()]
        json.dump(out, open(a.dump, "w"))
        print(f"{len(out)} windows, decode process-time total {sum(o['t'] for o in out):.1f} s")
        return
    A = json.load(open(a.compare[0])); B = json.load(open(a.compare[1]))
    diff = 0
    for x, y in zip(A, B):
        same = (x["bits"] == y["bits"] and x["used"] == y["used"] and x["slots"] == y["slots"]
                and x["passes"] == y["passes"]
                and (x["meas"] == y["meas"] or (x["meas"] is not None and y["meas"] is not None
                                                 and abs(x["meas"] - y["meas"]) < 1e-3)))
        if not same:
            diff += 1
            print("DIFF", x["key"], "decoded", sum(b is not None for b in x["bits"]),
                  sum(b is not None for b in y["bits"]), "meas", x["meas"], y["meas"])
    ta = sum(o["t"] for o in A); tb = sum(o["t"] for o in B)
    ok_a = sum(sum(b is not None for b in o["bits"]) for o in A)
    print(f"{len(A)} windows; decisions differ in {diff}; frames decoded {ok_a}; "
          f"process-time {ta:.1f} s -> {tb:.1f} s ({tb/ta:.2f}x)")


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    main()
