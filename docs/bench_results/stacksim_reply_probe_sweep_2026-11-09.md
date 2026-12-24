# Reply probes across the six scenarios: a win at depth, ~10% cost at high SNR (stack-sim, 2026-11-09)

Dated record; not edited after the fact. Evidence class `stack-sim` (three machines, AWGN, 30 000 B, one run per arm).
`FRACTOR_REPLY_PROBES=1` on both stations at `de8cda0`, with the night's two timing fixes; compared with the first
campaign's runs of the same scenarios without them ([record](stacksim_campaign_2026-11-08.md), `4e17e96`). The
question before any default moves ([probes](stacksim_reply_probes_2026-11-09.md)): what do reply probes cost where
they were not needed?

| scenario | without probes (first campaign) | with probes | change |
|---|---|---|---|
| static +12 | 118 s, 2034 bps (two more runs: 2063, 2083 bps) | 133 s, 1802 bps | **−11 to −13%** |
| ramp, deep path | 728 s, 3 collisions (8.9 s); a later run 665 s, 1.5 s | 469 s, none over 0.4 s | **+42 to +55%** |
| fade | 955 s, 251 bps | 980 s, 245 bps; one 16.4 s collision in establishment (an 84 s rung-6 CONNECT, not a probed turn) | ~0 |
| real trace (+11 … +5 dB) | 188 s, 1277 bps | 205 s, 1170 bps | **−8%** |
| wander | 523 s, 459 bps, 6 frames lost | 486 s, 493 bps, 21 frames lost, estimate spread ±2.3 dB | +7%, losses to explain |
| asymmetric +10 / −3 | 1546 s (a second run 842 s) | 1058 s, 227 bps, 3 collisions (≤ 2.3 s) | within the spread: the weak return is the control rung above the data, which probes do not address |

* **Where the session runs deep, probes win** (the ramp's descent, and the −6 / −2 dB statics of the previous record).
* **Where the path is strong they cost about 10%**: the energy tracker already ends those windows, and the probes'
  extra decodes delay the reply. The static +12 baseline is tight (three runs 2034–2083 bps), so this cost is real.
* **A default-on therefore wants a condition**: probe only where the tracker cannot end the window (a robust session,
  or a reported SNR below the coherent control floor). That is a hypothesis for the next A/B, not a measurement.
* The wander's 21 lost frames and wider estimate spread need repeats before they are read as the probes'.
