# The frame-driven receiver, step 6, on the bench: leg B delivered 4 of 4, but the step-5 control delivered too (2026-11-23 morning)

Dated record; not edited after the fact. Evidence class `RF-bench`: IC-7300 (Mac mini) and FTX-1F (bench-b, on its
battery, 12.60 V throughout) into dummy loads, coupled across the bench, 28.580 MHz PKTUSB (owner-approved), 3 kB, cap
1500 s, the IC-7300 initiating (the direction step 5 lost on 2026-11-22:
[`frame_driven_bench_step5_2026-11-22.md`](frame_driven_bench_step5_2026-11-22.md)). Builds: step 6 `4e9f83e` (the span
fix), step 5 `51f6e09`, main `2f6fc66`, both ends the same. Driver `~/fractor-bench-data/2026-11-22_bench/fd_bench_s6.zsh`,
its falsifier and the control written in its header before the sessions they cover.

## The path

At last night's leg-B settings the two-way tone check read about −1 dB@4k IC→FTX and −6 dB@4k FTX→IC, 6 dB stronger
than last night's −7 and −12 (the coupling across the bench moved at power-up). The FTX-1F's attenuator stops at 12 dB
and its power at 0.05, so both transmitters went down: IC-7300 0.0039 (about 0.4 W), FTX-1F 0.05 (about 0.5 W),
receivers IC-7300 ATT 20 and preamp off, FTX-1F ATT 12 and preamp off. The tones then read about −4 and −9 dB@4k, 3 dB
above last night. A first read of the tones missed them (the tone sits 12–14 Hz off 1500 Hz); last night's method
(peak bin over the in-band median, less 33 dB) gives the figures above.

## The sessions

"Heard" counts the initiator's receive windows after its first heard frame, as last night's record counts them.

| session | build | delivered | span | retransmits | windows that heard | declared turnaround |
|---|---|---|---|---|---|---|
| s274 | step 6 | 3072 B bit-exact | 654 s | 4 | 8 of 12 | 1.64 s |
| s275 | step 6 | 3072 B bit-exact | 998 s | 9 | 4 of 10 | 0.95 s |
| s276 | step 6 | 3072 B bit-exact | 285 s | 0 | 4 of 4 | 0.94 s |
| s277 | step 6 | 3072 B bit-exact | 917 s | 8 | 4 of 9 | 0.94 s |
| s278 | step 5 (control) | 3072 B bit-exact | 314 s | 0 | 4 of 4 | 1.06 s |
| s279 | main (control) | 3072 B bit-exact | 689 s | 6 | 4 of 7 | 0.95 s |

Last night on this direction: step 5 2 of 21 and 0 B in both sessions, at a declared 2.55 s; main 11 of 14, both
delivered, at 1.95–2.41 s. The declared turnaround is `reply_pred_s` on each `rx` record, the session's A5 value.

- **The step-6 clause holds as written** (every session delivered, 20 of 35 windows heard, at least half).
- **The control voids it as evidence.** Step 5 delivered with every window heard, so this morning's path does not
  reproduce last night's loss, and step 6's result says nothing about the fix either way, as the header said it would
  not. The reason is in the last column: the pair declared 0.94–1.64 s this morning against 2.55 s last night (the
  stations' reply-latency histories filled with last night's faster replies), so the spans step 5 opened at the bound
  less 1.0 s opened at or before the replies. The bench evidence for the span fix remains last night's two lost sessions
  and main's two delivered ones; stack-sim's is one valid seed
  ([`frame_driven_validity_2026-11-23.md`](frame_driven_validity_2026-11-23.md)).
- **Falsifiers 1, 2 and 4 on s274–s277:** 1 (robust) holds, median −2.11 s, p95 0.47 s, max 26.5 s over 43 windows,
  reading only windows that heard; 2 fires (0 of 4 on the first CONNECT; robust establishment 21.0–22.0 s from it,
  as on every build on this path); 4 fires on s275, a 12.08 s overlap.
- **Step 7 did not fly.** Its stack-sim fired all three of its falsifiers while s278–s279 flew, and its session (s280)
  was stopped during the responder's start-up, before the initiator launched; both stations stopped with SIGTERM, PTT
  read 0 on both rigs.

## Session end

Receivers restored (ATT 0, preamps on, read back), both rigs parked at 28.580 MHz with PTT 0 and powered off over CAT
(owner: "power off now"). Both bench trees on `main` @ `2f6fc66`.
