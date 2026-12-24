"""`scripts/run_acq_gate_validation.py` -- the instrument behind
`docs/bench_results/acq_gate_validation_2026-09-27.md`.

Pinned with no radio: every arm is a receiver-only variant of the deployable's own `RungLink`
transmitting byte-identical audio; L is the pre-2026-09-27 receiver and C the bare rung; a
QRN block and a near-silent block are seeded on (snr, block) like the chain harness's, never on
the arm; the near-silent builder puts its floor where it says; and the verdict logic fires on
exactly the records it should.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

_REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def val():
    spec = importlib.util.spec_from_file_location("_val_t", _REPO / "scripts" / "run_acq_gate_validation.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_val_t"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_arms_are_receiver_only_and_l_is_the_pre_gate_receiver(val):
    from arq.phy import RungLink
    msg = np.zeros(RungLink(3).k, dtype=int)
    ref = RungLink(3).transmit_burst([msg])
    for arm in val.ARMS:
        link = val.link_for(arm, 3)
        assert np.array_equal(ref, link.transmit_burst([msg])), arm
    L, G, F, C = (val.link_for(a, 3) for a in "LGFC")
    assert L.ota.cfg.acq_gate == "legacy" and L.ota.turbo.cfg.tap_lead_max == 0
    assert G.ota.cfg.acq_gate == "peak" and G.ota.turbo.cfg.tap_lead_max == 0
    assert F.ota.cfg.acq_gate == "legacy" and F.ota.turbo.cfg.tap_lead_fallback
    assert C.ota.cfg.acq_gate == "peak" and C.ota.turbo.cfg.tap_lead_max == 4
    # Since 2026-09-28 the bare RungLink carried arm C (peak gate at 0.05 + fallback alignment),
    # and the reference arms name the legacy gate explicitly so their meaning survived the flip.
    # Owner gate 11 the same day moved the bare rung again (the `opt3` front end), AFTER this
    # document, so C now names the pre-opt3 front end explicitly (`arq.phy.RX_BEFORE_OPT3`)
    # and the bare rung differs from it in exactly those two receiver-only fields.
    from arq.phy import RX_BEFORE_OPT3
    bare = RungLink(3)
    assert bare.ota.cfg.acq_gate == C.ota.cfg.acq_gate == "peak"
    assert RungLink(3, **RX_BEFORE_OPT3).ota.turbo.cfg == C.ota.turbo.cfg
    assert RungLink(3, **RX_BEFORE_OPT3).ota.cfg == C.ota.cfg
    assert bare.ota.turbo.cfg.tap_lead_fallback_all and not C.ota.turbo.cfg.tap_lead_fallback_all
    assert bare.ota.cfg.fine_timing_ref == "known" and C.ota.cfg.fine_timing_ref == "preamble"
    assert val.ARMS["F"] == {"acq_gate": "legacy", **RX_BEFORE_OPT3}
    assert val.ARMS["L"]["acq_gate"] == "legacy"
    # `--gate` re-points only the candidate arms.
    assert val.link_for("G", 3, "cs").ota.cfg.acq_gate == "cs"
    assert val.link_for("L", 3, "cs").ota.cfg.acq_gate == "legacy"


def test_qrn_and_silent_blocks_are_seeded_on_the_cell_not_the_arm(val):
    link = val.link_for("L", 0)
    b1, n1, o1 = val.chain_audio_qrn(link, "awgn", 20.0, 3, 30.0)
    b2, n2, o2 = val.chain_audio_qrn(val.link_for("C", 0), "awgn", 20.0, 3, 30.0)
    assert np.array_equal(b1, b2) and np.array_equal(n1, n2) and o1 == o2
    # The plain chain block with the same seed carries the same bits at the same offset, and
    # the QRN block differs from it only by the crash train (same noise draw underneath).
    bp, npl, op = val.chain_mod().chain_audio(link, "awgn", 20.0, 3)
    assert np.array_equal(b1, bp) and o1 == op and not np.array_equal(n1, npl)
    s1 = val.silent_audio(link, 60.0, 2)
    s2 = val.silent_audio(val.link_for("G", 0), 60.0, 2)
    assert np.array_equal(s1[1], s2[1]) and s1[2] == s2[2]


def test_the_silent_builder_puts_the_floor_where_it_says(val):
    from channel_sim.awgn import tx_power
    link = val.link_for("L", 0)
    bits, w, off = val.silent_audio(link, 40.0, 0)
    tx = link.transmit_burst([bits])
    lead = int(0.1 * link.fs)
    floor = float(np.mean(w[:lead].astype(float) ** 2))          # before the burst: floor only
    assert 10 * np.log10(tx_power(tx) / floor) == pytest.approx(40.0, abs=0.5)
    _, silent, _ = val.silent_audio(link, None, 0)
    assert np.all(silent[:lead] == 0.0)


def test_the_verdicts_fire_on_a_lost_cell_and_hold_on_a_clean_one(val, capsys):
    def rec(leg, arm, rung, ch, snr, ok, **extra):
        ok = list(ok)
        r = {"leg": leg, "arm": arm, "rung": rung, "channel": ch, "snr": snr, "blocks": len(ok),
             "ok": ok, "decoded": sum(ok), "fer": 1 - sum(ok) / len(ok), "err_sym": [0.0] * len(ok),
             "over_floor_db": extra.get("over_floor_db"), "floor_db": extra.get("floor_db")}
        return val._key(r), r
    clean = dict([rec("ladder", "L", 3, "moderate", 20.0, [1, 0] * 8),
                  rec("ladder", "G", 3, "moderate", 20.0, [1, 1] * 8),
                  rec("ladder", "F", 3, "moderate", 20.0, [1, 1] * 8),
                  rec("ladder", "C", 3, "moderate", 20.0, [1, 1] * 8)])
    v = val.report(clean)
    capsys.readouterr()
    assert v["V1"]["G_vs_L_lost_cells_fading"] == [] and v["V1"]["C_vs_F_bad_pooled"] == []
    lost = dict([rec("ladder", "L", 3, "awgn", 12.0, [1] * 16),
                 rec("ladder", "G", 3, "awgn", 12.0, [1] * 8 + [0] * 8),
                 rec("ladder", "F", 3, "awgn", 12.0, [1] * 16),
                 rec("ladder", "C", 3, "awgn", 12.0, [1] * 16)])
    v = val.report(lost)
    capsys.readouterr()
    assert v["V2"]["G_vs_L_awgn_blocks_lost_ge8"] == 8 and len(v["V2"]["G_vs_L_awgn_lost_cells"]) == 1
    assert v["V2"]["C_vs_F_awgn_blocks_lost_ge8"] == 0
