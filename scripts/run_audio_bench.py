#!/usr/bin/env python3
"""Rigorous, safety-first AUDIO-LAYER bench for two Digirigs cross-wired on one machine.

Everything the analog path must pass **before** a single modem frame — run in escalating
stages, each ruling out one failure mode, and *safe by construction*: it opens with zero
output (discovery + noise floor), drives the first tone at −34 dBFS, and ramps the level in
steps that **stop the instant the far-end input clips**, so a mis-wired or hot path is caught
quiet, never by pinning an ADC. Stages:

  0. discovery      — enumerate the two cards (no signal).
  1. noise floor    — record each input with nothing playing (no output at all).
  2. first light    — a −34 dBFS tone A→B: is the crossover connected, at the right freq?
  3. level ramp     — step the drive up, measuring the input level, STOP on clipping;
                      recommends the operating drive (input ≈ −12 dBFS, ~6 dB headroom).
  4. both legs      — tone A→B and B→A at the operating drive: crossover correct & symmetric.
  5. freq response  — sweep 300–3400 Hz: passband flatness across the modem's tone band.
  6. clock offset   — a long tone A→B, frequency measured to <1 ppm: the two cards' sample-
                      clock offset (must sit inside the modem timing tracker's ±1500 ppm).
  7. integrity      — a PN burst A→B: round-trip delay + correlation (gross distortion/dropouts).

Only after all of these are green should you run the modem self-test
(`scripts/run_digirig_selftest.py`). This tool never transmits a modem waveform.

    python scripts/run_audio_bench.py                    # auto-detect two Digirigs
    python scripts/run_audio_bench.py --dev-a 2 --dev-b 3
    python scripts/run_audio_bench.py --dry-run          # mock cable, no hardware (see format)

Wiring (docs/reference/live_operation.md §3): each Digirig audio jack is TRRS —
Tip=RIG_AFOUT (out), Ring1=RIG_AFIN (in), Ring2=PTT (leave n/c), Sleeve=GND. With the
TRRS→2×TRS breakouts, cross-connect **A.Tip(OUT) → B.Ring1(IN)** and **B.Tip(OUT) →
A.Ring1(IN)**, sleeves common. NEVER join the two OUTs (Tip↔Tip) — a plain headset splitter
does exactly that and is wrong. Keep each card's output volume low (~20–30 %) to start.
"""

from __future__ import annotations

import argparse
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from radio.soundcard import (analyze_tone, clock_offset_ppm, make_tone,
                             measure_tone_freq)

FS = 8000.0            # tone/analysis rate (card runs at device_fs; resampled transparently)
TARGET_IN_DBFS = -12.0  # aim the operating drive here (healthy, ~6 dB below clip)
RAMP = [0.02, 0.05, 0.1, 0.2, 0.3, 0.5]  # output amplitudes to step through (cap 0.5)


def _tag(ok: bool, caution: bool = False) -> str:
    return "[CAUTION]" if caution else ("[PASS]" if ok else "[FAIL]")


def _write_raw_wav(path: Path, x: np.ndarray, fs: float) -> None:
    """Write ``x`` to a mono 16-bit PCM WAV **without** any peak normalization.

    Deliberately not :func:`radio.wav.write_wav` — that AGCs the peak to −6 dBFS,
    which would erase the absolute dBFS levels this bench exists to measure. Here a
    float sample of 1.0 maps to full scale, so the file preserves the true recorded
    level (a −12 dBFS capture reads back as −12 dBFS)."""
    pcm = np.clip(np.round(np.asarray(x, float) * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(round(fs)))
        w.writeframes(pcm.tobytes())


class _WavCapturer:
    """Wraps the transport callables so every recorded RX is saved as raw WAV.

    Filenames are ``NN_kind_leg_...wav`` in call order (deterministic across a run),
    so the sequence number maps straight to the stage sequence; a manifest is printed
    at the end. Only the *recorded* side is captured (the signal the bench measures)."""

    def __init__(self, play_record, record_silence, wav_dir: Path):
        self._pr = play_record
        self._rs = record_silence
        self.dir = wav_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self._n = 0
        self.saved: list[str] = []

    def _save(self, x: np.ndarray, kind: str, leg: str) -> None:
        self._n += 1
        x = np.asarray(x, float)
        path = self.dir / f"{self._n:02d}_{kind}_{leg}_{x.size}smp_{int(FS)}Hz.wav"
        _write_raw_wav(path, x, FS)
        self.saved.append(str(path))

    def play_record(self, tx, a_to_b):
        rx = self._pr(tx, a_to_b)
        self._save(rx, "play", "A2B" if a_to_b else "B2A")
        return rx

    def record_silence(self, a_to_b, seconds):
        rx = self._rs(a_to_b, seconds)
        self._save(rx, "silence", "Bin" if a_to_b else "Ain")
        return rx


# --------------------------------------------------------------------------- #
# Stage implementations — each takes plain callables so the dry-run mock and the
# real hardware share identical logic.
#   play_record(tx, a_to_b) -> rx     (the crossover transport)
#   record_silence(a_to_b, seconds) -> rx   (record an input with NO output)
# --------------------------------------------------------------------------- #
def stage_noise_floor(record_silence):
    print("\n[1] Input noise floor (no output — zero risk)")
    out = []
    for leg, name in ((True, "card B in"), (False, "card A in")):
        x = np.asarray(record_silence(leg, 1.0), float)
        x = x - np.mean(x)
        rms = 20 * np.log10(np.sqrt(np.mean(x**2)) + 1e-12)
        pk = 20 * np.log10(np.max(np.abs(x)) + 1e-12)
        quiet = rms < -40.0
        print(f"    {_tag(quiet, caution=not quiet)} {name}: RMS {rms:+.1f} dBFS, "
              f"peak {pk:+.1f} dBFS" + ("" if quiet else "  <- high; hum/ground loop?"))
        out.append(rms)
    return all(v < -40.0 for v in out)


def _tone_leg(play_record, a_to_b, amp, tone_hz):
    rx = play_record(make_tone(tone_hz, 1.0, FS, amplitude=amp), a_to_b)
    return analyze_tone(rx, FS)


def stage_first_light(play_record, tone_hz, amp=0.02):
    print(f"\n[2] First light — {tone_hz:.0f} Hz tone A->B at "
          f"{20*np.log10(amp):+.0f} dBFS (amp {amp:.2f})")
    r = _tone_leg(play_record, True, amp, tone_hz)
    connected = abs(r.peak_hz - tone_hz) < max(5.0, 0.05 * tone_hz) and r.tone_snr_db > 10.0
    print(f"    {_tag(connected)} peak {r.peak_hz:.0f} Hz, in {r.level_dbfs:+.1f} dBFS, "
          f"tone/rest {r.tone_snr_db:+.1f} dB, clip={r.clipping}")
    if not connected:
        print("    -> no clean tone: crossover open or on the wrong conductor "
              "(A.Tip OUT must reach B.Ring1 IN). Fix wiring before continuing.")
    return connected


def stage_level_ramp(play_record, tone_hz):
    print(f"\n[3] Level ramp A->B (auto-stop on clipping); target input {TARGET_IN_DBFS:+.0f} dBFS")
    best_amp, best_gap = None, 1e9
    for amp in RAMP:
        r = _tone_leg(play_record, True, amp, tone_hz)
        print(f"    drive {20*np.log10(amp):+5.1f} dBFS (amp {amp:.2f}) -> in "
              f"{r.level_dbfs:+.1f} dBFS  tone/rest {r.tone_snr_db:+.1f} dB  clip={r.clipping}")
        if r.clipping:
            print("    [STOP] clipping — do not raise the drive further.")
            break
        gap = abs(r.level_dbfs - TARGET_IN_DBFS)
        if gap < best_gap:
            best_gap, best_amp = gap, amp
    if best_amp is not None:
        print(f"    {_tag(True)} recommended operating drive: amp {best_amp:.2f} "
              f"({20*np.log10(best_amp):+.1f} dBFS out)")
    else:
        print(f"    {_tag(False)} clipped even at the lowest drive — turn the card's "
              "output volume DOWN in the OS mixer.")
    return best_amp


def stage_both_legs(play_record, amp, tone_hz):
    print(f"\n[4] Both crossover legs at the operating drive (amp {amp:.2f})")
    ra = _tone_leg(play_record, True, amp, tone_hz)
    rb = _tone_leg(play_record, False, amp, tone_hz)
    okab = abs(ra.peak_hz - tone_hz) < 5 and ra.tone_snr_db > 10 and not ra.clipping
    okba = abs(rb.peak_hz - tone_hz) < 5 and rb.tone_snr_db > 10 and not rb.clipping
    print(f"    {_tag(okab)} A->B: in {ra.level_dbfs:+.1f} dBFS, tone/rest {ra.tone_snr_db:+.1f} dB")
    print(f"    {_tag(okba)} B->A: in {rb.level_dbfs:+.1f} dBFS, tone/rest {rb.tone_snr_db:+.1f} dB")
    sym = abs(ra.level_dbfs - rb.level_dbfs) < 6.0
    print(f"    {_tag(sym, caution=not sym)} legs within "
          f"{abs(ra.level_dbfs-rb.level_dbfs):.1f} dB of each other")
    return okab and okba


def stage_freq_response(play_record, amp):
    print(f"\n[5] Frequency response A->B, {int(20*np.log10(amp)):+d} dBFS drive "
          "(modem tone band ~400–2800 Hz)")
    freqs = [300, 500, 800, 1200, 1500, 2000, 2500, 3000, 3400]
    levels = []
    for f in freqs:
        r = _tone_leg(play_record, True, amp, f)
        levels.append(r.level_dbfs)
    ref = levels[freqs.index(1500)]
    for f, lv in zip(freqs, levels):
        rel = lv - ref
        bar = "#" * max(0, int(20 + rel))  # crude visual around the 1500 Hz reference
        print(f"    {f:>5} Hz: {lv:+6.1f} dBFS ({rel:+5.1f} dB) {bar}")
    band = [lv for f, lv in zip(freqs, levels) if 400 <= f <= 2800]
    ripple = max(band) - min(band)
    flat = ripple < 6.0
    print(f"    {_tag(flat, caution=not flat)} passband ripple {ripple:.1f} dB across "
          "400–2800 Hz" + ("" if flat else "  <- a notch/rolloff here; check levels/cable"))
    return flat


def stage_clock_offset(play_record, amp, tone_hz, seconds=5.0):
    print(f"\n[6] Sample-clock offset (two independent card clocks), {seconds:.0f}s tone")
    rx = play_record(make_tone(tone_hz, seconds, FS, amplitude=amp), True)
    # Guard: the ppm is only meaningful if the tone is actually present — a dead/silent
    # path fits a ~0 Hz slope and would read a spurious ~0 ppm.
    present = analyze_tone(rx, FS)
    if present.tone_snr_db < 10.0:
        print(f"    {_tag(False)} no tone in the capture (tone/rest {present.tone_snr_db:+.1f} "
              "dB) — can't measure clock offset; fix the path first.")
        return False
    meas = measure_tone_freq(rx, FS, approx_hz=tone_hz)
    ppm = clock_offset_ppm(tone_hz, meas)
    ok = abs(ppm) < 1500.0
    print(f"    {_tag(ok)} sent {tone_hz:.1f} Hz -> measured {meas:.3f} Hz -> "
          f"{ppm:+.1f} ppm  (modem tracks to ±1500 ppm)")
    if not ok:
        print("    -> beyond the tracker's range; unusual for two USB cards — recheck the capture.")
    return ok


def stage_integrity(play_record, amp, seconds=1.0):
    print("\n[7] Path integrity — PN burst A->B (delay + correlation)")
    rng = np.random.default_rng(11)
    # A full-band PN signal overshoots ~1.1x when resampled 8k->48k for the DAC, so cap
    # its amplitude below the sine-calibrated drive to keep the played signal off the rail
    # (the level ramp is calibrated with a pure sine, which does not overshoot).
    pn_amp = min(amp, 0.4)
    pn = pn_amp * np.sign(rng.standard_normal(int(seconds * FS)))
    rx = np.asarray(play_record(pn, True), float)
    rx = rx - np.mean(rx)
    n = min(len(pn), len(rx))
    xc = np.correlate(rx[:n] / (np.std(rx[:n]) + 1e-12),
                      pn[:n] / (np.std(pn) + 1e-12), mode="full") / n
    lag = int(np.argmax(np.abs(xc))) - (n - 1)
    peak = float(np.max(np.abs(xc)))
    ok = peak > 0.3
    print(f"    {_tag(ok)} peak correlation {peak:.2f} at lag {lag} samples "
          f"({lag / FS * 1e3:+.1f} ms)" + ("" if ok else "  <- weak; distortion/dropouts?"))
    return ok


# --------------------------------------------------------------------------- #
def _mock_transports(ppm=180.0, atten=0.5, noise=3e-3, clip_at=0.85):
    """A realistic mock cable for --dry-run: attenuation + noise + a small clock offset
    + a gentle HF rolloff + hard clipping past ``clip_at`` (so the ramp stage stops)."""
    def play_record(tx, a_to_b):
        tx = np.asarray(tx, float)
        n = tx.size
        # clock offset: resample by (1+ppm) via fractional index interpolation
        idx = np.arange(n) * (1.0 + ppm / 1e6)
        y = np.interp(idx, np.arange(n), tx)
        # gentle 1-pole HF rolloff (passband tilt for the freq-response stage)
        b = 0.15
        y = np.concatenate([[y[0]], y[1:] * (1 - b) + y[:-1] * b])
        rng = np.random.default_rng(2 if a_to_b else 3)
        out = atten * y + noise * rng.standard_normal(n)
        return np.clip(out, -clip_at, clip_at)  # far-end clips if driven too hard

    def record_silence(a_to_b, seconds):
        rng = np.random.default_rng(5 if a_to_b else 6)
        return noise * rng.standard_normal(int(seconds * FS))
    return play_record, record_silence


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dev-a", default=None, help="card A device index/name")
    ap.add_argument("--dev-b", default=None, help="card B device index/name")
    ap.add_argument("--name", default="digirig", help="auto-detect substring")
    ap.add_argument("--device-fs", type=float, default=48000.0, help="card native rate")
    ap.add_argument("--tone-hz", type=float, default=1500.0)
    ap.add_argument("--dry-run", action="store_true", help="mock cable; no hardware")
    ap.add_argument("--wav-dir", default=None,
                    help="save every recorded RX as raw (un-normalized) 16-bit WAV here")
    ap.add_argument("--first-amp", type=float, default=0.02,
                    help="first-light probe amplitude (raise on a heavily padded path, "
                         "e.g. two Digirigs cross-wired, where -34 dBFS is too quiet to "
                         "clear the noise/interferers; default 0.02 = -34 dBFS)")
    args = ap.parse_args(argv)

    print("=" * 66)
    print("AUDIO-LAYER BENCH — two Digirigs, safety-first, pre-modem")
    print("=" * 66)

    link = None
    if args.dry_run:
        play_record, record_silence = _mock_transports()
        print("[0] Discovery: DRY RUN (mock cable, no hardware)")
    else:
        from radio.hardware import TwoCardLink, find_devices

        a, b = args.dev_a, args.dev_b
        if a is None or b is None:
            found = find_devices(args.name)
            if len(found) < 2:
                print(f"[0] {_tag(False)} found {found} — need two '{args.name}' input "
                      "devices. List them: python -m sounddevice, "
                      "then pass --dev-a/--dev-b.")
                return 2
            a, b = found[0][0], found[1][0]
            if a == b:
                print(f"[0] {_tag(False)} auto-detect resolved both cards to the same "
                      f"device index {a} — the crossover needs two distinct cards. "
                      "Pass --dev-a/--dev-b explicitly.")
                return 2
            print(f"[0] Discovery: A={found[0]}  B={found[1]}")
            print("    (confirm these are two DIFFERENT physical Digirigs — identical "
                  "cards share a name, so verify the indices, not the label.)")
        a = int(a) if str(a).isdigit() else a
        b = int(b) if str(b).isdigit() else b
        # Persistent full-duplex streams (opened once, reused) — avoids the per-burst
        # stream churn that stalls a Digirig's USB output codec. See TwoCardLink.
        link = TwoCardLink(a, b, fs=FS, device_fs=args.device_fs)
        play_record = link.play_record
        record_silence = link.record_silence

    cap = None
    if args.wav_dir:
        cap = _WavCapturer(play_record, record_silence, Path(args.wav_dir))
        play_record, record_silence = cap.play_record, cap.record_silence
        print(f"[0] Capturing every recorded RX as raw WAV -> {cap.dir}")

    def _manifest():
        if cap and cap.saved:
            print(f"\n{len(cap.saved)} raw WAV capture(s) written to {cap.dir}:")
            for p in cap.saved:
                print(f"    {Path(p).name}")

    try:
        tone = args.tone_hz
        results = {}
        results["noise floor"] = stage_noise_floor(record_silence)
        if not stage_first_light(play_record, tone, args.first_amp):
            print("\nStopping: fix the crossover wiring, then re-run.")
            _manifest()
            return 1
        amp = stage_level_ramp(play_record, tone)
        if amp is None:
            _manifest()
            return 1
        results["both legs"] = stage_both_legs(play_record, amp, tone)
        results["freq response"] = stage_freq_response(play_record, amp)
        results["clock offset"] = stage_clock_offset(play_record, amp, tone)
        results["integrity"] = stage_integrity(play_record, amp)

        print("\n" + "=" * 66)
        ok = all(results.values())
        for k, v in results.items():
            print(f"  {_tag(v)} {k}")
        print("=" * 66)
        print("AUDIO PATH GOOD — proceed to the modem self-test "
              "(run_digirig_selftest.py)." if ok else
              "AUDIO PATH has issues above — resolve before any modem frame.")
        _manifest()
        return 0 if ok else 1
    finally:
        if link is not None:
            link.close()


if __name__ == "__main__":
    raise SystemExit(main())
