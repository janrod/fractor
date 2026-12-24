# Prior art: how the incumbents choose and report the rate, and what Fractor runs today (2026-11-25)

**Status: research, done 2026-11-25** (the research step for BACKLOG 4a (owner 2026-11-25: rate control designed once; 2j, 2k, 2m and C-ref fixed as its
consequences). Facts with sources; no design is proposed; the design is [`prd_rate_control_2026-11-25.md`](prd_rate_control_2026-11-25.md)). Anything inferred is labelled a hypothesis.

Read for this step:
- PACTOR: SCS "PACTOR-2 Protocol" and "PACTOR-3 Protocol" (2004) and "The PACTOR-4 Protocol" PDFs, scs-pactor.com;
  SCS PTC-IIIusb manual v4.1 (qsl.net/lcares); ARRL's PACTOR page (arrl.org/pactor).
- VARA: VARA HF Modem Specification rev 2.0.0 (sbcara.org copy).
- ARDOP: source at `pflarue/ardop` `e27af04` (`src/common/ARQ.c`, `ARDOPC.c`, `SoundInput.c`).
- Mercury: `Rhizomatica/mercury` at `33efac4` (release 1.9.25, the commit `prior_art_arq.md` cites): `datalink_arq/
  carousel.c`, `arq_protocol.h`, `arq_fsm.c`, `docs/CAROUSEL-ARQ.md`, `CAROUSEL-SPEC.md`, `ARQ.md`. Upstream head is
  `b6060a0`, 51 commits later; it touches `carousel.c` (36 lines), and this step did not check whether those lines
  touch rate control. GPL-3: a design reference only.
- STANAG 5066 Ed. 1.2: Annex C §C.6.4 and Annex H §H.6–H.7 (n2ckh.com copies).
- Fractor: branch `rx/frame-driven-step12` at `6d77739`. Its `arq/link.py` differs from `main` by 115/25 lines, the
  frame-driven receiver's work. Line numbers below are this branch's.

## 0. What the repo's prior art already covers, and what this step corrects

| topic | where it already lives | state after this read |
|---|---|---|
| who closes the loop on delivery (CS4/CS5, ACK1/2/3, ARDOP's quality field, Mercury OLLA) | `prior_art_arq.md` "Rate adaptation: everyone closes the loop on delivery" | Mercury half is stale: at `33efac4` OLLA is gone (`ARQ.md` lines 7–13: "the mode ladder, OLLA ... is gone"); the carousel adapts on per-rung measured delivery (A.4) |
| Mercury fade cliff (silence must count; downgrade-only probe; reverse hold 3) | same file, "The fade cliff" | describes the retired 1.9.x stop-and-wait plane; the carousel's equivalents are in A.4 |
| give-up budgets (Mercury 180 s, ARDOP 120 s, PACTOR `MAXErr` 70) | same file, "What the give-up budget counts" | holds; the carousel adds a 240 s lost-peer watchdog (`arq_fsm.c:769`) |
| STANAG Ed. 4 sender-selects, EOW 8/9 advisory | same file, "STANAG 5066 Edition 4" | holds; Ed. 1.2's DRC procedure (A.5) was not covered before |
| Mercury rate change and start mode ("+5 dB and 2 clean ACKs", "DATAC15, 10 s hold") | same file, frame table; `prior_art_phy.md` §15 item 4 | stale for the same reason: the carousel starts from the connect SNR with a 5 dB margin and a one-frame probe (A.4) |
| SNR estimators (Mercury blind in-burst; data-aided literature) | `prior_art_phy.md` §16 | holds; used for 2m |
| deep-fade control principles (fixed control waveform; silence counts on the waiting side; no mirror) | `prd_deep_fade_control_2026-11-12.md` §4 | its Mercury row ("sender, from the peer's SNR plus OLLA") is the retired plane; in the carousel the receiver decides and books a silent round as a lost round (A.4) |
| first pick after a robust CONNECT | `prd_report_reference_2026-10-20.md` §2 | its "no incumbent corrects a report across waveform families" needs two qualifications: Mercury ranks data-frame readings over control-mode readings (#501/#545, A.4), and SCS references PACTOR-3 SNR to SL1 RMS power across levels of different crest factor (A.1) |
| frame and turn duration per speed level | `prior_art_turn_geometry_2026-11-09.md` | holds; only Mercury and STANAG put several units in a turn |

New here: PACTOR's up/down counts (`MAXUp`, `MAXDown`, `MAXTry`), ARDOP's `Gearshift_9` from source, the Mercury
carousel's selector, STANAG Ed. 1.2's DRC procedure and Annex H's notes, and VARA's published silence on all of it.

## Part A. The incumbents

The seven questions, asked of each system:
1. What drives a change?
2. Who decides?
3. How fast does it step up and down?
4. How does channel state reach the other end, and how often?
5. What happens in a deep fade or after an outage?
6. How is the first rate chosen?
7. How is a multi-frame turn priced?

### A.1 PACTOR I–IV (SCS)

| | answer | source |
|---|---|---|
| quantity | P-I: the receiver evaluates "error rate and number of retries". P-II/III: "packet statistics", plus "the average phase offset from the correct value for every packet", a decoder metric. P-4: SNR thresholds per speed level ("for speed switching, however, other SNR thresholds are used in the ARQ protocol"); the thresholds are unpublished | ARRL PACTOR §5; PTC manual §15.4.2; PACTOR-4 Protocol, Table 2.1 note A |
| backlog | "only switches to a higher speed if there is more data available to be transmitted, than the actual speed could transmit" | PTC manual §15.4.2 |
| who decides | the receiver: "the decision regarding a speed change is made at the receiving end". CS4 "demands an increase of the speed to the next higher level"; CS5 "acts as a NACK ... and at the same time [asks] for a reduction of the speed to the next lower level" | ARRL §5; PACTOR-3 Protocol §6 (PACTOR-2 §2 the same) |
| step speed | one level per step. Up after `MAXUp` error-free packets in a row (default 4, range 2–30). Down after `MAXDown` error packets in a row (default 6, range 2–30). `MAXTry` (default 2) is how often a packet is repeated at the next level during a speed-up attempt; P-I falls back to 100 Bd after "normally two" unacknowledged 200 Bd attempts | PTC manual §6.55, §6.58, §6.59; ARRL §5 |
| report | a control signal every cycle (1.25 / 3.75 s) carries ACK, NACK, speed-up or speed-down; no SNR value on the wire in what was read. P-4's status byte has a "Long-Cycle-/Speedup-Suggestion" bit (SPUG) | PACTOR-3 §6; PACTOR-4 Protocol status byte S1 S0 |
| deep fade | steps down by `MAXDown`; memory-ARQ "to smooth the transitions between speed levels and to improve the throughput at low SNR's"; `MAXErr` (default 70) consecutive faulty blocks or controls end the link; the manual advises `MAXErr 255` and `MAXSum 60` "if the link threatens to break" | PACTOR-3 §9; PTC manual §6.56, §6.57, §15.4.2 |
| first rate | link-up in PACTOR-I FSK, then automatic switch to the highest common protocol level; the P-I master's sync packet goes at both 100 and 200 Bd. The starting speed level inside P-II/III/IV is not stated in what was read | PACTOR-2 Protocol §1; PTC manual §6.63, §15.4.1; ARRL §4 |
| multi-frame | one packet per cycle; long or short cycle chosen by the transmit buffer (CS6), not by SNR | PACTOR-2 §2; PACTOR-3 §6 |
| power across levels | constant peak power at every level, so RMS power changes with crest factor; SCS's throughput figures reference SNR "to the RMS output power at speed level 1 (SL1) to correct for the different CF's" (SL1 and SL6 differ by 3.8 dB). That is the published measurement, and whether the ARQ's thresholds use the same reference is not stated | PACTOR-3 Protocol §4, §9 |

### A.2 VARA HF (rev 2.0.0)

| | answer | source |
|---|---|---|
| quantity | not published ("a fast adaptive 11 data levels") | spec §2.3 |
| who decides | the receiver (IRS), through the ACK type: ACK1 received, ACK2 "received + up speed", ACK3 "received + down speed"; "with the ACK transmissions the ISS know when repeat the frame, do a break or change the mode" | §4.1, §5.2 |
| step speed | not published | — |
| report | one 842 ms ACK per 5225 ms DATA frame ("every 6 seconds"); eight ACK types (START, ACK1–3, NACK, BREAK, REQ, QRT), session-specific codes; no SNR number on the wire in the spec | §5.0, §5.2 |
| deep fade | NACK "DATA BLOCK failed"; REQ "ACK failed"; nothing else published | §5.2 |
| first rate | not published | — |
| multi-frame | one DATA frame per turn, fixed 5225 ms at every level, so nothing to price | §5.0 |
| power across frame types | DATA PAPR 9 dB, ACK 6 dB: "with a typical HF Rig of 100 Watts peak, we have 50 Watts rms for the ACK burst ... and 25 watts rms for the Data block". Whether any rate decision reads an ACK-derived SNR is not published | §2.4, §5.2 |

### A.3 ARDOP (`pflarue/ardop` `e27af04`)

| | answer | source |
|---|---|---|
| quantity | the IRS's quality of the last data frame, 0–100, from constellation phase and radius error (`UpdatePhaseConstellation`); the ISS smooths it with α = 0.5 and resets the average on every shift, so the first report after a shift becomes the average; plus NAK and ACK counts and the bytes left to send | `SoundInput.c:3921`; `ARQ.c:793–806`, `747`, `783` |
| who decides | the sender (ISS): `Gearshift_9` runs on each received ACK or NAK | `ARQ.c:2139–2140`, `2209–2210` |
| step speed | one mode per step. Down after 2 NAKs (1 if the mode has never worked here); the NAK counter resets on an ACK. Up when the average quality exceeds the mode's threshold (per bandwidth, e.g. 2000 Hz `{80, 80, 80, 76, 85, 75}`, set where the next mode down decodes at the fastest mode's minimum S:N) and at least 2 ACKs have come, unless the remaining data fits the current mode's frame; at least 5 ACKs if the next mode was tried and never worked | `ARQ.c:676–705`, `717–789` |
| report | a 5-bit quality field in every ACK and NAK frame (`max(0, Q/2 − 19)`, so Q ≤ 38 reads 0), one per data frame | `ARDOPC.c:1532–1560` |
| deep fade | no answer means the same frame is repeated at the same mode (`RemodulateLastFrame`); in the source read only a received NAK increments `intNAKctr`, so silence does not move the mode; `ARQTimeout` 120 s ends the session | `ARDOPC.c:1803–1819`; `ARQ.c:500`, `2207`; `prior_art_arq.md` give-up section |
| first rate | `fastStart` (default TRUE) starts "mid way" in the bandwidth's mode list, otherwise at the most robust mode; host-settable | `ARDOPC.c:119`; `ARQ.c:987–990`; `HostInterface.c:707` |
| multi-frame | one data frame per transmission; nothing to price | `prior_art_turn_geometry_2026-11-09.md` |

### A.4 Mercury carousel (`mercuryv2` `33efac4`)

| | answer | source |
|---|---|---|
| quantity | per-rung measured frame delivery: `sent` and `lost` decayed by 0.8 per measured round ("memory of ~5 frames"), turned into goodput. SNR only excludes a rung: one 3 dB under its threshold is out unless it delivered ≥ 0.7 on ≥ 3 frames ("The SNR only ever excludes: on NVIS it reads 10 dB where fast rungs fail anyway"). SNR also sets the priors (a rung within 3 dB of its threshold must earn its delivery) and the start | `carousel.c:1016–1021`, `1053–1058`, `1109–1130`, `1150–1215` |
| SNR estimate | EMA 0.7/0.3 of decoder SNR over the peer's decoded frames; two readings in a row more than 3 dB to one side snap it to the nearer reading ("smoothing is for a noisy estimate, not for a channel that has moved"); thresholds `ARQ_SNR_MIN_*` are fitted to the estimator's own readings (90% decode on white noise) | `carousel.c:3527–3571`; `arq_protocol.h:311–343` |
| cross-waveform readings | a DATAC16 control-frame reading does not move the estimate while a data frame of the peer's came within 120 s, because "the narrow control frame reads low on a selective channel" (~10 dB on MPD, #501); the first data frame after 120 s snaps the estimate up to its own reading when that is more than 1.5 dB above | `carousel.c:1163–1196`, `3529–3541` |
| who decides | the receiver: its POLL names the rung and frame count ("send me up to N frames in mode M"); the sender keys only when polled | `CAROUSEL-ARQ.md` "The receiver drives"; `CAROUSEL-SPEC.md` §3.2 |
| step up | `choose_level`: the argmax of measured goodput, then a probe upward only while the best rung delivers ≥ 0.5, either straight to the rung the SNR would start on or one rung up. A measured rung above the best is re-probed every 8 polls (doubling to 64 while marginal probes keep failing). A whole probe gets a confirming second round before the argmax judges it. No first try more than 1.5 dB under a rung's threshold | `carousel.c:1358–1370`, `1406–1505` |
| step down | a rung is dead after 4 consecutive lost frames, 2 near its threshold, more if its past delivery makes such a run likely (P < 0.02). A dead rung is re-probed after 60 s, doubling to 480 s. The fall target is the start rung of the lower of the last and the smoothed reading | `carousel.c:1060–1107`, `1398–1405`, `1221–1232` |
| report | every 14-byte control frame (POLL, HANDOVER, STATUS on DATAC16) carries the smoothed SNR (6 bits, 1 dB, −24…+38), a loss estimate and the commanded rung and count; every DATA frame carries `snr_level`, a 3-bit start rung for the reverse direction. Once per round | `carousel.c:509–521`, `1381–1390`; `CAROUSEL-SPEC.md` §3.1–3.2 |
| deep fade | "dark" (two rounds with nothing of the peer heard, each re-asked) makes a rung dead after 2 losses. After `S_FALLBACK_MS` (0.6 × 150 s = 90 s) with nothing decoded, the receiver listens at the MFSK floor (listening only), and the first reading after the silence counts even if lower. Control moves to the MFSK floor when the estimate is below −7.5 dB (back at ≥ −6.0). The lost-peer watchdog ends the session after 240 s | `carousel.c:1068–1094`, `385–395`, `1776–1783`, `3542–3552`; `arq_protocol.h:228`; `arq_fsm.c:769` |
| first rate | the rung the connect SNR (CALL/ACCEPT reading) gives with a 5 dB margin over its threshold (`ARQ_SNR_HYST_DB`; 2 dB for DATAC3), else the MFSK floor; the first round there is a one-frame probe ("climbing by probes from DATAC15 instead cost 25-40 s of airtime per turn on a 15 dB fading channel") | `carousel.c:3325–3352`, `1234–1239`; `arq_protocol.h:313` |
| multi-frame | priced per round: goodput = rate × delivery × air / (air + a fixed round overhead of 6.31 s; 2.55 s at the floor), at the round size the rung has earned (1 + frames recently delivered; twice that, or the full cap, once proven clean). A round's loss is 1 − frames heard / frames asked. Cap 15 frames, 3 on the slow rungs, 30 s | `carousel.c:1240–1356`, `1510–1530`; `CAROUSEL-SPEC.md` §5.3 T8, §5.10 |
| retired plane (1.9.x) | sender-side OLLA on peer SNR, +1 dB `ARQ_SNR_HYST_DB` and a count of 1 to step up, a retry steps down, a 10 s DATAC15 start window; "mostly history" | `ARQ.md` lines 7–13, 436–480 |

### A.5 STANAG 5066 (Ed. 1.2 Annex C §C.6.4, Annex H §H.6–H.7; Ed. 4 from `prior_art_arq.md`)

| | answer | source |
|---|---|---|
| quantity | not specified: "algorithms to determine when or if the data rate change capability would be exercised are beyond the scope". Annex H: a node using D_PDU error statistics should decide "only based on a transmission containing DATA-ONLY or DATA_ACK D_PDUs", because "short transmissions are usually either received completely ... or not received at all", which drives an ACK-only link's rate up "until, after one increase too many, the acknowledgements are no longer received" | C.6.4.2; H.6 |
| who decides | Ed. 1.2: the receiver "is therefore best able to determine the optimum data rate" and may advise (EOW type 1, advisory), but "the action and the final decision remain with the sending node"; a type-1 request (not advisory) must be complied with unless a listed reason prevents it. Ed. 4: sender-selected, EOW 8/9 advisory | C.6.4.2; `prior_art_arq.md` Ed. 4 section |
| step speed | not specified. A change is a stop-and-wait management exchange (DRC_Req, DRC_Resp, DT_ACK), each repeated per Table C-26 (e.g. 7 copies at 1200 bps short interleave, 150 long); 3 retransmissions by default | C.6.4.2, Table C-26 |
| report | the 12-bit EOW field in any D_PDU header can carry the advisory; frequency not specified | C.3.2.2; C.5.1 |
| deep fade | a DRC timeout exits only to IDLE (connection lost). Annex H's rule: "one end of the link shall transmit at not less than 1/8 the data rate of the other end", so a change in one direction "will in some cases 'pull' the data rate on the other". U_PDU TimeToLive bounds data life | C.6.4.2; H.6; `prior_art_arq.md` give-up section |
| first rate | "All connections ... shall be initiated at 300 bps, using short interleaving", unless the waveform autobauds | C.6.4.1 |
| multi-frame | the rate changes a transmission's duration, not its unit; H.7: "adaptive control of data rate with a compromise frame size of 200 bytes gives throughput very nearly identical to that realised with the 'optimum' frame size" | H.7 |

### A.6 Across the five (facts; the one inference is labelled)

| question | PACTOR | VARA | ARDOP | Mercury | STANAG 1.2 |
|---|---|---|---|---|---|
| decides | receiver | receiver | sender | receiver | sender (receiver advises) |
| on the wire | a command (CS4/CS5) | a command (ACK2/ACK3) | a quality score | SNR (1 dB) + a commanded rung | a proposed rate |
| step up needs | 4 clean packets in a row + backlog | unpublished | quality > threshold + 2 ACKs + backlog | measured goodput; a probe, then a confirming round | unspecified |
| step down needs | 6 bad packets in a row | unpublished | 2 NAKs (1 on a never-worked mode) | 4 lost (2 marginal or dark) | unspecified |
| silence counts | `MAXErr` counts faulty blocks or controls; whether a missed packet counts toward `MAXDown` was not established | unpublished | no (repeat only) | yes, as a lost round on that rung | DRC timeout drops the link |
| first rate | robust link-up, then climb | unpublished | mid-list | SNR start rung − 5 dB margin, one-frame probe | 300 bps |
| outage bound | `MAXErr` ≈ 88 s | unpublished | 120 s | 240 s | TTL |

Two facts span the table. Every system with a published rule moves one rung per step, except Mercury, whose probe may
jump to the rung the SNR names. Every system with a published rule gates a step up on a count or on measured delivery,
never on one reading. Hypothesis: the one exception to "commands are rungs or rates" is ARDOP's quality score, and
ARDOP's sender decides, so the only system that puts a channel number on the wire lets the side that reads it choose.

## Part B. Fractor today

### B.1 Inventory of every mechanism that chooses or reports the rate

Defects: 2j deep-fade rung lock, 2k train priced as one frame, 2m rung 3's estimate 0.3 dB low, C-ref robust-CONNECT
report over-rates the first coherent pick. "Station" is `scripts/stations/station_v0_03.py`.

| # | mechanism | where | inputs → outputs | read by | switch / default | defects |
|---|---|---|---|---|---|---|
| 1 | goodput selector | `rate_control.py:1101–1270` (`goodput_bps`, `_eligible`, `_rank`, `_select_corrected`); built `link.py:644` | an already-corrected SNR, Doppler, transmitter's drive bit, the session ladder → one rung | #3 | `criterion="goodput"` fixed; `selector_surface` default; `margin_db` 1.0 for floor-priced points (`:944`) | 2k, C-ref, 2m |
| 2 | rung pricing | coherent `airtime.py:283` (`turn_goodput_bps`, 16-frame burst, `(1−p)²` turn charge); robust `airtime.py:346` (`keydown_goodput_bps`, one frame a key-down) | FER from the surface, airtime → bps | #1 | train pricing built off (`FRACTOR_TRAIN_PRICE=1`, branch `selector/train-price`, not on this branch) | 2k |
| 3 | the one map | `link.py:1365` `_rung_for` | wire SNR, the peer's Doppler (else the negotiated one), drive bit → rung; adds no offset | `tx_rung` (`:1710`), #9's base, #10's releases, #15 | none | all four |
| 4 | the report | stamped on every frame `turn.py:1341–1345`: `snr_q = q(last_snr + snr_report_offset_db)`, 0.5 dB, −64…+63.5, 0x80 unknown (`frame.py:219`); `doppler_q` 0.05 Hz (`frame.py:248`); held when a window decodes nothing (`turn.py:2373–2376`) | the window's SNR (#5) + #7/#8/#9's offset → a byte on the wire | the peer's `ingest` (`turn.py:2383`) → `on_peer_report` (`link.py:1997`) → `tx_rung` | none | 2m, C-ref, 2j |
| 5 | the window's SNR | `link.py:3038` `_window_snr`: a robust frame's in-burst value first, else the coherent gap estimate, else a coherent frame's in-burst value; crawl rungs EMA 0.5 (`link.py:2756`, `:237`) | decoded window → dB | #4, #7 | none | 2m (rung 3's gap estimate), C-ref (robust in-burst read on a CONNECT) |
| 6 | detected-ACK steps | `turn.py:2165–2210` (send), `:2219–2260` (reconstruct); config `:397–403` | the report against the last full one → HOLD / UP / DOWN 1 dB; drift > 3 dB or every 4th forces a full frame; Doppler frozen at the last full frame's (`b1d1a39`) | the peer's reconstructed `snr_q` → #3 | default on | — |
| 7 | OLLA, receive side | `link.py:2009` `observe_delivery` → `rate_control.py:1331` `observe` (identifiability `:1395–1420`) | frames decoded vs the announced `burst_len`, decoded rung, raw SNR → `snr_offset_db` (0.5 dB × p, only on a waterfall; leak 0.004; ±10 dB; `:952–1017`) | `olla_offset_db` (`link.py:2106`) → #4 | on whenever the station passes a `DeliveryFeed` | 2j, C-ref |
| 8 | U1c ceiling upshift | `rate_control.py:1411–1415`; `link.py:647–652`; ceilings `rate_control.py:829` | a clean robust decode whose report is within 5 dB of the rung's estimator ceiling → +0.5 dB on #7's offset | #7 | station `--ceiling-upshift 5` (`:2854`) | — |
| 9 | silence term | `link.py:2038` `observe_silence`, `:2077` `note_decode`, `:2068` `clear_silence`; fed by `feed_outer_loop` (`:3147`) | each silent in-session window → −0.5 dB (to −20 dB); cleared only by a decode at a rung at least as fast as the rung it accrued on, else leaked by `(1−0.004)^n` | `olla_offset_db` → #4; `_note_report`'s fresh-report bookkeeping (`:1876–1887`) | inside a session only | 2j |
| 10 | S2 fade fallback | `link.py:1405` `fade_fallback_rung`, `:1588` `_fade_rung_at`, `:1568` `_fade_walk`; trigger fields `rate_control.py:980–998` | 3 consecutive silent windows or 5 unanswered DATA bursts → a robust rung below the report's rung, one deeper per 3 windows, downgrade only; each step credits 4 retries (`absorb_window`) | overrides `tx_rung` (`:1710`); #13 | `fade_fallback_after_silent_windows=0` disables (owner gate 2026-09-26: 3) | 2j |
| 11 | S2 mirror and its releases | `link.py:1436` `_peer_fade_mirror`; `:1497–1540`; flags `:494–508`; receive counterpart `:1818` | the peer's robust `rate_idx` (not one we commanded) → the same rung; released to coherent, or to a shallower robust rung, by our own last rx SNR taken 1 dB worse | #10 (the deeper of walk and mirror) | three `mirror_release_*` flags, all on | 2j |
| 12 | receive plan | `link.py:1740` `rx_rung`, `:1760` `rx_rungs`, `:1771` `rx_pass_plan`, `:1652` `fade_listen_rungs` | newest and previous commanded rung, the mirror, the anchor, the peer's lean-control rung, every robust rung after ≥ 2 silent windows → decode passes | the receiver; `commanded_frame_airtime_s` (`absorb_window`) | — | 2j |
| 13 | control rung | `link.py:2117` `_control_rung` (gate 13: fallback capped at rung 7, `:188`); `:1036` `_route_control_robust`; `:1302` `_robust_control_target`; `:1834` `peer_lean_control_rung` | engaged flag or the peer's report < −5 dB (`:222`) → robust route: short control (rung 7) at a report ≥ −11 dB (`:169`), lean rung 5, rung 6 below −17 dB (`:114–115`); else the S2 rung capped; else the anchor | `transmit_rung` (`:2158`) | `robust_control` negotiated | 2j |
| 14 | robust establishment, H-ctl tiers | station `:101` (`ROBUST_ESTABLISH_AFTER_RETRIES = 1`), `:936–942`, `--robust-establish` default on (`:2938`); `link.py:1283`, `:1335` (`_CONNECT_TIERS` `(7,5,6)`, `:168`) | one failed coherent CONNECT → robust CONNECT, one tier deeper per attempt | #13; the CONNECT's in-burst SNR becomes the first report | `--no-robust-establish` | C-ref |
| 15 | first coherent pick after a robust CONNECT | no mechanism of its own: the robust CONNECT / CONNECT_ACK report goes through #3 straight to a coherent rung; establishment frames are kept out of the mirror (`absorb_window`, `link.py:3341–3345`) | robust in-burst SNR → a coherent rung | `tx_rung` | C-ref option B was folded into the step-up report, deleted 2026-11-22 (BACKLOG 2n), so nothing is built | C-ref |
| 16 | Doppler gate and tracker | `rate_control.py:1067` `_regime_doppler_ok`, `:638` `_channel_for`, `GOOD_DOPPLER_HZ = 0.15` (`:295`); tracker fed `link.py:2779` | a known Doppler ≤ the cap unlocks rungs 0/1/11/15 and picks the priced curve; unknown keeps them locked | #1 | `doppler_gate=True` (`:1011`); station `--doppler` (`:2966`) | — |
| 17 | per-rung step-up margin | `rate_control.py:1182` `_below_step_up_margin` | the rung's row at SNR − margin must read FER ≤ 0.10 (rung 15: 1 dB) | #1 | per point | — |
| 18 | turn-layer burst and slow start | `turn.py:1849–1893`, `_SLOW_START_FRAME_S` (`:82`); `turn_layer.py:73` `n_max`; `link.py:3173` `refit_for_rung` | a robust rung entered in silence keys one block until a turn on it is answered; otherwise `n_max` blocks (≤ 31, 60 s) | the burst builder; the refit before a key | none | 2k, 2j |
| 19 | give-up clocks | `turn.py:325`, `:487` (`fade_hold_s` 900 s while #10 armed), `:2626`, `:2677`; `:455`, `:468` (6 windows and 180 s); `:431` (`talk_no_progress_s` 900 s) | time since progress, window count → session end | the session | `--fade-hold-s` | 2j |
| 20 | stateful selector | `rate_control.py:1272` `select` (1 dB `up_hysteresis_db`, ratio 1.05, `sel_smoothing`) | — | `arq/session.py` only | `known_dead` (`scripts/tests/reachability.py:1298`) | — |

The path in one line: window → #5 → #4 (+ #7, #8, #9) → wire → peer #3 → `tx_rung`, overridden by #10 / #11 in silence,
with #13 choosing control separately, #18 sizing the burst after #1 priced it, and #12 predicting all of it at the
receiving end from the same wire bytes.

### B.2 Where Fractor departs from every incumbent

| departure | the incumbents | built-and-measured evidence in the repo |
|---|---|---|
| The command is an SNR value that both ends map through one shared table, not a rung or a step | PACTOR and VARA send a step command; Mercury a rung and count; STANAG a rate; ARDOP a quality score the sender maps | one map came from a failure of two maps: with each end applying its own OLLA offset, the rungs disagreed on 24 of 26 bursts (`RF-bench`, `timed_turn_protocol_2026-09-13.md`, cited in `ARCHITECTURE.md` §2). That measures one map against two, not an SNR against a command. The detected ACK's ±1 dB step (#6) is the closest copy of ACK1/2/3 |
| No step-up count or hysteresis on the live path; the rung follows each report | every published rule needs a count or measured delivery (A.6) | none for the absence. The stateful selector's smoothing flaps 2.9–6× less but is not on the path (`RESULTS.md`, `smoothing_protosim_2026-10-11.md`, `sim`); the stateless choice flapped 12/11/0 on MPG with a measured Doppler (`stack-sim` 2026-11-14, `prior_art_arq.md` frame table). The design argument is `link.py` docstring "Determinism over hysteresis" |
| Selection from a model (a measured FER surface) corrected by an SNR offset (OLLA), rather than a threshold plus a delivery count or per-rung measured delivery | ARDOP and PACTOR: thresholds and counts; Mercury: per-rung measured goodput, SNR only excludes; Mercury retired OLLA | the goodput criterion beats Fractor's own error-free criterion 1.67–2.06× (`sim`, `LESSONS.md` settled questions). No measurement against a delivery-count or per-rung-delivery controller. OLLA's offset does not rest at zero above a waterfall: −6.6 dB at 30 dB with a matching surface (`RESULTS.md`, `sim`) |
| Silence lowers the receiver's report by 0.5 dB a window, one offset for the whole ladder | ARDOP: silence does not move the mode; Mercury: a silent round is a lost round on that rung only, with dark rounds and a floor listen at 90 s; PACTOR: counts faulty blocks or controls | C2 (a decode ends the term) is 0.76–0.97× time on the fades but loses the 1200 s blackout survivors (`sim`, `fade_rung_lock_2026-11-12.md`, `prd_deep_fade_control_2026-11-12.md` §6 Q3) |
| The end that still hears mirrors the peer's robust rung | none mirrors (deep-fade PRD §4 principle 3); Mercury's nearest is a listen-only fallback to its floor | needed for S2 to deliver at all (C1 arm, `sim`; `rx_mirror_rung_2026-09-29.md`, `RF-bench`); dead end: mirroring DATA only (`LESSONS.md` dead ends) |
| A Doppler gate on rungs 0/1/11/15 | none (`prior_art_phy.md` §15 item 2) | a delivery latch in its place lost (C-disp B2, `sim`, `LESSONS.md` dead ends); the gate is kept |
| The control waveform depends on session state (H-ctl tiers, gate 13's cap) | fixed control waveform at least as robust as the deepest data, except STANAG | H-ctl 1.2–1.8× on deep 3 kB (`sim`); control-only key-downs were 56–70% of robust-session airtime before it (deep-fade PRD §5) |
| A 900 s hold while S2 is armed | 88–240 s, or an operator-set "forever" | the completion curve T ≳ D + 125 s (`prd_time_bounded_hold.md`, `sim`) |
| The first data rung is whatever the first report maps to, no margin or probe (rung 15's 1 dB excepted), and a robust-frame report can pick a coherent rung | Mercury: SNR start rung with a 5 dB margin, then a one-frame probe; ARDOP mid-list; STANAG 300 bps; PACTOR robust link-up. Mercury keeps control-mode readings out of the rung estimate | establishment order (one coherent CONNECT, then robust) measured, not the first data rung (`establish_order_2026-11-11.md`, `sim`). C-ref measured the harm: −0.7 vs −4.9 dB, one burst lost (s176); +12.6 vs +6.3…+8.7 dB, rung 12 picked at a real 6.3 dB, no frame lost (s203; both `RF-bench`) |
| A robust train is priced as one frame and keyed as up to 31 blocks | Mercury prices the round it will ask for, with a fixed per-round overhead; the rest key one frame a turn | TP1 gained 9–30% at −3/−4/−7/−8 dB but fired at −5 dB (0.969×) (`train_price_2026-11-13.md`, `sim`) |

With the majority, not departures: the receiver decides (PACTOR, VARA, Mercury; STANAG's receiver advises), and closing
the loop on delivery.

### B.3 Overlaps and conflicts between Fractor's own mechanisms

1. One number, three writers. The report (#4) is the measurement plus OLLA (#7), U1c (#8) and the silence term (#9).
   The peer cannot tell which moved it, and #7's identifiability rule (rest above a waterfall) and #8 (step up there)
   pull opposite ways on the same offset.
2. Three inputs choose `tx_rung` in a fade: the peer's report through #3, this end's silence walk (#10) and the mirror
   (#11), with the deeper one winning. The mirror's releases use a fourth input, this end's own last rx SNR. 2j's lock
   sits in this junction (deep-fade PRD §1: six patches to the mirror and its releases).
3. Two mechanisms book silence. The receiver's silence term lowers the report it sends, and the sender's S2 walk
   moves the rung it keys. The two counters diverge (sender 25, receiver 5 on the C1 arm, `link.py:1652` docstring).
   #18's slow start and #10's retry credit both respond to the same event, "a rung entered in silence".
4. Four rules choose the control rung (#13): H-ctl from the peer's report, gate 13 from the S2 rung, short control
   while S2 is armed, and the anchor. They read different inputs, and #12 must predict each at the other end
   (`peer_lean_control_rung`, `_mirror_listen_rung`).
5. The selector and the burst disagree on a robust rung. #2 prices one frame a key-down, and #18 keys `n_max` blocks;
   `refit_for_rung` then re-cuts to the keying rung's table turn (2k).
6. Nothing records which waveform family a report was measured on. #5 takes a robust frame's in-burst value first,
   and #3 maps it onto coherent rows priced on coherent emissions. Only #7 corrects it, after a loss (C-ref).
7. A stateless map amplifies a small bias. #3 has no hysteresis, and both ends use the same biased estimate, so 2m's
   0.3 dB sits on the rung 3 / 13 boundary and holds a +6 dB session on rung 3 (`stack-sim`,
   `crawl_budget_and_estimator_2026-11-14.md` §2).
8. Three give-up clocks run at once (#19): 900 s while S2 is armed, otherwise 180 s plus 6 windows, and a 900 s
   talk watchdog. S2's credit (#10) feeds the window count.
9. Doppler lives in four places: the gate (#16), the tracker, the detected ACK's frozen value (#6) and the negotiated
   fallback in `absorb_window`. When they disagree across a gate the map splits (stack-sim R_mpm15_s1, 45 frames lost,
   fixed `b1d1a39`).

## Not read, or not established

- VARA: the quantity behind ACK2/ACK3, its thresholds and hysteresis, the start level, fade behaviour, any S/N report
  to the host. The spec rev 2.0.0 is silent, and a web search found no public source; VARA v3/v4 documents were not
  read.
- PACTOR: P-4's switching thresholds (unpublished); the starting speed level inside P-II/III/IV; whether a missed
  packet (no CS) counts toward `MAXDown`; ITU-R M.1798-2 (the download returned an HTML stub); the P4dragon manual.
- ARDOP: the specification's Appendix D (rev 0.3.1 / 2.0) was not re-read, so the source stands alone; `ardopcf`
  was not diffed against `pflarue/ardop`.
- Mercury: only the cited functions of `carousel.c` (3895 lines) were read. The numbers in its comments are Mercury's
  own simulations and air tests, not reproduced. The 51 commits after `33efac4` were not checked.
- STANAG 5066: Ed. 3 and Ed. 4 text (only Isode's summaries, via `prior_art_arq.md`); Annex E (modem control).
- Fractor: branches `selector/train-price` and `wip/2j-fade-control` were not read, nor the protosim and stack-sim
  models of these mechanisms. Neither were `modem/snr.py`'s coherent gap estimator (2m's source) and `modem/doppler.py`.
