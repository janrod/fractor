# N4: rung 4's longer codeword priced as session goodput in protosim (2026-10-10)

Dated record; not edited after the fact. Evidence class `sim` (protosim: the deployable's session
code, a replayed PHY). Harness `scripts/run_g1_codeword_protosim.py`, rows
`results/g1_protosim_2026-10-10/rows.json` (git-ignored). Follows Step 1 through the chain,
[`g1_chain_diversity_2026-10-10.md`](g1_chain_diversity_2026-10-10.md); PRD
[`prd_g1_path_2026-10-07.md`](../reference/prd_g1_path_2026-10-07.md). Top goal 1.

## Method

Rung 4 is swapped in-process for a same-construction twin with a 4× (k = 3888) or 8× (k = 7776)
code: its real `RungLink` geometry (frame 2.23 / 4.41 s against 0.59 s, burst cap, key-down
airtime) and an FER row equal to rung 4's own surface shifted by the chain-measured gain
(4×: 0.92 dB `good` / 1.32 `moderate`; 8×: 1.98 / 1.62), read by both the controller and the
channel. That the curve keeps its shape is an assumption; its FER ≤ 0.10 crossing is measured.
Scenarios are rung 4's own regime: `good` surface, Doppler known 0.1 Hz, static +2…+12 dB@4k,
3000 B and 20 kB (prose, compressible) payloads, 8 seeds, paired. Every session delivered
bit-exact in every arm. Known-good check first: one seed per arm, the patch in force (8×: k 7776,
4.95 s key-down) and the session working on rung 4.

Falsifier, written before the run: the 8× arm must deliver ≥ 10% more median goodput than shipped
in at least one scenario, with no scenario ≥ 10% worse.

## Results (median time to delivery complete; speed-up against shipped)

| scenario | shipped | 4× | 8× |
|---|---|---|---|
| +2 dB, 20 kB | 105 s | 77 s (1.35×) | 44 s (2.40×) |
| +4 dB, 3 kB / 20 kB | 23 / 62 s | 1.50× / 1.57× | 2.11× / 1.66× |
| +6 dB, 3 kB / 20 kB | 21 / 51 s | 1.98× / 1.71× | 1.99× / 1.66× |
| +8 dB, 3 kB / 20 kB | 15 / 40 s | 1.41× / 1.40× | 1.42× / 1.31× |
| +10 dB, 3 kB / 20 kB | 14 / 38 s | 1.04× / 1.02× | 1.07× / **0.85×** |
| +12 dB, both | 13 / 33 s | 1.00× | 1.00× / 0.99× |

* **The 8× arm fired its falsifier**: 15% slower at +10 dB with 20 kB, where the session leaves
  rung 4 for faster rungs and pays the 4.4 s frames in the transitions. Its sessions also close
  later (median session end up to +11 s), because every turn waits on a longer frame.
* **The 4× arm passes**: 1.0–2.0× faster delivery from +2 to +10 dB, no scenario worse, session end
  no later than shipped in any scenario.

## Reading

On its own regime rung 4 with a 4× codeword moves delivery 1.35–1.98× faster across +2…+8 dB@4k at
no cost elsewhere (`sim`). Its FER ≤ 0.10 crossing on `good` drops 0.92 dB (chain), short of the
1.5 dB G1 asks of rung 4 on `good`; the 8× code would clear it but fails the session test. A
ladder change (k, frame and `rate_idx` semantics) is an owner gate; on-air evidence is none.
