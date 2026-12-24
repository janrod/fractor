"""The window SNR policy: in-burst N0 for a CRC-valid floor/crawl frame, the gap estimate otherwise.

`AdaptiveLink._window_snr` decides what one listen window reports. The floor and crawl rungs measure the
SNR inside the payload on the tones the decoded bits re-encode to (`modem.snr.fsk_inburst_snr4k`), which
is true only when those bits are the transmitted frame; the frame's CRC is the only thing that says so.
Owner gate 2026-09-15 (`docs/bench_results/ws2_on_air_2026-09-14.md`). Evidence class: sim.
"""

from __future__ import annotations

import numpy as np

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.phy import RungRx
from radio.tnc import make_hf_channel
from scripts.run_station_sim import snr_tolerance_db

NAN = float("nan")


def _frame() -> Frame:
    """A lean control frame: 88 bits, inside the 96-bit crawl block (`arq/link.py` robust routing)."""
    return Frame(type=FrameType.KEEPALIVE, session_id=7, end_of_turn=True)


def test_window_snr_takes_inburst_only_from_a_crc_valid_frame():
    bits = np.zeros(96, dtype=int)
    f = _frame()
    valid = RungRx(bits=bits, converged=True, snr4k_db=-20.5, snr4k_inburst_db=-17.2)
    assert AdaptiveLink._window_snr([valid], [f]) == -17.2
    # Bits that did not parse as a frame (CRC failed): their tones are not the transmitted ones.
    assert AdaptiveLink._window_snr([valid], [None]) == -20.5
    # A coherent rung carries no in-burst value: its report is the gap estimate, unchanged.
    assert AdaptiveLink._window_snr([RungRx(bits=bits, snr4k_db=12.0)], [f]) == 12.0
    # The short-gap NaN rule withholds the gap report; a decoded frame's in-burst report stands.
    assert AdaptiveLink._window_snr([RungRx(bits=bits, snr4k_db=NAN, snr4k_inburst_db=-9.0)],
                                    [f]) == -9.0
    # A frame recovered by combining (no bits of this look) has no tones of its own to measure.
    assert AdaptiveLink._window_snr([RungRx(bits=None, snr4k_db=5.0, snr4k_inburst_db=9.0)],
                                    [f]) == 5.0
    assert np.isnan(AdaptiveLink._window_snr([RungRx(None)], [None]))


def _decode(link: AdaptiveLink, rung: int, bits: np.ndarray, snr4k_db: float, *, before: np.ndarray,
            seed: int):
    rl = link.link(rung)
    x = np.concatenate([before, rl.transmit_burst([bits])])
    y = make_hf_channel(rl.fs, cfo_hz=8.0, snr4k_db=snr4k_db, seed=seed)(x)
    rx, _info = rl.receive_burst(y, 1)
    frames, snr, _used, _ = link._decode_at(rung, y, 1, feed_chase=False)
    return rx[0], frames[0], snr


def test_a_decoded_crawl_window_behind_an_undetectable_tail_reports_the_inburst_measurement():
    """Rung 5 at -17 dB@4k, 0.5 s of a previous burst's tail then a 0.3 s gap: the gap estimate reads
    ~3.5 dB low there (20 seeds, sim); the window reports the in-burst value instead."""
    link = AdaptiveLink(rungs=[4, 5, 6])
    rl = link.link(5)
    rng = np.random.default_rng(11)
    prior = rl.transmit_burst([rng.integers(0, 2, rl.k)])
    active = prior[np.flatnonzero(prior)[0]:np.flatnonzero(prior)[-1] + 1]
    before = np.concatenate([active[-int(0.5 * rl.fs):], np.zeros(int(0.3 * rl.fs))])
    rx, frame, snr = _decode(link, 5, _frame().to_bits(rl.k), -17.0, before=before, seed=11)
    assert frame is not None and frame.type == FrameType.KEEPALIVE and frame.session_id == 7
    assert np.isfinite(rx.snr4k_inburst_db)
    assert snr == rx.snr4k_inburst_db
    assert abs(snr + 17.0) <= snr_tolerance_db(-17.0), snr


def test_a_crawl_window_whose_bits_fail_the_crc_keeps_the_gap_estimate():
    """Random bits decode (Viterbi always outputs) but are no frame: the window reports the gap value."""
    link = AdaptiveLink(rungs=[4, 5, 6])
    rl = link.link(4)
    junk = np.random.default_rng(3).integers(0, 2, rl.k)
    rx, frame, snr = _decode(link, 4, junk, -5.0, before=np.zeros(int(2.0 * rl.fs)), seed=3)
    assert frame is None
    assert np.isfinite(rx.snr4k_inburst_db) and np.isfinite(rx.snr4k_db)
    assert snr == rx.snr4k_db


def test_a_decoded_crawl_window_with_too_short_a_gap_now_reports():
    """The short-gap rule (`modem.snr.min_report_gap_samples`) makes the gap estimate NaN when only
    50 ms of audio precede the preamble; a CRC-valid crawl frame is measured inside the burst instead,
    so the window reports (within tolerance) rather than keeping the last report."""
    link = AdaptiveLink(rungs=[4, 5, 6])
    rl = link.link(4)
    bits = _frame().to_bits(rl.k)
    burst = rl.transmit_burst([bits])
    active = burst[np.flatnonzero(burst)[0]:]
    x = np.concatenate([np.zeros(int(0.05 * rl.fs)), active])
    y = make_hf_channel(rl.fs, cfo_hz=8.0, snr4k_db=-5.0, seed=5)(x)
    rx, _ = rl.receive_burst(y, 1)
    frames, snr, _used, _ = link._decode_at(4, y, 1, feed_chase=False)
    assert frames[0] is not None
    assert np.isnan(rx[0].snr4k_db), "non-vacuity: the gap estimate must be withheld here"
    assert abs(snr + 5.0) <= snr_tolerance_db(-5.0), snr


# --------------------------------------------------------------------------- #
# The number that reaches the wire, measured against an injected truth.
#
# `snr_q` drives the PEER's rung choice, so an error here is not cosmetic: the
# peer transmits at a rung it was told the path supports. Tested 2026-09-21
# after the first on-air decodes raised the question of whether the estimate is
# rung-dependent (Point Reyes reported +2.0 dB on rung 6 and -12.8 dB on rung 4
# twenty-three minutes apart). It is not — the swing was the band.
#
# What the test defends is the FIELD SELECTION. The two families report through
# different attributes and each has one that lies:
#
#     rung 3  (coherent) snr4k_db -> accurate,  snr4k_inburst_db -> nan
#     rung 6 (crawl)    snr4k_db -> +4.4 dB OPTIMISTIC, inburst -> accurate
#
# `_window_snr` prefers the in-burst value when the CRC validated the frame and
# falls back to the gap estimate otherwise, which is right on both. Collapsing
# that to a single attribute would make the station report ~4.4 dB too high on
# every crawl rung and the peer would pick a rung it cannot decode.
# --------------------------------------------------------------------------- #
WIRE_TOLERANCE_DB = 1.0


def _wire_report(rung: int, true_snr4k_db: float, seed: int) -> float:
    """Inject a known SNR@4k, decode, and return what would go out as `snr_q`."""
    from arq.frame import dequantize_snr, quantize_snr
    from arq.phy import RungLink
    from channel_sim import add_snr4k_noise, tx_power
    from scripts.run_active_sounding import frame_bits

    link = RungLink(rung)
    msgs = [frame_bits(rung, link.k, 0)]
    clean = link.transmit_burst(msgs)
    noisy, _ = add_snr4k_noise(clean, tx_power(clean), true_snr4k_db, link.fs,
                               rng=np.random.default_rng(seed), band="real")
    results, _info = link.receive_burst(noisy, n_frames=1)
    # `_window_snr` takes the decoded frame as the CRC witness; a non-None stand-in
    # is what a real CRC-valid reception hands it.
    ok = [r.bits is not None and np.array_equal(np.asarray(r.bits)[:link.k], msgs[i])
          for i, r in enumerate(results)]
    frames = [Frame(FrameType.DATA) if o else None for o in ok]
    raw = AdaptiveLink._window_snr(results, frames)
    assert np.isfinite(raw), f"rung {rung} reported nothing at {true_snr4k_db:+.1f} dB"
    return float(dequantize_snr(quantize_snr(raw)))


def test_the_wire_snr_tracks_truth_on_both_rung_families():
    """`snr_q` must mean the same thing whichever family measured it.

    The peer maps this number straight to a rung with no offset of its own, so a
    family-dependent bias would be a family-dependent rate error.
    """
    cases = [(3, 6.0), (3, 1.0), (2, 9.0), (11, 4.0),        # coherent
             (4, -5.0), (5, -11.0), (6, -14.0), (6, -19.0)]  # crawl
    worst = 0.0
    for rung, true_db in cases:
        got = _wire_report(rung, true_db, seed=2000)
        err = abs(got - true_db)
        worst = max(worst, err)
        assert err <= WIRE_TOLERANCE_DB, (
            f"rung {rung}: injected {true_db:+.1f} dB, wire reports {got:+.1f} dB "
            f"({got - true_db:+.1f})")
    assert worst <= WIRE_TOLERANCE_DB


def test_the_crawl_gap_estimate_alone_would_be_optimistic():
    """The trap this field selection avoids, pinned so a refactor cannot reopen it.

    If `_window_snr` reported `snr4k_db` on a crawl rung instead of the in-burst
    value, the station would overstate the path and the peer would pick a rung it
    cannot decode. Measured here rather than asserted.
    """
    from arq.phy import RungLink
    from channel_sim import add_snr4k_noise, tx_power
    from scripts.run_active_sounding import frame_bits

    rung, true_db = 6, -16.0
    link = RungLink(rung)
    msgs = [frame_bits(rung, link.k, 0)]
    clean = link.transmit_burst(msgs)
    noisy, _ = add_snr4k_noise(clean, tx_power(clean), true_db, link.fs,
                               rng=np.random.default_rng(7), band="real")
    results, _info = link.receive_burst(noisy, n_frames=1)
    res = results[0]

    inburst = float(res.snr4k_inburst_db)
    gap = float(res.snr4k_db)
    assert abs(inburst - true_db) <= WIRE_TOLERANCE_DB, (
        f"the in-burst value is the accurate one: {inburst:+.1f} vs {true_db:+.1f}")
    assert gap - true_db > 2.0, (
        f"the gap estimate no longer overstates a crawl rung ({gap:+.1f} vs "
        f"{true_db:+.1f}); if that is a real improvement, retire this test")
