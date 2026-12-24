#!/usr/bin/env python3
"""Can the split-baud receiver locate more than ONE frame per acquisition?

**The question and why it is the top bench item.** ``arq/phy.py``'s
``RungLink.max_burst_frames`` returns ``1 if self.is_robust else 64``, and states the
reason: *"The coherent receiver re-tracks timing per frame from a single preamble, so a
burst is genuinely one key-down. The floor mode has no such path -- its acquisition
locates exactly one frame."* Every robust rung (16/17/18/19) inherits that, so on the only
rungs any real path has ever carried, **every data frame buys a full turnaround** -- the
acknowledgement costs 100% of a data frame, and the frames are 14.6-45.8 s.

If the split-baud receiver *can* locate N frames behind one acquisition, rung 7's ACK
overhead drops 100% -> 1/N with **no new waveform, no control plane and no wire change**,
which is a larger win than a perfect cheap-ACK delivers and removes the reason to build one.

**Why it is plausible rather than wishful.** The receive path already computes the payload
origin arithmetically -- ``data_start = timing + preamble_samples`` -- and demodulates
non-coherently (tone energy), so residual CFO costs nothing until it approaches the tone
spacing. Frame *i* is simply ``data_start + i * payload_samples``. The family holds a
**45.8 s single frame** at rung 6 today, so it already tracks over that span.

**What a sim answer can and cannot settle.** It can settle whether the receiver's structure
or the fading channel prevents it. It **cannot** see sample-clock mismatch: in simulation
both ends share a clock, so a clean result here over-reports what a real pair of crystals
will do. The ``--ppm`` arm is the partial answer -- the received audio is resampled by a
deliberate clock offset before acquisition -- and the real test remains an on-air burst.

    python3 scripts/run_splitbaud_burst_probe.py --seeds 64 --jobs 3

**The one comparison this probe does NOT support, and why.** Rows at different ``N`` are
**not paired**. Frame 0 sees a different fade realisation at N=1 and N=4 despite identical
transmit bits and the same profile seed -- measured directly: rms difference 1.46 against a
signal rms of 2.70. ``WattersonChannel(normalize_power=True)`` normalises over the whole
record, so a shorter record is normalised against a noisier estimate of mean power; that is
the likely mechanism and it is a property of the harness, not of bursting. **Any reading of
"bigger bursts decode better" from this output is an artefact.** The question here is whether
frame *i* decodes as well as frame 0 in the SAME transmission, which is paired by
construction and is what the per-index cells report.

Instrument, not a design change: it builds bursts and decodes them, and proposes no rung.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse                                    # noqa: E402
import json                                        # noqa: E402
import multiprocessing as mp                       # noqa: E402
import sys                                         # noqa: E402
from pathlib import Path                           # noqa: E402

import numpy as np                                 # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from channel_sim.profiles import make_profile                              # noqa: E402
from modem.split_baud import (SplitBaudLink, _analytic, _derotate_analytic,  # noqa: E402
                              rung_config)

PROFILE = "ccir_moderate"      # the channel rung 7's floor is declared on
FS = 4000.0


def build(rung: int, message_len: int) -> SplitBaudLink:
    return SplitBaudLink(rung_config(rung, message_len=message_len, fs=FS))


def _messages(link: SplitBaudLink, seed: int, n: int) -> list[np.ndarray]:
    """Frame 0 uses the control's own bits, so N=1 and N>1 are paired on frame 0."""
    return [np.random.default_rng(7000 + seed + 1_000_000 * i)
            .integers(0, 2, link.message_bits) for i in range(n)]


def transmit_burst(link: SplitBaudLink, msgs: list[np.ndarray]) -> np.ndarray:
    """``[lead | preamble | payload_0 | payload_1 | ... | tail]`` -- ONE preamble."""
    payloads = [link.payload.modulate(m) for m in msgs]
    burst = np.sqrt(2.0) * np.real(np.concatenate([link._pre_tones, *payloads]))
    lead = np.zeros(int(round(link.cfg.lead_silence_s * FS)))
    tail = np.zeros(int(round(link.cfg.tail_silence_s * FS)))
    return np.concatenate([lead, burst, tail])


def _resample_ppm(audio: np.ndarray, ppm: float) -> np.ndarray:
    """Simulate a receive-clock offset: the record is read at a slightly wrong rate."""
    if ppm == 0.0:
        return audio
    n = audio.size
    src = np.arange(n) * (1.0 + ppm * 1e-6)
    keep = src <= n - 1
    return np.interp(src[keep], np.arange(n), audio)


def _timing_metric(link: SplitBaudLink, y: np.ndarray, start: int, n_sym: int) -> float:
    """How concentrated the tone energy is, per symbol, for a candidate frame origin.

    The payload is M-ary FSK: at the right timing each symbol's energy sits in ONE bin, and
    any misalignment leaks it into the neighbour. So ``sum_over_symbols(max_bin / total_bins)``
    peaks at the correct origin. Normalising per symbol makes it scale-free, which matters
    because the fade amplitude moves across the search window.

    Reuses the demodulator's own matched filter (``FSK._ref``) so the metric cannot drift from
    the thing it is timing.
    """
    fsk = link.fsk
    need = n_sym * fsk.sps
    if start < 0 or start + need > y.size:
        return -np.inf
    seg = np.asarray(y[start:start + need], dtype=complex).reshape(n_sym, fsk.sps)
    e = np.abs(seg @ fsk._ref.T) ** 2
    return float(np.sum(e.max(axis=1) / (e.sum(axis=1) + 1e-30)))


def retrack(link: SplitBaudLink, y: np.ndarray, predicted: int,
            probe_syms: int = 32) -> int:
    """Refine one frame's origin around its predicted position — coarse, then fine.

    This is the whole proposed fix for multi-frame split-baud. Sample-clock offset makes the
    arithmetic origin ``data_start + i*payload_samples`` drift, and the loss is CONTINUOUS in
    drift (the demodulator integrates over a fixed window, so any misalignment admits the
    neighbouring symbol) rather than a cliff at half a symbol. Re-estimating per frame removes
    the accumulation. **Receiver-only: it changes no transmitted waveform.**
    """
    span = max(4, link.fsk.sps // 2)
    best, best_m = predicted, -np.inf
    for d in range(-span, span + 1, 8):                       # coarse
        m = _timing_metric(link, y, predicted + d, probe_syms)
        if m > best_m:
            best_m, best = m, predicted + d
    for d in range(-8, 9):                                     # fine
        m = _timing_metric(link, y, best + d, probe_syms)
        if m > best_m:
            best_m, best = m, best + d
    return best


def retrack_burst_fit(link: SplitBaudLink, y: np.ndarray, start: int, nsamp: int,
                      n: int, probe_syms: int = 32, gated: bool = False,
                      margin: float = 0.002) -> list[int]:
    """Search every frame, then **fit one drift rate** through the measurements.

    The refinement the free per-frame search asks for. Sample-clock offset is a **constant
    rate**, not independent per-frame jitter: the true origin error is linear in frame index.
    Searching each frame freely throws that structure away and pays variance for it — which is
    why the free search is marginally *worse* than plain arithmetic at 0 ppm near the floor,
    where the timing metric is noisy and there is no bias to remove.

    Fitting a **slope through the origin** keeps both properties we want:

    * frame 0 is never moved — acquisition already placed it, so the arm stays paired with the
      arithmetic arm on frame 0 and that cell remains an internal control;
    * the per-frame search noise averages down across the burst instead of being applied
      frame-by-frame, so at 0 ppm the fit lands near zero **by construction**.

    Slope-through-origin least squares: ``a = Σ i·δ_i / Σ i²``.
    """
    deltas, idx = [], []
    for i in range(n):
        pred = start + i * nsamp
        deltas.append(retrack(link, y, pred, probe_syms) - pred)
        idx.append(i)
    i_arr = np.asarray(idx, dtype=float)
    d_arr = np.asarray(deltas, dtype=float)
    denom = float(np.sum(i_arr ** 2))
    slope = float(np.sum(i_arr * d_arr) / denom) if denom > 0 else 0.0
    fitted = [start + i * nsamp + int(round(slope * i)) for i in range(n)]
    if not gated:
        return fitted
    # ACCEPTANCE TEST. The fitted slope is a random variable: at zero clock offset the
    # per-frame measurements are noise, the slope is noise, and applying it MOVES FRAMES THAT
    # DID NOT NEED MOVING -- measured as a real regression (FER 0.042 -> 0.062 at -11 dB,
    # 0 ppm). Slope-through-origin shrinks that variance; it does not remove it. So score both
    # hypotheses with the SAME metric the search maximises and keep the arithmetic origins
    # unless the fit actually earns its place.
    plain = [start + i * nsamp for i in range(n)]
    m_plain = sum(_timing_metric(link, y, o, probe_syms) for o in plain)
    m_fit = sum(_timing_metric(link, y, o, probe_syms) for o in fitted)
    return fitted if m_fit > m_plain * (1.0 + margin) else plain


def receive_burst(link: SplitBaudLink, audio: np.ndarray, n: int,
                  retracking: bool | str = False) -> list[np.ndarray]:
    """ONE acquisition; frame *i* demodulated at its arithmetic offset."""
    analytic = _analytic(np.asarray(audio, dtype=float))
    r = link.acq.acquire(analytic)
    corrected = _derotate_analytic(analytic, r.cfo_hz, FS)
    noise_var = link._measure_noise(audio, int(r.timing))
    start = int(r.timing) + link.preamble_samples
    nsamp = link.payload_samples
    out = []
    if retracking in ("fit", "gated"):
        origins = retrack_burst_fit(link, corrected, start, nsamp, n,
                                    gated=(retracking == "gated"))
    else:
        origins = [start + i * nsamp for i in range(n)]
    for i in range(n):
        a = origins[i]
        if retracking is True and i > 0:               # free per-frame search
            a = retrack(link, corrected, a)
        b = a + nsamp
        rx = corrected[a:b]
        if rx.size < nsamp:
            rx = np.concatenate([rx, np.zeros(nsamp - rx.size)])
        out.append(link.payload.demodulate(rx, noise_var))
    return out


def _trial(job):
    rung, message_len, n, ppm, snr_db, seed, retracking = job
    link = build(rung, message_len)
    msgs = _messages(link, seed, n)
    channel = make_profile(PROFILE, fs=FS, snr4k_db=snr_db, seed=100 + seed)
    # ONE transmission per (ppm, snr, seed): both re-tracking arms decode the SAME audio, so
    # the arms are paired on the fade, the noise and the acquisition -- the pairing the
    # cross-N comparison in this harness does NOT have.
    rx = _resample_ppm(channel(transmit_burst(link, msgs)), ppm)
    out = []
    arms = {"": [False], "free": [False, True], "fit": [False, "fit"],
            "gated": [False, "gated"], "both": [False, True, "fit"],
            "all": [False, "fit", "gated"]}[retracking or ""]
    for rt in arms:
        got = receive_burst(link, rx, n, retracking=rt)
        out += [(n, ppm, snr_db, i, int(np.any(g != m)), rt)
                for i, (g, m) in enumerate(zip(got, msgs))]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rung", type=int, default=7)
    ap.add_argument("--message-len", type=int, default=972)
    ap.add_argument("--frames", default="1,2,4", help="burst sizes to compare")
    ap.add_argument("--ppm", default="0", help="receive-clock offsets, ppm")
    ap.add_argument("--grid", default="-9,-11,-13")
    ap.add_argument("--seeds", type=int, default=32)
    ap.add_argument("--retrack", choices=("free", "fit", "gated", "both", "all"),
                    default=None,
                    help="also decode each burst with timing re-tracking, paired on the same "
                         "audio. 'free' = independent per-frame search; 'fit' = one drift rate "
                         "fitted through the per-frame measurements (slope through origin, so "
                         "frame 0 never moves); 'both' = all three arms")
    ap.add_argument("--jobs", type=int, default=1,
                    help="BUDGET ACROSS AGENTS -- other work may be running")
    ap.add_argument("--out", default="results/splitbaud_burst_probe.json")
    args = ap.parse_args()

    frames = [int(x) for x in args.frames.split(",")]
    ppms = [float(x) for x in args.ppm.split(",")]
    grid = [float(x) for x in args.grid.split(",")]

    probe = build(args.rung, args.message_len)
    print(f"rung {args.rung}: {probe.info_bps:.2f} bps, frame {probe.total_airtime_s:.2f} s, "
          f"payload {probe.payload_samples} samp, preamble {probe.preamble_samples} samp")
    jobs = [(args.rung, args.message_len, n, p, s, k, args.retrack)
            for n in frames for p in ppms for s in grid for k in range(args.seeds)]
    print(f"{len(jobs)} bursts ({len(frames)} sizes x {len(ppms)} ppm x {len(grid)} SNR "
          f"x {args.seeds} seeds), {args.jobs} worker(s)")

    if args.jobs <= 1:
        rows = [r for j in jobs for r in _trial(j)]
    else:
        with mp.Pool(args.jobs) as pool:
            rows = [r for batch in pool.imap_unordered(_trial, jobs) for r in batch]

    agg: dict = {}
    for n, ppm, snr, idx, fail, rt in rows:
        agg.setdefault((n, ppm, snr, rt), {}).setdefault(idx, []).append(fail)

    print("\n*** READ ONLY ALONG A ROW. Rows with different N are NOT paired: frame 0 sees a")
    print("*** DIFFERENT fade realisation at N=1 and N=4 (measured: rms difference 1.46")
    print("*** against a signal rms of 2.70, same seed, identical transmit bits). Index-to-")
    print("*** index WITHIN a row is paired by construction -- one transmission, one fade,")
    print("*** one acquisition, one noise draw -- and that is the comparison this probe is for.")
    print(f"\n{'N':>2} {'ppm':>6} {'SNR':>6} {'arm':>11}  per-frame FER (index 0..N-1)")
    def _arm_name(rt):
        return "arithmetic" if rt is False else ("free" if rt is True else str(rt))

    for key in sorted(agg, key=lambda k: (k[0], k[1], k[2], _arm_name(k[3]))):
        n, ppm, snr, rt = key
        per = agg[key]
        cells = " ".join(f"{np.mean(per[i]):.3f}" for i in sorted(per))
        print(f"{n:>2} {ppm:>6.1f} {snr:>6.1f} {_arm_name(rt):>11}  {cells}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(
        {"profile": PROFILE, "rung": args.rung, "message_len": args.message_len,
         "seeds": args.seeds, "rows": rows}, indent=2))
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
