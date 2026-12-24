# WS5.1 delay-spread bench — findings (evidence class: sim)

The bench (`scripts/run_delay_spread_bench.py`, data `results/delay_spread_bench.json`
+ `..._ntaps10.json`) runs the deployable's coherent rungs through the WS0.2 Watterson
profiles at 2 / 4 / 8.8 ms delay spread, 1 Hz Doppler, 6–18 dB SNR@4k, 50 seeds. It
answers the WS5.2 question — does the flown `n_taps=6` geometry survive real skywave
delay spread? — but **two methodology confounds** mean the headline number is the
**pre-FEC BER at the flown geometry**, not the post-FEC FER and not the n_taps=10 leg.
This note records what the bench does and does not establish (orchestrator forensic
analysis of the raw rows; the measurement agent truncated before writing it up).

## What it establishes (clean): the flown geometry fails from ~4 ms

Pre-FEC BER at 18 dB (ISI isolated from noise), `n_taps=6` (the flown geometry):

| rung | 2 ms | 4 ms | 8.8 ms |
|---|---|---|---|
| 7 (16QAM-ish) | 0.087 | 0.162 | 0.185 |
| 8 (BPSK anchor) | 0.092 | 0.146 | 0.176 |
| 6 | 0.112 | 0.175 | 0.204 |
| 5 | 0.149 | 0.208 | 0.246 |

The trend is monotone and sharp: pre-FEC BER roughly **doubles from 2 → 4 ms** and keeps
rising to 8.8 ms. At 2 ms the ~0.09–0.15 pre-FEC BER is within what the r1/2+ codes fix
at high SNR (consistent with the station sim delivering at 2 ms under ARQ); by **4 ms the
~0.16–0.25 pre-FEC BER exceeds the codes' correction capacity** and the coherent rungs
fail. **Conclusion: the flown `n_taps=6` (≈2.08 ms span) geometry does not survive real
skywave delay spread beyond ~2–3 ms** — confirming the 2026-08-29 adversarial review's
delay-spread finding with a measurement. Multi-hop NVIS (3–5 ms) and the 8.8 ms PACTOR-4
target are out of reach at the current geometry.

## Confound 1 — post-FEC FER is fading-limited, not delay-limited

At 1 Hz Doppler every rung reads FER 0.22–0.42 even at 2 ms / 18 dB — a single un-ARQ'd
coherent frame hits a flat-fading null regardless of SNR or equalizer span, so the FER
column measures **fading sensitivity, not the delay-spread cliff**. Read pre-FEC BER (the
equalizer's own output, before the fading-sensitive code) for the ISI signal. A clean
delay-spread-vs-FER measurement needs a low/zero-Doppler re-run (isolate delay from
fading) — recorded as the WS5.2-input to run.

## Confound 2 — the n_taps=10 leg is underdetermined, not a "wider doesn't help" result

Forcing `n_taps=10` made pre-FEC BER **worse** everywhere (ber10/ber6 ≈ 0.62–0.79× → BER
*up* 25–60%). That is the signature of an **underdetermined LS channel estimate**: L=10
needs 2L−1 = 19 training symbols, but the lean rungs carry ~12-symbol pilot runs
(`turbo_qam.py` caps L at the pilot geometry), so the wider equalizer fits noise. This is
not evidence that a wider span is useless — it is direct evidence for the review's thesis:
**widening the equalizer requires more pilots (a dense-pilot frame), not a knob.** A valid
"does a wider span help" measurement must widen the pilot run alongside `n_taps` (2L−1),
i.e. test a candidate dense-pilot frame, not crank `n_taps` on the shipped frame.

## WS5.2 implication (design decision, owner-adjacent)

The deployable needs a **dense-pilot coherent frame** to carry >2 ms delay spread — a
frame-geometry change (more training symbols per run to support L≈10–21), which alters the
transmitted coherent-rung frame structure and its airtime/goodput. That is a design
decision for the WS5.2 PRD: quantify the pilot-overhead cost vs the delay-spread coverage
bought, on a low-Doppler isolation bench + a proper (pilot-matched) wide-span leg. Until
then the honest statement is: **the coherent ladder is a ≤2–3 ms delay-spread waveform;
8.8 ms is a PHY-harness capability the flown frame does not reach.**

---

# WS5.2 delay-spread ISOLATION bench — findings (evidence class: sim)

The re-run that removes WS5.1's two confounds. Same bench
(`scripts/run_delay_spread_bench.py --low-doppler`, data
`results/delay_spread_isolation.json`), three delay points, but at **0.1 Hz Doppler** (the
new `watterson_{2ms,4ms,8p8ms}_0p1hz` fixtures) so the fade is near-static over the ~1.7 s
frame and the delay-spread cliff reads without the flat-fading churn that made WS5.1's FER
uninterpretable. Three legs: the **clean cliff** at the flown `n_taps=6`, and two
**pilot-matched wide-span** legs — L=10/pilot_len=20 (fits the moderate-safe frame, no
airtime cost) and L=22/pilot_len=43 (a real dense-pilot frame, 1.33× airtime). 50 seeds/point.

## Confound 1 removed: at 0.1 Hz the FER now tracks delay spread

The post-FEC FER is monotone in delay again, not pinned by fading nulls. Flown `n_taps=6`,
50 seeds, single un-ARQ'd frame:

| rung | 2 ms FER | 4 ms | 8.8 ms | (SNR 18 dB) |
|---|---|---|---|---|
| 8 (BPSK, 803 bps) | 0.02 | 0.06 | 0.10 | |
| 7 (QPSK, 1523 bps) | 0.06 | 0.08 | 0.24 | |
| 6 (8PSK, 2184 bps) | 0.12 | 0.32 | 0.36 | |
| 5 (16QAM, 2757 bps) | 0.24 | 0.54 | 0.60 | |

The **2 ms FER is the quasi-static flat-fade outage floor** (a fraction of the 50 seeds draw
a deep-fade complex gain and fail regardless of delay — this is a single-frame, non-genie,
un-ARQ'd bench; under ARQ + Chase the station delivers 2 ms, consistent with the station
sim). The **increment over 2 ms is the delay-spread ISI cost**, now cleanly attributable:
at 18 dB, +0.04/+0.08 (BPSK 4/8.8 ms), +0.02/+0.18 (QPSK), +0.20/+0.24 (8PSK),
+0.30/+0.36 (16QAM). Higher-order rungs both start with less margin *and* pay more per ms of
delay — the dense constellation has no room for residual ISI.

## The clean cliff, per rung: robustness falls with constellation order

"Deepest delay error-free" is **0 ms for every rung** at this bench — because no single
un-ARQ'd frame is error-free even at 2 ms once the fade floor is admitted. The right read is
the **delay at which the ISI increment overtakes the code**: BPSK holds a low, slowly-rising
FER out to 8.8 ms (0.02→0.10); QPSK is clean to ~4 ms then breaks at 8.8 ms (0.24); 8PSK and
16QAM are already delay-limited by 4 ms. So the flown geometry's usable delay-spread reach is
**~8.8 ms at BPSK, ~4 ms at QPSK, ~2 ms at 8PSK/16QAM** — the robust rungs the campaign
actually leans on tolerate more delay than WS5.1's pre-FEC-only read suggested.

## Confound 2 removed: the pilot-matched wide span — L=10 is free but weak, L=22 recovers long delay at 1.33× airtime

Recovery at 18 dB (post-FEC FER, flown6 → L10 → L22):

| rung | delay | flown n_taps=6 | L=10 / pilot 20 (1.0×) | L=22 / pilot 43 (1.33×) |
|---|---|---|---|---|
| 8 BPSK | 4 ms | 0.06 | 0.04 | **0.02** |
| 8 BPSK | 8.8 ms | 0.10 | 0.12 | **0.04** |
| 7 QPSK | 8.8 ms | 0.24 | 0.30 | 0.24 |
| 6 8PSK | 4 ms | 0.32 | 0.30 | **0.22** |
| 5 16QAM | 4 ms | 0.54 | 0.50 | **0.34** |
| 5 16QAM | 8.8 ms | 0.60 | 0.62 | 0.54 |

Two clean results:

- **L=10 (pilot_len 20, ZERO airtime cost on the moderate-safe rungs) barely helps.** Its
  ~3.75 ms span (10 taps, 9 symbol-intervals at 2400 baud) does not cover 8.8 ms, and at 4 ms
  the gain is inside the noise (≤0.04 FER). This is the honest correction to WS5.1's "wider
  doesn't help": with the pilot run matched (LS now determined, no NaN), a wider span *is*
  neutral-to-slightly-helpful — the WS5.1 degradation was purely the underdetermined estimate.
- **L=22 (pilot_len 43, a real dense-pilot frame at 1.33× airtime) recovers the long
  delays.** BPSK 8.8 ms: 0.10 → **0.04**; 16QAM 4 ms: 0.54 → **0.34**. The wider equalizer's
  pre-FEC BER is *higher* (22 taps fit more noise: BPSK 8.8 ms 0.042 → 0.096 at 18 dB), but
  the r1/2 code nets ahead where real ISI exists. Where it does **not** — at 2 ms, inside the
  flown span — the dense frame is slightly *worse* (BPSK 0.02 → 0.06): extra pilots buy
  noise-fitting and nothing else. Dense pilots pay only past the flown ~2 ms span.

## WS5.2 recommendation — DEFER the dense-pilot frame for the near-term campaign

**Measured** (evidence class: sim): a dense-pilot frame (L≈22, pilot_len≈43, +33% airtime)
does buy real 8.8 ms coverage — BPSK 8.8 ms FER 0.10 → 0.04, 16QAM 4 ms 0.54 → 0.34. The
cheap L=10 variant (no airtime cost) does not; its span is too short for >4 ms. So the
coverage question has a yes, but only at the expensive geometry and only on the delays the
groundwave campaign does not see.

**Recommendation: do not build the dense-pilot frame now.** The near-term campaign is
groundwave / short-skip at ~0.5–2 ms delay spread, where the flown `n_taps=6` frame already
tolerates the ISI (the delay increment over the fade floor is ≤0.04 FER at BPSK/QPSK, 2 ms)
and the +33% airtime tax would be paid on every frame for coverage no path uses. The dense
frame is a **NVIS / multi-hop capability** (3–8.8 ms), and it should be gated to the WS5.2 PRD
and built only when a measured real-skywave path (Monkey #2) shows delay spread past ~3 ms —
at which point the right shape is likely a *Doppler-gated* dense-pilot rung (pilots cost
airtime and a long pilot run also under-resolves a fast fade), not a blanket frame change.

**Hypothesis, not measured here:** on a genuinely fast *and* long-delay path (high Doppler +
8.8 ms), a 43-symbol pilot run spans multiple coherence times and the LS snapshot smears — the
dense frame may then *lose* what it gains. This bench isolated delay at 0.1 Hz by design;
that combined regime is WS5.4's question. The dense-pilot decision should not be taken as
proven for fast fading.
