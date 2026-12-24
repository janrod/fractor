# The whole stack over a measured HF path — first run, and what it found

**Evidence class:** `sim`, against **measured** fading. The fading is real; the delays are
assumed; the modem, protocol and radios are simulated.

**Why this run exists.** The station-level simulator that gates releases has always used
`radio.tnc.make_hf_channel`: a **static** two-ray echo plus CFO, clock offset and AWGN, with no
fading at all. Static is defensible for testing timing and framing — it removes a variable —
but it means the turn protocol, ARQ, rate control and Chase have never been simulated on a
channel that fades, let alone one that fades like a real path.
`radio.tnc.make_measured_hf_channel` substitutes a captured gain process and changes nothing
else, so runs are comparable.

## Headline

| condition | delivered bit-exact | SNR-gate failures | key-downs | goodput (bps) |
|---|---|---|---|---|
| **static** (the shipped sim channel) | **5/5** | 0 | 6 at every SNR | 376–551 |
| measured, one tap (2.05 Hz) | 4/5 | 1 | 6–8 | 296–551 |
| measured + 1 ms delay | **1/5** | 4 | 10–26 | 0–270 |

600 B payload, SNR 2/6/10/16/22 dB, `--doppler 0.3` declared.

**The stack survives real fading.** One-tap measured fading costs ~15% goodput and a couple of
extra key-downs, and still delivers bit-exact with a clean close at every SNR.

## The 16 dB total failure was operator error, and the correction is the finding

The multipath row shows **zero delivery at 16 dB** — 26 key-downs, bit-exact false — at a
*good* SNR, with rung 0 selected. That looked like a rate-control defect. It was not.

The run declared `--doppler 0.3` on a path measured at **2.05 Hz**. Re-run with the truth:

| declared Doppler | rungs chosen | bit-exact | key-downs | goodput |
|---|---|---|---|---|
| 0.3 Hz (wrong) | [0, 8] | **False** | 26 | **0** |
| 2.0 Hz (true) | **[5, 6, 8]** | **True** | 10 | 328 |

Given honest telemetry the controller does exactly the right thing: it avoids the top rung —
the one independently measured to collapse at ≥1 ms delay
(`measured_surface_2026-09-19.md`) — and delivers. **The Doppler gate works.**

**So the finding is that Doppler telemetry accuracy is safety-critical.** A wrong declaration
turned a working link into zero delivery at good SNR. `--doppler` defaults to 0.3 Hz,
`DopplerTracker` needs ~15 frames to warm up, and the sounding campaign says **35% of real
channel-time exceeds 0.5 Hz**. The exposure is real.

**It is survivable on a long enough session.** The same wrong declaration at 3000 B recovered:
bit-exact, 12 key-downs, 1291 bps. That independently confirms, on a measured channel, what
`STATUS.md` already warns in prose — *"OLLA is a safety net for sustained paths, not a fix for
open-loop over-reach on a short transfer."* Short transfers are where a bad seed is not
recovered from.

## New: the reported SNR reads low on fading, and worse with delay spread

With the Doppler declared truthfully (2.0 Hz), 1200 B at 16 dB:

| delay spread | key-downs | goodput | SNR error | gate |
|---|---|---|---|---|
| 0.0 ms | 12 | 636 | **−1.2 dB** | fail |
| 0.5 ms | 16 | 435 | −1.0 dB | fail |
| 1.0 ms | 15 | 443 | **−2.2 dB** | fail |
| 2.0 ms | 15 | 443 | **−2.4 dB** | fail |

Against **−0.1 to −0.2 dB** on the static channel. So fading itself introduces the bias and
delay spread deepens it. Every point still delivered bit-exact with a clean close.

**Direction matters:** the estimate reads *low*, so the far end sees worse conditions than it
has and picks a more conservative rung. That costs throughput, not reliability — the safe
failure. But it is systematic, and at 2 ms it is nearly 2.5 dB, which is more than a rung step.

**Mechanism not established.** A plausible candidate is that averaging over fades depresses the
reported value relative to the linear-mean SNR (log of a mean exceeds the mean of a log), but
that is a hypothesis; nothing here measured it.

## For radio day

1. **Expect SNR reports 1–2.5 dB low on a fading path.** That is now a measured expectation,
   not a defect to chase live. The static-channel figure of ±0.2 dB does not apply on air.
2. **Declare Doppler honestly, or start conservative.** The default 0.3 Hz is wrong for a third
   of real channel-time, and on a short transfer a wrong seed is not recovered from.
3. **A long transfer is more forgiving than a short one.** If a session must prove the link,
   prefer more payload over less.
4. Expect **50–65% less goodput** than the static sim suggests once fading and 1 ms of delay
   spread are present, and more key-downs for the same payload.

## Limits

- One measured process (2.05 Hz), one payload family, one seed per point. The delay axis was
  varied; little else was.
- Delays are **assumed**, not measured — a captured carrier is one tap. The delay spread that
  actually accompanies high Doppler is the open question the active leg exists to answer.
- Nothing here has been changed in response. It is a finding, not a licence.
