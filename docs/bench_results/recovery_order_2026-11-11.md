# Silent windows keep real time, and the initiator hears the responder's recovery first (2026-11-11)

Outcome, stamped after the runs: change 3, the ordering in the title, fired its falsifier on protosim and is reverted;
changes 1 and 2 are kept (results below).

Dated record; not edited after the fact. Owner 2026-11-11: "Let's go with your proposal" (the rule-4 replacement in
`prd_turn_layer_2026-11-09.md` §10; DECISIONS). `sim` and `stack-sim`.

## Why

Campaign 16's one collision (`stacksim_campaign16_2026-11-11.md`, −2 dB@4k seed 3) was a silent turn on both ends.
A's 15 s rung-10 train decoded nothing at B. B's window, open from its own key-down's end, ran 48.06 s against a
29.14 s ceiling. A's ran 33.2 s against 14.59 s. B keyed its recovery 0.77 s before A re-drove.

The approved proposal orders the two ends by arithmetic: the responder's ceiling is
1.75 × (D + T + G) from its key-down's end, a time the initiator can compute. The station logs show the premise does
not hold yet. Both windows ran about 19 s past their ceilings, and the excess was CPU. A replay of a silent window
through `station.build()` on stack-sim's medium noise (`coherent_skip_c13` B_slow_1.npy, its silent 4–34 s and 40–84
s), reply probes and the layer on, rung 10 commanded, laptop `process_time`:

| window | before | probes one slot a rung |
|---|---|---|
| responder, 29.1 s ceiling | 26.9 s of CPU (probes 18.9, ceiling decode 8.0) | 15.4 s (7.4, 8.0) |
| initiator, 14.6 s ceiling | 9.2 s (5.3, 3.9) | 7.7 s (3.8, 3.9) |

Each reply-shape probe decoded every slot of every plan rung over the span: rung 10's five frames and rung 3's, four
coherent attempts a frame, each running every turbo iteration on noise (0.36 s a frame attempt). A live window falls
behind real time by that CPU, so each end keyed its recovery when its decodes finished, not at its ceiling. No
ceiling arithmetic orders two ends whose recovery times carry seconds of CPU. The arithmetic needs three changes, not
one.

## The changes

1. **A probe decodes one slot per rung** (under `FRACTOR_REPLY_PROBES=1`). A probe asks whether a burst has started;
   a burst's first frame announces its end, and the decode at that end (`pending_end`) reads the whole span. The
   ceiling's decode is unchanged and still reads every slot. A defect fix: the probes are rule 3's "decode at each
   shape's end", and they had become a whole-window decode each.
2. **Rule 5's look sees coherent preambles** (under reply probes). Rule 5 is "defer while the detector holds a peer
   burst", applied to every key-down. As built it watched only the crawl detector, which cannot see B's rung-3
   recovery. The per-poll CFAR reads only the newest 0.5 s, so at the look's end the audio that arrived during the
   ceiling decode is scanned with the same statistic and threshold. A crossing is probed once its first frame is in,
   one slot per rung. A crossing on noise costs that probe, not another whole-buffer decode. The look also runs on a
   plan with no robust rung, one sub-window + a poll + the tail guard. Restores intent; ungated.
3. **The initiator's silent window covers the responder's recovery** (the approved proposal, under the layer). From
   its key-down's end it runs to at least 1.75 × (D + T + G + bracket) − D + H + G. D is its key-down. H is how much
   of a recovery must arrive to be heard: the longest coherent one-frame key-down the peer may key, which the
   ceiling decode then reads, or the longest robust preamble, which the crawl detector then holds to its end. The
   responder's turnaround is left out of the gap, so the estimate errs late. A responder pricing a longer hypothesis
   keys later, and the old order returns; rule 5's look, now on both detectors, protects it. On campaign 16's turn the
   window grows from 14.59 s to 18.9 s.

Tests: `test_a_probe_decodes_one_slot_per_rung_and_the_ceiling_decodes_them_all`,
`test_a_coherent_recovery_keyed_during_a_silent_ceilings_decode_is_heard_before_keying` (no look without probes; with
them the KEEPALIVE keyed 2 s into a 6 s ceiling decode is heard), and
`test_the_initiators_silent_window_covers_the_responders_recovery` (against the responder's own `_recovery_listen`).

## Falsifier, written before the runs

**Protosim** (`sim`, 16 seeds, `--ack-model detected`, the 15 cells of `mirror_fix_2026-11-11/snap_est1`, which is
`main` at `dc1ce08` with the layer on). Two arms: the layer alone (change 3 only, against `snap_est1`), and the layer
with reply probes (all three, against `dc1ce08` with reply probes, run the same day). Either arm fails if:
- any cell delivers on fewer seeds than its baseline;
- any cell's median delivery time exceeds 1.03× its baseline. The cost side is change 3's longer silent window;
- `test_mirror_release.py` or the fade-descent guard fails (the blast radius).

**Stack-sim campaign 17** (the tree above, the layer and reply probes on, campaign 16's topology). Cells: −2 dB@4k
10 kB seeds 1–6, −6 dB@4k 3 kB seeds 1–3, +12 dB 30 kB seed 1. It fails if:
- any cell is undelivered or not bit-exact;
- any both-keyed interval after CONNECT_ACK exceeds 0.5 s. Campaign 16 had one of 1.64 s;
- the −2 dB median over seeds 1–6 exceeds 407 s (campaign 16's bar, 1.03× campaign 15's 395 s);
- the −6 dB median exceeds 1.02× campaign 16's 658 s (671 s), or +12 dB exceeds 1.05× its 115.4 s (121 s).

## Result, protosim: change 3 fires the falsifier and is not kept

`sim`, 16 seeds a cell, `--ack-model detected`, the tree at `575c0bd` against `dc1ce08`. The two baselines agree:
`dc1ce08` with reply probes reproduces `snap_est1` exactly on every cell. The probes arm equals the layer arm on
every cell too, because protosim's virtual clock does not charge decode CPU, so changes 1 and 2 cannot show there.
Everything below is change 3.

| cell | baseline: seeds, median s, collisions | change 3 |
|---|---|---|
| fade +6 → 0 dB | 16/16, 86.9, 0 | 16/16, **91.9 (1.06×)**, 1 |
| static +12, 20% loss | 16/16, 18.8, 0 | 16/16, **20.1 (1.07×)**, 1 |
| fade +6 → −6 / −13 / −18, the −18 blackouts | 16/16 (1200 s: 3/16), 415.8–917.5 | same counts, +4.1 to +5.0 s (1.005×) |
| vanish | 15/16, 172.7 | 15/16, 176.8 |
| drift, h6, static +4 / +12 / −2 / −15 | — | identical |

The falsifier fires on the median clause in two cells, and each gains a collision. Static +12 at 20% loss, seed 12:
the initiator keyed 19.91–23.36 s and the responder stayed silent. The initiator's estimate of the responder's
recovery was 28.9 s; the responder keyed it at 32.64 s, because its ceiling also prices hypotheses about bursts the
initiator never sent (`_listen_for`'s fallback and commanded terms). The longer window put the re-drive at 32.27 s,
inside it. Without change 3 the re-drive keys about 27 s, well clear. A window aimed at the peer's recovery
lands the re-drive next to it whenever the estimate is off. The peer's real ceiling is not computable from this end.
Its estimate missed by 3.7 s here, while the margin it needs is about a second.

A lost reply makes it worse. The initiator cannot tell a silent responder from one whose reply it lost. In the lost
case the responder's next ceiling runs from its reply's end, and the window must keep the re-drive clear of it. Both
cases hold only if H + G ≤ 2T + R, which a coherent first frame (H = 3.36 s, G = T = 1 s, R = 2 s) does not meet.

Change 3 is reverted by deletion. The race is answered by changes 1 and 2: each end's recovery keys near its own
ceiling, and before keying each end senses the other's preamble on both detectors over the audio its decode held back.
In campaign 16's race, B keyed 0.77 s before A re-drove, inside what A's look now scans.

## Campaign 17's scope, before the run

Changes 1 and 2 only (the tree after the revert), the same cells and the same four bars as above.

## Result, stack-sim campaign 17 (`8d2ddf1`, 21:59–23:20)

| cell | span | goodput | collisions (t, overlap) | campaign 16 |
|---|---|---|---|---|
| −2 dB 10 kB, seed 1 | 485 s | 165 bps | 361.1 s 0.21 s | 382 s |
| seed 2 | 342 s | 234 bps | 279.1 s 0.14 s | 415 s |
| seed 3 | 430 s | 186 bps | 365.5 s 0.23 s | 496 s (the 1.64 s race) |
| seed 4 | 395 s | 203 bps | none | — |
| seed 5 | 498 s | 161 bps | none | — |
| seed 6 | 317 s | 253 bps | four, 0.04–0.11 s | — |
| −6 dB 3 kB, seeds 1–3 | 655, 659, 658 s | 36.4–36.6 bps | 538.7 s 0.12 s on seed 1 | 657, 658, 657 s |
| +12 dB 30 kB | 109.5 s | 2191 bps | none | 115.4 s |

10 of 10 bit-exact. The falsifier holds on three clauses and fires on one:
- Holds: no both-keyed interval over 0.5 s. The longest is 0.23 s; seed 3's 1.64 s race of campaign 16 is gone.
- Holds: the −6 dB median, 658 s against 671 s, and +12 dB, 109.5 s against 121 s.
- **Fires: the −2 dB median, 412.5 s against 407 s** (1.4% over).

The two slowest −2 dB seeds, 1 and 5, are the two that opened robust. B's first idle window did not decode A's one
coherent CONNECT, keyed 2.5 s after B joined the medium and inside the window's first seconds. It heard only the
rung-7 CONNECT 12 s later, and the session then closed on rung 7, so B's linger windows ran 135–143 s against 52–76 s
on the other seeds. That is the idle coherent CONNECT gap (`idle_coherent_probe_2026-11-11.md`). On this commit the
coherent look was also armed in idle windows, a defect these logs showed (fixed on the v8 branch, `438bc94`). It acts
only at a ceiling, and both windows ended on the rung-7 CONNECT's decode about 21 s in, so it did not run there. The
CONNECT-window dump caught both windows (`B_connect_1.npy`, seeds 1 and 5) for replay. On the four coherent-opened
seeds the median is 368.5 s (317–430 s). Stack-sim's run-to-run spread is wider than the 3% bar: seed 1 took 382 s in
campaign 16 and 485 s here.
