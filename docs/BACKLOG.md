# Backlog

**The one list of work not yet done.** Re-groomed 2026-12-21 around the alpha (owner: "groom the backlog, clearly mark
Alpha and the path to it"); the backlog as it stood before, every row and its history, is the record in
[`archive/backlog_2026-12-21.md`](archive/backlog_2026-12-21.md). What the alpha is lives in
[`alpha_v0.1_spec.md`](reference/alpha_v0.1_spec.md) and the seven product PRDs
([WS-P](reference/prd_alpha_wsp_waveform_2026-10-16.md), [WS-C](reference/prd_alpha_wsc_rate_control_2026-10-16.md),
[WS-H](reference/prd_alpha_wsh_link_2026-10-16.md), [WS-T](reference/prd_alpha_wst_evidence_2026-10-16.md),
[WS-A](reference/prd_alpha_wsa_on_air_2026-10-16.md), [WS-R](reference/prd_alpha_wsr_realtime_2026-10-16.md),
[WS-O](reference/prd_alpha_wso_operator_release_2026-10-16.md)); gates are in [`DECISIONS.md`](DECISIONS.md), numbers
in [`RESULTS.md`](RESULTS.md). Edit in place: strike an item when done and record it where it belongs. One line per
item; the detail lives behind the link.

*Needs*: `none` = a laptop or the Mac mini · `bench` = the radios into dummy loads · `sky-1` = one station on air plus
the KiwiSDR fan-out · `sky-2` = a second station on air · `Pi`. *Who*: `owner` = an owner decision or action ·
`Claude` = ungated work · `GO` = approved, waiting on its turn.

## Part 1 — the alpha, `v0.1.0a1`

**Where it stands (2026-12-21):** the engineering is closed. Every row of the alpha list is built and merged, and no
known defect is open (owner 2026-11-25: a known defect blocks the alpha). What is left is release work, most of it the
owner's. Nothing outside Part 1 holds the tag.

### The path to the tag, in order

| step | id | what | who | needs | state |
|---|---|---|---|---|---|
| 1 | A6 | macOS: a downloaded zip passes Gatekeeper's "Open Anyway" and the microphone prompt (one click each) | owner | a Mac | open; the quarantined zip's seal, symlinks and read-only run hold ([record](bench_results/packaging_a6_hamlib465_gatekeeper_2026-12-14.md)) |
| 2 | A6 | Linux: the IC-7300 on Ubuntu 26.04's own Hamlib 4.6.5, on x86-box | owner, then Claude | the IC-7300 cabled to x86-box, sudo | open; passes on Hamlib's IC-7300 simulator (`sim`); the FTX-1F leg on Ubuntu 24.04 4 of 4 bit-exact ([record](bench_results/a6_linux_ftx1f_linux-box_2026-12-16.md)) |
| 3 | A11 | the LICENSE's repository URL, and the go to publish | owner | — | done 2026-12-25: published as `user/fractor` (DECISIONS), the LICENSE's URL resolves; the snapshot tool builds and audits it, callsigns and CLAUDE.md decided 2026-12-14 ([record](bench_results/public_snapshot_rehearsal_2026-12-13.md)) |
| 4 | — | name the release commit; `main` takes only release fixes after it | owner | — | open |
| 5 | A9 | the docs on the release commit: README, the alpha spec, ARCHITECTURE's release readiness | Claude | none | brought to `main` 2026-12-21: rung 15's default and today's G1 top in README, A6's Linux findings and the PTT guard in the release notes and the spec, pointers into the regroomed backlog; 2026-12-24: protosim's stations calibrated by default as the station's are (it still ran the pre-A13 uncalibrated pair), the snapshot scrubs the Linux bench host, the site linked from README |
| 6 | A10 | release qualification on the release commit ([checklist](reference/release_checklist.md)): laptop rows 1–7a on the mini, bench rows 8–10 (kill-9 PTT latch, shipped defaults both ways, emission) | Claude; the bench rows need the radios | none, bench | rehearsed green after every merge since 2026-12-11, last on `31c8ec11` with A6's fixes (6847 passed; the three packages built and checked, macOS, amd64, arm64; [record](bench_results/release_qualification_2026-12-21.md)) |
| 7 | A11, A8 | publish the scrubbed snapshot; the tester protocol (issue form, `--worked`, the console's Session report) goes live with it | owner | — | snapshot published 2026-12-25 ahead of 6 (owner); each later release re-publishes it from `main` (`scripts/make_public_snapshot.py`, one commit, the noreply identity) |
| 7a | O-site | the public site at fractor.app: the project in brief and a simulator on the shipped selector, FER rows and waveform ([`site/`](../site/README.md)) | — | — | live 2026-12-25 at https://fractor.app (`user/fractor`'s `gh-pages`, DNS on Cloudflare unproxied, certificate approved, HTTPS enforced); built 2026-12-24 and redesigned the same evening (a KiwiSDR recording, the bench photos, phones); 2026-12-25 eight KiwiSDR recordings playable from the map and the simulator reorganised; that evening a station tour (`station.html`: the console's five pages captured on stack-sim, numbered notes), the Architecture section's layers all open with chips, and the simulator named the ladder simulator; checked by `scripts/tests/test_site.py` (the export current, the snapshot's identity audit, no image metadata, the channel model's limits); `scripts/site/publish_pages.sh <URL> --push` publishes it. The snapshot now strips image metadata and replaces screen photos |
| 8 | A12 | version, tag, release notes ([draft](reference/release_notes_v0.1.0a1.md)), the v9 compatibility promise | owner | — | last |

**Runnable with no radios:** done on `main` 2026-12-21 (A10's laptop rows, A9's pass, the packages); each repeats on the
release commit. Steps 2 and 6's bench rows wait for the radios.

### Decided items that do not hold the tag

| id | item | state | next |
|---|---|---|---|
| D1 | B1 in slot 9 (PACTOR-4's pilot geometry on rung 12's frame, 3218 bps) | the second try's Step C holds every falsifier (MPP 15 1.144×, MPP 20 1.136×, lowest 0.992×, `stack-sim`, [record](bench_results/b1_stepC_2026-12-12.md), [PRD](reference/prd_b1_second_try_2026-12-11.md)); −26 dB width equal to rung 12's on both rigs (`RF-bench`, [record](bench_results/ic7300_width_a13_b1_2026-12-12.md)) | a bench session, then the owner's landing; landing before the tag keeps wire revision 0 (owner 2026-12-10) |
| D3 | C-poor Step 1 | Step 1a fires PR1, PR2 and PR4: MPP 5 1.91×, but the 4 ms cells 0.92–0.96× (`stack-sim`, [record](bench_results/poor_rows_step1a_2026-12-12.md)) | a next form, the owner's |
| D4 | CW decoding of the peer's ID in the UI | researched ([PRD](reference/prd_cw_id_decode_2026-12-07.md)) | the gate (optional) |
| 2af | a macOS screen lock under a running station | the dead-card fix merged and A2 closed (owner 2026-12-12); a manual lock under a live session is untested ([record](bench_results/agc_bench_2026-12-10.md)) | one bench session with a manual lock |

**Closed for the alpha** (the record behind each link; full rows in the archive): A5 the operator UI (U1–U13 and
A1–A8 of the [review](reference/ui_review_2026-12-06.md), the station API [flown](bench_results/station_api_bench_2026-12-06.md)),
A7 real time on a user's machine ([record](bench_results/x86-box_stacksim_2026-12-12.md)), D2 rung 1 retired, W-v9,
the layer designs 4b, 4f, 4g and 4k, and every defect row from 2j to 2ai: among them 2m (the harness label,
[record](bench_results/label_power_2m_2026-12-01.md)), O-redial ([record](bench_results/o_redial_2026-11-29.md)),
2t, 2u, 2v, 2aa, 2ab and 2ag. Release rehearsals before December: [2026-11-15](bench_results/release_qualification_2026-11-15.md).

## Part 2 — after the alpha

### G1 parity, the first item after the tag

| id | item | needs | who | state |
|---|---|---|---|---|
| N4 | **G1, session-level parity with PACTOR-4 and VARA HF** (owner 2026-11-22). On the Winlink/N5TW grid with D2: about 0.49× PACTOR-4 at WGN 20–30 dB (a session reaches rung 0 at 46 s), level or ahead at WGN 0–5 and MPG 5–10, behind at MPP 0 and 10 (`stack-sim`, [record](bench_results/g1_d2_2026-12-08.md), RESULTS "vs PACTOR-4"); coherent rungs 16–27% of Shannon, rung 0 structurally short | none, sky-2 | owner (the reference and its bar) | 2026-12-21 (`stack-sim`, [record](bench_results/g1_top_rung15_2026-12-21.md)): at WGN 30 rung 15's steady state is 0.99×, so the gap there is the 46 s opening (0.64× at 60 kB), the opening a gated change; at WGN 20–25 rung 0's steady state is 0.61×; rung 15's AWGN crossing on the station's receiver is +11.93 dB@4k (`passband-sim`, [record](bench_results/r15_awgn_row_2026-12-21.md)), so the wall there is the `good`-row price and its 1 dB step-up margin; the outer loop cannot lift either cell on today's code (WGN 25 120 kB: offset ≤ 0.09 dB, 0 rung-15 frames, rung 0's `good` row non-monotone at +24/+26; WGN 20 settles near +3 of the ~6.2 needed; `stack-sim`, [record](bench_results/olla_wgn25_2026-12-21.md)); a monotone row (WGN 25 only) or a static-path price the owner's |
| 38c | C-ledger: per-rung delivery evidence where OLLA cannot learn | none, then sky-1 | owner | parked 2026-12-11 on Step 1 ([record](bench_results/ledger_step1_2026-12-11.md), [PRD](reference/prd_per_rung_ledger_2026-12-11.md)) |
| C-burst | the coherent turn price assumes 16 frames a burst; the session keys 9 (rungs 0–3) or 5 (rung 10) | none | owner | measured ([record](bench_results/p_mid_steps12_2026-10-08.md)) |
| C-t2 | payload-aware pricing (C-t2 and C-loss: a short message fits one rung-12 burst or three rung-0 bursts) | none | GO 2026-10-21 | PRD and falsifier first ([record](bench_results/ct2_cell_cause_2026-10-19.md)) |
| 2f | rung 8's lone frame is fragile to a +100 ppm receive clock (FER 0.084 against 0.008, `passband-sim`) | none | owner | a late-side timing retry ([record](bench_results/turn_layer_steps_0ab_2026-11-09.md)) |
| L-next | the engineered ladder's remaining steps: step hysteresis, payload scaling; P-mid-r13 (a 455 bps r1/3 sibling of rung 10), P-mid-s2 | none | owner | [PRD](reference/prd_engineered_ladder_2026-10-09.md) |
| C1 | give the controller a model of time (paths move 5–7 dB an hour); H5, burst-size collapse under fast fading | none | owner | — |

### Layers grown, not yet designed (ARCHITECTURE's stack table names these rows)

| id | layer | what is left | needs | state |
|---|---|---|---|---|
| 4a | rate control | revision 3's steps 2–3 after the alpha (owner); step 2 fired its fade-bytes falsifier, step 3 TP1 at −5 dB | none | step 1 merged 2026-11-28 ([PRD](reference/prd_rate_control_2026-11-25.md)) |
| 4c | the real-time budget | one design retiring the retrofitted bounds (SP-3, the anchor cap, B3's bound); 4k's whole-span decode bounded; 3b's fade case (a station keying into its peer's burst after a deaf window); SP-2's cold first burst (5.8 s) | none, CM5 | steps 1, (a), (b) and 2ad merged ([PRD](reference/prd_realtime_budget_2026-11-25.md)) |
| 4d | station and operations | the improvements after the 2026-12-06 bench fixes; 3f's per-session start-up (24–41 s to the first key-down) | none, bench | [PRD](reference/prd_station_ops_2026-11-25.md) |
| 4e | test harnesses | lockstep's 1.2–1.8% gap to real time, protosim's retirement, three wall-time tests that fail only under `-n 8`, channel validation, the radio chain model, stack-sim's FTX-1F class aligned with the bench (2ah) | none | [PRD](reference/prd_harnesses_2026-11-25.md) |

### On air (G3) and the bench

| id | item | needs | who |
|---|---|---|---|
| A3 | a 6 m two-station session on air (two-way ARQ, turn-taking, clean close); O5-3, Pat on air with it; A3-HF over an ionospheric path (the IC-705 one candidate) | sky-2 | owner (a second licensed station) |
| A-sky | rung 12 two more sessions; rungs 0 and 15 out of a KiwiSDR's reach; whether RRL counts the station's T/2 receiver ([replay](bench_results/redecode_coherent_2026-11-08.md)) | sky-1 | owner (the band) |
| A-fl | 8 vs `8-L96`, 9 vs `9-L96` on air (L96 on 7/8/9, owner 2026-11-08); then C-disp's dispersive captures and G12's real-band false-alarm rate | sky-1 | GO |
| 2p-5 | the Doppler estimator's sky check, registered before any flight ([PRD](reference/prd_doppler_drift_2026-11-21.md) §4) | sky-1 | GO |
| T-qam-6 | which receive stage caps the bench link near +22 dB@4k ([record](bench_results/rig_receive_ceiling_2026-10-18.md)) | bench | — |
| S-agc | the gap SNR inflated after a loud burst under slow AGC; a settled-AGC gap or a ceiling cap ([record](bench_results/s_agc_2026-10-19.md)); O9, the estimator's noise bandwidth on a real rig | bench | owner |
| T3 | a 24-hour soak on a rig; the daemon soaks hold every bar on `stack-sim` ([record](bench_results/daemon_soak_2026-12-14.md)) | bench | — |
| H-file | `--message-file` and `--inbox` flown on the bench (landed 2026-11-07, `sim` only) | bench | — |
| W1, O8 | conditional whitening under CW at drive 0.027; the GUI un-key probe and a cumulative TX budget | bench | — |

### Platform

| id | item | needs | who |
|---|---|---|---|
| 8b | the Pi 5 in a later alpha build: the CM5's replies run 0.4–0.9 s later than the bench-b's ([record](bench_results/cm5_stacksim_2026-12-07.md)); UI-A7's CM5 reading | Pi | owner |
| R1 | the Pi 4 kill gate (≥ 4× decode speedup) and R2 the Rust port: decoder, equalizer, acquisition ([stage 2b](bench_results/rust_stage2b_cst_2026-10-20.md), [stage 3](bench_results/rust_stage3_acq_2026-10-20.md), [FSK acquisition](bench_results/rust_fskacq_2026-10-21.md), [Viterbi](bench_results/rust_viterbi_2026-10-21.md)) | Pi | paused (owner 2026-11-22) |
| 38d | H-duplex: 2t's ring on a duplex codec radiated each frame ~1.46 s short; measure the output queue's depth first ([record](bench_results/capture_ring_split_2026-12-12.md)) | sound-card, bench | — |

### Protocol and specification

| id | item | needs | who |
|---|---|---|---|
| T-conf | a conformance suite a third party can run, and the specification's governance; the wire constants frozen 2026-10-20 | none | — |
| P-vec | golden vectors' symbol stage (bits → symbols) per family | none | — |
| O-jur | the UK, 60 m channels | none | owner |
| H2, S-oob, A-ds | acquisition narrowed to the predicted reply (needs a passband detection model); the SNR report's out-of-band power; real-path delay spread for every family | none | — |

## Icebox — open questions, nobody working them

STANAG Ed4's two rate criteria (bulk vs latency) · frame size tracking the error rate (STANAG D_PDU) · long-timescale
link-quality memory (MIL-STD-188-141 LQA, sounding, frequency choice) · a one-way broadcast plane (Mercury's carousel) ·
a cheap streaming sync detector for the anchor (R-anchor) · item 3's 5-byte compact layout that keeps the SNR report ·
rungs 5 / 6 / 14 re-measured on real frames · AWGN rows below −2 dB for rungs 3/10 · interleaving across a burst's
frames for rung 0 (untested) · the remaining small items of the 2026-09-05 review.

Older closed work whose record only this page held: the T2 register [triage](bench_results/t2_register_triage_2026-09-25.md),
the dead-input bench [check](bench_results/bench_dead_input_2026-10-07.md), H-cr [not reproduced](bench_results/hcr_protosim_2026-10-11.md),
H-cs [explained](bench_results/hcs_explained_2026-10-11.md), one number per rung ([record](bench_results/one_number_protosim_2026-10-11.md)),
rung 13's 4× codeword ([record](bench_results/rung25_lift4x_2026-10-12.md)).
