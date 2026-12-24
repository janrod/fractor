# Stage 1 bench — a multi-frame burst survives the real SSB chain

**Evidence class `SSB-chain`** — a Lab599 **TX-500 keyed into a dummy load**, received on an
**RSPdx-R2** over a short near-field link. Real radio audio processing (ALC, compander, crystal
filter, mic codec, PTT, Digirig), real TX↔RX oscillator offset — but **not** an ionospheric
path (that is still `real-HF`, Monkey #2). This is the [`bench_runbook_stage1`](../reference/bench_runbook_stage1.md)
Stage 1 test, run 2026-08-28 in Tokyo.

## The question

Every earlier `SSB-chain` result (E2, `RESULTS.md` §Real-radio SSB chain) sent **single frames**.
The burst receiver serves a whole key-down from **one** acquisition, re-tracking timing per
frame. A real crystal filter and a real TX/RX clock offset are exactly what decide whether that
one acquisition holds across the burst. **The gate: ≥ 7/8 frames bit-exact at 8 frames on QPSK.**

## Result — GO

Every run bit-exact. **55/55 frames across all burst lengths and constellations**, one
acquisition per key-down.

| run | frames decoded | CFO (Hz) | tune (Hz) | notes |
|---|---|---|---|---|
| qpsk f1 | **1/1** | +12.8 | −92 | single-frame regression (repeats E2 on today's setup) |
| qpsk f2 | **2/2** | +14.6 | −93 | |
| qpsk f4 | **4/4** | +11.2 | −89 | |
| qpsk f8 | **8/8** | +9.9 | −89 | **gate row — passed (≥ 7/8)** |
| qpsk f16 | **16/16** | +11.8 | −89 | one acquisition holds a 16-frame key-down |
| bpsk f8 | **8/8** | +6.9 | −81 | |
| 8psk f8 | **8/8** | +8.5 | −83 | |
| 16qam f8 | **8/8** | +18.7 | −96 | highest-order constellation tested here |

Payload `CQ DE FRACTOR E2` recovered on every frame. The point the gate exists to test —
per-frame timing re-tracking losing the clock offset partway through a key-down — **did not
happen**: burst length 16 decoded as cleanly as burst length 1.

Consistent **TX↔RX offset ≈ +7 to +19 Hz CFO** and a **−80 to −96 Hz dial offset** (TX-500
front-panel calibration; absorbed by `--auto-tune`). The decoder's `SNR@4k` estimate was
erratic on this near-field capture (reported +7 to +45 dB across runs that all decode bit-exact),
so it is not quoted as a link figure here; leakage pickup at 2 W is strong and every frame is
CRC-valid. Per-run captured `peak` sat at 0.049–0.054 (clean, no clipping).

## As-run setup

- **TX**: TX-500 at **2 W**, **50.153 MHz USB** (6 m), speech processor off, into a dummy load.
  Digirig audio (out dev 1) + **RTS PTT** on `/dev/cu.usbserial-0003`. `--amp 0.85 --loops 3`.
- **RX**: RSPdx-R2, **Antenna B + Bias-T** (active antenna near the load), SDR **gain 45**
  (= IF gain-reduction; 37 clipped, 50 was quiet).
- Whole chain: `run_e2_dummyload.py --tx-only …` → `soapy_capture.py` → `sdr_capture_decode.py
  --auto-tune`. Capture under brew python (SoapySDR binding), decode under the repo `.venv`.

This differs from [`bench_runbook_stage1`](../reference/bench_runbook_stage1.md) as written
(20 m / 14.075 MHz, Antenna A, no Bias-T) — the sheet's frequency is the campaign's HF plan;
this bench ran on the 6 m antenna already in place. The IQ files are kept as evidence in
`results/bench_stage1_6m/` (~454 MB, gitignored; re-decodable at home with different `n_taps`,
manual `--tune`, etc.).

## Operational note — SDRplay USB stability

The SDRplay API service **wedges after ~3–4 back-to-back captures** on this Mac
(`readStream err -1` warnings, then `sdrplay_api_Fail` on the next `activateStream`, then a
`ServiceNotResponding` abort mid-`ReleaseDevice()` that crashes the Python capture process). A
**service restart is not enough** — the USB device is left in a stuck state and only a **physical
replug** clears it (`--probe` succeeds after a restart but real streaming still fails; a short
real capture is the true recovery check). Running captures in `--session` mode (device opens
once, one segment per stdin line via a FIFO) reduces the open/close churn but does **not**
eliminate the drop under sustained use. Practical recipe that worked: replug, then take the
first (or longest) capture immediately while the device is freshest.

## Stack

Waveform is the E2 turbo-coherent link (`modem/otalink.py`), the same one the whole ladder
rides. TX/RX harness: `scripts/bench/run_e2_dummyload.py`,
`scripts/bench/soapy_capture.py`, `scripts/sdr_capture_decode.py`. Next up is
[`field_campaign_v03`](../reference/field_campaign_v03.md) Stage 2.
