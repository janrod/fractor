# Why the 64-QAM reply was late: decode cost is in the failure path, not the arithmetic (2026-10-19)

Dated record; not edited after the fact. Evidence class `sim` (CPU profiles, `time.process_time`, one thread, BLAS
pinned, M2 Max laptop; the station's bench figure is from the FTX-1F's M1 Pro). Prompted by BACKLOG Q-reply: the
FTX-1F took 3.06–3.25 s to decode a four-frame rung-27 burst and answered past the IC-7300's 3.08 s reply window
([`r3_ic7300_power_2026-10-19.md`](r3_ic7300_power_2026-10-19.md)). Owner: "these computations should take low
hundreds of ms".

**A successful decode is already that fast.** Through `RungLink(rung, frac_spaced=True)` (the station's T/2 receiver),
per frame, frames decoding on their first look: rung 0 26–32 ms, rung 8 43–46 ms, rung 24 72–84 ms, rung 27 113–172 ms.
A four-frame rung-27 burst: **375 ms**; through the station's own `AdaptiveLink.receive` with valid DATA frames,
**396 ms** in one pass (the `burst_len` stop skipped the fifth slot).

**A failed slot is 15–40× dearer.** On failure the demodulator runs the list-decoding lead fallback (gate 11): up to 5
leads × `n_turbo` 6 iterations × up to 25 LDPC iterations. Measured on rung-27 audio: one empty slot past the burst
1.5 s; a wrong-rung pass 2.1–4.6 s for 5 slots; the station's receive of the same burst with invalid payloads 3.3 s, of
which the failing anchor pass (2 slots, 80 turbo iterations) took 2.58 s. In one mixed set, 1040 of 1196 turbo
iterations (87%) ran on leads that never converged. The bench's 3.06 s therefore points at a frame that failed its
first look (the FTX-1F's record shows a Chase combine that turn); its capture was not kept, so which slot failed is
not shown.

**Two cheap remedies, measured and not adopted:**
* *Abandon a hopeless lead after its first turbo iteration* by its LDPC unsatisfied-check fraction: no threshold
  separates them. Leads that went on to converge read up to 0.377; dead leads (a wrong-rung pass) as low as 0.050.
* *Fewer inner LDPC iterations per turbo pass* (25 → 10 / 6): rungs 0 and 27 save 10–25%, but rung 24 at its floor loses
  3/48 and 36/48 frames and its CPU rises up to 18× as failures trigger the fallback; rung 8 at 6 loses 1/48 at 2.4×.

**What is left, as hypotheses to measure:** bound the failure path (the fallback's lead count, or a per-window turbo
budget that the reply slot sets), and keep a burst's capture whenever its decode runs long, so the slow case on the
bench can be replayed. Moving the arithmetic to Rust (R1) speeds both paths alike, and is still the Pi's lever (G4).
