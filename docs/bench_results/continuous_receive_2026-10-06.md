# Continuous receive: no robust frame lost at a window edge, every one decoded 0.28 s after it ends

**2026-10-06 night · `passband-sim`** (real audio through the station's own `RxTurn.receive_streaming`
and `StreamingReceiver`, `ccir_moderate` + 8 Hz dial offset, BLAS pinned). Design and falsifiers:
[`prd_continuous_receive_2026-10-06.md`](../reference/prd_continuous_receive_2026-10-06.md). Started by
`RF-bench` B1b ([`bench_defaults_2026-10-06.md`](bench_defaults_2026-10-06.md)): two of three 84 s
rung-18 CONNECTs lost across the responder's idle-window boundary, the third decoded 64 s late.

## The straddle sweep (`scripts/run_idle_straddle.py`)

One continuous noise stream, one rung-18 CONNECT built by the station's own transmit path, placed so
it starts *x* seconds before the responder's idle ceiling (149.81 s). The responder runs two
consecutive idle windows over the stream, as its idle loop does. Four seeds per cell; "late" is the
median decode time minus the frame's end on the stream's clock.

**−9 dB@4k, four arms** (`results/idle_straddle_m9_v2.jsonl`, before the scheduling fix below):

| x (s) | shipped | detector only | lookback only | continuous (both) |
|---|---|---|---|---|
| −5 | 4/4, 62 s | 4/4, 0.28 s | 4/4, 62 s | 4/4, 0.28 s |
| 2 | **0/4** | 2/4 | 4/4, 69 s | 4/4, 0.28 s |
| 8 | **0/4** | 4/4 | 4/4, 75 s | 4/4, 0.28 s |
| 15 | **0/4** | 4/4 | 4/4, 82 s | 4/4, 0.28 s |
| 25 | **0/4** | 4/4 | **0/4** | 4/4, 0.28 s |
| 40–80 | 4/4, 0.28 s | 4/4, 0.28 s | 4/4, 0.28 s | 4/4, 0.28 s |
| 90, 110 | 4/4, 6–26 s | 4/4, 0.28 s | 4/4, 6–26 s | 4/4, 0.28 s |

* **F_C1 holds**: both pieces decode 40/40.
* **F_C2 holds**: no seed the shipped receiver decodes is lost.
* **F_C3 holds**: each piece alone fails somewhere. The detector alone loses 2 of 4 at x = 2 s, where
  the preamble itself straddles the edge. The lookback alone loses every x = 25 s straddler and decodes
  the rest a window late.

## A defect found and fixed in the detector's scheduling

The same run diagnosed gate 12's "mis-timed detections" (an open item of
[`gate12_session_2026-10-05.md`](gate12_session_2026-10-05.md)). Re-classified by **refined** start,
the start the receiver schedules from, 37 of 40 detections in two failing seeds lay inside a real
transmission. Most were payload re-crossings 7–43 s into long frames, by a correlator of a *different*
pattern length than the one that scheduled the burst. Suppression was same-length only, so each bought
another whole-buffer decode. The early provisional starts (one preamble length before the burst) are
by design and are corrected by their own refinement.

Two rules were tried:

1. **Supersede within one preamble, else suppress** (any length). Falsified at −9 dB
   (`results/idle_straddle_m9_v3.jsonl`, continuous arm). Each re-crossing landed within 16 s of the
   last and replaced it, walking the scheduled decode forward through the 84 s frame. 39/40 decoded
   (one lost, x = 15 s), and 17 of the 39 came in 3–39 s late instead of 0.28 s. Traced on x = 80,
   seed 1: 17 supersessions in one window.
2. **Suppress any re-crossing inside a scheduled burst, any length** (landed). The scheduled decode stays
   at the first detection's computed end, and a re-crossing inside a burst whose decode missed is
   suppressed too. `test_a_re_crossing_of_any_length_is_suppressed_and_never_walks_the_decode` pins it.

**After the fix** (`results/idle_straddle_m9_v4.jsonl`, continuous arm): **40/40 decoded, every one
0.28 s after the frame ends**, including the worst case, at every offset from −5 to 110 s.

**−15 dB@4k, near rung 18's floor** (`results/idle_straddle_m15.jsonl`, fixed code):

| x (s) | shipped | continuous |
|---|---|---|
| −5 | 4/4, 62 s late | 4/4, 0.28 s |
| 2, 8, 15, 25 | **0/4 each** | 4/4, 0.28 s |
| 40, 60, 80 | 4/4, 0.28 s | 4/4, 0.28 s |
| 90 / 110 | 4/4, 6 / 26 s late | 4/4, 0.28 s |

Shipped 24/40; continuous **40/40, every one 0.28 s after the frame ends** (worst case included).

## The session A/B: is the detector good enough to be default-on?

Full-ladder sessions at −15 dB@4k (`run_crawl_fidelity_e2e.py --ladder full --snr -15
--max-virtual-s 1500`, seeds 1–8, the real receiver at both ends, continuous receive on in every
arm). Gate 12's pass rule: complete as often as without, at no more CPU. The criteria (D1 completion,
D2 CPU within 5%, D4 reply latency) were written into the PRD before each run. The CPU figure is
the whole session's `process_time`, Apple M2 Max, 8 jobs, nothing else running.

| detector | completed, bit-exact | receive CPU | vs off | median reply latency | file |
|---|---|---|---|---|---|
| off | 8/8 | 2132 s | — | 3.7 s | `continuous_e2e_m15_quiet.json` |
| every window (gate 12's build + the suppression fix) | 8/8 | 2465 s | **+15.6%** | 4.9 s | same run |
| **idle windows only (landed)** | **8/8** | **2165 s** | **+0.6%** | **3.69 s** | `continuous_e2e_m15_idle.json` (its paired off arm: 2151 s, 3.70 s) |

A first run of the every-window arm with other jobs sharing the machine read +13.9%
(`continuous_e2e_m15.json`); per-seed ratios spread 0.88–1.30 in both runs.

### Where the detector's CPU goes in session windows

The scheduled decodes were logged one by one on seeds 1 and 4 (`diag_o2_detections.py`, extended).
The detections themselves are right: by final start, 34 of 35 lie inside a real transmission, most
0.1–0.2 s after its start. Of 19 scheduled decodes, 6 hit. The 13 misses:

| class | misses | mechanism |
|---|---|---|
| shorter geometry decoded too early | 5 | one preamble pattern names several frame geometries (a 4.0 s and a 13.1 s candidate share L48; 26.9 s and 45.6 s share L384), so the shorter candidate's decode fires inside the real frame |
| undecodable frame | 4 | rung 20 frames at −15 dB, below their floor |
| re-crossing inside a burst never scheduled | 2 | 20–26 s into a 27 s frame whose start was not scheduled (why not was not traced) |
| no transmission | 2 | — |

Each miss costs a whole decode, and the window then decodes again at its own end. In session
windows that buys nothing: A3's scheduled end (default since 2026-10-06) already resolves a window
from its first decoded frame. In idle windows the detector is the only thing that resolves a deep
CONNECT before the ceiling, which is what lost B1b its handshake. Hence the idle scope. The geometry
ambiguity has an incumbent answer, a frame-type header after the leader (ARDOP, VARA). That would be
a wire change and is not proposed here.

### Verdict

* **D1, D2, D4 pass for the idle scope**: 8/8, +0.6% CPU, reply latency unchanged.
* **F_C1 holds with the scope** (`results/idle_straddle_m15_idle.jsonl`): 40/40 at −15 dB, every one 0.28 s
  after the frame ends.
* **D3 holds by diff**: nothing under `modem/` changed, so the noise calibration stands.

Landed default-on: `--crawl-detector` (scope `idle`) and `--continuous-rx`. `--crawl-detector-scope
all` keeps gate 12's every-window behaviour for A/Bs, and `--no-crawl-detector` is the kill switch.

## What is not measured

* On real radios: the bench re-run of B1b with continuous receive (BACKLOG).
* The lookback on the station's sound-card capture is unit-tested (`radio/tests/test_capture_lookback.py`:
  a seamless resample stitch across the start, to 1e-12) but has not run on a rig.
* Pi CPU (R1).
