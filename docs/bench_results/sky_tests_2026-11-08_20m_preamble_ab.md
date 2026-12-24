# 20 m sunrise, 2026-11-08 06:37 JST: the first on-air A/B of the staged robust preambles (rungs 7, 9, 8)

Dated record; not edited after the fact. Evidence class `real-HF` (KiwiSDR captures). BACKLOG 28 (A-fl, GO): the
arms staged by [`per_rung_preamble_2026-09-28.md`](per_rung_preamble_2026-09-28.md), which had flown nothing on air.
The station and method as on [`sky_tests_2026-11-08_20m_dawn.md`](sky_tests_2026-11-08_20m_dawn.md): IC-7300, the
20 m whip, 100 W, `--tx-peak 0.066`, 14.118 MHz read back through `check_transmit`. Session S13
`20261107T213653Z_20m_s13_preamble_ab`: each arm one block of 4 frames, keyed in the order 7, `7-L96`, 9, `9-L48`,
8, `8-L48`; 8 Kiwis, all 8 captured (Adelaide Ironstone, Brisbane, Chelan WA, New Zealand, NSW VK2ATZ, Sydney,
Tasmania, Twisp WA). Longest key-down 103.8 s.

## Frames decoded bit-exact (4 per receiver per arm, 32 per arm)

| pair | shipped (L192) | staged short arm | block key-down | Fisher exact | reading |
|---|---|---|---|---|---|
| rung 7 / `7-L96` | 17/32 (5 receivers) | 14/32 (4) | 103.8 → 87.6 s | p = 0.62 | tie |
| rung 9 / `9-L48` | 14/32 (4) | 15/32 (5) | 74.2 → 50.0 s | p = 1.0 | tie |
| rung 8 / `8-L48` | 2/32 (1) | 1/32 (1) | 54.6 → 30.4 s | p = 1.0 | no test: the paths sat near −10 dB@4k, 7 dB under rung 8's −3.3 floor |

| receiver | 7 | `7-L96` | 9 | `9-L48` | 8 | `8-L48` |
|---|---|---|---|---|---|---|
| chelan_wa | 4 | 3 | 4 | 3 | 0 | 1 |
| newzealand_9212km | 4 | 4 | 4 | 3 | 0 | 0 |
| tasmania_23185 | 4 | 4 | 4 | 3 | 0 | 0 |
| adelaide_ironstone | 4 | 3 | 0 | 0 | 0 | 0 |
| sydney_mwrs | 0 | 0 | 2 | 3 | 0 | 0 |
| nsw_vk2atz | 0 | 0 | 0 | 3 | 2 | 0 |
| twisp_wa_mvr2 | 1 | 0 | 0 | 0 | 0 | 0 |
| brisbane_sdrbris | 0 | 0 | 0 | 0 | 0 | 0 |

In-burst SNR of the decoding blocks: −9.5…+1.8 dB@4k (Chelan rung 7 the best).

* **Rungs 7 and 9: the short arms tie the shipped preamble on air**, as rung 4's L48 did in its one on-air A/B
  (6/16 against 4/16, 2026-09-27) before gate 9 shipped it. One session; the arms flew minutes apart, so each pair
  is unpaired in time and fading moves between them.
* **An observation, not a finding: `9-L48` decoded its first frame in 1 of 5 decoding blocks**, against 4–5 of 5
  for its frames 2–4, and against the first frame of rung 7 (4 of 5), `7-L96` (3 of 4) and rung 9 (3 of 4). A short preamble's first frame sitting
  closer to the block window's start is one candidate; the existing corpus of rung 4's L48 blocks can test it
  without flying.
* **What would decide P11** (the owner's): more sessions at SNRs near each rung's floor (rung 7 −11.2, rung 9 −7.2)
  and a pass/fail written before they fly. This one sat well above rung 7's floor on its decoding paths.
