# PRD — who keys after silence: the silent turn as one design (2026-12-02)

Status: Design GO (owner 2026-12-03, "proceed with 1~4"); Yr v10 default-on on `build/yr-v10`, flown 2026-12-03 at -15 to -22 dB (`main` collided on both control sessions, Yr on neither, none delivered; [record](../bench_results/yr_refly_2026-12-03.md)); the one-level A/B and the merge are open. A correction to the research below: Y does not remove the mutual mirror lock (it forms on 5 of 12 seeds under Yr). Earlier: Research complete 2026-12-03 (overnight, owner's mandate): the candidate is Yr v10 (`research/silent-turn` `e25f9d96`, switches off by default), holding P4/P5/P6 with P1b's one remaining overlap the separate false-detected-ACK defect ([record](../bench_results/silent_turn_research_2026-12-03.md)); the design and its merge await the owner's gate. Earlier: Research 2026-12-02 night (owner: "go back to the s359 collision, take a step back, look at it
architecturally and come up with solutions"; "test multiple directions and multiple solutions throughout the night").
Candidates are built behind switches, off, on branches, for measurement only; no default changes without the owner's
gate. Falsifiers below were written before any candidate ran.

## The problem, stated once

Every collision traced at depth since 2026-11-29 has the same shape: both stations key after a silent window, each on
its own timer, and the two timers start from instants neither end can see in the other. s334 and s359: the caller's
frame was lost, the responder answered at its 1.75x ceiling, the caller re-keyed blind at its own window's end
(`deep_refly_2026-12-01_evening.md`). s361 and s362: the responder's reply was lost, and D4 (b)'s slot (counted from
that reply) landed past the caller's lengthened window (`d4b_refly_2026-12-02_evening.md`).

On `main` both ends seize after silence (`TurnSession._on_timeout`: the data holder resends, the other keys a robust
KEEPALIVE), kept apart only by ceilings (`_recovery_listen`: initiator 1.0x, responder 1.75x, each from its own
key-up). The claim of this PRD: **no ceiling arithmetic between two seizers is collision-free under both loss
patterns.** A responder cannot know whether its last reply was heard. If it was, the caller's timer started at the
caller's next key-down; if not, at the caller's previous one. The two differ by a turnaround plus a reply plus a
key-down, and any responder ceiling is wrong for one of them. D4 (b) moved the error from the lost frame to the lost
reply; the 1.75x factor leaves it on the short frame. Patching the arithmetic again repeats the pattern
(`CLAUDE.md` "Design a layer once").

## What the incumbents do (research)

Two families, both collision-free by construction:

- **Asynchronous, one seizer (ARDOP, VARA).** The ISS is the master of frame timing (`prior_art_arq.md` "Turn handoff
  is always explicit"). The IRS keys only in answer to what it heard: an ACK at the frame's end, a NAK at a failed
  frame's end (D4 (a) copied this, `prd_deep_rungs_2026-11-29.md` D4). The ISS repeats on its ACK timeout; the IRS
  never keys on its own silence, and leaves on the session timeout (ARDOP `ARQTimeout` 120 s, `prior_art_arq.md`
  "the give-up").
- **Synchronous, a shared cycle (PACTOR).** The 1.25 / 3.75 s cycle is fixed and both ends know it (`prior_art_arq.md`
  "PACTOR budgets it as a constant"); the slave answers in its slot every cycle, heard or not, so silence never needs
  a timer. The cost is the cycle: every turn is priced at the longest frame.

Fractor deviates from both: two seizers, asynchronous. The deviation was measured once. Rule Y
(`responder_answers_only`, a confirmed responder only answers) passed the overlap falsifier on 2026-10-24 (R + Y
64/64, 1 interval against 27) and was held off on 2026-10-25 because it broke the deep-fade guards: on
`fade+6-to--13@10s` 1 of 8 sessions moved data while the fade was down, because "the responder's repeated recovery
acknowledgements on the short lean frame are what move data"
(`bench_results/stream_followups_defaults_2026-10-25.md`); it was deleted with v8. That measurement predates the
sender-side dead rungs (2s), the fade listen on every robust rung (D3), 2j, frame v9 (the receiver's command) and the
frame-driven receiver.

## Candidates

| id | copies | the rule | cost side |
|---|---|---|---|
| base | `main` (`8145e56a` code) | both seize; 1.0x / 1.75x ceilings | collides when the two timers' anchors disagree (s359, s334) |
| Y1 | ARDOP's IRS, PACTOR's master holding timing for the session | in an established session only the initiator keys after silence; the responder keys only in answer to a frame it heard (its window resolved on a frame or a located-and-missed robust frame, D4 (a)) and otherwise keeps listening, until the session's no-progress / hold budget ends it | the responder's silence-time command (its S2 mirror's step-down) no longer reaches the caller: the caller's own dead rungs and fade walk must carry the descent; a responder with data waits for the caller's poll |
| Y2 | ARDOP's ISS | the end with unacknowledged or queued data keys after silence; with none on either side, the initiator; the other end only answers | two-way traffic re-admits two seizers (both hold data) |
| S1c | PACTOR's cycle | both may seize, only at their own parity slots of a grid anchored at the CONNECT_ACK, slot = the robust path's longest key-down + turnaround + ID | analysed, not built first: every recovery waits up to two slots (~150 s at depth), and the slot depends on the path both ends must agree on (2y's class) |

Y1 is the recommendation going in: the incumbents' shape, one rule, a proof that fits in a paragraph. The proof: a
responder keys only at L after a key-down it heard ended; the caller keys either in answer to a key-down it heard, or
after a window priced to cover the responder's longest reply (rule 3's control shape, or the commanded burst), so a
caller's seizure starts only after any reply to its previous key-down has ended. Two key-downs can overlap only if one
of them answered something the other end did not send (a false decode), which no timer fixes.

## Falsifiers (written 2026-12-02 22:00, before any candidate ran; each fires as stated)

| id | measurement | fires if |
|---|---|---|
| P1 | lockstep stack-sim loss grid (bench-b): 3000 B, -13 dB AWGN, erasures none / A:4:0 / B:4:0 / A:5:0 / B:5:0 (a whole caller frame or a whole responder reply), seed 1, each candidate against base | any key-down overlap past 1 s on a candidate run, or any candidate session undelivered where base delivered |
| P2 | lockstep stack-sim natural loss: `moderate` fading, -10 and -12 dB, 3000 B, seeds 1-3 | as P1; and the candidate's goodput geomean under 0.95x of base |
| P2b | added 22:15 before any stack-sim run: lockstep natural loss on deep AWGN, cell `wgnm12` (-13.25 dB@4k), seeds 1-3; P2 as the cells `mpmm9` / `mpmm11` (-10.25 / -12.25 dB@4k); both through `lockstep_diff.py` (bench-b) | as P2 |
| P6 | added 22:20 before it ran: stream sessions both ways (the responder holds data), `scripts/run_stream_liveness.py`, Y1e and Y2e (`FRACTOR_SILENCE_OWNER=initiator` / `sender` with `FRACTOR_ANSWER_START_WINDOW=1`) against base | any stall or undelivered run outside the blackout where base delivered, or any key-down overlap past 1 s |
| P1b | added 22:31 before it ran (P2's natural loss produced no silent robust window, all 9 pairs decision-identical): lockstep erasure grid on the Mac mini, -12.5 and -13.5 dB AWGN, 3000 B, seeds 1-2, erasures A:k:0 and B:k:0 for k = 3..7, base `f558beb5` against Y1e `0a1da9e0` | as P1 |
| P3 | the deep-fade guards rule Y broke: `test_the_fade_descent_stops_at_the_block_boundary.py`, `test_mirror_release.py`, `test_protosim_retimed_fade.py` with the candidate's switch on | any test fails |
| P4 | phase C (lockstep, 33 pairs, Mac mini) | geomean under 0.98, any cell under 0.95, or a session undelivered |
| P5 | real-time stack-sim (bench-b), -12.5 and -13 dB, erasure B:4:0 and A:4:0, the leading candidate only | any overlap past 1 s or any session undelivered |

A candidate that holds P1-P5 is proposed to the owner; one that fires is reported as fired with its trace. Base is
expected to fire P1 or P2's overlap clause somewhere; if base never collides in these cells the grid has not
exercised the case, and that is reported too.

## Built so far (22:15, before any stack-sim run)

Y1 and Y2 as first built fired P3 (0 of 8 sessions moved data in the -13 dB fade). Four mechanisms traced on protosim
seed 0, each fixed on the branch and each a property of "one seizer" rather than a tuning: (1) the answering end gave
up on the window budget before the keying end's walk reached a rung it could hear, so it now outlives the keying end's
budget (the larger of the hold and `no_progress_s`, floored at the shipped 900 s hold, plus one window); (2) a burst
heard without its end-of-turn frame was never answered (rule Y's own 2026-10-25 fix #2), so frames heard since the last
key-down are answered once; (3) rule R withdrew the answering end's replies against a deadline priced from the
caller's frame (3.0 s late against 1.5 s while the caller listened 85.6 s), so under Y nothing is withdrawn; (4) the
re-cut into the deeper block family needs a current acknowledgement, which only the answering end's own seizure
supplied, so every second silent recovery of the keying end is a robust poll (VARA's REQ). With those, Y1/Y2 move data
in the fade on 3 of 8 seeds: the keying end's silent rounds ran its full ~100 s ceiling.

Y1e adds the answer-start window: under Y an answer can only start at the turnaround after our key-down, so the
keying end's ceiling reaches only the latest an answer can start (turnaround + guard + a 10 s margin for the answering
end's decode lag); a located answer holds the window open to its end. On the -13 dB fade Y1e moves 194-869 bytes during
the fade on 8 of 8 seeds and delivers in 727-771 s against base's 742-771, 0 collisions (protosim). P3 on Y1e and Y2e:
every guard holds except `test_mirror_release.py`'s strict "release on is faster than off", which fires by its letter
because the mutual mirror lock no longer forms under Y (both arms 747.3 s, against base's 855.2 s off and 768.8 s on).
Y1 and Y2 differ only where the responder holds data; this grid's payload rides from the initiator, so the stack-sim
legs carry Y1e only.

**Answer lateness on the rigs** (research for Y1e's margin, 22:18): across the bench sessions s307-s364 (`RF-bench`),
a key-down keyed right after a window that decoded the peer started, after that peer key-down ended, a median 0.46 s
(p90 0.75, p99 1.21, max 4.43 s; n = 298) after a robust key-down and 0.35 s (p90 1.30, p99 2.89, max 12.23 s,
s343 on rung 12; n = 273) after a coherent one. The 10 s margin covers every robust answer measured; one coherent answer
in 273 would have met a re-key. A Pi's slower decode is 4c's question.

## Directions analysed, not built

- **Both seize, better arithmetic (D4 (b)'s family).** Ruled out by the argument above: the answering end cannot tell
  whether its last reply was heard, so it cannot know which of the caller's key-downs anchors the caller's timer. Any
  pair of ceilings is wrong for one of the two loss patterns, and the bench has now shown both (s359 a lost frame,
  s361/s362 a lost reply).
- **A shared cycle (S1c, PACTOR).** Collision-free if both ends agree on the cycle's anchor and length. The anchor can
  be the CONNECT_ACK's key-up (both ends see it within the propagation and the detection latency). The length cannot
  be shorter than the longest key-down either end may make plus the turnaround and an ID: about 77 s on the robust path,
  ~17 s on the coherent path. Every silent recovery then waits for its own slot, up to two cycles (about 150 s at
  depth, against Y1e's ~15 s), and the length must change when the path changes family, which needs both ends to
  agree on the path (2y's class of defect). PACTOR pays the cycle on every turn because its frames are 1.25 s; ours
  are up to 64 s. Not competitive here; not built.
- **Random backoff after silence (CSMA's answer).** Each end seizes after a random delay; listen-before-talk cannot
  sense the peer at depth (its reach is about +1 dB@4k), so nothing detects the collision. With 20-60 s key-downs and
  a backoff range R, two seizers collide with probability about (K_A + K_B) / R per double silence; at R = 300 s that
  is roughly one in four. It only makes collisions rarer, at a cost in delay. Not built.

## Found on the way: a false detected ACK inside the peer's long key-down (a `main` defect)

P2's `mpmm11` seed 3 overlaps 24.1 s on both arms, decision-identical, so it is not the silent turn. On one clock: B
heard two of A's three rung-7 DATA frames and keyed a full 42.8 s rung-14 KEEPALIVE (244.1-287.1 s; B's record
`dack_keyed False`, `dack not_whole`); A's window (246.5-265.8 s) logged a DETECTED_ACK from a crawl hit 18.7 s in, while
half of B's frame was still to come, and keyed DATA at 265.9 s into it. The band check of 2026-11-26 exists for this
case (a code read inside a longer key-down) and did not hold here. This is the one collision class the PRD's proof
leaves open (an end answering what the other did not send), so it stands on its own; lockstep reproduces it, the cell
is `mpmm11` seed 3 on `f558beb5`.

## Results so far and a fourth candidate (22:40)

- **P4 (phase C) holds for Y1e:** 33 of 33 delivered, none overlapping, 32 decision-identical to base and `mpg5` s1
  1.025x; geomean 1.001.
- **P1 holds for Y1e:** 5 of 5 delivered, none overlapping; geomean 1.060. Base collided on A:5:0, which is s359's lock
  in lockstep: B's 87 s ceiling KEEPALIVE (282.6 s) under A's blind re-key (295.4 s), repeating at 391.8 against
  393.5 s, 17.9 s; Y1e's B stayed silent, heard A's re-key and answered (15.6 against 20.6 bps).
- **P2/P2b:** 9 of 9 pairs decision-identical; natural loss at these depths gave no silent robust window, so P2 did not
  exercise the case. Its overlap clause fires by its letter on `mpmm11` s3 on both arms (the false detected ACK above).
- **P6:** base 0 of 416 failing. Y1e 0 of 416 failing; one run overlaps 1.44 s (`static+12-loss0.2` s6, a teardown
  DISCONNECT re-keyed after its 3.08 s window into an ACK decoded 3.6 s late; teardown keeps its own retry rule under Y),
  so P6 fires by its letter; end-time geomean 1.005, but `static+12-loss0.2` median 1.133x (max 2.40x). **Y2e fires
  P6 clearly:** 16 runs overlap past 1 s (max 8.07 s) where both ends hold data and both seize; Y2 is out.
- **Y1x** (`FRACTOR_ANSWER_START_WINDOW=2`): the keying end's window is exactly the answer-start bound (turnaround +
  guard + 10 s after a robust key-down, 4 s after a coherent one), teardown included. On the stream fuzzer's worst seed
  it removes the 90 s DISCONNECT wait (365.0 -> 328.6 s, base 151.8 s); the rest of Y's cost on that coherent,
  20%-loss cell is cadence: a responder holding data waits for the caller's poll where base re-keyed on its own 5.4 s
  ceiling without one overlap in 416 runs.

That last point sharpens the architecture. The two-seizer collision is a robust-path property: robust frames are
18-64 s and the two ends' ceilings are anchored tens of seconds apart; coherent frames are under 3 s and base's two
seizers never overlapped in P4 or P6. **Yr** (`FRACTOR_SILENCE_OWNER=initiator_robust`, with Y1x's window) applies Y
only on the robust path: the initiator always seizes; the responder stays silent only while the rung it commands for
the caller is robust (the fact both ends share, as D4 (b) read it); the keying end's Y behaviours (no rule-R
withdrawal, the poll, the answer-start window) apply only while its own keyed rung is robust. A disagreement on the
path degrades to base behaviour (both seize), never to two silent ends. Yr is held to P1-P6 as written, against base.

**The false detected ACK, read from the code (22:50).** `StreamingReceiver._dack_inside_a_keydown` measures the band's
floor from the window's audio before the code. In `mpmm11` s3 B's 42.8 s frame began 2.4 s before A's window opened,
so the whole window is B's frame, the "floor" is B's own signal, the code is not "clearly above the floor", and the
function's fallback is to let the detection stand. Beneath that, at -12 to -14 dB a code lifts the band's energy by a
few percent, so energy cannot tell a lone code from one inside the peer's frame in either direction: 2z (a true ACK
dropped by chance at -14 dB) is the same limit from the other side. A fix needs evidence other than band energy (a
located preamble of the peer's frame overlapping the code, or the code's correlation shape), a design step of its own.

## Yr's residual exposures (analysed 22:45)

- **The ends disagree on the path.** The responder's test is broad (its command, the rung last heard, its fade listen
  armed), so it goes silent early; the initiator's is its own keyed rung. Responder silent while the initiator keys
  coherent: the initiator seizes on base windows and is heard; no exposure. Initiator on a robust fallback while the
  responder still reads coherent: both seize on short windows, base behaviour, for at most the two silent windows that
  arm the responder's fade listen; then the responder goes silent.
- **Liveness.** The initiator always seizes, so two silent ends cannot arise. A responder whose caller has gone listens
  for the larger of the hold and `no_progress_s` (floored at 900 s) plus one window, then leaves.
- **Teardown** keeps its own retry rule at both ends (ARDOP's DISCONNECT/END), so a responder-initiated DISCONNECT can
  still meet the initiator's seizure; P6's one overlap was teardown (the initiator's own DISCONNECT retry against a
  late ACK).
- **A late answer.** Under Y1x the keying end re-keys once the answer-start bound passes; an answering end whose decode
  lags more than the margin (10 s after a robust key-down) keys into that re-key. On the rigs the robust answer's lag
  reached 4.4 s; a Pi's lag is the real-time budget's (4c), and the margin is the parameter that trades it.
- **False decodes** (the false detected ACK above) are outside any timer's reach.

## Yr as built (v3, 22:55) and what P6 found on the way

- **P6 for Yr v1 fired** on delivery: 390 of 416 completed (base and Y1e 416); no overlap at all; end-time geomean
  1.024, `static+12-loss0.2` 1.000 (the coherent cost gone), `static-15-robust` 0.927. All 26 failures were the
  -18 dB fades at 370 B: after the lift the caller alternated a rung-7 poll and rung-8 DATA from its fallback walk; the
  responder heard every poll and answered, and each answer reset its silence run, so its fade listen was never armed when
  the rung-8 DATA came (traced on seed 1). Base escapes this only because its responder keys its own fallback.
- **Yr v1 also fell short of Y1e on the -13 dB fade** (6 of 8 moved data, mean 780.6 s) because a responder that judges
  the path from its command alone stays on base rules while the caller has already fallen to robust; v2 also counts
  the rung last heard and the silence-armed listen (8 of 8, mean 738.5 s against base 756.7).
- **v3**: under Y the answering end listens on every robust rung while it answers on the robust path (D3's own rule: the
  receiver never guesses how far the peer walked); the path test reads the silence-armed listen, not the widened one,
  so the answering end can leave Y when the path recovers. Seed 1 now completes (774.2 s); the -13 dB fade and the
  coherent stream seed unchanged. P1b, P4, P5 and P6 re-run on v3 (`361d730a`, arm `94bb4446`).

**Its first cause (23:00).** The chain starts one window earlier: B's window over A's 3-frame rung-7 train resolved on
`announced_end` (B heard frames 1-2, computed the train's end from its announced length) about 2.4 s before A's train
actually ended (A keyed 186.4-246.5 s; B keyed its KEEPALIVE at 244.1 s). So B keyed into the tail of A's train, A's
next window opened inside B's 42.8 s frame, the band check's floor became B's signal, and A accepted a false detected
ACK and keyed into B. Two `main` defects in one chain: the announced end estimated short on a robust train, and the
band check's floor taken from a window that opened inside the peer's key-down. Both are `stack-sim` (lockstep,
reproducible on `f558beb5`, `mpmm11` seed 3) and both are outside the silent-turn design.

**Yr v4 (23:07).** P6 on v3 still fired on delivery: 406 of 416 (all ten the 1200 s -18 dB fade), end-time geomean
1.063. Traced (seed 1, 370 B): v3 gated the initiator's Y rules on its own keyed rung, so its first robust windows kept
base's ~100 s price, its blind walk reached rung 5 too late, and its 900 s hold expired at 910.9 s (no progress since
7.4 s) where Y1's faster walk got frames through on rung 5. The initiator's Y rules (the answer-start window, no rule-R
withdrawal, the poll) cost nothing on a coherent path, so v4 keeps them on any path; only the responder's silence is
path-dependent. On the traced cases v4: the -13 dB fade 8 of 8 moving data (mean 762.1 s, base 756.7, Y1e 750.5); the
coherent stream seed 155.4 s (base 151.8, Y1e 365.0); the -18 dB stream seed 792.8 s; the 1200 s fade seed 1413.2 s
(Y1 1762.8, v3 undelivered). P3 as on Y1e (only the mirror-release comparison, 780.5 against 753.2 s). P1b, P4, P5
and P6 re-run on v4 (`0f874b56`, arm `fb086500`).

**Yr v5 (23:35).** P6 on v4: 414 of 416 completed, no overlap, end-time geomean 1.064 (Y1e 1.005), the cost on 0 dB
cells (`h6-static0` 1.379, `fade+6-to-0@8s` 1.374). Traced on `h6-static0` s16: delivery identical (the initiator done
at 185.3 s on both arms), the responder's LINGER running 85.6 s windows against 27.1 s, because v3's full robust listen
also priced its ceilings at the worst robust frame. v5 keeps that listen out of the window price (it widens what the
answering end decodes, not how long it waits), and takes the answer-start window's mode 3: cap every keying-end window
at the bound, teardown included, and raise it to the bound only after a robust key-down (mode 2's floor on coherent
windows cost cadence where base's ~3 s windows were safe). Screened on the traced seeds, v5 equals base on both
coherent stream seeds (295.3 and 155.4 s, base 295.3 and 151.8), completes the -18 dB and 1200 s fade seeds (791.7 and
1412.1 s) and moves data through the -13 dB fade on 8 of 8 (mean 762.1 s, base 756.7); Y1 with mode 3 costs 3.6x on the
coherent stream seed (543.1 s), so the responder's path gate stays. P1b, P5, P4 and P6 re-run on v5 (`839cc23b`, arm
`9ae7e026`); the legs started on v3/v4 are set aside unread (`*_void`).

**Yr v6 (23:55): P6 holds.** P6 on v5: 414 of 416, geomean 0.992, no overlap; the two failures the 1200 s fade at seed
10, traced: the responder answered a rung-6 DATA at -18 dB with a rung-3 KEEPALIVE (its reply rung a stale coherent
command), the ack was lost, and the caller's 900 s hold ran out with the stream moving. v6: on the robust path the
answering end's control answers ride robust control, as recovery traffic does on `main` (M7). **P6 on v6: 416 of 416
completed, no run overlapping, end-time geomean 0.997 against base, worst scenario 1.035** (`fade+6-to--18@10s` for
600 s); Y1e 416 of 416 with one overlap and geomean 1.005; Y2e 16 overlaps. P3 on v6 as before (the mirror-release
comparison alone, 786.4 against 777.7 s). On the traced seeds v6: the -13 dB fade 8 of 8 (mean 721.6 s, base 756.7),
the 1200 s fade seed 10 1431.9 s (base 1408.3). P1b and P5/P4 re-run on v6 (`d959f666`, arm `6065d0cb`).

**The announced end, narrowed (00:12).** Reproduced in lockstep with every window dumped (`f558beb5`, `mpmm11` s3, no
station arguments: the same 24.05 s overlap at 263.02 s, 26.9 bps). B's window (`B_win_4`) resolved on `announced_end`
at 61.27 s; A's 59.96 s train began 3.7 s into that window (A answered B's previous key-down 3.7 s late) and so ended
at about 63.7 s. Both of the window's crawl hits report the train starting at 1.14 s, which is the expected reply start
(`est` 1.151 s, the turnaround estimate), not the measured one; `_decoded_burst_end_elapsed` adds the train's preamble,
announced blocks and tail to that start, so the end came out about 2.5 s early. Hypothesis, not yet confirmed: 4j's
defect class (a decode timed from the declared turnaround rather than the measured reply start) on a robust train.
The replay that would confirm it needs the window's link snapshot, which the dump did not write (`B_win_4.pkl`
missing: the station's snapshot step failed silently for this window, a defect in the instrument itself).

**P1b on v6 fired by its letter (00:20), and the cause is the same `main` defect.** Cell -12.5 dB s1 B:6:0 (14.9 s,
0.844x): after the transfer the caller polled with idle rung-5 KEEPALIVEs; the responder heard each and answered at
482.0 s, about 1.0 s before the caller's poll ended (483.0 s). Its window record: a crawl hit at 4.28 s, the decode's
span from -0.43 s and the decoder's preamble 0.50 s into it, so the frame's start read 0.07 s where the caller began
keying 1.4 s into the window; the hold anchored on that start ended 1.1 s early. The caller's receiver opened after the
answer's preamble had begun, never located it, heard nothing, and re-keyed at its answer-start bound into the answer
(a 46 s rung-6 robust KEEPALIVE under v6). On base the same early answer is harmless only because the caller's long
window outlasts it. The `mpmm11` s3 chain (base) is the same defect: the start read 1.14 s against a true 3.7 s.
**So the robust acquisition reports a preamble start 1.1-2.5 s early while still decoding the frame, and every
"answer at the frame's end" built on it keys into the peer's tail.** It is a defect on `main` (base's false detected
ACK), it is upstream of any silent-turn design, and a short keying-end window (Y1x / mode 3) turns it into a collision
instead of a delay. Its trace needs the window's link snapshot, which the dump failed to write.

## Retraction (00:30): the "early robust end" was my instrument

Three paragraphs above ("Its first cause", "The announced end, narrowed", and the cause given for P1b's v6 fire)
rest on `timeline.py`, which aligns the two stations' logs through each station's own wall clock. In lockstep
stack-sim those clocks are not the medium's, and they differed by seconds. **The medium's key-down log is the
authority and it contradicts all three:**

- **The robust acquisition is right.** Offline, on the reproduction's dumped audio of B's window (`B_win_4`), the
  rung-7 decoder puts A's train preamble at 1.145 s (metric 0.89) and decodes all three blocks; a synthetic rung-5/7
  frame at 0, 1.83 and 3.70 s reads back at +0.20 s each (the waveform's lead silence). So A's train ended about 60.9 s
  into B's window and B resolved after it (61.27 s): B did not key into A's tail. The false detected ACK stands as
  found, its cause as stated in "read from the code": A's window opened just before B's 42.8 s KEEPALIVE, so the band
  check's floor, measured over the window's audio before the code, was B's frame.
- **P1b's fire on v6 is v6's own.** Medium times: A's rung-5 poll 398.89-416.84 s; B's answer 417.62-463.60 s (0.78 s
  after A's key-up, correctly); A's next poll 463.25 s (0.35 s before B's answer ended) and B's answer 481.98-527.96 s;
  A re-keyed 513.05 s, 31.85 s after its key-up, mid-answer. v6 forced B's control answers onto robust control, which
  put them on rung 6 (46 s), a rung A was not listening for; A heard nothing and its answer-start window expired.
- The bench sessions (s359, s361, s362) were read on real machines' NTP clocks and are not affected; the lockstep
  traces of base's s359 lock (P1 A:5:0) were read with the same tool and should be re-read from the medium log before
  they are quoted.

**Yr v7 (00:37).** The one P1b fire on v6 (B:6:0) traced on the medium's log: v6's robust answers went out on rung-6
robust control, which the caller decodes only in a window that expects control. v7: after the keying end's own
control-only key-down (a poll, an idle KEEPALIVE) its window expects control. B:6:0 on v7 in lockstep: no overlap,
bit-exact, 19.5 bps (base 19.9, v6 16.8); the caller keyed at 463.95 s, after B's rung-6 answer ended (463.60 s). Protosim
cannot see the difference (it does not model a window's decode plan): every traced case and P3 equal v6. P1b (v7 arm
only; base reused), P5 and P4 re-run on v7 (`908f67bc`, arm `158ab8ec`); P1b on v6 runs to its end for the record.

**v7 results and v8 (01:45).** P5 holds on v7 (real time, 4 of 4 valid, bit-exact, no overlap, 18.6-20.3 bps). P6 holds
on v7 (416 of 416, no overlap, geomean 0.993). **P4 fires on v7**: 33 of 33 delivered and none overlapping, geomean
1.000, but only one pair decision-identical and two cells under the bar (`mpg10` s1 0.504x, `mpg5` s2 0.879x). Traced
on `mpg10` s1: the responder's second reply went out on the anchor (rung 3) where base keyed rung 13, because the path
test read "the rung last heard" from any frame and the session's CONNECT rides robust rung 7, so a coherent session was
read as robust and v6's robust answers applied. v8 reads the rung the peer last keyed **DATA** on (control rides robust
tiers whatever the path; D4 (b)'s own definition). Traced cases and P3 unchanged on v8; P4 and P6 re-run on v8
(`a2ccf4f5`, arm `ce894f12`, Mac mini). P1b on v7 continues (on the deep cells the data rung is robust, so v7 and v8
read the path alike there).

**v9 (01:50).** P1b on v7 fired once in its first 20 pairs: -12.5 dB s2 B:6:0 (4.4 s, 0.695x), traced on the medium log:
after a 60 s DATA train the caller's window expected no control, the answering end's answer was a 51.8 s rung-6 robust
control KEEPALIVE (with a CW ID), and the caller's answer-start window expired inside it. v9: the caller's window expects
control after any robust key-down as well as after a control-only one. Traced cases unchanged (-13 dB fade mean 734.0 s).
P1b (v9 arm, base reused), P4 and P6 run on v9 (`f90f93a2`, arm `441aeb79`); v7's 24 finished P1b runs are kept in
`st_p1b_v7partial`, the v8 P4 run (22 of 66, decision-identical but `wgnm2` 1.073) stopped.

**v9 and v10 (02:27).** P4 on v9: 33 of 33 delivered, none overlapping, 28 identical, geomean 1.005, but `mpg5` s1 0.938x
fires the 0.95 bar by its letter; traced on the medium log: on a coherent fading cell the caller missed an answer and the
answer-start cap re-keyed it 8.7 s sooner than base, after which the fading draws diverged and delivery landed 7.6 s
later. v10 keeps the initiator on `main`'s rules on a healthy coherent path: its Y rules apply once it keys a robust
rung or its fade-fallback listen is armed by silence (the walk's pace in a fade kept). **v10: P4 holds** (33 of 33, none
overlapping, 29 identical, geomean 1.007, minimum 1.000: `wgnm2` 1.075x on all three seeds, `mpg5` s3 1.013x); **P6
holds** (416 of 416, no overlap, geomean 1.002); P3 as before (the mirror-release comparison alone fires by its letter);
the traced cases equal or better (the coherent stream seed now equal to base, 151.8 s). P1b (v10 arm) and P5 run on
v10 (`e25f9d96`, arm `897ba7ca`).

**The residual (02:45).** P1b on v9 (40 pairs, base reused): geomean 1.053, minimum 0.980, one cell overlapping where base
had eight: -13.5 dB s2 A:3:0 (12.8 s; base 17.9 s on the same cell). On the medium's log and A's record: after A's 43 s
DATA, B keyed a full 17.95 s rung-5 KEEPALIVE (its full report was due, `dack full_due`) 0.62 s after A's key-up, and A's
window resolved 6.07 s in on a detected ACK from a scheduled shape decode, whose code began about 1.3 s in, at the
expected reply start (`est` 1.254 s): a code read at the start of B's robust frame, on time, at -13.5 dB, where the
band check's energy cannot tell it from a lone code. The false-detected-ACK fix does not reach it (its lateness bound
passes an on-time code, its crawl change does not apply): with both merged (`b13662f4`) the cell overlaps the same
12.4 s. **Proposed next step (not built): a non-energy discriminator** -- after a candidate detected ACK, the robust
payload presence over the next second or two (`SplitBaudLink.payload_presence`, D4 (a)'s tone-share z: frames 65-207,
noise -1.2..1.1 on the bench dumps); a true detected ACK is followed by silence, B's frame by its payload. Cost: that
second of waiting on every detected ACK at depth, or only on the robust path.
