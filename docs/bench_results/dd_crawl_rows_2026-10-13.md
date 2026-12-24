# The robust DD retry's crawl-surface rows on all five channels, and a candidate surface (2026-10-13)

Dated record; not edited after the fact. Evidence class `sim` (the crawl FER surface's channels:
`static` = `radio.tnc.make_hf_channel`, `good` 0.5 ms / 0.1 Hz, `moderate` 1 ms / 0.5 Hz, `poor`
2 ms / 1 Hz, `flutter` 0.5 ms / 10 Hz; 8 Hz dial, own acquisition, real DATA frames). It prepares the
owner's call on re-declaring the robust floors
([`mirror_release_refined_2026-10-13.md`](mirror_release_refined_2026-10-13.md)): selection reads
the crawl surface on every channel, not only `moderate`.

**Method.** `scripts/run_dd_retry_surface.py --grid crawl`:
* 256 paired seeds per crawl grid point, retry off/on;
* the range comes from each committed row's transition, 3 dB deeper for the retry, and is extended
  until the deepest points read FER ≥ 0.99 (the surface file's own clamp rule).

`scripts/emit_dd_crawl_candidate.py` splices the `dd` rows into
`results/dd_retry_surface/fer_surface_crawl_dd_candidate.py`. **The shipped surface is unchanged.**
All 20 rows pass the clamp.

**FER ≤ 0.10 crossings, dB@4k** (paired frames the retry lost: 0 in every row):

| rung | channel | committed | shipped (this run) | with the retry | gain |
|---|---|---|---|---|---|
| 16 | static / good / moderate / poor / flutter | −15.25 / −8.60 / −11.85 / −12.83 / −13.51 | −15.59 / −8.63 / −11.97 / −13.31 / −13.91 | −17.62 / −9.98 / −14.11 / −15.63 / −13.91 | +2.03 / +1.35 / +2.14 / +2.32 / 0.00 |
| 19 | same | −13.60 / −9.50 / −11.16 / −11.38 / −11.60 | −13.72 / −9.77 / −11.38 / −11.41 / −11.64 | −14.66 / −10.84 / −12.42 / −12.40 / −11.72 | +0.94 / +1.07 / +1.03 / +0.99 / +0.08 |
| 20 | same | −7.14 / −1.33 / −3.25 / −2.46 / −5.04 | −7.38 / −1.41 / −3.33 / −2.86 / −5.16 | −9.34 / −4.97 / −5.92 / −4.73 / −5.16 | +1.96 / **+3.56** / +2.59 / +1.86 / 0.00 |
| 21 | same | −10.02 / −5.21 / −7.24 / −7.10 / −8.15 | −10.17 / −5.32 / −7.42 / −7.47 / −8.31 | −12.20 / −6.97 / −9.94 / −9.71 / −8.31 | +2.03 / +1.65 / +2.52 / +2.24 / 0.00 |

**Reading.**
* The retry gains on every channel but `flutter`: about +1 dB on rung 19 and +1.4…+3.6 dB on 16/20/21.
* On `flutter` (10 Hz) it gains nothing and loses nothing. The channel turns over many times inside
  the 0.3 s fit window, and the CRC gate makes the retry a no-op; it costs only the CPU of the
  failed passes.
* **Fidelity.** This run's shipped arm sits 0.03–0.48 dB deeper than the committed rows on every
  row, never shallower. The committed surface (400 blocks, random bits, measured 2026-09-17 and
  2026-09-25/28 on older receivers) is slightly conservative. Four rows differ by more than 0.3 dB.
  Whether the cause is receiver changes since then (fine timing, edge-lock guard, passband) or the
  frames is not separated.
* Ready for the owner: on a yes, the re-declaration is a splice of these rows (`--splice-into`'s
  shape) plus the four floors at their `moderate` crossings: −14.1 / −12.4 / −5.9 / −9.9 dB.
