# Protosim gains a rung-dependent loss term, and the clean-link silence distribution is measured

**2026-09-25** · `sim` throughout (`arq/protosim.py`, git `d709756` plus the uncommitted S0
change this note documents) · C1 PRD stage **S0**, instruments only —
`docs/reference/prd_c1_fade_cliff_trigger.md` §4 S0(a)/(b). No production protocol code was
touched: `arq/link.py`, `arq/turn.py`, `arq/rate_control.py` are unchanged. Tests:
`arq/tests/test_protosim.py` (28 pass, 7 new).

## 1. The model — and what it is not

`Scenario.p_loss` erases every rung alike, which is why the 2026-09-25 C1 measurement could show
the controller failing to descend but could not price a fix: no rung was better, so a descent
had nothing to find (`c1_fade_cliff_measured_2026-09-25.md`, "What this does NOT establish").
Mercury's real ISI-limited path is the opposite — slow modes survive.

`IsiModel` (`arq/protosim.py`) adds a per-frame erasure that depends on the rung. **It is a
model, not a measurement.** Nothing in it was measured on any channel: the coherent surface was
measured on Watterson at 1 ms spread and the crawl surface on Doppler, and neither carries a
spread axis (C4). Every run stamps it `"kind": "model"` in `loss_model`.

The reasoning, which is the only thing that justifies its shape: an echo delayed by the spread
`tau` spills the energy of one symbol into the next. A receiver tolerates the echo inside a
window — the symbol period `T` for the non-coherent families (an echo shorter than a symbol
lands mostly on the same tone; longer, it lands on a *different* symbol's tone at full power),
and the equalizer span `n_taps * T` for the coherent family (beyond it the echo is
unrepresentable, the mechanism `timing_under_fading_2026-09-22.md` measured for even a
one-symbol miss). So

    spill(rung) = min(1, tau / window(rung))        p_isi(rung) = p_isi_loss * spill(rung)

Every input is read off the live `RungLink` — `PassbandModem.symbol_rate` and
`QAMTurboLink.cfg.n_taps` for the coherent rungs, `SplitBaudConfig.payload_baud` for the
split-baud rungs, the FSK `baud` for the floor rungs — never a table of rung numbers, the same
rule `StatRung` follows for airtime. At `isi_spread_ms = 7`, `p_isi_loss = 0.7`
(`c1_scenarios()[1]`, the C1 measurement's loss transferred to the coherent family):

| rung | family | payload symbol | window | spill | p_isi |
|---|---|---|---|---|---|
| 0–8 | coherent, 2000 Bd, 6 taps | 0.5 ms | 3.0 ms | 1.00 | **0.700** |
| 20 (198 bps) | split-baud, 200 Bd | 5.0 ms | 5.0 ms | 1.00 | **0.700** |
| 21 (99 bps) | split-baud, 100 Bd | 10.0 ms | 10.0 ms | 0.70 | 0.490 |
| 16, 17 | split-baud, 50 Bd | 20.0 ms | 20.0 ms | 0.35 | 0.245 |
| 19 (57 bps) | split-baud, 34.2 Bd | 29.3 ms | 29.3 ms | 0.24 | 0.168 |
| 18 | split-baud, 25 Bd | 40.0 ms | 40.0 ms | 0.18 | 0.122 |
| 9–15 | floor FSK, 12 Bd | 83.3 ms | 83.3 ms | 0.08 | 0.059 |

Two things the table says before any session runs. The whole coherent family shares one window,
so `p_isi_loss` *is* "the coherent loss" at any spread ≥ 3 ms — which is how a rung-independent
`p_loss` transfers. And **rung 20 is no refuge at a 7 ms spread**: its 5 ms payload symbol is
shorter than the echo, so under this model it is erased exactly like rung 8. The PRD's S2 names
rung 20 as the pre-agreed fade rung because it is the shallowest robust rung by floor; by symbol
period it is the most ISI-vulnerable robust rung, and 21 → 16 → 19 → 18 is the order of shelter.
That ordering is the model's, not a measurement, and it is the first thing a spread column on
the crawl surface would confirm or kill.

What it does **not** do: it does not model the equalizer's partial recovery inside its span, the
tap lead, Chase, or any interaction between spread and Doppler; a spread ≤ 1 ms double-counts
what the coherent surface already measured and is a mis-use; and the split-baud family's
acquisition preamble (24 Bd, 41.7 ms symbol) is not modelled separately — the erasure is of the
payload frame as a whole.

## 2. Opt-in, and exactly today's behaviour when off

The term draws from the generator only when active (`spread > 0 and p_isi_loss > 0`), and only
after the two standing draws survive — `and` short-circuits, so even the *count* of draws depends
on the outcomes, and the order is load-bearing. Proof, three ways:

* `test_isi_term_off_by_default_leaves_the_draw_stream_byte_identical` re-implements the
  pre-change draw loop verbatim and matches 1500 frames across five rungs, `ok` and `meas_db`
  both; a pre-change scenario dict without the new keys round-trips to the inactive term.
* `test_isi_term_off_leaves_a_whole_run_record_unchanged_and_labelled_as_a_model`: a default
  `run_one` and one with the fields set to 0.0 explicitly produce identical JSON.
* The whole default matrix regenerated — 8 scenarios × 24 seeds, 192 runs — against the
  pre-change `results/protosim_retx.json` (git `383acf5`): every pre-existing key identical in
  191 runs; three keys added (`loss_model`, `frames_isi_erased`, `silence`). The one delta,
  `rung_changes` 3 → 2 on (`fade+6-to-0@8s`, seed 23) with an identical keyed history, is
  reproduced by HEAD's **unmodified** `protosim.py`, so it belongs to `65466cc` (the rung-19
  floor revert, the only production change since `383acf5`), not to this change.

## 3. The F2 baseline: the prize is now in the channel, and nothing collects it

`c1_scenarios()` carries the pair the PRD's F2 needs, selectable by name and not in the default
matrix. 8 seeds, static +12 dB@4k, 3 kB:

| arm | complete | mean delivered | gave up | robust rung ever selected |
|---|---|---|---|---|
| `static+12-loss0.7` (rung-independent, the 2026-09-25 measurement) | 2/8 | 750 B | 6/8 | never |
| `static+12-isi7ms-0.7` (rung-dependent: 16/17/19/21 lose 0.12–0.49, coherent 0.70) | **0/8** | **0 B** | 8/8 | never |

The two arms are the same process on the coherent-only trajectory the controller actually
walks — 2/8 against 0/8 is seed noise (Fisher p ≈ 0.47), not a difference. That is the point:
sparing the robust rungs changes nothing today because nothing selects one from a reported
+12 dB (PRD §0.4, the ±10 dB clamp against a +1.0 dB handoff). Any S1/S2 trigger now has a
channel in which descending *can* pay, and F2's control (ratio ≈ 1.0 on the rung-independent
arm) is the same command with the other scenario name.

## 4. F1 — the clean-link silent-window distribution, and N

Every run now records `silence` per station: windows, in-session windows, silent in-session
windows (the event `feed_outer_loop` bills as `observe_silence`; the hook's count equals the
link's own `silence_steps` in all 416 runs of this note), the lengths of maximal runs of
consecutive silent windows, and the largest `TurnSession.retries` seen in session.
`python -m arq.protosim silence <run.json>` tabulates a matrix.

Default matrix at `p_loss = 0`, 32 seeds (`--p-loss 0`; the `loss0.2` row is dropped as a
duplicate). The F1 trio is the headline; the rest are FER-limited by construction and shown
for contrast:

| scenario (p_loss = 0) | station | in-session windows | silent | run lengths (len:count) | max run per session (run:sessions) | max `retries` |
|---|---|---|---|---|---|---|
| static+12 | initiator (DATA sender) | 74 | 4 (5.4%) | 1:4 | 0:28 1:4 | 1 |
| static+12 | responder | 106 | 5 (4.7%) | 1:3 **2:1** | 0:28 1:3 2:1 | 2 |
| static+4 | initiator | 84 | 11 (13.1%) | 1:11 | 0:21 1:11 | 1 |
| static+4 | responder | 116 | 7 (6.0%) | 1:5 **2:1** | 0:26 1:5 2:1 | 2 |
| drift+10 at −6 dB/h | initiator | 74 | 6 (8.1%) | 1:6 | 0:26 1:6 | 1 |
| drift+10 at −6 dB/h | responder | 106 | 2 (1.9%) | 1:2 | 0:30 1:2 | 1 |
| fade+6→−6@10s | both | 224 / 256 | 224 each | 7:32 | 7:32 | 7 (all 32 give up) |
| static−15-robust | initiator | 1615 | 89 (5.5%) | 1:20 2:13 3:6 4:2 5:2 7:1 | p95 = 4.4 | 7 |
| fade+6→0@8s | initiator | 198 | 100 (50%) | up to 7 | p95 = 7 | 7 |

**Mechanism — it is the surface, not the turn handoff.** The PRD §5.1 attributed clean-link
silence to "turn-handoff dynamics, not loss". Measured: across the trio's 96 sessions every one
of the 35 silent windows lies in a session with `frames_failed > 0`, and the 49 sessions with no
failed frame have no silent window at all. With `p_loss = 0` the only failure left is the FER
surface at the selected operating point, and the ladder selects at floor + 1 dB margin, where
the moderate surface reads **0.125 on rung 5 at +12** and **0.133 on rung 4 / 0.129 on rung 7
at +4** — a single-frame tail burst that fails is a window that decodes nothing. So silent
windows on a healthy link are the ladder's own FER, at the rate the surface predicts, and they
will not go away with a cleaner handoff.

**N.** On the DATA sender the longest clean-link run is **1**, in all 96 sessions of the trio;
the receiver reaches 2 in 2 of 96 (one each on static+12 and static+4). Hence:

* **N = 1 fails F1**: it fires in 12–34% of clean sessions (P(max run ≥ 1) per scenario).
* **N = 2 is the floor** — the Chase argument (first retry at the same rung so the combiner
  gets its look) says so independently — and it meets F1 on the sender side at 0/96 (upper
  95% bound ≈ 3.1%); on the receiver side it is 2/96.
* **Recommended N = 3** for S1's "resend at the anchor after N consecutive DATA timeouts": one
  run of margin above anything a clean link produced in either role, still 0/96, and it leaves
  four silent windows before the seventh-window give-up (`max_burst_retries = 6`) — fewer if
  §5(a) below is not fixed. Where a fade genuinely kills the rung, 3 is reached in every seed
  (`fade+6→−6`: 32/32 at 7).

## 5. Two findings for the PRD, both from the window log

**(a) `sess.retries` is not "consecutive DATA timeouts".** In the C1 arm, seed 1, the
initiator's `retries` went 1 → 2 → 3 on three silent CONNECTING windows, was **not reset** when
the CONNECT_ACK opened the session (the reset condition is a change in `_rx_buf`/`pending`,
`arq/turn.py`), and then climbed 4 → 7 on four in-session DATA timeouts before giving up. The
"seven-timeout" budget was four DATA timeouts long. S1 as written ("when `sess.retries ≥ N`")
would fire N − 3 DATA timeouts after a hard establishment; the trigger must count its own
in-session silent windows (the `silence.runs` this note adds are that count), and whether the
carry-over is itself a defect is a question for the owner — it is production behaviour and
was not touched here.

**(b) A model-free F2 arm already exists.** `fade+6-to--6@10s` at `p_loss = 0` gives up in
32/32 sessions with both stations at seven consecutive silent windows, on rungs 7/8 only,
delivering 0 B. At −6 dB the same FER model prices rung 19 at 0.000, rung 21 at 0.015 and
rung 16 at 0.000 (rung 8: 0.9999, rung 20: 0.997). No ISI term is involved: the report path
dies with the data path and the sender never learns (§0.2 of the PRD), while a rung that would
carry sits one wire-free fallback away. S2 can be priced on this arm with nothing modelled but
the surfaces the controller already selects on; the ISI arm is needed only for the
Mercury-shaped case where the SNR stays healthy.

## 6. Reproduce

    python -m arq.protosim run --seeds 24 --out regen.json                 # §2, diff vs results/protosim_retx.json
    python -m arq.protosim run --seeds 8 --scenario static+12-loss0.7 \
        --scenario static+12-isi7ms-0.7 --out c1_pair.json                 # §3
    python -m arq.protosim run --seeds 32 --p-loss 0 --scenario static+12 --scenario static+4 \
        --scenario drift+10-at--6dB/h --scenario fade+6-to--6@10s --scenario static-15-robust \
        --scenario fade+6-to-0@8s --scenario h6-static0 --out f1.json      # §4 (ran as two 16-seed halves)
    python -m arq.protosim silence f1.json

Overrides tag the scenario name (`static+12@p_loss=0`) so a record never reads as the matrix's
own. Run JSONs for this note are in the session scratchpad, not committed; every number above
regenerates from the commands.
