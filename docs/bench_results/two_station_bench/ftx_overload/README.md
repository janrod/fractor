# FTX-1F level-triggered overload — analysis scripts

Offline analysis (no transmitting) of the saved bench captures that identified the ~9 dB of in-burst
impairment blocking rung 0 on the FTX-1F. Findings and numbers are in the parent
[`README.md`](../README.md) §3; this directory is the reproduction path.

The captures these read are session artifacts under `/tmp/qam_eq*` and `/tmp/qam_diag` (not
committed — they are hundreds of MB of audio). Re-record them with `qam_eq_sweep.py` /
`qam_diagnose.py` before re-running these.

Key scripts: `s15_levels.py` (the level table — LS-SINR vs received level across 38 bursts, the
−2.4 dB/dB slope), `s5_tones.py` + `s11_oob.py` (the stepped-tone trigger: out-of-band floor and
third-harmonic jump at a 1.5 dB level step), `s8_postcomp.py` (blind Volterra post-compensator).
`common.py` holds the shared loading/fitting helpers.
