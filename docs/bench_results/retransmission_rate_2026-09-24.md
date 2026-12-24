# Retransmission is common, not rare — and on a fade it is the whole session

**Evidence class:** `sim`. `python -m arq.protosim run --seeds 24` (T6, merged 2026-09-23),
which runs the **real** `TurnSession`/`AdaptiveLink` under a virtual clock with the PHY replaced
by a per-rung FER replay of the measured surfaces. 8 scenarios × 24 seeds.
Raw: `results/protosim_retx.json`.

## Why this was measured

The case for IR-HARQ (A7) rests on granularity: ARQ resends **100%** of a frame that fell 2%
short, and `shortfall_distribution_2026-09-23.md` measured the median shortfall at **2.5%
(AWGN) to 13% (block-Rayleigh)**. But the *value* of fixing that is the shortfall **times how
often retransmission happens**, and that second number had never been measured. It was asserted
here as "the overwhelming majority of frames never need retransmission at all" — an unmeasured
frequency used as a load-bearing argument, which is the failure mode this project keeps paying
for. The owner challenged it directly: *"are you sure? how much have our band conditions been
shifting and with which speed?"*

## The answer: 11–46% of keyed data frames are retransmissions

| scenario | data frames | retransmits | **retx share** | completed |
|---|---|---|---|---|
| `static+12` | 10.3 | 1.3 | **11%** | 24/24 |
| `drift +10 at −6 dB/h` | 10.6 | 1.6 | **13%** | 24/24 |
| `static−15` (robust control) | 47.6 | 7.6 | **14%** | 24/24 |
| `static+4` | 12.0 | 3.0 | **20%** | 24/24 |
| `static+12, p_loss 0.2` | 17.5 | 8.5 | **33%** | 24/24 |
| `fade +6→0 @8s` | 26.5 | 18.0 | **40%** | 17/24 |
| `fade +6→−6 @10s` | 56.0 | 48.0 | **46%** | **0/24** |

**Even on a clean static +12 dB channel, 11% of keyed data frames are retransmissions.** On the
−6 dB/hour drift — the rate CLAUDE.md C1 records for a real path — it is 13%. On a fade it is
40–46%, and on the deeper fade **delivery fails entirely: 0 of 24 sessions complete** while the
link burns 48 retransmissions.

So "the overwhelming majority never need retransmission" is **withdrawn**. The correct statement
is that retransmission is a first-order cost in every scenario and the dominant one under a
fade.

## What that prices

IR-HARQ sends the shortfall instead of the whole frame. Charging the **pessimistic** fading
shortfall (13%, not the 2.5% AWGN figure), the recoverable share of all keyed frame-airtime is:

| scenario | airtime returned |
|---|---|
| `static+12` | 10% |
| `drift +10 at −6 dB/h` | 12% |
| `static+4` | 17% |
| `static+12, p_loss 0.2` | 28% |
| `fade +6→0 @8s` | 35% |
| `fade +6→−6 @10s` | 40% |

**And the fade row is not a speedup claim — it is a completion claim.** That scenario delivers
**nothing** in 24 of 24 seeds today. A mechanism that returns 40% of its airtime is not making a
working link faster; it is a candidate for making a failing link work at all. That is a
different and much stronger argument than the "~7× less retransmission airtime" the A7 row
currently carries, and it is the one worth putting to the gate.

## What this does NOT establish

* **That IR-HARQ would rescue the fade scenario.** The 40% is airtime returned, not a
  prediction of completion. Whether a session that fails with 48 retransmissions completes with
  cheaper ones needs IR actually simulated in the loop — which needs the pre-decode increment
  index, i.e. the gate this is pricing. A **genie** increment index would bound it without the
  wire change and is the obvious next measurement.
* **The absolute retx counts.** The PHY here is an FER replay of the measured surfaces, so these
  inherit whatever those surfaces are wrong about — including the slow-fading optimism measured
  the same day (`floors_are_declared_on_the_wrong_channel_2026-09-24.md`), which if anything
  makes these figures **optimistic**.

## Two things the same run surfaced

**H6 reproduces.** `h6-static0` raises in 22 of 24 seeds (`no_exception` violations), with 4
more on `fade+6-to-0@8s` — the burst-built-before-a-rung-drop defect, still an open gate.

**The deep fade scenario delivers nothing at all.** 0/24 with a clean `integrity` and
`liveness` record, so this is not a crash: the link stays correct and simply never gets the
payload through. That is C1's fade cliff, and it is now reproducible on demand.
