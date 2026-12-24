# Full-repository engineering review — 2026-09-05

Whole-repo review requested by the owner: TRL assessment, engineering-quality assessment,
dead code and superseded experiments, holes in the implementation. Method: 11 specialist
reviewers (PHY core, PHY periphery/floor, FEC, turn protocol, rate control, measurement
integrity, hardware/station, scripts archaeology, docs-vs-code, test suite, cross-cutting
quality), each reading its files in full, instructed to read code before docs and to treat
any disagreement between the two as a finding. Every blocker-class claim below was
**reproduced by executing the shipped code** by the lead reviewer, independently of the
agent that raised it; "measured this review" means an agent ran the code and observed the
number. Findings carry file:line and an operating point.

Status of everything below: **found, not fixed.** Nothing in the tree was changed by this
review. The fix program is [`todo_from_review_2026-09-05.md`](todo_from_review_2026-09-05.md);
tasks there reference these findings by R-number.

Evidence class up front: every finding here is code-reading, `sim`, or `passband-sim`. None
is on-air. Repo state at review: HEAD `022f404` plus the uncommitted `tx_max_burst_frames`
working tree (R30).

## Verdict

This is a strong research codebase with a systemic connection problem. The physics is
sound, the turn state machine is genuinely well built, the test suite is above the bar its
own conventions set, and the docstrings record intent better than almost any codebase of
this age (18 days, 275 commits, ~57k lines). But **thirteen separate capabilities are built,
tested, documented, and unreachable from the deployable** (R8). The project already knows
this pattern by name — it fixed two instances, Chase combining and `--no-chase` — and did
not generalise the fix, so the pattern kept producing instances. The root cause is the same
one behind the measurement drift: the project's rules live in CLAUDE.md as prose, enforced
by discipline, and nothing mechanises them.

The single most consequential defect is that **the rate ladder spans two sample rates and
the station is wired for one** (R1). Below roughly +0.75 dB@4k reported SNR — inside
ordinary HF conditions, with default flags — the controller selects a 4 kHz crawl rung whose
audio the station plays at the anchor's 48 kHz. `--pinned` is currently the only thing
preventing it, so rate adaptation on air, the consolidation's headline capability, is not
flight-worthy today.

Second: **the simulation oracle is optimistic** (R3, R11). Nineteen sweep scripts scale
noise to the realised faded signal power, deleting flat-fading outage worth ~3–4 dB; one of
them generates `FER_SURFACE`, so rate selection is calibrated against a channel easier than
the one it will meet.

The 2026-08-28 400 m contact with live rung adaptation is real and is genuine evidence for
the coherent ladder — it flew rungs 8/4/0, all at 48 kHz. R1 does not retract it. What R1
retracts is the claim that the consolidated ladder, including the crawl family shipped
since, is ready to repeat that outing unpinned.

## Technology readiness

NASA scale, assessed per layer against what the code can demonstrate, not what is
documented. Reasoning per layer is in the subsystem sections below.

| layer | TRL | one-line reason |
|---|---|---|
| FEC, min-sum path (802.11n, convolutional/Viterbi) | 6 | validated against published curves and tables; flown on the RF bench and through the SSB TX chain |
| TX chain (SSB, dummy load) | 5 | whole ladder to 64-QAM bit-exact through a real transmitter, multi-frame bursts |
| Purpose-built QC-LDPC (rung 0) | 5 | sound; AWGN floor now measured (this review, not the repo); 81 avoidable degree-1 payload nodes |
| Coherent PHY core | 4 | provably correct equalizer; relevant environment not demonstrated and its surrogate is optimistic |
| Turn protocol | 4 | state machine mature under fuzz; headline mechanisms (streaming, announced stop) never run on the station |
| Floor / robust PHY | 4 | floors reproduce (−11/−17/−20 dB@4k, 10/10); deployable cannot key it (R1) |
| Hardware / deployment | 4 | PTT discipline good; CAT un-key unverified, capture drops silently, no watchdog |
| Rate adaptation | 3 | open-loop in practice — the outer loop is never called and structurally inert (R9). **Superseded 2026-09-07 / WS2.y 2026-09-13:** `RateController.observe` is wired through `AdaptiveLink.observe_delivery` and the register carries `olla_outer_loop` as `required` and green. Row kept as the review recorded it |
| FEC, sum-product path | 3 | silent wrong answer with `success=True`; the one covering test cannot see it (R4) |

**System TRL 4.** Components validated in a laboratory environment, with isolated TRL 5
evidence on the transmit chain. The project's own documents imply 5–6; the gap is three
specific things: the relevant environment (a real ionospheric path, any real transceiver's
receive chain) has never been demonstrated, which the project states correctly; the
simulated environment standing in for it is measurably easier than the real one; and the
deployable cannot survive its own rate controller below +1 dB reported SNR.

## Engineering quality: B+

Benchmarked against a serious research codebase, not a product one.

Earned, verified mechanically: zero production-code layering violations across 374
intra-repo import sites (every back-edge is in a test file); zero bare `except:` and 16
broad excepts in 36k lines of library code, most with a written reason; zero `Any` escape
hatches in a 485-function sample; no silent-mock fallback anywhere (mocks are only
constructed by explicit dry-run entry points); the full suite passes with zero skips and the
tests are numerical rather than smoke; conventional commits at 40/40. The docstrings are the
standout — they record the field failure that motivated the code, the review that gated it,
and the measurement behind the constant. Files read as 50–65% commentary, so line counts
mislead: `arq/turn.py` is 1521 lines and 551 lines of code.

Held back by: rules that are prose rather than tests (the consolidation rule, the 4 kHz
convention, evidence classes, reachability — each stated in CLAUDE.md, each violated
somewhere); packaging broken in the known way (no `[build-system]`, four undeclared
imports, 106 tests outside `testpaths`, no CI against a 31.7-minute suite); physical
constants with no home (2400 baud literal six times in one file; `turnaround_s` 0.5 s
everywhere except `two_station_sim.py` at 0.0).

---

## Ship blockers

### R1 — The ladder spans two sample rates; the station is wired for one

`scripts/stations/station_v0_03.py:432` takes `fs = link.fs` once, from the anchor
(`AdaptiveLink.fs` → `link(anchor).fs` = 48000), and uses it for every play, record,
airtime and slot calculation. Rungs 9–18 are `fs=4000` (`arq/phy.py:271`,
`modem/split_baud.py:190`). Below the crossover the station clocks 4 kHz audio out at
48 kHz — 12× fast, tones translated out of the SSB passband — and hands a 48 kHz recording
to a 4 kHz receiver. Measured this review against the deployed `AdaptiveLink` with default
flags:

```
 +1.0 dB → rung  8   fs=48000   ok
 +0.5 dB → rung 16   fs= 4000   played at 48000
 -5.0 dB → rung 16   fs= 4000   played at 48000
-18.0 dB → rung 18   fs= 4000   played at 48000
```

Reachable with no flag: `session_rungs()` puts 16/17/18 on the default ladder
(`arq/phy.py:143-148`). `--robust-establish` also latches it live after 3 CONNECT failures
(`station_v0_03.py:632-637`). `--dry-run` reports `WIRING OK` while doing it, because
`MockAudio.record` ignores `fs` (`radio/hardware.py:476-482`). Known and deferred in
`arq/wallclock_sim.py:1551-1553`; the station shipped anyway. Found independently by four
reviewers.

Three siblings on the same transition:

- The listen ceiling stays pinned to the anchor's 1.32 s frame airtime for the whole
  session (`station_v0_03.py:135` binds `TurnConfig.frame_airtime_s` once; `turn.py:864`
  reads it). `_listen_for(1) ≈ 2.8 s` for a 14.6 s crawl frame. `wallclock_sim.py:1567-1575`
  compensates; the station does not.
- `engage_robust_establishment()` is gated on `TurnState.CONNECTING`
  (`station_v0_03.py:632`), which a responder never enters — a robustly keyed CONNECT is
  unhearable by the peer it targets. `wallclock_sim.py:1564-1565` engages both links.
- `--max-burst 16` is silently capped to 11 by `max_burst_s / anchor airtime`.

### R2 — CAT un-key is one unverified call on an inherited 0.5 s timeout; the GUI SIGKILLs

`radio/hardware.py:301` connects with `timeout=0.5` and never resets it, so 0.5 s is the
timeout on every later `_send` including `ptt(False)` (`:353-354`). A CI-V radio at
9600 baud, a loaded Pi or a stalled daemon overruns it; `RigError` propagates out of
`run_transaction`'s `finally` (`:726`) with the rig keyed. Recovery is best-effort and
silent: `_safe_off` swallows the retry (`station_v0_03.py:457-460`); `HamlibRig.close()`
sends `+T 0`, reads the ack into `recv(256)` and discards the RPRT code (`:402-407`) before
SIGTERMing the daemon (`:415`). The code cannot distinguish "un-keyed" from "failed to
un-key".

`scripts/gui/procs.py:84-93` escalates Stop to `SIGKILL` — the gesture
`radio/hardware.py:238-246` documents as latching PTT for RTS/DTR too. There is no PTT
watchdog and no cumulative TX limit (`serve()` is `while True`). The archived v0.01 responder
keys without `try/finally` and has no atexit handler (`archive/station_v0_01_responder.py:138-143`).

What is right, for the record: `run_transaction`'s `finally`, `_safe_off`/`_release`
idempotent and registered on atexit + SIGINT/SIGTERM, PTT-off before daemon teardown, 0.3 s
lead silence in every burst.

### R3 — Nineteen sweep scripts delete flat-fading outage from the channel

`s2 = float(np.mean(np.abs(faded) ** 2)) / esn0` — noise scaled to the realised fade, so
every frame sees its nominal SNR however deep it faded. On a slow path the frame-average
fade *is* the outage mechanism. Sites: `run_breakpoint_sweep.py:74`, `run_qam_ladder.py:80`,
`run_monkey_sweep.py:85`, `run_goodput_selection_campaign.py:232`,
`run_ceiling_fading_validation.py:72`, `run_fading_turbo_validation.py:82`,
`run_rate_control_demo.py:62`, `run_equalizer_geometry_sweep.py:118`,
`run_csi_wall_diagnosis.py:116`, `run_chase_64qam.py:76`, `run_baud_sweep.py:55`,
`run_doppler_validation.py:57`, `run_fast_fading_diagnosis.py:102`,
`run_highrate_ldpc_validation.py`, `run_frac_spaced_qam.py:51`, `run_frac_spaced_proof.py:45`,
`run_floor_mode_validation.py:57`, `run_deep_floor.py:68`, `run_floor_throughput_ladder.py:66`.

The repo disagrees with itself: `channel_sim/profiles.py:283-288` and `radio/tnc.py:95-106`
take `sig_power` *before* the fade. Measured this review, rung 8 (`turbo-bpsk-803bps`),
40 frames/point, `WattersonChannel` at 2400 sps:

| profile | Es/N0 | FER, sweep convention | FER, noise from TX power |
|---|---|---|---|
| good | 0 dB | 0.100 | 0.400 |
| good | 3 dB | 0.000 | 0.175 |
| moderate | 0 dB | 0.050 | 0.475 |
| moderate | 3 dB | 0.000 | 0.200 |

~3–4 dB of waterfall. `run_goodput_selection_campaign.py` generates `FER_SURFACE` — the
table `RateController(criterion="goodput")` prices every rung against — so R3 is an input to
R9–R12.

### R4 — Sum-product BP returns `success=True` on an all-zero wrong answer

`fec/bp_decoder.py:157` does `np.log(mag)` on an exactly-zero message → `-inf`; `:165`
computes `exp(-inf − -inf)` = NaN, which covers the codeword within two iterations.
`bits = (post < 0)` maps NaN to 0, the all-zero vector satisfies every parity check, and the
syndrome test (`:98-102`) passes. Reproduced this review on the 802.11n r1/2 code with
depunctured (zero-LLR) parity:

```
sumproduct   success=True   NaNs=1944/1944
minsum       success=False  NaNs=0/1944
```

`modem/floor_link.py:67` defaults to `sumproduct` — the deep-SNR floor mode — and `success`
drives `break` in three turbo loops (`turbo_qam.py:370`, `turbo_eq.py:299`,
`turbo_link.py:563`). Latent today: the modules that manufacture exact zeros (`puncturer.py:80`,
`harq.py:95`) are wired to min-sum. Exact zeros also arise spontaneously mid-iteration on
hand-built H (observed at iteration 2 on a 6×10 matrix). A second sum-product defect:
a degree-1 check fabricates a ±28.3 LLR from nothing (`:156-167`; min-sum has the guard at
`:139-140`, sum-product does not). The one covering test
(`fec/tests/test_bp_decoder.py:76`) feeds no zero and asserts no `isfinite`.

### R5 — Two published link-layer numbers come from harnesses that broke and were never re-run

`scripts/run_turn_sim.py:45` builds the stop-and-wait control with `compress=False`; the
`TurnSession` DUT at `:60` takes the default `compress=True`. The payload (`:36`) compresses
**3000 B → 40 B** (measured). The docstring says "the only difference is the link layer".
Executed this review: 10.4–11.0× at every rung, against the published 2.16–3.32×
(`RESULTS.md:136`, `station_versions.md:65`, `prd_scheduled_listen.md:44`). The
stop-and-wait arm reproduces exactly (487 bps); the burst arm is 5354, not 1618.

`scripts/run_burst_sizing.py:35` uses a payload that compresses to 36 B — one frame — so
burst 4/8/16/32 and adaptive produce **identical** goodput at every Doppler. `:77` prints an
unconditional "the optimum falls as the path gets faster" that its own table contradicts;
`:124` passes because adaptive/best = 1.00 trivially. `RESULTS.md:134-135` publishes from it.

Both broke on 2026-08-27 when `655217e` restored compression to `TurnSession`, one day after
the numbers were taken. Process failure, not integrity failure.

---

## The systemic pattern — R8

Built, tested, documented, unreachable from the deployable. Deployable path traced:
`station_v0_03.py` → `AdaptiveLink` → `RungLink` → `modem`. "Session-reachable"
additionally requires surviving `selectable_rungs()` = `[0..8, 16, 17, 18]`.

| capability | state | evidence |
|---|---|---|
| OLLA outer loop (`RateController.observe`) | doubly dead | called only from `arq/tests/test_rate_control.py`; `select_stateless` never sets `self.current`, so `observe()` early-returns (`rate_control.py:571-573`, `:693`) — R9 |
| QRM excision (`excise_narrowband`) | flag off | `excise_qrm=False` (`turbo_qam.py:112`); no ladder rung sets it (`rate_control.py:157-192`). `RESULTS.md` cites the ~6 dB as a system property |
| Streaming receive (`StreamingReceiver`) | sim only | instantiated in `wallclock_sim.py`, `run_streaming_rx_sweep.py`, tests. Station still does `dev.record(listen_s, fs)` (`station_v0_03.py:564`) — the T1 shape |
| Announced-count burst stop (`expected_burst_frames`) | no caller | always `None` in production (`streaming_rx.py:412`); when passed it *disables* the carrier-drop hint (`:531`) |
| v4 negotiation (`peer_callsign`, `peer_capabilities`, `negotiated_doppler_hz`) | no readers | zero consumers outside `turn.py`/tests; the `--doppler` pair trap it was built to kill is live (`station_v0_03.py:625` uses `args.doppler`) |
| Robust establishment | half-wired | gated on `CONNECTING`; a responder never enters it (R1) |
| Chase combining | fed, ineffective | now invoked (`test_chase_transfer.py:36`); ratio 1.00 "neutral" in `acceptance.json`; `chase_transfer.json` 0/30 at −5 dB on the anchor; slot-key cross-corruption (R16) |
| Cheap-ACK control frame (`control_link.py`, `control_frame.py`) | superseded | test-only; the split-baud control path shipped instead (`link.py:68-105,520-545`) with a different layout |
| IR-HARQ (`fec/harq.py`) | unwired | genuine incremental redundancy (increments partition the codeword); live stack uses `ChaseCombiner` alone |
| `hardware_class` gate | inert | `"any"` on all 19 rungs; the 64-QAM rungs it guards are not on the ladder |
| `BREAK` frame | never sent | receive path `turn.py:1336-1339`; nothing constructs one. PRD §5a sells it as the F2 fix |
| Frequency hopping (`NoncoherentFSK` `n_hops`) | unreachable | every shipped config leaves `n_hops=1`; only `run_freq_hop_diversity.py` sets it |
| `ConvFloorLink` | **not an orphan** | `RESULTS.md:217` and STATUS item 7 call it orphaned; it is the shipped robust payload (`split_baud.py:86,224`) |

Twelve unreachable, one wrongly declared dead. The register drifts in both directions.

---

## PHY core (coherent)

**Correct, and unusually so.** The Tüchler–Singer low-complexity soft-IC identity, the
extrinsic add-back, the LLR scaling and the noise convention inside `MMSETurboEqualizer`
reproduce the exact AWGN LLR `4·Re(y)/σ²` on a no-ISI channel to 1.4e-14 (measured this
review). No extrinsic/a-posteriori confusion anywhere — `bp_decoder.py:96,104` returns the
posterior and every consumer subtracts its own input (`turbo_eq.py:307`, `turbo_link.py:569`,
`turbo_qam.py:377`, `turbo_qam_fs.py:161`); the demapper's extrinsic subtraction
(`constellation.py:120-124`) is algebraically exact. All five constellations unit-energy,
correctly Gray-labelled, demap to textbook BER. Passband round-trip exact. CFAR acquisition
gate calibrated (0/120 false alarms on Gaussian noise at k=30).

### R6 — `TurboLink._interp_channel` keeps the stale `n_taps + 2` run test; NaN at n_taps ≥ 13

`modem/turbo_link.py:287` (and `_select_taps` at `:264`) use `len(run) < n_taps + 2`;
`estimate_channel_ls` (`channel_est.py:63-65`) needs `m ≥ 2L−1` and returns NaN otherwise.
The sibling estimators were fixed to `_min_run_for = 2L−1` plus an `isfinite` filter
(`turbo_qam.py:217,255`, `turbo_link.py:687`); the bootstrap estimator every
`TurboLink.demodulate` runs was not. Measured: 96.7% of `hser` NaN at `n_taps` 13/16/21 on a
clean channel, `pilot_len=24`. CLAUDE.md says 8.8 ms ≈ 21 symbols. Not on the deployed path
(`RungLink` builds `QAMTurboLink`); every currently-run `TurboLink` geometry is safe. A
landmine for the first person who widens taps on the BPSK link.

### R7 — CFO capture is ±75 Hz with no wrap detection; the fixture admits ±150 Hz

`modem/acquisition.py:135` is unambiguous only for `|CFO| < fs/(2·Ls)` = ±75 Hz at the
deployed geometry (`otalink.py:427`). `_refine_cfo`'s pre-stage is ±12 Hz (`:158`). Measured
end-to-end at SNR@4k 20 dB: 74 Hz decodes; 90 Hz reports −52.38 and fails; 120 Hz reports
−34.15; 150 Hz reports −4.15 — all silent and confident (metric ~0.96, `cfar_ratio` in the
hundreds). `channel_sim/profiles.py:550-560` permits ±150 Hz. A 100 Hz dial error is an
ordinary operator event.

### R11 — The Watterson tap process is one FFT period of the record

`channel_sim/watterson.py:207-226` synthesises the gain as `ifft(w · sqrt(psd))` over
exactly `n_samples`, so the process is periodic with period T and its autocorrelation at
lag T is 1 by construction. Measured against the model's own closed form `R(τ) = exp(−2π²σ_f²τ²)`,
40 realisations: at 48 kHz, 1 s record, fd 1.0 Hz, |R(0.5 s)| realised 0.551 vs theory 0.291;
at fd 0.5 Hz, 0.963 vs 0.735. At deployed frame lengths (0.5–2 s) `good`, `moderate` and
`poor` are all in the violating region — the channel is more coherent than its label, the
direction that flatters pilot interpolation, the DD tracker and every CSI estimator. The
warning at `:209-217` fires but its advice is unactionable. Standard fix: synthesise at a
low rate over a span ≫ T, take a random segment, interpolate.

Also: `WattersonChannel.apply` draws an independent process per call (`:290-307`), so
successive frames are not temporally continuous — `DopplerTracker` is built on the opposite
assumption (`doppler.py:139-153`). And `make_profile` captures `seed` in its closure so the
same channel function returns an identical fade on every call (`profiles.py:275-292`).

### Further PHY findings (medium/low)

- **`Constellation.soft_symbol` residual variance is wrong for 16/64-QAM** —
  `constellation.py:92-94` uses `1 − |x̄|²`, the unconditional second moment; the
  conditional one is `p @ |points|² − |x̄|²`. Measured ratio v_code/v_true ≈ 2.4–2.5 at firm
  priors. Bounded because `v` reaches the equalizer only via the scalar `vbar`; worst on the
  later turbo iterations that are supposed to deliver the gain.
- **The deployed receive path never measures its own noise variance** — `turbo_qam.py:303`
  and `turbo_link.py:756` fall back to `mean|y|² × 0.1` (a hardwired 10 dB) because
  `arq/phy.py:158,354` pass no `noise_var`, while `info.snr4k_db` has just been measured two
  lines up. Impact measured small (r1/2 absorbs the LLR scale); latent for high-rate rungs.
- **Doppler estimator biased low** — `doppler.py:97-102` takes |mean(conj·h)|, Rice-biased
  high in the tail, flattening the fit. Measured at the good-rung pilot spacing, 60 seeds: a
  0.3 Hz path (twice the 0.15 Hz good gate) passes the gate 10% of the time. Unsafe direction.
- **`estimate_snr4k_db` assumes gap noise is white to fs/2** (`snr.py:68`); a real SSB
  receiver's filter confines it to ~2.4–2.7 kHz, biasing the on-wire SNR by ~+9.5 dB at
  48 kHz. `snr_q` is the only input to rate selection on air. Uncalibrated for any real
  receiver.
- `receive_burst` never sets `info.clock_ppm` (`otalink.py:338-342`), contradicting CLAUDE.md.
- `_wiener_smooth` noise floor uses the median of an exponential (`turbo_link.py:72`), ~1.6 dB low.
- 2400.0 hardcoded six times inside `turbo_link.py` (`:356,411,458,467,470,502`); no
  `symbol_rate` field on `TurboLinkConfig`; `run_baud_sweep.py` sweeps baud without them following.

## PHY periphery (floor / robust / control)

The non-coherent family is sound: square-law/BICM detector, log-sum-exp metric, repetition
soft-combine, and the two 4 kHz noise conventions (`fs` complex vs `fs/2` real) all
consistent. **The three robust floors reproduce**: rung 16 10/10 at −11 and −14, rung 17
10/10 at −17, rung 18 10/10 at −20 dB@4k, AWGN, own acquisition, median timing error
−2 samples. Emitter airtimes reproduce from sample counts: 14.60 / 27.08 / 45.80 s.

- **`excise_qrm` is dead on every deployed rung** (R8 row 2). `run_acceptance.py:262` still
  prints "GAP — needs the gated frame-excision port"; the port landed, the switch did not.
- **The −20/−30 dB headlines are bandwidth-referencing wins, not efficiency wins.** Converting
  each to Eb/N0 at its own rate: floor-3.0bps at −20 dB is +11.2 dB Eb/N0; the conv deep floor
  at −30 dB (0.06 bps) is +18.2 dB — 9.7 dB less efficient than WSPR (+8.5 dB). Against the
  incumbent whose rate at depth is recorded in-repo (VARA level 1, ~50 bps at ~−17.5 dB@4k),
  rung 17 delivers 3.5 bps burst-effective at −17 dB: ~14× slower. `RESULTS.md:186` says
  "matched" with no rate qualifier, and `incumbent_reference.py:189-192` records P4's
  per-level rates as unpublished. A "no ratio without its operating point" violation in the
  headline table.
- **Robust tones sit at 300/420 Hz on the SSB filter's lower skirt** (`split_baud.py:188-189`)
  with no per-tone gain normalisation in the BFSK LLR (`fsk_floor.py:185-197`); a filter's
  skirt imbalance is a systematic per-bit bias no interleaver averages away. The floor rungs
  already chose 400 Hz. Untested against any filter response.
- **`OperatingPoint.info_bps` for robust rungs is payload-only**, so `CostModel` under-charges
  robust airtime 2.30×/1.44×/1.22× (rung 16/17/18) by pricing a 0.107 s coherent preamble
  where the emitter sends 8.06 s of FSK preamble. `rung_airtime_s` was fixed to emitter truth;
  `goodput_bps` was not — R10.
- `FSKAcquirer` timing-grid drift repair applied to `split_baud` only; floor rungs 9–15 still
  drift 1 sample/symbol (benign at L=96, measured; doubles at the L=192 the docstring recommends).
- `RungRx.converged` hardcoded `True` on 10 of 19 rungs (`phy.py:379`); `bits` never `None`
  on the floor/robust families. The second return of `receive_burst` is three different
  types with three field sets, read by `getattr` with defaults — so `_feed_doppler` can never
  fire on a robust-anchored session.
- Five copies of `√2·Re(·)` + keying-silence bracketing; two verbatim copies of
  `_analytic`/`_derotate_analytic` (`floor_otalink.py:45-62` ≡ `split_baud.py:441-461`);
  gap-SNR estimation already diverged between them.
- `modem/__init__.py` describes a two-phase-old system.

## FEC

**Min-sum is exactly right** — a scalar textbook reference with explicit per-edge loops
agrees to max |diff| = 0.0 on a 6×10 H with degree-1 and degree-2 checks and ties. The
802.11n base matrix verified independently (86 entries, info column weights
`[11,4,3,3,11,3,3,3,11,3,3,3]`, dual-diagonal parity with the weight-3 first column at rows
0/6/11 shifts 1/0/1, rank 972, girth 6); waterfall on the published curve. α=0.8 is
measured-optimal. Viterbi is exact ML with full traceback from the known terminal state.
All eight generators recompute to their published `d_free`. Puncturing on the live 3/5 rung
is seed-insensitive with zero fully-punctured checks.

- **R4** (sum-product) above.
- **The hand-built QC-LDPC has 81 degree-1 variable nodes, all payload bits**
  (`qc_ldpc.py:112-116`: lower-bidiagonal staircase with no wrap; the 802.11n matrix next
  door closes it with a weight-3 first parity column). Paired measurement: ~0.05–0.1 dB and
  removes the residual at 3.25–3.5 dB. Row degrees unbalanced 7–15. **Error floor measured
  for the first time** (this review, AWGN, min-sum 50 it): FER 5.0e-4 at 4.0 dB, 2.5e-4 at
  4.5 dB, <1.7e-4 at 5.0–5.5 dB, **zero undetected errors**. Corollary: rung 0's FER
  0.04–0.10 residual on `good` is not the code's floor — the code is three orders cleaner —
  so the cause is the channel/equalizer.
- **The interleaver has no depth.** `Interleaver` permutes within one codeword and every
  construction site hands it `code.n`; span = frame data duration = 0.22–1.21 s on the
  coherent rungs, i.e. 7–36× short of the project's own "≥ ~4 coherence times" rule on
  `moderate` (0.5 Hz). The docstring claims a depth the API cannot express. STANAG 4539's
  multi-codeword interleaver is the uncopied baseline — or retire the claim.
- **Chase re-decodes with a different decoder** — `link.py:754` builds `BPDecoder(max_iter=30)`
  vs the primary path's 25 (`turbo_qam.py:67`). Measured at Eb/N0 1.25 dB: FER 0.330 at 25,
  0.237 at 30 — a 1.4× confound on any Chase gain measured through `AdaptiveLink`.
- **The wire format depends on NumPy's `Generator` stream** (`qc_ldpc.py:103,110,125`,
  `interleaver.py:38`, `puncturer.py:56`, `harq.py:49`). NEP 19 does not freeze `Generator`
  distribution methods across releases. Two stations on different NumPy versions could build
  different H / permutation / mask and never interoperate. No checksum test exists.
- The K=15 zero-tail costs 19% of a 61-bit control frame (61/150 = 0.407 effective rate),
  which `convolutional.py:19-20` calls "negligible" — true at 972 bits, false at 61.
- `find_conv_generators.py:11-12` claims the K=15 code was found by search; it is a literal
  in `CANDIDATES[15]`. 400 random draws from a 2^26 space is a lottery.
- Encoder is a dense 972×1944 GF(2) matvec, not the standard's back-substitution; payload
  bits land on the graph's weakest nodes (mean degree 2.08 vs 5.08). `ldpc.py:91` relies on
  uint8 wrap mod 256 for parity — correct only because 256 is even; undocumented.
- Viterbi back-pointers are int64 `(T, 2^(K−1))` ×2 — 258 MB at K=15, 972 bits.
- Dead: `LDPCCode.syndrome_weight`, unused `gf2_rank` import, `k11_r12`/`k7_r13` polys,
  unreachable `Puncturer` branch (`puncturer.py:51-54`).

## Turn protocol and framing

**The strongest part of the codebase.** Turn ownership is explicit — every burst
`_build_burst` produces ends in `end_of_turn=True`, including the IDLE/KEEPALIVE escapes
(`turn.py:955,967,1192`). Every waiting state arms a bounded timer; no unbounded retry loop
exists anywhere. Teardown is ARDOP's linger rule, correct: DISCONNECT ×4 max then DONE,
responder `linger_turns=4` decremented on every reception. Frame v4 CRC covers header and
payload (`frame.py:243-245`), so a corrupted `burst_len` is a dropped frame, not a hazard.
The DATA cache is keyed by absolute chunk index (`turn.py:453,1024`), flushed on re-cut and
retirement, and pinned by tests. The fuzzer's F1/F2 are genuinely fixed.

### R15 — The no-simultaneous-seize property has concrete counterexamples

`turn.py:867-882`: `_recovery_listen = (peer_frames × frame_airtime_s + turnaround_s +
listen_guard_s) × (1.0 | 1.75)`. The 1.75 protects only when both ends hold the same
`_peer_burst_frames`; they routinely do not (each sets it from the burst it last heard,
`:1318-1334`, and a data burst vs an ack burst differ). Measured this review at the shipped
defaults: **9 colliding pairs in 1..64 × 1..64**, including (6, 3) → both ceilings exactly
10.500 s and (13, 7) → 21.000 s. Both ends key at the same instant; a half-duplex radio
cannot detect it; the next timeout reproduces the same pair. The docstring (`:52-56`)
concedes "not a guarantee"; the PRD §3 guardrail does not. The frame-level fuzzer has no
clock and cannot see it.

### R16 — Chase slot key cross-corrupts under ordinary contiguous tail loss

`link.py:733-760` keys accumulators by `(rung, slot)`. The SACK-bit mitigation
(`:485-487`) clears combiners only when the outgoing ack carries SACK bits — but a plain
cumulative-ack advance reshuffles slots too and sets none. Reproduced against the real
`TurnSession`: burst 1 slot→seq `[(0,0),(1,1),(2,2),(3,3)]`, tail loss of 2,3, ACK
`ack_seq=2`, burst 2 slot→seq `[(0,2),(1,3),(2,4),(3,5)]`. Chunk 4's LLRs sum into chunk 2's
accumulator at slot 2. CRC-guarded, so a permanent decode failure rather than corruption.
Contiguous tail loss is the ordinary HF pattern. Also: the deliberately-fresh final frame
(`turn.py:1006-1007`) stacks N distinct codewords at `(rung, n−1)` across retries, and
`link.py:508` mutates `f.rate_idx` on the cached frame so a repeat across a rung change is
not verbatim.

### R17 — A `rate_idx` outside the ladder crashes the session

`turn.py:1290-1298` calls `cfg.k_of_rate(f.rate_idx)` with no range check; the station's
lambda is `link.link(r).k`; `RungLink(19..31)` raises `IndexError` (verified). A CRC-valid
DATA frame from a longer-ladder peer — the forward compatibility the 5-bit field was widened
for (`frame.py:37-39`) — kills the session. `frame.py:250` also truncates silently via
`& 0x1F` on pack. Each unseen rung constructs an LDPC code + interleaver + decoder mid-loop.

### Further protocol findings

- **Streaming receive buffer is O(n²)** — `streaming_rx.py:490-492` `np.concatenate` per poll
  over ~2160 polls to ~83 MB; ~90 GB of memcpy in one recovery window. No production caller
  supplies pacing.
- **A mid-burst fade disarms carrier tracking for the rest of the window**
  (`streaming_rx.py:552-560`: re-arm resumes the noise EMA on the still-transmitting burst).
- `StreamingReceiver.receive_window` is 111 code lines at nesting depth 6–8, 44% of its file.
- `DISCONNECTING` closes on any frame of our session, not on an ACK (`turn.py:1228-1230`).
- A late duplicate CONNECT wipes an in-progress reassembly buffer (`turn.py:1237-1249`).
- `rung_cap = self._rung_burst_cap or 1 << 30` (`turn.py:914`) — falsy zero → unbounded.
- Receive window not wrap-safe against a ~250-chunk-old duplicate (`turn.py:1363-1366`);
  unreachable on HF, but the sender side is absolute-index-safe and the receiver is not.
- `start()` on a responder returns `listen_s = 0.0` (`turn.py:1052-1054`); the station
  works around it.
- `Frame.from_bits` returns a truthy `VersionMismatch` for ~15/16 of random garbage
  (`frame.py:319-341`); the one production consumer type-checks correctly.
- `station_v0_03.py:54` comment says wire v3; it is v4.
- `TurnState.LISTENING` is set and never branched on.
- `_peer_burst_frames = max(burst_len)` (`turn.py:1330`): a 1-frame ack between two 16-frame
  bursts collapses the estimate 16× — the input to R15.

## Rate control and the ladder

**The ladder's declared rates are sound**: `info_bps` derived independently from each
rung's own PHY parameters agrees for all 19 to ≤0.16%. The "~16% ladder vs deployed BPSK"
note in CLAUDE.md is stale — `RungLink._build_coherent` builds rung 8 from `QAMTurboConfig`
at 803.31 bps. Rungs 16/17/18 were appended, not inserted; the ordering is pinned by a real
test (`test_rate_control.py:463`) with `len ≤ 32`. Rungs 16–18 carry `regimes={"slow","fast"}`
and are airtime-selectable, so the fast-fading hole three docs still describe is closed in
the ladder.

### R9 — The OLLA outer loop cannot run on the deployed link

`AdaptiveLink._rung_for` (`link.py:341`) calls `select_stateless`, which sets `self._last`
and never `self.current` (`rate_control.py:571-573`). `observe()` opens with
`if self.current is None or self._last is None: return` (`:693`). And nothing calls it:
`grep -rn "\.observe("` hits only `arq/tests/test_rate_control.py`. `snr_offset_db`,
`sel_smoothing`, `olla_*` are all inert on air. CLAUDE.md lists this under *Answered* as
"built too". The station flies the raw simulator surface with no path correction — the
Chase pattern, third instance.

When driven, the loop is not stable as its docstring claims: on a clamped FER row with a
path better than the surface's floor the offset ratchets to its ±10 dB clip (measured
+9.28 dB with known Doppler, +10.00 dB with unknown, in ~450 frames), because the
unknown-Doppler branch (`:696-699`) falls back to `olla_target_fer = 0.10` even for rungs
with a measured curve. `DopplerTracker` needs ≥300 snapshots, so Doppler is unknown for the
opening of every session.

### R10 — `goodput_bps` prices every rung at burst 16 with a cost model that omits the keying silence, the anchor-rung ACK, and the robust family's real airtime

`rate_control.py:494-505`, `airtime.py:57-120`. `RungLink.max_burst_frames` is 1 for floor
and robust rungs (`phy.py:313`); `CostModel` charges 16. `_bracket` adds 0.408 s of keying
silence per key-down (`phy.py:331-335`); `CostModel` charges none. `cycle_s` prices the ACK
at the data rung; ACKs ride the anchor (`link.py:65,495`). Measured optimism vs a truth
using emitted airtime, the rung's own burst capacity and an anchor ACK: rung 0 **1.31×**,
rung 5 1.23×, rung 8 1.04×, rung 16 **2.58×**, rung 17 1.49×, rung 18 1.22×. The
rung-dependence biases the argmax toward the fast rungs the goodput criterion already
prefers; the criterion's claimed gain is 1.18–1.65×. The existing cross-assert
(`test_two_station_sim.py:249`) covers one rung, goes through `OTALink` not `RungLink`, and
compares only the burst ratio — every error here survives it.

### R12 — Five of eight curve-bearing rungs declare an "error-free" floor at which their own surface row is 1–8% FER

`criterion="error_free"` is the shipped default (`rate_control.py:436`) and its docstring
calls it a guarantee. Reading each rung's own `fer_key` row at `floor + margin`:

| rung | floor+margin | FER good | FER moderate |
|---|---|---|---|
| 1 turbo-good-16qam-r35 | +17.0 | 0.042 | 0.081 |
| 3 turbo-good-8psk-2901 | +7.0 | 0.042 | 0.039 |
| 2 turbo-good-16qam-3703 | +13.0 | 0.019 | 0.009 |
| 5 turbo-16qam-2757 | +13.0 | 0.015 | 0.018 |
| 6 turbo-8psk-2184 | +9.0 | 0.010 | 0.001 |

Rung 0 is marked `goodput_only` for never reaching zero; rungs 1, 2, 3 qualify by the same
criterion and are unmarked. Two descriptions of one system, no test between them.

### R13 — The surface's `wide-*` rows were measured at `n_turbo=10`; the ladder ships 8

`run_goodput_selection_campaign.py:86` (`LEAN = dict(..., n_turbo=10)`, inherited by the
`wide-*` rungs at `:148-154`) vs `rate_control.py:190-192` (`_turbo_good` → `n_turbo=8`).
The `safe-*` rows match. Rungs 0–4, including the top rung, are priced on a curve measured
with 25% more turbo iterations than they run.

### Further rate-control findings

- **No production code passes `fast_fading=True`** (`link.py:341` hardcodes `False`), and
  `_channel_for` returns `None` above 0.5 Hz (`rate_control.py:311-314`), so a measured 5 Hz
  spread degrades to error-free ranking on coherent rungs that cannot decode. Verified:
  `doppler_hz=1.0, snr=+16` → `turbo-16qam-2757bps`.
- **The airtime bound lives in the caller, not the selector**: `RateController()` with the
  default ladder at −99 dB returns `floor-0.19bps` at 5184 s — the bug CLAUDE.md records as
  fixed; `arq/session.py:113` does exactly this call.
- **The no-eligible fallback drops onto rung 18** (`rate_control.py:589-599`), a 45.8 s
  key-down `arq/phy.py:138-141` explicitly forbids as an anchor. `AdaptiveLink` returns the
  anchor only for `None`/non-finite/`ValueError`; a finite −22 dB report goes straight through.
- `_GOOD_MAX_DOPPLER_HZ = 0.25` prices 0.11–0.25 Hz on the 0.1 Hz curve — the opposite of
  the stated "harder of the two" rule.
- `up_hysteresis_ratio` is a no-op whenever Doppler is unknown (adjacent steps are ≥1.17×);
  measured flap 438/62 and 341/159 frames between adjacent rungs.
- The Doppler tracker ingests snapshots from slots that did not decode
  (`otalink.py:352-358` appends for every non-skipped slot; `link.py:641-652` feeds all).
- `hardware_class` dead; 9 of 17 `FER_SURFACE` rows unreferenced; `converged` hardcoded on
  10 rungs; `_HAM_DICT` is an untagged shared dictionary with no message-level CRC
  (`compression.py:39-58`); `CostModel.transmission_s` publicly callable and wrong for 16–18.

## Measurement integrity

Harness independence, in brief: `run_acceptance` §A and §G, `wallclock_sim` airtime (real
audio, `size/fs`), `par_bench` paired families, `run_cpu_budget` ratios, `run_turn_fuzz`
and `incumbent_reference.py` are independent of what they test and are the numbers to
cite. `StatChannel` (`two_station_sim.py:172-174`) decides success from
`DEFAULT_LADDER[i].snr_floor_db` — the DUT's own table — so any wrong floor constant is
structurally invisible to every harness built on it (`run_turn_sim`, `run_burst_sizing`,
`run_goodput_cost_model`).

- **R5** above.
- **`run_acceptance.py --only A` prints "ALL SECTIONS PASS", exits 0, and overwrites
  `results/acceptance.json` with a one-section record** (`:428,435-447,457-462`; executed).
  No quick/full marker in the JSON. The committed `acceptance.json` is a `--quick` record;
  the working-tree full run flips `channel_readiness.pass` to false (rung 17 at −17 dB 6/8)
  and adds a −2 dB row delivering 0/600 with `snr_error_db −6.97` — creditable, and it must
  not be committed as a passing artefact. G's threshold (`d ≥ n − 1`) is stricter in quick
  mode than full and not derived from the claimed FER (~15% false-failure rate at n=8).
- **`snr_error_db` is computed, printed, stored, and gated nowhere** in the envelope or
  robustness sections (`run_station_sim.py:195`, `run_acceptance.py:107,170`). The
  formative hardcoded-10.0 defect would pass both today. The only SNR gate is 3 dB at +30 dB.
- **"5554 bps — above PACTOR-4's 5512"** (`run_acceptance.py:55,108-126`): our pre-overhead
  ladder literal vs their post-overhead spec figure, which `incumbent_reference.py:143-147`
  records as "after all protocol overhead" and the harness relabels "raw"; their raw is
  7500 coded. And selecting rung 0 makes measured throughput **1.7× worse** (wire 605 vs
  1035 bps at rung 3) — reported from a different SNR point with no field saying so.
- **The A-table is n=1** (`section_ws2_streaming`, `seed=1`, CFO+AWGN, no fading); no
  confidence interval anywhere a number is gated; 0/8 read as a floor without the ~31%
  rule-of-three bound. A3's 4.6 s threshold sits 3% above the observed 4.46 s with no
  independent derivation.
- **The streaming model charges zero latency for detect polls** assuming real-time
  concurrency the same `cpu_factor` axis declares unaffordable (`wallclock_sim.py:1095-1100`;
  at Pi-class ~0.157 s per poll, no keep-up check).
- `par_bench` reuses one channel seed across SNR points (common random numbers; undocumented).
- `make_hf_channel` measures signal power before the echo (`radio/tnc.py:96`), ~1 dB easy
  at `echo_gain=0.5`; unused by reviewed harnesses.
- `run_turn_sim.py` §4 passes when no SNR point delivers (`worst_clean` never lowered).
- `run_goodput_cost_model.py` §1 validates the cost model against transcribed literals.
- `run_station_sim.py:126-136` `wire_bps` counts compressed payload, not bytes on air (the
  `_wire_bytes_sent` branch is dead).
- Evidence-class wording: `"point": "field cfg, burst 16, cpu 1"` in the JSON reads as on-air.

## Hardware and the station

Telemetry is now real: `snr_q` measured (`link.py:706` → `station:626` → `turn.py:1096`,
`SNR_UNKNOWN` sentinel when not); `doppler_q` measured with a declared fallback;
`rate_idx` the rung actually keyed. The hardcoded-10.0 defect is gone. Residual
fabrications are small and by omission: the CONNECT turnaround byte is the 0.5 s constant
(the station measures `worst_span` and never sends it), and the Doppler operand is the
operator's `--doppler`.

- **R1, R2** above.
- **`sd.wait()` returns the PortAudio overflow flags and all three call sites discard them**
  (`radio/hardware.py:134,141,156`). `TwoCardLink`'s docstring (`:573-580`) diagnoses the
  exact failure ("every symbol after the slip is misaligned"); `scripts/pi_bench_node.py:90-111`
  implements the correct callback-with-xrun-accounting on the deployment platform; neither is
  on the path the deployable flies. The most likely cause of an unexplained on-air failure
  on a loaded Pi, and it will read as a channel problem.
- **Preflight warns and transmits anyway** (`hardware.py:373-393`, `station:342-363`): a
  voice-mode rig or dead CAT link produces a full session of keyed silence, warned to a
  stdout nobody watches on `--serve`.
- **`MockAudio.record` ignores `seconds` and `fs`** (`hardware.py:476-482`), so `--dry-run`
  structurally cannot see R1 or a too-short listen window. CLAUDE.md's named bug class, live.
- **The v0.01 unattended-recovery machinery was not carried to v0.03**: no `pa_reinit`,
  no explicit device index per call, no `check_output_settings`; `serve()`'s re-bring-up
  fires only after an exception, and a responder that never hears a CONNECT holds the card forever.
- Unbounded forensics: `_dump_rx_audio` caps at 3 per *session*; `serve()` starts a session
  every 2 s on a flapping path; a new JSONL per session; write failures swallowed.
- The GUI serves an unauthenticated key-the-radio page with `--host 0.0.0.0` advertised, and
  defaults `callsign` to a specific real callsign (`gui/app.py:63`) so the `N0CALL` warning
  never fires.
- `HamlibRig.start()` leaks the daemon if `set_mode_on_start` fails (`hardware.py:310-311`).
- TX tail is 0.1 s with no knob (`phy.py:191`); lead 0.3 s — the wrong asymmetry.
- `arq/phy.py:355-359,372-377` `except Exception` returns programming errors as channel misses.
- No busy-channel detect on an unattended station (WS6.6, unbuilt).
- `--audio-device` defaults to the system card; `--rig-port` to a macOS path.
- `run_live_station.py` (v0.01-era, floor-only, no atexit PTT protection) survives only
  because `test_live_wiring.py` subprocess-runs it.
- Pi hot spots (structural, no timing claims): decode count sized from the recording not
  `burst_len` (~47 slots at rung 1); two full passes per failed window; lazy `RungLink`
  construction inside the turnaround slot; a second LS solve per frame for telemetry; per-call
  allocations in the equalizer inner loop; a fresh `BPDecoder` per Chase accumulator.

## Scripts, docs, tests, quality

**Scripts.** 121 files censused. Exactly one import resolves to a nonexistent symbol:
`scripts/bench/run_e2_dummyload.py:181` `TwoCardLoopback` (the class is `TwoCardLink`;
the wrong name has never existed; raises at the moment of keying; cited by three runbooks).
**16 files hardcode `/Users/jan.rod/dev/fractor`**, a path that does not exist; they import
only via an untracked `.pth` in the venv. **Three scripts re-implement the 4 kHz conversion
wrongly, all optimistic**: `run_rolloff_sweep.py:93` +7.78 dB (the exact error CLAUDE.md
says already happened); `run_acq_gate_roc.py:44,54` +3.34 dB (inverted `OFF_DB` sign and a
doubled factor; backs `RESULTS.md:101`, whose stated 3.5 dB margin becomes ~0.2 dB);
`run_acq_gate_field_regression.py:109` +5.6 dB (and its IQ input is not in the repo). 25
Python files live in `docs/bench_results/`; a RESULTS-cited regression imports from there.
Four headline harnesses (`run_floor_mode_validation`, `run_deep_floor`,
`run_floor_throughput_ladder`, `run_highrate_ldpc_validation`) write no artefact.
Classification: safe deletes — `hackrf_adaptive_arq_loop.py` (loads a `/tmp` file at
import), `margin_sweep`, `notch_diag`, `shift_test`, `audio_full_test`,
`hackrf_coherent_depth`, `run_harq_demo`, `run_freq_hop_diversity`, `run_chase_64qam`;
archive — the two-Pi cluster (5), `run_frac_spaced_proof`, `run_frac_spaced_qam`,
`run_baud_sweep`, `run_ota_validation`.

**Docs.** The spine drifts in both directions. Claimed open, actually done: the
airtime-bounded bootstrap (`phy.py:99-118`), `engage_robust` wiring (`station:635`), measured
telemetry (`station:625-626`), M8 bit-identical retransmits (`turn.py:982-1016`). Claimed
done or true, actually not: the 16-rung ladder (19), wire v3 (v4, `frame.py:76,79`),
`n_taps=2` in the station (every rung is 6), the "1984 → 4344 bps" sim-gate climb
(`results/station_sim.json` says 803 → 5554). `RESULTS.md` has no home for the robust
family, streaming receive or the par suite; its Chase row is superseded by
`chase_transfer.json` with no banner; its 2397 bps row has no backing artefact and is
described two ways 35 lines apart; `comparison.md` quotes a 6480 bps r7/8 rung that does
not exist. README says the current station "has never flown" a week after it did, and its
first command (`pip install -e ".[dev]"`) fails — no `[build-system]`. Two broken links
(`field_testing.md:204,210`). devlog ends 2026-08-29 with no entry for WS0–WS7.

**Tests.** All pass, zero skips (the count in STATUS.md is stale, and the convention forbids
stating one). Validated against closed forms throughout; the distinguishing habit is
negative controls, and every documented past defect has a named regression test. Weak spots:
`test_streaming_capture.py:495,511` assert a ratio of the fixture's own constants;
`test_bp_decoder.py:76` cannot see R4; `test_qc_ldpc.py:50` cannot see an error floor at
n=24; the interleaver tests verify a permutation is a permutation. Structural: no CI, no
hooks, no `pytest-timeout`; `scripts/` outside `testpaths` (106 tests never run by default);
two files are ~26 of the 31.7 minutes, so a ~4m20s fast gate exists and is unmarked;
`addopts = "-q"` makes `pytest -q` suppress the summary line.

**Quality.** Dependency direction holds exactly in production code. Undeclared imports:
`nicegui`, `pillow`, `sounddevice`, `pyserial`. `.claude/settings.local.json` (a personal
allowlist with a home path) and `.vscode/` are untracked and un-ignored.
`StreamingReceiver.receive_window` is the one genuinely oversized function. `.git` is 39 MB
(91 WAV, 21 JPEG, 4 IQ); LFS not yet warranted.

## R30 — The uncommitted working tree

The `tx_max_burst_frames` change (`link.py:382-395`, `turn.py:380-383,492-599,892-921`,
five call sites) is finished, correct, and well tested. It threads a rung's burst capacity
alongside `k` through `rechunk()`, commits the cap with `k` on every exit path including the
no-op one (rungs 16/17/18 share `k=96`, so a same-`k` re-cut must still move the cap —
`test_a_same_k_rung_change_still_moves_the_cap`), and adds a cross-assert over the whole
ladder. Affected suites green on the working tree. Loose ends: three in-repo mirrors of the
station loop still call the one-argument form (`test_station_transition.py:206,341`,
`test_wallclock_sim.py:356`); no clamp in `AdaptiveLink.transmit` backstops a caller that
forgets the second argument; and it fixes the crash on the crawl transition, not the
transition (R1). `results/acceptance.json` in the tree is a full run replacing a quick one
and now records a failing gate — commit it separately, with a note.

## What is genuinely strong

The turbo equalizer core is provably correct. The min-sum decoder is bit-exact against a
textbook reference. The turn state machine is explicit, bounded and fuzz-hardened. The test
suite uses negative controls and pins every documented past defect. `incumbent_reference.py`
marks a competitor figure unverifiable rather than quoting it, and `channel_readiness` is
failing in the working tree because someone raised n and let the result stand. The honest
framing from the repo's own evidence: a PHY that decodes bit-exact across a 12-rung ladder in
simulation, an ARQ layer whose timing defect was found and fixed with a good instrument, one
real 400 m contact with live rate adaptation, and a competitive comparison not yet measured
on comparable terms. That is a strong 18 days; the gap between it and what the documents
claim is the thing to close first.
