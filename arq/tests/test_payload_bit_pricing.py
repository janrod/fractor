"""Payload-bit pricing (backlog P2, review #6): built DEFAULT-OFF, and what it does when on.

The review's charge: the controller prices rungs on BLOCK bits while a session delivers
PAYLOAD bits, and ``Frame.max_payload_bytes(96) = 1`` makes a k=96 crawl frame 8.3% payload
against 90.5% at k=972 -- so the k=96 rungs are priced 12x too generously relative to the
rest of the ladder. `docs/bench_results/payload_bit_pricing_2026-09-27.md`.

Three things are pinned here, in order of importance:

1. **Off means byte-identical.** ``RateController``, ``AdaptiveLink``, ``build_stations``,
   ``Scenario`` and ``run_ladder_profile`` all default to ``"block"``, and a protosim run under
   the explicit default is the same record as one whose scenario never heard of the field.
2. **The arithmetic**, per block size, from the frame layer -- not from a table in a doc.
3. **The consequence when it is on**, so the owner gate reads it off a test rather than a
   prose claim: on `ccir_moderate` the two pricings disagree only in -14.5..-13.4 dB@4k (the
   k=96 rung gives way to rung 7 at FER 0.82-0.99) and at +11.4/+11.5 (rung v4-2 -> rung 0), and
   rung 4 -- the only crawl rung with real-path decodes -- loses the window
   `test_rung_16_still_owns_a_window_after_rung_19_was_priced` pins.
"""

from __future__ import annotations

import json
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from arq import protosim as ps  # noqa: E402
from arq.airtime import PRICINGS, CostModel, payload_bits, priced_bits  # noqa: E402
from arq.frame import HEADER_BITS, Frame, max_data_payload_bytes  # noqa: E402
from arq.link import AdaptiveLink  # noqa: E402
from arq.phy import session_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER, RateController, _curve_channel, expected_fer  # noqa: E402
from arq.wallclock_sim import build_stations  # noqa: E402

CRC_BITS = 16


def _ladder():
    return tuple(DEFAULT_LADDER[i] for i in sorted(session_rungs()))


# ---- 1. the arithmetic, from the frame layer ------------------------------------------------- #
@pytest.mark.parametrize("k, payload_bytes, fraction", [
    (96, 5, 40 / 96),          # the crawl rungs 4/5/6: the compact frame's five bytes
    (972, 108, 864 / 972),     # rungs 1-3, 7/8/9 and the floor family
    (1458, 169, 1352 / 1458),  # rung 0 (rate-3/4 code)
])
def test_payload_bits_per_block_follow_the_frame_layer(k, payload_bytes, fraction):
    assert max_data_payload_bytes(k, compact=True) == payload_bytes
    if k != 96:
        assert Frame.max_payload_bytes(k) == (k - HEADER_BITS - CRC_BITS) // 8 == payload_bytes
    assert payload_bits(k) == 8 * payload_bytes
    assert priced_bits(k, "block") == k
    assert priced_bits(k, "payload") == 8 * payload_bytes
    assert priced_bits(k, "payload") / k == pytest.approx(fraction)


def test_every_ladder_point_is_priced_on_the_block_the_frame_layer_chunks_at():
    """The numerator must be what `TurnSession` cuts a message into, block by block."""
    for p in DEFAULT_LADDER:
        k = p.block_bits or CostModel().k
        assert priced_bits(k, "payload") == 8 * max_data_payload_bytes(k, compact=True)
    # The review's headline: rung 7 vs rung 4 per key-down, block against payload.
    r16, r19 = DEFAULT_LADDER[4], DEFAULT_LADDER[7]
    block_ratio = (972 / r19.frame_airtime_s) / (r16.block_bits / r16.frame_airtime_s)
    payload_ratio = (864 / r19.frame_airtime_s) / (8 * max_data_payload_bytes(r16.block_bits) / r16.frame_airtime_s)
    # 5.79 / 62.9 while rung 4 keyed L192 (14.604 s); 3.39 / 36.8 at its L48 key-down (8.556 s,
    # owner gate 9, 2026-09-28), when rung 4's frame carried one byte; the compact frame's five (W-v5) made it 7.23.
    # v8: rung 4's 448-bit block carries 43 B in 29.676 s, so rung 7's lead falls to 2.52 by block, 2.92 by payload.
    assert r16.block_bits == 448
    assert block_ratio == pytest.approx(2.519, abs=0.02)
    assert payload_ratio == pytest.approx(2.916, abs=0.05)


def test_unknown_pricing_is_refused_everywhere():
    with pytest.raises(ValueError, match="pricing"):
        priced_bits(972, "net")
    with pytest.raises(ValueError, match="pricing"):
        RateController(pricing="net")
    with pytest.raises(ValueError, match="pricing"):
        AdaptiveLink(pricing="net")
    with pytest.raises(ValueError, match="pricing"):
        ps.Scenario.static("x", 4.0, pricing="net")


# ---- 2. off is the shipped behaviour, byte for byte -------------------------------------------- #
def test_defaults_are_block_pricing_at_every_layer():
    assert PRICINGS[0] == "block"
    assert RateController().pricing == "block"
    assert AdaptiveLink().pricing == "block"
    a, b = build_stations(b"x" * 8, max_burst=4)
    assert (a.link.pricing, b.link.pricing) == ("block", "block")
    assert ps.Scenario.static("x", 4.0).pricing == "block"


def test_block_pricing_is_the_closed_form_the_ladder_shipped_with():
    """`goodput_bps` under the default must equal `CostModel`'s two closed forms exactly.

    The burst form is `turn_goodput_bps` since owner gate 5 (2026-09-28): selective repeat times
    the end-of-turn/ACK charge (1 - FER)**2. Re-pinned deliberately; it was `goodput_bps`."""
    rc = RateController(ladder=_ladder(), criterion="goodput")
    cm = rc.cost
    for p in rc.ladder:
        for snr in (-14.0, -6.0, 4.0, 12.0):
            ch = _curve_channel(p, 0.5)
            fer = expected_fer(p, snr, ch)
            if fer is None:
                fer = 0.0 if snr >= p.snr_floor_db + rc.margin_db else 1.0
            k = p.block_bits or cm.k
            train = rc._train(p)                # a train-keying robust rung: its full turn (step 3, rc-alpha)
            want = (cm.train_goodput_bps(train[1], train[0], fer, k, ack_airtime_s=p.frame_airtime_s)
                    if train is not None
                    else cm.keydown_goodput_bps(p.frame_airtime_s, fer, k)
                    if p.frame_airtime_s is not None
                    else cm.turn_goodput_bps(p.info_bps, rc.burst_frames, fer, k))
            assert rc.goodput_bps(p, snr, ch) == want


def test_payload_pricing_scales_the_numerator_only():
    """Same airtime, same FER, same loss cost: only the bits counted change, by the block's
    payload fraction -- 12x on a k=96 rung, 1.105x on k=972, 1.066x on k=1458."""
    blk = RateController(ladder=_ladder(), criterion="goodput", pricing="block")
    pay = RateController(ladder=_ladder(), criterion="goodput", pricing="payload")
    for p in blk.ladder:
        k = p.block_bits or blk.cost.k
        frac = priced_bits(k, "payload") / k
        for snr in (-14.0, -6.0, 4.0, 12.0):
            ch = _curve_channel(p, 0.5)
            g = blk.goodput_bps(p, snr, ch)
            assert pay.goodput_bps(p, snr, ch) == pytest.approx(g * frac, rel=1e-12)
    assert priced_bits(96, "payload") / 96 == pytest.approx(40 / 96)


def test_protosim_run_under_the_explicit_default_is_the_pre_change_record():
    sc = ps.Scenario.static("static+4", 4.0, payload_bytes=600)
    d = sc.to_dict()
    d.pop("pricing")                                  # a pre-change scenario dict
    old = ps.Scenario.from_dict(d)
    assert old == sc and old.pricing == "block"
    r0 = ps.run_one(sc, 2)
    r1 = ps.run_one(ps.Scenario.static("static+4", 4.0, payload_bytes=600, pricing="block"), 2)
    assert json.dumps(r0, sort_keys=True) == json.dumps(r1, sort_keys=True)
    assert r0["pricing"]["goodput_bits"] == {"initiator": "block", "responder": "block"}


def test_protosim_payload_pricing_reaches_both_controllers_and_is_recorded_off_the_links():
    sc = ps.Scenario.static("static+4", 4.0, payload_bytes=600, pricing="payload")
    rec = ps.run_one(sc, 2)
    assert rec["pricing"]["goodput_bits"] == {"initiator": "payload", "responder": "payload"}
    # On the coherent band the two pricings select the same rungs (every session rung there
    # carries k=972 bar rung 0 at 1458), so the run is the same session: the charge is inert
    # here, and that is a finding the doc states rather than a convenience.
    base = ps.run_one(ps.Scenario.static("static+4", 4.0, payload_bytes=600), 2)
    for key in ("rung_history", "keydowns", "delivered_bytes", "frames_drawn", "goodput_bps"):
        assert rec[key] == base[key]


def test_ladder_profile_default_is_block_and_payload_only_rescales_delivered():
    from run_ladder_profile import SNR_GRID, payload_fraction, rows
    blk = rows("moderate")
    assert blk == rows("moderate", "block")
    pay = rows("moderate", "payload")
    # Re-pinned by owner gate 5 (2026-09-28): the turn charge moved the rung v4-2 / rung 0 boundary
    # from ~+11.4 to ~+16.0 dB, onto the published grid, so payload pricing (rung 0's block is
    # 93.8% payload against rung v4-2's 90.5%) flips exactly that one row. Nothing else may move.
    moved = [(r["snr"], b["rung"], r["rung"]) for b, r in zip(blk, pay) if b["rung"] != r["rung"]]
    # Since rung 12 (2026-10-11, N4) both pricings pick it at +16 dB, so that row no longer flips.
    # Rung 14 (2026-10-14, the deep data rung) adds one: at -17 dB block pricing keeps rung 5 and
    # payload pricing takes rung 14, because rung 5's 96-bit frame carries one payload byte and
    # rung 14's 972-bit frame about 110 -- the P9 finding, on the published grid.
    # Payload pricing has counted the compact frame's five bytes since frame v7 (it counted v4's one), so
    # rung 5 keeps -17 dB under both and that flip is gone too.
    # v8: rung 4's 448-bit block carries 43 B where rung 5's frame carries 5, so -17 dB flipped to rung 4 under payload on
    # its F2 row. On its crawl-surface row (2026-11-12, floor -12.2) it wins nowhere, and no row flips.
    assert moved == [], moved
    for b, p in zip(blk, pay):
        if b["rung"] is None or b["rung"] != p["rung"]:
            continue
        frac = payload_fraction(DEFAULT_LADDER[b["rung"]])
        assert p["delivered_bps"] == pytest.approx(b["delivered_bps"] * frac)
        assert p["pct_shannon"] == pytest.approx(b["pct_shannon"] * frac)
    crawl = [p for p in pay if p["rung"] in (5, 6)]            # the 96-bit rows (rung 4's block is 448 since v8)
    # Rung 6's P9 re-point (2026-10-02) raised its block figure to 5.8-8.9% at -20/-22 dB. The k=96
    # rows read 40/96 of their block figure: the compact frame's five bytes (v4's one byte read 1/12).
    blk_by_snr = {b["snr"]: b for b in blk}
    assert crawl and all(p["pct_shannon"] == pytest.approx(blk_by_snr[p["snr"]]["pct_shannon"] * 40 / 96)
                         for p in crawl), "the k=96 rows must read 40/96 of their block figure"
    assert len(SNR_GRID) == len(pay)


# ---- 3. what payload pricing DOES, for the owner gate ------------------------------------------ #
def test_payload_pricing_moves_only_two_bands_on_moderate_and_closes_rung_16s_window():
    """The 0.1 dB crossover sweep of `payload_bit_pricing_2026-09-27.md`, pinned.

    Below the coherent band the only disagreement is the k=96 rung giving way to rung 7 where
    rung 7's measured FER is already 0.82-0.99 -- a numerator 12x larger buying frames that
    mostly fail, on a session whose give-up budget counts silent windows, not delivered bits.
    Above it, a 0.2 dB shift of the rung v4-2 / rung 0 boundary (rung 0's 1458-bit block is 93.8%
    payload against 90.5%). Nothing else moves. Rung 4's window was gone at L192 and is
    back, -15.0...-14.5 dB, at L48 (re-pinned below).

    The boundary itself moved from ~+11.4 to ~+16.0 dB when owner gate 5 (2026-09-28) charged the
    turn, (1 - FER)**2, so its window is re-pinned there; the shift is still ~0.2 dB wide.
    """
    blk = RateController(ladder=_ladder(), criterion="goodput", pricing="block")
    pay = RateController(ladder=_ladder(), criterion="goodput", pricing="payload")
    names = {p.name: i for i, p in enumerate(DEFAULT_LADDER)}
    deep, high, other = [], [], []
    for s10 in range(-260, 261):
        snr = s10 / 10.0
        b = blk.select_stateless(snr, fast_fading=False, doppler_hz=0.5)
        p = pay.select_stateless(snr, fast_fading=False, doppler_hz=0.5)
        if b.name == p.name:
            continue
        if snr < -13.0:
            deep.append((snr, names[b.name], names[p.name],
                         expected_fer(p, snr, _curve_channel(p, 0.5))))
        elif snr > 11.0:
            high.append((snr, names[b.name], names[p.name]))
        else:
            other.append((snr, names[b.name], names[p.name]))
    # Rung 11 (N4, 2026-10-10) carries a 3888-bit block: its 88-bit v4 header is 2.3% of it
    # against 9.1% of a 972-bit block, the framing gain the N4 PRD predicted, so payload pricing
    # hands it two more bands (from rung 3 near +1.5 dB, from rung 1 near +11). Named, so
    # anything else that moves still fails.
    rung23 = [(s, b, p) for s, b, p in other if p == 11 and b in (1, 3)]
    other = [o for o in other if o not in rung23]
    assert not other, f"payload pricing moved the selector somewhere new: {other}"
    assert deep, "the deep band should disagree: that is the whole charge"
    # Re-pinned 2026-09-28 when rung 4 went L48 (8.556 s key-down, its surface row re-measured):
    # block pricing now keeps rung 4 from -15.0 to -13.1 dB (it held -14.1...-13.4 at L192), so
    # the band where payload pricing hands it to rung 7 reaches -13.2, where rung 7's measured
    # FER is 0.754. The charge is unchanged -- rung 7 bought where 75-97% of its frames fail.
    # Re-pinned 2026-10-14 for rung 14 (the deep data rung, k = 972 at -14.4 dB): both pricings now
    # pick it over -14.6...-13.1, so the rung 4/5 -> 7 band is gone. The one deep disagreement left
    # is rung 5 -> rung 14 over -17.2...-16.1 dB, where rung 14's measured FER is 0.70-0.96: the same
    # charge, a 972-bit numerator bought where most of its frames fail.
    # v8 on its F2 row, rung 4's 448-bit block took that band from rung 5; on its crawl-surface row (2026-11-12) it is
    # back to rung 5 -> rung 14, over -16.5...-16.1 dB at FER 0.70-0.82.
    assert all((b, p) == (5, 14) and fer > 0.5 for _s, b, p, fer in deep), deep
    assert -18.0 < min(s for s, *_ in deep) and max(s for s, *_ in deep) < -15.5, deep
    # the 3888-bit twins' bands, named above: rung 11 from rungs 1/3, rung 12 from rung 0 just
    # above +17.5 dB (its header is 2.3% of the block against rung 0's 6.2%)
    high = [h for h in high if not ((h[2] == 11 and h[1] in (1, 3)) or (h[2] == 12 and h[1] == 0))]
    assert all(b == 0 and p == 0 for _s, b, p in high), high
    assert all(15.8 < s < 16.2 for s, *_ in high), high
    wins16 = [s10 / 10.0 for s10 in range(-200, 20)
              if pay.select_stateless(s10 / 10.0, fast_fading=False).name
              == "robust-crawl-establish"]
    # THIS TRIPWIRE FIRED, and did its job, on 2026-09-28: at its L48 preamble (8.556 s against
    # 14.604 s, owner gate 9) rung 4 KEEPS a window under payload pricing, -15.0...-14.5 dB,
    # where its measured FER is 0.51-0.56 and rung 5's frames are 3.2x longer. So "rung 4's
    # window is gone" (`payload_bit_pricing_2026-09-27.md`) no longer holds; the doc's other
    # findings are untouched. The selector ships on BLOCK pricing (owner gate 5, 2026-09-27), so
    # no live behaviour depends on this; it is re-pinned to the measured window so the next move
    # of the surface or of rung 4's key-down trips it again. `per_rung_preamble_2026-09-28.md`.
    # FIRED AGAIN 2026-10-11, the same way: rung 5's re-point onto the comb (10.26 bps, 17.72 s,
    # floor -18.1) beats rung 4 across -15.0...-14.5 too, so under payload pricing rung 4 has no
    # data window left. It stays the establish/control rung; block pricing ships.
    # FIRED AGAIN at the v8 flip (2026-11-11): rung 4's 448-bit block (43 B, 29.7 s, its F2 row) took a payload window
    # back from rung 5, -17.8...-16.0 dB. Gone again with the row re-measured on the crawl-surface harness (2026-11-12,
    # `v8_flip_2026-11-11.md`): the block is within 0.8 dB of the 96-bit frame there, not 1.6 dB deeper.
    assert not wins16, (
        "rung 4 has a payload-pricing window again -- the surface or its key-down has changed; "
        "re-measure before gating", wins16)
