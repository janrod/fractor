# The frame-driven receiver behind real time: three defects fixed, two traces named (2026-11-23 night, phase B1)

Dated record; not edited after the fact. Evidence class `stack-sim` (the runs named, laptop and bench-b, matched
power), `sim` (the replays and tests) and `RF-bench` (the logs of s274–s279, §5). Plan: [`frame_driven_completion_plan_2026-11-23.md`](../reference/frame_driven_completion_plan_2026-11-23.md)
phase B1; audit close-out §14 of [`rx_frame_driven_audit_2026-11-22.md`](../reference/rx_frame_driven_audit_2026-11-22.md).
Data `results/stacksim/fd_fixcheck_2026-11-23/`, `fd_rxcpu2_2026-11-23/`, `fd_prio_2026-11-23/` (untracked).

## 1. The miss: a confirmed KEEPALIVE never decoded (mpg10 s3, A_win_6)

The differential harness found a window where the live receiver heard nothing and the ungated reference heard B's
KEEPALIVE. An offline replay that advances the clock one poll per read (unlimited CPU) heard it too, so the replay
gained a wall-clock mode (`scripts/fd_replay.py --realtime 1.0`: the dumped audio plays on the wall clock and each read
returns everything the clock has reached, as the live capture does). Known-good first: A_win_7 replays to its live
KEEPALIVE (8.7 s against live 9.2 s). In wall-clock mode A_win_6 misses as live did (stop 73.2 s, live 74.4 s).

The trace: the window schedules a decode at every reply shape's end (12 of them, 1.3 to 58 s), each over the span from
the window's opening, each 2.2-8.6 s of CPU on this channel (a full multi-rung first-slot decode; the cost grows with
the span). Behind real time all of them were due at once and ran in due order. The KEEPALIVE's preamble was confirmed
at 25.2 s (rho 0.957) and its decode queued; six stale shape decodes due earlier (about 45 s of CPU) ran first, then a
crawl candidate's (a robust detection at 22.0 s whose assumed 45.6 s frame held the window open to 67.8 s), and the
arena overflowed at 74 s with the KEEPALIVE never decoded.

**Fix (`a2976b0`):** among due entries, a decode of a frame the detector confirmed (first, burst, grow, kcheck) runs
before a speculative one, then by due time. With CPU to spare the two are rarely due in one poll. The wall-clock replay
now hears the KEEPALIVE at 29.6 s. Test: a window whose every speculative decode costs 3 s of clock hears a late frame
0.11 s after it ends; the same window in plain due order 6.3 s after (the control, asserted).

One diagnostic session on the fix (laptop, dumps on, same seed): delivered bit-exact at 934 bps, no late blocks;
the same seed before it 209, 321 and 384 bps, main 559 and 902 (`fd_rxcpu2`, `fd_fixcheck`). Station A's receive CPU
25.6 s against 131-258 s. One run on a seed that swings with timing: a diagnostic, not a verdict (phase C reads it).

## 2. Beneath it: silent windows overrun their ceilings on speculative decodes

| measured | value |
|---|---|
| candidate windows silent and more than 10 s past their ceiling (valid runs only) | on five cells (mpg10 s3, mpg5 s5, wgn0 s4, wgnm2 s2, mpg15 s8); a 3.1 s ceiling ran to 64 s |
| mpg10 s3 station A (`fd_rxcpu2`): receive CPU, of it span decodes | 258 s, 239 s; 52 failed span decodes, 41 of them reply shapes; main on the seed 55.7 s |
| reply-shape decodes over 63 candidate runs (1108 windows) | 556 heard, 733 failed; first to hear in 118 windows |

Main gates its probes on evidence (a co-channel line, a CFAR onset, a latched carrier) and never starts one with less
than 5 s of arena left (`PROBE_HEADROOM_S`, after a 20 s probe crashed a station in 2026-10). The frame-driven PRD
decodes expected frames ungated, by design (under fading no preamble threshold separates decodable bursts from noise),
so the cost of a silent fading window is the number of shape ends times a decode's base cost. That is the plan's B3,
for a PRD; not changed here.

## 3. Reply-shape decodes after a hit: re-reads, with one rescue to keep

After a hit the loop drops the expectations inside the heard burst (`holds is False and b_lo <= lo`). Since 2026-11-22
every speculative span opens at the window's opening (lo = 0), so nothing matches: in 144 of 826 windows with a hit,
394 shape decodes ran after the first hit, every one of them a hit again. A first fix (drop every expectation once the
reply is heard) was built and withdrawn before commit: its own tests showed a rescue. Behind real time the detector
confirmed a later frame of a 4-frame burst (start 3.34 s) and missed frame 1; the shape decode over [0, 2.74] found
frame 1 and the burst decode, re-anchored at 0.44 s, heard all four, where that fix heard 1 of 4.

**Measured, then fixed.** Replayed with unlimited CPU (`sim`, the nine dumped windows of the list already on the Mac
mini; each replay heard its live frames), every speculative decode after the first hit re-read the heard frame: 29 of
29, no rescue, every first hit starting 0.50-2.17 s into its window. A speculative span finds the earliest whole frame
in it, so one with no room for a whole frame before the heard frame's start can only re-read it: the rule now drops
those (room against the plan's shortest coherent frame) and keeps the rest, which is the old rule `b_lo <= lo`
generalized to spans that open earlier. Test: an 8-frame burst heard from the reply's start runs no window-opening
first-slot decode after its first hit (the cleanup as it was re-reads, the control, asserted); the stalled-read test
keeps the rescue. One more change rode with it: with fewer decodes a poll fell inside the held burst after its decode,
and a trigger there paid a PN confirmation; a burst decoded and held to its end now counts as followed, as the
followed-burst rule intends.

The same trace raised a risk for fix 1: a confirmed later frame carrying the handoff now decodes before a speculative
span holding a missed frame 1, and would resolve the window on frame 2 alone. Probed (a 2-frame burst, frame 1's
confirmation blinded, no stall and a 10 s stall): both orders heard 2 of 2, because frame 2's confirmation was covered
by frame 1's expected decode. Probed, not ruled out.

## 4. The overflow path (audit row 1.2)

Writing 1.2's test found two defects against the owner's 2026-10-21 GO ("keep what fits, decode it, resolve
`overflow`"): a read crossing the ceiling and the arena at once raised (`exceeded max_span_s before the ceiling`),
because the ceiling was judged by the loop's look at the clock before the read; and an overflow past the ceiling
resolved at once, so a backlog's frames were never decoded. The loop reads nothing while it decodes, so a backlog
follows every long decode: on a Pi 4 an 8.6 s mpg10 decode would be about 35 s, and at an 8 s ceiling the arena holds 27 s.
**Fix:** "before the ceiling" by the capture's clock after the read (a backend handing back more audio than time passed
still raises); past it, what fits is kept, detected and decoded, and the window resolves `overflow` with what was heard.
Test: a 4-frame burst then a 30 s stall against an 8 s ceiling is heard whole (the old code raised); a 10 s stall
against a 30 s ceiling too.

## 5. F4's s275 overlap: a mechanism named, the cause not (`RF-bench` logs of 2026-11-23 morning)

Key-down intervals from both stations' `rx` records (each window's previous key-down and key-up on its monotonic
clock, mapped to the wall clock through the window's opening): s275 overlaps twice, 6.91 s and 12.08 s; s274, s276,
s277, s278 (step 5) and s279 (main) not at all. The 12.08 s one: the initiator keyed a 43.1 s rung-14 resend 85.8 s
into the responder's 108.3 s window; the responder's crawl detector fired 3 times in that window and all 3 decodes
failed; a failed decode releases the timer, so the window closed at its ceiling plus rule 5's 8.4 s look, and the
responder's recovery KEEPALIVE (rung 5) keyed 31 s into the resend. The 6.91 s one is the mirror: the responder's
KEEPALIVE began 42 s into the initiator's 48.9 s burst. The responder's window audio was not dumped (no dump on either
machine), so why the three decodes failed is unknown; one possibility, untested, is that the detections named a
shorter candidate than the 43 s frame, so their computed ends came before its end. Main held a ceiling while the
carrier was up (audit 3.3); the frame-driven receiver holds only for a pending detection. The incumbents' busy signal
is energy or decoder sync (Mercury's `peer_is_transmitting`, [`prior_art_arq.md`](../reference/prior_art_arq.md)), the
baseline of H-overlap's decoder-sync defer (owner 2026-10-25). A change there is a design, for a PRD; to reproduce it,
a stack-sim deep cell with dumps on.

## 6. The remaining B1 traces

**mpp15 s2's window held 0.9 s (10b):** named. Replayed (unlimited CPU) it resolves 0.13 s after the burst's end (off-air estimate 14.97 s, right); live, the resolving decode was one decode of all 27 frames, dispatched at 14.92 s, about 0.9 s of CPU. Decode cost, not the schedule; decoding each frame as it lands would end within a frame of the burst's end (a design option, not built).

**mpg10 s1's lost burst-tail frame:** stays as its record left it (not reproduced, no dump; per-frame loss 4.2% against main's 3.7%). A
hypothesis, untested: a shape re-hit after the burst's first hit (section 3, now dropped) replaced the window's last
decode with a one-slot result and scheduled the burst's decode again.
