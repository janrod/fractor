"""The S2 mutual mirror is self-sustaining; our own fresh rx SNR releases it (`sim`; off by default).

Each end mirrors the other's robust rung and the mirror's only exit is the peer leaving the robust
family, which the peer's own mirror prevents: after a -18 dB fade lifts to +6 dB at 612 s both ends
stayed on rungs 6/7 for hundreds of seconds. `mirror_release_on_rx_snr` drops the mirror when our
measurement of the peer's last decoded frame selects a coherent rung.
"""
from dataclasses import replace

import pytest

import arq.protosim as ps
import arq.wallclock_sim as wcs


def _run(monkeypatch, on, seed=1):
    orig = wcs.build_stations

    def build(*a, **k):
        A, B = orig(*a, **k)
        for st in (A, B):
            st.link.mirror_release_on_rx_snr = on
        return A, B

    monkeypatch.setattr(wcs, "build_stations", build)
    sc = next(s for s in ps.deep_fade_scenarios() if s.name.startswith("fade+6-to--18"))
    # 6000 B, not the scenario's 3000: since rung 13 (2026-10-12) a 3 kB transfer at +6 dB is
    # delivered at 11.9 s, before the fade, so no mirror lock forms to be released. 6 kB straddles it.
    sc = replace(sc, payload_bytes=6000)
    return ps.run_one(sc, seed), ps.fade_lift_s(sc)


def test_release_ends_the_lock_after_the_fade_lifts(monkeypatch):
    # Seed 21 since option A (BACKLOG 2aa, 2026-12-05): a robust route's reply flies as the frame, and the lock forms on
    # far fewer seeds: clearly on 1 of seeds 1-36 (seed 21: 1023.8 -> 776.2 s), marginally on 2 (10, 16: 2.2 s each),
    # where on Yr v10 it formed on 5 of 1-12 (seed 5 off 777.1 = on 777.1 under A). Before: seed 5 since Yr v10
    # (2026-12-03; 1056.8 -> 775.7 s), seed 4 since rc-alpha (2026-11-28, `rc_alpha_2026-11-28.md`).
    off, lift = _run(monkeypatch, False, seed=21)
    on, _ = _run(monkeypatch, True, seed=21)
    assert off["delivery_complete"] and on["delivery_complete"] and on["bit_exact"]
    assert all(v["ok"] for v in on["invariants"].values())
    assert on["t_delivered_s"] < off["t_delivered_s"]
    after = [rg for t, rg, _ in on["rung_history"]["initiator"] if t > lift]
    assert any(rg not in (4, 5, 6, 7, 8, 9) for rg in after)   # it left the robust family


def _deep_robust(monkeypatch, within, seed=1):
    orig = wcs.build_stations

    def build(*a, **k):
        A, B = orig(*a, **k)
        for st in (A, B):
            st.link.mirror_release_within_robust = within
        return A, B

    monkeypatch.setattr(wcs, "build_stations", build)
    sc = ps.Scenario.static("static-8-robust-3k", -8.0, robust_control=True, payload_bytes=3000,
                            max_virtual_s=7200.0, progress_window_s=1800.0)
    return ps.run_one(sc, seed)


def test_the_release_also_works_inside_the_robust_family(monkeypatch):
    """Defect 2026-10-12 (`mirror_lock_2026-10-12.md`): at a static -8 dB the fade walk deepened to
    rung 5 and both ends mirrored it for the rest of the session (one payload byte per frame) while
    measuring -8.5 dB, which selects rung 7; the coherent-only release could not fire. Releasing to
    a SHALLOWER robust rung our own fresh measurement selects ends it."""
    # The defect on the pre-v5 protocol (release off never completed, seed 1: 0 against 29.35 bps) went
    # with B7's baseline arm. On v5 (W-v5 B4, 2026-10-22) a locked session still completes, since
    # compact DATA carries 5 bytes a frame, and the walk reaches rung 5 on 3 of seeds 1-8. Where it does, the release leaves rung 5 and
    # pays: seeds 4/6/8 36.4/40.1/40.1 -> 48.1/49.1/51.3 bps. Since 2h's fix (2026-11-10: a robust CONNECT_ACK no longer
    # feeds the mirror) the walk reaches rung 5 on 1 of seeds 1-12 against 4 before; seed 12 did, 58.5 -> 67.0 bps. Since
    # one coherent CONNECT before robust establishment and the obedience snapshot (2026-11-11) it reaches rung 5 on 3 of
    # seeds 1-24 (4, 19, 21), and the release takes each off it: 72.2/60.1/59.5 -> 83.3/69.1/68.5 bps.
    # Since rc-alpha (2026-11-28, `rc_alpha_2026-11-28.md`) the lock does not form: with rung 7 priced on its train the
    # session flies rungs 3 and 7 only, release on or off, on every one of seeds 1-24 (96.9 bps each). The guard is now
    # that it stays gone, and that the release costs nothing where it has nothing to release.
    off = _deep_robust(monkeypatch, False, seed=4)
    on = _deep_robust(monkeypatch, True, seed=4)
    assert 5 not in {rg for _t, rg, _n in off["rung_history"]["initiator"]}
    assert 5 not in {rg for _t, rg, _n in on["rung_history"]["initiator"]}
    assert on["bit_exact"] and on["goodput_bps"] >= off["goodput_bps"]


def test_the_robust_family_release_is_on_by_default():
    from arq.link import AdaptiveLink
    link = AdaptiveLink(robust_control=True)
    assert link.mirror_release_within_robust is True


def test_the_release_takes_its_margin_on_the_measurement_not_the_floor():
    """Refined 2026-10-13 (`mirror_release_refined_2026-10-13.md`): release when the controller, given
    the measurement 1 dB worse, still picks a rung shallower than the mirrored one. At -5 dB that is
    a mid robust rung, so a mirrored rung 6 is released; at -21 dB it is rung 6 itself, so not."""
    from arq.link import AdaptiveLink
    link = AdaptiveLink(robust_control=True)
    link._last_rx_snr = -5.0
    assert link._rx_says_shallower_than(6)
    link._last_rx_snr = -21.0
    assert not link._rx_says_shallower_than(6)


def test_the_release_lands_on_the_measured_rung_by_default():
    from arq.link import AdaptiveLink
    assert AdaptiveLink(robust_control=True).mirror_release_to_measured is True


def test_a_stale_coherent_report_does_not_take_the_release():
    """S2-r8 (`s2r8_strand_2026-10-16.md`): the peer's frames arrive on robust rung 7 and our own
    measurement, 1 dB worse, selects a shallower robust rung. If the peer's report would hand the rung
    to the COHERENT family, that report is stale (a deaf peer decays it 0.5 dB a window): mirror the
    measured rung, so we stay robust. A peer commanding a robust rung is fresh: release to it, as
    shipped since 2026-10-13."""
    from arq.link import AdaptiveLink
    from arq.rate_control import DEFAULT_LADDER
    from arq.tests._report import report
    link = AdaptiveLink(robust_control=True)
    link._peer_tx_rung = 7
    # -3 dB (was -6): with rung 7 priced on its train (step 3) the map no longer picks rung 9 at -7 dB; 1 dB worse than
    # -3 selects rung 8, the shallower robust rung this test needs (rc-alpha, 2026-11-28).
    link._last_rx_snr = -3.0
    q = link._rx_shallower_rung(7)
    assert q is not None and DEFAULT_LADDER[q].mode == "robust"
    report(link, 6.0)                                        # stale: commands a coherent rung
    assert DEFAULT_LADDER[link._rung_for(link._peer_snr)].mode != "robust"
    assert link._peer_fade_mirror() == q
    report(link, -8.0)                                       # fresh: commands a robust rung
    assert DEFAULT_LADDER[link._rung_for(link._peer_snr)].mode == "robust"
    assert link._peer_fade_mirror() is None
    report(link, 6.0)
    link.mirror_release_to_measured = False                  # the off switch restores 2026-10-13
    assert link._peer_fade_mirror() is None


@pytest.mark.slow
def test_the_traced_fade_seed_no_longer_strands(monkeypatch):
    """The standing matrix's 20 kB fade to -6 dB, seed 8: it stranded (0 B, given up at 1089 s) with the
    release landing on the stale report, and delivers with it on the measured rung (and, since v7, without)."""
    import arq.protosim as ps
    import arq.wallclock_sim as wcs
    sc = next(s for s in ps.default_scenarios() if s.name == "fade+6-to--6@10s")
    out = {}
    for on in (False, True):
        orig = wcs.build_stations

        def build(*a, on=on, orig=orig, **k):
            A, B = orig(*a, **k)
            for st in (A, B):
                st.link.mirror_release_to_measured = on
            return A, B
        monkeypatch.setattr(wcs, "build_stations", build)
        monkeypatch.setattr(ps._wcs, "build_stations", build)
        out[on] = ps.run_one(sc, 8)
    # Since frame v7 (2026-11-09) the release-off arm delivers too (678 s; d7ce8e1 strands): the strand was
    # partly the old re-cut wait. Whether the release still earns its place is an owner item (BACKLOG, H-hold7).
    assert out[False]["delivery_complete"] and out[False]["bit_exact"]
    assert out[True]["delivery_complete"] and out[True]["bit_exact"]
    assert all(v["ok"] for v in out[True]["invariants"].values())


def test_a_peer_on_the_rung_we_commanded_obeyed_and_is_not_mirrored():
    """2d (owner 2026-11-11): at the rung 10/8 boundary the peer keyed the rung 8 our own report commanded, the mirror
    read a fade and the 900 s hold kept this end on rung 8 (stack-sim -2 dB@4k: 1183 s). A frame on a rung we commanded
    is not mirror evidence, a command the dead-rung ledger moved included (BACKLOG 2v, owner 2026-11-30: skipping the
    ledger's moves, a rule kept from the silence term's decayed reports, mirrored a peer obeying our moved rung 4 onto
    our DATA below its floor, `docs/bench_results/rung4_lock_2v_2026-11-30.md`)."""
    from arq.link import AdaptiveLink
    link = AdaptiveLink(robust_control=True, adaptive=True)
    snr8 = next(s for s in [x / 10 for x in range(-60, 60)] if link._rung_for(s, None, keyer="peer") == 8)
    link._reported_snr = snr8                    # a report of a path we hear commands rung 8
    link._peer_tx_rung = 8
    assert link._peer_fade_mirror() is None and link.fade_fallback_rung is None
    link._peer_tx_rung = 6                       # a robust rung we never commanded is still the peer's fallback
    assert link._peer_fade_mirror() == 6
