# Prior art: how incumbent HF protocols set frame and turn duration (2026-11-09)

The research step for the turn layer ([PRD](prd_turn_layer_2026-11-09.md)). Owner, 2026-11-09: the frame lengths are
"probably the biggest oversight of the project"; this asks what the incumbents do and why. Primary documents read:
SCS PACTOR-2 / PACTOR-3 / PACTOR-4 protocol descriptions; ITU-R M.1798-2 (02/2021, Annexes 2, 3, 5); the VARA HF
specification rev 2.0.0; the ARDOP specification rev 0.3.1 (2015) and rev 2.0 (2017-11-27); STANAG 5066 Ed. 1.2 Annex
C; Mercury at `mercuryv2` `da50806` (`arq_protocol.c`, `carousel.c`, `docs/ARQ.md`, `MODES.md`, `CAROUSEL-SPEC.md`);
codec2 `README_data.md` `310777b`; ardopcf `ARQ.c` `e27af04`; the WSJT-X 2.7.0 User Guide. Clover, G-TOR and PACTOR-I
from ARRL's pages; ALE from Wavecom's decoder manual; JS8 from secondary sources.

Evidence classes: **S** `their-spec`, **V** `vendor manual`, **C** `source code`, **T** `third-party`, **I** inference
(arithmetic on the cited figures).

## The systems

| system | frame duration across speed levels | policy | cycle | ACK / control | frames per tx | max tx | evidence |
|---|---|---|---|---|---|---|---|
| PACTOR-I | 0.96 s packet at 100 and 200 Bd (96 / 192 bits) | fixed time, bits vary | synchronous 1.25 s: 0.96 packet + 0.12 CS + 0.17 idle | 12-bit CS at 100 Bd, 0.12 s | 1 | 0.96 s | T [arrl.org/pactor](https://www.arrl.org/pactor) |
| PACTOR-II | short 0.80 s, long 3.28 s, the same at all 4 levels; 5–59 B short, 36–276 B long | fixed time per cycle type; two lengths, chosen by the link | 1.25 s short / 3.75 s long (long path 1.4 / 4.2 s) | 6 CS of 20 pulses × 10 ms DBPSK (≈0.21 s, I; ARRL says 0.28 s) | 1 | 3.28 s | S [SCS PACTOR-2](https://www.scs-pactor.com/assets/downloads/PACTOR-2%20Protocol.pdf) §2, Fig. 1, Table 1 |
| PACTOR-III | 6 levels at 100 Bd; 5–284 B short, 36–1276 B long | fixed time per cycle type (I, from the fixed 100 Bd) | 1.25 / 3.75 s (long path 1.4 / 4.2 s) | P2's CS set; duration not stated | 1 | < 3.75 s | S [SCS PACTOR-3](https://www.scs-pactor.com/assets/downloads/PACTOR-3%20Protocol.pdf) §5–6; [ITU-R M.1798-2](https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-M.1798-2-202102-I!!PDF-E.pdf) Annex 3 |
| PACTOR-4 | 10 levels at 1800 sym/s; long ≈ 3.29 s (I), SL1 chirp 3307.5 ms (S), short ≈ 0.80 s (I); 22–2584 user B per long packet | fixed time, bits vary 117×; short / long pair | 1.25 / 3.75 s, "identical to PACTOR-3" | not published | 1 | ≈ 3.3 s | S [SCS PACTOR-4](https://www.scs-pactor.com/assets/downloads/PACTOR-4%20Protocol.pdf) §1, Tables 2.1 / 4.1, §6.2, §6.4, §11.11 |
| VARA HF rev 2.0.0 | one DATA frame, 196 OFDM symbols = 5225 ms, for all 11 levels (60–7536 bps) | fixed time, bits vary | stop-and-wait; automatic timing adjustment; 100 ms PTT allowance | 842 ms FSK, 8 ACK types | 1 | 5.225 s | S [VARA spec](https://sbcara.org/wp-content/uploads/2025/08/VARA-Specification.pdf) §2.4, 2.9, 5.0–5.2 |
| ARDOP rev 2.0 | long 3520–4330 ms across 4FSK / 4PSK / 8PSK / 16QAM and 200–2000 Hz; short 1280–2180 ms; leader 100–1000 ms excluded | ≈ fixed time in two classes, 16–1024 B | stop-and-wait, ISS master; "160 ms leader + 200 ms ACK + 400 ms total timing guard" | 200 ms (360 ms with leader) 4FSK | 1 | ≈ 4.3 s + leader | S [ARDOP spec 2.0](https://github.com/pflarue/ardop/blob/master/docs/refs/ARDOP_Specification_20171127.pdf) §7.2, App. B/C; C ardopcf `ARQ.c:569-603, 756-762` |
| G-TOR | 1.92 s at 100 / 200 / 300 Bd | fixed time: cycle "2.40 seconds regardless of transmission rate" | synchronous 2.40 s | 0.16 s in a 0.48 s window | 1 | 1.92 s | T [arrl.org/g-tor](https://www.arrl.org/g-tor) |
| CLOVER-II | ARQ frame "exactly 19.488 seconds" whatever the modulation mix; 255 B blocks | fixed time, block count varies | fixed 19.488 s | CCB 2.72 s, 17 B | varying number of 255 B blocks | ≈ 19.5 s | T [arrl.org/clover](https://www.arrl.org/clover) |
| CLOVER-2000 | the time frame "automatically adjusts to match the data volume" | varies with traffic | variable | CCB 17 B | ≥ 1 | not established | T [arrl.org/clover-2000](https://www.arrl.org/clover-2000) |
| M.1798-2 Annex 2 (DATAPLEX-derived OFDM) | 1080 ms burst carrying 32 blocks (analysis: 1.998 s, 64) | fixed | synchronous 1520 ms | 216 ms | 32–64 independently CRC'd frames | 1.08 s | S M.1798-2 Annex 2 |
| M.1798-2 Annex 5 (10 kHz OFDM) | ISS 405 ms | fixed | 729 ms | 54 ms | — | 405 ms | S M.1798-2 Annex 5 §5.3.1 |
| STANAG 5066 over 4539 / 110 | no frame: D_PDUs of ≤ 1023 B; rate changes the duration, not the unit | variable | variable; EOT announces the time left | ACKs ride D_PDUs | up to the 128-D_PDU window | 127.5 s (8-bit EOT, 0.5 s units) | S [5066 Annex C](http://www.n2ckh.com/MARS_ALE_FORUM/S5066AnnexC_v1_2.pdf) §C.3.2.3; T [Isode](https://www.isode.com/whitepaper/optimising-stanag-5066-parameter-settings-for-hf-and-wbhf/) |
| MIL-STD-188-110A/B, STANAG 4539 | serial stream; interleaver 0.6 / 4.8 s (110A); US 0.12 … VL 8.64 s (4539) | n/a | n/a | n/a | n/a | message | T Isode, MathWorks, [SHOC](https://cartoonman.github.io/Shoc/stanag4539.htm); primary text not obtained |
| MIL-STD-188-141B 3G ALE | HDL 640 + 400n ms, n = 3 / 6 / 12 / 24 (1.84–10.24 s, I); LDL 373 + 13.3n ms (1.23–7.2 s, I) | duration set by the negotiated n | stop-and-wait | HDL ACK 1306.67 ms; LDL 640 ms | n | 10.24 s | V [Wavecom 141B App. C](https://www.wavecom.ch/content/ext/DecoderOnlineHelp/worddocuments/mil188141bappendixc.htm) |
| Mercury, stop-and-wait plane ("mostly history") | per mode incl. ≈ 0.66 s preamble: 3.70–7.40 s; MFSK 13.5, MFSK-N32 27.0 s | none: inherited from each FreeDV geometry | variable; ack_timeout = frame + guard + ACK return; ACK cycle ≈ frame + 5.3 s | DATAC16 14 B, 3.74 s | 1 | 27 s | C `arq_protocol.c:60-77`; `ARQ.md:207-222` |
| Mercury carousel (current) | frames as above, several per key-down | none per frame; the turn is a time quantum | receiver-polled rounds | poll 14 B on DATAC16 | min(30 s / frame, 15) | 30 s key-down; 30 s turn quantum, 45 s cap | C `carousel.c:64-89, 1120-1167`; `CAROUSEL-SPEC.md` §1.3–1.4 |
| FreeDV raw data | DATAC0 0.44, DATAC1 4.18, DATAC3 3.19, DATAC4 5.17, DATAC13 2.0, DATAC14 0.69 s | per-mode geometry; DATAC0 / 13 / 14 designed as reverse-link ACK packets | the caller's | DATAC0 / 13 / 14 | any | the caller's | S codec2 `README_data.md:142-149` |
| FT8 / FT4 | Tx 12.6 s in 15 s; 5.04 s in 7.5 s; 77-bit payload | fixed T/R and bits | synchronous to UTC | none | 1 | 12.6 s | S [WSJT-X 2.7.0](https://wsjt.sourceforge.io/wsjtx-doc/wsjtx-main-2.7.0.html) Table 7 |
| FST4 / FST4W | Tx 9.6 … 1792 s for T/R 15–1800 s; one (240,101) code | fixed bits; duration is the sensitivity knob | synchronous T/R | none | 1 | 1792 s | S WSJT-X Guide §6.5, Table 7 |
| JS8 | periods 30 / 15 / 10 / 6 s | fixed period per speed | synchronous | — | 1 per period | — | T [oarc wiki](https://wiki.oarc.uk/js8) |

Not established: VARA v3 / v4 frame geometry, PACTOR-3 / 4 control-signal duration, MT63, Q15X25, SITOR / AMTOR.

## Stated rationale

* **PACTOR-II:** the packet was cut to 0.8 s "in order not to shorten the maximum possible propagation delay"; long
  packets are used when "the transmitter buffer indicates that more information has to be transferred"; "the
  efficient use of longer data packets on short wave is generally only possible, if powerful error control coding,
  with full frame interleaving is applied". **PACTOR-4:** "short and long packets are used to ensure the best possible
  compromise between time quantization ('response time' with many changes of direction in the half-duplex channel) and
  overhead / idle times."
* **ARDOP:** long and short frames exist "to optimize throughput and small packet turnaround (improved efficiency in
  keyboarding and message forwarding protocols)"; the leader is measured and reported; the gearshift does not shift up
  "if we can send remaining data in current mode" (`ARQ.c:756`).
* **VARA:** PAPR "the same for all the speed levels" to "avoid power variations between levels"; timing "will be
  different depending of distance, and processing time" and adjusts automatically.
* **M.1798-2 Annex 2**, the one explicit derivation: utilisation η = Tf / (Tf + 2τ + Tp + Ta), extended for the
  frame-error probability; "fix T, τ, Tp, and Ta; and select the optimum Tf for a given Pf".
* **STANAG 5066 / Isode:** the EOT exists "to minimize collisions and the link turnaround time"; segment size matched
  "to the interleaver size for optimum channel efficiency"; "optimal DPDU size will decrease as error rate increases"
  (1024 B good, 100–300 B degraded); "an S interleaver (typically around a second) seems a minimum safe interleaver to
  override fades"; long transmissions "can have negative impact on interactive applications".
* **Mercury:** "NNCP drops a peer after two 60 s ping intervals ... 120/240 s turns left one side silent ... where
  30/45 s cost nothing measurable" (`carousel.c:64-69`); the turn is at least two rounds because "each change of
  direction costs a control exchange"; a 30 s key-down cap because "vARIM aborts a transfer when PTT stays on for about
  20 s"; round overhead priced as a constant.
* **FreeDV:** short signalling modes "tend to have a 'long PER tail' as they are short in duration compared to the
  fading period". **FST4:** longer periods help "only if ... received signals remain phase coherent".

## Common principles

1. **Frame time is fixed across speed levels; bits per frame vary.** PACTOR 1–4, VARA, G-TOR, CLOVER-II, M.1798 Annexes
   2 and 5, FT8; ARDOP approximately. The exceptions: FST4 (bits fixed, duration the knob), Mercury and FreeDV
   (inherited per-mode geometry), and the traffic-sized systems (STANAG 5066, 3G ALE, CLOVER-2000).
2. **Two durations, chosen by traffic, not by SNR:** PACTOR 2–4, ARDOP, CLOVER, 3G HDL, STANAG 5066. The stated reason
   is responsiveness for small or interactive traffic against overhead for bulk.
3. **A short, fixed, robust control signal that does not scale with the data rate:** PACTOR, VARA 842 ms, ARDOP 200 ms,
   G-TOR, M.1798, 3G ALE, FreeDV's ACK modes. Exceptions: Mercury's 3.74 s control frame; 5066's ACKs in D_PDUs.
4. **The cycle budgets propagation and turnaround explicitly:** PACTOR's 0.17 s idle, M.1798's 224 ms, ARDOP's 400 ms
   guard and measured leader, VARA's automatic timing, Mercury's measured guards, 5066's announced EOT.
5. **One frame per transmission (the amateur stop-and-wait family, FT8, FST4) or many** (STANAG 5066, CLOVER,
   M.1798 Annex 2 with 32–64 independently CRC'd frames, 3G HDL, Mercury's carousel, FreeDV raw).
6. **Frame and interleaver length follow the fading statistics and the error rate:** PACTOR-II's full-frame
   interleaving, 5066's ≈ 1 s minimum interleaver and shrinking D_PDUs, FreeDV's PER tail, M.1798's optimum Tf
   against Pe, FST4's coherence limit.
7. **The transmission cap comes from latency and application timeouts, not the PHY:** Mercury's 30 / 45 s turns from
   NNCP's 60 s pings and its 30 s key-down from vARIM's 20 s PTT abort; Isode's interactive penalty; the short frames
   of ARDOP and PACTOR for keyboarding.

Data airtime share at each system's own cycle (I): PACTOR-I 77%; PACTOR-II short 64%, long 87%; PACTOR-4 long ≈ 88%;
VARA ≈ 87%; ARDOP long ≈ 85%; G-TOR 80%; M.1798 Annex 2 71% (its analysis: 0.62); Annex 5 56%; FT8 84%; Mercury
stop-and-wait ≈ 41–58%; Mercury carousel, a full 30 s round, ≈ 83%. Fractor's robust rungs today: 2–4% on rungs
4 / 5 / 6, 37–63% on 7 / 8 / 9 / 14 (`scripts/derive_turn_geometry.py`, `sim` arithmetic).

## Corrections this makes to `prior_art_arq.md`

PACTOR-I's control signal is 12 bits (0.12 s), not 40; PACTOR-II's is ≈ 0.21 s by the SCS figure (0.28 s by ARRL's);
PACTOR's bulk mode is the 3.28 s long packet in a 3.75 s cycle, not the short cycle; PACTOR-III / IV cycle geometry is
public (1.25 / 3.75 s) and only the control signal is not; the "PACTOR-4 0.12 s control signal" is PACTOR-I's figure;
ARDOP rev 2.0 gives a 200 ms ACK and 3.5–4.3 s long frames; STANAG 5066's cap is 127.5 s; Mercury's carousel keys up
to 15 frames in a 30 s key-down within a 30 s turn quantum (45 s cap).
