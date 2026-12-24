# The pilot diet does not pay on rung 8 — the dense pilots are the regime, not waste

**Evidence class:** `passband-sim` · two-path 1 ms, 0.1 Hz, **384 paired seeds**
**Harness:** scratch sweep over `QAMTurboConfig.pilot_len` / `data_block`, everything else held

## The claim WS-P P2 has carried

*"Pilot diet — rungs 7/8 spend 28.9% on pilots against rung 0's 9.5%."* Read as an
opportunity: the safe family pays triple the good family's overhead.

Two things are wrong with the row before any measurement. It is **rungs 5–8, not 7/8** — the
whole safe family shares `pilot_len=20, data_block=48` = **29.4%**, against the good family's
`12/96` = **11.1%**. And the two families are not comparable: rungs 0–4 carry
`max_doppler_hz=0.15` and are locked to a good channel, while rungs 5–8 have **no Doppler
gate** and must hold a faster-fading path. The density difference is the regime.

Rung 8 is worth asking about anyway: it is the cold-start anchor *and* the shape table's
one-row rung at +2 dB, so its overhead sits on the critical path twice.

## Result: no, and the first two metrics both said yes

Only `pilot_len` and `data_block` move; constellation, code, preamble, equalizer and
`half_window` are rung 8's own.

**Paired, 384 seeds, 0.1 Hz** — the shipped `20/48` against the one candidate that survived
screening, `20/64` (same pilot length, wider data block, 5.3% more emitted rate):

| SNR@4k | 20/48 FER | 20/64 FER | 20/64 wins | 20/48 wins | McNemar p |
|---|---|---|---|---|---|
| +6 | **0.0677** ✓ | 0.0938 ✓ | 25 | 35 | 0.245 |
| +4 | **0.0781** ✓ | 0.1172 | 29 | 44 | 0.101 |
| +2 | **0.0990** ✓ | 0.1302 | 36 | 48 | 0.230 |
| +0 | **0.1328** | 0.1615 | 42 | 53 | 0.305 |
| **pooled** | | | **132** | **180** | **0.0077** |

✓ = clears the ladder's FER ≤ 0.10 gate.

No single SNR is significant. All four favour the shipped dense pilots, and pooled that is
**p = 0.0077**. `20/64` also **breaks the gate at +4 and +2 dB** where `20/48` holds it, so
its 5.3% extra rate does not buy its way out: the ladder selects on FER ≤ 0.10, and a rung
that cannot hold the gate at its own operating point is not a faster rung, it is a different
rung.

**The shipped 20/48 is right. P2 closes negative on rung 8.**

## Two metric traps, both of which said the opposite

**1. Dividing by `frame_airtime_s` held the rate constant.** The first sweep reported
**615 bps for every variant**. `CostModel.frame_airtime_s` is the ladder's *price* for a
rung; it does not move when `pilot_len`/`data_block` do, and it excludes the 0.41 s keying
bracket the radio actually keys. The emitted rates span **488.4 → 571.1 bps**. So the sweep
that was supposed to measure "does a lighter pilot buy rate" measured only FER, with the
entire benefit invisible. Fixed by dividing by the emitted `audio.size / fs`.

**2. `delivered = rate × (1 − FER)` flatters a diet that breaks the gate.** With the emitted
rate in, the shipped config looked like the **worst** variant at every Doppler and SNR, with
`12/96` up to **+27%** at 1 Hz. That metric charges errors but no retransmission airtime — at
the FER 0.39–0.44 those rows sit at, it is measuring goodput a real ARQ link never sees. Under
the ladder's own criterion the ordering inverts.

This is the same shape as the CLAUDE.md measurement-discipline entry: two codebases describing
one burst, and a number that *looks* like the emitter's and is not.

## What this does NOT establish

* **Only rung 8, only 0.1 Hz.** Rungs 5/6/7 share the geometry and were not measured, and
  the fast-fading case (0.5/1.0 Hz) is untestable against the gate because rung 8 holds
  FER ≤ 0.10 at neither.
* **Only pilot COUNT and spacing.** Pilot placement, sequence and the `half_window` the
  estimator uses with them are untouched; the good family pairs `12/96` with
  `half_window=20` against rung 8's 10, and that pairing was not tried.
* The screening pass was 128 unpaired seeds and its FER differences were noise that resolved
  *against* the diet at 384 paired. Do not quote the screen.
