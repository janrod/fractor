"""WS5 channel-readiness acceptance tripwires: fast fading (5.4) and co-channel QRM (5.5).

These pin the load-bearing PHY facts the WS5 bench docs establish, chosen so the per-frame
delivery rate is ~0 or ~1 (non-flaky at a small seed count) rather than mid-range:

  * WS5.4 — the WS4 crawl delivers through 10 Hz flutter (`docs/bench_results/fast_fade_ws5.md`:
    0/50 errors, det 1.00). This is the "10 Hz flutter session delivers via WS4 crawl" acceptance.
  * WS5.5 — the deployable coherent stack is clean above ~+3 dB SIR and breaks at 0 dB SIR
    (`docs/bench_results/qrm_ws5.md`: rung v4-7 FER 0.00 @ SIR +6, 1.00 @ SIR 0). This is the
    measurement that motivates the (gated) frame-level-excision proposal for the QAM path.

Own-acquisition throughout; the links are the consolidated build paths (never a hand-wired PHY).
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.rate_control import DEFAULT_LADDER
from channel_sim.profiles import carrier, make_profile


def _coherent(rate_idx: int):
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_qam import build_qam_link

    link = build_qam_link(DEFAULT_LADDER[rate_idx].turbo_config)
    ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=16, m=16))
    fs = ota.pm.audio_fs
    meta = link.modulate(np.zeros(link.code.k, dtype=int))[1]
    return link, ota, fs, meta


def _coherent_deliver(rate_idx, channel_factory, snr_db, seeds):
    """Frames delivered (decoded AND bit-exact) out of ``seeds`` on a coherent rung."""
    link, ota, fs, meta = _coherent(rate_idx)
    delivered = 0
    for s in range(seeds):
        rng = np.random.default_rng(4000 * _v4(rate_idx) + 17 * s)
        msg = rng.integers(0, 2, link.code.k)
        audio, _ = ota.transmit_burst([msg])
        lead = np.zeros(int(round(0.3 * fs)))
        tail = np.zeros(int(round(0.1 * fs)))
        tx = np.concatenate([lead, np.asarray(audio, dtype=float), tail])
        ch = channel_factory(fs, snr_db, s)
        try:
            results, _ = ota.receive_burst(ch(tx), meta, 1)
        except Exception:
            continue
        bits = getattr(results[0], "message_bits", None) if results and results[0] else None
        if bits is not None and np.array_equal(np.asarray(bits, dtype=int), msg):
            delivered += 1
    return delivered


@pytest.mark.parametrize("rung", [4, 5, 6])
def test_ws54_crawl_delivers_through_10hz_flutter(rung):
    """WS5.4: every shipped crawl rung is bit-exact through 10 Hz flutter at -5 dB@4k."""
    from modem.split_baud import SplitBaudLink, rung_config

    fs = 4000.0
    link = SplitBaudLink(rung_config(rung, message_len=96, fs=fs))
    seeds = 5
    delivered = det = 0
    for s in range(seeds):
        rng = np.random.default_rng(5000 * _v4(rung) + 17 * s)
        msg = rng.integers(0, 2, 96)
        tx = link.transmit(msg)
        ch = make_profile("flutter_10hz", fs=fs, snr4k_db=-5.0, seed=s)
        got, info = link.receive(ch(tx))
        if not np.isnan(info.metric):
            det += 1
        if got is not None and np.array_equal(np.asarray(got, dtype=int), msg):
            delivered += 1
    assert det == seeds, f"crawl rung {rung} lost acquisition on 10 Hz flutter ({det}/{seeds})"
    assert delivered == seeds, f"crawl rung {rung} not bit-exact on 10 Hz flutter ({delivered}/{seeds})"


def test_ws55_coherent_clean_above_carrier_cliff():
    """WS5.5: the coherent stack is clean at +6 dB SIR (C/S -6) — the carrier defense holds there."""
    def ch(fs, snr_db, seed):
        base = make_profile("awgn4k", fs=fs, snr4k_db=snr_db, seed=seed)
        return carrier(base, fs, c_over_s_db=-6.0, freq_offset_hz=1500.0, seed=seed)

    seeds = 5
    delivered = _coherent_deliver(13, ch, snr_db=10.0, seeds=seeds)
    assert delivered == seeds, f"coherent rung v4-7 should be clean at +6 dB SIR ({delivered}/{seeds})"


def test_ws55_coherent_breaks_at_0db_sir():
    """WS5.5: the shipped coherent stack does NOT survive 0 dB SIR (C/S 0) — frame-level
    excision (gated proposal, qrm_ws5.md) is what would be needed to close this."""
    def ch(fs, snr_db, seed):
        base = make_profile("awgn4k", fs=fs, snr4k_db=snr_db, seed=seed)
        return carrier(base, fs, c_over_s_db=0.0, freq_offset_hz=1500.0, seed=seed)

    seeds = 5
    delivered = _coherent_deliver(13, ch, snr_db=10.0, seeds=seeds)
    assert delivered == 0, (
        f"coherent rung v4-7 unexpectedly survived 0 dB SIR ({delivered}/{seeds}); "
        "if excision was wired into the QAM path, update qrm_ws5.md + this tripwire")


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))
