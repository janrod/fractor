# A robust window probes for the anchor's control frame (2026-11-11)

Dated record; not edited after the fact. A defect fix, ungated (`CLAUDE.md`, "Design discipline"), found while
starting the owner's GO on rules 1, 2 and the bounded acquisition (DECISIONS 2026-11-11).

## Why

The 8.7 s decode that stalled campaign 13's −2 dB seed-2 close (`coherent_skip_2026-11-11.md`) was read there as a
search-width problem: 190 s of audio, acquisition linear in its length. The medium log says otherwise. A keyed its
rung-3 DISCONNECT (2.3 s, the anchor, M7) 0.36 s into B's window, then three more copies at 35, 86 and 124 s. Each of
the first three decodes alone from a 4 s span (`sim`, a replay of `m2_s2_L/B_slow_1.npy`). The window ran 190 s
because nothing decoded at the first copy's end.

Replayed through the station's construction (`station.build()`, its receiver arguments, layer and reply probes on, B
commanding rung 8, `stack-sim`'s audio): the energy tracker latched on the DISCONNECT at 0.4 s and never dropped. A
latched carrier suppresses the reply-shape probes, and the probe at a burst's first frame ran only when the
commanded rung is coherent. So no probe ran, and the window waited 181 s for its stuck-carrier bound, then spent
21.8 s of CPU decoding four passes over the whole buffer.

## The fix (under `FRACTOR_REPLY_PROBES=1`, which the turn layer's rule 3 makes the rule)

1. On a robust receive rung, the first-frame probe is armed at the shortest coherent plan rung's one-frame
   key-down (the anchor's control frame). It fires once at the latched burst's start + that length + the tail
   guard. While a robust detection is scheduled, its result is discarded as before, so a robust train is still
   decided by its own decode.
2. `AdaptiveLink.reply_shapes_s(robust=True)` lists the plan's coherent rungs' one-frame key-downs, so a tracker
   that never latches probes there too. Rule 3's control window (`control_reply_shapes_s`, `robust=False`) is
   unchanged.

## Result (`sim` replay and unit tests)

| case | before | after |
|---|---|---|
| B's window 11, replayed | ceiling 181.2 s, nothing heard, 21.8 s decode | DISCONNECT at 2.7 s, one probe, 0.06 s decode |
| robust window, tracker blind, anchor DISCONNECT at −2 dB@4k | 13.6 s (the rung-8 frame's shape) | its end + guard |
| robust window, tracker stuck | the 60 s ceiling | its end + guard |

Tests: `test_anchor_control_on_a_robust_window_ends_at_its_end_with_reply_probes[blind|stuck]`,
`test_a_robust_windows_reply_shapes_include_the_anchors_control_frame`.

## What it changes in the plan

The bounded acquisition was motivated by this window, and this window needed a probe, not a bound. Bounding the
search remains a CPU question (the Pi), measured on the ceiling decodes that remain once the probes are complete. It
is not the root of the slow closes. Unflown on stack-sim.

## Same day: the latch was dead samples, and the audit behind it

An audit of every receive window in campaigns 13 and 14 against the medium's key-downs (`stack-sim` logs, no new
runs) put 27–187 s of waiting per session into windows that resolved more than 5 s after the peer's key-down ended.
Four classes, each seen in several cells:

| class | example | what it was |
|---|---|---|
| a window holding a detected ACK or ACK resolves 28–40 s late | c14 `m2_s2` A n=12: ACK at 0.6 s, resolved at 34.56 s against a 19.2 s ceiling | the tracker latched on dead samples (below) and held the ceiling off |
| a CONNECTING window runs 15 s past its 3.1 s ceiling | c13 `m6_s1` A n=1 and n=3, 18.2 s, nothing on the air | the same |
| the robust window above, 190 s | c13 `m2_s2` B n=11 | the same, then no probe for the anchor frame |
| a linger window hears a 6 s key-down and decodes nothing | every cell's last windows | the peer's closing CW ID during the designed linger; not a defect |

Every slow window's capture began with 80–150 ms of exact zeros; the window that resolved on time (c13 `m6_s1` A
n=2) had none. The medium mutes a keyed station's own receive (half duplex), and a window opens the instant PTT drops.
A real rig's receive audio is also silent through its TX-to-RX switch. The tracker seeded its floor from that first
poll, half zeros and half noise (0.035 against the band's 0.077), so the next poll's noise passed 1.35 times the floor:
a carrier that never dropped, released only at the stuck-carrier bound.

The fix: a trailing window holding 48 consecutive exact zeros (1 ms at 48 kHz) reads as dead input and is neither a
floor nor a carrier (`_CarrierTracker.trailing_rms`, `update`). Replayed through `station.build()`:

| window | live | replay before | replay after |
|---|---|---|---|
| c14 `m2_s2` A n=12 (ACK) | 34.56 s | 34.5 s | 1.7 s (the tracker latches on the ACK and sees it end) |
| c13 `m6_s1` A n=1, n=3 (CONNECTING) | 18.17, 18.16 s | 19.4 s | 4.4 s, the ceiling |
| c13 `m2_s2` B n=11 (anchor DISCONNECT) | 190 s | 181.2 s | 3.1 s with reply probes (the tracker no longer latches at −2 dB, so the shape probe decides); 174 s without |

So the window above needed both fixes; the first-frame probe for a robust window stays for a carrier that really
sticks. Test: `test_a_capture_that_opens_on_dead_samples_is_not_a_carrier_and_still_latches_on_a_burst` (fails
without the guard: latched at 0.3 s and held).

The establishment cost at −6 dB is a separate finding, not a defect: three coherent rung-3 CONNECTs the path cannot
carry precede the 6.5 s rung-7 one that it does (H-ctl's tier order), 20–50 s per session.

## Falsifier for stack-sim campaign 15, written before the run

`b946a89`, `FRACTOR_TURN_LAYER=1` and `FRACTOR_REPLY_PROBES=1`, the −2 dB@4k 10 kB and −6 dB@4k 3 kB cells, seeds
1–3 (campaign 13's and 14's cells). The Mac Mini (station B) carries ~1.5 cores of macOS photo analysis. It fails if:
- any cell is undelivered or not bit-exact;
- any both-keyed interval after CONNECT_ACK exceeds 0.5 s;
- the audit's late-window total (windows resolving > 5 s after the peer's key-down ended) does not fall in a cell
  against the same seed's campaign 13 or 14 cell;
- the median span exceeds campaign 14's 388 s at −2 dB or campaign 13's 699 s at −6 dB.

## Result (stack-sim, campaign 15, `b946a89`, 10:27–11:25)

| cell | span | goodput | longest overlap | late-window total | campaign 13 / 14, same seed |
|---|---|---|---|---|---|
| −2 dB 10 kB, seed 1 | 389 s | 206 bps | 0.26 s | 17.1 s | 574 s, 96.7 s / 374 s, 16.1 s |
| seed 2 | 496 s | 161 bps | 0.05 s | 57.8 s | 758 s, 187.4 s / 570 s |
| seed 3 | 395 s | 203 bps | 0.06 s | 24.0 s | 311 s, 27.3 s / 388 s |
| −6 dB 3 kB, seed 1 | 672 s | 36 bps | none | 52.8 s | 703 s, 80.7 s |
| seed 2 | 669 s | 36 bps | none | 51.1 s | 699 s, 79.5 s |
| seed 3 | 674 s | 36 bps | none | 51.3 s | 677 s, 48.9 s |

The falsifier fires as written on two clauses and holds on two. Delivery holds (6 of 6 bit-exact), and so does
overlap (longest 0.26 s). The −6 dB median, 672 s against 699 s, holds.
- **The −2 dB median is 395 s against campaign 14's 388 s** (1.8% over: seed 2 gained 74 s, seeds 1 and 3 lost 15
  and 7 s).
- **The late total rises on −6 dB seed 3**, 51.3 s against 48.9 s.

Every late window left is one of two classes the fixes do not touch. The first is the designed linger after
delivery: the peer's closing CW ID, 17–35 s a cell. The second is establishment: B hears only the rung-7 CONNECT, 6–28
s after the first rung-3 one. The classes the fixes aimed at do not appear in any of the six cells: ACK windows past
their ceiling, CONNECTING windows run to the stuck bound, and the robust window's anchor control. Campaigns 13 and 14
held 9 of them.

One idle-receive gap, a finding, not built. At −2 dB B's idle window missed three rung-3 CONNECTs that the medium
carries (rung 3 decodes there, as this record's replays show). Idle, the window has only the energy tracker, blind
below about −1 dB, and the robust detector. Reply probes run in session only. One decode when the coherent preamble
detector fires in an idle window would time them, between about −5 and −1 dB, once a session.
