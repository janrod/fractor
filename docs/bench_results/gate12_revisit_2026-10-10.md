# Gate 12 revisited: the crawl detector on every window vs idle windows only, −9…−17 dB@4k (2026-10-10)

Dated record; not edited after the fact. For the owner decision BACKLOG G12-r. Widens the single
−15 dB point of [`continuous_receive_true_level_2026-10-09.md`](continuous_receive_true_level_2026-10-09.md)
across signal levels. Same instrument, corrected drive (`passband-sim`): `run_crawl_fidelity_e2e.py
--ladder full --max-virtual-s 2500 --seeds 1-4 --arms real --rx-arms det,idledet --jobs 8`, Apple M2
Max, nothing else running. Files: `results/g12r_{-9,-12,-17}_2026-10-10.json`.

| dB@4k | detector | completed | session (median, virtual s) | key-downs | receive CPU (total) | CPU per virtual s | median reply latency |
|---|---|---|---|---|---|---|---|
| −9 | every window | 4/4 | 673 | 9 | 504 s | 0.188 | 1.64 s |
| −9 | idle only (shipped) | 4/4 | 701 | 10 | 494 s | 0.174 | 1.88 s |
| −12 | every window | 4/4 | **683** | 9 | **501 s** | 0.183 | **1.92 s** |
| −12 | idle only | 4/4 | 880 | 11 | 594 s | 0.168 | 5.14 s |
| −15 (2026-10-09, 8 seeds) | every window | 8/8 | **698** | 9 | **1039 s** | 0.186 | **2.28 s** |
| −15 | idle only | 8/8 | 929 | 12 | 1255 s | 0.169 | 4.37 s |
| −17 | every window | 4/4 | **699** | 9 | **507 s** | 0.182 | **2.27 s** |
| −17 | idle only | 4/4 | 930 | 12 | 590 s | 0.159 | 4.39 s |

* Neutral at −9 (session −4%, CPU +2%); from −12 down every-window finishes 22–25% sooner with
  14–17% less total CPU and about half the reply latency, at 8–15% more CPU per second of session.
* Gate 12 chose idle-only for CPU (+15.6% per session, measured with robust frames 16.6 dB hot).
  At the true level the per-session CPU argument reverses.
* Caveats: the seeds give near-identical sessions (one schedule per level), so the effective sample
  is one session per level; protosim cannot widen it yet (its window model has no detector,
  BACKLOG T-rw); the real-time question (CPU per second on a Pi) is unchanged in direction.
