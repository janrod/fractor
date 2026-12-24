# Turn layer step 4a on stack-sim: six defects found and fixed; every turn-layer session since the first fixes delivers (2026-11-09/10)

Dated record; not edited after the fact. Evidence class `stack-sim`: three machines (medium on the bench-b, station
A on the laptop, B on the Mac Mini), real time, scripted AWGN, 30-minute cap; each machine runs the arm's own tree.
Arms: v7 (`55ac702`, shipped) and the turn layer (`FRACTOR_TURN_LAYER=1`, [PRD](../reference/prd_turn_layer_2026-11-09.md)
step 4a), both with reply probes on (`FRACTOR_REPLY_PROBES=1`), paired on medium seeds. Rows:
`results/stacksim/turn_layer_4a_2026-11-09/` (summary, both stations' logs, the medium's key-down log per cell).
"To DISCONNECT" is the medium time of A's DISCONNECT key-down: the data phase, without the linger before the CW ID.

Stack-sim is real time and does not reproduce run to run: v7 at −2 dB, seed 1 took 701 s in the
[D3 record](stacksim_d3_v7_2026-11-09.md) and 430 s here, same commit and seed. A one-seed ratio is not a result;
delivery, collisions and late replies are.

## Six defects, each found by a failed or slow session and fixed behind the switch

| # | found in | defect | fix (commit, branch `tl-4a-fixes2`) |
|---|---|---|---|
| 1 | −2 dB seed 2, `435e56a` | the first train after a CONNECT ran into a capture arena sized for a 15 s burst (the window's ceiling was still the CONNECT's 7.28 s); released at 35.6 s with 5 of 9 blocks, A resent after its reply timeout (~90 s), and the 4 clipped blocks billed as lost stepped the receive OLLA down ~1.9 dB, so the session never upshifted to rung 10 | arena and stuck-carrier bound cover the ladder's longest full turn (`turn_layer.longest_keydown_s`), `87cc561` |
| 2 | same session | four linger windows of 28–60 s kept B on the air 205 s past teardown (v7 ~60 s): the peer's full turn priced them | the term is skipped in LINGER, `87cc561` |
| 3 | −2 dB seed 3, `435e56a`: **not delivered** in 22 min, B's replies 45–91 s late | a noise crossing (metric 0.666; threshold ~0.62) opened a provisional detection 7.7 s before the true preamble; its decode at the provisional end ran before the preamble was in and missed, and the miss's span then suppressed the preamble's own refinement (same ident, metric 0.989). Replay of B's dumped 254 s window: suppressed; the window resolved only because a payload re-crossing bought the budget's last decode; live it ran to its 237 s ceiling | the refinement of a missed ident whose start moved more than 2 s later is decoded once at its own end, `b6092ba`; on the replay it resolves on the true preamble (10/10) |
| 5 | −6 dB seed 1, `b6092ba`: 899 s to DISCONNECT against v7's 566 s with the same geometry (18 rung-9 single blocks in both) | fix 1's ladder-wide bound also moved the clamp on detector-scheduled decodes: a noise detection held an idle CONNECT window 60.6 s on a 3.2 s ceiling (twice) and in-session windows 50–60 s past theirs; v7 shows none | the bound is the longest full turn of the train rungs this in-session window decodes (`turn_layer.plan_turn_s`), `6ec660f` |
| 6 | −6 dB seed 2, `6ec660f`: 854 s, 3 blocks lost, 9.5 s of collisions | windows whose plan carried rung 8 (the previous command) stopped at ceiling + a train's full turn: the stuck-carrier bound (A 75 s on a 19.8 s ceiling, B 90 s on 34.7 s; on `b6092ba` 77.5 / 92.5 s). A real train announces itself on its first block and is held to its end inside the arena; a carrier no decode explains is not one | the stuck-carrier bound keeps today's `max_burst_s`, only the arena is a train's, `a00746f` |
| 4 | campaign 1 (before these) | refit cap (a 186 s key-down, the PTT watchdog), ceilings against trains, the table's first-call latency | `435e56a` |

## Result, −2 dB@4k, 10 kB

| seed | v7 | layer `435e56a` | layer `87cc561` | layer `b6092ba` | layer `a00746f` (final) |
|---|---|---|---|---|---|
| 1 | 341 s, 0 retx | — (on `4f0af60`, before defect 4's fixes: not delivered) | 392 s, 0 retx | 368 s, 0 retx, 0 collisions | — |
| 2 | 497 s, 0 retx | 489 s, 9 retx | — | 710 s, 20 retx, 5 collisions (one 4.2 s) | 319 s, 5 retx, 3 collisions (1.2 s) |
| 3 | 444 s, 0 retx | **not delivered** | — | 299 s, 0 retx | — |

(time to DISCONNECT; every delivery bit-exact; 0 late blocks, 0 underruns in every run.)

Seed 2 on `b6092ba` lost ~300 s at the start (on `a00746f` the same seed connected on rung 3 at the first try and none of this arose). Three rung-3 CONNECTs went unanswered (rung 3's floor is +1.0 dB, so
at −2 dB it is 3 dB under; v7's seed 2 also retried); A established on rung 7. B then commanded rung 10, and A flew
rung-8 trains. B's first two data windows decoded at rung 10 and its anchor only, ran to their ceilings and heard
nothing. B fell back to 17.7 s rung-5 replies until its silence steps brought the command down to rung 8 (from 352 s
every train resolved within 0.3 s of its end). The sender's map gives rung 10 at −2.0 dB with and without robust
establishment, so A's choice of rung 8 is **unexplained**. Hypothesis: the S2 fade fallback, armed by the three
silent CONNECT windows. Not traced; not specific to the turn layer, though a train makes each miss cost a turn.

At −2 dB the link sits on the rung-8 / rung-10 boundary (−2.0 dB commands rung 10, −2.5 dB rung 8), and detected
ACKs move the report in 1 dB steps and hold within 0.5 dB, so which side a session settles on is seed luck in both
arms (v7's seed 2 sat on rung 8 until 285 s; the layer's seed 1 flew rung-8 trains throughout).

## Result, −6 dB@4k, 3 kB

At −6 dB the layer keys rung 9's single block, as v7 does (rung 9's train fired F1), so the two arms share the
geometry and should match; on the final commit they do.

| seed | v7 | layer `b6092ba` | layer `6ec660f` | layer `a00746f` |
|---|---|---|---|---|
| 1 | 566 s, 0 retx | 899 s (defect 5) | 562 s, 0 retx | 561 s, 0 retx, no collision |
| 2 | **not delivered** (establishment, below) | 746 s | 854 s, 3 lost, 9.5 s collided (defect 6) | 1043 s, 7 retx, six collisions of ~4.5 s |
| 3 | 564 s, 0 retx | — | — | 545 s, 0 retx |

v7's seed 2 failed to establish. B decoded A's rung-7 CONNECT at −5.8 dB, but A's CONNECT ladder had already moved
on to rung 5 and then rung 6. B answered the rung-6 CONNECT with an 84 s CONNECT_ACK that collided with A for 3.1 s,
and A gave up. The same commit and seed delivered in 1007 s in the D3 record. Establishment is the same code in both
arms, so this is an existing race (the idle-CONNECT area), not a turn-layer win.

Seed 2 on `a00746f` delivered with the stuck holds at ceiling + 15 s, as on v7, and lost its time to six ~4.5 s
collisions: each end's ceiling expiring into the other's key-down, the depth pattern of the
[2026-11-08 record](stacksim_depth_timing_2026-11-08.md). It is the hard seed in both arms (v7 1007 s with 4
collisions in D3, undelivered tonight). Turn ends known to both stations are 4b's job.

## Result, +12 dB@4k, 30 kB, and the ramp

| cell | v7 | layer `a00746f` |
|---|---|---|
| +12 dB, seed 1 | 75.5 s, 16 key-downs, 39/39 | 75.6 s, 16 key-downs, 39/39 |
| ramp 12 → −6 → 12 dB, seed 1 | 160 s, 28 key-downs, 70/70 | 134 s, 22 key-downs, 76/103 (full 15 s coherent turns from the first burst) |

Campaign 1's +12 dB arm was 2.4 s slower (78 s, on `4f0af60`): the table's first-call latency, fixed in `435e56a`.
**The ramp did not test a fade**: both sessions delivered before the scripted drop at 240 s, so it is a second +12 dB
cell. A fade test needs a payload that straddles the dip.

## Known, not fixed

* The listen ceiling prices a train as N lone frames (each with its own 8 s preamble), and the fade-fallback term
  multiplies the same way: B's ceilings reached 121 and 237 s for a 57 s train. It costs nothing while the window
  resolves on the train's own end, everything when it does not. Its replacement is 4b's ceiling from the turn's known
  length (PRD §3.5).
* Defect 3 exists on today's path too; its short windows fall to the ceiling decode within ~15–30 s, so its cost
  there is small. The fix is switch-only.
