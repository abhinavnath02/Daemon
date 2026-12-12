"""Daemon: one window to play, manage, install and repair Cyberpunk 2077 mods."""
import json
import os
import pathlib
import queue
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

import webview
from webview.platforms import edgechromium

from . import __version__
from .core import atelier, backgrounds, config, fomod, installer as cp, manager, nexusqueue as nq, profiles, saves

UI = pathlib.Path(getattr(sys, '_MEIPASS', pathlib.Path(__file__).parent)) / ('launcher/ui' if hasattr(sys, '_MEIPASS') else 'ui')
STEAM_ID = '1091500'
dl_events = queue.Queue()
dl_progress = {'got': 0, 'total': 0}


# ---- silent downloads from the Nexus window -------------------------------------------
def _download_starting(self, sender, args):
    stage = cp.W / 'incoming'
    stage.mkdir(exist_ok=True)
    target = stage / os.path.basename(str(args.ResultFilePath))
    if target.exists():
        target.unlink()
    args.ResultFilePath = str(target)
    args.Handled = True
    op = args.DownloadOperation
    dl_progress.update(got=0, total=0)

    def changed(s, e):
        state = str(op.State)
        if state == 'Completed':
            dl_events.put(('done', target))
        elif state == 'Interrupted':
            dl_events.put(('failed', str(op.InterruptReason)))

    def received(s, e):
        try:
            dl_progress['got'], dl_progress['total'] = int(op.BytesReceived), int(op.TotalBytesToReceive or 0)
        except Exception:
            pass

    op.StateChanged += changed
    op.BytesReceivedChanged += received
    dl_events.put(('started', target.name))


edgechromium.EdgeChrome.on_download_starting = _download_starting

BAR = r'''(function (title, detail, colour) {
  var b = document.getElementById('daemon-bar');
  if (!b) { b = document.createElement('div'); b.id = 'daemon-bar'; document.documentElement.appendChild(b); }
  b.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:2147483647;background:#07080c;color:#e9ecf5;' +
    'font:14px "Segoe UI",sans-serif;padding:11px 18px;border-top:2px solid ' + colour + ';box-shadow:0 -6px 24px rgba(0,0,0,.6)';
  b.textContent = '';
  var t = document.createElement('b'); t.textContent = title + '   '; t.style.color = colour;
  var d = document.createElement('span'); d.textContent = detail;
  b.appendChild(t); b.appendChild(d);
})(%s, %s, %s);'''
POINT = r'''(function () {
  var tries = 0, timer = setInterval(function () {
    var btn = Array.prototype.find.call(document.querySelectorAll('button, a'), function (e) {
      return /slow download/i.test(e.textContent || '');
    });
    if (btn) { clearInterval(timer); btn.scrollIntoView({block: 'center'});
      btn.style.outline = '4px solid #f5e71b'; btn.style.boxShadow = '0 0 30px #f5e71b'; }
    else if (++tries > 40) { clearInterval(timer); }
  }, 250);
})();'''


class Runner:
    """Walks the queue: one Nexus page per file, you click Slow download, the rest is automatic."""

    def __init__(self, app):
        self._app = app
        self.thread = None
        self.stop_flag = self.skip_flag = False
        self.current, self.phase, self.log = None, '', []
        self.bar = ('', '', '#f5e71b')

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def say(self, text):
        self.log = (self.log + [time.strftime('%H:%M  ') + text])[-200:]

    def show_bar(self, title, detail, colour='#f5e71b'):
        self.bar = (title, detail, colour)
        try:
            self._app.nexus.evaluate_js(BAR % tuple(json.dumps(x) for x in self.bar))
        except Exception:
            pass

    def on_loaded(self):
        if self.running:
            self.show_bar(*self.bar)
            if 'nexusmods.com' in (self._app.nexus.get_current_url() or ''):
                self._app.nexus.evaluate_js(POINT)

    def start(self):
        if self.running:
            return 'Already running.'
        if cp.game_running():
            return 'Close Cyberpunk first: its mod files are in use.'
        if not any(q['status'] == 'pending' for q in nq.queue_view()):
            return 'Nothing queued.'
        self.stop_flag = self.skip_flag = False
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        return ''

    def wait(self):
        end = time.time() + cp.TIMEOUT
        while time.time() < end:
            if self.stop_flag:
                return 'stop', None
            if self.skip_flag:
                self.skip_flag = False
                return 'skip', None
            try:
                return dl_events.get(timeout=0.5)
            except queue.Empty:
                pass
        return 'timeout', None

    def run(self):
        a = self._app
        a.place_nexus()
        a.nexus.show()
        st = cp.load(cp.W / 'state.json')
        meta = nq.load_meta()
        tried, scripts, installed = set(), [], 0
        self.say('Install started.')
        while not self.stop_flag:
            pending = [r for r in cp.rows() if cp.status_of(st, r) == 'pending' and r['file_id'] not in tried]
            if not pending:
                break
            r = pending[0]
            fid, mid, name = r['file_id'], r['mod_id'], r['name']
            tried.add(fid)
            self.current, self.phase = fid, 'Waiting for your click'
            while not dl_events.empty():
                dl_events.get_nowait()
            head = f'{name}  ({len(pending)} left)'
            self.bar = (head, 'Click the highlighted Slow download button. First time only: sign in to Nexus.', '#f5e71b')
            a.nexus.set_title(f'Nexus  ·  {name}')
            a.nexus.load_url(f'https://www.nexusmods.com/cyberpunk2077/mods/{mid}?tab=files&file_id={fid}')
            result = None
            while result is None:
                kind, value = self.wait()
                if kind == 'started':
                    self.phase = 'Downloading'
                    self.show_bar(head, f'Downloading {value} ...', '#20e3f5')
                elif kind == 'done':
                    result = value
                elif kind == 'failed':
                    self.phase = 'Waiting for your click'
                    self.show_bar(head, f'Download failed ({value}). Click Slow download again.', '#ff3d6e')
                else:
                    result = kind
            if result == 'stop':
                self.say(f'Stopped before {name}.')
                break
            if result in ('skip', 'timeout'):
                st[fid] = 'skipped'
                cp.save(cp.W / 'state.json', st)
                nq.set_msg(fid, 'Skipped.' if result == 'skip' else 'No download within 30 minutes.')
                self.say(f'Skipped {name}.')
                continue
            self.phase = 'Installing'
            self.show_bar(head, 'Installing ...', '#38e8a0')
            (cp.W / 'nexus').mkdir(exist_ok=True)
            dest = cp.W / 'nexus' / result.name
            shutil.move(result, dest)
            old = (meta.get(fid) or {}).get('replaces')
            try:
                if old:
                    cp.uninstall(old)
                files = cp.install(dest, name)
            except fomod.NeedsOptions:
                st[fid] = 'options'
                cp.save(cp.W / 'state.json', st)
                nq.set_msg(fid, 'This mod has install options. Click Choose options to pick them.', archive=dest.name)
                self.say(f'{name} has install options to choose.')
                continue
            except Exception as e:
                st[fid] = 'manual'
                cp.save(cp.W / 'state.json', st)
                nq.set_msg(fid, f'Needs a manual pick: {e}. The archive is kept in nexus\\{dest.name}.')
                self.say(f'{name} needs a manual install.')
                continue
            st[fid] = 'installed'
            cp.save(cp.W / 'state.json', st)
            mm = manager.load()
            if name in mm:
                mm[name].update(mod_id=int(mid), file_id=int(fid), update='', installed=time.strftime('%Y-%m-%d'))
                v = (meta.get(fid) or {}).get('version')
                if v:
                    mm[name]['version'] = v
                manager.save(mm)
            nq.set_msg(fid, f'Installed {len(files)} files.')
            installed += 1
            if any(f.lower().endswith('.reds') for f in files):
                scripts.append((fid, name))
            self.say(f'Installed {name}.')
        self.current = None
        a.nexus.hide()
        if scripts:
            self.phase = 'Checking scripts'
            self.say('Checking that all scripts compile...')
            if cp.compiles():
                self.say('Scripts compile.')
            else:
                # Remove only the new mods the compiler names; guess newest-first only if it names none we own.
                blamed = set(cp.blame([n for _, n in scripts]))
                if blamed:
                    suspects = [s for s in scripts if s[1] in blamed]
                    why = cp.LAST_COMPILE_ERROR
                elif cp.LAST_COMPILE_FILES:
                    suspects = []
                    self.say(f'Scripts fail in mods that were already installed ({cp.LAST_COMPILE_ERROR}). '
                             'Nothing new was removed; see Health.')
                else:
                    self.say(f'The script check failed without naming a mod ({cp.LAST_COMPILE_ERROR}). '
                             'Testing the new mods one at a time...')
                    suspects, why = self._isolate(scripts), cp.LAST_COMPILE_ERROR
                for fid, name in suspects:
                    cp.uninstall(name)
                    st[fid] = 'rejected'
                    cp.save(cp.W / 'state.json', st)
                    nq.set_msg(fid, f'Removed: its scripts do not compile with this game version or your other mods ({why}).')
                    self.say(f'Removed {name}: its scripts do not compile.')
                    installed -= 1
                if suspects and not cp.compiles():
                    self.say(f'Scripts still fail ({cp.LAST_COMPILE_ERROR}); see Health.')
        self.phase = ''
        self.say(f'Install finished: {installed} installed.')
        a.status_cache.pop('scripts', None)


    def _isolate(self, scripts):
        """Switch the new script mods off, then back on in install order; return the ones that break compiling."""
        names = [n for _, n in scripts if n in manager.load()]
        for n in names:
            manager.set_enabled(n, False)
        if not cp.compiles():
            for n in names:
                manager.set_enabled(n, True)
            self.say('Scripts fail even without the new mods; nothing new was removed. See Health.')
            return []
        bad = []
        for fid, name in scripts:
            if name not in names:
                continue
            manager.set_enabled(name, True)
            if not cp.compiles():
                bad.append((fid, name))
                self.say(f'{name} breaks the script check ({cp.LAST_COMPILE_ERROR}).')
                manager.set_enabled(name, False)  # keep it out while the rest are tested
        for _, name in bad:
            manager.set_enabled(name, True)  # back in place so the caller's uninstall removes it cleanly
        return bad


class Api:
    """Everything the page can ask for. Names starting with _ are hidden from the page."""

    def __init__(self, app):
        self._app = app
        self._game = (False, 0)
        self._jobs = {}

    # ---- general --------------------------------------------------------------------
    def _game_running(self):
        if time.time() - self._game[1] > 4:
            self._game = (cp.game_running(), time.time())
        return self._game[0]

    def boot(self):
        s = self._app.settings
        return {'version': __version__, 'settings': s, 'problems': config.ready(s), 'first_run': not config.SETTINGS.exists()}

    def window(self, action):
        w = self._app.main
        if action == 'max':
            self._app.maximized = not getattr(self._app, 'maximized', False)
            (w.maximize if self._app.maximized else w.restore)()
        elif action == 'min':
            w.minimize()
        elif action == 'full':
            w.toggle_fullscreen()
        elif action == 'close':
            self._app.quit()

    def open(self, what):
        targets = {'game': cp.G, 'data': cp.W, 'saves': saves.save_dir(), 'archives': cp.W / 'nexus',
                   'logs': cp.G / 'red4ext' / 'logs'}
        p = targets.get(what)
        if p and pathlib.Path(p).exists():
            os.startfile(p)
        elif str(what).startswith('https://'):
            webbrowser.open(what)

    def job(self, name):
        """Progress of a background job started by another call."""
        return self._jobs.get(name, {'running': False})

    def _start_job(self, name, fn):
        if self._jobs.get(name, {}).get('running'):
            return False
        self._jobs[name] = {'running': True, 'done': 0, 'total': 0, 'text': '', 'result': None}

        def run():
            try:
                self._jobs[name]['result'] = fn(self._jobs[name])
            except manager.GameRunning as e:
                self._jobs[name]['result'] = {'error': str(e)}
            except Exception as e:
                self._jobs[name]['result'] = {'error': f'{type(e).__name__}: {e}'}
            self._jobs[name]['running'] = False
            self._app.status_cache.clear()
        threading.Thread(target=run, daemon=True).start()
        return True

    # ---- home -----------------------------------------------------------------------
    def home(self):
        c = self._app.status_cache
        m = manager.load()
        on = [e for e in m.values() if e.get('enabled', True)]
        if 'scripts' not in c and not c.get('scripts_checking'):
            c['scripts_checking'] = True

            def check():
                c['scripts'] = cp.compiles() if cp.G and (cp.G / 'engine/tools/scc.exe').exists() else None
                c['scripts_error'] = cp.LAST_COMPILE_ERROR
                c['scripts_checking'] = False
            threading.Thread(target=check, daemon=True).start()
        prof = next((p['name'] for p in profiles.listing() if p['active']), 'Custom')
        hist = cp.load(cp.W / 'launches.json').get('history', [])
        backups = saves.listing()['backups']
        upd = sum(1 for e in m.values() if e.get('update'))
        return {
            'game_running': self._game_running(),
            'mods_on': len(on), 'mods_total': len(m),
            'frameworks_on': sum(1 for e in on if e.get('group') == 'Framework'),
            'profile': prof,
            'scripts': c.get('scripts'), 'scripts_checking': c.get('scripts_checking', False),
            'scripts_error': c.get('scripts_error', ''),
            'atelier': atelier.active() if atelier.installed() else None,
            'last_launch': hist[-1]['when'] if hist else '',
            'last_backup': backups[0]['when'] if backups else '',
            'updates': upd,
            'queued': sum(1 for q in nq.queue_view() if q['status'] == 'pending'),
            'problems': config.ready(self._app.settings),
            'data_dir': str(cp.W),
        }

    def play(self):
        if self._game_running():
            return 'Cyberpunk is already running.'
        saves.record_launch()
        steam_exe = cp.G / 'bin' / 'x64' / 'Cyberpunk2077.exe'
        if 'steamapps' in str(cp.G).lower():
            os.startfile(f'steam://rungameid/{STEAM_ID}')
        else:
            subprocess.Popen([str(steam_exe)], cwd=str(steam_exe.parent), creationflags=cp.NO_WINDOW)
        if self._app.settings.get('close_on_play'):
            threading.Timer(4, self._app.quit).start()
            return 'closing'
        return ''

    # ---- library --------------------------------------------------------------------
    def library(self):
        m = manager.load()
        clashes = manager.conflicts(m)
        pics = cp.load(cp.W / 'pictures.json')
        out = []
        for k, e in m.items():
            mid = str(e.get('mod_id') or '')
            out.append({'key': k, 'name': e['name'], 'group': e.get('group', ''), 'on': e.get('enabled', True),
                        'files': len(e.get('files', [])), 'version': e.get('version', ''), 'mod_id': mid,
                        'update': e.get('update', ''), 'conflicts': [m[x]['name'] for x in clashes.get(k, []) if x in m],
                        'framework': e.get('group') == 'Framework', 'pic': pics.get(mid, ''),
                        'installed': e.get('installed', '')})
        self._app.fetch_pictures([x['mod_id'] for x in out if x['mod_id'] and x['mod_id'] not in pics])
        return out

    def set_enabled(self, keys, on):
        def fn(job):
            job['total'] = len(keys)
            names = manager.load()
            for i, k in enumerate(keys):
                job['done'], job['text'] = i, names[k]['name']
                manager.set_enabled(k, bool(on))
            job['done'] = len(keys)
            return {'ok': True}
        return self._start_job('toggle', fn)

    def remove(self, keys):
        def fn(job):
            job['total'] = len(keys)
            for i, k in enumerate(keys):
                job['done'] = i
                manager.remove(k)
            return {'ok': True}
        return self._start_job('toggle', fn)

    def install_archives(self):
        paths = self._app.main.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                                  file_types=('Mod archives (*.zip;*.7z;*.rar)',))
        if not paths:
            return False

        def fn(job):
            job['total'], notes, choose = len(paths), [], []
            for i, p in enumerate(paths):
                job['done'], job['text'] = i, pathlib.Path(p).name
                try:
                    info = manager.identify(pathlib.Path(p).name)
                except OSError:
                    info = None
                try:
                    key, ok, msg = manager.install_file(p, info)
                except fomod.NeedsOptions:
                    choose.append(p)
                    continue
                notes.append(f'{key}: {msg}')
            return {'notes': notes, 'options': choose}
        return self._start_job('toggle', fn)

    # ---- profiles -------------------------------------------------------------------
    def profiles(self):
        return profiles.listing()

    def save_profile(self, name):
        return profiles.save_current(name)

    def delete_profile(self, name):
        profiles.delete(name)

    def apply_profile(self, name):
        def fn(job):
            def progress(done, total, text):
                job.update(done=done, total=total, text=text)
            return profiles.apply(name, progress)
        return self._start_job('profile', fn)

    # ---- get mods -------------------------------------------------------------------
    def queue(self):
        r = self._app.runner
        q = nq.queue_view()
        for item in q:
            if item['fid'] == r.current:
                item['status'], item['phase'] = 'active', r.phase
                if r.phase == 'Downloading' and dl_progress['total']:
                    item['phase'] += f' {100 * dl_progress["got"] // dl_progress["total"]}%'
        return {'queue': q, 'running': r.running, 'log': r.log[-80:], 'phase': r.phase if r.running else '',
                'game': self._game_running()}

    def add_links(self, text, group, reqs, optional):
        return nq.add(text, group, bool(reqs), bool(optional))

    def open_list(self):
        paths = self._app.main.create_file_dialog(webview.FileDialog.OPEN,
                                                  file_types=('Mod lists (*.txt;*.csv;*.md;*.html;*.htm)', 'All files (*.*)'))
        return pathlib.Path(paths[0]).read_text(encoding='utf-8', errors='replace') if paths else None

    def queue_start(self):
        return self._app.runner.start()

    def queue_stop(self):
        self._app.runner.stop_flag = True

    def queue_skip(self):
        self._app.runner.skip_flag = True

    def queue_retry(self, fid=None):
        if fid:
            nq.retry(fid)
        else:
            for q in nq.queue_view():
                if q['status'] in ('skipped', 'rejected'):
                    nq.retry(q['fid'])

    # ---- install options (FOMOD) ------------------------------------------------------
    def _options_close(self):
        o, self._opts = getattr(self, '_opts', None), None
        if o:
            shutil.rmtree(o['dir'], ignore_errors=True)

    def options_open(self, fid=None, path=None):
        """Unpack a mod with install options and return its pages; fid for a queued file, path for any archive."""
        self._options_close()
        name, info = '', {}
        if fid:
            row = next((q for q in nq.queue_view() if q['fid'] == fid), None)
            arch = (nq.load_meta().get(fid) or {}).get('archive')
            if not row or not arch or not (cp.W / 'nexus' / arch).exists():
                return {'error': 'The downloaded archive is gone. Try again to download it.'}
            path, name = cp.W / 'nexus' / arch, row['name']
            info = {'name': name, 'mod_id': int(row['mid']), 'file_id': int(fid)}
        else:
            path = pathlib.Path(path)
            try:
                info = manager.identify(path.name) or {}
            except OSError:
                info = {}
        t = cp.extract(path)
        cfg = fomod.find(t)
        if not cfg:
            shutil.rmtree(t, ignore_errors=True)
            return {'error': 'No install options found in this archive.'}
        try:
            mod = fomod.read(cfg)
        except Exception as e:
            shutil.rmtree(t, ignore_errors=True)
            return {'error': f'Could not read the install options: {e}'}
        self._opts = {'dir': t, 'base': cfg.parent.parent, 'mod': mod, 'path': str(path), 'fid': fid, 'info': info}
        v = self.options_view({})
        v['title'] = mod['name'] or info.get('name') or name or path.stem
        v['image'] = fomod.image_data(cfg.parent.parent, mod['image'])
        return v

    def options_view(self, choices):
        o = self._opts
        if not o:
            return {'error': 'Nothing open.'}
        v = fomod.view(o['mod'], {k: [int(i) for i in vals] for k, vals in (choices or {}).items()},
                       body=self._app.settings.get('body', ''), game_dir=cp.G)
        imgs = o.setdefault('imgs', {})
        for page in v['pages']:
            for g in page['groups']:
                for opt in g['options']:
                    if opt['image'] not in imgs:
                        imgs[opt['image']] = fomod.image_data(o['base'], opt['image'])
                    opt['image'] = imgs[opt['image']]
        return v

    def options_install(self, choices):
        o = self._opts
        if not o:
            return False
        ch = self.options_view(choices)['choices']

        def fn(job):
            job['text'] = pathlib.Path(o['path']).name
            try:
                key, ok, msg = manager.install_file(o['path'], o['info'], ch)
            finally:
                self._options_close()
            if o['fid']:
                st = cp.load(cp.W / 'state.json')
                st[o['fid']] = 'installed' if ok else 'rejected'
                cp.save(cp.W / 'state.json', st)
                nq.set_msg(o['fid'], msg[0].upper() + msg[1:] + '.')
            return {'notes': [f'{key}: {msg}']}
        return self._start_job('toggle', fn)

    def options_cancel(self):
        self._options_close()

    def queue_drop(self, fid):
        if self._app.runner.current == fid:
            return 'That one is in progress. Skip it first.'
        return '' if nq.drop(fid) else 'Installed mods are removed from the Library.'

    def queue_clear(self):
        nq.clear_finished()

    # ---- updates --------------------------------------------------------------------
    def check_updates(self):
        def fn(job):
            lines = []
            manager.check_updates(lambda t: (lines.append(t), job.update(text=t)))
            return {'notes': lines}
        return self._start_job('updates', fn)

    def queue_updates(self, keys=None):
        m = manager.load()
        keys = keys or [k for k, e in m.items() if e.get('update') == 'available' and e.get('mod_id')]
        return nq.queue_updates([(k, m[k]) for k in keys if k in m])

    # ---- health & saves --------------------------------------------------------------
    def health(self):
        c = self._app.status_cache
        return {'log': manager.health() if cp.G and cp.G.exists() else ['Game folder not set.'],
                'problems': config.ready(self._app.settings),
                'scripts': c.get('scripts'), 'scripts_error': c.get('scripts_error', ''),
                'atelier': atelier.active() if atelier.installed() else None,
                'changes': saves.changes_since_launch(),
                'conflicts': sum(1 for _ in manager.conflicts(manager.load()))}

    def recheck_scripts(self):
        self._app.status_cache.pop('scripts', None)
        self._app.status_cache['scripts_checking'] = False
        return self.home()

    def atelier(self, on):
        def fn(job):
            return {'notes': [atelier.apply() if on else atelier.undo()]}
        return self._start_job('atelier', fn)

    def saves(self):
        return saves.listing()

    def backup_saves(self):
        return self._start_job('saves', lambda job: {'notes': [saves.backup() or 'Saves backed up.']})

    def restore_saves(self, name):
        return self._start_job('saves', lambda job: {'notes': [saves.restore(name) or f'Restored {name}.']})

    # ---- backgrounds ----------------------------------------------------------------
    def backgrounds(self):
        return backgrounds.listing(self._app.settings.get('background', 'official'))

    def background(self, name):
        return backgrounds.data_url(name)

    # ---- settings -------------------------------------------------------------------
    def settings(self):
        return self._app.settings

    def set_setting(self, key, value):
        if key not in config.DEFAULTS:
            return 'Unknown setting.'
        s = self._app.settings
        s[key] = value
        config.save(s)
        if key in ('game_dir', 'data_dir', 'seven_zip'):
            cp.configure(s)
            self._app.status_cache.clear()
        return ''

    def browse(self, key):
        if key == 'seven_zip':
            r = self._app.main.create_file_dialog(webview.FileDialog.OPEN, file_types=('7z.exe (7z.exe)',))
        else:
            r = self._app.main.create_file_dialog(webview.FileDialog.FOLDER)
        if r:
            self.set_setting(key, r[0])
            return r[0]
        return None

    def finish_setup(self):
        config.save(self._app.settings)
        cp.configure(self._app.settings)
        return config.ready(self._app.settings)


class App:
    def __init__(self):
        self.settings = config.load()
        cp.configure(self.settings)
        self.status_cache = {}
        self._pic_lock = threading.Lock()
        self.api = Api(self)
        self.runner = Runner(self)
        self.main = webview.create_window('Daemon', url=str(UI / 'index.html'), js_api=self.api,
                                          width=1280, height=800, min_size=(1040, 660), frameless=True,
                                          easy_drag=False, background_color='#07080c')
        self.nexus = webview.create_window('Nexus', html='<body style="background:#07080c"></body>',
                                           width=1100, height=860, hidden=True, background_color='#07080c')
        self.nexus.events.loaded += self.runner.on_loaded
        self.nexus.events.closing += self._nexus_closing

    def _nexus_closing(self):
        self.runner.stop_flag = True
        threading.Thread(target=self.nexus.hide, daemon=True).start()
        return False

    def place_nexus(self):
        try:
            s = webview.screens[0]
            self.nexus.resize(min(1150, s.width - 80), s.height - 90)
            self.nexus.move(max(0, s.width - min(1150, s.width - 80) - 20), 20)
        except Exception:
            pass

    def fetch_pictures(self, mod_ids):
        if not mod_ids or not self._pic_lock.acquire(blocking=False):
            return

        def run():
            try:
                pics = cp.load(cp.W / 'pictures.json')
                for mid in dict.fromkeys(mod_ids):
                    try:
                        url = nq.lookup(mid)['mod'].get('pictureUrl') or ''
                    except Exception:
                        url = ''
                    pics[mid] = url.replace('/images/', '/images/thumbnails/', 1) if url else ''
                    cp.save(cp.W / 'pictures.json', pics)
            finally:
                self._pic_lock.release()
        threading.Thread(target=run, daemon=True).start()

    def quit(self):
        self.runner.stop_flag = True
        os._exit(0)


def main():
    webview.settings['ALLOW_DOWNLOADS'] = True
    webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = False
    profile = config.APP_DIR / 'webview'
    profile.mkdir(parents=True, exist_ok=True)
    App()
    webview.start(gui='edgechromium', private_mode=False, storage_path=str(profile))
