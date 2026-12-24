# The re-fly that heard nothing: a dead capture the station never reported

**2026-10-07 09:24 · `RF-bench`** · the B1b re-fly of the detected-ACK fix (`main` `5f893f3` on both
stations, the settings of [`bench_b1b_rerun_2026-10-07.md`](bench_b1b_rerun_2026-10-07.md)). Tone check
just before: forward +17.4, reverse +16.9 dB. **Invalid as a test of the fix**: the responder's
capture delivered exact zeros the whole run.

## What happened

* The initiator keyed three coherent CONNECTs, then four 84 s robust CONNECTs. The responder
  decoded nothing in 7 windows. Every window ran to its ceiling, the lookback applied in 6.
* Every responder `rx` record had `acq_peak: None` and `gated: None`. In this morning's run at the
  same settings every window measured `acq_peak` ≈ 0.10. Replayed offline with the station's own
  `RxTurn`, an exact-zero input reproduces `last_acq None`, and band noise does not.
* Probed after the run, receive only: the IC-7300 codec input read RMS 0.0039 from the Mac Mini's
  `fractor` tmux session and **exact zeros over ssh**, the known macOS behaviour.
* The station opened "USB Audio CODEC" as input index 3. This morning it was index 4, and 4 is
  the live input now. A Continuity microphone ("Kyoko's iPhone Microphone") had appeared in the
  device list since the morning. The run's exact mechanism is not traced: either the open fell in
  a re-enumeration, or the stream was disturbed by it.
* Stopped at 1267 s: stations SIGTERMed first, PTT read back 0 on both rigs.

## The defect it exposed, fixed

**The station had no dead-input guard.** The watchdog looks for "dead input" / "exact zero" lines,
but the station never printed them, so a deaf station ran 21 minutes with clean-looking logs.
`RxTurn._check_dead_input` now logs a `dead_input` event and prints `DEAD INPUT` for every window
of exact zeros at least 0.5 s long. At `DEAD_INPUT_ABORT_WINDOWS = 2` in a row it stops with
`DeadInput`. Band noise is never exactly zero (tests:
`scripts/tests/test_continuous_rx.py`).

## Before the next keyed run

Probe each station's input from its tmux session immediately before launch, and require a non-zero
RMS. Keep the Mac Mini's input device list stable: switch the iPhone's Continuity microphone off.
