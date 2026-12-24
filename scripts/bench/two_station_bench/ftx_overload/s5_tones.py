"""Stepped-tone captures: does the receiver's in-band noise floor rise with tone level
(multiplicative pedestal: phase/AM noise, reciprocal mixing) or stay put (additive)? Plus
harmonic levels (audio-domain nonlinearity) and gap-noise levels across capture sets."""
from common import *
from scipy.signal import welch

FS = 48000
STEP, GAP = 1.2, 0.5


def tone_steps(x, namps=7):
    """Locate tone-on segments by a 50 ms in-band power trace; return list of (start, stop) samples."""
    w = int(0.05 * FS); win = np.hanning(w); f = np.fft.rfftfreq(w, 1 / FS); m = (f > 1300) & (f < 1700)
    bd = 10 * np.log10(np.array([np.sum(np.abs(np.fft.rfft(x[i:i + w] * win))[m] ** 2) for i in range(0, x.size - w, w)]) + 1e-30)
    thr = 0.5 * (np.median(bd[bd > np.median(bd)]) + np.median(bd[bd <= np.median(bd)]))
    on = bd > thr
    segs = []; i = 0
    while i < on.size:
        if on[i]:
            j = i
            while j < on.size and on[j]:
                j += 1
            if (j - i) * 0.05 > 0.6:
                segs.append(((i + 3) * w, (j - 3) * w))
            i = j
        else:
            i += 1
    return segs


def measure(x, segs):
    rows = []
    for (s0, s1) in segs:
        seg = x[s0:s1]
        f, P = welch(seg, fs=FS, nperseg=4096)
        k = np.argmax(P[(f > 1300) & (f < 1700)]); f0 = f[(f > 1300) & (f < 1700)][k]
        def bandpow(lo, hi):
            m = (f >= lo) & (f < hi); return np.sum(P[m]) * (f[1] - f[0])
        tone = bandpow(f0 - 40, f0 + 40)
        # noise floor away from the tone and its harmonics
        floor = np.mean([np.median(P[(f > lo) & (f < hi)]) for lo, hi in [(400, 1300), (1700, 2800)]])
        h2 = np.median(P[(f > 2 * f0 - 15) & (f < 2 * f0 + 15)]) if 2 * f0 + 15 < FS / 2 else np.nan
        h3 = np.median(P[(f > 3 * f0 - 15) & (f < 3 * f0 + 15)]) if 3 * f0 + 15 < FS / 2 else np.nan
        near = np.median(P[(f > f0 + 60) & (f < f0 + 200)])  # close-in pedestal
        rows.append(dict(f0=f0, tone=db(tone), floor=db(floor), near=db(near), h2=db(h2) - db(P[np.argmin(np.abs(f - f0))]),
                         h3=db(h3) - db(P[np.argmin(np.abs(f - f0))]), pk=np.abs(seg).max()))
    return rows


def gapfloor(x, segs):
    gaps = [x[s1 + int(0.1 * FS): s1 + int(0.4 * FS)] for (s0, s1) in segs[:-1]]
    f, P = welch(np.concatenate(gaps), fs=FS, nperseg=4096)
    return np.mean([np.median(P[(f > lo) & (f < hi)]) for lo, hi in [(400, 1300), (1700, 2800)]])


if __name__ == "__main__":
    D = "/tmp/qam_diag"
    for tag, rxf, airf in [("TX500->FTX1F (AMP2)", "knee_ftx.npy", "knee_air_audio.npy"),
                           ("TX500->IC7300", "knee_tx500_to_ic7300_rx.npy", "knee_tx500_to_ic7300_air.npy"),
                           ("FTX1F->TX500", "knee_ftx1f_to_tx500_rx.npy", "knee_ftx1f_to_tx500_air.npy")]:
        for which, fn in (("RX ", rxf), ("AIR", airf)):
            x = np.load(os.path.join(D, fn)).astype(float)
            segs = tone_steps(x)
            if len(segs) < 3:
                print(f"{tag} {which}: found {len(segs)} tone segments"); continue
            rows = measure(x, segs); gf = db(gapfloor(x, segs))
            print(f"\n{tag} {which} ({len(segs)} steps, gap floor {gf:.1f} dB/Hz):")
            print("   tone dB   pk    floor-gapfloor  near(+60..200Hz)-gapfloor   H2 dBc   H3 dBc")
            for r in rows:
                print(f"   {r['tone']:6.1f}  {r['pk']:.3f}   {r['floor'] - gf:+6.1f}          {r['near'] - gf:+6.1f}              {r['h2']:6.1f}   {r['h3']:6.1f}")
    # gap-noise vs burst level per capture set (leveller question)
    print("\nBurst captures: gap-noise rms (150-3050 Hz) and burst rms, dBFS:")
    for d in ["/tmp/qam_eq_tx500_to_ftx1f", "/tmp/qam_eq_pa10", "/tmp/qam_eq_pa0", "/tmp/qam_eq_w4000", "/tmp/qam_eq_w3000", "/tmp/qam_eq_w2400",
              "/tmp/qam_eq_tx500_to_ic7300", "/tmp/qam_eq_ftx1f_to_tx500"]:
        for idx, t in caps(d)[:2]:
            rx_a, tx_a, _ = load(d, idx, t, "rx")
            rxd, lag, txb, cfo = prep(rx_a, tx_a)
            nz = rxd[200: lag - 200]; burst = rxd[lag: lag + txb.size]
            f, Pn = welch(nz, fs=FSB, nperseg=256, return_onesided=False)
            print(f"  {os.path.basename(d):24s} r{idx}_t{t}: gap {db(np.mean(np.abs(nz)**2)):6.1f}  burst {db(np.mean(np.abs(burst)**2)):6.1f}  ratio {db(np.mean(np.abs(burst)**2)) - db(np.mean(np.abs(nz)**2)):5.1f} dB  rxpk {np.abs(rx_a).max():.3f}  cfo {cfo:+.1f}")
