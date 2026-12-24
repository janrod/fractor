# The receive path's real-time budget: research (BACKLOG 4c), 2026-11-25

Status: research only, the step before a design (CLAUDE.md "Design discipline"). No recommendation is made here;
anything inferred is labelled a hypothesis. Code citations are `file:line` on `rx/frame-driven-step12` at `4ca2c71`
in `/Users/user/Dev/fractor-rx14`. That tree's `arq/streaming_rx.py` was being edited while this was read (B5,
uncommitted), so its line numbers are taken from `git show HEAD:`. Incumbent sources: ARDOP `pflarue/ardop`
`e27af04` and Mercury `33efac4` (local clones), and WSJT-X through the `saitohirga/WSJT-X` GitHub mirror at `2b9d654`
(2024-03-12; a mirror, not SourceForge). This builds on `prior_art_arq.md` "Receive planes", "In-session deferral"
(Mercury), "Receive while waiting" (ARDOP) and "How fast the incumbents answer" (lines 777–864), and repeats none of
it.

---

## Part A — the incumbents and the engineering baselines

### A.0 Summary

| system | who owns the CPU | what is bounded | how the deadline is set and enforced | on overrun | decode time into the timers |
|---|---|---|---|---|---|
| ARDOP | one thread; the main loop polls capture every 10 ms | per-block work by construction (leader search hops, RS decode) | none in code; a polling rule in a comment | samples lost past ~200 ms (comment) | a per-carrier-count repeat interval "to provide additional decoding time" |
| Mercury | a capture dispatcher plus one worker thread per decoder plane | LDPC iterations per frame; the capture backlog (seconds of audio) | `D` per mode, a constant in the turn rules; checked per frame by its age | backlog flushed; a frame decoded later than `D` is data, not a timing anchor | `D` is a term of every slot and CALL bound |
| VARA HF | not published | not published | "automatic timing adjustment ... processing time" | not published | measured, per the spec |
| FreeDV data | the caller's loop; the demod asks for `nin` samples a call | LDPC iterations (100 default, 10 on embedded "to limit CPU load") | none (a streaming API) | not handled in the library (unread in the apps) | none (no ARQ) |
| WSJT-X FT8 | GUI thread schedules a separate decoder process (`jt9`) | decode passes by depth; candidates; wall-clock bail-out points | fixed instants in the 15 s cycle, checked against the clock inside the decoder | the pass stops early; a busy decoder is not restarted; a hung status is cleared | the cycle is fixed; the decoder fits it |
| PACTOR-I/II | dedicated DSP | everything, by the fixed cycle | the 0.17 s idle of a 1.25 s cycle (`prior_art_arq.md:94`) | not published | the cycle |
| 5G NR UE | hardware | the UE's processing time `N1` | declared as a capability; the network may not schedule the ACK earlier | not a UE option | the ACK slot is chosen from it |

### A.1 ARDOP (`pflarue/ardop` `e27af04`, read)

- **Who owns the CPU.** One loop: `ardopmain()` calls `PollReceivedSamples()`, then the host and timer polls, then
  `PlatformSleep(10)` (`src/common/ARDOPC.c:676–697`). There is no decoder thread.
- **The block.** 12 kHz capture (`src/linux/ALSASound.c:1615`), ALSA period 600 frames (`:1204`), read in
  `ReceiveSize` 240-sample blocks (`src/common/ardopcommon.h:14`). `SoundCardRead` returns nothing until a whole block
  is available (`ALSASound.c:1524–1525`).
- **The deadline is a comment, not code.** "Ideally call at least every 100 mS, more than 200 will loose data"
  (`ALSASound.c:1627–1628`). An ALSA overrun is recovered by closing and reopening capture (`:1509–1521`).
- **What is bounded.** `ProcessNewSamples` (`src/common/SoundInput.c:810`) is a state machine. The leader search
  advances 240 samples a step, or 480 when `SlowCPU` is set, "to reduce CPU loading" (`:888–897`). `SlowCPU` is
  declared FALSE (`ARDOPC.c:115`) and no setter exists in the tree (grep). Demodulation runs incrementally on each
  block (`DemodulateFrame`, `SoundInput.c:1195–1203`). The frame is decoded once, at its end, by Reed–Solomon
  (`rs_correct`, `:744`), an algebraic decode with no iterations to bound. Frame sync times out after 1000 ms
  (`:978`).
- **Decode time into the timers.** The ISS's repeat interval grows with the carrier count, "to provide additional
  decoding time at remote end": 1500 / 1700 / 1900 / 2100 ms plus the measured remote leader
  (`src/common/ARQ.c:872–895`, `ComputeInterFrameInterval`, `:248–251`). The decode allowance is a constant per mode
  class, written into the sender's timer.

### A.2 Mercury (`mercuryv2` `33efac4`, read)

- **Who owns the CPU.** A capture dispatcher tees audio to per-plane worker threads (control, payload, two listeners,
  optional monitors), each with its own ring and lock (`modem/modem.c:83–118`, `:3236–3250`). Decode chunks are 160
  samples (20 ms at 8 kHz), with a 5 ms idle sleep (`:405–407`).
- **What is bounded.** LDPC iterations per frame: 50 on the MFSK modes (`modem/modem_mfsk.c:982`, `:1149`); the
  FreeDV codes' `MAX_ITER` 100 (`modem/freedv/H_*.h`), stopped early when every parity check passes
  (`modem/freedv/mpdecode_core.c:453–455`); 10 under `__EMBEDDED__` "to limit LDPC decoder iterations to limit CPU
  load" (`modem/freedv/freedv_700.c:139–141`). The capture backlog is bounded in audio: the longest burst plus 3 s,
  floor 2 s (`modem.c:408–432`).
- **On overrun.** "If the two parallel decoders cannot keep up with the 8 kHz input, the capture ring fills ... decode
  latency grows without bound (frames get decoded minutes after they arrived). Audio that stale is already past every
  ARQ ack and turnaround deadline ... Drop it" (`modem.c:3411–3445`, issue #81). The flush reaches every worker's
  ring. It is skipped under the virtual clock, where the transport backpressures the sim.
- **The deadline.** `D_OFDM_MS 1000`, `D_MFSK_MS 4500`, `D_PAT_MS 800`, "the latest S decodes an M keydown"
  (`datalink_arq/carousel.c:1760–1762`). They enter the slot period `r + d + D + 2G + s_ctl` (`:1829–1832`) and the CALL
  hold `ARQ_CALL_DECODE_WAIT_MS = 4500 + defer` (`arq_protocol.h:305`, used at `arq_fsm.c:1488–1492`). Assumption A1
  of the turn rules: "Every decode of an M keydown happens within D of its end ... Each rung needs its own D"
  (`docs/CAROUSEL-TURNS.md:135–137`).
- **How it is enforced.** Rule R4: "The modem timestamps every decode with the age of the frame's end ... S answers
  only if the age is at most D; otherwise the frame is data, not a timing reference" (`CAROUSEL-TURNS.md:90–92`). In
  code the worker computes the age from its backlog (`modem.c:2845–2849`), and `car_on_frame` sets
  `rx_late = age_ms > d_of_mode(...)` and traces "decoded %u ms late: data only" (`carousel.c:3517–3524`). `D` is not
  enforced on the decoder: the decoder runs to its iteration cap and the protocol refuses to answer from a late result.
- **Measured CPU.** Idle LISTENING on a Pi 4: 25.5–28.4% of a core (`docs/UPGRADING-TO-1.9.18.md:93`), 28.2–30.1%
  (`docs/RELEASE-1.9.19.md:71`). A second MFSK listener added 1.3–2.3% of a Pi 4 core, and exact digital silence had
  spun a Pi 4 core at 84–114% until fixed (`docs/RELEASE-1.9.22.md:39–43`, `:121`). Monitor mode's nine decoders take
  ~12% → 51–56% of an x86 core, "on the order of 1.3–1.5 Raspberry Pi 4 cores" (`docs/TNC.md:715–723`).

### A.3 VARA HF (closed; spec read for prior art, nothing new found)

- Published: "automatic timing adjustment ... depending of distance, and processing time" and 100 ms for PTT
  (`prior_art_arq.md:106–107`); a 5225 ms DATA frame with an ACK about every 6 s (`prior_art_arq.md`, the 2q table).
- No CPU requirement or decode budget from the author was found (web search 2026-11-25; unread: the VARA HF manual's
  settings pages). Winlink's station guidance, a third party: "while Windows may report fairly low average CPU
  utilization (e.g. < 20%) to maintain accurate protocol timing requirements may require timing precision that will be
  degraded when the CPU is heavily loaded with other applications", and "keeping any other 'real time' or heavy
  CPU/Memory demanding applications to a minimum" (KN6KB, "Using a NUC ('Brick') CPU to Run RMS Trimode with Pactor
  and VARA HF", v2.1, pp. 1–2, https://winlink.org/sites/default/files/brickcomputerforwininkhf_2.1.pdf).

### A.4 FreeDV / codec2 data modes (the copy vendored in Mercury, read)

- **Who owns the CPU.** The caller. The demod states how many samples it needs next: "We need to work out how many
  samples the demod needs on each call (nin). This is used to adjust for differences in the tx and rx sample clock
  frequencies" (`modem/freedv/freedv_data_raw_rx.c:314–323`, `freedv_nin`, `freedv_api.c:681`). Work per call is one
  modem frame's demodulation, plus one LDPC decode when a packet completes.
- **Bounded:** LDPC iterations (A.2). Sync gates the decode (`prior_art_arq.md:794–797`).
- **Not read:** what the FreeDV GUI or `freedv_data_raw_rx` do when they fall behind (no handling in the loop above).

### A.5 WSJT-X: FT8, FST4, MSK144, Q65 (mirror `2b9d654`, read)

- **Who owns the CPU.** The GUI schedules decodes; `jt9` decodes in a separate process through shared memory
  (`to_jt9`, `widgets/mainwindow.cpp:1709`).
- **Fixed decode instants (FT8).** Decodes start at half-symbol counts 41 and 47 (`m_earlyDecode`,
  `m_earlyDecode2`, `widgets/mainwindow.h:508–509`) and at `m_hsymStop` 50 (`mainwindow.cpp:1596`, `:1716–1720`).
  At 0.288 s a step, the rate the FST4 comments state (`mainwindow.cpp:1585–1592`), that is about 11.8, 13.5 and
  14.4 s into the 15 s cycle (computed, not stated in the source).
- **Bounded by the clock, inside the decoder.** The 41 pass stops at `tseq >= 13.4 s` and the 47 pass's subtraction
  at `tseq >= 14.3 s`: "Bail out before done" (`lib/ft8_decode.f90:136–137`, `:232–234`). Q65 in QMAP: "No more
  realtime decode attempts if it's nearly too late" (`qmap/libqmap/qmapa.f90:79–83`). Depth sets the work: FT8
  `npass` 2 or 3 (`ft8_decode.f90:169–174`); FST4 jitter and the k50 decode by depth (`lib/fst4_decode.f90:236–248`),
  at most 200 candidates (`:860`).
- **On overrun.** `decode()` returns at once if the decoder is busy: "Don't start decoder if it's already busy"
  (`mainwindow.cpp:3397`). At step 40 a busy FT8 decoder is declared hung and cleared (`:1710–1713`).
- **The operator matches the depth to the machine.** MSK144 shows "the fraction of available time being used for
  execution of the MSK144 real-time decoder. If this number is well below 100%, you may increase the decoding depth"
  (WSJT-X User Guide 2.7.0 §9.5, https://wsjt.sourceforge.io/wsjtx-doc/wsjtx-main-2.7.0.html). FT8: "Decoding takes
  place at the end of a receive sequence. With Decode set to Deep, three decoding passes will be done" (same, §6.3).
  System requirements: "1.5 GHz or faster CPU" (same, §2).

### A.6 Cellular and general real-time practice (partly read)

- **The processing time is a declared capability.** In 5G NR the UE's PDSCH processing time `N1` (symbols) comes from
  TS 38.214 §5.3 tables for capability 1 (mandatory) and capability 2 (optional, faster), and the HARQ-ACK may not be
  scheduled earlier than it. Read only second hand, through patent text quoting the spec (US10813116,
  https://patents.google.com/patent/US10813116). The table values are unread.
- **Unread** (named for the design step, not researched): LTE's fixed n+4 HARQ timing; turbo and LDPC early
  termination with a maximum iteration count as the latency bound in DVB-S2 and LTE receivers; deadline-per-block
  scheduling in GNU Radio or JACK. A search for a citable DVB-S2 receiver's iteration-versus-real-time guidance
  (gr-dvbs2rx README and usage page) found none.

### A.7 What the baselines share (findings, not a proposal)

1. Every decoder above has a per-frame upper bound fixed at build or configuration: RS (none needed), an LDPC
   iteration cap, FT8's passes and candidates. None bounds a frame's decode by measured CPU seconds. WSJT-X is the
   only one that checks the wall clock inside a decode.
2. Where a deadline exists, it is a protocol constant per mode (ARDOP's repeat interval, Mercury's `D`, PACTOR's
   cycle, WSJT-X's instants). It is not measured per station.
3. Mercury refuses to answer a late decode (R4) instead of shortening the decode, and drops audio rather than fall
   behind. ARDOP loses audio if polled late. WSJT-X skips a decode rather than queue it. None queues unbounded work.
4. Detection and decoding are separated by thread (Mercury), by process (WSJT-X), or by bounded per-block work
   (ARDOP), so a long decode does not blind the next frame's detection.

---

## Part B — Fractor today

### B.1 The execution model

- **One thread does everything after capture.** "A single-threaded poll loop; the ring buffer fills concurrently ...
  detect and decode serialize on the poll thread" (`arq/streaming_rx.py:50–52`). The capture is a PortAudio callback
  that copies every block into a doubling buffer and a 120 s history ring (`radio/streaming.py:365–372`,
  `:495–522`, `HISTORY_S` `:123`).
- **The station's capture never drops audio when the receiver falls behind.** It grows (`streaming.py:513–517`).
  Lateness shows up only as latency, and through the receiver's arena (row 4 below). xruns are counted and logged as
  flags; ADC timestamp gaps are kept but only as a diagnostic (`:376–378`, `adc_gaps` `:773–786`).
- **Pacing.** `advance(poll_s)` blocks until the sample clock reaches the next 0.1 s mark. A poll that overran does
  not sleep and accrues no debt (`streaming.py:715–760`).
- **One window at a time.** `_frame_driven_poll` (`streaming_rx.py:1457`) reads, runs both detectors, then runs at
  most one scheduled decode a poll. While a decode runs nothing is read, so the next poll reads a backlog
  (`streaming_rx.py:1570–1574` comment, audit 1.2).

### B.2 Inventory: every mechanism that bounds, schedules or prices receive CPU

`srx` = `arq/streaming_rx.py`, `st` = `scripts/stations/station_v0_03.py`. "Default" is the station's.

| # | mechanism | where | what it bounds | unit | how the limit is set | switch / default | evidence | origin |
|---|---|---|---|---|---|---|---|---|
| 1 | poll cadence | `srx:127` | detect granularity | 0.1 s of audio | constant (≈0.017 s a pass on M4, `srx:123–126`) | none | PRD §4 | WS2 |
| 2 | poll budget | `srx:1485`, `:1880–1884` | a capture clock that does not advance | polls, 4× the ceiling's | constant | raises | — | WS2 pacing contract |
| 3 | capture stall | `radio/streaming.py:725–756` | a card that stops calling back | wall s: `stall_s` max(0.5, 4 dt), `dead_s` 2.0 | constant | raises `CaptureStalled` | 65 s and 450 s of dead bench time (2026-09-14) | defect fix |
| 4 | the arena and its overflow | `srx:1484–1486`, `:1580–1592`, `:1854–1855` | how far behind real time a window may get | audio s: ceiling + peer burst bound + ceiling + 4 s | computed per window | always; overflow resolves `overflow` instead of raising | S-span: one read of 27.3 s after a 27 s stall (`s_span_capture_2026-10-20.md`) | S-span (owner GO 2026-10-21), audit 1.2 |
| 5 | detect CPU budget | `srx:970–975`, `:1313–1330`, `:1602–1607` | coherent detect passes a window | wall s (EMA of `perf_counter` per pass, `srx:1106–1130`) against 0.8 × capture elapsed | constant fraction | `detect_budget_frac` 0.8, on; skipped polls counted | "never binds" at M4 (31% heaviest window); Pi class 0.17 s a pass against 0.1 s polls (`srx:970–974`) | owner gate 2026-09-14 |
| 6 | in-frame trigger suppression | `srx:1618–1630` | PN confirmations inside a frame already followed | triggers | rule | always | 465–619 triggers a session for 12–14 detections, 11–13 s of responder CPU (stack-sim 2026-11-23, comment) | falsifier 5 defect |
| 7 | crawl decodes a window | `srx:229–233`, `:1292` | robust span decodes scheduled by the crawl detector | decodes, 6 | constant | always | gate 12: 2, then 6 | O2 (gate 12, 2026-09-28); BACKLOG 2l |
| 8 | detected before speculative | `srx:169–170`, `:1734` | queue order when decodes pile up behind real time | order | rule | always | a confirmed KEEPALIVE starved behind six 5–9 s shape decodes, window overflowed at 74 s (`srx:1727–1733`) | `a2976b0` |
| 9 | work pruning in a span decode | `srx:1753–1759`, `:1764–1765`, `:1917–1960`, post-hit cleanup `:1828–1836` | passes that cannot succeed | rungs a decode, decodes a window | rules on detected starts and frame lengths | always | 394 re-reads in 144 of 826 windows; 29 of 29 replayed were re-reads (`frame_driven_b1_traces_2026-11-23.md`); rung-13 reply 1.8–2.5 s late behind failing passes (step 10/10b) | steps 10, 10b |
| 10 | B3: speculative decodes only for detected-ACK shapes | `srx:276–281`, `:2399–2440`; `st:2352`, `:3063–3067` | reply-shape decodes a window | decodes, by kind | rule (option A) | `--shape-decode dack`, default | F5 CPU 0.713 of main, worst silent overrun 0.6–15.9 s; F4 one overlap; F3 mpm10 0.862 (`shape_decode_grid_2026-11-24.md`, stack-sim, bench-b) | B3 (owner 2026-11-24) |
| 11 | B4: final-decode budget | `srx:284–335`, `:1766–1771`, `:2097–2135`; `st:2399–2408`, `:3056–3062` | turbo work in a window's resolving decode | symbol-iterations: 0.8 × (turnaround + listen guard) / `t_symiter`, floor one full frame of the plan's largest coherent rung | `t_symiter` measured once per process on 4 seeded anchor frames at −9 dB@4k, faster of two runs | `--final-decode-budget`, off | fired on the Mac mini: 4 of 82 rung-12 final decodes over its bound; goodput 0.963 (DECISIONS 2026-11-25) | SP-3 §6/§7.1 ported (`f01733c`) |
| 12 | where the budget is charged | `modem/turbo_qam.py:806`, `turbo_qam_fs.py:287`, `turbo_link.py:641`, `:737`; slot skip `modem/otalink.py:779`, `:1731` | coherent turbo iterations and slots | data symbols an iteration | — | inert unless a budget is open | — | SP-3 |
| 13 | not charged | grep: `turbo_robust_acq.py`, `turbo_eq.py`, `turbo_eq_fs.py`, `fec/convolutional.py`, detection, `DackPhy` | robust decodes, detection, the detected-ACK search | — | — | — | robust 16% of deep-fade cost (SP-3 §6); CM5's one 1.26× window is three robust decodes (phase F) | SP-3 §6 scope |
| 14 | per-frame iteration caps | `turbo_qam.py:115` (`n_turbo` 6), `turbo_link.py:107` (8), `turbo_qam.py:87` (LDPC 25, stop on convergence `:835–840`) | one frame's decode | iterations | constant | always | fewer inner iterations lose 3/48–36/48 frames on rung 24 at its floor (SP-3 §1) | design |
| 15 | gate 11's lead list | `arq/phy.py:396–422`; ordering `_LeadProof` `otalink.py:525–600` | leads tried on a failed slot | leads (up to 1 + 4), probe slots 4 | constant; "proven" / "sweep" policies | on every coherent rung | a failed slot 0.5–2.5 s, 15–40× a converged one; 87% of turbo iterations on dead leads (SP-3 §1); a session 24 s → >35 min before the reorder (`otalink.py:528–531`) | gate 11 (2026-09-28), reorder (2026-10-05) |
| 16 | slot extent skip | `otalink.py:876–895` | noise slots after a burst | slots | energy bimodality | always | ~70 ms a noise slot; the field's 8.4 s cadence (`prd_acquisition_gate.md`) | acquisition gate PRD §4.1 |
| 17 | CFAR window gate | `arq/link.py:2593`; `st:2782` | the first pass of an idle window | windows | k (30 recommended) | `--acq-gate`, off | 70–117% more CPU as an anchor gate, 2.9% frames lost (`prd_r_anchor_2026-10-17.md` §5) | acquisition gate |
| 18 | anchor slot cap | `arq/link.py:434–437`, `:2493–2505`; `st:1112`, `:3011` | anchor-pass slots in control and idle windows | slots, 2 | constant | `--anchor-slot-cap 2`, default | 41–53% less deep-session receive CPU, protosim 1.000× (`r_anchor_rerun_2026-10-21.md`, passband-sim) | R-anchor (owner C1, 2026-10-21) |
| 19 | pass plan and second sweep | `arq/link.py:1771`, `:2688–2697` | passes a decode runs | passes | rule | always | — | owner gate 2026-09-14 (option A) |
| 20 | detected ACK before the sweep | `arq/link.py:224–226`, `:2676–2680` | sweep CPU before an ACK is heard | order | rule | on (`FRACTOR_DACK_BEFORE_SWEEP`) | 2.1–2.8 s of sweep on an 18–19-slot anchor pass (stack-sim 2026-11-08) | defect fix |
| 21 | detected-ACK search width | `arq/link.py:240–300` | lags searched | s: 3.0, reply-sized to 12 s cap | RFC 6298 on measured reply starts | `--reply-sized-search`, default | 12× detector CPU for a whole-span search (`dack_trace_2026-10-18.md`) | H-dack20 |
| 22 | detected-ACK search: cache, then resume | cache `arq/link.py:360–375`; resume `:309–330`, `modem/detected_ack.py:117–188` | re-searching audio already searched | exact dedupe | fingerprint of the samples read | always | cache: 5.0 of 7.0 s a call, 27 s stall (S-span); resume: 162.6 → 10.6 s on s298's dumps, window 9 50.0 → 8.7 s, CM5 0.97 → 0.52 (`frame_driven_phaseE_refly_2026-11-25.md`) | S-span (2026-10-20), `79544c4` (2026-11-25) |
| 23 | slot policing | `st:2413–2421`, `:2510–2531`; `--max-burst` `st:2973–2976` | nothing: it measures record-end → key-up + 0.3 s and prints | s against the slot | the pair's turnaround | always | 7 of 7 turns over a 0.5 s slot (2026-09-13, `prd_rust_port.md` §1.2) | design stance 2026-08-28 |
| 24 | declared turnaround (A5) | `st:3016–3022`; `arq/turn.py:2869`, `:2901` | the slot both ends price | the p90 of measured reply latencies, 10 ms, cap 2.55 s | measured, ≥ 10 turns | `--declare-turnaround`, default | F1–F3 on the bench (`a5_declared_turnaround_bench_2026-10-18.md`) | A5 (owner 2026-10-19) |
| 25 | late reply withdrawn (R) | `arq/turn.py:421–426`, `:2498–2561`; `st:2454–2468` | keying a reply after the peer's ceiling | s after the peer's burst end | the peer's ceiling, priced from turnaround, guard, frame airtimes | `defer_late_reply` on | 158 of 416 liveness runs failing before the robust-frame floor (`turn.py:2505–2509`, sim) | H-overlap R (owner 2026-10-25) |
| 26 | instruments | `SLOW_DECODE_DUMP_S` 1.5 `st:406`, `:791`; `rx_cpu_s` `st:690–692`; `pass_costs` `arq/link.py:2570` | — | — | — | — | the s285 trace, B3's slow final decodes | — |
| 27 | SP-3 §6–§7.1 in full | branch `sp3/turbo-budget` (`c9455fa`, `4e6dd31`), not in this tree (grep for `spec_frac`: none) | speculative decodes priced in CPU s (share 0.5 of capture elapsed, start gate) | CPU s and symbol-iterations | measured | `--turbo-budget`, off, unmerged | F5 fired: overrun 20.7 → 15.2 s (§6), §7.1 16.8 → 9.2 s against a 3 s bar (`sp3_turbo_budget_2026-11-13.md`) | SP-3 |
| 28 | `PROBE_HEADROOM_S` 5.0 | `srx:215–219` | main's silent-window probes | arena s | constant | defined, unused here (2 occurrences, grep) | a 20 s probe crashed a station (2026-10, `prd_speculative_decode_bound` §3) | main's receiver |

### B.3 How decode time reaches the protocol's timers

- **The declared turnaround is a measured reply latency** (row 24), not a decode budget. It includes whatever the
  decode took, and the wire caps it at 2.55 s: "the window this Python implementation needs cannot be expressed on the
  wire" (`prd_rust_port.md` §1.2, a 6.5 s responder in 2026-09).
- **The listen ceiling** is `max(bursts) + turnaround_s + listen_guard_s + extra` (`arq/turn.py:1750–1751`); the
  RFC 6298 widening on reply latency (`adaptive_reply`, `turn.py:432–437`) is off by default and not set by the
  station (grep).
- **B4's budget is derived from that same slot**: 0.8 × (turnaround + listen guard) (`srx:2097–2110`). Hypothesis,
  not measured: a slow decode raises the measured p90 that A5 declares, which raises `B`, so the bound loosens on the
  machine that needs it, up to the 2.55 s cap.
- **The frame-driven PRD states a decode budget** of 1.0 s a frame on the bench machines, "Mercury's OFDM
  allowance", logged as `decode_lag_s` (`prd_frame_driven_receiver_2026-11-22.md` §3.3). It is a falsifier bar
  (falsifier 1: median ≤ 1.0 s, p95 ≤ 2.0 s), not a mechanism. Nothing in the receiver schedules against it.
- **Rule R** is the one place the station acts on lateness. It withdraws a reply that would key after the peer's
  ceiling (row 25), Mercury R4's role, measured from the burst end rather than as a decode's age.

### B.4 The measured CPU picture by machine

All are ratios with their operating points. RTF = receive CPU / audio or airtime; below 1 keeps up.

| machine | figure | operating point | class, source |
|---|---|---|---|
| M2 Max (laptop) | PHY 22–97× real time on coherent rungs (rung 15 22×, rung 0 42×, rung 3 92×), 88–235× robust | one `receive_burst`, 8 frames at floor + 3 dB, T/2, one thread | passband-sim, `RESULTS.md` "The real-time envelope" |
| M2 Max | one failed coherent slot 0.5–2.5 s against 26–172 ms a frame that converges | gate 11's lead list | sim, SP-3 PRD §1 |
| M2 Max | `t_symiter` 1.40–1.59e-5 s; one station read 1.6e-5 and ~5.8e-6 s before the fixed calibration | 4 anchor frames, −6/−9/−12 dB@4k | stack-sim, SP-3 PRD §7.1 |
| M2 Max | idle window, frame-driven 3.5–7.6 s CPU; main's span decodes alone 40.6–67.0 s | s241–s251 CONNECT windows, 57–86 s of audio | RF-bench audio replayed, `pi5_first_measurement_2026-11-22.md` step 3 (branch `wsr/pi5-measure`) |
| M2 Max | the detected-ACK search 1.0 s a miss at 3 s, 4.2 s at 12 s; s298 window 9 50.0 → 8.7 s CPU after `79544c4` | deep robust windows | sim on RF-bench dumps, S-span and phase E re-fly records |
| M1 Pro (bench-b) | 1.29× the M2 Max's CPU; a rung-27 burst 3.06–3.25 s against a 3.08 s window | v4 ladder, bench | RF-bench, SP-3 PRD §1 |
| M1 Pro | final decodes over 3 s CPU: main 15 of 415 (worst 27.2 s, mpg5), B3 `own` 3 of 378 (worst 9.0 s, rung 12 × 9 slots, mpp10) | phase C grid, seeds 1–3 | stack-sim, `shape_decode_grid_2026-11-24.md` |
| M1 Pro + M2 Pro (bench Macs) | reply-window decode ≈ 1.05 s median against a 0.5 s slot; resolving decode 0.29 s (M1 Pro) on 2026-10-18 | ≈ 2 s reply windows | RF-bench, `RESULTS.md` |
| Mac mini | one rung-19 robust decode 0.26 s; B4's bound exceeded on 4 of 82 rung-12 final decodes | S-span; B4 grid | sim / stack-sim, S-span record, DECISIONS 2026-11-25 (B4's grid record not in this tree) |
| CM5 (Pi 5) | PHY 7.7× (rung 15) to 73× (rung 5), ≈ 0.5× the M2 Max (0.35× on rung 15) | as the M2 Max envelope, one core pinned, governor `performance` | passband-sim, `pi5_first_measurement_2026-11-22.md` step 2 |
| CM5 | idle windows 0.17–0.28 (frame-driven), main 1.81–2.44 | s241–s251 | RF-bench audio, same record step 3; phase F part 1: 0.287–0.327 on `473c1da` |
| CM5 | in-session median 0.290, max 1.26 (one 80 s window, three robust decodes of undecodable rung-7 frames); 0.351 and max 2.41 before `79544c4` | s298's 19 dumped windows at wall speed | RF-bench audio, `frame_driven_phaseF_cm5_2026-11-25.md` |
| CM5 | Rust over Python: equalizer 2.1–2.5×, min-sum LDPC 2.32× | kernels only, not wired | pi5 record step 4 |
| CM4 (Pi 4) | PHY 2.1× (rung 15) to 14× (rung 11); 3.4–4.6× the CM5's CPU | as the CM5 | passband-sim, pi5 record addendum |
| CM4 | idle windows 0.60–0.99 (6 of 11 over 0.8), coherent detection 20–40 s a window; main 6.2–8.3 | s241–s251 | RF-bench audio, pi5 record addendum; DECISIONS 2026-11-22 |
| CM4 | Rust over Python 2.9–3.5× | kernels | pi5 record addendum |

Two cost laws stand behind these numbers. Decode cost scales with the listen window, not the burst (`prd_rust_port.md`
§1.3: corr(span, slots) +0.716, ≤ 8 slots 1.08 s against > 8 slots 3.46 s, RF-bench 2026-09-13). A failed frame costs
15–40× a converged one (SP-3 §1). The frame-driven receiver removed most of the first law (one decode a frame span).
The second is what B4 and SP-3 target.

### B.5 Where Fractor departs from every incumbent, with the repo's evidence

1. **A frame's decode cost is unbounded above in the deployable.** Each loop has a cap (rows 14, 15), but passes ×
   leads × sweeps multiply, and a burst of failing slots pays all of them. Every incumbent's per-frame worst case is
   fixed (A.7 item 1). Evidence: a 10.4 s final decode on a static path (s285, a 12.1 ms audio slip that the rigid slot
   grid cannot follow, `s285_trace_2026-11-24.md`); 9.0 s on rung 12 × 9 slots (stack-sim); ~36 s projected on a Pi
   at ~4× (B4 PRD §1, an extrapolation).
2. **Decodes without sync, by design.** Expected-frame and shape decodes run ungated, because "under fading no
   preamble threshold separates decodable bursts (CFAR 23.5–25.4) from noise (27.7)"
   (`prd_speculative_decode_bound_2026-11-23.md` §3). The incumbents decode after sync (`prior_art_arq.md:794–797`).
   B3 limits this to the detected ACK, which has no preamble.
3. **Detection and decoding share one thread.** While a decode runs nothing is read or detected (B.1). Evidence: the
   arena overflow (S-span), the starved confirmed frame (row 8), the CM4's detection taking 20–40 s of an idle
   window. Mercury, WSJT-X and ARDOP separate them (A.7 item 4).
4. **Falling behind is absorbed, not dropped.** The capture keeps every sample and the window reads its backlog; the
   arena's overflow is the only cut-off (row 4). Mercury flushes audio "already past every ARQ ack and turnaround
   deadline" (A.2); ARDOP loses it.
5. **The deadline is measured and declared per station, not fixed per mode.** A5 declares a p90 (row 24), so the slot
   follows the implementation's speed up to 2.55 s. ARDOP, Mercury, PACTOR and WSJT-X fix it per mode. VARA's "automatic
   timing adjustment" is the nearest incumbent, and its mechanism is unpublished.
6. **The budget's unit is a calibrated proxy.** B4 converts seconds to symbol-iterations through one `t_symiter`
   measured on the anchor; no incumbent measures CPU at all. DECISIONS 2026-11-25 attributes the fired bound to that
   calibration on rung 12. Hypothesis for the mechanism: a 16-QAM rung-12 symbol-iteration costs more CPU than a
   BPSK anchor one (more taps, a larger demap), and the uncharged work in a decode (acquisition, equalizer set-up)
   scales with slots rather than iterations.
7. **Rule R defers late replies, as Mercury's R4 does,** but it runs at the station level from a stamped burst end
   (row 25). Windows where `turn_timing.burst_end` is unstamped fall back to the decoded end (`st:2461–2464`); the B4
   PRD records 50–62 such windows in 378–415 (§1). Whether R saw the B3 grid's mpp10 overlap and the s285 overlap,
   and why it kept those replies, is not traced in the records read (open).

### B.6 Overlaps and conflicts between the bounds

1. **One quantity, six units.** The CPU spent before a reply is bounded in wall seconds (row 5, detection only), symbol-
   iterations (row 11, the final decode only), decode counts (rows 7, 10), slots (rows 16, 18), leads and probe slots
   (row 15), lag seconds (row 21) and audio seconds (row 4). No ledger adds them. Row 5's share counts detect passes
   only (`srx:1320–1330`), so decodes in the same window can take the time it leaves.
2. **A bound removed another bound's backstop, twice.**
   - B3 removed the control-frame shape decodes, so robust control frames the crawl detector misses near the floor
     waited for a later decode: heard 20–31 s after they were decodable (s300, s301; main shares the class, shorter).
     This is phase E's defect 2 (`frame_driven_phaseE_refly_2026-11-25.md`), with its fix in B5's draft PRD.
   - B3 also removed the peer's backstop. It stopped A's silent windows from overrunning by 7–10 s, and that overrun
     had been covering B's slow final decode, so the reply met A's resend (mpp10 s1, 1.38–1.54 s overlap,
     `shape_decode_grid_2026-11-24.md`). One station's bound exposed the other's unbounded stage.
3. **B4's floor and its unit pull apart.** The floor is one full frame of the plan's largest coherent rung, in
   symbol-iterations (`srx:2106–2125`). The seconds behind those units come from the anchor's `t_symiter`. So the floor
   that guarantees "a single frame always decodes in full" is a different CPU time on each rung, and the 0.2 s
   tolerance in B4's falsifier 1 is read in CPU seconds.
4. **SP-3's speculative half and B3 cover the same decodes by different means.** SP-3 priced them in CPU seconds
   (unmerged, F5 fired on its 3 s overrun bar). B3 removes most of them structurally. B4 ported only SP-3's final half.
   BACKLOG 4c lists "SP-3" among the bounds to retire; in this tree that is `modem/decode_budget.py` and its charges
   (rows 11–12). The rest exists only on `sp3/turbo-budget`.
5. **Three mechanisms dedupe the same detected-ACK work.** The width (row 21) sets the cost per call, the cache
   (S-span) removes identical calls, and the resume (`79544c4`) removes overlapping ones. Each was a separate defect
   at a different call pattern (main's repeated `receive`, then B3's per-shape calls).
6. **The slot is both measured and policed.** The station's stance is "THE SLOT IS THE BUDGET ... it never widens a
   window to accommodate slow code" (`st:2413–2421`), while A5 widens the declared slot to the measured p90 (row 24).
   B4 then sizes its budget from that widened slot (B.3).
7. **The anchor cap and gate 11 bound the same failure in different places.** The cap stops silent anchor slots in
   control and idle windows (row 18). `_LeadProof` defers alternate leads until a slot proves the rung (row 15).
   B4 would bound both from above. Only the cap is rung-specific.
8. **The detect budget is wall time; the rest is thread CPU.** Row 5 prices with `perf_counter`, B4 and the
   instruments with `thread_time`/`process_time` (`srx:2152`, `st:690–692`). On a loaded machine (the laptop
   under the owner's load, `shape_decode_grid_2026-11-24.md`) the two diverge.

### B.7 What was not read, and open questions for the design step

- Not read: VARA's manual beyond the spec items in `prior_art_arq.md`; TS 38.214's tables (only patent quotes);
  LTE, DVB-S2 and GNU Radio sources; WSJT-X upstream (a mirror was read; FST4 time checks beyond depth, and the
  `jt9` side of `to_jt9`'s bail-out, unread); FreeDV's application-level overrun handling; ARDOP's Windows sound
  path and `StopCapture` call sites (as in `prior_art_arq.md:833–836`).
- Not read in the repo: `sp3_turbo_budget_2026-11-13.md` beyond the figures the PRD and CLAUDE.md quote;
  `rx_frame_driven_audit_2026-11-22.md` (58 rows; it may hold mechanisms row 9 summarises); the B4 Mac mini grid
  record (cited from DECISIONS only); `scripts/stacksim/` late-block validity, an instrument and not a station
  mechanism (`scripts/stacksim/run.py:199`).
- Open, for the design: who would own a deadline (the poll loop, a decode thread, or a separate process, A.7 item 4);
  whether a deadline is a mode constant (the incumbents) or a declared measurement (A5); whether lateness is handled
  by bounding the decode (B4), refusing late answers (R, Mercury R4), dropping stale audio (Mercury), or all three;
  and which unit a single ledger would keep (B.6 item 1). These are questions, not recommendations.
