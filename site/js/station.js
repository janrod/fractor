// Station tour: the operator console's five pages as captured from the shipped console on stack-sim
// (img/console/*.webp, 2026-12-25). Each spot sits at a percentage of its screenshot; its note explains the control.
'use strict';

const TOUR = [
  {
    id: 'station', tab: 'Station', title: 'Set up the station',
    lead: 'One page, top to bottom, takes a new station from nothing to ready. Each card turns green when its step is done.',
    views: [{ img: 'img/console/station.webp', w: 1280, h: 1500, alt: 'The console\'s Station page: identity, antenna, rig, audio, transmit drive and self-test cards' }],
    spots: [
      [73, 9.3, 'Callsign', 'The station identifies in CW with this call every ten minutes and at the end of a contact.'],
      [73, 15.5, 'Band plan', 'Your licence\'s band plan. Until one is set the station applies the strictest it knows.'],
      [73, 23.7, 'Antenna', 'Which antenna is connected. The station keys only on the bands it covers, and never with none declared.'],
      [73, 33, 'Rig', 'Any rig Hamlib drives. Test CAT reads it back; the PTT test keys it once, and the station answers calls only after a passed test.'],
      [73, 51.5, 'Frequency', 'Band and dial. Set radio tunes the rig, reads the dial back and says whether data is allowed there under your band plan.'],
      [73, 61, 'Audio', 'The rig\'s sound card, with a level meter and a search for the radio\'s input.'],
      [73, 70.5, 'Transmit drive', 'Calibrate drive measures how hard the rig can be driven before the signal widens past 2.8 kHz. Uncalibrated, the station sends at a low, safe level without the two fastest modes.'],
      [73, 89, 'Self-test', 'A simulated contact through the station\'s own code, about two minutes, with nothing keyed.'],
    ],
  },
  {
    id: 'contact', tab: 'Contact', title: 'Send a message',
    lead: 'The working page: who you are calling, how the link is doing, and the band as the receiver hears it.',
    views: [
      { label: 'Sending', img: 'img/console/contact_sending.webp', w: 1600, h: 1075,
        alt: 'The Contact page while sending: rung 12 at 2678 bps, 97% acknowledged, the event list and the waterfall' },
      { label: 'Delivered', img: 'img/console/contact_delivered.webp', w: 1600, h: 1075,
        alt: 'The Contact page after delivery: Delivered to JA2CALL, listening again, the waterfall with the closing CW identification' },
    ],
    spots: [
      [90, 7, 'Status line', 'Callsign, antenna, the dial as the rig reports it, transmit or receive, and what the station is doing. It stays on every page.'],
      [22, 13.5, 'Station', 'What the station is doing now. With Answer calls on it answers any station that calls it.'],
      [24, 31, 'Send', 'A callsign, a message or a file. Recent callsigns are one click away.'],
      [64, 21, 'The link', 'The current rung\'s rate, how strongly you hear the other station, and how strongly it hears you, from its last report.'],
      [62, 30.5, 'Progress', 'Bytes acknowledged by the other station against bytes sent on air.'],
      [64.6, 70, 'Every transmission', 'Each burst sent and each reply heard, with its rung, rate, airtime and signal-to-noise ratio.'],
      [84, 57, 'Band', 'A waterfall of 0 to 4 kHz from the station\'s own capture, the occupied band shaded, with the input level beneath. After delivery it shows the closing CW identification.'],
    ],
  },
  {
    id: 'options', tab: 'Options', title: 'Change how it behaves',
    lead: 'Twenty-one options in seven groups. Every one shows its default, so a changed setting is easy to spot and to undo.',
    views: [{ img: 'img/console/options.webp', w: 1600, h: 1075, alt: 'The console\'s Options page, Link and rate group' }],
    spots: [
      [16, 30, 'Groups', 'Link and rate, transmit, receiver, turn-taking, channel courtesy, troubleshooting and log notes. Changed lists only what differs from the defaults.'],
      [89, 23.5, 'Switches', 'Slowing down on weak signals, the robust retry for very weak paths, and the 6750 bps top rung, which needs a calibrated band.'],
      [70, 52.5, 'Defaults', 'Each option names its default, and the info mark explains it.'],
      [61.5, 9.4, 'Search and apply', 'Find an option by name. Nothing changes until Apply; Reset all returns to the defaults.'],
    ],
  },
  {
    id: 'messages', tab: 'Messages', title: 'Read what arrived',
    lead: 'Every message this station received or sent, filed by date and peer.',
    views: [{ img: 'img/console/messages.webp', w: 1600, h: 1075, alt: 'The console\'s Messages page with the sent message open' }],
    spots: [
      [24, 11, 'Inbox and sent', 'Received messages land in the inbox folder on disk as they arrive; sent ones keep their delivery state.'],
      [40, 21.5, 'A message', 'Date, peer, size and whether the other station confirmed it.'],
      [88, 13.2, 'The text', 'The message as sent.'],
    ],
  },
  {
    id: 'history', tab: 'History', title: 'Look back at a contact',
    lead: 'One row per contact, with what it carried and how.',
    views: [{ img: 'img/console/history.webp', w: 1600, h: 1075, alt: 'The console\'s History page with one delivered contact' }],
    spots: [
      [30, 21, 'The contact', 'When it started, who called whom, the dial, the result, the bytes and the number of transmissions.'],
      [90, 21, 'Rungs used', 'Every rung the contact used: here the call on rung 7, the replies on rung 3, the data on rungs 13 and 12.'],
      [80, 9, 'Session report', 'One zip with the contact\'s log, versions, settings and a diagnosis, to attach to a report.'],
    ],
  },
];

const $ = id => document.getElementById(id);
let cur = null, view = 0;

function show(id, v = 0) {
  const t = TOUR.find(x => x.id === id) || TOUR[0];
  cur = t; view = Math.min(v, t.views.length - 1);
  const vw = t.views[view];
  document.querySelectorAll('#ctabs button').forEach(b => {
    const on = b.dataset.id === t.id;
    b.classList.toggle('on', on); b.setAttribute('aria-selected', on);
  });
  const img = $('shotImg');
  img.src = vw.img; img.alt = vw.alt; img.width = vw.w; img.height = vw.h;
  $('tabTitle').textContent = t.title;
  $('tabLead').textContent = t.lead;

  const st = $('states'); st.innerHTML = '';
  if (t.views.length > 1) {
    st.innerHTML = '<span class="lead">Show</span>';
    t.views.forEach((x, i) => {
      const b = document.createElement('button');
      b.textContent = x.label; b.className = i === view ? 'on' : '';
      b.onclick = () => show(t.id, i);
      st.appendChild(b);
    });
  }

  const sp = $('spots'), ol = $('noteList');
  sp.innerHTML = ''; ol.innerHTML = '';
  t.spots.forEach(([x, y, name, text], i) => {
    const b = document.createElement('button');
    b.className = 'spot'; b.style.left = x + '%'; b.style.top = y + '%';
    b.textContent = i + 1; b.setAttribute('aria-label', `${i + 1}: ${name}`);
    const li = document.createElement('li');
    li.innerHTML = `<b>${name}</b><span>${text}</span>`;
    const on = flag => { b.classList.toggle('hot', flag); li.classList.toggle('hot', flag); };
    b.onmouseenter = li.onmouseenter = () => on(true);
    b.onmouseleave = li.onmouseleave = () => on(false);
    b.onfocus = () => on(true); b.onblur = () => on(false);
    b.onclick = () => { ol.querySelectorAll('li').forEach(x => x.classList.remove('pin'));
      li.classList.add('pin'); if (window.matchMedia('(max-width: 900px)').matches) li.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); };
    li.onclick = () => { b.classList.add('hot'); setTimeout(() => b.classList.remove('hot'), 900); };
    sp.appendChild(b); ol.appendChild(li);
  });
  if (location.hash.slice(1) !== t.id) history.replaceState(null, '', '#' + t.id);
}

function main() {
  wireRepoLinks();
  const tabs = $('ctabs');
  TOUR.forEach(t => {
    const b = document.createElement('button');
    b.dataset.id = t.id; b.textContent = t.tab; b.setAttribute('role', 'tab');
    b.onclick = () => show(t.id);
    tabs.appendChild(b);
  });
  tabs.addEventListener('keydown', e => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    const i = TOUR.indexOf(cur) + (e.key === 'ArrowRight' ? 1 : -1);
    const t = TOUR[(i + TOUR.length) % TOUR.length];
    show(t.id); tabs.querySelector(`[data-id="${t.id}"]`).focus();
  });
  TOUR.forEach(t => t.views.forEach(v => { const im = new Image(); im.src = v.img; }));   // the tabs switch at once
  show(location.hash.slice(1) || 'contact');
}
main();
