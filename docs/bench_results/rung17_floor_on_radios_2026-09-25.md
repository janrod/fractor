# Rung 17's floor, measured for the first time: ≈−19 dB against a declared −17.0

**2026-09-25** · `RF-bench` (FTX-1F → IC-7300, dummy loads, 28.580 MHz PKTUSB, IC-7300 ATT 20 dB,
FTX-1F external supply) · `two_station_bench/finish_17_19.sh`, 12 key-downs per level, one frame

## Result

Rung 17 (`robust-crawl-deep`, 5.13 bps, declared **−17.0 dB@4k** on `ccir_moderate`) had never
been measured on this bench — its levels in the 2026-09-24 campaign aborted when a battery change
made the FTX's CAT unreadable and the power interlock fail-closed.

| peak | SNR@4k (decoded blocks) | decoded | Wilson 95% |
|---|---|---|---|
| 0.015 | −12.4 … −12.9 | 12/12 = 100% | [76%, 100%] |
| 0.010 | −16.0 … −16.3 | **12/12 = 100%** | [76%, 100%] |
| 0.007 | −19.1 … −19.5 | **10/12 = 83%** | [55%, 95%] |

**Rung 17 holds 100% at −16.1 dB and degrades to 83% at −19.2 dB.** 83% sits at the FER ≤ 0.10
gate, so its floor on this bench is **≈−19 dB — about 2.2 dB below the declared −17.0**. Unlike
rung 18 (which never failed here on 2026-09-24 and could only be bounded), rung 17's transition is
actually located.

That margin is the right size. `floors_are_declared_on_the_wrong_channel_2026-09-24.md` gives
rung 17 a **`static` offset of −1.5 dB**, and this is a static bench: measured 2.2 dB against a
predicted 1.5 dB, which is agreement at the resolution either number deserves.

## The measurement was only possible by attenuating at the RECEIVER

The 2026-09-25 bench sits ~17.6 dB hotter than 2026-09-24 (a coupling change; see
`consistency_slice_2026-09-25.md`). Reproducing rung 17's depth by lowering **drive** would need
peak ≈0.0009, far below the 0.01 floor of the FTX's characterised linear region — and an attempt
at peak 0.0092 earlier the same morning collapsed the 8-PSK rung 3 to 0/16 while BPSK survived,
the signature of a distorted transmit signal rather than rung behaviour.

The IC-7300's 20 dB pad measures **21.6 dB** here (rung 16 at peak 0.012: +6.05 dB without,
−15.6 dB with) and puts the bench ~4 dB colder than 2026-09-24 **with the transmitter still at a
characterised drive**. Every level above was placed from rung 17's own measured offset, not a
sibling's.

## Caveats

* **Static channel**, against a `ccir_moderate` declaration. This says nothing about rung 17 on a
  fading path, where its real-path evidence lives (it decoded at −12.8 dB at New Zealand,
  9212 km, 2.2 dB above its floor).
* **83% from 12 trials** is [55%, 95%] — enough to place the floor near −19 dB, not to pin it.
* SNR is from **decoded blocks only** (`snr_valid` in the JSON): a split-baud rung measures
  `snr4k_inburst_db` against the decoded message's own tones, so it is undefined on a failure.
