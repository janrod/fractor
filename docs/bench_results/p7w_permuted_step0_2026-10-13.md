# v5 item 2, permuted information bits (P7-w): Step 0 (2026-10-13)

Dated record; not edited after the fact. Harness `scripts/run_p7w_permuted_step0.py`; rows
`results/p7w_2026-10-13/`. Step 0 of [`prd_wire_v5_2026-10-13.md`](../reference/prd_wire_v5_2026-10-13.md)
item 2. Falsifier, written in the PRD before the run: the permuted `session` claim must gain ≥ 1.5 dB
on rung 16 over the plain `session` claim, with a false-accept rate within 2× of the plain claim's.

**Gain** (`passband-sim`: `run_known_bits_rung16.py`'s station chain, `ccir_moderate` + 8 Hz, 48 kHz
card path). 256 trials per point; the plain and permuted frames see the same channel draw. FER ≤ 0.10
crossings on rung 16:

| claim | plain | permuted | gain from permuting |
|---|---|---|---|
| off | −12.29 | −12.40 | +0.11 (noise; nothing is claimed) |
| `structural` (22 bits) | −12.75 | −13.11 | +0.36 |
| `session` (30 bits) | −12.87 | **−13.25** | **+0.38** |

There were no false accepts in any gain arm.

**Risk** (`sim`, code level): 400 000 Gaussian-noise decodes per arm of the 96-bit k9_r13 block,
CRC-valid counts:
* off: 0 / 0;
* `structural`: 7 plain / 6 permuted;
* `session`: 7 plain / 5 permuted.

Permuting does not raise the false-accept rate.

**Verdict: the falsifier fires on gain** (+0.38 dB against ≥ 1.5). The 3.00 dB measured on 2026-09-23
needed all 72 header bits known, a genie. The bits a real receiver can claim are 22–30, and spreading
them buys about 0.4 dB. **Item 2 leaves the v5 bundle.**
