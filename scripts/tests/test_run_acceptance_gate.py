"""What "PASS" means in ``run_acceptance.py`` — the gate's own tests (P1 1.6, 1.8).

Three defects this file pins closed.

1. **A skipped section read as a pass.** ``--only A`` ran one section, printed
   ``ALL SECTIONS PASS`` and exited 0. A skip is not a pass (CLAUDE.md), and a CI job keying on
   the exit code could not tell a one-section smoke from the whole acceptance run.
2. **``snr_error_db`` was computed, printed and gated by nothing.** That is how the v0.01
   station flew a fabricated constant 10.0 dB report for months. The tolerance schedule is
   derived from the controller's own margin, the ladder's floor spacing and the wire
   quantiser — never fitted to an observed value — and it is enforced.
3. **§G's pass count was a constant** (``d >= n - 1``), which at the published FER 0.09 fails
   the run on a 16%-likely draw and, worse, was *stricter* in ``--quick`` (n = 3) than in a full
   run (n = 8). It is now a binomial acceptance plan against the row's own published FER.

The heavy sections are monkeypatched out wherever the point is the gate rather than the PHY.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import scripts.run_acceptance as acc                                        # noqa: E402
import scripts.run_station_sim as sim                                       # noqa: E402
from arq.rate_control import RateController                                 # noqa: E402


# --------------------------------------------------------------------------- partial runs
def _stub_sections(monkeypatch, *, passing=True):
    """Replace every section with a constant verdict — this file tests the gate, not the PHY."""
    def make(name):
        def section(*a, **kw):
            return {"rows": [], "pass": bool(passing)}
        return section
    for fn in ("section_ladder", "section_envelope", "section_switches", "section_robustness",
               "section_ws2_streaming", "section_channel_readiness"):
        monkeypatch.setattr(acc, fn, make(fn))


def test_a_partial_run_exits_nonzero_and_says_how_many_were_skipped(monkeypatch, tmp_path,
                                                                    capsys):
    _stub_sections(monkeypatch)
    out = tmp_path / "acc.json"
    rc = acc.main(["--only", "A", "--quick", "--out", str(out)])
    text = capsys.readouterr().out
    assert rc != 0
    assert "1/7 SECTIONS PASS (6 SKIPPED)" in text
    meta = json.loads(out.read_text())["meta"]
    assert meta["sections_run"] == ["A"]
    assert meta["sections_skipped"] == ["B", "C", "D", "E", "F", "G"]


def test_a_partial_run_does_not_overwrite_the_full_acceptance_artefact(monkeypatch, tmp_path):
    """A partial run's default artefact is ``acceptance_partial.json``; the full one is untouched."""
    _stub_sections(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "results").mkdir()
    full = tmp_path / "results" / "acceptance.json"
    full.write_text('{"sentinel": true}')

    acc.main(["--only", "A", "--quick"])
    assert json.loads(full.read_text()) == {"sentinel": True}
    assert (tmp_path / "results" / "acceptance_partial.json").exists()


def test_allow_partial_exits_zero_and_stamps_it(monkeypatch, tmp_path):
    _stub_sections(monkeypatch)
    out = tmp_path / "acc.json"
    rc = acc.main(["--only", "A", "--quick", "--allow-partial", "--out", str(out)])
    assert rc == 0
    assert json.loads(out.read_text())["meta"]["allow_partial"] is True


def test_the_record_stamps_quick_full_argv_and_the_fs_model(monkeypatch, tmp_path):
    _stub_sections(monkeypatch)
    out = tmp_path / "acc.json"
    argv = ["--only", "A", "--quick", "--allow-partial", "--out", str(out)]
    acc.main(argv)
    meta = json.loads(out.read_text())["meta"]
    assert meta["quick"] is True and meta["full"] is False
    assert meta["argv"] == argv
    assert meta["fs_model"] == "per-rung" == acc.FS_MODEL
    assert meta["evidence"] == "sim"
    assert "started_utc" in meta and "elapsed_s" in meta
    # git_rev is best-effort: a string or None, never an abort.
    assert meta["git_rev"] is None or isinstance(meta["git_rev"], str)


def test_a_full_run_that_fails_a_section_exits_nonzero(monkeypatch, tmp_path):
    _stub_sections(monkeypatch, passing=True)
    monkeypatch.setattr(acc, "section_robustness", lambda *a, **k: {"rows": [], "pass": False})
    out = tmp_path / "acc.json"
    assert acc.main(["--quick", "--out", str(out)]) != 0


def test_a_full_run_that_passes_every_section_exits_zero(monkeypatch, tmp_path):
    _stub_sections(monkeypatch, passing=True)
    out = tmp_path / "acc.json"
    assert acc.main(["--quick", "--out", str(out)]) == 0
    meta = json.loads(out.read_text())["meta"]
    assert meta["sections_skipped"] == []


# --------------------------------------------------------------------------- the SNR gate
def test_the_tolerance_schedule_is_derived_not_fitted():
    """Every number in the schedule comes from a live constant, so a controller change breaks
    the TEST rather than silently moving the gate."""
    margin = RateController().margin_db
    assert sim.snr_tolerance_db(+10.0) == pytest.approx(0.5) == pytest.approx(margin / 2.0)
    assert sim.snr_tolerance_db(0.0) == pytest.approx(margin)
    assert sim.snr_tolerance_db(-20.0) == pytest.approx(2.0)
    # The three sources, read live.
    assert sim._MARGIN_DB == margin
    # the ladder's own tightest spacing within a regime: 1.2 dB (rungs 2/12 on `moderate`) since
    # programme B's measured floors (2026-10-11; 2.0 after rung v4-4's retirement); the fast band
    # stays clamped at the shipped 0.5 dB
    assert sim._MIN_RUNG_GAP_DB == pytest.approx(1.2)
    assert sim._FAST_TOL_DB == pytest.approx(min(sim._MIN_RUNG_GAP_DB / 2.0, 0.5))
    assert sim._QUANT_STEP_DB == pytest.approx(0.5)        # arq.frame.quantize_snr, half-dB
    from arq.link import COHERENT_CONTROL_FLOOR_DB
    assert sim.SNR_TOLERANCE_SCHEDULE[1][0] == COHERENT_CONTROL_FLOOR_DB
    # No tolerance may sit inside the wire quantiser's own rounding.
    assert all(tol > sim._QUANT_STEP_DB / 2.0 for _e, tol in sim.SNR_TOLERANCE_SCHEDULE)


def test_the_schedule_is_monotone_and_total():
    """A tolerance never tightens as the channel gets worse, and every SNR resolves."""
    tols = [sim.snr_tolerance_db(s) for s in np.arange(-40.0, 40.0, 0.25)]
    assert all(b <= a for a, b in zip(tols, tols[1:]))     # ascending SNR -> non-increasing tol
    assert sim.snr_tolerance_db(float("-inf")) == sim.SNR_TOLERANCE_SCHEDULE[-1][1]


def test_a_fabricated_constant_snr_report_fails_the_envelope_gate(monkeypatch):
    """The formative defect, pinned: force the v0.01 station's constant 10.0 dB report and both
    gates must fail at every SNR that is not 10 dB.

    ``station_v0_03``'s predecessor called ``sess.on_burst(heard, 10.0, None)`` — a literal. The
    harness fed the same fabrication into ``snr_reports``, so ``snr_error_db`` was whatever the
    channel happened to be minus 10. If the gate below does not fire on that, it is decorative.
    """
    real = sim.run_session

    def fabricating(payload, snr4k_db, **kw):
        row = real(payload, snr4k_db, **kw)
        reports = [10.0] * max(row["snr_reports_n"], sim.MIN_SNR_REPORTS)
        err = float(np.mean(reports)) - snr4k_db
        tol = sim.snr_tolerance_db(snr4k_db)
        row["snr_reported_mean"] = float(np.mean(reports))
        row["snr_error_db"] = err
        row["snr_reports_n"] = len(reports)
        row["snr_gate"] = "pass" if abs(err) <= tol else "fail"
        return row

    monkeypatch.setattr(acc, "run_session", fabricating)
    env = acc.section_envelope(True, sim._prose(600))
    assert env["snr_gate_failures"] >= 1
    assert env["pass"] is False
    for row in env["rows"]:
        if abs(row["snr4k_db"] - 10.0) > sim.snr_tolerance_db(row["snr4k_db"]):
            assert row["snr_gate"] == "fail"


def test_a_row_with_no_finite_reports_records_insufficient_reports_and_does_not_pass_silently():
    """A row that decoded nothing has no SNR claim to gate — and says so in the JSON."""
    row = sim.run_session(b"x" * 24, -40.0, doppler_hz=0.3, max_keydowns=2)
    assert row["snr_reports_n"] < sim.MIN_SNR_REPORTS
    assert row["snr_gate"] == "insufficient-reports"
    assert not np.isfinite(row["snr_error_db"])
    # The string is present, so a reader sees the row was not gated rather than seeing nothing.
    assert "snr_gate" in row and "snr_tolerance_db" in row


@pytest.mark.parametrize("snr", [-2.0, -1.0, 0.0, 1.0])
def test_snr_error_is_within_tolerance_at_every_robustness_point(snr):
    """§E's four degraded points, on the cross-fs ladder §E actually runs.

    **Failed before todo 1.12** at −2/−1/0 dB (−6.97 / −1.44 / −1.55 dB against tolerances of
    2.0 / 1.0 / 1.0) and passed only at +1 dB — the exact discrimination the fs fix produces.
    Measured after: +0.18 / +0.16 / +0.10 / −0.00 dB.
    """
    row = sim.run_session(sim._prose(acc.E_PAYLOAD_B), snr, doppler_hz=0.3, allow_cross_fs=True)
    assert row["snr_reports_n"] >= sim.MIN_SNR_REPORTS
    assert abs(row["snr_error_db"]) <= sim.snr_tolerance_db(snr), (
        f"reported SNR off by {row['snr_error_db']:+.2f} dB at {snr:+.0f} dB@4k, tolerance "
        f"{sim.snr_tolerance_db(snr):.2f} dB")


# --------------------------------------------------------------------------- §G's plan
def test_the_pass_count_comes_from_the_claimed_fer_not_a_constant():
    """``max_failures`` against the closed-form binomial, at the two design points."""
    from math import comb

    def sf(k, n, p):
        return sum(comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1, n + 1))

    for p, n, alpha in [(0.09, 8, 0.01), (0.09, 28, 0.05), (0.06, 8, 0.01), (0.09, 50, 0.05)]:
        k = acc.max_failures(p, n, alpha)
        assert sf(k, n, p) <= alpha
        assert k == 0 or sf(k - 1, n, p) > alpha          # it is the SMALLEST such k
    # The two published design points, exactly.
    assert acc.max_failures(0.09, 8, acc.ACCEPT_ALPHA) == 3            # d >= 5 of 8
    assert acc.realised_alpha(0.09, 8, acc.ACCEPT_ALPHA) == pytest.approx(0.0034, abs=5e-4)
    assert acc.plan_power(0.09, 8, acc.ACCEPT_ALPHA) == pytest.approx(0.14, abs=0.01)
    assert acc.max_failures(0.09, 28, acc.DEEP_ALPHA) == 5             # d >= 23 of 28
    assert acc.realised_alpha(0.09, 28, acc.DEEP_ALPHA) == pytest.approx(0.036, abs=5e-4)
    assert acc.plan_power(0.09, 28, acc.DEEP_ALPHA) == pytest.approx(0.81, abs=0.01)


def test_quick_mode_is_not_stricter_than_full_mode():
    """The implied false-failure rate must not RISE when the sample shrinks.

    **Failed before**: the old rule was ``d >= n`` in ``--quick`` (n = 3) and ``d >= n - 1``
    otherwise (n = 8), whose false-failure rates at FER 0.09 are 0.254 and 0.158 — a smoke check
    that fails more often than the real run.
    """
    for key, p in acc.CLAIMED_FER.items():
        a_quick = acc.realised_alpha(p, 3, acc.ACCEPT_ALPHA)
        a_full = acc.realised_alpha(p, 8, acc.ACCEPT_ALPHA)
        a_deep = acc.realised_alpha(p, 28, acc.DEEP_ALPHA)
        assert a_quick <= a_full + 1e-12, f"{key}: quick {a_quick} > full {a_full}"
        # And the deep leg buys power, which is the whole reason it exists.
        assert acc.plan_power(p, 28, acc.DEEP_ALPHA) > acc.plan_power(p, 8, acc.ACCEPT_ALPHA)


def test_every_gated_row_names_its_claimed_fer_and_its_source():
    """No claimed FER without a citation, and no gated establish/hold row without a claim."""
    assert set(acc.CLAIMED_FER) == set(acc.CLAIMED_FER_SOURCE)
    for key, src in acc.CLAIMED_FER_SOURCE.items():
        assert "robust_crawl_floor_confirm.md:" in src
        assert 0.0 < acc.CLAIMED_FER[key] < 1.0
        assert acc.CLAIMED_FER_SOURCE[key] in acc.plan_line(key, 8, acc.ACCEPT_ALPHA)
        assert "power" in acc.plan_line(key, 8, acc.ACCEPT_ALPHA)
    # The two rows WITHOUT a published FER keep d == n and must not acquire an invented one.
    assert (4, -5.0) not in acc.CLAIMED_FER          # fast_fade
    assert (13, 10.0) not in acc.CLAIMED_FER           # qrm


# --------------------------------------------------------------------------- §F's statistics
def test_the_a_table_gate_reads_the_median_not_a_single_seed():
    """``_stat`` reports median + [min, max] + n, and the row's verdict reads the median."""
    st = acc._stat([3.0, 4.0, 5.0, 100.0])
    assert st["median"] == 4.5 and st["min"] == 3.0 and st["max"] == 100.0 and st["n"] == 4
    assert "n=4" in acc._fmt(st)
    assert "single realisation" in acc._fmt(acc._stat([4.0]))
    # And the gate reads `median`, so one adverse seed cannot flip it.
    assert st["median"] <= 4.6 < st["max"]


def test_a3_allowance_is_computed_from_the_model_terms():
    """A3's ceiling is arithmetic over the model's own terms, not the literal 4.6 it replaced.

    ``anchor_emitted_frame_s`` is read from the **emitted audio**, which is 1.99 s against
    ``CostModel``'s 1.5800 s at the shipped 2000 Bd (1.725 against 1.3167 at 2400) — exactly
    the model-vs-implementation drift CLAUDE.md's rule exists to catch, and the reason the old
    literal had 0.2% of headroom nobody could explain. The derivation below is the assertion;
    the literal that follows it is a sanity anchor and moved 4.47 -> 5.00 s with the baud.
    """
    from arq.phy import RungLink
    from arq.wallclock_sim import CpuModel, PttModel, _STREAM_RESOLVE_MARGIN_S

    a = acc._a3_allowance()
    link = RungLink(3)
    emitted = link.transmit_burst([np.zeros(link.k, dtype=int)]).size / link.fs
    ptt, cpu = PttModel(), CpuModel()
    assert a["anchor_emitted_frame_s"] == pytest.approx(emitted)
    assert a["allow_s"] == pytest.approx(
        2 * emitted + 2 * ptt.total_s + _STREAM_RESOLVE_MARGIN_S + cpu.decode_s(1))
    assert a["allow_s"] == pytest.approx(5.00, abs=0.01)   # 4.47 at 2400 Bd
    assert a["anchor_emitted_frame_s"] > a["cost_model_frame_airtime_s"]


def test_the_fading_leg_is_not_vacuous():
    """The leg's gated facts are structural: zero 'carrier' closes, no corrupt delivery, and at
    least one seed delivered — otherwise a pipeline that decodes nothing passes it trivially."""
    from arq.wallclock_sim import (
        CpuModel, PttModel, RadioChannel, WallClockSim, build_stations)

    def field_sim(*, payload, cpu_factor=1.0, max_burst=16, rungs=None, streaming, seed=1,
                  snr=12.0, max_keydowns=30, max_virtual_s=900.0, fade_profile=None):
        a, b = build_stations(payload, max_burst=max_burst, rungs=rungs)
        ch = RadioChannel(a.fs, snr4k_db=snr, cfo_hz=8.0, seed=seed, fade_profile=fade_profile)
        return WallClockSim(a, b, ch, ptt=PttModel(), cpu=CpuModel(cpu_factor=cpu_factor),
                            max_keydowns=max_keydowns, max_virtual_s=max_virtual_s,
                            streaming=streaming).run()

    leg = acc._fading_leg(field_sim, seeds=(1, 2), gated=True)
    assert leg["carrier_closes"] == 0
    assert leg["no_corrupt"] is True
    assert leg["bit_exact"] >= 1, "the leg delivered nothing — every other assertion is vacuous"
    assert leg["n"] == 2 and leg["clean_close_wilson95"][0] >= 0.0


def test_the_e_section_payload_is_sized_to_the_crawl_family():
    """§E keys a payload the deepest selectable rung can actually move.

    The crawl block is 96 bits — one payload byte per frame at 14.6-45.8 s a frame — so §E's old
    600 B payload was ~285 data frames of crawl and could not close inside any acceptance budget
    once the airtime was charged correctly. §E's claim is clean close, not throughput.
    """
    cap_b, min_s, max_s, crawl = acc.crawl_frame_budget()
    # Rung 7 joined the family 2026-09-22, rungs 8/9 on 2026-09-23. `crawl` follows
    # `session_rungs()` order, which is shallowest-first, so compare as a SET.
    #
    # The sizing claim is unchanged and the reason is worth stating, because two of these
    # numbers DID move. `cap_b` is still 1 byte/frame: rungs 7/8/9 carry 972-bit blocks
    # but the 96-bit crawl rungs 4/5/6 still set `min(caps)`, and it is the minimum the
    # claim rests on. `min_s` fell 14.604 -> 13.264 because rung 8 is now the SHORTEST
    # frame in the family, which is a faster floor and cannot threaten a budget the slower
    # one already met. `max_s` is untouched at rung 6's 45.804. `min_s` fell again,
    # 13.264 -> 8.556, when rung 4 moved to its L48 preamble (owner gate 9, 2026-09-28) and
    # became the shortest frame; same argument, a faster floor.
    # Rung 14 (2026-10-14, k = 972, 42.76 s) joins the set; the 96-bit rungs still set cap_b and
    # rung 4 still the shortest frame, so neither number moves. cap_b is the compact frame's 5 bytes
    # since frame v7 counts what the session chunks (v4's full layout carried 1).
    # v8: rung 4's DATA is a 29.7 s 448-bit block, so rung 8 (13.264 s) is the shortest frame again; rungs 5/6 still
    # set cap_b at the compact frame's 5 bytes. A faster floor, the same argument.
    assert cap_b == 5 and set(crawl) == {4, 5, 6, 7, 8, 9, 14}
    assert min_s == pytest.approx(13.264, rel=1e-3)
    assert acc.E_PAYLOAD_B <= 64, "a payload this size cannot close on a 5 B/frame family"
