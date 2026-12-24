# QRM prewhitening (`whiten_qrm`) — experiment harnesses

Reproducibility for [`../qrm_bench_ftx1f.md`](../qrm_bench_ftx1f.md): a co-channel carrier defeats
Schmidl-Cox timing *acquisition* (not the equalizer); frequency-domain prewhitening
(`OTALinkConfig.whiten_qrm`, reachable as `station_v0_03 --whiten`) fixes it, extending real-carrier
tolerance from ~−3/0 dB to ≤ −15 dB SIR with no clean-channel, deep-SNR, or fading regression.

Evidence class `sim` for the fade scripts, `SSB-chain` for the live ones. Run with BLAS threads
pinned (`OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1`). Bench devices: TX-500 =
Hamlib 2050 `/dev/cu.usbserial-0003` @9600, codec index varies per session (**re-map every time** —
AirPods etc. shift it); FTX-1F = Hamlib 1051 `/dev/cu.usbserial-0002` @38400; AirSpy HF+ 768 kS/s.

## Scripts → documented result

| script | evidence | what it measures |
|---|---|---|
| `fade_bench.py` | sim | no-carrier fade, one SNR: whiten OFF vs ON on flat / ccir_good/moderate/poor (n_taps=8) |
| `fade_sweep.py` | sim | `--mode nocarrier`: SNR sweep on moderate/poor (regression check). `--mode carrier`: fading **+** carrier at C/S −6…+6 (the capstone — OFF collapses, ON holds the fade-limited rate) |
| `added_carrier_surface.py` | SSB-chain | the **reliable** surface — real Fractor-alone + real carrier-alone captures combined at a controlled SIR, whiten OFF/ON. OFF cliff ~0 dB → ON ≤ −15 dB |
| `live_calib.py` | SSB-chain | live DUT sanity (Fractor-alone decode) + carrier-alone level at FTX RFPOWER steps → natural SIR. `TXDEV=<n>` sets the TX-500 codec index |
| `live_qrm_sweep.py` | SSB-chain | genuine two-radio simultaneous captures, carrier continuous, scaled Fractor for SIR. **Needs an 8 s capture window** — the two-radio path has ~2.7 s latency (AirSpy startup + USB-codec buffer), else the burst truncates at the edge (the original `qrm_sweep` artifact) |

## Regenerating the captures (hardware)

Captures are large session artifacts, not committed. Signal-alone (full-drive Fractor through the
TX-500) and carrier-alone (FTX-1F CW at 28.5815 MHz = +1500 Hz in-band) are captured on the AirSpy:

```
airspyhf_rx -r sig.iq -f 28.580 -a 768000 -g off -n 3840000   # 5 s; key TX-500 + play a frame
airspyhf_rx -r car.iq -f 28.580 -a 768000 -g off -n 2304000   # 3 s; key FTX-1F CW
```

Then e.g. `CAPDIR=. SIGCAP=sig.iq CARCAP=car.iq python added_carrier_surface.py`. All keying uses a
fail-closed wrapper (PTT dropped in `finally`, verified `t`=0); both radios transmit into dummy loads.
