#!/usr/bin/env python3
"""One carrier, many receivers, repeated over hours — the passive distance ladder.

`docs/reference/prd_channel_sounding.md` §5.1, extended. A standard time station
radiates continuously, so **every KiwiSDR that hears it is the far end of a
different path from that one transmitter**. Capturing the same carrier on a
spread of receivers at once buys a distance ladder of real ionospheric paths for
no transmission at all; repeating it hourly buys the one thing the Watterson
model assumes away — how far the channel drifts while you are using it.

That reaches two rows the PRD originally assigned to the active leg:

* **The auroral claim.** RWM (Taldom) or BPM heard in Fairbanks is an auroral
  path. `channel_sim`'s `flutter` (10 Hz) and `disturbed` (30 Hz) profiles have
  never been checked against one, and Doppler spread is exactly what a carrier
  measures well.
* **The equatorial paths**, via receivers in the Philippines and Thailand.

What it still cannot reach is delay spread — a carrier is one tone. That is
structural, and it is what the active leg exists for (PRD §3).

    python3 scripts/run_sounding_campaign.py --rounds 12 --interval-min 30

Receiver etiquette (PRD §4): each capture occupies a user slot on somebody's
volunteer-run receiver. Each round asks every receiver's own ``/status`` for
current occupancy and skips any that is full, keeps captures short, opens at
most one slot per receiver, and limits how many run at once. It does not touch
the global directory at all — repeatedly pulling 1.6 MB got throttled, and was
rude besides.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modem.carrier_channel import (  # noqa: E402
    carrier_presence_db,
    find_carrier_hz,
    measure_carrier_channel,
)
from scripts.kiwi_directory import great_circle_km, gps_locked  # noqa: E402
from scripts.run_carrier_doppler import (  # noqa: E402
    DEFAULT_GAIN_FS,
    max_resolvable_spread_hz,
    spread_is_resolvable,
    MAX_PLAUSIBLE_SHIFT_HZ,
    MIN_FADES,
    shift_agrees_with_peak,
    capture_continuity,
    MIN_PRESENCE_DB,
    MIN_SNAPSHOTS,
    RAYLEIGH_CV,
    STATIONS,
    station_gain_fs,
    gps_timestamps,
    read_iq_wav,
    record_command,
)

# The roster. Chosen for path geometry from the transmitters rather than for
# signal strength: the short and one-hop ladder, both equatorial crossings, the
# auroral leg, and a long haul. A receiver that is offline or full costs its own
# row and nothing else.
# Direct hosts are preferred over *.proxy.kiwisdr.com. Four proxied receivers in
# the first smoke round meant four simultaneous streams through one shared proxy,
# and it did what the directory server had already done under repeated fetches:
# five captures hung to timeout and three returned 1-3 s of a 25 s request. Two
# proxied entries remain because those legs have no direct alternative.
ROSTER: list[tuple[str, int, str]] = [
    ("jk1lot.ham-radio-op.net", 8073, "tokyo"),
    ("sdrsapporo.ddns.net", 8073, "sapporo"),
    ("hik.iptime.org", 8074, "korea"),
    ("dx6ran.ddns.net", 8073, "philippines"),
    ("hs0zqs.proxy.kiwisdr.com", 8073, "thailand"),
    ("northernfrontier.proxy.kiwisdr.com", 8073, "fairbanks"),
    ("kiwisdr.areg.org.au", 8073, "adelaide"),
    ("g8ure.ddns.net", 8075, "uk"),
    # Added 2026-09-21 from the live directory, chosen by **where PSKReporter
    # showed this station being heard at 40 W** rather than by distance bins.
    # The previous fan-out was picked for geographic spread and three of its
    # members sat outside the footprint entirely, so their silence meant nothing.
    ("jj8ntm.proxy.kiwisdr.com", 8073, "hokkaido"),        # 10-15 MHz, GPS
    ("hl5ntr-sdr.ddns.net", 8073, "daegu"),                # Korea, 85 m loop
    ("jplin53a.proxy.kiwisdr.com", 8073, "taiwan"),
    ("northernfrontier2.proxy.kiwisdr.com", 8073, "fairbanks2"),
    ("76.53.60.62", 8073, "hawaii"),
    ("kiwisdr.kfsdr.com", 8076, "halfmoonbay"),            # KFS, GPS, was 0/8
    ("kb6c.proxy.kiwisdr.com", 8073, "stauffer_ca"),
    ("k7abj.proxy.kiwisdr.com", 8073, "chelan_wa"),
    ("ve7fsr.dyndns-home.com", 8073, "loganlake_bc"),
    ("108.180.193.61", 8073, "princegeorge_bc"),
    ("22299.proxy.kiwisdr.com", 8073, "chiba"),            # near-field control
    # 2026-09-21 second wave: the North American west coast is where rung 6
    # actually decoded, so the fan-out is thickened there. More listeners on the
    # same key-down cost no extra RF and no extra airtime.
    ("kphsdr.com", 8073, "pointreyes"),
    ("kr6la.proxy.kiwisdr.com", 8073, "norcal"),
    ("w7pua-2.ddns.net", 8073, "oregon"),
    ("207.102.144.154", 8073, "haidagwaii"),
    ("22033.proxy.kiwisdr.com", 8073, "montana"),
    ("kiwisdr1.sdrutah.org", 8073, "utah"),
    # NVIS candidates for the lower bands. On 20 m a 22 km path is skip zone and
    # useless; on 40/80 m it is the STRONGEST path available, and a strong short
    # path is the only way to reach the coherent rungs (0...+16 dB) that carry
    # the multi-frame burst protocol.
    ("ja5fp2.proxy.kiwisdr.com", 8073, "ja5fp_chiba"),       # 5-10 MHz, 40 m
    ("jp7fso-kiwisdr.sytes.net", 8073, "fukushima"),
    # 2026-10-08 05:30 JST, 40 m morning: our FT8 CQs were spotted at +4...+9 dB within 16 km of
    # JA1CALL, the only paths strong enough for the coherent rungs (floors +3...+16 dB@4k). Chosen
    # from `kiwi_directory.py --near PM95` and verified with a 20 s recording before flying.
    ("websdr.ecoh.net", 80, "pm95_ecoh_17km"),
    ("ja2jvc.ddns.net", 8073, "pm95_ja2jvc_90km"),
    # 2026-10-08 19:00 JST, 40 m evening: top of `kiwi_rank_ft8.py --dial-hz 7074000` (22 JA FT8
    # decodes in 5 slots, median +3.5 dB, best +24; jk1lot/"tokyo" next at median -12.5), a
    # one-hop skip path from JA1CALL once Tokyo-area NVIS fades (`results/kiwi_rank/20261008T095525Z`).
    ("nr601sdrnet.ddns.net", 4400, "osaka_jq3jpn"),
    # 2026-10-09 09:00 JST, 40 m: our own FT8 CQ decoded +14/+7 dB here (~550 km), level with
    # ecoh, the best of the Tokyo-area receivers (`results/sky_2026-10-09/meas0900`). Flown as
    # "kobe_22052" that morning; the directory puts it in Okayama (see ROSTER_ALIASES).
    ("22052.proxy.kiwisdr.com", 8073, "okayama_22052"),
    # 2026-10-08 07:40 JST, 10 m: one FT8 CQ at 100 W was spotted +15 dB in Hawaii (KH6JW) and
    # +11 dB in Queensland (VK4LW) -- the first paths strong enough for a coherent rung over the
    # ionosphere. Receivers near those spotters (`kiwi_directory.py --near BL01,QG62,RF64,RE78`).
    ("sdrbris.proxy.kiwisdr.com", 8073, "brisbane_sdrbris"),
    ("vk4een.proxy.kiwisdr.com", 8073, "brisbane_vk4een"),
    ("220.233.181.49", 8073, "queensland_qg61"),
    ("zl1ce.proxy.kiwisdr.com", 8073, "auckland_zl1ce"),
    ("zl2ba.proxy.kiwisdr.com", 8073, "wellington_zl2ba"),
    # 2026-09-23, and the first entries chosen from a footprint THIS STATION
    # measured rather than from someone else's propagation. An FT8 CQ from
    # JA1CALL at the ladder's own average power (`scripts/ft8_probe.py`) was
    # spotted by 20 receivers out to 8828 km; these three sit on the three
    # strongest legs of that footprint. The east-coast receivers a scrape of
    # *other* JA stations would have suggested are deliberately absent -- Japan
    # reaches 11 000 km on real antennas and this whip did not reach it at all.
    # Each verified with `kiwi_directory.py --check` before being added: the
    # directory's word is not enough. `kiwi.kf7k.com` sits 63 km from the furthest
    # point our signal reached, is listed live with a free channel and a GPS lock,
    # and answers only on 443 behind a CDN -- it was added on the listing alone and
    # came back SKIP (absent) on the air. The sdrutah receivers cover that same leg
    # at 8735 km and do answer.
    ("22473.proxy.kiwisdr.com", 8073, "alaska_bp51"),   # 65 km from a -5 dB spot
    ("kiwisdr2.sdrutah.org", 8074, "utah2"),            # 8735 km, the DN40 leg
    # The 1000-3000 km ring, where this whip is strongest relative to its floor.
    # The FT8 probe put Korea at -1 dB and the Taiwan region at -6...-16 dB, which
    # converts to at or above the crawl rungs' -11 dB@4k floor -- while the 8000 km
    # paths sat 4-10 dB below it. daegu was the only roster receiver in this ring
    # and it went offline mid-session on 2026-09-23.
    ("jplin53c.proxy.kiwisdr.com", 8073, "taiwan2"),    # 2133 km, GPS, no Limits
    ("hirolin.ddns.net", 8073, "hiroshima"),            # 679 km, domestic one-hop
    # The 40 m NVIS ring, added 2026-09-23. At 7 MHz a high-angle signal comes
    # back down; at 14 MHz it does not (A6), which is why the 12-47 km legs above
    # heard nothing on 20 m. 100-600 km is where NVIS is strongest, and a strong
    # short path is the only route to a coherent rung and therefore to G3.
    # All free of the directory's "Limits" flag and verified with --check.
    ("jp1odj.proxy.kiwisdr.com", 8073, "nvis_36km"),
    ("21805.proxy.kiwisdr.com", 8073, "nvis_256km"),
    ("sdrfukuyama.ddns.net", 8073, "nvis_587km"),
    ("os.f5.si", 8073, "nvis_378km"),
    # EUROPE, added 2026-09-23 from the 15 m footprint -- a direction Fractor has
    # never crossed. The 15 m probe on ~16 W reached IK4HLQ in Italy at 9700 km,
    # beating the 8294 km record set 2026-09-21, and put 21 receivers in the
    # 5000-8000 km ring at a median -14 dB. All three are free of the "Limits"
    # flag, which has predicted a failed capture every time tonight.
    ("sk5sm.proxy.kiwisdr.com", 8073, "sweden_8352km"),
    ("22416.proxy.kiwisdr.com", 8073, "italy_9680km"),
    ("iw3hbx.ddns.net", 5555, "italy_9563km"),
    # Europe, added 2026-09-23 evening (20:00 JST) when the 15 m long path opened:
    # 114 of 179 probe spots were European, best +1.0 dB@4k at IK4LZH (Italy, 9686 km)
    # -- above rung 3's coherent floor. Non-Limits and --check verified.
    ("meinsdr.ddns.net", 8073, "germany_8929km"),
    ("137.220.127.139", 8073, "uk_9508km"),
    # Europe round 2, 2026-09-23 20:40 JST. The four above returned 0/18 while the
    # FT8 probe had Europe wide open (CT1EHK +5.0 dB@4k at 11144 km), so the null was
    # the RECEIVERS. This set is chosen on a new axis -- the directory's own "snr="
    # field, the receiver's measured band SNR. The four that failed all sat near 21;
    # these run 13-29. Cast wide per A5: five countries, 9638-10965 km, all --check
    # verified with a free slot.
    ("joaofonseca.proxy.kiwisdr.com", 8073, "portugal_10965km"),
    ("ea1-fps.homelinux.com", 8073, "spain_10575km"),
    ("wessex.zapto.org", 8073, "uk_9719km_snr29"),
    ("86.209.14.222", 8073, "france_9996km"),
    ("iz6198swl.proxy.kiwisdr.com", 8073, "italy_9799km"),
    ("22859.proxy.kiwisdr.com", 8073, "france_9638km"),
    ("g3sdh.com", 8053, "uk_9665km"),
    ("22579.proxy.kiwisdr.com", 8073, "swiss_9740km"),
    # 15 m spread set, 2026-09-23 evening. Chosen by CASTING WIDE across distance
    # bins rather than by picking the best-priced path: every careful single-target
    # choice that night returned zero, while the decodes came from receivers that
    # were in the roster for breadth. The probe prices paths and cannot see a Kiwi's
    # own sensitivity, which has been worth 10-15 dB. All free of "Limits" and
    # verified with --check.
    ("felineyogi.ydns.eu", 8073, "hongkong_2882km"),
    # Carries "Limits" and records fine -- added 2026-09-23 after that flag was
    # shown not to predict anything. 586 kB in a 12 s test.
    ("bv3un.ddns.net", 8073, "taiwan_bv3un"),
    ("kiwisdr.tko.zlwan.net", 8073, "newzealand_9212km"),
    # Beyond the 9212 km record, 2026-09-23. The 15 m footprint tops out at 9700 km
    # so these are extrapolation, not evidence -- but the record was set by a
    # receiver the probe never flagged, and extra listeners on the same key-down
    # cost no extra RF. Flown with rungs 5/6, which carry ~9 dB more margin than
    # the rung 4 that reached New Zealand.
    ("22560.proxy.kiwisdr.com", 8073, "chile_17186km"),
    ("somiakiwi.ddns.net", 8073, "florida_12005km"),
    ("kiwisdr.ku4by.com", 8073, "ncarolina_11199km"),
    # `21805.proxy.kiwisdr.com` (PM85kf, 256 km) is deliberately ABSENT. It sits
    # 31 km from the strongest point of the 40 m footprint, reports a free channel
    # and a GPS lock, answers /status -- and answers it with an HTTP 307 that
    # `kiwirecorder` will not follow, so it logs "HTTP 307 redirect" forever and
    # records nothing. `kiwi_directory.responds` now treats a redirect as failure.
    # The COHERENT-rung legs, added 2026-09-23. The same FT8 probe that mapped the
    # DX footprint also spotted us at +10 dB (FT8, ~+8 dB@4k) 20 km away, and
    # rung 3's floor is 0.0 dB@4k. Every coherent attempt before this was aimed at
    # DX, where 20 m measures -9...-22 dB and no coherent rung can live -- which is
    # why `max_burst_frames > 1` has never been exercised on air (G3).
    # NOTE 2026-09-23, correcting the comment that stood here: these were chosen
    # partly for lacking the directory's "Limits" badge, which was a BAD filter.
    # That badge is an operator session time limit, 73% of receivers carry it, and
    # philippines/daegu/halfmoonbay all have it while being our best receivers.
    ("gnss.proxy.kiwisdr.com", 8073, "tokyo_gnss"),     # 12 km, GPS-locked
    ("59.129.216.68", 8073, "tokyo_26km"),              # 26 km
    # 2026-11-07 20 m FT8 probe at 50 W (results/ft8_probe/20261107T105344Z.json): free Kiwis beside the
    # strongest spotters -- VK3OA -2 / VK3CDH -5 (QF21-22), VK2SN -10 (QF56), ZL4KYH -11 (RE78).
    ("kiwisdr.vk3tlw.net", 8073, "melbourne_vk3tlw"),   # QF22, 8197 km, GPS
    ("sdr-amradioantennas.com", 8074, "melbourne_amra"),  # QF22, 8188 km, GPS
    ("websdr.mwrs.org.au", 8073, "sydney_mwrs"),        # QF56, 7807 km, GPS
    ("zl2j.proxy.kiwisdr.com", 8073, "wellington_zl2j"),  # RE79, 9277 km, GPS
    # 2026-11-07 S1: New Zealand decoded every block (+3 dB@4k at 50 W); more receivers on that path.
    ("sdr.rogerh.co.nz", 8073, "nz_rogerh_rf81"),  # RF81au
    ("zl2p-3.proxy.kiwisdr.com", 8073, "nz_zl2p_re79"),  # RE79tb
    ("22337.proxy.kiwisdr.com", 8073, "nz_22337_rf73"),  # RF73hf
    ("23185.proxy.kiwisdr.com", 8073, "tasmania_23185"),  # QE38
    # 2026-11-07 21:56 re-probe at 100 W: VK5ARG-2 +2 dB (PF95) the strongest far spot; New Zealand ~8 dB down.
    ("barossa.servebeer.com", 8073, "adelaide_barossa"),  # PF95ml
    ("sdr.ironstonerange.com", 8074, "adelaide_ironstone"),  # PF95ja
    # 2026-11-08 05:06 JST 20 m probe at 100 W (results/ft8_probe/20261107T201144Z.json): Hawaii -17..-23
    # (NH6V, KH6DC), ZL7DX -13 in the Chatham Islands; Europe and New Zealand silent.
    ("22215.proxy.kiwisdr.com", 8073, "hawaii_maui_22215"),  # BL10us
    ("22328.proxy.kiwisdr.com", 8073, "hawaii_kaena_22328"),  # Kaena Point, Oahu
    ("zl7dx.proxy.kiwisdr.com", 8073, "chatham_zl7dx"),  # AE16ra
    # 2026-11-08 05:55 JST sunrise re-probe (results/ft8_probe/20261107T210144Z.json): 91 receivers; VK5ARG-2 and
    # VK4MA +11, VK2MBK and N6VIN +4. Beside the strong spotters, not yet in the roster:
    ("22537.proxy.kiwisdr.com", 8073, "queensland_esk_22537"),  # QG62ER
    ("mvr2.proxy.kiwisdr.com", 8073, "twisp_wa_mvr2"),  # CN98xi
    ("vk2atz.proxy.kiwisdr.com", 8073, "nsw_vk2atz"),  # QF57ta
]

#: Approximate (lat, lon) of every ROSTER receiver. The first eight are from their /status reports;
#: the rest from the stated location or Maidenhead square in each directory entry, good to ~10 km at best
#: and to a city at worst. For the roster's geometry claim and for display (`scripts/decode_map.py`),
#: never as measurement geometry.
RECEIVER_POSITIONS: dict[str, tuple[float, float]] = {
    "tokyo": (35.55, 139.65), "sapporo": (43.06, 141.50),
    "korea": (36.35, 127.38), "philippines": (10.73, 122.97),
    "thailand": (13.90, 100.50), "fairbanks": (64.86, -147.60),
    "adelaide": (-34.27, 138.82), "uk": (50.90, -0.70),
    # Added 2026-09-21. These are from the **stated location** in each
    # receiver's directory entry, not from a /status report, so they are
    # good to a city and no better. They are used here only for the ladder
    # assertions below, never as measurement geometry.
    "hokkaido": (43.05, 141.78), "daegu": (35.87, 128.60),
    "taiwan": (25.03, 121.56), "fairbanks2": (64.86, -147.60),
    "hawaii": (20.02, -155.67), "halfmoonbay": (37.46, -122.43),
    "stauffer_ca": (34.80, -119.00), "chelan_wa": (47.84, -120.01),
    "loganlake_bc": (50.49, -120.81), "princegeorge_bc": (53.92, -122.75),
    "chiba": (35.60, 140.12),
    # Second wave, same caveat: stated location from the directory entry.
    "pointreyes": (38.10, -122.96), "norcal": (39.00, -121.50),
    "oregon": (44.67, -123.22), "haidagwaii": (53.25, -132.07),
    "montana": (46.90, -114.00), "utah": (41.00, -111.90),
    "ja5fp_chiba": (35.60, 140.12), "fukushima": (37.40, 140.40),
    # Third wave, 2026-09-22/23. Where the receiver's directory entry reported a
    # Maidenhead locator the coordinate is the centre of that square (good to ~10 km);
    # otherwise it is the stated city, good to a city and no better. Used only for the
    # ladder assertions below, never as measurement geometry -- the same caveat the
    # 2026-09-21 wave carries.
    "hiroshima": (34.39, 132.46), "taiwan2": (25.03, 121.56),
    "taiwan_bv3un": (24.15, 120.67), "hongkong_2882km": (22.32, 114.17),
    "utah2": (41.00, -111.90), "alaska_bp51": (61.52, -148.96),        # BP51
    "newzealand_9212km": (-40.35, 175.61),                             # Palmerston North
    "chile_17186km": (-33.45, -70.67), "florida_12005km": (27.90, -82.50),
    "ncarolina_11199km": (35.80, -78.60), "sweden_8352km": (58.40, 15.60),
    # The NVIS set, 2026-09-23: deliberately short JA paths, 36-587 km.
    "nvis_36km": (35.40, 139.40), "nvis_256km": (36.50, 137.50),
    "nvis_378km": (34.70, 135.50), "nvis_587km": (34.49, 133.36),
    "tokyo_gnss": (35.65, 139.70), "tokyo_26km": (35.50, 139.50),
    # Australia and New Zealand, 2026-11-07 20 m probe. Grids as reported by the directory.
    "melbourne_vk3tlw": (-37.85, 145.13),  # QF22nd
    "melbourne_amra": (-37.77, 145.29),    # QF22pf
    "sydney_mwrs": (-33.69, 151.21),       # QF56oh
    "wellington_zl2j": (-40.94, 175.54),   # RE79sb
    "nz_rogerh_rf81": (-38.15, 176.04),  # RF81au
    "nz_zl2p_re79": (-40.94, 175.62),  # RE79tb
    "nz_22337_rf73": (-36.77, 174.62),  # RF73hf
    "tasmania_23185": (-41.5, 147),  # QE38
    "adelaide_barossa": (-34.52, 139.04),  # PF95ml
    "adelaide_ironstone": (-34.98, 138.79),  # PF95ja
    # Hawaii and the Chatham Islands, 2026-11-08 dawn probe; from their /status gps.
    "hawaii_maui_22215": (20.76, -156.33),
    "hawaii_kaena_22328": (21.57, -158.26),
    "chatham_zl7dx": (-43.96, -176.50),
    "queensland_esk_22537": (-27.26, 152.36),
    "twisp_wa_mvr2": (48.36, -120.12),
    "nsw_vk2atz": (-32.96, 151.61),
    # Europe, 2026-09-23 evening. Grids as reported by the directory.
    "germany_8929km": (51.00, 10.00),
    "uk_9508km": (51.50, -0.10),
    "italy_9563km": (45.70, 12.20),
    "italy_9680km": (43.90, 12.46),        # JN63fv
    "portugal_10965km": (40.23, -8.46),    # IN50sf
    "spain_10575km": (43.19, -5.79),       # IN73ce
    "uk_9719km_snr29": (50.73, -2.63),     # IO80qr
    "france_9996km": (45.81, 1.21),        # JN05ot
    "italy_9799km": (41.69, 13.79),        # JN61vq
    "france_9638km": (48.94, 3.96),        # JN18xw
    "uk_9665km": (51.31, -2.63),           # IO81QH
    "swiss_9740km": (46.35, 6.96),         # JN36li
    # The 40 m NVIS / skip set and the 10 m Oceania set, 2026-10-08/09 (directory GPS).
    "pm95_ecoh_17km": (35.53, 139.69),     # Kawasaki
    "pm95_ja2jvc_90km": (35.14, 138.90),   # Mishima
    "osaka_jq3jpn": (34.86, 135.51),       # Minoh, Osaka
    "okayama_22052": (34.58, 133.88),      # Okayama (flown as "kobe_22052")
    "brisbane_sdrbris": (-27.22, 153.02), "brisbane_vk4een": (-27.09, 153.11),
    "queensland_qg61": (-28.89, 153.32),   # Wyrallah NSW, grid QG61
    "auckland_zl1ce": (-36.90, 174.81), "wellington_zl2ba": (-40.95, 175.68),
}

#: Labels that name a receiver already on the ROSTER under another label. Sessions flown on
#: 2026-10-08/09 recorded these names in their manifests; they resolve to one receiver here so
#: a flight can still ask for them and the scorecard counts one physical receiver once
#: (RRL 7 counts receivers; the three PM95 duplicates had made rung 4's 21 receivers read 22).
ROSTER_ALIASES: dict[str, str] = {
    "pm95_gnss_12km": "tokyo_gnss",
    "pm95_tk_26km": "tokyo_26km",
    "pm95_jp1odj_36km": "nvis_36km",
    "kobe_22052": "okayama_22052",
}


def canonical_label(label: str) -> str:
    """The ROSTER label a (possibly historical) receiver label names."""
    return ROSTER_ALIASES.get(label, label)

# Frequencies to try, in order of preference per round. 10.000 MHz is shared by
# BPM/WWV/WWVH, so a receiver may be hearing any of them — the record says which
# station was *aimed at*, never which was heard, and the analysis must respect
# that. RWM's offset frequencies are unshared and therefore unambiguous.
FREQUENCIES = ["rwm9996", "bpm10", "rwm14996", "bpm15"]


@dataclass
class Capture:
    """One (receiver, frequency, time) measurement, or the reason there isn't one."""

    round_index: int
    utc: str
    label: str
    host: str
    station_key: str
    freq_hz: float
    path_km: float | None
    rx_lat: float | None
    rx_lon: float | None
    gps_good: int
    status: str
    """ok | no_carrier | short | thin | offset | disagree | unresolvable | gapped | capture_failed | skipped_busy | skipped_absent"""
    presence_db: float | None = None
    peak_hz: float | None = None
    doppler_shift_hz: float | None = None
    doppler_spread_hz: float | None = None
    coherence_time_s: float | None = None
    rician_k_db: float | None = None
    envelope_cv: float | None = None
    n_snapshots: int | None = None
    duration_s: float | None = None
    gps_stamps: int | None = None
    n_files: int | None = None
    gain_fs_hz: float | None = None
    fades: float | None = None
    span_s: float | None = None
    contiguous: bool | None = None
    note: str = ""


_LATLON = re.compile(r"\(\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\)")
_BANDS = re.compile(r"(\d+)-(\d+)")


def probe_status(host: str, port: int, timeout: float = 15.0) -> dict:
    """Read one receiver's own ``/status``, in the directory's field format.

    Asking each receiver directly, rather than re-downloading the 1.6 MB global
    directory every round, is both better data and better manners. It is also
    what actually works: repeated directory fetches got throttled to 316 kB in
    45 s, while a status probe is a few hundred bytes. The occupancy it reports
    is current, where the directory's is minutes stale.
    """
    req = urllib.request.Request(f"http://{host}:{port}/status",
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:   # noqa: S310
        text = resp.read().decode("utf-8", errors="replace")
    rx: dict = {}
    for line in text.splitlines():
        key, _, val = line.partition("=")
        if key:
            rx[key.strip()] = val.strip()
    pos = _LATLON.match(rx.get("gps", ""))
    if pos:
        rx["lat"], rx["lon"] = float(pos.group(1)), float(pos.group(2))
    rx["url"] = f"http://{host}:{port}"
    return rx


def receiver_state(rx: dict, freq_hz: float) -> str:
    """ok / busy / nogps / absent — whether this receiver can serve this capture.

    The occupancy check is the etiquette half: taking the last slot on a busy
    volunteer receiver to run an automated hourly job is not a reasonable thing
    to do, so a full receiver is skipped rather than queued for.
    """
    if not rx or rx.get("offline") == "yes" or "lat" not in rx:
        return "absent"
    # A receiver behind a transverter reports a non-zero freq_offset, and the
    # frequency we ask kiwirecorder for then lands somewhere else entirely — a
    # silent way to measure the wrong band. Every roster receiver reads 0.000
    # today, which is luck rather than design.
    try:
        if abs(float(rx.get("freq_offset", 0.0) or 0.0)) > 1e-9:
            return "absent"
    except ValueError:
        return "absent"
    m = _BANDS.match(rx.get("bands", ""))
    if not m or not (int(m.group(1)) <= freq_hz <= int(m.group(2))):
        return "absent"
    try:
        users, cap = int(rx.get("users", 0)), int(rx.get("users_max", 0))
    except ValueError:
        users, cap = 0, 0
    if cap and users >= cap:
        return "busy"
    if not gps_locked(rx):
        return "nogps"
    return "ok"


def pick_receivers(roster: list[tuple[str, int, str]],
                   freq_hz: float) -> list[tuple[str, str, dict]]:
    """Probe every roster receiver and say which can serve this capture."""
    out = []
    for host, port, label in roster:
        try:
            rx = probe_status(host, port)
        except Exception:                                     # noqa: BLE001
            out.append((label, "absent", {"url": f"http://{host}:{port}"}))
            continue
        out.append((label, receiver_state(rx, freq_hz), rx))
    return out


def host_port(url: str) -> tuple[str, int]:
    """Split a receiver URL into the host and port kiwirecorder wants."""
    rest = url.split("://", 1)[-1].rstrip("/")
    if ":" in rest:
        host, _, port = rest.partition(":")
        return host, int(port)
    return rest, 8073


def capture_one(label: str, rx: dict, station_key: str, seconds: float,
                out_dir: Path, agc_gain: int, round_index: int,
                gain_fs: float) -> Capture:
    """Record one receiver and measure it. Never raises: a failure is a row."""
    st = STATIONS[station_key]
    host, port = host_port(rx.get("url", ""))
    rx_lat, rx_lon = rx.get("lat"), rx.get("lon")
    path_km = (great_circle_km((st.lat, st.lon), (rx_lat, rx_lon))
               if rx_lat is not None else None)
    rec = Capture(
        round_index=round_index,
        utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        label=label, host=host, station_key=station_key, freq_hz=st.freq_hz,
        path_km=path_km, rx_lat=rx_lat, rx_lon=rx_lon,
        gps_good=int(rx.get("gps_good", 0) or 0), status="capture_failed",
    )

    # Narrow the passband when the station modulates near its own carrier; RWM's
    # 10 Hz pulse train otherwise reads as 13 Hz of "Doppler spread".
    gain_fs = station_gain_fs(st, gain_fs)
    rec.gain_fs_hz = gain_fs
    slot = out_dir / f"r{round_index:03d}_{label}_{station_key}"
    slot.mkdir(parents=True, exist_ok=True)
    cmd = record_command(host, st.freq_hz, seconds, slot, agc_gain, port=port,
                         station_label=label)
    # stdout goes to the bit bucket, not a pipe. kiwirecorder prints a line per
    # 512-sample block (2119 of them in 90 s) and piping that spam through
    # subprocess while several captures run in threads coincided with recordings
    # truncating part-way and the process then hanging. The output has no value,
    # so the cheapest fix is not to collect it; stderr is kept, to a file, so a
    # failure is still diagnosable.
    err_path = slot / "kiwirecorder.stderr"
    try:
        with err_path.open("wb") as errf:
            proc = subprocess.run(cmd, cwd=Path(cmd[1]).parent,
                                  stdout=subprocess.DEVNULL, stderr=errf,
                                  timeout=seconds + 120)
    except subprocess.TimeoutExpired:
        rec.note = "kiwirecorder timed out"
        return rec
    # Largest, not last: kiwirecorder can write more than one file for a session
    # (observed once, a 19.5 s file beside a shorter one), and taking the newest
    # would measure the fragment while reporting it as the capture.
    wavs = sorted(slot.glob("*.wav"), key=lambda p: p.stat().st_size, reverse=True)
    if not wavs:
        rec.note = f"no capture written (exit {proc.returncode})"
        return rec
    rec.n_files = len(wavs)

    try:
        iq, fs = read_iq_wav(wavs[0])
        rec.gps_stamps = sum(1 for t in gps_timestamps(wavs[0]) if any(t))
        cont = capture_continuity(wavs[0], fs, iq.size)
        rec.span_s, rec.contiguous = cont["span_s"], cont["contiguous"]
        m = measure_carrier_channel(iq, fs, 0.0, gain_fs=gain_fs)
        from modem.carrier_channel import carrier_gain
        import numpy as np
        g, _ = carrier_gain(iq, fs, 0.0, gain_fs=gain_fs)
        env = np.abs(g)
        rec.presence_db = carrier_presence_db(iq, fs, 0.0, search_hz=gain_fs / 2)
        rec.peak_hz = find_carrier_hz(iq, fs, search_hz=gain_fs / 2)
        rec.envelope_cv = float(env.std() / max(env.mean(), 1e-12))
        rec.doppler_shift_hz = m.doppler_shift_hz
        rec.doppler_spread_hz = m.doppler_spread_hz
        rec.coherence_time_s = m.coherence_time_s
        rec.rician_k_db = None if m.rician_k_db is None or not np.isfinite(m.rician_k_db) \
            else float(m.rician_k_db)
        rec.n_snapshots = m.n_snapshots
        rec.duration_s = m.duration_s
        rec.fades = (m.duration_s / m.coherence_time_s) if m.coherence_time_s else None
    except Exception as exc:                                  # noqa: BLE001
        rec.note = f"measure failed: {exc}"
        return rec

    # The same gates the single-capture harness applies, for the same reason:
    # every estimator returns a number from noise as readily as from a carrier.
    if rec.contiguous is False:
        rec.status = "gapped"
        rec.note = "GNSS stamps span more wall time than there is audio"
    elif (rec.doppler_spread_hz is not None
          and not spread_is_resolvable(rec.doppler_spread_hz, gain_fs)):
        # Ahead of the presence gate deliberately: presence asks whether the
        # carrier is strong, this asks whether the reported width was resolvable
        # at all. An empty channel still yields a gain process, that process is
        # white, and white noise decorrelates in one sample. Two captures in the
        # 24 h corpus passed presence at 20.8 and 21.4 dB and reported 27.9 and
        # 34.7 Hz this way.
        rec.status = "unresolvable"
        rec.note = (f"{rec.doppler_spread_hz:.1f} Hz is past the "
                    f"{max_resolvable_spread_hz(gain_fs):.0f} Hz a {gain_fs:.0f} Hz gain "
                    f"process resolves — the number is the band, not the channel")
    elif rec.presence_db is not None and rec.presence_db < MIN_PRESENCE_DB:
        rec.status = "no_carrier"
    elif (rec.n_snapshots or 0) < MIN_SNAPSHOTS:
        rec.status = "short"
    elif rec.peak_hz is not None and abs(rec.peak_hz) > MAX_PLAUSIBLE_SHIFT_HZ:
        rec.status = "offset"
        rec.note = (f"dominant peak {rec.peak_hz:+.1f} Hz from nominal — too far to be "
                    f"Doppler, so another signal is in the passband")
    elif not shift_agrees_with_peak(rec.peak_hz, rec.doppler_shift_hz,
                                    rec.doppler_spread_hz):
        rec.status = "disagree"
        rec.note = (f"peak {rec.peak_hz:+.2f} Hz vs lag-domain shift "
                    f"{rec.doppler_shift_hz:+.2f} Hz — an interferer is in the passband")
    elif rec.doppler_spread_hz is not None and rec.doppler_spread_hz <= 0.0:
        # estimate_doppler_spread_hz returns 0.0 for a non-decaying autocorrelation,
        # i.e. "no fading seen". On a real HF path that means the record was too
        # short to see any, not that the channel is static — and because a zero
        # spread has no coherence time, the fades gate below never fires on it.
        rec.status = "thin"
        rec.note = "spread measured as 0.0 — no decorrelation seen in the record"
    elif rec.fades is not None and rec.fades < MIN_FADES:
        rec.status = "thin"
        rec.note = f"{rec.fades:.1f} independent fades, below {MIN_FADES:.0f}"
    else:
        rec.status = "ok"
        if rec.envelope_cv is not None and rec.envelope_cv < 0.25 * RAYLEIGH_CV:
            rec.note = "envelope far flatter than Rayleigh — suspect AGC left on"
    return rec


def run_round(round_index: int, station_key: str, seconds: float,
              out_dir: Path, agc_gain: int, gain_fs: float,
              workers: int,
              roster: list[tuple[str, int, str]] | None = None) -> list[Capture]:
    st = STATIONS[station_key]
    picks = pick_receivers(roster or ROSTER, st.freq_hz)
    jobs, rows = [], []
    for label, state, rx in picks:
        if state == "ok":
            jobs.append((label, rx))
            continue
        rows.append(Capture(
            round_index=round_index,
            utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            label=label, host=host_port(rx.get("url", ""))[0] if rx else "",
            station_key=station_key, freq_hz=st.freq_hz, path_km=None,
            rx_lat=rx.get("lat"), rx_lon=rx.get("lon"),
            gps_good=int(rx.get("gps_good", 0) or 0),
            status={"busy": "skipped_busy", "nogps": "skipped_absent",
                    "absent": "skipped_absent"}[state],
            note=state,
        ))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(capture_one, label, rx, station_key, seconds,
                               out_dir, agc_gain, round_index, gain_fs)
                   for label, rx in jobs]
        rows.extend(f.result() for f in futures)
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rounds", type=int, default=12)
    ap.add_argument("--interval-min", type=float, default=30.0)
    ap.add_argument("--seconds", type=float, default=120.0)
    ap.add_argument("--stations", default="rwm9996,bpm10",
                    help="comma-separated station keys, captured in turn each round")
    ap.add_argument("--agc-gain", type=int, default=60)
    ap.add_argument("--gain-fs", type=float, default=DEFAULT_GAIN_FS)
    ap.add_argument("--workers", type=int, default=2,
                    help="simultaneous receivers; low out of courtesy, and because "
                         "more than two at once provoked timeouts through the "
                         "shared kiwisdr.com proxy")
    ap.add_argument("--out-dir", default="results/sounding_campaign")
    ap.add_argument("--only", default=None,
                    help="comma-separated roster labels to use (default: all). For a "
                         "targeted follow-up on a few paths without the whole ladder.")
    ap.add_argument("--keep-wav", action="store_true",
                    help="keep the IQ captures (about 3 MB per receiver-minute)")
    args = ap.parse_args(argv)

    roster = ROSTER
    if args.only:
        want = {x.strip() for x in args.only.split(",") if x.strip()}
        roster = [r for r in ROSTER if r[2] in want]
        unknown = want - {r[2] for r in ROSTER}
        if unknown:
            ap.error(f"unknown roster labels: {sorted(unknown)}")
        if not roster:
            ap.error("--only selected no receivers")

    station_keys = [k.strip() for k in args.stations.split(",") if k.strip()]
    for k in station_keys:
        if k not in STATIONS:
            ap.error(f"unknown station {k!r}; see run_carrier_doppler.py --list")

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    log = out / "captures.jsonl"
    print(f"campaign: {args.rounds} rounds x {len(station_keys)} stations "
          f"x {len(roster)} receivers, every {args.interval_min:g} min -> {log}",
          flush=True)   # a 7-hour run whose progress sits in a block buffer is unwatchable

    for i in range(args.rounds):
        t0 = time.time()
        for key in station_keys:
            rows = run_round(i, key, args.seconds, out, args.agc_gain,
                             args.gain_fs, args.workers, roster)
            with log.open("a") as fh:
                for r in rows:
                    fh.write(json.dumps(asdict(r)) + "\n")
            ok = [r for r in rows if r.status == "ok"]
            stamp = datetime.now(timezone.utc).strftime("%H:%M")
            print(f"[{stamp}Z round {i} {key}] {len(ok)}/{len(rows)} usable: " + ", ".join(
                f"{r.label} {r.doppler_spread_hz:.3f}Hz@{r.path_km:.0f}km"
                for r in ok if r.doppler_spread_hz is not None))
            sys.stdout.flush()
        if not args.keep_wav:
            for wav in out.rglob("*.wav"):
                wav.unlink(missing_ok=True)
        if i + 1 < args.rounds:
            sleep_s = max(0.0, args.interval_min * 60 - (time.time() - t0))
            print(f"  round {i} took {time.time() - t0:.0f}s; sleeping {sleep_s:.0f}s",
                  flush=True)
            time.sleep(sleep_s)
    print("campaign complete", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
