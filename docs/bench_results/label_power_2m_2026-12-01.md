# BACKLOG 2m traced: rung 3's "low" SNR estimate is the harness label reading high (2026-12-01)

Dated record; not edited after the fact. Research for 2m (owner 2026-11-25: "fix"), overnight 2026-12-01; no code changed
outside the instrument. The measurement it explains is
[`estimator_bias_r3_2026-11-26.md`](estimator_bias_r3_2026-11-26.md): rung 3's reported SNR a constant 0.25 dB below
the realised SNR on AWGN and `moderate` (IQR 0.07-0.47), rung 13's within 0.04 dB. Evidence class: `sim`.

**Instrument.** `scripts/label_power_audit.py` (closed-form test `scripts/tests/test_label_power_audit.py`): per coherent
rung, one clean frame from the shipped `RungLink`; the label's signal power (`channel_sim.awgn.tx_power`, the reference
every `snr4k_noise_var` call scales noise to); the power over the gap estimator's own signal window
(`OTALink._snr_estimates`: 4 symbols past the onset to the end of preamble plus stream); the plain mean over the keyed
span; and the share of exact zeros inside that span.

| rung | window - label, dB | span - label, dB | zeros inside the keyed span | implied by the zeros, dB |
|---|---|---|---|---|
| 0 | -0.030 | -0.103 | 2.34% | +0.103 |
| 1 | -0.034 | -0.086 | 1.97% | +0.086 |
| 2 | -0.049 | -0.092 | 2.08% | +0.092 |
| **3** | **-0.262** | **-0.280** | **6.25%** | **+0.280** |
| **10** | **-0.271** | **-0.280** | **6.25%** | **+0.280** |
| 11 | -0.007 | -0.020 | 0.45% | +0.020 |
| 12 | -0.017 | -0.038 | 0.87% | +0.038 |
| 13 | -0.012 | -0.022 | 0.50% | +0.022 |
| 15 | -0.011 | -0.051 | 1.17% | +0.051 |

**The cause.** `tx_power` leaves out samples with |x| <= 1e-9 so that a keyed frame's lead and trail silence do not
dilute the reference (its docstring: 23.2% silence on the anchor burst is worth 1.15 dB). Rungs 3 and 10 put an exact
zero on every sixteenth sample of their passband waveform (4768 single-sample zeros in rung 3's frame, none longer than
one sample), and the mask drops those too: their label power reads 1/(1 - 1/16) high, +0.28 dB. Rung 3's window -
label of -0.262 dB is the chain measurement's -0.25 dB; rung 13's -0.012 is its +0.04..-0.03. Rung 12 shares rung 3's
burst geometry and estimator window and reads -0.017, so the window is not the cause; the zeros are.

**So the estimator is right and the label is wrong.** Every simulated rung-3 (and rung-10) frame ran 0.28 dB below its
label; rung 3's and rung 10's measured floors and priced rows are therefore 0.28 dB pessimistic in the label's own
terms, and the other coherent rungs' by 0.02-0.10 dB. On air the report is the true SNR and the floors it is compared
with read 0.28 dB high on rungs 3 and 10, so the selector gives those rungs 0.28 dB less margin than they have: the
conservative direction, and the 2026-11-14 "+6 dB locks on rung 3" observation's likely mechanism (to be re-checked).

**What a fix is** (a defect, restoring `tx_power`'s stated intent; the owner's call because it moves measured numbers):
`tx_power` averages over the keyed span (first to last active sample) rather than every active sample; then rungs 3 and
10's chain rows (and the crawl-surface rows that price them) are re-measured or shifted by their audited inflation, and
the estimator is left alone. A constant +0.25 dB on rung 3's report would be the wrong fix: it would move the report off
the true SNR to match a label that is itself off.
