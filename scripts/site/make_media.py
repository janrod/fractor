#!/usr/bin/env python3
"""Make the public site's media: the KiwiSDR figure and the bench photos.

**The KiwiSDR figure** is the 2026-11-07 20 m session ``20261107T115824Z_20m_s5_coh`` as the public KiwiSDR in
Auckland recorded it (9212 km; ``docs/bench_results/sky_tests_2026-11-07_20m.md``). The capture is git-ignored
(``results/active_sounding/``), so this script records exactly how the figure was cut from it:

* the waterfall spans 108–172 s into the capture: rung 13 keyed at 114.2 s, rung 2 at 146.2 s, rung 11 at 155.4 s,
  each decoded bit-exact (the session's ``decodes.json``);
* the audio spans 144–169 s, the IQ's upper sideband 150–3300 Hz resampled to 8 kHz;
* both stay clear of the station's CW identification, keyed at 18–24 s and 269.5–275.4 s into the capture, so
  no callsign is published in sound or image.

**The photos** are re-encoded from ``docs/photos`` into fresh images: the camera's EXIF, which carries GPS
coordinates to about a metre, is not copied. ``test_site.py`` checks that no site image carries EXIF.

    python scripts/site/make_media.py            # both
    python scripts/site/make_media.py --photos   # photos only (no capture needed)
"""
from __future__ import annotations

import argparse
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"
sys.path.insert(0, str(ROOT))

SESSION = "active_sounding/20261107T115824Z_20m_s5_coh"
CAPTURE = f"{SESSION}/newzealand_9212km/20261107T115910Z_14110000_iq.wav"
IMG_T = (108.0, 172.0)          # waterfall span, s into the capture (story.js IMG_T0/IMG_T1)
CLIP_T = (144.0, 169.0)         # audio span (story.js CLIP_T0)
F_SPAN = (-400.0, 3400.0)       # Hz about the dial
CW_ID_S = ((18.0, 23.9), (269.5, 275.4))   # manifest station_id.keyed, relative to the capture start 11:59:10Z

# The site's colour map (site/js/common.js CMAP).
STOPS = [(0, (8, 10, 13)), (0.25, (14, 40, 92)), (0.5, (31, 160, 220)), (0.75, (208, 245, 49)), (1, (255, 255, 235))]

PHOTOS = [  # source in docs/photos, name on the site, crop box as fractions (the laptop screen cropped off the last)
    ("bench_two_pi_digirig_loopback", "bench_2026-08-20_pi_digirig", None),
    ("bench_hackrf_mayhem_pro_clone", "bench_2026-08-22_hackrf", None),
    ("owon_scope_shared_clock_bench", "bench_2026-08-22_shared_clock", None),
    ("fractor-rf-bench", "bench_2026-08-23_first_hf", (0.0, 0.0, 0.86, 1.0)),
]


def _overlaps_id(t0: float, t1: float) -> bool:
    return any(t0 < b and a < t1 for a, b in CW_ID_S)


def kiwi(capture: Path) -> None:
    from PIL import Image
    from scipy.signal import resample, stft

    from radio.sdr_rx import read_iq_wav  # NOT scipy.io.wavfile: it reads 512 samples of a Kiwi file, silently

    assert not _overlaps_id(*IMG_T) and not _overlaps_id(*CLIP_T), "the figure must not contain the CW ID"
    z, fs = read_iq_wav(str(capture))
    z, fs = np.asarray(z), float(fs)

    seg = z[int(IMG_T[0] * fs):int(IMG_T[1] * fs)]
    f, _, S = stft(seg, fs=fs, nperseg=1024, noverlap=1024 - 96, return_onesided=False)
    f = np.fft.fftshift(f)
    S = np.fft.fftshift(S, axes=0)
    keep = (f > F_SPAN[0]) & (f < F_SPAN[1])
    P = 10 * np.log10(np.abs(S[keep]) ** 2 + 1e-14)
    lo, hi = np.percentile(P, 30), np.percentile(P, 99.7)
    x = np.clip((P - lo) / (hi - lo), 0, 1)
    xs = np.array([s[0] for s in STOPS])
    cs = np.array([s[1] for s in STOPS], float)
    rgb = np.stack([np.interp(x, xs, cs[:, k]) for k in range(3)], -1).astype(np.uint8)
    img = Image.fromarray(rgb[::-1]).resize((1600, 360), Image.LANCZOS)    # high frequency at the top
    img.save(SITE / "img/kiwi_auckland_2026-11-07.webp", quality=82)

    a = z[int(CLIP_T[0] * fs):int(CLIP_T[1] * fs)]
    F = np.fft.fft(a)
    fr = np.fft.fftfreq(len(a), 1 / fs)
    F[(fr < 150) | (fr > 3300)] = 0                                         # the upper sideband
    au = resample(np.real(np.fft.ifft(F)), int(len(a) * 8000 / fs))
    au = au / np.max(np.abs(au)) * 0.89
    with wave.open(str(SITE / "data/audio/kiwi_auckland_2026-11-07.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes((au * 32767).astype("<i2").tobytes())
    print(f"kiwi: {img.size[0]}x{img.size[1]} waterfall, {len(au) / 8000:.1f} s audio")


def photos() -> None:
    from PIL import Image, ImageOps

    for src, dst, crop in PHOTOS:
        im = ImageOps.exif_transpose(Image.open(ROOT / f"docs/photos/{src}.jpeg")).convert("RGB")
        if crop:
            w, h = im.size
            im = im.crop((int(crop[0] * w), int(crop[1] * h), int(crop[2] * w), int(crop[3] * h)))
        im.thumbnail((1200, 1200), Image.LANCZOS)
        clean = Image.new("RGB", im.size)
        clean.paste(im)                                   # a fresh image: no EXIF, no GPS
        clean.save(SITE / f"img/{dst}.webp", quality=78, method=6)
        print(f"photo: {dst} {clean.size[0]}x{clean.size[1]}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--photos", action="store_true", help="photos only")
    ap.add_argument("--results", type=Path, default=ROOT / "results", help="the git-ignored results directory")
    args = ap.parse_args()
    (SITE / "img").mkdir(exist_ok=True)
    photos()
    if not args.photos:
        capture = args.results / CAPTURE
        if not capture.exists():
            print(f"no capture at {capture}: the KiwiSDR figure needs the git-ignored session", file=sys.stderr)
            return 1
        kiwi(capture)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
