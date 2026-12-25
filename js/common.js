/* Shared by both pages: data loading, colours, FFT, the channel model. No dependencies. */
'use strict';

// The publish script (scripts/site/publish_pages.sh) replaces this with the public repository's URL.
const REPO_URL = 'https://github.com/janrod/fractor';

const C = {
  bg: '#0D1014', surface: '#161B21', border: '#252C34', borderA: '#3A4350', text: '#E9EEF3', sub: '#A9B3BF', muted: '#86909C',
  lime: '#D0F531', blue: '#1FD1FF', green: '#3DF05C', yellow: '#FF9F1C', red: '#FF2D55', violet: '#B48CFF',
};

/** Rung colour: coherent rungs blue -> lime by rate, robust rungs amber -> red by depth. */
function rungColor(r, ladder) {
  const coh = ladder.filter(x => x.family === 'coherent');
  const rob = ladder.filter(x => x.family === 'robust');
  const i = coh.findIndex(x => x.rung === r);
  if (i >= 0) return mix('#1FD1FF', '#D0F531', 1 - i / Math.max(1, coh.length - 1));
  const j = rob.findIndex(x => x.rung === r);
  return mix('#FFC233', '#FF2D55', j / Math.max(1, rob.length - 1));
}
function mix(a, b, t) {
  const pa = [1, 3, 5].map(k => parseInt(a.slice(k, k + 2), 16)), pb = [1, 3, 5].map(k => parseInt(b.slice(k, k + 2), 16));
  return '#' + pa.map((v, k) => Math.round(v + (pb[k] - v) * t).toString(16).padStart(2, '0')).join('');
}

const DATA = {};
async function loadData(names) {
  await Promise.all(names.map(async n => {
    const r = await fetch(`data/${n}.json`);
    if (!r.ok) throw new Error(`data/${n}.json: ${r.status}`);
    DATA[n] = await r.json();
  }));
  return DATA;
}

function wireRepoLinks() {
  document.querySelectorAll('a.repo').forEach(a => {
    if (REPO_URL.startsWith('__')) { a.removeAttribute('href'); a.title = 'repository link set at publication'; return; }
    a.href = REPO_URL + (a.dataset.path || '');
  });
}

/* ---------- canvas helpers ---------- */
function fitCanvas(cv, h) {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const w = cv.clientWidth;
  const hh = h || cv.clientHeight;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(hh * dpr)) {
    cv.width = Math.round(w * dpr); cv.height = Math.round(hh * dpr);
    if (h) cv.style.height = h + 'px';
  }
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, w, h: hh, dpr };
}

/** Waterfall colour map: black -> deep blue -> cyan -> lime -> white. Returns a 256-entry Uint8 RGB table. */
const CMAP = (() => {
  const stops = [[0, [8, 10, 13]], [0.25, [14, 40, 92]], [0.5, [31, 160, 220]], [0.75, [208, 245, 49]], [1, [255, 255, 235]]];
  const t = new Uint8Array(256 * 3);
  for (let i = 0; i < 256; i++) {
    const x = i / 255; let k = 0;
    while (k < stops.length - 2 && x > stops[k + 1][0]) k++;
    const [x0, c0] = stops[k], [x1, c1] = stops[k + 1], f = (x - x0) / (x1 - x0);
    for (let c = 0; c < 3; c++) t[i * 3 + c] = Math.round(c0[c] + (c1[c] - c0[c]) * f);
  }
  return t;
})();

/* ---------- DSP ---------- */
/** In-place iterative radix-2 FFT on (re, im); inverse when inv. */
function fft(re, im, inv) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { let t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = (inv ? 2 : -2) * Math.PI / len, wr = Math.cos(ang), wi = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let cr = 1, ci = 0;
      for (let k = 0; k < len / 2; k++) {
        const a = i + k, b = a + len / 2;
        const tr = re[b] * cr - im[b] * ci, ti = re[b] * ci + im[b] * cr;
        re[b] = re[a] - tr; im[b] = im[a] - ti; re[a] += tr; im[a] += ti;
        const ncr = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = ncr;
      }
    }
  }
  if (inv) for (let i = 0; i < n; i++) { re[i] /= n; im[i] /= n; }
}

/** The analytic signal of a real array (FFT Hilbert), as {re, im} of the same length. */
function analytic(x) {
  let n = 1; while (n < x.length) n <<= 1;
  const re = new Float64Array(n), im = new Float64Array(n);
  re.set(x);
  fft(re, im, false);
  for (let k = 1; k < n / 2; k++) { re[k] *= 2; im[k] *= 2; }
  for (let k = n / 2 + 1; k < n; k++) { re[k] = 0; im[k] = 0; }
  fft(re, im, true);
  return { re: re.subarray(0, x.length), im: im.subarray(0, x.length) };
}

/** Seeded Gaussian source (xorshift + Box-Muller), so a replay is repeatable. */
function rng(seed) {
  let s = (seed >>> 0) || 1, spare = null;
  const u = () => { s ^= s << 13; s >>>= 0; s ^= s >> 17; s ^= s << 5; s >>>= 0; return (s + 0.5) / 4294967296; };
  return {
    u,
    g() {
      if (spare !== null) { const v = spare; spare = null; return v; }
      const r = Math.sqrt(-2 * Math.log(u())), t = 2 * Math.PI * u();
      spare = r * Math.sin(t); return r * Math.cos(t);
    },
  };
}

/** The channel presets the site offers: Watterson two-path (equal power), Gaussian Doppler of spread 2*sigma.
 *  `doppler` is what the station's tracker would measure, the selector's operand. */
const CHANNELS = {
  awgn:     { label: 'AWGN',     spread: 0,    delay_ms: 0,   doppler: 0.1, fer: 'awgn',     incumbent: 'WGN', desc: 'White noise, no fading' },
  good:     { label: 'Good',     spread: 0.1,  delay_ms: 0.5, doppler: 0.1, fer: 'good',     incumbent: 'MPG', desc: 'CCIR good: 0.1 Hz, 0.5 ms' },
  moderate: { label: 'Moderate', spread: 0.5,  delay_ms: 1.0, doppler: 0.4, fer: 'moderate', incumbent: null,  desc: 'CCIR moderate: 0.5 Hz, 1 ms' },
  poor:     { label: 'Poor',     spread: 1.0,  delay_ms: 2.0, doppler: 0.8, fer: 'poor',     incumbent: 'MPP', desc: 'CCIR poor: 1 Hz, 2 ms' },
  flutter:  { label: 'Flutter',  spread: 10.0, delay_ms: 0.5, doppler: 2.0, fer: 'flutter',  incumbent: null,  desc: 'Flutter: 10 Hz spread, 0.5 ms' },
};

/** A Rayleigh tap process by sum of sinusoids with Gaussian-distributed Doppler, unit mean power. */
function tapProcess(spreadHz, R, nSin = 24) {
  const f = [], ph = [];
  for (let k = 0; k < nSin; k++) { f.push(R.g() * spreadHz / 2); ph.push(2 * Math.PI * R.u()); }
  const a = 1 / Math.sqrt(nSin);
  return t => {
    let re = 0, im = 0;
    for (let k = 0; k < nSin; k++) { const p = 2 * Math.PI * f[k] * t + ph[k]; re += Math.cos(p); im += Math.sin(p); }
    return [re * a, im * a];
  };
}

/**
 * Pass real audio through the channel: y = Re{g1 a(t) + g2 a(t - tau)} + n, the noise white over 0..fs/2 = 4 kHz at 8 kHz,
 * so its power IS the noise in 4 kHz and the SNR is the project's dB@4k. Signal power is measured over the keyed samples.
 * Returns {y, gain} where gain[n] is the combined path power (for the receiver models).
 */
function channelize(x, an, fs, snrDb, ch, seed, t0 = 0) {
  const R = rng(seed);
  let p = 0, m = 0;
  for (let i = 0; i < x.length; i++) if (Math.abs(x[i]) > 1e-4) { p += x[i] * x[i]; m++; }
  p = m ? p / m : 1;
  const sigma = Math.sqrt(p / Math.pow(10, snrDb / 10));
  const y = new Float32Array(x.length), gain = new Float32Array(Math.ceil(x.length / 64));
  if (!ch.spread) {
    for (let i = 0; i < x.length; i++) y[i] = x[i] + sigma * R.g();
    gain.fill(1);
    return { y, gain, sigma };
  }
  const g1 = tapProcess(ch.spread, R), g2 = tapProcess(ch.spread, R);
  const d = Math.round(ch.delay_ms * 1e-3 * fs), s = Math.SQRT1_2;
  let a1 = [1, 0], a2 = [0, 0];
  for (let i = 0; i < x.length; i++) {
    if ((i & 63) === 0) {                       // taps move slowly: refresh every 8 ms
      const t = t0 + i / fs; a1 = g1(t); a2 = g2(t);
      gain[i >> 6] = 0.5 * (a1[0] ** 2 + a1[1] ** 2 + a2[0] ** 2 + a2[1] ** 2);
    }
    const j = i - d;
    let v = s * (a1[0] * an.re[i] - a1[1] * an.im[i]);
    if (j >= 0) v += s * (a2[0] * an.re[j] - a2[1] * an.im[j]);
    y[i] = v + sigma * R.g();
  }
  return { y, gain, sigma };
}

/** Linear interpolation on a grid, clamped at the ends, as arq.rate_control._interp. */
function interp(grid, row, x) {
  if (x <= grid[0]) return row[0];
  if (x >= grid[grid.length - 1]) return row[row.length - 1];
  for (let i = 1; i < grid.length; i++) if (x <= grid[i]) {
    const t = (x - grid[i - 1]) / (grid[i] - grid[i - 1]);
    return row[i - 1] + t * (row[i] - row[i - 1]);
  }
  return row[row.length - 1];
}

/** FER of rung r on channel ch at snr from the measured rows, or null where no row was measured. */
function ferOf(r, ch, snr) {
  const f = DATA.fer[String(r)];
  if (!f || !f.rows[ch]) return null;
  const row = f.rows[ch];
  if (row.some(v => v === null)) return null;
  return interp(f.grid, row, snr);
}

function fmtBps(v) {
  if (v >= 1000) return (v / 1000).toFixed(v >= 10000 ? 0 : 2) + ' kbps';
  if (v >= 10) return v.toFixed(0) + ' bps';
  return v.toFixed(1) + ' bps';
}

/** Decode a 16-bit mono WAV into Float32 (we wrote it, so the header is the canonical 44 bytes). */
async function loadWav(url) {
  const buf = await (await fetch(url)).arrayBuffer();
  const dv = new DataView(buf);
  let off = 12, fs = 8000, data = null;
  while (off < dv.byteLength - 8) {
    const id = String.fromCharCode(dv.getUint8(off), dv.getUint8(off + 1), dv.getUint8(off + 2), dv.getUint8(off + 3));
    const len = dv.getUint32(off + 4, true);
    if (id === 'fmt ') fs = dv.getUint32(off + 12, true);
    if (id === 'data') { data = new Int16Array(buf, off + 8, len / 2); break; }
    off += 8 + len + (len & 1);
  }
  const x = new Float32Array(data.length);
  for (let i = 0; i < data.length; i++) x[i] = data[i] / 32768;
  return { x, fs };
}
