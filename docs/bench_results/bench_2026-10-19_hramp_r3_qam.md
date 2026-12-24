# Bench 2026-10-19: H-ramp on hardware, R3 on the IC-7300, and rung 27 delivering over two radios

Dated record; not edited after the fact. Evidence class `RF-bench`. IC-7300 on the laptop, FTX-1F on the bench-b,
dummy loads at 28.580 MHz PKTUSB, IC-7300 4.3 W, FTX-1F 5 W (RFPOWER 0.5, external supply); both stations at
`62c7775` with `--doppler 0.05` (a dummy-load path does not fade). Tone check first: 41.7 / 39.3 dB, both releases
verified. Each session moves the same 3000-byte message. Logs: `~/fractor-bench-data/2026-10-19_bench/`, `/tmp/s13x/`.

| session | initiator | first CONNECT heard | DATA rung | delivered |
|---|---|---|---|---|
| 130 | FTX-1F `--calibrate-drive` (R1 → 0.066) | **CONNECT 2** (1 lost) | 0 | bit-exact, 0 retransmits |
| 131 | FTX-1F `--calibrate-drive` (R1 → 0.066) | **CONNECT 1** | **27 (64-QAM, 4 frames)** | bit-exact (md5 match), 0 retransmits |
| 132 | IC-7300 `--calibrate-drive --drive-rule r3` | CONNECT 1 | 0, natural drive | bit-exact, 0 retransmits |

**H-ramp on hardware: improved, not settled.** Before the fix every calibrated session lost two CONNECTs (3 of 3,
[`cap_bit6_sessions_2026-10-18.md`](cap_bit6_sessions_2026-10-18.md)); with it, one session lost one and one lost none.
Two sessions is not a rate. The offline reproduction hears CONNECT 1 at gaps 0.2–2.0 s after the ramp
([`hramp_fix_2026-10-18.md`](hramp_fix_2026-10-18.md)), so what remains is in the real audio, not the timing.

**A parallel capture of the IC-7300's codec in session 131** (read-only, a second input client) shows why the real
ramp differs from the synthetic one. In-band power over the band floor (300–2900 Hz): the five ramp bursts at drive
0.02 → 0.10 read **24.5, 24.8, 24.9, 25.1, 25.3 dB**, a 0.8 dB spread for 14 dB of drive: the receiver's AGC flattens
them, so every ramp burst arrives as loud as the CONNECT (25.1 dB).

**The gap SNR estimate is inflated after a loud burst.** The station reported CONNECT 1 at **+32.5 dB**; measured
directly it sits about 25 dB over the floor in 2.6 kHz, roughly +23 dB@4k. The estimator takes its noise from the gap
before the burst, where the AGC is still holding the gain down after the ramp, so the noise reads about 9 dB low. That
report commanded rung 27 (step-up at a +24.7 dB report). On this static path rung 27 then decoded at +21.2 dB and the
session delivered: **the first 64-QAM session over two real radios**. On a fading path the same over-statement would
command a rung that fails (BACKLOG S-agc).

**R3 on the IC-7300 through the station's own ramp:** ALC 0.0 / 0.0 / 0.175 / 0.375 at drives 0.02–0.066, largest step
0.20 < `JUMP` 0.35 → uncapped, the natural drive (measured clean 0.8–9.4 W, [`p_emit_ic7300_power_2026-10-18.md`](p_emit_ic7300_power_2026-10-18.md)).
The step is larger at 4.3 W than at 0.8 W (0.16), so the margin to `JUMP` is 1.75× here, short of the 2× F4 asked for
on the recorded ramps: the ALC's shape moves with power, and R3's default-on wants this ramp at full power too.
