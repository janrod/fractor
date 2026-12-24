"""The honest-pricing options of `arq.protosim` (backlog P1, review #2): off by default and
byte-identical when off; numerically what the measurements say when on.

`docs/bench_results/honest_pricing_2026-09-27.md`.
"""
from __future__ import annotations

import importlib.util
import json
import math

import numpy as np
import pytest

from arq import protosim as ps
from arq.phy import RungLink
from arq.rate_control import DEFAULT_LADDER

_HAVE_REGEN = importlib.util.find_spec("arq.fer_surface_chain") is not None
needs_regen = pytest.mark.skipif(not _HAVE_REGEN,
                                 reason="arq/fer_surface_chain.py not generated in this tree")


# ---- defaults: today's behaviour, to the byte ---------------------------------------------- #
def test_defaults_are_todays_behaviour_and_a_run_record_is_unchanged():
    sc = ps.Scenario.static("static+12", 12.0, payload_bytes=3000)
    assert (sc.fer_source, sc.snr_est_model) == ("shipped", "gaussian")
    explicit = ps.Scenario.static("static+12", 12.0, payload_bytes=3000,
                                  fer_source="shipped", snr_est_model="gaussian")
    r0, r1 = ps.run_one(sc, 1), ps.run_one(explicit, 1)
    assert json.dumps(r0, sort_keys=True) == json.dumps(r1, sort_keys=True)
    assert r0["pricing"] == {"fer_source": "shipped", "snr_est_model": "gaussian",
                             "goodput_bits": {"initiator": "block", "responder": "block"},
                             "estimator": {"kind": "model", "measured_on": "ccir_moderate",
                                           "ceiling_db": {}}}
    assert r0["fer_sources"]["3"] == "cliff"          # the anchor still runs on the cliff
    # A pre-change scenario dict (no pricing keys) still builds, and builds the defaults.
    d = sc.to_dict()
    d.pop("fer_source"), d.pop("snr_est_model")
    assert ps.Scenario.from_dict(d) == sc


def test_unknown_option_values_are_refused_loudly():
    with pytest.raises(ValueError, match="fer_source"):
        ps.Scenario.static("x", 4.0, fer_source="genie")
    with pytest.raises(ValueError, match="snr_est_model"):
        ps.Scenario.static("x", 4.0, snr_est_model="perfect")
    with pytest.raises(ValueError, match="fer_source"):
        ps.FerModel("moderate", 0.5, "genie")
    with pytest.raises(ValueError):
        ps.estimator_report(8, 4.0, "perfect")


# ---- the estimator model: the measured ceiling, and the same draws either way ---------------- #
def test_estimator_model_reproduces_the_measured_rung_20_bias_and_leaves_coherent_rungs_alone():
    """`estimator_bias_2026-09-23.md`, ccir_moderate, rung 8 (ceiling +6.7 dB@4k): reported
    minus true was -2.0 / -3.1 / -5.1 dB at +3 / +6 / +10 dB. Signal-to-(noise+ISI) with that
    ceiling gives -1.5 / -2.7 / -5.0: within 0.6 dB at every point, and the right shape --
    the bias GROWS with SNR, which a constant offset could not do."""
    for true, measured in ((3.0, -2.0), (6.0, -3.1), (10.0, -5.1)):
        bias = ps.estimator_report(8, true, "isi_ceiling") - true
        assert abs(bias - measured) < 0.6, (true, bias, measured)
    # At +30 dB the report sits at the ceiling, as the table's "highest median report" says.
    assert abs(ps.estimator_report(8, 30.0, "isi_ceiling") - 6.7) < 0.05
    # Deep below the ceiling the model is the truth: rung 7 at -11 dB reads -11 to 0.02 dB.
    assert abs(ps.estimator_report(7, -11.0, "isi_ceiling") + 11.0) < 0.02
    # Coherent rungs were measured unbiased (<= 0.3 dB) and get no ceiling at all.
    for rung in (0, 11, 3):
        assert ps.estimator_report(rung, 25.0, "isi_ceiling") == 25.0
        assert DEFAULT_LADDER[rung].name not in ps.ESTIMATOR_CEILING_DB
    # Every split-baud rung has a ceiling; the table is keyed by the ladder's own names.
    for rung in (4, 5, 6, 7, 8, 9):
        assert DEFAULT_LADDER[rung].name in ps.ESTIMATOR_CEILING_DB
    # "gaussian" is the identity on every rung.
    assert all(ps.estimator_report(r, 7.5, "gaussian") == 7.5 for r in range(len(DEFAULT_LADDER)))


def test_estimator_model_changes_only_the_report_and_never_the_frame_outcomes():
    """Same seed, both models: the generator is consumed identically, so `ok` is paired and only
    `meas_db` differs -- and differs by exactly the deterministic ceiling term."""
    rungs = [8, 3, 7, 4]
    got = {}
    for model in ("gaussian", "isi_ceiling"):
        sc = ps.Scenario.static("t", 8.0, snr_est_model=model)
        ch = ps.ReplayChannel(sc, seed=5, fs=48000.0,
                              fer=ps.FerModel(sc.surface_channel, sc.fer_width_db, sc.fer_source))
        rows = []
        t = 0.0
        for rung in rungs:
            stat = ps.StatRung(RungLink(rung))
            for _ in range(50):
                tok = stat.transmit_burst([np.zeros(stat.k, dtype=int)])
                ch.emit("initiator", t, tok, fs_tx=stat.fs)
                rows.append((rung, tok.ok[0], tok.meas_db[0]))
                t += 100.0
        got[model] = rows
    for (r0, ok0, m0), (r1, ok1, m1) in zip(got["gaussian"], got["isi_ceiling"]):
        assert r0 == r1 and ok0 == ok1
        expect = ps.estimator_report(r0, 8.0, "isi_ceiling") - 8.0
        assert math.isclose(m1 - m0, expect, abs_tol=1e-9)
    # Rung 8 at a true +8 dB reports ~4 dB lower; rung 3 reports the same as before.
    bias20 = ps.estimator_report(8, 8.0, "isi_ceiling") - 8.0
    assert -4.5 < bias20 < -3.5
    assert ps.estimator_report(3, 8.0, "isi_ceiling") == 8.0


def test_estimator_model_is_labelled_a_model_in_the_run_record():
    sc = ps.Scenario.fade("f", 6.0, -6.0, t_start_s=10.0, duration_s=300.0, ramp_s=2.0,
                          payload_bytes=600, max_virtual_s=1200.0, snr_est_model="isi_ceiling")
    r = ps.run_one(sc, 2)
    est = r["pricing"]["estimator"]
    assert r["pricing"]["snr_est_model"] == "isi_ceiling"
    assert est["kind"] == "model" and est["measured_on"] == "ccir_moderate"
    assert est["ceiling_db"] == {DEFAULT_LADDER[k].name: ps.ESTIMATOR_CEILING_DB[DEFAULT_LADDER[k].name]
                                 for k in (4, 5, 6, 7, 8, 9)}
    assert all(v["ok"] for v in r["invariants"].values())


# ---- the regenerated surfaces --------------------------------------------------------------- #
@needs_regen
def test_chain_source_prices_the_anchor_on_its_measured_row_not_the_cliff():
    from arq import fer_surface_chain as regen

    name = DEFAULT_LADDER[3].name
    assert DEFAULT_LADDER[3].fer_key is None
    fm = ps.FerModel("moderate", 0.5, "chain")
    assert fm.source(3) == "chain+cliff"
    row, grid = regen.FER_SURFACE_CHAIN[name]["moderate"], regen.SNR_GRID_DB
    for snr in grid:
        assert fm.fer(3, snr) == pytest.approx(row[grid.index(snr)])
    mid = 0.5 * (grid[3] + grid[4])
    assert fm.fer(3, mid) == pytest.approx(0.5 * (row[3] + row[4]))
    # Below the regenerated grid the cliff can only make it worse, as for the shipped grid.
    assert fm.fer(3, grid[0] - 5.0) >= max(row[0], fm.cliff(3, grid[0] - 5.0)) - 1e-12
    # The shipped source still runs the anchor on the cliff.
    assert ps.FerModel("moderate", 0.5, "shipped").source(3) == "cliff"


@needs_regen
def test_shipped_plus_anchor_changes_rung_8_only():
    from arq import fer_surface_chain as regen

    a = ps.FerModel("moderate", 0.5, "shipped")
    b = ps.FerModel("moderate", 0.5, "shipped+anchor")
    assert b.source(3) == "baseband+cliff"
    # rungs with a shipped surface row (v4 4 and 7, which this used to name, were deleted at v5)
    for rung in (0, 1, 2, 4, 7):
        assert a.source(rung) == b.source(rung)
        for snr in (-6.0, 4.0, 12.0, 20.0):
            assert a.fer(rung, snr) == b.fer(rung, snr)
    row = regen.FER_SURFACE_BASEBAND[DEFAULT_LADDER[3].name]["moderate"]
    assert b.fer(3, regen.SNR_GRID_DB[-1]) == pytest.approx(row[-1])


@needs_regen
def test_regenerated_module_declares_its_geometry_and_covers_the_anchor():
    from arq import fer_surface_chain as regen
    from modem.passband import SHIPPED_SYMBOL_RATE

    assert regen.GENERATED_AT_SYMBOL_RATE == SHIPPED_SYMBOL_RATE
    assert regen.CFO_HZ == 8.0 and regen.BLOCKS >= 64
    for name, chans in regen.FER_SURFACE_CHAIN.items():
        assert any(p.name == name for p in DEFAULT_LADDER), name
        for ch, row in chans.items():
            assert ch in regen.CHANNELS and len(row) == len(regen.SNR_GRID_DB)
            assert all(0.0 <= v <= 1.0 for v in row)
    assert DEFAULT_LADDER[3].name in regen.FER_SURFACE_CHAIN
    assert DEFAULT_LADDER[3].name in regen.FER_SURFACE_BASEBAND


@needs_regen
def test_cli_overrides_tag_the_scenario_with_the_pricing(tmp_path, capsys):
    out = tmp_path / "r.json"
    rc = ps.main(["run", "--seeds", "1", "--scenario", "h6-static0", "--fer-source", "chain",
                  "--snr-est-model", "isi_ceiling", "--out", str(out)])
    assert rc == 0
    doc = json.loads(out.read_text())
    assert doc["runs"][0]["scenario"] == "h6-static0@fer_source=chain,snr_est_model=isi_ceiling"
    assert doc["runs"][0]["pricing"]["fer_source"] == "chain"
    assert doc["runs"][0]["fer_sources"]["3"] == "chain+cliff"
