# Correction: protosim replayed chain-priced rungs on a cliff; rung 23 and 64-QAM re-measured (2026-10-11)

Dated record; not edited after the fact. It corrects
[`qam_protosim_2026-10-11.md`](qam_protosim_2026-10-11.md) and the ladder-level numbers it quoted.
Evidence class `sim` (protosim), 8 paired seeds, median goodput. Rows `results/chainsrc_2026-10-11/`.

## The defect in the measurement

Protosim's channel model (`arq.protosim.FerModel`, `Scenario.fer_source = "shipped"`, the default)
replays a rung from its genie surface row when it has a `fer_key`, and otherwise from a logistic
**cliff with FER 0.10 at the rung's declared floor**. The chain-priced rungs 8, 22, 23 and any
injected rung have no `fer_key`, so the channel replayed them on that cliff (`fer_sources` in every
run record says so) while the controller priced them on their measured chain rows.

* Rung 23's declared floor is +2.0 dB (rung 4's +3.0 less the measured gain); its measured chain
  crossing on `good` is about +5.3. The channel therefore delivered rung 23 frames at FER ≈ 0.10 at
  +2 dB where the measurement says 0.33: the ladder-level A/B flattered it below about +6 dB.
* The 4× 64-QAM arm's declared floor was +24, so at +20 dB the channel killed every frame (FER ≈ 1)
  while the controller, on the chain row (FER 0.16), kept buying it: the "collapse to 0.13×" was
  this mismatch, not the protocol.

`Scenario.fer_source = "chain"` replays every coherent rung from its measured station-chain row.
Both harnesses now take `FERSRC=chain`; every number below uses it.

## Rung 23 against rung 4 (`good`, Doppler 0.1 Hz)

| scenario | burst 8 | burst 16 (station default) |
|---|---|---|
| +2 dB, 3 kB / 20 kB | 1.13× / 1.21× | 1.08× / 1.21× |
| +4 dB | 1.64× / 1.66× | 1.49× / 1.83× |
| +6…+10 dB | 1.30–1.44× | 1.08–1.41× |
| +12 dB | 0.99–1.00× | 0.98–1.00× |

The falsifier (≥ 10% better somewhere, none ≥ 10% worse) **still passes** at both caps; sessions end
the same or sooner. The cliff-replayed numbers overstated the bottom (1.63–2.59× at +2 dB, burst 8).
Rung 23 stands; its owner gate rested on the chain-measured crossing gain and on these.

## 64-QAM r2/3 (burst 16)

| arm | +20 dB 3 kB / 20 kB | +24 dB 3 kB / 20 kB | +26…+30 dB 3 kB / 20 kB |
|---|---|---|---|
| shipped code (k = 1296) | 1.00 / 1.00 (not flown) | 1.00 / 1.00 | 1.04 / 1.02–1.09 |
| 4× code (k = 5184) | **1.21 / 1.36** | **0.82** / 1.30 | 1.05 / **1.60** |

The 4× arm is a large gain on 20 kB transfers from +20 dB and does not collapse; it fires the
falsifier on one cell (+24 dB, 3 kB, −18%), so it is not proposed as is. The shipped-code arm still
tops at +9%. Next: why the short transfer loses at +24 dB.

## C-burst, re-measured on the faithful channel

The 2026-10-11 C-burst run (`qam_protosim_2026-10-11.md` §3) had used the cliff channel too, and
its decisive cells were rung 23's regime. Re-implemented unchanged and re-run with
`fer_source = "chain"` (23-scenario matrix plus rung 23's regime at burst 8 and 16, 8 seeds):

* the matrix is 1.00× throughout, as before;
* at burst 8, three cells lose 20–33% (+2 dB 3 kB 0.67×, +10 dB 0.76–0.80×): the falsifier as
  written still fires. (The candidate assumes up to 16 frames whatever the session caps at, so at
  burst 8 neither price is faithful.)
* at the station's burst 16 it is 0.97–1.17×, one cell better (+2 dB 20 kB, +17%), none worse.

Not enough to carry new pricing code; deleted again. If the burst price comes back, it should read
the session's own burst cap, not a constant.
