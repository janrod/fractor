"""The instruments behind `docs/bench_results/chain_surface_aligned_2026-09-27.md`.

Three harnesses share the station chain's block construction: `run_surface_through_chain.py`
(arms A/F, the aligned column), `run_anchor_rising_floor.py` (the rung-3 mechanism) and
`run_chain_burst_structure.py` (`--arms`). What is pinned here is what makes their numbers
comparable: every arm is a RECEIVER-ONLY variant of the deployable's own `RungLink` decoding
byte-identical audio, the pairing is on (snr, block) and never on the arm, the three
harnesses build the SAME block from the same seed, the McNemar helper is exact at its
closed-form points, the aligned emitter writes an importable module without touching the
chain module, and the gap-closed statistic is what the doc says it is.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

_REPO = Path(__file__).resolve().parents[2]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, _REPO / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def stc():
    return _load("_stc_t", "scripts/run_surface_through_chain.py")


@pytest.fixture(scope="module")
def anchor():
    return _load("_anchor_t", "scripts/run_anchor_rising_floor.py")


@pytest.fixture(scope="module")
def burst():
    return _load("_burst_t", "scripts/run_chain_burst_structure.py")


# --------------------------------------------------------------------------------------- #
# The aligned arms are receiver-only constructor arguments of the deployable's own link
# --------------------------------------------------------------------------------------- #
def test_the_aligned_arms_transmit_byte_identical_audio(stc):
    from arq.phy import RungLink
    msg = np.zeros(RungLink(3).k, dtype=int)
    ref = RungLink(3).transmit_burst([msg])
    for arm, kw in stc.CHAIN_LINK_KW.items():
        link = RungLink(3, **kw)
        assert np.array_equal(ref, link.transmit_burst([msg])), arm
    assert stc.CHAIN_LINK_KW["C"] == {}                          # C IS the shipped receiver
    assert stc.CHAIN_LINK_KW["F"]["tap_lead_fallback"] is True
    assert stc.CHAIN_LINK_KW["A"]["tap_lead_max"] == stc.TAP_LEAD_MAX == 4
    assert RungLink(3, **stc.CHAIN_LINK_KW["F"]).ota.turbo.cfg.tap_lead_max == 4
    # Since the 2026-09-27 owner gate the bare RungLink carries the fallback alignment, and
    # since 2026-09-28 the peak-relative energy gate (`acq_gate_validation_2026-09-28.md`);
    # arm L is the receiver the published rows were made with, A/F keep the legacy gate
    # they were measured on explicitly, and C == P is the shipped receiver.
    assert RungLink(3).ota.turbo.cfg.tap_lead_max == 4
    assert RungLink(3).ota.cfg.acq_gate == "peak"
    legacy = RungLink(3, **stc.CHAIN_LINK_KW["L"])
    assert legacy.ota.turbo.cfg.tap_lead_max == 0 and legacy.ota.cfg.acq_gate == "legacy"
    for arm in ("A", "F", "L"):
        assert RungLink(3, **stc.CHAIN_LINK_KW[arm]).ota.cfg.acq_gate == "legacy", arm
    for arm in ("C", "G", "P"):
        assert RungLink(3, **stc.CHAIN_LINK_KW[arm]).ota.cfg.acq_gate == "peak", arm
    assert RungLink(3, **stc.CHAIN_LINK_KW["G"]).ota.turbo.cfg.tap_lead_max == 0
    assert RungLink(3, **stc.CHAIN_LINK_KW["P"]).ota.turbo.cfg.tap_lead_fallback is True
    # Owner gate 11 (2026-09-28, `opt3`): the bare rung now list-decodes every lead and times
    # on every known symbol; Q is the receiver arm C named between the energy-gate landing and
    # that gate (`arq.phy.RX_BEFORE_OPT3`), and P == Q is that receiver on its explicit path.
    from arq.phy import RX_BEFORE_OPT3
    assert stc.CHAIN_LINK_KW["Q"] == RX_BEFORE_OPT3
    q, pp, c = (RungLink(3, **stc.CHAIN_LINK_KW[a]) for a in ("Q", "P", "C"))
    assert pp.ota.turbo.cfg == q.ota.turbo.cfg and pp.ota.cfg == q.ota.cfg
    assert not q.ota.turbo.cfg.tap_lead_fallback_all and q.ota.cfg.fine_timing_ref == "preamble"
    assert c.ota.turbo.cfg.tap_lead_fallback_all and c.ota.cfg.fine_timing_ref == "known"
    for arm in ("L", "A", "F"):
        assert RungLink(3, **stc.CHAIN_LINK_KW[arm]).ota.cfg.fine_timing_ref == "preamble", arm
    assert "Q" in stc.CHAIN_ARMS


def test_a_block_is_seeded_on_snr_and_block_only(stc):
    from arq.phy import RungLink
    link = RungLink(3)
    b1, n1, o1 = stc.chain_audio(link, "moderate", 10.0, 3)
    b2, n2, o2 = stc.chain_audio(link, "moderate", 10.0, 3)
    assert np.array_equal(b1, b2) and np.array_equal(n1, n2) and o1 == o2
    b3, n3, _ = stc.chain_audio(link, "moderate", 10.0, 4)
    assert not np.array_equal(n1, n3)
    assert n1.dtype == np.float32


def test_grouped_chain_arms_share_the_audio_and_return_one_record_each(stc, monkeypatch):
    seen = []
    real = stc.chain_audio

    def spy(link, channel, snr, b):
        r = real(link, channel, snr, b)
        seen.append(r[1])
        return r
    monkeypatch.setattr(stc, "chain_audio", spy)
    recs = stc._task({"arms": ["C", "F"], "rung": 3, "channel": "awgn", "snr": 24.0, "blocks": 2})
    assert [r["arm"] for r in recs] == ["C", "F"]
    assert len(seen) == 2                                   # one audio draw per block, not per arm
    for r in recs:
        assert r["blocks"] == 2 and len(r["ok"]) == 2 and r["evidence"] == "passband-sim"
        assert r["group"] == ["C", "F"] and r["cfo_hz"] == stc.CFO_HZ
        assert r["decoded"] == 2                            # +24 dB AWGN decodes
    assert recs[1]["tap_lead_max"] == 4 and recs[1]["fb"] == [0, 0]   # nothing failed: no 2nd pass
    assert recs[0]["ok"] == recs[1]["ok"]                   # F is byte-identical to C where C decodes


def test_mcnemar_is_exact_at_closed_form_points(stc):
    assert stc.mcnemar_p(0, 0) == 1.0
    assert stc.mcnemar_p(3, 3) == 1.0
    assert abs(stc.mcnemar_p(5, 0) - 2 / 32) < 1e-12
    assert stc.mcnemar_p(80, 0) < 1e-20
    a = {"ok": [1, 1, 0, 0, 1]}; b = {"ok": [1, 0, 0, 1, 1]}
    assert stc.paired(a, b) == (1, 1)
    assert stc.paired(None, b) == (0, 0)


def _fake_recs(stc, rung=3, ch="moderate", blocks=8):
    """Synthetic records: C fails 4/8 at the top, F fails 1/8, genie (B) 0/8."""
    recs = {}
    for snr in stc.GRID_DB:
        ok_c = [1] * blocks if snr < 18 else [0, 0, 0, 0, 1, 1, 1, 1]
        ok_f = [1] * blocks if snr < 18 else [0, 1, 1, 1, 1, 1, 1, 1]
        for arm, ok in (("C", ok_c), ("A", ok_f), ("F", ok_f), ("B", [1] * blocks)):
            recs[(arm, rung, ch, snr, blocks)] = {
                "arm": arm, "rung": rung, "channel": ch, "snr": snr, "blocks": blocks,
                "decoded": sum(ok), "fer": 1 - sum(ok) / blocks, "ok": list(ok),
                "lead": [2] * blocks if arm == "A" else [0] * blocks, "fb": [0] * blocks}
    return recs


def test_gap_closed_is_the_fraction_of_the_chain_to_genie_gap(stc, capsys):
    recs = _fake_recs(stc)
    # The fake records play the pre-gate game: C is the reference (what arm L is today).
    rows = stc.aligned_summary(recs, 8, ref="C", arms=("A", "F"))
    capsys.readouterr()
    (row,) = rows
    assert row["fer_C"] == pytest.approx(0.5) and row["fer_F"] == pytest.approx(0.125)
    assert row["genie"] == pytest.approx(0.0)                # rung 3 has no fer_key: the B arm
    assert row["gap_F"] == pytest.approx((0.5 - 0.125) / 0.5)
    assert row["first_C"] is None or row["first_C"] < 18     # C reads 0 below +18 in the fake
    assert row["F_vs_C_win"] == 3 * 5 and row["F_vs_C_lose"] == 0
    assert row["cells_F_loses"] == 0


def test_emit_aligned_writes_an_importable_sibling_and_leaves_the_chain_module_alone(stc, tmp_path):
    recs = _fake_recs(stc)
    for ch in ("good", "awgn"):
        recs.update(_fake_recs(stc, ch=ch))
    chain_module = _REPO / "arq" / "fer_surface_chain.py"
    before = chain_module.read_text()
    dst = tmp_path / "fer_surface_chain_aligned.py"
    assert stc.emit_aligned(recs, 8, dst) == 0
    assert chain_module.read_text() == before
    spec = importlib.util.spec_from_file_location("_aligned_t", dst)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    from arq.rate_control import DEFAULT_LADDER
    name = DEFAULT_LADDER[3].name
    assert set(mod.FER_SURFACE_CHAIN_ALIGNED) == {name}
    assert mod.FER_SURFACE_CHAIN_ALIGNED[name]["moderate"][-1] == pytest.approx(0.125)
    assert mod.FER_SURFACE_CHAIN_SELECT[name]["good"][0] == 0.0
    assert mod.SELECT_LEAD_HISTOGRAM[name]["moderate"] == [0, 0, 8 * len(stc.GRID_DB), 0, 0]
    assert mod.TAP_LEAD_MAX == 4 and mod.TAP_LEAD_FALLBACK is True and mod.BLOCKS == 8
    assert tuple(mod.SNR_GRID_DB) == tuple(stc.GRID_DB)


# --------------------------------------------------------------------------------------- #
# The anchor harness decodes the chain's own frames and its genie grid is right
# --------------------------------------------------------------------------------------- #
def test_the_anchor_harness_builds_the_chain_harness_block(stc, anchor):
    link = anchor.link_for("shipped")
    ba, na, oa = stc.chain_audio(link, "moderate", 12.0, 1)
    bb, nb, clean, ob = anchor.chain_frame(link, "moderate", 12.0, 1)
    assert np.array_equal(ba, bb) and np.array_equal(na, nb) and oa == ob
    assert clean.size == nb.size and np.all(clean[:ob] == 0.0)


def test_the_true_frame_start_is_what_acquisition_recovers_on_awgn(anchor):
    r = anchor.run_frame(24.0, 0, ("shipped", "mirror", "genie_timing", "genie_cfo"), channel="awgn")
    assert r["diag"]["timing_err_sym"] == 0.0
    assert abs(r["diag"]["cfo_err_hz"]) < 0.2                 # the fine CFO reads the 8 Hz dial
    assert all(v == 1 for v in r["arms"].values())


def test_the_gate_diagnostic_copy_reproduces_the_shipped_detector_where_the_branches_coincide(anchor):
    """The one line that differs (`bar`) is inert when the LEGACY detector is on its median
    branch and k = 0.5, so on such a window the copy must return the identical AcquisitionResult
    to the legacy rule -- named explicitly, since the default rule moved to the peak-relative
    bar on 2026-09-28 -- and the context manager must restore the shipped function afterwards."""
    import modem.otalink as ol
    from modem.acquisition import estimate_cfo_timing, make_repeated_preamble
    rng = np.random.default_rng(3)
    ls, m, fs = 16, 16, 2000.0
    pre = make_repeated_preamble(ls, m)
    sig = np.concatenate([np.zeros(300), pre, rng.choice([-1, 1], 2000) + 0j, np.zeros(300)])
    rx = sig + 0.3 * (rng.standard_normal(sig.size) + 1j * rng.standard_normal(sig.size))  # ~10 dB
    a = estimate_cfo_timing(rx, ls, m, fs, gate="legacy")
    with anchor._median_bar(0.5):
        assert ol.estimate_cfo_timing is anchor._estimate_cfo_timing_median_bar
        b = anchor._estimate_cfo_timing_median_bar(rx, ls, m, fs, gate="legacy")
    assert ol.estimate_cfo_timing is estimate_cfo_timing
    assert anchor._GATE_K["k"] == anchor.GATE_K_DEFAULT
    assert (a.timing, a.cfo_hz, a.metric, a.metric_median) == (b.timing, b.cfo_hz, b.metric, b.metric_median)
    assert abs(a.timing - 300) <= 1


def test_the_gate_diagnostic_reads_the_branch_the_detector_takes(anchor):
    """`gate_diag` recomputes the detector's own R trace; on a clean +24 dB window the median
    (the noise floor) is far below 2% of the peak, so the max-relative branch is what the shipped
    detector takes -- and on AWGN the preamble is never below that bar."""
    link = anchor.link_for("shipped")
    _bits, noisy, _clean, off = anchor.chain_frame(link, "awgn", 24.0, 0)
    d = anchor.gate_diag(link, noisy, off)
    assert d["max_branch"] is True and d["rmed_over_rmax"] < 0.02
    assert d["preamble_gated"] is False and d["r_pre_at_over_rmax"] > 0.5


def test_every_anchor_arm_is_receiver_only_and_the_shipped_arm_is_bare(anchor):
    from arq.phy import RungLink
    assert anchor.link_for("shipped").ota.turbo.cfg.tap_lead_max == 0
    msg = np.zeros(RungLink(3).k, dtype=int)
    ref = RungLink(3).transmit_burst([msg])
    for arm in anchor.LINK_KW:
        assert np.array_equal(ref, anchor.link_for(arm).transmit_burst([msg])), arm
    assert anchor.link_for("select5").ota.turbo.cfg.tap_lead_max == 5
    assert set(anchor.ARMS) == set(anchor.CUMULATIVE) | set(anchor.SINGLE)


# --------------------------------------------------------------------------------------- #
# The burst-structure arms and shape statistics
# --------------------------------------------------------------------------------------- #
def test_burst_arms_are_receiver_only_and_the_shape_statistics_are_right(burst):
    from arq.phy import RungLink
    msgs = [np.zeros(RungLink(3).k, dtype=int)] * 2
    ref = RungLink(3).transmit_burst(msgs)
    for arm, kw in burst.ARM_KW.items():
        assert np.array_equal(ref, RungLink(3, **kw).transmit_burst(msgs)), arm
    oks = [[True] * 4, [False] * 4, [True, False, False, True], [True] * 4]
    s = burst.summarise(oks, 4)
    assert s["fer"] == pytest.approx(6 / 16)
    assert s["p0"] == pytest.approx(0.25) and s["pn"] == pytest.approx(0.5)
    assert s["all_or_nothing"] == pytest.approx(0.75)
    assert s["fer_given_first"] == pytest.approx(2 / 9)       # 3 bursts with frame 1 ok: 9 later frames, 2 fail
    assert s["hist"] == [1, 0, 1, 0, 2]


def test_a_burst_is_seeded_on_the_trial_not_the_arm(burst):
    from arq.phy import RungLink
    link = RungLink(3)
    f1, n1 = burst.burst_audio(link, 10.0, 2, 12345, None)
    f2, n2 = burst.burst_audio(RungLink(3, tap_lead_max=4), 10.0, 2, 12345, None)
    assert all(np.array_equal(a, b) for a, b in zip(f1, f2)) and np.array_equal(n1, n2)
