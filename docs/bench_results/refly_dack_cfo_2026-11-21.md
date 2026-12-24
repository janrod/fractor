# Re-fly on two defect fixes: the reply-shape airtime and the detected ACK's carrier-offset cliff (2026-11-21)

Dated record; not edited after the fact. Evidence class `RF-bench` unless a line says `sim` or `stack-sim`. Owner's go
2026-11-21 ("GO GO GO"): re-fly 6 m both ways at the owner's power limits and the 28.580 MHz deep pair, on the fixes,
with the same transmit plan as [the power sweep and 6 m](bench_power_sweep_6m_2026-11-21.md). Shipped defaults,
no `--doppler`, `--top-rung` on the 6 m legs. Drivers and data: `~/fractor-bench-data/2026-11-21_bench`. Both rigs
restored to 28.580 MHz at bench power at the end (IC-7300 0.0745 / PREAMP 1, FTX-1F 0.5 / AMP1), PTT 0.

## The two fixes

1. **`0397bd4`, the reply-shape airtime** (found from this morning's logs, BACKLOG 2q). `DetectedAck.airtime_s`
   modulated a whole detected-ACK waveform on every read; turn-layer rule 3's `control_reply_shapes_s` reads it for
   every reply shape each control window (default since the v8 flip, 2026-11-11). The initiator's post-decode stage
   carried ~0.22 s from then on every `stack-sim` run (dated across `results/stacksim/`: 0.003–0.015 s to
   2026-11-10, 0.223–0.233 s from campaign 16) and on this morning's bench. Cached; the value unchanged.
2. **`5c298ad`, the detected ACK's carrier-offset cliff** (found on this re-fly). The detector correlates 32 ms
   segments: `sim`, +18 dB@4k, 256 chips 20/20 to 18 Hz and 0/20 at 24 Hz, 1024 chips 20/20 to 24 Hz and 0/20 at
   30 Hz. On 6 m the two rigs sit 23–24 Hz apart and 1 of 11 detected ACKs was heard across s211, s212, s214 and s217
   (on 28.580 MHz at 12.5 Hz, s204: 15 of 16). `DackPhy.detect` now takes out the offset the last coherent decode
   measured (`last_cfo_hz`; the code rides the same 1500 Hz carrier). No extra candidates are searched, so the
   false-alarm bound is unchanged; with no measurement the window is searched as before.

## The sessions

| session | code | direction, power | span | retransmits | detected ACKs heard | DATA decoded / sent | notes |
|---|---|---|---|---|---|---|---|
| s211 | `35060db` | 6 m, FTX 10 W → IC | 398 s | 21 | 0 / 2 | 76 / 83 | this morning |
| s217 | `0397bd4` | 6 m, FTX 5 W → IC | 314 s | 18 | 0 / 2 | 81 / 83 | post-decode 0.234 → 0.006 s |
| s218 | `5c298ad` | 6 m, FTX 5 W → IC | **180 s** | **0** | **3 / 3** | 44 / 44 | |
| s212 | `35060db` | 6 m, IC 35 W → FTX | 385 s | 58 | 0 / 4 | 133 / 134 | this morning |
| s214 | `0397bd4` | 6 m, IC 35 W → FTX | 714 s | 98 | 1 / 3 | 131 / 133 | |
| s219 | `5c298ad` | 6 m, IC 35 W → FTX | **238 s** | **0** | **2 / 2** | 97 / 97 | rung 0: 83 frames |
| s206 | `35060db` | 28.580 deep, IC → FTX | 509 s | 11 | — | — | this morning, −4.2 dB@4k |
| s220 | `5c298ad` | 28.580 deep, IC → FTX | **219 s** | **0** | — | — | about −5 dB@4k |
| s207 | `35060db` | 28.580 deep, FTX → IC | 472 s | 8 | — | — | this morning, about −2.2 dB@4k |
| s221 | `5c298ad` | 28.580 deep, FTX → IC | 595 s | 2 | — | — | about −4 dB@4k, rung 9 throughout |

Every session delivered bit-exact (20 kB on 6 m, 1.5 kB deep). One session each, so these are single comparisons
under changing conditions, not a measured improvement in a rate. Confounds, stated:
- the declared reply slot rose through the day (the latency history absorbs the day's late turns): 0.8 s this
  morning, 1.3–2.3 s by the re-fly;
- s217–s218 flew the FTX-1F at 5 W against s211's 10 W (below);
- the deep legs read 1–2 dB weaker than this morning's (the FTX-1F battery, 12.25 → 12.18 V).
The retransmit counts tie to the cause directly: in s217 the 18 were two whole 9-frame bursts re-sent after two
detected-ACK replies went unheard on a +18 dB path; after the fix no detected ACK was missed.

## Other findings

- **The FTX-1F refused 10 W twice** (`s213_calfail`, `s213_calfail2`): drive calibration found no safe drive at
  RFPOWER 1.0, the ALC on its floor at every drive to 0.32, where s211 an hour earlier left the floor at 0.32. The
  keyed tone at 5 W read 40.4 dB on 50.535 MHz (the sweep's 40.6), so the audio path was sound; on battery the
  full-power behaviour changed. Calibration refused to key, as designed.
- **Establishment still starts robust:** every first coherent CONNECT lost its reply window (BACKLOG 2q, the
  declaration half, owner).
- **The drift reading** ran 0.13–1.4 Hz on 6 m again (BACKLOG 2p).

## Next

- The full suite at the next release qualification, both fixes in.
- The slot declaration (2q, owner), the estimator (2p, owner).
- A sky flight with the detected-ACK fix: real paths sit 20+ Hz apart as often as not, and every session before
  `5c298ad` lost its detected ACKs beyond ~20 Hz.
