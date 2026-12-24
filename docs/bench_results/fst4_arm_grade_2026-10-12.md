# The FST4 arm brought closer to FST4: still short, and it beats every robust rung (2026-10-12)

Dated record; not edited after the fact. Evidence class `sim`. Follows
[`fst4_arm_2026-10-12.md`](fst4_arm_2026-10-12.md), whose arm fired its calibration gate (3.7–4.4 dB
short of FST4 on AWGN). Harness `scripts/run_fst4_arm_grade.py`; rows `results/fst4_arm_2026-10-12/grade.json`.

**What was added, from FST4's published decoder design:** joint non-coherent detection over runs of 1,
2 and 3 data symbols (with 1/T spacing the GFSK phase is continuous, so correlations against
absolute-time references add coherently within a run), BP, then OSD order 2 on failure; every
candidate validated by 23 check bits derived from the 77 information bits (FST4 carries a 24-bit CRC),
so OSD cannot report a false decode as a success.

**Gate 1 again (written before the first run: within 2.0 dB of FST4-60's published −30.14 dB@4k on
AWGN at 50% decode):** −27.45 dB, **2.69 dB short — still fired.** The joint detection and OSD bought
1.4 dB (the simpler arm: −26.03). Not the GFSK pulse: with BT 99 (near-rectangular CPFSK, matching the
detector's tone templates) the arm decodes no better (5/12 vs 7/12 at −27 dB). The remaining suspects
are FST4's own optimised (240,101) code, which this arm does not have (it flies P9's (240,100)
QC-LDPC), and FST4's deeper OSD.

**On `moderate`** (32 seeds/point): FER ≤ 0.10 from **−24.38 dB@4k**; in its 15.1 Hz bandwidth,
77 bits per 51.8 s key-down is **10.1% of Shannon** (the simpler arm: 7.7%). The fading shift
AWGN 50% → `moderate` FER 0.10 is +3.07 dB (simpler arm +3.33), so the FST4-60 bar estimate becomes
−30.14 + 3.07 = −27.07 dB, **≈ 16.3%** (was 15.5%).

**The sharper finding.** This arm, measured and still short of FST4, already beats every robust
rung on the G1 key-down basis (rung 19 9.6%, 18 6.9%, 21 6.8%, 20 4.0%;
[`g1_rescore_2026-10-11.md`](g1_rescore_2026-10-11.md)). So the robust gap is not only FST4's
tuning: a plain FST4-shaped frame — embedded sync, no preamble, joint detection — beats the robust
waveforms as they stand.
