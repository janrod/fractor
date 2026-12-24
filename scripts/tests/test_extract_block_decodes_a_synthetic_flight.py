"""The morning's ANALYSIS path, on the rungs the flight actually keys.

`extract_sounding_channel.extract_block` is what turns a KiwiSDR recording into a result. Its
own docstring says the pipeline is exercised without radios by
`modem/tests/test_wideband_channel.py` — but that file tests the channel machinery on the
coherent `PassbandModem`, and never calls `extract_block` at all. So the per-rung path was
untested end to end, and it carried the same `transmit_burst(msgs)` defect as the
transmitter: three call sites that RAISE on a robust rung with `repeats > 1`.

This builds a Kiwi-like recording of a real keyed block — lag, frequency offset and noise —
and requires `extract_block` to find it and decode every repeat bit-exact.

**On what this does and does not prove.** The recording is synthesised through the
extractor's own forward model, so the ALIGNMENT half is partly circular and this test cannot
claim the reference is right in absolute terms — `test_wideband_channel.py` and the real
2026-09-21 captures carry that. What is not circular is the decode: it runs
`recording_to_audio` -> `decode_repeats` -> `RungLink.receive_burst` and scores bit-exactness
against the payload `frame_bits` seeds, which is exactly the path that was broken, plus the
never-transmitted decoy control that made the first ionospheric decode credible.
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

from arq.phy import RungLink  # noqa: E402

import run_active_sounding as ras  # noqa: E402
from extract_sounding_channel import (  # noqa: E402
    WORK_FS, extract_block, reference_baseband, waveform_carrier_hz,
)

#: The flight's two rungs (`flight_plan_kiwi_2026-09-23.md`).
FLIGHT_RUNGS = [4, 7]


def _kiwi_recording(rung: int, repeats: int, *, lead_s: float = 3.0,
                    cfo_hz: float = 2.5, snr_db: float = 30.0, seed: int = 11):
    """A receiver's IQ of one keyed block: our own audio, delayed, shifted and noisy."""
    link = RungLink(rung)
    msgs = [ras.frame_bits(rung, link.k, i) for i in range(repeats)]
    keyed = ras.render_repeats(link, msgs)
    fc = waveform_carrier_hz(keyed, float(link.fs))
    ref = reference_baseband(keyed, float(link.fs), carrier_hz=fc)

    n = np.arange(ref.size)
    shifted = ref * np.exp(2j * np.pi * cfo_hz * n / WORK_FS)

    rng = np.random.default_rng(seed)
    lead = int(lead_s * WORK_FS)
    rec = np.zeros(lead + shifted.size + lead, dtype=complex)
    rec[lead:lead + shifted.size] = shifted

    p = float(np.mean(np.abs(shifted) ** 2))
    sigma = np.sqrt(p / (2.0 * 10 ** (snr_db / 10.0)))
    rec += sigma * (rng.standard_normal(rec.size) + 1j * rng.standard_normal(rec.size))
    return rec, msgs


def _block(rung: int) -> dict:
    """A manifest block as `run_active_sounding` writes it today: a split-baud block records
    the preamble it keyed (owner gate 9, 2026-09-28), which is what the extractor builds."""
    from active_sounding_plan import preamble_len_of
    blk = {"rung": rung, "repeats": 3, "drive": 1.0, "index": 0}
    pre = preamble_len_of(RungLink(rung))
    if pre is not None:
        blk["preamble_len"] = pre
        blk["k"] = int(RungLink(rung).k)       # recorded since v8 (rung 4's DATA block moved 96 -> 448)
    return blk


@pytest.mark.parametrize("rung", FLIGHT_RUNGS)
def test_a_keyed_block_is_found_and_every_repeat_decodes(rung: int):
    """`--repeats 3` on a robust rung: three frames keyed, three frames read back.

    `frames_bit_exact` is the number the flight is actually for.
    """
    rec, msgs = _kiwi_recording(rung, 3)
    out = extract_block(rec, _block(rung),
                        n_taps=12, n_decoys=0)
    # "ok" = the correlator aligned and a channel was measured too; "decoded" = it did not,
    # and the rung's own acquisition read the frames anyway. Both are successes and the
    # second is the common case on these long bursts: a rung-7 block at +30 dB with NO
    # frequency offset correlates 0.106 with its peak on the wrong sample.
    assert out["status"] in ("ok", "decoded"), f"rung {rung}: block not extracted — {out}"
    assert out["frames"] == 3
    assert out["frames_bit_exact"] == 3, (
        f"rung {rung}: {out['frames_bit_exact']}/3 repeats decoded from a +30 dB "
        f"synthetic capture — the analysis cannot read what the flight keys"
    )
    assert out["snr4k_inburst_db"] is not None, "a decoded frame must carry its in-burst SNR"


@pytest.mark.parametrize("rung", FLIGHT_RUNGS)
def test_an_empty_recording_is_reported_absent_not_decoded(rung: int):
    """The control. Pure noise must not produce a decode or a channel estimate.

    A harness that reports a result from an empty band has printed a finding from nothing
    before in this repo — twice, from captures that cleared a presence gate.
    """
    rng = np.random.default_rng(5)
    n = int(90.0 * WORK_FS)
    rec = (rng.standard_normal(n) + 1j * rng.standard_normal(n)).astype(complex)
    out = extract_block(rec, _block(rung),
                        n_taps=12, n_decoys=0)
    assert out["status"] != "ok", (
        f"rung {rung}: pure noise extracted as a result — {out}"
    )
    assert out.get("frames_bit_exact", 0) == 0


def test_the_decoy_control_runs_on_a_robust_rung():
    """Decoys are built with the same renderer, so they must work for the flight rungs too.

    `decoy_correlations` had its own `transmit_burst(msgs)` call and would have raised on
    rung 7 at `--repeats 3`, taking out the presence control specifically — the one thing
    that separates "too weak to measure" from "not there".
    """
    from extract_sounding_channel import decoy_correlations

    rec, _msgs = _kiwi_recording(7, 3)
    link = RungLink(7)
    dec = decoy_correlations(rec, {"rung": 7, "repeats": 3}, link, n_decoys=4)
    assert dec.size == 4, f"decoy control did not run: {dec}"
    assert np.all(dec < 0.9), "a never-transmitted payload correlated like the real one"


def test_a_legacy_rung5_block_is_extracted_not_raised():
    """A rung-5 block that records no payload predates the 2026-10-02 re-point and decodes as the 50-baud BFSK
    arm (`keyed_spec` -> an `ArmLink`); `extract_block` read `link.name` off it and raised (found 2026-11-06)."""
    from active_sounding_plan import keyed_spec, link_for
    blk = {"rung": 5, "repeats": 1, "drive": 1.0, "index": 0}
    spec = keyed_spec(blk)
    assert isinstance(spec, str) and spec.startswith("17-b50")
    link = link_for(spec)
    rec = np.zeros(int(2.0 * WORK_FS) + int(link.frame_airtime_s * WORK_FS), dtype=complex)
    out = extract_block(rec, blk, n_taps=12, n_decoys=0)
    assert out["rung"] == 5 and out["rung_name"].startswith("arm ")


@pytest.mark.slow
@pytest.mark.parametrize("rung", [14, 5, 13, 11, 12, 2, 0, 15])   # rung 1 deleted 2026-12-10
def test_every_rung_never_flown_on_real_hf_is_read_back_from_a_synthetic_kiwi_block(rung: int):
    """The rungs the next sounding flight keys (A-sky): a block as `run_active_sounding` records it (preamble and
    payload) is extracted and every repeat decodes bit-exact from a +30 dB synthetic receiver capture."""
    from active_sounding_plan import link_for, payload_of, preamble_len_of
    blk = {"rung": rung, "repeats": 3, "drive": 1.0, "index": 0}
    pre, pay = preamble_len_of(link_for(rung)), payload_of(link_for(rung))
    if pre is not None:
        blk["preamble_len"] = pre
    if pay is not None:
        blk["payload"] = pay
    rec, msgs = _kiwi_recording(rung, 3)
    out = extract_block(rec, blk, n_taps=12, n_decoys=0)
    assert out["status"] in ("ok", "decoded"), out
    assert out["frames_bit_exact"] == 3, out
