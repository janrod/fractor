# stack-sim gains Watterson fading (2026-11-13)

Dated record; not edited after the fact. An instrument, not gated: step 4 of the stack-sim plan
([PRD](../reference/prd_stack_sim_2026-11-08.md) §6), built the night of 2026-11-13 (owner: "test extensively").
Branch `stacksim/fading` (`58c11cd`).

## What was built

- **`stacksim/fading.py`** fades each directed path (A to B, B to A) with its own continuous Watterson
  realisation, a `channel_sim` CCIR profile.
  - The fade advances every 10 ms block whether or not anyone is keyed, so it runs in real time as a path does.
  - The tap gains are `channel_sim.watterson`'s reader with its spline cached per buffer; the values are
    identical (pinned).
  - The analytic signal comes from a Kaiser-windowed ideal Hilbert FIR (511 taps) whose state is carried across
    blocks. Offline, `hilbert()` runs over a whole record; on 10 ms blocks it would leave an edge in each block.
  - The path adds the FIR's 5.3 ms group delay to every key-down equally.
- **Mean power is preserved,** so the schedule's SNR@4k is a faded key-down's mean.
- **The fade has its own random stream,** so turning fading on leaves the noise realisation unchanged (pinned).
- **The switches** are `--fading`, `--fading-ab` and `--fading-ba` on the medium and on `run.py`. Off by default;
  the summary records them.
- **Cost:** 0.08–0.09 ms per path per block on the M2 Max, under 1% of the block.

## Two defects caught by the tests before any run

- **The first FIR, `scipy.signal.remez(type="hilbert")`, has the opposite sign to `hilbert()`.** Uncorrected, the
  "analytic" signal was its conjugate. The conjugate has the same envelope, so the flat-envelope test passed while
  every multipath phase was mirrored. The two-ray test caught it; a sign test now pins it.
- **`remez` failed to converge at a robust rung's 4 kHz** with fixed transition bands. The windowed ideal response
  has no iterative design.

## Known-good input (`sim`)

Frames go through the streamed path in 480-sample blocks, starting at a random point of the path's fade. The
reference is the offline `make_profile` channel with the same seed, CFO (`run_surface_through_chain.CFO_HZ`) and
noise. The decoder is the station's `RungLink` (T/2).

| rung | profile | SNR@4k | frames | FER offline | FER streamed |
|---|---|---|---|---|---|
| 3 | moderate | +1.0 | 40 | 0.150 | 0.150 |
| 13 | moderate | +3.4 | 40 | 0.125 | 0.075 |
| 3 | flutter | +6.0 | 40 | 0.000 | 0.000 |
| 7 | poor | −13.0 | 24 | 0.833 | 0.667 |
| 7 | poor | −14.5 | 24 | 1.000 | 1.000 |

Every pair agrees within sampling error (±0.05–0.10 at these counts).

## End to end (`stack-sim`, one machine)

The bench-b ran the medium and both stations, on `moderate` both ways at static +6 dB@4k with 3 kB, seed 1.
- **Delivered:** bit-exact in 236.6 s, with zero late blocks and zero underruns.
- **Collisions:** one, 0.06 s, at t = 29 s.
- **Estimates:** the stations' SNR estimates now move with the fade (error std 1.5–1.9 dB against the schedule).
  One burst read +9.1 dB on a +6 dB schedule, an up-fade.

## Reproduce

`fade_valid.py RUNG PROFILE SNR N` (scratch); `python scripts/stacksim/run.py --snr 6 --fading moderate
--payload-bytes 3000`.

## A clock stall on `flutter`, fixed (2026-11-13 night)

The campaign's `flutter` +6 dB cell, seed 1, logged 6 late blocks: one 0.1 s stall at t = 17 s, caught up within six
blocks. The medium built each path's fade lazily, inside its real-time clock loop, once both stations had connected.
- **Construction:** on `flutter` (10 Hz) a tap's synthesis takes 12.9 ms and its first spline 17.8 ms; two taps on
  two paths come to about 0.12 s.
- **Later extensions:** each one rebuilt the spline over the whole low-rate buffer, which grew by one span (600 s) at
  every extension, so the stall would have grown with the session's length.
- **`good`, `moderate` and `poor` cost 0.4–1.8 ms,** so no other cell stalled.

**Fixed on `main`:**
- the fades are built and warmed when the medium starts;
- each tap's spline covers a local window around its cursor, and its values still agree with the whole-buffer spline
  to 1e-12 (pinned);
- each extension drops the part of the buffer already read.

On `flutter` a 60 s run with an extension every 5 s keeps the buffer within 3× its first size, and no block costs
more than 10 ms (pinned).

## Listen-before-talk muted a station after its own lost CONNECT (defect, fixed 2026-11-14)

On `moderate`, the −13 dB fade cell, seed 2, nothing was delivered, the run hit its 2100 s cap, and there were 2
key-downs in all.
- **The lost CONNECT.** A's opening 2 s CONNECT fell in a fade, so B never heard it.
- **The deferred retries.** A engaged robust establishment and then keyed nothing for 100 s. Six listen windows
  followed, each one ending in a listen-before-talk deferral of the CONNECT retry, and then the session gave up.
- **The poisoned floor.** A's first window after its CONNECT held 2.6 s of exact zeros, the audio it had received
  while keyed. The medium sends a keyed station zeros, as a rig mutes its receiver. The busy detector seeded its floor
  there at −300 dB. Every later window of plain band noise then read BUSY, frozen until the 180 s re-baseline.
- **Reproduced offline:** 2 s of zeros, or 2.6 s at −60 dB, then noise, gives BUSY on every following window.
- **Why AWGN never showed it.** No AWGN stack-sim run had lost an opening CONNECT, so the LBT retry path had never
  run there.
- **It applies to a real rig too.** A rig's muted receiver behaves the same way, so the defect is not stack-sim only.

**Fixed on `main`** (`modem/channel_busy.py`). A poll more than 25 dB below its window's median, or digital silence,
is dropped as our own muted receiver. One update is one listen window, so its median is the band. Such a poll neither
seeds nor moves the floor and does not count toward warm-up.
- **The case above:** the floor now lands on the band at −16.2 dB, with no BUSY.
- **A neighbour keying afterwards is still detected** (pinned).
- **Blast radius:** 1643 passed, 8 xfailed.
- **Re-run:** the cell repeats on the fixed tree.

## A burst behind the peer's ID ended early on a fade dip (defect, fixed 2026-11-14)

On `moderate`, the −13 dB fade cell, seed 1, there was one collision, of 3.75 s, at t = 1243 s on the recovered path.
- **The key-down.** A keyed its periodic CW ID in front of a 5-frame rung-13 burst, all in one key-down, as the station
  does when its 600 s interval runs out: 20.49 s, against 14.66 s for the same burst without the ID.
- **The early end.** B resolved the window on the burst's announced end at 1243.0 and replied, while A kept keying
  to 1250.2.
- **Why.** The announced end is measured from the carrier-up instant, which here was the ID's start, plus the
  burst's airtime, so it fell one ID (5.8 s) early. It fires only with the carrier down. On AWGN the carrier stays
  up to the real end, which hides the error; on fading a dip drops the carrier.
- **What the receiver already had.** Its ceiling hook (`peer_id_ceiling_extension`) knows a window that opened on the
  peer's ID, but only the silent ceiling consulted it.

**Fixed on `main`.** The announced end now asks the same hook once, the first time it would fire, and moves out by
the ID when the window opened on one.
- **Test** (`arq/tests/test_announced_end_after_id.py`): the station's own `[ID][gap][burst]` (rendered CW at the
  carrier, excised as the station does) with a mid-burst dip. With the hook, all three frames are heard and the window
  ends at the burst's end; without it, the window stops more than a second inside the burst.
- **Blast radius:** 1645 passed, 13 xfailed.

## The campaign: `main`'s shipped defaults on fading paths (`stack-sim`, 2026-11-13 22:36 – 2026-11-14 00:15)

Laptop A, bench-b medium, Mac Mini B, all on `55df033` (main with fading), two lanes, seeds 1 and 2, cap 2100 s.
Two `good` +20 dB cells were void: the laptop worktree had no `.env`, A's antenna interlock refused to key, and the
peer idled to the cap; the runner now ends such a run at once (`495814e`). They re-run on `6a7bee9`.

| cell | path | payload | seed 1: span, bps | seed 2: span, bps | longest overlap s1 / s2 | notes |
|---|---|---|---|---|---|---|
| `good` +12 | both ways | 20 kB | 111.9 s, 1430 | 142.2 s, 1125 | 0.35 / 0.03 s | |
| `moderate` +6 | both ways | 20 kB | 309.9 s, 516 | 156.9 s, 1020 | 0.24 / 0.23 s | s1 rode a deep fade down to rungs 10 and 7 |
| `moderate` 0 | both ways | 10 kB | 391.0 s, 205 | 335.1 s, 239 | 0.15 / 0.19 s | |
| `moderate` −6 | both ways | 5 kB | 996.3 s, 40 | 909.2 s, 44 | 0.19 / 0.12 s | s1: 29 one-block rung-9 turns (BACKLOG 2k); s2: four rung-8 trains unheard at 2.7 dB below rung 8's floor, ~100 s each |
| `poor` −10 | both ways | 3 kB | 910.0 s, 26 | 657.6 s, 37 | 0.05 / 0.01 s | s1: two rung-7 trains unheard |
| `flutter` +6 | both ways | 10 kB | 129.7 s, 617 | 118.6 s, 675 | 0.11 / 0.30 s | 6 / 3 late blocks: the medium's clock stall, fixed |
| −13 dB fade on `moderate` | both ways | 20 kB | 1467.8 s, 109 | **not delivered** (capped) | 3.75 s / — | s1: the ID-led burst, fixed; s2: listen-before-talk, fixed |
| New Zealand trace on `moderate` | both ways | 20 kB | 309.6 s, 517 | 179.9 s, 890 | 0.23 / 0.34 s | |

Fourteen of sixteen cells delivered bit-exact on the first pass. Neither failure was the path: one was a station
defect (listen-before-talk) and one a medium defect (the clock stall). The medium had no late blocks outside the
`flutter` cells.
- **Estimates track the fade.** The stations' SNR estimate errors run std 0.4–3.2 dB against the schedule's mean,
  where AWGN reads under 1 dB. The selector over-rated a burst 1–5 times in the deep cells.
- **Whole trains are lost near a robust floor.** The two deep failures to progress were not acknowledgements: the peer
  never heard the train at all, and each loss cost the sender a full ceiling window of 90–110 s. That is the cost the
  train price (BACKLOG 2k) must carry.

Re-runs (both on `6a7bee9`): the `good` +20 dB pair, and the −13 dB fade seed 2 after the listen-before-talk fix.

**Re-runs on `6a7bee9`, 2026-11-14 02:23–02:43:**
- **`good` +20 dB, 20 kB:** 97.0 s (1650 bps) and 102.8 s (1556 bps), bit-exact, zero late blocks.
- **The −13 dB fade, seed 2:** delivered bit-exact in 1001.8 s. Its opening CONNECT got through this time, so the run
  did not exercise the listen-before-talk retry path. A forced check (the first 10 s of A to B at −30 dB) is queued,
  on the fixed tree and on the old one as a control.
- **Collisions:** its one 4.61 s collision, at t = 580 s inside the fade, is the deaf-end class. A's silent window
  overran 39 s and B's 16 s, and B's recovery landed 4.7 s into A's train (rule 4/5, the owner's).

All sixteen cells now deliver bit-exact.

**Correction, 2026-11-14 04:00, on the listen-before-talk entry above.**
- **The trigger was my own load, not fading.** In the −13 dB fade cell, seed 2, the medium logged 50 transmit
  underruns on A between 18.7 and 19.5 s, inside A's opening CONNECT. A's audio stream stalled while the laptop also
  ran a protosim sweep (TP1) and a blast radius.
  - The CONNECT went out with silence inside it, which is why B never heard it.
  - The medium kept A keyed until 20.42 s, after A's window had opened (19.53 s): that is the 2.6 s muted stretch.
- **The run is not valid `stack-sim` evidence.** The protocol requires zero underruns.
- **The defect stands, and the fix stays.** A muted stretch seeds the floor at −300 dB and mutes the station.
- **"A rig's muted receiver behaves the same way" was too strong.** A station's window opens after its key-up, and its
  lookback never reaches back before our own key-down. Muted audio reaches the detector only through a PTT-release lag
  or a stalled stream, and only a stretch past the detector's 1 s warm-up poisons it.
- **The forced lost-CONNECT check does not reproduce the fault:** the first 40 s of A to B at −30 dB, on the old tree
  and the fixed one. Both retried their CONNECT on the robust rung after 12.4 and 9.4 s, and both delivered (295 s,
  299 s). Their first windows held 0.1 s of zeros, under the warm-up.
- **The fix is pinned by its unit test only.**
