#!/usr/bin/env python3
"""Turn an active-sounding session's recordings into the channel — PRD §7.3.

The other half of `scripts/run_active_sounding.py`. That script keys a costed
plan and writes a UTC manifest; this one reads the manifest, finds each keyed
block inside each receiver's recording, and extracts what the passive leg
structurally could not reach:

* **delay spread**, against a measured single-path floor (~257 µs for this
  waveform) — the quantity that decides whether the rate controller's
  off-surface ceiling protects the link or costs up to 2x
  (`docs/bench_results/measured_surface_2026-09-19.md`).
* **per-tap** Doppler spread and shift, and so **differential Doppler** — two
  hops arriving with different shifts fit no single CFO correction, and a
  carrier cannot see it because a carrier is one unresolved tap.
* the scattering function ``S(τ, ν)``.
* the **per-rung decode result from the same samples** — every transmitted frame
  was a decode trial at a known rung, and the payload is ours, so success is
  bit-exactness rather than plausibility.

    python3 scripts/extract_sounding_channel.py results/active_sounding/<stamp>

**Without radios**, the whole pipeline is exercised by
`modem/tests/test_wideband_channel.py`, which synthesises a KiwiSDR-like
recording from our own transmitted audio — delayed, frequency-shifted, faded and
buried in noise — and requires a channel it built to come back out.

**Gate on the correlation peak.** A session keyed into a dead band, or a receiver
that dropped, must not yield a confident channel estimate of its own noise.
Every block below `MIN_CORRELATION` is reported and excluded, the same stance the
passive leg's controls take (`sounding_campaign_2026-09-18.md`).
"""
from __future__ import annotations

import argparse
import os
import json
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arq.phy import RungLink  # noqa: E402
from modem.passband import PassbandModem  # noqa: E402
from modem.spectrum import occupied_bandwidth  # noqa: E402
from modem.wideband_channel import (  # noqa: E402
    align_known_signal,
    measure_wideband_channel,
    symbols_from_recording,
    to_complex_baseband,
)
from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402
from radio.sdr_rx import read_iq_wav  # noqa: E402
from run_active_sounding import (  # noqa: E402
    decode_repeats, frame_bits, render_repeats,
)

AUDIO_FS = 48000.0
CARRIER_HZ = 1500.0
#: Follows the shipped waveform: this module builds a REFERENCE TRANSMITTER
#: (`PassbandModem(symbol_rate=SYMBOL_RATE)`) and correlates real recordings against it,
#: so a stale rate here does not bias a number — it fails to align at all, and every
#: channel measurement taken from a real capture is then wrong.
SYMBOL_RATE = SHIPPED_SYMBOL_RATE

#: IQ rate to resample every recording onto. `symbols_from_recording` requires an
#: integer samples-per-symbol, and 12 kHz gives one at both the shipped 2000 Bd
#: (6 sps) and the retired 2400 Bd (5 sps); the receivers actually deliver 11999 Hz,
#: so this is a resample and not a relabelling.
WORK_FS = 12000.0

#: Normalised correlation below which the alignment is not trustworthy and the
#: block is excluded. Measured on synthetic recordings: a clean copy scores near
#: 1.0, a 30 dB one above 0.3, and pure noise below 0.2.
MIN_CORRELATION = 0.25

#: Taps to solve for. 12 spans 4.6 ms at 2400 Bd — past the 2 ms CCIR `poor`
#: figure and past PACTOR-4's 8.8 ms claim at the T/2 geometry, while staying
#: well inside a 64-symbol window's conditioning.
DEFAULT_TAPS = 12


def resample_to_work_rate(iq: np.ndarray, fs: float) -> np.ndarray:
    """Receiver IQ -> exactly `WORK_FS`, so the symbol grid is an integer."""
    if abs(fs - WORK_FS) < 1e-6:
        return np.asarray(iq, dtype=complex)
    ratio = Fraction(WORK_FS / fs).limit_denominator(20000)
    return resample_poly(np.asarray(iq, dtype=complex),
                         ratio.numerator, ratio.denominator)


def waveform_carrier_hz(audio: np.ndarray, fs: float) -> float:
    """Where this rung's audio actually sits, measured from the waveform itself.

    `CARRIER_HZ` is 1500 Hz and that is true only of the coherent rungs. The
    robust crawl rungs are centred near **300 Hz** and occupy ~240-1000 Hz, so
    mixing them down by 1500 puts the signal 1200 Hz from where the reference
    looks for it and the burst reads as absent however strongly it arrived.

    Measured rather than tabulated, so a rung whose modulation moves cannot
    silently break this again: the power-weighted centroid of the rendered
    burst, which is what the transmitter will actually put on the air.
    """
    a = np.asarray(audio, dtype=float)
    w = a * np.hanning(a.size)
    P = np.abs(np.fft.rfft(w)) ** 2
    f = np.fft.rfftfreq(a.size, 1.0 / fs)
    tot = P.sum()
    return float(CARRIER_HZ if tot <= 0 else (f * P).sum() / tot)


def reference_baseband(audio: np.ndarray, fs: float = AUDIO_FS,
                       bw_hz: float | None = None,
                       carrier_hz: float | None = None) -> np.ndarray:
    """Our transmitted audio, as it appears in a receiver's IQ.

    An SSB transmission whose audio carrier is at `CARRIER_HZ` lands that far
    above the receiver's dial, so the known reference is the complex envelope
    put back at +`CARRIER_HZ`. Building the reference the same way the recording
    is made is what lets the two be correlated directly.

    `fs` is the rung's **own** audio rate and must be passed. The coherent rungs
    render at 48 kHz but the robust crawl rungs render at **4 kHz**, and this
    function used to assume 48 kHz for everything: it built the reference for a
    crawl rung from a 12x wrong rate and decimated by 4 instead of resampling
    up by 3, so the correlation was against a waveform that was never
    transmitted. A crawl burst then reads as absent no matter how strongly it
    arrived — the same rate assumption that silently muted the transmitter
    (`run_active_sounding.build_audio`), on the receive side.
    """
    fc = waveform_carrier_hz(audio, fs) if carrier_hz is None else float(carrier_hz)
    bw = (SYMBOL_RATE * 1.35 * 1.1) if bw_hz is None else bw_hz
    bw = min(bw, 0.45 * fs)           # a 4 kHz rung cannot carry a 3.6 kHz window
    bb = to_complex_baseband(audio, fs, fc, bw_hz=bw)
    bb = resample_to_work_rate(bb, fs)
    t = np.arange(bb.size) / WORK_FS
    # Put it back at the offset the receiver will see it at: our SSB emission
    # lands `fc` above the dial, not `CARRIER_HZ` above it.
    return bb * np.exp(2j * np.pi * fc * t)


#: The receive passband a station's rig applies before its sound card: an SSB filter, ~100-3000 Hz
#: of audio, i.e. +100...+3000 Hz in a receiver's IQ (USB above the dial). A KiwiSDR or AirSpy IQ
#: capture spans +-6 kHz; without this a neighbour outside every rung's band but inside the capture
#: reached the receiver, and the coherent gap-method SNR -- whose signal side is broadband -- read it
#: as ours: +34 dB on a frame at the noise floor (T-sd, `sounding_snr_passband_2026-10-11.md`).
RX_PASSBAND_HZ: tuple[float, float] = (100.0, 3000.0)
#: Raised-cosine transition at each passband edge, so the mask does not ring.
RX_PASSBAND_TAPER_HZ = 50.0


def rx_passband(seg: np.ndarray, fs: float = None,
                band: tuple[float, float] = RX_PASSBAND_HZ,
                taper_hz: float = RX_PASSBAND_TAPER_HZ) -> np.ndarray:
    """Keep only the rig's receive passband of a complex IQ segment (a zero-phase FFT mask)."""
    fs = WORK_FS if fs is None else float(fs)
    seg = np.asarray(seg)
    if seg.size == 0:
        return seg
    f = np.fft.fftfreq(seg.size, d=1.0 / fs)
    lo, hi = band
    mask = np.zeros(seg.size)
    inside = (f >= lo + taper_hz) & (f <= hi - taper_hz)
    mask[inside] = 1.0
    for edge, sign in ((lo, 1.0), (hi, -1.0)):
        x = (f - edge) * sign / taper_hz            # 0 at the edge, 1 a taper inside it
        ramp = (x > 0.0) & (x < 1.0)
        mask[ramp] = 0.5 - 0.5 * np.cos(np.pi * x[ramp])
    return np.fft.ifft(np.fft.fft(seg) * mask)


def recording_to_audio(rec: np.ndarray, lag: int, cfo_hz: float,
                       n_samples: int, fs: float = AUDIO_FS,
                       carrier_hz: float | None = None, passband: bool = True) -> np.ndarray:
    """A receiver's IQ -> real audio the ladder's own receiver can decode.

    The inverse of how the recording was made: de-rotate the CFO, resample to
    the **rung's own** audio rate and take the real part at the **rung's own**
    carrier. Decoding through `RungLink` rather than a hand-rolled demodulator
    is the consolidation rule — a rung index goes in and a link comes out
    (CLAUDE.md).

    `fs` and `carrier_hz` must come from the rung, not from this module's
    constants. Both defaults are true only of the coherent rungs: the crawl
    rungs run at 4 kHz centred near 300 Hz, and handing their samples to a
    receiver as 48 kHz at 1500 Hz is a 12x time-scale error on top of a 1200 Hz
    frequency error — which `arq.phy.RungLink.receive_burst` is documented to
    raise on rather than decode as silence.
    """
    fc = CARRIER_HZ if carrier_hz is None else float(carrier_hz)
    seg = rec[lag:lag + n_samples]
    # ``passband=False`` (or RX_PASSBAND=0 for a whole run, the pre-2026-10-11 A/B arm) skips the
    # rig filter; `decode_sounding_session.decode_block` tries it only where the filtered window
    # did not decode every frame.
    if passband and os.environ.get("RX_PASSBAND", "1") != "0":
        seg = rx_passband(seg)
    t = np.arange(seg.size) / WORK_FS
    seg = seg * np.exp(-2j * np.pi * (fc + cfo_hz) * t)
    ratio = Fraction(fs / WORK_FS).limit_denominator(20000)
    seg = resample_poly(seg, ratio.numerator, ratio.denominator)
    ta = np.arange(seg.size) / fs
    return np.real(seg * np.exp(2j * np.pi * fc * ta))


def out_of_band_excess(audio: np.ndarray, tx_spectrum: dict | None) -> dict:
    """How much wider we arrived than we left — the PA's contribution (PRD §9.4).

    The fan-out **is** the out-of-band detector. `run_active_sounding` records
    the occupied bandwidth of the audio it generated; measuring the same
    quantity on the received copy and differencing gives the excess the
    transmitter added, with no spectrum analyser involved.

    **Read it only on a strong capture.** Noise raises the floor across the whole
    band, so every convention widens as SNR falls and a weak receiver will report
    splatter that is its own noise. The correlation figure beside this is the
    gate; compare the *strongest* receiver, not the average of them.
    """
    if not tx_spectrum:
        return {}
    rx = occupied_bandwidth(audio, AUDIO_FS)
    out = {"rx_bw26_hz": round(rx["bw26_hz"], 1),
           "rx_bw99_hz": round(rx["bw99_hz"], 1)}
    tx26 = tx_spectrum.get("bw26_hz")
    if tx26:
        out["tx_bw26_hz"] = tx26
        out["bw26_excess_hz"] = round(rx["bw26_hz"] - tx26, 1)
    return out


#: Payload indices for the wrong-payload control. Spread out so no two decoys
#: share structure by being adjacent in whatever sequence `frame_bits` walks.
DECOY_INDICES = (37, 101, 211, 307, 419, 523, 631, 743, 859, 967)

#: Sigma above the decoy distribution at which a burst counts as PRESENT even
#: though its correlation is too low to extract a channel from.
PRESENCE_SIGMA = 6.0


def decoy_correlations(rec: np.ndarray, block: dict, link, n_decoys: int):
    """Correlate payloads of the same rung and length that were **never sent**.

    **Why this is the evidence standard here, not a threshold.** On 2026-09-21
    the rung-v4-2 burst at daegu (1100 km) correlated 0.126 against a
    `MIN_CORRELATION` of 0.25, so it was reported `no_signal` -- "the
    transmission is not in this recording". It was. Ten decoys of the same rung
    and length scored 0.038-0.047, putting the true payload **30.7 sd** above
    them, with its peak 50 ms from the manifest's key-on time. A fixed threshold
    cannot tell a weak reception from an absent one; a control can.

    The decoys typically peak at the **same instant** as the true payload, and
    that is the point: they measure how well the waveform's shared *structure*
    fits, so whatever the true payload scores above them is what its own bits
    contributed.
    """
    rung = int(block["rung"])
    reps = int(block["repeats"])
    out = []
    for off in DECOY_INDICES[:n_decoys]:
        msgs = [frame_bits(rung, link.k, off + j) for j in range(reps)]
        ref = reference_baseband(render_repeats(link, msgs), float(link.fs))
        if rec.size < ref.size:
            continue
        _lag, _cfo, p = align_known_signal(rec, ref, WORK_FS)
        out.append(float(p))
    return np.array(out, dtype=float)


def decode_by_own_acquisition(rec: np.ndarray, link: RungLink, rung_fc: float,
                              n_frames: int, msgs: list) -> dict:
    """Decode a block WITHOUT trusting the correlator's lag. The receiver is the gate.

    ``align_known_signal`` integrates coherently across the whole reference, and on this
    ladder's long bursts that is fragile: a rung-19 block at **+30 dB with no frequency
    offset at all** correlates 0.106 and lands its peak on the wrong sample, while the same
    recording decodes BIT-EXACT through the rung's own acquisition. Rung 4 at one repeat
    scores 0.9995 under identical conditions, so this is a property of the burst length and
    the waveform, not of the signal's strength.

    That matters because the correlation figure used to gate the decode: a block below
    ``MIN_CORRELATION`` was reported ``no_signal`` and never decoded. CLAUDE.md has the rule
    from the 2026-09-21 flight — *"The receiver is the gate, not the correlator. A burst
    correlating 0.005 decoded bit-exact. To ask whether a frame arrived, run the decode."* —
    and the analysis did not follow it.

    So the whole recording is converted at the rung's own rate and carrier and handed to
    ``RungLink.receive_burst``, which locates the burst itself. Subsequent repeats are sliced
    from the timing the first one reports.

    A bit-exact decode here is CONCLUSIVE: the payload is seeded per ``(rung, index)`` and
    CRC-checked, so it cannot be produced by noise or by a different rung's transmission.
    """
    audio = recording_to_audio(rec, 0, 0.0, rec.size, fs=float(link.fs),
                               carrier_hz=rung_fc)
    got, info = link.receive_burst(audio, 1)
    bits = np.asarray(got[0].bits)[:link.k] if (got and got[0].bits is not None) else None

    #: WHICH repeat the acquisition landed on. The repeats are structurally identical, so
    #: own acquisition is free to lock onto any of them — comparing the first decode against
    #: ``msgs[0]`` scored 0/3 on a capture whose every frame was perfect. The payloads are
    #: seeded per ``(rung, index)``, so the decoded bits say which one it found.
    found = None
    if bits is not None:
        for j, m in enumerate(msgs):
            if np.array_equal(bits, m):
                found = j
                break

    exact = [False] * n_frames
    snrs: list[float] = [float("nan")] * n_frames
    if found is None:
        return {"frames": n_frames, "frames_bit_exact": 0, "snr4k_inburst_db": None}

    exact[found] = True
    snrs[found] = float(got[0].snr4k_inburst_db)

    if n_frames > 1 and info is not None and link.is_robust:   # by family (v8 robust key-downs may be trains)
        # Anchor on the repeat we identified, then walk the others off it.
        span = int(round(link.frame_airtime_s * link.fs))
        start = int(info.timing) - found * span
        for j in range(n_frames):
            if j == found:
                continue
            lo = start + j * span
            if lo < 0 or lo + span > audio.size:
                continue
            r, _i = link.receive_burst(audio[lo:lo + span], 1)
            if r and r[0].bits is not None and np.array_equal(
                    np.asarray(r[0].bits)[:link.k], msgs[j]):
                exact[j] = True
                snrs[j] = float(r[0].snr4k_inburst_db)

    # `snr4k_inburst_db` is true only of a frame that decoded (arq.phy.RungRx), so it is
    # averaged over the frames that did and is None when none did.
    finite = [x for x in snrs if np.isfinite(x)]
    return {"frames": n_frames, "frames_bit_exact": int(sum(exact)),
            "snr4k_inburst_db": (None if not finite else round(float(np.mean(finite)), 2))}


def extract_block(rec: np.ndarray, block: dict, n_taps: int,
                  tx_spectrum: dict | None = None, n_decoys: int = 8) -> dict:
    """One keyed block on one receiver: align, extract, decode."""
    rung = int(block["rung"])
    # What the block KEYED: a robust rung's preamble is per rung since owner gate 9
    # (2026-09-28), and a block that predates recording it keyed L192 (`keyed_spec`).
    from active_sounding_plan import keyed_spec, link_for
    link = link_for(keyed_spec(block))
    # What was keyed, through the transmitter's own rule: identical repeats and, since T-pp
    # (2026-10-11), the block's own payloads (`payload_block`); both default to the old layout.
    from run_active_sounding import block_payloads
    msgs = block_payloads(rung, link.k, int(block["repeats"]), bool(block.get("identical_repeats")),
                          block.get("payload_block"))
    tx_audio = render_repeats(link, msgs)
    rung_fs = float(link.fs)
    rung_fc = waveform_carrier_hz(tx_audio, rung_fs)
    ref = reference_baseband(tx_audio, rung_fs, carrier_hz=rung_fc)

    # A `RungLink` names its rung; an `ArmLink` (a legacy geometry such as rung 5's pre-2026-10-02 BFSK,
    # `keyed_spec`) carries its arm key instead, and reading `.name` off it raised on every such block.
    name = getattr(link, "name", None) or f"arm {getattr(link, 'key', rung)}"
    out: dict = {"rung": rung, "rung_name": name, "drive": block.get("drive"),
                 "index": block.get("index")}
    if rec.size < ref.size:
        out["status"] = "short"
        return out

    lag, cfo, peak = align_known_signal(rec, ref, WORK_FS)
    out.update(lag_samples=lag, cfo_hz=round(cfo, 3), correlation=round(peak, 4))
    if peak < MIN_CORRELATION:
        # Too weak to measure a CHANNEL from — but "too weak to measure", "not there" and
        # "decoded perfectly" are three different claims, and the correlation separates none
        # of them. Run the decode before saying anything (CLAUDE.md: the receiver is the
        # gate). A bit-exact decode of our own seeded payload settles it outright.
        out.update(decode_by_own_acquisition(rec, link, rung_fc, len(msgs), msgs))
        if out["frames_bit_exact"] > 0:
            out["status"] = "decoded"
            out["note"] = (
                f"correlation {peak:.3f} is below {MIN_CORRELATION}, so no channel "
                f"parameter is measurable — but {out['frames_bit_exact']} of "
                f"{out['frames']} frames decoded BIT-EXACT through the rung's own "
                f"acquisition. The burst is in this recording; the correlator missed it."
            )
            return out
        out["status"] = "no_signal"
        dec = decoy_correlations(rec, block, link, n_decoys) if n_decoys else np.array([])
        if dec.size >= 4:
            mu, sd = float(dec.mean()), float(dec.std())
            z = (peak - mu) / sd if sd > 0 else 0.0
            out.update(decoy_mean=round(mu, 4), decoy_sd=round(sd, 4),
                       decoy_max=round(float(dec.max()), 4),
                       presence_sigma=round(z, 1),
                       decoy_rank=int((dec >= peak).sum()) + 1,
                       decoys=int(dec.size))
            if z >= PRESENCE_SIGMA and peak > dec.max():
                out["status"] = "present"
                out["note"] = (f"correlation {peak:.3f} is below {MIN_CORRELATION} "
                               f"so no channel parameter is measurable, but it is "
                               f"{z:.1f} sd above {dec.size} never-transmitted "
                               f"payloads of the same rung — the burst IS in this "
                               f"recording")
                return out
        out["note"] = (f"correlation {peak:.3f} below {MIN_CORRELATION} and not "
                       f"separable from never-transmitted payloads of the same "
                       f"rung — no evidence the burst is in this recording")
        return out

    pm = PassbandModem(symbol_rate=SYMBOL_RATE)
    tx_sym = pm.from_audio(tx_audio, int(tx_audio.size / pm.sps) - 2 * pm.span)
    n_sym = min(tx_sym.size, int((rec.size - lag) / (WORK_FS / SYMBOL_RATE)) - 40)
    if n_sym < 256:
        out["status"] = "short"
        return out

    t = np.arange(rec.size) / WORK_FS
    base = rec * np.exp(-2j * np.pi * CARRIER_HZ * t)
    rx_sym = symbols_from_recording(base, WORK_FS, n_sym, SYMBOL_RATE, lag, cfo)
    ch = measure_wideband_channel(rx_sym, tx_sym[:rx_sym.size], SYMBOL_RATE,
                                  n_taps=n_taps)

    # The decode, from the same samples. `receive_burst` never raises on a bad
    # reception by contract, so a failure here is a miss and not an exception.
    audio = recording_to_audio(rec, lag, cfo, ref.size, fs=rung_fs,
                               carrier_hz=rung_fc)
    out.update(out_of_band_excess(audio, tx_spectrum))
    results, _info = decode_repeats(link, audio, len(msgs))
    exact = [bool(r.bits is not None and np.array_equal(
        np.asarray(r.bits)[:link.k], msgs[i])) for i, r in enumerate(results)]
    # The receiver is the gate, not the correlator -- in this branch too. Repeats of a
    # single-frame rung are identical except for their payloads, so `align_known_signal` can
    # land a whole FRAME off (measured 2026-09-28: rung 4 at L48, 3 repeats, +30 dB, lag
    # 138672 against 36000 = exactly one 8.556 s frame, correlation 0.499 from the two
    # overlapping repeats), and every slice then holds the NEXT repeat's payload. A shorter
    # preamble makes the payload a larger share of each repeat, which is what exposed it. If
    # the rung's own acquisition reads more frames bit-exact than the lag-sliced decode, the
    # own-acquisition result stands and the disagreement is recorded.
    if sum(exact) < len(msgs) and link.is_robust:
        own = decode_by_own_acquisition(rec, link, rung_fc, len(msgs), msgs)
        if own["frames_bit_exact"] > sum(exact):
            out["note"] = (f"correlator lag decoded {int(sum(exact))}/{len(msgs)}; the rung's "
                           f"own acquisition decoded {own['frames_bit_exact']}/{len(msgs)} -- "
                           f"the lag is off by a repeat or more, so the channel figures below "
                           f"were measured at the wrong alignment")
            exact = [True] * own["frames_bit_exact"] + [False] * (len(msgs) - own["frames_bit_exact"])
            out["snr4k_inburst_db"] = own["snr4k_inburst_db"]

    spread = ch.tap_doppler_spread_hz
    shift = ch.tap_doppler_shift_hz
    out.update(
        status="ok",
        rms_delay_spread_us=(None if ch.rms_delay_spread_s is None
                             else round(ch.rms_delay_spread_s * 1e6, 1)),
        delay_spread_floor_us=round(ch.delay_spread_floor_s * 1e6, 1),
        above_floor=(ch.rms_delay_spread_s is not None
                     and ch.rms_delay_spread_s > ch.delay_spread_floor_s),
        tap_power_db=[round(float(x), 2) for x in
                      10 * np.log10(np.maximum(ch.tap_power / ch.tap_power.max(), 1e-9))],
        tap_doppler_spread_hz=[None if not np.isfinite(v) else round(float(v), 3)
                               for v in spread],
        tap_doppler_shift_hz=[None if not np.isfinite(v) else round(float(v), 3)
                              for v in shift],
        differential_doppler_hz=(None if ch.differential_doppler_hz is None
                                 else round(ch.differential_doppler_hz, 3)),
        h_rate_hz=round(ch.h_rate_hz, 1),
        frames=len(msgs), frames_bit_exact=int(sum(exact)),
    )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session", help="results/active_sounding/<stamp>")
    ap.add_argument("--taps", type=int, default=DEFAULT_TAPS)
    ap.add_argument("--decoys", type=int, default=8,
                    help="never-transmitted payloads to correlate as a "
                         "control when a burst is below MIN_CORRELATION "
                         "(0 disables). This is what separates 'too weak to "
                         "measure' from 'not there'.")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    root = Path(args.session)
    manifest_path = root / "manifest.json"
    if not manifest_path.exists():
        print(f"no manifest at {manifest_path} — is this an active-sounding session?",
              file=sys.stderr)
        return 1
    manifest = _load_manifest(manifest_path)
    blocks = manifest.get("blocks", [])
    if not manifest.get("transmitted", False):
        print("this manifest records a --no-tx rehearsal: nothing was keyed, so "
              "there is no transmission to find.", file=sys.stderr)
        return 2

    rows = []
    for slot in sorted(p for p in root.iterdir() if p.is_dir()):
        wavs = sorted(slot.glob("*.wav"), key=lambda p: p.stat().st_size)
        if not wavs:
            print(f"{slot.name:<14} no recording")
            continue
        iq, fs = read_iq_wav(str(wavs[-1]))
        rec = resample_to_work_rate(iq, fs)
        print(f"\n== {slot.name}  {rec.size / WORK_FS:.0f} s at {WORK_FS:.0f} Hz")
        print(f"   {'rung':<20} {'drive':>5} {'corr':>6} {'tau_rms':>9} "
              f"{'floor':>7} {'dDopp':>7} {'exact':>7}")
        tx_spec = manifest.get("tx_spectrum", {})
        for b in blocks:
            r = extract_block(rec, b, args.taps, tx_spec.get(str(b.get("rung"))),
                              n_decoys=args.decoys)
            r["receiver"] = slot.name
            rows.append(r)
            if r["status"] != "ok":
                sig = (f"  {r['presence_sigma']:+.1f}sd vs {r['decoys']} decoys"
                       if "presence_sigma" in r else "")
                mark = "  <-- PRESENT" if r["status"] == "present" else ""
                print(f"   {r['rung_name']:<20} {r.get('drive', 0):>5.2f} "
                      f"{r.get('correlation', 0):>6.3f}   {r['status']}{sig}{mark}")
                sys.stdout.flush()
                continue
            tau = r["rms_delay_spread_us"]
            dd = r["differential_doppler_hz"]
            tau_s = f"{tau:.0f} us" if tau is not None else "-"
            dd_s = f"{dd:.2f}" if dd is not None else "-"
            flag = "*" if r["above_floor"] else " "
            print(f"   {r['rung_name']:<20} {r['drive']:>5.2f} {r['correlation']:>6.3f} "
                  f"{tau_s:>9}{flag} {r['delay_spread_floor_us']:>6.0f}u "
                  f"{dd_s:>7} {r['frames_bit_exact']:>3}/{r['frames']:<3}")
            sys.stdout.flush()

    ok = [r for r in rows if r["status"] == "ok"]
    present = [r for r in rows if r["status"] == "present"]
    print(f"\n{len(ok)} of {len(rows)} blocks extracted")
    if present:
        print(f"  {len(present)} more are PRESENT but too weak to measure "
              f"(>= {PRESENCE_SIGMA:.0f} sd above never-transmitted payloads):")
        for r in sorted(present, key=lambda x: -x["presence_sigma"]):
            print(f"    {r['receiver']:<14} {r['rung_name']:<22} "
                  f"corr {r['correlation']:.3f}  {r['presence_sigma']:+.1f} sd  "
                  f"(decoys {r['decoy_mean']:.3f}+-{r['decoy_sd']:.3f})")
    if ok:
        above = [r for r in ok if r["above_floor"]]
        print(f"  {len(above)} showed delay spread above the "
              f"{ok[0]['delay_spread_floor_us']:.0f} us floor")
        if above:
            taus = [r["rms_delay_spread_us"] for r in above]
            print(f"  RMS delay spread: median {np.median(taus):.0f} us, "
                  f"max {max(taus):.0f} us")
        frames = sum(r["frames"] for r in ok)
        exact = sum(r["frames_bit_exact"] for r in ok)
        print(f"  decode: {exact}/{frames} frames bit-exact from the same samples")
        # PRD §9.4, read on the strongest capture only: noise widens every
        # convention, so a weak receiver reports its own floor as splatter.
        widest = [r for r in ok if r.get("bw26_excess_hz") is not None]
        if widest:
            best = max(widest, key=lambda r: r["correlation"])
            print(f"  occupied bandwidth on the strongest capture "
                  f"({best['receiver']}, corr {best['correlation']:.2f}): "
                  f"{best['rx_bw26_hz']:.0f} Hz received vs "
                  f"{best['tx_bw26_hz']:.0f} Hz transmitted "
                  f"-> {best['bw26_excess_hz']:+.0f} Hz")

    out = Path(args.out or (root / "channel.json"))
    out.write_text(json.dumps({"evidence": "real-HF", "session": str(root),
                               "taps": args.taps, "rows": rows}, indent=2))
    print(f"wrote {out}")
    return 0


def _load_manifest(path):
    """The manifest with its rungs in v5 numbering (`active_sounding_plan.load_manifest`)."""
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parent))
    from active_sounding_plan import load_manifest
    return load_manifest(path)


if __name__ == "__main__":
    sys.exit(main())
