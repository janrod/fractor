# O2 — the crawl-family burst detector, built and measured (2026-09-28)

Owner gate 12 (`docs/devlog.md` "Owner gates taken 2026-09-28", from
`crawl_receive_defects_2026-09-28.md` §5): a split-baud preamble correlator run incrementally on
the capture as a burst detector, so a crawl window resolves at the burst's end instead of at its
ceiling. This note is the build, its calibration, and its measurement on the real receiver.
Evidence class of every number: **`sim`** (thresholds, QRN, CPU), **`passband-sim`** (reach, the
receiver A/B, the e2e session), **`real-HF`** (the false-alarm rate on the fan-out's KiwiSDR
captures, noise-only stretches), **`sim`** for the protosim verdicts (model constants
`passband-sim`). Instruments: `scripts/run_crawl_detector_calibration.py` (calibration and
characterisation, falsifiers in its docstring), `scripts/run_crawl_receive_fidelity.py det-ab`
(the paired receiver A/B, falsifiers in `DET_AB_GRID`'s comment), `scripts/run_crawl_fidelity_e2e.py
--rx-arms det,nodet`, `scripts/run_crawl_fidelity_verdicts.py`. Tests:
`modem/tests/test_crawl_burst_detector.py`, `arq/tests/test_crawl_burst_detector_rx.py`.

## 1. What was built

**Baseline copied.** Every incumbent finds a burst's start from its own waveform's acquisition and
its end from the frame's known length — ARDOP decodes the frame type from the leader and replies
after start + length, VARA's frame is a fixed 5225 ms, Mercury's `ack_timeout` is
`frame_duration + guard + ACK_return` (`prior_art_arq.md` "Nobody guesses at turnaround timing").
None listens for silence, which is what the receiver's energy tracker does and what a crawl carrier
defeats (0 of 432 crawl windows at floor −1…+3 dB@4k resolved on the carrier,
`crawl_receive_fidelity_2026-09-28.md` 1a).

**The improvement** is that the crawl family already carries an acquisition that detects below its
payload floor (T7), so the detector is that acquisition made incremental — not a new statistic:

* `modem/crawl_burst_detector.py` — `CrawlBurstDetector`. The capture is decimated to the crawl
  family's 4 kHz by a streaming FIR (97 taps at 48 kHz, cutoff 1.7 kHz; identity at 4 kHz); every
  hop (42 samples, 10.5 ms) the candidate link's own tone bank (`FSKAcquirer._grid`, 2 tones × 49
  CFO bins over ±60 Hz) scores one 168-sample window; per completed start `w0` the statistic is the
  acquirer's own **fraction of tone-bank energy on the pattern's tones**, maximised over CFO, with
  the acquirer's `min_energy_spread` edge-lock guard — identical to what `SplitBaudLink.acquire`
  computes, so what is detected is what the decode will acquire (the streaming path and an offline
  FFT-correlation twin agree to 1e-15; `test_streaming_and_offline_paths_compute_the_same_statistic`).
  One tone bank serves three pattern groups, because the L48 pattern is the exact prefix of L192 and
  L384 (same seed; asserted). Per new window the cost is one gather of L × 49 energies per group.
* **Start, then refine.** The first crossing arms a *provisional* detection (a receiver can hold
  its ceiling open at once); the start is refined to the argmax over the following L symbols,
  because at high SNR the fraction saturates before the true start (the last few symbols of an
  early window already carry the burst) — measured on a clean rung-16 burst the provisional start
  was 1.9 s early and the refined one 3 ms off. The refined start never precedes the provisional
  one, so a hold sized from the first cannot release early.
* **A detection is the start; the candidate's own length is the end.** Each `Detection` carries the
  candidate links of its pattern length with each one's on-air length from the preamble's first
  sample (preamble + payload + tail silence, the modulator's sample counts): rung 16 L48 8.356 s,
  rung 19 L192 25.363 s, rung 18 L384 53.668 s, the 232-bit deep CONNECT 102.628 s.
* `arq/streaming_rx.py` — on a window that will try a crawl candidate (the robust rungs of the
  decode plan, or the robust control candidates under `AdaptiveLink.robust_rx_scan`; the list is
  `receive`'s own, exposed read-only as `AdaptiveLink.robust_rx_candidate_links` and pinned to
  `receive` by test) the receiver builds one detector per window and feeds it every poll. A
  detection **schedules a whole-buffer decode at start + on-air + the 0.25 s tail guard** for each
  candidate length of its group (shortest first); a scheduled burst holds the ceiling open exactly as
  a seen carrier does; a hit resolves the window (D3's hold from the decoded link's own geometry
  when that end is later); a miss releases the entry and, once none remains past the ceiling,
  resolves as `ceiling` with that decode's result rather than paying a second one. **Spans are
  untouched**: the decode inputs are what they were, only their timing moves (R5(b) — a detection
  can cost a decode, never a burst). Coherent-only windows build no detector and are byte-identical.
* **The foreign-signal latch is bounded** three ways: a start at or past the ceiling is not this
  window's burst; at most `CRAWL_DETECT_MAX_DECODES = 6` scheduled decodes per window; every end is
  clamped inside the capture arena. A re-crossing of the same length inside an already-scheduled
  burst is suppressed (rungs 19–21's M-ary comb overlaps the preamble tones and re-crosses L192 at
  0.62–0.65 inside a frame). So the window can outlive its ceiling by at most one candidate frame.
* The station: `--crawl-detector` (default on) / `--no-crawl-detector` (A/B and kill switch),
  logged in the session record; reachability row `crawl_burst_detector` (`required`, the closure
  pin moves 58 → 59 for `modem/crawl_burst_detector.py`).

## 2. Calibration — the thresholds (`sim`)

The statistic is an argmax over CFO and always returns something (T7: on noise the L48 pattern
reads ~0.6), so each pattern length's threshold is the quantile of the per-start statistic **on
white Gaussian noise alone** giving `FALSE_ALARM_PER_S = 1/600` crossings per second of searched
audio — one in ten minutes per length — never pooled across lengths. 4 h of noise per length
(1.37 M / 1.35 M / 1.33 M starts), 1 h held out:

| L | threshold | noise median | p90 | held-out events/h, 4 kHz path | held-out events/h, 48 kHz decimated streaming path | target |
|---|---|---|---|---|---|---|
| 48 | 0.7324 | 0.5815 | 0.6244 | 5.0 | 3.0 | 6.0 |
| 192 | 0.6219 | 0.5408 | 0.5627 | 4.1 | 6.0 | 6.0 |
| 384 | 0.5868 | 0.5289 | 0.5444 | 4.1 | 9.0 | 6.0 |

**F_cal did not fire**: the thresholds transfer to the 48 kHz path within 3× of target everywhere
and are silent nowhere (an event = a run of crossings; adjacent starts overlap, so the event rate
sits at or below the per-start target).

## 3. Reach (`passband-sim`, `ccir_moderate` + 8 Hz, 48 kHz capture, 24 seeds per point)

The rung's own DATA burst behind 6–8 s of noise, through the streaming 48 kHz path; a detection is
a refined start within 1 s of the true preamble start.

| L (rung) | floor | SNR@4k: P(detect) / P(decode), 24 seeds | start error med / p90 | spurious (in-burst re-crossings, all SNRs) |
|---|---|---|---|---|
| 48 (16) | −11.0 | −17: 0.75/0.21 · −15: 0.83/0.46 · −14: **0.92**/0.62 · −13: 1.00/0.83 · −11: 1.00/1.00 · −8: 1.00/1.00 | 3 ms / 6 ms | 28 |
| 192 (19) | −11.0 | −17: 1.00/0.00 · −15: 1.00/0.08 · −14: 1.00/0.38 · −13: 1.00/0.58 · −11: 1.00/0.96 · −8: 1.00/1.00 | 2–3 ms / 5 ms | 78 |
| 384 (18) | −20.0 | −26: 0.58/0.00 · −24: 0.88/0.08 · −23: **1.00**/0.33 · −22: 1.00/0.67 · −20: 1.00/0.96 · −17: 1.00/1.00 | 2–4 ms / 5 ms | 14 |

P(decode) is the rung's own receiver on the same audio (the crossings reproduce the declared
floors: 1.00 / 0.96 / 0.96 at each floor); at every point P(detect) ≥ P(decode), so the detector is
never what limits a decode. The provisional-to-refined lead is 10–30 ms at the floors and grows to
0.6 s (L48) / 5.6 s (L192) at floor + 3 dB, the high-SNR saturation the refinement exists for.

**F_reach did not fire**: P(detect) at floor − 3 dB is 0.92 (L48), 1.00 (L192) and 1.00 (L384); the
refined start's error is 2–4 ms median, 4–6 ms p90, never over 0.5 s. L192 has margin to spare
(1.00 six dB below its floor); L48's reach ends 4–6 dB below rung 16's floor, which is where P11
bracketed the short preamble's own acquisition limit (−13…−15 dB@4k). "Spurious" counts extra
final detections of the same length inside the burst — the M-ary payload re-crossings the receiver
suppresses — and grows with SNR as expected.

## 4. False alarms on real band noise (`real-HF`) — F_real FIRED

Every KiwiSDR capture in the main checkout's `results/active_sounding` (337 captures, 12 kHz IQ →
4 kHz USB audio at the dial, DC-blocked, every keyed block masked ± 6 s from the manifest, stretches
≥ 60 s): **7.87 h of real band noise**.

| L | events/h at the white-noise thresholds | white target | ratio |
|---|---|---|---|
| 48 | 65.8 | 6.0 | 11× |
| 192 | 37.4 | 6.0 | 6.2× |
| 384 | 25.8 | 6.0 | 4.3× |

(The first 60-capture pass read 43.8 / 25.4 / 14.6; the whole corpus is worse.) A real band is not
white: the worst capture carries a steady line at 291 Hz, +18–22 dB — a signal on the preamble's
lower tone — and the quietest quartile of captures (−87…−76 dBFS) is no worse than the loudest on
L192/L384, so it is in-band signals, not quantisation. The synthetic cases say which kind
(§5): a steady carrier does nothing (the pattern is balanced), an RTTY-like 2-FSK neighbour with a
170 Hz shift near the tone pair fires L48 591 times an hour, impulsive QRN fires L48 34/h.

**Re-calibrating on real noise is not an option.** The thresholds giving the same per-start rate on
the real corpus are 0.874 / 0.840 / 0.859, and at those the reach collapses: L384 detects **0/24 at
its own −20 dB floor**, L48 0.71 at its floor, L192 1.00 only from the floor up. The real band's
tail is foreign 2-FSK and keyed signals, and no threshold separates them from a weak genuine
preamble — the pattern correlation is the only discriminator, and it needs length (L384 is 2.5×
better than L48 on the same band). So the shipped thresholds stay the white-noise calibration, the
noise control the gate names, and **the real-band rate is the measured cost**: one scheduled decode
per ~55 s (L48), ~97 s (L192), ~140 s (L384) of listening, each bounded, none able to shorten a
window. An idle robust-capable responder (candidates L384 + L192) pays about one extra whole-buffer
decode per minute; a Pi's cost per such decode is unmeasured (a Python ratio bounds nothing).
Two levers for the owner, neither taken here: L192 keeps P(detect) = 1.00 down to floor − 4 dB at
a threshold of 0.72 (per-start crossings 8× fewer); and the scheduled decode could run the robust
candidates only (a detected burst is crawl by construction), which would spare the coherent passes.
`--no-crawl-detector` is the kill switch.

## 5. Synthetic impairments and CPU (`sim`)

| impairment (1 h each, +floor 0.05) | L48 events/h | L192 | L384 |
|---|---|---|---|
| impulsive QRN, 5/s, +30 dB, 2 ms | 34 | 1 | 0 |
| steady carrier at 300 Hz, +20 dB | 0 | 1 | 1 |
| RTTY-like FSK, 45.45 Bd, 170 Hz shift at 360 Hz, +10 dB | 591 | 84 | 11 |

**CPU, F_cpu did not fire.** Per 0.1 s poll on the 48 kHz path, BLAS pinned, `process_time`, 5
repeats (darwin arm64 — a ratio, never a budget): three groups armed **0.913 ms** (0.89–0.96), one
group 0.472 ms, against **4.759 ms** (4.69–4.79) for one coherent `detect_cfar` pass — **0.19×**
the detect the receiver already runs every poll. The ledger's `crawl_detector_s` records it per
window; the CPU model does not price it yet.

## 6. The receiver A/B (`passband-sim`, paired seeds, `det-ab`)

**NOT RUN — killed at the owner's wrap-up (usage limits), 2026-09-28 13:45.** The sweep is
written with its falsifiers (`run_crawl_receive_fidelity.py det-ab`, `DET_AB_GRID`); it pairs
`nodet` against `fixed` on every crawl rung at floor and floor + 3, the four carrier-visible D3
points, and the idle CONNECT at 1/5/10/40 s. What exists on the real receiver so far is one seed
per case in `arq/tests/test_crawl_burst_detector_rx.py` (`passband-sim`, AWGN): rung 19 at
−8 dB@4k stops +0.34 s after the burst instead of +20.84 s at the ceiling, and the idle rung-18
CONNECT at −15 dB@4k stops +0.27 s after the CONNECT instead of +74.8 s. Resume:
`python scripts/run_crawl_receive_fidelity.py det-ab --trials-high 16 --idle-trials 12 --jobs 3
--out results/crawl_detector_det_ab.json`.

## 7. Robust establishment at −15 dB@4k on the real receiver (`passband-sim`, e2e)

**NOT RUN — same wrap-up.** The harness is ready (`run_crawl_fidelity_e2e.py --ladder full
--snr -15 --arms real --rx-arms det,nodet`, reporting `connect_ack_at_s` / `established_at_s`
per seed). The model's prediction for it is §8's `static−15-robust` row (0/16 → 16/16); the one
real-receiver seed in the tests above establishes the mechanism (the idle window resolves at the
CONNECT's end), not the session. Resume: the command above with `--seeds 0,1,2 --jobs 3
--max-virtual-s 1500 --out results/crawl_detector_e2e.json`.

## 8. The model, and the verdicts re-run (`sim`)

`arq/rx_window_model.py`: `"tracker"` is now the receiver with the detector — a crawl burst is
detected with `DETECT_CAL`'s probability for its preamble length at its SNR@4k (§3; keyed by length,
because the preamble is what is detected: L48 on rung 16 and the short control frame, L192 on
17/19/20/21 and the lean control, L384 on 18 and the deep CONNECT), resolves at its end +
`POST_HOLD_OFFSET_S`, and a detected burst whose decode fails releases the window at that end, not
one `gone_s` later. `"tracker-nodet"` is the receiver of `crawl_receive_defects_2026-09-28.md`
(D1–D3, no detector); `"tracker-o2"` is kept as the pre-build prediction (a flat 6 dB reach, no
failed-detection term).

`scripts/run_crawl_fidelity_verdicts.py --seeds 16 --models ideal,tracker-nodet,tracker`, `shipped`
configuration (S2 at N=3/extra=4, the 900 s hold, and this tree's gates 13/14: control on the
fallback rung capped at 19, per-frame SNR timing), paired by seed; 0 invariant violations in 576
runs. `×` = median `t_delivered` over the ideal on both-complete seeds; s = mean session length.

| scenario | ideal | tracker-nodet (D1–D3, no detector) | **tracker (with the detector)** |
|---|---|---|---|
| static+12 / +4 / +12-loss0.2 / drift | 16/16, ×1.00 | 16/16, ×1.00 | 16/16, ×1.00 |
| fade+6-to−6@10s | 16/16 (16 during), 292 s | 16/16, ×1.99, 590 s | 16/16, **×1.08**, 301 s |
| **static−15-robust** | 16/16, 3400 s | **0/16** | **16/16, ×1.02**, 3468 s |
| fade+6-to-0@8s | 16/16, 209 s | 16/16, ×2.74, 449 s | 16/16, **×1.46**, 229 s |
| h6-static0 | 16/16, 215 s | 16/16, ×3.50, 586 s | 16/16, **×1.00**, 228 s |
| fade+6-to−13@10s | 16/16 (16 during) | 16/16 (5 during), ×2.04 | 16/16 (6 during), ×2.03 |
| fade+6-to−18@10s | 16/16 | 16/16, ×1.12 | 16/16, ×0.97 |
| vanish@10s (end time) | 0/16, 1007 s | 0/16, 941 s | 0/16, 941 s |
| fade−13, vanish@300s | 10/16 | 3/16 | 2/16 |

The model reproduces the pre-build prediction where it mattered — `static−15-robust` 0/16 →
16/16 at ×1.02 of the ideal, the lock-step arms back to ×1.00–1.08 — and, as `tracker-o2`
predicted, does not close the fade arms below rung 19's floor (×2.03 on −13 dB, deliveries during
the fade 5 → 6 of 16): there the peer, in recovery itself, keys nothing inside most windows, which
is the protocol's term and not the receiver's. `fade+6-to-0` improves ×2.74 → ×1.46 rather than to
the ideal because control frames on rungs 17/18 are detected but the fallback exchange is not in
lock-step. The `vanish` arms measure termination and do not move.

**Which verdicts move** (`--configs shipped,s2_off,hold_off --models tracker-nodet,tracker`,
16 seeds, 0 violations in 1152 runs; completions, tie → median `t_delivered`):

| verdict | scenario | tracker-nodet | **tracker** | moved? |
|---|---|---|---|---|
| S2 on vs off | fade+6-to−6 / −13 / −18 | 16v0 / 16v0 / 16v0 | 16v0 / 16v0 / 16v0 | no |
| S2 on vs off | fade+6-to-0 | 16v10 | 16v10 | no |
| S2 on vs off | **h6-static0** | **16v8** (S2 rescues it) | **16v16, S2 slower by 1 s** | **yes — back to the ideal's sign**: S2's rescue here was the blind ceiling's artefact; with the burst detected the 0 dB session completes either way and S2 costs 1 s, which is the "−25 % premium" the gate accepted, now nearly gone |
| S2 on vs off | **static−15-robust** | 0v0, moot | **16v10 (+)** | **yes — measurable for the first time** on the modelled deployable; S2 on wins 16v10, the ideal read 16v14 |
| hold on vs off | fade−13 | 16v11 | 16v12 | no |
| hold on vs off | fade−18 | 16v16 (tie) | 16v16 (tie) | no (the 13v16 flip of `crawl_receive_defects` is gone on this tree either way: gates 13/14 landed since) |
| hold on vs off | vanish@10s (end time) | 941 s v 2355 s | 941 s v 2355 s | no |

So the detector moves two verdicts and both toward the ideal receiver's reading: `h6-static0`'s S2
premium is restored to the small, accepted cost the owner priced it at, and robust establishment at
depth becomes a scenario the deployable's model completes, on which S2's own sign can finally be
read (on: 16/16 at 3468 s; off: 10/16 at 3812 s). Every other sign is unchanged.

## Tests

**Full suites NOT RUN (wrap-up).** Run on this tree, single-process, BLAS pinned, exit code
gated: `modem/tests/test_crawl_burst_detector.py`, `arq/tests/test_crawl_burst_detector_rx.py`,
`arq/tests/test_rx_window_model.py`, `arq/tests/test_crawl_receive_defects.py`,
`scripts/tests/test_reachability.py` — **121 passed, 5 xfailed, exit 0** (the model test file ran
before `DETECT_CAL` was filled; its detector-dependent assertions have not been exercised).
Still to run: `arq/tests` (minus `test_par_bench.py`), `radio/tests`, `scripts/tests` incl. the
station tests. The closure pin moved 58 → 59 (`modem/crawl_burst_detector.py`).

## Limits

* Reach and the receiver A/B: `ccir_moderate` + 8 Hz, one channel, 16–24 seeds per point; the
  e2e session on AWGN.
* Real-band false alarms are from KiwiSDR captures at 12 kHz IQ, most at −70 dBFS or below; a
  station's own sound card at 48 kHz has not been measured, and a real receiver's AGC has never
  seen the detector.
* The thresholds are white-noise quantiles at one chosen rate (1/600 s); the rate was chosen, not
  swept, on the argument that a false alarm is a bounded decode.
* The detector's CPU is a Mac ratio; the Pi figure is the R1 question.
* The e2e arm bounds each session at 1500 virtual seconds: it measures establishment and the first
  exchanges, not completion, which the anchor-pin gate (C1, gate 13) owns.
