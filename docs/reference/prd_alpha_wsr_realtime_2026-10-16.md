# Product PRD — WS-R, real time: it keeps up on the computer you own

**Status: proposal 2026-10-16 — strategic product PRD for the public alpha; owner gate open; nothing
built by it.** One of seven, one per workstream; siblings are linked from
[`../BACKLOG.md`](../BACKLOG.md).

## 1. The product, in one paragraph

The alpha's real-time product is a promise about the user's own computer. On a stated class of laptop
or desktop, the receiver keeps up with the air, and replies land inside the turnaround the protocol
declares. The Raspberry Pi is not in the alpha (the alpha spec's non-goals, and G4 not started). The
port target is Rust, but porting at all is still a kill gate
([`prd_rust_port.md`](prd_rust_port.md) §9). What the alpha must not do is ship a protocol whose
timing only works on the owner's M2 Max.

## 2. Who it serves, and the promise

| promise | how it is measured | today |
|---|---|---|
| it runs in real time on named hardware | CPU seconds per second of airtime, per rung, per platform, quoted with the platform | published for the M2 Max: 20–72× real time on the coherent rungs, 200–370× on the robust ([`../RESULTS.md`](../RESULTS.md) "The real-time envelope") |
| replies land in their slot | the reply-window decode takes less than the declared turnaround on the slowest supported machine | not met: ≈ 1.05 s median against a 0.5 s slot on the bench Macs (M1 Pro, M2 Pro) |
| a user knows if their machine is enough | a check the user can run, with a pass line per rung | none |
| the Pi question gets an answer | Stage 0 of the port, a kill gate | paused; a 4× decode speedup or more is needed ([profile](../bench_results/rx_cpu_profile_2026-10-12.md)) |

## 3. Baseline copied, and the improvement

* **Baseline:** VARA and ARDOP publish minimum PC requirements and run on modest Windows machines.
  ARDOP runs on a Pi. Mercury ships packages for three platforms.
* **Improvement:** none claimed for the alpha. The engineering stance says that if no improvement can
  be named, copy the baseline: publish a supported-hardware line backed by a measurement.

## 4. Alpha scope

**In:**
* the envelope measured on a mid-range Linux laptop as well as the Macs (R-env);
* the reply-window decode brought inside the turnaround, or the declared turnaround raised to what is
  measured (with C-turn and A5-l);
* a user-runnable speed check (part of `--dry-run` or a doctor command, O-pkg).

**Out of the alpha:** the Pi, the Rust port, and real-time guarantees on ARM single-board computers.

## 5. Exit criteria for the public alpha

1. The README names the supported hardware class and quotes the measured envelope for it.
2. On the slowest supported machine, the reply-window decode fits the turnaround the station declares
   (`RF-bench` on the bench Macs, `sound-card` on the Linux laptop).
3. A user can run one command that says whether their machine keeps up.

## 6. Outstanding work (IDs in [`../BACKLOG.md`](../BACKLOG.md))

R-env · C-turn (shared) · A5-l (shared) · R1, R2 (after the alpha).

## 7. Owner decisions this PRD needs

* The supported hardware class for the alpha (recommendation: 2020-or-newer x86-64 or Apple silicon,
  macOS and Linux; Windows out).
* Whether Stage 0 of the port starts after the alpha or waits for user demand.

## 8. Risks

* **The reply window grows with what it tries.** The decode cost scales with the listen window, not
  the burst ([`prd_rust_port.md`](prd_rust_port.md) §1.3). Every receiver fallback added (the DD
  retry, gate 11) spends this budget. The R-eq fallback was parked on its CPU (1.5–1.8×, 2026-10-15).
