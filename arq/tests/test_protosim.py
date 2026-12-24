"""The T6 protocol simulator: its error model, its medium, its invariants, and H6.

The repo rule this file exists to satisfy: never trust a measurement harness that has not
reproduced a known result. The known result is H6 (``test_burst_survives_a_late_rung_drop.py``):
at 0 dB@4k, 600 B, burst cap 8, the real-audio wall-clock harness raises
``ValueError: burst of 3 frames exceeds rung 8's max_burst_frames=1`` (seed 1, measured
2026-09-23). The simulator must raise the same thing at the same operating point, and must NOT
raise it when the single-frame mid rungs are removed from the ladder (the xfail's own negative
control).
"""

from __future__ import annotations

from dataclasses import replace

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json
import math
import re
from pathlib import Path

import numpy as np
import pytest

from arq import protosim as ps
from arq import wallclock_sim as wcs
from arq.fer_surface import FER_SURFACE as COH, SNR_GRID_DB as COH_GRID
from arq.fer_surface_crawl import FER_SURFACE as CRAWL, SNR_GRID_DB as CRAWL_GRID
from arq.link import AdaptiveLink
from arq.phy import RungLink, session_rungs
from arq.rate_control import DEFAULT_LADDER, expected_fer

REPO = Path(__file__).resolve().parents[2]
H6_MESSAGE = re.compile(r"burst of \d+ frames exceeds rung (7|8|9)'s max_burst_frames=1")


# ---- the error model ------------------------------------------------------------------------- #
def test_fer_model_is_the_surface_inside_its_grid():
    m = ps.FerModel("moderate")
    for rung in (4, 5, 6):
        curve = CRAWL[DEFAULT_LADDER[rung].fer_key]["moderate"]
        for s, v in zip(CRAWL_GRID, curve):
            assert m.fer(rung, s) == pytest.approx(v, abs=1e-12)
        assert m.source(rung) == "surface"
    for rung in (2,):
        curve = COH[DEFAULT_LADDER[rung].fer_key]["moderate"]
        for s, v in zip(COH_GRID, curve):
            assert m.fer(rung, s) == pytest.approx(v, abs=1e-12)
        # Inside the grid it agrees with the controller pricing on the same (genie) rows; the
        # selector's default reads the chain rows since programme B, and protosim's faithful
        # channel is `fer_source = "chain"`.
        for s in np.linspace(COH_GRID[0], COH_GRID[-1], 23):
            assert m.fer(rung, s) == pytest.approx(expected_fer(DEFAULT_LADDER[rung], s,
                                                                "moderate", "shipped"), abs=1e-9)
        assert m.source(rung) == "surface+cliff"


def test_cliff_is_ten_percent_at_the_declared_floor():
    m = ps.FerModel("moderate", width_db=0.5)
    # DERIVED, not listed. This read `for rung in (3, 7, 8, 9)` and went red when rungs 8/9
    # were measured and given surface rows (2026-09-25, A2) -- a rung leaves the cliff the moment
    # it gains a curve, so a literal list dates the moment it was written. What the test is
    # actually about is the cliff's SHAPE wherever the cliff is in use.
    cliff_rungs = [i for i, p in enumerate(DEFAULT_LADDER)
                   if p.mode != "reserved" and p.fer_key is None
                   and ps.FerModel("moderate").source(i) == "cliff"]
    assert cliff_rungs, "no rung is cliff-priced; this test has nothing left to check"
    for rung in cliff_rungs:
        floor = DEFAULT_LADDER[rung].snr_floor_db
        assert m.source(rung) == "cliff"
        assert m.fer(rung, floor) == pytest.approx(0.10, abs=1e-12)
        # One e-fold of odds per width: odds(FER) = exp(-x) / 9, x = (snr - floor) / width.
        f = m.fer(rung, floor + 0.5)
        assert f / (1 - f) == pytest.approx(math.exp(-1.0) / 9.0, rel=1e-9)


# ---- the PHY stub and the medium --------------------------------------------------------------- #
@pytest.mark.parametrize("rung,n", [(3, 1), (3, 3), (11, 5), (7, 1), (4, 1)])
def test_token_airtime_is_the_emitters_not_a_price(rung, n):
    """CLAUDE.md: `frame_airtime_s` is a price; the key-down is `audio.size / fs`."""
    real = RungLink(rung)
    k = real.k
    msgs = [np.zeros(k, dtype=int) for _ in range(n)]
    if real.is_robust and n > 1:
        pytest.skip("floor family keys one frame")
    tok = ps.StatRung(real).transmit_burst(msgs)
    assert tok.size / tok.fs == pytest.approx(real.keydown_airtime_s(n), abs=1.0 / real.fs)
    if rung in (3, 7):          # one real modulation per family, to tie the geometry to audio
        audio = real.transmit_burst(msgs)
        assert tok.size == audio.size


def test_channel_frame_failures_match_the_model_numerically():
    """Empirical failure rate over 4000 frames = 1 - (1 - FER)(1 - p_loss), within 4 sigma."""
    sc = ps.Scenario.static("t", -12.0, p_loss=0.15)
    fer = ps.FerModel("moderate")
    ch = ps.ReplayChannel(sc, seed=7, fs=48000.0, fer=fer)
    real = RungLink(4)
    rung = ps.StatRung(real)
    n = 4000
    for i in range(n):
        tok = rung.transmit_burst([np.zeros(real.k, dtype=int)])
        ch.emit("initiator", float(i) * 100.0, tok, fs_tx=real.fs)
    p = 1.0 - (1.0 - fer.fer(4, -12.0)) * (1.0 - 0.15)
    sigma = math.sqrt(p * (1 - p) / n)
    assert abs(ch.frames_failed / n - p) < 4 * sigma


def test_overlapping_emissions_collide_and_late_preambles_are_not_acquired():
    sc = ps.Scenario.static("t", 30.0)
    ch = ps.ReplayChannel(sc, seed=1, fs=48000.0, fer=ps.FerModel())
    real = RungLink(3)
    stat = ps.StatRung(real)
    mk = lambda: stat.transmit_burst([np.zeros(real.k, dtype=int)])   # noqa: E731
    ch.emit("initiator", 10.0, mk(), fs_tx=real.fs)
    cap, _ = ch.capture("responder", 9.0, 5.0)
    assert cap.heard[0].clean and cap.heard[0].token.ok == [True]
    ch.emit("responder", 11.0, mk(), fs_tx=real.fs)         # keyed into the peer's burst
    cap, _ = ch.capture("responder", 9.0, 5.0)
    assert not cap.heard[0].clean
    cap, _ = ch.capture("responder", 10.5, 5.0)              # opened after the preamble
    assert cap.heard == []


# ---- whole sessions ---------------------------------------------------------------------------- #
def test_a_clean_high_snr_session_delivers_bit_exact_and_climbs_the_ladder():
    sc = ps.Scenario.static("static+12", 12.0, payload_bytes=3000)
    for seed in (1, 2, 3):
        r = ps.run_one(sc, seed)
        assert all(v["ok"] for v in r["invariants"].values()), r["invariants"]
        assert r["delivery_complete"] and r["bit_exact"]
        assert r["goodput_bps"] > 0
        # It opened on the anchor and left it: some DATA flew faster than rung 3.
        assert any(DEFAULT_LADDER[x].info_bps > DEFAULT_LADDER[3].info_bps
                   for x in r["rungs_used"])


def test_per_frame_loss_costs_retransmissions_and_never_integrity():
    sc = ps.Scenario.static("loss", 12.0, p_loss=0.3, payload_bytes=3000)
    runs = [ps.run_one(sc, s) for s in range(1, 7)]
    assert all(r["invariants"]["integrity"]["ok"] for r in runs)
    assert sum(r["retransmits"] for r in runs) > 0
    clean = [ps.run_one(ps.Scenario.static("c", 12.0, payload_bytes=3000), s)
             for s in range(1, 7)]
    assert np.mean([r["goodput_bps"] for r in runs]) < np.mean([r["goodput_bps"] for r in clean])


def test_a_run_is_a_pure_function_of_scenario_and_seed():
    sc = ps.h6_fade_scenario()
    one = json.dumps(ps.run_one(sc, 3), sort_keys=True)
    two = json.dumps(ps.run_one(sc, 3), sort_keys=True)
    assert one == two
    assert one != json.dumps(ps.run_one(sc, 4), sort_keys=True)


def test_a_deep_session_opens_robustly_and_delivers_on_the_crawl_rungs():
    sc = ps.Scenario.static("s-15", -15.0, robust_control=True, payload_bytes=60,
                            max_virtual_s=7200.0, progress_window_s=1800.0)
    r = ps.run_one(sc, 1)
    assert all(v["ok"] for v in r["invariants"].values()), r["invariants"]
    assert r["delivery_complete"] and r["bit_exact"]
    assert set(r["rungs_used"]) & {5, 6}


# ---- H6: the defect this harness reproduced, and now guards the fix for -------------------- #
def test_h6_no_longer_fires_at_the_xfails_own_operating_point():
    """0 dB, 600 B, burst 8, full ladder — the point the real-audio harness used to raise at.

    This asserted the OPPOSITE until 2026-09-25: the harness's value was that it reproduced H6 in
    at least 5 of 8 seeds, which is how T6 earned its row. H6 is now fixed (`refit_for_rung`
    re-cuts a burst the rung cannot key instead of letting `transmit` refuse it into the session
    loop), so the same point must be clean — and saying so here keeps the operating point itself,
    which is the part that was expensive to find.
    """
    sc = ps.h6_scenario()
    runs = [ps.run_one(sc, s) for s in range(1, 9)]
    fired = [r for r in runs if not r["invariants"]["no_exception"]["ok"]]
    assert not fired, [r["exception"] for r in fired]
    # and the sessions do not merely avoid raising -- they keep their integrity and finish.
    for r in runs:
        assert r["invariants"]["integrity"]["ok"], r["invariants"]
        assert r["both_done"], r
    # The message this used to match -- "burst of 3 frames exceeds rung 8's max_burst_frames=1",
    # the real-audio harness's word for word -- is what `refit_for_rung` now prevents rather than
    # produces. `H6_MESSAGE` is kept in this module because the negative-control test below still
    # asserts that no run emits it.


def test_h6_negative_control_without_the_single_frame_mid_rungs():
    """The xfail's own control: the same 0 dB session with the mid rungs filtered out survives."""
    no_mid = tuple(r for r in session_rungs() if r not in (7, 8, 9))
    sc = ps.Scenario.static("h6-control", 0.0, payload_bytes=600, max_burst=8, rungs=no_mid)
    for seed in (1, 2, 3):
        r = ps.run_one(sc, seed)
        assert r["invariants"]["no_exception"]["ok"], r["exception"]
        assert r["invariants"]["integrity"]["ok"]


# ---- invariants on synthetic records ----------------------------------------------------------- #
def _rec(**kw):
    base = {"_stream_prefix_ok": True, "_complete_exact": True, "terminated": True,
            "both_done": True, "responder_keyed_unestablished": False,
            "progress": [[10.0, 100, 1]], "elapsed_virtual_s": 50.0, "exception": None}
    base.update(kw)
    return base


def test_invariants_fire_on_what_they_name():
    sc = ps.Scenario.static("t", 0.0, progress_window_s=100.0)
    assert all(v["ok"] for v in ps.check_invariants(_rec(), sc).values())
    assert not ps.check_invariants(_rec(_stream_prefix_ok=False), sc)["integrity"]["ok"]
    assert not ps.check_invariants(_rec(_complete_exact=False), sc)["integrity"]["ok"]
    stalled = _rec(terminated=False, both_done=False, elapsed_virtual_s=500.0)
    assert not ps.check_invariants(stalled, sc)["liveness"]["ok"]
    moving = _rec(terminated=False, both_done=False, elapsed_virtual_s=500.0,
                  progress=[[450.0, 900, 9]])
    assert ps.check_invariants(moving, sc)["liveness"]["ok"]
    assert not ps.check_invariants(_rec(responder_keyed_unestablished=True),
                                   sc)["liveness"]["ok"]
    exc = _rec(exception={"type": "ValueError", "message": "x", "where": "link.py:1"})
    assert not ps.check_invariants(exc, sc)["no_exception"]["ok"]


# ---- the comparison and the CLI ---------------------------------------------------------------- #
def _doc(goodputs, bad=()):
    ok = {n: {"ok": True, "detail": ""} for n in ps.INVARIANTS}
    runs = []
    for (sc, seed), g in goodputs.items():
        inv = dict(ok)
        if (sc, seed) in bad:
            inv["no_exception"] = {"ok": False, "detail": "boom"}
        runs.append({"scenario": sc, "seed": seed, "goodput_bps": g, "invariants": inv})
    return {"meta": {"git": "x"}, "runs": runs}


def test_compare_reports_branch_over_baseline_per_scenario():
    base = _doc({("a", 1): 100.0, ("a", 2): 200.0, ("b", 1): 50.0})
    branch = _doc({("a", 1): 150.0, ("a", 2): 150.0, ("b", 1): 50.0}, bad={("b", 1)})
    out = ps.compare(base, branch)
    assert out["a"]["ratio_of_means"] == pytest.approx(1.0)
    assert out["a"]["median_paired_ratio"] == pytest.approx((1.5 + 0.75) / 2)
    assert (out["a"]["wins"], out["a"]["losses"]) == (1, 1)
    assert out["b"]["ratio_of_means"] == pytest.approx(1.0)
    assert (out["b"]["base_violations"], out["b"]["branch_violations"]) == (0, 1)


def test_cli_run_then_compare_against_itself(tmp_path, capsys):
    out = tmp_path / "base.json"
    assert ps.main(["run", "--seeds", "2", "--scenario", "static+12", "--out", str(out)]) == 0
    doc = json.loads(out.read_text())
    assert doc["meta"]["evidence"] == "sim" and doc["meta"]["n_runs"] == 2
    assert all(not k.startswith("_") for r in doc["runs"] for k in r)
    cmp_out = tmp_path / "cmp.json"
    assert ps.main(["compare", str(out), str(out), "--out", str(cmp_out)]) == 0
    res = json.loads(cmp_out.read_text())["per_scenario"]["static+12"]
    assert res["ratio_of_means"] == pytest.approx(1.0)


# ---- the seams are outside the production code -------------------------------------------------- #
def test_the_link_decisions_are_inherited_not_reimplemented():
    for name in ("transmit", "_rung_for", "rx_pass_plan", "observe_delivery", "on_peer_report",
                 "_transmit_control_robust", "_decode_at"):
        assert name not in ps.StatAdaptiveLink.__dict__, name
    # The stand-in is passed to the one wiring as its link class (2026-11-25), never swapped in by name.
    a, b = wcs.build_stations(b"x", link_cls=ps.StatAdaptiveLink)
    assert type(a.link) is ps.StatAdaptiveLink and type(b.link) is ps.StatAdaptiveLink
    assert issubclass(ps.StatAdaptiveLink, AdaptiveLink) and wcs.AdaptiveLink is AdaptiveLink


def test_no_copy_of_the_retired_establishment_trigger_remains():
    """4b retired coherent-first establishment: the call is robust in the link (`AdaptiveLink._robust_call`), so
    neither the station nor protosim carries a retry-count trigger of its own to drift from it (it was mirrored in
    both and pinned equal here)."""
    for path in (REPO / "scripts" / "stations" / "station_v0_03.py", REPO / "arq" / "protosim.py"):
        assert not re.search(r"^ROBUST_ESTABLISH_AFTER_RETRIES\s*=", path.read_text(), re.M), path
    assert not hasattr(ps, "ROBUST_ESTABLISH_AFTER_RETRIES") and hasattr(AdaptiveLink, "_robust_call")


# ---- the rung-dependent loss term: a MODEL, opt-in, and exactly today's draws when off ---------- #
def _pre_change_draws(sc, seed, rungs, n_per_rung):
    """The channel's draw algorithm as it stood before `IsiModel` existed, verbatim: two draws per
    frame, `and`-short-circuited, from `default_rng([0x7E6, seed])`. Pinning the *algorithm*
    rather than a literal keeps this test honest across protocol changes."""
    rng = np.random.default_rng([0x7E6, int(seed)])
    fer = ps.FerModel(sc.surface_channel, sc.fer_width_db)
    out = []
    for rung in rungs:
        snr = sc.snr_at(0.0)
        p_fer = fer.fer(rung, snr)
        for _ in range(n_per_rung):
            ok = (rng.random() >= p_fer) and (rng.random() >= sc.p_loss)
            meas = snr + sc.snr_est_std_db * rng.standard_normal()
            out.append((bool(ok), float(meas)))
    return out


def test_isi_term_off_by_default_leaves_the_draw_stream_byte_identical():
    """CLAUDE.md: opt-in, and every existing (scenario, seed) reproduces. The generator must be
    consumed exactly as before -- not merely 'the same distribution'."""
    sc = ps.Scenario.static("t", 4.0, p_loss=0.15)
    assert (sc.isi_spread_ms, sc.p_isi_loss) == (0.0, 0.0)
    assert not ps.IsiModel(sc.isi_spread_ms, sc.p_isi_loss).active
    rungs = [3, 7, 11, 4, 8]
    ch = ps.ReplayChannel(sc, seed=11, fs=48000.0, fer=ps.FerModel(sc.surface_channel))
    got = []
    t = 0.0
    for rung in rungs:
        real = RungLink(rung)
        stat = ps.StatRung(real)
        for _ in range(300):
            tok = stat.transmit_burst([np.zeros(real.k, dtype=int)])
            ch.emit("initiator", t, tok, fs_tx=real.fs)
            got.append((tok.ok[0], tok.meas_db[0]))
            t += 100.0
    assert got == _pre_change_draws(sc, 11, rungs, 300)
    assert ch.frames_isi_erased == 0
    # A pre-change scenario dict (no ISI keys) still builds, and builds the inactive term.
    d = sc.to_dict()
    d.pop("isi_spread_ms"), d.pop("p_isi_loss")
    assert ps.Scenario.from_dict(d) == sc


def test_isi_term_off_leaves_a_whole_run_record_unchanged_and_labelled_as_a_model():
    sc = ps.Scenario.static("static+12", 12.0, payload_bytes=3000)
    explicit = ps.Scenario.static("static+12", 12.0, payload_bytes=3000,
                                  isi_spread_ms=0.0, p_isi_loss=0.0)
    r0, r1 = ps.run_one(sc, 1), ps.run_one(explicit, 1)
    assert json.dumps(r0, sort_keys=True) == json.dumps(r1, sort_keys=True)
    lm = r0["loss_model"]
    assert lm["kind"] == "model" and lm["active"] is False
    # With the term off, every rung's recorded non-FER erasure is the rung-independent p_loss.
    assert all(v["p_erase_total"] == sc.p_loss and v["p_isi"] == 0.0
               for v in lm["per_rung"].values())
    assert r0["frames_isi_erased"] == 0


def test_isi_geometry_is_read_off_the_live_link_not_a_table():
    """Symbol period and tolerance window come from the RungLink each family really builds."""
    from modem.passband import SHIPPED_SYMBOL_RATE
    m = ps.IsiModel(7.0, 0.7)
    for rung in (0, 2, 3, 11, 12, 13):
        g = m.geometry(rung)
        assert g["family"] == "coherent"
        assert g["symbol_period_ms"] == pytest.approx(1e3 / SHIPPED_SYMBOL_RATE)
        assert g["isi_window_ms"] == pytest.approx(
            1e3 * DEFAULT_LADDER[rung].turbo_config.n_taps / SHIPPED_SYMBOL_RATE)
    for rung in (4, 5, 6, 7, 8, 9):
        g = m.geometry(rung)
        baud = DEFAULT_LADDER[rung].robust_config.payload_baud
        assert g["family"] == "robust"
        assert g["symbol_period_ms"] == pytest.approx(1e3 / baud, rel=1e-6)
        assert g["isi_window_ms"] == g["symbol_period_ms"]     # no equalizer: the symbol itself
    period_s, fam = ps.symbol_period_s(RungLink(7))
    assert fam == "robust" and period_s == pytest.approx(
        1.0 / DEFAULT_LADDER[7].robust_config.payload_baud)


def test_isi_erasure_falls_with_the_tolerance_window_and_is_capped_at_p_isi_loss():
    m = ps.IsiModel(7.0, 0.7)
    assert m.active
    # Coherent family: 6 taps x 0.5 ms = 3 ms < 7 ms -> full spill -> exactly p_isi_loss.
    for rung in (0, 2, 3, 11, 12, 13):
        assert m.spill(rung) == 1.0 and m.p_erase(rung) == pytest.approx(0.7)
    # Monotone: a wider window never erases more; the slow crawl rungs survive partially.
    rungs = [0, 2, 3, 11, 12, 13] + [4, 5, 6, 7, 8, 9]
    by_window = sorted(rungs, key=lambda r: m.geometry(r)["isi_window_ms"])
    p = [m.p_erase(r) for r in by_window]
    assert all(a >= b - 1e-12 for a, b in zip(p, p[1:]))
    assert m.p_erase(7) < m.p_erase(9) < m.p_erase(8) == pytest.approx(0.7)
    assert m.p_erase(7) == pytest.approx(0.7 * 7.0 / (1e3 / DEFAULT_LADDER[7]
                                                         .robust_config.payload_baud))
    # Rung 6's P9 payload (2026-10-02) keys 141 ms symbols, the longest on the ladder, so it has
    # the least ISI exposure of all.
    assert 0.0 < m.p_erase(6) < m.p_erase(4)
    # Inactive at either zero; invalid parameters are refused.
    assert not ps.IsiModel(7.0, 0.0).active and not ps.IsiModel(0.0, 0.7).active
    assert ps.IsiModel(7.0, 0.0).p_erase(3) == 0.0
    with pytest.raises(ValueError):
        ps.IsiModel(7.0, 1.5)
    with pytest.raises(ValueError):
        ps.IsiModel(-1.0, 0.5)


def test_isi_erasure_is_applied_numerically_per_rung():
    """Empirical failure over 4000 frames = 1 - (1-FER)(1-p_loss)(1-p_isi(rung)), within 4 sigma,
    on a rung the term spares (7) and one it erases fully (3)."""
    sc = ps.Scenario.static("t", 12.0, p_loss=0.1, isi_spread_ms=7.0, p_isi_loss=0.6)
    fer = ps.FerModel("moderate")
    m = ps.IsiModel(sc.isi_spread_ms, sc.p_isi_loss)
    for rung in (7, 3):
        ch = ps.ReplayChannel(sc, seed=5, fs=48000.0, fer=fer)
        real = RungLink(rung)
        stat = ps.StatRung(real)
        n = 4000
        for i in range(n):
            ch.emit("initiator", float(i) * 100.0,
                    stat.transmit_burst([np.zeros(real.k, dtype=int)]), fs_tx=real.fs)
        p = 1.0 - (1.0 - fer.fer(rung, 12.0)) * (1.0 - 0.1) * (1.0 - m.p_erase(rung))
        sigma = math.sqrt(p * (1 - p) / n)
        assert abs(ch.frames_failed / n - p) < 4 * sigma, (rung, ch.frames_failed / n, p)
        assert ch.frames_isi_erased > 0
    # The run record states the per-rung erasure it applied.
    r = ps.run_one(ps.c1_scenarios()[1], 1)
    lm = r["loss_model"]
    assert lm["active"] and lm["kind"] == "model" and lm["isi_spread_ms"] == 7.0
    assert lm["per_rung"]["3"]["p_erase_total"] == pytest.approx(0.7)
    assert lm["per_rung"]["7"]["p_erase_total"] == pytest.approx(m.p_erase(7) / 0.6 * 0.7,
                                                                  abs=1e-6)   # record rounds to 6 dp
    assert r["frames_isi_erased"] > 0


# ---- the silence metric (C1 PRD S0b): consecutive silent in-session windows ------------------- #
def test_silence_metric_agrees_with_the_links_own_count_and_names_runs():
    for seed in (1, 2, 3):
        r = ps.run_one(ps.Scenario.static("static+12", 12.0, payload_bytes=3000), seed)
        for station, s in r["silence"].items():
            # The hook's count of "in session before, decoded nothing" must be the link's
            # `silence_steps` -- the same event `feed_outer_loop` bills as `observe_silence`.
            assert s["silent_windows"] == s["silence_steps"], (seed, station, s)
            assert sum(s["runs"]) == s["silent_windows"]
            assert s["max_run"] == max(s["runs"], default=0)
            assert s["in_session_windows"] <= s["windows"]
    # A failing link (the C1 arm, 70% burst loss) shows consecutive silence and sender retries.
    # Re-stated 2026-10-11: the old claim "retries >= the longest silent run" is not a property
    # since the S2 fade fallback (windows spent in the fallback's hold are silent without being
    # retries: 13 silent windows against 5 retries on seed 2), and with rung 12 a 3 kB transfer is
    # two frames, so seed 1 now completes with a single silent window. Asserted over three seeds.
    runs = [ps.run_one(ps.c1_scenarios()[0], seed) for seed in (1, 2, 3)]
    r = max(runs, key=lambda x: x["silence"]["initiator"]["max_run"])
    s = r["silence"]["initiator"]
    assert s["max_run"] >= 2 and s["max_retries_in_session"] >= 1
    # The aggregate the CLI prints.
    tab = ps.silence_table({"runs": [r]})
    assert tab[r["scenario"]]["initiator"]["max_run_per_session"] == [s["max_run"]]


def test_cli_overrides_tag_the_scenario_name_and_silence_subcommand_runs(tmp_path, capsys):
    out = tmp_path / "isi.json"
    assert ps.main(["run", "--seeds", "1", "--scenario", "static+12", "--p-loss", "0",
                    "--isi-spread-ms", "7", "--p-isi-loss", "0.5", "--out", str(out)]) == 0
    doc = json.loads(out.read_text())
    assert doc["runs"][0]["scenario"] == "static+12@p_loss=0,isi_spread_ms=7,p_isi_loss=0.5"
    assert doc["meta"]["scenarios"][0]["isi_spread_ms"] == 7.0
    assert doc["runs"][0]["loss_model"]["active"] is True
    assert ps.main(["silence", str(out)]) == 0
    assert "static+12@p_loss=0" in capsys.readouterr().out
    # The C1 pair and the deep fades are selectable by name but not in the default matrix:
    # a standing matrix asserts sessions complete, and both sets exist to bound a failure.
    names = {s.name for s in ps.default_scenarios()}
    assert not any(s.name in names for s in ps.c1_scenarios())
    assert not any(s.name in names for s in ps.deep_fade_scenarios())
    assert {s.name for s in ps.deep_fade_scenarios()} == {"fade+6-to--13@10s",
                                                          "fade+6-to--18@10s"}
    assert ps.main(["run", "--seeds", "1", "--scenario", "static+12-isi7ms-0.7",
                    "--out", str(tmp_path / "c1.json")]) == 0


# ---- the below-band hold instruments (prd_short_payload_frame.md step 3 (b)) ---------------- #
def test_fade_duration_sweep_is_the_standing_minus18_arm_at_three_durations():
    """F-b1's sweep: only the held duration moves; the 600 s member IS the standing arm."""
    sweep = ps.fade_duration_scenarios()
    assert [s.name for s in sweep] == [f"fade+6-to--18@10s-for{d:g}s" for d in (300, 600, 1200)]
    for s, d in zip(sweep, ps.FADE_SWEEP_DURATIONS_S):
        assert s.snr_knots == ((0.0, 6.0), (10.0, 6.0), (12.0, -18.0), (10.0 + d, -18.0),
                               (12.0 + d, 6.0))
        assert s.max_virtual_s == d + 1800.0
        assert (s.payload_bytes, s.p_loss, s.robust_control, s.surface_channel) == \
            (ps.FADE_PAYLOAD_BYTES, 0.0, True, "moderate")    # T-fade: 3000 -> 20000, 2026-10-13; robust control
        # advertised since 2026-11-12, as the deployable does (`prd_deep_fade_control_2026-11-12.md` §3)
        # Numerically: mid-ramp, held, mid-recovery, lifted.
        assert s.snr_at(11.0) == pytest.approx(-6.0)
        assert s.snr_at(10.0 + d / 2) == -18.0
        assert s.snr_at(11.0 + d) == pytest.approx(-6.0)
        assert ps.fade_lift_s(s) == 12.0 + d
    standing = next(s for s in ps.deep_fade_scenarios() if s.name == "fade+6-to--18@10s")
    from dataclasses import replace
    assert replace(sweep[1], name=standing.name) == standing
    assert ps.fade_lift_s(standing) == 612.0


def test_peer_vanishes_is_below_every_rung_and_never_lifts():
    """F-b2's arm: after the drop no rung on the ladder can decode, in either direction."""
    v10, v300 = ps.peer_vanishes_scenarios()
    assert v10.name == "vanish@10s" and v300.name == "fade+6-to--13@10s-vanish@300s"
    assert v10.snr_at(9.0) == 6.0 and v10.snr_at(11.0) == pytest.approx(6.0 - 23.0)
    assert v300.snr_at(150.0) == -13.0 and v300.snr_at(301.0) == pytest.approx(-26.5)
    fer = ps.FerModel()
    for s in (v10, v300):
        assert s.max_virtual_s == 3600.0 and s.progress_window_s == 900.0
        assert ps.fade_lift_s(s) is None
        for t in (400.0, 3600.0, 1e6):
            assert s.snr_at(t) == ps.VANISHED_SNR_DB
            assert s.snr_at(t, a_to_b=False) == ps.VANISHED_SNR_DB
        # Every rung a session flies is dead outright; the least-dead rung on the whole ladder
        # (v4 rung 15, since deleted, the -26 dB floor mode, not in any session) is 1 - 6e-12,
        # i.e. under 1e-6 expected decodes across 1e5 frame draws.
        for r in session_rungs():
            assert fer.fer(r, ps.VANISHED_SNR_DB) > 1.0 - 1e-15, r
        for r in range(len(DEFAULT_LADDER)):
            assert fer.fer(r, ps.VANISHED_SNR_DB) > 1.0 - 1e-11, r
    # A static channel has no dip to lift from.
    assert ps.fade_lift_s(ps.Scenario.static("s", 4.0)) is None
    names = {s.name for s in ps.default_scenarios()}
    for fam in (ps.fade_duration_scenarios(), ps.peer_vanishes_scenarios()):
        assert not any(s.name in names for s in fam)


def test_a_vanished_peer_ends_the_shipped_session_and_breaks_no_invariant():
    """The question F-b2 asks, pinned for shipped: the session ENDS, it does not hang."""
    # 6000 B, not the scenario's 3000: since rung 13 (2026-10-12) a 3 kB transfer at +6 dB flies
    # the 4x twin and completes at 11.9 s, before the peer vanishes, so it no longer exercises
    # what this test is about. 6 kB is still in flight when the peer goes.
    rec = ps.run_one(replace(ps.peer_vanishes_scenarios()[0], payload_bytes=6000), 0)
    assert rec["gave_up"] and not rec["delivery_complete"]
    assert rec["wire_delivered_bytes"] < rec["wire_bytes"]
    assert all(v["ok"] for v in rec["invariants"].values()), rec["invariants"]
    assert rec["elapsed_virtual_s"] < 3600.0


def test_a_measured_isi_table_replaces_the_spill_model_and_says_so():
    from arq.protosim import IsiModel
    m = IsiModel(table={4: 0.17, 22: 0.0})
    assert m.active and m.KIND == "measured"
    assert m.p_erase(4) == 0.17 and m.p_erase(22) == 0.0 and m.p_erase(16) == 0.0
    assert IsiModel().KIND == "model" and not IsiModel().active
