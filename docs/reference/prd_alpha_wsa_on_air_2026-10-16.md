# Product PRD — WS-A, on air: proof that two real stations can talk

**Status: proposal 2026-10-16 — strategic product PRD for the public alpha; owner gate open; nothing
built by it.** One of seven, one per workstream; siblings are linked from
[`../BACKLOG.md`](../BACKLOG.md).

## 1. The product, in one paragraph

What a public-alpha user buys from WS-A is confidence and guidance:
* confidence that two Fractor stations complete a session over a real path;
* the evidence for which rungs have flown where;
* guidance earned on air: what antenna, band, time of day and power reach which rung.

Today the waveform is proven one way to 9212 km, and the link is proven two-way only on the bench
([`../ARCHITECTURE.md`](../ARCHITECTURE.md), "Where the project stands"). The alpha needs the two-way
session on air (G3, A3). The alpha spec allows shipping with A3 open only if the README says so in
plain words.

## 2. Who it serves, and the promise

| promise | how it is measured | today |
|---|---|---|
| it works between two real stations | one complete two-way ARQ session over a radiated path, then over an ionospheric one | bench only (to 200 kB both ways, `RF-bench`, [record](../bench_results/two_machine_bench_2026-09-30.md)) |
| a host works on air | one Pat-driven exchange on air | not flown (host interface Step 3) |
| the rungs a user will fly have flown | RRL per rung on the [scorecard](ladder_scorecard.md); every selectable rung at RRL ≥ 6 or labelled sim-only | 7 selectable rungs at RRL 7; rungs 0, 3, 6, 23–26 and the re-pointed rung 17 have no real-HF frames |
| the shipped defaults work on real radios | a bench session with every default on (B1) | the last full-defaults bench run predates the DD retry, R-eq 6 ms, LBT and U1c |
| the station guidance is earned | antenna, band and time guidance in the README, each line traced to a flight | antenna guidance from 2026-09-21; daytime dispersion and co-channel walls on 40 m ([record](../bench_results/sky_tests_2026-10-09.md)) |

## 3. Baseline copied, and the improvement

* **Baseline:** the incumbents' field hardening, a decade on air (PACTOR, VARA). The only way to
  match it is to fly. Copied practice:
  * a known-good control rung on every flight;
  * a keyed two-way tone check before every long run;
  * a two-ended watchdog.
* **Improvement, built:**
  * a re-decodable real-path corpus, where every capture is re-scored when the receiver changes
    ([record](../bench_results/corpus_rescore_2026-10-12.md));
  * readiness levels per rung (RRL 1–9) that count single bit-exact frames only.

## 4. Alpha scope

**In:**
* the bench sessions: O1 kill-9, C-turn, T-qam-6, B1, O5 Step 2, A5-l, P-emit;
* the next sky flight (A-sky): rung 26, the twins, a dispersive path, then a re-score;
* A3: the 6 m two-station session, run through the host interface if O5 Step 2 has passed;
* a two-way session over an ionospheric path if a second licensed station is available (the
  IC-705 portable station is one candidate).

**Out of the alpha:**
* an RRL 8 claim for every rung;
* long-term propagation statistics;
* operation from a Pi.

## 5. Exit criteria for the public alpha

1. B1 passes on the bench with every shipped default, `RF-bench`.
2. The README states "two-way over a real path: unproven" on its first screen. A3 is not an alpha
   gate (owner 2026-10-17); a 6 m test over tens of km in Kanto is a nice-to-have.
3. Every selectable rung's RRL is current on the scorecard, and the README names the rungs that have
   never flown.
4. The README's station guidance cites a flight or bench record for every number in it.

## 6. Outstanding work (IDs in [`../BACKLOG.md`](../BACKLOG.md))

O1 · C-turn · T-qam-6 · B1 · O5 Step 2 · A5-l · P-emit · A-sky · A3 · A3-HF · A-fl · C-disp · G12 · W1 · O9.

## 7. Owner decisions this PRD needs

* ~~Whether A3 must pass before the public alpha~~: decided 2026-10-17, it ships stated as unproven.
* Which second station and which band for A3-HF, and its date.

## 8. Risks

* **The second station is the critical path.** A3 needs a second licensed operator on air. Every
  other on-air item can run with one station and the KiwiSDR fan-out.
* **Band walls are real.**
  * On 40 m, daytime dispersion stops rungs 0–4 after about 07:40 JST, and a co-channel station
    took the acquisition in 65 of 156 blocks.
  * A flight plan must pick its window, or it measures the wall instead of the link.
