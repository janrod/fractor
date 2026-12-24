# Rung 19 crosses the ionosphere — 20 bit-exact decodes, and the fan-out defect that nearly hid them

**Evidence class:** `real-HF` · 14.118 MHz, IC-7300 into an HF vertical, JST morning
(22:00–23:45 UTC 2026-09-22). Six sessions, `scripts/run_active_sounding.py`.

**Power, corrected 2026-09-23.** These sessions recorded no forward-power reading — the meter
plumbing landed afterwards — and the rig was set to 80 W *rated PEP*, not 80 W average. At the
same `--tx-peak 0.45` and drive 1.00, the transmitter was later measured radiating **42.2 W
average at rung 16 and 33.8 W at rung 19**, so this session's loudest step is ~3 dB below the
power figure earlier versions of this document quoted. Two consequences run through what
follows and are marked where they land: `transmit_chain_2026-09-23.md`.

## The headline

**The mid-ladder rung flies.** Rung 19 — the `payload_m=32` split-baud rung built and
re-pointed the previous night, 56.51 bps at a −11.0 dB@4k floor — decoded **bit-exact over a
real ionospheric path, 8 times, at two independent receivers**, deepest at **−10.1 dB@4k
in-burst**, within 0.9 dB of its declared floor.

Rung 16 decoded **12 times**, deepest at **−14.7 dB in-burst — 3.7 dB BELOW its declared
−11.0 dB floor**, reproducing the 2026-09-21 finding that these floors run conservative on
real paths, now at two new receivers.

**20 bit-exact decodes in total.**

| receiver | ~km | rung 16 | rung 19 |
|---|---|---|---|
| daegu | 1100 | 6 | 6 |
| philippines | 2900 | 5 | 1 |
| loganlake_bc | 7633 | 1 | 0 |
| chelan_wa, halfmoonbay, hawaii, chiba, others | 40–8300 | 0 | 0 |

## The defect that came first, and nearly cost the session

**The opening session — 24 receivers, 18 frames, 518 MB — produced ZERO decodes**, and would
have been written up as a propagation null.

It was not propagation. The tone preflight had already confirmed RF on the air (tokyo heard
it at **+21.2 dB over its own noise floor**), and the *local* receiver 40 km away recorded
770 s of flat noise — no bin anywhere more than **+1.3 dB** above its median — while a
*simultaneous second connection to the same host* saw the preflight tone at +27 dB.

Cutting the roster from 24 receivers to 4 produced decodes immediately, and every session
after it. The working 2026-09-21 session had used **4 receivers and 1 block**; nothing else
about the script had changed.

Two distinct failure modes, both real:

* **Fan-out scale.** At 24 receivers, 16 wrote plausible-looking band noise containing none
  of our signal. At 4, captures contain it.
* **Individual receivers hang.** 8 of 24 connected, reported "recording 770 s", and wrote
  **zero bytes**; `hokkaido` and `korea` did the same at a roster of 4, so this is not purely
  a scale effect. The roster needs a liveness check, not just a cap.

**`--allow-nogps` produced the result.** `daegu` — the receiver that decoded both rungs in
every session it recorded — is filtered out of the default roster by a GPS-lock check. That
lock distinguishes path Doppler from receiver-oscillator drift and is **irrelevant to whether
a frame decodes**. It has silently dropped the best receiver before (`GPS filter dropped the
closest receiver`, 2026-09-21).

## The drive ladder, at daegu — and why it is not a power ladder

Six drives at one receiver, both rungs keyed ~40 s apart at each:

| drive | rung 16 | rung 19 |
|---|---|---|
| 1.00 | ✓ −4.9 | ✓ −4.5 |
| 0.35 | ✓ −5.2 | ✓ −7.8 |
| 0.25 | ✓ −5.1 | ✓ −3.7 |
| 0.18 | ✓ −3.0 | ✓ −4.9 |
| 0.13 | ✓ −8.6 | ✓ **−10.1** |
| 0.10 | ✓ **−14.7** | ✗ |

(`snr4k_inburst_db`; valid only on a frame that decoded.)

**The drive column is an audio-amplitude setting and it compressed.** Measured the next
morning at the same `--tx-peak 0.45`, the ALC gives back most of what the attenuator takes:
rung 16 read 42.2 W at drive 1.00 against 31.2 W at drive 0.25, which is **1.3 dB where the
nominal is 12.0**. The full 1.00 → 0.10 span here reads as 20 dB of attenuation and is closer
to 8, with the four loudest rows nearly level in transmitted power. So the brackets this table
implies are **softer than they look**, and the deepest rows carry most of what range there is.
`transmit_chain_2026-09-23.md` §2.

That also absorbs part of a reading this document previously gave entirely to propagation: the
in-burst SNR does not track drive monotonically — −3.0 dB at drive 0.18 against −4.9 at 1.00 —
and with only ~1.3 dB of real attenuation across the top of the ladder, most of that spread is
the path moving rather than a non-monotonicity to explain. The 5–7 dB/hour movement the
2026-09-21 contact measured is still the right frame for it; the attenuator simply never
supplied the contrast this table's left column claims.

## Does rung 19 hold where rung 16 does? Suggestive, NOT established

Both share a −11.0 dB declared floor. Across all six sessions, in pairs where the two rungs
were keyed at the same receiver and the same drive and exactly one decoded:

    rung 16 survived  5        rung 19 survived  1        McNemar two-sided p = 0.219

**That is not significant at n = 6** and must not be quoted as a result. What can be said:
rung 16's two deepest decodes are −14.7 and −14.2 dB, below its floor; rung 19's deepest is
−10.1, above it. At daegu, where the path was strong, the two are indistinguishable — 6 for 6
each.

Two mechanisms are available if the effect is real, and the second was not known when this
comparison was run. Rung 19's key-down is **25.56 s against rung 16's 14.60 s**, so it spans
far more of a fading path, and `ccir_moderate` holds its statistics constant across a burst so
simulation cannot see it. Separately, rung 19 was radiating less: at identical commanded
`RFPOWER` and identical audio amplitude it delivers 0.9 dB less average power than rung 16,
consistently, 5 of 5 steps (`transmit_chain_2026-09-23.md` §5). **The head-to-head above was
therefore never run at equal power**, and that confound points the same way as the observed
difference, so it cannot be set aside as noise. That is a hypothesis with two plausible
mechanisms and six discordant samples, not a finding. The falsifier is more pairs at marginal
SNR with the power difference removed — `--drive-as-rf-power` per rung, or an audio level
trimmed to equal measured watts.

## What this does NOT establish

* **One direction, one band, one morning.** No two-way exchange, no ARQ, no turn-taking. The
  multi-frame burst protocol is still untestable on air — both rungs are `max_burst_frames=1`.
* **No channel parameters.** Every decode is far below `MIN_CORRELATION`, so no delay spread,
  Doppler spread or scattering function was extracted. The decodes come from the rung's own
  acquisition, not from `align_known_signal` — *the receiver is the gate, not the correlator.*
* **Rung 19 is not yet shown below its floor**, only within 0.9 dB of it.
* **No transmitted power was recorded in any of these sessions**, so every SNR here is
  referenced to a drive setting rather than to watts, and no absolute link budget can be built
  from them.
* The `snr4k_inburst_db` values on **failed** blocks (−15 to −19 dB throughout) are
  meaningless — that estimator is only valid on a CRC-valid frame.
* Decodes concentrate at **1100 km**; the 7600–8300 km paths that worked at 22:15 UTC were
  closed by 23:35, so path length and time of day are confounded here.
