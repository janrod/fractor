"""Fast smoke for scripts/run_highrate_wide_rungs.py.

Runs the harness at a tiny block count over a couple of SNR points and checks the shape of
its output — the three wide rungs with their realised block sizes (k = 1539/1620/1701),
finite info_bps, and that the AWGN leg is non-vacuous (at least one rung's FER moves across
the swept SNRs). It does NOT assert absolute FER values (that is the full run's job); this
guards that the script runs, writes a well-formed artefact, and is wired to the DUT.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts._sweep import EXIT_OK
from scripts.run_highrate_wide_rungs import main

# rate -> realised code k (block_bits). Cross-checked against get_code in the full run and
# in arq/tests/test_rate_control.py; pinned here so a code regression that changes k is loud.
EXPECTED_K = {"4/5": 1539, "5/6": 1620, "7/8": 1701}


def test_smoke_writes_artefact_with_three_rungs(tmp_path):
    out = tmp_path / "wide.json"
    # Two SNR points straddling the AWGN waterfall (+8 err-prone, +14 clean) so at least one
    # rung's FER varies; blocks tiny for speed.
    rc = main(["--blocks", "2", "--snrs", "8", "14", "--seed", "1", "--out", str(out)])
    assert rc == EXIT_OK

    assert out.exists()
    doc = json.loads(out.read_text())
    assert doc["evidence"] == "sim"
    assert doc["snr_convention"] == "transmit_power"

    rungs = {r["code_rate"]: r for r in doc["rungs"]}
    assert set(rungs) == set(EXPECTED_K)
    for rate, k in EXPECTED_K.items():
        r = rungs[rate]
        assert r["block_bits"] == k
        assert r["info_bps"] > 0 and r["info_bps"] == r["info_bps"]  # finite

    # Non-vacuous: at least one rung's AWGN FER varies across the two SNR points.
    awgn = {}
    for row in doc["rows"]:
        if row["leg"] == "awgn":
            awgn.setdefault(row["rung"], []).append(row["fer"])
    assert any(len(set(v)) > 1 for v in awgn.values()), \
        f"AWGN leg vacuous across SNRs: {awgn}"
