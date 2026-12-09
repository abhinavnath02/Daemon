'use strict';
/* Controller support: a gliding focus ring moved with the d-pad or left stick, like Steam Big Picture.
   A select · B back · X toggle mod · LB/RB switch page · Menu play · View fullscreen · right stick scrolls.
   Arrow keys and Enter work the same way when no text field has focus. */

const GP = { el: null, on: false, held: {}, next: {}, prev: [], raf: 0 };
const SELECT = '.navitem, #play, .btn, .tile.link, .card, .switch, .seg button, .iconbtn, .pcard.newp, textarea.field, input.field, select.field, .check, .opt';

function gpScope() {
  if ($('#boot')) return null;
  if ($('#modal').classList.contains('on')) return [$('#modal-box')];
  if ($('#drawer').classList.contains('on')) return [$('#drawer')];
  return [$('nav'), $('.page.on')];
}

function gpItems() {
  const scope = gpScope();
  if (!scope) return [];
  const out = [];
  scope.forEach(root => root && $$(SELECT, root).forEach(e => {
    if (e.closest('[hidden]') || e.disabled || !e.offsetParent) return;
    if (e.matches('.check') ? false : e.closest('.check')) return;
    if (e.matches('.switch') && e.closest('.card')) return;  /* X toggles a card's switch */
    out.push(e);
  }));
  return out;
}

const gpId = e => e.id ? '#' + e.id : JSON.stringify([e.className.replace(' gp-on', ''), { ...e.dataset }, e.textContent.trim().slice(0, 40)]);

function gpFocus(e, scroll = true) {
  GP.el = e;
  GP.id = e ? gpId(e) : null;
  if (e && scroll) e.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  gpRing();
}

function gpCurrent() {
  const items = gpItems();
  if (GP.el && items.includes(GP.el)) return GP.el;
  /* the element was re-rendered: find its twin, else the first item of the page */
  const twin = GP.id && items.find(e => gpId(e) === GP.id);
  const pick = twin || items.find(e => e.closest('.page.on, #modal-box, #drawer')) || items[0] || null;
  gpFocus(pick, false);
  return pick;
}

function gpMove(dir) {
  const cur = gpCurrent();
  if (!cur) return;
  const r = cur.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2;
  let best = null, bestScore = Infinity;
  const inNav = !!cur.closest('nav'), vertical = dir === 'up' || dir === 'down';
  gpItems().forEach(e => {
    if (e === cur) return;
    if (vertical && !!e.closest('nav') !== inNav) return;  /* up/down stays in its column */
    const q = e.getBoundingClientRect(), x = q.left + q.width / 2, y = q.top + q.height / 2;
    const dx = x - cx, dy = y - cy;
    const along = { left: -dx, right: dx, up: -dy, down: dy }[dir];
    const across = dir === 'left' || dir === 'right' ? Math.abs(dy) : Math.abs(dx);
    if (along < 4) return;
    /* edges that overlap on the cross axis count as straight in line */
    const inLine = dir === 'left' || dir === 'right' ? q.bottom > r.top && q.top < r.bottom : q.right > r.left && q.left < r.right;
    const score = along + across * (inLine ? 0.3 : 2.5);
    if (score < bestScore) { bestScore = score; best = e; }
  });
  if (best) return gpFocus(best);
  /* nothing further this way: scroll the page instead */
  if (vertical && !inNav) {
    const box = cur.closest('#drawer') ? $('#drawer .inner') : cur.closest('#modal-box') ? null : $('main');
    if (box) box.scrollBy({ top: dir === 'down' ? 240 : -240, behavior: 'smooth' });
  }
}

function gpRing() {
  const ring = $('#gpring');
  if (!ring) return;
  const e = GP.el;
  if (!GP.on || !e || !document.contains(e)) { ring.classList.remove('on'); return; }
  const r = e.getBoundingClientRect(), pad = e.matches('.navitem') ? 0 : 4;
  Object.assign(ring.style, { left: r.left - pad + 'px', top: r.top - pad + 'px', width: r.width + pad * 2 + 'px', height: r.height + pad * 2 + 'px' });
  ring.classList.add('on');
}

function gpMode(on) {
  if (GP.on === on) return;
  GP.on = on;
  document.body.classList.toggle('gamepad', on);
  if (on) gpCurrent();
  gpRing();
}

function gpPress(e) {
  if (!e) return;
  if (e.matches('input.field, textarea.field, select.field')) { e.focus(); return; }
  if (e.matches('.check')) { const box = $('input', e); box.click(); return; }
  e.click();
}

function gpBack() {
  if (bootSkip) return bootSkip();
  if ($('#modal').classList.contains('on')) {
    const cancel = $('#modal-box [data-a="0"], #modal-box [data-a="cancel"]');
    if (cancel) cancel.click(); else if (!$('#jp')) closeModal();
  } else if ($('#drawer').classList.contains('on')) closeDrawer();
  else if (document.activeElement && document.activeElement.matches('input, textarea, select')) document.activeElement.blur();
  else if (state.page !== 'home') { setPage('home'); gpFocus($('.navitem[data-p="home"]')); }
}

function gpPage(step) {
  if (gpScope() === null || $('#modal').classList.contains('on')) return;
  const keys = PAGES.map(p => p[0]);
  const p = keys[(keys.indexOf(state.page) + step + keys.length) % keys.length];
  setPage(p);
  gpFocus($(`.navitem[data-p="${p}"]`));
}

function gpAction(name) {
  const waking = !GP.on;
  gpMode(true);
  if (waking && !bootSkip && GP_REPEAT.has(name)) return;  /* first touch only shows where focus is */
  if (bootSkip && name !== 'up' && name !== 'down' && name !== 'left' && name !== 'right') return bootSkip();
  switch (name) {
    case 'up': case 'down': case 'left': case 'right': return gpMove(name);
    case 'a': return gpPress(gpCurrent());
    case 'b': return gpBack();
    case 'x': { const c = gpCurrent(); const sw = c && (c.matches('.card') ? $('.switch', c) : c.matches('.switch') ? c : null); if (sw) sw.click(); return; }
    case 'lb': return gpPage(-1);
    case 'rb': return gpPage(1);
    case 'start': if (state.page === 'home' && gpScope()) { $('#play').click(); } else { setPage('home'); gpFocus($('#play')); } return;
    case 'view': return api.window('full');
  }
}

/* standard mapping: 0 A, 1 B, 2 X, 3 Y, 4 LB, 5 RB, 8 View, 9 Menu, 12-15 d-pad */
const GP_BUTTONS = { 0: 'a', 1: 'b', 2: 'x', 4: 'lb', 5: 'rb', 8: 'view', 9: 'start', 12: 'up', 13: 'down', 14: 'left', 15: 'right' };
const GP_REPEAT = new Set(['up', 'down', 'left', 'right']);

function gpPoll(now) {
  const pads = navigator.getGamepads ? Array.from(navigator.getGamepads()).filter(Boolean) : [];
  const down = {};
  let scroll = 0;
  pads.forEach(p => {
    p.buttons.forEach((b, i) => { if (b.pressed && GP_BUTTONS[i]) down[GP_BUTTONS[i]] = true; });
    const [lx = 0, ly = 0, , ry = 0] = p.axes;
    if (lx < -0.55) down.left = true; if (lx > 0.55) down.right = true;
    if (ly < -0.55) down.up = true; if (ly > 0.55) down.down = true;
    if (Math.abs(ry) > 0.2) scroll = ry;
  });
  for (const k in down) {
    if (!GP.held[k]) { GP.held[k] = true; GP.next[k] = now + 380; gpAction(k); }
    else if (GP_REPEAT.has(k) && now >= GP.next[k]) { GP.next[k] = now + 105; gpAction(k); }
  }
  for (const k in GP.held) if (!down[k]) delete GP.held[k];
  if (scroll) {
    gpMode(true);
    const box = $('#modal').classList.contains('on') ? null : $('#drawer').classList.contains('on') ? $('#drawer .inner') : $('main');
    if (box) box.scrollTop += scroll * 18;
  }
  if (GP.on) gpRing();
  GP.raf = requestAnimationFrame(gpPoll);
}

function gpStart() {
  const ring = document.createElement('div');
  ring.id = 'gpring';
  document.body.appendChild(ring);
  const hints = document.createElement('div');
  hints.id = 'gphints';
  hints.innerHTML = '<span><b class="ga">A</b>Select</span><span><b class="gb">B</b>Back</span><span><b class="gx">X</b>Toggle mod</span>' +
    '<span><b class="gs">LB</b><b class="gs">RB</b>Pages</span><span><b class="gs">☰</b>Play</span><span><b class="gs">⧉</b>Fullscreen</span>';
  document.body.appendChild(hints);
  GP.raf = requestAnimationFrame(gpPoll);
  window.addEventListener('gamepadconnected', () => toast('Controller connected. Press A to select, B to go back.', 'ok'));
  document.addEventListener('mousemove', e => { if (Math.abs(e.movementX) + Math.abs(e.movementY) > 3) gpMode(false); });
  document.addEventListener('keydown', e => {
    if (e.target.matches && e.target.matches('input, textarea, select')) {
      if (e.key === 'Escape') e.target.blur();
      return;
    }
    const k = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right', Enter: 'a', Backspace: 'b', PageUp: 'lb', PageDown: 'rb', F11: 'view' }[e.key];
    if (!k) return;
    e.preventDefault();
    gpAction(k);
  });
}
