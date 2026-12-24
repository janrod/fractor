/* The story page: the KiwiSDR figure, ladder, stack, decode map, incumbents, timeline. */
'use strict';

const LAYERS = [
  ['Operator console', 'scripts/gui/', 'A desktop app for macOS and Linux: station settings, the waterfall, a mailbox. The station outlives its console.', 'Copies: the VARA and ARDOP GUIs, one window per station. Measured: a console crash never leaves the rig keyed.', false],
  ['Host interface', 'fractor_tnc.py', 'A VARA-compatible TCP TNC, so Winlink clients such as Pat connect unchanged.', 'Copies VARA\'s command and data ports and its BUFFER semantics; Pat has exchanged mail over the bench radios through it.', false],
  ['Station', 'station_v0_03.py, radio/', 'One process per radio: Hamlib rig control, the band plan checked on the dial the rig reads back, drive calibration, the CW identification.', 'A separate PTT guard un-keys the transmitter if the station dies. Drive is calibrated against the rig\'s ALC, as every incumbent sets drive once.', false],
  ['Session and turns', 'arq/turn.py', 'Half-duplex burst turns with selective repeat, connection setup, and a silent-turn rule so both ends agree who keys next.', 'Copies the PACTOR and VARA turn structure and Mercury\'s slot arithmetic. The acknowledgement can be a spread-spectrum code the receiver detects below the noise.', false],
  ['Rate control', 'arq/rate_control.py', 'The receiver commands the rung that maximises expected delivered bits, priced on measured frame-error rows, corrected by an outer loop.', 'Copies outer-loop link adaptation from cellular systems. Fractor\'s change is pricing every rung on its measured error curve rather than a threshold table.', true],
  ['Wire format', 'arq/frame.py', 'Frame v9: rung, burst length, the receiver\'s report and command, a CRC on every block.', 'Specified in PROTOCOL.md, with golden vectors for all 15 rungs.', false],
  ['The ladder', 'arq/phy.py', '8 coherent rungs (BPSK to 64-QAM) and 7 robust M-FSK rungs, each with a floor measured under one criterion: at most one frame in ten lost.', 'Two rungs (0 and 15) fly only from a calibrated transmitter, since a rig driven into its ALC breaks dense constellations.', true],
  ['Waveform', 'modem/', 'A single carrier at 2000 baud on 1500 Hz with turbo equalization; under it a split-baud FSK family with its own acquisition preamble.', 'The project\'s bet (design.md §4): one wideband carrier resolves and recombines multipath echoes instead of losing power to nulls between OFDM subcarriers.', true],
  ['Error correction', 'fec/', 'LDPC codes decoded by min-sum belief propagation, inside the turbo loop; a K=9 rate-1/3 convolutional code on the robust rungs.', 'The 802.11n LDPC family plus purpose-built quasi-cyclic codes for the high-rate rungs.', true],
  ['Test harnesses', 'channel_sim/, arq/protosim.py, scripts/stacksim/', 'A Watterson fading simulator, a seeded protocol simulator, and stack-sim: whole stations through a simulated medium.', 'Lockstep stack-sim runs both stations deterministically, so a change is judged by diffing every decision against main.', true],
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
    row.innerHTML = `<span class="id">rung ${d.rung}</span>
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
  LAYERS.forEach(([nm, code, ds, more, ours]) => {
    const d = document.createElement('div');
    d.className = 'layer' + (ours ? ' ours' : '');
    d.innerHTML = `<div class="nm"><b></b><div>${nm}<small>${code}</small></div></div><div class="ds"><span class="tag">${ours ? 'designed here' : 'copied, then measured'}</span>${ds}<div class="more">${more}</div></div>`;
    d.onclick = () => d.classList.toggle('open');
    el.appendChild(d);
  });
}

function renderPar() {
  const t = document.getElementById('parTable');
  t.innerHTML = '<tr><th>channel</th><th>SNR dB@3k</th><th style="text-align:right">PACTOR-4</th><th style="text-align:right">VARA HF</th><th style="text-align:right">Fractor</th><th style="text-align:right">× P4</th></tr>' +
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
  const filt = { family: 'all', band: 'all' };
  const bands = [...new Set(D.rows.map(r => r[2]))].sort((a, b) => parseInt(b) - parseInt(a));
  const ctl = document.getElementById('mapCtl');
  const chip = (txt, key, val) => {
    const c = document.createElement('span'); c.className = 'chip' + (filt[key] === val ? ' on' : ''); c.textContent = txt;
    c.onclick = () => { filt[key] = val; ctl.querySelectorAll(`[data-k=${key}]`).forEach(x => x.classList.toggle('on', x === c)); draw(true); };
    c.dataset.k = key; ctl.appendChild(c);
  };
  chip('every rung', 'family', 'all'); chip('coherent', 'family', 'coherent'); chip('robust', 'family', 'robust');
  const sp = document.createElement('span'); sp.style.width = '14px'; ctl.appendChild(sp);
  chip('all bands', 'band', 'all'); bands.forEach(b => chip(b, 'band', b));

  // Equirectangular centred on 150°E, so Japan sits mid-map and both oceans show.
  const LON0 = 150;
  let W = 0, H = 0, anim = 0, pts = [];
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
    pts = [];
    D.receivers.forEach((r, i) => {
      const a = by.get(i); if (!a) return;
      const okp = a.ok > 0;
      const path = gc(home, [r.lat, r.lon]);
      const n = Math.max(2, Math.round(path.length * prog));
      ctx.beginPath(); let px = null;
      for (let k = 0; k < n; k++) { const [x, y] = proj(path[k][0], path[k][1]);
        if (k === 0 || Math.abs(x - px) > W / 2) ctx.moveTo(x, y); else ctx.lineTo(x, y); px = x; }
      ctx.strokeStyle = okp ? 'rgba(208,245,49,0.35)' : 'rgba(134,144,156,0.12)'; ctx.lineWidth = okp ? 1.2 : 0.8; ctx.stroke();
      const [x, y] = proj(r.lat, r.lon);
      const rad = okp ? 2.5 + Math.min(7, Math.sqrt(a.ok) * 0.55) : 2.5;
      if (prog >= 1) { ctx.beginPath(); ctx.arc(x, y, rad, 0, 7);
        ctx.fillStyle = okp ? C.lime : 'rgba(134,144,156,0.5)'; ctx.fill(); }
      pts.push({ x, y, rad: Math.max(rad, 6), r, a });
    });
    const [hx, hy] = proj(home[0], home[1]);
    ctx.beginPath(); ctx.arc(hx, hy, 5, 0, 7); ctx.fillStyle = C.blue; ctx.fill();
    ctx.font = '600 11px JetBrains Mono'; ctx.fillStyle = C.blue; ctx.fillText('transmitter, Tokyo', hx + 9, hy + 4);
    if (prog < 1) requestAnimationFrame(() => draw(false));
  }
  cv.addEventListener('mousemove', e => {
    const b = cv.getBoundingClientRect(), mx = e.clientX - b.left, my = e.clientY - b.top;
    const p = pts.find(q => Math.hypot(q.x - mx, q.y - my) < q.rad + 3);
    if (!p) { tip.style.display = 'none'; return; }
    tip.style.display = 'block'; tip.style.left = Math.min(mx + 14, b.width - 220) + 'px'; tip.style.top = (my + 10) + 'px';
    tip.innerHTML = `<b>${p.r.place}</b> · ${p.r.km.toLocaleString()} km<br>${p.a.ok} of ${p.a.fr} frames decoded` +
      (p.a.rungs.size ? `<br>rungs ${[...p.a.rungs].join(', ')}` : '') + (p.a.best !== null ? `<br>deepest ${p.a.best} dB@4k` : '');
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
}

/* ---- the KiwiSDR figure: the Auckland recording, with a playhead over the image ---- */
function kiwi() {
  const btn = document.getElementById('kiwiPlay'), head = document.getElementById('kiwiHead');
  const IMG_T0 = 108, IMG_T1 = 172, CLIP_T0 = 144;      // seconds into the capture (scripts/site/make_media.py)
  let src = null, t0 = 0, dur = 0;
  function tick() {
    if (!src) return;
    const t = CLIP_T0 + (audioCtx.currentTime - t0);
    head.style.left = ((t - IMG_T0) / (IMG_T1 - IMG_T0) * 100) + '%';
    requestAnimationFrame(tick);
  }
  function stop() { if (src) { try { src.stop(); } catch (e) { /* ended */ } } src = null; head.style.display = 'none'; btn.lastChild.textContent = 'Listen'; }
  btn.onclick = async () => {
    if (src) { stop(); return; }
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const { x, fs } = await loadWav('data/audio/kiwi_auckland_2026-11-07.wav');
    const b = audioCtx.createBuffer(1, x.length, fs); b.copyToChannel(x, 0);
    src = audioCtx.createBufferSource(); const g = audioCtx.createGain(); g.gain.value = 0.5;
    src.buffer = b; src.connect(g).connect(audioCtx.destination); src.start();
    t0 = audioCtx.currentTime; dur = x.length / fs; head.style.display = 'block'; btn.lastChild.textContent = 'Stop';
    const me = src; src.onended = () => { if (src === me) stop(); };
    requestAnimationFrame(tick);
  };
}

(async function main() {
  wireRepoLinks();
  await loadData(['ladder', 'audio', 'decodes']);
  renderLadder(); renderStack(); renderPar(); renderTimeline(); renderMap();
  kiwi();
  document.querySelectorAll('.bar nav a').forEach(a => a.addEventListener('click', () => document.getElementById('bar').classList.remove('open')));
})();
