# The band card's CPU cost, 2026-12-12 (UI review A7)

Dated record; not edited after the fact. Evidence class `sim`: an off-browser replay of the band card's work, no
station, no sound card, no radio. UI review A7 asks whether the band card's audio and I/Q demodulation, which run in the
UI's process, are heavy enough to move spectrum bins into the station. The review named the CM5 as the machine to
measure; it is offline (Tailscale, last seen 2026-12-11), so this reads the laptop and x86-box (an Intel i5-6500T, the
modest x86 of [the real-time record](realtime_x86-box_2026-12-11.md)). The CM5 is still owed.

**Instrument.** `scripts/measure_monitor_cost.py` on `main` `45fc4d86` replays `monitor.build_monitor`'s timers on a
synthetic band (noise and a carrier):

- the station's audio tap at 5 events a second, its JSON encode charged to the station;
- the UI's decode of each event and its spectrogram update;
- the waterfall and spectrum render at 12 a second;
- the constellation (the modem's receive front end over 0.5 s, then a JPEG) at 5 a second;
- the occupied-bandwidth readout at 2 a second.

The result is CPU seconds per second of display (`time.process_time`; 1.0 would be one core fully spent): 3 runs of
30 s, the median, BLAS pinned to one thread. A run is NOT VALID if a timer drew nothing. `--no-constellation` runs the
card as it is by default since U6 (merged 2026-12-12): the constellation hidden and its timer idle.

| machine | constellation | station CPU s/s | UI CPU s/s | drawn in a 30 s run |
|---|---|---|---|---|
| laptop (Apple M2 Max, Python 3.13.15) | shown | 0.0006 | 0.0205 | 150 waterfalls, 147 constellations, 59 readouts |
| laptop | hidden (default) | 0.0006 | 0.0150 | 150, 0, 59 |
| x86-box (i5-6500T, one core by `taskset`, Python 3.11.18) | shown | 0.0010 | 0.0409 | 150, 147, 59 |
| x86-box | hidden (default) | 0.0009 | 0.0287 | 150, 0, 59 |

## What it says

On x86-box the band card costs 2.9% of one core by default and 4.1% with the constellation shown. The station's half is
under 0.1%. The constellation is about 30% of the UI's cost on both machines, so U6's default saves that much while the
card is open. For scale, x86-box decodes every rung's worst case at most 0.277x real time on the same core. Moving
spectrum bins into the station would save the UI's spectrogram update, while the waterfall render and its JPEG would
stay in the UI. How the remaining cost splits between the two was not measured.

This is a hypothesis until the CM5 reads the same way: a Pi 5's core is slower than the i5's, and the CM5 runs the
station too. The question for the CM5 is whether 3–4% there grows into a share that delays a decode window.
