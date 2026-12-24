# 20 m dawn sky flight, 2026-11-08 05:00–06:25 JST: the morning paths open wide but stay ~10 dB short of rungs 12 and 1

Dated record; not edited after the fact. Evidence class `real-HF` (KiwiSDR captures). Owner: "5am, measure path, fly
anything we need". The station as on [`sky_tests_2026-11-07_20m.md`](sky_tests_2026-11-07_20m.md): IC-7300 on the
laptop, the 20 m single-band whip, 100 W (`--rf-power 1.0`), the calibrated drive (`--tx-peak 0.066`), every keying
through `fly_session.py` → `run_active_sounding.py` and `radio.band_plan.check_transmit` on the read-back dial
(14.118 MHz each session; the probe on 14.074). Targets from the scorecard: rung 12 (RRL 6: 5 frames, 1 session) and
rung 1 (RRL 6: 4 frames) to RRL 7; rung 0, never decoded on air.

## Measuring the path

| when (JST) | method | heard by |
|---|---|---|
| 05:03 | WSPR (wspr.live, JA transmitters, last 90 min) | Europe (JN/JO/IO, best −4, mean −18), US east coast |
| 05:06 | FT8 CQ ×4, 103 W (`results/ft8_probe/20261107T201144Z.json`) | 24 receivers; DX only ZL7DX Chatham −13, Hawaii −17…−23, Hong Kong −10. **Europe silent** (the WSPR picture was bigger stations) |
| 05:24 | WSPR, last 7 days by hour, Kanto → Oceania | the window is 21 UTC (06–07 JST): 60 spots, p90 −8.9; 22 UTC p90 −11; gone by 23 UTC |
| 05:55 | FT8 CQ ×4, 103 W (`results/ft8_probe/20261107T210144Z.json`) | **91 receivers**: VK5ARG-2 (Adelaide) +11, VK4MA (Queensland) +11, VK2MBK +4, N6VIN (Seattle) +4, WL7CG (Alaska) −1, VK3GJG −3; Uruguay/Argentina at 18 659 km |

## The sessions (rungs 4 control, then 12, 1, 0, 5 repeats each)

| session (UTC) | receivers captured | blocks | rung 4 (control) frames, best in-burst dB@4k | rungs 12 / 1 / 0 |
|---|---|---|---|---|
| S10 `20261107T201335Z_20m_s10_dawn` | 8/8 (Chatham, Hawaii ×3, New Zealand ×4) | 1/56 | 5/80, New Zealand only, −7.9 | 0/80, 0/80, 0/40 |
| S11 `20261107T210210Z_20m_s11_sunrise` | 4/8 (Adelaide AREG, Barossa, both Melbourne hung at 0 B) | 5/32 | 20/40, Adelaide Ironstone / Sydney / Tasmania, +0.2 | 0/40, 0/40, 0/40 |
| S12 `20261107T211408Z_20m_s12_sunrise` | 6/8 (Alaska, Esk QLD hung) | 8/42 | 39/60, Adelaide Ironstone / Chelan WA / Twisp WA / NSW, −1.8 | 0/60, 0/60, 0/30 |

* **No coherent frame decoded.** The strongest coherent-block estimates are noise-gap figures (no in-burst figure
  exists without a decode): rung 12 +6.2 (Chatham, S11) and +4.6 (Adelaide Ironstone, S11), rung 1 +2.6 (Ironstone,
  S11) and −1.3 (Chelan, S12), rung 0 +0.6. Rung 12's floor is +9.7 and rung 1's +9.3 dB@4k, 3.5–11 dB above them.
* **The FT8 probe ranked the paths and over-predicted the data SNR again**: the +11 dB spotters' neighbouring Kiwis
  measured −2 on the robust control (Ironstone, beside VK5ARG-2), and beside VK4MA the two Queensland Kiwis did not
  decode the control at all (noise-gap estimates −6…−20); on
  2026-11-07 evening a +2 VK5ARG-2 spot sat beside −3 at the same Kiwi. Hypothesis, not measured: the spotters' antennas,
  not the path, set the spot.
* **The morning is a robust-rung window on this whip, not a coherent one**: the control decoded on 6 receivers in S11–S12 at −12…0 dB@4k, around rung 10's −3.0 floor at best (an estimate; rung 10 was not flown), and rung 10 is
  already RRL 7.
* No RRL moves. Rungs 12 and 1 need an evening like 2026-11-07's New Zealand path (rung 2 decoded at +8.5 there).

Roster: six receivers added (`hawaii_maui_22215`, `hawaii_kaena_22328`, `chatham_zl7dx`, `queensland_esk_22537`,
`twisp_wa_mvr2`, `nsw_vk2atz`), positions from their `/status`.
