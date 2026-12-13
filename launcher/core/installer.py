"""Install, remove and script-check mods. Every file a mod adds is recorded, so removal is exact."""
import csv
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
import winreg

from . import config, fomod

G = W = Z = None
LAST_COMPILE_ERROR = ''
LAST_COMPILE_FILES = set()   # game-relative .reds paths (lowercase) the last failed compile complained about
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def configure(settings=None):
    """Point the module at the game and data folders from settings."""
    global G, W, Z
    s = settings or config.load()
    G = pathlib.Path(s['game_dir'])
    W = pathlib.Path(s['data_dir'])
    Z = pathlib.Path(s['seven_zip']) if s['seven_zip'] else None
    W.mkdir(parents=True, exist_ok=True)
    if not (W / 'mods.csv').exists():
        (W / 'mods.csv').write_text('group,name,mod_id,file_id\n', encoding='utf-8')
    return s


ROOTS = {'archive', 'bin', 'engine', 'r6', 'red4ext', 'mods'}
LOOSE = {'.archive': 'archive/pc/mod', '.xl': 'archive/pc/mod', '.reds': 'r6/scripts', '.yaml': 'r6/tweaks'}
EXTS = {'.zip', '.7z', '.rar'}
TIMEOUT = 1800
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)   # no console flashes from 7-Zip, scc or tasklist


def downloads_dir():
    key = r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders'
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            v = winreg.QueryValueEx(k, '{374DE290-123F-4565-9164-39C4925E467B}')[0]
        return pathlib.Path(os.path.expandvars(v))
    except OSError:
        return pathlib.Path.home() / 'Downloads'


def load(p):
    return json.loads(p.read_text()) if p.exists() else {}


def save(p, d):
    p.write_text(json.dumps(d, indent=1))


def find_root(t):
    """Directory that lines up with the game root; errors on several variant folders."""
    hits = [d for d in [t, *(p for p in t.rglob('*') if p.is_dir())]
            if any((d / r).is_dir() for r in ROOTS)]
    if not hits:
        return None
    depth = min(len(d.parts) for d in hits)
    top = [d for d in hits if len(d.parts) == depth]
    if len(top) > 1:
        raise ValueError('archive has several variant folders, pick one manually: '
                         + ', '.join(d.name for d in top))
    return top[0]


def plan(t, choices=None):
    """Return [(source, path relative to the game root)] for an extracted archive."""
    cfg = fomod.find(t)
    if cfg:
        if choices is None:
            raise fomod.NeedsOptions('this mod has install options to choose')
        return fomod.plan(cfg.parent.parent, fomod.read(cfg), choices, G)
    if any(p.is_dir() and p.name.lower() == 'fomod' for p in t.rglob('*')):
        raise ValueError('FOMOD folder without a ModuleConfig.xml, install it by hand')
    root = find_root(t)
    if root:
        return [(f, f.relative_to(root)) for f in root.rglob('*') if f.is_file()]
    known = [f for f in t.rglob('*') if f.is_file() and f.suffix.lower() in LOOSE]
    if not known:
        raise ValueError('unrecognised archive layout')
    if len({f.parent for f in known}) > 1:
        raise ValueError('loose files in several folders, pick one manually')
    return [(f, pathlib.PurePath(LOOSE[f.suffix.lower()]) / f.name) for f in known]


def extract(archive):
    """Unpack an archive into a new temp folder under the data dir and return it."""
    t = pathlib.Path(tempfile.mkdtemp(prefix='x', dir=W))
    try:
        if Z:
            subprocess.run([str(Z), 'x', '-y', f'-o{t}', str(archive)], check=True, stdout=subprocess.DEVNULL, creationflags=NO_WINDOW)
        else:
            import zipfile
            with zipfile.ZipFile(archive) as z:
                for n in z.namelist():
                    if not (t / n).resolve().is_relative_to(t.resolve()):
                        raise ValueError(f'unsafe path in archive: {n}')
                z.extractall(t)
    except Exception:
        shutil.rmtree(t, ignore_errors=True)
        raise
    return t


def install(archive, key, choices=None):
    if pathlib.Path(archive).suffix.lower() == '.zip' and not Z:
        return _install_zip(archive, key, choices)
    log = load(W / 'installed.json')
    t = pathlib.Path(tempfile.mkdtemp(prefix='x', dir=W))
    try:
        subprocess.run([str(Z), 'x', '-y', f'-o{t}', str(archive)], check=True, stdout=subprocess.DEVNULL, creationflags=NO_WINDOW)
        items = plan(t, choices)
        groot = G.resolve()
        for _, r in items:
            if not (G / r).resolve().is_relative_to(groot):
                raise ValueError(f'path escapes the game folder: {r}')
        done = []
        others = _owned_by_others(log, key)
        for f, r in items:
            d = G / r
            bk = W / 'backup' / r
            _keep_replaced(key, r, d, others)
            if d.exists() and d.read_bytes() != f.read_bytes():
                pass  # original kept in backup/
                if not bk.exists():
                    bk.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(d, bk)
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, d)
            done.append(str(r))
        log[key] = done
        save(W / 'installed.json', log)
        return done
    finally:
        shutil.rmtree(t, ignore_errors=True)


def _replaced_dir(key):
    return W / 'replaced' / hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]


def _owned_by_others(log, key):
    return {p for k, v in log.items() if k != key for p in v}


def _keep_replaced(key, r, d, others):
    """Before a mod overwrites a file another mod owns, keep that copy so removing this mod puts it back."""
    if str(r) in others and d.exists():
        keep = _replaced_dir(key) / r
        if not keep.exists():
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(d, keep)


def uninstall(key):
    log = load(W / 'installed.json')
    files = log.pop(key, [])
    shared = {p for v in log.values() for p in v}
    kept = _replaced_dir(key)
    for r in files:
        if r in shared:
            if (kept / r).exists():
                shutil.copy2(kept / r, G / r)  # the other mod's copy this one had overwritten
            continue
        d, bk = G / r, W / 'backup' / r
        if bk.exists():
            shutil.copy2(bk, d)
        elif d.exists():
            d.unlink()
            for parent in d.parents:
                if parent == G or any(parent.iterdir()):
                    break
                parent.rmdir()
    shutil.rmtree(kept, ignore_errors=True)
    save(W / 'installed.json', log)
    return len(files)


def _close_dialogs(pid, stop):
    """Close any window the given process opens (scc's error message box) until stop is set."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    WM_CLOSE = 0x0010
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        return True
    cb = proc(each)
    while not stop.wait(0.15):
        user32.EnumWindows(cb, 0)


def compiles():
    """Compile all scripts into a temp cache; the game's own cache is left alone."""
    t = pathlib.Path(tempfile.mkdtemp(prefix='scc', dir=W))
    try:
        shutil.copy2(G / 'r6/cache/final.redscripts', t)
        plugins = [p for p in sorted((G / 'red4ext/plugins').iterdir())
                   if p.is_dir() and any(p.rglob('*.reds'))]
        (t / 'paths.txt').write_text('\n'.join(str(p) for p in plugins) + '\n')
        p = subprocess.Popen([str(G / 'engine/tools/scc.exe'), '-compile', str(G / 'r6/scripts'),
                              '-customCacheDir', str(t), '-compilePathsFile', str(t / 'paths.txt')],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace',
                             creationflags=NO_WINDOW)
        # scc shows a "Compilation error" box on failure and waits for OK; close it so checks never hang.
        stop = threading.Event()
        threading.Thread(target=_close_dialogs, args=(p.pid, stop), daemon=True).start()
        try:
            out, err = p.communicate(timeout=300)
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
        finally:
            stop.set()
        r = subprocess.CompletedProcess(p.args, p.returncode, out, err)
        global LAST_COMPILE_ERROR, LAST_COMPILE_FILES
        LAST_COMPILE_FILES = set()
        if r.returncode:
            text = r.stdout + r.stderr
            log = G / 'r6/logs/redscript_rCURRENT.log'
            if log.exists():
                text += log.read_text(encoding='utf-8', errors='replace')
            names = re.findall(r'^- (.+)$', text, re.M)
            LAST_COMPILE_ERROR = ', '.join(dict.fromkeys(names)) or 'see r6\\logs'
            if (r.returncode & 0xFFFFFFFF) >= 0xC0000000 or 'overflowed its stack' in text:
                LAST_COMPILE_ERROR = 'the script compiler crashed'
            groot = str(G.resolve()).lower().rstrip('\\') + '\\'
            for p in re.findall(r'\[ERROR[^\]]*\][^\n]*?At (.+?\.reds):\d+', text):
                p = p.strip().replace('/', '\\').lower()
                LAST_COMPILE_FILES.add(p[len(groot):] if p.startswith(groot) else p)
        return r.returncode == 0
    finally:
        shutil.rmtree(t, ignore_errors=True)


def blame(keys):
    """Which of these installed mods own a file the last failed compile complained about."""
    log = load(W / 'installed.json')
    return [k for k in keys if any(f.lower() in LAST_COMPILE_FILES for f in log.get(k, []))]


def archives(d):
    return {p: p.stat().st_mtime for p in d.iterdir() if p.is_file() and p.suffix.lower() in EXTS}


def wait_for_download(dl, before, mod_id, started):
    """Next new finished archive in Downloads for this mod, or None on timeout."""
    tag = re.compile(rf'-{mod_id}-')
    while time.time() - started < TIMEOUT:
        for p, m in archives(dl).items():
            if p in before and before[p] == m:
                continue
            if re.search(r'-\d{3,6}-', p.name) and not tag.search(p.name):
                continue    # a download for some other mod
            s = p.stat().st_size
            time.sleep(2)
            if p.exists() and p.stat().st_size == s and s > 0:
                return p
        time.sleep(2)
    return None


def rows():
    with open(W / 'mods.csv', newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def status_of(st, r):
    return st.get(r['file_id'], 'pending')


def game_running():
    r = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq Cyberpunk2077.exe', '/NH'],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    return 'cyberpunk2077.exe' in r.stdout.lower()


def _install_zip(archive, key, choices=None):
    """Fallback for .zip files when 7-Zip is missing."""
    import zipfile
    log = load(W / 'installed.json')
    t = pathlib.Path(tempfile.mkdtemp(prefix='x', dir=W))
    try:
        with zipfile.ZipFile(archive) as z:
            for n in z.namelist():
                if not (t / n).resolve().is_relative_to(t.resolve()):
                    raise ValueError(f'unsafe path in archive: {n}')
            z.extractall(t)
        items = plan(t, choices)
        done = []
        for f, r in items:
            if not (G / r).resolve().is_relative_to(G.resolve()):
                raise ValueError(f'path escapes the game folder: {r}')
        others = _owned_by_others(log, key)
        for f, r in items:
            d, bk = G / r, W / 'backup' / r
            _keep_replaced(key, r, d, others)
            if d.exists() and d.read_bytes() != f.read_bytes() and not bk.exists():
                bk.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(d, bk)
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, d)
            done.append(str(r))
        log[key] = done
        save(W / 'installed.json', log)
        return done
    finally:
        shutil.rmtree(t, ignore_errors=True)
