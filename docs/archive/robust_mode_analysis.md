# Robust-mode / −20 dB reachability analysis

> **[SUPERSEDED — kept as history.]** This doc's central verdict that the
> fast-fading floor is a hard coherence-time limit — "~0 dB @ 4 kHz for any
> modem — physics" — was later **refuted**. With a different (non-coherent
> narrowband FSK) waveform, −20 dB @ 4 kHz on 10 Hz flutter over 8.8 ms delay
> was reached error-free (FER 0/40), and the ladder runs to −30 dB. See
> `docs/archive/fast_fading_analysis.md`, `docs/archive/floor_mode_rethink.md`, and `RESULTS.md` for the
> canonical numbers. The reasoning below is preserved for the record.

This closes the loop on the project's central question — *can this reach
PACTOR-4's −20 dB @ 4 kHz floor?* — with a validated mechanism and a
physically-grounded answer. It builds on the Phase 2 gate memo
(`docs/archive/phase2_gate_memo.md`), which established that the turbo equalizer core is
validated as a mid-rate mode.

## The three-step argument

### 1. The equalizer/FEC threshold is what it is (validated)

The fading turbo link closes on CCIR channels (good/moderate/poor/flutter) at
~4–6 dB Eb/N0 (info bit), with realistic channel estimation. That threshold is a
property of the code + equalizer, established in the breakpoint sweep.

### 2. Spreading conserves Eb/N0 → −20 dB @ 4 kHz is an *accounting* choice

Direct-sequence spreading with coherent combining does **not** change the
BER-vs-Eb/N0 curve — verified in `test_ebn0_conserved_under_spreading_awgn`
(BER at a fixed Eb/N0 is independent of the spreading factor R). Spreading trades
bandwidth/time for the *same* energy per bit, so it lowers the channel **SNR @
4 kHz** at which a given Eb/N0 is reached, by 10·log₁₀(R):

    SNR@4kHz = Eb/N0 + 10·log10(code_rate / R) + 10·log10(chip_rate / 4000)

At the validated ~6 dB Eb/N0 fading threshold, code rate 1/2, chip rate 2400:

| R | SNR@4kHz | info rate |
|---:|---:|---:|
| 1 | +0.8 dB | 1200 bps |
| 10 | −9.2 dB | 120 bps |
| 100 | −19.2 dB | 12 bps |
| **≈120** | **−20 dB** | **≈10 bps** |

So −20 dB @ 4 kHz is reachable at ~10 bps — squarely in PACTOR-4's floor-mode
regime (its −20 dB mode is likewise a handful of bps). The FEC and the equalizer
do **not** block the headline number. `modem/robust_mode.py` provides the
spreading mechanism and this accounting (`spread_factor_for_snr4khz`).

### 3. The real barrier: channel estimation at low *per-chip* SNR

At −20 dB @ 4 kHz the *per-chip* SNR is ≈ −17.8 dB (Es_chip/N0). Coherent
combining recovers the per-bit SNR, so detection is fine — **but the receiver
must first estimate the fading channel at that per-chip SNR**. Channel-estimate
error falls only as √(N_pilot · chip_SNR), and you cannot coherently integrate
pilots longer than the channel stays constant (the coherence time). Measured LS
channel-estimate relative error, pilot window sized to each profile's coherence
time:

| profile | Doppler | coherence | relerr @ −18 dB/chip | usable floor |
|---|---|---|---|---|
| good | 0.1 Hz | 9600 sym | **0.18** | ~−18 dB/chip → **−20 dB @ 4 kHz feasible** |
| moderate | 0.5 Hz | 1920 sym | 0.44 | ~−12 dB/chip |
| poor | 1 Hz | 960 sym | 0.68 | ~−6 dB/chip |
| flutter | 10 Hz | 96 sym | 2.12 (useless) | ~0 dB/chip |

(Reproduce: the estimation-barrier experiment; error scales with the integration
length the coherence time allows.)

## The answer

**On slow / stable paths (good, quiet ionosphere): plausibly yes.** The long
coherence time (thousands of symbols) permits enough coherent pilot integration
to estimate the channel at ≈ −18 dB per chip, and spreading (R ≈ 100) maps the
validated turbo threshold to ≈ −20 dB @ 4 kHz at ~10 bps. This is the regime in
which PACTOR-4's −20 dB figure is quoted.

**On fast-fading paths (flutter/disturbed): no — and neither does anyone.** The
coherence time (tens of symbols) fundamentally caps coherent integration, so the
low-SNR floor is ~0 dB @ 4 kHz for *any* modem. This is physics (integration
time ≤ coherence time), not a modem deficiency, and it is why deep-SNR HF modes
are used on stable paths, not through flutter.

So the project's core bet holds: the single-carrier turbo-equalized PHY is
validated, and the −20 dB floor is reachable in the conditions where that figure
is meaningful. What remains is engineering, not open research risk:

1. **Integrate spreading into the turbo link** end-to-end (the mechanism is
   validated in isolation here; the pilot design for low-SNR acquisition is the
   substance) and reproduce the −20 dB floor on a slow-fading channel.
2. **RRC / 4 kHz-referenced oversampled chain + timing/CFO** (Phase 1.3) so the
   floor is quoted directly in the "dB @ 4 kHz" convention with a real waveform.
3. **Low-SNR acquisition**: long coherent preamble integration for sync at
   ≈ −18 dB/chip (PACTOR-4 uses long chirp/known sequences for exactly this).
4. **Wiener/Kalman tracking** to push the fast-fading floor as low as the
   coherence time physically allows.

## What this analysis is and isn't

It is a *validated-mechanism + physics* argument, not an end-to-end −20 dB
demonstration on a real waveform. The spreading mechanism and the Eb/N0
conservation are unit-tested; the channel-estimation barrier is measured. The
end-to-end floor-mode run (step 1–3) is the remaining build. But the argument is
sharp enough to make the go/no-go call: **proceed — the core is sound and −20 dB
is reachable where it counts; the remaining work is bounded engineering.**
