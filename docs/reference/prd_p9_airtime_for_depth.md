# P9 — buying depth with airtime: the mechanism works, the block size is what stops it

**Status: SOLUTION ON PAPER, GATE OPEN, and one measurement inside it is explicitly NOT VALID
and marked as such.** 2026-09-26. Evidence class `sim`, `ccir_moderate`.

## Research

**The construction being copied, stated exactly** (`prior_art_phy.md` §3, which covers depth and
coding — the pointer resolves *and* covers). FST4 spans **23 dB of threshold at a flat
4.16–4.45 dB Eb/N0 and 24.9–26.6% of Shannon** across seven sequence lengths from 9.6 s to
1792 s, and the survey states the construction in one line: *"one waveform, one code, one sync
fraction; **only the keying rate changes.**"*

**The detail that turns out to govern everything, and it is in the survey's own table:
every one of those seven rows carries 77 bits.** FST4-15 through FST4-1800 — 9.6 s to 1792 s,
−22.74 to −45.24 dB@4k — is one 77-bit payload at seven keying rates. Fractor's rung 19 carries
**972**, 12.6× more. Rung 18 carries 96, which is the one that is nearly like-for-like, and it is
rung 18 that §3's "~6 dB inside the same key-down budget" is measured against.

**The contrary evidence, which is ours.** P10 measured that trading rate for depth does **not**
hold Eb/N0 constant on fading — 7.57 dB at 14 bps, 9.71 at 6.8, 10.86 at 4.1. So P9's ~6 dB has
been priced against an efficiency the ladder was not known to keep. But P10's slow arms buy depth
with **repetition** (rungs 17/18 are short binary symbols repeated), which is a different
purchase from FST4's: repetition adds redundancy, slowing the symbol clock adds energy per symbol
at constant redundancy and should cost no coding gain.

**The "missing short low-rate LDPC" blocker is false** and CLAUDE.md already records it:
`make_qc_ldpc(rate="5/12", z=10, n_blocks=24)` gives (240,100) — FST4's block and rate — at FER
0.053 for 3 dB Eb/N0 on AWGN BPSK.

## Solution

**Buy depth by lowering the keying rate at fixed code, block and order — with the tone spacing
tracking it.** The shipped rung sets `payload_tone_spacing == payload_baud` exactly, spacing at
1/T, the orthogonality minimum (§7.3). Halving the baud while leaving the spacing fixed is not a
slower version of the same waveform; it is a different waveform at a different occupied
bandwidth, and it is the first thing this investigation got wrong.

## Review

**Falsifier, written before the sweep.** *If Eb/N0 at the FER ≤ 0.10 threshold degrades with
falling keying rate at the slope P10 measured for the repetition ladder (~1.6 dB per halving),
the mechanism is not repetition, the FST4 comparison does not transfer, and P9's ~6 dB is not
available by this route. Stop and say so.*

**Harness gate first, because the harness failed it once.** `rung_config(19)` returns
`message_len = 96` while the shipped rung flies `k = 972`, so the first run swept a geometry the
ladder does not use and its baseline could not reach FER ≤ 0.10 anywhere. The harness now aborts
unless the baseline reproduces rung 19's published −11.0 dB crossing. It does: **FER 0.062 at
−11.0, 0.125 at −12.0**, against the published 0.080 at −11.0 over 512 seeds.

**The falsifier did not fire.** Shipped block, only the keying rate and its tone spacing moving:

| `payload_baud` | info bps | airtime | FER ≤ 0.10 at | Eb/N0 |
|---|---|---|---|---|
| 34.19 (shipped) | 38.02 | 25.6 s | −11.0 dB | **9.22 dB** |
| 17.09 | 22.73 | 42.8 s | **−13.0 dB** | **9.45 dB** |
| 8.55 | — | 77.2 s | *exceeds the 64 s cap* | — |

**2 dB of depth for +0.23 dB of Eb/N0** — flat within the grid's resolution, and nothing like
P10's 1.6 dB per halving. The mechanism transfers: slowing the clock is a different purchase from
repetition, and this waveform keeps its efficiency doing it.

**And the cap binds immediately, which contradicts the survey.** §3 concludes *"the 64 s cap is
not what limits Fractor's depth."* At rung 19's block size it is exactly what limits it: one
halving costs 25.6 → 42.8 s and the second lands at 77.2 s, outside the cap. **What buys halvings
is a smaller block, which is why FST4 can span 23 dB — 77 bits, not 972.** That makes P9 and the
short-payload frame (`prd_short_payload_frame.md`) **the same lever**, not two items: the short
block is what makes depth affordable inside the cap, and the short block is already measured to
work.

### The measurement inside this that is NOT valid, stated rather than quietly dropped

A sweep of 61-bit and 135-bit blocks across six keying rates returned thresholds that moved
**−12 → −8 → −11 → −14 → −13 dB as the rate fell.** That is not physics and it is not reported as
a result. Two causes, and the second is the more interesting:

1. **The threshold search is too brittle.** It walks down in 1 dB steps and stops at the first
   point where FER > 0.10, which at 16 seeds means 2 failures. The short frames were separately
   measured to degrade *gracefully*, so their FER curve is shallow and one unlucky seed ends the
   walk and is reported as a threshold. The 972-bit arm looked clean partly by luck.
2. **The order was held at m=32 down to 1.47 bps, and P10 says that is wrong there.** P10
   measured an **order × rate interaction**: optimum order falls with rate — m≥16 best at 14 bps,
   m8–16 at 6.8, and at 4.13 bps *binary is the best arm and m≥8 fails outright*.

**Point 2 is the real finding hiding in the failure, and it is the question this row now turns
on.** FST4 can hold one waveform across 23 dB because 4-GFSK stays optimal at every one of its
seven rates. Our optimum order **moves with rate**, so *"only the keying rate changes"* may simply
not be available to this family — and if the order has to move too, it is no longer one waveform,
and the constant-Eb/N0 argument has to be re-derived rather than inherited.

## The gate

**Not ready to take, and the missing measurement is specific.** What is established: the
mechanism transfers at the shipped block over the one halving the cap allows (+0.23 dB Eb/N0 for
2 dB), and block size — not the cap, and not the code — governs how far it reaches.

**And one attempt at the order question that is ALSO confounded, reported because it reproduced
a documented error of this project's own.** Holding the block (61 bits) and the keying rate
(1.07 baud) and varying only `payload_m`:

| `payload_m` | airtime | −14 | −17 | −20 | −23 |
|---|---|---|---|---|---|
| 32 | **41.6 s** | 24/24 | 17/24 | 6/24 | 3/24 |
| 8 | 66.9 s *(over cap)* | 23/24 | 21/24 | 12/24 | 3/24 |
| 2 | 196.1 s *(3× over cap)* | 23/24 | 16/24 | 11/24 | 5/24 |

At a fixed baud, fewer bits per symbol means more symbols, so the three arms run for 41.6, 66.9
and 196.1 s. **That is an airtime comparison, not an order comparison** — and P10's own doc
records having made exactly this mistake once already (*"one row of the original falsifier table
compared arms at different rates at fixed SNR and was not an order comparison at all"*). A fair
test holds airtime constant and moves the baud with the order.

**What it does establish, and it tempers this row.** **None of the three reaches rung 18's −20 dB
at FER ≤ 0.10** — that needs ≥22/24 and the best is 12/24, i.e. FER 0.50 — and two of the three
are already outside the 64 s cap while getting there. So a 61-bit block at the deepest keying
rate the cap allows **does not beat rung 18** in any order tried, including arms spending 1.5×
and 4× its airtime. That agrees with P10's independent conclusion that *rung 18 is not beaten*,
and it says the depth prize is smaller than §3's "~6 dB inside the cap" implies.

**What must be measured before this becomes a rung**, and none of it needs a radio:

1. **Order against rate at the slow end, at CONSTANT AIRTIME** — moving the baud with the order
   so the arms are comparable. The confounded run above is not that test. If binary wins as P10
   predicts, P9's rung is not a slowed rung 19; it is closer to a longer rung 18.
2. **A sound threshold method.** ≥64 seeds and bisection or a fitted curve, not a
   first-failure walk. The brittleness above would have been invisible on a single arm.
3. **Only then, the comparison that matters:** does a short block at the right order and a slowed
   clock beat **rung 18's 96 bits, 45.8 s, −20.0 dB@4k** inside the same 64 s? That is the
   like-for-like question §3 actually poses, and nothing here has answered it.

**Cost, unchanged from the survey and worth keeping in view:** airtime is charged twice — as
occupancy, and as exposure to a channel that moves 5–7 dB/hour under a frame that now lasts
40+ seconds.

## Reproduce

```
python scripts/run_p9_keying_rate.py              # the validated 972-bit arm
```

The short-block arms are deliberately not shipped as a harness: the method that produced them is
the thing this document rejects.
