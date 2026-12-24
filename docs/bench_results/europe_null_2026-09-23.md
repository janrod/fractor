# The 15 m Europe null — the probe prices the path and cannot see the receiver

**Evidence class:** `real-HF`. Station JA1CALL, Tokyo PM95tq, IC-7300 into a centre-coil
loaded whip. 21.080 MHz, 2026-09-23 11:09–11:20Z (20:09–20:20 JST).
Session `results/active_sounding/20260923T110926Z`.

## The result

**0 of 18 blocks decoded bit-exact.** Five rungs keyed at 100% commanded RF power to four
European KiwiSDRs; nothing recovered anywhere.

| receiver | km | rung 7 | rung 8 | rung 9 | rung 16 | rung 21 |
|---|---|---|---|---|---|---|
| germany_8929km | 8929 | — | — | — | — | — |
| italy_9680km | 9680 | — | — | — | — | — |
| uk_9508km | 9508 | — | — | — | — | — |
| italy_9563km | 9563 | — | — | — | n/a | n/a |

`italy_9563km` stopped at 356 s of a 437 s recording — the mid-session dropout failure
mode, so its last two blocks were never captured.

## Why this session proves nothing about the rungs under test

**The control rung failed too.** Rung 16 is the known-good: it has decoded 3.3–3.7 dB
*below* its declared −11.0 dB floor at four independent receivers, and it set the
9212 km record at Palmerston North earlier the same day. Here it failed at all four
European receivers.

When the control fails everywhere, the session measures the receivers and the path, not
the rungs. So this flight is **not** evidence about rung 9, and **not** evidence about
rungs 7/8 to Europe:

* **Rung 9 remains un-flown in evidence terms** despite a 170.7 s key-down — the floor
  family's longest transmission to date and its first ever, returning nothing decodable.
* Rungs 7/8 to ~9600 km stays an open question. Their only real-path evidence remains the
  Philippines at 2900 km.

The `snr4k_inburst_db` figures (−14.6 … −31.6 dB) are all on *failed* blocks, where by the
standing convention they read the band rather than our signal. They are not a level
measurement of this station.

## What it does establish

**The sharpest instance yet of the A5 limitation: the FT8 probe prices PATHS and cannot
see the RECEIVER.** Three hours earlier the same station's FT8 CQ drew 180 reports on this
band, 114 of them European, with IK4LZH (Italy, 9686 km) at **+1.0 dB@4k** — above rung 8's
+0.0 floor. Real amateur stations on essentially these paths heard us well. Four European
KiwiSDRs on the same paths, in the same hour, recorded noise.

The gap is the receiver population, not the ionosphere. It reproduces the standing
KiwiSDR finding (10–15 dB below real stations) at maximum range, and it reproduces A5's
15 m note from the losing side: every 15 m DX leg the probe put above a rung floor was
`Limits`-flagged and therefore unrecordable, so the four receivers that *could* be
recorded were by construction not the ones the probe had evidence about.

**It also reproduces A5's operating rule from the losing side.** This roster was picked
cleverly — four receivers, every one reasoned to from probe evidence, spread across a
single distance bin. It returned zero. Every decode this campaign has produced came from
a receiver carried for breadth, including the 9212 km record, which was set by a Kiwi
added only to fill a distance bin with no evidence about it at all.

## Cost

3.3 minutes keyed, 5 blocks, 11 minutes wall. One dropout. No orphaned `rigctld` or
`kiwirecorder`; the session closed clean.

## The control that confirms it — a re-probe 27 minutes later

The obvious alternative explanation is that the path closed between the 20:06 probe and
the 20:09 flight. It did not. A second FT8 probe at **20:36 JST**, at the same drive
(95.0 W mean against 95.3 — so the two are directly comparable), found the European tail
had **strengthened**:

| | 20:06 JST | 20:36 JST |
|---|---|---|
| reports | 180 | 142 |
| beyond 5000 km | 127 | 93 |
| legs at/above −11.0 dB@4k (rungs 16/19/21) | 21 | 12 |
| legs at/above +0.0 dB@4k (rung 8) | 1 | 1 |

CT1EHK (Portugal, 11 144 km) went **−3.0 → +5.0 dB@4k**, 8 dB up in half an hour, and is
the one leg above rung 8's coherent floor. F5HNQ, G4IRN, M0BEW and IK4LZH all sit −4 to
−9 dB@4k at 9500–9900 km, inside the floors of every robust rung we flew.

So at the hour of the flight, and for at least half an hour after it, European paths were
open to real stations at levels above our declared floors, while four European KiwiSDRs on
those same paths recorded noise. **The null is the receiver population and nothing else.**

## Round 2, and the control settles it

A second Europe attempt at 20:40–20:53 JST, on eight receivers chosen for **breadth**
(five countries, 9638–10 965 km) and on a selection axis never used before — the
directory's own `snr=` field, the receiver's measured band SNR. The four that failed in
round 1 all sat near 21; this set ran 13–29.

Two sessions were flown. The first carried **rung 9 — the floor family's first complete
on-air transmission**, 170.8 s keyed at 57.0 W. It was aborted by the operator at block 2
on a mistaken stuck-transmitter diagnosis (see "How the abort happened" below), but rung 9
itself transmitted in full and was captured. The second carried the control set 16/17/18/19.

| | rung 9 | rung 16 | rung 17 | rung 18 | rung 19 |
|---|---|---|---|---|---|
| portugal_10965km | — | — | — | — | — |
| spain_10575km | — | — | — | — | — |
| swiss_9740km | — | — | — | — | — |
| uk_9719km_snr29 | — | — | — | n/a | n/a |
| italy_9799km | — | n/a | n/a | n/a | n/a |
| france_9638km | — | n/a | n/a | n/a | n/a |

**0/6 on rung 9 and 0/14 on the control set.** Rung 16 failed at all four receivers that
captured it, reading −16.5 to −19.0 dB@4k of band.

**The control's failure is the finding, and it retires the rest.** Rung 16 has decoded
3.7 dB *below* its declared floor elsewhere and holds the 9212 km record. Where it fails,
nothing about a deeper or faster rung can be concluded. So:

* **Rung 9 remains unproven**, twice over. Two complete 170 s key-downs have now bought no
  evidence, because neither was heard by a receiver that could also hear the control.
* The `snr=` selection axis **does not work**: `wessex` at 29 read −16.5 dB, identical to
  receivers at 13–20. Noted so it is not tried again as a lever.

**Across two sessions and three hours, nine distinct European KiwiSDRs produced zero
decodes of any rung**, while FT8 from the same antenna at the same drive was heard by
142–180 stations, 93–127 of them beyond 5000 km, CT1EHK at **+5.0 dB@4k at 11 144 km**.
The measurement instrument, not the waveform and not the path, is what ends at Europe.

## How the abort happened, because the mechanism is reusable

The session's stdout was redirected to a file, so Python **block-buffered** it and the log
lagged reality by minutes. `tail -1` showed rung 9's in-progress line 160 s past the
block's planned duration; `ps %cpu` read 0.0, which is what a decaying average reports for
a process that legitimately sleeps through a key-down. Both readings were consistent with
a stuck 95 W transmitter, and neither was evidence of one — the block had in fact finished
normally at `done in 170.8 s`, matching its previous run to 0.1 s.

SIGINT rather than SIGKILL is why this cost four blocks instead of the session: the
process ran its cleanup, un-keyed, and wrote a manifest with rung 9's complete
`utc_key_on`/`utc_key_off`, which is what made the capture decodable afterwards.

The rule that follows: **a log is a report about reality written at the writer's
convenience, not reality.** Before calling a keyed run stuck, get evidence that is not the
log — the manifest's `utc_key_off`, a PTT readback, or a receiver capture showing carrier —
and launch anything to be watched live with `python -u`.
