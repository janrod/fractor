"""Gain-stage the transmitting radio before any 16QAM run: find its ALC / set-power knee.

Plays a stepped 1500 Hz tone (gaps between steps) through the TX radio, keyed once, and measures
each step on the AirSpy (clean reference) and the RX radio with a 1 s lock-in at the tone's
measured frequency (a receiver ~37 Hz off makes a nominal-1500 Hz short-window lock-in lose ~20 dB
and read noise -- that artifact faked "FTX leveling" once on 2026-09-12).

Reading: while the AirSpy tracks the ideal dB-for-dB the transmitter is linear (below its set
power) and more drive = more RF. The first step >1 dB under ideal is the knee. Run bursts with the
digital peak ~2 dB below it (PEAK env of the burst harnesses): maximum clean power, no ALC on the
16QAM peaks. The RX column must track too (no RX leveling); its tone SNR@4k is what it will see.

Env: TX / RX = tx500 | ftx1f | ic7300 (default tx500 -> ftx1f), OUTDIR, TUNE (AirSpy tune Hz).
Record the TX front-panel power and both Mac sliders with every result. Fail-closed PTT.
"""
import sys, os
import numpy as np
from scipy.signal import welch
sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig, keyed_capture, airspy_audio, FS

OUT = os.environ.get("OUTDIR", "/tmp/qam_diag"); os.makedirs(OUT, exist_ok=True)
fs = FS
# Digital amplitudes to step through. Any count works; the anchor pattern is built from len(AMPS).
#
# DO NOT CARRY A DRIVE RANGE BETWEEN SESSIONS. A note here used to say the IC-7300 "was already
# compressed at 0.1 (2026-09-12), so its linear region needed AMPS an order of magnitude lower".
# On 2026-09-13 the same radio measured LINEAR from 0.05 to 0.9 -- tone presence 4.0 -> 26.6 dB,
# 5.7 dB for a 6 dB step at the top, no compression anywhere (tx_presence.py). The difference is
# the radio's own USB MOD GAIN, which is front-panel state this bench cannot read over CAT.
# Trusting the stale note cost a full ic7300 -> tx500 direction: it was swept at 0.12..0.02, every
# burst landed in the noise, and the harness produced a confident 0/4 table. Measure the drive
# range at the start of each session; it is not a property of the radio model.
AMPS = [float(a) for a in os.environ.get("AMPS", "0.1,0.2,0.3,0.45,0.6,0.75,0.9").split(",")]
STEP, GAP = 1.2, 0.5
LI_T = STEP - 0.4


def analyse(x, tag):
    w = int(0.05 * fs); win = np.hanning(w); f = np.fft.rfftfreq(w, 1 / fs); m = (f > 1300) & (f < 1700)
    bd = 10 * np.log10(np.array([np.sum(np.abs(np.fft.rfft(x[i:i + w] * win))[m] ** 2)
                                 for i in range(0, x.size - w, w)]) + 1e-30)
    # Anchor the whole comb by correlating the detected on/off trace against the expected pattern
    # (len(AMPS) tones of STEP separated by GAP). Anchoring on "the last detected run" broke once:
    # one spurious extra run after the tones shifted every window by a step, so the lowest cell read
    # pre-tone noise and every level looked like receiver leveling (2026-09-12, ftx1f -> tx500).
    cell = 0.05; ns, ng = int(STEP / cell), int(GAP / cell); per = ns + ng
    span = per * len(AMPS) - ng
    if bd.size <= span:
        print(f"  {tag}: capture shorter than the tone sequence"); return None, None
    # Maximise tone-to-gap contrast rather than correlating with the comb: 7 equal tones correlate
    # nearly as well one period off, and a single mis-lock puts the "gap" windows on tones (the
    # gap-N0 then jumps ~30 dB and every SNR is wrong). Contrast cannot lock where gaps carry tones.
    best_c, best_L = -1e9, 0
    for L in range(bd.size - span):
        ti, gi = [], []
        for k in range(len(AMPS)):
            s = L + k * per
            ti += list(range(s + 2, s + ns - 2))
            if k < len(AMPS) - 1:
                gi += list(range(s + ns + 2, s + per - 2))
        c = bd[ti].mean() - bd[gi].mean()
        if c > best_c:
            best_c, best_L = c, L
    if best_c < 3.0:
        print(f"  {tag}: no tone sequence found (best tone-gap contrast {best_c:.1f} dB)"); return None, None
    # Refine onto the actual rising edges. The contrast objective is flat to ~+/-0.25 s (the tone
    # windows still land on tones), but the gap windows are only a little narrower than the gap, so
    # a coarse-only anchor slides them onto the next tone -- which once looked like a 34 dB noise
    # rise (2026-09-12). Take the median of the per-step steepest rises.
    offs = []
    for k in range(len(AMPS)):
        s = best_L + k * per
        lo, hi = max(1, s - 8), min(bd.size - 1, s + 9)
        if hi > lo:
            offs.append(int(np.argmax(np.diff(bd[lo - 1:hi]))) + lo - s)
    t_first = (best_L + (int(np.median(offs)) if offs else 0)) * cell
    t_last = t_first + (len(AMPS) - 1) * (STEP + GAP)
    mid = x[int((t_last + 0.2) * fs):int((t_last + 0.2 + LI_T) * fs)]
    F = np.abs(np.fft.rfft(mid * np.hanning(mid.size), 8 * mid.size)); ff = np.fft.rfftfreq(8 * mid.size, 1 / fs)
    mm = (ff > 1350) & (ff < 1650); f0 = ff[mm][np.argmax(F[mm])]

    def li(t0):
        s = x[int(t0 * fs):int((t0 + LI_T) * fs)]; n = np.arange(s.size)
        return 2 * abs(np.sum(s * np.exp(-2j * np.pi * f0 * n / fs))) / max(s.size, 1)
    lv, n0s = [], []
    for k in range(len(AMPS)):
        st = t_last - (len(AMPS) - 1 - k) * (STEP + GAP)
        lv.append(li(st + 0.2))
        if k < len(AMPS) - 1:
            # keyed gap (carrier suppressed): noise PSD in the waveform's 300-2700 Hz band, the same
            # N0 convention as OTALink's snr4k_db, staying inside the gap.
            g = x[int((st + STEP + 0.3 * GAP) * fs):int((st + STEP + 0.7 * GAP) * fs)]
            fq, P = welch(g, fs, nperseg=2048)
            n0s.append(np.mean(P[(fq > 300) & (fq < 2700)]))
    N0 = float(np.median(n0s))
    pre = x[int(0.15 * fs):int(max(0.25, t_first - 0.4) * fs)]
    if pre.size > 4096:
        fq, P = welch(pre, fs, nperseg=2048)
        excess = 10 * np.log10(N0 / np.mean(P[(fq > 300) & (fq < 2700)]))
        if excess > 3.0:
            print(f"     NOTE: keyed-gap N0 sits {excess:.1f} dB above the unkeyed floor -- transmitter noise, "
                  f"or the gap windows are mis-anchored; every SNR below is suspect until that is resolved")
    ref = 20 * np.log10(lv[-1])
    print(f"  {tag}: tone {f0:7.1f} Hz, anchored at {t_first:.2f} s (tone-gap contrast {best_c:.1f} dB), "
          f"keyed-gap N0 {10 * np.log10(N0):6.1f} dB/Hz")
    for k, a in enumerate(AMPS):
        ideal = 20 * np.log10(a / AMPS[-1]); meas = 20 * np.log10(lv[k]) - ref
        snr = 10 * np.log10((lv[k] ** 2 / 2) / (N0 * 4000))
        print(f"     amp {a:4.2f}  ideal {ideal:6.1f}  measured {meas:6.1f}  (meas-ideal {meas - ideal:+5.1f})"
              f"  tone SNR@4k {snr:6.1f}")
    from arq.phy import RungLink
    rl = RungLink(0)
    wv = np.asarray(rl.transmit_burst([np.random.default_rng(0).integers(0, 2, rl.k).tolist()]), float)
    wv /= np.abs(wv).max(); a_idx = np.flatnonzero(np.abs(wv) > 0.01); pb1 = np.mean(wv[a_idx[0]:a_idx[-1]] ** 2)
    gain = np.mean([lv[k] / AMPS[k] for k in range(3)])
    print("     predicted 16QAM burst SNR@4k at peak " + ", ".join(
        f"{p:.2f}: {10 * np.log10(gain ** 2 * p ** 2 * pb1 / (N0 * 4000)):5.1f}" for p in (0.3, 0.45, 0.6, 0.9))
        + "  (linear extrapolation; optimistic past the knee)")
    base = 20 * np.log10(lv[1]) - 20 * np.log10(AMPS[1]); knee = None
    for k, a in enumerate(AMPS):
        if (20 * np.log10(lv[k]) - 20 * np.log10(a)) - base < -1.0:
            knee = a; break
    print(f"     knee (>1 dB compression vs the 0.2 step): {knee if knee else 'none - still linear at 0.9'}")
    return knee, [20 * np.log10(v) - ref for v in lv]


if __name__ == "__main__":
    tx, rx = Rig(os.environ.get("TX", "tx500")), Rig(os.environ.get("RX", "ftx1f"))

    def tone(a, s): return (a * np.sin(2 * np.pi * 1500 * np.arange(int(s * fs)) / fs)).astype(np.float32)
    sig = np.concatenate(sum([[tone(a, STEP), np.zeros(int(GAP * fs), np.float32)] for a in AMPS], [])[:-1])
    tag = f"knee_{tx.name}_to_{rx.name}"
    rx_a, cap = keyed_capture(tx, rx, sig, airspy_path=os.path.join(OUT, tag + "_air.iq"))
    air_a = airspy_audio(cap); os.remove(cap)
    np.save(os.path.join(OUT, tag + "_rx.npy"), rx_a); np.save(os.path.join(OUT, tag + "_air.npy"), air_a)
    print(f"Stepped-tone drive sweep, {tx.name} -> {rx.name} (lock-in at each capture's own tone frequency):")
    _, la = analyse(air_a, "AirSpy"); _, lr = analyse(rx_a, f"{rx.name:>6}")
    clip = 100 * np.mean(np.abs(rx_a) > 0.99)
    print(f"{rx.name} RXpk {np.abs(rx_a).max():.3f}, clip fraction {clip:.2f}%  (saved {OUT}/{tag}_*.npy)")
    if clip > 0.1:
        print(f"  WARNING: the {rx.name} capture is clipping -- lower its Mac Input slider (and/or the radio's "
              f"USB/data output level) and re-run; nothing else in this table is trustworthy until it stops")
    if la and lr:
        # The transmitter's own compression shows in BOTH columns; only a receiver that levels its
        # output (AGC) or clips makes the RX column diverge from the AirSpy's.
        dev = max(abs(a - b) for a, b in zip(la, lr))
        print(f"  {rx.name} vs AirSpy step levels: max deviation {dev:.1f} dB -- "
              + ("RX tracks (linear receive chain)" if dev <= 2.0 else
                 "RX does NOT track the transmitter: receiver AGC/leveling or clipping"))
    print("PTT down:", " ".join(f"{r.name}={'KEYED!' if r.keyed() else 'ok'}" for r in (tx, rx)))
