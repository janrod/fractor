# Decision memo — the waveform is 282 Hz too wide for the USA

**Status: OWNER GATE OPEN.** Measured 2026-09-21. No code changed on the strength
of this; it is the paper the decision gets made on.

## The requirement, stated correctly

**47 CFR §97.3(a)(8)** defines bandwidth for the amateur service as *"the width of
a frequency band outside of which the mean power of the transmitted signal is
attenuated at least **26 dB** below the mean power of the transmitted signal
within the band"* — **not** occupied bandwidth. **§97.307** sets the limit at
**2.8 kHz** for data on 160 m–10 m (effective 2024-01-08, replacing the symbol-rate
rule).

Japan is different and looser for us: 狭帯域 is 占有周波数帯幅 ≤ 3 kHz, the **99%
power** width (電波法施行規則 / ITU RR 1.153).

**Two different measurements, and this project had been checking the wrong one
against the US rule.** Earlier the same day this was recorded as "fits the FCC by
2 Hz" — that compared our 99% figure to a −26 dB limit.

## What this waveform actually measures

2400 baud, RRC β = 0.35, span 8 — the shipped geometry, measured over 20 000
symbols of continuous modulation:

| measurement | value | rule it meets |
|---|---|---|
| 99% power (占有周波数帯幅) | **2796 Hz** | Japan 3000 Hz — **legal**, 204 Hz spare |
| **−26 dB (FCC §97.3(a)(8))** | **3082 Hz** | USA 2800 Hz — **ILLEGAL by 282 Hz** |
| IARU R1 guidance (voluntary) | 2700 Hz | exceeded on either measure |

For scale: PACTOR-4 is 2.4 kHz, VARA standard 2300 Hz, VARA wide 2750 Hz.

## The options, measured

Both levers were swept on the audio each configuration actually produces (an
earlier sweep was invalid: `spectral_report` re-renders with **default** modem
parameters by design, so every β passed to it measured as 0.35).

| option | baud | β | −26 dB | US legal | margin | PAPR | rate |
|---|---|---|---|---|---|---|---|
| shipped | 2400 | 0.35 | 3082 | **no** | −282 | 6.93 | — |
| roll-off | 2400 | 0.20 | 2836 | no | −36 | 8.55 | 0% |
| **roll-off** | 2400 | 0.15 | **2742** | yes | **58 Hz** | **9.29** | 0% |
| **symbol rate** | 2000 | 0.35 | **2648** | yes | **152 Hz** | **6.82** | **−16.7%** |
| both | 2000 | 0.25 | 2461 | yes | 339 Hz | 7.77 | −16.7% |

The symbol-rate lever is **coarse**: `audio_fs` must be an integer multiple of the
symbol rate, so at 48 kHz the options below 2400 are 2000, 1920, 1600, 1500.
There is no 2200.

## Recommendation: the symbol rate, not the roll-off

1. **PAPR is paid in link margin on every rung.** An SSB PA is peak-limited, so
   +2.4 dB PAPR is −2.4 dB of average power at the same PEP. The headline claim of
   this project is a **−20 dB floor**; spending 2.4 dB of it to keep 16.7% of
   throughput trades the product for a feature. The station measured −9…−22 dB on
   20 m — it is **SNR-limited, not rate-limited**.
2. **The roll-off route partially defeats itself.** Lower β raises PAPR, which
   raises PA intermodulation, which **widens the transmitted emission** — you
   narrow the ideal waveform and widen the real one. The symbol-rate route has no
   such feedback.
3. **58 Hz is not margin against a legal limit** once IMD is counted. 152 Hz is
   defensible.

## What must happen before this is gated

* **Measure the emission through the PA, not the generated audio.** The rule is
  about the transmitted signal. `out_of_band_excess` and the KiwiSDR fan-out
  already do this; run both candidate geometries and compare to the bench figure.
* **Price the re-measurement.** The real cost is not 16.7% throughput — it is that
  changing the symbol rate **invalidates every `sim` figure in `RESULTS.md`**: the
  FER surface, the goodput curves, frame airtimes, acquisition timing, the par
  scorecard. That is the expensive part and the reason this is an owner gate.
* **Decide whether the alpha ships jurisdiction-scoped in the meantime.** Japan is
  legal at shipped parameters today.

## What is unaffected

* **6 m.** The FCC limit applies to 160 m–10 m; 50 MHz is not in it. The
  IC-7300 ↔ FTX-1F field day proceeds at shipped parameters.
* **Japan.** Legal on every HF segment in `radio.band_plan` except 30 m, which
  caps occupied bandwidth at 2 kHz and refuses this waveform independently.

---

## The load-bearing claim, measured (2026-09-21)

The recommendation rested on arithmetic: SNR@4k is referenced to 4 kHz, so narrowing
the signal at constant power should raise Es/N0 by 10·log10(2400/2000) = **+0.79 dB**.
`modem/otalink.py` already encodes that convention ("`snr4k_db + 10log10(ref_bw/baud)`,
+2.22 dB at 2400 baud"). Arithmetic is a hypothesis, so it was measured.

Rung 8 (`turbo-bpsk-803bps`), AWGN, 32 frames per point, **same code, same seeds, only
the baud differs**:

| SNR@4k | 2400 baud | 2000 baud |
|---|---|---|
| −5.0 | 0.00 | 0.00 |
| −4.5 | 0.00 | **0.41** |
| −4.0 | 0.16 | **0.88** |
| −3.5 | 0.75 | **0.97** |

**50% threshold: 2400 baud −3.71 dB, 2000 baud −4.40 dB → measured gain +0.69 dB**
against +0.79 predicted.

**So the trade is −16.7% symbol rate for +0.69 dB of sensitivity**, not −16.7% for
nothing. On a rate-adaptive ladder that is close to a wash; on the deepest rungs — the
−20 dB floor this project leads with — it is a gain.

**What this is and is not.** One rung, one channel (AWGN), 32 frames per point: an
operating point, not a sweep, and it says nothing about fading or the coherent
high-rate rungs. It confirms the *mechanism*, which is what the decision rested on.
The full corpus regeneration is still owed either way.

**Two harness traps hit while measuring this, both already on record in this repo.**
A bare `except` counted an `AttributeError` (`QAMTurboResult.message_bits`, not
`.bits`) as a frame error and printed 0.00 at **every** SNR including the 2400-baud
baseline — the exact failure the roll-off sweep's devlog entry describes. And at −8 dB
a genuine acquisition miss raises `ValueError`, which must be counted as a frame error
while everything else raises. Catch the expected failure, never the category.

## Verdict

**Narrow to 2000 baud, keep β = 0.35.** Clears the USA's −26 dB 2800 Hz limit
(2648 Hz), IARU Region 1's voluntary 2700 Hz, and Japan's 3000 Hz — the only measured
geometry that clears all three — at *lower* PAPR than shipped and +0.69 dB measured
sensitivity. Remaining work is P0.2 (measure the emission through a PA) and P0.3 (the
corpus regeneration), per [`roadmap_worldwide_standard.md`](roadmap_worldwide_standard.md).
