# Review — the turn layer PRD (2026-11-09)

**Status: Review of [`prd_turn_layer_2026-11-09.md`](prd_turn_layer_2026-11-09.md), 2026-11-09.** The Review stage of
the design discipline (CLAUDE.md): what is wrong, unproven or missing in the proposal, and the falsifiers, written
before any sweep runs. Method: every number in §0 and §3.8 re-derived from the ladder's own objects (`RungLink`,
`DackPhy`, `chips_for_floor`, `Frame.max_payload_bytes`; `sim` arithmetic, scratch script, nice'd, no sweeps); every
file:line in §4 opened; the incumbent quotes checked against the primary extracts (ARDOP rev 2.0 §3.1, Mercury
`carousel.c:64-69`, SCS PACTOR-2 §2, VARA §5.2); the prior records and LESSONS read. Inference is labelled.

## Verdict

**Sound in its diagnosis and its arithmetic, unsound as a design in three places, so: sound with changes, and not
ready for the gate as written.** The turn table reproduces to the second; the §4 mechanism inventory is accurate; the
separation of block, segment and turn is the right frame, and the measured record (reply probes end the −6 dB collapse,
`stack-sim`) supports making known reply lengths the rule. What the PRD has not designed: (1) who may key after a
lost hand-over in a two-way session, once the seize asymmetry is deleted; (2) how an 8-bit SACK and an all-or-nothing
detected ACK serve a 31-block train, which is where most of the coherent η gain is booked; (3) rung 6, where the
proposed block is slower than today by the PRD's own numbers. Two physics claims (train timing drift, the reply at
slot time with the frontier held) are stated as facts and are hypotheses the code's current limits contradict. The
build plan deletes before it measures. Each is fixable inside the PRD's own frame; none is fixable by a sweep alone.

## Defects

Severity: **blocker** (the design does not work as written for a supported use), **major** (a claim is wrong or a
measured cost is omitted), **minor** (an inconsistency or a stale number).

1. **Blocker — no role-swap rule for two-way sessions.** §3.5 rule 4 deletes the recovery ceiling, its 1.75 role
   factor, R and Y ("the owner drives, the receiver answers") and copies ARDOP's ISS/IRS. ARDOP's IRS never takes the
   turn without an explicit BREAK; Fractor's receiver takes it by sending data after end-of-turn (PROTOCOL §8.7), and
   stream sessions carry data both ways (O5-2, G3). Nothing in §3.5 says what happens when that hand-over is missed.
   Inference from the PRD's own rules: A keys, B answers with a 20 s data train in a 60 s slot and ends its turn; A
   hears none of it, waits R_max = 60 s (rule 3) and re-keys at +62 s; B, now owner, has waited D_B + T + G + R_max(A)
   = 20 + 0.5 + 1 + 15 = 36.5 s and re-keys at +38 s for up to 60 s. Both keyed, for up to 24 s, with no asymmetry to
   break the tie. This is the H-overlap class the 1.75 factor and R were protecting (`RF-bench` 2026-10-23/24). Fix:
   §3.5 states the swap (ARDOP's: the receiver answers; it becomes owner only on an explicit grant it acknowledges, or
   Fractor's implicit swap kept with a stated tie-break by role), and falsifier F11 runs before any deletion.
2. **Blocker — a 31-block train against an 8-bit SACK and an all-received detected ACK.** Burst Len admits 31 blocks
   (§3.6; `arq/frame.py:28`); `TurnSession.SACK_WIDTH = 8` (`arq/turn.py:1229`) covers eight strides past the
   frontier; the detected ACK is one of M codes meaning "everything in flight received" or it is rejected
   (`_reconstruct_detected`, `arq/turn.py:2116-2145`); SACK is advisory and a chunk it does not cover is resent
   (`_sack_held`, `arq/turn.py:776`). So a train loses selective repeat past block 9 of the frontier, and at the
   ladder's own gate (FER 0.10 per block) a 31-block train has P(≥ 1 loss in the first 22) = 1 − 0.9²² = 0.90, each such
   loss resending every later block already held. The detected ACK, which §3.4 and §3.8 price as the reply on every
   row, is the reply only when all N blocks decode: 0.9^N = 0.73 / 0.66 / 0.59 / 0.35 at N = 3 / 4 / 5 / 10 (rungs 7 /
   8@30 / 9@60 / 8@60), so the robust trains' common reply at the floor is the full report (4.16–17.7 s), not 0.9–4.5 s,
   and the η column is optimistic by that term. Today's 16-frame burst carries the same defect at half the scale,
   unmeasured. Fix: either cap N at SACK width + 1 and re-derive the table (rung 0 then fills no slot past 8 s), or
   widen SACK, which is a frame-layout change the PRD says it does not make (§3.6). Price the reply at
   P(all)·R_dack + (1 − P(all))·R_full. Falsifier F12.
3. **Major — rung 6 at 144 bits is slower than today.** Step 0's 144-bit arm was sized under the 88-bit header of
   v5 (7 B, `run_turn_slots_step0.py:43`); under v7's 104 bits it carries 5 B (`Frame.max_payload_bytes(144) = 5`,
   checked). Today's compact frame carries 5 B in a 45.76 s key-down (turn 60.5 s, 0.083 B/s, η 0.21 by the PRD's own
   §0 row); the proposal carries 5 B in 59.3 s (turn 74.0 s, 0.068 B/s, η 0.17, §3.8). An 18% regression on the hold
   rung, visible in the PRD's two tables and not called out. With the compact header the same block carries 11 B
   (0.149 B/s), so on rung 6 the compact frame is what makes 144 bits worth keying; the PRD's "one DATA header
   everywhere" option deletes exactly that. Fix: the rung-6 row is decided with the header question (§8 Q3), and
   Step 0's `HEADER_AND_CRC_BITS` moves to 104 before any block is re-cut or any golden vector cut (F13).
4. **Major — the reply at slot time with the frontier held, on a 2.55 s turnaround, halves N = 1 rungs on a slow
   decoder.** Rule 2 keys the reply at t0 + D + T whatever has decoded; a block whose decode overran is acknowledged
   next turn. On rungs 4 / 5 / 6 / 14 the turn is one block, so an overrun leaves the whole 30–60 s key-down
   unacknowledged and the owner resends it (§5 "new failure modes (a)", a hypothesis at ≤ 10%). T is A5's declared p90
   reply latency, one octet in 10 ms units, at most 2.55 s (PROTOCOL §7), and today's p90 includes a whole-frame decode
   that the design puts inside T. The decode cost of a 448 / 560-bit block through the station receiver (timing retry +
   decision-directed retry on rung 4, `ROBUST_DD_RUNGS`) is unmeasured; the Pi is the target and needs ≥ 4× (CLAUDE.md
   G4). Fix: measure (F14) before the rule is adopted; if the p90 exceeds T − 0.3 s on the laptop × 4, rule 2 takes
   today's R form for N = 1 turns (reply after decode, deadline from the peer's window) or T's wire range widens (a
   CONNECT change, named as such).
5. **Major — train timing drift is outside the receiver's search, not inside it.** §3.3 puts ±50 ppm at 3 ms over 60 s
   and "inside the per-block timing search". The search is `PAYLOAD_EARLY_MS = 5.0`, `PAYLOAD_LATE_MS = 1.0`, each end
   capped at 90% / 10% of a payload symbol (`modem/split_baud.py:123-127, 282-290`): on rung 8 (5 ms symbols) the late
   side is +0.5 ms, on rung 9 +1 ms, and it was sized for a fixed early offset through real radios, not a ramp. Two
   sound cards at ±50 ppm each give up to 100 ppm differential, 6 ms over 60 s: rung 8's tenth block is 1.2 symbols
   late, rung 9's fifth 0.6. The receiver slices block j at `origin + j × payload_samples` with the preamble's CFO
   (§3.3, `split_baud.py:533-534`); nothing tracks timing or CFO across blocks. CFO drift over 60 s on rung 14's 17 Hz
   tones is also unaddressed. Fix: Step 0a carries clock-offset arms (resample the receive by 1 ± 50e-6 and 1 ± 100e-6)
   and a CFO-ramp arm (±1 Hz/min); the receiver chains each block's timing to the next (ARDOP and VARA track per
   frame). F1 as written would pass on a common-clock simulator and fail on the bench.
6. **Major — the selector's turn price re-attempts two measured items without naming them.** §3.9 prices a rung as
   N × bytes × (1 − FER) / turn at the slot the queue takes. (a) LESSONS "Dead ends": *pricing each coherent rung at
   the burst it can key* (C-burst, 2026-10-11, `sim`) lost 20–33% in three burst-8 cells; the lesson was "read the
   session's own cap", which the PRD's "slot the queue takes" may satisfy, but the C-burst cells must be re-run (F15).
   (b) Counting *bytes* is the `pricing="payload"` choice, built default-off and measured to take rung 4's
   −14.1…−13.4 dB window (`payload_bit_pricing_2026-09-27.md`, `arq/rate_control.py:883-898`), recorded as an owner
   decision about rung 4's real-path evidence. The PRD flips it silently.
7. **Major — the teardown blind spot the PRD cites against the derived geometry is reintroduced on rungs 4 / 5 / 6.**
   §3.3 names it structural "for every rung whose data block differs from its control block", then gives rungs 4 / 5 / 6
   a 448 / 560 / 144-bit DATA block against their 96-bit lean control and 232-bit CONNECT. Rule 1's candidate set is the
   proposed cover; it works only if a scheduled 96-bit decode that misses while the 560-bit block is still on the air
   does *not* drop the detection (the H-idle class, `_crawl_schedule`'s drop rule) and does not re-arm on the payload's
   re-crossings (LESSONS: "letting a later crawl detection supersede a scheduled one"). The PRD says neither. Fix:
   state both; F16 is the data-unit record's traced seed (11 DISCONNECTs, no ACK) plus a −20 dB teardown cell.
8. **Major — the session-life and fallback constants are not re-derived for 66–74 s turns.** `no_progress_s = 180`,
   `fade_fallback_after_silent_windows = 3`, `fade_fallback_after_unanswered_bursts = 5` are kept "Mercury's shape"
   (§4). Mercury's frames are 3.7–27 s. On rungs 5 / 6 two consecutive lost 74 s turns (p ≈ 0.01 at the gate) spend 148 s
   of the 180 s budget before a third; three silent windows are 3.7 min and five unanswered bursts 6 min before the
   fallback walks. Fix: budgets in turns, not seconds, or re-derived per slot (F17).
9. **Major — the build plan deletes before it measures, and measures a bundle.** Step 3 deletes the three airtime
   constants and the burst caps while the shipped receiver still decodes one robust payload (`_receive_robust`, step 4
   builds the train receiver): the emitter would key trains no receiver decodes. Step 4 bundles the block grid, the
   reply slot, the silent receiver, the defer and eleven deletions into one stack-sim measurement; the W-slot record's
   same-day correction is exactly that A "was a bundle" and the verdict could not be attributed. Step 5's host-cap
   table reaches η ≥ 0.6 at 30 s on rungs 8 / 9 only "with P11's L96", a separate gated wire change conditional on
   on-air sessions (DECISIONS 2026-11-08). Fix: see "Required changes to the build plan".
10. **Major — three §6 bars are not measurements.** Claim 1's 0.02 FER difference at 256 paired seeds is below the
    noise (the paired standard error at FER 0.10 is about 0.02); claim 8's "except a named mechanism" lets any loss be
    explained after the run; claim 9 attributes Pat's 31 s per 889 B round trip to the turn geometry, while the +12 dB
    stack-sim shows median key-up-to-key-down gaps of 0.28 / 0.30 s (§0), so the time is in Pat's throttle and B2F, not
    the turn. Rewritten in the falsifier table (F1, F8, F9).
11. **Minor — header accounting drift.** §0's η (0.49 / 0.28 / 0.39) uses the script's 88 bits, §3.8's (0.48 / 0.27 /
    0.39) uses 104; `derive_turn_geometry.py` imports `HEADER_AND_CRC_BITS = 88` and over-counts every robust block by
    2 B since v7. PROTOCOL §4.1's payload column is stale the same way (110 → 108, 475 → 473, 637 → 635). Not the PRD's
    defect, but Step 0 must fix the script first.
12. **Minor — the slot rule has holes.** Rung 5 at 30 s is a 44.7 s turn, under the 45 s host cap by the PRD's own
    rule, yet excluded (§3.7); rung 8 under a host has S_min = 60 > S_max = 30, an empty range the PRD resolves by
    example, not by rule. Write S = min(S_min, S_max) and the exclusion criterion (η < 0.6 or turn > cap).
13. **Minor — rule 1 is anchored only while the receiver's last reply exists.** "A detection is not required to
    schedule" holds when t0 is read from the receiver's own reply end + T; a receiver that detected nothing sent no
    reply and has no t0 for the next turn, so it depends on detection again. State it.
14. **Minor — "not frame v8" is conditional.** Keeping the compact frame with a widened Length field (§3.6, Q3) changes
    the version-8 layout and is a frame change; deleting it removes the ±1024 B window and its measured 0.52× noise
    acceptance (`prd_data_unit §6.8`), which then needs no replacement only if no 96-bit DATA remains.
15. **Minor — the §0 gap statistics are not reproducible from the repo.** 60% keyed, 7 collisions totalling 8.5 s and
    the 701 s span check against `results/stacksim/d3_2026-11-09/m2_s1_v7/summary.json`; the p90 / maximum gaps were
    read from the medium's key-down log, which is on the bench-b and not in the record's directory. Keep it with the
    record.
16. **Minor — gate 12's damage bound.** Rule 1 replaces the two-decode budget with "one per candidate block end"
    (≤ N_max + 3 decodes). Gate 12 bounded detection-triggered decodes because half the −15 dB detections were mis-timed
    real bursts that held the window (`gate12_session_2026-10-05.md`). The new bound is a CPU question on the Pi (F7)
    and a false-detection question the PRD does not price.

## Verified claims

What was checked and found right. Evidence class in brackets.

* **The turn table (§3.8), every row** [`sim`, re-derived]: detected ACK lengths 0.538 / 0.922 / 2.458 / 4.506 /
  12.698 s by floor band; rungs 4 / 5 / 6 at 448 / 560 / 144 key 29.7 / 59.5 / 59.3 s and carry 43 / 57 / 5 B (full
  v7 header); rung 7 3 × 972 in 60.0 s (η 0.69), rung 8 4 × in 28.0 s (0.56) and 10 × in 57.4 s (0.72, PRD 0.73),
  rung 9 2 × in 28.0 s (0.54) and 5 × in 57.4 s (0.70); rung 14 42.8 s / 49.3 s / 0.62; every coherent cell within one
  frame and 0.01 of η (rung 0 at 4 s: 11 frames here against 10). The 31-frame cap binds rungs 0 / 1 / 2 / 12 / 15 as
  stated. Preamble shares: rung 8 8.06 of 13.26 s (61%), rung 5 8.06 of 17.72 (45%), rung 6 16.13 of 45.76 (35%).
* **Today's η (§0)** [`sim`]: rungs 4 / 5 / 6 at 0.18 / 0.13 / 0.21 counting the compact frame's 5 B; 7 / 8 / 9 / 14 at
  0.48 / 0.27 / 0.39 / 0.62 at 104 bits.
* **The §4 inventory**: all 26 file:line references resolve to the mechanism named, with its default as stated
  (`FRACTOR_REPLY_PROBES` off; weak-burst probes, `FRACTOR_DACK_BEFORE_SWEEP`, scheduled end, `reply_at_announced_end`,
  `defer_late_reply`, H-ceil, H-dack20, A5 on; `adaptive_reply`, `seize_grid_s`, `responder_answers_only` off;
  `CRAWL_DETECT_WINDOW_DECODES = 2`; `detected_ack_full_every = 4`; `--anchor-slot-cap 2`; `listen_guard_s = 1.0`;
  `no_progress_s = 180`, `talk_no_progress_s = 900`, `max_burst_retries = 6`; `ID_INTERVAL_S = 600`). The
  decoder-sync defer is indeed unbuilt (no `peer_is_transmitting` analogue in `arq/` or the station). The row counts
  (7 / 5 / 6 / 8) add up.
* **The PHY facts in §3.3** [code]: `max_burst_frames` is 1 on a robust rung (`phy.py:729`), `_receive_robust` reports
  further slots as misses (`phy.py:892-899`), `transmit_burst` refuses N > 1, the split-baud receiver slices
  `payload_samples` from `timing + preamble_samples` after one de-rotation (`split_baud.py:533-534`), and the modulator
  concatenates tone streams in the analytic domain. The timing and DD retries are per decode. Burst Len is 5 bits with
  0 = unannounced; the compact Length field is 3 bits, 0–5; `COMPACT_WINDOW = 1024`.
* **The incumbent quotes** [`their-spec`, `source`]: ARDOP rev 2.0 §3.1 "The ISS is the master of frame timing"
  (`ardop2017.txt:614`); the 160 ms leader + 200 ms ACK + 400 ms guard (notes 2); Mercury's `TURN_QUANTUM_MS 30000`,
  `TURN_CAP_MS 45000`, `MAX_KEYDOWN_MS 30000` with the NNCP and vARIM rationale (`carousel.c:64-80`); PACTOR-2's buffer
  rule and 0.8 s propagation reason (`p2.txt:58-72`); PACTOR-4's "time quantization" compromise (`p4.txt:29`); VARA's
  842 ms ACK (`vara.txt:104`). Rung 6's 9/12 at −21.8 dB is in `preamble_ab_bench_2026-10-01.md:62-63`.
* **The prior records are read correctly**: W-slot A lost on padding and a bundle (`stacksim_wslot_ab_2026-11-09.md`),
  Step 0's floors moved ≤ 0.36 dB on `moderate` at the filled blocks, the derived geometry's Step 1b failure was the
  chunk index (now byte offsets, `55ac702`), reply probes ended the −6 dB collapse (`stacksim_reply_probes_2026-11-09.md`).
  The PRD does not repeat W-slot A (nothing is padded) and does not reopen the chunk-index dead end.
* **stack-sim d3 headline** [`stack-sim`]: −2 dB, 10 kB, seed 1 on `55ac702`: 10 000 B bit-exact, span 701 s, keyed
  327 + 94 = 421 s (60%), 7 collisions totalling 8.5 s, largest 4.54 s; A 61 DATA frames sent, 58 decoded.

## The falsifiers

Each row is a measurement that proves a claim wrong, runnable as written. Instruments: protosim (`sim`,
`python scripts/run_protosim.py run --seeds 16 ... ; compare`, the 13 cells of `results/data_unit_protosim/jobs.txt`:
`static+12`, `static+4`, `static+12-loss0.2`, `drift+10-at--6dB/h`, `fade+6-to--6@10s`, `static-15-robust`,
`fade+6-to-0@8s`, `h6-static0`, `fade+6-to--13@10s`, `fade+6-to--18@10s` and `-for300s/-for600s/-for1200s`, all at
`--ack-model detected`); `passband-sim` (the station receiver, `RungLink.receive_burst`, the crawl surface's channel
seeding, as `run_turn_slots_step0.py`); stack-sim (`python scripts/stacksim/run.py --snr <spec> --payload-bytes <B>
--seed <s> --cap-s 1800 --b-remote bench-a.local:Dev/fractor-bench --medium-remote
user@bench-b.local:Dev/fractor-bench --station-env FRACTOR_REPLY_PROBES=1 --out results/stacksim/<run>`, the ramp
spec `0:12,120:-6,600:-6,620:12`, asymmetric paths with `--snr-ab`/`--snr-ba`; three runs an arm, the arms
interleaved on the same medium seed); the bench (`RF-bench`, B8's shape). "Today" is `55ac702` with
`FRACTOR_REPLY_PROBES=1` unless stated. A bar is one-sided unless stated.

| # | claim (PRD) | instrument, cells, seeds | fires if |
|---|---|---|---|
| F1 | trains keep the block's FER (§6.1) | `passband-sim`, rungs 7 / 8 / 9 / 14 at N = 1 and N_max (60 s), `moderate` and `good`, floor and floor − 1 dB, 1024 paired seeds; arms: common clock, receive resampled by 1 ± 50e-6 and 1 ± 100e-6, CFO ramp ±1 Hz/min | the last block's FER exceeds the first's by more than 0.03 at either SNR (McNemar one-sided p < 0.05), or the train's per-block FER exceeds the N = 1 frame's by 0.03, on any channel or clock arm; or any block after the first on the ±100 ppm arm decodes below 0.80 of its N = 1 rate |
| F2 | the new blocks hold their floors on every channel (§6.2) | `passband-sim`, rungs 4 / 5 / 6 at 448 / 560 / 144, today's 96-bit arm paired, `good`, `poor`, `flutter`, `static`, floor + 2 … − 3.5 dB in 0.5 dB steps, 256 paired seeds, `HEADER_AND_CRC_BITS = 104` | a crossing more than 1.5 dB shallower than the 96-bit arm on that channel; or bytes per turn-second at the new crossing below today's (rung 6 today: 5 B / 60.5 s = 0.083 B/s) |
| F3 | efficiency at depth and at +12 dB (§6.3) | stack-sim, static −2 dB 10 kB and static +12 dB 30 kB, seeds 1–3, each arm | median keyed share < 0.75 at −2 dB, or the p90 key-up-to-key-down gap > T + G + j = 1.8 s from the medium's log; at +12 dB keyed < 0.70 or goodput < 0.95 × today's median (2034–2083 bps) |
| F4 | collisions (§6.4) | stack-sim, the six campaign scenarios plus static −2 / −6, 3 runs an arm, both-keyed intervals from the medium's log | any both-keyed interval > 0.5 s after CONNECT_ACK, in any run |
| F5 | depth delivery (§6.5) | stack-sim, static −6 dB 3 kB and static −2 dB 10 kB, seeds 1–3 | median > 600 s at −6 dB or > 450 s at −2 dB, or any run not bit-exact inside the 1800 s cap |
| F6 | bytes per turn (§6.6) | `sim` from the table in Step 0, then stack-sim's medium log: rung 8 at 30 and 60 s, rung 4 at 30 s | any turn with a full queue carries fewer than 434 / 1085 / 43 B, or a turn's key-down exceeds its slot |
| F7 | decode cost per reply window (§6.7) | stack-sim `pass_costs`, static −2 and −6 dB, 3 runs an arm, CPU seconds per in-session window | median CPU per window > 1/3 of today's on the same cell (today 3–14 s), or any window's decodes exceed N_max + 3 |
| F8 | protosim parity (§6.8) | protosim, 13 cells, 16 seeds, against today | any cell < 0.98×, or deep fades (−13 / −18) < 1.00×, or fewer completions, with no exception clause; a loss on `static+12`'s 3 kB boundary is allowed only if the 1–20 kB size sweep (static +12 and +4) stays ≥ 0.98× everywhere else |
| F9 | Pat session time (§6.9) | `sim`, `fractor_tnc.py --sim-pair`, 20 kB at +12 dB, seeds 1–4, against today | turn count per 889 B window > today's, or session time > 0.95 × today's; the 0.5× figure is not a bar until the 31 s per window is attributed by the sim-pair's turn log |
| F10 | determinism (§6.10) | stack-sim, every in-session reply in every run, from the medium's key-down log and each station's decoded Burst Len | any reply outside [T − j, T + G] of t0 + D + T, or any reply keyed while the peer's key-down is still on the medium |
| F11 | **no seize, no collision after a lost hand-over** (defect 1) | turn fuzzer new scenario `handover_loss` (the first frame of every responder data turn dropped at the initiator, 500 seeds); stack-sim two-way: A 30 kB, B 3 kB queued at both ends, `--snr-ab 12 --snr-ba -6` and `--snr-ab -6 --snr-ba 12`, 3 runs an arm | any fuzzer episode with both ends in SENDING on the same turn, or a stall; any stack-sim both-keyed interval > 0.5 s after CONNECT_ACK |
| F12 | **selective repeat holds on a train** (defect 2) | unit test: 31-block train, block 1 lost, the full report's SACK and the next burst; protosim `static+12-loss0.2` at N = 31 and N = 9, 16 seeds; stack-sim static −2 dB (rung 8 trains) | the resend after one lost block carries more than one block; `static+12-loss0.2` goodput at N = 31 below N = 9; at −2 dB the share of turns answered by a detected ACK below 0.9^N − 0.1 |
| F13 | **no rung slower than today** (defect 3) | `sim` from Step 0's table at 104 header bits: bytes per turn-second per rung, both header options | any rung's bytes per turn-second below today's at the same floor (rung 6: 0.083 B/s) |
| F14 | **the last block decodes inside T** (defect 4) | `time.process_time`, threads pinned, the station receiver on 448 / 560 / 144 / 972 blocks at the floor and floor − 1 dB, 64 frames each, laptop; Pi estimate × 4 | p90 decode of one block > T − 0.3 s at T = 0.5 s (default) or > 2.25 s at T = 2.55 s (the wire's maximum), on the laptop × 4 |
| F15 | the turn price does not repeat C-burst (defect 6) | protosim, the three C-burst burst-8 cells of `qam_protosim_chain_2026-10-11.md` plus `static+4` at 1 and 20 kB, 16 seeds, against today | any cell < 0.98×; rung 4 loses its −14.1…−13.4 dB window on the crawl surface (`test_rung_16_still_owns_a_window_after_rung_19_was_priced`) without an owner decision recorded |
| F16 | teardown at depth with DATA ≠ control block (defect 7) | protosim `static-15-robust` seed 1 (the traced seed) and a new `static-20-robust` 60 B, 16 seeds; the turn fuzzer's teardown invariant | any session whose DISCONNECT is not acknowledged within two turns, or a 96-bit decode miss that drops a scheduled 560 / 448-bit decode (count in `acct`) |
| F17 | session life at 74 s turns (defect 8) | protosim `fade+6-to--18@10s-for1200s` and `static-20-robust`, 16 seeds | any session ended by `no_progress_s` while a block was decoded in the previous two turns; the fallback walking before 5 lost turns on a static cell at the floor |
| F18 | the carrier-sense defer costs no reply (§3.5 rule 5) | `prd_insession_collision §6`'s four bars: overlap falsifier both-keyed seconds, the fade guards, liveness ≥ 383 / 384, median session time ≤ 1.05× at zero injected delay | any of the four |
| F19 | gate 12's damage bound (defect 16) | `passband-sim`, the gate-12 session (−15 dB@4k, `gate12_session_2026-10-05.md`'s method), the count of detection-triggered decodes per window and the longest window held by a decode that missed | more than N_max + 3 decodes in any window, or a window held past S + ID + T + G by a missed decode |

Regression guards, run on every candidate build before any default moves:

* **Coherent rungs at +12 dB**: stack-sim static +12 dB 30 kB (F3) and protosim `static+12`, `static+4`,
  `static+12-loss0.2`, `drift+10-at--6dB/h`, `h6-static0` ≥ 0.98× (F8); the 16 golden vectors (`arq/tests/golden/`,
  Python and Rust) unchanged for every unchanged block.
* **The stream liveness fuzzer**: `python scripts/run_stream_liveness.py --seeds 16 --jobs 8 --out
  results/stream_liveness_<arm>.json`, both session profiles (45 s host cap, 60 s message mode): 384 of 384 outside
  the blackout, 0 stalls.
* **The session fuzzer**: `python scripts/run_turn_fuzz.py --seeds 500` on every scenario plus `handover_loss`
  (F11): only the retry-exhaustion prefixes `heavy_loss` / `torture` / `adaptive` exist to expose, nothing else.
* **Protosim's 13-cell matrix** at 16 seeds against `55ac702` (F8), with `FerModel.fer(rung, snr, k)` rows for
  448 / 560 / 144 spliced from F2 before the run, since protosim prices FER by rung and cannot see a k that moved.
* **Blast radius**: `python scripts/select_tests.py --worktree --run` green on the exact tree;
  `scripts/tests/test_reachability.py` names every new switch's row; the doc-structure test.
* **The bench** (`RF-bench`): B8's shape, strong and deep, both directions, bit-exact, both rigs' sound cards (the
  clock-offset arm F1 cannot see is here), before any on-air slot class.

## Required changes to the build plan

1. **Step 0 first fixes the instrument**: `HEADER_AND_CRC_BITS` → 104 in `run_turn_slots_step0.py` and
   `derive_turn_geometry.py`; the table printed with both header options for rungs 4 / 5 / 6 and the bytes-per-turn-second
   column beside today's (F13). PROTOCOL §4.1's payload column corrected in the same commit.
2. **Step 0a is a receiver design step, not only an instrument**: clock-offset and CFO-ramp arms (F1), and per-block
   timing chained from the previous block if the ±100 ppm arm fires. Its decode-cost measurement (F14) runs here,
   before rule 2 is adopted.
3. **Step 0b decides the header before any golden vector is cut**: F2 and F13 together, then §8 Q3, then vectors.
4. **One switch, measured, then deleted** (the W-slot method, which worked): the train emitter and receiver, the block
   grid, the reply slot, the silent receiver and the defer land behind `FRACTOR_TURN_LAYER=1` as a set the stack-sim
   can A/B against `55ac702`; the eleven deletions and the three constants go only after F3–F5, F10–F12 pass, in their
   own commit. The receiver (today's step 4) lands before or with the emitter (today's step 3), never after.
5. **Separate the role rule from the timing rules**: §3.5 gains a stated swap (defect 1); F11 runs on the turn fuzzer
   before the asymmetry is deleted, and the deletion is its own step with its own stack-sim arm.
6. **Un-bundle P11**: the host-cap table is computed at the shipped preamble; the L96 column is a note until P11's
   on-air condition is met (DECISIONS 2026-11-08). Step 5's conclusions must hold without it.
7. **Protosim's FER rows before protosim's verdict**: F2's rows spliced into `FerModel` before step 3's 13-cell run,
   or that run cannot see the new blocks' floors (the PRD says so in §5 and the plan ignores it).
8. **Step 7 adds the clock arm**: one bench session per slot class with the two rigs' own sound cards; one on-air
   session on rung 4 at 448 (never flown) before rung 8's 30 s train.

## Questions for the owner the PRD missed

1. **The role swap** (defect 1): ARDOP's explicit grant (BREAK, parked here as `break_frame`), or Fractor's implicit
   swap kept with a stated tie-break by role? The PRD's rule 4 cannot stand without one.
2. **SACK against the train** (defect 2): cap N at 9 blocks (SACK width + 1) and accept the coherent η at 8 s, or widen
   SACK and call it the frame change it is?
3. **Rung 6** (defect 3): today's 96-bit compact frame, or 144 bits with the compact header? The full header on rung 6
   is a regression and should not be an option.
4. **The N = 1 reply rule on a slow decoder** (defect 4): reply after decode with a deadline (today's R), or widen T's
   wire range past 2.55 s? The answer waits on F14.
5. **Pricing in bytes** (defect 6b): the `payload` pricing was held back because rung 4 loses its window; the turn
   price takes it. Decide it as the recorded owner call, not as a side effect.
6. **Session budgets in turns** (defect 8): `no_progress_s`, the silent-window and unanswered-burst counts, re-derived
   per slot or kept as seconds?
7. **P11's bundle**: does the host-cap table assume L96 on rungs 7 / 8 / 9 before its on-air condition is met?
8. **The record's log**: should every stack-sim record keep the medium's key-down log, so §0-class statistics can
   be re-derived here?

## Re-review of revision 2

**Status: re-review of revision 2 (§9 "Resolution of the review"), 2026-11-09.** Same method: the new design in
§3.3 (deferral), §3.4 (mixed reply) and §3.5 rule 4 (role swap, probe) worked through against `arq/turn.py` as it
stands (`_consume_full_ack` 3108–3157, `_last_burst_whole` 2859–2861, `_build_burst` 1880–1887, `_BYTE_WINDOW` 86 /
1992, `DESYNC_ACKS` 1232 / 3143, `_dack_tag` 1303, the BREAK note `arq/frame.py:203–211`); every bracketed η in §3.8
recomputed. Evidence class `sim` (arithmetic) unless stated; inference labelled.

### Verdict on revision 2

**Not yet ready for the owner's gate; ready after a revision 3 that fixes four paragraphs, no new research.** Of the
sixteen findings, twelve are closed, two are closed by conditioning on a named measurement (M4, M6), and the two
blockers are partly closed: the direction of each resolution is right and its arithmetic checks, but B1's probe is
timed from a quantity the PRD's own table says the responder does not have, its "by construction" containment is
false for any key-down shorter than its slot, and rule 3 leaves the peer's first data turn in a control-length
window; B2's deferral is safe for the data and correct against the detected ACK, but it can walk the in-flight span
into the `_BYTE_WINDOW` assertion and it blinds the desync guard. None of the four needs a sweep to settle; each is a
rule to write. One claimed property turned out already true in the code (the detected ACK cannot be keyed over a
dropped hold), which closes a risk I had expected to find.

### Each defect's state

| defect | state | evidence |
|---|---|---|
| B1 no role swap | **partly closed** | the initiator-re-drives asymmetry resolves the symmetric double-recovery I derived (walk-through below); the probe's timing and rule 3's R_max do not (N1, N2) |
| B2 SACK vs train | **partly closed** | deferral is data-safe and consistent with provisional suppression (checked below); the mixed-reply η brackets recompute to within 0.01; two interactions unaddressed (N3) |
| M3 rung 6 | **closed** | §3.8 row 6 is today's 96-bit compact frame, 5 B / 60.5 s, η 0.21; F13 by construction |
| M4 reply at slot, N = 1 | **closed by conditioning** | rule 2's N = 1 branch waits on F14 with both outcomes written; Q4 names the 20 ms unit as a CONNECT change |
| M5 train drift | **closed** | chained per-block timing with a ±0.5-symbol search (0.06–0.10 symbol of drift per block at 100 ppm on rungs 7 / 8 / 9 / 14, inside it), per-block CFO, F1's clock arms, the bench's real clocks |
| M6 pricing | **closed by conditioning** | C-burst's cells re-run (F15); the `payload` flip named as Q5 with its blocking mechanism shown removed (43 of 56 B per rung-4 block) |
| M7 teardown blind spot | **closed** | rule 1 states no drop while a longer end is pending and no re-arm on re-crossings; `_crawl_seen` exists (`streaming_rx.py:1552`); F16 |
| M8 budgets | **closed** | `no_progress = max(180 s, 3 turns)`; counts stay counts; F17 |
| M9 build plan | **closed** | one switch, receiver before emitter, FER rows before protosim, deletions after F3–F5 / F10–F12 in their own commit, P11 unbundled, bench clock arm; one request below (a sub-switch for the role rule) |
| M10 weak bars | **closed** | F1 at 1024 seeds with McNemar; F8 without the clause; F9 a no-regression bar, its attribution first |
| m11–m16 | **closed** | §0 at 104 bits; the slot rule written as a set; the three t0 cases; "not v8" made unconditional by Q3's recommendation; the medium-log path named (the file itself is still not in the record: Q14); the crawl candidate count stated |

### B1 worked through

Rule 4 as written: implicit swap in the reply slot; after silence only the initiator re-keys; a responder's
unanswered data turn waits for the initiator's next key-down; a responder that detected nothing for three expected
turns keys one lean KEEPALIVE on its fallback rung at expected t0 + S + T.

* **Lost hand-over, the case I derived against revision 1.** A keys; B answers with a 20 s train in a 60 s slot; A
  hears none of it and re-keys at the end of its window; B does not re-key on its own. Resolved: there is one
  re-driver, so the two cannot meet after a lost reply. B hears A's re-drive (a resend, `_peer_resent` marks the
  owed acknowledgement) and resends its own blocks in its reply slot. Liveness rests on A's unconditional re-drive,
  bounded by the no-progress budget. Correct, and the same shape as ARDOP's ISS repeat.
* **A's window when B first has data (N2, new).** Rule 3 sizes R_max as B's data slot only "when the peer's last
  heard frame set more-queued or its data is unacknowledged". The first time B has data, B's last heard frame was a
  control reply with more-queued false, so A's window is one control shape long (0.54–17.7 s) and B's data train is up
  to its slot (15–60 s): A's window closes inside B's train and A re-drives into it. Rule 5 (defer while the detector
  holds a peer burst, unbuilt) is the only guard, and the PRD says so ("costs a deferral, not a collision"). That
  makes an unbuilt detector load-bearing for every first data turn of a responder. Fix: R_max is the peer's data slot
  whenever the peer has had data in this session or its queue state is unknown; or the swap is announced one turn
  ahead (a control reply with more-queued true, which `_build_burst` already emits, line 1874, precedes the first data
  reply). Either is a sentence.
* **The probe's time is undefined and its containment false (N1, new).** The §3.5 table says a peer that "neither
  detected nor replied has no t0 and waits for detection"; rule 4 then has that peer count "three consecutive
  expected turns" and key at "expected t0 + S + T". Without a decode it knows neither D nor S, and after one missed
  turn it has no t0 at all, so the count has no clock. The containment claim "S − D < G + R_max" is false whenever the
  initiator keys less than its slot: on rung 8 in message mode a one-block turn is D = 13.3 s in S = 60 s, so S − D =
  46.7 s against G + R_max ≤ 1 + 17.7 = 18.7 s. The probe would key about 28 s after A's window closed, into A's
  re-drive, and rule 5 cannot save it because the deaf responder detects nothing. Fix: anchor the probe to a
  detection, not to silence: the crawl detector and CFAR onset reach 11–13 dB below every rung's floor, so the one-way
  fade the probe is for presents as "detected, not decoded"; the probe then keys at t0_detected + S_max(rung) + T,
  which the initiator's window does contain if R_max for a known-silent responder is extended to that probe's shape.
  A responder that detects nothing at all has nothing to time and should stay silent; the initiator's silent-window
  fallback (3) and no-progress budget recover, as today.
* **Y's precedent.** Rule 4 is rule Y (the responder never re-keys on its own silence) plus the probe. Y was measured
  to starve the −13 dB fade (`fade+6-to--13@10s`: 1 of 8 sessions moved data; two fade guards failing, `TurnConfig`
  note at `arq/turn.py:409–413`). The PRD cites the H-overlap record for this; the figure is in the code's own note.
  The bar that decides whether the probe suffices is therefore F8's fade −13 / −18 cells at ≥ 1.00× and the two fade
  guards (`test_the_fade_descent_stops_at_the_block_boundary.py`, `test_mirror_release.py`), run with the role rule
  on; F11 as written does not include them.
* **Lost probe.** Nothing changes; the initiator keeps re-driving; the responder probes again. Fine.
* **Two-way stream sessions.** With both queues non-empty every reply is a data train and both windows are slot-long;
  a reply lost either way is recovered by the initiator's re-drive and `_peer_resent`. Fine once N2 is fixed.
* **Teardown (N5, new, minor).** Today a responder retries its own DISCONNECT on its ceiling (`_NEVER_DEFERRED`,
  `max_burst_retries` 6). Rule 4 as written forbids a responder re-key after silence, so a responder whose DISCONNECT
  drew no ACK waits for an initiator that has lingered and closed, until the no-progress budget. Both ends do close,
  but the responder holds the channel for up to max(180 s, 3 turns) for nothing. Carve teardown out of rule 4 as R
  carves it out of deferral.
* **BREAK.** The rejection is right and its evidence is where the PRD says (`prd_turn_protocol.md:254–256`): the
  live-lock was a demand answered by silence; the probe is a reply in a slot and demands nothing.

### B2 worked through

* **Arithmetic.** P(all) = 0.9^N and the brackets: rung 8 at 60 s, 0.35 × 0.92 + 0.65 × 4.16 = 3.02 s reply, turn
  62.4 s, η 0.698 [0.70]; at 30 s 0.544 [0.55]; rung 9 at 60 s 0.696 [0.70]; rung 7 at 60 s 0.69; rung 0 at 15 s
  (P(all) = 0.038) 0.64; rung 3 at 15 s 0.68; rung 12 at 15 s 0.75. All within 0.01 of §3.8. The brackets use the
  4.16 s short control frame as rung 8's full report where §3.4's table says the anchor's 1.99 s to −4 dB; the
  difference is 0.01 in η and should be made consistent. The N ≤ 9 fallback costs rung 0 0.71 → 0.45 and rung 15 0.80 →
  0.68 as stated. "Widening SACK breaks the 96-bit lean frame" is right: 80 header + 16 CRC bits.
* **Deferral is data-safe.** A deferred chunk stays in `_tx_queue` (retirement is cumulative only), is never in
  `_sack_held` (the bitmap cannot name it) and is resent as soon as the frontier comes within eight strides of it.
  Progress requires only that resends at the frontier succeed; a deaf receiver ends the session on the budget, as
  today. No strand. One arithmetic correction: a receiver that dropped its hold of N blocks costs ⌈(N − 1) / 8⌉ turns
  to re-send, not "one turn", since each full report names eight strides.
* **Provisional suppression: safe, already.** The detected-ACK branch of `_consume_ack` marks every queued chunk
  ending at or before `_inflight_end` provisional (lines 3187–3190), deferred chunks included. That is correct only if the receiver holds
  them, and it does: the receiver keys a whole-burst detected ACK only when `_rx_expected == eot_end` (its frontier
  equals the burst's last frame end, line 2859–2861), which with a hole below the burst is impossible. A dropped hold
  therefore forces the full report. Closed by existing code; the PRD may cite it.
* **The compact window.** The sender bound applies only at `k == COMPACT_K` (line 1883–1887), rung 6 alone, N = 1;
  a fade from a train rung to rung 6 with deferred chunks far out re-cuts from the frontier inside 1024 B. No
  interaction.
* **The in-flight span and the desync guard (N3, new, major).** "New data fills the rest of the slot" while the
  frontier is pinned at a hole walks `_max_sent_end − lo` upward by one slot's payload per turn: rung 15 at 15 s keys
  11.4 kB, so a hole that survives three resends (p ≈ 10⁻³ at FER 0.10, more under a fade) reaches `_BYTE_WINDOW` =
  32 768 and the assertion at line 1992 fires in the deployable. Separately, `DESYNC_ACKS` counts acks in which every
  queued chunk is SACK-held; deferred chunks are not held, so with any deferred chunk present the guard cannot fire,
  and once the span bound stops new data the sender has nothing sendable and keys KEEPALIVEs until
  `talk_no_progress_s` (900 s), the 2026-10-24 bench live-lock by another road. Fix, two sentences: new data is cut
  only while `_max_sent_end − lo + slot payload < _BYTE_WINDOW` (the assertion becomes unreachable by design), and the
  desync clause counts an ack in which every queued chunk is held or deferred-and-unsendable.
* **Stride mismatch across a rate change** (the data-unit PRD's one-turn misread) can wrongly name a deferred chunk's
  range for one turn; that only delays a resend by a turn, as today. No new exposure.

### New defects introduced by revision 2

| # | severity | finding | fix |
|---|---|---|---|
| N1 | **blocker-class (inside B1)** | the probe is timed from an expected t0 the §3.5 table says the responder lacks; "S − D < G + R_max" is false for any key-down shorter than its slot (rung 8: 46.7 against ≤ 18.7 s), so the probe keys into the initiator's re-drive | anchor the probe to a detected-not-decoded key-down at t0_detected + S_max + T; extend R_max for a known-silent responder to the probe's shape; a responder with no detection stays silent |
| N2 | **blocker-class (inside B1)** | rule 3's R_max is control-length at the peer's first data turn, so the owner re-drives into the peer's first train; only the unbuilt rule-5 detector prevents it | R_max = the peer's data slot whenever the peer has had data this session or its state is unknown, or announce the swap one turn ahead with more-queued |
| N3 | major (inside B2) | deferral plus slot-filling walks the in-flight span to the `_BYTE_WINDOW` assertion; deferred chunks blind `DESYNC_ACKS`, leaving a 900 s KEEPALIVE live-lock | bound new data by the span; count deferred-and-unsendable as held in the desync clause |
| N4 | — (closed, verified) | the detected ACK over a dropped hold | already impossible: `_rx_expected == eot_end` is required (`turn.py:2859`) |
| N5 | minor | rule 4 forbids a responder's DISCONNECT retry | carve teardown out of rule 4 as `_NEVER_DEFERRED` does |
| N6 | minor | §3.4's table and §3.8's brackets disagree on rung 8's full report (1.99 against 4.16 s) | one value |
| N7 | minor | the Y starvation figure is cited to the H-overlap record; it is in `arq/turn.py:409–413` | cite the note, or the record that holds the run |

### §6 and §7 against what was required

§6 adopts F1–F19 as written, with the bars I asked for (F1 at 1024 seeds with a paired test, F8 without its escape
clause, F13 and F17 as stated). The F9 amendment is right: the 0.5× figure had no mechanism, and a no-regression bar
at 1.02× with the attribution done first is what the instrument can show. F11 gains the useful clause "a responder
keying outside a reply slot or its probe time". Two falsifiers are missing for the new design:

| # | claim | instrument | fires if |
|---|---|---|---|
| F20 | deferral never reaches the span bound or the desync blind spot (N3) | unit test: rung 15, 31-block turns, the frontier block dropped three turns running; protosim `static+12-loss0.2` with a forced persistent hole at the frontier (3 turns) on rungs 15 and 12, 16 seeds; the turn fuzzer's `heavy_loss` with deferral on | any assertion; any session with no sendable chunk for 3 consecutive acks that is not declared desynchronised; goodput below the no-deferral arm |
| F21 | the probe keys only inside the initiator's window (N1) | turn fuzzer new scenario `deaf_responder` (the responder decodes nothing for k = 3…8 turns, then hears; detection with and without decode modelled separately); stack-sim `--snr-ab -20 --snr-ba 12` (responder deaf), 3 runs | any probe keyed while the initiator's key-down is on the medium, or outside [t0 + D + T − j, t0 + D + T + G + R_max]; any both-keyed interval > 0.5 s |

F11 must also run F8's fade −13 / −18 cells and the two fade guards with the role rule on (Y's recorded failure
mode), and the fuzzer needs the two-way queues §7 step 3 promises before F11 can run at all.

§7 folds in all eight changes I required. One request: step 4's single switch should carry a sub-switch for the role
rule (`FRACTOR_TURN_LAYER_ROLE=0` keeps today's recovery ceiling under the new timing), so step 5's A/B can attribute
a collision to the timing rules or to rule 4; the W-slot correction is the precedent for why. Step 6's deletion
condition should add F20 and F21.

### What revision 3 must change

1. §3.5 rule 4: the probe anchored to a detected-not-decoded key-down, its time t0_detected + S_max + T; a responder
   with no detection stays silent; teardown carved out.
2. §3.5 rule 3: R_max is the peer's data slot once the peer has had data this session or its state is unknown; and
   for a known-silent responder it includes the probe's shape.
3. §3.3 deferral: the span bound and the desync clause; the dropped-hold cost corrected to ⌈(N − 1) / 8⌉ turns.
4. §6: F20 and F21; F11 extended with the fade cells and guards; §7 step 4's role sub-switch, step 6's condition.

With those four, both blockers close on paper and the gate can be asked; the measurements that then decide are F1,
F2, F14 (before any default) and F11 / F20 / F21 (before any deletion).

## Final check of revision 3

**Status: final check of revision 3, 2026-11-09.** §3.3 (deferral), §3.5 rules 3–4, §3.4 / §3.8 (N6), §5 (d)–(e),
§6 F11 / F20 / F21, §7 steps 4–6 and §9's N-rows read against `arq/turn.py` (`disconnect_retries = 3` at line 468,
`_build_burst`'s more-queued at 1874, `_last_burst_whole` at 2859, `_BYTE_WINDOW` at 86 / 1992, `DESYNC_ACKS` at 1232)
and `modem/crawl_burst_detector.py` (lines 11–12). `sim` arithmetic where numbers are quoted.

| item | state | evidence |
|---|---|---|
| N1 probe timing | **partly closed: the anchor is right, the window term is still wrong** | the probe is now anchored to a detected-not-decoded key-down at t0_detected + S_max + T, after three such turns, and a responder with no detection stays silent (§3.5 table and r. 4; F21 with `deaf_responder`, detection and no-detection modelled separately). The containment sentence remains false in a new form: "inside the initiator's window because rule 3 extends R_max ... to the probe's shape, and because D ≤ S_max". The window ends at t0 + D + T + G + R_max; the probe runs from t0 + S_max + T to t0 + S_max + T + R_probe; containment needs S_max − D + R_probe ≤ G + R_max, which with R_max = R_probe is S_max − D ≤ 1 s, false for any key-down shorter than its slot (rung 8 one block in 60 s: 46.7 s). D ≤ S_max points the wrong way. Consequence (inference): the initiator re-drives first; the responder, which by premise detects, defers its probe under rule 5 and re-anchors it to the new key-down, so the probe never lands while D < S_max − G − R_probe. Fix, one sentence in rule 3: for a responder the owner knows to be silent, the window ends at t0 + S_max + T + G + R_probe (measured from the slot's end, not the key-down's), at the cost of S_max − D of extra wait on those turns only |
| N2 R_max at the first data turn | **closed** | R_max is the peer's data slot whenever the peer has had data, set more-queued, or is unknown; the swap is announced a turn ahead by more-queued, which `_build_burst` emits (line 1874). One conservative clause, minor: "the longest control shape only once the peer has reported an empty queue *and never sent data*" keeps a slot-long window for the rest of a two-way session; "reported an empty queue and has no data unacknowledged" (revision 2's wording) is sufficient. Visible only as session time in F11's two-way cells, never as a collision |
| N3 span bound and desync blind spot | **closed** | new data cut only while span + one slot's payload < `_BYTE_WINDOW`, so the assertion at 1992 is unreachable by design; `DESYNC_ACKS` counts held or deferred-and-unsendable; ⌈(N − 1) / 8⌉ corrected; F20 as written |
| N4 | closed (verified in revision 2) | cited to `turn.py:2859` |
| N5 teardown carve-out | **closed** | DISCONNECT / ACK keep `disconnect_retries` (3) and the linger on their own window |
| N6 rung 8's full report | **closed**, one rounding | the anchor's 1.99 s at rung 8 / 10; the 30 s bracket 0.56 recomputes (17.42 / 31.3 = 0.556); the 60 s bracket recomputes to 0.714 (43.56 / 61.0), printed as 0.72 |
| N7 citation | closed | `arq/turn.py:409–413` |

**New in revision 3.** One correction to my own re-review: revision 3 states the crawl detector's reach as about 3 dB
below each rung's payload floor, citing `crawl_burst_detector.py:11–12` (T7, `run_acquire_vs_decode.py`); that is
what the module says, and the "11–13 dB below every rung's floor" I quoted from `prd_insession_collision §6` is that
PRD's over-statement (its source, `timing_under_fading_2026-09-22.md:167`, is the PN preamble's margin, not the
crawl detector's). So the probe covers a one-way fade of a few dB and the initiator's fallback the rest, as revision
3 says; the design is consistent with the instrument it has. Nothing else new: F11 now carries the fade cells and
guards Y failed; F20 and F21 are as the re-review wrote them; the `FRACTOR_TURN_LAYER_ROLE` sub-switch (default 0)
lets step 5 attribute a collision; step 6 waits on F20 and F21.

**Ready for the owner's gate once rule 3's known-silent window is written as t0 + S_max + T + G + R_probe** (the
one remaining sentence); with it, both blockers close on paper and every other finding is closed or conditioned on
a named measurement (F1, F2, F14 before any default; F11, F20, F21 before any deletion).
