#!/usr/bin/env python3
"""Store-and-forward HF channel emulator on the HackRF bench.

The static 915 MHz bench cannot make multipath/Doppler/fading (room delays are ns,
unresolvable at 2400 baud). This turns the spare HackRF into a *channel emulator* so we
can put a controlled, repeatable CCIR/Watterson channel into the real-RF path — the rung
between the flat bench and the real ionosphere (Monkey #2).

Half-duplex constraint: a HackRF can't RX and TX at once, so this is STORE-AND-FORWARD
(frame-by-frame), not a live in-line emulator:

    HackRF A (clone)  --RF-->  HackRF B (Pro) = EMULATOR                 listener
      TX modem frame            RX+capture (hop 1)                       (RTL-SDR or
                                apply Watterson/CCIR channel (software)   HackRF A)
                                re-TX the distorted signal  --RF-->       RX + decode

The channel itself is our validated `channel_sim` (Watterson), applied to the analytic
(complex) passband audio — the standard bandpass-channel-via-analytic-signal method — so
the delays (ms) and Doppler (Hz) are physical. What the emulator adds over the offline
"fade-the-captures" probe: the channel-distorted signal is actually *radiated* to an
*independent* receiver (a real TX-radio -> channel -> RX-radio path over hardware).

`--dry-run` runs the whole channel-insertion + decode pipeline in software (no hardware),
so the logic is validated before the bench is available; the hardware path reuses the SAME
`apply_channel` core. Run the hardware path when the bench is back (see project_tracker.md).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import hilbert, resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from channel_sim import get_profile  # noqa: E402
from channel_sim.watterson import WattersonChannel  # noqa: E402
from arq.frame import Frame, FrameType  # noqa: E402
from modem.turbo_qam import build_qam_link, QAMTurboConfig  # noqa: E402
from modem.otalink import OTALink, OTALinkConfig  # noqa: E402
from modem.passband import PassbandModem  # noqa: E402
from radio.hackrf_iq import complex_to_iq_bytes, iq_to_audio  # noqa: E402
from radio.soundcard import inject_snr4k  # noqa: E402

IQR = 2_000_000
IF = 4000.0
PILOT = 200_000.0
MINI = "user@192.0.2.31"
BP = "/opt/homebrew/bin"


# --------------------------------------------------------------------------- #
# The core: insert a CCIR/Watterson channel into a real passband audio burst.
# Used identically by --dry-run and the hardware store-and-forward path.
# --------------------------------------------------------------------------- #
def apply_channel(audio: np.ndarray, audio_fs: float, profile_name: str,
                  snr4k_db: float, sps: int, seed: int) -> np.ndarray:
    """Real passband audio -> faded (Watterson) + AWGN real audio.

    The complex fading channel acts on the analytic signal (bandpass channel via the
    analytic representation); the real part is the channel-distorted passband. Delays
    (ms) and Doppler (Hz) are physical, applied at ``audio_fs``.
    """
    P = get_profile(profile_name)
    an = hilbert(np.asarray(audio, dtype=float))
    faded = WattersonChannel(P, fs=audio_fs, rng=np.random.default_rng(seed)).apply(an)
    dist = np.real(faded)
    noisy, _ = inject_snr4k(dist, audio_fs, float(snr4k_db), sps=sps, seed=seed + 1)
    return noisy


# --------------------------------------------------------------------------- #
# Modes (the endpoints' waveforms): coherent turbo via build_qam_link. Each returns
# (ota, audio_fs, sps). (A floor-family mode lived here until the family was deleted, 2026-10-11.)
# --------------------------------------------------------------------------- #
def build_mode(name: str):
    cst = name  # "bpsk" / "qpsk" / "8psk" / "16qam"
    ota = OTALink(build_qam_link(QAMTurboConfig(constellation=cst, code_rate="1/2")),
                  PassbandModem(), OTALinkConfig(ls=16, m=16))
    return ota, 48000.0, 20


def _tx(ota, msg):
    """message bits -> (real passband audio, meta)."""
    audio, meta = ota.transmit(msg)
    return np.asarray(audio, dtype=float), meta


def _rx(ota, audio, meta, msg):
    """faded audio -> (payload bytes or None, decoded ok vs msg)."""
    res, _info = ota.receive(audio, meta, true_message=msg)
    mb = res.message_bits
    g = Frame.from_bits(mb)
    return (g.payload if g else None), (np.array_equal(mb, msg))


# --------------------------------------------------------------------------- #
def dry_run(modes, profiles, snr_db):
    print(f"=== DRY RUN — channel-insertion + decode in software (SNR@4k {snr_db:+.1f} dB) ===")
    print("(validates the exact apply_channel + decode the hardware path uses)\n")
    print(f"{'mode':6s} | " + " | ".join(f"{p:9s}" for p in profiles))
    for mname in modes:
        ota, afs, sps = build_mode(mname)
        msg = Frame(type=FrameType.DATA, seq=1, payload=b"CQ DE FRACTOR").to_bits(972)
        audio, meta = _tx(ota, msg)
        audio = np.concatenate([np.zeros(int(0.05 * afs)), audio])  # leading guard for acq
        cells = []
        for prof in profiles:
            faded = apply_channel(audio, afs, prof, snr_db, sps, seed=7)
            try:
                _payload, ok = _rx(ota, faded, meta, msg)
            except Exception:
                ok = False
            cells.append(" OK  " if ok else "FAIL ")
        print(f"{mname:6s} | " + " | ".join(f"{c:9s}" for c in cells))
    print("\nDry run validates the emulator software. Hardware store-and-forward run is a"
          "\nTODO (bench access needed) — see docs/archive/project_tracker.md.")


# --------------------------------------------------------------------------- #
# Hardware store-and-forward path (run on the bench). Wired from the proven t6/t7/t11
# orchestration; the channel insertion is the SAME apply_channel validated in --dry-run.
# NOTE: built while the bench was unavailable — untested end-to-end; expect to tune the
# onset windowing / capture lengths (and, for --listener rtl, the rtl_sdr path) on the
# first hardware run. The channel core is already validated by --dry-run.
# --------------------------------------------------------------------------- #
DN = subprocess.DEVNULL


def _audio_to_iq(audio, audio_fs):
    """Real passband audio -> HackRF IQ frame: resample to 2 Msps, shift to IF, prepend
    the +200 kHz coarse-CFO pilot (same convention as the rest of the bench)."""
    from math import gcd
    up = 2_000_000 // gcd(2_000_000, int(audio_fs))
    dn = int(audio_fs) // gcd(2_000_000, int(audio_fs))
    u = resample_poly(np.asarray(audio, float), up, dn)
    fz = u * np.exp(2j * np.pi * IF * np.arange(u.size) / IQR)
    fz = fz / (np.max(np.abs(fz)) + 1e-12) * 0.4
    pil = 0.4 * np.exp(2j * np.pi * PILOT * np.arange(int(0.3 * IQR)) / IQR)
    return np.concatenate([pil, fz]), audio.size / audio_fs


def _fly(iq_frame, tx, ncap_s):
    """TX ``iq_frame`` (50%-duty loop) on ``tx`` in {'clone','pro'}; capture on the other
    unit; return the coarse-CFO-corrected complex baseband (pulled to the local machine)."""
    open("/tmp/emu_dc.iq", "wb").write(
        complex_to_iq_bytes(np.concatenate([iq_frame, np.zeros(iq_frame.size, complex)])))
    T = "hackrf_transfer -t /tmp/emu_dc.iq -R -f 915000000 -s 2000000 -x 40 -a 0"
    R = f"hackrf_transfer -r /tmp/emu_rx.iq -f 915000000 -s 2000000 -l 32 -g 24 -a 0 -n {int(ncap_s*IQR)}"
    Rw = "hackrf_transfer -r /tmp/j.iq -f 915000000 -s 2000000 -l 32 -g 24 -a 0 -n 3000000"
    subprocess.run(["pkill", "-f", "hackrf_transfer -t"], stdout=DN, stderr=DN)
    subprocess.run(["ssh", "-o", "BatchMode=yes", MINI, "pkill -f 'hackrf_transfer -t'"], stdout=DN, stderr=DN)
    time.sleep(0.4)
    if tx == "clone":  # clone(local) TX -> pro(remote) RX
        subprocess.run(["scp", "-q", "/tmp/emu_dc.iq", f"{MINI}:/tmp/emu_dc.iq"], stdout=DN, stderr=DN)
        p = subprocess.Popen(T.split(), stdout=DN, stderr=DN); time.sleep(1.3)
        subprocess.run(["ssh", "-o", "BatchMode=yes", MINI, f"{BP}/{Rw}"], stdout=DN, stderr=DN)
        subprocess.run(["ssh", "-o", "BatchMode=yes", MINI, f"{BP}/{R}"], stdout=DN, stderr=DN)
        subprocess.run(["pkill", "-INT", "-f", "hackrf_transfer -t"], stdout=DN, stderr=DN); time.sleep(0.2)
        subprocess.run(["pkill", "-9", "-f", "hackrf_transfer -t"], stdout=DN, stderr=DN)
        try: p.wait(timeout=3)
        except Exception: p.kill()
        subprocess.run(["scp", "-q", f"{MINI}:/tmp/emu_rx.iq", "/tmp/emu_rx.iq"], stdout=DN, stderr=DN)
    else:  # pro(remote) TX -> clone(local) RX
        subprocess.run(["ssh", "-o", "BatchMode=yes", MINI,
                        f"{BP}/hackrf_transfer -t /tmp/emu_dc.iq -R -f 915000000 -s 2000000 -x 40 -a 0"],
                       stdout=DN, stderr=DN)  # note: launch async on the remote in practice
        time.sleep(1.3)
        subprocess.run(Rw.split(), stdout=DN, stderr=DN)
        subprocess.run(R.split(), stdout=DN, stderr=DN)
        subprocess.run(["ssh", "-o", "BatchMode=yes", MINI, "pkill -INT -f 'hackrf_transfer -t'"], stdout=DN, stderr=DN)
    r = np.fromfile("/tmp/emu_rx.iq", dtype=np.int8); r = r[:len(r) // 2 * 2]
    z = (r[0::2] + 1j * r[1::2]).astype(complex)
    Z = np.abs(np.fft.fft(z)); f = np.fft.fftfreq(z.size, 1 / IQR); m = np.abs(f - PILOT) < 8000
    k = int(np.argmax(np.where(m, Z, 0))); cfo = float(f[k] - PILOT)
    return z * np.exp(-2j * np.pi * cfo * np.arange(z.size) / IQR)


def _extract(zc, audio_fs, dur_s):
    """coarse-CFO-corrected baseband -> one frame's real audio (onset-windowed)."""
    bb = zc * np.exp(-2j * np.pi * IF * np.arange(zc.size) / IQR)
    win = int(0.02 * IQR); c = np.cumsum(np.abs(bb) ** 2); lp = (c[win:] - c[:-win]) / win
    onsets = np.where(np.diff((lp > 0.3 * lp.max()).astype(int)) == 1)[0]
    for onset in onsets[:8]:
        s0 = onset + int(0.30 * IQR); s1 = s0 + int((dur_s + 0.6) * IQR)
        if s1 <= zc.size:
            return iq_to_audio(complex_to_iq_bytes(zc[s0:s1]), IQR, audio_fs, IF)
    return None


def hardware_run(mode, profile, snr_db, listener):
    """A(clone) TX modem -> B(pro) capture -> apply channel -> B re-TX -> listener RX -> decode."""
    ota, afs, sps = build_mode(mode)
    msg = Frame(type=FrameType.DATA, seq=1, payload=b"CQ DE FRACTOR").to_bits(972)
    audio, meta = _tx(ota, msg)
    iq, dur = _audio_to_iq(audio, afs)
    print(f"[hop1] {mode} frame -> A(clone) TX -> B(pro) capture ...", flush=True)
    zc1 = _fly(iq, tx="clone", ncap_s=max(8.0, 2.2 * dur + 4))
    b_audio = _extract(zc1, afs, dur)
    if b_audio is None:
        print("hop1: no frame captured at B"); return 1
    print(f"[chan] apply '{profile}' Watterson channel + AWGN @ {snr_db:+.0f} dB", flush=True)
    dist = apply_channel(b_audio, afs, profile, snr_db, sps, seed=11)
    iq2, dur2 = _audio_to_iq(dist, afs)
    print(f"[hop2] distorted frame -> B(pro) re-TX -> {listener} RX ...", flush=True)
    zc2 = _fly(iq2, tx="pro", ncap_s=max(8.0, 2.2 * dur2 + 4))  # listener=clone (local RX)
    rx_audio = _extract(zc2, afs, dur2)
    if rx_audio is None:
        print("hop2: no frame captured at the listener"); return 1
    payload, ok = _rx(ota, rx_audio, meta, msg)
    print(f"\n=== EMULATED-CHANNEL DECODE ({mode} through '{profile}') ===")
    print(f"payload={payload}  {'*** DECODED THROUGH EMULATED CHANNEL ***' if ok else 'FAIL'}")
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="software-only validation (no hardware)")
    ap.add_argument("--modes", default="bpsk,qpsk", help="comma list: bpsk,qpsk,8psk,16qam")
    ap.add_argument("--profiles", default="good,moderate,poor,flutter",
                    help="comma list of CCIR profiles")
    ap.add_argument("--snr", type=float, default=10.0, help="SNR@4k in dB")
    ap.add_argument("--listener", choices=["clone", "rtl"], default="clone",
                    help="final receiver for the hardware path")
    args = ap.parse_args(argv)
    modes = [m.strip() for m in args.modes.split(",")]
    profiles = [p.strip() for p in args.profiles.split(",")]
    if args.dry_run:
        dry_run(modes, profiles, args.snr)
        return 0
    # Hardware store-and-forward run (needs the bench). One mode × one profile per run.
    print("Hardware store-and-forward channel-emulator run (A=clone TX, B=Pro emulator, "
          f"listener={args.listener}).")
    if args.listener == "rtl":
        print("NOTE: --listener rtl (NESDR via rtl_sdr) not wired yet; using clone as listener.")
    return hardware_run(modes[0], profiles[0], args.snr, "clone")


if __name__ == "__main__":
    sys.exit(main())
