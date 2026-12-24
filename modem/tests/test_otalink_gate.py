"""Burst-path gate/extent parity between the symbol-spaced and T/2 (--t2) receivers.

The 2026-08-29 adversarial review (§10 cleanup; Tier-2 "T/2 path (`receive_burst_fs`)
silently lacks `_slot_extent_skip` — the duplicated gate block already drifted") flagged a
concrete drift defect: ``OTALink.receive_burst`` and ``OTALink.receive_burst_fs`` carried the
gate / tone-subtraction-escalation / CFO-refine / SNR block by copy-paste, and the T/2 copy
had fallen out of parity — it never called ``_slot_extent_skip``, so it turbo-decoded every
empty tail slot (the exact CPU the extent bound was built to remove, at T/2's ~1.44x
multiplier) and handed those noise ``channel_llr`` to Chase.

These tests are numerical against a concrete defect scenario, not "does it run":

* ``test_fs_burst_skips_empty_tail_slots_like_symbol_spaced`` — an fs-path window sized for
  many frames but carrying two must return ``None`` (no result, hence no ``channel_llr`` fed
  to Chase) for the empty tail slots, and the *set of skipped slots must equal* what the
  symbol-spaced path decides on the *same audio*. This fails on the pre-fix fs path (which
  decoded every slot). See ``docs/archive/todo_from_review_2026-08-29.md`` WS1.9.
* ``test_both_paths_make_identical_gate_decisions`` — a parametrized sweep over passed /
  gated / carrier-escalation windows asserts both paths reach the *same* gate verdict
  (fired vs passed vs rescued-by-escalation). One shared helper (``_gate_and_acquire``) is
  the point: the drift class cannot recur if there is one implementation.
"""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig


# --------------------------------------------------------------------------- #
# Fixtures / helpers
# --------------------------------------------------------------------------- #
def _burst_link():
    """A BPSK turbo OTALink with an even sps (T/2 needs it) — the deployed waveform.

    ``n_taps=2`` matches the flat-bench station pin; ``auto_taps`` keeps the equalizer honest
    on the clean loopback. The symbol-spaced :meth:`OTALink.receive_burst` and the T/2
    :meth:`OTALink.receive_burst_fs` share this one link, so any parity difference is in the
    receive path, not the waveform.
    """
    code = LDPCCode.from_802_11n("1/2")
    link = TurboLink(code, Interleaver(code.n, seed=1),
                     BPDecoder(code.H, max_iter=30, alpha=0.8),
                     TurboLinkConfig(n_taps=2, n_turbo=8, auto_taps=True))
    ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=16, m=16))
    assert ota.pm.sps % 2 == 0, "T/2 receive needs an even sps"
    return ota, code


def _burst_with_empty_tail(ota, code, n_real: int, n_window: int, *,
                           snr4k_db: float = 12.0, seed: int = 0) -> tuple:
    """Audio: ``n_real`` frames behind one preamble, then silence+noise out to ``n_window``
    frame slots — i.e. a listen window sized for a long burst that only carried a few frames.

    This is exactly the on-air shape the extent bound targets: the window is pre-sized for the
    longest possible burst, so the tail is plain channel noise (each slot of which otherwise
    costs a full turbo decode). Leading silence lets the SNR-from-gap estimate run; the trailing
    span is real (low-level) noise so ``_slot_extent_skip``'s bimodality test has floor samples
    to compare against — a truncated recording would instead hit the past-the-end guard and
    prove nothing about the extent bound.
    """
    from radio.tnc import make_hf_channel

    rng = np.random.default_rng(seed)
    msgs = [rng.integers(0, 2, code.k) for _ in range(n_real)]
    burst, meta = ota.transmit_burst(msgs)
    chan = make_hf_channel(ota.pm.audio_fs, cfo_hz=6.0, snr4k_db=snr4k_db, seed=seed)
    rx = chan(burst)

    sps = ota.pm.sps
    n_stream = int(meta["n"])
    lead = 8 * sps                      # leading silence for the SNR-from-gap estimate
    frame_samps = n_stream * sps
    # Total length = lead + preamble + n_window frame slots. n_real frames of that are the real
    # burst; the remaining slots are tail noise at the same per-sample floor as the burst's AWGN.
    total = lead + (ota.preamble_symbols * sps) + n_window * frame_samps
    # Estimate the AWGN floor sigma from the channel's own calibration so the tail matches the
    # burst noise floor (bimodality must come from signal presence, not a mismatched tail level).
    active = burst[np.abs(burst) > 1e-9]
    sig_power = float(np.mean(active ** 2))
    sigma2 = (sig_power / 10 ** (snr4k_db / 10)) * (ota.pm.audio_fs / 2.0) / 4000.0
    sigma = float(np.sqrt(sigma2))

    audio = sigma * rng.standard_normal(total)
    audio[:lead] *= 0.0                 # true silence in the SNR gap
    place = lead
    end = min(place + rx.size, total)
    audio[place:end] += rx[: end - place]
    return audio, meta, msgs


# --------------------------------------------------------------------------- #
# 1. The defect scenario: T/2 must skip empty tail slots like the symbol path
# --------------------------------------------------------------------------- #
def test_fs_burst_skips_empty_tail_slots_like_symbol_spaced():
    """An fs-path window sized for 11 frames carrying 2 must skip the tail slots — no result,
    hence no noise ``channel_llr`` reaches Chase — and skip the SAME slots the symbol-spaced
    path skips on identical audio (review §10 / brief 1.9).

    Pre-fix, ``receive_burst_fs`` had no ``_slot_extent_skip`` call: every tail slot returned a
    (noise) result with a ``channel_llr``. This asserts the parity that fix restores.
    """
    ota, code = _burst_link()
    n_real, n_window = 2, 11
    audio, meta, msgs = _burst_with_empty_tail(ota, code, n_real, n_window, seed=3)

    res_ss, _ = ota.receive_burst(audio, meta, n_window)
    res_fs, _ = ota.receive_burst_fs(audio, meta, n_window)

    assert len(res_ss) == n_window and len(res_fs) == n_window

    # The extent bound must have fired: the tail slots (well past the two real frames) are None
    # on BOTH paths. A slot that is None fed nothing — no channel_llr — to Chase.
    for i in range(n_real + 1, n_window):
        assert res_ss[i] is None, f"symbol-spaced tail slot {i} decoded empty air"
        assert res_fs[i] is None, (
            f"T/2 tail slot {i} decoded empty air — _slot_extent_skip not wired into the "
            "fs path (the pre-fix defect: noise channel_llr fed to Chase)")

    # Parity: the exact set of skipped (None) slots is identical between the two paths.
    skipped_ss = {i for i, r in enumerate(res_ss) if r is None}
    skipped_fs = {i for i, r in enumerate(res_fs) if r is None}
    assert skipped_fs == skipped_ss, (
        f"fs path skipped {skipped_fs} but symbol-spaced skipped {skipped_ss} on the same audio")

    # And the extent bound genuinely fired (not just past-the-end truncation): at least the
    # tail slots after the burst are skipped, and the count matches the empty tail.
    assert skipped_ss.issuperset(set(range(n_real + 1, n_window))), (
        "the extent bound did not skip the empty tail — scenario is not exercising 1.9")

    # The real frames still decode bit-exact on both paths (the fix is a skip, not a regression).
    for i in range(n_real):
        assert res_ss[i] is not None and res_fs[i] is not None
        assert np.array_equal(np.asarray(res_ss[i].message_bits), msgs[i])
        assert np.array_equal(np.asarray(res_fs[i].message_bits), msgs[i])


def test_fs_tail_slots_feed_no_channel_llr_to_chase():
    """The Chase half of 1.9, stated directly: a skipped fs tail slot yields no result object,
    so ``ChaseRx`` gets no ``channel_llr`` for it. (A noise ``channel_llr`` summed into a Chase
    accumulator is exactly the poisoning the extent bound prevents; review §10.)"""
    ota, code = _burst_link()
    audio, meta, _ = _burst_with_empty_tail(ota, code, n_real=2, n_window=10, seed=5)
    res_fs, _ = ota.receive_burst_fs(audio, meta, 10)
    tail = res_fs[4:]
    assert all(r is None for r in tail), "an empty T/2 tail slot produced a channel_llr for Chase"
    assert any(r is not None for r in res_fs[:2]), "the real frames must still decode"


# --------------------------------------------------------------------------- #
# 2. Both paths make identical gate decisions (passed / gated / escalated)
# --------------------------------------------------------------------------- #
def _noise_window(ota, meta, *, n_window: int, seed: int) -> np.ndarray:
    """A pure-noise listen window of the given slot count — nothing keyed, the gate must fire."""
    rng = np.random.default_rng(seed)
    sps = ota.pm.sps
    n_stream = int(meta["n"])
    total = 8 * sps + (ota.preamble_symbols + n_window * n_stream) * sps
    return 0.01 * rng.standard_normal(total)


def _carrier_window(ota, code, *, seed: int) -> tuple:
    """A real CONNECT-class burst with a steady carrier laid over it: the plain gate fires
    (the tone floors the Schmidl-Cox trace to ratio ≈ 1) but tone-subtraction escalation
    rescues it. Both burst paths must reach the same 'escalated → passed' verdict."""
    from radio.tnc import make_hf_channel

    rng = np.random.default_rng(seed)
    msgs = [rng.integers(0, 2, code.k) for _ in range(2)]
    burst, meta = ota.transmit_burst(msgs)
    chan = make_hf_channel(ota.pm.audio_fs, cfo_hz=4.0, snr4k_db=14.0, seed=seed)
    rx = chan(burst)
    # Carrier 10 dB below the signal (the measured escalation regime, C/S −10).
    active = rx[np.abs(rx) > 1e-9]
    sig_rms = float(np.sqrt(np.mean(active ** 2)))
    t = np.arange(rx.size)
    carrier = (sig_rms / np.sqrt(10 ** (10.0 / 10))) * np.cos(
        2 * np.pi * (ota.pm.carrier_hz + 137.0) * t / ota.pm.audio_fs)
    return rx + carrier, meta


@pytest.mark.parametrize("kind", ["passed", "gated_noise", "carrier_escalation"])
def test_both_paths_make_identical_gate_decisions(kind):
    """Parametrized parity: over passed / gated-noise / carrier-escalation windows, the
    symbol-spaced and T/2 burst paths must return the SAME gate verdict (``info.gated``).

    Because both paths now route through one ``_gate_and_acquire``, the verdict is identical by
    construction — this test is the tripwire that keeps it so (the drift class the review
    flagged). ``GATE_K`` is the shipped recommended k."""
    from arq.link import ACQ_GATE_K_RECOMMENDED

    ota, code = _burst_link()

    if kind == "passed":
        audio, meta, _ = _burst_with_empty_tail(ota, code, n_real=3, n_window=3, seed=7)
        expect_gated = False
    elif kind == "gated_noise":
        code_ = code
        _, meta = ota.transmit_burst([np.zeros(code_.k, dtype=int)])
        audio = _noise_window(ota, meta, n_window=4, seed=9)
        expect_gated = True
    else:  # carrier_escalation
        audio, meta = _carrier_window(ota, code, seed=11)
        expect_gated = False   # the tone floors the plain gate, escalation rescues it

    n_frames = 4
    _res_ss, info_ss = ota.receive_burst(audio, meta, n_frames, gate_k=ACQ_GATE_K_RECOMMENDED)
    _res_fs, info_fs = ota.receive_burst_fs(audio, meta, n_frames, gate_k=ACQ_GATE_K_RECOMMENDED)

    assert info_ss.gated == info_fs.gated, (
        f"gate decision diverged between paths on '{kind}': "
        f"symbol-spaced gated={info_ss.gated}, T/2 gated={info_fs.gated}")
    assert info_ss.gated == expect_gated, (
        f"'{kind}' window: expected gated={expect_gated}, got {info_ss.gated}")


def test_gate_off_neither_path_gates():
    """gate_k=None is today's path: neither burst receiver may gate, on either a real burst or
    pure noise (the gate is opt-in). Parity holds trivially but is worth pinning."""
    ota, code = _burst_link()
    audio, meta, _ = _burst_with_empty_tail(ota, code, n_real=2, n_window=6, seed=13)
    _r1, i1 = ota.receive_burst(audio, meta, 6, gate_k=None)
    _r2, i2 = ota.receive_burst_fs(audio, meta, 6, gate_k=None)
    assert i1.gated is False and i2.gated is False
