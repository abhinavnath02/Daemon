"""Mod library: tracks mods, toggles them, finds conflicts, checks updates and reads game logs."""
import csv
import datetime
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import urllib.request

from . import installer as cp

GAME_ID = '3333'
GQL = 'https://api.nexusmods.com/v2/graphql'
FILE_Q = 'query($m:ID!,$g:ID!){modFiles(modId:$m,gameId:$g){fileId name version category uri}}'
# Paths that say nothing about a real conflict when two mods both ship them.
NOISE = {'.txt', '.md', '.png', '.jpg', '.jpeg', '.pdf', '.url'}
# archive name -> (display name, Nexus id, GitHub repo, version)
FRAMEWORKS = {
    'red4ext-1.31.0.zip': ('RED4ext', 2380, 'WopsS/RED4ext', '1.31.0'),
    'ArchiveXL-1.28.6.zip': ('ArchiveXL', 4198, 'psiberx/cp2077-archive-xl', '1.28.6'),
    'TweakXL-1.12.0.zip': ('TweakXL', 4197, 'psiberx/cp2077-tweak-xl', '1.12.0'),
    'Codeware-1.21.2.zip': ('Codeware', 7780, 'psiberx/cp2077-codeware', '1.21.2'),
    'cet_1_38_1.zip': ('Cyber Engine Tweaks', 107, 'maximegmd/CyberEngineTweaks', '1.38.1'),
    'redscript-v0.5.32-windows.zip': ('redscript', 1511, 'jac3km4/redscript', '0.5.32'),
    'mod_settings_v0.2.28.zip': ('Mod Settings', 4885, 'jackhumbert/mod_settings', '0.2.28'),
    'input_loader_v0.2.6.zip': ('Input Loader', 4575, 'jackhumbert/cyberpunk2077-input-loader', '0.2.6'),
    'RedFileSystem-0.16.0.zip': ('RedFileSystem', 0, 'rayshader/cp2077-red-filesystem', '0.16.0'),
}


class GameRunning(Exception):
    pass


def manifest_path():
    return cp.W / 'manager.json'


def load():
    """Current mods keyed by install name, merging the installer's records."""
    m = cp.load(manifest_path())
    log = cp.load(cp.W / 'installed.json')
    csv_rows = {}
    if (cp.W / 'mods.csv').exists():
        with open(cp.W / 'mods.csv', newline='', encoding='utf-8') as f:
            csv_rows = {r['name']: r for r in csv.DictReader(f)}
    for key, files in log.items():
        e = m.setdefault(key, {'enabled': True})
        e['files'] = files
        if key in FRAMEWORKS:
            name, mid, repo, ver = FRAMEWORKS[key]
            e.update(name=name, group='Framework', mod_id=mid, repo=repo, version=e.get('version', ver))
        elif key in csv_rows:
            r = csv_rows[key]
            e.update(name=key, group=r['group'], mod_id=int(r['mod_id']), file_id=int(r['file_id']))
        e.setdefault('name', key)
        e.setdefault('group', 'Manual')
    for key in list(m):
        if key not in log and m[key].get('enabled', True):
            del m[key]
    return m


def save(m):
    cp.save(manifest_path(), m)


def game_running():
    r = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq Cyberpunk2077.exe', '/NH'],
                       capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return 'cyberpunk2077.exe' in r.stdout.lower()


def require_stopped():
    if game_running():
        raise GameRunning('Close Cyberpunk first: its mod files are in use.')


def slug(key):
    return re.sub(r'[^\w.-]+', '_', key)


def _prune(path):
    for parent in path.parents:
        if parent == cp.G or any(parent.iterdir()):
            break
        parent.rmdir()


def set_enabled(key, on):
    """Move a mod's files between the game folder and disabled/, restoring what it replaced."""
    require_stopped()
    m = load()
    e = m[key]
    if e.get('enabled', True) == on:
        return
    store = cp.W / 'disabled' / slug(key)
    others = {p for k, v in m.items() if k != key and v.get('enabled', True) for p in v['files']}
    moved = []
    try:
        for r in e['files']:
            live, parked, bk = cp.G / r, store / r, cp.W / 'backup' / r
            if on:
                if not parked.exists():
                    continue
                live.parent.mkdir(parents=True, exist_ok=True)
                os.replace(parked, live)
                moved.append((live, parked))
            elif r not in others and live.exists():
                parked.parent.mkdir(parents=True, exist_ok=True)
                os.replace(live, parked)
                moved.append((parked, live))
                if bk.exists():
                    shutil.copy2(bk, live)
                else:
                    _prune(live)
    except OSError:
        for done, origin in reversed(moved):
            origin.parent.mkdir(parents=True, exist_ok=True)
            os.replace(done, origin)
        raise
    if on and store.exists():
        shutil.rmtree(store)
    e['enabled'] = on
    save(m)


def remove(key):
    require_stopped()
    m = load()
    if not m[key].get('enabled', True):
        set_enabled(key, True)
    fid = str(m[key].get('file_id', ''))
    cp.uninstall(key)
    m.pop(key, None)
    save(m)
    st = cp.load(cp.W / 'state.json')
    st.pop(fid, None)
    cp.save(cp.W / 'state.json', st)


def conflicts(m):
    """{key: sorted other mods shipping a same meaningful file}, enabled mods only."""
    owners = {}
    for k, e in m.items():
        if not e.get('enabled', True):
            continue
        for r in e['files']:
            if pathlib.PurePath(r).suffix.lower() not in NOISE:
                owners.setdefault(r.lower(), []).append(k)
    out = {}
    for ks in owners.values():
        if len(ks) > 1:
            for k in ks:
                out.setdefault(k, set()).update(x for x in ks if x != k)
    return {k: sorted(v) for k, v in out.items()}


def parse_name(filename):
    """(name, mod id, version) from either Nexus download naming style, else None."""
    stem = pathlib.Path(filename).stem
    new = re.match(r'^(.+?) (\d+) (\S+) \d{4}-\d\d-\d\dT\S+ \S+$', stem)
    if new:
        return new[1], int(new[2]), new[3]
    old = re.match(r'^(.+?)-(\d+)-([\d-]*\d)-+\d{9,}$', stem)
    if old:
        return old[1], int(old[2]), old[3].strip('-').replace('-', '.')
    return None


def _post(query, variables):
    body = json.dumps({'query': query, 'variables': variables}).encode()
    req = urllib.request.Request(GQL, body, {'Content-Type': 'application/json', 'User-Agent': 'cp77-modmanager/1.0'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def mod_files(mod_id):
    return _post(FILE_Q, {'m': str(mod_id), 'g': GAME_ID})['data']['modFiles'] or []


def _norm(s):
    return re.sub(r'[^a-z0-9]', '', s.lower())


def identify(filename, files=None):
    """Match a download to a Cyberpunk Nexus file, so other games' mods are never installed."""
    parsed = parse_name(filename)
    if not parsed:
        return None
    name, mod_id, version = parsed
    files = mod_files(mod_id) if files is None else files
    for f in files:
        if f['uri'] == filename or (_norm(f['name']) == _norm(name) and _norm(f['version']) == _norm(version)):
            return {'name': f['name'], 'mod_id': mod_id, 'file_id': f['fileId'], 'version': f['version']}
    return None


def install_file(path, info=None, choices=None):
    """Install an archive with the script compile gate; returns (key, ok, message)."""
    require_stopped()
    path = pathlib.Path(path)
    info = info or {}
    key = info.get('name') or path.stem
    dest = cp.W / 'nexus' / path.name
    dest.parent.mkdir(exist_ok=True)
    if path.resolve() != dest.resolve():
        shutil.copy2(path, dest)
    files = cp.install(dest, key, choices)
    if any(f.lower().endswith('.reds') for f in files) and not cp.compiles():
        cp.uninstall(key)
        return key, False, 'rejected: it breaks script compilation on this game version'
    m = load()
    e = m[key]
    e.update({k: info[k] for k in ('mod_id', 'file_id', 'version') if k in info})
    e['installed'] = datetime.date.today().isoformat()
    save(m)
    return key, True, f'installed {len(files)} files'


def check_updates(log=print):
    """Stamp each mod with its status: an installed file Nexus has retired means an update exists."""
    m = load()
    found = 0
    cache = {}
    for key, e in m.items():
        try:
            if e.get('repo'):
                req = urllib.request.Request(f'https://api.github.com/repos/{e["repo"]}/releases/latest',
                                             headers={'User-Agent': 'cp77-modmanager/1.0'})
                with urllib.request.urlopen(req, timeout=30) as r:
                    tag = json.load(r)['tag_name']
                latest = re.sub(r'^v', '', tag).replace('_', '.')
                e['update'] = latest if latest != e.get('version') else ''
            elif e.get('mod_id') and e.get('file_id'):
                files = cache.setdefault(e['mod_id'], mod_files(e['mod_id']))
                f = next((x for x in files if x['fileId'] == e['file_id']), None)
                if f:
                    e['version'] = f['version']
                    e['update'] = 'available' if f['category'] in ('OLD_VERSION', 'ARCHIVED', 'REMOVED') else ''
        except Exception as ex:
            log(f'  {e["name"]}: could not check ({ex})')
            continue
        if e.get('update'):
            found += 1
            log(f'  update: {e["name"]} -> {e["update"]}')
    save(m)
    log(f'Update check done: {found} update(s).')


def _latest(folder, pattern):
    hits = sorted(folder.glob(pattern), key=lambda p: p.stat().st_mtime)
    return hits[-1] if hits else None


def health():
    """Plain-language summary of the last game start, read from the mod logs."""
    out = []
    r4 = _latest(cp.G / 'red4ext/logs', 'red4ext-*.log')
    if not r4:
        return ['No game logs yet: start the game once.']
    t = r4.read_text(errors='replace')
    out.append(f'Last start: {r4.stem[8:]}')
    n = re.search(r'(\d+) plugin\(s\) loaded', t)
    out.append(f'RED4ext plugins loaded: {n[1] if n else "unknown"}')
    out += [f'  RED4ext problem: {x[:150]}' for x in re.findall(r'.*\[(?:error|critical|warning)\s*\].*', t)]
    for name in ('ArchiveXL', 'TweakXL', 'Codeware'):
        p = _latest(cp.G / f'red4ext/plugins/{name}', f'{name}-*.log')
        if p:
            bad = re.findall(r'.*\] \[(?:error|warning|critical)\].*', p.read_text(errors='replace'))
            out.append(f'{name}: {len(bad)} problem(s)')
            out += [f'  {x[:170]}' for x in bad[:10]]
    rs = cp.G / 'r6/logs/redscript_rCURRENT.log'
    if rs.exists():
        s = rs.read_text(errors='replace')
        errs = len(re.findall(r'\[ERROR', s))
        out.append('Scripts: compiled OK' if 'Compilation complete' in s and not errs else f'Scripts: {errs} error(s), see r6\\logs')
    return out

