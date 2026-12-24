# The CM5 (Pi 5) as the responding station in stack-sim, against the bench-b (2026-12-07)

Dated record; not edited after the fact. Evidence class `stack-sim`: the deployable stations in real time over the
medium, the responder (B, the data receiver) on the CM5 against the same responder on the bench-b. BACKLOG 4c, R-env
and 8b; G4. Owner 2026-12-07: "run a couple of sessions with pi5 over stack sim to get a deeper understanding of the
performance". The registration (`~/fractor-bench-data/pi5/stacksim_2026-12-07/header.txt`) was written at 08:53 JST
before any grid run and amended twice, each before the run it names; the drivers, the scorer (`score.py`, every figure
below) and the runs are in the same folder.

**Set-up.** Master, medium and initiator A on the bench-b (M1 Pro, on mains), tree `f4a0cc08` both ends, deployable
defaults, seed 1. Arm P: B on the CM5 (Debian 12, Python 3.11.2, governor `ondemand` as deployed, never throttled, 38–41
°C, the clock never below 1.5 GHz), over the home LAN with `--no-b-tunnel`. Arm L, the control: B on the bench-b, the
established all-local configuration. Four cells, P and L interleaved: `wgn20` and `mpm15` (`--fading moderate`) 10 kB,
`wgn0` 10 kB, `wgnm15` (−15 dB@4k) 3 kB. Bars: F-P1 a P run not bit-exact where L delivered; F-P2 P goodput to delivery
below 0.90x L; F-P3 B's median reply gap (A's key-up to B's key-down, the medium's log) more than 0.5 s above L's, or a
P collision over 0.5 s that L lacks. One seed a cell: a fire is traced, not read as a verdict.

## An instrument defect first: the responder was not listening when it was called

Pass 1 read `wgn20` at P/L 0.40 (922 against 2317 bps). The CM5 never answered the initiator's first short CONNECT:
its station joined the medium 31.7 s after the run began, the bench-b's 12.2 s, and the runner gave B a fixed 3 s head
start, so A's first call (18.9–23.5 s) keyed before B listened and every P run paid the 30 s robust re-call. From the
first DATA to the DISCONNECT the two arms took 32 and 30 s. On air a station listens long before it is called, so this
was the harness. Fixed: `scripts/stacksim/run.py` holds A until the medium logs B's connect (`_await_connect`, with a
test); the station code is unchanged. Pass 2 re-ran every cell. Two P runs of pass 2 also crashed in the runner (the
ssh and scp to the CM5 timed out); they were moved aside and re-run in their slots after the bench-b's ssh to the CM5
moved onto one shared connection.

## Pass 2

| cell | P bps to delivery | L bps | P / L | B reply gap median P / L (s) | B worst resolve P / L (s) | B costliest window CPU P / L (s) | F-P1 | F-P2 | F-P3 |
|---|---|---|---|---|---|---|---|---|---|
| wgn20, 10 kB | 2292.1 | 2315.1 | 0.99 | 0.51 / 0.11 | 0.26 / 0.32 | 1.67 / 0.49 | holds | holds | holds |
| mpm15, 10 kB | 1699.6 | 2178.2 | **0.78** | 1.51 / 0.31 | 4.00 / 0.25 | 2.83 / 0.66 | holds | **fires** | **fires** |
| wgn0, 10 kB | 310.1 | 443.5 | **0.70** | 0.63 / 0.10 | 4.15 / 0.26 | 0.67 / 0.23 | holds | **fires** | **fires** |
| wgnm15, 3 kB | 14.7 | 15.4 | 0.955 | 1.44 / 0.63 | 0.37 / 0.36 | 1.97 / 0.62 | holds | holds | **fires** |

Every run delivered bit-exact and valid (no late block, no underrun), except the first `wgnm15` P run, void on one late
block (0.05 s at 1580 s) and re-run as registered; read for its trace only: 15.0 bps against 15.4, B's reply gap
median 1.53 s against 0.63. The re-run appended to the void run's responder log and inbox on the CM5 (the remote path is
the run's name); its windows are scored from its own start event and its own delivery checked against the payload
(bit-exact). The control is reproducible: pass 1's `wgn20` L delivered at 2316.6 bps, pass 2's at 2315.1.

## Traced

**`wgn0` and `mpm15`: the detected-first decode at a shorter rung's end, live.** In both, the first DATA came on a
rung longer than the anchor (rung 10 at 0 dB, rung 13 at 15 dB). B confirmed the preamble and decoded at rung 3's
candidate frame end (2.46 s, 2.33 s) while the longer frame still keyed; that decode could not pass and ran its full
budget on the CM5; the frame was then heard at its own end (3.83 s, 3.70 s) but the window resolved 4.1 s and 4.0 s after
the burst (7.2 and 6.6 s of receive CPU on 8.4 and 8.0 s windows). On the bench-b the same doomed decode finishes
inside the frame and the window resolves at once. This is the mechanism `cm5_realtime_budget_2026-12-07.md` traced on
replayed audio, now in a session:
- At 0 dB the 4.1 s late resolution crossed the station's late-reply limit (`late_reply_deferred`, lateness 4.08 s): B
  did not answer, listened a full window to its ceiling (23.9 s), answered on robust rung 7, and missed A's next 5-frame
  burst; the reply gap was 23.8 s against 0.12 s. The run then stayed on rung 10 to the end where the control stepped up
  to rung 3 at 167 s (whether that follows from the deferral is not shown on one seed). 258.0 s to delivery against
  180.4 s.
- At 15 dB `moderate` B answered 4.7 s late (0.01 s on L); the rest of the 10 s gap is a rung-0 burst lost on the fade
  (the run started 17 s later than L, so the two arms saw different stretches of the fading realisation; not the CPU).
- On `wgn20` the first DATA came on rung 12, which no shorter candidate precedes, and the arms matched (0.99).

**Elsewhere the CM5 pays its decode after the burst, and it shows in every reply.** B decodes the burst's last frame
once the audio ends: on `wgn20` rung 12's pass costs 2.5–3.9x the bench-b's (0.66 against 0.24 s of CPU on a 9-frame
window), so B's median reply gap is 0.51 s against 0.11. On the deep path each robust frame's decode after the burst
takes a median 1.35 s against 0.43 s, so B's reply latency is 1.68 s against 0.78 s (the median reply gap 1.44 s
against 0.63 s, F-P3's fire): about 0.9 s over 32 turns, 29 s of the session, consistent with 0.955x (1627 s to
delivery against 1558). No collision came of it in any cell. In every `wgn0` window the CM5 also ran one
failed span decode of ~5.3 s of wall time (the bench-b's ~1.3 s), hidden behind the 15 s bursts.

## What it means

- The CM5 holds a session as a responder on the strong path and at depth (0.99x at 20 dB, 0.955x at −15 dB), and every run
  delivered.
- It loses 22–30% of goodput where the first DATA comes on a rung longer than the anchor: the detected-first decode at a
  shorter candidate's end, which `cm5_realtime_budget_2026-12-07.md` traced on replayed audio and left to the owner's
  gate. In a session it costs not CPU but the reply: 4 s late, and past the late-reply limit a 24 s silence and a robust
  fallback. Skipping that decode while the frame still keys (as `_fd_late_frame_detected` does for expected frames)
  would remove both fires (hypothesis, not built; a receiver behaviour change).
- Its remaining cost is the decode after each burst, 2.5–3.9x the bench-b's, which lengthens every reply by 0.4–0.9 s.
  That is the Rust kernels' territory (the LDPC and equalizer 2.1–2.5x on this CPU, 2026-11-22) and R-env's.
- Not measured: the CM5 as the initiator (the runner runs A on its own machine); more seeds; the Pi 4 (deferred).
