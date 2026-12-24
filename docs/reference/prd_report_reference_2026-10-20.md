# PRD — C-ref: a robust-frame SNR report over-rates the path for the next coherent pick

**Status: Approved 2026-10-21 (option B, behind a flag); not built as of 2026-11-14; folded into the step-up report 2026-11-15 ([PRD](prd_report_step_up_2026-11-14.md) §3.1, [DECISIONS](../DECISIONS.md)). In v5 numbering the anchor is rung 3 ("rung 8" and "rung 22" below are v4).**
BACKLOG C-ref.

## 1. The problem, measured

On the bench (`RF-bench`, session 176, [record](../bench_results/depth_pair_2026-10-20.md)) the FTX-1F read the IC-7300's
robust CONNECT at −0.7 dB@4k and its first coherent burst (rung 22) at −4.9 dB, 4.2 dB apart at natural drive. The
initiator chose rung 22 (floor −3.0 dB) from the −0.7 dB report, flew it about 2 dB under its floor, and lost one of its
two bursts before OLLA and the fade fallback walked it down.

The cause is the repo's own lesson, "an SNR label belongs to one waveform" ([`LESSONS.md`](../LESSONS.md)). At
natural drive (`arq.phy.cap_natural_drive`) a robust frame keys about 6.6 dB above a coherent burst in the sim (4.2 dB
measured here; 1.5 dB with `--tx-peak`). Every coherent floor is measured on a coherent emission. So a report measured
on a robust frame is several dB optimistic for any coherent rung. The selector does not know which family a report was
measured on. It bites at exactly one moment: the first coherent pick after a robust establishment, when the only
report in hand came from a robust frame. In a coherent session every report is measured on a coherent burst.

## 2. Research — what the incumbents do ([`prior_art_arq.md`](prior_art_arq.md), "rate change", "start mode")

* **Mercury** opens on its most robust data mode (DATAC15) with a 10 s hold. It steps up only after +5 dB and two
  clean ACKs, picking from the peer's SNR plus OLLA. Its ladder is one family, so its reports share a reference.
* **VARA and ARDOP** start low and climb on delivered quality; neither keys two families at different power.
* No incumbent was found to correct a report across waveform families, because none mixes families at different
  keyed power. Their answer to "is the first pick safe?" is to start low and climb, which is hysteresis, not a model.

Fractor's prior-art table already carries "1 dB step hysteresis (Mercury +5 dB and 2 clean ACKs)" as a deviation with no
measurement behind it.

## 3. Two candidate solutions

* **A — reference the report to the emission it was measured on (the improvement).** The receiver knows which family it
  decoded; it subtracts that family's keyed-power offset against the coherent reference before the report goes on the
  wire, or the selector does on reading it. The offset is a property of the drive: natural (≈ 4–6.6 dB), `--tx-peak`
  (≈ 1.5 dB), calibrated. The peer's drive regime would have to be known (CONNECT bit 6 already says "calibrated";
  natural versus `--tx-peak` is not on the wire), or the offset learned in-session from the first frames of each
  family. Cost: a per-drive constant or a learned term, and a report whose meaning changes.
* **B — copy the incumbents (the baseline).** After a robust establishment, the first coherent DATA flies the anchor
  (rung 8), the most robust coherent rung. It steps up only once a report measured on a coherent burst clears the next
  rung by its step-up margin, as Mercury steps up only on its own mode's evidence. No wire change; it costs one or two
  anchor-rate bursts per robust-established session.

## 4. Review — falsifiers, written before any build

In the wall-clock passband sim (`arq.wallclock_sim`, natural drive: protosim prices every rung at one label and cannot
see the offset), sessions that establish robust and then go coherent: −8, −5 and −2 dB@4k on the anchor's label,
`moderate`, 16 paired seeds, 3 kB, against today's selector:
* **F1:** the first coherent burst after a robust establishment is lost on ≤ half as many seeds as today;
* **F2:** median session time ≤ 1.00× today's at each SNR, and no fewer completions;
* **F3:** the standing protosim matrix unchanged (≥ 0.98×, same completions), since a coherent-only session never meets
  the case;
* **F4 (A only):** the offset A applies is within 1 dB of the in-burst SNR difference the sim measures between the two
  families.

B is preferred if both pass: it follows the incumbents, needs no wire change and does not depend on knowing the
peer's drive. A is the fallback if B's anchor bursts cost F2.

## 5. Gate

Owner: build A, B, or both behind a flag for the paired run.
