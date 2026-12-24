#!/usr/bin/env python3
"""Make the public site's media: the KiwiSDR clips and the bench photos.

**The KiwiSDR clips** are cut from the 2026-11-07 20 m sessions as public KiwiSDRs recorded them
(``docs/bench_results/sky_tests_2026-11-07_20m.md``). The captures are git-ignored (``results/active_sounding/``),
so ``CLIPS`` records exactly where each clip was cut. For each, a waterfall (the IQ's -400…3400 Hz about the dial)
and the upper sideband 150–3300 Hz resampled to 8 kHz; ``site/data/clips.json`` lists the bursts inside, read
from the session's ``decodes.json`` (bit-exact only). The first clip is the hero figure: rung 13 keyed at 114.2 s,
rung 2 at 146.2 s, rung 11 at 155.4 s into the capture.

Every clip stays clear of the station's CW identification (the manifest's ``station_id.keyed``) by a second,
so no callsign is published in sound or image; the receiver directories carry operators' callsigns, so the site
names only the place. ``test_site.py`` re-checks both from ``clips.json``.

**The photos** are re-encoded from ``docs/photos`` into fresh images: the camera's EXIF, which carries GPS
coordinates to about a metre, is not copied. ``test_site.py`` checks that no site image carries EXIF.

    python scripts/site/make_media.py            # both
    python scripts/site/make_media.py --photos   # photos only (no capture needed)
"""
from __future__ import annotations

import argparse
import re
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"
sys.path.insert(0, str(ROOT))

#: The clips, cut from git-ignored 2026-11-07 20 m captures (``docs/bench_results/sky_tests_2026-11-07_20m.md``).
#: Each: id, session, receiver directory, waterfall span and audio span in s into the capture. The first is the
#: hero (story.js IMG_T0/IMG_T1/CLIP_T0). The rungs, times and SNRs shown are read from the session's
#: ``decodes.json`` (bit-exact blocks only); the CW ID's span from its ``manifest.json``, which no clip may touch.
#: Receiver directories carry operators' callsigns: the site shows only the place (export_site_data._place).
CLIPS = [
    ("newzealand", "20261107T115824Z_20m_s5_coh", "newzealand_9212km", (108.0, 172.0), (144.0, 169.0)),
    ("newzealand_r12", "20261107T122406Z_20m_s7_coh", "newzealand_9212km", (136.0, 164.0), (136.0, 164.0)),
    ("sydney_r14", "20261107T114704Z_20m_s4_deep", "sydney_mwrs", (76.0, 104.0), (76.0, 104.0)),
    ("tokyo_r14", "20261107T121319Z_20m_s6_deep100", "tokyo_gnss", (75.0, 103.0), (75.0, 103.0)),
    ("tasmania_r7", "20261107T213653Z_20m_s13_preamble_ab", "tasmania_23185", (26.0, 54.0), (26.0, 54.0)),
    ("chelan_r9", "20261107T213653Z_20m_s13_preamble_ab", "chelan_wa", (403.0, 431.0), (403.0, 431.0)),
    ("adelaide_r4", "20261107T211408Z_20m_s12_sunrise", "adelaide_ironstone", (26.0, 54.0), (26.0, 54.0)),
    ("wellington_r5", "20261107T121319Z_20m_s6_deep100", "wellington_zl2j", (334.0, 362.0), (334.0, 362.0)),
]
F_SPAN = (-400.0, 3400.0)       # Hz about the dial
ID_GUARD_S = 1.0                # no clip within a second of a CW ID key-down

# The site's colour map (site/js/common.js CMAP).
STOPS = [(0, (8, 10, 13)), (0.25, (14, 40, 92)), (0.5, (31, 160, 220)), (0.75, (208, 245, 49)), (1, (255, 255, 235))]

PHOTOS = [  # source in docs/photos, name on the site, crop box as fractions (the laptop screen cropped off the last)
    ("bench_two_pi_digirig_loopback", "bench_2026-08-20_pi_digirig", None),
    ("bench_hackrf_mayhem_pro_clone", "bench_2026-08-22_hackrf", None),
    ("owon_scope_shared_clock_bench", "bench_2026-08-22_shared_clock", None),
    ("fractor-rf-bench", "bench_2026-08-23_first_hf", (0.0, 0.0, 0.86, 1.0)),
]


def _iso(s: str):
    import datetime as dt
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)


def _capture(results: Path, session: str, rx: str):
    """The receiver's capture, its start (UTC), its decodes entry and the CW ID's spans, s into the capture."""
    import datetime as dt
    import json
    sd = results / "active_sounding" / session
    dec = next(v for v in json.loads((sd / "decodes.json").read_text())["receivers"] if v["receiver"] == rx)
    t0 = dt.datetime.strptime(dec["capture"][:16], "%Y%m%dT%H%M%SZ")
    keyed = json.loads((sd / "manifest.json").read_text())["station_id"]["keyed"]
    ids = [((_iso(k["utc_key_on"]) - t0).total_seconds(), (_iso(k["utc_key_off"]) - t0).total_seconds())
           for k in keyed]
    return sd / rx / dec["capture"], t0, dec, ids


def _waterfall(z: np.ndarray, fs: float, span: tuple[float, float], size: tuple[int, int]):
    from PIL import Image
    from scipy.signal import stft

    seg = z[int(span[0] * fs):int(span[1] * fs)]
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
    return Image.fromarray(rgb[::-1]).resize(size, Image.LANCZOS)             # high frequency at the top


def _usb_audio(z: np.ndarray, fs: float, span: tuple[float, float], path: Path) -> float:
    from scipy.signal import resample

    a = z[int(span[0] * fs):int(span[1] * fs)]
    F = np.fft.fft(a)
    fr = np.fft.fftfreq(len(a), 1 / fs)
    F[(fr < 150) | (fr > 3300)] = 0                                            # the upper sideband
    au = resample(np.real(np.fft.ifft(F)), int(len(a) * 8000 / fs))
    au = au / np.max(np.abs(au)) * 0.89
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes((au * 32767).astype("<i2").tobytes())
    return len(au) / 8000


def clips(results: Path) -> None:
    """Every clip's waterfall and audio, and ``site/data/clips.json`` describing them."""
    import json

    sys.path.insert(0, str(ROOT / "scripts" / "site"))
    from export_site_data import _MOD, _place
    from radio.sdr_rx import read_iq_wav  # NOT scipy.io.wavfile: it reads 512 samples of a Kiwi file, silently

    from arq.phy import DEFAULT_LADDER

    (SITE / "img" / "clips").mkdir(parents=True, exist_ok=True)
    (SITE / "data" / "audio" / "clips").mkdir(parents=True, exist_ok=True)
    out = []
    for i, (cid, session, rx, img_t, clip_t) in enumerate(CLIPS):
        cap, cap_t0, dec, ids = _capture(results, session, rx)
        for t0, t1 in (img_t, clip_t):
            hit = [s for s in ids if t0 < s[1] + ID_GUARD_S and s[0] - ID_GUARD_S < t1]
            assert not hit, f"{cid}: {t0}-{t1} s touches the CW ID at {hit}"
        z, fs = read_iq_wav(str(cap))
        z, fs = np.asarray(z), float(fs)
        bursts = []
        for b in dec["blocks"]:
            on = (_iso(b["utc_key_on"]) - cap_t0).total_seconds()
            off = on + float(b["airtime_s"])
            if not b.get("bit_exact") or off <= img_t[0] or on >= img_t[1]:
                continue
            rung = int(str(b["rung"]).split("-")[0])
            assert str(b["rung"]) == str(rung), f"{cid}: a preamble variant ({b['rung']}) is not today's rung"
            p = DEFAULT_LADDER[rung]
            if p.mode == "robust":
                cfg = p.robust_config
                mod = f"{cfg.payload_m or cfg.m}-FSK"
            else:
                mod = _MOD[rung][0]
            snr = b.get("snr4k_inburst_db")
            bursts.append({"rung": rung, "mod": mod, "bps": round(float(p.info_bps)),
                           "on_s": round(max(on, img_t[0]) - img_t[0], 1), "off_s": round(min(off, img_t[1]) - img_t[0], 1),
                           "snr4k_db": None if snr is None else round(float(snr), 1)})
        assert bursts, f"{cid}: no bit-exact burst in the window"
        size = (1600, 360) if i == 0 else (1200, 300)
        _waterfall(z, fs, img_t, size).save(SITE / f"img/clips/{cid}.webp", quality=82)
        dur = _usb_audio(z, fs, clip_t, SITE / f"data/audio/clips/{cid}.wav")
        man = json.loads((results / "active_sounding" / session / "manifest.json").read_text())
        loc = next(r for r in man["receivers"] if r["label"] == rx)
        km = int(re.search(r"(\d+)km", rx).group(1)) if re.search(r"(\d+)km", rx) else None
        out.append({"id": cid, "place": _place(rx), "lat": round(float(loc["lat"]), 1), "lon": round(float(loc["lon"]), 1),
                    "date": session[:4] + "-" + session[4:6] + "-" + session[6:8],
                    "utc": cap_t0.strftime("%H:%M"),
                    "dial_khz": int(dec["capture"].split("_")[1]) / 1000, "band": "20 m",
                    "img": f"img/clips/{cid}.webp", "audio": f"data/audio/clips/{cid}.wav",
                    "img_s": round(img_t[1] - img_t[0], 1), "clip_from_s": round(clip_t[0] - img_t[0], 1),
                    "clip_s": round(dur, 2), "bursts": bursts,
                    "cw_id_s": [[round(a - img_t[0], 1), round(b - img_t[0], 1)] for a, b in ids]})
        print(f"clip {cid}: {out[-1]['place']}, rungs {[b['rung'] for b in bursts]}, {dur:.1f} s")
    (SITE / "data" / "clips.json").write_text(json.dumps(out, indent=1) + "\n")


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
        if not (args.results / "active_sounding" / CLIPS[0][1]).exists():
            print(f"no sessions under {args.results}: the clips need the git-ignored captures", file=sys.stderr)
            return 1
        clips(args.results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
