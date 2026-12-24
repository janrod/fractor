# How far short does a failed reception fall? — and the answer is not "build a fountain"

**2026-09-23** · `sim`, BPSK + AWGN and block-Rayleigh · `scripts/run_shortfall_distribution.py`
· 802.11n rate-1/2 LDPC, **n=1944, k=972 — rung 8's own block**, so this is the rung where
retransmission actually happens, not a toy.

## The question this settles

The case for replacing ARQ with a rateless/fountain layer rests on **granularity**, not on
information theory:

> ARQ's retransmission unit is the **frame**. A fountain's is the **symbol**.

When a reception falls short, ARQ resends **100%** of the frame whether it was 2% short or 90%
short. A fountain sends exactly the shortfall. So the entire value of rateless is set by the
distribution of *how much information a failed reception was short of* — measurable today with
`fec.harq.IRScheme`, whose increments are disjoint slices of one mother codeword, and with no
fountain code, no new waveform and no radio.

**Pre-declared falsifier:** *if the median shortfall exceeds 50% of a frame, the granularity
argument fails and the rateless case rests only on the 1–3 dB IR-over-Chase gap, which does not
justify a link-layer redesign.*

## Answer: the median failure is short by 2.5% (AWGN) to 9.3% (fading)

200 trials per point. `extra` is cumulative additional parity as a fraction of the first
transmission; the mother code caps it at **33%**.

**AWGN** — 667 recovered failures pooled:

| Es/N0 | 1st-shot | recovered | never | median extra | p90 |
|---|---|---|---|---|---|
| 0.5 | 5 | 195 | **0** | 5.8% | 9.3% |
| 1.0 | 54 | 146 | **0** | 2.5% | 5.8% |
| 1.5 | 157 | 43 | **0** | 2.5% | 2.5% |
| 2.0 | 198 | 2 | **0** | 2.5% | 2.5% |

**Block-Rayleigh ×8** — the pessimistic case, where a deep fade wipes a contiguous stretch —
599 recovered failures pooled:

| Es/N0 | 1st-shot | recovered | **never** | median extra | p90 |
|---|---|---|---|---|---|
| 2.0 | 16 | 141 | **43** | 13.0% | 30.7% |
| 3.0 | 40 | 141 | **19** | 13.0% | 30.7% |
| 4.0 | 61 | 130 | 9 | 9.3% | 25.8% |
| 5.0 | 93 | 105 | 2 | 9.3% | 21.2% |
| 7.0 | 138 | 61 | 1 | 5.8% | 16.9% |
| 10.0 | 179 | 21 | 0 | 2.5% | 13.0% |

**The pre-declared kill is not met anywhere** — the worst median is 13.0% against a 50%
threshold. **A typical failed frame is short by about a tenth of a frame and ARQ resends all of
it.**

**The tail is real and my instrument cannot see it.** On fading at 2–3 dB, **43 and 19 of 200**
frames did not recover within the 33% the mother code has. Whether those needed 40% or 300% is
unmeasured. Pricing that tail pessimistically at the full 33% still gives an expected
`0.77 × 0.093 + 0.23 × 0.33 ≈ 0.145` — **a fountain spending ~15% of a frame where ARQ spends
100%, so ~7× less retransmission airtime, as a lower bound.**

## And this is the part that changes the recommendation

**What was measured here is IR-HARQ, not a fountain.** `IRScheme` sends incremental *parity*
from one mother code and `IRReceiver` soft-combines the LLRs. That is strictly better than an
erasure fountain over CRC'd frames, which discards the soft information of every frame that
fails CRC — the objection that made the rateless case doubtful on HF in the first place.

**`fec.harq.IRReceiver` is built, tested, and `parked` in the reachability register with no
production caller.**

So the rateless question resolves into something far cheaper than a link-layer redesign:

1. **Wire up the IR-HARQ that already exists.** It captures the granularity win — 2.5–13%
   instead of 100% — with no new code family, no RaptorQ patent question, and a fraction of the
   decoder cost that lands on R1's Pi budget.
2. **A true fountain is then only needed for the tail** — the 5–23% of failures that exceed what
   the rate-1/2 mother code can supply. That is a much narrower, much better-posed problem than
   "replace ARQ".

**What it costs, and the blocker has a name.** `ChaseCombiner`'s own docstring states it, and it
is why the project shipped Chase rather than IR in the first place:

> Incremental redundancy (`IRScheme`) is **strictly stronger** — it sends *new* parity instead of
> repeats — but it needs the **increment index signalled where the receiver can read it before
> decoding**, which the frame header cannot do. That is why PACTOR and Mercury both ship Chase.

So IR is **not** a receiver-only change and cannot be wired behind a flag the way `chase_evict`
was. The increment index has to be readable *pre-decode* — which means either a wire field
outside the codeword, or the increment inferred from something the receiver already knows (the
retransmission count against a fixed schedule is the obvious candidate, and it costs nothing on
the wire if both ends derive it identically). **That is a design gate, and it is the same
gate the cheap-ACK control plane needs**, because both want state that survives outside the
repeated codeword.

Beyond that: IR needs the receiver to *hold* the failed codeword's LLRs and the sender to know
which increment to send next, which is per-frame state across a turnaround. It shares the codeword-identity constraint that currently makes
Chase deliver 0 bytes — an increment must belong to the *same* codeword, so the same
acknowledgement-state-in-the-data-frame problem applies (`prd_chase_ack_clear_2026-09-22.md`).
**Fixing that is a precondition for IR, not a parallel task.**

## Two artefacts caught, both the same mistake

1. **Starting at rate 3/4 produced a clean, wrong table.** Nothing decoded first-shot at any SNR
   up to 5.5 dB Es/N0 and every trial recovered on the first 4.2% increment. The cause was three
   lines from code already read — `IRScheme`'s own docstring: *"puncturing the rate-1/2 mother
   code past ~3/5 error-floors… an increment-0 at 3/4 would rarely decode alone."*
2. That is the **same failure as the C2b one-tap sweep** earlier the same day: a parameter chosen
   without reading what the repo already knew about it. Both are recorded rather than quietly
   fixed, because the pattern is the point.

## Reproducing

```sh
python3 scripts/run_shortfall_distribution.py --grid=0.5,0.75,1.0,1.25,1.5,2.0 --trials 200 --jobs 3
python3 scripts/run_shortfall_distribution.py --grid=2,3,4,5,7,10 --trials 200 --fade-blocks 8 --jobs 3
```

Block fading here is 8 independent Rayleigh blocks per codeword — a stand-in for a fade wiping a
contiguous stretch, **not** a Watterson channel through the real receiver. The shape is right;
the absolute SNRs are not comparable with the ladder's.
