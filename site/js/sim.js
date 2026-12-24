/* The simulator. Data from scripts/site/export_site_data.py; the channel and receiver views are models (common.js). */
'use strict';

const FS = 8000, NFFT = 1024, HOP = 80, F_LO = 150, F_HI = 2850;
const PAR = [  // Take Three and main 2026-12-08 lockstep, SNR in 3 kHz (docs/RESULTS.md "vs PACTOR-4")
  ['WGN', 20, 5373, 3147, 2406], ['WGN', 10, 2107, 733, 1213], ['WGN', 5, 547, 307, 758], ['WGN', 0, 213, 160, 270],
  ['MPG', 20, 2867, 1573, 1952], ['MPG', 10, 1027, 413, 1080], ['MPG', 5, 320, 227, 389],
  ['MPP', 15, 2027, 960, 1471], ['MPP', 0, 133, 133, 114],
];
// The station's measured steady state, stack-sim lockstep 2026-12-21 (docs/bench_results/g1_top_rung15_2026-12-21.md):
// marginal on-air bps between 60 and 120 kB, SNR in 3 kHz on the study's WGN channel.
const MEASURED = { 15: { snr3k: 30, bps: 5341, label: 'WGN 30 dB' }, 0: { snr3k: 20, bps: 3258, label: 'WGN 20 dB' } };
const CAL_DESC = {
  calibrated: 'Drive set against the rig\'s ALC at bring-up: the default since 2026-12-11. Every rung may fly.',
  uncalibrated: 'A band never calibrated: rung 15 stays off, since 64-QAM breaks in a compressing amplifier.',
  limp: 'A rig that cannot calibrate: rungs 0 and 15 stay off, and control stays on the robust path.',
};

const S = { snr: 8, ch: 'good', dop: 'known', cal: 'calibrated', manual: 'auto', sound: false };
const clips = {};          // rung -> {x, an}
let L = [], byRung = {};
const chName = k => k === 'awgn' ? 'AWGN' : k;     // in running prose
const FONT = '500 11.5px Manrope, sans-serif', NUM = '500 10.5px JetBrains Mono, monospace';

/* ---------- selector lookups (exported table) ---------- */
function tableKey(dopKnown = S.dop === 'known') {
  return `${S.cal}|${dopKnown ? CHANNELS[S.ch].doppler : 'unknown'}`;
}
function snrIndex(snr) {
  const g = DATA.selector.snr, i = Math.round((snr - g[0]) / 0.5);
  return Math.max(0, Math.min(g.length - 1, i));
}
function pick(snr = S.snr, dopKnown) { return DATA.selector.table[tableKey(dopKnown)].choice[snrIndex(snr)]; }
function priced(r, snr = S.snr) { return DATA.selector.table[tableKey()].goodput[String(r)][snrIndex(snr)]; }
function rungOnAir() { return S.manual === 'auto' ? pick() : Number(S.manual); }
function ferRow(r) {       // the row a session reads on this channel; coherent rows stop at moderate
  const f = DATA.fer[String(r)].rows, c = CHANNELS[S.ch].fer;
  if (f[c]) return { ch: c, exact: true };
  return { ch: 'moderate', exact: false };
}
function whyOff(d) {
  if (d.needs_calibrated_drive && S.cal !== 'calibrated') return 'Needs a calibrated transmitter';
  if (d.needs_calibrated_family && S.cal === 'limp') return 'Withheld in limp mode';
  const dop = S.dop === 'known' ? CHANNELS[S.ch].doppler : null;
  if (d.max_doppler_hz && (dop === null || dop > 0.5)) return dop === null ? 'Waits for a Doppler measurement' : 'Doppler gate: the spread is too fast';
  return S.snr < d.floor_db ? 'Below its floor here' : 'Priced at zero here';
}

/* ---------- controls ---------- */
function buildControls() {
  const seg = document.getElementById('chSeg');
  Object.entries(CHANNELS).forEach(([k, c]) => {
    const b = document.createElement('button'); b.textContent = c.label; b.dataset.v = k; if (k === S.ch) b.className = 'on';
    seg.appendChild(b);
  });
  const segs = { chSeg: 'ch', dopSeg: 'dop', calSeg: 'cal' };
  Object.entries(segs).forEach(([id, key]) => {
    document.getElementById(id).addEventListener('click', e => {
      const b = e.target.closest('button'); if (!b) return;
      S[key] = b.dataset.v;
      document.querySelectorAll(`#${id} button`).forEach(x => x.classList.toggle('on', x === b));
      changed();
    });
  });
  const sel = document.getElementById('rungSel');
  sel.innerHTML = '<option value="auto">Auto: the selector\'s pick</option>' +
    L.map(d => `<option value="${d.rung}">Rung ${d.rung}: ${d.modulation} r${d.code_rate}, ${fmtBps(d.info_bps)}</option>`).join('');
  sel.onchange = () => { S.manual = sel.value; changed(); };
  const sn = document.getElementById('snr');
  sn.oninput = () => { S.snr = Number(sn.value); changed(); };
  document.getElementById('sound').onclick = toggleSound;
}

const PRESETS = [   // a few paths worth seeing; each is just a state
  ['Strong path', { snr: 24, ch: 'awgn', dop: 'known', cal: 'calibrated' }],
  ['Typical DX', { snr: 6, ch: 'good', dop: 'known', cal: 'calibrated' }],
  ['Session opening', { snr: 18, ch: 'good', dop: 'unknown', cal: 'calibrated' }],
  ['Fast fading', { snr: 14, ch: 'poor', dop: 'known', cal: 'calibrated' }],
  ['Flutter', { snr: 12, ch: 'flutter', dop: 'known', cal: 'calibrated' }],
  ['Under the noise', { snr: -15, ch: 'moderate', dop: 'known', cal: 'calibrated' }],
  ['Limp rig', { snr: 20, ch: 'good', dop: 'known', cal: 'limp' }],
];
function buildPresets() {
  const el = document.getElementById('presets');
  PRESETS.forEach(([name, st]) => {
    const b = document.createElement('button'); b.className = 'chip'; b.textContent = name;
    b.onclick = () => { Object.assign(S, st, { manual: 'auto' }); syncControls(); changed(); };
    el.appendChild(b);
  });
}
function markPreset() {
  document.querySelectorAll('#presets .chip').forEach((b, i) => { const st = PRESETS[i][1];
    b.classList.toggle('on', S.manual === 'auto' && Object.entries(st).every(([k, v]) => S[k] === v)); });
}

/** The state lives in the URL, so a view can be linked: sim.html#snr=-15&ch=poor&cal=limp&rung=7 */
function readHash() {
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.has('snr')) S.snr = Math.max(-26, Math.min(32, Math.round(Number(h.get('snr')) * 2) / 2 || 0));
  if (CHANNELS[h.get('ch')]) S.ch = h.get('ch');
  if (['known', 'unknown'].includes(h.get('dop'))) S.dop = h.get('dop');
  if (CAL_DESC[h.get('cal')]) S.cal = h.get('cal');
  if (h.has('rung') && byRung[h.get('rung')]) S.manual = h.get('rung');
  syncControls();
}
function syncControls() {
  document.getElementById('snr').value = S.snr;
  document.getElementById('rungSel').value = S.manual;
  [['chSeg', S.ch], ['dopSeg', S.dop], ['calSeg', S.cal]].forEach(([id, v]) =>
    document.querySelectorAll(`#${id} button`).forEach(b => b.classList.toggle('on', b.dataset.v === v)));
}
function writeHash() {
  const h = `snr=${S.snr}&ch=${S.ch}&dop=${S.dop}&cal=${S.cal}` + (S.manual === 'auto' ? '' : `&rung=${S.manual}`);
  history.replaceState(null, '', '#' + h);
}

let lastRung = null, regenTimer = null;
function changed() {
  writeHash(); markPreset();
  const r = rungOnAir(), d = byRung[r], ch = CHANNELS[S.ch];
  document.getElementById('snrV').textContent = (S.snr > 0 ? '+' : '') + S.snr.toFixed(1) + ' dB';
  document.getElementById('snr3k').textContent = `${(S.snr + 1.25).toFixed(1)} dB in 3 kHz, the bandwidth the incumbent studies quote`;
  document.getElementById('chDesc').textContent = ch.desc + (ch.spread ? '. The tracker reads about ' + ch.doppler + ' Hz.' : '.');
  document.getElementById('dopV').textContent = S.dop === 'known' ? ch.doppler + ' Hz' : '—';
  document.getElementById('calDesc').textContent = CAL_DESC[S.cal];
  document.getElementById('roRung').innerHTML = `<span style="color:${rungColor(r, L)}">${r}</span> <span class="hint">${d.modulation} r${d.code_rate}</span>`;
  document.getElementById('roGp').textContent = fmtBps(priced(r));
  document.getElementById('roLine').textContent = fmtBps(d.info_bps);
  const ms = MEASURED[r];
  document.getElementById('roMeas').innerHTML = ms ? `${fmtBps(ms.bps)} <span class="hint">${ms.label}</span>` : '<span class="hint">Not run</span>';
  document.getElementById('roMeas').title = ms ? `rung ${r}'s steady state in a whole session, stack-sim, 2026-12-21` : 'no steady-state session measured for this rung';
  const fr = ferRow(r), fer = ferOf(r, fr.ch, S.snr);
  document.getElementById('roFer').textContent = fer === null ? 'no row' : fer < 0.001 ? '< 0.001' : fer.toFixed(3);
  document.getElementById('roFs').textContent = d.frame_s.toFixed(2) + ' s';
  const auto = pick();
  document.getElementById('roWhy').textContent = S.manual === 'auto'
    ? `The selector names rung ${auto}: the most delivered bits it can price here.`
    : (Number(S.manual) === auto ? 'Your pick is also the selector\'s.' : `The selector would name rung ${auto}; yours is shown on the air.`);
  renderSelector(); drawFer(); drawTp();
  if (r !== lastRung) { lastRung = r; ensureClip(r).then(() => regen(true)); }
  else { clearTimeout(regenTimer); regenTimer = setTimeout(() => regen(false), 60); }
  document.getElementById('rxTitle').firstChild.textContent = d.family === 'coherent'
    ? 'The receiver: symbols after the equalizer ' : 'The receiver: tone energies, symbol by symbol ';
}

/* ---------- the selector panel ---------- */
const SHORT_WHY = { 'Needs a calibrated transmitter': 'Needs calibration', 'Withheld in limp mode': 'Limp mode',
  'Waits for a Doppler measurement': 'Needs Doppler', 'Doppler gate: the spread is too fast': 'Doppler gate',
  'Below its floor here': 'Below floor', 'Priced at zero here': 'Priced at zero' };
function renderSelector() {
  const auto = pick(), shown = rungOnAir(), el = document.getElementById('selList');
  const lo = Math.log10(1), hi = Math.log10(8000);
  el.innerHTML = L.map(d => {
    const g = priced(d.rung), on = g > 0, col = rungColor(d.rung, L);
    const w = on ? Math.max(1, (Math.log10(Math.max(g, 1)) - lo) / (hi - lo) * 100) : 0;
    const wl = (Math.log10(d.info_bps) - lo) / (hi - lo) * 100;
    const out = d.rung === shown && shown !== auto ? ' style="outline:1px dashed #86909C"' : '';
    return `<div class="sel-row ${d.rung === auto ? 'pick' : ''} ${on ? '' : 'off'}"${out}>
      <span class="r">${d.rung}</span><span class="m">${d.modulation} r${d.code_rate}</span>
      <span class="b"><i class="ghost" style="width:${wl}%;background:${col}"></i><i style="width:${w}%;background:${col}"></i></span>${on
        ? `<span class="v">${fmtBps(g)}</span>` : `<span class="v off" title="${whyOff(d)}">${SHORT_WHY[whyOff(d)] || whyOff(d)}</span>`}</div>`;
  }).join('');
}

/* ---------- audio, channel, playback ---------- */
async function ensureClip(r) {
  if (clips[r]) return clips[r];
  const { x } = await loadWav('data/' + DATA.audio.clips[r].file);
  const gap = Math.round(0.6 * FS), xx = new Float32Array(x.length + gap);
  xx.set(x, 0);                                   // the key-down, then 0.6 s of noise before the next
  clips[r] = { x: xx, an: analytic(xx) };
  return clips[r];
}
let buf = null, cursor = 0, loopN = 0, tOffset = 0;
function regen(resetCursor) {
  const r = rungOnAir(), c = clips[r]; if (!c) return;
  const keep = resetCursor ? 0 : cursor;
  const res = channelize(c.x, c.an, FS, S.snr, CHANNELS[S.ch], 1000 + loopN, tOffset);
  buf = { y: res.y, x: c.x, gain: res.gain, sigma: res.sigma, r };
  cursor = Math.min(keep, buf.y.length - 1);
  if (resetCursor) { avgSpec = null; airStep(HOP * 300); }   // fill the waterfall with the last 2.4 s
  if (S.sound) startAudio();
}
function nextLoop() {
  tOffset += buf.y.length / FS; loopN++;
  const c = clips[buf.r];
  const res = channelize(c.x, c.an, FS, S.snr, CHANNELS[S.ch], 1000 + loopN, tOffset);
  buf = { y: res.y, x: c.x, gain: res.gain, sigma: res.sigma, r: buf.r };
  cursor = 0;
  if (S.sound) startAudio();
}
let actx = null, src = null, audioT0 = 0, audioC0 = 0;
function startAudio() {
  if (!actx) return;
  if (src) { try { src.stop(); } catch (e) { /* stopped */ } }
  const b = actx.createBuffer(1, buf.y.length, FS);
  let pk = 0; for (let i = 0; i < buf.y.length; i++) pk = Math.max(pk, Math.abs(buf.y[i]));
  const y = new Float32Array(buf.y.length); for (let i = 0; i < y.length; i++) y[i] = buf.y[i] / (pk || 1) * 0.5;
  b.copyToChannel(y, 0);
  src = actx.createBufferSource(); src.buffer = b; src.connect(actx.destination);
  src.start(0, cursor / FS); audioT0 = actx.currentTime; audioC0 = cursor;
}
function toggleSound() {
  S.sound = !S.sound;
  document.getElementById('sound').lastChild.textContent = S.sound ? 'Sound off' : 'Sound on';
  document.getElementById('sound').classList.toggle('on', S.sound);
  if (S.sound) { if (!actx) actx = new (window.AudioContext || window.webkitAudioContext)(); actx.resume(); startAudio(); }
  else if (src) { try { src.stop(); } catch (e) { /* stopped */ } src = null; }
}

/* ---------- the air: spectrum, waterfall, scope ---------- */
const win = new Float64Array(NFFT).map((_, i) => 0.5 - 0.5 * Math.cos(2 * Math.PI * i / NFFT));
const W2 = NFFT * 3 / 8;
const fre = new Float64Array(NFFT), fim = new Float64Array(NFFT);
let avgSpec = null, wfOff = document.createElement('canvas'), lastNow = performance.now(), hopAcc = 0;
function specAt(pos) {
  for (let i = 0; i < NFFT; i++) { const j = pos - NFFT + i; fre[i] = (j >= 0 ? buf.y[j] : 0) * win[i]; fim[i] = 0; }
  fft(fre, fim, false);
  const k0 = Math.floor(F_LO / FS * NFFT), k1 = Math.ceil(F_HI / FS * NFFT), n0 = buf.sigma * buf.sigma * W2;
  const out = new Float32Array(k1 - k0);
  for (let k = k0; k < k1; k++) out[k - k0] = 10 * Math.log10((fre[k] * fre[k] + fim[k] * fim[k]) / n0 + 1e-6);
  return out;
}
function airFrame(now) {
  requestAnimationFrame(airFrame);
  if (!buf) return;
  const dt = Math.min(0.1, (now - lastNow) / 1000); lastNow = now;
  let adv;
  if (S.sound && actx && src) {
    const target = audioC0 + Math.round((actx.currentTime - audioT0) * FS);
    adv = Math.max(0, target - cursor);
  } else adv = Math.round(dt * FS);
  airStep(adv);
}
/** Advance the air by `adv` samples: waterfall rows, spectrum, scope and receiver. */
function airStep(adv) {
  const wf = document.getElementById('wfCv');
  const f = fitCanvas(wf); const { ctx, w, h } = f;
  if (wfOff.width !== Math.round(w) || wfOff.height !== Math.round(h)) { wfOff.width = Math.round(w); wfOff.height = Math.round(h); }
  const oc = wfOff.getContext('2d');
  hopAcc += adv;
  const rows = Math.min(wfOff.height, Math.floor(hopAcc / HOP)); hopAcc = 0;
  if (rows > 0) {
    oc.drawImage(wfOff, 0, rows);
    const img = oc.createImageData(wfOff.width, rows);
    for (let r = 0; r < rows; r++) {
      cursor += HOP;
      if (cursor >= buf.y.length) { nextLoop(); }
      const sp = specAt(cursor);
      avgSpec = avgSpec && avgSpec.length === sp.length ? avgSpec.map((v, i) => 0.9 * v + 0.1 * Math.pow(10, sp[i] / 10)) : sp.map(v => Math.pow(10, v / 10));  // average power, not dB
      for (let x = 0; x < wfOff.width; x++) {
        const v = sp[Math.floor(x / wfOff.width * sp.length)];
        const c = Math.max(0, Math.min(255, Math.round((v + 2) * 7.5)));
        const o = ((rows - 1 - r) * wfOff.width + x) * 4;
        img.data[o] = CMAP[c * 3]; img.data[o + 1] = CMAP[c * 3 + 1]; img.data[o + 2] = CMAP[c * 3 + 2]; img.data[o + 3] = 255;
      }
    }
    oc.putImageData(img, 0, 0);
  }
  ctx.drawImage(wfOff, 0, 0, w, h);
  ctx.fillStyle = 'rgba(233,238,243,0.6)'; ctx.font = NUM;
  [500, 1000, 1500, 2000, 2500].forEach(fq => { const x = (fq - F_LO) / (F_HI - F_LO) * w; ctx.fillRect(x, 0, 1, 5); ctx.fillText(fq + ' Hz', x + 3, 12); });
  drawSpec(); drawScope(); drawRx(Math.min(adv, FS));
}
function drawSpec() {
  const { ctx, w, h } = fitCanvas(document.getElementById('specCv'));
  ctx.fillStyle = '#080A0D'; ctx.fillRect(0, 0, w, h);
  const top = 45, bot = -8, Y = v => (top - v) / (top - bot) * h;
  ctx.strokeStyle = 'rgba(134,144,156,0.15)'; ctx.fillStyle = C.muted; ctx.font = NUM;
  [0, 10, 20, 30, 40].forEach(v => { ctx.beginPath(); ctx.moveTo(0, Y(v)); ctx.lineTo(w, Y(v)); ctx.stroke(); ctx.fillText(v + ' dB', 4, Y(v) - 2); });
  ctx.font = FONT; ctx.fillText('Spectrum, above the noise in each bin', 52, 13);
  if (!avgSpec) return;
  ctx.beginPath();
  for (let i = 0; i < avgSpec.length; i++) { const x = i / avgSpec.length * w, v = Y(Math.max(bot, 10 * Math.log10(avgSpec[i] + 1e-9))); i ? ctx.lineTo(x, v) : ctx.moveTo(x, v); }
  ctx.strokeStyle = C.lime; ctx.lineWidth = 1.2; ctx.stroke();
  ctx.lineTo(w, h); ctx.lineTo(0, h); ctx.closePath(); ctx.fillStyle = 'rgba(208,245,49,0.07)'; ctx.fill();
}
function drawScope() {
  const { ctx, w, h } = fitCanvas(document.getElementById('scopeCv'));
  ctx.fillStyle = '#080A0D'; ctx.fillRect(0, 0, w, h);
  const n = 480, c = Math.max(n, cursor);
  let pk = 1e-6; for (let i = c - n; i < c; i++) pk = Math.max(pk, Math.abs(buf.x[i] || 0) * 1.6, Math.abs(buf.y[i] || 0));
  [[buf.y, C.blue, 1.1], [buf.x, 'rgba(208,245,49,0.75)', 1]].forEach(([a, col, lw]) => {
    ctx.beginPath();
    for (let i = 0; i < n; i++) { const v = a[c - n + i] || 0, x = i / n * w, y = h / 2 - v / pk * h * 0.46; i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
    ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.stroke();
  });
  ctx.fillStyle = C.muted; ctx.font = NUM; ctx.fillText('60 ms', 4, 12);
}

/* ---------- the receiver model ---------- */
const CONST = {
  'BPSK': [[1, 0], [-1, 0]],
  'QPSK': [[1, 1], [1, -1], [-1, 1], [-1, -1]].map(([a, b]) => [a / Math.SQRT2, b / Math.SQRT2]),
  '8-PSK': Array.from({ length: 8 }, (_, k) => [Math.cos(k * Math.PI / 4 + Math.PI / 8), Math.sin(k * Math.PI / 4 + Math.PI / 8)]),
  '16-QAM': (() => { const p = []; for (const a of [-3, -1, 1, 3]) for (const b of [-3, -1, 1, 3]) p.push([a / Math.sqrt(10), b / Math.sqrt(10)]); return p; })(),
  '64-QAM': (() => { const p = []; for (let a = -7; a <= 7; a += 2) for (let b = -7; b <= 7; b += 2) p.push([a / Math.sqrt(42), b / Math.sqrt(42)]); return p; })(),
};
const RR = rng(99);
let rxRows = [], rxSym = 0, rxRung = null;
function drawRx(adv) {
  const cv = document.getElementById('rxCv'), { ctx, w, h } = fitCanvas(cv), d = byRung[buf.r];
  const g = buf.gain[Math.min(buf.gain.length - 1, cursor >> 6)] || 1;
  const keyed = Math.abs(buf.x[Math.min(cursor, buf.x.length - 1)]) > 1e-4 || buf.x.slice(Math.max(0, cursor - 400), cursor).some(v => Math.abs(v) > 1e-4);
  const snrLin = Math.pow(10, S.snr / 10);
  if (rxRung !== buf.r) { rxRung = buf.r; rxRows = []; ctx.fillStyle = '#080A0D'; ctx.fillRect(0, 0, w, h); }
  if (d.family === 'coherent') {
    const pts = CONST[d.modulation], esn0 = snrLin * 2, sd = Math.sqrt(1 / esn0 / 2), a = Math.sqrt(g);
    // Between frames (the clip's 0.6 s key-up) the last cloud is held, not faded to black: an empty plot reads as broken.
    if (keyed) { ctx.fillStyle = 'rgba(8,10,13,0.09)'; ctx.fillRect(0, 0, w, h); }
    const sc = Math.min(w, h) * 0.3, cx = w / 2, cy = h / 2;
    ctx.fillStyle = '#080A0D'; ctx.fillRect(0, 0, w, 22);
    ctx.strokeStyle = 'rgba(134,144,156,0.25)'; ctx.beginPath(); ctx.moveTo(cx - sc * 1.6, cy); ctx.lineTo(cx + sc * 1.6, cy); ctx.moveTo(cx, cy - sc * 1.6); ctx.lineTo(cx, cy + sc * 1.6); ctx.stroke();
    if (keyed) {
      ctx.fillStyle = rungColor(d.rung, L);
      for (let i = 0; i < 60; i++) {
        const p = pts[Math.floor(RR.u() * pts.length)];
        const x = a * p[0] + sd * RR.g(), y = a * p[1] + sd * RR.g();
        ctx.beginPath(); ctx.arc(cx + x * sc, cy - y * sc, 1.6, 0, 7); ctx.fill();
      }
    } else { ctx.font = FONT; ctx.fillStyle = C.muted; ctx.fillText('Between frames: the last symbols held', 10, 15); }
    ctx.strokeStyle = 'rgba(233,238,243,0.8)';
    pts.forEach(p => { const x = cx + p[0] * sc, y = cy - p[1] * sc; ctx.beginPath(); ctx.moveTo(x - 3, y); ctx.lineTo(x + 3, y); ctx.moveTo(x, y - 3); ctx.lineTo(x, y + 3); ctx.stroke(); });
    document.getElementById('rxWhy').textContent = `Es/N0 ${(10 * Math.log10(esn0 * g)).toFixed(1)} dB this instant (fading gain ${(10 * Math.log10(g)).toFixed(1)} dB). ` +
      `One tap, ideal phase tracking; the turbo equalizer and the LDPC decoder work on this cloud together.`;
  } else {
    const f = d.fsk, M = f.m, esn0 = snrLin * 4000 / f.baud;
    rxSym += adv / FS * Math.min(f.baud, 40);
    const n = Math.floor(rxSym); rxSym -= n;
    for (let k = 0; k < n && keyed; k++) {
      const tx = Math.floor(RR.u() * M), row = new Float32Array(M);
      for (let m = 0; m < M; m++) {
        const re = (m === tx ? Math.sqrt(esn0 * g) : 0) + RR.g() * Math.SQRT1_2, im = RR.g() * Math.SQRT1_2;
        row[m] = re * re + im * im;
      }
      rxRows.unshift({ row, tx }); if (rxRows.length > 60) rxRows.pop();
    }
    ctx.fillStyle = '#080A0D'; ctx.fillRect(0, 0, w, h);
    const cw = w / M, rh = h / 60, top = Math.max(1, 10 * Math.log10(esn0) + 6);
    rxRows.forEach(({ row, tx }, i) => {
      for (let m = 0; m < M; m++) {
        const v = Math.max(0, Math.min(255, Math.round((10 * Math.log10(row[m] + 1e-9) + 3) / (top + 3) * 255)));
        ctx.fillStyle = `rgb(${CMAP[v * 3]},${CMAP[v * 3 + 1]},${CMAP[v * 3 + 2]})`;
        ctx.fillRect(m * cw, i * rh, cw - (M > 16 ? 0 : 1), rh);
      }
      ctx.fillStyle = 'rgba(255,45,85,0.9)'; ctx.fillRect(tx * cw + cw / 2 - 1, i * rh, 2, rh);
    });
    document.getElementById('rxWhy').textContent = `${M} tones, ${f.baud.toFixed(1)} symbols/s (shown at most 40/s). Es/N0 ${(10 * Math.log10(esn0 * g)).toFixed(1)} dB a symbol. ` +
      `Red: the tone sent. A rate-1/3 convolutional code and interleaving carry the symbols the noise wins.`;
  }
}

/* ---------- FER rows ---------- */
function chartAxes(ctx, w, h, pad, xr, yr, ylog, yfmt) {
  const X = v => pad.l + (v - xr[0]) / (xr[1] - xr[0]) * (w - pad.l - pad.r);
  const Y = ylog ? v => pad.t + (Math.log10(yr[1]) - Math.log10(Math.max(v, yr[0]))) / (Math.log10(yr[1]) - Math.log10(yr[0])) * (h - pad.t - pad.b)
                 : v => pad.t + (yr[1] - v) / (yr[1] - yr[0]) * (h - pad.t - pad.b);
  ctx.fillStyle = '#080A0D'; ctx.fillRect(0, 0, w, h);
  ctx.strokeStyle = 'rgba(134,144,156,0.14)'; ctx.fillStyle = C.muted; ctx.font = NUM; ctx.lineWidth = 1;
  for (let s = Math.ceil(xr[0] / 10) * 10; s <= xr[1]; s += 10) { ctx.beginPath(); ctx.moveTo(X(s), pad.t); ctx.lineTo(X(s), h - pad.b); ctx.stroke(); ctx.fillText(s + ' dB', X(s) - 12, h - 6); }
  (ylog ? [1, 10, 100, 1000, 10000].filter(v => v >= yr[0] && v <= yr[1]) : [0, 0.25, 0.5, 0.75, 1]).forEach(v => {
    ctx.beginPath(); ctx.moveTo(pad.l, Y(v)); ctx.lineTo(w - pad.r, Y(v)); ctx.stroke(); ctx.fillText(yfmt(v), 4, Math.max(11, Y(v) + 4)); });
  return { X, Y };
}
function drawFer() {
  const { ctx, w, h } = fitCanvas(document.getElementById('ferCv'));
  const { X, Y } = chartAxes(ctx, w, h, { l: 36, r: 10, t: 16, b: 20 }, [-26, 32], [0, 1], false, v => v.toFixed(2));
  ctx.setLineDash([4, 4]); ctx.strokeStyle = 'rgba(255,159,28,0.6)'; ctx.beginPath(); ctx.moveTo(X(-26), Y(0.1)); ctx.lineTo(X(32), Y(0.1)); ctx.stroke(); ctx.setLineDash([]);
  const shown = rungOnAir(), c = CHANNELS[S.ch].fer; let missing = []; const tags = [];
  L.forEach(d => {
    const f = DATA.fer[String(d.rung)], row = f.rows[c];
    if (!row || row.some(v => v === null)) { missing.push(d.rung); return; }
    ctx.beginPath();
    const g0 = f.grid[0], g1 = f.grid[f.grid.length - 1];            // measured range only: no clamped tails
    for (let s = g0; s <= g1; s += 0.25) { const v = interp(f.grid, row, s); const x = X(s), y = Y(v); s === g0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); }
    ctx.strokeStyle = rungColor(d.rung, L); ctx.lineWidth = d.rung === shown ? 2.6 : 1; ctx.globalAlpha = d.rung === shown ? 1 : 0.5; ctx.stroke(); ctx.globalAlpha = 1;
    let cross = null; for (let s = g0; s <= g1; s += 0.25) if (interp(f.grid, row, s) <= 0.1) { cross = s; break; }   // measured range only
    if (cross !== null) tags.push({ x: X(cross), r: d.rung });
  });
  // Each row's label where it crosses the floor line, stacked upward where labels would collide.
  ctx.font = NUM; const lanes = [];
  tags.sort((a, b) => a.x - b.x).forEach(t => {
    const tw = ctx.measureText(String(t.r)).width + 5;
    let k = 0; while (lanes[k] !== undefined && lanes[k] > t.x - tw / 2) k++;
    lanes[k] = t.x + tw / 2;
    ctx.fillStyle = rungColor(t.r, L); ctx.globalAlpha = t.r === shown ? 1 : 0.8; ctx.font = t.r === shown ? '700 11px JetBrains Mono, monospace' : NUM;
    ctx.fillText(String(t.r), t.x - tw / 2 + 2, Y(0.1) - 5 - k * 12); ctx.globalAlpha = 1;
  });
  ctx.strokeStyle = C.text; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(X(S.snr), 10); ctx.lineTo(X(S.snr), h - 20); ctx.stroke();
  document.getElementById('ferNote').textContent = `Measured frame error rate against SNR on the ${chName(S.ch)} rows. The dashed line is the floor criterion, one frame in ten. ` +
    (missing.length ? `No ${chName(S.ch)} row for rung${missing.length > 1 ? 's' : ''} ${missing.join(', ')}: the selector prices ${missing.length > 1 ? 'them' : 'it'} on the floor rule.` : '') +
    ' Coherent rows: the station chain (passband-sim); robust rows: the crawl survey (sim).';
}

/* ---------- throughput ---------- */
function drawTp() {
  const { ctx, w, h } = fitCanvas(document.getElementById('tpCv'));
  const { X, Y } = chartAxes(ctx, w, h, { l: 46, r: 10, t: 10, b: 20 }, [-26, 32], [1, 10000], true, v => v >= 1000 ? v / 1000 + 'k' : String(v));
  ctx.beginPath(); ctx.setLineDash([3, 4]);
  for (let s = -26; s <= 32; s += 0.5) { const sl = Math.pow(10, s / 10), cap = 2648 * Math.log2(1 + sl * 4000 / 2648); s === -26 ? ctx.moveTo(X(s), Y(cap)) : ctx.lineTo(X(s), Y(cap)); }
  ctx.strokeStyle = 'rgba(134,144,156,0.6)'; ctx.stroke(); ctx.setLineDash([]);
  const T = DATA.selector.table[tableKey()], sn = DATA.selector.snr;
  ctx.beginPath(); let started = false;
  sn.forEach((s, i) => { const r = T.choice[i], g = T.goodput[String(r)][i]; if (g <= 0) return; started ? ctx.lineTo(X(s), Y(g)) : ctx.moveTo(X(s), Y(g)); started = true; });
  ctx.strokeStyle = C.lime; ctx.lineWidth = 2; ctx.stroke();
  ctx.beginPath(); started = false; ctx.setLineDash([5, 3]);            // the picked rung's line rate while keyed
  sn.forEach((s, i) => { const r = T.choice[i], g = T.goodput[String(r)][i]; if (g <= 0) return; const v = byRung[r].info_bps;
    started ? ctx.lineTo(X(s), Y(v)) : ctx.moveTo(X(s), Y(v)); started = true; });
  ctx.strokeStyle = 'rgba(208,245,49,0.45)'; ctx.lineWidth = 1.2; ctx.stroke(); ctx.setLineDash([]);
  const cls = CHANNELS[S.ch].incumbent;
  const mark = (s, v, col, shape) => { const x = X(s - 1.25), y = Y(v); ctx.fillStyle = col; ctx.beginPath();
    if (shape === 'sq') ctx.rect(x - 4, y - 4, 8, 8); else if (shape === 'tri') { ctx.moveTo(x, y - 5); ctx.lineTo(x + 5, y + 4); ctx.lineTo(x - 5, y + 4); } else ctx.arc(x, y, 4.5, 0, 7);
    ctx.fill(); };
  if (cls) PAR.filter(p => p[0] === cls).forEach(([, s, p4, va, fr]) => { mark(s, p4, C.yellow, 'sq'); mark(s, va, C.violet, 'tri'); mark(s, fr, C.blue, 'dot'); });
  if (cls === 'WGN') Object.entries(MEASURED).forEach(([r, m]) => { const x = X(m.snr3k - 1.25), y = Y(m.bps);
    ctx.strokeStyle = C.text; ctx.lineWidth = 1.6; ctx.beginPath(); ctx.moveTo(x, y - 6); ctx.lineTo(x + 6, y); ctx.lineTo(x, y + 6); ctx.lineTo(x - 6, y); ctx.closePath(); ctx.stroke();
    ctx.fillStyle = C.text; ctx.font = FONT; ctx.fillText(`Rung ${r}`, x - 52, y - 7); });
  ctx.strokeStyle = C.text; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(X(S.snr), 10); ctx.lineTo(X(S.snr), h - 20); ctx.stroke();
  document.getElementById('tpNote').textContent = cls
    ? `Points: whole sessions on the ${cls} channel of the Winlink/N5TW study (Take Three), counting on-air bytes; Fractor's ` +
      'in stack-sim, lockstep, 2026-12-08. The steady state is the station\'s on rungs 0 and 15 once a session has climbed ' +
      '(stack-sim, 2026-12-21); a whole session also pays for its opening.'
    : `The incumbent study has no ${chName(S.ch)} channel. Pick AWGN (its WGN), Good (MPG) or Poor (MPP) to compare.`;
}

/* ---------- the session toy ---------- */
const SS = { on: false, t: 0, speed: 10, turns: [], bits: 0, frames: 0, lost: 0, drift: 0, next: 0, R: rng(5) };
function sessReset() { Object.assign(SS, { t: 0, turns: [], bits: 0, frames: 0, lost: 0, drift: 0, next: 0, R: rng(5) }); drawSess(); }
function sessTurn() {
  const ch = CHANNELS[S.ch];
  if (document.getElementById('sDrift').checked) SS.drift = SS.drift * 0.93 + SS.R.g() * 1.6;  // ~6 dB wander, minutes
  const snr = S.snr + SS.drift, report = snr + SS.R.g() * 0.7;
  const known = S.dop === 'known' && SS.turns.length >= 2;
  const r = pick(Math.max(-26, Math.min(32, report)), known), d = byRung[r];
  const fr = ferRow(r), fer = Math.max(0, Math.min(1, ferOf(r, fr.ch, snr) ?? (snr >= d.floor_db ? 0 : 1)));
  const n = d.family === 'coherent' ? Math.max(1, Math.min(31, Math.floor(14 / d.frame_s))) : 1;
  const ok = []; for (let i = 0; i < n; i++) ok.push(SS.R.u() >= fer);
  const good = ok.filter(Boolean).length;
  const reply = 3 + (d.family === 'robust' ? Math.min(d.frame_s, 25) : 0);
  const turn = { t0: SS.t, key: n * d.frame_s, reply, r, ok, snr, known, exact: fr.exact };
  SS.turns.push(turn); SS.frames += n; SS.lost += n - good; SS.bits += good * d.info_bps * d.frame_s;
  SS.next = SS.t + turn.key + reply;
}
function sessFrame(dt) {
  if (SS.on) { SS.t += dt * SS.speed; while (SS.t >= SS.next) { const keep = SS.t; SS.t = SS.next; sessTurn(); SS.t = keep; } }
  drawSess();
}
function drawSess() {
  const { ctx, w, h } = fitCanvas(document.getElementById('sessCv'));
  ctx.fillStyle = '#080A0D'; ctx.fillRect(0, 0, w, h);
  const span = 240, t1 = Math.max(span, SS.t), t0 = t1 - span, X = t => (t - t0) / span * w;
  ctx.strokeStyle = 'rgba(134,144,156,0.14)'; ctx.fillStyle = C.muted; ctx.font = NUM;
  for (let s = Math.ceil(t0 / 30) * 30; s <= t1; s += 30) { ctx.beginPath(); ctx.moveTo(X(s), 0); ctx.lineTo(X(s), h); ctx.stroke(); ctx.fillText(s + ' s', X(s) + 3, h - 4); }
  const Ys = v => 18 + (32 - Math.max(-26, Math.min(32, v))) / 58 * 40;
  SS.turns.forEach(tn => {
    if (tn.t0 + tn.key + tn.reply < t0) return;
    const d = byRung[tn.r], n = tn.ok.length, fw = tn.key / n;
    for (let i = 0; i < n; i++) {
      const a = tn.t0 + i * fw; if (a > SS.t) break;
      const x0 = X(a), x1 = X(Math.min(a + fw, SS.t));
      ctx.fillStyle = rungColor(tn.r, L); ctx.globalAlpha = tn.ok[i] ? 0.9 : 0.25; ctx.fillRect(x0, 74, Math.max(1, x1 - x0 - 1), 34); ctx.globalAlpha = 1;
      if (!tn.ok[i] && a + fw <= SS.t) { ctx.strokeStyle = C.red; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(x0 + 2, 78); ctx.lineTo(x1 - 3, 104); ctx.moveTo(x1 - 3, 78); ctx.lineTo(x0 + 2, 104); ctx.stroke(); }
    }
    if (tn.t0 <= SS.t) { ctx.fillStyle = C.text; ctx.fillText(`${tn.r}${tn.known ? '' : '?'}`, X(tn.t0) + 2, 70); }
    const ra = tn.t0 + tn.key;
    if (ra < SS.t) { ctx.fillStyle = 'rgba(31,209,255,0.55)'; ctx.fillRect(X(ra + 0.5), 116, Math.max(2, X(Math.min(ra + tn.reply, SS.t)) - X(ra + 0.5) - 2), 12); }
    ctx.fillStyle = C.yellow; ctx.fillRect(X(tn.t0), Ys(tn.snr) - 1, Math.max(2, X(tn.t0 + tn.key + tn.reply) - X(tn.t0)), 2);
  });
  ctx.font = FONT; ctx.fillStyle = C.yellow; ctx.fillText('SNR', 4, 14); ctx.fillStyle = C.muted; ctx.fillText('Frames, one cell each', 4, 150); ctx.fillStyle = 'rgba(31,209,255,0.85)'; ctx.fillText('Reply', 4, 136);
  ctx.strokeStyle = C.text; ctx.beginPath(); ctx.moveTo(X(SS.t), 0); ctx.lineTo(X(SS.t), h - 14); ctx.stroke();
  const last = SS.turns[SS.turns.length - 1];
  document.getElementById('sStats').innerHTML = [
    ['Elapsed', SS.t.toFixed(0) + ' s'], ['Delivered', (SS.bits / 8000).toFixed(1) + ' kB'],
    ['Goodput', SS.t > 0 ? fmtBps(SS.bits / SS.t) : '—'], ['Frames lost', SS.frames ? (100 * SS.lost / SS.frames).toFixed(1) + '%' : '—'],
    ['Rung now', last ? last.r + (last.known ? '' : ' (no Doppler yet)') : '—'],
  ].map(([k, v]) => `<span>${k} <b>${v}</b></span>`).join('') + (last && !last.exact ? '<span class="warn">No measured row for this rung on this channel: moderate\'s is used, which flatters it</span>' : '');
}
function sessControls() {
  document.getElementById('sGo').onclick = () => { SS.on = !SS.on; document.getElementById('sGo').lastChild.textContent = SS.on ? 'Pause' : 'Start'; if (SS.on && !SS.turns.length) sessTurn(); };
  document.getElementById('sReset').onclick = () => sessReset();
  document.getElementById('sSpeed').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return;
    SS.speed = Number(b.dataset.v); document.querySelectorAll('#sSpeed button').forEach(x => x.classList.toggle('on', x === b)); });
  let last = performance.now();
  (function loop(now) { sessFrame(Math.min(0.1, (now - last) / 1000)); last = now; requestAnimationFrame(loop); })(last);
}

(async function main() {
  wireRepoLinks();
  await loadData(['ladder', 'selector', 'fer', 'audio']);
  L = DATA.ladder; L.forEach(d => { byRung[d.rung] = d; });
  buildControls(); buildPresets(); sessControls(); readHash();
  changed();
  document.getElementById('loadNote').textContent = '';
  requestAnimationFrame(airFrame);
  window.addEventListener('resize', () => { drawFer(); drawTp(); });
})();
