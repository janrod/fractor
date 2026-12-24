"""``run_station_sim`` is a MIRROR of the deployed station — these are the anti-drift pins.

The harness's whole value is that it flies what ``scripts/stations/station_v0_03.py`` flies. A
mirror that has drifted is worse than no mirror, because it is cited: the pre-P1 harness built
its channel at the ANCHOR's sample rate and charged every key-down at it, so a 4 kHz robust
crawl burst met a 48 kHz-parameterised channel (**10.79 dB** more noise than its label) and was
charged **1/12th** of its true airtime. Both defects were invisible because nothing compared the
harness to the station (todo 1.12).

These tests compare them. They are cheap on purpose — a ladder and a config are objects, and the
airtime charge is one arithmetic identity per key-down.
"""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import scripts.run_station_sim as sim                                        # noqa: E402
from arq.compression import compress                                        # noqa: E402
from arq.phy import RungLink                                                # noqa: E402


def _station_args(**over):
    """The station's own argparse namespace, defaults matching ``station_v0_03``'s parser."""
    import argparse
    base = dict(role="responder", message="", pinned=False, no_chase=False, t2=False,
                acq_gate=None, acq_gate_audit=0, robust_establish=False, allow_cross_fs=False,
                session_id=42, callsign="N0CALL", max_burst=16)
    base.update(over)
    return argparse.Namespace(**base)


@pytest.mark.parametrize("robust_establish", [False, True])
@pytest.mark.parametrize("allow_cross_fs", [False, True])
def test_the_harness_ladder_matches_the_station_ladder(allow_cross_fs, robust_establish):
    """The permanent anti-drift assertion: same flags in, same ladder and same TurnConfig out.

    Four facts, and each of them was wrong in the harness at some point: the **ladder** (the
    station filters to the anchor's sample rate unless ``--allow-cross-fs``; the harness did
    not filter at all), the **capture rate** (the rate a burst is recorded at, which must be the
    ladder's widest or a 4 kHz capture destroys the top half of a coherent burst), and the two
    per-rung facts the listen windows are priced from — ``airtime_of_rate`` and
    ``cold_start_frame_airtime_s``, which the harness's ``TurnConfig`` simply did not carry.
    """
    station = pytest.importorskip("scripts.stations.station_v0_03")
    s_link, s_session = station.build(_station_args(allow_cross_fs=allow_cross_fs,
                                                    robust_establish=robust_establish))
    # Since 2026-11-25 both ends are built by `arq.stack.build_stack`, the station's own wiring (step 1b); the pins
    # still compare the two outputs, so a harness argument that diverged from the station's flag would show here.
    (h_link, h_session), _b = sim.build_stack_pair(allow_cross_fs=allow_cross_fs, robust_control=robust_establish)
    h_cfg = h_session.cfg

    assert h_link.rungs == s_link.rungs
    assert h_link.anchor == s_link.anchor
    assert h_link.capture_fs == s_link.capture_fs
    assert h_link.k == s_link.k

    # Fifth fact, added 2026-09-23 with the harness's `--robust-establish`: whether the robust
    # CONTROL path is available at all. It is not a free-standing flag -- `robust_control` is
    # inert without rung 6 on the ladder, so it is a FUNCTION of both parameters, and a mirror
    # that agreed on the ladder while disagreeing here would predict a bench result the station
    # cannot produce. The parametrisation covers the inert corner deliberately:
    #   robust_establish=True, allow_cross_fs=False  ->  available is False on BOTH.
    assert h_link.robust_control_available == s_link.robust_control_available
    assert h_link.robust_control_available == (robust_establish and allow_cross_fs)

    s_cfg = s_session.cfg
    assert h_cfg.frame_airtime_s == pytest.approx(s_cfg.frame_airtime_s)
    # Under H-ctl (W-v5 B4) the cold-start price is the link's bound method: compare what it RETURNS.
    def cold(cfg):
        v = cfg.cold_start_frame_airtime_s
        return v() if callable(v) else v
    assert callable(h_cfg.cold_start_frame_airtime_s) == callable(s_cfg.cold_start_frame_airtime_s)
    assert cold(h_cfg) == cold(s_cfg)
    assert (h_cfg.airtime_of_rate is not None) and (s_cfg.airtime_of_rate is not None)
    for r in s_link.rungs:                        # a bound method: compare what it RETURNS
        assert h_cfg.airtime_of_rate(r) == pytest.approx(s_cfg.airtime_of_rate(r))
        assert h_cfg.k_of_rate(r) == s_cfg.k_of_rate(r)


def _spy_transactions(monkeypatch):
    """Record ``(samples, fs)`` of every key-down and the array the channel actually saw."""
    calls: list[tuple[int, float]] = []
    seen: dict = {"channel_fs": None, "sizes": []}
    real_tx, real_ch = sim.run_transaction, sim.make_hf_channel

    def tx(audio, fs, rig, dev, **kw):
        calls.append((int(audio.size), float(fs)))
        return real_tx(audio, fs, rig, dev, **kw)

    def ch(fs, **kw):
        seen["channel_fs"] = float(fs)
        inner = real_ch(fs, **kw)

        def wrapped(x):
            seen["sizes"].append(int(np.asarray(x).size))
            return inner(x)
        return wrapped

    monkeypatch.setattr(sim, "run_transaction", tx)
    monkeypatch.setattr(sim, "make_hf_channel", ch)
    return calls, seen


def test_a_crawl_keydown_is_charged_its_true_airtime(monkeypatch):
    """A rung-4 key-down costs ``RungLink(4).frame_airtime_s``, not 1/12th of it.

    The crawl family keys at 4 kHz. Charging ``audio.size / anchor_fs`` priced a 14.604 s frame
    at **1.217 s** — a 12.0x under-report that flowed straight into every goodput and airtime
    figure a crawl-touching row produced.
    """
    calls, _seen = _spy_transactions(monkeypatch)
    r = sim.run_session(sim._prose(24), -2.0, doppler_hz=0.3, allow_cross_fs=True,
                        max_keydowns=6)

    crawl = [(n, fs) for n, fs in calls if fs == 4000.0]
    assert crawl, "no crawl key-down happened — the test would be vacuous"
    # One frame per key-down on the split-baud family (max_burst_frames == 1), charged at
    # ITS OWN rung's airtime. Which rung is selected moved when rung 7 was appended
    # (25.563 s, against rung 4's 14.604), so the assertion is against the set of the
    # family's airtimes rather than rung 4's in particular — the claim under test is that
    # the charge is the true airtime and not audio.size/anchor_fs, a 12.0x under-report.
    from arq.phy import session_rungs
    family_s = {round(RungLink(r).frame_airtime_s, 3)
                for r in session_rungs() if RungLink(r).fs == 4000.0}
    # Robust CONTROL frames key at 4 kHz too, each at its own link's airtime -- including A7 (a)'s
    # 4.16 s short control frame (rung 7 geometry, 96 bits, L48). Built through the same
    # `_robust_ctl_link` the station keys with, so a new control geometry cannot drift from this set.
    from arq.link import AdaptiveLink
    _ctl = AdaptiveLink()
    family_s |= {round(_ctl._robust_ctl_link(r, b).ota.total_airtime_s, 3)
                 for r, b in ((6, 232), (6, 96), (5, 96), (7, 96))}
    for n, fs in crawl:
        assert any(abs(n / fs - want) <= 0.01 * want for want in family_s), (
            f"a 4 kHz key-down charged {n / fs:.3f} s, which is none of the family's "
            f"frame airtimes {sorted(family_s)}")
    # And the session's charge is exactly the sum of the per-rung charges.
    assert r["airtime_s"] == pytest.approx(sum(n / fs for n, fs in calls), rel=1e-9)
    assert r["airtime_s"] >= len(crawl) * min(family_s) * 0.99


def test_the_channel_is_built_at_the_capture_rate(monkeypatch):
    """The channel is the CARD (48 kHz), and every burst is resampled up to it before impairment.

    The station's mock models a USB codec: one device rate, resampling around each play/record.
    Building the channel at a rung's rate instead — or handing it 4 kHz audio unresampled, which
    is what the pre-P1 harness did — mis-scales the noise by 10.79 dB and the CFO by 12x on a
    crawl rung, and that is exactly what produced the published −6.97 dB SNR error at −2 dB.
    """
    calls, seen = _spy_transactions(monkeypatch)
    sim.run_session(sim._prose(24), -2.0, doppler_hz=0.3, allow_cross_fs=True, max_keydowns=6)

    assert seen["channel_fs"] == 48000.0
    assert any(fs == 4000.0 for _n, fs in calls), "no cross-rate key-down — vacuous"
    assert len(seen["sizes"]) == len(calls)
    for (n, fs), size in zip(calls, seen["sizes"]):
        assert size == pytest.approx(n * 48000.0 / fs, rel=1e-3)


def test_the_reported_snr_is_honest_on_the_crawl_family(monkeypatch):
    """The crawl legs' SNR report lands inside the tolerance schedule (the 1.12 falsifier)."""
    r = sim.run_session(sim._prose(24), -2.0, doppler_hz=0.3, allow_cross_fs=True,
                        max_keydowns=8)
    assert r["snr_reports_n"] >= sim.MIN_SNR_REPORTS
    assert abs(r["snr_error_db"]) <= sim.snr_tolerance_db(-2.0)
    assert r["snr_gate"] == "pass"


def test_compressed_payload_bps_is_named_for_what_it_counts():
    """``wire_bps`` counted the compressed payload, not the wire — so it is now called that.

    ``arq/turn.py`` is frozen this pass, so the honest wire denominator (``wire_bytes_sent``:
    header + payload of every frame put on air, retransmissions and control frames included)
    is deferred. What lands now is the name matching the arithmetic, and the arithmetic is an
    identity, not a measurement: ``compressed_payload_bps == goodput_bps / compression_ratio``.
    """
    payload = sim._prose(600)
    r = sim.run_session(payload, 10.0, doppler_hz=0.3)
    assert "wire_bps" not in r, "the mislabelled key is back"
    assert r["compressed_payload_bps"] * r["airtime_s"] / 8 == pytest.approx(
        len(compress(payload)), rel=1e-9)
    assert r["bit_exact"], "the identity below only holds on a delivered row"
    assert r["compressed_payload_bps"] == pytest.approx(
        r["goodput_bps"] / r["compression_ratio"], rel=1e-9)


def test_the_dead_wire_bytes_sent_branch_is_gone():
    """The harness no longer reads an attribute ``TurnSession`` does not have.

    ``hasattr(A, "_wire_bytes_sent")`` was **False** on every session the harness ever ran, so
    the branch that would have counted real wire bytes was dead code guarding a trap: whoever
    added that attribute would have silently changed the meaning of a published column.
    """
    from arq.turn import TurnSession
    assert not hasattr(TurnSession, "_wire_bytes_sent")
    src = Path(sim.__file__).read_text()
    assert "_wire_bytes_sent" not in src
