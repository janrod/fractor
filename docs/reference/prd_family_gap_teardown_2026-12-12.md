# A report from one family pricing the other, and a responder's wait after an unheard teardown (BACKLOG 2ag)

Status: merged 2026-12-13 as variant L (owner, from options, after FG1-FG4 held; `build/2ag-l` `5e931772`):
A1 for a limp peer only, B1 and B2. FG5 flown ([record](../bench_results/fg5_family_gap_2026-12-13.md)). C fired FG2
(the 6.63 dB offset) and K fired FG3 (a calibrated crossing at 5 dB, IC-7300 WGN -2 dB 0.797x); the campaign
([record](../bench_results/fg_family_gap_campaign_2026-12-13.md)). A calibrated peer's gap is BACKLOG 2ah.

## 1. What is measured

**Where it showed.** In A13's L2 campaign (`stack-sim --drive keyed`, [record](../bench_results/a13_l2_2026-12-11.md)
addendum), the responder outlived its initiator by more than 500 s in 26 of 186 runs, all in the FTX-1F class, none in
the IC-7300 class (0 of 84). Six of the 26 never delivered (six of L2's 13 validity failures): their call never opened,
the same mechanism at the session's start (below). The other 20 delivered the whole message, and in every one the initiator keyed its DISCONNECTs on rung 3 and
the responder heard none. Each responder then listened silently for 1301 to 3045 s after its last decode, a median of
3044 s. Data: `~/fractor-bench-data/2026-12-11_l2/` on the bench-b (`f[DT]/<cell>/{A,B}.jsonl`).

**The trace (WGN 0 s1, arm D).** The medium ran at −1.25 dB@4k. B read every one of A's robust frames (rungs 7, 8,
9) at +5.16 to +5.42 dB, and it decoded none of A's coherent frames in the whole session: rung 10 and 13 DATA, then three
rung-3 DISCONNECTs at 1271, 1297 and 1328 s. A decoded nothing coherent from B either: the two "rung 3" frames A heard
were B's 12.7 s detected ACKs. B's last decode came at 1260.7 s. It then listened in five silent windows, 192 s three
times and then 1184 s twice, and gave up by the hold at 4305 s.

**The opening (MPG 5 s1, arm D; the six non-deliveries alike).** B read A's robust CONNECT at +7.17 dB, above
`ANSWER_COHERENT_ABOVE_DB` (+6.0, 4b's strong-path improvement: answer a strong robust call on the coherent anchor),
and answered with a 1.99 s rung-3 CONNECT_ACK. A heard none of four such answers, to CONNECTs read at +7.2 to +11.9 dB,
and its call ended unopened. B's robust KEEPALIVEs came after A had stopped listening.

**The mechanism, part A: the families key at different powers, and the report does not say which it measured.**
The station applies a calibrated or limp-mode peak to the coherent family only. FSK keys at its natural drive, capped at
0.45 (`station_v0_03.py`, the TRANSMIT DRIVE block: `coherent_peak` / `DRIVE_SAFE_PEAK`, "FSK is clean natural"). Mean
keyed power at 48 kHz (`~/fractor-bench-data/2026-12-12_2ag/gap_at_cap.py`, `sim`):

| | coherent (rung 3) | robust (rung 8) | gap |
|---|---|---|---|
| natural drive | −16.56 dB | −9.92 dB | 6.6 dB (`DACK_ROBUST_GAP_DB` 6.63) |
| coherent at the 0.066 peak, FSK natural (limp mode; L2's FTX-1F class) | −30.15 dB | −9.92 dB | 20.2 dB |
| both scaled to a 0.066 peak (no station does this) | −30.15 dB | −29.65 dB | 0.5 dB |

The receiver reports one SNR, measured on whatever frame decoded, and prices both the coherent control tier
(`control_tier`, line +1.0 dB) and coherent data rungs on it. On a robust reading of +5.35 dB it commanded the coherent
tier, and A's coherent frames arrived near −15 dB. The 6.6 dB natural gap alone did not do it in this sim (the IC-7300
class, 0 of 84). The cap's 20 dB did.

**How much of that is the simulator.** stack-sim's medium is linear, so it charges the cap's whole audio drop. A real
rig's ALC compresses the natural-drive FSK, and the bench's own logs say by how much (`RF-bench`, December sessions,
read by FG5's instrument below, 2026-12-12 night). The IC-7300 reading the FTX-1F (coherent at its table's cap, FSK
natural) sees robust over coherent by a median +4.21 dB (IQR +3.66 to +5.02, 25 pairs), C-ref's 4.2 dB again. The
FTX-1F reading the IC-7300 (both families natural) sees −1.28 dB (IQR −4.43 to +1.26, 35 pairs). So at a calibrated
or natural drive the real gap sits inside C-ref's 5 dB margin, and L2's FTX-1F class (a 0.066 table) is the linear
medium's case, not the bench's. Limp mode moves the coherent peak 10.4 dB below the FTX-1F's table (0.22 at 10 W,
[A13 bench](../bench_results/a13_bench_2026-12-11.md)) and 13.6 dB below the IC-7300's natural peak. If the rigs pass
that drop linearly, the limp-mode gap is about 15 dB (FTX-1F) and 12 dB (IC-7300), a hypothesis: no limp-mode session
has been flown. That is wide enough to unhear 4b's coherent answer to any robust call read between +6 and about
+14 dB. Limp mode is what the console's station runs on any uncalibrated band, since a drive table with no entry for
the band keys `DRIVE_SAFE_PEAK` and nothing ramps at runtime (`station_v0_03.py`; [L4](../bench_results/bench_evening_2026-12-12.md)).
So a new user's first sessions are the case.

**The mechanism, part B: the responder's wait.** A responder that only answers gives up when `max(fade_hold_s,
no_progress_s) + _recovery_listen()` has passed since its last progress (`TurnSession._on_timeout`, the
`_owns_silence` branch): 900 s plus one recovery window, so that it outlives the keying end's hold. The check runs only
when a window ends, and the recovery window is 1.75× the peer's burst as the S2 mirror walks it deeper: 1184 s here. The
limit therefore read 2084 s and was checked at 3096 s (1836 s, not yet) and at 4296 s. A responder holding a complete,
acknowledged message with nothing to send is deaf to new calls for about 51 minutes.

## 2. What the incumbents do

- **Part A.** No incumbent has two waveform families at different keyed powers under one report. PACTOR measures on the
  speed level it is on and steps one level at a time, so a step is always a one-level probe. Mercury's control mode sits
  below its data entry and never moves. ARDOP's control frames are its 4FSK set, always. VARA is not documented
  (`prior_art_arq.md`, `prior_art_rate_control_2026-11-25.md` A.4). Fractor already copies the probe once: C-ref prices a
  session's first cross-family command at the reading minus `START_MARGIN_DB` (5 dB) and commands one frame.
- **Part B.** ARDOP's IRS ends 120 s after its last progress (`ARQTimeout`), and the DISC sender repeats until END or
  that timeout, then lingers to re-answer a duplicate DISC. Mercury ends at 180 s of no forward progress. PACTOR ends at
  `MAXErr` cycles, about 88 s (`prior_art_arq.md`, "What the give-up budget counts", "The lost-final-ACK problem").

## 3. Options

**Part A.**
- **A1 (recommended): measure across a family crossing before trusting it.** That is PACTOR's step and C-ref's rule,
  generalised. When the receiver's newest reading came from the other family's frames, it prices the crossing at the
  reading minus a family offset. It commands the coherent control tier only after a coherent frame of that direction
  has decoded since the last crossing. The offset is `DACK_ROBUST_GAP_DB` (6.63) where the peer's CONNECT bit 3 says it
  keys a calibrated drive. Where the peer is in limp mode (bit 3 clear), the offset is unknown, so control stays robust
  and a coherent data rung is a one-frame probe until a coherent decode sets the reading.
  The answer to a call is the same crossing on the answering end's own drive, which it knows. 4b's coherent answer
  stands only where the answerer keys its coherent family at a calibrated or natural drive; in limp mode it answers on
  the call's geometry (Mercury's rule, the baseline 4b improved on).
- **A2: report per family.** Each end keeps a reading per family and the command names the one it used. This is the
  thorough form, but it is a wire change on a frozen v9.
- **A3: key both families at one peak.** This removes the gap at the source, but it costs limp-mode FSK 19.7 dB of drive
  (rejected).

**Part B.**
- **B1 (recommended): the bound the code states is the bound kept.** A silent window's listen is cut at the remaining
  give-up budget, so the responder ends at 900 s plus the margin, not one 1184 s window later. This is closest to a
  defect fix, but it changes a station behaviour, so it is gated with the rest.
- **B2 (recommended with B1): a delivered responder's link timeout.** A responder whose message is complete and
  acknowledged, with nothing queued, uses `no_progress_s` (180 s, Mercury) plus the peer's teardown governor's span
  (`disconnect_retries` + 1 windows) in place of the 900 s hold. The cost is ARDOP's trade. If the final ACK was lost and
  the path stays dark for minutes, the initiator retransmits into a responder that has left, then reports a give-up on a
  delivered message. The LINGER state already answers a duplicate DISCONNECT inside its window.
- **B3: B1 alone** (51 → about 35 minutes in the traced runs: 900 s plus one 1184 s window, now checked when it runs out).

## 4. Cost side

A1 can only make the coherent tier rarer on a robust-family reading. A session that opens robust and could have flown
coherent control spends one robust control frame (rung 7, 6.5 s) before a coherent decode re-arms the tier. No wire
change; both ends compute the rule from bits they already have (CONNECT bit 3, the decoded family). A2 is a wire change.
B2 is a station behaviour change on the answering end only.

## 5. Falsifiers (registered 2026-12-12 night, before any build or run)

Lockstep stack-sim on the mini or the bench-b, one machine and one `.env` per pair, `main` against the candidate.

- **FG1 (the case).** L2's grid in a limp class (`--drive keyed`, no stored table, so the safe peak 0.066 and bit 3
  clear), seeds 1-3, the cells where L2's 26 runs occurred (WGN −2, 0, 10; MPG 5, 10; MPM 10; MPP 10). L2's own FTX-1F
  class (a 0.066 table, bit 3 set) is run and reported beside it, not barred: the linear medium gives it limp mode's
  20 dB, where a real FTX-1F at its table answered 8 of 8 first calls on the bench
  ([2026-12-05 night](../bench_results/night_bench_2026-12-05.md)), and A1 leaves a calibrated peer to C-ref's margin. It fires if any delivered run's responder
  outlives its initiator by more than 400 s, if fewer runs deliver than on `main`, or if any call ends unopened after
  four unheard coherent answers.
- **FG2 (no cost where nothing crosses).** Phase C at normalised drive, 33 cell-seeds. It fires if the goodput geomean is
  below 0.99× `main` or any cell is below 0.97×. A run with no family crossing must decide identically to `main`.
- **FG3 (the IC-7300 class).** L2's IC-7300 class, same cells. It fires on any cell below 0.97× or any lost delivery.
- **FG4 (B2's price).** Phase C's fading cells at normalised drive. It fires if the initiator's "gave up with the
  message delivered" count exceeds `main`'s by more than one in 33.
- **FG5 (the real gap, bench, the owner's).** One limp-mode session each way at a strong level (`setA`). The receiver
  logs its robust and coherent readings of the same peer within one minute, and their difference sizes the radiated
  gap. This is a measurement, not a pass bar. Above 6.63 dB, A1's limp-mode rule is needed on air. The instrument is
  `~/fractor-bench-data/2026-12-12_2ag/family_gap.py`, checked on a known input: on L2's IC-7300 class (natural drive)
  it reads a median +6.64 dB over 71 pairs against the keyed 6.63. On the FTX-1F class it reads +14.5 dB over 63 pairs,
  low against the keyed 20.2 because only coherent frames that decoded can pair.

## 6. What the owner decides

1. A1 (recommended), A2 or neither.
2. B1 and B2 (recommended), B1 alone, or neither.
3. Whether FG5 flies before the build or with it.

## 7. As built and measured (2026-12-13)

**FG5** (`RF-bench`, [record](../bench_results/fg5_family_gap_2026-12-13.md)). The FTX-1F's limp gap reads +10.88,
+11.85 and +12.00 dB at the IC-7300, against +5.55 and +4.56 dB at its calibrated drive. That is above 6.63 dB, so A1's
limp rule is needed on air. The IC-7300's direction reads through a receive chain that failed its linearity check, so
it is reported, not read.

**The build** (`ed44861d`, arm C). A1, B1 and B2 as in §3, with three choices made in the build:
- A calibrated peer's control tier is priced at the offset, not held for a coherent decode. A direction whose control
  is commanded robust sends no coherent frame that could re-arm it.
- A limp station also does not call coherent first from the peer memory: the memory read the peer's coherent frames,
  not its own.
- B2's teardown span is `disconnect_retries` + 1 windows. Each window is the peer's frame priced by `_listen_for(1)`
  plus our own frame, one turnaround and one guard.

**FG2 fired on C** (lockstep phase C on the mini, 33 pairs). The geomean was 0.9705; WGN 10 read 0.948, MPG 10 0.952,
MPP 10 0.960 and MPM 10 0.794. Every loss traced to the session's first command:
- `main`'s C-ref priced the opening's one-frame probe at the reading minus 5 dB; C priced it at minus 6.63 dB.
- So C flew rung 10 (3.4 s) where `main` flew rung 3 (2.0 s), in either direction. That is 1.4 s on a 23–50 s session.
- The fading timelines moved with that shift. On MPM 10 seed 1 a KEEPALIVE landed in a fade, and the burst went again
  17 s later.

FG4 held at 0 against 0.

**Variant K** (`cb715c60`). The calibrated crossing is priced at C-ref's `START_MARGIN_DB` (5 dB), which FG5's
calibrated gap (+4.6 to +5.6 dB) fits; everything else is C. It was registered in the campaign header before any K run
(`~/fractor-bench-data/2026-12-13_fg/fg.zsh`).
- FG2' holds: geomean 1.0027, lowest cell MPG 5 at 0.989, 31 of 33 runs identical to `main`.
- MPG 5 seed 3 (0.954) is A1's tier rule: a robust read of +2.66 dB priced at −2.34 commanded robust control. Three
  KEEPALIVEs flew rung 7 at 4.2 s where `main` flew rung 3 at 2.0 s. At normalised drive the true gap is 0.5 dB.
- FG4 holds at 0 against 0.

**FG1 and FG3** run on K (limp on the bench-b; IC-7300 and FTX-1F classes on the mini). C's runs there stopped once
FG2 fired; those done are reported.

**K fires FG3; variant L holds FG1-FG4** ([record](../bench_results/fg_family_gap_campaign_2026-12-13.md)). On the
IC-7300 class K reads WGN -2 dB at 0.797x on all three seeds: the robust reading (+3.35 dB at a true -3.25) commands
rung 3 on `main`, which delivers 9 of 9, and rung 10 on K. Variant L (`5e931772`, registered before its first run)
prices a calibrated peer's crossing as `main` does and keeps the offset, robust control and the probe for a limp peer.
- FG1 holds (read on K's limp runs; L matched K exactly on both check runs): 21 of 21 delivered against 17 of 21,
  outlive 109-118 s against up to 2948 s, no unopened call; goodput 0.81-5.25x per cell (the probe costs the static ones).
- FG2 holds (1.0000, every cell 1.000x), FG3 holds (every IC-7300 cell 1.000x), FG4 0 against 0.
- The FTX-1F class: L 1.000x, outlive ~540 s against ~2938 s; K was 1.16-2.18x on five of seven cells, the gain left
  to BACKLOG 2ah (a per-peer gap measured across crossings, with rung 3's row re-priced).
