"""The flight rehearsal's receive chain must not damage the signal it is modelling.

`scripts/run_kiwi_flight_rehearsal.py` is the pre-flight gate: it renders what the station
would key, pushes it through a synthetic KiwiSDR chain, and decodes it. A gate is only worth
running if a pass means the plumbing is right — so the chain itself must be transparent.

It was not. `to_receiver_iq` mixed the REAL audio to baseband without forming the analytic
signal, leaving an image at −2·carrier inside the band the resample round trip preserves; the
return leg folded it back onto the signal. A real KiwiSDR does a complex downconversion and
produces no such image, so the harness modelled a receiver defect that does not exist.

The symptom was inverted, which is why it survived a smoke test: at EXACTLY zero frequency
offset the image stays phase-coherent with the signal and cancels it (rung 7: 0/12), while
at 1–3 Hz it decorrelates and mostly does not (11/12). The harness decoded a known-good input
at every offset anyone had tried. These tests try the one that breaks it.
"""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_kiwi_flight_rehearsal import (  # noqa: E402
    KIWI_IQ_FS, back_to_audio, render, to_receiver_iq,
)
from extract_sounding_channel import waveform_carrier_hz  # noqa: E402


@pytest.mark.parametrize("rung", [4, 7])
def test_the_round_trip_returns_the_waveform_it_was_given(rung: int):
    """IQ out and back, with no channel and no offset, must reproduce the audio.

    This is the direct statement of transparency. With the image present the returned
    waveform differs from the input by a term the size of the signal itself.
    """
    audio, _k, fs = render(rung)
    carrier = waveform_carrier_hz(audio, fs)
    back = back_to_audio(to_receiver_iq(audio, fs, carrier), fs, carrier)

    n = min(back.size, audio.size)
    a, b = audio[:n], back[:n]
    # Ignore the resampler's edge transients; compare where the burst actually is.
    edge = int(0.05 * fs)
    a, b = a[edge:-edge], b[edge:-edge]
    err = float(np.sqrt(np.mean((a - b) ** 2)) / np.sqrt(np.mean(a ** 2)))
    assert err < 0.05, (
        f"rung {rung}: the Kiwi round trip changed the waveform by {100 * err:.1f}% RMS with "
        f"no channel applied — the chain is not transparent, so a rehearsal through it is "
        f"measuring the harness"
    )


@pytest.mark.parametrize("rung", [4, 7])
def test_no_image_survives_the_down_conversion(rung: int):
    """The mechanism, named directly: no energy at the image frequency.

    A real downconversion is one-sided. If the analytic step is dropped, the image at
    −2·carrier carries as much power as the signal.
    """
    audio, _k, fs = render(rung)
    carrier = waveform_carrier_hz(audio, fs)
    iq = to_receiver_iq(audio, fs, carrier)

    spec = np.fft.fftshift(np.abs(np.fft.fft(iq)) ** 2)
    freqs = np.fft.fftshift(np.fft.fftfreq(iq.size, 1.0 / KIWI_IQ_FS))
    # Signal sits at ~0 Hz after the mix; the image would sit at −2*carrier. Half-width is
    # carrier/2 so the two windows CANNOT overlap whatever the rung's carrier — a fixed
    # 700 Hz window made rung 4 (carrier 374.6, image at −749) measure its own skirt and
    # report −3.5 dB of image that was not there.
    half = carrier / 2.0
    sig = spec[np.abs(freqs) <= half].sum()
    img = spec[np.abs(freqs + 2.0 * carrier) <= half].sum()
    assert img < sig / 100.0, (
        f"rung {rung}: {10 * np.log10(img / sig):+.1f} dB of image power at "
        f"{-2 * carrier:.0f} Hz relative to the signal — the down-conversion kept the "
        f"negative-frequency copy, and the return leg folds it back onto the payload"
    )
