# CONNECT bit 6 on real radios, and the calibration ramp that blinds the peer's first window (2026-10-18)

Dated record; not edited after the fact. Evidence class `RF-bench`. The first sessions on `6a1d2f0` (rung 27
selectable through `CAP_CALIBRATED_DRIVE`, CONNECT bit 6; [`PROTOCOL.md`](../PROTOCOL.md) §7).

**Setup.** IC-7300 responder on the laptop, FTX-1F initiator on the bench-b (its tmux), both into dummy loads
at 28.580 MHz PKTUSB, about 1 W each (IC-7300 RFPOWER 0.0078, FTX-1F 0.10 on external power). A keyed two-way
tone check first: IC-7300 → FTX-1F 35.8 dB presence, FTX-1F → IC-7300 38.5 dB, both releases verified. Each
session moves the same 3000-byte message. Logs: `~/fractor-bench-data/2026-10-18b_bench/s111…s113` (laptop),
`/tmp/s111…s113` (bench-b).

| session | FTX-1F drive | IC-7300 preamp | CONNECTs before one was heard | link SNR@4k | delivered |
|---|---|---|---|---|---|
| 111 | `--calibrate-drive` → 0.066 | on | 2 lost, 3rd heard | +22.0 dB | yes, 0 retransmits |
| 112 | `--calibrate-drive` → 0.066 | off | 2 lost, 3rd heard | +18.3 dB | yes, 0 retransmits |
| 113 | `--tx-peak 0.066`, no ramp | off | 1st heard, 16 s in | +18.4 dB | yes, 0 retransmits |

**Bit 6 works per direction.** In 111 the IC-7300 logged the FTX-1F's capability byte as 0x77 (bit 6 set: it keys
at a calibrated drive), and the FTX-1F logged the IC-7300's as 0x37 (bit 6 clear). Rung 27 did not fly: the
dummy-load path gives +18…+22 dB, under its +24.7 dB step-up point. DATA rode rung 24.

**The calibration ramp blinds the peer's first idle window.** In both calibrated sessions the responder's first
listen window ran to its 150 s ceiling (`burst_end_reason: ceiling`), acquired hard (peak 1.23 / 1.10 against a
median ~0.007) and decoded nothing, while CONNECTs 1 and 2 lay inside it; the next window heard CONNECT 3 at
once. The preamp was not the cause (112, 4 dB less signal, same loss). Without the ramp (113, the same drive
through `--tx-peak`) CONNECT 1 was heard. This morning's calibrated session (cal1, 0.6 W) lost two CONNECTs the
same way. The ramp keys a CW ID and eight rung-8 bursts of random bits just before CONNECT 1; the responder's
window does not end on them and spends its decode on them.

Cost: about 3.5 minutes per calibrated session. A hypothesis, not yet tested: any traffic just before a CONNECT
blinds that window the same way (BACKLOG H-ramp).
