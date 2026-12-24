# The operator UI's design system and architecture (BACKLOG 6a)

**Status:** design GO (owner 2026-12-06; §5 decided, §2.10a's daemon API gated); building function first.

The owner made four calls on 2026-12-06:
- After 6a M4's bench (~08:15): fix the functional defects, review the UI fully, and redesign it before the merge.
- ~09:10, on styling: warm white with warm greys, one accent (orange or UV green), and the same flipped for dark.
- ~09:15, on architecture: optimise for small displays, 1280 px wide at most, with a card-based, clearly sectioned
  structure. "Start with what needs to be architected, architect it, then build it."

The style board ([`ui_style_board_2026-12-06.html`](ui_style_board_2026-12-06.html), shown on the mini) is the visual starting point: the Contact screen
with each accent in light and dark.

## 1. What needs architecting

| # | layer | what it decides | today |
|---|---|---|---|
| 1 | **Screen classes and layout grid** | the displays we design for, the breakpoints, the column grid, the gutters, the maximum width | full-width at any size; panes clip at 1024 px (the TX chip, the Monitor) |
| 2 | **Information architecture** | the views, what lives where, the primary flow, what is operator and what is engineering | five tabs; readiness, call setup, link and Monitor share one wide screen; three developer tabs |
| 3 | **Card system** | the card as the only container: its header (number, title, action), body and footer; how cards tile and stack | ad-hoc panes and expansion items |
| 4 | **Colour tokens** | warm neutrals, one accent, semantic ok / warn / bad / unknown / TX, and the dark flip | amber on black, one theme |
| 5 | **Typography** | typefaces, a type scale, number formats, labels | one monospace everywhere |
| 6 | **Iconography** | one icon set, its weight and size, where icons may appear | Material icons used sparingly, mixed sizes |
| 7 | **Components** | buttons, segmented control, fields, chips, KPI, status, progress, the turn ribbon, the spectrum and waterfall, tables, toasts, banners, dialogs | NiceGUI/Quasar defaults, restyled piecemeal |
| 8 | **State language** | how a phase, a hazard, staleness and "no data yet" look the same everywhere | each view says it its own way; old results linger |
| 9 | **Live-data architecture** | the path from the station to the screen, its latency budget, what the Monitor shows during a session | 0.2 s timers; 0.1-1.0 s behind the station; the Monitor stops in a session |
| 10 | **Process architecture** | one long-lived station the UI drives, or a process per contact | a new station process per contact: 10 s of Python start-up plus a drive calibration every contact |
| 11 | **Input and accessibility** | touch targets, keyboard, contrast, minimum text size | mouse-sized targets; 9-10 px labels |
| 12 | **Implementation** | how tokens and components live in NiceGUI: one theme module, one component module, page shells | `theme.py` CSS plus per-view styling |

## 2. Proposal, layer by layer

### 2.1 Screen classes and the grid (1)

| class | width | the displays | layout |
|---|---|---|---|
| S | 800 px | the Pi's 7-inch 800×480 panels | one column, cards stacked; the header collapses to logo, status and a menu |
| M | 1024 px | 1024×600 HDMI panels; a tablet in landscape | two columns |
| L | 1280 px, the maximum | laptops; 1280×720/800 panels | three columns; content centred at 1280 on anything wider |

- A 12-column grid, 16 px gutters, 16 px outer margin (S: 12 px). Spacing on a 4 px scale (4, 8, 12, 16, 24, 32).
- Design height 600 px for M and L. The Contact view fits 1024×600 without page scroll; a card scrolls inside itself.
- No horizontal page scroll at any class. That's a falsifier (§4), not a hope.

### 2.2 Information architecture (2)

The operator's job is one loop: get ready, call or listen, watch the link, read the result. Proposed views:

| view | cards (number · title) | at S |
|---|---|---|
| **Contact** (home) | 01 Ready · 02 Link · 03 Band · 04 Log (the raw feed, collapsed) | Ready, then Link, then Band, stacked; the call bar stays pinned at the bottom |
| **Station** | 01 Identity · 02 Antenna · 03 Rig · 04 Audio · 05 Drive · 06 Self-test | stacked |
| **Messages** | 01 Inbox · 02 Sent · 03 Message (the reader) | a list, then the reader as its own screen |
| **History** | 01 Contacts (a table) · 02 Contact detail · Export | a list, then the detail |
| **Options** | grouped cards, as today | stacked |

- Engineering stays behind `--dev`, in the same card system.
- The header carries the station's identity and live state: callsign, dial, the TX indicator, the link phase. It's the
  same on every view.

### 2.3 Cards (3)

- **Header:** the number (`01`), the title in uppercase mono, and at most one action on the right (Check, Export).
  A 1 px rule under it.
- **Body:** one purpose. KPIs sit in a row of equal cells divided by 1 px rules.
- **Corners:** square, no shadows. Depth comes from the surface and the line colours only.
- **The accent:** at most one solid accent element per card (the samples' discipline). It marks the primary action or
  the live quantity.

### 2.4 Colour (4)

| token | light | dark |
|---|---|---|
| `--bg` | #F3F0EA (warm white) | #141311 |
| `--surface` (cards) | #FBFAF7 | #1D1C19 |
| `--line` | #D8D2C7 | #34312C |
| `--rule` (strong rules, selected tabs) | #1F1D1A | #EDE8E1 |
| `--text` / `--sub` / `--muted` | #1F1D1A / #5A544C / #8A8278 | #EDE8E1 / #B7AFA4 / #8F877C |
| `--acc` (the accent) | orange #FF4D12, or UV green #C6F432 | orange #FF5A24, or UV green #C6F432 |
| `--on-acc` | white (orange) / #141311 (UV green) | #141311 |
| `--ok` / `--bad` | #2F7D4F / #C2361B | #6CC28C / #FF6B4A |
| `--warn` / `--unknown` | the accent's darker step / hatched `--muted` | the same |

- **TX:** the TX indicator is the accent, solid, and nothing else in the header is. "Unknown" (§2.8) is hatched, never
  green.
- **UV green as text:** it fails contrast on white, so in light it appears only as a fill with dark text on it.
- **Orange vs red:** orange sits close to `--bad` red. With an orange accent, `--bad` moves to a deeper red (#A8200F)
  and always carries an icon, never colour alone.

**Colour language (owner 2026-12-06, ~09:30: one accent, and separate colours for communication).** The
[colour board](ui_color_board_2026-12-06.html) defines both candidate sets. Every semantic colour carries an icon.

| set | accent | success | warning | error | info |
|---|---|---|---|---|---|
| O, light | #FF4D12 (dark text on it, 5.6:1) | #1E7A4C | #8A6400 | #C8102E | #2F5E8C |
| O, dark | #FF5A24 | #5CC08A | #E8B92E | #FF4F6A | #79A9D9 |
| U, light | #C6F432 (dark text on it, 14.5:1) | #0F7F6E (teal, so OK never reads as the accent) | #975C00 | #D0311C | #3B5BA9 |
| U, dark | #C6F432 | #3FC7AE | #F2A93B | #FF6A52 | #8DA6E8 |

- **Contrast:** all semantic text is 4.7:1 or better on the card surface in all four sets.
- **The accent is never text on a light surface:** orange reads 3.2:1 there and UV green 1.2:1, so it only fills.
- **Unknown or stale** is a hatched warm grey.

### 2.5 Typography (5)

| role | face | sizes (px) |
|---|---|---|
| display (the phase, a view title) | Archivo 800-900, tight tracking | 40 / 28 |
| headings, buttons | Archivo 600-800 | 18 / 15 |
| labels, card headers, tables, the feed | JetBrains Mono 600, uppercase, +0.08em tracking | 11 (never smaller), 12 |
| numbers (KPIs) | JetBrains Mono 700, tabular | 26 / 18 |
| one hero number per view (optional) | Doto (dot-matrix), the samples' instrument look | 64 |

- Units are smaller and muted (`1,377 bps`).
- Signed values always show their sign (`+12.8 dB`), and the evidence label stays where the project needs it (dB@4k).
- Fonts are bundled with the install, not fetched from the network. A station can be offline.

### 2.6 Iconography (6)

- One set: Phosphor (regular weight; bold for the primary action), or Material Symbols Sharp, the owner's pick. 20 px in
  controls, 16 px inline. An icon never stands alone without a label, except the theme toggle.
- **A small domain set**, the same in every view:
  - TX ▮ and RX ▯ (the ribbon's marks);
  - antenna, rig and sound card;
  - CALL →, LISTEN ◉, PAT ✉;
  - CHECK ✓;
  - the hazard ⚠.

**The icon map (owner ~11:00: "most of these handles should have icons").** Phosphor, regular weight; bold for
the primary action and TX. In the UI the icon font is bundled with the install; the style page loads it from unpkg.

| handle | icon | handle | icon |
|---|---|---|---|
| Station tab | `radio` | Contact tab | `broadcast` |
| Options tab | `sliders-horizontal` | Messages tab | `envelope-simple` |
| History tab | `clock-counter-clockwise` | callsign chip | `identification-badge` |
| dial chip | `wave-sine` | 01 Ready | `list-checks` |
| Check | `arrows-clockwise` | 02 Link | `link-simple` |
| session | `hash` | 03 Band | `waveform` |
| sound card | `usb` | Callsign row | `identification-card` |
| Antenna row | `cell-tower` | Dial in band row | `gauge` |
| Data mode row | `binary` | PTT test row | `hand-tap` |
| Call | `phone-outgoing` | Listen | `ear` |
| Pat | `envelope-simple` | the call button | `paper-plane-tilt` (bold) |
| Stop | `stop` | Disabled | `prohibit` |
| rate | `gauge` | you hear them | `ear` |
| they hear you | `speaker-high` | peak | `arrow-line-up` |
| bw99 | `arrows-out-line-horizontal` | snr | `chart-line-up` |
| TX | `arrow-up` (bold) | RX | `arrow-down` |
| jurisdiction | `globe-hemisphere-east` | rung | `ladder-simple` (flat, a stacked H; owner ~11:05: the 3D ladder read unnatural) |
| success | `check-circle` | warning | `warning` |
| error / PTT hazard | `warning-octagon` | | |

### 2.7 Components (7)

Each component is built once, in one module:
- the card;
- the KPI row;
- the status line (the phase and its sentence);
- the segmented control (CALL / LISTEN / PAT);
- the primary and ghost buttons;
- the field;
- the chip;
- the progress bar;
- the turn ribbon (bars, accent for TX, never decorative);
- the spectrum and waterfall;
- the table;
- the toast;
- the hazard banner;
- the dialog.

Each view composes them. The board shows the first seven.

### 2.8 State language (8)

- **The phase:** one word, display size, plus one sentence. It's the same set in the header chip, the Link card and
  History.
- **Every value has a time:** live, as of a time ("2 h ago"), or "—".
- **Old results:** a contact's numbers clear when the next one starts. The last result moves to History, not under a
  new phase (today "STOPPED" shows beside a previous "71 bytes, integrity ✓").
- **Hazards:** a PTT hazard is the only red block on screen, with the one action it needs. It belongs to the contact
  that raised it.
- **Stale data looks stale:** a value whose source stopped updating fades and gets a clock mark. The TX indicator's
  "unknown" is the model.

### 2.8a Copy (owner 2026-12-06 ~11:30: "the UI is at times very verbose")

- **A control names the thing.** Selectors, buttons, toggles and options carry a noun or a verb, never a sentence, a
  provenance or a claim ("Icom IC-7300", not "★ Icom IC-7300 — proven with Fractor").
- **State, then the one action.** A readiness row or a status line says what is true ("Tested 4 h ago", "No dial
  read back") and, when the operator must act, the one action ("Not ready: press Check"). No narration of what the
  station does internally.
- **Why lives in the docs.** Explanations, bench history and rig lore move to the GUI field runbook
  (`docs/reference/field_runbook_gui.md`, "Station notes"); a card carries at most one short hint line, and only
  where the operator acts on it.
- **One line of help per option.** The ⓘ holds the flag and its detail.
- **Sentence case.** Capitals only in callsigns, units and modes; a hazard's headline is sentence case with the
  one action after an em dash.
- **Numbers carry units, in the numeric face;** the unit may sit in the label when the value must stay short.

The first pass (UI `ws-ui/release`, 2026-12-06) cut or shortened every operator-facing string in Station, Contact,
Options, Messages, History, the band card, readiness, the exit banners and the option help; the engineering cockpit
(Setup / Engineering / Harness, `--dev`) is untouched.

### 2.9 Live-data architecture (9)

- **Push, not poll:** the station's records reach the UI by a file watch (or the station's own socket), and each
  update is pushed to the page when it arrives, not on the next timer tick.
- **Budget:** a station record on screen within 300 ms at p95, measured locally. That's §4's falsifier, with the
  existing trace instrument (`FRACTOR_UI_TRACE`).
- **The Monitor during a session:** the station holds the sound card, so it publishes its own spectrum column a few
  times a second (a side channel the UI reads). The Band card keeps showing the band during a contact.
- **Waterfall rendering:** drawn in the browser (a canvas fed columns), not as server-side JPEGs. On the mini (M2 Pro)
  the server's renderer costs 21 % of a core (4.4 % → 25.4 %), which a Pi can't spare beside a station.

### 2.10 Process architecture (10)

The UI should drive one long-lived station, the TNC's engine or `serve()`, which keeps the bring-up as today's 4d
work does. Today each contact spawns a new station: 10 s of Python start-up, then a full drive calibration with its
CW ID, 30-70 s before the first CONNECT. On the bench the held station keyed within 0.6-1.2 s of the dial. This is the
largest single "the UI froze" cause, and it isn't a styling matter.

### 2.10a The station daemon's native API (owner 2026-12-06 ~09:40: GO)

**Research.** The baseline copied is gpsd: one daemon owns the hardware, and clients connect to a local TCP socket
speaking newline-delimited JSON. A client sends a `WATCH` and then receives reports as they happen, with commands
and replies on the same connection. The other models in radio software:
- WSJT-X broadcasts binary UDP status datagrams (push only, no commands);
- fldigi offers XML-RPC (request/response, no push);
- VARA and ARDOP use a text command port plus a data port, which our TNC already speaks for Pat. They carry no
  telemetry, no message boundaries and no structured errors.

**The improvement:**
- The daemon pushes the station's own log records, the same ones the JSONL file gets, to every client as they are
  written, in the same process, so there's no file tailing and no poll.
- A `hello` on connect carries a state snapshot, so a reloaded UI recovers the live contact.

**Design:**
- **Process:** the TNC's engine (`fractor_tnc.py --radio`, `RadioEngine`: bring-up at start, the held bring-up, a dial
  out of a listen) is the daemon. Its VARA-style ports stay, as an adapter for Pat.
- **Transport:** TCP on `127.0.0.1:8310` (configurable), newline-delimited JSON, several clients at once. Each message
  carries `"api": 1`. It binds to loopback only; a remote operator reaches the UI's web server, never this port.
- **From the client:**
  - `watch`;
  - `call` (target, payload as text or base64, a source name);
  - `listen` (on/off);
  - `stop`;
  - `status`;
  - `check` (the dial readback and the preflight);
  - `ptt_test`;
  - `calibrate`;
  - `tune` (hz: one CAT "set to", added 2026-12-06; refused in a contact, and refused before any CAT command where the
    antenna interlock or the band plan would refuse keying there). A queued `check`, `ptt_test`, `calibrate` or `tune`
    ends an idle listen, as a queued `call` does; the listen re-arms after it.

  Each carries an `id`. The daemon answers `{"reply": id, "ok": true}`, or `{"reply": id, "ok": false, "error": "..."}`.
- **From the daemon:**
  - `hello` (the version, the callsign, the state);
  - every station record (`start`, `tx`, `rx`, `turn_timing`, `peer`, `session`, `ptt_release`, …), verbatim, plus
    `contact` (opened or closed, with a contact id);
  - `inbox` (a delivered message filed, with its sidecar);
  - `spectrum` (5 a second, 128 bins of dB as small integers, from the station's own capture, also during a contact).
    Built as `audio` instead (2026-12-06, the owner's choice for the band display during a contact): 5 events a
    second of the capture's history ring as mono 16-bit PCM, base64, 96 kB/s at 48 kHz over loopback. The band card
    draws its I/Q scatter, level and BW99 from audio, which 128 bins cannot carry, so the daemon sends the audio and
    the client computes. It reads the ring the station already writes (`history_since`), never opening the card again.
    A UI-launched station serves the API with `--api-port`; the TNC daemon always does.
- **In the station:** `SessionLog` gets an optional sink, called with each record as it is written; the daemon fans it
  out. The capture gets a spectrum tap.
- **In the UI:** an API client replaces `procs.StationProcess` and its log tail. Events update the page as they
  arrive (§2.9), and the UI keeps no station process of its own.

**Cost:**
- A versioned local API to keep stable: `"api": 1`, and additions only within a version.
- One more port.
- The UI's filing and History read the daemon's events and its one log.
- Per-contact processes go away, and with them the per-contact calibration. The calibration runs at start and on a
  band change, as 4d's held station does.

**Falsifiers (written before the build):**
- **API1:** a station record reaches a connected client within 50 ms at p95, locally (stamped at write and at
  receipt).
- **API2:** Pat over the VARA-style ports is unaffected: 10 back-to-back Pat exchanges deliver on one process, with
  held dials keying within 5 s (4d's D1a and D2).
- **API3:** a client that reconnects mid-contact (a UI reload) shows the live contact from the `hello` snapshot within
  1 s.
- **API4:** two clients receive the same events, in the same order.

**Build order:**
1. The event stream (`watch`, the `SessionLog` sink, `hello`).
2. The commands.
3. The UI on the API.
4. The spectrum.

### 2.11 Input and accessibility (11)

- Touch targets at least 44 px (Pi panels are touch).
- The whole flow works by keyboard. Focus is visible in the accent.
- Text contrast is 4.5:1 or better, and labels are never under 11 px.
- Motion is limited to the waterfall and the TX blink.

### 2.12 Implementation (12)

- `theme.py` becomes tokens only: CSS variables for both themes, the fonts and the grid.
- A new `ui_kit.py` holds §2.7's components as NiceGUI functions.
- Each view becomes a page shell (header, card grid) composed from the kit, with no per-view CSS.
- Quasar's own components are restyled through the tokens, not overridden one by one.

## 3. What the functional review found (6a M4, `RF-bench` and `sim`, 2026-12-06; [record](../bench_results/ui_m4_bench_2026-12-06.md))

Ranked by what the operator meets first.

1. **Each contact pays a fresh station's start-up and calibration** (10 s plus 30-70 s). See §2.10.
2. **The page trails the station** by 0.1-1.0 s and updates in 0.2 s steps. See §2.9.
3. **The Monitor stops during a contact,** and its server-side rendering costs 21 % of an M2 core. See §2.9.
4. **Layout at 1024 px:** the header's TX chip and the Monitor clip. The page scrolled sideways twice in a headless
   browser (not reproduced). See §2.1.
5. **Stale state:**
   - the Link card mixes the last contact's result with a new phase;
   - readiness resets on every page reload;
   - "Two-way proven" counts one direction.

   See §2.8.
6. **History:**
   - a delivered call shows 0 bytes and no goodput (the sender's bytes aren't counted);
   - a Pat-mode exchange that delivered reads "incomplete".
7. **The listen loop's empty windows** fill the turn ribbon with blank marks.
8. **Smaller items:**
   - the Options placeholder is truncated ("defau");
   - "tell your partner this number" (the session id) no longer matters, since the CONNECT is addressed;
   - in a listen, the acknowledged count (64 B) and the result (71 B) disagree.

Fixed and re-flown the same morning:
- the Monitor's device;
- the audio menu resetting `.env`;
- the TX indicator (F4 1.2-1.3 s);
- the station's watchdog exit;
- the narrated bring-up;
- the banner;
- the inbox's refresh;
- the robust-only hint;
- "bytes on air".

## 4. Falsifiers (written before the build)

- **UI1, no horizontal page scroll and no clipped control:** every view at 800×480, 1024×600 and 1280×800, in both
  themes. Checked by script: `scrollWidth` against the viewport, and each control's box inside its card.
- **UI2, contrast:** every text token against its background is 4.5:1 or better, in both themes and both accents
  (computed from the tokens).
- **UI3, latency:** a station record reaches the page within 300 ms at p95 over one contact, measured on the mini
  with the trace instrument and a local browser.
- **UI4, the UI's own CPU:** with the Band card showing a session, the UI process stays under 10 % of one core on the
  mini, and the Pi measurement follows.
- **UI5, a second contact keys fast:** on a held station, a second contact from the UI keys within 5 s of START (4d's
  bar).

## 5. Decisions for the owner (taken 2026-12-06, ~09:30-09:40)

**The visual direction is reopened** (owner ~10:10, on the first board: "I don't like this design language"). The
[style options](ui_style_options_2026-12-06.html) page puts five directions in one page with a style and a mode
picker:
1. Soft Studio;
2. Frosted;
3. Retrofuturist (superellipse corners);
4. Instrument (dot-matrix, dark);
5. the first board, Editorial grid, for comparison.

All five keep Set O's colour language, each with warm or cool neutrals (owner ~10:20: "add cool variations").

**evo2** is the owner's combination (~10:25): Frosted's typography on Instrument's visual elements, cool neutrals only.
- **From Frosted:** Manrope, sentence case, thin large numerals.
- **From Instrument:** dotted progress and key-down bars, a dot-matrix waterfall, a dashed spectrum, glowing status
  dots, the accent as outlines and a dot on TX.
- **Cards:** rounded 20 px, on cool graphite (dark) or ice paper (light).

It is the page's first entry.

- **Numbers (owner ~10:30):** every number in evo2 is set in JetBrains Mono with a slashed zero
  (`font-variant-numeric: slashed-zero tabular-nums`). That covers numbers inside sentences too; the digits of a
  callsign stay in the text face.
- **The band scope sample (owner ~10:35, all styles):** it is generated from a signal model:
  - a noise floor across 0-4 kHz;
  - the peer's bursts across the 300-2700 Hz passband;
  - our TX periods as muted rows, marked on the time edge;
  - the 800 Hz CW ID;
  - a faint 3.3 kHz carrier.

  Above it, the live spectrum with a peak hold and the passband and BW99 marks. Instrument and evo2 draw the
  waterfall as a dot matrix, the other styles as a heatmap.
- **The UV spectrum palette (owner ~10:45: "these colours, move them to UV palette"):** Set O's roles in
  blacklight-fluorescent tones, the page's default. Each colour has a vivid fill (surfaces: swatches, buttons, chips,
  status dots, bars, the waterfall) and a text shade (text and thin outlines). In dark they are the same neon; in light
  the text shade is the deep end of the hue.

  | role | fill (both modes; text in dark) | text in light |
  |---|---|---|
  | accent (owner ~10:55: "UV yellow-green-ish"; was fluorescent orange #FF5F1F) | #D0F531 (marks in light: #6A9000, 3.7:1) | #4A6800 |
  | success | #3DF05C (owner ~10:50: "a tad more towards yellow", hue 141° → 131°) | #127F27 |
  | warning (UV orange-amber, since UV yellow sat 18° from the new accent) | #FF9F1C | #8A4E00 |
  | error | #FF2D55 | #C8103C |
  | info | #1FD1FF | #036E91 |

  Text on the card surface reads 5.1-6.6:1 in light and 4.6-13.4:1 in dark. Dark text sits on the accent fill
  (14.2-15.2:1). In light, thin accent marks (dots, dotted bars) use a mid shade, `--acc-mark` (3.7:1, the
  graphics bar is 3:1); the vivid fill is for large surfaces only. §2.3-2.5 (cards, colour values, type) follow the chosen direction; the
screen classes, the IA, the state language and the live-data architecture do not change.

1. **The accent: Set O, orange** (the colour board). The board's other set, UV green, is not taken.
2. **The type:** Archivo with JetBrains Mono, as on the board, and whether the dot-matrix hero number (Doto) stays.
3. **The icon set: Phosphor.**
4. **The smallest screen: M (1024×600) is the floor**; S gets a stacked fallback, not a polished layout.
5. **The build order: function first** (§2.10a, the daemon API, which also carries §2.9's push path and the Band card
   in a contact), then 1-8 and 12 as one restyle across all tabs, then UI1-UI5 and API1-API4.
