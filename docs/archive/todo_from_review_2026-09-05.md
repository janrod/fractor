# Fix program — from the 2026-09-05 engineering review

Companion to [`engineering_review_2026-09-05.md`](../reference/engineering_review_2026-09-05.md); tasks
reference its findings (R-numbers) and do not restate evidence. **P0, P1 and P2 are built and uncommitted** (P2 reviewed 2026-09-07; the re-measurement runbook is running)
(see the build records under each); P3–P4 are not started. Every item carries a proposed fix so
it can be reviewed before it is built.

**Priority tiers** are ordered by *when*, not by severity alone: P0 gates any on-air work;
P1 gates citing any number; P2 is the structural fix that stops the recurrence class; P3
depends on P1's corrected oracle; P4 is cheap and stops the drift.

**Problem-type tags** (one or more per task):
`[safety]` hardware/PTT hazard · `[defect]` plain bug, restores existing intent, ungated ·
`[oracle]` simulation fidelity · `[measure]` harness/number integrity · `[orphan]` built and
not connected · `[protocol]` link-layer behaviour · `[ladder]` rate control / cost model ·
`[phy]` · `[fec]` · `[docs]` · `[infra]` · `[hygiene]` · **`[gated]`** design change — needs
Research → Solution → Review → owner gate per CLAUDE.md before code.

**Size:** S (hours) · M (a day) · L (days). Checkboxes are working state.

---

## P0 — Ship blockers (before any further on-air work)

- [x] **0.1 Unify the sample rate across the ladder** `[defect] [phy]` (S guard, M wiring) — R1.
  *Guard now:* a test asserting `RungLink(r).fs == AdaptiveLink.fs` for every `r` in
  `session_rungs()` (fails today for 16/17/18), plus exclude non-48 kHz rungs from the live
  station's ladder until the wiring exists. *Wiring:* smaller than it looks — the resampler
  already exists (`radio/hardware.py:86-120`, `device_fs=48000`, `_resample(audio, fs, device_fs)`
  on every play/record) and is designed for exactly this; the station just hands it the
  anchor's `fs` as the source rate, so a 4 kHz burst resamples 48000→48000 (identity).
  `AdaptiveLink.transmit` returns the rung with the audio; the station passes
  `link.link(rung).fs` to `run_transaction` and `link.link(rx_rung).fs` to `dev.record`;
  `airtime_s` uses the same. Make `RungLink.transmit_burst` refuse a caller that did not ask
  for its `fs`. 48 kHz itself is the coherent modem's native rate (2400 baud × 20 sps,
  `modem/passband.py:8-10`), not a card constant — it coincides with the card's rate, which
  is why the identity resample has never been noticed.
- [x] **0.2 Make PTT release verifiable** `[safety] [defect]` (M) — R2. `settimeout(2–3 s)`
  after connect; `ptt(False)` retries with escalating timeout and **verifies** via
  `get_ptt()`; refuse `_kill_daemon()` until PTT reads false, else print and log an unmissable
  `PTT MAY STILL BE KEYED`; `close()` checks the RPRT code it currently discards. Wrap
  `set_mode_on_start` so a failure closes the daemon (`hardware.py:310`).
- [x] **0.3 Never SIGKILL a possibly-keyed station** `[safety] [defect]` (S) — R2.
  `gui/procs.py`: on SIGTERM timeout, drop RTS/DTR on the PTT serial port directly or send
  `+T 0` to the orphan daemon's port *before* any kill; print the hazard. Add
  `finally: ptt(False)` + atexit to the archived v0.01 responder or mark it non-runnable.
- [x] **0.4 PTT watchdog** `[safety]` (M) — R2. A thread or sidecar that force-drops PTT after
  a hard maximum key-down, independent of the main loop (`radio/hackrf.py:311-380`
  `TxInterlock` is the in-repo model). Add a cumulative TX budget to `serve()`.
- [x] **0.5 Log the PortAudio xrun flags** `[defect] [infra]` (S log, M ring) — hardware §.
  Capture `sd.wait()`'s return at `hardware.py:134,141,156` into the `rx` JSONL record.
  Follow-up: promote `pi_bench_node.py`'s callback-with-accounting capture into
  `SoundDeviceAudio` (the `radio/streaming.py` contract, WS7.3).
- [x] **0.6 Size the listen ceiling from the rung in use** `[defect] [protocol]` (S) — R1
  sibling. Recompute `cfg.frame_airtime_s` from `link.link(link.rx_rung).frame_airtime_s`
  when `rechunk` lands (same shape as R30's fix — arguably part of that change). Then derive
  the ceiling from the announced `burst_len` × that rung's airtime.
- [x] **0.7 Engage robust routing on the responder** `[defect] [orphan]` (S) — R1 sibling.
  Trigger `engage_robust_establishment()` from a bounded IDLE-miss count, not from
  `TurnState.CONNECTING`, so both ends can route control robustly as `wallclock_sim` does.
- [x] **0.8 Preflight fails closed** `[safety] [defect]` (S) — hardware §. Voice-mode readback
  and no-frequency-readback become hard failures unless `--allow-voice-mode` /
  `--no-preflight` is explicit; or auto-apply `--set-mode` and re-verify.
- [x] **0.9 Make `MockAudio` able to see R1** `[measure] [defect]` (S) — hardware §.
  `MockAudio.record` truncates/zero-pads to `round(seconds*fs)` and asserts the requested
  `fs` matches the `fs` the audio was produced at, so `--dry-run` cannot print `WIRING OK`
  over a cross-fs burst or a too-short window.

### P0 build record (2026-09-06) — built, reviewed, **uncommitted**, owner to gate

All nine landed through verify → design → design-review → build → adversarial review
(memos, build spec and reviews under the session scratchpad; summary in STATUS.md). Fast gate
green with every new test. Per CLAUDE.md the design-touching items below merge only on the
owner's tick; everything is uncommitted so a veto is a `git checkout`.

- **0.1** built both ways: the ladder filter is **default-on** (live station carries the nine
  48 kHz rungs — the Stage-1 configuration) and the cross-rate wiring (`AdaptiveLink.capture_fs`,
  `receive(fs=)`, `RungLink.receive_burst(fs=)` tripwire, per-rung `fs_tx` in `live()`/`dry_run()`)
  is behind **`--allow-cross-fs`**, default off. Records at the card rate, resamples per candidate
  rung (a 4 kHz capture would irreversibly lose the coherent band). *Design-touching: the flag.*
- **0.2** `op_timeout_s=3.0` / `unkey_timeout_s=6.0`; a timed-out `_send` drops and poisons the
  socket (the desync that made `ptt(False)` report success on another command's `RPRT 0` is
  gone); `release_ptt` with a 12 s hard deadline and `get_ptt()` verification; `run_transaction`
  fails closed (`PttNotReleased` → exit 3, terminal); `close()` verifies then kills the daemon
  regardless. Banner on UNVERIFIED only (ASSUMED is the normal verdict for VOX/serial/legacy
  CAT). *Design-touching: the escalation and `prd_hamlib_rig.md` §3.2.2 → "never stop the
  daemon before attempting and verifying un-key".*
- **0.3** GUI `stop()` never SIGKILLs (`clean`/`terminated`/`unresponsive`); `force_kill(confirmed)`
  is the single kill path and SIGTERMs the announced daemon after; quitting the cockpit never
  kills; `--set-mode` no longer emitted with `--legacy-cat`. Archive v0.01 responder refuses to
  run without `FRACTOR_ARCHIVE_TX=1`. The **un-key probe is deferred to P1** (its serial branch
  rests on the unsigned `prd_hamlib_rig.md` §5 bench gate).
- **0.4** `PttWatchdog(Rig)` wrapper, one daemon thread, latching trip → `TxArmError` → exit 4,
  `max_key_s = 1.5·max(max_burst_s, worst_frame) + 5` = 27.5 s on the default ladder. The
  **cumulative TX budget is deferred to P1** (a policy knob with no measurement behind it).
- **0.5** `sd.wait()` flags surfaced as `SoundDeviceAudio.status_dict()` / `xruns`; JSONL `rx.xrun`
  and `session.xrun_flagged_calls` — flags, never counts (the blocking API OR-accumulates).
- **0.6** `TurnConfig.airtime_of_rate` + `cold_start_frame_airtime_s`; `_peer_rate_idx` off any
  decoded frame; `rechunk(k, max_burst_frames, tx_frame_airtime_s)`. **Widening only** in both
  `_listen_for` and `_max_frames`: a crawl peer gets its 14.6–94.8 s window, but a fast coherent
  rung does not tighten the ceiling or grow the burst (rung 0 would move 11→16 / 4→15 on the
  default station — unmeasured, deferred until `wallclock_sim` wires `airtime_of_rate`; pinned by
  `test_burst_cap_uses_the_tx_rung_airtime_not_the_anchor`). `rate_idx` off the ladder falls back
  to the constant instead of crashing (R17).
- **0.7** an IDLE robust-capable station always scans the robust candidates; a decoded robust
  CONNECT/CONNECT_ACK sets `_robust_engaged` (evidence, not a miss counter). Reachable only with
  `--allow-cross-fs --robust-establish`; the station now **prints** when `--robust-establish` is
  inert.
- **0.8** `PreflightReport`, five codes (`cat-dead`, `no-freq`, `already-keyed`, `mode-mismatch`,
  `voice-mode`) checked in that order; capability-aware via `\dump_caps` on its own socket;
  `--allow-voice-mode` / `--no-preflight`; exit 2 re-listens after 15 s; a block whose release
  is unverified exits 3. **`is_data_mode` excludes RTTY/RTTYR** (rig-generated FSK; counting
  them made the TS-2000 false-positive guard unreachable and named RTTY as the mode to set —
  caught by the final review). *Design-touching: a station that used to transmit now refuses.*
- **0.9** `MockAudio(device_fs=)` models the card; `record` honours `seconds`/`fs`. This is a
  guard for 0.1, not an R1 detector (the station hands the mock one consistent wrong number).

**Deferred from the P0 memos (now P1/P2, see below):** GUI un-key probe; cumulative TX budget;
`streaming_rx.py:255` / `wallclock_sim.py:702` cache `link.fs` (same latent cross-fs defect);
`run_station_sim.py:80` mirror; `wallclock_sim` responder-side `engage_robust` + `airtime_of_rate`
wiring (needed before the fast-rung burst growth can be measured); `prd_hamlib_rig.md` §3.2(1)
backwards; `field_runbook_gui.md:119-122` Stop description; watchdog's first release attempt
shares the main thread's socket (reconnect first); `HamlibRig.close()` skips un-key when the
socket is already dropped; `TEARDOWN_BUDGET_S` omits the 5 s watchdog join (worst 23 s vs 20 —
false alarm only, no hazard).

## P1 — Measurement integrity (before citing any number again)

- [x] **1.1 One noise helper, physical convention** `[oracle] [measure]` (M fix, L re-run) —
  R3. Export `snr4k_noise_sigma(sig_power, snr4k_db, fs)` (from
  `channel_sim.profiles.awgn4k_sigma2`) taking power **before** the fade; route all 19 sweep
  sites through it and delete local copies. Re-run `run_breakpoint_sweep` first as the
  bellwether; if the Phase-2 curve moves by the measured ~3–4 dB, restate every fading FER
  number, `FER_SURFACE` first (regenerate via `run_goodput_selection_campaign`). Label the
  convention change in RESULTS.md with a date.
- [x] **1.2 Fix the three wrong 4 kHz conversions** `[measure] [defect]` (S) — scripts §.
  `run_rolloff_sweep.py:93`, `run_acq_gate_roc.py:44,54`, `run_acq_gate_field_regression.py:109`
  → the 1.1 helper. Expect to restate `RESULTS.md:101` (acquisition floor ≈ −8.5 → ≈ −5.2
  dB@4k; the 3.5 dB margin becomes ~0.2 dB) and revisit the `--acq-gate` k window in
  `prd_acquisition_gate.md` §6.
- [x] **1.3 Fix the Watterson generator's periodicity** `[oracle]` (M) — R11. Synthesise the
  tap process at a low rate over a span ≫ T, take a random segment, interpolate to `fs`; add
  a level-crossing-rate test against the Rice closed form. Then make successive `apply()`
  calls continuous (carry the process across frames) so `DopplerTracker` is exercised on the
  channel it assumes, and bind an advancing RNG in `make_profile` (or document single-shot).
- [x] **1.4 Re-measure the two dead link-layer harnesses** `[measure] [defect]` (M) — R5.
  `run_turn_sim.py`: symmetric compression on both arms, realistic prose payload
  (`prose_payload`), a test asserting both arms put the same bytes on air.
  `run_burst_sizing.py`: `compress=False` or an incompressible payload sized to ≥64 frames;
  delete the hardcoded conclusion at `:77`; derive it from the data. Retire
  `RESULTS.md:134-136` and its two downstream citations until re-measured.
- [x] **1.5 Non-vacuity assertions as a pattern** `[measure]` (S) — R5. Every sweep asserts
  the swept variable produced non-identical results (`len(set(means)) > 1`) and exits
  non-zero otherwise. Apply to `run_burst_sizing`, `run_turn_sim` §2, and the four
  artefact-less headline harnesses (`run_floor_mode_validation`, `run_deep_floor`,
  `run_floor_throughput_ladder`, `run_highrate_ldpc_validation`) — each also gains
  `--out results/<name>.json`.
- [x] **1.6 `run_acceptance` partial runs and the SNR gate** `[measure] [defect]` (S) —
  measurement §. Record `sections_requested`/`sections_run`/`quick`/`argv` in the JSON;
  verdict reads `k/7 SECTIONS PASS (n SKIPPED)`; non-zero unless all seven ran and passed
  (`--allow-partial` to override); partial runs default to a different path. Gate
  `abs(snr_error_db) ≤ tol(snr)` in envelope and robustness with a tolerance schedule
  derived from what rate control needs, not from observed values. Derive §G's pass count
  from the claimed per-rung FER at a stated confidence; raise n until the test has power.
- [x] **1.7 Like-for-like PACTOR-4 comparison** `[measure] [docs]` (S) — measurement §.
  Compare our net delivered rate to their 5512 net *or* our raw rung rate to their 7500
  coded raw; stop labelling 5512 "raw"; report `(best_raw_bps @ snr, best_wire_bps @ snr)`
  as a pair so the 1.7× throughput drop at rung 0 is visible in the artefact.
- [x] **1.8 Statistical adequacy on the A-table** `[measure]` (M) — measurement §. Sweep §F
  over ≥8 seeds with median + Wilson interval per cell; add a fading leg to §F; print the
  rule-of-three upper bound beside every `k/n`; derive A3's allowance from the modelled
  terms rather than 3% above the observed value.
- [x] **1.9 `StatChannel` calibrated against the PHY** `[measure] [gated]` (M) —
  measurement §. Cross-assert its `p_decode` curve against `FER_SURFACE` per rung within a
  stated tolerance; refuse to model a rung with `fer_key=None` rather than fall back to the
  floor constant; label every `StatChannel` result `model-sim`.
- [x] **1.10 Streaming model keep-up check** `[measure] [oracle]` (S) — measurement §.
  In `wallclock_sim`, if `detect_polls × detect_per_slot_s × cpu_factor > burst_airtime_s`,
  charge the overflow as post-capture latency (or fail loudly); report the keep-up margin.
- [x] **1.11 Small measurement defects** `[measure] [defect]` (S) — `make_hf_channel`
  measures signal power before the echo (`tnc.py:96`); `run_turn_sim` §4 passes on zero
  delivery; `run_goodput_cost_model` §1 validates against transcribed literals (call the
  emitter live, as `test_two_station_sim.py:249` does); `run_station_sim` `wire_bps` counts
  compressed payload (instrument `TurnSession` or rename); `par_bench` documents its
  common-random-numbers seeding; JSON `"point"` strings carry `"evidence": "sim"`.

### P1 additions — deferred from the P0 build (2026-09-06)

- [x] **1.12 Cross-fs in the streaming path** `[defect] [phy]` (S) — `arq/streaming_rx.py:255`
  and `arq/wallclock_sim.py:702,732` cache `self.fs = link.fs` (the anchor's) — the same latent
  R1 defect 0.1 fixed on the station. Route through `link.capture_fs` and `receive(fs=)`; mirror
  `scripts/run_station_sim.py:80` the same way so it stays a mirror.
- [x] **1.13 Wire `airtime_of_rate` into `wallclock_sim`** `[measure] [protocol]` (M) —
  `build_stations` does not set it, so the wall-clock instrument runs the pre-0.6 arithmetic
  and cannot measure the fast-rung burst growth 0.6 deferred (rung 0: 11→16 / 4→15 at the
  default). Wire it, drop the responder-side manual `engage_robust_establishment()` and the
  worst-case `frame_airtime_s` inflation (0.7/0.6 make both redundant), then **measure** the
  cadence with the widening removed vs kept. That measurement is what un-defers the growth.
- [x] **1.14 Watchdog release must reconnect first** `[safety] [defect]` (S) — `PttWatchdog._run`
  → `release_ptt(self.rig)` → `_send` on the live `_sock`; `_reconnect()` only after a failure.
  A trip while the main thread is inside `_send` interleaves two threads on one socket — the
  desync B1 killed, across threads. `_try_reconnect` before the first attempt; bind `sock =
  self._sock` locally in `_send` so a concurrent drop raises `RigError`, not `AttributeError`.
- [x] **1.15 `HamlibRig.close()` un-keys even when the socket is dropped** `[safety] [defect]`
  (S) — `if self._sock is not None:` guards the whole release; a poisoned rig goes straight to
  `_kill_daemon()`, the one state where PTT is most likely still on. One `_reconnect()` +
  bounded `T 0` while `_proc` is alive.
- [x] **1.16 `TEARDOWN_BUDGET_S` includes the watchdog join** `[safety] [hygiene]` (S) — worst
  path with a trip in flight is 12 + 5 (join) + 3 + 3 = 23 s vs the 20 s budget and 22 s GUI
  grace: a false "teardown overran" banner and a `terminated` instead of `clean`. Bound the
  watchdog's own release at `RIG_CLOSE_BUDGET_S` or fold 5.0 into the budget and raise
  `SIGINT_GRACE_S`; the constant and the code must agree.
- [ ] **1.17 GUI un-key probe** `[safety] [gated]` (M) — the four-branch probe (rigctld port,
  legacy CAT, raw serial RTS/DTR, VOX) deferred from 0.3. Its serial branch rests on the HUPCL
  question that is the **unsigned** `prd_hamlib_rig.md` §5 bench gate. Sign §5 first, then
  build; every failure mode degrades to "unknown + manual recovery", which P0 already prints.
- [ ] **1.18 Cumulative TX budget** `[safety] [gated]` (S) — `tx_budget_s` / `--tx-budget-s`
  deferred from 0.4: a policy knob that silently stops an unattended station mid-campaign, with
  no measurement behind the number. Owner names the duty-cycle requirement first.
- [x] **1.19 P0 docs follow-through** `[docs]` (S) — `prd_hamlib_rig.md` §3.2(1) says a signal
  that kills the station "reaps rigctld too"; `start_new_session=True` detaches it (measured:
  the daemon survives SIGKILL with PTT asserted). §3.2.2 reworded per D-3. `field_runbook_gui.md:
  119-122` describes the old Stop. Both dry-run runbooks quote SNRs that move ≈10.8 dB under
  0.9. GUI imports the `EXIT_*` constants and banners 3/4.

### P1 build record (2026-09-06) — built, reviewed, **uncommitted**, owner to gate

Same playbook as P0 (verify → design → design-review → build → adversarial review; four lanes,
E/F/G/H). Fast gate **1398 passed** (up from 1201; `scripts/` now in `testpaths`), the two
long files run in-lane (wallclock 107, par_bench green). Design-touching items are marked ◆.

- **1.1** ◆ one helper (`channel_sim.awgn.tx_power` / `snr4k_noise_var(band=)` /
  `add_snr4k_noise`, `tx_power` positional so it cannot be forgotten); 16 sweep sites switched to
  the **transmit-power** convention, 4 diagnostics kept per-frame normalisation and now say so
  (`snr_convention: instantaneous`), 1 site refuted; import-identity + narrow-regex recurrence
  guard. Verified: rung 8 / `good` / +3 dB reads FER **0.255** vs **0.000** under the old
  convention at the identical operating point (review and Lane E independently).
- **1.2** the five wrong 4 kHz conversions (three scripts + the two acquisition tests that
  reproduced the defect they guard against). The ROC/CI probes are relabelled to their realised
  −3.23 dB@4k; **§6's k window is empty at a true −8 dB** — gated question for the owner, nothing
  moved.
- **1.3** ◆ Watterson generator rewritten (low-rate synthesis over ≥8 coherence times, spline
  up), `continuous=True` by default, `make_profile` advances its fade. The shipped generator
  produced **zero level crossings in 2070 s at fd 0.1** — `good` was a static draw per frame.
  New generator is 0.42× the cost.
- **1.4/1.5** both harnesses repaired and non-vacuous (`scripts/_sweep.assert_varies`, now
  family-wise after the runbook caught an all-zero floor row): burst vs stop-and-wait reads a real
  **1.97–2.83×**; `run_burst_sizing` sweeps 73 frames where it had 1. Four headline harnesses now
  write artefacts.
- **1.6** ◆ acceptance `meta` provenance (`git_rev`, `dirty`, `fs_model`, `seeds`), `k/7 SECTIONS
  PASS (n SKIPPED)`, partial runs to a separate path; the SNR gate with a **derived** tolerance
  schedule (0.5 / 1.0 / 2.0 dB from `margin_db`, rung spacing and the quantiser); §G on a
  binomial plan (n=8 at α=0.01 → d≥5/8; `--deep` n=28 → d≥23) — **a loosening** of the
  establish/hold rows, recorded in STATUS.
- **1.7** ◆ the PACTOR-4 block is literal-free and like-for-like: raw 5554 vs 7500 coded raw
  (0.74×); delivered 1035 @ +10 vs 5512 net @ +17 (0.19×, lower bound). Prose retreat is runbook
  step 8.
- **1.8** `--full` sweeps 8 seeds with Wilson/rule-of-three on every proportion; A3's allowance
  derived (4.47 s); a `ccir_moderate` fading leg. **Owner item:** A4 reads 6/8 clean at 8 seeds
  (the A-table had only ever run seed 1); default `--quick` gate unchanged.
- **1.9** NO-GO as written: `StatChannel` disagrees with the surface by up to 0.96 and 11/19
  rungs have no surface row incl. the anchor. Shipped: the calibration instrument
  (`scripts/run_statchannel_calibration.py`) and the **`model-sim`** evidence class on the seven
  RESULTS rows. G-7c deferred past the surface regeneration.
- **1.10/1.11** keep-up margin reported (0.32×cpu_factor law, breakeven cpu 3–4), overflow charged
  as latency; the six small defects.
- **1.12/1.13** cross-fs de-cached in `wallclock_sim` (a rung-18 emission is now charged 45.8 s,
  not 3.8) and `streaming_rx`; `airtime_of_rate` wired into the sim and the responder-side
  `engage_robust` knob deleted (P0 0.7's latch carries it). The deferred fast-rung burst growth
  now has its measurement harness designed; its `TurnConfig` selector is P2.
- **1.14/1.15/1.16** the watchdog releases on a **private** rigctld connection (race reproduced
  16/20 → 0/20); `close()` un-keys a poisoned rig; `TEARDOWN_BUDGET_S = 25.0`, GUI grace 27.0,
  measured worst path 18.0 s.
- **1.17/1.18** gated memos in `prd_hamlib_rig.md` §8: 1.17 not buildable until the §5 bench
  observations are made (four named, per adapter); 1.18 recommend won't-build (no requirement
  exists). Remain open.
- **1.19** docs follow-through; (c) REFUTED — the runbook dry-run figures do not move on the
  default ladder.

**Adversarial review (P1):** one must-fix, repaired — `run_rolloff_sweep` fed real audio into the
complex channel without the analytic bracket (2.8 dB), hidden by the old convention. Should-fixes
folded in: `model-sim` prints on the three `StatChannel` harnesses; `run_station_sim` through the
shared artefact envelope. Carried to P2: `streaming_rx.py:637` three-argument `rechunk` (P2-D);
`_listen_for` pricing from the peer's *last* rung, which on the blocking receiver can truncate a
17→18 downshift (P2-B, frozen file); the `watterson` short-request geometry blow-up.

**Re-measurement runbook status (owner-scheduled per the spec; run because the owner granted the
machine):** step 2 bellwether **PASSED** (breakpoint thresholds good 4→10, moderate 6→12 dB Eb/N0,
the predicted +6); step 3 surface regenerated (480 pts × 512 blocks; FER≤1% points move +6–10 dB
on `good`; **no error-free rung below +18 dB@4k**) — **installed 2026-09-07 after P2's gate**
(`arq/fer_surface.py`); three rate-control tests that pinned the old surface's operating points
are re-derived, not loosened; step 6 sweeps run at default and published N (ceiling N=16,
eq-geometry N=128, floor family N=40/60: **holds**); step 1 relabelled the ROC artefact
(additive block in `results/acq_gate_roc.json`; floor −8.5 → ≈ −5.2 dB@4k; `prd_acquisition_gate.md`
§6.5); step 4 station sim 5/5 bit-exact under the new surface, and the 20 kB run found the
+22 dB wire rate (1037 bps) *below* +10 (1305) — the first DATA burst is cut at k=972 before the
report moves the TX to rung 0 (k=1458) and flies at the anchor (13.8 s vs 3.4 s); no failure, no
retransmit; a block-boundary cold-start cost the cost model has no term for, owner item in STATUS; step 7 retired the four goodput rows and their eleven downstream sites;
step 8 restated the ceiling-on-fading, goodput-selection, floor, delivered and PACTOR-4 rows in
`RESULTS.md`/`README.md`/`STATUS.md`/`CLAUDE.md` with the lower-bound caveat. Step 5 (`--full` acceptance, 8 seeds,
per-rung fs, 1283 s) on the final tree: **6/7 sections pass** — ladder, envelope, switches,
robustness, channel readiness (§G establish −17 / hold −20 dB@4k 8/8 each); `ws2_streaming`
fails only on A4's zero-timeouts clause at **6/8 clean seeds against a ≥ 7/8 rule** (payload
share 0.77 ≥ 0.70 passes) — the owner item already recorded in STATUS, reproduced. Step 7's
harnesses print only (no artefact); re-run 2026-09-07: `run_turn_sim.py` reads 1.97–2.83× at
30 dB@4k / 0.05 Hz, and `run_burst_sizing.py` **exits 1 on its own verdict** — the adaptive rule
is at 0.77–1.00× of the best fixed burst per row and 13% below a fixed 16 overall, so its
"no bad row" claim fails; the harness reports the refutation itself (`RESULTS.md` §goodput
retirement note, `STATUS.md` P2 owner gates). Logs in the session scratchpad; `results/` other
than the ROC relabel is untouched — installing `station_sim.json`/`acceptance.json` is the
owner's call with the commit.

## P3 — OLLA outer loop wired (2026-09-07, gated; closes R8 r1)

- [x] **Wire OLLA into the live station** `[phy] [orphan] [gated]` — `RateController.observe` was
  built but `known_dead`; `AdaptiveLink.observe_delivery` now drives it from each turn's ack
  outcome (`frames_delivered`/`retransmits`) in all three loops, correcting the flown point
  (`_tx_point`), so rate control closes on observed delivery. The safety net the wide-rung storm
  needed. Converges 9/300 → 250/300 on the over-priced-rung case; neutral where the surface is
  right. **Adversarial-reviewed** (`scratchpad/olla/review/`): must-fix applied — correct only
  where identifiable (the waterfall's slope); rest above it and where the surface can't price
  (unknown Doppler, floored rungs), so the offset cannot drift up and over-promote. `olla_outer_loop`
  → `required`. Fast gate green (1561). **Then tested end-to-end against the wide rungs** and found
  INSUFFICIENT: with the wide rungs re-added in-process (`scratchpad/olla/wide_olla_experiment.py`)
  OLLA delivered the same as off (+16 r4/5 2/6, +22 r7/8 0/6) — a short transfer storms and
  exhausts the retry budget before OLLA converges. So OLLA is a safety net for SUSTAINED paths,
  not a fix for open-loop over-reach on a short transfer. The wide rungs' necessary unblocker is
  therefore re-measuring the surface through the station chain (candidate 1), and/or a
  start-conservative selection policy that never opens on the aggressive rung (a new candidate,
  design-touching). The wide rungs stay reverted.

- [~] **Option 2: delivery-gated rate climbing — BUILT, MEASURED, REVERTED (2026-09-08)** `[phy]
  [gated]` — climb the rungs the way the incumbents do (open safe, climb one rung per confirmed
  burst, drop+cooldown on a sustained stall, driven by OLLA's ack signal). Prevents the wide-rung
  storm **within a block family** (+22 dB 0/6 → 6/6 on a 4 kB transfer), but DEADLOCKS crossing the
  k=972 → k=1458 block boundary mid-stream on a long transfer (821 bps / fail on the shipped ladder
  vs 1886): the rung change is immediate while the block re-cut is deferred, so tx flies old-cut
  frames at a retargeted rung while rx listens at the new one, nothing decodes, the re-cut never
  applies. Same multi-block fragility the v5 RF review named. **Reverted** to the OLLA commit;
  design + finding in `scratchpad/climb/`. **Next piece: the mid-stream block-transition fix** (make
  a rung change atomic with the re-cut — hold the old rung until it applies), smaller than full v5,
  unblocks Option 2 and mid-stream rate changes generally; then re-land the climb. Or do v5.

## P3-pre — Cold-start anchor burst (built) + v5 byte-position ARQ (designed, owner-gated)

- [x] **Cold-start anchor burst fix** `[protocol] [defect] [gated]` — the initiator's first DATA
  burst flew at the anchor because `TurnSession.on_burst` ingested the peer's report and built
  the response in one call, before the loop's `rechunk` recorded the re-cut. Split into
  `ingest`/`advance` (wrapper kept for every caller); the three deployed loops re-cut before the
  build **only across the same sample rate** (`AdaptiveLink.tx_on_anchor_fs`). Measured
  +22 dB@4k 1037 → 1886 bps, airtime 27.8 → 15.3 s, first burst rung 0; +10 unchanged. Owner-gate
  (call-order change). Tests: `test_first_data_burst_is_cut_at_the_peer_reported_block_not_the_anchor`,
  `test_on_burst_still_equals_ingest_then_advance`.
- [x] **`AdaptiveLink.receive` NaN-on-decoded-nothing** `[defect]` (not gated) — a window that
  decoded nothing returned the SNR measured on the rung it *tried*; a 4 kHz crawl burst scored on
  the 48 kHz coherent rung reads ~10.8 dB off and drove the rate loop into a runaway (surfaced by
  the cold-start re-cut on the cross-fs test ladder). Now returns NaN, honouring the ON_BURST SNR
  contract. Test: `test_a_window_that_decodes_nothing_reports_no_snr_not_a_fabricated_one`.
  **Left open:** the cross-fs measurement path should measure SNR at the rung actually *received*,
  not the one expected — a separate question, tied to the k=96 crawl tangle below.
- [~] **Wide high-rate rungs — BUILT, MEASURED, REVERTED (2026-09-07)** `[ladder] [phy] [gated]` —
  appended r4/5·5/6·7/8 (k=1539/1620/1701) at 19/20/21 with the wire-safe append rule and a
  `session_rungs` ordering fix (rung 8 stays the anchor), validated the codes
  (`scripts/run_highrate_wide_rungs.py`: AWGN-clean for r4/5·r5/6, a shallow floor for r7/8), then a
  station-chain seed sweep **reverted the whole thing**: the goodput controller, pricing on the
  current surface, over-reaches into them and the session regresses (good/0.1 Hz, 4 kB × 6 seeds:
  +16 r4/5 **2/6**, +22 r7/8 **0/6**, vs **6/6** everywhere with no wide rungs). The surface FER is
  optimistic for thin-margin high rates vs the real chain (CFO + acquisition), and OLLA
  (`RateController.observe`) is `known_dead` so the controller cannot correct. **Unblock:** re-measure
  the surface THROUGH the station chain, and/or wire OLLA, and give r7/8 a floor-free code. Full
  evidence + table in STATUS "Wide high-rate rungs". Reverted clean (19 rungs); the harness + a
  finding note at the revert site in `rate_control.py` are kept. This is also why **v5 stays parked**:
  its multi-block-ladder premise is not merely unbuilt, it is not yet safe to build.
  --- ORIGINAL PLAN (kept for when it is re-attempted): ---
  the FER surface measures `wide-16qam-r45/r56/r78` as the goodput winners on `good`
  (3093/3800/4046 bps) but they are not `OperatingPoint`s in `DEFAULT_LADDER`, so the deployed
  controller cannot pick them (the gain is stranded). **Research done:** the codes are constructible
  (`fec.qc_ldpc.make_qc_ldpc` at r4/5, r5/6, r7/8, n=1944 → k≈1555/1620/1701); they extend the ladder
  upward (faster, higher-SNR, good-channel `max_doppler_hz`-gated), selected on **goodput not
  error-free** (none goes error-free below +21.8 dB@4k on `good`, per the re-measured ceiling row).
  **Gate before code (ladder change):** (1) build + validate each high-rate QC-LDPC (waterfall on the
  good Watterson, N≥256, transmit-power convention; error-floor check — the reason we use purpose-built
  QC-LDPC over a punctured 1/2 code); (2) add them as `OperatingPoint`s with `fer_key`/`block_bits`/
  `max_doppler_hz`; (3) reachability row so the goodput controller reaches them on the station;
  (4) **measure `rechunk`'s transition cost across the new block sizes** on `run_station_sim.py` — this
  is the number that decides whether v5's wire break is ever justified (the cold-start fix handles the
  first-burst case same-fs; mid-transfer transitions still re-cut and drop the ooo buffer). Re-run the
  goodput campaign + station sim to confirm the delivered gain lands on the deployable, not just the
  surface.

- [ ] **v5 byte-position ARQ — PARKED (2026-09-07), pending the wide rungs.** designed on paper only,
  `scratchpad/v5/prd_byte_position_arq.md`. Baseline copied: TCP byte-sequenced stream + RFC 2018
  byte-range SACK + STANAG 5066's decoupling of the acked unit from the transmission. Deletes
  `rechunk`/`_pending_k` and the F2 stale-ack corruption class; a rate change costs nothing.
  **+16 bits/frame** (seq/ack 8→16-bit byte offsets), header 72→88. **Owner gate before any code —
  the design forks the wire format and cannot start until these are answered:**
  - **P1 blocker:** a v5 DATA header (88) + CRC (16) = **104 bits > the k=96 robust crawl block**.
    v5 DATA cannot ride rungs 16/17/18. Resolutions: compact sub-header on the robust family / the
    robust family keeps v4-style narrow indexing (format forks) / exclude the robust family.
  - O1 offset width (16-bit mod vs 24/32-bit absolute); O2 SACK encoding (stride-bitmap vs true
    byte-range); O3 whether `rechunk` is deleted vs thinned; O4 the F2-deletion evidence bar
    (the `rate_change_midstream` fuzz merge gate); O5 compression scope; O6 a "Superseded" stamp
    on §5c/Decision-2's now-stale "one block size" premise.
  Milestones land the wire behind `version=5` with `known_dead` reachability rows; the station
  keeps emitting v4 until the final flip, so a half-built v5 never flies.

## P2 — Close the recurrence class, and the correctness defects

**P2 build record (2026-09-07, uncommitted; owner to gate).** Four lanes built from
`scratchpad/p2/build_spec.md` (D-1…D-17), each lane report on disk. Fast gate: **1548 passed,
8 xfailed (all `strict=True`)**, exit 0, against 1398 post-P1. Final gate on the finished tree (must-fixes applied, surface
installed, three rate-control tests re-derived, docs restated): **1550 passed, 7 xfailed**, exit 0. `fec` + `channel_sim`: 227 passed.

- **Lane A — reachability register (2.1) + orphan dispositions + station wiring.**
  `scripts/tests/reachability.py` (21 rows; 4 `known_dead` / 7 `parked` / 8 `required` / 2
  `opt_in` after A4's six flips) walked from `station_v0_03.py` by import closure (pinned at 44:
  the delta from A0's 43 is `modem/fsk_passband.py`, imported by D5c's floor call sites — measured
  by edge removal, mtimes and graph, not assumed). Six `PARKED:` banners, `RateController`
  `_last_point`. Station: `declared_doppler` written (was the 255 sentinel on every wire), a
  `peer` JSONL record (`peer_callsign` — `callsign` is meta and the GUI strips it), `k_of_rate`
  raising off-ladder (a `None` would have cleared `_rx_ooo` under B1's guard — the 2.4 defect by
  another route), `--excise`, the responder `listen_s` workaround deleted, `state` label from
  `is_listening`, the OLLA "backstop" docstring claim struck (`observe` still has no caller).
- **Lane B — protocol correctness (2.4, 2.5, 2.6, 2.9).** Foreign-rung guard in `_on_frames`
  (unknown rung = unchanged, not stored); `frame.py` masks → `ValueError`; fuzz `p_foreign_rung`
  (60/60 clean at p=0.05, `k_of_rate` made to raise or the op is inert). DISCONNECTING needs an
  ACK; zero rung cap ≠ unbounded (was 15 frames); responder `start()` returns the real ceiling;
  `from_bits` per D-2. Chase: slot eviction + `chase_evictions`, clear trigger widened to "our
  ack state changed" (falsifier `v25i.py`: purity 83.5 → 88.0%, all of it (c); (a) measured inert),
  `transmit` stamps copies. `TurnConfig.__post_init__`, `burst_airtime_pricing="widen"`,
  `wire_bytes_sent`, `session_closed` paired with fuzz invariant 5 `idle_responder_keyed`.
  Frozen instrument re-run: 135 passed. **Two escalations, not landed** (below).
- **Lane C — modem defects (C1–C8).** BP NaN → `success=False` (C1); one `MMSE_RIDGE`;
  `DOPPLER_MIN_SNAPSHOTS` + `n_snapshots`/`record_span_s`; `FALLBACK_NOISE_FRACTION` with its
  measured error; OTA C4/C5. C7: `cfo_capture_hz`/`cfo_wrap_resolved` on `OTARxInfo`; the
  ±75 Hz-vs-±150 Hz docstring corrected (+120 Hz dial → −32.9 Hz at metric 0.982, a silent
  failure); the wrap-candidate scan, **default ON**, 90/120/150/−120 Hz now decode. Cost:
  **0.55× (rung 8) / 0.93× (rung 3) / 0.88× (rung 0) of one `receive_burst` per frame, 10.0% of a
  16-frame rung-0 burst** (laptop, `process_time`, pinned, 5 reps, dial 0 Hz) — the memo's ~2%
  used the cloud container's slower decode as denominator. C8: `noise_var` derived from the
  measured SNR per frame (contingent on D5).
- **Lane D — streaming receiver + SNR estimator (2.7, 2.8, 2.10, 2.11).** Pre-allocated arena
  (250 concatenates → 0 at the deployed poll), carrier tracker latched behind `carrier_seen`
  (shallow-fade 4–10 dB stop at 5.200 s vs a 4.145 s true end — fixed), `receive_window` 89
  statements/nesting 6 → 7/1, the announced guard deleted. D5: `noise_band_hz=` — N0 measured
  in the waveform's own −3 dB band: **+9.52 dB** reported-SNR error removed through an SSB
  receive filter at fs 48000, bit-identical to the flat form on white noise at the deployed
  0.30 s gap (a 4σ significance gate decides). `field_campaign_v03.md` §Calibration pre-step.

**Escalated to the owner's gate (built or analysed, not merged on a session's judgment):**
- B/E1 the recovery-listen `seize_grid_s` grid — verified (min gap 0.800 s = Q/2 over [1..64]²
  at four airtimes vs today's 0.000 s tie), **reverted** because it re-pins the frozen wall-clock
  instrument (`initiator_window_s` 2.817 → 3.200 s). Kept as `xfail(strict)`.
- B/E2 the duplicate-CONNECT guard — the spec's premise is false here (a foreign-id CONNECT is
  admitted only in IDLE); the edit reverses two transfer-concatenation guards. Not taken;
  candidate: defer the wipe to the next DATA keyed on `seq`. `xfail(strict)`.
- C7 default-ON at the measured cost above (levers measured, not shipped: drop the confirmation
  pass ≈ ¼; stride the ranking loop 40.0 → 12.9 ms, margin unchanged).
- C8 (D-9) contingent on D5; revert recipe in `laneC_build_part2.md`.
- D esc 1 `awaiting_recovery` + `carrier_gone_s` (the spec's D2 made the ceiling unreachable
  once a carrier was seen); D esc 3 the 4σ gate (`SNR_MIN_GAP_S` alone did not protect
  bit-identity: 1σ = 4.343/√(B·T) = 0.27 dB at a 0.12 s gap).
- Found in P1, recorded here: Lane H's two-argument `rechunk` applied the TX rung's burst cap on
  the streaming path for the first time, unrecorded; now three-argument.

**Deferred, frozen-file consumers now stale:** `arq/wallclock_sim.py:1350` (`both_done` →
`session_closed`) and D-16's D1 trigger; `scripts/run_station_sim.py:296` (`wire_bytes_sent`
"does not exist yet"). `modem/acquisition.py:22` still says ±75 Hz is "ample".

**Adversarial review (2026-09-07, `scratchpad/p2/final_review.md`): ship-ready pending the owner
gates, nine must-fixes — all applied.** (1) the fuzz harness reported a never-established episode
as silent loss once invariant 4 relaxed to `session_closed` — invariant 1 now gates on `done`;
(2) the deep-delay episode took that relaxation without the paired `idle_responder_keyed`
invariant — copied in; (3) the owner-gate records were missing — `STATUS.md` "P2 owner gates",
`prd_turn_protocol.md` Decisions 4–7, `prd_acquisition_gate.md` §9b; (4) the SSB-filter SNR test
sat 0.001–0.045 dB inside a 0.5 dB bound with a systematic −0.46..−0.50 dB skirt residual —
bound 0.7 with the cause named; (5) Lane D's "rarely fires" for the floor family's noise-band
call sites used 1σ where 4σ = 1.56 / 3.91 dB against a ≈1 dB effect — they are inert, and
`snr.py` + §9a now say so; (6) `arq/frame.py`'s BREAK codepoint lacked the `PARKED:` literal;
(7) `arq/turn.py`'s module docstring still said "BREAK lets a listener interrupt"; (8)
`modem/acquisition.py` still called ±75 Hz "ample"; (9) the closure pin's comment credited Lane C
and a nonexistent method, and C8's revert recipe omitted the pin. Plus a test that the two
`PACTOR4_REF_BW` copies agree. Reviewer's reproductions: D5 +9.49/+9.53/+9.53 dB and
`array_equal` on white noise; C7 0.85×/0.98×/0.54× at rungs 0/3/8; the `None`-`k_of_rate`
defect; streaming tests 3× green; all four `otalink.py` hunks present; the flaky T/2 test 5/5;
`test_par_bench` 27 passed (17:47); wall-clock + two-station instruments 135 passed on the final
tree, no pin moved. Review note kept open: the P1 `_sweep.py` refactor wrote four frozen scripts
at 23:32 after Lanes A and B had started — the freeze did not hold, both lanes logged transient
failures from it; and `test_run_station_sim_mirror.py:27`'s Namespace lacks `doppler`/`excise`,
so the mirror claim has a hole at A4's writer (frozen P1 file; deferred).


- [ ] **2.1 Mechanise the reachability rule** `[orphan] [infra]` (M) — R8. One
  `test_reachability.py`: a registry of shipped capabilities, each naming the symbol a
  non-test caller must invoke, walked from `station_v0_03.py` through the import graph. It
  would have caught Chase, `--no-chase`, OLLA, excision, the announced-count stop and the v4
  negotiation set at merge time. Policy alongside it: **a feature is not done until a test
  proves the deployable reaches it.**
- [ ] **2.2 Wire or park, one decision per orphan** `[orphan]` (S–M each) — R8. Owner
  decides per row; proposed defaults:
  - *wire* `excise_qrm=True` on the coherent rungs `[gated]` (the no-regression suite exists;
    `run_acceptance.py:262`'s "GAP" line then retires);
  - *wire* `link.on_peer_report(..., sess.negotiated_doppler_hz)` — kills the `--doppler`
    pair trap; log `sess.peer_callsign`; gate `expected_burst_frames` on
    `peer_capabilities & CAP_ANNOUNCED_COUNT`;
  - *wire* OLLA — see 3.1;
  - *wire* `expected_burst_frames = sess._peer_burst_frames` into both `receive_window`
    call sites, and let the announced count and the carrier-drop hint coexist (today one
    disables the other) — depends on 0.5's ring capture for the live station;
  - *park with a banner*: `control_frame`/`control_link` (superseded by split-baud control —
    note `ControlFrame` has diverged from v4), IR-HARQ, `hardware_class`, frequency hopping;
  - *delete or implement*: `BREAK` (and strike the PRD §5a claim), `NAK` in `_ANCHOR_TYPES`,
    `TurnState.LISTENING`;
  - *correct the docs*: `ConvFloorLink` is the shipped robust payload, not an orphan.
- [ ] **2.3 Guard the sum-product decoder** `[fec] [defect]` (S + re-run) — R4. Clamp `mag`
  before the log; `success = success and np.all(np.isfinite(post))`; add the degree-1
  check-node guard min-sum has. Test: one depunctured (zero-LLR) input asserting `isfinite`,
  and an H with a degree-1 row against the scalar reference. Re-run `run_deep_floor` and
  confirm the −26/−27 dB floors are unchanged.
- [ ] **2.4 Bounds-check `rate_idx`** `[protocol] [defect]` (S) — R17. Range-check before
  `k_of_rate` in `_on_frames`; an unknown rung is "unchanged", not fatal; the station's
  lambda is total; raise at pack time instead of `& 0x1F`; a fuzz op that mutates
  `rate_idx` on a CRC-valid frame.
- [ ] **2.5 Key the Chase combiner by payload identity** `[protocol] [defect]` (M) — R16.
  Key on absolute chunk index (or `seq`), evict any accumulator the current burst does not
  re-offer; for the fresh final frame either cache-and-replay it (the currency gate at
  `turn.py:1512-1518` already rejects a stale ack safely) or evict `(rung, n−1)` after each
  failed burst. Don't mutate `rate_idx` on the cached frame (`link.py:508`). Build the
  combiner's `BPDecoder` from the link's own decoder settings (25 iters, not 30).
- [ ] **2.6 Break the recovery-timer symmetry properly** `[protocol] [defect]` (S) — R15.
  Make the role asymmetry additive and incommensurable with `frame_airtime_s` (role-keyed
  jitter), or derive the responder's ceiling from the initiator's announced burst. Pin with
  a search over `(a, b) ∈ [1..64]²` asserting no equal ceiling. Stop `_peer_burst_frames`
  collapsing to 1 on an intervening ack (`turn.py:1330`).
- [ ] **2.7 Two PHY landmines** `[phy] [defect]` (S each) — R6, R7. `_interp_channel` and
  `_select_taps` → `_min_run_for = 2L−1` plus `isfinite`, matching their siblings. CFO: flag
  `|cfo| > 0.9 · fs/(2·Ls)` as unreliable at minimum; better, a second sub-sequence length
  for wrap resolution, or a shorter `ls` (precision is recovered by `_refine_cfo`).
- [ ] **2.8 Streaming receiver defects** `[protocol] [defect]` (M) — protocol §. Preallocate
  `max_span_s × fs` once with a write cursor (kills the O(n²) concatenate); freeze the
  noise EMA once a carrier has ever been seen in the window (kills the mid-fade disarm);
  extract the poll/onset loop from the decode/dispatch stage of `receive_window`.
- [ ] **2.9 Small protocol defects** `[protocol] [defect]` (S) — `DISCONNECTING` requires an
  ACK type; ignore a duplicate CONNECT once `_rx_buf` is non-empty (or add a transfer epoch);
  `if self._rung_burst_cap is None` not `or`; `start()` on a responder returns a real
  `listen_s`; `Frame.from_bits` returns `None` for garbage rather than a truthy
  `VersionMismatch`; `station_v0_03.py:54` says v4.
- [ ] **2.10 PHY corrections, medium** `[phy] [defect]` (S–M) — PHY §. Conditional soft-symbol
  variance for 16/64-QAM (`p @ |points|² − |x̄|²`, no clip at 1) and pass `v_in` through
  `turbo_qam.demodulate`; measure FER at rungs 0–2 before/after. Pass the measured
  `info.snr4k_db` noise variance into `demodulate` instead of the 10 dB fallback. Doppler
  estimator: subtract the Rice noise-floor bias from `r(m)` and re-run the gate-leak table.
  Gate `channel_snapshots` on per-slot CRC. Set `info.clock_ppm` in `receive_burst`. Wiener
  floor `/ ln 2`. `symbol_rate` field on `TurboLinkConfig`; ridge in the MMSE inverse.
- [ ] **2.11 SNR estimator noise-bandwidth calibration** `[phy] [measure] [gated]` (M) —
  PHY periphery §. Record a noise-only gap off the real rig, measure its −3 dB bandwidth
  against `fs/2`, and apply the correction in `estimate_snr4k_db` (or make `ref_bw`'s
  denominator the measured noise bandwidth). Until done, no on-air `snr_q` is comparable to
  a sim number. Belongs in the Stage-2 field runbook as a pre-step.

## P3 — Rate control and the ladder (after P1; the surface is the input)

- [ ] **3.1 Decide the OLLA loop's fate** `[ladder] [orphan] [gated]` (S delete, M wire) —
  R9. *Delete:* remove `observe`/`snr_offset_db`/`olla_*`/`sel_smoothing`/`select()` and
  correct CLAUDE.md's "Answered" entry. *Wire:* `select_stateless` records `self.current`;
  `AdaptiveLink.observe(delivered)` fed from `TurnSession`'s per-frame delivery; a test that
  the deployed offset moves after N frames. If wiring, fix the equilibrium first: fall back
  to `olla_target_fer` only when `p.fer_key is None`, not whenever Doppler is unknown; and
  cap the rest point so a clamped curve cannot ratchet to the ±10 dB clip. A live control
  loop needs its own gate.
- [ ] **3.2 Floor-vs-surface cross-assert** `[ladder] [measure]` (S) — R12. For every rung
  with a `fer_key`, assert `expected_fer(p, floor + margin, ch) == 0` on the channel the
  floor was measured on. Expect five failures; then either restate `snr_floor_db` from the
  surface or mark rungs 1/2/3 `goodput_only` as rung 0 is.
- [ ] **3.3 Campaign-config-vs-ladder cross-assert** `[ladder] [measure]` (S) — R13. Assert
  `Rung(fer_key).config() == DEFAULT_LADDER[i].turbo_config` field by field for every
  `fer_key`; then re-run or re-tag the `wide-*` rows at `n_turbo=8`.
- [ ] **3.4 Correct the cost model** `[ladder] [defect]` (M) — R10. Bound `burst_frames` by
  `RungLink(idx).max_burst_frames` inside `goodput_bps`; route robust rungs through
  `rung_airtime_s`; add `LEAD_SILENCE_S + TAIL_SILENCE_S` per key-down; `cycle_s` takes an
  explicit ACK rung (the anchor). Extend the cross-assert to every rung, through `RungLink`,
  asserting absolute seconds as well as the ratio. Re-derive the published goodput
  multipliers.
- [ ] **3.5 Two selection-path invariants** `[ladder] [defect]` (S) — rate control §. Bound
  the no-eligible fallback to the anchor (pin symmetric to
  `test_cold_start_opens_on_the_coherent_anchor`). Move the airtime bound into
  `RateController._eligible` (mode-scoped, reusing `arq.phy`'s caps) so a bare
  `RateController()` cannot return a 5184 s frame.
- [ ] **3.6 Wire `fast_fading` from measured Doppler** `[ladder] [orphan]` (S) — rate control §.
  Derive the regime flag from `last_doppler_hz` against a named threshold in
  `AdaptiveLink._rung_for`; test at 5 Hz asserting a robust rung. Depends on 0.1.
- [ ] **3.7 Small ladder items** `[ladder]` (S) — `_GOOD_MAX_DOPPLER_HZ = 0.1` (or document
  the midpoint as interpolation); apply `up_hysteresis_db` when `_rank` has degraded to
  `info_bps`; assert every `fer_key` resolves; drop or honour `RungRx.converged`; unify the
  three `receive_burst` info types or document the contract; version-tag `_HAM_DICT` and add
  a message-level CRC to the compressed stream `[gated]`.
- [ ] **3.8 Restate the deep-SNR claims with their rates** `[docs] [measure]` (S) — PHY
  periphery §. Every floor claim carries its bps; replace "matched PACTOR-4 (−20/−21)" with
  the in-repo comparable (VARA level 1); state the Eb/N0 of the −30 dB point beside WSPR's.
  `[gated]` if the owner wants to re-centre the robust tone pair (300/420 → ~900/1020 Hz)
  after a filter-response test.

## P4 — Infrastructure, docs, hygiene (cheap; stops the drift)

- [ ] **4.1 Runnable, enforced suite** `[infra]` (S) — tests §. `"scripts"` into
  `testpaths`; `pytest-timeout` in `[dev]`; mark `test_par_bench.py` and
  `test_wallclock_sim.py` `slow` (the ~4m20s fast gate is everything else); drop `-q` from
  `addopts`; any CI at all against the fast gate; a grep guard that `scripts/stations/*.py`
  never names a PHY class directly (the consolidation rule as a test).
- [ ] **4.2 Packaging** `[infra] [defect]` (S) — quality §. `[build-system]` + explicit
  `[tool.setuptools] packages`; optional extras `gui=["nicegui","pillow"]`,
  `radio=["sounddevice","pyserial"]`; then remove the 108 `sys.path.insert` bootstraps,
  starting with the 16 that hardcode a nonexistent path.
- [ ] **4.3 The R30 commit** `[hygiene] [protocol]` (S) — R30. Update the three mirrors
  (`test_station_transition.py:206,341`, `test_wallclock_sim.py:356`) to the two-argument
  `rechunk`; add a clamp in `AdaptiveLink.transmit` against `max_burst_frames`; commit the
  five code files + test as `fix(turn):`; commit `results/acceptance.json` separately with a
  one-line note in STATUS.md that §G now fails at n=8 and −2 dB delivers zero.
- [ ] **4.4 Script tree** `[hygiene]` (S) — scripts §. `TwoCardLoopback` → `TwoCardLink`;
  delete `hackrf_adaptive_arq_loop`, `margin_sweep`, `notch_diag`, `shift_test`,
  `audio_full_test`, `hackrf_coherent_depth`, `run_harq_demo`, `run_freq_hop_diversity`,
  `run_chase_64qam`; archive the two-Pi cluster (update `audio_bench_2026-08-20.md` and
  `live_operation.md` in the same commit), `run_frac_spaced_proof/_qam`, `run_baud_sweep`,
  `run_ota_validation`; ~~move the eleven still-cited `docs/bench_results/*.py` into
  `scripts/` (or `scripts/bench/`) and fix `run_acq_gate_field_regression.py:26`'s import
  from the docs tree~~ **done 2026-09-26** — all **105** (not eleven; the tree had grown to
  ~12 000 lines) moved to `scripts/bench/` with the layout mirrored so `parents[N]` still
  resolves, `run_acq_gate_field_regression.py:26` plus two other functional path
  dependencies fixed, every `.md` citation rewritten, and a `conftest.py` added because
  `scripts` is in `testpaths` and three files matched pytest's `*_test.py` pattern
  (`audio_full_test.py` runs at import and reads `sys.argv[1]`, so collection would have
  raised); see `scripts/bench/README.md`. Note the six scripts this item says to *delete*
  were never deleted — they had been moved under `docs/bench_results/` and are now in
  `scripts/bench/`; record the missing IQ capture's provenance or ship it. One
  `scripts/_bench_env.py` with `pin_blas()` (force-set, not `setdefault`) and a shared
  argparse base.
- [ ] **4.5 Repo hygiene** `[hygiene]` (S) — quality §. Gitignore `.claude/settings.local.json`,
  `.vscode/`, `.idea/`, `.coverage`, `htmlcov/`, `build/`, `dist/`. Summarise or drop
  `results/goodput_selection_points.jsonl` (1.15 MB raw dump). Capture policy: one
  representative file per bench; revisit LFS past ~150 MB.
- [ ] **4.6 Constants get one home** `[hygiene] [defect]` (S) — quality §. `REF_BW_HZ`,
  `SYMBOL_RATE`, `TURNAROUND_S`, `PTT_LEAD_S` in one module; `two_station_sim.py`'s
  `turnaround_s = 0.0` becomes 0.5 (its goodput figures then pay what the station pays);
  cross-reference or rename `MAX_FRAME_AIRTIME_S` vs `max_burst_s`; `par_bench.py:80-83`
  drops the try/except around an intra-package import.
- [ ] **4.7 Spine docs, both directions** `[docs]` (M) — docs §. CLAUDE.md open-questions
  register rewritten wholesale (telemetry, bootstrap bound, `n_taps=2`, 693.5 bps caveat →
  answered/historical; Chase → identity solved, efficacy refuted on the anchor; add FD1,
  WS7.1, WS6.6, QRM cliff; bump the status date and "next is Stage 2"). Ladder 16 → 19 in
  CLAUDE.md, STATUS.md, ARCHITECTURE.md (add rungs 16–18, the split-baud family, the 64 s
  robust cap); retract the three "no keyable fast-fading rung" statements. Wire v3 → v4 in
  ARCHITECTURE.md and station_versions.md. Sim-gate sentence → "803 → 2901 → 3703 → 5554
  bps, SNR within 0.07–0.24 dB". Remove STATUS's `engage_robust` owner to-do and the
  Doppler-deferred note; settle "FD1". Number STATUS's ranked list continuously.
- [ ] **4.8 RESULTS.md as the home** `[docs]` (M) — docs §. Rows with evidence classes for
  the WS4 crawl floors, the WS2 uplift, the par suite; stamp the Chase row superseded by
  `chase_transfer.json`; fix or delete the 2397 bps row; correct the deployable low-SNR
  column (no longer "~0 dB"); `comparison.md` drops 6480 and restates from RESULTS.
- [ ] **4.9 README and runbooks** `[docs]` (S) — docs §. Maturity paragraph (v0.03 flew
  2026-08-28); quickstart (drop or fix `pip install -e`; declare `nicegui` for the GUI the
  runbooks launch); `live_operation.md` points at `station_v0_03.py` not
  `run_live_station.py`; the two `photos/` links; `prd_turn_protocol.md`'s status header;
  banner `archive/project_tracker.md` and `archive/handoff.md`; refresh or retire
  `phy_audit.md`; devlog entries for WS0–WS7, frame v4, the robust family, the GUI, the
  Doppler wiring; retire devlog's duplicate open-questions block and test-count inventory.
- [ ] **4.10 Station operability** `[hygiene] [safety]` (S–M) — hardware §. Cap forensic
  dumps per process; one JSONL per `--serve` invocation; require `--audio-device` or
  `--auto-audio` and print the resolved device name; `--rig-port` default for the Pi;
  `--ptt-lead-ms`/`--ptt-tail-ms` with tail ≥ 0.25 s; GUI defaults to `N0CALL` and refuses
  Start without one; GUI requires a token before `--host 0.0.0.0`; `arq/phy.py:355,372`
  catch the narrow set and log the rest as `rx_exception`; `pa_reinit` + explicit device
  index per call between `--serve` sessions; log RX peak/RMS and a clip flag.

---

## Sequencing notes

- P0 items 0.1–0.9 are independent of each other and of everything else. 0.1's guard test
  is the first thing to land — it is pure addition and it fails today.
- 1.1 before anything in P3: `FER_SURFACE` is the input to 3.1–3.4, and it is currently
  measured on the optimistic convention.
- 2.1 before 2.2: the reachability test is what makes each wire/park decision checkable.
- 4.1 is the cheapest high-value item on the list; it can land the same day as this file.
- Everything tagged `[gated]` goes through the CLAUDE.md design gate and gets an owner memo
  in the relevant PRD before code. Everything else is a defect fix or an instrument and is
  ungated by the same rule.
