"""A sounding block's repeats must render and decode on BOTH PHY families.

`run_active_sounding.py --repeats N` means "key N decode trials at this rung and drive". For
the coherent rungs that is a genuine multi-frame burst behind one acquisition preamble. The
floor and robust families are **one frame per key-down by design** (`max_burst_frames == 1`),
so for them it must be N consecutive self-contained bursts in one key-down.

It was neither. Both `build_audio` and `extract_sounding_channel` called
``transmit_burst(msgs)`` directly, which RAISES on a robust rung given more than one message,
so the mid-ladder flight command

    python scripts/run_active_sounding.py --rungs 7,4 --repeats 3 ...

aborted before keying — and `--dry-run` did not catch it, because the dry run costs the plan
without rendering it. The failure was safe (nothing keyed) and total (no session).

The transmit and receive halves are a matched pair: the extractor builds its correlation
reference with `render_repeats`, so a change to one that is not made to the other makes every
capture unsearchable while still looking like a working harness. That is the CLAUDE.md
model-vs-emitter rule, and these tests are the assertion between them.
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
from channel_sim.profiles import make_profile  # noqa: E402

from active_sounding_plan import build_plan  # noqa: E402
import run_active_sounding as ras  # noqa: E402

#: The two rungs the 2026-09-23 Kiwi flight keys, and the coherent anchor as the control.
ROBUST = [4, 7]
COHERENT = 3


@pytest.mark.parametrize("rung", ROBUST + [COHERENT])
def test_the_flight_plan_command_renders(rung: int):
    """`build_audio` must not raise for the rungs and repeats the flight actually uses.

    This is the exact call that aborted the session: the plan is costed by `--dry-run` but
    only rendered here, so a family mismatch surfaces at the radio rather than at the desk.
    """
    plan = build_plan([rung], repeats=3)
    audio = ras.build_audio(plan)
    assert rung in audio
    keyed, k, fs = audio[rung]
    assert keyed.size > 0 and fs == RungLink(rung).fs
    assert k == RungLink(rung).k


@pytest.mark.parametrize("rung", ROBUST)
def test_robust_repeats_are_consecutive_single_frame_bursts(rung: int):
    """N repeats occupy N whole frame-airtimes — each its own preamble and bracket."""
    link = RungLink(rung)
    msgs = [ras.frame_bits(rung, link.k, i) for i in range(3)]
    keyed = ras.render_repeats(link, msgs)
    one = link.transmit_burst([msgs[0]])
    assert keyed.size == 3 * one.size, (
        f"rung {rung}: {keyed.size} samples for 3 repeats against {one.size} for one — "
        f"the repeats are not whole self-contained bursts"
    )
    assert np.array_equal(keyed[:one.size], one)


def test_coherent_repeats_stay_one_multi_frame_burst():
    """The coherent path must be byte-for-byte what it always was.

    `render_repeats` exists for the single-frame families; it must be a pure pass-through
    where a real burst is available, or it has changed the waveform of every coherent rung.
    """
    link = RungLink(COHERENT)
    msgs = [ras.frame_bits(COHERENT, link.k, i) for i in range(3)]
    assert np.array_equal(ras.render_repeats(link, msgs), link.transmit_burst(msgs))


@pytest.mark.parametrize("rung", ROBUST)
def test_every_repeat_decodes_back(rung: int):
    """The matched pair closes: what `render_repeats` keys, `decode_repeats` returns.

    Run at an SNR well above each rung's floor, so a failure here is the burst structure and
    not the channel — the point is that all THREE repeats are found, not that one is.
    """
    link = RungLink(rung)
    msgs = [ras.frame_bits(rung, link.k, i) for i in range(3)]
    keyed = ras.render_repeats(link, msgs)
    channel = make_profile("ccir_moderate", fs=link.fs, snr4k_db=0.0, seed=5,
                           single_shot=True)
    results, _info = ras.decode_repeats(link, channel(keyed), 3)
    assert len(results) == 3, f"rung {rung}: {len(results)} results for 3 repeats"
    exact = [bool(r.bits is not None
                  and np.array_equal(np.asarray(r.bits)[:link.k], msgs[i]))
             for i, r in enumerate(results)]
    assert all(exact), f"rung {rung}: repeats decoded {exact} at +0 dB@4k"


@pytest.mark.parametrize("rung", ROBUST)
def test_a_short_capture_fails_the_repeat_rather_than_raising(rung: int):
    """A truncated recording is a miss, not an exception — `receive_burst`'s contract.

    A real capture can end mid-block (the receiver dropped, the recording was cut), and the
    extractor must report that block as undecoded rather than abort the whole session's
    analysis.
    """
    link = RungLink(rung)
    msgs = [ras.frame_bits(rung, link.k, i) for i in range(3)]
    keyed = ras.render_repeats(link, msgs)
    truncated = keyed[:int(keyed.size * 0.5)]
    results, _info = ras.decode_repeats(link, truncated, 3)
    assert len(results) == 3
    assert results[-1].bits is None, "the cut-off repeat should be a miss"
