# O5-2 on the radios, part 2: the reverse direction, a long message, and the deep regime (2026-10-23)

Dated record; not edited after the fact. Evidence class `RF-bench`. The three legs the first bench record left open
([`o52_pat_bench_2026-10-23.md`](o52_pat_bench_2026-10-23.md)). The setup is the same: Pat v1.0.0 on the laptop
through ssh port forwards, `fractor_tnc.py --radio` on each bench machine, 28.580 MHz into the dummy loads, and drive
calibration default-on.

**Callsigns.** The FTX-1F dialed as JA1CALL and the IC-7300 listened as N1CALL. Pat checks a Winlink account only on
the dialing side, and JA1CALL's is confirmed.

**Before the run.** The TNC now repeats `BUFFER` every 15 s while bytes are outstanding. Pat abandons a throttled
write or a flush after 60 s without a `BUFFER` line, and a deep turn can outlast that with the count unchanged.

## Results

| test | powers (RFPOWER) | path, dB@4k | connect | total | result |
|---|---|---|---|---|---|
| reverse: FTX-1F → IC-7300, short text | IC 0.078, FTX 0.5 | about +2 to +4 | 67 s | 3 min 44 s | delivered bit-exact; Pat exit 0; 26 FTX-1F key-downs, DATA on rung 11 |
| long: 20 kB of random bytes as an attachment, FTX-1F → IC-7300 | IC 0.078, FTX 0.5 | about +2 | 53 s | 14 min 30 s | delivered bit-exact (the B2F file, 20307 B); Pat exit 0; 116 key-downs, 28 DATA bursts on rung 11 |
| deep: FTX-1F → IC-7300, short text | IC 0 with preamp off, FTX 0.05 | −3 to −6 | 2 min 46 s (robust tiers) | message flushed at 21 min 48 s | delivered bit-exact; then Pat aborted its close (below), exit 1 |

"Bit-exact" means the received B2F file matches the sent one except for the two headers Pat adds to its own inbox
copy. Both PTTs read back 0 after each test. Afterwards both rigs were restored (IC-7300 0.078 with preamp 1, FTX-1F
0.5) and both bench repos to their committed tree.

## Findings

- **The deep close.** Pat's `conn.Close` gives the modem 60 s to answer `DISCONNECT` with `DISCONNECTED`, then
  aborts. On the deep path the over-the-air teardown takes longer: the peer's `FQ` reply, then DISCONNECT and ACK
  on robust rungs with 18–24 s frames. The message itself had been delivered and acknowledged.
  - **Fixed.** When the host asks to disconnect with every byte acknowledged, the TNC answers `DISCONNECTED` at once
    and the link finishes its teardown on its own (test `test_disconnect_answers_at_once_when_everything_is_acknowledged`).
  - **Not yet re-flown** on the radios.
- **Throughput with Pat is about 180 bps where rung 11 carries 1747 bps** (20 kB in 14.5 min).
  - **Mechanism.** Pat throttles itself to 7× its write size outstanding, and our `BUFFER` counts bytes until the
    peer acknowledges them. The count therefore stays high through every round trip, and each turn carries only 1–2
    frames.
  - **Hypothesis, not measured.** VARA's `BUFFER` may count only bytes not yet transmitted. Reporting it that way
    would let Pat fill full bursts, at the cost of a `BUFFER 0` that no longer means "delivered". That is a design
    choice, recorded as a follow-up.
