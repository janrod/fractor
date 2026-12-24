"""Is a transmitter under-driven? Measure it from the SDR, where no AGC or ALC can hide it.

2026-09-13: the IC-7300's front-panel audio scope "barely moves" while transmitting, suggesting the
station's audio into it is too low. The bench could not settle that from its own numbers, because
BOTH of the obvious indicators are confounded:

  * `RXpk` at the TX-500 is flat across a 4x drive change -- which I read as the IC-7300's transmit
    ALC clamping, but the TX-500's receive AGC is a time constant with no OFF and explains it just
    as well. One observation, two mechanisms, no way to separate them from that side.
  * comparing the two radios' raw on-air levels is confounded too: they run different power
    (TX-500 front-panel, IC-7300 9.41 W), so a level difference does not isolate audio drive.

The SDR settles it because it sits outside both control loops. The self-contained, power-independent
figure is each transmitter's OWN signal-to-noise as the SDR sees it:

    tx_snr = (in-band power during the burst) / (in-band power in the gap just before it)

A properly driven transmitter is far above its own noise floor whatever its power; an under-driven
one sits close to it, because the modulator is being fed a signal barely above the chain's noise.
That is exactly the failure that would make the TX-500 hear the IC-7300 at -9 dB while the same
radio's anchor-rung bursts still decode in an isolated capture.

Captures are recorded with `airspyhf_rx -g off`, so gain is FIXED and levels are comparable WITHIN a
file. Across files they are comparable only if nothing else changed -- prefer one capture containing
both radios (every exchange direction has both: the initiator and the responder each key).

Reads the file in windows via `np.memmap` rather than loading it: these are 0.6-1.3 GB.

RESULT (2026-09-13, run 6 direction B): the IC-7300 transmits **29.8 dB below** the TX-500 -- upper
cluster +11.2 dB / 1.3-1.4 s bursts matching the TX-500's logged 4 x 1.73 s key-downs, lower cluster
-18.6 dB / 4.8-6.6 s matching the IC-7300's 9 x 7.78 s (nothing else in that direction keys longer
than 1.73 s). Both are clean -- 63 and 34 dB above the SDR noise floor -- so it is low OUTPUT, not a
dirty transmitter: audio drive too low to bring the ALC up. That, not any path asymmetry, is what
broke five two-station exchanges. Fix is the radio's USB MOD Level, which CAT cannot read.

Env: FILE (required, .iq complex64), FS (default 768000, and the filename records it), WIN (window
seconds, default 0.05), LO/HI (in-band edges, default 300/2700 Hz), THR_DB (detection threshold above
the noise floor, default 10), TOP (bursts to print, default 40). Touches no hardware.
"""
import os, sys
import numpy as np

FS = float(os.environ.get("FS", "768000"))
WIN = float(os.environ.get("WIN", "0.05"))
LO = float(os.environ.get("LO", "300"))
HI = float(os.environ.get("HI", "2700"))
TOP = int(os.environ.get("TOP", "40"))
NFFT = 4096


def envelope(path):
    """(times, in-band power per window) without loading the whole capture."""
    x = np.memmap(path, dtype=np.complex64, mode="r")
    step = int(WIN * FS)
    n = x.size // step
    if n < 4:
        sys.exit(f"{path}: too short ({x.size} samples)")
    f = np.fft.fftfreq(NFFT, 1 / FS)
    # USB: the SDR is tuned to the suppressed carrier, so the audio band sits at POSITIVE offsets.
    m = (f >= LO) & (f <= HI)
    w = np.hanning(NFFT)
    p = np.empty(n)
    for i in range(n):
        seg = np.asarray(x[i * step: i * step + NFFT])
        if seg.size < NFFT:
            p[i] = p[i - 1] if i else 0.0
            continue
        P = np.abs(np.fft.fft(seg * w)) ** 2
        p[i] = float(np.mean(P[m]))
    return np.arange(n) * WIN, p


def segment(t, p, min_s=0.8, merge_s=0.4, hyst_db=4.0):
    """Burst spans: floor-relative threshold, hysteresis, gap-merge, minimum length.

    The first version thresholded at the midpoint between p20 and p99 and cut a span at the FIRST
    window below it. With two transmitters 30 dB apart that midpoint lands below both, which is
    right -- but a modulated burst dips below any fixed line many times, so single key-downs were
    chopped into 0.4-0.5 s fragments when the shortest real key-down is ~0.9 s. The `gap` window a
    fixed 1 s before a fragment then sat INSIDE the same burst, so tx_snr read ~0 dB: the burst
    measured against itself. Both faults are fixed here -- hysteresis and a gap-merge stop the
    fragmenting, a minimum length drops spurs, and the noise reference is searched BACKWARDS for
    genuinely-off windows instead of assumed.
    """
    db = 10 * np.log10(p + 1e-30)
    lo, hi = np.percentile(db, 20), np.percentile(db, 99)
    if hi - lo < 6.0:
        return [], lo, hi, db
    # FLOOR-relative, not the midpoint between floor and peak. The midpoint is set by the LOUDEST
    # transmitter, so a second one well below it falls through the detector entirely: on 2026-09-13
    # the IC-7300 sat 30 dB under the TX-500 and a midpoint threshold of -19.2 dB missed its -18.6 dB
    # bursts in one capture completely, reporting a 1.3 dB "separation" that was really the TX-500
    # varying against itself. A weak transmitter is exactly what this tool exists to find, so the
    # threshold must be anchored to the NOISE FLOOR and never to the strongest signal present.
    thr = lo + float(os.environ.get("THR_DB", "10"))
    on = np.zeros(db.size, bool)
    live = False
    for i, v in enumerate(db):                       # Schmitt trigger around thr
        live = (v > thr + hyst_db) if not live else (v > thr - hyst_db)
        on[i] = live
    spans, s = [], None
    for i, v in enumerate(on):
        if v and s is None:
            s = i
        elif not v and s is not None:
            spans.append((s, i)); s = None
    if s is not None:
        spans.append((s, on.size))
    merged = []                                      # bridge short dips inside one key-down
    for a, b in spans:
        if merged and (a - merged[-1][1]) * WIN <= merge_s:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return [(a, b) for a, b in merged if (b - a) * WIN >= min_s], lo, hi, db


if __name__ == "__main__":
    path = os.environ["FILE"]
    print(f"{os.path.basename(path)}  ({os.path.getsize(path)/1e6:.0f} MB, fs {FS/1000:.0f} kHz, "
          f"in-band {LO:.0f}-{HI:.0f} Hz)\n")
    t, p = envelope(path)
    spans, flo, fhi, db = segment(t, p)
    print(f"  floor(p20) {flo:6.1f} dB   peak(p99) {fhi:6.1f} dB   {len(spans)} bursts detected\n")
    if not spans:
        sys.exit("  no bursts found -- check FS and the band edges")
    thr = flo + float(os.environ.get("THR_DB", "10"))
    quiet = db < thr - 4.0                        # windows that are genuinely OFF
    print(f"  {'start s':>8} {'dur s':>6} {'burst dB':>9} {'noise dB':>9} {'above noise':>12}")
    rows = []
    for a, b in spans[:TOP]:
        burst = float(np.mean(db[a:b]))
        j = a - 1                                 # search BACK for real off-air windows
        while j > 0 and not quiet[j]:
            j -= 1
        k = j
        while k > 0 and quiet[k] and (j - k) * WIN < 1.0:
            k -= 1
        noise = float(np.median(db[k:j + 1])) if j > k else float(np.median(db[quiet]))
        rows.append((t[a], (b - a) * WIN, burst, noise, burst - noise))
        print(f"  {t[a]:>8.2f} {(b-a)*WIN:>6.2f} {burst:>9.1f} {noise:>9.1f} {burst-noise:>12.1f}")
    lv = sorted(r[2] for r in rows)
    print(f"\n  {len(rows)} bursts. Burst LEVELS (the two transmitters separate here):")
    print(f"     min {lv[0]:.1f}  median {np.median(lv):.1f}  max {lv[-1]:.1f} dB")
    hi_c = [r for r in rows if r[2] > (lv[0] + lv[-1]) / 2]
    lo_c = [r for r in rows if r[2] <= (lv[0] + lv[-1]) / 2]
    for nm, c in (("upper", hi_c), ("lower", lo_c)):
        if c:
            print(f"     {nm} cluster: {len(c)} bursts, level {np.median([r[2] for r in c]):6.1f} dB, "
                  f"{np.median([r[4] for r in c]):5.1f} dB above noise, "
                  f"durations {sorted(set(round(r[1], 1) for r in c))}")
    if hi_c and lo_c:
        d = np.median([r[2] for r in hi_c]) - np.median([r[2] for r in lo_c])
        print(f"     SEPARATION between the two transmitters: {d:.1f} dB")
    print("\n  Reading it: a well-driven transmitter sits FAR above its own noise (tens of dB) at any")
    print("  power. Two duration/level clusters = the two radios; compare their medians. A cluster")
    print("  only ~10-15 dB above its gap is the under-driven one, independent of either radio's")
    print("  AGC or ALC -- which is the whole reason for measuring from the SDR.")
