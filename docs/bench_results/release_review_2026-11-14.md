# Release review, all layers, the night of 2026-11-14

Dated record; not edited after the fact. The owner asked for a deep review of every layer and design towards the
release, and a deep check against the incumbents, CPU only. Done in one thread:
- stack-sim on the three machines: the parity sweep ([record](incumbent_parity_2026-11-14.md)) and a regression set;
- code and document reading against what the logs show the shipped station doing;
- the protocol fuzzers on the laptop.

Findings are ranked by what they do to the release.

## 1. The station never measures Doppler, so the top of the ladder is unreachable by default (defect)

**What.** `OTALink.receive_burst_fs`, the T/2 receive path, fed the `DopplerTracker` no channel snapshots.
- T/2 has been the station's default receiver since 2026-09-13.
- A code comment there flagged the gap as "a behaviour addition ... with its own gate". It never reached the backlog.
- So `last_doppler_hz` stays unknown for every session.

**Evidence.**
- **`stack-sim`:** 325 sessions (650 station logs) keyed no DATA frame on rungs 0, 1, 11 or 15. Of 12,454 receive
  events, none carries a measured Doppler.
- **`RF-bench`:** about 10,000 receive events in the bench data, 2026-09-29 to 2026-10-25, likewise none. Every bench
  session from 2026-10-21 declared `--doppler 0.05` in its driver, which hid it.

**Consequences.**
- **The gated rungs are dead.** Rungs 0, 1, 11 and 15 are eligible only with a declared `--doppler`. The README
  quickstart passes none.
- **The shipped station is capped at rung 12** (2678 bps): +20 dB@4k on AWGN flies rung 12 throughout.
- **No coherent rung is priced on its chain row.** `_channel_for(None)` returns no channel, so each coherent rung is
  ranked by raw rate behind its tabulated floor. The selector's chain pricing (programme B, 2026-10-11) has never run
  in a live session.
- **The register cannot see it.** No reachability row checks it, and the `v4_negotiated_doppler` row says "the
  measured value still wins".
- **LESSONS records the opposite as settled.** Its "Answered" entry on the station's telemetry was written for the
  symbol-spaced receiver and never re-checked when the default changed.

**Fix, on a branch for the owner.** `fix/t2-doppler-feed` (`001552a`): one decode-gated helper serves both paths. On
the same audio, the T/2 snapshots equal the symbol-spaced ones. Three tests: the snapshots are equal, the decode gate
holds on T/2, and a T/2 `AdaptiveLink` converges on `moderate`.
- **Not merged.** It changes which rungs fly on the air, and it switches on a pricing path no live session has run.
- **A register row would not guard it.** A static "call" row passes as long as the symbol-spaced path calls the feed;
  the behavioural test is the guard.

**Its cost side, measured (`stack-sim`, one seed per cell).** Arm D declares 0.05 Hz, standing in for a working
tracker on quiet paths.
- **WGN, 20 dB@3k:** rung 0 throughout, 1.55× shipped.
- **MPG, 15 dB@3k:** the selector flapped between rungs 12, 11 and 0 and lost 8 of 97 frames, including one
  over-rated rung-0 burst at +13.75 dB@4k. It ran 0.87× shipped.

**The mechanism, measured.** On MPG the report moves a median 2.3–3.1 dB from one burst to the next, up to 7–10 dB;
on WGN it moves 0.05–0.14 dB. With a 16 s turn against a fade near 10 s, the next burst's SNR is only weakly tied to
the last one, and the stateless selector chases it.

**Arm T, the fix itself (`001552a`): its falsifier fired.** The tracker measures right: WGN 0.00, MPG 0.03–0.07 (true
0.1), MPM 0.44–0.51 (0.5) and MPP 0.87–0.96 Hz (1.0). But WGN 20 ran 0.84× shipped and MPG 20 0.24×, and MPG 10 lost
93 of 258 frames. MPM and MPP ran level with shipped.

**F16, the defect the fix exposed: one rung map, two private fallbacks.** For a peer report with an unknown Doppler,
each end fell back to private state. The sender used its own measurement, and the receiver used its last peer report.
- The initiator hears only control frames, so it measures nothing and reports unknown.
- The responder measures, and keyed its replies on rung 0.
- The initiator predicted rung 12 and never decoded them. Its windows timed out at 113–153 s each, a stall of about
  450 s.

Both ends now fall back to the negotiated operand (`da2b2a6`, `AdaptiveLink.shared_doppler_hz`). Test G6
(`arq/tests/test_receiver_commanded_rate.py`) reproduces the split on every burst from the fourth, and passes after
the fix. The defect existed before the fix, but nothing reached it: no end ever measured.

**Arm U (`da2b2a6`): its falsifier fired on one clause.**
- **Delivered** 8 of 8 bit-exact.
- **Held:** WGN 20 ran 1.39× shipped and WGN 10 1.22×; MPM 15's span to delivery was 1.01× shipped.
- **Undecided:** MPP 10 is void (100 underruns).
- **Fired:** at MPG 5, 9 of 30 frames on the Doppler-gated rungs were lost (bar 10%). MPG 10 lost 0.08 and MPG 20
  0.07 (void).
- **Beside the falsifier:** U ran 1.77× shipped at MPG 10, 2.11× at MPG 5 and 2.40× at WGN 5.

As written before the run, the next step is the step-up report
([PRD](../reference/prd_report_step_up_2026-11-14.md)), not a merge of U alone. The branch stays unmerged for the
owner; merging it with the report behind a switch is the recommendation.

**Two further consequences of F1, from the code:**
- **Coherent OLLA is one-sided without a Doppler.** A failure backs the offset off, while a delivery only rests
  (the 0.004 leak, about a 250-update time constant). Early losses depress the coherent selection for the rest of a
  session. As shipped, MPG at +3.75 dB@4k ran a median 0.25× of the best rung its own floors allowed (157 bps); D
  ran the same cell at 471 bps.
- **Programme B's gains never reached the air.** Protosim's standing scenarios run with the Doppler unknown, so they
  modelled the defect faithfully. But programme B's adoption (2026-10-11) measured its gains on known-Doppler
  scenarios (best 1.20× at `good` +18 dB). The deployable got only the floor changes.

## 2. Against the incumbents (summary; the [parity record](incumbent_parity_2026-11-14.md) has the tables)

Against the Winlink/N5TW study's Take Three, on-air bytes over the transfer (`stack-sim`, one seed a cell):
- **As shipped, Fractor is behind PACTOR-4 from 10 to 20 dB@3k**: 0.38× at WGN 20, 0.50–0.71× elsewhere. It is
  level at the bottom (1.10× WGN 0, 1.05× MPP 0).
- **As shipped, it is ahead of VARA HF from 15 dB down on WGN and MPP** (1.33–1.93×) and on MPG 10–20 (1.19–2.10×).
  It is behind VARA at WGN 20 (0.64×) and MPG 0–5 (0.63–0.69×).
- **With the receiver fixed (U)** the mid gap to PACTOR-4 closes on MPG 5–10 (1.04×, 0.99×) and WGN 5 (2.09×). WGN 20
  reaches 0.52× PACTOR-4.
- **The top needs rung 15:** 4799 bps at WGN 30 with `--top-rung`, 0.89× PACTOR-4. That is at a drive the bench rigs
  cannot give it.
- **Against Take Two,** whose axis sits 5–10 dB lower for the incumbents, Fractor is behind the better incumbent
  everywhere.
- **The criterion written before the sweep** (≥ 0.9× the better incumbent, on Take Two) is met at no grid point. Take
  Three became primary after the runs had started, as the prior-art note directs; the record says so.

The walls, in order:
- the receiver defect (finding 1) caps the top and the middle;
- the selector's chase on a slow fade caps what the fix can deliver there;
- rung 15's drive caps the very top;
- the mid-low cliff (F15 below) caps 0 to −5 dB@3k.

## 3. Smaller defects and gaps found

- **The stack-sim runner's goodput included the linger.** `goodput_bps` divides by first-to-last key-down, which holds
  the responder's linger and both closing CW IDs: 133.5 against 309 bps to delivery on a 5 kB 0 dB@4k cell. Fixed:
  `delivery_s` and `goodput_to_delivery_bps` beside it (`a338a4c`, instrument).
- **The closing CW ID starts early.** The initiator's ID keys 0.24–0.31 s before the responder's final ACK unkeys, in
  every high-SNR cell. It overlaps only the keying tail, so no frame is lost. Minor; not fixed.
- **Rung 15 is opt-in because `--top-rung` caps every coherent rung at the linear drive** (the IC-7300 about 17–20 dB
  below natural, DECISIONS 2026-10-21). A per-rung drive, capping only rung 15's key-downs, would let it become a
  default. Design, owner.
- **No narrow mode.** VARA 500, ARDOP 500 and PACTOR-2 serve 500 Hz channels; Fractor's narrowest rungs occupy
  619–1634 Hz. A feature gap against the incumbents, after the alpha.
- **An approved build was never started.** C-ref option B was approved on 2026-10-21 (build it behind a flag, then
  the PRD's falsifiers); no code exists, and its PRD status still says the gate is needed.
- **Two bench risks stack-sim cannot see** (it shares one clock and runs stations directly):
  - **2f, rung 8 and a fast receive clock:** FER 0.084 against 0.008 at +100 ppm (`passband-sim`); two sound cards at
    ±50 ppm reach it.
  - **3f's leftover:** the TNC's 41 s per-session start-up inside Pat's 157 s connect timeout.
- **The station logged no sample-clock estimate (F11).** `OTALink` computes `info.clock_ppm` on every coherent burst,
  but `AdaptiveLink` kept no copy and the rx record had no field. That leaves 2f unattributable on the bench and the
  air. Fixed on main (`66a4879`, instrument): `AdaptiveLink.last_clock_ppm`, and `clock_ppm` in the station's rx record.
- **The prior-art table credited Fractor with a 1 dB hysteresis (F12).** The deployable selects statelessly from the
  wire report, with none (`stateful_selector_smoothing` is `known_dead`). The deviation from Mercury's "+5 dB and two
  clean ACKs" and VARA's ACK2 was larger than recorded; corrected.
- **`burst_len` is a 5-bit wire field (F13).** It caps a burst at 31 frames: rung 0 at 10.3 s of the 15 s key-down
  budget, about 6% of rung 0's cycle (82% DATA against 87% at 15 s). Rung 15's frames reach the time cap first. Small,
  but after release a wire field costs compatibility. The owner's call, before the freeze.
- **RESULTS overstated the selector's pricing (F14).** "The selector has priced on the chain rows since 2026-10-11"
  holds in sim, but not for the deployable. Its shape table places rungs a default station never flies.
- **The mid-low cliff (F15).** Between about −2 and −8 dB@4k the shipped ladder delivers 14–30 bps, where Take Two's
  incumbents deliver 160–190 bps at −5 dB@3k. WGN −6.25 dB@4k flies one 18.2 s rung-9 frame per key-down; rung 9 has
  kept one block since T-cfo (2026-11-10). Every fourth reply is an 18.2 s rung-9 KEEPALIVE carrying the report. The
  levers already on the table: BACKLOG 2k (price the turn layer's trains), rung 9 trains, and a cheaper report refresh.
- **A lost first burst at the top (F17, untraced, one seed).** D at +28.75 dB@4k lost the initiator's whole first
  rung-0 burst (31 frames). The responder's first DATA window was planned for 7.5 s against a 10.3 s burst. Its
  ceiling did not extend to the announced end, and it decoded on rung 3. At +18.75 dB the same window extended and
  decoded on rung 0. Not traced tonight: an `arq` import on the laptop would have voided running cells.

## 4. What held

- **Stream sessions on v8** (`sim`, `run_stream_liveness.py`, 8 seeds × 13 scenarios × 2 sizes): 192/192 outside the
  1200 s blackout complete, with no stalls, integrity breaks or exceptions. The blackout ends cleanly (Q4). This is
  the same shape as 2026-10-24 on v5, so Pat's path holds on the turn layer in simulation.
- **Protocol overhead at high SNR is small:** a 16.1 s cycle carries 14.0 s of DATA (87%), with detected ACKs on 3 of
  4 turns and 0.1–0.9 s gaps. The gap to the incumbents at the top is the rung cap, not the protocol.
- **The two untraced SP-3 overlaps are traced, both the rule-4/5 class:**
  - −6 dB fade s1, 4.51 s: both silent windows overran about 26 s and closed 1 s apart.
  - −18 dB 600 s s2, 4.15 s: the responder's overrunning window closed 9.6 s into the initiator's burst and keyed
    into it; rule 5's look missed the preamble.

## 5. Documents corrected tonight

- **ARCHITECTURE:** the five lines, frame v8, §3's Doppler gap, the test count, and the release list compacted.
- **LESSONS:** the stale "Answered" entry reopened, and the T/2 entry trimmed.
- **README:** the −20 dB / 8.8 ms target claims, 14 of 16 rungs on air, the two never-flown rungs, frame v8, and an
  "Against the incumbents" section.
- **The alpha spec:** frame v8 (v5 flown), and the Doppler note on the ladder row.
- **The stack-sim protocol:** the delivery score.
- **Prior art:** the rate-change row (no hysteresis), and a note on `prior_art_phy.md`'s v4 rung numbering.
- **The report-reference PRD:** its status ("Approved 2026-10-21 ... not built").

## 6. Owner calls this review raises

1. **Merge `fix/t2-doppler-feed`** (the T/2 feed and the shared fallback). Its arm U fired on the MPG 5 gated-rung
   loss. Recommendation: merge it with the step-up report behind a switch, then run the PRD's §4 falsifiers.
2. **Gate the step-up report PRD** (a report that falls at once and rises by at most about 1.5 dB per clean burst;
   Mercury's asymmetry, VARA's placement).
3. **A per-rung drive for rung 15**, so that `--top-rung` stops capping the whole coherent family.
4. **`burst_len`'s width,** before the wire freeze (F13).
5. **C-ref option B,** approved 2026-10-21 and never built: build it, or withdraw the approval.
6. **The mid-low cliff's levers** (F15).

## 7. Regression campaign on main `4c1f539`

The R_* cells (`results/stacksim/rr_2026-11-14/R_*`) ran against the falsifier written at 21:58, one seed each. The
seed-2 cells and two more (`sm10m`, `asba`) gave way to the parity sweep and were not run.

| cell | SNR dB@4k, channel, payload | delivered | to delivery | wire bps | longest silence | longest overlap |
|---|---|---|---|---|---|---|
| s20 | +20 AWGN, 20 kB | bit-exact | 50 s | 1954 | 22.7 s | 0.24 s |
| s20g | +20 `good`, 20 kB | bit-exact | 51 s | 1936 | 29.6 s | 0.29 s |
| s6m | +6 `moderate`, 20 kB | bit-exact | 124 s | 788 | 162.0 s | 0.26 s |
| s0m | 0 `moderate`, 5 kB | bit-exact | 129 s | 193 | 142.7 s | 0.19 s |
| sm13 | −13 AWGN, 2 kB | bit-exact | 851 s | 12 | 172.4 s | 0.42 s |
| desc | +12 → −6 → +12 dB AWGN schedule, 20 kB (delivered before the descent) | bit-exact | 85 s | 1153 | 25.5 s | 0 s |
| nz | the 2026-11-07 New Zealand SNR trace, 20 kB | bit-exact | 97 s | 1006 | 41.6 s | 0.12 s |
| asab | asymmetric, A→B +10 / B→A −3, 10 kB | bit-exact | 56 s | 879 | 20.8 s | 0.27 s |
| ou4 | a random walk (mean +4, σ 4 dB) on `moderate`, 10 kB | bit-exact | 87 s | 571 | 141.1 s | 0.23 s |
| sm6 | −6 AWGN, 5 kB (re-run alone) | bit-exact | 873 s | 29 | 203.1 s | 0.29 s |
| sm6, first run | the same | void: A raised `CaptureStalled` at 583 s | — | — | — | — |

- **Clauses 1–4 hold on the ten valid cells.** All delivered bit-exact with no traceback. The longest overlap is
  0.42 s (bar 2.0 s) and the longest silence 203 s (bar 300 s).
- **Clause 5 fired as written:** the +20 dB AWGN cell scored 1716 bps on the runner's span goodput, against a 3000 bar.
  On time to delivery it is 3188 bps in the operator's bytes. It stays on rung 12, the shipped ceiling of finding 1.
  The bar and the metric were both set before the linger and the Doppler defect were known; neither excuses it.
- **The −6 dB cell is void:** its station A stopped hearing the medium for 2 s while the other lane's −13 dB cell ran
  on the same laptop. That is the seventh `CaptureStalled` across stack-sim. Re-run alone, it delivered (the table). Rung 9 throughout, 46
  bps in the operator's bytes: the mid-low cliff of F15.
- **Silences of 141–172 s at 0 and +6 dB on `moderate`** are long for those SNRs. They look like the deaf hold windows
  of BACKLOG 2l (a hypothesis, not traced).

## Addendum, 04:20 2026-11-15: F17 traced to one branch, not fixed

The responder's first DATA window in `P_D_wgn_30` found the initiator's rung-0 preamble (acquisition peak 0.999). It
then resolved `ceiling` at 8.9 s, against a 7.5 s listen, with no coherent decode pass in its timing record
(`pass_costs` empty) and one crawl-detection decode. The 10.3 s burst was still on the air.
- **The branch, in `arq/streaming_rx.py`'s O2 block:** a crawl detection's decode misses, no detection remains, the
  window is past `listen_s`, and the carrier tracker reads off. The window then returns `ceiling` on that decode's
  result.
- **Why the result is wrong:** the shortcut dates from 2026-09-28, when that decode ran the whole plan ("so a window
  past its ceiling does not pay a second identical decode"). Since 2026-11-11 the decode is robust-only (owner), and
  the comment there says "a miss leaves the window's ceiling decode to run the whole plan". Past the ceiling it does
  not: the coherent burst is never decoded.
- **Not yet explained:** why the carrier tracker read off under a +28.75 dB@4k burst. The station logs no carrier
  state. Every other window of the night extended to the burst's end.
- **Not fixed tonight:** a regression test that only stages the false detection resolves on the burst's carrier drop
  instead. It needs the carrier condition reproduced first.
- **The fix the trace points to:** on a miss past the ceiling, fall through to the ceiling decode rather than return.
  It restores the 2026-11-11 intent, so it is a defect fix, not a design change. One occurrence in the night's 70 sessions.
