# PRD — connection setup, designed as one layer (BACKLOG 4b)

**Status: Approved 2026-11-25** (owner, the gate's questions: robust first with an in-call coherent probe; escalate
with a 300 s cap; all three Fractor improvements, each kept only if it beats the plain copy; the falsifier bar of §5).
Research: [`prior_art_connection_setup_2026-11-25.md`](prior_art_connection_setup_2026-11-25.md). Phase H of the
frame-driven plan is folded in. Nothing here is built; it rides the v9 wire bump (BACKLOG item 2) where it touches the
wire.

## 1. The layer's job and today's failure

Connection setup takes two idle stations to a session: the call, the answer, the opening's timers, the first data rung
handed to rate control ([PRD](prd_rate_control_2026-11-25.md)). Today the first CONNECT is coherent rung 3, whose floor
(+0.0 dB@4k) sits about 10 dB above the weak bench path, so every weak-path session loses its first call (F2, 0 of 10,
every build) and opens in ~23 s; the robust tiers follow one per silent window with no wall-clock cap (7 CONNECTs, the
last four 84 s rung-6 frames, ~12–13 min by arithmetic); the first data rung is the CONNECT's report mapped with no
margin (C-ref). Its mechanisms are spread over three robust-trigger copies, four reply-time estimators and three places
that price a CONNECT window (research Part B).

## 2. Baseline copied (the control arm)

1. **The call flies the robust family** (PACTOR on PACTOR-I FSK, ARDOP on its robust ConReq, Mercury on DATAC16): the
   first CONNECT is rung 7's robust frame; coherent-first is retired (it rests on one protosim study).
2. **Escalation with a cap** (Mercury: longer calls per attempt, stop at 300 s): one robust tier deeper per unanswered
   call (7 → 5 → 6), the session abandoned at 300 s of calling, `DISCONNECTED` to the host.
3. **The answer carries what the callee measured** (ARDOP's measured leader, rule 1.4): the turnaround it measured on
   the caller's frame and the call's SNR, not a declaration.
4. **The first data rung** is rate control's (the SNR's start rung with a 5 dB margin, a one-frame probe; Mercury).
5. **One owner per quantity:** one robust-establishment trigger, one reply-time estimate, one CONNECT-window price,
   replacing the research's three, four and three.

## 2a. Where Fractor improves on the baseline

Each is its own switch against the control arm, kept only if it beats the plain copy (§5 item 4).

1. **An in-call coherent probe.** The robust CONNECT carries a short coherent tail (the anchor preamble and a few known
   symbols); the callee's channel estimator measures the coherent SNR, delay spread and Doppler, and the answer reports
   them, so the first coherent rung is chosen on the coherent channel measured in the call. PACTOR's call carries a
   second FSK speed as its probe; Mercury's start reads the control mode's SNR. Fixes C-ref at its source.
2. **A detected "heard you".** A callee that detects a CONNECT's preamble but cannot decode the frame answers with a
   detected-ACK code (heard below the data floor, `modem/detected_ack.py`); the caller then escalates exactly one tier,
   where today it guesses from silence.
3. **The call interval from the measured decode time.** The frame-driven receiver resolves a frame 0.02–0.3 s after its
   end (`RF-bench`, 2026-11-22/25); the caller's wait is sized from that, plus the measured turnaround, instead of a
   budget written for a slow decoder (Mercury's `D_MFSK_MS` 4.5 s).

## 3. What it deletes

The coherent-first CONNECT and its retry rule (`ROBUST_ESTABLISH_AFTER_RETRIES`); the declared-turnaround byte (A5) in
favour of the measured one; the duplicate triggers, estimators and window prices of research B; the uncapped call.

## 4. Cost

A wire change (the probe tail, the answer's measured fields, the "heard you" code), inside v9. A strong path pays the
robust call's airtime (rung 7 ~6.5 s against rung 3's 2 s) on every session. Interactions: the station's pre-key
sequence (CW ID, the calibration ramp; 24–41 s before the first key-down) belongs to the station design (BACKLOG 4d), not
here, but its time sits inside the host's dial budget and is measured with it. New failure modes: a probe tail that
splatters or misleads on a selective channel (measured on the fading grid), a "heard you" false alarm (the detected
ACK's closed-form false-alarm bound applies).

## 5. Falsifiers (gated 2026-11-25; written in full before any build)

1. **The opening (F2)** on both bench legs (strong and weak, 28.580 MHz into the dummies): wrong if fewer than 9 of 10
   sessions connect on the first call or the median opening exceeds 30 s.
2. **No regression:** the stack-sim grid (phase C cells and the fading campaign, the bench-b) against the merged
   receiver: geomean ≥ 0.97, every cell's median ≥ 0.95, bit-exact.
3. **Dial to first data:** the time from the host's dial to the first data frame, on both legs, wrong if longer than
   today's.
4. **Each improvement against the control arm:** the probe on first coherent burst loss after connect; "heard you" on
   time-to-connect on the deep cells; the interval on dial-to-first-data; each kept only if it wins and costs no cell
   more than 0.97x of the copy.
