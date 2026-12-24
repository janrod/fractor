# The two-machine bench, first sessions — 2026-09-30 (`RF-bench`)

Step 5 of the field plan: the FTX-1F's station moved to a second computer (the Mac Mini,
`bench-a.local`, driven over ssh by `two_station_exchange.py` with
`REMOTE_FTX1F=bench-a.local:Dev/fractor-bench`), the IC-7300's stayed on this one. Both
stations at the same commit (`b786eee`, enforced by the harness), 28.580 MHz, dummy loads,
interlock `dummy`, receivers IC-7300 ATT 20 / RF 1.0 and FTX-1F ATT 12 / RF 1.0, drive IC-7300
0.0585 / FTX-1F 0.15, no HackRF, AirSpy control capture on. 8 kB each way, detected ACK at its
shipped default (on).

## Run 1 — failed, and why: macOS gives an ssh-started process silence

Both directions delivered 0 B. The IC-7300 decoded the Mac Mini's CONNECT at +17.5 dB and
answered, so the Mac Mini TRANSMITTED correctly; the Mac Mini's station decoded nothing in any
window. Its failed-receive dumps were **exact digital zeros** (1 distinct sample value), and a
2 s recording over ssh returned 0 of 96 000 non-zero samples on the FTX-1F codec **and on an
unrelated USB microphone** — the macOS microphone permission, which silences a process with no
microphone grant instead of raising an error. The codec was unmuted (input volume 0.33) and the
owner could see the FTX-1F receiving. **Fix:** the remote station now runs inside a tmux session
started from Terminal on the Mac Mini (`~/fractor-mic-setup.sh`, once), which carries Terminal's
microphone permission; through that path the same recording is 95 601 / 96 000 non-zero at
−49.7 dBFS. The harness refuses to start without the session.

## Run 2 — both directions delivered

| direction | delivered | wall | key-downs | retx | SNR heard (CONNECT) |
|---|---|---|---|---|---|
| A: IC-7300 (here) → FTX-1F (Mac Mini) | 8000 B, bit-exact | 101 s | 10 / 10 | 4 / 0 | +20.8 dB at the FTX-1F |
| B: FTX-1F (Mac Mini) → IC-7300 (here) | 8000 B, bit-exact | 84 s | 9 / 9 | 0 / 0 | — |

**Detected ACK across two machines: 7 keyed, 7 heard, 7 accepted, 0 rejected** (3 in A, 4 in B).
Turnarounds ran slightly over the 0.5 s slot (medians 0.52–0.64 s, worst 1.19 s), inside the
1.0 s guard, no late reply. Each direction ran on rung 5 after one climb.

**Run 2's 4 retransmissions were the owner's dictation on this Mac, not the link.** The AirSpy
shows the IC-7300's transmitted level sagging 3.7 and 3.1 dB within bursts 2 and 3 — the only
two bursts that lost frames (6/8, 7/8), and the only two not flat (every other burst 0.3–1.0 dB
spread). macOS lowers other apps' audio output while dictation listens.

What this proves: the protocol runs across two independent computers with no shared clock,
audio device or process — the configuration a field station is. What it does not: a weak path
(these legs were strong, +14…+21 dB), and the drive trim is still single-machine only
(`keyed_capture` refuses a remote rig), so the weak-path set across two machines needs drive
set from the stations' own per-window SNR.

## Ten repeats (plus one) — the quantitative answer, 2026-09-30 evening

Identical configuration to run 2, back to back, `main` `cd4ecad` on both machines. Run 8 is
**invalidated** (owner dictating on this Mac during it; `ten/INVALID_run08_owner_mic_in_use`) and
an eleventh run was queued in its place. So 10 valid runs, 20 directions, 160 kB:

| | directions | delivered | retransmissions | frames decoded |
|---|---|---|---|---|
| runs 1–7, 10, 11 | 18 | 18 × 8000 B, bit-exact | **0 in every one** | 56/56 in every one |
| run 9 | 2 | 2 × 8000 B, bit-exact | A 0, **B 24** | A 56/56, B 59/80 |

Wall time 83–96 s per direction (median ≈ 86 s), 9 key-downs each, every session on rung 5.

**Run 9's B direction is a bench-coupling event, not the protocol.** Around 21:06 both radios'
signals at the AirSpy dropped together — the IC-7300 by 8 dB (32 → 24), the FTX-1F by 10 dB
(63 → 53), each station's reported SNR by ~5 dB — and inside run 9 B the FTX-1F's bursts swung
14–17 dB mid-transmission. Two transmitters on two computers cannot lose level together from a
software cause; what they share is the physical coupling (cables, dummy loads, the AirSpy's
pickup). The FTX-1F's power setting was 0.3 W in every run (read back at each start) and its
supply read 12.3 V afterwards, so it was not the radio. Runs 10 and 11 were flat again at the
new, lower level (±0.3–0.6 dB) with 0 retransmissions. The link rode it out: the sender stepped
down to rung 7, took 126 s against ~86, and delivered all 8000 B bit-exact.

**The correlation, stated at its evidence:** in run 2 the two lossy bursts are exactly the two
whose on-air level moved (≥ 3 dB spread) and every flat burst decoded 8/8; in the nine clean
valid runs every burst was flat and nothing was lost. Run 9 B fits the same pattern — its
lossy windows fall in the stretch where three bursts swung 14–17 dB — but its bursts could not
be paired one-to-one (two keyed bursts produced no receive record), so it supports the
correlation rather than proving it. The converse does not hold: two run-9 A bursts moved
7–8 dB and still decoded 8/8 at that direction's higher margin.

Reproduce: `ten/run*/`, `scratchpad/ten_analyze.py` (per-burst AirSpy level spread and slope).

## Weak path across two machines — 2026-10-02 (`RF-bench`)

Topology reversed from the 09-30 runs: FTX-1F on the laptop (5 W, external power, ATT 0), IC-7300 on
the Mac Mini (4.7 W, ATT 0), dummy loads far apart, **no added noise** — each leg is weak because
little of the transmitter reaches the other receiver, against the receivers' own noise. Drive 0.15
both. Legs measured first: FTX-1F → IC-7300 ≈ −0.5…+2 dB@4k (energy-measured; a tone sweep showed
the S-meter cannot see these levels), IC-7300 → FTX-1F ≈ 0…+1 dB from the stations' own logs.
Shipped defaults (detected ACK, short-control switches, timing retry). 6 runs × 8 kB × both ways.

| direction | delivered | wall, median (range) | retransmissions per run |
|---|---|---|---|
| A: FTX-1F → IC-7300 | **6/6, 8000 B bit-exact** | 118 s (107–212) | 27, 0, 40, 8, 0, 0 |
| B: IC-7300 → FTX-1F | **6/6, 8000 B bit-exact** | 144 s (143–195) | 8, 18, 0, 0, 0, 0 |

**12/12 directions delivered.** The rate controller worked the margin: direction A climbed to
rung 7 (1269 bps) whenever the path allowed and fell back to rung 8 when it faded; B stayed on
rung 8. **Detected ACK on a ~0 dB real-radio path: 52 keyed, 49 heard (94%), 49 accepted,
0 rejected** — the first kill-rule data from a weak path, and no false alarm.

Two harness defects found and fixed on the way (both instruments, ungated): `preamble_ab.decode`
crashed applying the robust timing search to a coherent rung; and the remote-station watcher
found the station by a command-line pattern that also matched the watcher's own shell, so a stop
orphaned its `tail` and held the ssh open (the first attempt's run 1 hung after the FTX-1F gave up
at 2.7 W on the reverse leg). Liveness and stop now use the PID the launcher records; the stop
path was exercised deliberately (a 25 s initiator limit) and returned cleanly.
