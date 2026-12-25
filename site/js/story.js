/* The story page: the KiwiSDR figure, ladder, stack, decode map, incumbents, timeline. */
'use strict';

// The stack, top to bottom. ours: the project's own design; otherwise it follows the named incumbents closely,
// changed only where a measurement justified it (CLAUDE.md "Follow the incumbents").
const LAYERS = [
  { nm: 'Operator console', code: 'scripts/gui/', ours: false, basis: ['VARA', 'ARDOP'], link: ['station.html', 'Tour the console'],
    facts: ['macOS and Linux', 'Waterfall', 'Mailbox'],
    ds: 'A desktop app: station settings, the band\'s waterfall and level, the contact, a mailbox for messages.',
    more: 'The station outlives its console and answers no call until one reattaches. A console crash never leaves the rig keyed.' },
  { nm: 'Host interface', code: 'fractor_tnc.py', ours: false, basis: ['VARA'],
    facts: ['TCP command and data ports', 'Pat and Winlink'],
    ds: 'A VARA-compatible TNC, so Winlink clients such as Pat connect unchanged.',
    more: 'VARA\'s command set and its BUFFER semantics. Pat has exchanged mail over the bench radios through it.' },
  { nm: 'Station', code: 'station_v0_03.py, radio/', ours: false, basis: ['VARA', 'PACTOR', 'ARDOP'],
    facts: ['Hamlib', 'Band plan on the read-back dial', 'PTT guard', 'CW ID'],
    ds: 'One process per radio: rig control, the band plan checked on the dial the rig reads back, drive calibration, identification.',
    more: 'Drive is set once against the rig\'s ALC, as every incumbent does. A separate guard un-keys the transmitter if the station dies (0.27 s on Linux).' },
  { nm: 'Session and turns', code: 'arq/turn.py', ours: false, basis: ['PACTOR', 'VARA', 'Mercury'],
    facts: ['Selective repeat', 'Bursts up to 31 frames', 'ACK below the noise'],
    ds: 'Half-duplex burst turns with selective repeat, connection setup, and a rule for silent turns so both ends agree who keys next.',
    more: 'The turn structure of PACTOR and VARA, Mercury\'s slot arithmetic. The acknowledgement can be a spread code the sender detects below the noise, a Fractor addition.' },
  { nm: 'Rate control', code: 'arq/rate_control.py', ours: true, basis: ['LTE outer loop'],
    facts: ['Receiver commands the rung', 'Priced on measured error rows'],
    ds: 'The receiver names the rung that maximises expected delivered bits, corrected by an outer loop.',
    more: 'Outer-loop link adaptation as cellular systems run it. Fractor prices every rung on its measured frame-error curve instead of a threshold table.' },
  { nm: 'Wire format', code: 'arq/frame.py', ours: true, basis: [],
    facts: ['Frame v9', 'CRC on every block', 'Golden vectors, all 15 rungs'],
    ds: 'Each frame carries its rung, the burst length, and the receiver\'s report and command.',
    more: 'Specified in PROTOCOL.md; the vectors pin every rung\'s bits so a port can be checked against them.' },
  { nm: 'The ladder', code: 'arq/phy.py', ours: true, basis: [],
    facts: ['8 coherent, 7 robust', '3 bps to 6.75 kbps', '−22.7 to +23.7 dB'],
    ds: 'Fifteen rungs, each with a floor measured under one criterion: at most one frame in ten lost.',
    more: 'Rungs 0 and 15 fly only from a calibrated transmitter: a rig driven into its ALC breaks dense constellations.' },
  { nm: 'Waveform', code: 'modem/', ours: true, basis: [],
    facts: ['Single carrier', '2000 baud at 1500 Hz', 'Turbo equalization', 'M-FSK below'],
    ds: 'One carrier with turbo equalization; under it a split-baud M-FSK family with its own acquisition preamble.',
    more: 'The project\'s bet (design.md §4): one wideband carrier resolves and recombines multipath echoes instead of losing power to nulls between OFDM subcarriers.' },
  { nm: 'Error correction', code: 'fec/', ours: true, basis: ['802.11n LDPC'],
    facts: ['Min-sum decoding', 'Inside the turbo loop', 'K=9 rate-1/3 on the robust rungs'],
    ds: 'LDPC codes decoded by belief propagation inside the turbo loop; a convolutional code on the tone rungs.',
    more: 'The 802.11n LDPC family, plus purpose-built quasi-cyclic codes for the high-rate rungs.' },
  { nm: 'Test harnesses', code: 'channel_sim/, arq/protosim.py, scripts/stacksim/', ours: true, basis: [],
    facts: ['Watterson fading', 'Protocol simulator', 'Lockstep stack-sim'],
    ds: 'A fading simulator, a seeded protocol simulator, and stack-sim: whole stations through a simulated medium.',
    more: 'Lockstep stack-sim runs both stations deterministically, so a change is judged by diffing every decision against main.' },
];

const TIMELINE = [
  ['2026-08-13', 'sim', 'A channel before a modem', 'The first day built a Watterson fading simulator, a serial-tone baseline modem, then the turbo equalizer. At the go/no-go sweep the turbo core held a link through CCIR good to flutter by about 6 dB Eb/N0.'],
  ['2026-08-15', 'sim', 'Catching the fast-fading floor', 'The coherent floor on fast fading was a channel-estimation wall, not physics. The answer was a second family: non-coherent M-FSK rungs under the coherent ladder, reaching −20 dB on 10 Hz flutter the next day.'],
  ['2026-08-20', 'bench', 'Real clocks', 'Bit-exact over two Digirig sound-card interfaces, two Raspberry Pis, and a HackRF radiated link: the first runs on independently clocked hardware.'],
  ['2026-08-23', 'bench', 'The first two-way ARQ contact', 'An autonomous IC-7300 responder answering a TX-500 initiator on the bench.'],
  ['2026-08-28', 'bench', 'Rate adaptation on air', '20 bytes over 400 m on 10 m at 2 W, selectively acknowledged, the rung chosen live. The evening found five defects, one of them a radio modulating from its microphone instead of the sound card.'],
  ['2026-09-21', 'real', 'The waveform crosses the ionosphere', 'Twelve frames at 80 W on 20 m, recovered bit-exact on public KiwiSDRs up to 8294 km. The simulated floors held to about 2 dB. One path fell 6.9 dB within the hour while another rose.'],
  ['2026-09-29', 'bench', 'An acknowledgement below the noise', 'The detected ACK: a spread code the sender searches for instead of decoding a frame. Measured, built, falsified and flown in a day.'],
  ['2026-10-02', 'bench', '200 kB both ways', 'Two stations on two computers delivered 200 kB in each direction bit-exact, through fades and the periodic CW identification.'],
  ['2026-10-18', 'bench', 'A 64-QAM top rung, and a legal emission', 'Rung 15, 6750 bps, added. Four days later drive calibration went default-on, keeping the emission inside 2.8 kHz at −26 dB through the power amplifier on both bench rigs.'],
  ['2026-10-23', 'bench', 'Winlink over Fractor', 'Pat, the Winlink client, exchanged mail peer to peer over the bench radios through Fractor\'s VARA-compatible TNC.'],
  ['2026-11-07', 'real', 'Thirteen rungs on real HF', '100 W on 20 m to New Zealand and Australia: seven rungs decoded on air for the first time, the furthest at 9213 km.'],
  ['2026-11-08', 'stack', 'Stack-sim', 'Two whole stations, unchanged, talking through a simulated medium on three machines. Lockstep mode followed on 2026-11-26: deterministic, so a change is judged decision by decision.'],
  ['2026-11-25', 'bench', 'The frame-driven receiver', 'The receive loop redesigned around frames instead of windows: the weak path\'s decode lag at the 95th percentile fell from 8.2 s to 0.33 s.'],
  ['2026-12-11', 'bench', 'Calibrated by default', 'Every station calibrates its drive at bring-up, so rungs 0 and 15 fly by default. A rig that cannot calibrate runs in limp mode and keeps to the robust control path.'],
  ['2026-12-16', 'bench', 'Linux on a real rig', 'The Linux package drove an FTX-1F on Ubuntu 24.04, four sessions of four bit-exact, and its PTT guard un-keyed a killed station in 0.27 s.'],
  ['2026-12-21', 'stack', 'Rung 15 meets PACTOR-4\'s steady state', 'With rung 15 on by default, white noise at 30 dB reads 0.99× PACTOR-4 between 60 and 120 kB. The session still pays for a slow opening.'],
];

// Winlink/N5TW IONOS study, Take Three, and main 2026-12-08 lockstep (docs/RESULTS.md "vs PACTOR-4").
const PAR = [
  ['WGN', 20, 5373, 3147, 2406], ['WGN', 10, 2107, 733, 1213], ['WGN', 5, 547, 307, 758], ['WGN', 0, 213, 160, 270],
  ['MPG', 20, 2867, 1573, 1952], ['MPG', 10, 1027, 413, 1080], ['MPG', 5, 320, 227, 389],
  ['MPP', 15, 2027, 960, 1471], ['MPP', 0, 133, 133, 114],
];

let audioCtx = null, playing = null;
async function playRung(r, row) {
  if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  if (playing) { try { playing.src.stop(); } catch (e) { /* already stopped */ } playing.row.classList.remove('on'); }
  if (playing && playing.r === r) { playing = null; return; }
  const { x, fs } = await loadWav('data/' + DATA.audio.clips[r].file);
  const b = audioCtx.createBuffer(1, x.length, fs);
  b.copyToChannel(x, 0);
  const src = audioCtx.createBufferSource();
  const g = audioCtx.createGain(); g.gain.value = 0.35;
  src.buffer = b; src.connect(g).connect(audioCtx.destination); src.start();
  row.classList.add('on');
  playing = { src, row, r };
  src.onended = () => { row.classList.remove('on'); if (playing && playing.src === src) playing = null; };
}

function renderLadder() {
  const L = DATA.ladder, el = document.getElementById('ladderList');
  const lo = Math.log10(2), hi = Math.log10(40000);   // headroom so every label sits outside its bar
  L.forEach(d => {
    const row = document.createElement('div');
    row.className = 'rung';
    const w = (Math.log10(d.info_bps) - lo) / (hi - lo) * 100;
    const col = rungColor(d.rung, L);
    const gate = d.needs_calibrated_drive || d.needs_calibrated_family ? ' ⊘' : '';
    row.innerHTML = `<span class="id">${d.rung}</span>
      <span class="track"><span class="fill" style="width:${w}%;background:${col}"></span>
        <span class="lbl" style="left:calc(${w}% + 8px)">${d.modulation} r${d.code_rate}${gate}${d.rrl >= 6 ? ' · on air' : ''}</span></span>
      <span class="bps">${fmtBps(d.info_bps)}</span><span class="flr">${d.floor_db > 0 ? '+' : ''}${d.floor_db.toFixed(1)} dB</span>
      <svg class="play"><use href="#i-play"/></svg>`;
    row.title = `${d.name}: ${d.frame_s} s a frame; ${d.frames_ok || 0} of ${d.frames_att || 0} frames decoded on real HF`;
    row.onclick = () => playRung(String(d.rung), row);
    el.appendChild(row);
  });
}

function renderStack() {
  const el = document.getElementById('stack');
  LAYERS.forEach(L => {
    const d = document.createElement('div');
    d.className = 'layer' + (L.ours ? ' ours' : '');
    const chips = `<span class="kind">${L.ours ? 'Fractor design' : 'Follows the incumbents'}</span>` +
      (L.basis.length ? `<div class="incs">${L.basis.map(b => `<span class="inc">${b}</span>`).join('')}</div>` : '');
    d.innerHTML = `<div class="nm"><b></b><div>${L.nm}<small>${L.code}</small></div></div>
      <div class="ds"><p>${L.ds}</p><p class="more">${L.more}${L.link ? ` <a href="${L.link[0]}">${L.link[1]}</a>` : ''}</p><div class="facts">${L.facts.map(f => `<span>${f}</span>`).join('')}</div></div>
      <div class="tags">${chips}</div>`;
    el.appendChild(d);
  });
}

function renderPar() {
  const t = document.getElementById('parTable');
  t.innerHTML = '<tr><th>Channel</th><th>SNR, dB in 3 kHz</th><th style="text-align:right">PACTOR-4</th><th style="text-align:right">VARA HF</th><th style="text-align:right">Fractor</th><th style="text-align:right">× P4</th></tr>' +
    PAR.map(([c, s, p, v, f]) => {
      const x = f / p, cls = x >= 1 ? 'good' : x >= 0.8 ? 'meh' : 'bad';
      return `<tr><td>${c}</td><td>${s}</td><td class="num">${p}</td><td class="num">${v}</td><td class="num">${f}</td><td class="num ${cls}">${x.toFixed(2)}</td></tr>`;
    }).join('');
}

/* ---- timeline ---- */
function renderTimeline() {
  const track = document.getElementById('tlTrack'), card = document.getElementById('tlCard');
  const t0 = Date.parse('2026-08-10'), t1 = Date.parse('2026-12-28');
  const pos = d => (Date.parse(d) - t0) / (t1 - t0) * 100;
  ['2026-08-15', '2026-09-01', '2026-10-01', '2026-11-01', '2026-12-01'].forEach(m => {
    const s = document.createElement('span'); s.className = 'tl-month'; s.style.left = pos(m) + '%';
    s.textContent = new Date(m).toLocaleString('en', { month: 'short' }); track.appendChild(s);
  });
  let cur = 0;
  const dots = TIMELINE.map(([d, cls], i) => {
    const b = document.createElement('span');
    b.className = 'tl-dot ' + cls; b.style.left = pos(d) + '%';
    b.onclick = () => show(i); track.appendChild(b); return b;
  });
  const evName = { sim: ['sim', ''], bench: ['RF-bench', 'ev-bench'], real: ['real-HF', 'ev-real'], stack: ['stack-sim', 'ev-stack'] };
  function show(i) {
    cur = i; dots.forEach((d, k) => d.classList.toggle('on', k === i));
    const [d, cls, title, text] = TIMELINE[i], [en, ec] = evName[cls];
    card.innerHTML = `<div class="date">${d} <span class="ev ${ec}">${en}</span></div><h3 style="margin-top:6px">${title}</h3><p>${text}</p>`;
  }
  document.getElementById('tlPrev').onclick = () => show(Math.max(0, cur - 1));
  document.getElementById('tlNext').onclick = () => show(Math.min(TIMELINE.length - 1, cur + 1));
  show(5);
}

/* ---- decode map ---- */
function renderMap() {
  const D = DATA.decodes, cv = document.getElementById('mapCv'), tip = document.getElementById('mapTip');
  const fam = r => (D.rungs[r] || {}).family || 'robust';
  const filt = { family: 'all', band: 'all', heard: 'all' };
  const bands = [...new Set(D.rows.map(r => r[2]))].sort((a, b) => parseInt(b) - parseInt(a));
  const ctl = document.getElementById('mapCtl');
  const chip = (txt, key, val) => {
    const c = document.createElement('span'); c.className = 'chip' + (filt[key] === val ? ' on' : ''); c.textContent = txt;
    c.onclick = () => { filt[key] = val; ctl.querySelectorAll(`[data-k=${key}]`).forEach(x => x.classList.toggle('on', x === c)); draw(true); };
    c.dataset.k = key; ctl.appendChild(c);
  };
  chip('Every rung', 'family', 'all'); chip('Coherent', 'family', 'coherent'); chip('Robust', 'family', 'robust');
  const sp = document.createElement('span'); sp.style.width = '14px'; ctl.appendChild(sp);
  chip('All bands', 'band', 'all'); bands.forEach(b => chip(b.replace(/(\d)m$/, '$1 m'), 'band', b));
  const sp2 = document.createElement('span'); sp2.style.width = '14px'; ctl.appendChild(sp2);
  chip('All receivers', 'heard', 'all'); chip('Decoded only', 'heard', 'ok');

  // Equirectangular centred on 150°E, so Japan sits mid-map and both oceans show.
  const LON0 = 150;
  let W = 0, H = 0, anim = 0, pts = [], mk = {}, selRx = -1, pulseF = null;
  const fx = document.getElementById('mapFx');
  const api = { ringed: new Set(), onpick: null,
    select(rx) { selRx = rx; drawFx(); },
    pulse(f) { pulseF = f; drawFx(); } };
  const proj = (lat, lon) => { let x = lon - LON0; while (x < -180) x += 360; while (x > 180) x -= 360;
    return [(x + 180) / 360 * W, (84 - lat) / 144 * H]; };   // 84°N to 60°S
  function gc(a, b, n = 48) {          // great circle points between [lat,lon] a and b
    const r = Math.PI / 180, [la1, lo1] = [a[0] * r, a[1] * r], [la2, lo2] = [b[0] * r, b[1] * r];
    const v = (la, lo) => [Math.cos(la) * Math.cos(lo), Math.cos(la) * Math.sin(lo), Math.sin(la)];
    const p = v(la1, lo1), q = v(la2, lo2), w = Math.acos(Math.min(1, p[0] * q[0] + p[1] * q[1] + p[2] * q[2]));
    const out = [];
    for (let i = 0; i <= n; i++) {
      const t = i / n, s1 = Math.sin((1 - t) * w) / Math.sin(w), s2 = Math.sin(t * w) / Math.sin(w);
      const x = s1 * p[0] + s2 * q[0], y = s1 * p[1] + s2 * q[1], z = s1 * p[2] + s2 * q[2];
      out.push([Math.atan2(z, Math.hypot(x, y)) / r, Math.atan2(y, x) / r]);
    }
    return out;
  }
  function agg() {
    const by = new Map();
    D.rows.forEach(([rx, rung, band, date, fr, ok, best]) => {
      if (filt.family !== 'all' && fam(rung) !== filt.family) return;
      if (filt.band !== 'all' && band !== filt.band) return;
      const a = by.get(rx) || { fr: 0, ok: 0, rungs: new Set(), best: null };
      a.fr += fr; a.ok += ok; if (ok) a.rungs.add(rung);
      if (best !== null && ok && (a.best === null || best < a.best)) a.best = best;
      by.set(rx, a);
    });
    return by;
  }
  function draw(reset) {
    if (reset) anim = performance.now();
    const f = fitCanvas(cv, Math.round(cv.clientWidth * 0.4));
    W = f.w; H = f.h; const ctx = f.ctx;
    ctx.fillStyle = '#0A0D11'; ctx.fillRect(0, 0, W, H);
    ctx.strokeStyle = 'rgba(134,144,156,0.08)'; ctx.lineWidth = 1;
    for (let lo = -180; lo <= 180; lo += 30) { const [x] = proj(0, lo); ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
    for (let la = -60; la <= 80; la += 20) { const [, y] = proj(la, 0); ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }
    ctx.fillStyle = '#1A2129'; ctx.strokeStyle = '#2A333D';
    D.land.forEach(poly => poly.forEach(ring => {
      // Unwrap the ring across the map's seam, then draw it at -W, 0 and +W so no polygon is torn.
      const xy = []; let px = null;
      ring.forEach(([lat, lon]) => { let [x, y] = proj(lat, lon);
        if (px !== null) { while (x - px > W / 2) x -= W; while (px - x > W / 2) x += W; }
        xy.push([x, y]); px = x; });
      [-W, 0, W].forEach(o => { ctx.beginPath(); xy.forEach(([x, y], i) => i ? ctx.lineTo(x + o, y) : ctx.moveTo(x + o, y));
        ctx.closePath(); ctx.fill(); ctx.stroke(); });
    }));
    const by = agg(), home = D.home, prog = Math.min(1, (performance.now() - anim) / 1400);
    pts = []; mk = {};
    const PR = W < 600 ? 7.5 : 10, rec = [];      // a recording's marker: a filled disc with a play mark
    const order = D.receivers.map((r, i) => i).sort((p, q) => api.ringed.has(p) - api.ringed.has(q));
    order.forEach(i => {                               // receivers with a recording last, so they draw on top
      const r = D.receivers[i], a = by.get(i); if (!a) return;
      const okp = a.ok > 0, ringed = api.ringed.has(i);
      if (!okp && filt.heard === 'ok') return;          // the filter hides receivers that decoded nothing
      const path = gc(home, [r.lat, r.lon]), line = path.map(([la, lo]) => proj(la, lo));
      const n = Math.max(2, Math.round(path.length * prog));
      ctx.beginPath(); let px = null;
      for (let k = 0; k < n; k++) { const [x, y] = line[k];
        if (k === 0 || Math.abs(x - px) > W / 2) ctx.moveTo(x, y); else ctx.lineTo(x, y); px = x; }
      ctx.strokeStyle = ringed ? 'rgba(208,245,49,0.6)' : okp ? 'rgba(208,245,49,0.3)' : 'rgba(134,144,156,0.12)';
      ctx.lineWidth = ringed ? 1.5 : okp ? 1.2 : 0.8; ctx.stroke();
      const [x, y] = proj(r.lat, r.lon);
      if (ringed) { rec.push({ x, y, mx: x, my: y, r, a, i, line }); return; }
      const rad = okp ? 2.5 + Math.min(6, Math.sqrt(a.ok) * 0.5) : 2.5;
      if (prog >= 1) { ctx.beginPath(); ctx.arc(x, y, rad, 0, 7); ctx.fillStyle = okp ? C.lime : 'rgba(134,144,156,0.5)'; ctx.fill(); }
      pts.push({ x, y, rad: Math.max(rad, 6), r, a, i, line });
    });
    // Recordings whose markers would touch are pushed apart, each with a leader back to its receiver.
    const [hx0, hy0] = proj(home[0], home[1]);
    for (let it = 0; it < 60; it++) rec.forEach((p, k) => {
      const dh = Math.hypot(p.mx - hx0, p.my - hy0), clear = PR + 9;   // the transmitter's own dot stays put
      if (dh < clear) { const ux = dh < 0.01 ? -0.6 : (p.mx - hx0) / dh, uy = dh < 0.01 ? 0.8 : (p.my - hy0) / dh;
        p.mx = hx0 + ux * clear; p.my = hy0 + uy * clear; }
      rec.slice(k + 1).forEach(q => {
      let dx = q.mx - p.mx, dy = q.my - p.my, d = Math.hypot(dx, dy); const need = 2 * PR + 4;
      if (d >= need) return;
      if (d < 0.01) { dx = 1; dy = 0; d = 1; }
      const m = (need - d) / 2; p.mx -= dx / d * m; p.my -= dy / d * m; q.mx += dx / d * m; q.my += dy / d * m;
    }); });
    if (prog >= 1) rec.forEach(p => {
      if (Math.hypot(p.mx - p.x, p.my - p.y) > 1) {
        ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(p.mx, p.my); ctx.strokeStyle = 'rgba(230,232,235,0.55)'; ctx.lineWidth = 1; ctx.stroke();
        ctx.beginPath(); ctx.arc(p.x, p.y, 2, 0, 7); ctx.fillStyle = '#E6E8EB'; ctx.fill();
      }
      ctx.beginPath(); ctx.arc(p.mx, p.my, PR, 0, 7); ctx.fillStyle = C.lime; ctx.fill();
      ctx.lineWidth = 2; ctx.strokeStyle = '#0A0D11'; ctx.stroke();
      const t = PR * 0.42;                             // the play triangle, nudged right to look centred
      ctx.beginPath(); ctx.moveTo(p.mx - t * 0.7, p.my - t); ctx.lineTo(p.mx + t * 1.05, p.my); ctx.lineTo(p.mx - t * 0.7, p.my + t);
      ctx.closePath(); ctx.fillStyle = '#0A0D11'; ctx.fill();
    });
    rec.forEach(p => { mk[p.i] = [p.mx, p.my]; pts.unshift({ x: p.mx, y: p.my, rad: PR + 2, r: p.r, a: p.a, i: p.i, line: p.line, rec: true }); });
    const [hx, hy] = proj(home[0], home[1]);
    ctx.beginPath(); ctx.arc(hx, hy, 5, 0, 7); ctx.fillStyle = C.blue; ctx.fill();
    ctx.font = '600 12px Manrope, sans-serif'; ctx.fillStyle = C.blue; ctx.fillText('Transmitter, Tokyo', hx + 9, hy + 4);
    if (prog < 1) requestAnimationFrame(() => draw(false)); else drawFx();
  }
  // The selected recording's path, and a pulse along it while it plays, on a canvas of its own.
  function drawFx() {
    const f = fitCanvas(fx, H || Math.round(cv.clientWidth * 0.4)), ctx = f.ctx;
    ctx.clearRect(0, 0, f.w, f.h);
    const r = D.receivers[selRx]; if (!r || !W || !pts.some(q => q.i === selRx)) return;   // only where the filters show it
    const line = gc(D.home, [r.lat, r.lon], 96).map(([la, lo]) => proj(la, lo));
    ctx.beginPath(); let px = null;
    line.forEach(([x, y], k) => { if (k === 0 || Math.abs(x - px) > W / 2) ctx.moveTo(x, y); else ctx.lineTo(x, y); px = x; });
    ctx.strokeStyle = C.lime; ctx.lineWidth = 2; ctx.stroke();
    const [x, y] = mk[selRx] || proj(r.lat, r.lon), PR = W < 600 ? 7.5 : 10;
    ctx.beginPath(); ctx.arc(x, y, PR + 4, 0, 7); ctx.strokeStyle = '#E6E8EB'; ctx.lineWidth = 2; ctx.stroke();
    ctx.font = '600 12px Manrope, sans-serif'; ctx.fillStyle = '#E6E8EB';
    const lab = `${r.place}, ${r.km.toLocaleString()} km`, tw = ctx.measureText(lab).width;
    ctx.fillText(lab, x + PR + 8 + tw > f.w ? x - PR - 8 - tw : x + PR + 8, y + 4);
    if (pulseF !== null) {          // the signal's way out: a dot running the path once a second
      const ph = (pulseF * 28) % 1, k = Math.min(line.length - 1, Math.floor(ph * line.length)), [qx, qy] = line[k];
      const g = ctx.createRadialGradient(qx, qy, 0, qx, qy, 10);
      g.addColorStop(0, 'rgba(255,255,235,0.95)'); g.addColorStop(1, 'rgba(208,245,49,0)');
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(qx, qy, 10, 0, 7); ctx.fill();
    }
  }
  function near(mx, my) {           // a point under the pointer, else a ringed receiver's path within 6 px
    const hit = q => Math.hypot(q.x - mx, q.y - my);
    const m = pts.filter(q => q.rec && hit(q) < q.rad + 3).sort((p, q) => hit(p) - hit(q))[0];
    if (m) return m;
    const p = pts.filter(q => !q.rec && hit(q) < q.rad + 3).sort((p, q) => hit(p) - hit(q))[0];
    if (p) return p;
    let best = null, bd = 6;
    pts.filter(q => api.ringed.has(q.i)).forEach(q => {
      for (let k = 1; k < q.line.length; k++) {
        const [ax, ay] = q.line[k - 1], [bx, by] = q.line[k];
        if (Math.abs(ax - bx) > W / 2) continue;
        const L2 = (bx - ax) ** 2 + (by - ay) ** 2 || 1, t = Math.max(0, Math.min(1, ((mx - ax) * (bx - ax) + (my - ay) * (by - ay)) / L2));
        const d = Math.hypot(mx - ax - t * (bx - ax), my - ay - t * (by - ay));
        if (d < bd) { bd = d; best = q; }
      }
    });
    return best;
  }
  cv.addEventListener('click', e => {
    const b = cv.getBoundingClientRect(), p = near(e.clientX - b.left, e.clientY - b.top);
    if (p && api.onpick) api.onpick(p.i);
  });
  cv.addEventListener('mousemove', e => {
    const b = cv.getBoundingClientRect(), mx = e.clientX - b.left, my = e.clientY - b.top;
    const p = near(mx, my);
    cv.style.cursor = p && api.ringed.has(p.i) ? 'pointer' : '';
    if (!p) { tip.style.display = 'none'; return; }
    tip.style.display = 'block'; tip.style.left = Math.min(mx + 14, b.width - 220) + 'px'; tip.style.top = (my + 10) + 'px';
    tip.innerHTML = `<b>${p.r.place}</b> · ${p.r.km.toLocaleString()} km<br>${p.a.ok} of ${p.a.fr} frames decoded` +
      (p.a.rungs.size ? `<br>Rungs ${[...p.a.rungs].sort((x, y) => x - y).join(', ')}` : '') +
      (p.a.best !== null ? `<br>Deepest ${p.a.best} dB in 4 kHz` : '') + (api.ringed.has(p.i) ? '<br><span class="tl">Click to listen</span>' : '');
  });
  cv.addEventListener('mouseleave', () => { tip.style.display = 'none'; });
  window.addEventListener('resize', () => draw(false));
  draw(true);

  const ok = D.rows.reduce((s, r) => s + r[5], 0), att = D.rows.reduce((s, r) => s + r[4], 0);
  const rxOk = new Set(D.rows.filter(r => r[5] > 0).map(r => r[0]));
  const km = Math.max(...[...rxOk].map(i => D.receivers[i].km));
  const sessions = new Set(D.rows.map(r => r[3])).size;
  document.getElementById('skyLine').textContent = `Over ${sessions} days on air, ${rxOk.size} receivers decoded ` +
    `${ok.toLocaleString()} of the ${att.toLocaleString()} frames keyed, the furthest ${km.toLocaleString()} km away.`;
  api.redraw = () => draw(false);
  return api;
}

/* ---- the KiwiSDR recordings: the hero figure, and the map's player ---- */
/** One audio clip at a time across the page: a playhead over a waterfall that spans img_s seconds, the clip
 *  starting clip_from_s into it (scripts/site/make_media.py cuts both). */
const player = (() => {
  let cur = null;
  function stop() {
    if (!cur) return;
    const c = cur; cur = null;
    try { c.src.stop(); } catch (e) { /* ended */ }
    c.head.style.display = 'none'; c.btn.lastChild.textContent = 'Listen'; c.onstop && c.onstop();
  }
  async function play({ url, head, btn, imgS, fromS, onframe, onstop }) {
    stop();
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (audioCtx.state === 'suspended') await audioCtx.resume();
    btn.lastChild.textContent = 'Loading';
    const { x, fs } = await loadWav(url);
    const b = audioCtx.createBuffer(1, x.length, fs); b.copyToChannel(x, 0);
    const src = audioCtx.createBufferSource(), g = audioCtx.createGain(); g.gain.value = 0.5;
    src.buffer = b; src.connect(g).connect(audioCtx.destination); src.start();
    const me = { src, head, btn, onstop, t0: audioCtx.currentTime, dur: x.length / fs };
    cur = me; head.style.display = 'block'; btn.lastChild.textContent = 'Stop';
    src.onended = () => { if (cur === me) stop(); };
    (function tick() {
      if (cur !== me) return;
      const t = audioCtx.currentTime - me.t0;
      head.style.left = ((fromS + t) / imgS * 100) + '%';
      onframe && onframe(Math.min(1, t / me.dur));
      requestAnimationFrame(tick);
    })();
  }
  const playing = (btn) => cur && cur.btn === btn;
  return { play, stop, playing };
})();

function kiwi() {
  const btn = document.getElementById('kiwiPlay'), head = document.getElementById('kiwiHead');
  const c = DATA.clips[0];
  btn.onclick = () => player.playing(btn) ? player.stop()
    : player.play({ url: c.audio, head, btn, imgS: c.img_s, fromS: c.clip_from_s });
}

const CLIP_NOTES = {   // what to listen for, where a clip needs it (tone plans from arq/phy.py)
  newzealand: 'The blotches are the ionosphere fading the signal across the band; the equalizer undoes them.',
  newzealand_r12: 'A short 8-PSK burst, then 16-QAM at 2,678 bps on the same path.',
  tokyo_r14: 'Fifteen decibels under the noise in 4 kHz. The 32 tones at 300–840 Hz barely show on the waterfall; ' +
    'each sits in a 17 Hz slot, which is what the decoder listens in.',
  sydney_r14: 'The deep data rung, 28 bps: one of 32 tones at a time, 17 a second.',
  tasmania_r7: 'Thirty-two tones at 34 a second, spread over 300–1370 Hz.',
  adelaide_r4: 'Two tones at 50 a second, 16 bps: the sounding sessions\' control rung, keyed in every one. ' +
    'The vertical streaks are static crashes.',
  wellington_r5: 'Sixteen tones at eight a second, packed into 300–425 Hz, through static crashes.',
  chelan_r9: 'Across the Pacific to Washington State: eight tones at 100 a second.',
};

function renderClips(map) {
  const C = DATA.clips, R = DATA.decodes.receivers, L = Object.fromEntries(DATA.ladder.map(r => [r.rung, r]));
  // Each clip's receiver on the map: the same place, the nearest point.
  C.forEach(c => {
    let best = -1, bd = 1e9;
    R.forEach((r, i) => { if (r.place !== c.place) return; const d = Math.hypot(r.lat - c.lat, r.lon - c.lon); if (d < bd) { bd = d; best = i; } });
    c.rx = best; c.km = best >= 0 ? R[best].km : null;
  });
  const strip = document.getElementById('clips'), img = document.getElementById('clipImg'), labs = document.getElementById('clipLabs');
  const cap = document.getElementById('clipCap'), btn = document.getElementById('clipPlay'), head = document.getElementById('clipHead');
  const rungTxt = b => `Rung ${b.rung}`;
  const fmtDb = v => v === null ? '' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(1)} dB`;
  let sel = 0;
  C.forEach((c, i) => {
    const b = document.createElement('button'); b.className = 'clip'; b.setAttribute('role', 'tab');
    const rungs = [...new Set(c.bursts.map(x => x.rung))];
    b.innerHTML = `<b>${c.place}</b><span>${rungs.length > 1 ? 'Rungs ' + rungs.join(', ') : 'Rung ' + rungs[0]} · ` +
      `${[...new Set(c.bursts.map(x => x.mod))].join(', ')}</span>`;
    b.onclick = () => { select(i); start(); };
    strip.appendChild(b);
  });
  function select(i) {
    if (i !== sel) player.stop();
    sel = i; const c = C[i];
    strip.querySelectorAll('.clip').forEach((b, k) => { b.classList.toggle('on', k === i); b.setAttribute('aria-selected', k === i); });
    img.src = c.img;
    img.alt = `Waterfall of ${c.bursts.map(rungTxt).join(', ')} as a KiwiSDR receiver in ${c.place} recorded ${c.bursts.length > 1 ? 'them' : 'it'}`;
    labs.innerHTML = c.bursts.map(b => `<span class="lab" style="left:${(b.on_s / c.img_s * 100).toFixed(1)}%">${rungTxt(b)}` +
      `<span class="mod"> · ${b.mod}</span></span>`).join('');
    const parts = c.bursts.map(b => { const l = L[b.rung] || {};
      return `rung ${b.rung}, ${b.mod} r${l.code_rate || '?'}, ${b.bps.toLocaleString()} bps` + (b.snr4k_db !== null ? `, ${fmtDb(b.snr4k_db)} in 4 kHz` : ''); });
    cap.innerHTML = `<b>${c.place}</b>${c.km ? `, ${c.km.toLocaleString()} km` : ''} · ${c.band}, ${(c.dial_khz / 1000).toFixed(3)} MHz · ` +
      `${c.date} ${c.utc} UTC<br>${parts.join('; ').replace(/^r/, 'R')}. Decoded bit-exact.` +
      (CLIP_NOTES[c.id] ? ` ${CLIP_NOTES[c.id]}` : '') + ` <span class="ev ev-real">real-HF</span>`;
    map.select(c.rx);
  }
  function start() {
    const c = C[sel];
    player.play({ url: c.audio, head, btn, imgS: c.img_s, fromS: c.clip_from_s, onframe: f => map.pulse(f), onstop: () => map.pulse(null) });
  }
  btn.onclick = () => player.playing(btn) ? player.stop() : start();
  map.onpick = rx => {        // a ringed receiver: its recording, or the next of its recordings
    const mine = C.map((c, i) => c.rx === rx ? i : -1).filter(i => i >= 0);
    if (!mine.length) return false;
    const k = mine.indexOf(sel);
    select(mine[(k + 1) % mine.length]); start();
    return true;
  };
  map.ringed = new Set(C.map(c => c.rx));
  map.redraw();
  select(Math.max(0, C.findIndex(c => c.id === 'newzealand_r12')));   // the hero already shows the first
}

(async function main() {
  wireRepoLinks();
  await loadData(['ladder', 'audio', 'decodes', 'clips']);
  renderLadder(); renderStack(); renderPar(); renderTimeline();
  kiwi(); renderClips(renderMap());
  document.querySelectorAll('.bar nav a').forEach(a => a.addEventListener('click', () => document.getElementById('bar').classList.remove('open')));
})();
