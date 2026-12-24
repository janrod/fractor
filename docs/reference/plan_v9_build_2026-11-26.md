# Plan — building rate control, connection setup and the v9 wire as one bump (BACKLOG 4a, 4b, item 2)

**Status: Plan 2026-11-26** (owner's refocus, DECISIONS 2026-11-26: the critical path). The designs are approved:
rate control ([PRD](prd_rate_control_2026-11-25.md)), connection setup ([PRD](prd_connection_setup_2026-11-25.md)),
the v9 wire ([PRD](prd_wire_v9_2026-11-26.md), B0 frozen in §6), listen before a call
([PRD](prd_listen_before_call_2026-11-26.md)). This file holds the step-0 map of today's code and the build order; each
step's falsifier is its PRD's, named here, and written in full in the step's record before its code.

## Step 0: what today's code couples to what the designs replace (read 2026-11-26)

- **`doppler_q` (deleted in v9) has three readers, not one.** The sender's Doppler gate (`arq/link.py`,
  `on_peer_report`, `_dq_doppler_or`); the sender's burst sizing by coherence time (`arq/turn.py`, `1 /
  _peer_doppler`); and the detected ACK's rebuilt header (`arq/turn.py`, `_dack_tx_ref_dq`). Under 4a the receiver
  applies the gate and commands the frame count, so the first two move to the receiver with the decider; the third
  follows the new layout. **So the frame layer (B3) cannot land before 4a's decider**: one branch, one merge.
- **The report path** (`snr_q` read in `TurnSession` at `frames[-1].snr_q`, handed to `AdaptiveLink.on_peer_report`;
  the stateless SNR-to-rung map behind `_report_rungs`, the rung each report we send commands): 4a replaces the report's
  role as a command with `cmd_rung`/`cmd_count`, the SNR kept as information and as the ledger's prior.
- **What 4a deletes in `arq/link.py`:** the S2 mirror (`_peer_fade_mirror`, `_mirror_listen_rung`, its three release
  switches `mirror_release_*`), the silence offset (`observe_silence`, `_silence_offset_db`), OLLA's offset
  (`olla_offset_db`), and the U1c upshift as writers of the report. `arq/rate_control.py`'s `RateController` (the
  per-rung pricing on the FER surfaces, `select`, `observe`) stays as the prior and the decider's engine.
- **The CONNECT path** (4b): the coherent-first CONNECT and `ROBUST_ESTABLISH_AFTER_RETRIES`, the uncapped tier walk,
  the A5 declared-turnaround byte, the three robust-establishment triggers, the four reply-time estimators and the
  three CONNECT-window prices (`prior_art_connection_setup_2026-11-25.md` Part B names each site).

## The build order (revised 2026-11-26, proposed: rate control revision 3, PRD §7)

v9 step 1 as first built (the Mercury copy and then revision 2) is shelved after F2 fired
([record](../bench_results/v9_step1_falsifiers_2026-11-26.md)); each step below starts from `main` and merges alone.

| step | what | its falsifier |
|---|---|---|
| 1 | B3 (frame v9, F1 held on the shelved branch) with the command carrying `main`'s own decision: a refactor | lockstep: phase C decides as `main`, 33/33 (PRD §7 item 1), registered in full ([record](../bench_results/v9_r3_step1_2026-11-26.md)) |
| 2 | 2j: dead rungs on measured loss replace the silence term, the S2 walk and the mirror | PRD §7 item 2 (2j's clause, the mirror's deletion, F2, the fade's bytes), registered in full ([record](../bench_results/v9_r3_step2_2026-11-26.md)) |
| 3 | 2k: the round priced as keyed | PRD §7 item 2 (2k's clause, F2), registered in full ([record](../bench_results/v9_r3_step3_2026-11-26.md)) |
| 4 | C-ref: the family rule | PRD §7 item 2 (C-ref's bench clause at step 7, F2) |
| 5 | 2m: rung 3's bias measured on the chain, then a correction proposed | PRD §7 item 3; measured 2026-11-26 ([record](../bench_results/estimator_bias_r3_2026-11-26.md)) |
| 6 | 4b's baseline, 4f, 4g and the wire-revision byte | connection setup §5 items 2-3 (the strong-path cells early); 4f's PRD |
| 7 | B5-B8: vectors, `PROTOCOL.md` v9, every riding falsifier once, the bench both legs | v9 §4 items 2-4 |

## Step 1's build spec as first built (2026-11-26; shelved, kept as the record of what lost)

The numbers are `prior_art_rate_control_2026-11-25.md` A.4's; nothing below is an improvement (those are step 5).

- **The wire (B3).** Nibbles 10/11; the §6 prefix; `Frame.cmd_rung`, `cmd_count` (code 0..7 → 1, 2, 3, 4, 6, 8, 16, 31
  frames), `snr_family` (0 coherent, 1 robust) replace `doppler_q`; the compact frame's byte is the command byte. v8
  frames (nibbles 8/9) CRC-checked and reported as `VersionMismatch(crc_ok=True)`.
- **The ledger, at the receiver of each direction** (`arq/rate_decider.py`, new). Per rung, decayed `asked` and
  `heard` (× 0.8 per round). A round is one burst of the peer's we resolved: on DATA, `asked` = its `burst_len`,
  `heard` = frames decoded; a window that expected the commanded DATA and decoded nothing bills the commanded rung
  `asked` = the commanded count, `heard` = 0. Dead: 4 consecutive lost frames (2 within 3 dB of the rung's floor, or
  after two dark rounds); re-probed after 60 s, doubling to 480 s.
- **The decision.** Eligibility is `RateController._eligible` (the SNR exclusion, the Doppler gate on our own
  Doppler measurement of the peer, the transmitter's drive); a rung 3 dB under its floor stays eligible if it
  delivered ≥ 0.7 on ≥ 3 frames. Price: rate × delivery × airtime / (airtime + the round's fixed overhead; Mercury's 6.31 s, 2.55 s at its
  floor, is its own POLL and turnaround, so ours is `CostModel`'s: the reply's airtime and two turnarounds),
  delivery measured where `asked` ≥ 1, else the FER surface's prior at the smoothed SNR. The command is the argmax;
  one probe up (one rung, or the SNR's start rung) only while the best delivers ≥ 0.5, re-probed every 8 rounds
  doubling to 64, a whole probe confirmed by a second round. The count: 1 + frames recently delivered, doubled once
  proven clean, capped by the turn layer's `n_max` and the coherence time of our measured Doppler.
- **The SNR.** EMA 0.7/0.3 over the peer's decoded frames; two readings more than 3 dB to one side snap it. A
  robust-family reading does not move the coherent estimate while a coherent reading came within 120 s.
- **The first rung:** the SNR's start rung with a 5 dB margin, a one-frame probe.
- **The sender** keys the peer's newest `cmd_rung` and at most `cmd_count` frames. With no command decoded for
  90 s in session, it keys the session's deepest robust rung, and the receiver listens there after 90 s of nothing
  decoded (Mercury's `S_FALLBACK_MS`).
- **The receive plan:** the newest and the previous command, the anchor, lean control's rung, the floor after 90 s.
- **Control:** H-ctl's tier from the command the peer holds for us (its ledger of our path), not a report threshold.
- **The detected ACK** holds the last full frame's command; a changed command goes as a full frame.
- **Deleted:** OLLA's offset, U1c, the silence term, the stateless map as the decision, the S2 walk, the mirror and
  its three releases, `fade_listen_rungs`, the four control-rung rules but H-ctl's, the two give-up clocks folded
  into the 900 s hold; and the tests that pin them.

Lockstep proves nothing here about goodput (its falsifier 2 fired twice); it does prove where a step is a pure refactor,
and the deletions' early refactor-only commits use it that way. Goodput falsifiers run on real-time stack-sim on a
quiet machine (the bench-b), seeds 1-6.
