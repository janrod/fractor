"""The wall-clock sim's modelled drive (BACKLOG 2aa): with ``drive="keyed"`` an emission lands at its keyed power's
offset from the named family, in the blocking capture and the streaming band floor alike."""
import numpy as np
import pytest

from arq.phy import KEYED_POWER_ANCHOR, KEYED_POWER_ROBUST
from arq.wallclock_sim import RadioChannel

FS = 48000.0
SNR = 20.0          # well above the band noise, so the signal power reads cleanly off the capture


def _tone(power: float, seconds: float = 2.0) -> np.ndarray:
    t = np.arange(int(seconds * FS)) / FS
    return np.sqrt(2.0 * power) * np.sin(2 * np.pi * 1517.3 * t)


def _arrival_db(ch: RadioChannel, power: float) -> float:
    """Arrival SNR minus the label: the emission's power over the noise the capture carries, on the 4 kHz law."""
    ch.emit("A", 0.5, _tone(power))
    y, heard = ch.capture("B", 0.0, 3.0)
    assert heard == ["A"]
    sig = y[int(0.6 * FS): int(2.4 * FS)]
    noise_only = y[int(2.6 * FS):]
    n0 = float(np.var(noise_only))
    p_sig = float(np.var(sig)) - n0
    snr = 10 * np.log10(p_sig / (n0 * 4000.0 / (FS / 2.0)))
    return snr - SNR


@pytest.mark.parametrize("snr_ref,anchor_db,robust_db", [("anchor", 0.0, 6.63), ("robust", -6.63, 0.0)])
def test_keyed_blocking_capture_lands_each_family_at_its_keyed_power(snr_ref, anchor_db, robust_db):
    for power, want in ((KEYED_POWER_ANCHOR, anchor_db), (KEYED_POWER_ROBUST, robust_db)):
        ch = RadioChannel(FS, snr4k_db=SNR, cfo_hz=0.0, seed=3, drive="keyed", snr_ref=snr_ref)
        assert _arrival_db(ch, power) == pytest.approx(want, abs=0.25)


def test_normalised_blocking_capture_lands_every_emission_at_the_label():
    for power in (KEYED_POWER_ANCHOR, KEYED_POWER_ROBUST):
        ch = RadioChannel(FS, snr4k_db=SNR, cfo_hz=0.0, seed=3)
        assert _arrival_db(ch, power) == pytest.approx(0.0, abs=0.25)


def test_keyed_band_floor_is_the_named_familys_whatever_keyed_first():
    """The streaming floor was referenced to the first burst on the medium, so its label was whichever family keyed
    first; keyed, it is the named family's from the start."""
    a = RadioChannel(FS, snr4k_db=SNR, drive="keyed")
    b = RadioChannel(FS, snr4k_db=SNR, drive="keyed")
    a.emit("A", 0.0, _tone(KEYED_POWER_ROBUST, 0.2))
    b.emit("A", 0.0, _tone(KEYED_POWER_ANCHOR, 0.2))
    want = (KEYED_POWER_ANCHOR / 10 ** (SNR / 10)) * (FS / 2.0) / 4000.0
    assert a._band_floor_sigma2() == pytest.approx(want) == b._band_floor_sigma2()
    assert a._floor_sigma2() == pytest.approx(want)


def test_an_unknown_mode_or_reference_is_refused():
    with pytest.raises(ValueError):
        RadioChannel(FS, drive="loud")
    with pytest.raises(ValueError):
        RadioChannel(FS, drive="keyed", snr_ref="data")
