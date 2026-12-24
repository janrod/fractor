// Keep one headless Chrome page open on the console (scripts/site/console_demo.py) and screenshot it on a real clock:
// a one-shot --screenshot reads the page before its live events arrive.
// usage: node scripts/site/console_shots.mjs URL OUTPREFIX COUNT INTERVAL_S [W H] [JS-before-each]
import { spawn } from 'node:child_process';
import { writeFileSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
const [url, out, count = '6', every = '20', W = '1280', H = '860', js = ''] = process.argv.slice(2);
const CH = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const prof = mkdtempSync(join(tmpdir(), 'fractor-shots-'));
const port = 9333;
const ch = spawn(CH, ['--headless=new', '--disable-gpu', '--hide-scrollbars', `--remote-debugging-port=${port}`,
  `--user-data-dir=${prof}`, `--window-size=${W},${H}`, 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let tabs;
for (let i = 0; i < 50; i++) { try { tabs = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); break; } catch { await sleep(200); } }
const page = tabs.find(t => t.type === 'page');
const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map();
ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); } };
const send = (method, params = {}) => new Promise(r => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
await send('Emulation.setDeviceMetricsOverride', { width: +W, height: +H, deviceScaleFactor: 2, mobile: false });
await send('Page.navigate', { url });
await sleep(5000);
for (let k = 1; k <= +count; k++) {
  if (js) { await send('Runtime.evaluate', { expression: js }); await sleep(1500); }
  const r = await send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(`${out}_${k}.png`, Buffer.from(r.result.data, 'base64'));
  console.log('shot', k, new Date().toISOString());
  if (k < +count) await sleep(+every * 1000);
}
ws.close(); ch.kill();
