# Rung 14's on-air losses traced, and the rung 7/14 step measured (2026-11-29)

Owner 2026-11-29: design rung 14's 2-3 dB on-air gap and the rung 7/14 cliff (BACKLOG 2s's open items). This is the
research step. Inputs: the bench's weak sessions s333, s334 (morning, `main` + 4b, every window dumped, no xrun
counts) and s342 (afternoon, `main` `be7bc562`, every window dumped, 0 xruns), `connect_4b_short_2026-11-29.md`,
`deadrungs_xrun_bench_2026-11-29.md`; protosim on the bench-b. Instruments are scratch scripts over the dumps
(`scripts/fd_diff.py`'s `restore_link` for the decodes); each was checked on known-good frames first.

## 1. Rung 14 on the rigs: every loss has a cause outside the waveform

The `rx` records and the dumped windows' opening links give, per window, the decode plan and the outcome; band power
(295-850 Hz against 1200-1755 Hz, 2 s blocks) places each key-down in its window and estimates its SNR.

| session | rung-14 frames sent | decoded live | where the losses went |
|---|---|---|---|
| s333 (IC-7300 calls) | 3 | 0 | rung disagreement: the receiver's plan was (7, 3, 5), its newest command rung 7; the silent sender had walked to rung 14 (S2 fade fallback). Two of the frames sit whole in 146 s windows at about -10.6 and -10.8 dB@4k |
| s334 (FTX-1F calls) | 13 | 6 (-12.1 to -14.1 dB) | 3 whole frames on the commanded rung (windows 3, 8, 14, about -12 to -12.8 dB) carry a sample slip; about 4 straddled windows 4, 5, 9 and 10, each opening about 10 s into a frame (its preamble gone) and closing on the next frame's head |
| s342 (FTX-1F calls) | 6 | 6 (-12.2 to -12.6 dB) | none |

The offline harness decodes known-good input: s342 window 2 and s334 window 7 decode whole as they did live (-12.49,
-12.44 dB). s334 windows 3 and 8 decode nothing whole or cut to the key-down; s333's frames decode nothing on the
window's own plan (rung 7).

**The slips.** Symbol timing phase per 4 s segment (the offset in the 58.5 ms symbol maximising each symbol's
strongest-tone share on the 32-tone grid) advances a fixed -22.0 ms a segment on a clean frame. Of nine decoded
frames checked, eight hold that line end to end (s334 windows 2, 7, 13, 15, 16; s342 windows 2, 5, 7; s342's other
three not checked). All three whole frames lost on the commanded rung jump once or twice mid-frame by -16 to -21 ms, one 1024-sample
block at 48 kHz (window 8: 18-22 s; window 14: 62-66 s; window 3: two). A negative jump is samples missing from the
receiving station's capture (the IC-7300 on the Mac mini for s334). The ninth (s334 window 12, -13.9 dB)
carries a -17 ms jump and decoded anyway. Rung 14's payload timing is set once from the preamble
(`payload_timing_search` off; even on, it searches one offset), so after a slip every symbol is mistimed by a third of
a symbol. s325's lost coherent answer was the same slip class (BACKLOG 2t). The afternoon's six sessions logged 0
xruns on 117 capture windows and lost nothing.

Carrier offset does not separate lost from decoded frames (the tone-grid fold reads about -4 Hz on both), as the
morning's carrier-offset research found.

**So the 2-3 dB "gap" is not a waveform shortfall.** Rung 14 decoded at -14.1 and -13.9 dB on the rigs. Its losses
here are a capture defect (2t), a receive-plan defect (the receiver arms its fallback listen two silent windows after
the sender walked) and a window-placement defect on the deep path (straddled frames), none of which the simulators
model.

## 2. The rung 7/14 step

**protosim** (`sim`, static, 3000 B of the scenario's text, which the link compresses, 8 seeds per cell, all
deliveries bit-exact; `main`'s `arq` at `be7bc562`). Median goodput, bps:

| SNR dB@4k | full ladder | without rung 14 | without rung 7 | full / best arm |
|---|---|---|---|---|
| -11.0 | 75.0 | 80.5 | 40.7 | 0.93 |
| -11.5 | 63.0 | 65.6 | 39.4 | 0.96 |
| -12.0 | 47.1 | 50.6 | 38.2 | 0.93 |
| -12.5 | 34.7 | 32.2 | 42.0 | 0.83 |
| -13.0 | 34.6 | 11.9 | 42.0 | 0.82 |
| -13.5 | 41.0 | 10.2 (7 of 8) | 42.0 | 0.98 |
| -14.0 | 38.4 | 0 (2 of 8) | 42.0 | 0.91 |
| -14.5 | 31.0 | 0 of 8 | 33.1 | 0.94 |
| -15.0 | 23.2 | 0 of 8 | 24.0 | 0.97 |

Rungs 7 and 14 cross near -12.3 dB. The full ladder dips to 0.82x of the best single arm at the crossing, the cost of
every seed starting on rung 7 and walking; elsewhere it runs 0.91-0.98x.

**stack-sim** (D6, `deadrungs_2s_2026-11-29.md`): 54 bps at -12 dB on rung 7 (0.96 of its 56.5 bps) and 21 bps at
-12.5 on rung 14 (0.74 of its 28.3 bps). The 2.6x step is the ladder's 2x times rung 14's turn efficiency: rung 14 is
a kept-frame rung (`arq/turn_layer.KEPT_FRAME_RUNGS`), one 972-bit block a turn because two would key 77 s against the
60 s cap, so each 34 s of payload pays an 8 s preamble and a whole reply turn, where rung 7 trains three blocks.

**Against the incumbents** (`prior_art_phy.md`): PACTOR-4's SL1 to SL2 is 46.9 to 85.3 bps, 1.82x; Mercury's levels sit
4-6 dB apart. A 2x step for 3.2 dB is on par. What is not on par is the depth: SL1 carries about 47 bps at realistically
-14 dB (`prior_art_phy.md` §12.1, `inferred`), where rung 14 carries 28.3 bps raw and 21 delivered.

## 3. Why the windows straddled: the reply after a lost frame (s334, traced 17:40)

Both stations' logs placed on their wall clocks (each `rx` record's `window_open_wall` against its session time). After
the slipped frame of window 3 (the sender keyed 165.6-208.4 s): the responder's window ran to its 89.4 s ceiling and
keyed its reply (rung 5 KEEPALIVE, 17.7 s) at 254.5 s, 46.6 s after the sender's key-up; the sender's reply window
(opened 208.9 s, ceiling 53.2 s) closed at 262.0 s, 7.5 s into that reply. The sender heard nothing and keyed its next
frame at 262.1 s, into the responder's reply (both keyed for 10 s); the responder's next window opened at 272.6 s,
10.5 s into that frame, without its preamble. The same round repeated through windows 4-5 and 8-10, four rounds,
until both ends fell to rung 5, whose 17.7 s frames fit the windows again. One lost frame on rung 14 therefore cost
several more: this is BACKLOG 2s's "the ends then miss each other's deep replies".
