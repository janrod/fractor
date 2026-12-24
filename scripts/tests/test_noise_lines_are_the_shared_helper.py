"""The sweep harnesses must scale noise through the ONE shared helper.

Engineering review 2026-09-05 R3. Sixteen harnesses each open-coded

    s2 = float(np.mean(np.abs(faded) ** 2)) / esn0

which references the noise to the **faded** power. That renormalises every frame
to its own realisation and divides the flat-fading outage — the actual error
mechanism on a slow path — out of the curve the sweep is measuring: 7.6 dB at
FER 0.05 (rung 3, ``good``, 2400 sps, N = 200). Two harnesses additionally
carried a ``4000/2400`` symbol-rate factor on 48 kHz **real** audio, worth a
further 3.34 dB.

Prose did not stop this — the correct conversion was in the repo the whole time
(``channel_sim.profiles.awgn4k_sigma2``, ``run_monkey_sweep._sigma2``). So this
file is the guard, in two halves:

* **positive, by identity** — each switched module must hold the *actual
  function object* from :mod:`channel_sim.awgn` in its globals. A copy-pasted
  re-derivation cannot satisfy that, and renaming the local variable cannot
  defeat it (the weakness of a pure text scan).
* **negative, and deliberately narrow** — the two literal shapes that encode the
  two defects, with the four *paired diagnostics* allowlisted by name and
  required to carry their "instantaneous" label in the same file. A broad scan
  would grow false positives and get deleted; a full AST pass over the
  assignment graph is the thorough version and is deferred (P1 D-2).

Run (from repo root):
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        .venv/bin/python -m pytest scripts/tests/test_noise_lines_are_the_shared_helper.py \\
        -q -o addopts=
"""

from __future__ import annotations

import importlib.util
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest  # noqa: E402

import channel_sim.awgn as awgn  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[1]

HELPERS = ("tx_power", "snr4k_noise_var", "add_snr4k_noise",
           "measure_snr4k_real_from_powers")

#: The sixteen sites switched to the transmit-power reference (review R3, item 1.1)
#: plus the two wrong 4 kHz conversions from item 1.2 that live in scripts/.
SWITCHED = (
    "run_goodput_selection_campaign",
    "run_breakpoint_sweep",
    "run_qam_ladder",
    "run_ceiling_fading_validation",
    "run_monkey_sweep",
    "run_fading_turbo_validation",
    "run_equalizer_geometry_sweep",
    "run_chase_64qam",
    "run_baud_sweep",
    "run_doppler_validation",
    "run_outage_diagnosis",
    "run_rolloff_sweep",
    "run_floor_mode_validation",
    "run_deep_floor",
    "run_floor_throughput_ladder",
    "run_acq_gate_roc",
    "run_acq_gate_field_regression",
)

#: The four PAIRED diagnostics that keep per-frame normalisation on purpose (the
#: arms share frames and noise, so the contrast is what they report). They are
#: allowed the shape only while they carry the label that says the axis is not a
#: link curve — the label is the whole point of the exemption.
DIAGNOSTICS = {
    "run_csi_wall_diagnosis": '"snr_convention": "instantaneous"',
    "run_fast_fading_diagnosis": "SNR axis: instantaneous",
    "run_frac_spaced_qam": "SNR axis: instantaneous",
    "run_frac_spaced_proof": "SNR axis: instantaneous",
}

#: REFUTED as a site: ``awgn_floor()`` has no channel, so ``mean|s|²`` *is* the
#: transmit power. Allowlisted so the next reviewer does not re-flag it.
REFUTED = {"run_highrate_ldpc_validation": "REFUTED",
           "run_highrate_wide_rungs": "REFUTED"}

# The two literal shapes, and only those two.
FADED_OVER_ESN0 = re.compile(
    r"np\.mean\(\s*np\.abs\(\s*\w+\s*\)\s*\*\*\s*2\s*\)[^\n]*?/\s*esn0"
)
SYMBOL_RATE_ON_AUDIO = re.compile(r"4000\s*/\s*2400|2400\s*/\s*4000")


def _load(name: str):
    """Import ``scripts/<name>.py`` under a private module name.

    Registered in ``sys.modules`` before execution because a module-level
    ``@dataclass`` looks itself up there.
    """
    spec = importlib.util.spec_from_file_location(f"_p1_{name}", SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.modules.pop(spec.name, None)
    return mod


def _code_only(text: str) -> str:
    """Strip comments and triple-quoted blocks — prose about the defect is not the defect."""
    text = re.sub(r'"""(?:.|\n)*?"""', "", text)
    text = re.sub(r"'''(?:.|\n)*?'''", "", text)
    return re.sub(r"#[^\n]*", "", text)


@pytest.mark.parametrize("name", SWITCHED)
def test_every_switched_sweep_imports_the_shared_helper(name):
    """Identity, not text: the module holds ``channel_sim.awgn``'s own function.

    Fails on the pre-P1 tree for all eighteen — none of them imported anything
    from ``channel_sim.awgn``; each had its own arithmetic.
    """
    mod = _load(name)
    bound = [h for h in HELPERS if getattr(mod, h, None) is getattr(awgn, h)]
    assert bound, (
        f"{name} does not hold any of {HELPERS} from channel_sim.awgn — it is "
        f"re-deriving the 4 kHz convention locally, which is exactly how the "
        f"faded-power reference (R3) survived in sixteen files"
    )


def test_the_roc_harness_no_longer_carries_its_own_noise_sigma():
    """``run_acq_gate_roc.noise_sigma`` was the 4000/2400-on-48-kHz function itself.

    It must be gone, not merely corrected: a second implementation of the
    convention is the defect, and the ROC is the artefact ``prd_acquisition_gate.md``
    reads its k window from.
    """
    mod = _load("run_acq_gate_roc")
    assert getattr(mod, "noise_sigma", None) is None
    assert getattr(mod, "OFF_DB", None) is None


@pytest.mark.parametrize(
    "path", sorted(SCRIPTS.glob("run_*.py")), ids=lambda p: p.stem
)
def test_no_sweep_scales_noise_to_the_faded_power(path):
    """Narrow negative scan for the two defect shapes (P1 D-2).

    On the pre-P1 tree this flags sixteen files. The allowlists are by name and
    each requires its label string in the same file, so an exemption cannot be
    inherited silently by a file that dropped its label.
    """
    src = _code_only(path.read_text())
    hits = FADED_OVER_ESN0.findall(src) + SYMBOL_RATE_ON_AUDIO.findall(src)
    if not hits:
        return
    full = path.read_text()
    if path.stem in DIAGNOSTICS:
        assert DIAGNOSTICS[path.stem] in full, (
            f"{path.stem} keeps the per-frame normalisation but has lost its "
            f"'instantaneous' label — an unlabelled instantaneous axis reads as a "
            f"link curve, which is the half of R3 that is a documentation defect"
        )
        return
    if path.stem in REFUTED:
        assert REFUTED[path.stem] in full
        return
    pytest.fail(
        f"{path.stem} scales noise to the faded power or converts 4 kHz with the "
        f"symbol rate ({hits}); use channel_sim.awgn.tx_power / add_snr4k_noise"
    )


@pytest.mark.parametrize(
    "rel", ["arq/tests/test_link_gate.py", "modem/tests/test_acquisition.py"]
)
def test_the_two_acquisition_tests_use_the_helper_not_their_own_conversion(rel):
    """A test that reproduces the defect it guards against turns a silent error
    into a passing assertion. Both of these injected noise with ``4000/2400`` on
    48 kHz real audio while their comments said −8 dB@4k; they probed 3.34 dB
    (4.49 dB on the active-power basis) hotter than they claimed."""
    src = (SCRIPTS.parent / rel).read_text()
    assert "from channel_sim.awgn import" in src
    assert not SYMBOL_RATE_ON_AUDIO.search(_code_only(src))
