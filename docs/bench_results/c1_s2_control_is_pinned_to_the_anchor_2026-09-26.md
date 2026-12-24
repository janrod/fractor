# C1 / S2: the descent stalls because CONTROL is pinned to the anchor

> **Closed 2026-09-30 — the deep-fade deficit below is gone, and the short-control defaults are
> why (`sim`, protosim, 24 paired seeds, 0 invariant violations everywhere).** Re-measured on
> `main` `f8d62d4`, shipped vs the literal pin, all four fade arms × {frame, keydown} ×
> {tracker, ideal}: **24/24 completions on every arm for both**; session-time ratio pin/shipped
> −6 dB **1.28–3.92×**, −13 dB 0.99–1.24×, −18 dB 0.99–1.00×, 0 dB 0.88–1.01× (the accepted S2
> premium, 2026-09-26). Gate 13's own commit `f14a6bd` still reproduces its 22/24 and 18/24, and a
> bisect over the 89 commits between lands on the 2026-09-30 short-control default
> (`786eefd` switched them on and briefly made it 0/24 through the receive-window side effect;
> `ea7a846`, which decoupled that, is the first 24/24). **Control arm:** `main` with
> `short_control_last`, `short_control_last_no_mirror` and `mirror_release_on_rx_snr` forced off
> reproduces the deficit exactly (22/24 at −13, 18/24 at −18, identical session times). So no
> anchor-pin change is needed. Reproduce: `scripts/run_c1_control_rung.py --vs-pin --seeds 24
> --snr-timing frame --rx-window-model tracker`.
>
> **Shipped 2026-09-28 (owner gate 13), and the premise below has moved.** Read this box before
> the 2026-09-26 body, whose "0/16" figures are from a tree without the 900 s hold.
>
> **What shipped.** `AdaptiveLink._control_rung` (`arq/link.py`): an all-control burst keys the
> anchor unless S2 has armed a fade fallback (own silence or `_peer_fade_mirror`); then it keys
> the fallback rung, never past rung 19 in the walk order (`control_fallback_cap = 19`; rung 16
> shares 19's −11.0 floor but flies k=96, so the cap is by walk order, not floor). A7 (a)
> already puts lean control on rung 19's short frame whenever a fallback is armed, which sits at
> the cap by construction. So in the shipped tree the new branch adds two things. First,
> `transmit_rung` now names the rung the radio keys (short, robust or capped fallback), where it
> used to say "anchor" while rung 19 keyed; the H6 refit reads it. Second, a full-frame capped
> fallback is used whenever the short route is off. CONNECT/CONNECT_ACK keep the anchor: silence
> is only counted in session (`observe_silence`), so a fallback armed at CONNECT time is stale
> from a previous session. `control_fallback_cap = None` restores the pin. Pinned by
> `arq/tests/test_control_rides_the_fallback.py`.
>
> **Measured on the current tree** (900 s hold, S2 N=3/extra=4, rung 8 on its chain row,
> `eotack`, per-rung preambles). `sim`, 24 paired seeds, all ten matrix arms, both SNR timings,
> both receive-window models (`ideal`, `tracker`). The new code is **bit-identical to the tree
> before it** in all 960 cells, and in 384 more cells covering the fade-duration, peer-vanish and
> static −2/−6/−9/−13 dB no-robust-control arms. That is expected, because the short route
> already carried the gate. **0 invariant violations in every cell of every arm.**
>
> **Against the literal anchor pin** (short control off, pin restored), `frame` timing (the
> protosim default from gate 14). Goodput ratio shipped/pinned, W/L by seed, completions:
>
> | arm | `ideal` | `tracker` |
> |---|---|---|
> | fade+6→−6 | **2.25×**, 22/2, 24→24 | **1.56×**, 24/0, 24→24 |
> | fade+6→−13 | 1.15×, 17/7 (p 0.06), 24→23 | **0.74×**, 0/24, 24→22 |
> | fade+6→−18 | **0.76×**, 0/24, 24→24 | **0.53×**, 0/24, 24→18 |
> | fade+6→0 | 0.86×, 6/17 (p 0.035) | 0.83×, 6/17 (p 0.035) |
> | h6-static0 | 0.99× | 0.99×, 3/19 |
> | the five static/drift/robust arms | identical | identical |
>
> Under `keydown` timing, shipped wins −6 (2.4×/3.0×) and −13 (3.4×/1.6×) and completes 24/24
> everywhere, and still loses −18 (0.86×/0.80×). **The gate's headline no longer holds.** The
> pinned session no longer dies at −13/−18 dB: the 900 s hold keeps it alive through the
> 600 s fade, and it completes 24/24 on recovery. On the real-receiver window model with frame
> timing, fallback control is now worse than the pin below rung 19's floor. It loses 2 and 6
> sessions (no violations; they run out of horizon) and 26–47% of goodput. The case for it rests
> on the in-band −6 dB fade and on the −13 fade under `ideal`. This is a property of A7 (a)'s
> short route, which gate 13 did not change, and it is reported for the owner rather than acted
> on.
>
> **The original full-frame design** (control on the fallback rung as a 25.56 s frame, short
> route off) loses to shipped on every fade arm under every model: −6 0.48–0.65×, −13
> 0.29–0.62×, −18 at 10–12/24 on `keydown` and `tracker`. The short frame is what makes
> fallback control affordable.
>
> **The coupled walk fix ("cut `deeper` against the mirror") is NOT merged.** Re-measured at 24
> seeds on the current tree, with the same seeds, arms and cells, it is identical on −18 in
> every cell. Its 2026-09-26 20/24 → 22/24 does not reproduce, because shipped is now 24/24 there
> on `ideal`. It loses elsewhere: −13 `frame`/`tracker` 22 → 19/24 completions (0.85×),
> `keydown`/`tracker` 24 → 22/24, and `h6-static0` 2/20 by seed. It wins only −13
> `frame`/`ideal` (23 → 24/24, 1.06×).
>
> Reproduce with `python scripts/run_c1_control_rung.py --vs-pin --seeds 24 --snr-timing frame
> --rx-window-model tracker`, which runs shipped against the literal pin. Its `air s` column
> charges the short frame as a full rung-19 key-down, so it overstates the shipped arm's airtime.
> The airtime-honest sum is `run_short_control_protosim.py`'s.

**Evidence class:** `sim` (`arq/protosim.py`, seeded virtual clock, 16 seeds per cell,
`p_loss = 0`, `surface_channel = moderate`). 2026-09-26.

**How each rung was priced**, since the result turns on it (`fer_sources`): all six robust rungs
— 16, 17, 18, **and 19, 20, 21** — are `surface`, i.e. the measured crawl surface, not a model.
The one modelled rung here is **the anchor, rung 8**, which has no surface and runs on the
logistic cliff (FER 0.10 at its declared +0.0 dB floor). Its FER of 1.000 at −13 dB is therefore
an extrapolation 13 dB below its own floor — a safe one, since a coherent rung that far under is
not decoding, but it is a model output and the comparison "anchor 1.000 against rung 18's 0.000"
is measured on one side only.

> **This document was rewritten the same day it was written.** Its first version attributed the
> stall to a block-size boundary the sender could not cross. That boundary is real and is
> described below, but it is **downstream**: remove the anchor pin on control and the boundary
> resolves itself through the ordinary ack-synced path, with no change to the re-cut rules at
> all. The first attribution is kept only as the section "Why the boundary looked like the
> cause", because the reasoning error is reusable.

## The finding

S2's fade fallback was gated and enabled on 2026-09-26 and rescues the shipped fade arm 16/16
against 0/16. Two deeper arms were added to find where it stops, and it stopped hard — until the
anchor pin was lifted:

**16 seeds per cell**; key-downs and session wall time in brackets.

| arm | control at the anchor (shipped) | control on the fallback rung, capped at 19 |
|---|---|---|
| `fade+6-to--6@10s` | 16/16 (47.6 kd, 1053 s) | 16/16 (**27.2** kd, **468 s**) |
| `fade+6-to-0@8s` | 16/16 (16.5 kd, 143 s) | 16/16 (14.9 kd, 193 s) |
| `fade+6-to--13@10s` | **0/16** | **13/16** |
| `fade+6-to--18@10s` | **0/16** | **14/16** |

Zero invariant violations in every cell, and it rescues two arms that were total losses.

**What the reference arm actually gains, and this number moved twice before it settled.** The
second column above is *session wall time*. Calling it airtime overstated the change sixfold; an
8-seed re-measurement then put airtime at −8%; paired over 24 seeds it is not an improvement at
all. Summing `keydown_airtime_s` over every key-down in both stations' `rung_history` —
`fade+6-to--6@10s`, **24 seeds**, same seed in both arms, which is why the key-down and session
figures differ slightly from the 16-seed table above:

| | key-downs | keyed airtime (mean / median) | session time |
|---|---|---|---|
| anchor (shipped) | 48.0 | 423 s / **309 s** | 1053 s |
| fallback, cap 19 | **29.3** | 398 s / **383 s** | **509 s** |

Cap 19 uses less airtime on **10 of 24 paired seeds** — a coin flip — and its median is 24%
*worse* even though its mean is 6% better. **So airtime is a wash.** The 12.8× longer control
key-down cancels the 39% drop in key-down count, and the mean is carried by a few long anchor
sessions.

The honest claim for the shallow arms is therefore **half the session latency and 39% fewer PTT
cycles at unchanged airtime and unchanged delivery** — a latency and channel-courtesy change,
not a throughput one. **All of the delivery gain is in the deep arms**, and that is where the
case for this rests.

## Why

`_ANCHOR_TYPES` is `{CONNECT, CONNECT_ACK, ACK, NAK, DISCONNECT}`, and `transmit_rung` sends an
all-control burst to `self.anchor` — rung 8, floor **+0.0 dB@4k**. That is M7's rule,
*"signalling must survive when payload cannot"*, and it was earned by a real field failure:
three DISCONNECTs at rung 0 died over a +12.7 dB path while rung-4 DATA delivered.

**The rule was right when the anchor WAS the most robust rung the ladder had.** It is not any
more: rungs 16–21 all sit below it, and at −13 dB the anchor's FER is **1.000** while rung 18's
is **0.000**. "The anchor" and "the most robust rung available" have come apart, and the rule now
names the worse of the two. Lifting the pin is not overturning M7 — it is applying M7 to a ladder
that grew six rungs beneath its anchor.

It also silently defeats `_peer_fade_mirror`, which exists for exactly this case. Its own
docstring: the receiver *"goes on answering on rung 8 where FER is 1.000 — its acknowledgements
die and the sender learns nothing"*. ACK is in `_ANCHOR_TYPES`, so an ACK-only burst is pinned
before the mirror is ever consulted. Traced on `fade+6-to--13@10s`: the responder keys **rung 8
for all 23 of its key-downs** while its own `tx_rung` reads 19, then 17, then 18.

## How deep control should follow — swept, not assumed

Control is one small frame and does not need the payload's depth. Rung 18's frame is 45.8 s
against rung 19's 25.56 and the anchor's 1.99, so descending with the payload buys robustness
with latency the turn protocol then times out on.

| arm | anchor | fallback, uncapped | **cap 19** | cap 16 |
|---|---|---|---|---|
| `fade+6-to--6@10s` | 16/16, 47.6 kd | 15/16, 29.1 | **16/16, 27.2** | 15/16, 36.1 |
| `fade+6-to-0@8s` | 16/16, 16.5 | 16/16, 14.9 | **16/16, 14.9** | 16/16, 14.9 |
| `fade+6-to--13@10s` | 0/16 | 12/16 | **13/16** | 12/16 |
| `fade+6-to--18@10s` | 0/16 | 0/16 | **14/16** | 0/16 |

**At 8 seeds cap 19 appeared to dominate every alternative on every arm. At 24 seeds it does
not, and that claim is retracted.** Re-run across the three fade arms, same seeds each cell:

| arm | cap 20 (k=972, −2.0) | cap 21 (k=972, −7.0) | cap 19 (k=972, −11.0) |
|---|---|---|---|
| `fade+6-to--6@10s` | 21/24, **3 liveness violations** | 24/24, 30.8 kd, 407 s air | 24/24, 29.3 kd, 398 s air |
| `fade+6-to--13@10s` | 8/24 | 9/24 | **19/24**, 66.3 kd |
| `fade+6-to--18@10s` | **24/24**, 58.2 kd | **24/24**, 53.3 kd | 20/24, 72.5 kd |

Two things the 8-seed run could not see.

**Cap 20 is disqualified, not merely worse.** It hung three of 24 sessions on the shallow arm —
`liveness` failures at seeds 0, 9 and 13, where at 8 seeds every cell was clean. A control cap
that far above the payload's rung can stall a session on a fade the link otherwise handles, and
an invariant violation is a hard no regardless of the completion column.

**Nothing dominates between caps 21 and 19.** Cap 21 takes −18 dB (24/24 against 20/24) and
loses −13 badly (9/24 against 19/24); cap 19 is marginally better on the shallow arm.

**The recommendation is still cap 19, and the reason is now a different one.** Not "it wins
everywhere" — it is the only cap that carries **−13 dB, which is the depth where delivery
actually happens during a fade.** The section below shows that at −18 dB no configuration
delivers while the channel is down; every completion there lands after recovery. So the −18
column measures how fast a link climbs back, and the −13 column measures whether it works at
all. Cap 19 wins the one that matters 19/24 against 9/24, and cap 21's −18 advantage buys
faster recovery from a depth at which nothing was being delivered anyway.

**What would change this:** a scenario between −13 and −18 where deliveries still land during
the fade. If one exists and cap 21 wins it, the cap is a genuine trade rather than a pick, and
this recommendation should be re-opened.

## Against `--robust-establish`, which already routes control deep

`_robust_control_target` routes CONNECT/CONNECT_ACK to rung 18 and lean control to rung 17, so
the tree already has a way to move control off the anchor. It is latched by
`engage_robust_establishment()`, which the station gates on `TurnState.CONNECTING`
(`station_v0_03.py`) — **a CONNECT-time fallback that by construction cannot fire once a session
is up.** Measured rather than argued, 8 seeds:

| arm | `robust_control` | control | complete |
|---|---|---|---|
| `fade+6-to--13@10s` | False | anchor (shipped) | 0/8 |
| `fade+6-to--13@10s` | **True** | anchor | **1/8** |
| `fade+6-to--13@10s` | False | fallback, cap 19 | 7/8 |
| `fade+6-to--13@10s` | **True** | fallback, cap 19 | 7/8 |
| `fade+6-to--18@10s` | **True** | anchor | **0/8** |
| `fade+6-to--18@10s` | **True** | fallback, cap 19 | **8/8** |

`robust_control` genuinely engages — rungs 17 and 18 appear in `rungs_used` at −13 dB — and it
rescues **1 of 8**. It fixes the CONNECT, not the fade. The two are complementary and the best
cell in the whole matrix is both together: **8/8 at −18 dB**.

**That 8/8 is entirely post-recovery, time-resolved rather than assumed.** Against the 612 s
lift the eight deliveries land at 862, 864, 864, 975, 1030, 1167, 2195 and 2363 s — **0 during
the fade, 8 after**. Making rung 18 reachable for control does not buy a single delivery at
−18 dB; it buys the session staying alive to use the recovery, and two of the eight still take
1583 and 1751 s to finish after the channel came back. So **no configuration measured here
delivers at −18 dB**, and the −18 row means survival in all of them.

**A cost that belongs with it:** on the shallow `fade+6-to--6@10s` arm, `robust_control=True`
makes keyed airtime *worse* — 423 → 580 s at the anchor and 391 → 883 s with the fallback —
because a deep control frame is expensive and that arm never needed one. "Always on" is not free.

## What the deep arms actually prove, which is less than the table suggests

The fade lifts at **t = 612 s** in both deep arms, and the distinction matters:

* **−13 dB — it delivers THROUGH the fade.** Deliveries at 435, 476, 485, 486 s (before the
  lift) and 642, 643, 699 s (after). Roughly half the seeds complete while the channel is still
  at −13 dB.
* **−18 dB — it does NOT, in any configuration tried.** Every delivery lands after the lift:
  862–1167 s with `robust_control=False`, and 862–2363 s with it on, **0 of 8 during the fade
  either way**. The honest claim is **"the session survives the fade and completes
  on recovery, where the shipped behaviour loses it outright"** — which is what an ARQ link
  should do, and is not the same as delivering at −18 dB.

## Why the boundary looked like the cause

The robust family spans two block sizes — 19/20/21 at `block_bits = 972`, 16/17/18 at 96 — and
with control pinned to the anchor the sender genuinely cannot cross between them:
`_apply_pending_rechunk` will not re-cut while data is in flight without a current ack, its
designed escape needs *"a frontier proven stable across a data-quiet probe window"* which a fade
cannot supply, and `transmit_rung` then retargets the k=972 burst back into its own family. The
trace is unambiguous: `tx_rung` reaches 16, 17 and 18 while the keyed rung stays 19.

All of that is true and none of it is the cause. **The re-cut is starved of acks, and the acks
are starved by the anchor pin.** Restore the acks and `_ack_synced` flips by the ordinary route,
`_sent` clears, the pending re-cut applies, and rungs 16/17/18 appear in `rungs_used` on their
own — no change to the re-cut rules whatsoever.

This is worth keeping because the reasoning error is a repeatable one: the trace showed the
sender stuck at a boundary, so the boundary got the blame, and the sender was stuck there
because of something happening at **the other station**. The first fix attempted followed
directly from the wrong attribution and was correctly falsified — abandoning the in-flight set
to force the re-cut bought 2/8 on each deep arm and **broke the byte stream on an arm that was
previously clean** (1 integrity violation at −6 dB, 2 more at −13, 6 of 8 seeds hanging),
reproducing the exact failure the `_ack_synced` guard was built from. A fix aimed at a symptom
hit the guard that was protecting the real invariant.

## A walk asymmetry, found and NOT merged

The responder's walk restarts at the top of the robust ladder while `_peer_fade_mirror` has
already pinned its transmit rung deeper, so `fade_fallback_rung` — the deeper of the two — never
*changes*, and `fade_fallback_extra_windows`, which keys on that change, never pays out. Cutting
the walk's `deeper` list against the mirror as well fixes the logic.

**Reverted — but the reason is narrower than "it changes nothing", and re-measuring at 24 seeds
firmed that up.** With control pinned to the anchor it is inert across all ten arms and costs
+4.4 key-downs on `fade+6-to--13@10s`, which is why it was reverted. With **control on the
fallback rung** the responder's own walk starts to matter. Paired, same seeds in both arms, 24
seeds, cap 19:

| arm | shipped walk | mirror cut | discordant |
|---|---|---|---|
| `fade+6-to--18@10s` | 20/24, 72.5 kd, 1332 s air | **22/24, 65.3 kd, 1255 s air** | **2:0** |
| `fade+6-to--13@10s` | 19/24, 66.3 kd | 19/24, 66.5 kd | 0:0 |
| `fade+6-to--6@10s` | 24/24, 29.3 kd | 24/24, 28.8 kd | 0:0 |
| `fade+6-to-0@8s` | 24/24, 16.0 kd | 24/24, 16.0 kd | 0:0 |

**Two discordant pairs, both the same way, is McNemar p = 0.5 — directionally consistent and
not significant.** What makes it more than noise is that it is never the other way in any arm,
and on the one arm where it moves at all it also takes **10% off key-downs and 6% off airtime**.
The earlier 6/8 → 7/8 reading was a single seed and is superseded by this.

So the revert stands for the tree as it is — with control at the anchor the change is provably
inert, and a behaviour change to a gated feature whose only argument is that it looks more
correct is the class of change this repo keeps retracting. **If the control gate is taken this
should go with it.** The two are coupled: the mirror only has anything to say once the walk's
output reaches the wire, which the anchor pin currently prevents.

## The gate

**Proposed:** an all-control burst rides `fade_fallback_rung` when one is armed, bounded to the
block family the data is flying (rung 19 while the sender holds a k=972 burst); the anchor
otherwise. This is a change to turn-protocol behaviour and to a rule earned from a field
failure, so it is an owner gate, not a defect fix.

**For it:** no regression on any of the ten matrix arms, zero invariant violations, 43% fewer
key-downs and 56% less airtime on the reference fade arm, and two total losses turned into 13/16
and 14/16.

**Against it, and these are not small.** (a) M7's failure was on a REAL path and none of this is;
the whole result is `sim`. (b) `transmit_rung` does not currently know the block size of
the data in flight — a control burst passes no `built_k` — so implementing the family rule needs
the link to carry that, which is a small but real addition to a hot path. And which rung INSIDE
the family is still open: 20 and 21 beat 19 at −18 dB while 19 beats them at −6. (c) A
control frame on rung 19 is 25.56 s against the anchor's 1.99 — a 12.8× airtime increase on every
control key-down during a fade, which is a courtesy question on a shared band as well as a
throughput one. (d) The −18 dB result is survival, not delivery, and should not be quoted as the
latter.

## Reproduce

The block-boundary bound is pinned by
`arq/tests/test_the_fade_descent_stops_at_the_block_boundary.py`, which fails in EITHER
direction — if the boundary becomes crossable it says so rather than quietly improving.

```
python scripts/run_c1_control_rung.py --seeds 16                          # the four arms
python scripts/run_c1_control_rung.py --seeds 8 --caps 20,21,19,16,17,18  # block size vs depth
python scripts/run_c1_control_rung.py --seeds 8 --robust-control          # against the existing flag
python scripts/run_c1_control_rung.py --seeds 24 --mirror-cut --caps 19   # the coupled walk fix
```

That harness is the gate's own numbers: all four control arms across every fade scenario, with
the invariants and the rungs actually keyed. The two deep arms are
`arq.protosim.deep_fade_scenarios()`, selectable by name and deliberately out of the standing
matrix (a standing matrix asserts sessions complete; these exist to bound a failure).

The diagnostic steps that got here were session-local and are not kept: the per-turn trace of
both stations' walk terms, the retarget path, the falsified `_ack_synced` escape, and the
mirror-cut × escape 2×2. Everything they established is either in this document or asserted by
the test above; the harness reproduces the conclusions, not the search.
