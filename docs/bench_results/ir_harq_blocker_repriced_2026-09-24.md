# A7's blocker is not the increment index — it is the fixed acquisition preamble

**Evidence class:** `sim` + code reading. Increment geometry from `fec.harq.IRScheme` over the
shipped `fec.qc_ldpc` (n=1944, k=972, rung 8's own block); airtime from
`modem.split_baud.ROBUST_CRAWL_RUNGS` and `arq.phy.RungLink`.

## What A7 currently says the blocker is

> IR needs the **increment index signalled where the receiver can read it before decoding**,
> which the frame header cannot do. That is why PACTOR and Mercury both ship Chase.
> … either a wire field outside the codeword, or the increment inferred from something the
> receiver already knows. **That is a design gate, and it is the same gate the cheap-ACK
> control plane needs.**

The first half is right and is confirmed here: `Frame.to_bits(k)` packs header, payload **and**
CRC into the single block that gets FEC-encoded, so no frame field is readable pre-decode.

## But the index does not need signalling at all

`IRReceiver.add(increment, llr)` already validates the LLR count against
`scheme.increments[j].size`, i.e. **each increment has a size the receiver checks**. Measured on
the shipped code:

| schedule (rates) | increment sizes (bits) | distinct? |
|---|---|---|
| 2/3 → 1/2 | 1458, 486 | yes |
| 0.8 → 0.7 → 0.6 → 0.5 | 1215, 174, 231, 324 | yes |
| 0.9 → 0.8 → 0.7 → 0.65 → 0.6 → 0.55 → 0.5 | 1080, 135, 174, 106, 125, 147, 177 | yes |

**The increment index is recoverable from how many coded bits arrived**, which the receiver
knows before decoding. Distinctness is not automatic — it is a property of the chosen rate
schedule, `kept_len[j] − kept_len[j−1]` — but it is cheap to guarantee and checkable at
construction. So the "wire field outside the codeword" is **not required for IR**, and A7's
claim that IR and the cheap-ACK share one gate is **too strong**: the cheap-ACK still needs
out-of-codeword state, IR does not.

## The real blocker is that a short increment cannot be keyed cheaply

`RungLink.transmit_burst` raises unless `m.size == self.k`: **block size is fixed per rung**, so
a 135-bit increment is padded to the rung's 972 and costs a full frame — which is exactly the
100%-resend IR exists to avoid.

Suppose the waveform were extended to carry a short payload at the same geometry. The saving is
then bounded by the **acquisition preamble**, which every transmission pays whole: L192 at
24 Bd = **8.00 s**, and that is **31% of rung 19's frame, 44% of rung 21, 55% of rung 16 and 60%
of rung 20**.

| rung | frame | payload | IR @ 2.5% shortfall | saved | IR @ 13% | saved |
|---|---|---|---|---|---|---|
| 19 | 25.56 s | 17.56 s | 8.44 s | **67%** | 10.28 s | **60%** |
| 21 | 18.16 s | 10.16 s | 8.25 s | 55% | 9.32 s | 49% |
| 16 | 14.60 s | 6.60 s | 8.17 s | 44% | 8.86 s | 39% |
| 20 | 13.26 s | 5.26 s | 8.13 s | 39% | 8.68 s | 35% |

So IR returns **35–67% of a retransmission**, not the ~87–97.5% the raw shortfall implies.
A7's "**~7× less retransmission airtime**" is a **factor of 1.5–3×**, and the row should say so.

Combined with the measured retransmission share of 11–46%
(`retransmission_rate_2026-09-24.md`), the whole-session saving is roughly **4–28%** of keyed
airtime rather than 10–40%.

## Which couples A7 to P11, and that is the actionable part

The preamble is the floor on IR's benefit, so **P11 (per-rung preamble sizing) is not a separate
row — it sets A7's ceiling.** P11 measured that rung 19 can run L48 (2.0 s) at no FER cost,
because below ~−12 dB it is the payload failing, not acquisition. Taking that:

| rung 19 | IR @ 2.5% | IR @ 13% |
|---|---|---|
| at L192 (8.0 s) | 67% saved | 60% saved |
| **at L48 (2.0 s)** | **88% saved** | **78% saved** |

P11 is already measured, already implementable in one value, and already at an owner gate. It
would raise IR's return by ~20 points before IR is written.

## What this does not settle

* **Whether a short-payload transmission is buildable at a rung's geometry.** The split-baud
  payload is a coded block at a fixed baud; shortening it is a waveform change, not a parameter,
  and nothing here measures its acquisition or FER behaviour.
* **Whether distinct increment sizes survive a real schedule.** Shown for three schedules on one
  code; a schedule chosen for other reasons could collide, and the constructor does not
  currently check.
* **The cheap-ACK's gate is untouched.** It still needs state outside the repeated codeword;
  only IR is freed by this.
