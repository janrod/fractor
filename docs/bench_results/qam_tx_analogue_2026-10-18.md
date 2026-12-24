# T-qam step 6, the transmit half: 64-QAM through each rig's TX path, on the AirSpy (2026-10-18)

Dated record; not edited after the fact. Evidence class `RF-bench`. BACKLOG T-qam-6 (owner GO
2026-10-14); the falsifier is in [`prd_top_rung_2026-10-14.md`](../reference/prd_top_rung_2026-10-14.md)
§6, "Step 6, the transmit half", written 2026-10-18 before any keying.

**Why only the transmit half.** The two bench rigs couple at +3…+8 dB@4k by leakage between their
dummy loads (C-turn record, [`c_turn_bench_2026-10-17.md`](c_turn_bench_2026-10-17.md)), too little for
64-QAM. The AirSpy HF+ beside the bench-b is a clean receiver that judges each transmitter's
codec, audio chain and PA. The receive codecs remain untested at 64-QAM.

**Setup.** 28.580 MHz PKTUSB into dummy loads. IC-7300 on the laptop at about 10 W; FTX-1F on the
bench-b at 3.6 W (RFPOWER 0.6 × 6 W). Signal: the rung-27 candidate (64-QAM r2/3 at 4×,
`2/3@z324` on rung 0's frame, k = 5184, injected in-process and never on the wire) and rung 0
(16-QAM r3/4, k = 1458) as the control. Each key-down carries 4 frames of seeded random bits; 3
key-downs per arm per drive peak (0.30, 0.15). Receiver: AirSpy cf32 IQ at 768 kS/s centred at
28.5715 MHz, USB-demodulated to 48 kHz, decoded offline by the station's T/2 receiver
(`RungLink(..., frac_spaced=True).receive_burst`), bit-exact against the sent frames. Instrument:
`scripts/bench/two_station_bench/qam_tx_airspy.py`; known-good check before keying: synthetic IQ at
+35 dB, rung 0 and rung 27 each 4/4 bit-exact.

**Measured (frames bit-exact / sent; SNR is the decoder's gap estimate).**

| transmitter | peak | rung 0 | rung 27 | capture SNR dB@4k |
|---|---|---|---|---|
| IC-7300 | 0.30 | 12/12 | 12/12 | +16.3…+17.4 (r0), +14.4…+14.8 (r27) |
| IC-7300 | 0.15 | 12/12 | 12/12 | +13.8…+14.7 (r0), +13.3…+16.2 (r27) |
| FTX-1F | 0.30 | 12/12 | 12/12 | +48.5…+49.4 |
| FTX-1F | 0.15 | 12/12 | 12/12 | +48.4…+49.4 |

**Reading, by the rule as written.**
* **FTX-1F: its transmit path carries 64-QAM.** Rung 0 and rung 27 both decode ≥ 11 of 12 at a drive,
  with the capture at +48…+49 dB@4k (≥ +28).
* **IC-7300: not read by the letter of the rule.** Every frame decoded, rung 27 included (24/24), but
  the captures read +13…+17 dB@4k, below the rule's +28 dB condition. That condition was written to
  keep a failure from being blamed on noise; a pass at lower SNR does not have that problem, but the
  rule says "not read", and this record does not re-interpret it. Owner's call.
* Neither result lands the rung (step 7) or says anything about the receive codecs.

**A bench-tool cost found on the way.** `bench_rigs` runs a fresh `rigctl` per CAT command; on the
FTX-1F each one takes 2.07 s (hamlib opening the backend; IC-7300 calls are fast). A keyed burst
then waits about 10 s for its preflight and stays keyed about 2 s of silence past its audio. The
first FTX-1F run captured only 10 s, missed every burst, and is not counted (0/48, no in-band signal
over the floor). The stations are not affected: they hold one rigctld open.

Logs: `/tmp/qamtx/` on the bench-b (decode lines); the IC-7300 IQ in the same place.
