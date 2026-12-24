# Fractionally-spaced (T/2) receiver on real sound cards — bench results (2026-08-27)

First hardware test of the fractionally-spaced turbo equalizer (`modem/turbo_eq_fs.py`,
`modem/turbo_qam_fs.py`, `OTALink.receive_fs`). Evidence class: **`sound-card`** (real
DAC→cable→ADC) plus **software-injected multipath** for the stress sweep.

## Setup

- **One Raspberry Pi (`bench2`), two independently-clocked USB sound cards** (ALSA cards 3 and
  4), line-out of one cross-wired by audio cable to mic-in of the other. Two USB cards means two
  crystals → a genuine sample-rate offset between play and record, which is exactly the
  timing-phase stress a T/2 receiver is built to shrug off (Gitlin–Weinstein; docs/reference/comparison.md).
- **Modem runs on the controlling Mac**; the Pi only plays card 3 / records card 4 via ALSA
  `aplay`/`arecord` (robust for concurrent USB, where PortAudio glitched). Harness:
  `scripts/run_soundcard_fs.py`.
- Line-out into a mic-level input overloads easily; operating point found by sweep:
  Speaker 80%, Mic capture ~20/28, TX drive 0.15 → RX peak ≈ 0.4, no clipping, ~+60 dB SNR@4k.

## Result 1 — the whole ladder is bit-exact over real hardware, both receivers

At the clean operating point (~+60 dB), every rung decodes **bit-exact** through both the
symbol-spaced receiver (`OTALink.receive`) and the T/2 receiver (`OTALink.receive_fs`):

| rung | symbol-spaced | T/2 |
|---|---|---|
| QPSK r1/2 | bit-exact | bit-exact |
| 16-QAM r1/2 | bit-exact | bit-exact |
| 16-QAM r3/4 | bit-exact | bit-exact |
| 16-QAM r7/8 | bit-exact | bit-exact |
| 64-QAM r2/3 | bit-exact | bit-exact |

So the T/2 receive path works end-to-end through the real acquisition / CFO / matched-filter
chain — parity established, T/2 costs nothing here.

## Result 2 — a small real edge from timing, on the marginal rung

16-QAM r7/8 is right at the edge on this bench. Over live recordings the T/2 receiver recovers
the occasional frame the symbol-spaced one drops to an unfavourable clock phase:

- 16 recordings: symbol-spaced **14/16**, T/2 **16/16**.
- 48 recordings: symbol-spaced **43/48**, T/2 **45/48**.

Small, because at +60 dB with good timing tracking the symbol-spaced receiver is already very
good; the edge is the residual sampling-phase error T/2 is immune to.

## Result 3 — T/2 dominates under injected multipath (the headline)

Recording the real path once and injecting a **fractional-delay multipath echo** offline (the
regime T/2 exists for) is where the difference is decisive. 24 real 16-QAM r7/8 recordings, a
second path added at a **half-symbol (1.5-symbol) delay**, delivery bit-exact out of 24:

| echo amplitude | symbol-spaced | **T/2** |
|---|---|---|
| 0.30 | 24 | 24 |
| 0.50 | 22 | 22 |
| 0.60 | 22 | 22 |
| **0.65** | **15** | **22** |
| **0.70** | **0** | **22** |
| 0.80 | 0 | 0 |

**At a strong half-symbol echo the symbol-spaced receiver collapses to 0/24 while T/2 holds
22/24** — the fractional-delay resonance killing the symbol-spaced equalizer, T/2 immune, on
real hardware recordings. T/2 buys ~0.1 more echo amplitude of multipath tolerance on the
aggressive rung. (By contrast, a pure-AWGN sweep moves both receivers together — noise stresses
the SNR floor, where they are equal; the T/2 gain is a timing/multipath gain, not a coding gain.)

## Reproduce

```
# on bench2: install duplex helper (see run_soundcard_fs.py header); cross-wire card3->card4
python scripts/run_soundcard_fs.py live   16qam 7/8 48      # live A/B
python scripts/run_soundcard_fs.py record 16qam 7/8 24      # save a real corpus
python scripts/run_soundcard_fs.py inject 16qam 7/8         # offline noise + echo sweep
```

## Reading it

This is the robustness frontier the 2026-08-27 retarget named (docs/reference/comparison.md): not peak
rate, but surviving dispersive channels. On a real two-clock path the T/2 receiver is at worst
free (bit-exact parity) and at best link-saving (0→22 of 24 under half-symbol multipath). The
next step is a real fading channel — injected Watterson playback through the cards, then a real
HF path — where the effect should be larger still and continuously present rather than injected.
