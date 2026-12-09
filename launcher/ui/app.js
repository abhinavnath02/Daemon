'use strict';
/* Daemon front end. Talks to Python through window.pywebview.api. */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const sleep = ms => new Promise(r => setTimeout(r, ms));
let api = null;
const state = { page: 'home', lib: [], libShow: 'all', qShow: 'all', boot: null };

const ICON = {
  home: '<path d="M3 11l9-7 9 7v9h-6v-6H9v6H3z"/>',
  library: '<path d="M4 4h6v16H4zM14 4h6v16h-6z"/>',
  profiles: '<path d="M4 6h16M4 12h16M4 18h10"/>',
  getmods: '<path d="M12 3v12m0 0l-5-5m5 5l5-5M4 20h16"/>',
  updates: '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>',
  health: '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
  saves: '<path d="M5 4h11l3 3v13H5zM8 4v5h7V4M8 14h8"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10l2 2M5 19l2-2m10-10l2-2"/>',
  ok: '<path d="M4 12l5 5L20 6"/>', bad: '<path d="M6 6l12 12M18 6L6 18"/>', warn: '<path d="M12 4v10m0 4v2"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>', retry: '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>', trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
};
const svg = (k, extra = '') => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ${extra}>${ICON[k]}</svg>`;
const PAGES = [['home', 'Home'], ['library', 'Library'], ['profiles', 'Profiles'], ['getmods', 'Get mods'],
  ['updates', 'Updates'], ['health', 'Health'], ['saves', 'Saves'], ['settings', 'Settings']];

/* ---------- small UI helpers ---------- */
function toast(text, kind = '') {
  if (!text) return;
  const t = document.createElement('div');
  t.className = 'toast ' + kind;
  t.textContent = text;
  $('#toasts').appendChild(t);
  setTimeout(() => { t.classList.add('out'); setTimeout(() => t.remove(), 350); }, kind === 'err' ? 7000 : 4200);
}

function modal(html) {
  $('#modal-box').className = 'modal panel';
  $('#modal-box').innerHTML = html;
  $('#modal').classList.add('on');
  return $('#modal-box');
}
const closeModal = () => $('#modal').classList.remove('on');

function ask(title, text, yes = 'Continue', danger = false) {
  return new Promise(res => {
    const m = modal(`<h2>${esc(title)}</h2><p>${esc(text)}</p><div class="toolbar" style="justify-content:flex-end;margin:0">
      <button class="btn" data-a="0">Cancel</button><button class="btn ${danger ? 'danger' : 'primary'}" data-a="1">${esc(yes)}</button></div>`);
    $$('button', m).forEach(b => b.onclick = () => { closeModal(); res(b.dataset.a === '1'); });
  });
}

function prompt2(title, text, value = '') {
  return new Promise(res => {
    const m = modal(`<h2>${esc(title)}</h2><p>${esc(text)}</p><input class="field" id="pr-in" style="width:100%" value="${esc(value)}">
      <div class="toolbar" style="justify-content:flex-end;margin:16px 0 0"><button class="btn" data-a="0">Cancel</button><button class="btn primary" data-a="1">Save</button></div>`);
    const inp = $('#pr-in', m); inp.focus(); inp.select();
    const done = ok => { closeModal(); res(ok ? inp.value.trim() : null); };
    $$('button', m).forEach(b => b.onclick = () => done(b.dataset.a === '1'));
    inp.onkeydown = e => { if (e.key === 'Enter') done(true); if (e.key === 'Escape') done(false); };
  });
}

/* Run a background job and show its progress in the modal until it ends. */
async function runJob(name, started, title) {
  if (!started) { toast('Something else is still working. Try again in a moment.', 'err'); return null; }
  const m = modal(`<h2>${esc(title)}</h2><p id="jt">Starting…</p><div class="progress indet" id="jp"><i></i></div>`);
  let j;
  for (;;) {
    j = await api.job(name);
    const bar = $('#jp', m);
    if (j.total) { bar.classList.remove('indet'); $('i', bar).style.width = (100 * j.done / j.total) + '%'; }
    $('#jt', m).textContent = j.text ? (j.total ? `${j.done + 1 > j.total ? j.total : j.done + 1} of ${j.total}: ` : '') + j.text : 'Working…';
    if (!j.running) break;
    await sleep(250);
  }
  closeModal();
  const r = j.result || {};
  if (r.error) toast(r.error, 'err');
  (r.notes || []).slice(-4).forEach(n => toast(n));
  return r;
}

function setPage(p) {
  state.page = p;
  document.body.classList.toggle('on-home', p === 'home');
  $$('.navitem').forEach(n => n.classList.toggle('on', n.dataset.p === p));
  $$('.page').forEach(s => s.classList.toggle('on', s.id === 'p-' + p));
  closeDrawer();
  ({ home: loadHome, library: loadLibrary, profiles: loadProfiles, getmods: loadQueue, updates: loadUpdates,
     health: loadHealth, saves: loadSaves, settings: loadSettings }[p] || (() => {}))();
}

function fmtSize(b) {
  if (!b) return '';
  const u = ['B', 'KB', 'MB', 'GB']; let i = 0;
  while (b >= 1024 && i < 3) { b /= 1024; i++; }
  return b.toFixed(i > 1 ? 1 : 0) + ' ' + u[i];
}
const fmtWhen = w => w ? w.replace('T', '  ') : 'never';

/* ---------- boot animation ---------- */
async function bootSequence(info) {
  const boot = $('#boot');
  if (!info.settings.intro) { boot.remove(); return; }
  /* the animation is pure CSS and starts with the page; wait for it unless skipped */
  await new Promise(res => {
    const left = Math.max(0, 2350 - performance.now());
    const t = setTimeout(res, left);
    const skip = () => { clearTimeout(t); res(); };
    boot.addEventListener('click', skip, { once: true });
    document.addEventListener('keydown', skip, { once: true });
    bootSkip = skip;
  });
  bootSkip = null;
  boot.classList.add('out');
  await sleep(560);
  boot.remove();
}
let bootSkip = null;

/* ---------- home ---------- */
async function loadHome() {
  const h = await api.home();
  const play = $('#play');
  play.classList.toggle('running', h.game_running);
  $('span', play).textContent = h.game_running ? 'RUNNING' : 'PLAY';
  const pr = $('#home-problems');
  if (h.problems.length) {
    pr.innerHTML = h.problems.map(esc).join('<br>') + ' <a href="#" data-go="settings" class="cy">Open settings</a>';
  } else if (!h.mods_total) {
    pr.innerHTML = `No mods found in <b>${esc(h.data_dir)}</b>. If your mods are managed from another folder, pick it. ` +
      '<button class="btn small" data-browse="data_dir" style="margin-left:8px">Choose mods folder…</button>';
  }
  pr.hidden = !h.problems.length && h.mods_total > 0;
  $('#home-tag').innerHTML = `<b>${h.mods_on}</b> of ${h.mods_total} mods on · profile <b>${esc(h.profile)}</b>` +
    (h.last_launch ? ` · last played ${esc(fmtWhen(h.last_launch))}` : '');
  $('#play-note').textContent = h.game_running ? 'The game is running.' : 'Launches through Steam with your mods.';

  const scripts = h.scripts_checking ? ['<span class="spin"></span>', 'Checking…', 'Compiling every script mod']
    : h.scripts === true ? ['<span class="ok">OK</span>', '', 'All script mods compile']
    : h.scripts === false ? ['<span class="bad">FAIL</span>', '', 'Open Health for details']
    : ['—', '', 'Not checked'];
  const tiles = [
    ['library', 'Mods active', `${h.mods_on}<small>/ ${h.mods_total}</small>`, `${h.frameworks_on} frameworks`, h.mods_total ? h.mods_on / h.mods_total : 0],
    ['health', 'Scripts', scripts[0], scripts[2]],
    ['profiles', 'Profile', esc(h.profile), 'Switch loadouts'],
    ['updates', 'Updates', h.updates ? `<span class="warn">${h.updates}</span>` : '<span class="ok">0</span>', h.updates ? 'Mods with newer files' : 'Everything current'],
    ['getmods', 'Queue', String(h.queued), h.queued ? 'Waiting to install' : 'Nothing queued'],
    ['saves', 'Last save backup', h.last_backup ? esc(fmtWhen(h.last_backup).split('  ')[0]) : '<span class="warn">None</span>', h.last_backup ? esc(fmtWhen(h.last_backup).split('  ')[1] || '') : 'Back up before big changes'],
  ];
  if (h.atelier !== null) tiles.push(['health', 'Free atelier', h.atelier ? '<span class="ok">ON</span>' : 'OFF', 'Virtual Atelier prices']);
  $('#tiles').innerHTML = tiles.map(t => `<div class="panel tile link" data-go="${t[0]}"><div class="lbl">${t[1]}</div><div class="val">${t[2]}</div>
    <div class="hint">${t[3]}</div>${t[4] !== undefined ? `<div class="bar"><i style="width:${Math.round(t[4] * 100)}%"></i></div>` : ''}</div>`).join('');
  if (h.scripts_checking && state.page === 'home') setTimeout(() => state.page === 'home' && loadHome(), 1500);
}

async function doPlay() {
  const r = await api.play();
  if (r === 'closing') { toast('Launching Cyberpunk 2077…', 'ok'); $('span', $('#play')).textContent = 'LAUNCHING'; }
  else if (r) toast(r, 'err');
  else { toast('Launching Cyberpunk 2077…', 'ok'); setTimeout(loadHome, 5000); }
}

/* ---------- library ---------- */
async function loadLibrary() {
  state.lib = await api.library();
  const groups = [...new Set(state.lib.map(m => m.group || 'Other'))].sort();
  const sel = $('#lib-group'), cur = sel.value;
  sel.innerHTML = '<option value="">All groups</option>' + groups.map(g => `<option>${esc(g)}</option>`).join('');
  sel.value = groups.includes(cur) ? cur : '';
  renderLibrary();
  if (state.lib.some(m => m.mod_id && !m.pic)) setTimeout(refreshPics, 4000);
}

async function refreshPics() {
  if (state.page !== 'library') return;
  const fresh = await api.library();
  let changed = false;
  fresh.forEach(f => { const o = state.lib.find(x => x.key === f.key); if (o && f.pic && !o.pic) { o.pic = f.pic; changed = true; } });
  if (changed) renderLibrary();
}

function shownMods() {
  const q = $('#lib-search').value.trim().toLowerCase(), g = $('#lib-group').value, s = state.libShow;
  return state.lib.filter(m => (!q || m.name.toLowerCase().includes(q)) && (!g || (m.group || 'Other') === g) &&
    (s === 'all' || (s === 'on' && m.on) || (s === 'off' && !m.on) || (s === 'conflicts' && m.conflicts.length) || (s === 'updates' && m.update)));
}

function renderLibrary() {
  const list = shownMods();
  const on = state.lib.filter(m => m.on).length;
  $('#lib-sub').textContent = `${state.lib.length} installed · ${on} on · ${state.lib.filter(m => m.conflicts.length).length} with overlapping files`;
  if (!list.length) { $('#lib-list').innerHTML = `<div class="empty">${state.lib.length ? 'No mods match.' : 'No mods yet. Use Get mods or Install archive.'}</div>`; return; }
  const by = {};
  list.forEach(m => (by[m.group || 'Other'] = by[m.group || 'Other'] || []).push(m));
  const order = Object.keys(by).sort((a, b) => (a === 'Framework' ? -1 : b === 'Framework' ? 1 : a.localeCompare(b)));
  $('#lib-list').innerHTML = order.map(g => `<div class="group-head"><h2>${esc(g)}</h2><span class="n">${by[g].length}</span><span class="line"></span></div>
    <div class="cards">${by[g].map(cardHtml).join('')}</div>`).join('');
  $$('.card img').forEach(img => { img.onload = () => img.classList.add('in'); if (img.complete && img.naturalWidth) img.classList.add('in'); });
}

function cardHtml(m) {
  const badges = [m.framework ? '<span class="chip c">Core</span>' : '', m.conflicts.length ? '<span class="chip r">Overlap</span>' : '',
    m.update ? '<span class="chip y">Update</span>' : ''].join('');
  const mono = m.name.replace(/[^A-Za-z0-9 ]/g, '').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase();
  return `<div class="card${m.on ? '' : ' off'}" data-key="${esc(m.key)}"><div class="thumb"><span class="mono">${esc(mono)}</span>
    ${m.pic ? `<img src="${esc(m.pic)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ''}<div class="badges">${badges}</div></div>
    <div class="body"><div class="t"><div class="name" title="${esc(m.name)}">${esc(m.name)}</div>
    <div class="meta">${m.version ? 'v' + esc(m.version) + ' · ' : ''}${m.files} files</div></div>
    <div class="switch${m.on ? ' on' : ''}" data-toggle="${esc(m.key)}" title="${m.on ? 'Turn off' : 'Turn on'}"></div></div></div>`;
}

async function toggleMods(keys, on) {
  if (!keys.length) return;
  if (!on && keys.some(k => (state.lib.find(m => m.key === k) || {}).framework) &&
      !await ask('Turn off frameworks?', 'Other mods depend on frameworks. Mods that need them will stop working until you turn them back on.', 'Turn off', true)) return;
  await runJob('toggle', await api.set_enabled(keys, on), on ? 'Turning mods on' : 'Turning mods off');
  await loadLibrary();
  if ($('#drawer').classList.contains('on')) openDrawer(keys[0]);
}

function openDrawer(key) {
  const m = state.lib.find(x => x.key === key);
  if (!m) return;
  const big = m.pic ? m.pic.replace('/thumbnails/', '/') : '';
  $('#drawer').innerHTML = `<button class="iconbtn x" id="dr-x">${svg('x')}</button>
    <div class="hero-img" style="${big ? `background-image:url('${esc(big)}')` : ''}"></div>
    <div class="inner"><div class="kicker">${esc(m.group || 'Other')}</div><h2>${esc(m.name)}</h2>
    <div class="toolbar" style="margin:14px 0 0"><div class="switch${m.on ? ' on' : ''}" id="dr-sw"></div><span>${m.on ? 'On' : 'Off'}</span></div>
    <dl class="facts"><dt>Version</dt><dd>${esc(m.version || 'unknown')}</dd><dt>Files</dt><dd>${m.files}</dd>
    <dt>Installed</dt><dd>${esc(m.installed || 'unknown')}</dd>${m.update ? `<dt>Update</dt><dd class="warn">${esc(m.update === 'available' ? 'Newer file on Nexus' : m.update)}</dd>` : ''}</dl>
    ${m.conflicts.length ? `<div class="alert" style="border-color:var(--yellow);background:var(--yellow-dim)">Shares files with:<ul class="list-plain">${m.conflicts.map(c => `<li>${esc(c)}</li>`).join('')}</ul>
      The one installed last wins.</div>` : ''}
    <div class="toolbar" style="margin-top:18px">
      ${m.mod_id ? `<button class="btn cyan" id="dr-nexus">Open on Nexus</button>` : ''}
      ${m.update === 'available' && m.mod_id ? `<button class="btn primary" id="dr-upd">Queue update</button>` : ''}
      <button class="btn danger" id="dr-rm">Uninstall</button></div></div>`;
  $('#drawer').classList.add('on'); $('#drawer-bg').classList.add('on');
  $('#dr-x').onclick = closeDrawer;
  $('#dr-sw').onclick = () => toggleMods([m.key], !m.on);
  if ($('#dr-nexus')) $('#dr-nexus').onclick = () => api.open(`https://www.nexusmods.com/cyberpunk2077/mods/${m.mod_id}`);
  if ($('#dr-upd')) $('#dr-upd').onclick = async () => { (await api.queue_updates([m.key])).forEach(n => toast(n)); };
  $('#dr-rm').onclick = async () => {
    if (!await ask('Uninstall ' + m.name + '?', 'Its files are deleted from the game folder and any files it replaced are restored. The archive stays in your downloads.', 'Uninstall', true)) return;
    await runJob('toggle', await api.remove([m.key]), 'Uninstalling');
    closeDrawer(); loadLibrary();
  };
}
function closeDrawer() { $('#drawer').classList.remove('on'); $('#drawer-bg').classList.remove('on'); }

/* ---------- profiles ---------- */
async function loadProfiles() {
  const ps = await api.profiles();
  $('#prof-list').innerHTML = ps.map(p => `<div class="panel pcard${p.active ? ' active' : ''}">
    <div class="kicker">${p.builtin ? 'Built in' : 'Saved ' + esc(p.saved.split('T')[0] || '')}</div>
    <div class="pn">${esc(p.name)}</div><div class="pm">${p.builtin ? 'Every mod off. The game as shipped.' : p.count + ' mods'}</div>
    <div class="pa">${p.active ? '<span class="chip g">Active</span>' : `<button class="btn primary small" data-apply="${esc(p.name)}">Switch</button>`}
    <div style="flex:1"></div>${p.builtin ? '' : `<button class="btn small" data-resave="${esc(p.name)}" title="Overwrite with the mods that are on now">Update</button>
    <button class="iconbtn" data-del="${esc(p.name)}" title="Delete">${svg('trash')}</button>`}</div></div>`).join('') +
    `<div class="panel pcard newp" id="prof-new" style="cursor:pointer;align-items:center"><div class="pn">+ NEW PROFILE</div><div class="pm">Save the mods that are on now</div></div>`;
}

/* ---------- get mods ---------- */
let qTimer = null;
async function loadQueue() {
  clearTimeout(qTimer);
  const d = await api.queue();
  const STAT = { pending: ['Queued', ''], active: ['', 'y'], installed: ['Installed', 'g'], skipped: ['Skipped', 'r'],
    manual: ['Needs manual install', 'r'], rejected: ['Removed', 'r'], options: ['Has options', 'y'] };
  const shown = d.queue.filter(q => state.qShow === 'all' || (state.qShow === 'pending' && ['pending', 'active'].includes(q.status)) ||
    (state.qShow === 'installed' && q.status === 'installed') || (state.qShow === 'problem' && ['skipped', 'manual', 'rejected', 'options'].includes(q.status)));
  $('#q-list').innerHTML = shown.length ? shown.map(q => {
    const [label, c] = STAT[q.status] || [q.status, ''];
    const cls = q.status === 'active' ? 'active' : q.status === 'installed' ? 'installed' : ['skipped', 'manual', 'rejected'].includes(q.status) ? 'bad' : '';
    return `<div class="panel qitem ${cls}"><div class="t"><div class="n">${esc(q.name)}</div>
      <div class="s">${esc(q.file || '')}${q.size ? ' · ' + fmtSize(q.size) : ''}${q.reason ? ' · ' + esc(q.reason) : ''}</div>
      ${q.msg || q.note ? `<div class="m">${esc(q.msg || q.note)}</div>` : ''}</div>
      <span class="chip ${c}">${q.status === 'active' ? '<span class="spin"></span> ' + esc(q.phase) : esc(label)}</span>
      <div class="acts">${q.status === 'options' ? `<button class="btn primary small" data-qopts="${q.fid}">Choose options</button>` : ''}${['skipped', 'manual', 'rejected'].includes(q.status) ? `<button class="iconbtn" data-qretry="${q.fid}" title="Try again">${svg('retry')}</button>` : ''}
      ${q.status !== 'installed' && q.status !== 'active' ? `<button class="iconbtn" data-qdrop="${q.fid}" title="Remove from queue">${svg('x')}</button>` : ''}</div></div>`;
  }).join('') : `<div class="empty">${d.queue.length ? 'Nothing in this view.' : 'The queue is empty. Paste some Nexus links on the left.'}</div>`;
  const pend = d.queue.filter(q => q.status === 'pending');
  const size = pend.reduce((a, q) => a + (q.size || 0), 0);
  $('#q-size').textContent = pend.length ? `${pend.length} queued${size ? ' · ' + fmtSize(size) : ''}` : 'Queue empty';
  $('#q-start').hidden = d.running; $('#q-stop').hidden = !d.running; $('#q-skip').hidden = !d.running;
  $('#q-start').disabled = !pend.length || d.game;
  $('#q-phase').textContent = d.running ? (d.phase || 'Working…') : d.game ? 'Close Cyberpunk to install mods.' : '';
  $('#q-log').textContent = d.log.length ? d.log.slice().reverse().join('\n') : 'Nothing yet.';
  const nav = $('.navitem[data-p="getmods"] .count');
  if (nav) nav.textContent = pend.length || '';
  if (state.page === 'getmods' || d.running) qTimer = setTimeout(loadQueue, d.running ? 700 : 2500);
}

async function addLinks(text) {
  if (!text.trim()) { toast('Paste at least one Nexus link.', 'err'); return; }
  const btn = $('#q-add'); btn.disabled = true; btn.innerHTML = '<span class="spin"></span> Looking up…';
  try {
    const notes = await api.add_links(text, $('#q-group').value, $('#q-reqs').checked, $('#q-opt').checked);
    $('#q-notes').innerHTML = notes.map(n => `<div>${esc(n)}</div>`).join('');
    $('#q-links').value = '';
  } catch (e) { toast(String(e), 'err'); }
  btn.disabled = false; btn.textContent = 'Add to queue';
  loadQueue();
}

/* ---------- install options (FOMOD) ---------- */
// Walks a mod's option pages. Choices are {"step.group": [option indexes]}; the backend re-evaluates
// which pages and options apply after every click.
const OPT_RULE = { SelectExactlyOne: 'Pick one', SelectAtMostOne: 'Pick one or none', SelectAtLeastOne: 'Pick at least one',
  SelectAll: 'All included', SelectAny: 'Pick any' };
async function chooseOptions({ fid = null, path = null }) {
  const first = await api.options_open(fid, path);
  if (!first || first.error) { toast((first && first.error) || 'Could not open the install options.', 'err'); return false; }
  let v = first, page = 0;
  const title = first.title;
  return new Promise(res => {
    const finish = async ok => {
      closeModal();
      if (!ok) { await api.options_cancel(); res(false); return; }
      const r = await runJob('toggle', await api.options_install(v.choices), 'Installing ' + title);
      res(!!(r && !r.error));
    };
    const optHtml = (g, o, i) => {
      const locked = o.type === 'NotUsable' || o.type === 'Required' || g.type === 'SelectAll';
      const tag = o.body ? '<span class="chip g">Your body</span>' : o.type === 'Recommended' ? '<span class="chip y">Recommended</span>'
        : o.type === 'Required' ? '<span class="chip">Required</span>' : '';
      return `<button class="opt${g.picked.includes(i) ? ' on' : ''}${o.type === 'NotUsable' ? ' off' : ''}" data-g="${g.key}" data-i="${i}"${locked ? ' disabled' : ''}>
        ${o.image ? `<img src="${o.image}" alt="">` : ''}<div class="on2"><b>${esc(o.name)}</b>${tag}</div>
        ${o.desc && o.desc !== o.name ? `<small>${esc(o.desc)}</small>` : ''}</button>`;
    };
    const draw = () => {
      page = Math.max(0, Math.min(page, v.pages.length - 1));
      const p = v.pages[page];
      const last = page >= v.pages.length - 1;
      const m = modal(`<div class="kicker">INSTALL OPTIONS · STEP ${Math.min(page + 1, v.pages.length)} OF ${v.pages.length}</div>
        <h2>${esc(title)}</h2><p>${esc(p ? p.name : 'Nothing to choose. Install the required files?')}</p>
        <div class="opts">${p ? p.groups.map(g => `<div class="ogroup"><div class="ogh"><b>${esc(g.name)}</b><span>${OPT_RULE[g.type] || ''}</span></div>
          <div class="ogrid">${g.options.map((o, i) => optHtml(g, o, i)).join('')}</div></div>`).join('') : ''}</div>
        <div class="toolbar" style="margin:18px 0 0">
          <button class="btn" data-a="cancel">Cancel</button><div style="flex:1"></div>
          ${page ? '<button class="btn" data-a="back">Back</button>' : ''}
          <button class="btn primary" data-a="${last ? 'install' : 'next'}">${last ? 'Install' : 'Next'}</button></div>`);
      m.classList.add('wide');
      $$('.opt', m).forEach(b => b.onclick = async () => {
        const g = p.groups.find(x => x.key === b.dataset.g), i = +b.dataset.i;
        const single = g.type === 'SelectExactlyOne' || g.type === 'SelectAtMostOne';
        let picked;
        if (single) picked = g.picked.includes(i) && g.type === 'SelectAtMostOne' ? [] : [i];
        else picked = g.picked.includes(i) ? g.picked.filter(x => x !== i) : g.picked.concat(i);
        if (g.type === 'SelectAtLeastOne' && !picked.length) picked = [i];
        // Later pages can depend on this choice, so forget what was picked after this page.
        const keep = {};
        Object.entries(v.choices).forEach(([k, val]) => { if (+k.split('.')[0] <= p.index) keep[k] = val; });
        keep[g.key] = picked;
        v = await api.options_view(keep);
        draw();
        const again = $(`.opt[data-g="${g.key}"][data-i="${i}"]`);
        if (again) again.focus();
      });
      $$('[data-a]', m).forEach(b => b.onclick = () => {
        const a = b.dataset.a;
        if (a === 'cancel') finish(false);
        else if (a === 'install') finish(true);
        else { page += a === 'next' ? 1 : -1; draw(); }
      });
    };
    draw();
  });
}

/* ---------- updates ---------- */
async function loadUpdates() {
  state.lib = await api.library();
  const ups = state.lib.filter(m => m.update);
  $('#u-list').innerHTML = ups.length ? `<div class="cards">${ups.map(cardHtml).join('')}</div>` :
    '<div class="empty">No updates found. Press Check now to ask Nexus.</div>';
  $('#u-queue').disabled = !ups.some(m => m.update === 'available' && m.mod_id);
  $$('#u-list .card img').forEach(img => img.onload = () => img.classList.add('in'));
}

/* ---------- health ---------- */
async function loadHealth() {
  const h = await api.health();
  const rows = [];
  h.problems.forEach(p => rows.push(['bad', 'Setup problem', p, 'settings', 'Fix in settings']));
  rows.push(h.scripts === true ? ['ok', 'Scripts compile', 'Every installed script mod compiles with this game version.'] :
    h.scripts === false ? ['bad', 'Scripts do not compile', h.scripts_error || 'One of the script mods fails to compile. The game would start with no script mods.'] :
    ['warn', 'Scripts not checked yet', 'Press Check scripts again.']);
  rows.push(h.conflicts ? ['warn', `${h.conflicts} mods share files`, 'Not always a problem: the mod installed last wins. See Library, Conflicts.', 'library', 'Show'] :
    ['ok', 'No overlapping files', 'No two mods write the same file.']);
  if (h.atelier !== null) rows.push([h.atelier ? 'ok' : 'warn', h.atelier ? 'Free atelier clothing is on' : 'Free atelier clothing is off',
    'Virtual Atelier stores sell clothes for 0 eddies when on. Updating Virtual Atelier removes it.', null, h.atelier ? 'Turn off' : 'Turn on', `atelier:${h.atelier ? 0 : 1}`]);
  if (h.changes && (h.changes.added.length || h.changes.removed.length)) rows.push(['warn', 'Mods changed since you last played',
    [h.changes.added.length ? 'On: ' + h.changes.added.join(', ') : '', h.changes.removed.length ? 'Off: ' + h.changes.removed.join(', ') : ''].filter(Boolean).join('  ·  ')]);
  $('#h-checks').innerHTML = rows.map(r => `<div class="panel checkrow"><div class="ic ${r[0]}">${svg(r[0])}</div>
    <div class="t"><b>${esc(r[1])}</b><span>${esc(r[2])}</span></div>
    ${r[4] ? `<button class="btn small" ${r[5] ? `data-act="${r[5]}"` : `data-go="${r[3]}"`}>${esc(r[4])}</button>` : ''}</div>`).join('');
  $('#h-log').textContent = h.log.join('\n');
}

/* ---------- saves ---------- */
async function loadSaves() {
  const s = await api.saves();
  $('#s-sub').textContent = `${s.save_count} saves in your save folder · ${s.backups.length} backups kept (the newest 8)`;
  $('#s-list').innerHTML = s.backups.length ? `<div class="checks">${s.backups.map((b, i) => `<div class="panel checkrow"><div class="ic ${i ? '' : 'ok'}">${svg('saves')}</div>
    <div class="t"><b>${esc(fmtWhen(b.when))}</b><span>${fmtSize(b.size)} · ${esc(b.name)}</span></div>
    <button class="btn small" data-restore="${esc(b.name)}">Restore</button></div>`).join('')}</div>` :
    '<div class="empty">No backups yet. Back up before installing big mods.</div>';
}

/* ---------- settings & first run ---------- */
const SETTING_ROWS = [
  ['game_dir', 'Game folder', 'Where Cyberpunk 2077 is installed.', 'path'],
  ['data_dir', 'Daemon data', 'Downloaded archives, backups and the mod list live here.', 'path'],
  ['seven_zip', '7-Zip', 'Used to unpack .7z and .rar archives. Zip files work without it.', 'path'],
  ['close_on_play', 'Close Daemon on Play', 'Frees memory while you play.', 'bool'],
  ['intro', 'Startup animation', 'Show the boot sequence when Daemon opens.', 'bool'],
  ['background', 'Background', 'Pictures that fade behind the app.', 'choice',
    [['official', 'Official'], ['auto', 'Official + my Steam shots'], ['own', 'My Steam shots'], ['off', 'Off']]],
  ['body', 'Body', 'Picked first when a mod asks which body to install for.', 'choice',
    [['', 'None'], ['EBB', 'EBB'], ['Vanilla', 'Vanilla'], ['Solo', 'Solo'], ['Angel', 'Angel'], ['Lush', 'Lush']]],
];
function settingsHtml(s) {
  return SETTING_ROWS.map(([k, t, d, kind, opts]) => `<div class="setrow"><div class="t"><b>${t}</b><span>${kind === 'path' ? esc(s[k] || 'Not set') : d}</span></div>
    ${kind === 'path' ? `<button class="btn small" data-browse="${k}">Change…</button>`
      : kind === 'choice' ? `<div class="seg" data-choice="${k}">${opts.map(([v, l]) => `<button data-v="${v}" class="${s[k] === v ? 'on' : ''}">${l}</button>`).join('')}</div>`
      : `<div class="switch${s[k] ? ' on' : ''}" data-setbool="${k}"></div>`}</div>`).join('');
}
async function loadSettings() {
  const s = await api.settings();
  $('#set-panel').innerHTML = settingsHtml(s) + `<div class="setrow"><div class="t"><b>Folders</b><span>Open the places Daemon uses.</span></div>
    <button class="btn small" data-open="data">Data</button><button class="btn small" data-open="archives">Archives</button><button class="btn small" data-open="game">Game</button></div>
    <div class="setrow"><div class="t"><b>About</b><span>Daemon v${esc(state.boot.version)}. Free and open source. Not affiliated with CD PROJEKT RED or Nexus Mods.</span></div>
    <button class="btn small" data-open="https://github.com/abhinavnath02/Daemon">GitHub</button></div>`;
}

async function firstRun() {
  const draw = async () => {
    const s = await api.settings();
    const m = modal(`<h2>Welcome to Night City</h2><p>Check these folders. Daemon found what it could.</p>
      <div>${settingsHtml(s).split('<div class="setrow">').filter(x => x.includes('data-browse')).map(x => '<div class="setrow">' + x).join('')}</div>
      <div class="toolbar" style="justify-content:flex-end;margin:18px 0 0"><button class="btn primary" id="fr-done">Let's go</button></div>`);
    $$('[data-browse]', m).forEach(b => b.onclick = async () => { await api.browse(b.dataset.browse); draw(); });
    $('#fr-done', m).onclick = async () => {
      const probs = await api.finish_setup();
      closeModal(); probs.forEach(p => toast(p, 'err')); loadHome();
    };
  };
  await draw();
}

/* ---------- backgrounds ---------- */
const bg = { list: [], i: 0, layer: 0, timer: null, tries: 0 };
async function loadBackgrounds(reset) {
  clearTimeout(bg.timer);
  bg.list = await api.backgrounds();
  if (reset || !bg.list.length) $$('#bgs .bgl').forEach(l => l.classList.remove('on'));
  if (!bg.list.length) {
    /* official shots download in the background on first run: look again shortly */
    if (bg.tries++ < 6) bg.timer = setTimeout(loadBackgrounds, 8000);
    return;
  }
  bg.i = 0;
  nextBackground();
  /* official shots may still be downloading: pick them up once they land */
  if (!bg.refreshed) { bg.refreshed = true; setTimeout(async () => { bg.list = await api.backgrounds(); }, 45000); }
}
async function nextBackground() {
  bg.timer = setTimeout(nextBackground, 14000);
  const url = await api.background(bg.list[bg.i++ % bg.list.length]);
  if (!url) return;
  const img = new Image();
  img.onload = () => {
    const layers = $$('#bgs .bgl');
    bg.layer = 1 - bg.layer;
    layers[bg.layer].style.backgroundImage = `url("${url}")`;
    layers[bg.layer].classList.add('on');
    layers[1 - bg.layer].classList.remove('on');
  };
  img.src = url;
}

/* ---------- wiring ---------- */
function wire() {
  $('#navlist').innerHTML = PAGES.map(([k, t]) => `<div class="navitem" data-p="${k}">${svg(k)}<span>${t}</span><span class="count"></span></div>`).join('');
  document.addEventListener('click', async e => {
    const t = e.target.closest('[data-choice] > button,[data-p],[data-go],[data-open],[data-win],[data-toggle],[data-key],[data-apply],[data-resave],[data-del],[data-qretry],[data-qopts],[data-qdrop],[data-restore],[data-browse],[data-setbool],[data-act],#prof-new');
    if (!t) return;
    const d = t.dataset;
    if (t.tagName === 'A') e.preventDefault();
    if (d.p) setPage(d.p);
    else if (d.go) setPage(d.go);
    else if (d.open) api.open(d.open);
    else if (d.win) api.window(d.win);
    else if (d.toggle) { e.stopPropagation(); const m = state.lib.find(x => x.key === d.toggle); if (m) toggleMods([m.key], !m.on); }
    else if (d.key) openDrawer(d.key);
    else if (d.apply) { const r = await runJob('profile', await api.apply_profile(d.apply), 'Switching to ' + d.apply);
      if (r && !r.error) toast(`${d.apply}: ${r.enabled} on, ${r.disabled} off` + (r.failed && r.failed.length ? `, ${r.failed.length} failed` : ''), 'ok'); loadProfiles(); }
    else if (d.resave) { if (await ask('Update ' + d.resave + '?', 'It will hold exactly the mods that are on right now.', 'Update')) { await api.delete_profile(d.resave); await api.save_profile(d.resave); loadProfiles(); } }
    else if (d.del) { if (await ask('Delete ' + d.del + '?', 'Only the profile is deleted. Your mods stay as they are.', 'Delete', true)) { await api.delete_profile(d.del); loadProfiles(); } }
    else if (t.id === 'prof-new') { const n = await prompt2('New profile', 'Name this set of mods.'); if (n) { const r = await api.save_profile(n); r ? toast(r, 'err') : loadProfiles(); } }
    else if (d.qretry) { await api.queue_retry(d.qretry); loadQueue(); }
    else if (d.qopts) { await chooseOptions({ fid: d.qopts }); loadQueue(); }
    else if (d.qdrop) { const r = await api.queue_drop(d.qdrop); r ? toast(r, 'err') : loadQueue(); }
    else if (d.restore) { if (await ask('Restore this backup?', 'Your current saves are backed up first, then replaced with ' + d.restore + '.', 'Restore', true)) { await runJob('saves', await api.restore_saves(d.restore), 'Restoring saves'); loadSaves(); } }
    else if (d.browse) { if (await api.browse(d.browse)) { toast('Saved.', 'ok'); state.page === 'home' ? loadHome() : loadSettings(); } }
    else if (t.parentElement && t.parentElement.dataset.choice) {
      const k = t.parentElement.dataset.choice; await api.set_setting(k, d.v);
      $$('button', t.parentElement).forEach(b => b.classList.toggle('on', b === t)); if (k === 'background') loadBackgrounds(true); }
    else if (d.setbool) { const on = !t.classList.contains('on'); await api.set_setting(d.setbool, on); t.classList.toggle('on', on); }
    else if (d.act && d.act.startsWith('atelier:')) { await runJob('atelier', await api.atelier(d.act.endsWith('1')), 'Free atelier clothing'); loadHealth(); }
  });
  $('#drawer-bg').onclick = closeDrawer;
  $('#modal').onclick = e => { if (e.target.id === 'modal' && !$('#jp')) closeModal(); };
  document.addEventListener('keydown', e => { if (e.key === 'Escape') { closeDrawer(); if (!$('#jp')) closeModal(); } });
  $('.titlebar .drag').ondblclick = () => api.window('max');

  $('#play').onclick = doPlay;
  $('#home-backup').onclick = async () => { await runJob('saves', await api.backup_saves(), 'Backing up saves'); loadHome(); };
  $('#home-updates').onclick = () => { setPage('updates'); $('#u-check').click(); };

  $('#lib-search').oninput = renderLibrary;
  $('#lib-group').onchange = renderLibrary;
  $$('#lib-show button').forEach(b => b.onclick = () => { $$('#lib-show button').forEach(x => x.classList.toggle('on', x === b)); state.libShow = b.dataset.v; renderLibrary(); });
  $('#lib-allon').onclick = () => toggleMods(shownMods().filter(m => !m.on).map(m => m.key), true);
  $('#lib-alloff').onclick = async () => {
    const keys = shownMods().filter(m => m.on).map(m => m.key);
    if (keys.length > 3 && !await ask(`Turn off ${keys.length} mods?`, 'Their files move aside. Turn them back on any time.', 'Turn off')) return;
    toggleMods(keys, false);
  };
  $('#lib-install').onclick = async () => {
    const started = await api.install_archives();
    if (started === false) return;
    const r = await runJob('toggle', started, 'Installing archives');
    for (const path of (r && r.options) || []) await chooseOptions({ path });
    loadLibrary();
  };

  $('#q-add').onclick = () => addLinks($('#q-links').value);
  $('#q-file').onclick = async () => { const t = await api.open_list(); if (t) addLinks(t); };
  $('#q-start').onclick = async () => { const r = await api.queue_start(); r ? toast(r, 'err') : toast('Nexus window opening. Click Slow download on each page.', 'ok'); loadQueue(); };
  $('#q-stop').onclick = async () => { await api.queue_stop(); toast('Stopping after this step.'); };
  $('#q-skip').onclick = () => api.queue_skip();
  $('#q-retry').onclick = async () => { await api.queue_retry(null); loadQueue(); };
  $('#q-clear').onclick = async () => { await api.queue_clear(); loadQueue(); };
  $$('#q-show button').forEach(b => b.onclick = () => { $$('#q-show button').forEach(x => x.classList.toggle('on', x === b)); state.qShow = b.dataset.v; loadQueue(); });

  $('#u-check').onclick = async () => {
    const r = await runJob('updates', await api.check_updates(), 'Checking for updates');
    if (r && r.notes) $('#u-log').textContent = r.notes.join('\n') || 'Done.';
    loadUpdates();
  };
  $('#u-queue').onclick = async () => { const notes = await api.queue_updates(null); notes.forEach(n => toast(n)); if (notes.length) setPage('getmods'); };

  $('#h-recheck').onclick = async () => { await api.recheck_scripts(); toast('Checking scripts…'); setTimeout(loadHealth, 4000); };
  $('#s-backup').onclick = async () => { await runJob('saves', await api.backup_saves(), 'Backing up saves'); loadSaves(); };
}

async function statusLoop() {
  for (;;) {
    try {
      const h = await api.home();
      $('#gamedot').className = 'dot ' + (h.game_running ? 'live' : h.problems.length ? 'bad' : 'ok');
      $('#gametext').textContent = h.game_running ? 'Cyberpunk is running' : h.problems.length ? 'Setup needs attention' : 'Ready to play';
      const n = $('.navitem[data-p="updates"] .count'); if (n) n.textContent = h.updates || '';
      const q = $('.navitem[data-p="getmods"] .count'); if (q) q.textContent = h.queued || '';
    } catch (e) { /* window closing */ }
    await sleep(5000);
  }
}

async function start() {
  api = window.pywebview.api;
  wire();
  gpStart();
  state.boot = await api.boot();
  const intro = bootSequence(state.boot);
  setPage('home');
  await intro;
  statusLoop();
  loadBackgrounds();
  if (state.boot.first_run) firstRun();
}

if (window.pywebview && window.pywebview.api) start();
else window.addEventListener('pywebviewready', start, { once: true });
