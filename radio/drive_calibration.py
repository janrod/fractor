"""Transmit-drive calibration at bring-up: the highest audio peak with the rig's ALC still at rest.

BACKLOG P-drive, owner gate 2026-10-18 (`docs/reference/prd_drive_calibration_2026-10-18.md`). With no
`--tx-peak` the station keyed the coherent rungs at the waveform's natural peak, and on the FTX-1F the ALC
compressed them to 2910-4780 Hz at -26 dB, over the US 2800 Hz (`p_emit_ftx1f_2026-10-18.md`, `RF-bench`).
Every incumbent's guidance is the same: set the audio so the ALC does not deflect. This does it from the
rig's own ALC meter over CAT (`docs/design.md` §5.1).

Step 0 (`drive_step0_2026-10-18.md`) found the FTX-1F's CAT ALC reading close to a switch: its floor while
the chain is linear, about 1.0 from the onset of limiting. The rule chosen by the owner, **R1**, is therefore
an onset rule, not a threshold: key a coherent test burst at each step of :data:`LADDER`, and keep the last
step whose ALC still reads its floor (the first step's reading, within :data:`FLOOR_MARGIN`). On the FTX-1F it
picked 0.045 at RFPOWER 0.6 and 0.066 at 1.0, every pick clean (2640 Hz) and 7-10 dB from the first wide step.
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field

#: Audio peaks tried, low to high (x~1.5 a step; the Step 0 ladder).
LADDER: tuple[float, ...] = (0.02, 0.03, 0.045, 0.066, 0.10, 0.15, 0.22, 0.32)
#: An ALC reading counts as "at rest" while within this of the first step's reading.
FLOOR_MARGIN = 0.2
#: When the meter is read, as a fraction of the step's burst duration after the transaction starts. It was a fixed
#: 0.5 s until 2026-10-22 (defect, `RF-bench` session 190): with PTT keying and the anchor burst's 0.3 s lead silence,
#: 0.5 s lands before the modulation on the FTX-1F, which then read its resting ALC (0.078) on every step at 10 W,
#: while the same burst read 1.0 mid-playback at its natural drive. Halfway through the 3.4 s anchor burst is well
#: inside the modulation on both bench rigs.
READ_AT_FRACTION = 0.5
#: The rig's output-power meter in watts (Hamlib's ``RFPOWER_METER_WATTS``). The per-rung drive's price ``d`` is a power
#: ratio, so it reads watts, never a meter scale (A13 Step 1, `prd_calibrated_default_2026-12-11.md` §3 item 2).
POWER_LEVEL = "RFPOWER_METER_WATTS"


NO_KNEE = "ALC never left its floor on the ladder; the knee was not found"


def no_safe_drive_advice(reason: str) -> str:
    """What the operator does when the ramp finds no safe drive, by why it found none.

    With the ALC still on its floor at the ladder's top the audio reaching the radio is too low, and the cure is the
    sound card's output level, not ``--tx-peak``: on linux-box (Ubuntu 24.04, 2026-12-16, ``RF-bench``) PipeWire's 40%
    default volume put the FTX-1F's codec mixer at -23 dB, the ramp reached 3.3 W at 0.320 with the ALC flat, and at
    0 dB the same rig calibrated at 0.045."""
    if reason == NO_KNEE:
        return ("the audio reaching the radio is too low: set the sound card's output volume to 100% (Linux: the "
                "codec in Sound settings, or `wpctl set-volume`; macOS: Audio MIDI Setup) and start again")
    return "set --tx-peak by the ALC meter"


@dataclass
class Calibration:
    """The outcome: ``peak`` is the drive to key the coherent rungs at, or ``None`` if none qualified."""
    peak: float | None
    readings: list[tuple[float, float | None]] = field(default_factory=list)
    reason: str = ""
    #: R3 only: the rig's ALC rises gradually, so the coherent rungs key UNCAPPED at the natural drive (``peak`` None).
    uncapped: bool = False
    #: With ``read_power``: the output power (W) read at each step of ``readings``, and at the natural drive keyed after
    #: the ladder on an uncapped rig. Empty / ``None`` without it.
    power: list[float | None] = field(default_factory=list)
    natural_power: float | None = None


def pick_r1(readings: list[tuple[float, float | None]], floor_margin: float = FLOOR_MARGIN) -> Calibration:
    """R1 on readings ``[(peak, alc), ...]`` in ascending peak order.

    The floor is the first reading. The pick is the last peak before the first reading that leaves
    the floor. If even the first step leaves it, nothing qualifies (the rig is limiting at the lowest
    drive tried). If none leaves it, the ladder never reached the onset and the top step is not
    known to be safe either, so it is refused: a calibration that never saw the knee proves nothing.
    A missing reading (the meter did not answer) refuses as well; it is not evidence of rest.
    """
    if not readings:
        return Calibration(None, [], "no readings")
    if any(a is None for _, a in readings):
        return Calibration(None, list(readings), "the ALC meter did not answer on every step")
    floor = float(readings[0][1])
    for i, (peak, alc) in enumerate(readings):
        if float(alc) > floor + floor_margin:
            if i == 0:
                return Calibration(None, list(readings), "ALC is off its floor at the lowest drive")
            return Calibration(float(readings[i - 1][0]), list(readings),
                               f"ALC left its floor ({floor:.3f}) at {peak:.3f}; keeping {readings[i - 1][0]:.3f}")
    return Calibration(None, list(readings), NO_KNEE)


#: R3's abrupt-compression threshold, a one-step ALC rise as a fraction of the meter's full scale
#: (`prd_drive_calibration_2026-10-18.md` §6 and its amendment: between the FTX-1F's smallest measured jump, 0.75,
#: and the IC-7300's largest gradual step, 0.16, with a 2x margin on both sides).
JUMP = 0.35


def pick_r3(readings: list[tuple[float, float | None]], floor_margin: float = FLOOR_MARGIN,
            jump: float = JUMP) -> Calibration:
    """R3 (option 2, owner 2026-10-18): cap only where the ALC compresses abruptly.

    An ALC that jumps by ``jump`` or more in one ladder step is a limiter switching in (the FTX-1F: 0.078 -> 0.75-0.92,
    the splatter one or two steps later), and is capped exactly as :func:`pick_r1` caps it. An ALC that leaves its floor
    but only rises gradually (the IC-7300: 0.19 -> 1.00 in steps of at most 0.16, clean at every drive) is not capped:
    the returned peak is ``None`` with ``uncapped=True`` and the coherent rungs key at the natural drive. An ALC that never
    leaves its floor refuses, as R1 does: the knee was not found. Evidence and limits: §6 of the PRD (two rigs only).
    """
    r1 = pick_r1(readings, floor_margin)
    if r1.peak is None:
        return r1                           # refusals (no readings, a missing reading, no knee, limiting at once)
    alc = [float(a) for _, a in readings]
    steps = [b - a for a, b in zip(alc, alc[1:])]
    if any(d >= jump for d in steps):
        return Calibration(r1.peak, list(readings), r1.reason + f" (R3: abrupt ALC step >= {jump:.2f})")
    return Calibration(None, list(readings),
                       f"R3: ALC rises gradually (largest step {max(steps):.2f} < {jump:.2f}); natural drive, uncapped",
                       uncapped=True)


def calibrate(rig, dev, burst_at, fs: float, *, transact, ladder: tuple[float, ...] = LADDER, rule=None,
              read_at_s: float | None = None, log=print, read_power: bool = False,
              natural_audio=None) -> Calibration:
    """Key one burst per ladder step, read ALC during each, and apply :func:`pick_r1`.

    ``burst_at(peak)`` returns the audio to key at that peak (the station prepends its CW ID to the first).
    ``transact(audio, fs, rig, dev)`` is the station's own keying path (`radio.hardware.run_transaction`):
    PTT on, play, a verified release that fails closed. The meter is read from a thread ``read_at_s`` after
    the transaction starts (default :data:`READ_AT_FRACTION` of the step's burst duration, so the read falls
    inside the modulation whatever the rig's keying latency); the main thread is inside the audio playback then, so the read cannot collide
    with a PTT command, and it is joined before the next step. The ladder stops at the first step off the
    floor: no drive above the onset is keyed again.

    ``read_power`` (A13 Step 1, the per-rung drive): the same thread also reads :data:`POWER_LEVEL` at each step, and
    where the rule leaves the family uncapped (R3 on a gradual ALC) one more burst is keyed, ``natural_audio`` (the
    natural drive the family keys in every session anyway), to read the power there; :func:`power_drop_db` is the
    ratio. An abrupt rig keys nothing above its onset, as before.
    """
    readings: list[tuple[float, float | None]] = []
    power: list[float | None] = []

    def _key_and_read(audio):
        got: list = []
        at_s = read_at_s if read_at_s is not None else READ_AT_FRACTION * len(audio) / float(fs)

        def _read():
            time.sleep(at_s)
            for name in ("ALC",) + ((POWER_LEVEL,) if read_power else ()):
                try:
                    got.append(rig.get_level(name))
                except Exception:                     # noqa: BLE001 -- a failed read is a missing reading
                    got.append(None)
        t = threading.Thread(target=_read, daemon=True)
        t.start()
        transact(audio, fs, rig, dev)
        t.join(timeout=10)
        return (got + [None, None])[:2]

    for peak in ladder:
        alc, watts = _key_and_read(burst_at(peak))
        readings.append((float(peak), alc))
        if read_power:
            power.append(watts)
        log(f"  drive calibration: peak {peak:.3f} -> ALC {alc}" + (f", {watts} W" if read_power else ""))
        if alc is None:
            break
        if len(readings) > 1 and float(alc) > float(readings[0][1]) + FLOOR_MARGIN:
            break
    cal = (rule or pick_r1)(readings)
    if read_power:
        cal.power = power
        if cal.uncapped and natural_audio is not None:
            _, cal.natural_power = _key_and_read(natural_audio)
            log(f"  drive calibration: natural drive -> {cal.natural_power} W")
    return cal


METER_SLACK_DB = 0.5
"""How far a reading at a higher drive may sit below a lower drive's before :func:`power_drop_db` calls the meter
unreadable: a rig flat in compression reads equal powers, give or take the meter's own scatter."""


def top_rung_peak(cal: Calibration) -> float | None:
    """Rung 15's own drive: R1's linear pick from the ramp's readings (64-QAM fails at a compressed drive,
    `lead_memory_2026-10-19.md`). On a capped rig it is the family's cap; ``None`` where R1 cannot pick."""
    return pick_r1(cal.readings).peak


def power_drop_db(cal: Calibration) -> float | None:
    """``d``: how much less power rung 15 radiates at :func:`top_rung_peak` than the family at R3's drive, in dB.

    0 where R3 capped the family at R1's pick (the same drive). On an uncapped rig, the natural drive's power over the
    power read at R1's step. ``None`` (unknown, so rung 15 stays off) where a reading is missing or not positive, or where
    the meter contradicts the drive: a reading at a higher drive (a later ramp step or the natural drive) more than
    :data:`METER_SLACK_DB` below R1's step's. Power does not fall as drive rises, so such a meter is not reading the
    burst (the IC-7300 at 4.7 W on 2026-12-11: 0.24, 0.0, 1.19, 0.48 W up the ramp, 0.95 W at the natural drive,
    `RF-bench`), and clamping its negative ratio to 0 would grant rung 15 on noise."""
    top = top_rung_peak(cal)
    if top is None or not cal.power:
        return None
    if not cal.uncapped:
        return 0.0 if cal.peak == top else None
    i = next((k for k, (p, _) in enumerate(cal.readings) if p == top), None)
    p1 = cal.power[i] if i is not None and i < len(cal.power) else None
    pn = cal.natural_power
    if p1 is None or pn is None or not (float(p1) > 0 and float(pn) > 0):
        return None
    floor = float(p1) * 10.0 ** (-METER_SLACK_DB / 10.0)
    if any(w is None or float(w) < floor for w in list(cal.power[i + 1:]) + [pn]):
        return None
    return max(0.0, 10.0 * math.log10(float(pn) / float(p1)))
