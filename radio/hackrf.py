"""HackRF safety layer + control — the fry-proof gate for the two-SDR bench.

Two HackRF Ones wired **ANT ──[fixed pad]── ANT** (with their 10 MHz references
shared CLKOUT→CLKIN) make a conducted, ambient-noise-free, license-free RF link at
deep SNR — the floor mode's home turf. The one non-negotiable is that a transmit
**can never damage the receiving HackRF's front end**. This module makes that a
matter of *physics*, not software: a fixed resistive attenuator between the two ANT
ports caps the power the RX can ever see, regardless of any gain setting, script bug,
or wrong command.

The safety envelope (Great Scott Gadgets HackRF One documentation):

- **TX output** tops out around **+15 dBm** across the band (it varies with
  frequency; +15 dBm is the widely-documented worst case). We use the worst case for
  the guarantee — the RX must survive the loudest the TX could ever be.
- **RX absolute maximum** before damage is **~0 dBm** (1 mW) at the ANT port —
  "never exceed."
- **RX comfortable operating** level is **≤ −20 dBm**: below this the front-end LNA
  is linear and there is generous margin to the damage line. We arm TX only when the
  guaranteed RX level sits at or under this.

The math the whole bench rests on, for a pad of ``P`` dB::

    RX_dBm(worst case) = TX_dBm_max − P = +15 − P

    P = 40 dB  →  RX = −25 dBm   (5 dB below the safe line, 25 dB below damage)  ARM
    P = 35 dB  →  RX = −20 dBm   (exactly the safe line)                          ARM
    P = 15 dB  →  RX =   0 dBm   (at the damage line)                             BLOCK
    P =  0 dB  →  RX = +15 dBm   (destroys the RX)                                BLOCK

:func:`evaluate_pad` is the pure decision function; :class:`TxInterlock` refuses to
arm transmit until a pad that clears it is confirmed. :class:`HackRFDevice` is the
thin (lazily-imported, subprocess) control wrapper; :func:`parse_hackrf_info` reads
``hackrf_info`` output. The DSP that rides this link lives elsewhere — this file is
only the hardware gate and is import-safe on any machine (no HackRF tools needed to
import it; they are only invoked on the operator's bench).
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .hackrf_iq import audio_to_iq, iq_to_audio
from .hardware import AudioDevice

__all__ = [
    "HACKRF_TX_DBM_MAX",
    "HACKRF_RX_SAFE_DBM",
    "HACKRF_RX_DAMAGE_DBM",
    "MIN_PAD_DB_TO_ARM",
    "RECOMMENDED_PAD_DB",
    "PadVerdict",
    "evaluate_pad",
    "free_space_path_loss_db",
    "RadiatedVerdict",
    "evaluate_radiated",
    "HackRFInfo",
    "parse_hackrf_info",
    "TxArmError",
    "TxInterlock",
    "HackRFDevice",
    "HackRFRadio",
    "MockHackRFRunner",
]

# --- RF safety envelope (dBm), from the HackRF One documentation. ----------- #
#: Worst-case TX output the HackRF can produce anywhere in-band. The guarantee uses
#: this (not a typical value): the RX must survive the loudest the TX can ever be.
HACKRF_TX_DBM_MAX = 15.0
#: RX level below which the front end is linear with generous headroom. Arm target.
HACKRF_RX_SAFE_DBM = -20.0
#: RX absolute-maximum ("never exceed") input at the ANT port. Above this, damage.
HACKRF_RX_DAMAGE_DBM = 0.0

#: Minimum pad (dB) that pulls the worst-case RX level to the safe line or below —
#: the hard gate to arm TX. TX_max − pad ≤ SAFE  ⇒  pad ≥ TX_max − SAFE = 35 dB.
MIN_PAD_DB_TO_ARM = HACKRF_TX_DBM_MAX - HACKRF_RX_SAFE_DBM  # 35.0
#: What to actually buy/use — 40 dB gives 5 dB of margin past the safe line and a
#: round-number part is easy to source (see docs). Stacking pads only adds margin.
RECOMMENDED_PAD_DB = 40.0


@dataclass(frozen=True)
class PadVerdict:
    """The safety ruling for a given pad value between the two ANT ports.

    ``worst_rx_dbm`` is the level the receiving HackRF sees if the transmitter is at
    its worst-case maximum output — the number the whole guarantee turns on.
    ``arm_ok`` is the only field the interlock consults: True iff that worst case sits
    at or below the safe operating line.
    """

    pad_db: float
    worst_rx_dbm: float
    margin_to_safe_db: float     # how far below SAFE (positive = comfortable)
    margin_to_damage_db: float   # how far below the DAMAGE line (positive = safe)
    arm_ok: bool
    level: str                   # "SAFE" | "MARGINAL" | "UNSAFE"
    reason: str


def evaluate_pad(
    pad_db: float,
    *,
    tx_dbm_max: float = HACKRF_TX_DBM_MAX,
    safe_dbm: float = HACKRF_RX_SAFE_DBM,
    damage_dbm: float = HACKRF_RX_DAMAGE_DBM,
) -> PadVerdict:
    """Rule on a pad value: is the worst-case RX level safe enough to arm TX?

    Pure function — the single source of truth for the fry-proof guarantee, so it is
    unit-tested against the envelope corners rather than trusted by inspection. A
    negative ``pad_db`` (e.g. a typo) is treated as no attenuation and blocked.

    Three levels:
      - **SAFE**    worst-case RX ≤ safe line          → arm permitted
      - **MARGINAL** safe line < worst-case RX < damage → blocked (works but no margin)
      - **UNSAFE**  worst-case RX ≥ damage line         → blocked (would damage the RX)
    """
    pad_db = float(pad_db)
    worst_rx = tx_dbm_max - max(pad_db, 0.0)
    level, arm, margin_safe, margin_damage = _classify(worst_rx, safe_dbm, damage_dbm)
    if arm:
        reason = (f"worst-case RX {worst_rx:+.0f} dBm ≤ safe {safe_dbm:+.0f} dBm "
                  f"({margin_damage:.0f} dB below damage) — cleared to arm TX")
    elif level == "MARGINAL":
        reason = (f"worst-case RX {worst_rx:+.0f} dBm is above the safe line "
                  f"{safe_dbm:+.0f} dBm (only {margin_damage:.0f} dB below damage) — "
                  f"add pad to reach {MIN_PAD_DB_TO_ARM:.0f} dB before arming")
    else:
        reason = (f"worst-case RX {worst_rx:+.0f} dBm ≥ damage {damage_dbm:+.0f} dBm — "
                  f"THIS WOULD DESTROY THE RX; pad must be ≥ {MIN_PAD_DB_TO_ARM:.0f} dB")
    return PadVerdict(pad_db, worst_rx, margin_safe, margin_damage, arm, level, reason)


def _classify(worst_rx: float, safe_dbm: float, damage_dbm: float):
    """Map a worst-case RX level to (level, arm_ok, margin_to_safe, margin_to_damage).

    Shared by the conducted (pad) and radiated guarantees so both use one ruling: arm
    only when the worst case sits at or below the safe operating line.
    """
    margin_safe = safe_dbm - worst_rx
    margin_damage = damage_dbm - worst_rx
    if worst_rx <= safe_dbm:
        return "SAFE", True, margin_safe, margin_damage
    if worst_rx < damage_dbm:
        return "MARGINAL", False, margin_safe, margin_damage
    return "UNSAFE", False, margin_safe, margin_damage


# --------------------------------------------------------------------------- #
# Radiated guarantee — the air gap IS the attenuator (whip-to-whip, no cable).
# --------------------------------------------------------------------------- #
_SPEED_OF_LIGHT = 299_792_458.0
#: A conservative "coupling could be this much stronger than ideal free-space" fudge:
#: near-field enhancement at short range, room multipath, and whip gain uncertainty all
#: push the received level *above* the Friis prediction. We add it to the worst-case RX
#: so the guarantee is pessimistic — the real coupling is weaker than what we clear.
DEFAULT_COUPLING_MARGIN_DB = 6.0


def free_space_path_loss_db(freq_hz: float, distance_m: float) -> float:
    """Friis free-space path loss (dB) at ``freq_hz`` over ``distance_m``.

    ``FSPL = 20·log10(d) + 20·log10(f) + 20·log10(4π/c)``. This is the attenuation the
    air provides between two isotropic antennas — the radiated analogue of a fixed pad.
    Doubling the distance adds 6 dB; doubling the frequency adds 6 dB. Guarded to a
    minimum range/frequency so a zero argument can't return a nonsensically low loss
    (which would read as *less* safe, the fail-safe direction).
    """
    d = max(float(distance_m), 1e-3)
    f = max(float(freq_hz), 1.0)
    return (20.0 * math.log10(d) + 20.0 * math.log10(f)
            + 20.0 * math.log10(4.0 * math.pi / _SPEED_OF_LIGHT))


@dataclass(frozen=True)
class RadiatedVerdict:
    """The safety ruling for a whip-to-whip radiated link (no cable, no pad).

    The air gap replaces the pad: ``path_loss_db`` is what the free-space distance
    provides, and ``worst_rx_dbm`` is what the RX sees at worst-case TX *through* that
    loss, made pessimistic by ``coupling_margin_db``. ``arm_ok`` uses the identical
    safe/damage lines as the pad guarantee, so a radiated setup clears exactly when the
    worst-case RX sits at or below the safe operating line.
    """

    freq_hz: float
    distance_m: float
    path_loss_db: float
    coupling_margin_db: float
    worst_rx_dbm: float
    margin_to_safe_db: float
    margin_to_damage_db: float
    arm_ok: bool
    level: str
    reason: str


def evaluate_radiated(
    freq_hz: float,
    distance_m: float,
    *,
    tx_dbm_max: float = HACKRF_TX_DBM_MAX,
    safe_dbm: float = HACKRF_RX_SAFE_DBM,
    damage_dbm: float = HACKRF_RX_DAMAGE_DBM,
    coupling_margin_db: float = DEFAULT_COUPLING_MARGIN_DB,
    antenna_gain_db: float = 0.0,
) -> RadiatedVerdict:
    """Rule on a radiated whip-to-whip setup: is the worst-case RX level safe to TX?

    The radiated counterpart to :func:`evaluate_pad`. Unlike a cable, there is no
    galvanic path — the worst case is *coupled*, not injected, and bounded by the
    free-space loss. We still evaluate at worst-case max TX (the guarantee must hold if
    the gain is wrong), add ``coupling_margin_db`` so the ruling is pessimistic, and
    apply the same safe/damage lines. Higher frequency and greater distance both raise
    the loss — which is why 2.4 GHz at 2 m clears where 144 MHz at 1 m does not.
    """
    fspl = free_space_path_loss_db(freq_hz, distance_m)
    worst_rx = tx_dbm_max + antenna_gain_db + coupling_margin_db - fspl
    level, arm, margin_safe, margin_damage = _classify(worst_rx, safe_dbm, damage_dbm)
    where = f"{freq_hz / 1e6:.0f} MHz @ {distance_m:.1f} m (FSPL {fspl:.0f} dB"
    if coupling_margin_db:
        where += f", +{coupling_margin_db:.0f} dB margin"
    where += ")"
    if arm:
        reason = (f"{where}: worst-case RX {worst_rx:+.0f} dBm ≤ safe {safe_dbm:+.0f} "
                  f"dBm ({margin_damage:.0f} dB below damage) — cleared to transmit")
    elif level == "MARGINAL":
        reason = (f"{where}: worst-case RX {worst_rx:+.0f} dBm above the safe line "
                  f"{safe_dbm:+.0f} dBm — raise frequency or distance (2.4 GHz / more "
                  f"spacing), or keep TX gain well below max")
    else:
        reason = (f"{where}: worst-case RX {worst_rx:+.0f} dBm ≥ damage {damage_dbm:+.0f} "
                  f"dBm — too close / too low a band; increase both before transmitting")
    return RadiatedVerdict(freq_hz, distance_m, fspl, coupling_margin_db, worst_rx,
                           margin_safe, margin_damage, arm, level, reason)


# --------------------------------------------------------------------------- #
# hackrf_info parsing — enumerate the units and read their identity.
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class HackRFInfo:
    """Parsed identity of one HackRF, from ``hackrf_info``."""

    serial: str | None
    board_id: str | None
    firmware: str | None
    part_id: str | None


def parse_hackrf_info(text: str) -> list[HackRFInfo]:
    """Parse ``hackrf_info`` stdout into one :class:`HackRFInfo` per attached unit.

    ``hackrf_info`` prints a block per device (``Found HackRF`` … ``Serial number:`` …
    ``Board ID Number:`` … ``Firmware Version:`` …). This is deliberately lenient — it
    keys off the labels and tolerates version-to-version wording drift — so a parse is
    pure and unit-testable against a captured fixture without any hardware.
    """
    devices: list[HackRFInfo] = []
    serial = board = fw = part = None
    started = False

    def flush() -> None:
        nonlocal serial, board, fw, part, started
        # Only emit a device once it has real identity — a "Found HackRF" immediately
        # followed by "Index:" (both block delimiters) must not yield a phantom.
        if started and any(x is not None for x in (serial, board, fw, part)):
            devices.append(HackRFInfo(serial, board, fw, part))
        serial = board = fw = part = None
        started = False

    for raw in text.splitlines():
        line = raw.strip()
        low = line.lower()
        if low.startswith("found hackrf") or low.startswith("index:"):
            flush()
            started = True
        elif "serial number" in low:
            val = line.split(":", 1)[1].strip() if ":" in line else ""
            serial = val or None
            started = True
        elif "board id" in low:
            board = line.split(":", 1)[1].strip() if ":" in line else None
            started = True
        elif "firmware version" in low:
            fw = line.split(":", 1)[1].strip() if ":" in line else None
            started = True
        elif "part id" in low:
            part = line.split(":", 1)[1].strip() if ":" in line else None
            started = True
    flush()
    return devices


# --------------------------------------------------------------------------- #
# TX interlock — software defense-in-depth ON TOP of the physical pad.
# --------------------------------------------------------------------------- #
class TxArmError(RuntimeError):
    """Raised when transmit is attempted without a cleared pad, or over the gain cap."""


@dataclass
class TxInterlock:
    """A software gate that refuses to transmit until the physical pad is confirmed.

    The pad is the real guarantee; this is belt-and-suspenders that makes the guarantee
    *procedural* — TX is impossible until an operator has entered the pad value and it
    clears :func:`evaluate_pad`. It also caps the commandable TX gain so a stray high
    number can't be sent even after arming. Starts **disarmed**: the safe default is
    receive-only.

    ``max_tx_gain_db`` caps hackrf_transfer's TX VGA gain (0–47 dB); ``allow_amp``
    gates the +14 dB RF amp (``-a 1``), which we keep off by default — with a fixed pad
    there is no reason to add TX power. Neither of these is a substitute for the pad;
    they only stop a *software* mistake from using more of the (already pad-limited)
    envelope than intended.
    """

    max_tx_gain_db: float = 30.0
    allow_amp: bool = False
    armed: bool = False
    verdict: "PadVerdict | RadiatedVerdict | None" = None

    def arm(self, pad_db: float, **envelope: float) -> PadVerdict:
        """Confirm the installed pad and arm TX iff it clears the guarantee.

        Returns the :class:`PadVerdict`. Raises :class:`TxArmError` (and leaves the
        interlock disarmed) if the pad does not pull the worst-case RX to the safe line.
        """
        v = evaluate_pad(pad_db, **envelope)
        self.verdict = v
        if not v.arm_ok:
            self.armed = False
            raise TxArmError(f"cannot arm TX: {v.reason}")
        self.armed = True
        return v

    def arm_radiated(self, freq_hz: float, distance_m: float,
                     **envelope: float) -> RadiatedVerdict:
        """Confirm a whip-to-whip geometry and arm TX iff it clears the guarantee.

        The radiated counterpart to :meth:`arm`: the air gap replaces the pad. Raises
        :class:`TxArmError` (leaving the interlock disarmed) unless the free-space loss
        pulls the worst-case RX to the safe line — e.g. clears at 2.4 GHz / 2 m.
        """
        v = evaluate_radiated(freq_hz, distance_m, **envelope)
        self.verdict = v
        if not v.arm_ok:
            self.armed = False
            raise TxArmError(f"cannot arm TX: {v.reason}")
        self.armed = True
        return v

    def disarm(self) -> None:
        """Return to the safe receive-only default (e.g. a watchdog timeout)."""
        self.armed = False

    def check_tx(self, tx_gain_db: float, amp: bool = False) -> None:
        """Gate one transmit. Raises :class:`TxArmError` unless armed and within caps."""
        if not self.armed:
            raise TxArmError("TX not armed — confirm the pad with arm(pad_db) first "
                             "(the bench is receive-only until then)")
        if tx_gain_db > self.max_tx_gain_db + 1e-9:
            raise TxArmError(f"TX gain {tx_gain_db:.0f} dB exceeds the cap "
                             f"{self.max_tx_gain_db:.0f} dB")
        if amp and not self.allow_amp:
            raise TxArmError("TX RF amp (+14 dB) is disabled; no reason to add power "
                             "behind a fixed pad")


# --------------------------------------------------------------------------- #
# HackRFDevice — thin control wrapper (lazy subprocess; bench-only).
# --------------------------------------------------------------------------- #
@dataclass
class HackRFDevice:
    """Control one HackRF by shelling out to the ``hackrf_*`` CLI tools.

    Kept intentionally minimal and import-safe: constructing it does nothing, and the
    subprocess calls are only made on the operator's bench where the tools exist. The
    class is the seam the preflight and (future) TX/RX paths call through, so the tool
    invocation can be mocked in tests. A ``runner`` (defaulting to
    :func:`subprocess.run`) is injectable exactly for that.
    """

    hackrf_info_bin: str = "hackrf_info"
    runner: object = field(default=None)

    def _run(self, args: list[str]) -> str:
        run = self.runner or subprocess.run  # type: ignore[assignment]
        out = run(args, capture_output=True, text=True, timeout=10)
        if getattr(out, "returncode", 0) != 0:
            raise RuntimeError(f"{' '.join(args)} failed:\n{getattr(out, 'stderr', '')}")
        return out.stdout

    @staticmethod
    def tools_available(bin_name: str = "hackrf_info") -> bool:
        """True if the HackRF CLI tools are on PATH (so the preflight can say so)."""
        return shutil.which(bin_name) is not None

    def info(self) -> list[HackRFInfo]:
        """Enumerate attached HackRFs (parsed ``hackrf_info``)."""
        return parse_hackrf_info(self._run([self.hackrf_info_bin]))


# --------------------------------------------------------------------------- #
# HackRFRadio — the modem TX/RX backend (one unit; behaves like an AudioDevice).
# --------------------------------------------------------------------------- #
@dataclass
class HackRFRadio(AudioDevice):
    """Transmit/receive the modem's real passband audio over one HackRF.

    A drop-in :class:`~radio.hardware.AudioDevice`: ``play(audio, fs)`` transmits the
    modem's real audio burst, ``record(seconds, fs)`` receives one. So the existing
    over-the-air links (``SplitBaudLink``/``OTALink``) and the station code run unchanged
    over RF — the HackRF just replaces the sound card. Like a real sound card (and like
    the half-duplex HackRF hardware), one unit either transmits *or* receives at a time;
    a two-node link uses two of these, one per Pi.

    The audio↔RF bridge (:func:`~radio.hackrf_iq.audio_to_iq` /
    :func:`~radio.hackrf_iq.iq_to_audio`) resamples between the modem rate and the
    HackRF ``sample_rate`` and parks the waveform at ``if_offset_hz`` — off the HackRF's
    DC/LO-leakage spike at band center. TX writes an IQ file and calls
    ``hackrf_transfer -t``; RX captures with ``-r`` and reads it back.

    **Safety:** if an :class:`TxInterlock` is attached, every :meth:`play` is gated by it
    — receive-only until the pad/geometry is armed, TX gain capped, +14 dB amp off. The
    interlock is belt-and-suspenders over the physical guarantee (the pad or the air
    gap); it never substitutes for it.
    """

    center_freq_hz: float = 2.45e9
    sample_rate: float = 2_000_000.0
    if_offset_hz: float = 100_000.0
    tx_vga_db: int = 0          # start at MINIMUM gain
    lna_db: int = 8
    vga_db: int = 20
    amp: bool = False           # +14 dB RF amp — leave OFF on a short bench
    serial: str | None = None   # -d <serial> to pick a specific unit
    tx_amplitude: float = 0.5   # IQ fill fraction before the hardware TX gain
    interlock: TxInterlock | None = None
    hackrf_transfer_bin: str = "hackrf_transfer"
    workdir: str | None = None  # where the temp .iq files live (default: system temp)
    runner: Callable[..., object] | None = None  # injectable for tests

    def _run(self, args: list[str], timeout: float = 120.0) -> None:
        run = self.runner or subprocess.run
        out = run(args, capture_output=True, text=True, timeout=timeout)
        if getattr(out, "returncode", 0) != 0:
            raise RuntimeError(f"{' '.join(args)} failed:\n{getattr(out, 'stderr', '')}")

    def _dev_args(self) -> list[str]:
        return ["-d", self.serial] if self.serial else []

    def play(self, audio: np.ndarray, fs: float) -> None:
        """Transmit the modem audio burst as RF (``hackrf_transfer -t``)."""
        if self.interlock is not None:
            self.interlock.check_tx(self.tx_vga_db, self.amp)
        iq = audio_to_iq(audio, fs, self.sample_rate, self.if_offset_hz, self.tx_amplitude)
        fd, path = tempfile.mkstemp(suffix=".iq", dir=self.workdir)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(iq)
            self._run([self.hackrf_transfer_bin, "-t", path,
                       "-f", str(int(self.center_freq_hz)),
                       "-s", str(int(self.sample_rate)),
                       "-x", str(int(self.tx_vga_db)),
                       "-a", "1" if self.amp else "0", *self._dev_args()])
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    def record(self, seconds: float, fs: float) -> np.ndarray:
        """Receive ``seconds`` of RF and return it as modem audio (``hackrf_transfer -r``)."""
        n = int(round(seconds * self.sample_rate))
        fd, path = tempfile.mkstemp(suffix=".iq", dir=self.workdir)
        os.close(fd)
        try:
            self._run([self.hackrf_transfer_bin, "-r", path,
                       "-f", str(int(self.center_freq_hz)),
                       "-s", str(int(self.sample_rate)),
                       "-l", str(int(self.lna_db)),
                       "-g", str(int(self.vga_db)),
                       "-a", "0", "-n", str(n), *self._dev_args()])
            with open(path, "rb") as f:
                raw = f.read()
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
        return iq_to_audio(raw, self.sample_rate, fs, self.if_offset_hz)


class MockHackRFRunner:
    """An in-memory stand-in for ``hackrf_transfer`` — the RF loopback for tests / sims.

    Drop it in as a :class:`HackRFRadio`'s ``runner`` to exercise the full TX→RF→RX path
    with no hardware: a ``-t`` (transmit) call captures the IQ file that :meth:`play`
    wrote; a ``-r`` (receive) call writes it back to the capture file, optionally through
    a ``channel`` (a callable ``complex[]->complex[]`` modelling the air link — phase,
    fading, AWGN). One instance shared between a TX radio and an RX radio connects them,
    just as two units across the room would be; used alone (play then record on one
    radio) it is a self-loopback. The capture is truncated/zero-padded to exactly the
    requested sample count, matching how a real capture is bounded by ``-n``.
    """

    def __init__(self, channel: Callable[[np.ndarray], np.ndarray] | None = None):
        self.channel = channel
        self._buf = b""

    def __call__(self, args, **kwargs):
        result = type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
        if "-t" in args:
            with open(args[args.index("-t") + 1], "rb") as f:
                self._buf = f.read()
        elif "-r" in args:
            path = args[args.index("-r") + 1]
            n = int(args[args.index("-n") + 1]) if "-n" in args else len(self._buf) // 2
            raw = self._buf
            if self.channel is not None:
                from .hackrf_iq import complex_to_iq_bytes, iq_bytes_to_complex  # noqa: PLC0415
                raw = complex_to_iq_bytes(self.channel(iq_bytes_to_complex(raw)))
            raw = raw[: 2 * n] + b"\x00" * max(0, 2 * n - len(raw))
            with open(path, "wb") as f:
                f.write(raw)
        return result
