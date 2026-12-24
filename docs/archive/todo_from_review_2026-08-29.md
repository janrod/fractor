# Build program — sim-par with PACTOR-4 / VARA, then the field

Companion to [`adversarial_review_2026-08-29.md`](../reference/adversarial_review_2026-08-29.md); tasks
reference its findings (T-numbers) and do not restate evidence. **Supersedes the earlier
P0–P3 phase plan of the same date** — owner call 2026-08-29: no interim compromises (a
correct-but-slow window patch is v0.01 again), no field outings on unproven code. The
program is: **build everything, prove par with the incumbents in sim — harnesses included
— then go to air once, testing only what a bench cannot answer.**

Evidence-class honesty up front: "par in sim" compares our *simulated, wall-clock-faithful
delivered* numbers against the incumbents' *published/spec* numbers for their shipped
products (their side carries a decade of on-air hardening ours does not). That asymmetry
is irreducible until real HF; the field campaign at the end exists to close exactly it.

Discipline: tasks tagged **[gated]** are design changes — each gets Research → Solution →
Review → owner gate memo → code, recorded in its PRD. Everything else is defect fix or
instrument (ungated). Size tags: S (hours), M (a day), L (days), XL (a week+, has its own
PRD). Checkboxes are working state.

---

## Status reconciliation (2026-08-31)

The checkboxes below were flipped to match the commit log — several whole workstreams had
landed while still showing open. True current state:

- **WS2 — sim-complete, deployable integration IN PROGRESS (2026-09-13).** Previously listed
  here as DONE; that label hid that the station never ran it, and on real radios the station
  flew the legacy full-window record that `test_T1_initiator_window_cannot_contain_responder_reply`
  marks red — replies landed +0.77..+1.83 s after the initiator's window closed, most of them
  under its next key-down (`docs/bench_results/timed_turn_protocol_2026-09-13.md`). Integration
  steps: (1) `SoundCardStreamingCapture` + no-PTT hardware smoke — done `18d2563`; (2) split
  `StreamingReceiver.capture_burst`, one dispatch order (`arq/link.py absorb_window`), station
  post-decode path shared with the sim gate — done `18d2563`; (3) wire into `live()` with a
  `--legacy-rx` A/B escape and the seize grid — in progress; bench pass/fail via
  `scripts/bench/two_station_bench/lateness_report.py` (`09e628b`). Not DONE until that
  bench run passes at 3 kB, both directions, >=3 sessions each way.
- **NEW — WS2.y receiver-commanded rate (rung agreement) [owner-approved 2026-09-13].** Sender and
  receiver each apply their own OLLA `snr_offset_db` to `_rung_for`, so they evaluate different
  maps and diverge (bench: responder listened at rung 5 while the initiator flew rung 6; the live
  receive path decodes that capture at rung 6, not 5). Fix copies PACTOR/VARA: the receiver
  reports effective SNR (measured + its own offset) in the existing `snr_q`, the sender applies
  none, and the receiver decodes at its last two reported rungs. Zero wire change.
- **DONE:** WS0, WS1, **WS3** (frame v4, `_VERSION=4`), **WS4** (robust-mode
  family: `modem/split_baud.py`, crawl rungs 16–18, establishment −17/−20 dB@4k),
  WS5.1/5.2/5.4/5.5, WS6.1–6.5/6.7/6.8/6.10, WS7.2 (par suite in `run_acceptance`).
- **OPEN:** **WS7.3** (the field campaign — the endgame) · **WS7.1** (par table finalized vs
  incumbents) · **WS5.3** *superseded* — 5.2 decided DEFER dense-pilot (robust rungs reach
  8.8 ms) · **WS6.6** (busy-channel policy) · **WS6.9** (call-shape parity test) ·
  **FD1** (CostModel airtime under-count — fix reverted, re-diagnosed `bb98d2d`) ·
  **WS2.x-a / 2.x-b** (Chase-transfer measurements).
- **GUI / Hamlib-rig track (not in this doc):** rigctld/`HamlibRig` + the GUI cockpit landed;
  open — the kill-9 PTT-safety bench test (`prd_hamlib_rig.md` §5, needs a radio) and the
  in-session waterfall (audio tee off the live capture, WS2.3-hardware-adjacent).

---

## WS0 — Harnesses and reference curves (nothing merges unproven)

The review's meta-finding: the turn-timing layer shipped untested because no harness
consumed `action.listen_s`. WS0 makes that class of hole impossible for the rest of the
program.

- [x] **0.1 Wall-clock two-station sim** (L) — **DONE 2026-08-29** (`arq/wallclock_sim.py`,
  `scripts/run_wallclock_sim.py`; causal event-queue RF model after review caught a
  causality hole that fabricated zero-delivery). T1 reproduced honestly on current code:
  window 2.817 s < reply latency 5.709 s, 6 timeouts, 3 collisions, delivery limping at
  5.05 s same-station cadence (M4 CPU ratio) and **0/22 at the Pi-class ratio** — the
  timing defect is fatal on the deployment target. Original spec follows: simulated audio timeline: both stations'
  capture/playback on one clock; PTT/turnaround delays; decode latency injected from a
  CPU model (measured ratios, incl. a Pi-class factor — ratios, never wall clock, per
  CLAUDE.md); RF collision model (overlapping key-downs corrupt both); consumes
  `action.listen_s` exactly as `station_v0_03.live()` does.
  *Acceptance:* reproduces T1 on **current** code (initiator timeout every data turn at
  the field configuration, collision signature matching the 2026-08-28 log) before any
  fix lands. Becomes the substrate for WS2 and the cadence half of WS7.
- [x] **0.2 Channel + impairment profile suite** (M) — named fixtures with citations:
  AWGN@4k; CCIR good/moderate/poor; 2-path Watterson at 2 ms/1 Hz, 4 ms/1 Hz, 8.8 ms
  (stretch profile); flutter 10 Hz; overlays composable on any profile: QRN impulse
  trains (0.25–50 ms crashes, densities from the 2026-08 storm work), in-band carrier at
  C/S −20…+20 dB, SSB dial offset ±150 Hz, sample-clock offset to 200 ppm.
  *Acceptance:* each profile validated against its defining statistic (delay/Doppler
  spectrum, impulse duty), one plot per profile committed.
- [x] **0.3 Incumbent reference curves, encoded** (S) — PACTOR-4 speed-level/net-rate
  figures and working range, VARA gear table with the S/N-gauge → SNR@4k conversion
  stated explicitly, both cycle timings; data + overlay plotting, attributed per
  `prior_art_arq.md` convention (their numbers, not ours).
- [x] **0.4 The par benchmark harness** (L) — full-stack (station code path, no link
  shortcuts) sweeps on 0.1+0.2: delivered goodput vs SNR per profile; session
  establishment probability vs SNR; the dip-survival scenario (SNR trajectory −4 → −12 →
  −4 dB@4k over minutes: does the session hold); cycle time and payload-airtime share vs
  burst size. Emits the head-to-head overlay against 0.3.
  *Acceptance:* one command, one JSON + plots; wired into `run_acceptance` (7.2).
- [x] **0.5 Protocol fuzz/conformance harness** (M) — property tests over TurnSession
  under frame loss/reorder/truncation/duplication across seeds: no silent loss (delivered
  ≡ sent prefix or explicit truncation signal), no deadlock, no double-owner, teardown
  always converges. Generalizes T3 beyond its repro.
- [x] **0.6 CPU budget harness** (S) — per-operation decode cost as ratios feeding 0.1's
  CPU model; the Pi question becomes a number in every 0.4 run instead of a hope.

## WS1 — Correctness fixes (all review Tier-0/major items; failing-then-green test each)

Parallelizable; land before WS2 merges so the rebuild starts from a correct state machine.

- [x] **1.1** serve()/atexit audio death (T2): own `_safe_off` bookkeeping, never
  `_run_exitfuncs`. *Test:* 3 consecutive sim-serve sessions + one real-audio smoke. (S)
- [x] **1.2** SACK no-renege (T3): sender keeps SACK-retired chunks until cumulative ack;
  receiver re-requests instead of dropping held frames on rate/k change. *Test:* both
  repro scripts deliver 1300/1300; 0.5 fuzz green. (M)
- [x] **1.3** snr fabrication guard (T4): `_last_snr` never overwritten from a window that
  decoded zero frames; recovery frames carry last real measurement. Wire sentinel arrives
  with v4 (3.4). *Test:* executed-proof scenario keeps the peer's rung. (S)
- [x] **1.4** FER-surface floor (T6): below the +4 dB grid, curve-priced rungs are
  floor-tested (or priced unknown → error-free rule). *Test:* `select_stateless(−5,
  doppler=0.1)` never picks a rung whose floor exceeds the query; BPSK selectable below
  +4 dB with channel known. (S)
- [x] **1.5** rechunk starvation + downshift crash (T5): re-cut at the designed ack
  safe-point regardless of `on_burst` call order. *Test:* rung 0 delivered goodput >
  rung 1 in 0.4 at +16 dB — the inversion is why rung 0 exists. (M)
- [x] **1.6** CFAR statistic (impulse sanity): median over surviving cells only
  (`acquisition.py:126-136`); ratio finite under the ROC's impulsive legs. (S)
- [x] **1.7** Gate/feed constants: chase-feed reads `self.acq_gate_k` (not the module
  constant, `link.py:313`); post-1.6 re-run the ROC and re-derive k at the −8 dB design
  point per window length; reconcile artifact, comment (`link.py:41-44`), and
  `prd_acquisition_gate.md`; named margins both sides. (M) **As-built:** k = 30.0 — the
  binding 4 s leg's window is [27.7, 33.1] at −8 dB, geometric mean, ≈1.1× margins both
  sides; impulsive noise now bounded (median 1–8, q99 ≈ 240, ~1 % tail passes any in-window
  k); window-length-aware gate recorded as the open design question.
- [x] **1.8** Combiner domain enforcement (`link.py:95`): invalidate slot-keyed
  accumulators whenever SACK retirement renumbers the queue. *Test:* the s1+s3 cross-sum
  scenario leaves accumulators clean. (S)
- [x] **1.9** T/2 parity + gate-block dedup (`otalink.py:786`, review §10 cleanup): one
  gate/escalation implementation, both burst paths. (M)
- [x] **1.10** Doppler NaN guards (`doppler.py:117`; `turbo_qam.py:201` → 2L−1 +
  isfinite): NaN/degenerate estimates must fail closed (lock rungs), never open. (S)
- [x] **1.11** OLLA double-offset on drop-to-safety (`rate_control.py:525`). (S)
- [x] **1.12** Rate-operand symmetry (`link.py:328`): rx prediction uses the same
  dequantized wire value the peer selected on. *Test:* boundary-adjacent SNR sweep, zero
  tx/rx rung splits. (S)
- [x] **1.13** Session hygiene: IDLE admits CONNECT only (`turn.py:533`); CONNECT clears
  `_rx_buf`/`_rx_ooo`/`_rx_compressed` (`turn.py:662`). *Test:* stray-DATA-then-CONNECT
  delivers clean payload. (S)
- [x] **1.14** Doc corrections (measurement discipline): `RESULTS.md:187` delay-spread
  "matched" → flown-config truth; `STATUS.md:105` tap count; `comparison.md:80-85`
  deployable caveat on the span claim; `station_v0_03.md:52` stale call shape; SCO
  known-open flag → measured result (clean ≤50 ppm/pair, cliff ~100 ppm). (S)

## WS2 — Turn protocol rebuild: streaming receive **[gated, XL]**

The real fix for T1 — no window arithmetic can reach incumbent cadence; ARDOP/VARA decode
continuously and reply when the burst *ends*. Copies that structure.

- [x] **2.1** PRD: chunked/ring-buffer capture; incremental acquisition over the stream
  (the gate machinery is the detector); decode frames as they arrive; reply at
  burst-end (last frame's `end_of_turn`/count) + measured turnaround; timeout becomes a
  ceiling, not the mechanism; M7/M8 semantics preserved; failure modes (missed burst-end,
  mid-burst loss) enumerated with the 0.1 scenarios that test them.
- [x] **2.2** Owner gate memo.
- [x] **2.3** Streaming capture backend in `radio/hardware.py` (callback/ring buffer) with
  mock + 0.1 sim implementations first, sound-card second. (M)
- [x] **2.4** Incremental acquisition/decode pipeline over the stream; slot walk retired
  on the live path. (L)
- [x] **2.5** TurnSession timing rework: reply-at-burst-end, ceilings, dead docstrings
  removed; state machine untouched where possible. (L)
- [x] **2.6** *Acceptance in 0.1/0.4:* zero structural timeouts/collisions across ladder ×
  burst size; **cycle ≤3 s at burst 1 including modeled PTT** (VARA: 6.2 s; PACTOR-4's
  1.25 s requires a synchronous cycle we deliberately don't have); payload-airtime share
  ≥70% at burst ≥8; Pi-class CPU model still meets cycle or the shortfall is quantified
  as the port requirement.

### Spun off from the 2.4 review (2026-08-29, both measured-first)

- [ ] **2.x-a The Chase-transfer question** (M, measurement — scope SHARPENED by the 2.4
  fixup): the RESULTS 5/6-at-−5/−6 two-look figure was measured on the deployed
  TurboLink/ChaseRx path and does NOT transfer to the rung-8 AdaptiveLink path — 0/8 on
  AWGN even with the combiner fed 7–8/8 (delivery appears only at −4 dB: 5/8 two-look vs
  1/8 solo), consistent with the ~16 % ladder-vs-deployed framing gap CLAUDE.md flags;
  under fading+CFO at −5 dB it is 0/6 fed-on-both-paths. Sweep path × channel × SNR
  before ANY Chase claim; affects the WS7 Memory-ARQ row, the WS4 envelope story, and
  possibly the rung-8 framing itself.
- [ ] **2.x-b Chase-feed threshold decoupling [gated]** (S, design touches AdaptiveLink):
  in-session, feed failed looks at a fading-aware threshold (~10–15) instead of the idle
  gate k=30 (WS1 1.7 coupling starves the tail of the faded-look CFAR distribution —
  measured min 5.5). Poison risk already bounded by the survivors-median CFAR fix; a bad
  combine is CRC-guarded. Not to be credited for the −5/−6 fading regime until 2.x-a
  shows that regime exists.

### Field-facing defect surfaced by the 2.5 measurement (2026-08-29)

- [ ] **FD1 CostModel airtime under-count — a LIVE station defect** (M, defect fix + the
  missing cross-assert). `RungLink.frame_airtime_s = CostModel(k).transmission_s` reads
  **1.3167 s** at the anchor (`phy.py:193`) while the truly emitted anchor frame is
  **1.725 s** (`audio.size/fs`, measured) — a **0.41 s/frame** under-count (RRC brackets /
  ramp / preamble airtime CostModel omits). The live station seeds
  `TurnConfig.frame_airtime_s` from it (`station_v0_03.py:93`), feeding two consumers:
  (1) `_listen_for` sizes the **fixed** `dev.record(action.listen_s)` window
  (`turn.py:559`, `station_v0_03.py:471`) — a ≥4-frame peer reply overruns the record
  (short +0.63 s @4, +2.27 s @8) → truncate → retransmit **on air**, the exact field-run
  defect class the turn protocol exists to fix; (2) the `_max_frames` burst cap
  `by_time = 15.0/1.3167 = 11` admits **18.98 s** of real audio into the 15 s
  `max_burst_s` budget (+3.98 s over). **Does NOT self-cancel** — the WS2 sim only *hides*
  it because streaming keeps listening while the carrier is up; the deployed station does a
  fixed-length record and is not on the streaming path. Mitigations that soften it today:
  `turnaround_s` is measured-up in the handshake, replies are usually 1-frame ACKs (the
  ≥4-frame case bites bidirectional data flow), field runs pin `--max-burst` lower. Fix:
  reconcile CostModel's `transmission_s` against the real emitter and add the
  model-vs-emitter airtime cross-assert (the `test_cost_model_burst_structure_matches_what_the_phy_transmits`
  precedent — this drift is exactly the two-codebases-no-test-between-them class CLAUDE.md
  names). Deploying WS2 streaming onto the station fixes consumer (1) structurally; consumer
  (2) and the CostModel number itself still need the fix.
  - **CORRECTION (2026-08-30, attempted + reverted — read before re-attempting).** Two things
    above are imprecise, and a naive fix is WRONG: (a) the "0.41 s/frame under-count" is the
    lead+tail KEYING silence (`RungLink._bracket`, 0.3+0.1), but the station's record is
    `_listen_for(peer_frames)` = `peer_frames × frame_airtime_s + turnaround_s + guard_s`, i.e.
    it ALREADY carries +1.5 s of turnaround+guard slack; and (b) the emitted N-frame COHERENT
    burst is NOT `N × 1.725` — it shares ONE preamble and brackets ONCE, so a 4-frame reply is
    **5.355 s measured**, which `_listen_for(4)`=6.767 s already covers. So consumer (1) does
    **not** truncate on the keying silence when `_peer_burst_frames` is correct. The REAL open
    question is whether **`_peer_burst_frames` tracks the peer's actual reply size before the
    listen window is sized** — if it is stale at 1 while the peer sends ≥4 frames,
    `_listen_for(1)`=2.817 s < 5.355 s truncates. A tried keying-silence fix (`key_silence_s` in
    `_listen_for`) was reverted: it destabilised the WS0 T1 instrument (field-sim `bit_exact`
    flipped True→False, window pins 2.817→3.217 cascaded) for a defect it did not actually
    address. Re-attempt = **measurement-first**: instrument the station's real `dev.record`
    length vs the real emitted reply for a genuine ≥4-frame bidirectional exchange, confirm
    whether `_peer_burst_frames` is the culprit, THEN fix that — do not touch `_listen_for`'s
    keying-silence accounting without re-deriving the T1 numbers. Consumer (2), the `_max_frames`
    `by_time` cap over-admitting 18.98 s into a 15 s budget, is a separate real issue and stands.

## WS3 — Frame v4 **[gated, L]** — one wire break, five needs

- [x] **3.1** PRD: version+capabilities (2-bit version is saturated at 3 — this is the
  last cheap break); callsign (JA identification for any unattended TX); `snr_q`
  unknown-sentinel (completes 1.3); burst-length announcement (completes the timing
  model; kills the last-heard-count heuristic); Doppler-operand exchange in capabilities
  (kills the `--doppler` pair-misconfiguration trap). v4-only, clean break — no interop
  requirement.
- [x] **3.2** Owner gate memo.
- [x] **3.3** Implement + full framing test regeneration; 0.5 fuzz on v4. (M)
- [x] **3.4** Downstream wiring: burst length → WS2 timing; sentinel → controller;
  callsign → station config, logs, and periodic-ID policy (6.7). (M)

## WS4 — Robust mode family: control + crawl **[gated, XL]** — the envelope

One mechanism closes the two worst strategic gaps: control robustness (ours is inverted
vs every incumbent) and the −5…−20 dB@4k hole (where P4 downshifts and holds, we tear
down). VARA's FSK split / PACTOR's level-1, built from parts already in the repo
(`fsk_floor`, `robust_mode`, conv codes, `fsk_acquisition`).

- [x] **4.1** Research memo: incumbent robust-mode parameters (VARA FSK family, PACTOR
  level-1 2-tone, Mercury control mode); repo assets with their measured floors; target
  band −5…−20 dB@4k. (S)
- [x] **4.2** Waveform measurement campaign on 0.2 profiles (moderate/poor/flutter/QRN):
  candidate FER-vs-SNR curves; **own acquisition depth** (its own preamble — this is what
  sidesteps the M3b Schmidl-Cox short-frame plateau that killed the cheap ACK); select
  the control waveform (must decode at ≥ crawl depth) and 2–3 crawl rates
  (≈10/50/150 bps class) with airtimes under a relaxed robust-mode cap. Sweep, don't
  sample. (L)
- [x] **4.3** PRD: CONNECT/ACK/teardown/keepalive ride the robust waveform (control
  becomes the *most* robust thing on the wire — un-inverting us); crawl rungs appended to
  the ladder (`rate_idx` append-only); rate control at depth (floors, surface extension);
  Memory-ARQ on robust repeats — the control/data split makes repeats bit-identical
  naturally, closing the M4/M8 freshness conflict for control; cheap-ACK economics
  revisited on the new waveform (the 100%-cost ACK is the cadence structural gap).
- [x] **4.4** Owner gate memo.
- [x] **4.5** Implement: robust control link into AdaptiveLink (anchor concept becomes the
  robust mode); ladder append; establishment at depth; Chase wiring. (XL)
- [x] **4.6** *Acceptance in 0.4:* establishment at **−17 dB@4k on moderate** (P4's
  conservative establish figure); crawl delivery ≥10 bps at −15; the dip-survival
  scenario **holds the session and recovers** — the exact behavior that is currently the
  competitive verdict against us. Stretch: hold (not establish) at −20, the SCS headline.

## WS5 — PHY channel readiness (delay spread, fast fading, QRM)

- [x] **5.1** Delay-spread bench through the *deployable* on 0.2's 2/4/8.8 ms profiles:
  quantify the per-rung cliff at the flown n_taps=6 geometry. Measure before designing. (M)
- [x] **5.2** **[gated]** Geometry decision from 5.1: dense-pilot frame variant
  supporting L≈10–21; cost priced in delivered goodput at the operating points that
  matter; per-rung or capability-selected. PRD + gate. (L)
- [ ] **5.3** Implement chosen geometry. *Acceptance:* full ladder holds sessions on CCIR
  poor (2 ms/1 Hz); reduced-rate hold at 4 ms; 8.8 ms documented result (stretch —
  honesty for the P4-parity table). (L)
- [x] **5.4** Fast fading — MEASURED, acceptance met in sim (`bench_results/fast_fade_ws5.md`,
  `scripts/run_fast_fade_bench.py`, `modem/tests/test_ws5_channel_readiness.py`). WS4 crawl delivers
  bit-exact through 10 Hz flutter (0/50, rungs 16/17/18); coherent Doppler-limited only at 10 Hz
  (FER 0.14→0.30→0.44 @ 0.5/1/10 Hz), null-limited/ARQ-recoverable at 1 Hz — no collapse at 1–2 Hz.
  Selector regime gate + unknown-Doppler fail-closed already built + unit-tested. **The live
  on-air Doppler feed** (DopplerTracker → RungLink `RungRx.doppler_hz` → `sess.on_burst`) is the
  only remainder — DEFERRED with the Hamlib station track (station hardcodes `on_burst(heard,10.0,None)`).
- [x] **5.5** QRM path — MEASURED, gated proposal raised (`bench_results/qrm_ws5.md`,
  `scripts/run_qrm_bench.py`, same test file). The acquisition-gate tone-subtraction escalation
  (`otalink._subtract_tones`, C/S ±10 dB) is reachable + kept. But frame-level `excise_narrowband`
  lives only in `TurboLink`, not the coherent `QAMTurboLink` the deployable flies: the coherent stack
  survives to +3 dB SIR and **breaks at 0 dB SIR** (measured, 50 seeds). Reaching the 0 dB SIR target
  = port `excise_narrowband` into `QAMTurboLink.demodulate` behind an off-by-default flag — a gated
  receive-path change (needs a clean-channel no-regression leg on the full coherent ladder incl. 16-QAM).
  OWNER DECISION (par_scorecard decision 1b); station `--excise-qrm` CLI deferred (Hamlib track).

## WS6 — Station/ops shell (unattended-ready)

- [x] **6.1** `CatRig._run` checks returncode and raises (parity with `RigctlRig`);
  preflight failures are failures. (S)
- [x] **6.2** serve() survives device loss: catch `SystemExit` from audio resolve;
  re-resolve devices per session; recycle on any hardware error. (S)
- [x] **6.3** Forensics default-on: `--log` on by default, absolute timestamp in the start
  record, RX-audio ring dump on decode failure — a failed outing must be debuggable
  without a second outing. (M)
- [x] **6.4** Honest exits: nonzero on retry-exhaustion DONE; `more_fragments` consumed;
  analyzer encodes the "clean outing" definition the alpha gate uses. (S)
- [x] **6.5** `--session-id` defaults random, not 42. (S)
- [ ] **6.6** Busy-channel policy wired to TX decisions (post-1.6 CFAR sanity): initiator
  defers CONNECT, serve defers CONNECT_ACK, bounded backoff; tested in 0.1 with a
  third-party audio source. Winlink-gateway norm; a JA courtesy/compliance requirement
  for unattended TX. (M)
- [x] **6.7** Station ID: callsign from v4 in CONNECT/logs + periodic ID policy. (S)
- [x] **6.8** CFO-wrap guidance: preflight caution + runtime log warning as `|cfo|`
  approaches ±75 Hz; dial discipline documented. (S)
- [ ] **6.9** Call-shape parity test: a test that diffs the live loop's session-call
  sequence against the sim's — the sim/live drift class gets a permanent tripwire. (M)
- [x] **6.10 [OWNER — Hamlib track]** Wire `AdaptiveLink.engage_robust_establishment()` into
  `station_v0_03.py`'s CONNECT-failure path, so establishment-at-depth is reachable on air. The
  routing + waveform are built and proven in sim (16/16 bit-exact CONNECT at −17/−20,
  `prd_robust_mode.md`); today the trigger has **no production caller** — only the sim harness calls
  it. Owner decision 2026-08-30: the owner wires this in the Hamlib station track (it touches the
  owner's active `station_v0_03.py`). Also carry the lean callsign-less deep CONNECT (decision 1) —
  the station sends a callsign-less CONNECT when establishing on a crawl rung, then IDs on the first
  control frame. (S) (M)

## WS7 — The par gate, then the field

- [ ] **7.1** The par table (all sim/wall-clock evidence class, vs their published
  numbers, like-for-like uncompressed):

  | Dimension | Par target | Their number |
  |---|---|---|
  | Goodput vs SNR, AWGN + moderate | ≥ VARA uncompressed curve +5…+20 dB; > 5512 bps delivered at high SNR | VARA net 5629 @ ~14.5 dB; P4 5512 @ +17 |
  | Cycle / payload share | ≤3 s @ burst 1; ≥70% payload air @ burst ≥8 | VARA 6.2 s / 85%; P4 1.25 s (synchronous — not chased) |
  | Establish + hold | establish −17 dB@4k moderate; hold through the dip scenario; crawl ≥10 bps @ −15 | P4 establish ~−17.5, hold −20; VARA gears to ~−15/−20 gauge |
  | Delay spread | full ladder @ 2 ms/1 Hz; hold @ 4 ms; 8.8 ms documented | P4 claims 8.8 ms |
  | Fast fade | no collapse @ 1–2 Hz; delivery @ 10 Hz via crawl | P4 robust levels; VARA low gears |
  | QRN/QRM | no gate storm, no combiner poisoning on impulsive profiles; survive 0 dB SIR carrier | incumbents' modems blank/tolerate |
  | Protocol integrity | 0.5 fuzz: zero silent loss/deadlock over the seed corpus; 24 h accelerated serve soak clean | (table stakes) |

- [x] **7.2** `run_acceptance` extended with **section G — channel readiness** (par §7.1 rows
  measured live on the shipped links): establish/hold depth (crawl −17/−20), fast fading (crawl
  rides 10 Hz; coherent Doppler-limited), QRM (coherent clean above +3 dB SIR; 0 dB SIR = the
  gate-1b gap). Joins A–F (ladder, envelope, switches, robustness, WS2 streaming) → one command,
  one verdict, every number with its operating point. `python scripts/run_acceptance.py [--quick]`.
  This is the merge bar. (The expensive full curves — ≥100-seed floors, delay-spread sweep, 24 h
  soak — stay in their dedicated benches; G runs the acceptance-scale check and points to the docs.)
- [ ] **7.3** Field campaign (rewrite `field_campaign_v03.md` Stage 3): go to air only
  after 7.2 is green, and test **only what sim cannot**: transceiver RX chain (AGC,
  crystal filter) across the ladder, real QRN statistics vs the 0.2 profiles, real dial
  offsets/drift, real busy-band behavior, and the honest on-air goodput figure the
  comparison table is still missing. Same 400 m ↔ then NVIS ladder as before, now with
  every shipped feature armed because every shipped feature was proven first.

## Sequencing and dependencies

**WS0 starts now** (0.1 first — it must fail on current code before WS1 timing-adjacent
fixes land). **WS1 in parallel** (independent of each other; all before WS2 merges).
**WS2 and WS3 PRDs in parallel** after 0.1; WS2 implementation is the critical path.
**WS4 research/measurement (4.1–4.2) starts early** — it is the longest pole and its gate
depends on measurement, not code. **WS5.1 measurement early** (informs the 5.2 gate);
5.3–5.5 after WS2 stabilizes the substrate. **WS6 anytime** (small, independent).
**WS7.1's table is agreed with the owner up front** — it is the definition of done.

Removed from the plan, deliberately: the interim window-arithmetic patch (correct-but-slow
is v0.01 again), and any field outing before 7.2. The next key-down happens on code that
has already proven, in sim, everything a sim can prove.
