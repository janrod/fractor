"""Raw is compared to raw and net to net — the PACTOR-4 headline, pinned (P1 1.7).

The acceptance run carried its own ``PACTOR4_RAW_BPS = 5512.0`` forty lines from an import of
``scripts.incumbent_reference``, which owns that number *with its quote*. And 5512 is PACTOR-4's
rate **after all protocol overhead** (SCS §3.3), while the figure it was compared to — our top
rung's ``info_bps`` — is pre-framing and pre-ARQ. So the run printed "5554 vs 5512 -> ABOVE" from
two numbers that measure different things.

The two defensible comparisons, both reported with their own SNR:

* our raw rung rate vs their **raw coded** 7500 bps ("Max. raw bit rate prior to protocol
  overhead") — we are about a quarter below;
* our delivered rate vs their **net** 5512 bps @ +17 dB — several times below, and our side is a
  *lower bound* because ``compressed_payload_bps`` excludes control frames, headers and
  retransmissions.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import scripts.run_acceptance as acc                                        # noqa: E402
from scripts.incumbent_reference import PACTOR4                             # noqa: E402


def test_the_acceptance_run_does_not_carry_its_own_pactor4_literal():
    """No incumbent number may be re-declared where its quote and evidence class cannot follow."""
    src = Path(acc.__file__).read_text()
    assert "PACTOR4_RAW_BPS" not in src
    assert "5512" not in src, "an incumbent literal is back in the acceptance run"
    assert "7500" not in src
    assert "beats_pactor4_raw" not in src
    assert "from scripts.incumbent_reference import PACTOR4" in src


def _vs(rows):
    """The ``vs_pactor4`` block from a stubbed envelope — the gate, not the PHY."""
    return rows


def test_raw_is_compared_to_raw_and_net_to_net(monkeypatch):
    """The two ratios' denominators are the incumbent record's own fields."""
    perf = PACTOR4["performance"]

    def fake_run_session(payload, snr, **kw):
        # Two rows: the raw peak at a high SNR, the delivered peak at a lower one — the real
        # shape (rung 0 has no error-free floor, so the fastest rung is not the best throughput).
        top = 5554.3 if snr >= 20 else 3703.0
        cpay = {2.0: 210.0, 10.0: 1034.7, 22.0: 600.0}[snr]
        return {"snr4k_db": snr, "delivered": 8000, "wanted": 8000, "bit_exact": True,
                "clean_close": True, "keydowns": 6, "airtime_s": 10.0, "goodput_bps": 2000.0,
                "compressed_payload_bps": cpay, "compression_ratio": 2.1, "rungs_used": [8],
                "distinct_rungs": [8], "top_rung_bps": top, "snr_reported_mean": snr,
                "snr_error_db": 0.0, "snr_reports_n": 6, "snr_tolerance_db": 0.5,
                "snr_gate": "pass", "allow_cross_fs": False, "chase_combines": 0,
                "anchor_rescues": 0, "retransmits": 0}

    monkeypatch.setattr(acc, "run_session", fake_run_session)
    env = acc.section_envelope(True, b"x" * 8000)
    vs = env["vs_pactor4"]

    assert vs["their_raw_coded_bps"] == float(perf["raw_bps_coded"])
    assert vs["their_net_bps"] == float(perf["net_bps_uncompressed_peak"])
    assert vs["their_net_snr_db"] == float(perf["net_bps_uncompressed_peak_snr_awgn_db"])
    assert vs["raw_ratio"] == pytest.approx(vs["our_raw_bps"] / vs["their_raw_coded_bps"])
    assert vs["net_ratio_lower_bound"] == pytest.approx(
        vs["our_compressed_payload_bps"] / vs["their_net_bps"])
    # The raw pair must NEVER be divided by the net figure again.
    assert vs["raw_ratio"] != pytest.approx(vs["our_raw_bps"] / vs["their_net_bps"])
    # Their quotes and evidence class travel with the numbers.
    assert "prior to protocol overhead" in vs["their_raw_quote"]
    assert "after all protocol overhead" in vs["their_net_quote"]
    assert vs["their_evidence"] == perf["evidence"]
    assert "lower bound" in vs["note"].lower()


def test_both_headline_rates_carry_their_snr(monkeypatch):
    """A rate without its operating point is not a result (CLAUDE.md)."""
    def fake_run_session(payload, snr, **kw):
        top = 5554.3 if snr >= 20 else 3703.0
        cpay = {2.0: 210.0, 10.0: 1034.7, 22.0: 600.0}[snr]
        return {"snr4k_db": snr, "delivered": 8000, "wanted": 8000, "bit_exact": True,
                "clean_close": True, "keydowns": 6, "airtime_s": 10.0, "goodput_bps": 2000.0,
                "compressed_payload_bps": cpay, "compression_ratio": 2.1, "rungs_used": [8],
                "distinct_rungs": [8], "top_rung_bps": top, "snr_reported_mean": snr,
                "snr_error_db": 0.0, "snr_reports_n": 6, "snr_tolerance_db": 0.5,
                "snr_gate": "pass", "allow_cross_fs": False, "chase_combines": 0,
                "anchor_rescues": 0, "retransmits": 0}

    monkeypatch.setattr(acc, "run_session", fake_run_session)
    env = acc.section_envelope(True, b"x" * 8000)
    vs = env["vs_pactor4"]

    assert vs["our_raw_snr4k_db"] == 22.0            # where the raw peak was selected
    assert vs["our_wire_snr4k_db"] == 10.0           # where the delivered peak was measured
    assert vs["our_raw_snr4k_db"] != vs["our_wire_snr4k_db"], (
        "the two headline rates are measured at different operating points and the artefact "
        "must say so")
    # The cost of selecting the top rung is in the artefact, not left to a reader's division.
    assert vs["compressed_payload_bps_at_best_raw_snr"] == 600.0
    assert env["best_raw_snr4k_db"] == 22.0
    assert env["best_compressed_payload_snr4k_db"] == 10.0
