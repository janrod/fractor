"""Candidate (i) of the short-control arming mismatch (`sim`, protosim; off by default).

An unarmed listener never tried the short control format, so a peer's A7 short control was deaf
until this end's own silence run armed it -- on an asymmetric 0 dB path the session never
completed. Trying the short frame LAST, after every coded pass failed, fixes that; but its
``rate_idx`` is the short geometry's rung (19), not the peer's fallback rung, and feeding it to the
S2 mirror ratcheted both ends onto rung 7 (fade+6-to-0 at 0.74x, 16 seeds). Both halves pinned.
"""
import arq.protosim as ps
import arq.wallclock_sim as wcs


def _run(monkeypatch, scenario, seed, last, no_mirror):
    orig = wcs.build_stations

    def build(*a, **k):
        A, B = orig(*a, **k)
        for st in (A, B):
            st.link.short_control_last = last
            st.link.short_control_last_no_mirror = no_mirror
            st.link.mirror_release_on_rx_snr = False   # isolate (1)/(2); the release is on by default
        return A, B

    monkeypatch.setattr(wcs, "build_stations", build)
    return ps.run_one(scenario, seed)


def _asym():
    return ps.Scenario.static("s0-ba3r", 0.0, ba_offset_db=-3.0, robust_control=True)


def _fade0():
    return next(s for s in ps.default_scenarios() if s.name.startswith("fade+6-to-0"))


def test_an_unarmed_listener_hears_short_control_under_h_ctl(monkeypatch):
    """The defect this file was written for: an unarmed listener was deaf to the peer's short control,
    and the asymmetric 0 dB session never completed. Under H-ctl (the protocol since W-v5 B4) every
    window scans the short frame, so the same listener hears it; the pre-H-ctl arm went with the
    switch after B7 (`v5_b7_falsifiers_2026-10-22.md`)."""
    r = _run(monkeypatch, _asym(), 1, False, False)
    assert r["delivery_complete"] and r["bit_exact"]


def test_short_control_last_completes_the_asymmetric_session_bit_exact(monkeypatch):
    r = _run(monkeypatch, _asym(), 1, True, True)
    assert r["delivery_complete"] and r["bit_exact"]
    assert all(v["ok"] for v in r["invariants"].values())


def test_a_rescued_short_frame_does_not_ratchet_the_mirror_onto_rung_19(monkeypatch):
    base = _run(monkeypatch, _fade0(), 1, False, False)
    ratchet = _run(monkeypatch, _fade0(), 1, True, False)
    fixed = _run(monkeypatch, _fade0(), 1, True, True)
    # Since rung 13 (2026-10-12) the base and ratchet arms both settle on rung 7 after the fade
    # (traced: 8 -> 25 x7 -> 19 ...), so their order is noise (38.7 vs 42.9 bps, one rung-25 frame);
    # the fixed arm leaves the robust family (8, 21) and delivers 98.3 bps. The guard that matters:
    # the fix beats both arms and stays bit-exact.
    assert fixed["goodput_bps"] >= max(base["goodput_bps"], ratchet["goodput_bps"])
    assert fixed["bit_exact"]
