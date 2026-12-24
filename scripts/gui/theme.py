"""Fractor operator theme: evo2 (owner 2026-12-06, `docs/reference/prd_ui_design_system_2026-12-06.md` §5).

Manrope for words; JetBrains Mono with a slashed zero for every readout; Phosphor icons (`ph-<name>`, `phb-<name>`
bold) through Quasar's icon prop; cool neutrals; the UV spectrum palette, where each colour role has a text shade
and a fill. Cards are 20 px rounded surfaces with a soft shadow; controls are pills; the instrument elements (glowing
status dots, dotted bars, the accent disc) are classes here. Both themes are CSS custom properties on :root,
overridden by [data-theme="light"]; NiceGUI's Quasar components take them through the overrides below. The theme is
persisted to localStorage and applied before first paint. Fonts and icons are served locally, so an offline station
renders. The amber CRT skin this replaces is in git.
"""

from __future__ import annotations

from pathlib import Path

from nicegui import app, ui

_FONTS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
_FONT_URL = "/gui-fonts"   # served from _FONTS_DIR (see apply_theme)
_ICONS_DIR = Path(__file__).resolve().parent / "assets" / "icons"
_ICON_URL = "/gui-icons"   # Phosphor's webfont and its two stylesheets (regular, bold)

# evo2 (owner 2026-12-06, `docs/reference/prd_ui_design_system_2026-12-06.md` §5): Manrope for words, JetBrains Mono
# for every readout with a slashed zero, Phosphor icons. All three EMBEDDED (served locally, no CDN), so the console
# works on an offline station: Manrope and JetBrains Mono under the OFL, Phosphor under MIT.
_FONTS = f"""
<link rel="stylesheet" href="{_ICON_URL}/phosphor-regular.css">
<link rel="stylesheet" href="{_ICON_URL}/phosphor-bold.css">
<style>
@font-face {{ font-family:'Manrope'; src:url('{_FONT_URL}/manrope-vf.woff2') format('woff2');
  font-weight:200 800; font-display:swap; }}
@font-face {{ font-family:'JetBrains Mono'; src:url('{_FONT_URL}/jetbrains-mono-vf.woff2') format('woff2');
  font-weight:200 600; font-display:swap; }}
</style>
"""

# Phosphor through Quasar's own icon prop: `ph-<name>` (regular) and `phb-<name>` (bold) resolve to Phosphor's classes,
# so ui.icon / ui.tab(icon=) / ui.button(icon=) take Phosphor names; Material names keep working.
_ICON_MAP = """
<script>(function(){function go(){var el=document.querySelector('#app');var v=el&&el.__vue_app__;
if(!v||!v.config.globalProperties.$q){return setTimeout(go,30)}
v.config.globalProperties.$q.iconMapFn=function(n){if(n.indexOf('ph-')===0)return{cls:'ph '+n};
if(n.indexOf('phb-')===0)return{cls:'ph-bold ph-'+n.slice(4)}}}go()})();</script>
"""

# FOUC guard -- set data-theme from localStorage before the body paints.
_FOUC = (
    "<script>(function(){try{"
    # ?theme=light|dark deep-links a theme (and remembers it), e.g. for screenshots
    "var q=new URLSearchParams(location.search).get('theme');"
    "if(q==='light'||q==='dark'){localStorage.setItem('fractor-theme',q);}"
    "document.documentElement.dataset.theme="
    "localStorage.getItem('fractor-theme')||'dark';"
    "}catch(e){document.documentElement.dataset.theme='dark';}})();</script>"
)

# Display size (owner 2026-12-07: "problems with the UI ... related to size and scaling across different screens").
# The console is laid out for 1280x720 at most (owner 2026-12-06); on a larger screen it stayed 1280 wide with cards as
# tall as the window, small type on a 2560x1440 panel. "auto" zooms the whole page so the designed 1280x720 fills the
# window, never below 1 (1024x600 and 1280x720 are drawn as designed) and at most 2.5; a fixed size overrides it
# (the Display card; `?scale=1.25` deep-links one, e.g. for screenshots). Per viewer, in the browser's storage.
# The zoom is on the app's root (#app), not the document: Quasar places menus, tooltips and dialogs (attached to body)
# from measured coordinates, and under a document zoom WebKit opened a select's menu 250 px low and 1.5x wide (2026-12-07,
# a WKWebView at 1.5); outside the zoom they land on their field, drawn at 100 %. CSS zoom resolves viewport units
# differently across engines: a probe 100vh tall inside the zoom measures it once, and --zc divides the shell's 100dvh
# / 100vw by the zoom only where the engine multiplies them.
_SCALE = (
    "<script>(function(){"
    "function want(){var m='auto';try{var q=new URLSearchParams(location.search).get('scale');"
    "if(q){localStorage.setItem('fractor-scale',q);}m=localStorage.getItem('fractor-scale')||'auto';}catch(e){}"
    "if(m==='auto'){var f=Math.min(innerWidth/1280,innerHeight/720);"
    "return Math.max(1,Math.min(2.5,Math.floor(f*20)/20));}"
    "var v=parseFloat(m);return(v>=0.5&&v<=3)?v:1;}"
    "function apply(){var a=document.getElementById('app');if(!a)return;var k=want();a.style.zoom=k;"
    "var p=document.createElement('div');p.style.cssText='position:fixed;top:0;left:0;width:1px;height:100vh;"
    "visibility:hidden;pointer-events:none';a.appendChild(p);"
    "var h=p.getBoundingClientRect().height;p.remove();"
    "var r=document.documentElement;r.style.setProperty('--zc',(k!==1&&h>innerHeight*1.05)?k:1);r.dataset.scale=k;}"
    "window.fractorScale=apply;"
    "if(document.getElementById('app')){apply();}else{document.addEventListener('DOMContentLoaded',apply);}"
    "addEventListener('resize',function(){clearTimeout(window.__fsT);window.__fsT=setTimeout(apply,120);});"
    "})();</script>"
)

_CSS = """
<style>
/* ── tokens: evo2, cool neutrals, the UV spectrum palette ───────────────────
   Every colour role has a TEXT shade (--accent, --green, ...: text and thin outlines) and a FILL (--accent-fill,
   --green-fill, ...: surfaces, dots, bars). In dark they are the same neon; in light the text shade is the deep end
   of the hue. --accent-mark is the accent for thin marks on light paper (3:1 for graphics). */
:root {
  --bg:#0D1014; --bg-glow:radial-gradient(120% 90% at 12% 0%,#23313D 0%,#141920 46%,#0D1014 100%);
  --surface:#161B21; --surface-hover:#1C222A; --track:#232A32;
  --border:#252C34; --border-active:#3A4350;
  --text:#E9EEF3; --text-muted:#727D8A; --text-sub:#A9B3BF; --text-bright:#F6F8FA;
  --accent:#D0F531; --accent-fill:#D0F531; --accent-mark:#D0F531; --on-accent:#0D1014; --accent-dim:#A9C82A;
  --green:#3DF05C; --green-fill:#3DF05C; --red:#FF2D55; --red-fill:#FF2D55;
  --yellow:#FF9F1C; --yellow-fill:#FF9F1C; --blue:#1FD1FF; --blue-fill:#1FD1FF;
  --a4:rgba(208,245,49,.04); --a6:rgba(208,245,49,.06); --a8:rgba(208,245,49,.09);
  --a10:rgba(208,245,49,.12); --a30:rgba(208,245,49,.30);
  --shadow:0 18px 40px rgba(0,0,0,.45);
  --scanline:0;
  --mono:'JetBrains Mono',ui-monospace,'SFMono-Regular',Menlo,monospace;
  --display:'Manrope',system-ui,-apple-system,'Segoe UI',sans-serif;
  --r-card:20px; --r-field:12px; --r-pill:999px;
  --nicegui-default-gap:0.5rem;
  --nicegui-default-padding:0.7rem;
}
[data-theme="light"] {
  --bg:#EDF1F5; --bg-glow:radial-gradient(120% 90% at 12% 0%,#D8E3EE 0%,#EDF1F5 46%,#E5EAF0 100%);
  --surface:#F9FBFC; --surface-hover:#F0F4F7; --track:#E0E6EC;
  --border:#DDE3EA; --border-active:#B9C3CE;
  --text:#141A20; --text-muted:#86909C; --text-sub:#4C5764; --text-bright:#0B0F13;
  --accent:#4A6800; --accent-fill:#D0F531; --accent-mark:#6A9000; --on-accent:#141A05; --accent-dim:#5C7F00;
  --green:#127F27; --green-fill:#3DF05C; --red:#C8103C; --red-fill:#FF2D55;
  --yellow:#8A4E00; --yellow-fill:#FF9F1C; --blue:#036E91; --blue-fill:#1FD1FF;
  --a4:rgba(106,144,0,.05); --a6:rgba(106,144,0,.07); --a8:rgba(106,144,0,.10);
  --a10:rgba(106,144,0,.12); --a30:rgba(106,144,0,.30);
  --shadow:0 14px 34px rgba(25,40,60,.10);
}

/* ── base ───────────────────────────────────────────────────────────────── */
html, body { background:var(--bg) !important; }
body { background-image:var(--bg-glow) !important; background-attachment:fixed !important; }
.nicegui-content, .q-page, .q-layout { background:transparent !important; color:var(--text); font-family:var(--display); }
body, .q-layout { color:var(--text); font-family:var(--display); }
/* readouts: JetBrains Mono with a slashed zero and tabular figures (evo2's number rule) */
.font-mono, .num, code, pre, .nicegui-log, .q-table td, .chip, .opt-flag, .opt-default, .opt-count {
  font-family:var(--mono) !important; font-variant-numeric:slashed-zero tabular-nums;
  font-feature-settings:"zero" 1,"tnum" 1;
}
* { font-variant-numeric:tabular-nums; }
.ph, .ph-bold { line-height:1; }

/* ── header + logo ──────────────────────────────────────────────────────── */
.q-header, .fractor-header {
  background:transparent !important; border-bottom:0 !important; box-shadow:none !important;
  backdrop-filter:blur(14px); -webkit-backdrop-filter:blur(14px);
}
.fractor-logo { font-family:var(--display); font-weight:600; font-size:20px; letter-spacing:-.02em;
  color:var(--text); line-height:1; text-transform:none; }
.fractor-logo .dot { color:var(--accent); }
.fractor-sub { display:none; }
.fractor-header .q-tabs { min-height:0 !important; }
.fractor-header .q-tab { min-height:0 !important; padding:6px 14px !important; border-radius:var(--r-pill);
  font-size:13px; margin:0 2px; }
.fractor-header .q-tab--active { background:var(--track); }
.fractor-header .q-tab__indicator { display:none; }
.fractor-header .q-tab__icon { font-size:16px !important; width:16px !important; height:16px !important;
  margin-right:7px; }
.fractor-header .q-tab__label { line-height:16px; }
/* the header chips are links: the callsign and antenna to their Station card, the dial to the frequency selector,
   the TX and contact chips to Contact (owner 2026-12-06) */
.fractor-header .chip { cursor:pointer; transition:border-color .12s ease, color .12s ease; }
.fractor-header .chip:hover { border-color:var(--border-active); color:var(--text); }
.fractor-header .q-tab__content { flex-direction:row !important; }

/* ── status chips ───────────────────────────────────────────────────────── */
.chip { font-size:12px; padding:4px 11px; background:var(--surface); color:var(--text-sub);
  border:1px solid var(--border); border-radius:var(--r-pill); white-space:nowrap; }
.chip.on { color:var(--green); border-color:var(--green); }
.chip.tx { color:var(--accent); border-color:var(--accent); }
.chip.warn { color:var(--yellow); border-color:var(--yellow); }
/* chip icons (Phosphor glyphs; the chip's own text keeps changing, so the icon is a pseudo-element) */
.ck-call::before, .ck-antenna::before, .ck-dial::before, .ck-contact::before {
  font-family:"Phosphor"; font-weight:normal; margin-right:6px; vertical-align:-1px; opacity:.85; }
.ck-call::before { content:"\\e6f6"; }
.ck-antenna::before { content:"\\ebaa"; }
.ck-dial::before { content:"\\ea9a"; }
.ck-contact::before { content:"\\e0f2"; }
.sem-ok { color:var(--green) !important; }
.sem-bad { color:var(--red) !important; }
.sem-warn { color:var(--yellow) !important; }

/* ── cards ──────────────────────────────────────────────────────────────── */
.q-card { background:var(--surface) !important; border:1px solid var(--border) !important;
  box-shadow:var(--shadow) !important; color:var(--text); border-radius:var(--r-card) !important; }
.card-head { display:flex; align-items:center; gap:7px; font-size:14px; font-weight:600; color:var(--text); }
.card-head .n { font-family:var(--mono); font-weight:400; color:var(--text-muted); font-feature-settings:"zero" 1; }
.card-head .ph, .card-head .ph-bold { font-size:16px; }
.card-head .act { margin-left:auto; font-size:12px; font-weight:400; color:var(--text-muted); }

/* ── buttons: pills; the primary is the accent outline with a filled disc ── */
@layer theme {
  body .q-btn {
    font-family:var(--display) !important; text-transform:none; letter-spacing:0; font-weight:600;
    font-size:13px; box-shadow:none !important; background:transparent !important;
    color:var(--text) !important; border:1px solid var(--border) !important;
    border-radius:var(--r-pill) !important; transition:all .12s ease;
  }
  body .q-btn .q-btn__content, body .q-btn .q-icon { color:var(--text) !important; }
  body .q-btn, body .q-btn .q-btn__content, body .q-btn .block { text-transform:none !important; letter-spacing:0 !important; }
  body .q-btn .q-icon { font-size:16px !important; }
  body .q-btn:hover { background:var(--surface-hover) !important; border-color:var(--border-active) !important; }
  body .q-btn[disabled] { opacity:.45; }
  body .q-btn--flat { border-color:transparent !important; }
  body .q-btn--flat:hover { border-color:var(--border) !important; }
  body .q-btn.btn-primary { border:1.5px solid var(--accent) !important; }
  body .q-btn.btn-primary .q-btn__content, body .q-btn.btn-primary .q-icon { color:var(--accent) !important; }
  body .q-btn.btn-primary:hover { background:var(--a8) !important; }
  body .q-btn.btn-danger { border-color:var(--red) !important; }
  body .q-btn.btn-danger .q-btn__content, body .q-btn.btn-danger .q-icon { color:var(--red) !important; }

  /* segmented toggle (CALL / LISTEN / PAT): a pill track, the selected option outlined in the accent */
  body .q-btn-toggle { border:1px solid var(--border) !important; border-radius:var(--r-pill) !important;
    padding:3px; gap:3px; background:transparent !important; }
  body .q-btn-toggle .q-btn { border:0 !important; border-radius:var(--r-pill) !important; }
  body .q-btn-toggle .q-btn[aria-pressed="true"] { background:transparent !important;
    box-shadow:inset 0 0 0 1.5px var(--accent) !important; }
  body .q-btn-toggle .q-btn[aria-pressed="true"] .q-btn__content,
  body .q-btn-toggle .q-btn[aria-pressed="true"] .q-icon { color:var(--accent) !important; }
}

/* ── inputs / selects ───────────────────────────────────────────────────── */
.q-field__control { background:var(--surface) !important; border:1px solid var(--border);
  color:var(--text); border-radius:var(--r-field) !important; transition:border-color .12s ease; }
.q-field__control:before, .q-field__control:after { display:none !important; }
.q-field--focused .q-field__control { border-color:var(--accent) !important;
  box-shadow:0 0 0 3px var(--a8); }
.q-field__native, .q-field__input, .q-field__prefix, .q-field__suffix { color:var(--text) !important;
  font-family:var(--display); }
.q-field__label { color:var(--text-muted) !important; font-size:11px; }
input, textarea, select { background:transparent; color:var(--text); font-family:var(--display); }
.q-menu { background:var(--surface) !important; border:1px solid var(--border) !important;
  border-radius:14px !important; box-shadow:var(--shadow) !important; }
.q-item { color:var(--text); font-family:var(--display); font-size:13px; border-radius:10px; }
.q-item:hover, .q-item--active { background:var(--a8) !important; color:var(--text-bright); }

/* ── tabs (outside the header) ──────────────────────────────────────────── */
.q-tabs { color:var(--text-muted); }
.q-tab { text-transform:none; letter-spacing:0; font-size:13px; font-weight:500; color:var(--text-sub);
  font-family:var(--display); }
.q-tab:hover { color:var(--text); }
.q-tab--active { color:var(--text); font-weight:600; }
.q-tab__indicator { background:var(--accent) !important; height:2px; }
.q-tab-panels, .q-tab-panel { background:transparent !important; }
.q-tab .q-tab__label { font-family:var(--display); font-weight:inherit; }
.text-2xl, .text-xl, .text-lg, h1, h2, h3 { font-family:var(--display) !important; letter-spacing:-.02em; }
.text-2xl { font-weight:300 !important; }

/* ── checkboxes / sliders / toggles ─────────────────────────────────────── */
.q-checkbox__inner { color:var(--text-muted); }
.q-checkbox__inner--truthy { color:var(--accent); }
.q-checkbox__label, .q-radio__label, .q-toggle__label { color:var(--text); font-family:var(--display); font-size:13px; }
.q-slider__track { color:var(--track); }
.q-slider__selection { background:var(--accent-mark) !important; }
.q-slider__thumb { color:var(--accent-mark) !important; }
.q-radio__inner--truthy { color:var(--accent); }
.q-toggle__track { opacity:1 !important; background:var(--track) !important; }
.q-toggle__thumb:after { background:var(--surface) !important; box-shadow:0 1px 3px rgba(0,0,0,.25) !important;
  border:1px solid var(--border-active); }
.q-toggle__inner--truthy .q-toggle__track { background:var(--accent-fill) !important; }
.q-toggle__inner--truthy .q-toggle__thumb:after { background:var(--on-accent) !important; border-color:var(--on-accent); }

/* ── Options: a settings app's two panes (owner 2026-12-06) ──────────────────
   left, the sections with their changed counts; right, the chosen section as one list, a row an option */
.opt-nav { width:210px; padding:2px; }
.opt-nav-item { display:flex; align-items:center; gap:10px; width:100%; padding:8px 12px; border-radius:12px;
  font-size:13px; color:var(--text-sub); cursor:pointer; transition:background .12s ease, color .12s ease; }
.opt-nav-item:hover { background:var(--surface-hover); color:var(--text); }
.opt-nav-item.active { background:var(--track); color:var(--text); font-weight:600; }
.opt-nav-item.safety, .opt-nav-item.safety .opt-nav-icon { color:var(--red); }
.opt-nav-icon { font-size:17px !important; width:17px; height:17px; color:var(--text-muted); flex:none; }
.opt-nav-item.active .opt-nav-icon { color:var(--accent); }
.opt-nav-badge { font-family:var(--mono); font-size:11px; color:var(--on-accent); background:var(--accent-fill);
  border-radius:var(--r-pill); padding:0 7px; line-height:18px; flex:none; }
.opt-pane { padding-right:4px; }
.opt-panel { margin-bottom:18px; }
.opt-panel-head { padding:2px 2px 10px; }
.opt-section-title { font-family:var(--display); font-weight:600; font-size:17px; color:var(--text); line-height:1.2; }
.opt-section-blurb { font-size:12px; color:var(--text-muted); margin-top:2px; }
.opt-panel.safety .opt-section-title { color:var(--red); }
.opt-list { background:var(--surface); border:1px solid var(--border); border-radius:var(--r-card); overflow:hidden; }
.opt-panel.safety .opt-list { border-color:var(--red); }
.opt-row { display:flex; align-items:center; gap:16px; padding:12px 16px; border-top:1px solid var(--border); }
.opt-row:first-child { border-top:0; }
.opt-row.changed { background:var(--a6); box-shadow:inset 3px 0 0 var(--accent); }
.opt-text { flex:1 1 auto; min-width:0; display:flex; flex-direction:column; gap:3px; }
.opt-title { font-family:var(--display); font-size:14px; font-weight:600; color:var(--text); line-height:1.3; }
.opt-flag { font-size:12px; font-weight:500; color:var(--text-sub); }
.opt-help { font-size:12px; color:var(--text-sub); line-height:1.45; }
.opt-meta { display:flex; flex-wrap:wrap; align-items:center; gap:2px 0; }
.opt-default { font-size:10.5px; color:var(--text-muted); white-space:nowrap; }
.opt-meta > .opt-default + .opt-default::before { content:"·"; margin:0 7px; color:var(--border-active); }
.opt-flagchip { text-transform:none !important; letter-spacing:0 !important; }
.opt-exp { color:var(--yellow) !important; }
.opt-info { font-size:14px !important; color:var(--text-muted); cursor:help; margin-left:8px; }
.opt-head { flex:none; display:flex; align-items:center; gap:4px; min-height:36px; }
.opt-undo { flex:none; }
.opt-ctl { flex:none; display:flex; justify-content:flex-end; align-items:center; min-width:52px; }
.opt-field { width:210px; }
/* readiness (Contact) */
.ready-icon { font-size:10px !important; }
.clip { min-width:0; max-width:100%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.clamp2 { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }

/* ── evo2 instrument elements ──────────────────────────────────────────── */
.dot { display:inline-block; width:8px; height:8px; border-radius:50%; flex:none; }
.dot.ok { background:var(--green-fill); box-shadow:0 0 8px var(--green-fill); }
.dot.warn { background:var(--yellow-fill); box-shadow:0 0 8px var(--yellow-fill); }
.dot.bad { background:var(--red-fill); box-shadow:0 0 8px var(--red-fill); }
.dot.idle { background:transparent; border:1.5px solid var(--text-muted); }
.dot.set { background:transparent; border:1.5px solid var(--green-fill); }
.dotbar { height:6px; width:100%; background:repeating-linear-gradient(90deg,var(--track) 0 4px,transparent 4px 7px); }
.dotbar > b { display:block; height:100%; background:repeating-linear-gradient(90deg,var(--accent-mark) 0 4px,transparent 4px 7px); }
.disc { display:inline-grid; place-items:center; width:26px; height:26px; border-radius:50%;
  background:var(--accent-fill); color:var(--on-accent); font-size:14px; }
.big-num { font-family:var(--mono) !important; font-weight:200 !important; letter-spacing:-.05em;
  font-feature-settings:"zero" 1,"tnum" 1; line-height:.95; }
.kpi-v { font-family:var(--mono); font-weight:300; font-size:22px; letter-spacing:-.03em; font-feature-settings:"zero" 1; }
.kpi-l { font-size:11px; color:var(--text-muted); display:flex; align-items:center; gap:4px; }
.lbl { font-family:var(--display) !important; font-size:13px; }
.q-img, .q-img__container { background:var(--track) !important; border-radius:14px; }
.phase { font-weight:300 !important; font-size:34px !important; letter-spacing:-.03em; line-height:1.1; }
/* the turns: one thin dotted bar per window (owner 2026-12-06: the blocks read heavy) */
.ribbon { display:flex; gap:3px; align-items:flex-end; height:18px; }
.ribbon .rb { flex:0 0 4px; height:100%; border-radius:2px; }
.ribbon .rb.tx { background:repeating-linear-gradient(0deg,var(--accent-mark) 0 2px,transparent 2px 4px); }
.ribbon .rb.rx { height:65%; background:repeating-linear-gradient(0deg,var(--text-muted) 0 2px,transparent 2px 4px); }
.ribbon .rb.nil { height:30%; background:repeating-linear-gradient(0deg,var(--track) 0 2px,transparent 2px 4px); }
.hazard { border:1px solid var(--red) !important; border-radius:14px; background:color-mix(in srgb,var(--red-fill) 10%,var(--surface)); }

/* ── log / terminal ─────────────────────────────────────────────────────── */
.nicegui-log { background:var(--bg) !important; border:1px solid var(--border) !important; border-radius:14px !important;
  color:var(--text-sub); font-size:11px; line-height:1.6; }
/* a terminal: one line per line, small, scrolled sideways rather than wrapped (owner 2026-12-06: the wrapped
   log read badly) */
body .nicegui-log, body .nicegui-log * { font-size:11px !important; line-height:1.55 !important; }
body .nicegui-log .q-scrollarea__content { white-space:pre !important; overflow-wrap:normal !important;
  padding:8px 10px !important; min-width:100%; width:max-content; }
body .nicegui-log .q-scrollarea__container { overflow-x:auto !important; }
body .q-expansion-item .q-item { padding:6px 0 !important; min-height:32px !important; }
body .q-expansion-item .q-item__label { font-size:13px; color:var(--text-muted); }
body .q-expansion-item .q-item__section--avatar { min-width:0 !important; padding-right:10px !important;
  color:var(--text-muted); }
body .q-expansion-item .q-item__section--avatar .q-icon { font-size:18px !important; }

/* ── scrollbars ─────────────────────────────────────────────────────────── */
.pane-scroll::-webkit-scrollbar, .q-tab-panel::-webkit-scrollbar,
.nicegui-log ::-webkit-scrollbar, .q-table__middle::-webkit-scrollbar { width:8px; height:8px; }
.pane-scroll::-webkit-scrollbar-thumb, .q-tab-panel::-webkit-scrollbar-thumb,
.nicegui-log ::-webkit-scrollbar-thumb, .q-table__middle::-webkit-scrollbar-thumb {
  background:var(--track); border-radius:8px; }
.pane-scroll::-webkit-scrollbar-track, .q-tab-panel::-webkit-scrollbar-track,
.nicegui-log ::-webkit-scrollbar-track, .q-table__middle::-webkit-scrollbar-track { background:transparent; }

/* ── tables ─────────────────────────────────────────────────────────────── */
.q-table__container { border-radius:var(--r-card) !important; background:var(--surface) !important;
  border:1px solid var(--border) !important; box-shadow:var(--shadow) !important; }
.q-table, .q-table th, .q-table td { color:var(--text); border-color:var(--border) !important;
  background:transparent !important; }
.q-table th { font-family:var(--display); font-size:11px; font-weight:600; color:var(--text-muted);
  text-transform:none; letter-spacing:0; }

/* ── dialogs / notifications ────────────────────────────────────────────── */
.q-dialog__inner > .q-card { border:1px solid var(--border-active) !important; }
.q-notification { background:var(--surface) !important; border:1px solid var(--border) !important;
  border-radius:14px !important; color:var(--text) !important; font-family:var(--display);
  box-shadow:var(--shadow) !important; }
.q-notification--positive { border-color:var(--green) !important; color:var(--green) !important; }
.q-notification--negative { border-color:var(--red) !important; color:var(--red) !important; }
.q-notification--warning { border-color:var(--yellow) !important; color:var(--yellow) !important; }

/* ── linear progress (meters) ───────────────────────────────────────────── */
.q-linear-progress { border-radius:8px; }
.q-linear-progress__track { color:var(--track); opacity:1 !important; }
.q-linear-progress__model { color:var(--accent-mark); }

/* ── layered fixes (must win over Quasar's layered !important) ──────────── */
@layer theme {
  body .q-btn::before, body .q-btn::after { box-shadow:none !important; }
  body .q-btn-group, body .q-btn-group::before { box-shadow:none !important; }
  body .q-field__control { padding:0 12px !important; min-height:40px !important; }
  body .q-field__native, body .q-field__native textarea, body .q-field__input {
    color:var(--text) !important; background:transparent !important; }
  /* labels sit above the box, never inside it, and the value is centred in the box (owner 2026-12-06: "labels
     should probably be outside"); placeholders show from the start, since the label no longer stands in for them */
  body .q-field--labeled:not(.mono-select) { padding-top:19px !important; }
  body .q-field--labeled:not(.mono-select) .q-field__label { top:-19px !important; left:-12px !important;
    transform:none !important; font-size:12px !important; font-weight:500; color:var(--text-sub) !important;
    max-width:none !important; overflow:visible; }
  body .q-field--labeled:not(.mono-select).q-field--focused .q-field__label { color:var(--text) !important; }
  body .q-field--labeled:not(.q-textarea):not(.mono-select) .q-field__native,
  body .q-field--labeled:not(.mono-select) .q-field__input { padding:0 !important; min-height:38px !important; }
  body .q-textarea.q-field--labeled .q-field__native { padding:9px 0 !important; }
  body .q-field__native::placeholder, body .q-field__input::placeholder {
    color:var(--text-muted) !important; opacity:1 !important; }
  body .q-field__label { color:var(--text-muted) !important; font-size:11px !important; }
  body .q-field__control-container { overflow:visible !important; }
  body .q-field--labeled:not(.mono-select) .q-field__control-container { padding-top:0 !important; }
  body .q-field--labeled:not(.mono-select):not(.q-textarea) .q-field__control { height:auto !important; }
  body .q-field--labeled:not(.mono-select) .q-field__append, body .q-field--labeled:not(.mono-select) .q-field__prepend {
    height:40px !important; }
  body .q-field__append .q-icon, body .q-field__marginal { color:var(--text-muted) !important; }
  /* a dense button with a label keeps its side padding (the Attach button's icon sat on its border) */
  body .q-btn--dense:has(.block) { padding:4px 14px !important; min-height:36px; }
  body .q-btn .q-icon.on-left { margin-right:8px !important; }
  /* the Send card's recent callsigns: small mono pills */
  body .recent-calls .q-btn.recent-call { font-family:var(--mono) !important; font-size:11px !important;
    min-height:24px !important; padding:1px 9px !important; border-color:var(--border) !important; }
  /* a button beside a labelled field lines up with the field's box, not with its label */
  body .nicegui-row:has(> .q-field--labeled:not(.mono-select)) { align-items:flex-start !important; }
  body .nicegui-row:has(> .q-field--labeled:not(.mono-select)) > .q-btn { margin-top:21px !important; }
  /* an expansion's header lines up with the card's fields (the in-layer .q-item padding beat the unlayered rule) */
  body .q-expansion-item > .q-expansion-item__container > .q-item { padding:6px 0 !important; }
  /* an empty note takes no room (the radio's note left a blank line under the menu) */
  body .nicegui-label:empty { display:none !important; }
  /* the band card's palette pill fits its longest name */
  body .mono-select { min-width:150px; }
  body .q-field__bottom { padding:3px 2px 0 !important; font-size:11px !important; line-height:1.3 !important;
    min-height:0 !important; color:var(--text-muted); }
  /* containers space their children (a card's gap, a row's gap-2); a field's own margin stacked on top of them
     left uneven gaps */
  body .q-field { margin:0 !important; }
  /* a typeable select keeps its value and its typing caret on one line (the baud menu wrapped to two) */
  body .q-select .q-field__native { flex-wrap:nowrap !important; }
  body .q-select .q-field__native .q-field__input { min-width:4px !important; }
  body .mono-select { margin:0 !important; }
  body .mono-select .q-field__control { min-height:36px !important; height:36px !important; border-radius:var(--r-pill) !important; }
  body .mono-select .q-field__native { padding:0 !important; min-height:34px !important; line-height:34px !important; }
  body .mono-select .q-field__prefix { color:var(--text-muted) !important; font-size:11px; padding-right:8px; align-self:center; }
  body .q-item { padding:8px 14px !important; min-height:36px; }
  body .q-menu { background:var(--surface) !important; border:1px solid var(--border) !important; }

  /* the fixed-height console shell (1280x720 and 1024x600): the header is the only chrome, panes scroll inside */
  body .q-page-container { height:calc(100dvh / var(--zc, 1)); box-sizing:border-box; }
  /* under a display-size zoom the body and Quasar's layout, sized to the window in CSS pixels, grew by the zoom and
     left an empty scroll below the page (WebKit, 2026-12-07): the same --zc division */
  body > #app, body .q-layout { height:calc(100dvh / var(--zc, 1)) !important;
    min-height:calc(100dvh / var(--zc, 1)) !important; }
  body .q-page { height:100%; min-height:0 !important; }
  body .nicegui-content { height:100%; padding:10px 14px !important; gap:0 !important; overflow:hidden;
    max-width:1280px; margin:0 auto; }
  body .q-tab-panels, body .q-panel-parent { height:100%; min-height:0; overflow:hidden !important; }
  body .q-panel { height:100%; min-height:0; }
  body .q-tab-panel { padding:6px 2px !important; height:100%; overflow:auto; }
  .pane-fill { height:100%; min-height:0; }
  .pane-scroll { min-height:0; overflow-y:auto; overflow-x:hidden; }
  .img-stretch img { width:100% !important; height:100% !important; object-fit:fill; border-radius:14px; }
  .op-row { overflow-x:auto; overflow-y:hidden; gap:14px !important; }
  .op-left { flex:0 0 310px; min-width:280px; }
  .op-mid { flex:1 1 auto; min-width:360px; }
  .op-right { flex:0 0 420px; min-width:360px; }
  body .q-checkbox__bg { border:1.5px solid var(--border-active) !important; background:transparent !important;
    border-radius:5px !important; }
  body .q-checkbox__inner { color:var(--text-muted) !important; }
  body .q-checkbox__inner--truthy .q-checkbox__bg { background:var(--accent-fill) !important; border-color:var(--accent-fill) !important; }
  body .q-checkbox__svg, body .q-checkbox__svg path { color:var(--on-accent) !important; stroke:var(--on-accent) !important; }
  /* the operator panes are cards */
  .op-left, .op-mid, .op-right { background:var(--surface); border:1px solid var(--border); border-radius:var(--r-card);
    box-shadow:var(--shadow); padding:16px !important; }
}

/* ── the 1280 column (unlayered: NiceGUI's own .nicegui-content margin rule is unlayered and beat the layered
   margin:auto, so the column sat at the left edge on a wide screen; owner screenshot 2026-12-06) ───────────── */
body .q-page > .nicegui-content { width:100% !important; max-width:1280px !important;
  margin-left:auto !important; margin-right:auto !important; }
body .q-header.fractor-header { padding-left:max(14px, calc((100vw / var(--zc, 1) - 1280px) / 2 + 14px)) !important;
  padding-right:max(14px, calc((100vw / var(--zc, 1) - 1280px) / 2 + 14px)) !important; }
/* the operator row: three cards in the board's proportions, floors that fit 1024 */
body .op-row { display:grid !important; grid-template-columns:minmax(260px,1fr) minmax(340px,1.35fr) minmax(300px,1.15fr);
  width:100%; overflow:hidden !important; }
/* the Link card scrolls inside itself (fresh-eyes UI review 2026-12-08: its activity list and raw output clipped at
   600-720 px tall, the PRD's rule is that a card scrolls inside itself) */
body .op-row > .op-mid { overflow-y:auto; overflow-x:hidden; }
body .op-row > .op-left, body .op-row > .op-mid, body .op-row > .op-right { flex:none !important; width:auto !important;
  min-width:0 !important; max-width:none !important; }
/* narrower than the 1024 floor (the owner's window, ~900 px): tighter floors so the Band card stays on screen */
@media (max-width:1000px) {
  body .op-row { grid-template-columns:minmax(220px,1fr) minmax(270px,1.3fr) minmax(240px,1.1fr); gap:10px !important; }
}
/* other tabs' panes are cards too */
body .pane-card { background:var(--surface); border:1px solid var(--border); border-radius:var(--r-card);
  box-shadow:var(--shadow); padding:16px !important; }
body .pane-card .q-table__container, body .pane-card .q-table { background:transparent !important; border:0 !important;
  box-shadow:none !important; }
/* a button's icon and label stay on one line */
body .q-btn__content { flex-wrap:nowrap !important; white-space:nowrap; }
/* the header at 1024-1240: the tabs keep their icons (owner 2026-12-06: "the top tabs still don't have any icons");
   the room comes from tighter tabs and chips, the chips' own icons, and below 1120 px the TX and phase chips, which
   the Contact page's station card already states */
@media (max-width:1240px) {
  body .fractor-header .q-tab { padding:6px 10px !important; }
  body .fractor-header .q-tab__icon { margin-right:5px !important; }
  body .fractor-header .q-tab__label { font-size:13px !important; }
  body .fractor-header .chip { padding:3px 8px !important; font-size:11px !important; }
  body .fractor-header .chip::before { display:none !important; }
  body .fractor-header { gap:6px !important; }
}
@media (max-width:1120px) {
  /* the TX chip stays on every view at every width (defect 2026-12-08: at 1024 px it was hidden, and the Station tab
     keys the rig too); the contact phase and the callsign yield the room, the Contact card states both */
  body .fractor-header .ck-contact, body .fractor-header .ck-call { display:none !important; }
}
/* text takes the theme's colour, never Quasar's dark flag (a page whose flag lagged its palette drew white on white) */
.q-tab-panels, .q-tab-panel, .q-page { color:var(--text); }
/* an empty table says so in words, without Quasar's warning triangle (nothing is wrong) */
.q-table__bottom--nodata .q-icon { display:none; }
/* the Station tab's unsaved-changes bar stays in view while the cards scroll */
.unsaved-bar { position:sticky; top:0; z-index:5; background:var(--surface); border:1px solid var(--border);
  border-radius:var(--r-card); padding:6px 12px; }
/* field labels in sentence case (PRD §2.8a; owner GO 2026-12-08): the labels are written lowercase in code, so a
   first-letter capital here covers every field without touching the bound names */
.q-field__label::first-letter { text-transform:uppercase; }
/* a switch's label on one line (the Station card's Answer calls) */
.nowrap-label .q-toggle__label, .nowrap-label .q-checkbox__label { white-space:nowrap; }
.station-ctl-row { min-height:40px; }
/* callsigns are written in capitals */
.call-input input { text-transform:uppercase; }
.call-input input::placeholder { text-transform:none; }
/* dev mode's eight tabs: icons drop at any width */
body .fractor-header .q-tabs:has(.q-tab:nth-child(8)) .q-tab__icon { display:none !important; }
body .fractor-header .q-tabs:has(.q-tab:nth-child(8)) .q-tab { padding:6px 9px !important; }
/* Messages: a mail client's list; a received message is unread (bold, an accent dot) until opened */
.msg-list { border-top:1px solid var(--border); }
.msg-row { padding:9px 10px; border-bottom:1px solid var(--border); cursor:pointer; border-radius:10px; }
.msg-row:hover { background:var(--track); }
.msg-row.on { background:var(--track); box-shadow:inset 3px 0 0 var(--accent-mark); }
.msg-row .udot { display:inline-block; width:8px; height:8px; border-radius:50%; background:transparent; }
.msg-row.unread .udot { background:var(--accent-fill); box-shadow:0 0 8px var(--a30); }
.msg-row.unread .font-mono { font-weight:700; color:var(--text); }
.msg-body { font-family:var(--mono); font-size:15px; line-height:1.55; color:var(--text);
  font-feature-settings:"zero" 1; }
.clamp3 { display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden; }
.rx-msg { border:1px solid var(--border); border-radius:14px; padding:12px 14px; background:var(--bg); }
.rx-msg.unread { border-color:var(--accent-mark); box-shadow:0 0 14px var(--a30); }
.rx-msg .rx-big { font-family:var(--display); font-size:19px; line-height:1.45; overflow-wrap:break-word; word-break:normal; }
.rx-msg .card-head { flex-wrap:nowrap; white-space:nowrap; min-width:0; }
.rx-msg .card-head .act { overflow:hidden; text-overflow:ellipsis; }
.rx-msg .udot { display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:2px; }
.rx-msg .udot.on { background:var(--accent-fill); box-shadow:0 0 8px var(--a30); }
/* the unread count on the Messages tab */
body .fractor-header .q-tab .q-badge { font-family:var(--mono); font-size:10px; background:var(--accent-fill) !important;
  color:var(--on-accent) !important; border-radius:999px; padding:1px 6px; margin-left:6px; position:static; }
/* the station's state: one line, display size (owner 2026-12-06) */
.station-state { font-size:26px; font-weight:300; letter-spacing:-.02em; display:flex; align-items:center; gap:10px;
  color:var(--text); line-height:1.15; }
.station-state .dot { width:12px; height:12px; }
.dot.tx { background:var(--accent-fill); box-shadow:0 0 12px var(--a30); }
/* the activity list: one line a step, newest last; the step under way with a spinner and a clock */
.activity .act { display:flex; gap:10px; align-items:baseline; padding:3px 0; font-size:13px; color:var(--text-sub);
  border-bottom:1px dashed var(--border); }
.activity .act .ts { font-family:var(--mono); font-size:11px; color:var(--text-muted); width:58px; flex:none;
  font-feature-settings:"zero" 1; }
.activity .act .tx { flex:1; min-width:0; }
.activity .act .el { font-family:var(--mono); font-size:12px; color:var(--text-muted); }
.activity .act.tx .tx { color:var(--text); }
.activity .act.rx .tx, .activity .act.ok .tx { color:var(--green-text, var(--text)); }
.activity .act.warn .tx { color:var(--yellow); }
.activity .act.bad .tx { color:var(--red, #FF2D55); }
.activity .act.now .tx { color:var(--text); font-weight:500; }
.activity .spin { display:inline-block; animation:spin 1s linear infinite; }
@keyframes spin { to { transform:rotate(360deg); } }
/* the link card */
.kpis { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; }
.kpi { border-left:1px solid var(--border); padding-left:10px; }
.kpi:first-child { border-left:0; padding-left:0; }
.kpi-l i { font-size:13px; color:var(--text-muted); }
.clip { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; min-width:0; }
.facts .lbl { padding:3px 0; }
.facts > div { border-bottom:1px dashed var(--border); padding:3px 0; }

/* ── text helpers used across the app ───────────────────────────────────── */
.text-gray-400, .text-gray-500 { color:var(--text-muted) !important; }
.text-amber-700 { color:var(--yellow) !important; }
.font-bold { color:var(--text); }

/* ── theme toggle button ────────────────────────────────────────────────── */
.theme-toggle { padding:4px 10px !important; }

.glow { box-shadow:0 0 10px var(--a30) !important; }
@keyframes pulse { 0%,100%{opacity:1;} 50%{opacity:.4;} }
</style>
"""

_dark = None   # NiceGUI dark-mode element, synced to the active theme


def apply_theme() -> None:
    """Install the design system (fonts, tokens, component skin) and the FOUC guard."""
    global _dark
    for url, path in ((_FONT_URL, _FONTS_DIR), (_ICON_URL, _ICONS_DIR)):
        try:
            app.add_static_files(url, str(path))           # the embedded fonts and icons
        except RuntimeError:
            pass                                           # already registered (re-entry)
    ui.add_head_html(_FONTS + _FOUC + _SCALE + _CSS)
    ui.add_body_html(_ICON_MAP)
    _dark = ui.dark_mode(True)   # Quasar internals follow the amber-dark default
    # Per page, not per process (defect 2026-12-08, fresh-eyes UI review): with one module-level element every page's
    # toggle and sync drove the page that loaded last, so a second viewer (or a reload) kept Quasar's dark mode under
    # the light palette and the Link card's text went white on white.
    try:
        ui.context.client.fractor_dark = _dark
    except (AttributeError, RuntimeError):
        pass


apply_dark = apply_theme   # back-compat with the earlier call site


DEFAULT_CHIPS = (("session", "session: idle"), ("monitor", "monitor: off"),
                 ("audio", "audio: —"), ("rig", "rig: —"))


def status_header(build_tabs=None, chip_specs=DEFAULT_CHIPS) -> tuple[dict, object]:
    """Top status bar: logo, the tab strip, live status chips, DARK/LIGHT toggle.

    ``build_tabs`` is called inside the header and must return the ``ui.tabs``
    element; it lives here rather than in the page body because a stacked
    icon-over-label tab row costs ~88 px of a 720 px screen and the console has
    none to spare (uConsole 1280x720). Returns ``(chips, tabs)`` — the chip
    labels for the app to update, and the tabs element to bind panels to. The
    toggle self-wires (flips data-theme, persists to localStorage, syncs Quasar
    dark mode)."""
    chips: dict = {}
    tabs = None
    try:
        dark = getattr(ui.context.client, "fractor_dark", None) or _dark   # this page's own dark-mode element
    except (AttributeError, RuntimeError):
        dark = _dark
    # no-wrap: at 1280 px the chips used to wrap the theme toggle onto a second header row,
    # costing ~45 px of every view on a 720 px screen.
    with ui.header().classes("fractor-header items-center px-3 py-1 gap-3 no-wrap"):
        with ui.column().classes("gap-0 shrink-0"):
            ui.html('fractor<span class="dot">.</span>', sanitize=False).classes("fractor-logo")
        if build_tabs is not None:
            tabs = build_tabs()
        ui.space()
        with ui.row().classes("gap-1 no-wrap items-center shrink-0"):
            for key, init in chip_specs:
                chips[key] = ui.label(init).classes(f"chip ck-{key}").mark(f"chip-{key}")
        toggle = ui.button(icon="ph-sun").props("flat dense").classes("theme-toggle") \
            .tooltip("light / dark")

    async def flip() -> None:
        new = await ui.run_javascript(
            "(()=>{const t=document.documentElement.dataset.theme==='light'"
            "?'dark':'light';document.documentElement.dataset.theme=t;"
            "localStorage.setItem('fractor-theme',t);return t;})()")
        if dark is not None:
            dark.value = (new == "dark")
        toggle.set_icon("ph-sun" if new == "dark" else "ph-moon")

    toggle.on_click(flip)

    async def _sync_from_storage() -> None:      # returning user: match persisted theme
        try:
            cur = await ui.run_javascript(
                "document.documentElement.dataset.theme||'dark'")
        except TimeoutError:      # the page closed before answering (a reload, a screenshot)
            return
        if dark is not None:
            dark.value = (cur == "dark")
        toggle.set_icon("ph-sun" if cur == "dark" else "ph-moon")

    ui.timer(0.1, _sync_from_storage, once=True)
    return chips, tabs
