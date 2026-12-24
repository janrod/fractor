# C1 S2 implemented: the ladder descends, and it took two deviations from the PRD to deliver

**2026-09-25** · `sim` (`arq/protosim.py`, model-free arm: `fade+6-to--6@10s` at `p_loss = 0`) ·
C1 S2, owner gate taken 2026-09-25 with H6 as its prerequisite

> **Read `c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md` after this one.** Everything below
> holds, and the next day's measurement found the limit it does not reach: the descent walks to
> rungs 16/17/18 in `tx_rung` and never keys them, because an all-control burst is pinned to the
> anchor — at −13 dB the anchor's FER is 1.000 against rung 18's 0.000, so the peer's ACKs die
> and the sender learns nothing. That also silently defeats the peer-mirror deviation described
> below, since ACK is in `_ANCHOR_TYPES` and is pinned before the mirror is consulted. Two fade
> arms below rung 19's floor go 0/16 → 13/16 and 14/16 once the pin is lifted. Separate owner
> gate, not merged.

## The result

The model-free C1 arm, before and after. No modelled loss of any kind; the ladder holds all
fifteen rungs; the surfaces price rungs 16/17/18 at FER 0.000 at −6 dB.

| | complete | ever reached a robust rung |
|---|---|---|
| before | **0/16** | **0/16** |
| S2 disabled (the shipped default) | 0/16 | 0/16 |
| S2 at N=3, `extra = 4` | **11/16** | 16/16 |
| S2 at N=2, `extra = 4` | **15/16** | 16/16 |

**A correction to an earlier version of this file**, which reported 16/16 at N=3. That was
measured before the downgrade-only fix and is withdrawn: the corrected walk starts below whatever
the controller would otherwise fly rather than at the shallowest robust rung, which changes the
trajectory and costs some of the rescue. The number was carried into a commit without being
re-measured after the walk changed.

N=2 rescues more and costs more: the F1 baseline has it firing on 2 of 96 clean receiver-side
sessions, where N=3 fires on none. That is the trade, and it is the owner's.

**F1 passes at 1.000 on the clean trio — and the clean trio turned out not to be enough.** On
`static+12`, `static+4` and `drift+10-at−6dB/h` with `p_loss = 0`, goodput is byte-identical to an
S2-disabled control and the fallback fires in 0 of 16 seeds. That is what the falsifier asked for,
and it is not sufficient: see **"Why this ships disabled"** below. **S2 is therefore OFF by
default** (`fade_fallback_after_silent_windows = 0`) and everything above is what it does when
enabled.

## Why this ships disabled, and why no value of N fixes it

The full suite caught what F1's three scenarios could not. A **robust-only** session at −17 dB,
rungs [16, 17, 18], delivering perfectly well, went from **34 key-downs to 44** — a 29% regression
on a working link — because S2 fired and dropped it from rung 17 to the slower rung 18.

It was not a false trigger in the sense of a bug. A slow lossy rung is silent sometimes *by
construction*, and the evidence was already in the F1 baseline in a row I did not carry forward:
`static−15-robust` produces runs of consecutive silent windows of **3 (×6), 4 (×2), 5 (×2) and
7 (×1)** while delivering. N = 3 was measured safe on the clean trio, where the longest run is 1;
the deep scenarios were excluded from that measurement as "FER-limited by construction", which is
exactly the population S2 would fire on.

**And no N repairs it.** The give-up budget is 7 windows, and deep sessions reach runs of 7. Any
N large enough not to false-fire there is also large enough never to fire at all. So N, the step
and `max_burst_retries` are not three knobs to tune but **one coupled decision**, which is the
owner gate — and until it is taken, shipping the trigger on would trade a measured 29% regression
on working deep links for a rescue of fades that are currently rare in the corpus.

A separate defect the same run caught: the walk was ordered shallowest-first, so a station already
on a deep robust rung fell back *upward* — rung 17 → rung 16, whose floor is −11.0, on a −17 dB
path. The PRD says **downgrade-only** and the first implementation was not; it now starts below
whatever the controller would otherwise fly.

## Adversarial sweep: does it hurt anywhere?

F1 covers the three clean scenarios the PRD named. The sharper question is whether a fallback
that rescues a fade costs anything on a channel that is merely difficult. Every default scenario,
8 seeds, three arms — S2 disabled, the shipped default, and `extra = 4`:

| scenario | S2 off | default | extra = 4 |
|---|---|---|---|
| `static+12` | 8/8 · 1502.0 | 8/8 · 1502.0 | 8/8 · 1502.0 |
| `static+4` | 8/8 · 1103.1 | 8/8 · 1103.1 | 8/8 · 1103.1 |
| `static+12-loss0.2` | 8/8 · 987.5 | 8/8 · 987.5 | 8/8 · 987.5 |
| `drift+10-at−6dB/h` | 8/8 · 1456.2 | 8/8 · 1456.2 | 8/8 · 1456.2 |
| `static−15-robust` | 8/8 · 0.2 | 8/8 · 0.2 | 8/8 · 0.2 |
| `fade+6→−6@10s` | 0/8 · 0.0 | 0/8 · 0.0 | **8/8 · 92.5** |
| `fade+6→0@8s` | 7/8 · 421.4 | 7/8 · 426.4 | **8/8 · 473.8** |
| `h6-static0` | 7/8 · 104.3 | **8/8 · 108.4** | 8/8 · 108.4 |

**Nothing is worse anywhere.** The five clean and static arms are byte-identical across all three
— S2 is genuinely inert where there is no run of silence to trigger it. Two arms improve beyond
the one it was designed for: `fade+6→0@8s`, a shallower fade that S2-off leaves incomplete, goes
7/8 → 8/8 with **+12% goodput**, and `h6-static0` gains a completion at the shipped default.

That widens the case for the budget gate. `extra = 4` is not a single-scenario rescue; it is the
setting at which both fade arms complete.

## Three things the implementation had to be that the PRD did not say

Each was forced by a measurement, and each is a deviation worth an owner's eye.

**1. The jump deepens instead of landing once.** S2 as written keys "the shallowest robust rung".
That reaches rung 20 in 16/16 seeds — the descent works — and delivers nothing, because the arm
settles at **−6 dB** while rung 20's floor is **−2.0**. The shallowest robust rung is no refuge
from a fade deeper than its own floor, and silence carries no depth information, so one jump
cannot know whether it landed far enough. Each further run of `M` silent windows now steps one
deeper (20 → 21 → 19 → 16 → 17 → 18), terminating at the deepest rather than cycling.

**2. The receiver listens for the whole robust family, not for a chosen rung.** Two narrower
versions failed. Arming only the *next* rung missed the burst one window in three. Arming the
current-and-next pair still failed end to end, because **the two ends' silence counters
diverge**: measured, the sender counted a run of 25 consecutive silent windows while the
receiver's longest was 5, so the sender had walked to rung 19 while the receiver was armed for
20/21. Any rule deriving the rung from each end's own count inherits that divergence, and the
counts cannot agree — a sender hearing no acks and a receiver hearing no data are counting
different events. So the receiver arms all six. The passes are appended last and a plan stops at
the first rung that hears, so this costs nothing on a window that decodes normally.

**3. A station that is still HEARING must mirror its peer's rung.** This is the one without which
none of it delivers, and it is not in the PRD at all. Once the sender falls back to rung 19 its
DATA arrives at FER 0.000 — and the session still completes nothing, because the receiver goes on
answering on rung 8, where FER is **1.000** at −6 dB. Its acknowledgements die and the sender
learns nothing. The receiver never triggers its own fallback for exactly the reason it is the
receiver: it is hearing fine, so every decode resets its silence run. Its transmit rung meanwhile
is pinned by a peer report that cannot be refreshed, because the sender has nothing to report
with. Silence is the wrong trigger for the end that still hears. The right evidence is already on
the wire and needs no new field — every frame carries `rate_idx`, so a station that decodes a
frame sent from a robust rung knows its peer has descended, and a path bad enough to force that
one way is rarely healthy the other. So it matches.

## Why the mirror rule is safe, since it is the riskiest part

It changes a station's transmit rung on the strength of one header field, so the two obvious
failures were checked rather than assumed:

* **A corrupted `rate_idx` cannot cause a false mirror.** The field is in the frame header, and
  the receiver unpacks the header, checks the CRC and trusts the frame *only if it passes*
  (`arq/frame.py`). So the rule acts on CRC-validated data and a false mirror needs a CRC
  collision — ~2⁻¹⁶ per frame.
* **It un-mirrors by itself.** `_peer_tx_rung` is refreshed every turn from the last decoded
  frame, so a peer that climbs back to a coherent rung makes `_peer_fade_mirror()` return `None`
  immediately; verified directly. A peer that goes *silent* leaves it latched on the last robust
  rung seen, which is the conservative direction — and our own silence walk then takes over and
  can only go deeper.

It mirrors only rungs this ladder actually has, and only robust ones, so a coherent peer says
nothing about a fade.

## The budget is still the coupled parameter, and it is an owner gate

`fade_fallback_extra_windows` defaults to **0**, which is today's behaviour exactly. At 0 the walk
reaches rung 21 and the session dies at its seventh silent window, one rung short of the one that
carries the channel — the 3.5 dB arithmetic reasserting itself
(`c1_the_descent_budget_2026-09-25.md`). Each fallback *step* is a new hypothesis rather than a
repeat of a dead rung, but the give-up budget counts it the same.

| `extra` | complete | deepest rung reached | virtual s | key-downs |
|---|---|---|---|---|
| 0 (default) | 0/16 | 21 | 232 | 17.0 |
| 2 | 0/16 | 19 | 659 | 36.0 |
| **4** | **16/16** | 19 | 757 | 39.2 |
| 6 | 16/16 | 19 | 757 | 39.2 |

**The recommendation is 4**, and the cost is explicit: ~3× the airtime and key-downs of the
failing default, to deliver 3000 bytes instead of 0. It is left at 0 because how much airtime a
station may spend on a channel that might simply be gone is a policy decision, not one a
measurement settles.

## What this does not establish

`sim` only. Nothing here has been on a radio, and the bench cannot currently test it — its
coupling is leakage and moves 20 dB between adjacent key-downs
(`two_station_bench/README.md`). The mirror rule in particular deserves a real-path test, since
it makes a station change its transmit rung on the strength of one decoded header field.
