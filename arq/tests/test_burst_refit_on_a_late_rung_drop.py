"""A burst built before a rung drop is RE-CUT, not refused. H6, fixed 2026-09-25.

The ladder has two facts a cut must agree with -- block size ``k`` and burst capacity --
and only the first used to reach the transmitter. The station builds an action on one turn
and keys it on the next, with ``on_peer_report`` running in between, so a three-frame burst
built under rung 3's cap of 64 could reach ``transmit`` at rung 7's cap of 1. ``transmit``
refused it -- correctly -- and the exception escaped into the session loop and killed the
session.

``arq.link.refit_for_rung`` now runs at every key site and re-cuts the burst through
``TurnSession.refit_burst``. It RE-CUTS rather than trims because shortening a burst moves
the flags on every kept frame, not just the announced ``burst_len``: ``end_of_turn`` is the
turn handoff and must ride the new last frame, ``more_fragments``/``more_queued`` derive
from ``remaining_after``, and ``stream_complete`` marks only the frame carrying the final
chunk -- which a trim can discard while leaving the marker behind.

These were two ``xfail(strict=True)`` until the gate was taken (owner, 2026-09-25, as C1's
prerequisite). They are kept as positive assertions rather than deleted: the invariant they
state -- no burst reaches the transmitter that its rung cannot key -- is what a future
ladder change would break silently.
"""


from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import pytest

from arq.par_bench import prose_payload
from arq.wallclock_sim import (
    CpuModel, PttModel, RadioChannel, WallClockSim, build_stations,
)


# One session, three claims. The 0 dB family-crossing session below was run three times with
# identical arguments -- twice here and once in `test_wallclock_sim.py` -- at ~78 s each. It is
# seeded and deterministic, so it now runs ONCE per module (the `xdist_group` keeps every
# consumer on one worker under `-n`) with the transmit spy installed for its whole run, and
# each test reads the claim it owns off the shared record.
pytestmark = pytest.mark.xdist_group("zero_db_family_crossing_session")


@pytest.fixture(scope="module")
def zero_db_session():
    """The 0 dB@4k session across the 48 kHz / 4 kHz family boundary, run once.

    Operating point: 600 B prose, max_burst 8, 0 dB@4k, 8 Hz CFO, seed 1, streaming,
    20 key-downs, 2000 virtual s. Every burst handed to `AdaptiveLink.transmit` is recorded as
    (frames, cap of the rung `transmit_rung` will ACTUALLY choose) -- `transmit_rung`, not
    `tx_rung`, because the two differ for exactly the bursts that matter: control is
    anchor-pinned and a `built_k` mismatch retargets.
    """
    import arq.link as link_mod

    seen: list[tuple[int, int]] = []
    original = link_mod.AdaptiveLink.transmit

    def spy(self, frames, built_k=None):
        rung = self.transmit_rung(frames, built_k)
        seen.append((len(frames), self.link(rung).max_burst_frames))
        return original(self, frames, built_k=built_k)

    link_mod.AdaptiveLink.transmit = spy
    try:
        # Without rung 10 (BACKLOG P-mid, 2026-10-08): it holds 0 dB@4k coherently, so with it on
        # the ladder this session never crosses the family boundary it exists to exercise.
        from arq.phy import session_rungs
        a, b = build_stations(prose_payload(600), doppler=None, max_burst=8,
                              rungs=[r for r in session_rungs() if r != 10])
        ch = RadioChannel(a.fs, snr4k_db=0.0, cfo_hz=8.0, seed=1)
        res = WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=1.0),
                           max_keydowns=20, streaming=True, max_virtual_s=2000.0).run()
    finally:
        link_mod.AdaptiveLink.transmit = original
    return a, ch, res, seen


@pytest.mark.slow
def test_a_zero_db_session_survives_the_drop_onto_rung_19(zero_db_session):
    """The original reproduction: a real 0 dB session across the family boundary.

    Reduced to the one claim that used to fail — that the session keys at all rather than dying
    on the ValueError. The no-mid-rungs control (rung 7 filtered out of `session_rungs()`)
    completed before the fix and must still complete after it; that is covered by the rest of
    `test_wallclock_sim.py`, which runs the same stations without the family crossing.
    """
    _, _, res, _ = zero_db_session
    assert [ev for ev in res.timeline if ev.kind == "tx"], "the session never keyed"


@pytest.mark.slow
def test_the_transmitter_is_never_handed_a_burst_the_rung_cannot_key(zero_db_session):
    """The invariant the fix establishes, stated directly.

    Every burst reaching `AdaptiveLink.transmit` fits the rung it will be keyed at. Asserted
    against `transmit_rung` -- the rung transmit will ACTUALLY choose -- rather than `tx_rung`,
    because the two differ for exactly the bursts that matter: control is anchor-pinned and a
    `built_k` mismatch retargets. Checking `tx_rung` would pass while the raise stayed reachable.
    """
    _, _, _, seen = zero_db_session
    assert seen, "the spy saw no transmit call -- the claim below would hold vacuously"
    over = [(n, cap) for n, cap in seen if n > cap]
    assert not over, f"bursts handed to transmit that the rung cannot key: {over}"


# Moved here from `test_wallclock_sim.py` (2026-10-04) because it runs the same session. The
# xfail it once carried came off on 2026-09-26: H6 closed the late-rung-drop burst hole, the
# test went XPASS exactly as the marker predicted, and the marker is gone.
@pytest.mark.slow
def test_mixed_ladder_session_crossing_the_family_boundary_is_timed_correctly(zero_db_session):
    """Every emission of a real 0 dB session is charged at the rate its own rung keyed.

    0 dB@4k on the default ladder is the crossover the acceptance ``--full`` §F leg runs
    (+4 dB selects rung v4-4 at 48 kHz, 0 dB selects the 4 kHz crawl family), so the session keys
    both families and the anchor-rate cache is live rather than latent. The invariant asserted
    per emission is the identity the cache broke: charged duration == samples keyed / that
    rung's own fs.
    """
    a, ch, res, _ = zero_db_session
    txs = [ev for ev in res.timeline if ev.kind == "tx"]
    assert txs, "the session never keyed"
    ems = {round(e.t_start, 4): e for e in ch.emissions}
    for ev in txs:
        em = ems[round(ev.t, 4)]
        rung_fs = a.link.link(ev.detail["rung"]).fs
        assert em.fs_tx == pytest.approx(rung_fs), (
            f"emission at t={ev.t} keyed rung {ev.detail['rung']} (fs {rung_fs}) but was "
            f"recorded at fs_tx {em.fs_tx}")
        assert ev.detail["airtime_s"] == pytest.approx(em.n_tx / rung_fs, abs=5e-4)
        assert em.t_end - em.t_start == pytest.approx(em.n_tx / rung_fs, abs=5e-4)
    # Non-vacuity: the session must actually have crossed the 48 kHz/4 kHz boundary, or the
    # test is asserting the identity on a single-rate run where it holds trivially.
    rates = {a.link.link(ev.detail["rung"]).fs for ev in txs}
    assert rates == {48000.0, 4000.0}, f"the session never crossed the family boundary: {rates}"
