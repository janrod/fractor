# The short low-rate LDPC P9 says we lack already builds — (240,100), decoding at ~2.7 dB

**Evidence class:** `sim` (BPSK over AWGN, no passband) · 300 blocks/point
**Code:** `fec.qc_ldpc.make_qc_ldpc(rate="5/12", z=10, n_blocks=24)`

## The claim being checked

WS-P **P9** reads: *"Needs a short low-rate LDPC — FST4 flies (240,101)/(240,74); our
inventory is **n=1944 r1/2 plus a high-rate QC construction**."* Read as: the code family
must be built before the depth rung can be.

`make_qc_ldpc` is **parameterised by rate, lift size `z` and base columns `n_blocks`**, and
`n = z · n_blocks`. It is not a high-rate-only construction; the default `rate="3/4", z=81,
n_blocks=24` is simply the high-rate instance that was needed first. FST4's dimensions are
one call away:

| call | n | k | realised rate |
|---|---|---|---|
| `rate="5/12", z=10, n_blocks=24` | 240 | **100** | 0.417 |
| `rate="1/3", z=12, n_blocks=20` | 240 | 84 | 0.350 |
| `rate="1/3", z=10, n_blocks=24` | 240 | 80 | 0.333 |
| `rate="1/2", z=10, n_blocks=24` | 240 | 120 | 0.500 |

(240,100) against FST4's (240,101) is the same block and effectively the same rate.

## It decodes

BPSK over AWGN, `BPDecoder(max_iter=50, alpha=0.8)`, 300 blocks per point:

| Eb/N0 | FER |
|---|---|
| 1.0 dB | 0.757 |
| 2.0 dB | 0.287 |
| **3.0 dB** | **0.053** |
| 4.0 dB | 0.007 |
| 5.0 dB | 0.003 |

FER ≤ 0.10 lands near **2.7 dB Eb/N0**. Girth ≥ 6, `H·c = 0` on every encode, and a
noiseless decode returns the message in one iteration.

**So P9's blocker is not the code.** What P9 still needs is the *rung* — M-ary payload plus
this code in one long frame inside the 64 s cap — which is design work behind an owner gate,
not a missing construction.

## A harness error worth recording

The first run of this measurement printed **FER 1.000 at every Eb/N0 including 6 dB** — the
exact signature CLAUDE.md flags twice as "a harness that has not decoded a known-good input".
The cause was mine, not the code's: `make_qc_ldpc`'s generator is **not systematic in the
first k positions**, so comparing `decoded[:k]` against the message compares the wrong slice.
`LDPCCode.message_bits(codeword)` exists precisely to extract them (`info_cols`), and the
harness invented a layout instead of asking the code for one.

The noiseless sanity check would have caught it in one line and was skipped. It is the rule
this repo already carries, and skipping it produced a number that would have read as "the
short LDPC does not work" — the opposite of the truth.

## What this does NOT establish

* **AWGN only, and the code alone.** No fading, no passband, no M-M-ary mapping — this says
  the construction exists and decodes, nothing about a rung's floor.
* **Not compared like-for-like with FST4.** FST4's published Eb/N0 figures are for the whole
  waveform (code + 4-FSK + its own detector), not its LDPC in isolation, so the ~2.7 dB here
  is not directly against them.
* `info_col_weight`, `seed` and iteration budget were left at defaults; no attempt was made
  to optimise the construction, and a purpose-built short code could do better.
