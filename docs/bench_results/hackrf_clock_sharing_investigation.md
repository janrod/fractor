# HackRF clock-sharing investigation — CLKIN/CLKOUT for coherent two-box links (2026-08-23)

Question that started it: could sharing a 10 MHz reference between our two HackRFs kill the
coherent-mode carrier phase-noise wander (the free-running-crystal skirt that limits the coherent
turbo link — see `ota_915_hackrf2hackrf_2026-08-22.md`)?

**Verdict: NO — clock-sharing is the wrong tool for a two-box TX↔RX link, and it made things
measurably worse. Stay on free-running crystals + per-frame software carrier/phase recovery (the
field-standard architecture, which our stack already implements and which decodes bit-exact).**

## What we tried and observed

Wired the Pro (master) → clone (slave), `hackrf_clock -o 1` on the Pro; clone `hackrf_clock -i`
reported `clock signal detected`. Result, reproducible over multiple captures:

| | Free-running (baseline) | Shared clock |
|---|---|---|
| Pilot skirt (E<50 Hz / E<2 kHz) | **0.52–0.57** (sharp line) | **0.024–0.025** (~1–2 kHz smear) |
| Carrier CFO | +75 Hz, stable | **wanders**: −940, +2556, +2561 Hz between captures |
| Coherent decode | bit-exact | **FAILED** every attempt |

After disabling CLKOUT, the clone stayed degraded (still smeared, ~2.5 kHz off) until a full
**power cycle** — it did not fall back to its crystal in software.

## Root causes (all primary-source confirmed)

1. **A shared clock gives frequency lock ONLY, never phase coherence — and can't, between two boxes.**
   GSG maintainer martinling: even two HackRFs on a shared 10 MHz, fed the *same* RF via a power
   divider (zero propagation phase) with hardware-triggered start, show inter-device phase **drifting
   across the full −π…+π range**. Each RF-LO PLL comes up at a *random phase every key-up/retune*.
   → [hackrf#1340](https://github.com/greatscottgadgets/hackrf/issues/1340),
   [hackrf#1322](https://github.com/greatscottgadgets/hackrf/issues/1322)

2. **External clocking is documented to RAISE HackRF close-in phase noise ~50 dB** (−100 → −50 dBc/Hz
   at 50–100 kHz offset) — it *widens* the carrier skirt. Directly matches our 0.52 → 0.025 smear.
   → [mossmann/hackrf#889](https://github.com/mossmann/hackrf/issues/889).
   Others saw shared-clock *degrade* RX (noisy Q): [hackrf#1532](https://github.com/greatscottgadgets/hackrf/issues/1532).

3. **CLKOUT itself is clean (my fractional-N hypothesis was WRONG).** 10 MHz, 3.3 V square,
   **integer-mode** Si5351C: 25 MHz XTAL → ×32 → 800 MHz VCO → ÷80 → 10 MHz, `MSx_INT` low-jitter bit
   set. Chaining CLKOUT→CLKIN is officially allowed. So the smear is NOT fractional-N jitter in CLKOUT.
   → firmware [`si5351c.c`](https://github.com/greatscottgadgets/hackrf/blob/master/firmware/common/si5351c.c),
   [Silicon Labs AN619](https://www.skyworksinc.com/-/media/Skyworks/SL/documents/public/application-notes/AN619.pdf),
   [external clock docs](https://hackrf.readthedocs.io/en/latest/external_clock_interface.html)

4. **The Pro is a "Praline": muxed P1/P2 ports, not fixed CLKIN/CLKOUT.** `hackrf_clock` has
   `--p1` (default clkin) / `--p2` (default **clkout**); `-o 1` drives CLKOUT on **P2**. Wrong-port
   wiring alone breaks it. P1/P2 support in `hackrf_clock` is incomplete; the CLKIN mux (U37) is only
   set via `hackrf_debug --clkin`. → [hackrf#1624](https://github.com/greatscottgadgets/hackrf/issues/1624)

5. **The r9 clone CLKIN is the weak link.** r9 detects CLKIN by *measuring frequency (9–11 MHz gate)
   on the shared crystal-osc node*, is intolerant of anything below a clean 3.3 V square, and its gate
   is **fooled by a marginal/decaying signal → won't fall back to XTAL until power-cycle** (our exact
   stuck symptom). Clones also shipped Si5351A-instead-of-C **without** the r9 external-clock circuitry,
   so `"clock signal detected"` can be true while the radio still runs on its internal crystal.
   → [hackrf#1301](https://github.com/greatscottgadgets/hackrf/issues/1301),
   [hackrf#1099](https://github.com/greatscottgadgets/hackrf/issues/1099),
   [hackrf#1013](https://github.com/greatscottgadgets/hackrf/issues/1013) (CLKOUT-disabled-on-switchover, fixed PR#1040)

6. **CLKIN electrical spec** (why the earlier OWON 2.5 V *sine* also failed): exactly 10 MHz,
   **0–3.3 V square, DC-coupled CMOS, high-Z**, wired straight to the Si5351 digital pin. Sine tolerated
   with a phase-noise penalty; <3 V is marginal/revision-dependent; never exceed 0–3.3 V.
   → [external clock docs](https://hackrf.readthedocs.io/en/latest/external_clock_interface.html),
   [sync checklist](https://hackrf.readthedocs.io/en/latest/synchronization_checklist.html)

7. **Switching is event-driven**: CLKIN is adopted/dropped only at RX/TX *start*, only if the decision
   changes; else power-cycle. No API interop — the clock is a physical signal, so mixing firmware
   versions (clone API 1.11 vs Pro API 1.13) is irrelevant to clock behavior.

## The corrected architecture

- **Two-box TX↔RX link → free-running crystals + per-frame software carrier/phase recovery.** This is
  the field standard (every GNU Radio Costas-loop RX; UHD/KrakenSDR still need per-run pilot/noise
  calibration because LO start-phase is random). Our stack already does it (Schmidl-Cox + the two-stage
  fine-CFO shipped 2026-08-23) and decodes **bit-exact at ~5 ppm dial offset**. All documented HackRF
  *coherent* work is co-located multi-RX arrays (DOA/passive radar), never two-box TX/RX — that absence
  is informative. → [UHD sync](https://uhd.readthedocs.io/en/uhd-4.5/page_sync.html),
  [KrakenSDR](https://www.krakenrf.com/about-krakensdr),
  [GNU Radio PSK](https://wiki.gnuradio.org/index.php/Guided_Tutorial_PSK_Demodulation)
- **To reduce the coherent mode's phase-noise wander:** a better LO **per unit, independently** — a
  0.5 ppm TCXO per box (e.g. [Nooelec Tiny TCXO](https://www.nooelec.com/store/tiny-tcxo.html) into the
  Pro's P22) — **not** a shared cable. Or use the non-coherent FSK floor mode at deep SNR (no phase
  reference needed — the project thesis).
- **If a shared reference is ever genuinely needed (co-located multi-RX only):** a
  [Leo Bodnar Mini GPSDO](https://v3.airspy.us/product/lb-gpsdo-mini/) at 10 MHz into *both* CLKINs —
  but its 0–4.4 V output **exceeds** CLKIN's 3.3 V max, so it needs a squarer/level converter
  ([avian2/hackrf-clock-conv](https://github.com/avian2/hackrf-clock-conv)) — plus P28 hardware
  triggering ([hardware triggering docs](https://hackrf.readthedocs.io/en/latest/hardware_triggering.html))
  and a noise-source phase calibration.

## Bench facts (this rig)

- clone = local Mac, **Board ID 4 HackRF One, hw r9**, fw v2.4.0/API 1.11, non-GSG (clone).
- Pro = `user@192.0.2.31`, **Board ID 5 HackRF Pro / Praline, r1.2, API 1.13** (Si5351C; TCXO unverified).
- Recovery from a deteriorated clock state no longer needs a physical power cycle. A PortaPack
  reboot (`hackrf_spiflash -R`, or the Mayhem console `reboot`) lands in the **Mayhem UI**, which
  exposes a **USB serial console** (prompt `ch> ` at `/dev/cu.usbmodem*`; commands include `reboot`,
  `dfu`, `hackrf`, `appstart`). Sending `hackrf` on that console re-enters HackRF mode. Full
  reset+recover is automated in **`hackrf_recover.py`** (~5 s, no screen tap). Refs:
  [Mayhem USB serial console](https://github.com/portapack-mayhem/mayhem-firmware/wiki/usb-serial-console),
  `hackrf_spiflash -R` = reset after ops (from `hackrf_spiflash -h`;
  [HackRF buttons/reset docs](https://hackrf.readthedocs.io/en/latest/hackrfs_buttons.html)).
  Note `hackrf_debug` has NO reset flag; and on a PortaPack a reset returns to the Mayhem UI, not
  HackRF mode — hence the two-step chain.
