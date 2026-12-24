# Continuous receive at a true −15 dB@4k: the detector is what makes deep sessions work (2026-10-09)

Dated record; not edited after the fact. BACKLOG T-rd: the 2026-10-06 session A/B
([`continuous_receive_2026-10-06.md`](continuous_receive_2026-10-06.md)) and gate 12's ran robust frames
16.6 dB hot in the sim (fixed 2026-10-07, [`bench_b1b_rerun_2026-10-07.md`](bench_b1b_rerun_2026-10-07.md)),
so their "−15 dB" sessions were near +1.7 dB. Re-run here at the corrected drive, same command:
`run_crawl_fidelity_e2e.py --ladder full --snr -15 --max-virtual-s 1500 --seeds 1-8 --arms real`,
8 jobs, Apple M2 Max, nothing else running (`passband-sim`; the real receiver at both ends).
Files: `results/continuous_e2e_m15_trd_2026-10-09.json`, `..._trd_det_2026-10-09.json`.

| crawl burst detector | completed, bit-exact | session (virtual s) | key-downs | receive CPU (total) | CPU per virtual s | median reply latency |
|---|---|---|---|---|---|---|
| off | **0/8** — never established | 1624 (cap) | 12 | 2275 s | 0.175 | — |
| idle windows only (shipped since 2026-10-06) | **8/8** | 929 | 12 | 1255 s | 0.169 | 4.37 s |
| every window (gate 12's build) | **8/8** | **698** | **9** | **1039 s** | 0.186 | **2.28 s** |

## What it changes

* **The published "8/8 either way, +0.6% CPU" was the hot drive.** At the true level the detector
  is not a cost line: without it no session establishes in 1500 s; with it every one completes.
* **Gate 12 is reopened (owner).** It kept the detector to idle windows because every-window cost
  +15.6% receive CPU per session at the hot level. At the true level every-window finishes 25%
  sooner (three fewer key-downs), uses 17% less CPU in total and halves the reply latency; it costs
  ~10% more per second of session.
* Caveat: the 8 seeds give near-identical sessions (929 ± 1 s; 698 ± 1 s), so the effective sample
  is small — a wider scenario set (protosim's matrix) should precede any default change.
