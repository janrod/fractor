# Jurisdiction survey: where a 2.5 kHz HF data mode may transmit, and how each regulator measures it

**Status: research, 2026-10-17. Option C (region-parameterized band plan), owner GO the same day**
([`../DECISIONS.md`](../DECISIONS.md): "survey, go for C, this is all public info"). BACKLOG O-jur,
[`roadmap_worldwide_standard.md`](roadmap_worldwide_standard.md) Phase 1 (P1.1–P1.5). Every row below was
read from the primary text at the URL in §8 unless it says otherwise. The UK is not read: Ofcom's
licence documents sit behind a Cloudflare challenge (HTTP 403), and a secondary copy is not a
substitute. Japan is the existing `radio.band_plan.JA_SEGMENTS`, not re-read today.

## 1. What Fractor emits

The shipped waveform (2000 Bd, RRC β = 0.35), each convention computed from 40 000 symbols of the
rung's own modulator (`modem.spectrum`'s method, Welch, rungs 0 / 8 / 22 / 25, 2026-10-17, `sim`):

| convention | from the geometry | through the IC-7300's PA, 5–100 W (`RF-bench`, [A1](../bench_results/a1_emission_through_pa_2026-09-27.md)) |
|---|---|---|
| spectral mask, 26 dB below the PSD peak (what `modem.spectrum` calls −26 dB) | 2637–2648 Hz | 2520–2550 Hz |
| power ratio, outside ≥ 26 dB below inside (99.75% containment) | 2469–2471 Hz | unmeasured |
| 99% power | 2338–2342 Hz | 2330–2400 Hz |
| −6 dB mask | 2109–2168 Hz | unmeasured |

The project's "−26 dB" figure has always been the spectral mask. That is Canada's definition. The
FCC's §97.3(a)(8) text is the power ratio, which reads 180 Hz narrower here, so the US claim holds
with more margin than quoted, from the geometry. Through the PA, spectral regrowth would have to put
more than 0.25% of the power beyond ±1400 Hz to cross 2800 Hz; the PA's 99% width sits within 60 Hz
of the geometry's.

Emission class **J2D**: single sideband, suppressed carrier, a digital subcarrier, data. The FCC lists
J2D as a data emission (§97.3(c)(2)), and Canada's 60 m channels name `2K80J2D`.

## 2. Measurement conventions — the same signal reads differently per regulator

| jurisdiction | what is measured | HF limit for this mode | Fractor against it |
|---|---|---|---|
| USA, 47 CFR §97.3(a)(8), §97.307(f)(3) | power ratio: the band outside which mean power is ≥ 26 dB below the in-band mean | 2.8 kHz in the RTTY/data segments | 2470 Hz geometry (the mask figure, 2520–2550 Hz through the PA, is the conservative bound): fits |
| Canada, RBR-4 Issue 3 §4 (July 2022) | spectral mask: the band occupied at 26 dB below the signal's **maximum amplitude** | 6 kHz on 160/80/40/20/17/15/12 m; **1 kHz on 30 m**; 20 kHz on 10 m; 2.8 kHz on the 60 m channels | 2520–2550 Hz through the PA: fits everywhere but 30 m |
| Australia, Amateur Stations Class Licence 2023 (F2023L01648), Sch. 2 | **necessary bandwidth** (ITU RR Appendix 1) | ≤ 8 kHz on 3.776–3.800, 7.100–7.300 and 10.100–10.150 MHz; elsewhere a PSD limit above 8 kHz | fits |
| Germany, AFuV Anlage 1 (BGBl. 2024 I Nr. 175) | **belegte Bandbreite** (occupied bandwidth; the ITU 99% definition, not defined otherwise in AFuV §2) | 2.7 kHz on 160–12 m and 60 m; **800 Hz on 30 m**; 7 kHz on 10 m below 29 MHz | 2336 Hz: fits everywhere but 30 m |
| Japan, 告示第80号 (JARL plan in force 2023-09-25) | 占有周波数帯幅 (99% power) | ≤ 3 kHz in 狭帯域 segments; **≤ 2 kHz on 10 MHz** | 2336 Hz: fits everywhere but 30 m (already refused) |
| IARU Region 1 HF band plan (effective 2020-10-16), voluntary | "max. bandwidth"; the plan's text does not define the measurement | 2700 Hz segments | fits at −26 dB (2648 Hz) |
| IARU Regions 2 (Sept 2020) and 3 (R3-004 rev.2, Nov 2024), voluntary | "maximum spectral width (−6 dB points)" | 2700 Hz segments | 2109–2168 Hz geometry: fits |

**Thirty metres is closed to Fractor in Canada, Germany and Japan**, and open in the USA and Australia.

## 3. Where data may go (HF and 6 m)

* **USA** (§97.301 by licence class, §97.305(c) by emission; RTTY/data segments, 2.8 kHz):

  | class | 80 m | 40 m | 30 m | 20 m | 17 m | 15 m | 12 m | 10 m |
  |---|---|---|---|---|---|---|---|---|
  | Extra | 3.500–3.600 | 7.000–7.125 | 10.100–10.150 | 14.000–14.150 | 18.068–18.110 | 21.000–21.200 | 24.890–24.930 | 28.000–28.300 |
  | Advanced | 3.525–3.600 | 7.025–7.125 | 10.100–10.150 | 14.025–14.150 | 18.068–18.110 | 21.025–21.200 | 24.890–24.930 | 28.000–28.300 |
  | General | 3.525–3.600 | 7.025–7.125 | 10.100–10.150 | 14.025–14.150 | 18.068–18.110 | 21.025–21.200 | 24.890–24.930 | 28.000–28.300 |
  | Technician, Novice | CW only (§97.307(f)(9)) | CW only | — | — | — | CW only | — | 28.000–28.300 |

  Also 60 m (5.332, 5.348, 5.3515–5.3665, 5.373, 5.405 MHz; data allowed, 2.8 kHz, §97.307(f)(14)) and
  6 m for every class from 50.1 MHz (20 kHz authorized). In Region 2 the 40 m data segment's upper edge
  is 7.125 MHz.
* **Canada** (RBR-4 Schedule I): no mode sub-bands in law. Every band 160–10 m to every
  qualification, within the widths of §2; 30 m excluded by its 1 kHz limit; 60 m on the five channels.
  The RAC band plan is voluntary and not read.
* **Australia** (Schedule 2): no mode sub-bands in law. Foundation: 3.500–3.700, 7.000–7.300,
  21.000–21.450, 28.000–29.700 MHz at 10 W pX. Standard: also 14.000–14.350 MHz and 50–54 MHz, 30 W pY
  for any emission but J3E/R3E. Advanced: 1.800–1.875, 3.500–3.700, 3.776–3.800, 7.000–7.300,
  10.100–10.150, 14.000–14.350, 18.068–18.168, 21.000–21.450, 24.890–24.990, 28.000–29.700 MHz at
  120 W pY. The WIA band plan is voluntary and not read.
* **Germany** (Anlage 1): no mode sub-bands in law. Class A: every HF band except 30 m for this mode,
  750 W PEP on most. Class E: 160, 80, 15 and 10 m at 100 W PEP. Class N: 10 m at 10 W ERP. 60 m:
  5351.5–5366.5 kHz at 9.14 W ERP. The DARC follows the IARU Region 1 plan (voluntary).
* **Japan**: `JA_SEGMENTS` (JARL, 2023-09-25), the 狭帯域 segments.
* **IARU segments for wide data and automatic stations** (voluntary, 2700 Hz):

  | | 80 m | 40 m | 20 m | 17 m | 15 m | 12 m | 10 m |
  |---|---|---|---|---|---|---|---|
  | Region 1 (digimodes and ACDS) | 3.600–3.620 | 7.050–7.053 (and 7.053–7.060 digimodes) | 14.101–14.112 | 18.111–18.120 | 21.110–21.120 | 24.931–24.940 | 28.300–28.320 |
  | Region 2 (ACDS) | 3.600–3.625 | 7.050–7.053 | 14.101–14.112 | 18.111–18.120 | 21.110–21.120 | 24.931–24.940 | 28.300–28.320 |

  Region 3 (R3-004 rev.2) welcomes a 2.5 kHz data mode clearly only on 80 m (3.535–3.600, 3.600–3.775
  and 3.800–3.900 MHz, "Digi modes") and 40 m (7.040–7.200 MHz, "All modes"). Its 2700 Hz segments on
  20, 17 and 15 m (14.100–14.112, 18.095–18.110, 21.110–21.125 MHz) read "CW, Narrowband – Digimodes",
  so the plan does not foresee wide data there; 14.112–14.250 is "CW, Phone". Japan's legal plan,
  not the R3 plan, is what binds a Japanese station.

## 4. Identification

Fractor today: the first key-down of a session is a CONNECT or CONNECT_ACK carrying the callsign in
ASCII (frame v4), deliberately not preceded by CW because it is the most fragile receive in the protocol
(`station_v0_03.py`, the ID cadence comment); then a CW ID at least every 600 s and at session end.

| jurisdiction | rule | Fractor today |
|---|---|---|
| USA §97.119 | end of each communication and at least every 10 minutes; CW by an automatic device at ≤ 20 wpm | meets it by CW |
| Canada RBR-4 §9 | beginning and end of each exchange, at intervals ≤ 30 minutes; English or French | the start is the CONNECT's digital callsign |
| Australia cl. 12 | beginning and end of each transmission; every 10 minutes if longer | the start is the CONNECT's digital callsign; "each transmission" needs interpreting |
| Germany AFuV §11 | beginning and end of each contact, at least every 10 minutes | the start is the CONNECT's digital callsign |

Whether a callsign inside the protocol's own frame meets a "beginning" rule is the licensee's reading. A
CW ID before the first key-down would settle it unambiguously, at the cost the station's design names.
W-v5 item 4's packed callsign would make the CONNECT's callsign unreadable as ASCII, which weakens the
digital-ID reading; its design should keep that in view.

### 4a. Japan, the default jurisdiction (addendum 2026-11-26)

The table above left out Japan, the station's default. From 無線局運用規則 (the Radio Station Operation Rules), the
revision in force from 2026-07-23 as e-Gov's law data serves it (`325M50080000017`), read 2026-11-26:

| article | rule | Fractor today |
|---|---|---|
| 第10条第3項 | every radio communication carries the station's own 識別信号 (call sign), to make its origin clear | the CONNECT and every frame carry the callsign; the CW ID |
| 第20条, 第23条 | a call is the called station's call sign, DE, the caller's own; an answer the same in reverse | the CONNECT and CONNECT_ACK carry both callsigns digitally |
| 第30条 | a long continuous transmission sends "DE" and the call sign every 30 minutes as the standard, **every 10 minutes for an amateur station** | the CW ID ("DE <CALL>") at least every 600 s |
| 第38条 | the end-of-communication signal, which a service other than the maritime one may omit | the closing CW ID goes beyond it |

Chapter 4's procedures apply to amateur stations by 第261条. Japan's rule asks no call sign at the end of a
communication; as for the other jurisdictions, whether a callsign inside the protocol's own frame meets the call and
answer procedure of 第20条 and 第23条 is the licensee's reading.

## 5. Codes, publication and unattended operation

* **USA**: on HF only a code listed in §97.309(a) may be sent (§97.307(f)(3)). §97.309(a)(4) admits "any
  technique whose technical characteristics have been documented publicly". **A public `PROTOCOL.md`
  is part of legal US use**, not only a release nicety. Unattended operation at this width is limited
  to the §97.221(b) sub-bands (for example 14.0950–14.0995 and 14.1005–14.112 MHz).
* **Germany**: unattended or remotely controlled stations need their own call-sign assignment (§13).
* **IARU Regions 1 and 2**: automatically controlled data stations only in the marked segments.
* The alpha is attended (WS-O PRD), so unattended operation stays out of scope.

## 6. What the region-parameterized band plan needs (built 2026-10-17: `radio/jurisdictions.py`, `--jurisdiction`)

* A table per jurisdiction holding the bandwidth convention, the per-band limit, the data segments per
  licence class and the ID rule. The convention is a field, not an assumption (roadmap P1.2).
* The interlock compares the regulator's own convention against Fractor's figure in that convention:
  99% for Germany and Japan, −26 dB mean for the USA, −26 dB peak for Canada, necessary bandwidth for
  Australia. A convention whose figure is unmeasured refuses.
* The IARU segments as the preferred placement inside the legal segments (`radio/channels.py`), never as
  a legal permission.
* A station with no declared jurisdiction and class refuses to key. A jurisdiction not in the table
  (the UK today) refuses.

## 7. Open, in order

1. The UK, from Ofcom's own OFW611 (fetch it by hand; it is not machine-readable from here).
2. The power-ratio and −6 dB widths through the PA (the geometry's are in §1).
3. The Region 3 plan's intent on 20/17/15 m, asked of the IARU R3 secretariat (the rows are §3's).
4. A per-jurisdiction CW ID before the first key-down, if the owner reads §4 that way.
5. Japan's 告示 re-read against `JA_SEGMENTS`.

## 8. Sources (read 2026-10-17)

* USA: eCFR Title 47 Part 97, §§97.3, 97.119, 97.221, 97.301, 97.305, 97.307, 97.309 at 2026-10-01,
  `https://www.ecfr.gov/api/versioner/v1/full/2026-10-01/title-47.xml?part=97&section=…`.
* Canada: RBR-4 Issue 3, July 2022,
  `https://ised-isde.canada.ca/site/spectrum-management-telecommunications/sites/default/files/attachments/2022/RBR-4-i3-2022-07EN.pdf`.
* Australia: Radiocommunications (Amateur Stations) Class Licence 2023, F2023L01648,
  `https://legislation.gov.au/F2023L01648/asmade/2023-12-12/text/original/pdf`.
* Germany: AFuV Anlage 1, §2, §11, §13, `https://www.gesetze-im-internet.de/afuv_2005/`.
* IARU Region 1 HF band plan, effective 2020-10-16,
  `https://www.iaru-r1.org/wp-content/uploads/2021/06/hf_r1_bandplan.pdf`.
* IARU Region 2 band plan, September 2020,
  `https://www.iaru.org/wp-content/uploads/2020/10/IARU-Region-2-Band-plan.pdf`.
* IARU Region 3 band plan R3-004 rev.2, November 2024,
  `https://iaru-r3.org/wp-content/uploads/2025/01/R3-004-Band-Plans-IARU-Region-3.pdf`.
* UK: not read. `https://www.ofcom.org.uk/siteassets/resources/documents/spectrum/emf/emf-amateur-licence-terms-and-conditions.pdf`
  returned a Cloudflare challenge and HTTP 403.
