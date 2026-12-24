# The ladder on `ccir_poor`: the channel confound is gone, the receiver confound is not

**2026-09-23. Evidence class `sim`.** Instrument: `scripts/run_poor_channel_ladder.py`, scored
by `scripts/analyze_poor_channel_ladder.py`.

## Why

Every Fractor floor is declared on `ccir_moderate` (1 ms / 0.5 Hz). Every Mercury fading figure
is on codec2's MPP (2 ms / 1 Hz), which is Fractor's `ccir_poor` (`channel_sim/profiles.py`).
So the Eb/N0 and %-of-Shannon comparisons in `reference/protocol_comparison.md` and
`reference/prior_art_phy.md` §1.5–1.6 set Fractor on the easier channel.

**Falsifier, written before the sweep:** if rung 8 or rung 19 on `ccir_poor` lands at an Eb/N0
no better than Mercury's best MPP point (DATAC1, 8.86 dB at 92% delivery), the claim "better
than every Mercury fading point" is withdrawn.

## Method

Nothing new was written to measure. Two harnesses were reused, each unchanged, and
`ccir_moderate` was re-measured alongside `ccir_poor` as a paired control.

| family | harness | receiver | blocks |
|---|---|---|---|
| coherent rungs 0–8 | `run_goodput_selection_campaign._measure` | symbol-level, **frame timing given** (the shipped surface's own method) | 256 per point, 2 dB grid from −4 to +26 dB@4k |
| split-baud rungs 19/20/21 | `run_crawl_fer_surface.job` | shipped `RungLink`, **own acquisition**, 8 Hz dial offset, 1 s lead noise | 64–256 per point, 0.5 dB grid near the waterfall |
| crawl rungs 16/17/18 | read from `arq/fer_surface_crawl.py` | as above | the shipped surface already has a `poor` column |

Threshold = the FER 0.10 crossing, interpolated linearly between grid points. That is the
criterion nearest Mercury's ≥89–90% delivery. Eb/N0 = SNR@4k + 10·log10(4000/R), which is the
same arithmetic `prior_art_phy.md` §1.3 applies to Mercury. % of Shannon is taken over each
rung's own −26 dB bandwidth. Rungs 20 and 21 have no measured bandwidth, so they get no % of
Shannon.

**The harness was checked before its output was trusted.** Re-running two shipped `moderate`
points reproduces them to within one block in 256 (`safe-qpsk-r12` at +4 dB: 34/256 against
33; `wide-qpsk-r12` at +6 dB: 13/256 against 12). The receiver has moved slightly since the
surface was emitted, which is why `moderate` was re-measured here rather than read from the
file.

## Result

| rung | info bps | `moderate` thr | `poor` thr | Δ (dB) | `poor` Eb/N0 | `poor` % Shannon |
|---|---|---|---|---|---|---|
| 0 | 4628.6 | +17.31 | +17.04 | −0.26 | 16.41 | 27.9% |
| 1 | 3620.1 | +15.27 | +15.79 | +0.52 | 16.22 | 23.3% |
| 2 | 3085.7 | +12.18 | +11.32 | −0.86 | 12.45 | 26.3% |
| 3 | 2417.9 | +8.94 | +9.03 | +0.09 | 11.21 | 24.6% |
| 4 | 1653.1 | +4.60 | +4.46 | −0.14 | 8.30 | 26.2% |
| 5 | 2297.9 | +12.46 | +11.62 | −0.85 | 14.02 | 19.2% |
| 6 | 1820.2 | +7.93 | +8.95 | +1.02 | 12.36 | 18.7% |
| 7 | 1268.9 | +4.80 | +3.46 | −1.34 | 8.44 | 22.6% |
| 8 | 669.4 | +0.30 | −0.35 | −0.65 | **7.41** | 20.1% |
| 16 | 15.4 | −12.14 | −13.11 | −0.97 | 11.04 | 6.1% |
| 17 | 5.1 | −17.50 | −17.44 | +0.06 | 11.47 | 5.2% |
| 18 | 2.6 | −20.28 | −20.67 | −0.39 | 11.27 | 5.5% |
| 19 | 56.5 | −11.21 | −11.37 | −0.15 | **7.13** | 15.0% |
| 20 | 198.4 | −2.70 | −2.11 | +0.60 | 10.94 | — |
| 21 | 99.2 | −7.02 | −7.09 | −0.07 | 8.97 | — |

Thresholds are in dB@4k.

**The ladder's waveforms lose nothing going from `moderate` to `poor`.** Every rung moves by
−1.3 to +1.0 dB, in both directions, which is inside the resolution of a 2 dB grid with
256 blocks per point. Doubling the delay spread to 2 ms (4 symbols at 2000 Bd, still inside
the equalizer's 6 taps) costs nothing measurable. Doubling the Doppler adds time diversity
inside a frame that at least offsets it. The split-baud rungs' 17.5 ms symbols make 2 ms
invisible, as `protocol_comparison.md` §2 predicted.

**The falsifier did not fire.** Against Mercury's MPP figures on the same channel class
(`prior_art_phy.md` §1.3):

| operating region | Fractor on `ccir_poor` | Mercury on MPP |
|---|---|---|
| ~60 bps | rung 19: **7.13 dB**, 56.5 bps, FER ≤ 0.10 | DATAC15: 12.45 dB, 68 bps, 81% delivery |
| ~0.7–1 kbps | rung 8: **7.41 dB**, 669 bps | DATAC1: 8.86 dB, 980 bps, 92% |
| ~1.4–1.7 kbps | rung 4: **8.30 dB**, 1653 bps | DATAC17: 11.28 dB, 1410 bps, 89% |
| top | rung 0: 16.41 dB, 4629 bps, 27.9% of C | QAM16C2: 15.56 dB, 3100 bps, 25.6% of C |

## The confound that remains, and it is larger than the one removed

**The coherent rows above price the waveform, not the receiver Fractor flies.** The coherent
harness hands the receiver its frame timing. Mercury's numbers come from its whole modem,
acquisition included. When rung 8's own geometry goes through the shipped station chain on
`ccir_moderate` (`candidate_chain_2026-09-23.md`), it floors at **FER 0.219** and never reaches
0.10 at any SNR. That is the known two-symbol timing defect, which costs 2.2 dB on rung 8 and
24.9 dB on rung 0 (`shipped_rung_genie_ladder_2026-09-22.md`). So:

* **Rung 19 is the one like-for-like row.** It was measured with the shipped receiver and its
  own acquisition, and it leads Mercury's DATAC15 on MPP by **5.3 dB** in simulation, even
  though Mercury is scored at a looser 81% delivery. On air it has not held its floor: rung 16
  beat it 9:0 paired (`rung19_floor_2026-09-23.md`).
* **Rungs 0–8 lead as waveforms only.** Through the shipped receiver on a fading channel they
  do not meet FER ≤ 0.10 at all, until the tap-alignment gate
  (`reference/prd_tap_alignment_2026-09-22.md`) is decided.
* **Rungs 0–4 would not be selected on either channel anyway.** They are Doppler-gated at
  0.15 Hz, and both `moderate` (0.5 Hz) and `poor` (1 Hz) are above that gate.

## What this changes

* `protocol_comparison.md`: the Eb/N0 claims now carry both qualifiers, the channel one
  (settled: it does not matter) and the receiver one (open: it matters a great deal). "9.25 dB
  deeper" is withdrawn, because it compared a 2.56 bps rung with a 68 bps mode. §7's
  "~1% by payload" is replaced with airtime.
* **C4** gets its first coherent data above 0.5 Hz: at 1 Hz the waveforms hold their `moderate`
  thresholds. That is the waveform half of the 2757 bps ceiling question. The receiver half is
  the timing defect above.

## Reproduce

    python scripts/run_poor_channel_ladder.py coherent --out results/poor_ladder/coherent --jobs 2
    python scripts/run_poor_channel_ladder.py robust --out results/poor_ladder/robust --procs 2
    python scripts/analyze_poor_channel_ladder.py results/poor_ladder

About 30 min for the coherent sweep and about 90 min for the split-baud sweep, on 4 shared
vCPUs. The raw blocks sit under `results/` (gitignored) and are regenerated bit-identically from
the seeds.
