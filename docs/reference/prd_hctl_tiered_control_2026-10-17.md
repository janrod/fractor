# PRD — H-ctl, tiered robust control: control that is only as deep as the path

**Status: built 2026-10-17 behind `--tiered-control`; every falsifier leg holds (§5); default-on
with the v5 bump, owner's call.** The direction has had the owner's GO since 2026-10-07 (BACKLOG H-ctl). The re-scope measurement is
[`hctl_control_airtime_2026-10-16.md`](../bench_results/hctl_control_airtime_2026-10-16.md).

## 1. The problem, measured

In robust 3 kB sessions at −5…−15 dB@4k (`sim`, protosim, 8 seeds), **control-only key-downs are 56–70%
of key-down airtime**. Rung 18 carries 30–44% of that control at −5…−12 dB, in frames built for
−22.7 dB. The routing today (`AdaptiveLink._robust_control_target`):
* CONNECT and CONNECT_ACK on rung 18, a 232-bit block, at every depth;
* lean control (ACK, KEEPALIVE, DISCONNECT) on rung 17's 17.7 s frame down to −17 dB, rung 18 below;
* the 96-bit short frame on rung 19's geometry (4.16 s) only while a fade fallback is armed (A7 (a)).

A session at −5 dB pays a −22.7 dB establishment and −17 dB control for a path that carries rung 20.

## 2. Research — the baseline copied, and the improvement

* **Baseline: the incumbents start robust, not deepest, and keep control short.**
  * Mercury opens on its most robust data mode (DATAC15, about −10.75 dB@4k on AWGN) with a 10 s hold.
  * PACTOR-4 opens at SL1 (traffic floor about −14…−16 dB@4k, inferred).
  * VARA's ACK is an 842 ms FSK burst, PACTOR's a 0.12 s control signal
    ([`prior_art_arq.md`](prior_art_arq.md)).
  * ARDOP repeats its connect request (`ARQConReqRepeats = 5`) rather than lengthening it.
* **Copied:** establishment as a ladder of attempts, not one deepest frame; lean control sized to the
  depth the peer's own report states.
* **Improvement over the baseline**: the ladder reaches −22.7 dB when it must, which none of the
  incumbents' start modes does. Rung 18's CONNECT stays as the last rung of the establishment ladder.

## 3. Solution

1. **Establishment ladder.** A robust CONNECT first flies the 96-bit short frame's geometry (rung 19,
   to about −11 dB), then rung 17 (to −17), then rung 18's 232-bit block (to −22.7). The ladder steps
   after each failed attempt, the way ARDOP repeats. The responder already tries every robust-control
   candidate on an idle window, so its candidate list gains the shallower CONNECT geometries.
2. **Lean control by depth.** With a peer report: the short frame at or above −11 dB, rung 17 to
   −17, rung 18 below. With no report (before the first one), as today.
3. **Detected ACK size from the peer's report** (the H-ctl row's third clause), unchanged in scope.

**Cost.**
* A CONNECT on the short-frame geometry is a new frame and geometry pairing, so the receiver gains
  candidates: CPU on idle windows, and one more CRC-16 trial (about 1.5e-5 a try).
* A path deeper than the first rung pays one failed attempt per rung skipped: up to about 4 s and 18 s
  before rung 18 at −20 dB.
* No header field changes, but a station without this cannot answer a CONNECT on the new geometry. It
  belongs in the v5 bundle's version bump (W-v5).

## 4. Falsifier, written 2026-10-17 before any build

Protosim, paired seeds, today's ladder, arms `shipped` and `tiered`:
* robust sessions, 3 kB and 60 B, at −5 / −8 / −12 / −15 / −20 dB@4k on `moderate`, 16 seeds:
  * the median session completes ≥ 1.3× faster at −5 and −8 dB, and ≥ 1.05× faster at −12 dB;
  * no cell falls below 0.98×, −15 and −20 dB included (where every attempt but rung 18's is wasted);
  * no cell completes fewer sessions;
* the standing matrix and the deep fades: every scenario ≥ 0.98×;
* zero invariant or integrity failures;
* passband check before the protosim price: the short-frame CONNECT decodes at FER ≤ 0.10 at −11 dB on
  `moderate` through the station chain, 256 blocks.

If any fails, it is parked with its numbers and the shipped routing stays.

**Amended 2026-10-17, before any build or run** (owner gate). The first form asked ≥ 1.3× at −5…−12 dB.
The record's own shares bound what the change can save of key-down time:
* −5 dB: rung-18 control is 31% of key-down and rung-17 lean control 6%, so at most about 33% (≈ 1.5×);
* −8 dB: 25% and 10%, about 30% (≈ 1.45×);
* −12 dB: 18%, with lean control staying on rung 17 and CONNECT moving from rung 18 to 17 after one
  failed short attempt, so about 10% (≈ 1.1×).

Turn gaps dilute all three on the wall clock. A 1.3× bar at −12 dB would fail a correct build, so −12
dB asks ≥ 1.05×. Arithmetic, not a measurement.

## 5. Evidence log

* 2026-10-17, built behind `--tiered-control` and run against the amended falsifier
  ([record](../bench_results/hctl_build_2026-10-17.md)). Control geometries measured on real frames
  (rung 19 232-bit −11.40 dB, rung 17 −18.26, rung 18 −22.74) and priced in protosim on their own
  curves. Passband check FER 0.051 at −11 dB (a first, random-bits run read 0.102; the harness disabled
  the receiver's CRC-gated retries, fixed before any verdict). Protosim: 1.77 / 1.60 / 1.42 / 1.21× on
  3 kB at −5 / −8 / −12 / −15 dB, 2.3–3.5× on 60 B, the matrix and deep fades 1.000×, zero failures.
  **Every leg holds; default-on with the v5 bump, owner's call.**
