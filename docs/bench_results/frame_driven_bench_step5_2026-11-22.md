# The frame-driven receiver, step 5, on the bench: strong path holds, a weak robust path loses its replies (2026-11-22 night)

> Superseded in part 2026-11-23: its stack-sim verdicts counted runs with late blocks, which the protocol voids; re-read in [`frame_driven_validity_2026-11-23.md`](frame_driven_validity_2026-11-23.md).

Dated record; not edited after the fact. Evidence class `RF-bench`: IC-7300 (Mac mini) and FTX-1F (bench-b, on its
battery) into dummy loads, coupled across the bench. Build `rx/frame-driven-step5` @ `51f6e09` at both ends (the
Mac mini's tree `efd6074` is the same tree); the controls on `main` @ `2f6fc66` at both ends. Falsifiers 1, 2 and 4
of [`prd_frame_driven_receiver_2026-11-22.md`](../reference/prd_frame_driven_receiver_2026-11-22.md) §5, written
before the build, read as [`frame_driven_bench_2026-11-22.md`](frame_driven_bench_2026-11-22.md) reads them (decode
lag = `turn_timing.burst_end_to_resolve_s` of each window that heard a frame). Drivers and scorer:
`~/fractor-bench-data/2026-11-22_bench/` (`fd_bench_s5.zsh`, `leg.sh`, `fd/fd_bench_score.py`).

## Leg A: the strong path (50.535 MHz, IC-7300 35 W, FTX-1F 5 W, 20 kB, s262–s267, three each way)

| | step 5 (s262–s267) |
|---|---|
| delivered bit-exact | 6 of 6 |
| connected on the first CONNECT | 6 of 6 |
| opening, first CONNECT → DATA (median) | 5.0 s (4.9–5.2 s) |
| opening, initiator start → DATA (median) | 39.6 s |
| coherent decode lag, median / p95 / max | 0.02 / 0.12 / 0.22 s (30 windows) |
| windows searching their own key-down; overlaps > 1 s | none; none |

Falsifiers 1 (coherent), 2 (read from the first CONNECT) and 4 hold, as they did on step 4 (s252–s261).

## Leg B: a weak path for the robust family (28.580 MHz, IC-7300 ~2 W, FTX-1F ~1 W, 3 kB, cap 1500 s)

Falsifier 1's robust clause had never been flown. At these powers the coupling still read about +13 dB@4k, so both
receivers were attenuated (IC-7300 ATT 20 dB and preamp off, FTX-1F ATT 12 dB and preamp off; restored after).
Tones then read about −7 dB@4k IC→FTX and −12 dB@4k FTX→IC. The stations' own estimates in session: forward
(IC→FTX) −7…−10 dB@4k, reverse (FTX→IC) −9.5…−12.4 dB@4k.

| session | build | initiator | delivered | key-downs | the initiator's in-session windows that heard a reply |
|---|---|---|---|---|---|
| s268 | step 5 | FTX-1F | 3072 B bit-exact | 7 | (replies on the −7 dB path) |
| s269 | step 5 | IC-7300 | **0 B** (cap) | 16 | 2 of 13 |
| s270 | step 5 | FTX-1F | 3072 B bit-exact | 9 | (replies on the −7 dB path) |
| s271 | step 5 | IC-7300 | **0 B** | 11 | 0 of 8 |
| s272 | main | IC-7300 | 3072 B bit-exact, 302 s | 9 | 7 of 7 |
| s273 | main | IC-7300 | 3072 B bit-exact, 639 s, 6 retransmits | 9 | 4 of 7 |

The controls s272 and s273 were added after s269 and s271 failed, to attribute the loss; they fly the same
direction, drive and attenuation. On the IC-initiated path main delivered 2 of 2 and step 5 0 of 2.

- **Where it was lost.** In s269 and s271 the responder decoded every DATA frame (rung 9 at −8.3…−10.3, rung 7 at
  −6.9…−7.6 dB@4k) and answered each; the initiator heard almost none of the answers, so it never advanced and the
  responder delivered nothing. The answers were full rung-7 KEEPALIVEs (25.6 s), rung-3 detected ACKs (4.5 s) and
  rung-5 frames. Main's initiator heard the same reply kinds at −9.5…−11.4 dB@4k.
- **The detected ACK was there.** s269's fourth reply window (dumped, 71.9 s) holds the responder's detected ACK:
  the link's detector alone finds it (code 0) over the whole dump and over the first 6 s, on both trees' code. The
  live step-5 window ran to its ceiling without reporting it.
- **The first KEEPALIVE.** s269's third window (37.5 s) holds the whole 25.6 s rung-7 frame (an energy rise from
  1.0 to 26.5 s); the station's two crawl-detect decodes of it failed live, and an ungated whole-window decode
  offline fails on both trees too. Main's s272 heard the same frame at −9.7 dB@4k.
- **What step 5 did not change.** `fae6ba1..51f6e09` touches only the coherent detection (the late-reply skip, the
  grey-zone check, the half preamble); the robust in-session path is the frame-driven rewrite's own (steps 1–4). No
  earlier bench session flew it: every frame of s252–s267 stayed coherent.
- **The design's stated limit.** The frame-driven loop decodes nothing at the ceiling (PRD §4: "a frame no detector
  saw and no session expected is not heard"). Main's window decodes its audio whatever detected it. On this path
  the reply is heard only if its expected span, a reply shape's span or a crawl detection holds it whole.

### The falsifiers on leg B

- **Falsifier 1, robust:** over the four step-5 sessions, median 0.30 s, p95 1.91 s, max 29.6 s (43 windows):
  holds as written; over the two that delivered (s268, s270) p95 2.02 s: fires. Main's s272–s273: median 0.29 s,
  p95 0.54 s. The bar reads only the windows that heard a frame, so it is blind to the windows lost here.
- **Falsifier 2** fires on every arm here, main included (0 of 6 sessions connected on the first CONNECT): a coherent
  CONNECT does not close at −7…−12 dB@4k and robust establishment takes over (22.8–26.7 s from the first CONNECT,
  104 s in s271). The falsifier was written for the strong path.
- **Falsifier 4** fires on s269 (a 23.5 s overlap) and s271 (4.6 s): the initiator, hearing no answer, keyed its
  retries into the responder's answers. Main's s272–s273: no overlap over 1 s.

## The cause

The station passes the receiver `reply_at_s = sess.turnaround_s`, the session's turnaround: the slower of the two
ends' declared p90 reply latencies (A5, `--declare-turnaround`, default on). It bounds when a reply starts; it does
not predict it. The frame-driven loop opened every expected and reply-shape span at `reply_at_s −
EXPECTED_LEAD_S` (1.0 s). The pair declared 2.55 s on this path (the FTX-1F station's 200-reply history has a p90 of
1.93 s; the IC-7300's 1.12 s) and the replies began 0.5–1.2 s into the window (main measured 0.86–0.91 s in s272,
step 5 0.50 s in s269's CONNECT_ACK window). So each span opened at 1.55 s and cut the reply's opening: a robust
frame's preamble, a detected ACK's first 1.5 s. A detected ACK has no preamble, so no detector stands in for it.
On the strong path the coherent replies are confirmed by the coherent detection and decoded on spans of their own;
that this is why leg A never showed it is an inference, not traced.

- **Stack-sim cannot see it.** Its stations start with empty histories and declare 0.5 s, where the span's opening
  was already clamped to 0. The unseeded stack-sim run at −8 / −10.5 dB@4k (`S_legB_s1`, step 5) heard its replies:
  it predicted 0.5 s, and they came at 0.25–0.34 s.
- **The fix** (`rx/frame-driven-step6` @ `4e9f83e`, defect fix, not gated): the spans open at the window's opening,
  our own key-up; `reply_at_s` still times their ends, and the late-reply skip reads the expected slot from the
  entry. A new test keys a detected ACK 0.6 s into a window that declared 2.55 s: it fails on `51f6e09` (0 heard, the
  window to its ceiling) and passes on `4e9f83e` (Pi 5). In stack-sim at the default 0.5 s it changes nothing.

## What this does not show yet

Two sessions a build on one path, and no flight of the fix: the bench is owed a re-fly of leg B on step 6. A wall-clock-sim reproduction (`fd/repro_legB.py`)
failed both trees identically at −7/−8…−11 dB@4k (0 B, three seeds), so that harness cannot separate them there.
Stack-sim with both stations' histories seeded from the FTX-1F station's file (`fd/legB_seeded.zsh`, Mac mini),
hypothesis written before the run: step 5 loses its replies there and main does not. It failed as written. The pair
declared 1.64 s, not the bench's 2.55 s; the spans opened at 0.64 s, the replies began 0.14–0.50 s in (cut by
0.1–0.5 s, against 0.6–1.0 s on the bench), and step 5 heard every reply (`S_legBt_s1`: 3072 B bit-exact, 631.6 s;
unseeded `S_legB_s1` 623.4 s). So a cut of up to 0.5 s costs nothing there. The history scaled ×1.555 makes the pair
declare about the bench's value (`fd/legB_seeded2.zsh`), with its own hypothesis written first: step 5 loses its
replies and delivers late or not at all, step 6 and main deliver; wrong if step 5 delivers in about their time, or
if step 6 or main lose replies step 5 does not. It holds (`stack-sim`, Mac mini, −8 / −10.5 dB@4k, 3 kB, seed 1):

| arm, declared turnaround 2.54 s | delivered | span | key-downs | in-session reply windows that heard |
|---|---|---|---|---|
| step 5, `51f6e09` | bit-exact | 1402.2 s | 36 | 8 of 16 (one detected ACK) |
| step 6, `4e9f83e` | bit-exact | 638.3 s | 21 | 8 of 8 (four detected ACKs) |
| main, `2f6fc66` | bit-exact | 648.1 s | 21 | |

Step 5 heard every full KEEPALIVE (the crawl detection and the robust decode tolerate the cut here) and lost the
detected ACKs, which have no preamble for any detector; the bench lost both. At the declared 1.64 s the same cell
ran 631.6 s (step 5) and 647.5 s (main). One seed: a ratio near 2.2× at one operating point, not a sweep. The
blast radius of `4e9f83e` against main: 1867 passed, 2 skipped, 15 xfailed (bench-b, 11.5 min), step 5's 1866
and the new test.

## Session end

Receivers restored (IC-7300 ATT 0, preamp 1; FTX-1F ATT 0, preamp 10, read back), both rigs parked at 28.580 MHz
with PTT 0 and powered off over CAT (`set_powerstat 0`, no CAT answer after). The FTX-1F battery read 12.67 V
through the night and 12.60 V at power-off. Both bench trees were left on `main` @ `2f6fc66`.
