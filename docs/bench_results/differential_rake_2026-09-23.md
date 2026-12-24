# The differential family was tested WITH a RAKE — and the RAKE is mis-tuned by 2 dB

**Evidence class:** `passband-sim` (leg A: chip-rate, `WattersonChannel` + AWGN, no passband)
· `ccir_moderate`, **192 paired seeds** · harness: the gate script's own `leg_a` trial loop

## The claim being checked

WS-P **P1** reads: *"~~Differential DS-spread~~ — fails its gate by ~10 dB. **Verdict
narrowed 2026-09-22:** it was tested **without the RAKE receiver PACTOR-4 pairs it with**, so
the honest claim is 'differential *without* RAKE fails', not 'differential fails'."*

`prior_art_phy.md` §2 records the same as a reopening condition: *"the family built on
2026-09-22 had no RAKE, so it was not tested as the incumbent flies it… this family was
killed against a receiver the incumbent does not use."*

**Both are false.** `modem/differential_link.py` ships a RAKE: `rake_fingers: int = 4`,
`rake_threshold: float = 0.12`, `_select_fingers()` doing threshold-based finger selection,
and finger summation (`u.sum(axis=0)`) in the LLR path — the module docstring calls it "RAKE
combining … weights each by |h_l|²". `run_differential_rungs.py` constructs
`DifferentialConfig(modulation=…, pi4=…, power_window=…)` and **does not pass
`rake_fingers`**, so the gate ran on the default **4**.

## The RAKE was doing heavy work

R=8 DBPSK, `ccir_moderate`, paired seeds. Fingers combined against FER:

| fingers | −2 dB | −4 dB | −6 dB | −8 dB |
|---|---|---|---|---|
| 1 (no RAKE) | 0.281 | 0.526 | 0.844 | 0.995 |
| **2** | **0.005** | **0.026** | **0.359** | 0.880 |
| 3 | 0.010 | 0.167 | 0.615 | 0.995 |
| 4 (shipped) | 0.031 | 0.328 | 0.859 | 1.000 |

Paired, 4 fingers against 1: **9/0, 15/0, 29/0, 23/1**. The RAKE is worth several dB and was
on. The "no RAKE" claim cannot be repaired — it is simply wrong.

## But 4 fingers is the wrong number, and that IS a defect

**2 fingers beats the shipped 4 at every SNR, with zero paired losses anywhere:**
**5/0, 58/0, 96/0, 23/0** at −2/−4/−6/−8 dB.

At the FER ≤ 0.10 gate the floor moves **−2.0 → −4.0 dB: a clean 2 dB from one config
value.** The mechanism is visible in the numbers: `ccir_moderate` is a **two-path** profile,
so there are two fingers worth having. `rake_threshold = 0.12` admits any finger above 12% of
the strongest, so allowing 4 pulls in two noise-only fingers and their noise into the sum.
3 fingers sits between 2 and 4, as that reading predicts.

## What it does and does not change

**P1's verdict stands.** Its gate is ≥50% of Shannon at a floor ≤ −9 dB@4k, which the gate
script shows collapses algebraically to **Eb/N0 ≤ 1.42 dB**. At 124.0 bps:

| | floor | Eb/N0 | short of the gate by |
|---|---|---|---|
| shipped, 4 fingers | −2.0 dB | 13.09 dB | 11.67 dB |
| 2 fingers | −4.0 dB | 11.09 dB | **9.67 dB** |

2 dB does not close a ~10 dB hole, and the script's own prediction — *spreading conserves
Eb/N0, so no spreading factor or modulation can move a family across this gate* — is
untouched. **The family still fails. It failed with a RAKE, and the reason recorded in two
documents is wrong.**

**P3's closure is the one that deserves re-reading.** It closed the coherent spread family
partly on *"spread-r8 [reaches FER 0.10] only at −2 dB, where rung 19 gives 56.7 at FER 0.070
and holds to −10"*. With the RAKE tuned, spread-r8 reaches **−4 dB at 124.0 bps against rung
19's 56.5 — 2.2×** over the −2…−4 dB band. That is a faster rung over a narrower band, which
is a ladder trade rather than a closed question.

## What this does NOT establish

* **Leg A only.** This is chip-rate detection with no passband chain and no acquisition. The
  family's worst numbers were always leg B (`OTALink`, 48 kHz, own acquisition), where
  acq-misses dominated. **Whether the 2 dB survives passband is the decisive untested
  question**, and no ladder claim should be made before it is run.
* One spreading factor (R=8), one modulation (DBPSK), one profile (`ccir_moderate`).
* `rake_threshold` was not swept — only the finger cap. The right fix may be the threshold
  rather than the cap, and a channel with more than two real paths may want more fingers.
* `modem/differential_link.py` is a **parked** module with no production caller, so none of
  this is a shipped defect; it is a defect in a measurement's receiver.
