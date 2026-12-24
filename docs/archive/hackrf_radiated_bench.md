# HackRF radiated bench — radiated-safety preflight (physics)

> **SUPERSEDED — read this first.** The shared-clock / **2.4 GHz** / two-Pi setup
> this document originally described is **not** how the bench actually ran. The real
> bench was **915 MHz**, **free-running crystals**, on **Mac hosts** — clock-sharing
> was explicitly **ruled out** (see
> `bench_results/hackrf_clock_sharing_investigation.md`). The working recipe and the
> actual results are in `bench_results/ota_915_hackrf2hackrf_2026-08-22.md`.
> The **one still-valid part** of this file is the **radiated-safety preflight /
> power-budget math** below — that physics is unchanged and still applies. The dead
> runbook (clock-cable wiring, the 2.4 GHz shared-clock stage tables, the
> two-Pi-specific steps) has been removed.

The lesson to carry forward, in three lines:

1. Run the bench on **Mac hosts** (the reliable recipe — see the bench_results notes).
2. **Free-run the crystals** — do **not** share a 10 MHz clock; let acquisition
   recover the CFO (that is what the OTA acquisition path is for).
3. The **radiated-safety preflight math** below still governs any whip-to-whip test:
   pick a band/distance whose worst-case RX level sits well below the HackRF damage line.

---

## Radiated-safety preflight (the living content)

The safest RF test couples the two HackRFs **whip-to-whip through air** — there is no
cable between the antenna ports, so **no transmit can inject power into the receiving
HackRF**. The only coupling is the air gap, an attenuator that cannot be forgotten or
bypassed. The preflight decides whether a given band + distance is safe:

```
python scripts/run_hackrf_preflight.py --radiated <freq_MHz> <dist_m>
```

### Power budget

The air gap attenuates by free-space path loss, which grows with both frequency and
distance. Worst-case TX for a HackRF is **+15 dBm**; the RX front end is safe below
**−20 dBm** and damaged above **~0 dBm**. Received level at worst-case TX, over 2 m:

| Band | loss @ 2 m | worst-case RX | verdict |
|---|---|---|---|
| 144 MHz (VHF) | ~22 dB | −1 dBm | ✗ at the damage line — never |
| 433 MHz (UHF) | ~31 dB | −10 dBm | ⚠ below damage, no margin |
| 915 MHz | ~38 dB | −17 dBm | ⚠ near the safe line |
| 2.4 GHz | ~46 dB | −25 dBm | ✓ largest margin |

(+6 dB of pessimism is folded in for near-field / multipath. Numbers from
`radio/hackrf.evaluate_radiated`.) The higher the frequency / the greater the
distance, the larger the safety margin — and the HackRF's TX power actually *drops*
at higher frequency, so the real received level is even lower than the table. The
modem waveform is identical at any center frequency (it's just ~4 kHz of complex
baseband), so the choice of band is a **safety** choice, not a modem constraint.

**And we never run at worst-case TX anyway** — start every transmit at TX-VGA 0
(minimum, ~30 dB below max) with the **+14 dB amp OFF (`-a 0`)**, putting the real
received level far below the worst-case figures above.

### Safety rules

1. **Start at TX-VGA 0, amp OFF (`-a 0`) — always.** The preflight must say `CLEARED`
   before any transmit.
2. **No cable between the ANT ports, ever.** The air gap is the safety.
3. **Watch for clipping every ramp step; stop and step back the instant it clips.**
4. **Never enable the +14 dB amp** on a short radiated bench — there is no reason to
   add power at 2 m.
5. If anything reads hotter than expected, **increase distance first** — it's the
   free, instant way to add margin.
