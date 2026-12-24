# Connection setup: how the incumbents call and answer, and what Fractor runs today (2026-11-25)

Status: research step for BACKLOG 4b (S-design; owner 2026-11-25: every layer designed before the alpha; phase H of
the frame-driven plan folded in). Facts with sources; no design is proposed. Anything inferred is labelled a
hypothesis; arithmetic from constants is labelled as such.

Read for this step:
- PACTOR: SCS "PACTOR-2 Protocol", "PACTOR-3 Protocol" (2004), "The PACTOR-4 Protocol" (2011) PDFs; SCS PTC-IIIusb
  manual v4.1 (§6.22 Connect, §6.23 CONType, §6.56 MAXError, §6.62 MYcall, §6.63 MYLevel, status table 6.4,
  §15.4.1); ARRL's PACTOR page (https://www.arrl.org/pactor, §2–§6).
- VARA HF: Modem Specification rev 2.0.0 (2018), the only VARA document read.
- ARDOP: `pflarue/ardop` `e27af04` (`src/common/ARQ.c`, `ARDOPC.c`, `HostInterface.c`, `SoundInput.c`,
  `src/linux/ALSASound.c`; `docs/Host_Interface_Commands.md`); `docs/refs/ARDOP_Specification_20171127.pdf`
  (Appendix B frame table, Appendix D protocol rules 1.1–1.8).
- Mercury: `Rhizomatica/mercury` `33efac4` (release 1.9.25): `datalink_arq/arq_protocol.h`, `arq_protocol.c`,
  `arq_fsm.c`, `modem/modem.c`, `docs/CAROUSEL-ARQ.md`, `docs/CAROUSEL-SPEC.md` §3.4 and §5.2, `specs/connect/README.md`.
  GPL-3: a design reference only. The 1.9.x stop-and-wait plane is "mostly history" (`docs/ARQ.md`); every Mercury
  fact below is the carousel-era connect.
- STANAG 5066 Ed. 1.2 Annex C (§C.6.4.1, Table C-9) and Annex H (§H.2.4, §H.4); Isode's S5066-EP3 white paper
  (https://isode.com/whitepapers/S5066-EP3.html) for the CAS-1 handshake. Annex B itself was not read.
- Fractor: branch `rx/frame-driven-step12` at `4ca2c71`. Line numbers below are this branch's.

## 0. What the repo's prior art already covers, and what this step corrects

| topic | where it already lives | state after this read |
|---|---|---|
| ARDOP's leader byte ×3 in the ConAck; VARA automatic timing; Mercury's measured guards | `prior_art_arq.md` "Nobody guesses at turnaround timing" | holds; ARDOP's exchange is three-way (rule 1.4: the ISS returns the IRS's leader in its own ConAck), new here |
| connect retry counts (ARDOP `ARQConReqRepeats = 5`, PACTOR `MAXErr`, STANAG "a configurable count, no default") | `prior_art_arq.md` "What the give-up budget counts" | holds; adds ARDOP's 2000 ms repeat interval, the host's 2–15 range, Mercury's CALL rotation and its 300 s cap |
| listen-before-talk on the CALL | `prior_art_arq.md` "Channel courtesy" (from Mercury's `ARDOP-IDEAS.md`) | needs a qualification: in `e27af04` the ARQCALL path (`HostInterface.c:308–331` → `ARDOPC.c:1914–1918` → `ARQ.c:2432`) checks no busy state in the lines read; ARDOP's busy rule on connect is the callee's `BUSYBLOCK` reject (`ARQ.c:1199–1215`, spec rule 1.5). Mercury holds a CALL only on decoder sync, the energy detector "off by default and not to hold CALLs" (`arq_fsm.c:1473–1480`) |
| what decodes while idle (Mercury control plane + MFSK listener; ARDOP never stops listening) | `prior_art_arq.md` "Receive planes", "Receive while waiting or decoding" | holds; Mercury runs two MFSK call listeners, one per floor (`modem.c:2494–2495`, `3453–3460`) |
| the CALL interval, `call_must_wait`, decode budgets; Fractor's 4.9–20 s coherent CONNECT lag | `prior_art_arq.md` "In-session deferral", "How fast the incumbents answer" | holds; the lag is fixed on the strong path by the frame-driven receiver (F2 10/10, completion plan §1) |
| host verbs (`ARQCALL <target> <repeats>`, VARA `CONNECT`) | `prior_art_host_interface.md` | holds |
| "the incumbents start robust": Mercury on DATAC15 with a 10 s hold, PACTOR at SL1, ARDOP repeats rather than lengthens | `prd_hctl_tiered_control_2026-10-17.md` §2 | the Mercury half is the retired 1.9.x plane; the carousel connects on DATAC16 and escalates its CALLs to longer MFSK frames (A.4), so Mercury does lengthen the call |
| "ARDOP, VARA and PACTOR open on their robust mode" / "VARA HF at its lowest speed level" | `establish_order_2026-11-11.md`, BACKLOG 4b, `station_v0_03.py:97` | ARDOP holds (A.3); PACTOR calls on PACTOR-I FSK (A.1); for VARA nothing in rev 2.0.0 says which mode a call flies on, so that half is unsourced; STANAG opens at 300 bps, not its deepest rate (A.5) |
| first rate after a robust CONNECT | `prd_report_reference_2026-10-20.md`; the rate-control research draft (`~/fractor-bench-data/research/rate_control_research_2026-11-25.md` A.1–A.6) | holds; not repeated here |

## Part A. The incumbents

The questions, asked of each: the call's waveform and why; attempts, interval and what the caller waits for; how the
called station listens; what the answer carries; the first rate; escalation for a weak path; timeouts; measured
link-up times.

### A.1 PACTOR I–IV (SCS)

| | answer | source |
|---|---|---|
| call waveform | PACTOR-I FSK sync packets for every level: "Initial contact is established using the PACTOR-1 FSK protocol" (P-II); P-III "As the FSK PACTOR standard is used for the initial link establishment, frequency deviations of the connecting stations of up to +/–80 Hz are still tolerated" | PACTOR-2 Protocol §1 (long path); PACTOR-3 Protocol §8 |
| why | compatibility ("This functions with all known PACTOR-1 equipment") and frequency tolerance before the DPSK tracking takes over; whether P-I FSK reaches below P-4's SL1 chirp is not stated in what was read | PTC manual §15.4.1; P-3 §8 |
| call content | "a special synchronization packet which contains the standard Header byte, followed by the call sign (address) of the Slave station in both a 100-baud and a 200-baud bit pattern"; long path flagged by inverting the callsign's first byte | ARRL §4; P-3 §5 |
| attempts | up to `MAXErr` sync packets (default 70, range 30–255) "without a response from the other station", then an error message; at the 1.25 s cycle 70 packets are about 88 s (arithmetic) | PTC §6.56, §6.22 |
| interval | the synchronous cycle: 0.96 s packet, 0.12 s CS, 0.17 s idle; 1.4 s in long-path mode | ARRL §2; P-3 §5 |
| called station | in STBY it demodulates for its own callsign: "Whenever the callsign is received during STBY, the PTC performs slave synchronization and responds with a control signal"; STBY also runs a busy detector (signals "audibly distinctly different from noise ... < 250 Baud", held ≥ 3.5 s), reported to the host as status 247 ("essential for automatic stations, e.g. WinLink systems"); `CONType` 0–3 accepts none, normal, robust or all connects | PTC §6.62, status table 6.4, §6.23 |
| answer | CS1 if the 200-baud pattern arrived clean, CS4 if not ("an instant reduction of data rate to 100 bauds"); CS2 to reject a busy slave ("The Master terminates its connect request after receiving CS2 twice") | ARRL §4 |
| first rate | measured inside the call: the 200-baud copy of the address is the probe; then "the two controllers automatically agree to use the highest common level" (`MYLevel` 1–3); the starting speed level inside P-II/III/IV is not stated in what was read | ARRL §4; PTC §6.63, §15.4.1 |
| timing | the master measures and displays the slave response time ("SLAVE RESPONSE TIME (MS): 58") | PTC §6 SHow |
| weak/distant | long-path call (`C !CALL`, 1.4 s cycle, > 40,000 km); "Robust-Connect" (`C %CALL`, "More robust protocol for the PACTOR link establishment"); its waveform and procedure are not described in the manual (unread) | PTC §6.22.1–6.22.2, §1.6 |
| measured link-up | none published in what was read | — |

### A.2 VARA HF (rev 2.0.0)

| | answer | source |
|---|---|---|
| call waveform | not published. The ACK frame family (2 × 31 FSK symbols, 842 ms, PAPR 6 dB) includes "START: Used to wake up the Gateway station"; whether the call is that frame is not stated | §5.2 |
| offset tolerance | "The protocol shall accept a connection request where the Client and server frequencies are offset by up to 50 Hz" | §3.1 |
| timing | "automatic timing adjustment ... Timing will be different depending of distance, and processing time. Timing guarantees 100 ms for the PTT switching" | §2.9, §3.5 |
| session codes | "For each session, the ACK codes are different to avoid false commands when 2 stations are using in the same dial" | §5.2 |
| attempts, interval, listening, answer content, bandwidth negotiation (500/2300/2750), first level, weak-path escalation, timeouts | not published. Third-party setup guides show a "Retries" field in VARA's setup screen (VARA FM guides set 2); its HF default and semantics are unread | — |
| measured link-up | none read | — |

### A.3 ARDOP (`pflarue/ardop` `e27af04`)

| | answer | source |
|---|---|---|
| call waveform | ConReq: "1 Car, 4FSK, 50 Bd, RS FEC", 200 Hz, 1760 ms in the spec table ("~ 1950 ms with default leader/trailer" in the source), the same modulation as the robust data mode 4FSK.200.50S; one ConReq frame type per bandwidth and MAX/FORCED, all 200 Hz | spec App. B; `ARDOPC.c:1337–1392` |
| content | frame type (bandwidth), session id 0xFF, caller and target callsigns packed to 6 bytes each, RS 12+4 | `ARDOPC.c:1376–1392` |
| leader | 240 ms default (`LeaderLength`), host-settable; a 50-baud two-tone leader at 1475/1525 Hz that "provides a DSP mechanism to reject single tone carriers" | `ARDOPC.c:98`; spec §7.1.1 |
| attempts | `ARQConReqRepeats = 5` default; the host's `ARQCALL <call> <n>` sets 2–15; past it `STATUS CONNECT TO <call> FAILED!` | `ARDOPC.c:103`; `HostInterface.c:308–331`; `ARQ.c:401–433` |
| interval | 2000 ms after the call's PTT-off ("Finn reported 7/4/2015 that 1600 was too short"), plus `extraDelay` for long-delay paths; spec: "ConReq is repeated until answered ... or timeout. (10-30 seconds)" | `ARQ.c:2478`; `ALSASound.c:1846–1847`; spec rule 1.1 |
| called station | in DISC, "sound cards sampling"; the demodulator runs on every capture block except while keying (`prior_art_arq.md` "Receive while waiting"); it measures the ConReq's S:N and quality | spec App. D 1.0; `SoundInput.c:2921–2923` |
| answer | ConAck200/500/1000/2000 naming the negotiated bandwidth, with "one byte of timing information (repeated 3 times)": the received leader in 10 ms units; ConRejBW on incompatible bandwidth; ConRejBusy if `BUSYBLOCK` is on and the channel was busy before the ConReq | spec rules 1.2, 1.3, 1.5; `ARQ.c:1176–1290`; `ARDOPC.c:1481–1506` |
| handshake | three-way: the ISS answers the ConAck with its own ConAck carrying the IRS's leader, the IRS ACKs; each side repeats its ConAck up to `ARQConReqRepeats`; "typically 5 seconds" | spec rule 1.4; `ARQ.c:439–457`, `1916–2015` |
| bandwidth | IRS picks the largest bandwidth both allow (`IRSNegotiateBW`), MAX or FORCED at each end | `ARQ.c:2319–2400`; spec §6.3 |
| first rate | `fastStart` (default TRUE): "Start mid way" in the session bandwidth's mode list, else its most robust mode | `ARDOPC.c:119`; `ARQ.c:975–990` |
| pre-call probe | PING / PINGACK, the same 4FSK frame size, returns S:N and constellation quality before any connect | spec §7.2.3.10, frame table |
| weak/distant | no escalation: the same ConReq repeated; `extraDelay` widens every repeat for long paths | `ARQ.c:401–433`; `ARDOPC.c:100` |
| timeout once connected | `ARQTimeout` 120 s (30–240) | `ARDOPC.c:101` |
| measured link-up | "typically 5 seconds" (spec); no field figures read | spec rule 1.4 |

### A.4 Mercury carousel (`mercuryv2` `33efac4`)

| | answer | source |
|---|---|---|
| call waveform | the control mode DATAC16 (3.74 s, 14 bytes) for the first `ARQ_CALL_FAST_SLOTS` CALLs (2; `min(max(2, RETRIES/2), 4)`), then the MFSK floor of its own bandwidth alternating with DATAC16; a caller wider than 500 Hz rotates floor, 500 Hz MFSK, 500 Hz MFSK ("the deep floor"). The 1 kHz MFSK frame is 13.5 s, the 500 Hz one 27.0 s | `arq_fsm.c:313–343`; `arq_protocol.c:63, 82–88`; `arq_protocol.h:160–171` |
| why | "#235: under fading an MFSK CALL is no surer than a DATAC16 one at -9..-11 dB, and all-MFSK lost connects DATAC16 made; MFSK is what connects at -13 dB". DATAC16 sits about −10.5 dB@4k on AWGN (`prior_art_arq.md`); MFSK 50% FER at −11.2 dB against DATAC15's −10.3 (its own SNR reference, `arq_protocol.c:76–79`) | `arq_protocol.h:161–165` |
| content | CALL: session id, CRC16 of the called callsign, the caller's callsign arithmetic-coded; framer byte carries a bandwidth token, a minor revision and a "transmits only MFSK" bit; 1.9.x and earlier 2.x minors are logged, not answered | CAROUSEL-SPEC §3.4 |
| attempts | 1 + `ARQ_CALL_RETRY_SLOTS_DEFAULT` 4 = 5 CALLs at the default; `ARQ_CALL_MAX_S_DEFAULT` 300 s: no new CALL past it, "A host's RETRIES 20 (BPQ32) is ~8 min of CALLs" | `arq_protocol.h:160, 234–239`; `arq_fsm.c:1322, 1467–1472` |
| interval | re-anchored to the CALL's PTT-off ("the retransmission firing at roughly the same moment the ACCEPT is arriving -- so the retry keys the transmitter on top of the reply"); 8.0 s for DATAC16, an MFSK frame + 10.5 s (24 s, 37.5 s), and after a control-mode repeat the floor's interval, because the callee may answer that repeat on the floor; `CALLINT` override ≥ 4 s; a 2000 ms deterministic stagger ranked on the callsign pair | `arq_fsm.c:346–365, 1545–1557`; `arq_protocol.c:128–147`; `arq_protocol.h:199–213` |
| what the caller waits for | `call_must_wait`: a CALL is held while a decoder has sync on an arriving frame, then until it could have decoded (`ARQ_CALL_DECODE_WAIT_MS` = 4500 + 500 ms), at most one floor frame plus that | `arq_fsm.c:1481–1500`; `arq_protocol.h:299–305` |
| called station | always-on DATAC16 control decoder plus two MFSK call listeners, one per floor, fed only while listening for calls | `modem.c:2494–2495, 3453–3460` |
| answer | ACCEPT is the carousel's first POLL: session id, CRC16 of caller and called, a 16-bit nonce, the caller's start rung (3 bits), a control-deaf bit, the SNR the CALL was read at, the bandwidth token; on the CALL's carrier, except a repeat on the control mode, answered on the floor; up to 4 ACCEPT retries; a CALL decoded past its mode's decode bound or while keyed is not answered ("its gap has gone") | CAROUSEL-SPEC §3.4, §5.2 S1–S2; `arq_fsm.c:374–392, 438–454`; `arq_protocol.h:186` |
| bandwidth | the callee answers min(its own, the caller's); a session connected on the 500 Hz MFSK keeps it as its floor at both ends | `arq_fsm.c:323–324`; CAROUSEL-ARQ "The deep floor" |
| callee's wait | `ARQ_ACCEPT_RX_WINDOW_MS` 9000 ms after an ACCEPT, 26 000 ms after an MFSK ACCEPT; it connects on the caller's first seeded frame | `arq_protocol.h:147–152, 181–185`; CAROUSEL-SPEC S6 |
| first rate | the start rung the CALL/ACCEPT SNR supports with `ARQ_SNR_HYST_DB` 5 dB margin, as a one-frame probe; control-deaf (SNR < −7 or heard only on MFSK) starts at the floor | `arq_protocol.h:313`; `carousel.c:3337–3342`; CAROUSEL-SPEC S1, S3 |
| weak/distant | the rotation above is the escalation; connect sim (60 seeds): under fading the deep floor connected at −13/−14/−15 dB in 59/56/49 runs against 23/8/3; a BW2300 session "never connected at −15 dB on white noise or −13 dB under CCIR Moderate", a BW500 one to −17 and −14 dB | CAROUSEL-ARQ "The deep floor" |
| measured link-up | on air (K7EK, Nov 3–5): of 21 calls that connected, 20 within 300 s, slowest 254 s, one at 321 s; 18 ran a host's ~8 min unanswered. A floor-only path connects at 112 s with 2 fast CALLs, ~134 s at 4, 205 s at 10, where BPQ32 gave up after ~87 s (#442) | `arq_protocol.h:166–171, 234–238` |

### A.5 STANAG 5066 (Ed. 1.2; Annex B unread)

| | answer | source |
|---|---|---|
| link setup | the Channel Access Sublayer's CAS-1 "handshake of short C_PDUs to establish a physical link", sent as expedited non-ARQ data; EP3 notes "If the physical link request C_PDU or the physical link accepted C_PDU are lost in transmission, all subsequent transmission is wasted" | Isode S5066-EP3; Annex H §H.2.4 |
| ARQ synchronisation | the peer ARQ machines of a new connection "will be automatically reset"; a negotiated FULL-RESET exists for drift | Annex H §H.4 |
| first rate | "All connections on which the data rate or other modem parameters can be controlled shall (1) be initiated at 300 bps, using short interleaving", unless the waveform autobauds; 300 bps is not the deepest rate (a DRC node implements 75–2400 bps) | Annex C §C.6.4.1, Table C-9 note 1 |
| capabilities | EOW type 4 bitmap: DRC, STANAG 4529 / 188-110A, extended rates, duplex, "non-ARCS ALE capable", "ARCS capable" | Annex C Table C-9 |
| ALE | the frequency and the radio link are below 5066 (ALE, ARCS); the 3G ALE relation (STANAG 4538) and Annex B's retry counts and timers were not read | — |
| attempts, interval, listening | link-setup retries "a configurable count with no default" (Annex B, per `prior_art_arq.md`); nothing else read | — |
| measured link-up | none read | — |

### A.6 Across the five (facts; inferences labelled)

| question | PACTOR | VARA | ARDOP | Mercury | STANAG 1.2 |
|---|---|---|---|---|---|
| the call flies on | P-I FSK at every level | unpublished | 4FSK 50 Bd 200 Hz, its robust data modulation | DATAC16, then MFSK floor(s) | expedited C_PDUs at 300 bps short |
| call frame length | 0.96 s packet | unpublished | 1.76–1.95 s | 3.74 s, 13.5 s, 27 s | unread |
| attempts / cap | `MAXErr` 70 packets (~88 s) | unpublished | 5 (2–15) | 5, and 300 s | configurable, no default |
| wait between | the 1.25 s cycle | unpublished | 2.0 s after PTT-off | 8 s / frame + 10.5 s after PTT-off, held on decoder sync | unread |
| escalates the call | separate long-path and robust-connect commands (operator) | unpublished | no | yes, to longer and narrower MFSK | no |
| answer carries | CS1/CS4 (the rate), CS2 reject | unpublished | bandwidth, received leader ×3, reject codes | start rung, CALL SNR, nonce, deaf bit, bandwidth | link accepted |
| first rate | 200 or 100 Bd from the call's own probe, then highest common level | unpublished | mid-list | connect SNR − 5 dB, one-frame probe | 300 bps |
| busy rule at connect | callee busy status to host; CS2 reject | unpublished | callee `BUSYBLOCK` reject | CALL held on decoder sync only | unread |
| published link-up | — | — | "typically 5 seconds" | on air: 20 of 21 within 300 s | — |

Facts across the table: no incumbent with a published rule calls on its fastest waveform; each calls on a frame its
own family treats as robust or as the fixed start. Two of them do not call on their deepest mode (STANAG at 300 bps of
75–2400; PACTOR on P-I FSK whatever level follows). Mercury alone escalates the call frame automatically, by a factor of
about 7 in length (3.74 → 27 s). Every system with source re-anchors the retry to the call's end and sizes the wait from
the answer it expects (ARDOP 2.0 s + leader, Mercury per answer carrier). Hypothesis: the incumbents' call rules
assume an answer decoded within about a second of the call's end (`prior_art_arq.md` "How fast"), which is why none
needs more than one interval constant per carrier.

## Part B. Fractor today

### B.1 Inventory of every mechanism in the deployable that takes part in connection setup

| # | mechanism | where | inputs → outputs | switch | defect or symptom it touches |
|---|---|---|---|---|---|
| 1 | session opening, initiator | `arq/turn.py:2273–2294` (`start`) | → state CONNECTING, one CONNECT (EOT), listen = `_recovery_listen()` | — | F2 |
| 2 | CONNECT payload | `turn.py:1469–1497` (`_connect_payload`), `1498–1545` (`_consume_connect`), `1547` (`_read_timing`); PROTOCOL §7 | turnaround (10 ms ×3, ARDOP's byte), caps, Doppler operand, target CRC16, callsign base-38 → peer identity, caps, `turnaround_s = max(T_i, T_r)` | — | 2q (the declared slot) |
| 3 | first CONNECT on the coherent anchor | `arq/link.py:2280–2281` (stamp "coherent"); anchor = rung 3, floor +0.0 dB@4k (`RESULTS.md:349`), 1.99 s key-down | → one coherent attempt | `--robust-establish` | F2 on the weak path (below the floor by ~10 dB) |
| 4 | the robust trigger | `scripts/stations/station_v0_03.py:101` (`ROBUST_ESTABLISH_AFTER_RETRIES = 1`), `937–947`; `link.py:1283–1291` (`engage_robust_establishment`); protosim twin `arq/protosim.py:1279, 1460` | one silent CONNECTING window → robust latched, tier index 0 | `--robust-establish` (default on) | evidence: `establish_order_2026-11-11.md` (`sim`) |
| 5 | H-ctl CONNECT tiers | `link.py:160–169` (`_CONNECT_TIERS = ((7,232),(5,232),(6,232))`), `1330–1338`, `2283–2310`; preamble `203–216` | each robust CONNECT one tier deeper: rung 7 232-bit with the 48-symbol preamble (6.5 s, floor −11.40), rung 5 (30.0 s, −18.26), rung 6 (84.1 s, −22.74), rung 6 repeated thereafter | none (v5 protocol) | 3a (idle detector misses a tier), 3f |
| 6 | CONNECT retry budget | `turn.py:455` (`max_burst_retries = 6`), `2684–2749` (`_on_timeout`); `468` `no_progress_s` not applied while CONNECTING (`2663–2667`) | up to 7 CONNECTs, counted in windows, replayed bit-identical (`2743–2748`) | — | none recorded; no wall-clock cap (B.2) |
| 7 | the reply each attempt waits for | `link.py:1340–1354` (`cold_start_airtime_s`); `turn.py:1639–1700` (`_listen_for`), `1787–1830` (`_recovery_listen`, initiator ×1.0, responder ×1.75); `turn.py:2535–2546` (`reprice_connect`); station wiring `station_v0_03.py:1054–1056` | the last CONNECT's geometry → the window priced for its reply | — | 3f (the 85.8 s window, fixed 2026-10-25, `connect_reprice_2026-10-25.md`) |
| 8 | responder, idle | `turn.py:2334–2359` (admit only CONNECT in IDLE, any id; address filter), `2684–2691` (silence keys nothing) | heard frames → CONNECT_ACK or nothing | — | — |
| 9 | responder answers | `turn.py:2851–2894`: adopt id, `max` turnaround, wipe receive state, CONNECT_ACK; `link.py:1303–1314`, `2423` (answer on the geometry heard) | CONNECT → CONNECT_ACK on the same tier | — | — |
| 10 | initiator on CONNECT_ACK | `turn.py:2896–2908` | → `max` turnaround, identity, first `_send_turn()` | — | C-ref (item 13) |
| 11 | unconfirmed CONNECT_ACK | `turn.py:1400–1403`, `2402–2403`, `2855`; `link.py:509–516`, `1127–1130`, `1157–1163`, `1262–1263`; `streaming_rx.py:2550–2557` | responder keeps decoding robust CONNECT tiers until a non-CONNECT frame arrives; arena sized to the longest tier | `robust_connect_while_unconfirmed` (on since 2026-10-25) | 3e (done, `estab_and_close_2026-10-25.md`) |
| 12 | the idle receiver | frame-driven poll `streaming_rx.py:1506–1560`; coherent trigger + PN confirm `139–160` (F7 holds); H-idle option A: an idle window schedules only the 232-bit CONNECT geometry `1185–1192`, same-start merge `207–212`, `1272–1290`; robust candidates while idle `link.py:1104–1108`, `1132–1170` | audio → a span decode per detected CONNECT | `--continuous-rx` (lookback, default on, `station_v0_03.py:3049`) | 3a reopened (rung-6 CONNECT at −15 dB, `sim` xfail); R-check item 3; B5 (robust control missed near the floor) |
| 13 | first rate after establishment | PROTOCOL §8.2/§8.5; the CONNECT_ACK's report drives the shared selector (`arq.link.absorb_window`) with no margin or probe | the CONNECT's SNR → the first DATA rung | — | C-ref (BACKLOG 3; alpha item 5: robust read over-rates coherent by 4.2 dB s176, +12.6 vs +6.3…+8.7 s203) |
| 14 | declared turnaround (A5) | `station_v0_03.py:1053, 1066, 1295–1315`, `3016–3026`; `radio/turnaround_memory.py` | own p90 reply latency (≥ 10 samples, ≤ 2.55 s) → CONNECT byte 0–2 | `--declare-turnaround` (on), `--turnaround` | 2q (slot 0.77–0.81 s against 1.2–2.1 s; the bound built and deleted 2026-11-21) |
| 15 | lean control by the peer's report | `link.py:169` (`_SHORT_LEAN_ABOVE_DB = -11.0`), `1315–1328`; `222` (`COHERENT_CONTROL_FLOOR_DB = -5.0`), `1036–1047` | the report → control rides the short frame, rung 5 or rung 6 | — | B5 (rung-5 KEEPALIVEs heard 20–31 s late) |
| 16 | listen-before-talk on CONNECT (A8) | `turn.py:513`, `2285–2289`, `2738–2741`; detector notice `station_v0_03.py:1028–1036` (energy, 50% point about −1 dB@4k on rung 3; "will NOT hear ... a Fractor crawl rung") | busy → defer the CONNECT a window | `--lbt` (on since 2026-10-13) | — |
| 17 | drive calibration before every session | `station_v0_03.py:2280–2343`; ramp LBT `1740–1776` (6 s window, up to 180 s) | CW ID + ramp, both roles, inside `live()` → `CAP_CALIBRATED_DRIVE` bit | `--calibrate-drive` (on) | H-ramp (the ramp blinds the peer's first idle window); 3f (41 s a session) |
| 18 | addressing | `turn.py:1490–1496`, `2356–2359`; `--target` `station_v0_03.py:2835` | target CRC16 → answer only own address or 0 | — | — |
| 19 | session id | `station_v0_03.py:3134` (`random.randint(1, 255)`); PROTOCOL §8.1 | per run | — | — |
| 20 | late CONNECT_ACK | `turn.py:2530–2533` (`_NEVER_DEFERRED`: CONNECT, DISCONNECT, ACK), `2548–2560` | a CONNECT_ACK past its deadline is deferred | `defer_late_reply` (on, `turn.py:426`) | — |
| 21 | the TNC | `scripts/stations/fractor_tnc.py:453–465` (`CONNECT`), `239–288` (each job re-parses and runs `station.live`, bring-up and calibration included), `333–337` (`IAMALIVE` 60 s, Pat's 2-minute watchdog) | host CONNECT → one initiator session | — | 3f (alpha item 11: 41 s start-up inside Pat's 157 s) |

The weak-path opening read against these (arithmetic, a hypothesis until a session is traced): a coherent CONNECT
(1.99 s) the −9.4…−12.2 dB@4k path cannot carry, its 5.13 s window, the robust trigger, a rung-7 CONNECT (6.5 s, floor
−11.40), the 2.5 s seeded turnaround, a rung-7 CONNECT_ACK (6.5 s): about 22.6 s, which matches the records' 22.6 and
23.1 s and "2 keyed each" (`frame_driven_phaseE_weak_2026-11-24.md`). On that path F2's clause "≥ 9 of 10 on the first
CONNECT" cannot be met while the first CONNECT is coherent: rung 3's floor (+0.0 dB@4k) sits about 10 dB above the
path. The F2 registration (PRD falsifier 2) was written against the strong-path failure, so this reads as a bar
written for a different mechanism, not a receiver defect (hypothesis).

### B.2 Where Fractor departs from every incumbent

| departure | incumbents | Fractor's evidence |
|---|---|---|
| the first call flies a coherent PSK frame at a +0.0 dB@4k floor, robust only after it fails | ARDOP, Mercury and PACTOR call on FSK or their control mode; STANAG on 300 bps PSK, also not its deepest | `establish_order_2026-11-11.md` (`sim`, protosim, 16 seeds, 3 kB): one coherent try identical at +4…+20 dB, robust-first 0.53–0.67× there; one try ≥ shipped at −2…−15 dB. A partial departure (STANAG also starts mid-ladder). Cost on the weak bench path: the first CONNECT fails every time (F2, `RF-bench`) |
| the call escalates to an 84 s frame and −22.7 dB | Mercury escalates to 27 s; ARDOP and PACTOR repeat one frame | `hctl_build_2026-10-17.md` (`sim`: 1.77/1.60/1.42/1.21× at −5/−8/−12/−15 dB, 3 kB); `v5_b4_protocol_2026-10-22.md` (`passband-sim` 0.76×/0.82× end to end at −15/−20 dB). The depth beyond 27 s has no incumbent baseline; the H-ctl PRD's "none of the incumbents' start modes" holds, its Mercury citation does not (§0) |
| no wall-clock cap on calling: 7 CONNECTs counted in windows, the last four 84 s rung-6 frames | ARDOP 5 (2–15) at 2 s; PACTOR ~88 s; Mercury 5 CALLs and 300 s | none found. Arithmetic, not measured: 7.1 + 16.5 + 63.5 + 4 × ~170 s ≈ 12–13 min before a give-up |
| the turnaround byte declares the sender's own reply latency | ARDOP's byte reports the leader the receiver measured on the peer's frame; PACTOR measures the slave response time; VARA "automatic"; Mercury fixed measured guards | `a5_declared_turnaround_bench_2026-10-18.md` (`RF-bench`, F1–F3 passed); 2q found the declared slot below the turnaround (B1c), and the bound built on it fired its falsifier and was deleted (`slot_bound_2q_2026-11-21.md`) |
| first rate from the CONNECT's report, no margin, no probe | PACTOR from the call's own 200-baud probe; ARDOP mid-list; Mercury SNR − 5 dB, one-frame probe; STANAG 300 bps | none found for the departure; against it C-ref (`depth_pair_2026-10-20.md`, s176 lost a burst; s203 9/9 at an over-read) |
| a transmitted calibration (CW ID + ramp) before every call, both roles | none found in what was read | for the ramp itself: G2 (`drive_calibration_landing_2026-10-18.md`, `ftx1f_10w_ramp_2026-10-22.md`, `RF-bench`); for doing it per session: none found (3f) |
| the caller's CONNECT is gated by its own energy detector | ARDOP: callee-side `BUSYBLOCK`, busy reported to the host, no busy check on ARQCALL in the lines read; PACTOR: busy status to the host; Mercury: decoder sync only | the A8 owner gate 2026-09-25, default-on 2026-10-13 (`--lbt` help); no measured evidence found. Hypothesis: Winlink hosts do the busy check over the reported status; unverified |
| one bandwidth, none negotiated | ARDOP 200–2000 Hz, Mercury 500/2300/2750 (min of the two), VARA 500/2300/2750 (mechanism unpublished) | none found; the CONNECT has no bandwidth field (PROTOCOL §7) |

Not departures, with their baselines: the addressed CONNECT (Mercury's CRC16 of the called callsign); the answer on the
geometry heard (Mercury's "the CALL's own"); each attempt waiting for its own reply (Mercury's per-carrier call
interval, ARDOP's interval); the unconfirmed responder (Mercury's callee connects on the caller's first frame); the
frame-driven idle receiver (ARDOP, Mercury); a late CONNECT_ACK deferred (Mercury does not answer a CALL "decoded too
late"); listen-before-talk scoped to session opening only (ARDOP, Mercury).

### B.3 Overlaps and conflicts between Fractor's own setup mechanisms

1. **Two triggers decide "robust".** The station's count (`ROBUST_ESTABLISH_AFTER_RETRIES`, B.1 #4) and the link's
   SNR rule (`_route_control_robust`: engaged, or the peer's report below −5 dB, #15) meet only through the latch, and
   protosim carries a third copy (`protosim.py:1279, 1460`, pinned equal by `test_protosim.py`). The responder has
   neither: it follows the geometry it heard (#9).
2. **The call budget is the session's.** `max_burst_retries` counts CONNECT windows and in-session silent windows
   alike (#6); the seconds rule (`no_progress_s`, A2) is switched off in CONNECTING, and the tier list saturates at rung 6,
   so the deepest tier owns four of seven attempts. Mercury separates `ARQ_CALL_RETRY_SLOTS` from the session's
   no-progress budget.
3. **Four reply-time estimators touch the opening.** The A5 declaration (#14, cross-session p90), the frame-driven
   receiver's measured reply start (`streaming_rx.py:188–199`, in session only), `--reply-sized-search` (SRTT + 4 RTTVAR
   for the detected ACK, `station_v0_03.py:3006`) and the opt-in `--adaptive-reply` (`turn.py:436`). Only the first is on
   the wire, and it is the one 2q found short; the bench seeds it to 2.5 s by hand.
4. **Three windows price a CONNECT.** `cold_start_airtime_s` (#7) before and after keying, `reprice_connect` after keying
   (the 3f fix, because the action is built before the link knows the tier), and `longest_connect_keydown_s` for the
   unconfirmed responder's arena (#11). Each reads the tier list separately.
5. **The idle receiver's candidate list is set in three places.** H-idle option A drops every non-CONNECT geometry on
   an idle window (#12), the unconfirmed scan adds CONNECT tiers back after answering (#11), and the lean/short-control
   candidates depend on the peer's report (#15), which a fresh session does not have. 3a (rung 6 at −15 dB resolving at
   the ceiling) and B5 sit where these meet.
6. **Calibration and the opening share the channel.** The ramp runs inside every `live()` for both roles (#17, #21):
   the responder's ramp keys while the initiator may already be calling (H-ramp), the ramp's own LBT can wait up to
   180 s, and the TNC pays it per session (3f). A8 (#16) gates the CONNECT but not the ramp's effect on the peer.
7. **The first rate reads a cross-family report.** The report on a robust CONNECT_ACK prices coherent rungs (#13, C-ref),
   and lean control sizing (#15) reads the same report, so one over-read moves both the first DATA rung and the
   control tier. Option B (GO 2026-10-21, never built) is the open fix; rate control's design (4a) owns the selector.
8. **The coherent first try and F2 conflict by construction** below +0 dB@4k (B.1, the opening arithmetic): the order
   chosen on protosim's goodput (`establish_order`) and the bench's opening bar measure different things.
9. **Chase across tiers.** The CONNECT is replayed bit-identical for combining (`turn.py:2743–2745`), but H-ctl changes
   the geometry on every robust attempt until rung 6 repeats, so only the rung-6 repeats can combine (inference from
   the code; not measured).

## Not read, or not established

- VARA HF: everything beyond spec rev 2.0.0 (the call frame, retries, its "Retries" setting on HF, bandwidth
  negotiation, the first level, measured link-up). The VarAC manuals and VARA's own guides were not read.
- PACTOR: the Robust-Connect waveform and procedure; P-IV's link-up; the PACTOR-Free-Signal protocol; any measured
  link-up time; whether P-I FSK reaches below P-4 SL1.
- STANAG 5066: Annex B (CAS-1 retries, timers, the C_PDU types); Ed. 3/4 annexes; STANAG 4538 3G ALE and its relation.
- ARDOP: the Windows sound path; whether a host-side busy gate precedes `ARQCALL` in Winlink Express (host, closed).
- Mercury: upstream after `33efac4`; `specs/connect/*.tla` beyond the README.
- Fractor: no session of the weak-path opening traced frame by frame for this step (the 22.6 s decomposition is
  arithmetic); `radio/turnaround_memory.py` and `modem/channel_busy.py` read only through their callers; whether the
  carrier-sense look of PROTOCOL §8.7 covers a CONNECT retry was not established.
