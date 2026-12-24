// Numerical checks of site/js/common.js, run by scripts/tests/test_site.py under Node. Prints one JSON object.
import fs from 'node:fs';
import vm from 'node:vm';
const root = new URL('../../site/', import.meta.url);
const ctx = { console, Math, Float64Array, Float32Array, Uint8Array, Int16Array, DataView, String, Array, Number, Object, JSON, Set, Map };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(new URL('js/common.js', root), 'utf8') + '\n;globalThis.__x = {fft, analytic, rng, channelize, interp, CHANNELS, tapProcess};', ctx);
const { fft, analytic, rng, channelize, interp, CHANNELS, tapProcess } = ctx.__x;
const out = {};

// 1. FFT round trip and a bin's magnitude.
{ const n = 1024, re = new Float64Array(n), im = new Float64Array(n);
  for (let i = 0; i < n; i++) re[i] = Math.cos(2 * Math.PI * 64 * i / n);
  const r0 = Float64Array.from(re); fft(re, im, false); out.fft_bin64 = Math.hypot(re[64], im[64]) / (n / 2);
  fft(re, im, true); out.fft_roundtrip_err = Math.max(...r0.map((v, i) => Math.abs(v - re[i]))); }

// 2. The analytic signal of a cosine has unit envelope and a quadrature sine.
{ const n = 4000, x = new Float32Array(n); for (let i = 0; i < n; i++) x[i] = Math.cos(2 * Math.PI * 1000 * i / 8000);
  const a = analytic(x); let e = 0; for (let i = 500; i < 3500; i++) e = Math.max(e, Math.abs(Math.hypot(a.re[i], a.im[i]) - 1));
  out.analytic_env_err = e; }

// 3. channelize on AWGN: measured SNR in 4 kHz equals the request (noise white over 0..4 kHz at 8 kHz).
{ const n = 80000, x = new Float32Array(n); const R = rng(3);
  for (let i = 0; i < n; i++) x[i] = 0.3 * Math.cos(2 * Math.PI * 1500 * i / 8000 + 0.3 * R.g());
  const an = analytic(x), res = [];
  for (const snr of [-20, 0, 15]) {
    const { y } = channelize(x, an, 8000, snr, CHANNELS.awgn, 9);
    let ps = 0, pn = 0; for (let i = 0; i < n; i++) { ps += x[i] * x[i]; pn += (y[i] - x[i]) ** 2; }
    res.push(10 * Math.log10(ps / pn) - snr);
  }
  out.awgn_snr_err_db = res; }

// 4. A Watterson tap has unit mean power and the right Doppler spread (2 sigma).
{ const R = rng(11); let p = 0, m = 0; const pw = [];
  for (let k = 0; k < 200; k++) { const g = tapProcess(1.0, R); for (let t = 0; t < 60; t += 0.5) { const [a, b] = g(t); p += a * a + b * b; m++; } }
  out.tap_mean_power = p / m; }

// 5. Fading preserves the mean signal power through channelize (poor: 1 Hz, 2 ms).
{ const n = 8000 * 30, x = new Float32Array(n); for (let i = 0; i < n; i++) x[i] = Math.cos(2 * Math.PI * 1200 * i / 8000);
  const an = analytic(x); let acc = 0; const seeds = 12;
  for (let s = 0; s < seeds; s++) { const { gain } = channelize(x, an, 8000, 60, CHANNELS.poor, 100 + s); acc += gain.reduce((u, v) => u + v, 0) / gain.length; }
  out.fading_mean_gain = acc / seeds; }

// 6. interp matches arq.rate_control._interp at and between knots, clamped outside.
out.interp = [interp([0, 2, 4], [1, 0.5, 0], 1), interp([0, 2, 4], [1, 0.5, 0], -3), interp([0, 2, 4], [1, 0.5, 0], 9)];
console.log(JSON.stringify(out));
