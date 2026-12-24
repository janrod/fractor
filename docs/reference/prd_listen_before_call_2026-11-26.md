# PRD — listen before the first call (BACKLOG 4f)

**Status: Approved 2026-11-26** (owner: GO on the draft, folded into the connection-setup build, BACKLOG 4b; nothing built). A station behaviour, so the
design discipline applies: research, solution, review, gate, then code.

## 1. The failure

On stack-sim (2026-11-25 night, `docs/bench_results/station_daemon_2026-11-25.md` §4) a caller connected to the medium at
47.44 s and keyed its coherent CONNECT 0.18 s later, into a `--serve` responder's closing CW ID (43.95-49.84 s). The
responder, keyed, heard nothing, and the session fell back to its robust CONNECTs: 123-325 s against 32-53 s. On air
the same start keys over whoever is there.

Why: the listen-before-talk detector (`modem/channel_busy.py`, A8, [PRD](prd_a8_listen_before_talk.md)) is built per
session in `station_v0_03.build`. It is fed only by receive windows, and the opening CONNECT is the session's first act,
so at that moment it has heard nothing. It then reads clear: it refuses to declare busy before `warmup_s` (1.0 s) of
quiet, and A8 fails open by design. Its floor is also seeded from the first audio it hears, so a station that starts
while an occupant is keyed takes the occupant for its floor.

## 2. Research: what the incumbents do

- **ARDOP**: the modem's busy detector runs on every capture block for the life of the process, and `BUSYBLOCK TRUE`
  refuses an `ARQCALL` while the channel is busy (`Host_Interface_Commands.md`, command list; this repo's
  `prior_art_station_ops_2026-11-25.md` row "run-time settings").
- **VARA**: reports `BUSY ON` / `BUSY OFF` continuously; Pat waits while the modem reports `BUSY ON` before it sends
  `CONNECT` (`transport.go:24-69`, `166`; the prior-art file's row "before each call").
- **Common to both**: the detector belongs to the modem process and listens continuously, so it has heard the channel
  for as long as the modem has run before any call; neither is per session.

## 3. Solution: the baseline copied

1. **The detector is the station's**, made at bring-up and kept across sessions (as the trigger's noise history now
   is, 5c22749), and fed from the kept capture between sessions as well as in receive windows. A long-lived station has
   then listened since its bring-up.
2. **A call waits for a warm detector.** The opening CONNECT keys only after the detector has heard `warmup_s` of
   quiet, or after `LISTEN_BEFORE_CALL_MAX_S` (proposed 5 s) of audio in which it never did, which reads as a busy
   channel. While busy, the call defers as A8's busy reading does today. A capture that delivers no audio at all still
   fails open, A8's rule.
3. **A cold station's floor is taken as a low percentile** of its first `warmup_s`, not its first poll. The detector
   already holds that path for a seeded floor (`channel_busy.py:273`). An occupant keyed through the whole warm-up still
   leads the call to wait out `LISTEN_BEFORE_CALL_MAX_S`, rather than key over it.

No improvement over the copy is proposed. The TNC already reports `BUSY ON/OFF` (6986b90), so Pat's own wait applies
on top.

## 4. Cost

A cold station's first call keys after at least `warmup_s` (1 s), at most `LISTEN_BEFORE_CALL_MAX_S`. A warm daemon pays
nothing. Inside the station PRD's falsifier 1, dial to first key-down within 5 s, if the bound is 5 s or less. New
failure mode: a busy channel delays a call (the purpose), and a stuck floor delays it by the bound.

## 5. Falsifiers (to be written in full before any build; proposed)

1. **The collision is gone**: the stack-sim serve run with the driver dialling at the previous initiator's exit (§1's
   scenario, `scripts/stacksim/serve_run.py` before 9f9d4ef): no first CONNECT overlaps a responder key-down in the
   medium's log, and the median session within 1.2x of the clean scenario's.
2. **Nothing else slows**: the phase C single-session grid against main, paired goodput geomean ≥ 0.97, every cell's
   ratio ≥ 0.95, bit-exact.
3. **The detector keeps its calibration**: A8's false-busy control, 0/40 on band noise, still 0/40.
