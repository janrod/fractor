# Product PRD — WS-C, rate control: the operator never picks a speed

**Status: proposal 2026-10-16 — strategic product PRD for the public alpha; owner gate open; nothing
built by it.** One of seven, one per workstream; siblings are linked from
[`../BACKLOG.md`](../BACKLOG.md).

## 1. The product, in one paragraph

A public-alpha user never chooses a rung, a baud rate or a mode. They start a session, and the link
does three things on its own:
* it finds the fastest rung that will deliver on today's path;
* it falls back through a fade without losing the session;
* it steps back up when the path recovers.

When it cannot deliver it says so and closes cleanly, instead of hanging. The controller is the
part of Fractor a user feels most and sees least. Its product is no settings, no stranded sessions,
and goodput close to what the ladder allows.

## 2. Who it serves, and the promise

| promise | how it is measured | today |
|---|---|---|
| no rate knobs for the operator | the station exposes no rate flag a user needs; defaults are the measured best | met: selection, OLLA, S2 fallback, the hold and the U1c upshift are all default on ([`../ARCHITECTURE.md`](../ARCHITECTURE.md) §3) |
| a session never strands | zero gave-ups with the prefix intact on protosim's standing matrix, deep fades included | one known strand: S2-r8, 1 of 64 sessions at the −6 dB fade with rung 26 ([record](../bench_results/rung26_deep_data_2026-10-14.md)) |
| it survives a fade and recovers | the standing −6 / −13 / −18 dB fades complete; recovery within the U1c bound | `sim`: deep robust 3 kB 0/64 → 64/64 after the mirror fix ([record](../bench_results/mirror_release_refined_2026-10-13.md)) |
| the speed it picks is the speed it gets | the price's turn cost matches the bench's measured turn gap; rows are the receiver that flies | not met: protosim charges 2.1–3.4 s per direction change against the price's 0.5 s ([record](../bench_results/turn_price_ab_2026-10-12.md)); rows are the bare receiver |

## 3. Baseline copied, and the improvement

* **Baseline:**
  * receiver-commanded rate (PACTOR CS4/CS5);
  * a step up on clean delivery (VARA ACK2, PACTOR);
  * an outer loop closing on delivery (Mercury OLLA);
  * a two-level budget before giving up (Mercury 180 s, ARDOP 120 s).

  All four are copied and default on ([audit](link_layer_divergence_audit_2026-10-06.md)).
* **Improvement, built and measured:** selection on expected goodput from measured station-chain FER
  rows, instead of fixed SNR thresholds. Programme B's adoption read 0.93–1.20× against the previous
  pricing, with no fewer completions (`sim`, [`../DECISIONS.md`](../DECISIONS.md) 2026-10-11).
* **Where Fractor still differs without evidence:** the Doppler gate on the calm rungs. No incumbent
  gates mode choice on Doppler ([`prior_art_phy.md`](prior_art_phy.md) §15). It stays on its
  falsifier (C-disp, 2026-10-12), and the remaining question needs dispersive sky captures.

## 4. Alpha scope

**In:**
* the turn price settled on the bench (C-turn) and the price corrected to it;
* the S2-r8 strand fixed;
* the selector re-priced on the station's T/2 rows (a re-run of the T/2 pricing Step 0 after C-turn);
* tiered robust control (H-ctl), if its re-scope after rung 26 and S2-r8 still shows a gain.

**Out of the alpha:**
* a model of time (C1);
* long-timescale link memory (LQA, frequency choice);
* payload-aware selection (falsified 2026-10-12);
* burst-size tracking (H5).

## 5. Exit criteria for the public alpha

1. Protosim's standing matrix (42 scenarios × 16 seeds, the station's ACK model) shows zero
   invariant or integrity failures and zero strands. The S2-r8 seed is a regression test.
2. The turn cost the selector charges is the bench's measured turn gap, within its spread
   (`RF-bench`, C-turn).
3. The selector prices on the receiver that flies (T/2), or a falsifier recorded why not.
4. On the bench, sessions with every default (B1) complete across a fade to −4 dB, as they did on
   2026-10-02 ([record](../bench_results/bench_robustness_2026-10-02.md)).

## 6. Outstanding work (IDs in [`../BACKLOG.md`](../BACKLOG.md))

C-turn · S2-r8 · C-price · C-t2 · H-ctl · C-burst · C-disp · C1, H5 (after the alpha).

## 7. Owner decisions this PRD needs

* After C-turn: which side moves, the price or the simulator. Then tabled switch points (C-price).
* H-ctl: build tiered robust control for the alpha, or after it.

## 8. Risks

* **The price is a model.** A correct turn cost on two bench Macs may not hold on a slower laptop.
  The reply-window decode already takes ≈ 1.05 s against a 0.5 s slot on the bench Macs
  ([`../RESULTS.md`](../RESULTS.md) "The real-time envelope"). WS-R owns that half.
* **Doppler unknown.** With the Doppler unknown, the gate keeps rung 23 off `moderate`, where it is
  the best rung (31.0% of Shannon at +3.5 dB). Only real dispersive paths can settle that.
