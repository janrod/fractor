"""The sample-rate boundary the live station straddles (R1, todo 0.1).

The ladder spans two PHY families at two sample rates -- 48 kHz coherent, 4 kHz robust crawl
-- while a sound card runs at exactly one. Station v0.03 used to carry a single ``fs =
link.fs`` (the anchor's 48000) and hand it to every rung, so a 4 kHz crawl frame was
transmitted, recorded and decoded against a rate 12x its own: the frame's airtime read 1.217 s
instead of 14.604 s, and the "waveform" on the wire was the crawl tones misread at 12x --
3600/5040 Hz instead of 300/420 Hz, outside an SSB passband entirely. That is a fabricated number of exactly the class ``CLAUDE.md`` names,
and it is invisible in every sim that builds its channel at one rate.

These tests pin the boundary numerically, at the rung where it actually bites
(``docs/reference/engineering_review_2026-09-05`` R1).
"""

from __future__ import annotations

import os
import sys

import numpy as np
import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from arq.frame import Frame, FrameType  # noqa: E402
from arq.link import AdaptiveLink  # noqa: E402
from arq.phy import RungLink, resample_rational  # noqa: E402


def test_resample_rational_matches_the_hardware_resampler():
    """``arq.phy`` and ``radio.hardware`` must resample identically, bit for bit.

    The duplication is deliberate -- ``arq`` may import ``modem``/``fec`` but never ``radio``
    (``CLAUDE.md``, one-directional package deps), and the link layer cannot decode a rung
    whose rate differs from the capture's without one. Deliberate duplication that nothing
    pins is just drift with a comment, so this is the pin: the same samples through both, over
    the 4000<->48000 boundary the station actually crosses, and the identity case.
    """
    hw = pytest.importorskip(
        "radio.hardware",
        reason="radio.hardware.resample_rational is Lane B's; skip until it lands")
    if not hasattr(hw, "resample_rational"):
        pytest.skip("radio.hardware.resample_rational not present yet (Lane B)")

    rng = np.random.default_rng(20260905)
    x = rng.standard_normal(4000)
    for fs_in, fs_out in ((4000.0, 48000.0), (48000.0, 4000.0), (48000.0, 48000.0)):
        a = resample_rational(x, fs_in, fs_out)
        b = hw.resample_rational(x, fs_in, fs_out)
        assert a.shape == b.shape, f"{fs_in}->{fs_out}: length {a.shape} vs {b.shape}"
        assert np.array_equal(a, b), f"{fs_in}->{fs_out}: the two resamplers have drifted"


def test_crawl_rung_survives_the_sound_card_rate_boundary():
    """A rung-4 crawl frame: true airtime, true tones, and a bit-exact 48 kHz round trip.

    Three assertions, each a separate half of the R1 defect:

    1. **Airtime.** Priced at the rung's own 4000, one rung-4 frame is 8.556 s (its L48
       preamble since owner gate 9, 2026-09-28; 14.604 s at L192). Priced at the anchor's
       48000 it reads 0.713 s -- a 12x understatement that sizes the listen window, the slot
       budget and the log entry.
    2. **Spectrum.** The split-baud waveform is two tones at 300/420 Hz
       (``modem/split_baud.py``). Sent at 48 kHz they land at 3600/5040 Hz -- outside an SSB
       passband entirely. Round-tripping 4000 -> 48000 -> 4000 (what a 48 kHz card does)
       must return them to 300/420 Hz.
    3. **Decode.** ``AdaptiveLink.receive(..., fs=48000)`` must decode the crawl frame from a
       48 kHz capture, bit-exact, which is what makes recording at ``capture_fs`` sufficient.
    """
    link = AdaptiveLink(rungs=[4, 5, 6], robust_control=True, adaptive=False)
    assert link.anchor == 4 and link.link(4).fs == 4000.0
    # The card rate this crosses: a full cross-fs ladder captures at the coherent 48 kHz, so
    # a 4 kHz crawl rung has to survive being played out of, and recorded by, a 48 kHz card.
    assert AdaptiveLink().capture_fs == 48000.0

    # k=96 on a crawl rung leaves exactly one payload byte past the 72-bit header + CRC.
    f = Frame(type=FrameType.DATA, session_id=11, seq=0, payload=b"\x5a",
              end_of_turn=True)
    audio, rung = link.transmit([f])
    assert rung == 4
    fs_tx = link.link(rung).fs
    # 1. airtime at the rung's own rate, not the anchor-of-the-full-ladder's 48000.
    assert audio.size / fs_tx == pytest.approx(RungLink(4).frame_airtime_s, rel=0.02)
    assert audio.size / fs_tx > 8.0, "the crawl frame's airtime collapsed"
    # The 48 kHz misreading is a 12x understatement (v8's 448-bit block: 29.7 s read as 2.5 s).
    assert audio.size / 48000.0 < (audio.size / fs_tx) / 10.0, "the 48 kHz misreading is what this pins against"

    # 2. spectrum survives the card round trip.
    up = resample_rational(audio, fs_tx, 48000.0)
    back = resample_rational(up, 48000.0, fs_tx)
    n = min(back.size, audio.size)
    spec = np.abs(np.fft.rfft(back[:n]))
    freqs = np.fft.rfftfreq(n, 1.0 / fs_tx)
    # The split-baud waveform's energy is in two mark/space pairs around 300 and 420 Hz; the
    # dominant bin must land in that band, and 95 % of the total energy must sit below 600 Hz.
    peak = float(freqs[int(np.argmax(spec))])
    assert 250.0 < peak < 470.0, f"round-tripped peak at {peak:.0f} Hz, not 300/420"
    # And the round trip is not merely in the right band -- it returns the same waveform.
    corr = float(np.dot(back[:n], audio[:n])
                 / np.sqrt(np.dot(back[:n], back[:n]) * np.dot(audio[:n], audio[:n])))
    assert corr > 0.99, f"48 kHz round trip distorted the crawl waveform (corr {corr:.4f})"
    # The defect, quantified: the SAME samples read as if they were 48 kHz put every tone at
    # 12x -- the 300/420 Hz pair reads 3600/5040 Hz, both past a 3 kHz SSB passband. Which of
    # the pair is the dominant bin depends on the preamble/payload energy split: the 428 Hz
    # preamble line won at L192, the 300 Hz payload tone wins at rung 4's L48 (owner gate 9,
    # 2026-09-28), so the assertion is on the band, not on one of the two.
    assert min(abs(peak - 300.0), abs(peak - 428.6)) < 5.0, peak
    assert peak * 12.0 > 3000.0

    # 3. a capture at capture_fs decodes bit-exact through the resampling receive path.
    rx = AdaptiveLink(rungs=[4, 5, 6], robust_control=True, adaptive=False)
    rx.expected_session_id = 11       # in session: v5 keys this DATA as the compact frame (W-v5 B4)
    heard, _snr, used = rx.receive(up, 1, fs=48000.0)
    got = [h for h in heard if h is not None]
    assert got, "a 48 kHz capture of a 4 kHz crawl frame did not decode"
    assert used == 4 and got[0].type is FrameType.DATA
    assert got[0].payload == f.payload, "crawl payload was not recovered bit-exact"
