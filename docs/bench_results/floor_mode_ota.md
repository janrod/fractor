# Floor mode over the air — first real-RF validation of the non-coherent deep-SNR waveform (2026-08-23)

Bench backlog item #1 (`docs/archive/project_tracker.md`). The non-coherent FSK **floor mode** — the
deep-SNR, phase-noise-immune half of the hybrid PHY and the project's PACTOR-4-*beating* claim — had
never touched real RF. This is its first flight, on the 915 MHz HackRF↔HackRF bench (clone TX → Pro RX,
the winning recipe: free-running crystals, 50 %-duty loop, warm-up + continuous RX, amp off, TX-VGA 40).

## Result

**Floor mode is BIT-EXACT over the air.** A BFSK floor frame (972 info bits, rate-1/2 LDPC) crossed
the air and decoded with BER 0 — acquisition (tone preamble + CFO), per-tone energy detection, LLRs,
and LDPC all survive a real analog transmit/receive chain.

```
config : BFSK (m=2), baud 500, tone spacing 500 Hz, fs 8000, f0 800, R=1, rate-1/2 LDPC
         972 info bits, 250 info bps, 4.34 s frame  (FloorLink + FloorOTALink)
chain  : FloorOTALink audio -> resample 8k->2M -> IF 4 kHz + a +200 kHz coarse-CFO pilot
         -> HackRF 915 MHz -> Pro RX -> coarse CFO from pilot -> downconvert -> FloorOTALink decode
decode : BER 0 (bit-exact), SNR@4k +28.5 dB, residual CFO +15.9 Hz (within the FSK ±60 Hz acq),
         acquisition metric 0.98, pilot skirt 0.47 (clean free-running)
```

## The deep floor survives real RF — and the floor mode is real-RF-*immune*

> **Superseded (see `coherent_depth_ota.md`):** the "coherent lost ~15 dB → the floor is ~13 dB more
> RF-robust = hybrid thesis demonstrated on hardware" comparison below is retired. The coherent RF
> penalty was later traced to a marginal capture + receiver bugs (n_taps over-fit + a spurious timing
> ramp), not phase noise, and is ~1 dB after the fixes. The floor mode's **own** result stands: bit-exact
> over real RF, ~2 dB waveform penalty, no channel/phase estimate needed.

Injecting calibrated noise on the **real-RF-captured** frame and sweeping SNR@4k (`inject_snr4k`, N=12):

| Floor of… | SNR@4k floor | reading |
|---|---|---|
| Pure sim (clean acquisition) | **−2 dB** | reference |
| Real-RF, **genie acquisition** (fixed timing/CFO) | **~0 dB** | waveform through real RF costs only ~2 dB |
| Real-RF, **full receive** (re-acquire under noise) | **~+6 dB** | acquisition-limited, not waveform-limited |

**The contrast that matters:** the *coherent* turbo mode lost **~15 dB** through this same real RF (LO
phase-noise wander; see `ota_915_hackrf2hackrf_2026-08-22.md`). The *non-coherent* floor waveform loses
**~2 dB** — **~13 dB more real-RF-robust**, exactly because it needs no carrier phase reference. That is
the hybrid-PHY thesis demonstrated on real hardware: coherent for speed on good channels, non-coherent
FSK for the deep floor where phase noise (and, on real HF, deep fading) would kill a coherent link.

## The limiter was acquisition — and a longer preamble closes it (DONE)

The gap between the genie floor (~0 dB) and the full-receive floor was the short **24-symbol tone
preamble** re-locking under noise — the same acquisition-is-the-OTA-limiter pattern the coherent mode
showed. Diagnosed on the real-RF capture: it is a pure **timing mislock** (the correlation peak gets
buried and the argmax jumps to a wrong window by tens–hundreds of symbols; CFO stays correct) — i.e. a
**processing-gain** problem, fixed by a longer preamble.

Validated efficiently by flying **one** frame with a 192-symbol preamble and re-running acquisition with
**prefixes** of it (24/48/96/192) against the same real-RF capture + injected noise (N=12):

```
preamble | +8dB +6dB +4dB +2dB +0dB -2dB      (FER)
  L= 24  | 0/12 0/12 0/12 3/12 10/12 12/12     acquisition-limited
  L= 48  | 0/12 0/12 0/12 0/12  2/12 12/12
  L= 96  | 0/12 0/12 0/12 0/12  1/12 12/12     ≈ decode floor
  L=192  | 0/12 0/12 0/12 0/12  0/12 12/12     = decode floor (0 dB); breaks at -2 = waveform floor
```

Monotone: a longer preamble walks the acquisition floor down to the ~0 dB genie/decode floor — the
acquisition penalty is **eliminated**. The cost is pure overhead but negligible for the floor mode's long
frames (96 sym ≈ 0.19 s at baud 500, ≈ 8 s at baud 12). **`FloorOTAConfig.preamble_len` default raised
24 → 96** (`modem/floor_otalink.py`; 140 floor tests pass). Reproduce: `hackrf_floor_ota.py` (fly),
`t7_prefix_sweep` method in this session's notes.

## Honest scope

- This is a **static-bench BFSK** at baud 500, not the deep −20 dB *flutter* rung (8/16-FSK, baud 12,
  R=4–6). Those rungs are 162 s–2.6 GB per frame at the HackRF's 2 Msps minimum (infeasible to fly), and
  higher baud breaks FSK orthogonality within the SSB band — so the bench validates the **real-RF chain +
  phase-noise immunity**, while the deep flutter floor stays sim/passband-validated
  (`docs/archive/floor_mode_rethink.md`). The two together cover the claim.
- 915 MHz is not an HF ionospheric channel (no real multipath/Doppler) — that's Monkey #2, the real HF
  radios (deferred, `docs/archive/project_tracker.md`).

## Reproduce

`scripts/bench/hackrf_floor_ota.py` (TX+capture+decode). Devices/recipe: `hackrf-ota-bench-quirks`
memory. Remote recovery if a unit hangs: `hackrf_recover.py`.
