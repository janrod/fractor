# Where and when the coherent rungs (0–6) can be reached — 2026-09-28

**Evidence class:** third-party propagation data (WSPR.live, 7 days to 2026-09-28; PSKReporter),
cross-referenced with the live KiwiSDR directory. No keying. A planning input, not a measurement
of this station.

**Method.** WSPR spots of JA transmitters in PM9x over 7 days, grouped by band × JST hour × receiver
grid, SNR normalised to 100 W (`snr + 50 − power_dBm`, WSPR's 2500 Hz reference ≈ dB@4k + 2).
A receiver grid counts when a live Kiwi sits within 100 km of it — many WSPR receivers *are*
Kiwis, which sidesteps the 10–15 dB Kiwi-vs-real-station penalty the FT8 probe suffers.
Coherent targets at the Kiwi: rung 4/7 ≈ +6 dB@4k, rungs 3/6 ≈ +10, rungs 2/5 ≈ +14, rung 0 ≈ +20.
**Unknown and not applied:** the difference between the WSPR transmitters' antennas and this
station's whip (plausibly 5–10 dB against us) — read every figure as an upper bound.

**Strongest Kiwi-adjacent paths** (best WSPR SNR at 100 W; Kiwi named):

| band | JST | path | best | Kiwi (roster label) |
|---|---|---|---|---|
| 40 m | 10–11 | PM85, 136 km (NVIS) | **+28…+31** | 21805.proxy, 31 km (`nvis_256km`) |
| 40 m | 10–11 | PM96, 50 km | +15…+16 | jp1odj.proxy (`nvis_36km`) |
| 20 m | 08 | PM45, 896 km (Korea) | **+27** | hl5ntr-sdr (`daegu`) |
| 20 m | 17 | QN03, 821 km (Hokkaido) | +17 | sdrsapporo (`sapporo`) |
| 20 m | 06–07, 15 | PL05, 2067 km (Taiwan) | +14…+18 | jplin53c (`taiwan2`) |
| 20 m | 13–15 | CM87, 8304 km (California) | +20…+21 | kfsdr (`halfmoonbay`) |
| 20 m | 18 | PF95, 7789 km (Adelaide) | +22 | barossa / areg (`adelaide`) |
| 15 m | 08 | CM87/CM88, 8200–8300 km | +19…+22 | kfsdr / kphsdr |
| 15 m | 13–17 | PF95, 7775 km | +13…+15 | barossa / areg |

**Reading.** Only two windows clear the harder coherent rungs with margin after a plausible whip
penalty: **40 m NVIS mid-morning (10–11 JST) to the 256 km Kiwi**, and **20 m to Daegu at ~08 JST**.
Both are domestic/near paths at hours this campaign has never flown (every coherent attempt so far
was afternoon or evening). The long-haul 20 m/15 m peaks (+19…+22) reach rung 4/7/3 territory at
best. 17 m peaks are strong but there is no 17 m antenna. Caveats: WSPR JA transmitter coverage is
uneven by hour (few 40 m spots outside 10–11 JST), so an empty cell is missing data, not a closed
band; the owner saw the 2.4 kHz filter kill two 40 m flights on 2026-09-28, so check it first.
