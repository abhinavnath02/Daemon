"""Save-game backups, and a record of which mods were on at each launch."""
import datetime
import os
import pathlib
import shutil
import zipfile

from . import installer as cp
from . import manager

KEEP = 8


def save_dir():
    return pathlib.Path(os.environ.get('USERPROFILE', pathlib.Path.home())) / 'Saved Games' / 'CD Projekt Red' / 'Cyberpunk 2077'


def backup_dir():
    d = cp.W / 'save_backups'
    d.mkdir(parents=True, exist_ok=True)
    return d


def listing():
    out = []
    for p in sorted(backup_dir().glob('*.zip'), reverse=True):
        out.append({'name': p.stem, 'size': p.stat().st_size,
                    'when': datetime.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec='minutes')})
    src = save_dir()
    count = sum(1 for p in src.iterdir() if p.is_dir()) if src.exists() else 0
    return {'backups': out, 'save_count': count, 'folder': str(src)}


def backup(label='manual'):
    src = save_dir()
    if not src.exists():
        return 'No save folder found yet. Play once first.'
    name = datetime.datetime.now().strftime('%Y-%m-%d_%H%M') + f'_{label}'
    target = backup_dir() / f'{name}.zip'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in src.rglob('*'):
            if f.is_file():
                z.write(f, f.relative_to(src))
    old = sorted(backup_dir().glob('*.zip'))[:-KEEP]
    for p in old:
        p.unlink()
    return ''


def restore(name):
    """Restore a backup. The current saves are backed up first, so this can be undone."""
    if cp.game_running():
        return 'Close Cyberpunk first.'
    src = backup_dir() / f'{name}.zip'
    if not src.exists():
        return 'That backup is gone.'
    msg = backup('before-restore')
    if msg:
        return msg
    dest = save_dir()
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    with zipfile.ZipFile(src) as z:
        for n in z.namelist():
            if not (dest / n).resolve().is_relative_to(dest.resolve()):
                return f'Unsafe path in backup: {n}'
        z.extractall(dest)
    return ''


def record_launch():
    snap = {'when': datetime.datetime.now().isoformat(timespec='minutes'),
            'mods': sorted(k for k, e in manager.load().items() if e.get('enabled', True))}
    hist = cp.load(cp.W / 'launches.json').get('history', [])
    hist = (hist + [snap])[-20:]
    cp.save(cp.W / 'launches.json', {'history': hist})


def changes_since_launch():
    hist = cp.load(cp.W / 'launches.json').get('history', [])
    if not hist:
        return None
    last = hist[-1]
    m = manager.load()
    now = {k for k, e in m.items() if e.get('enabled', True)}
    before = set(last['mods'])
    name = lambda k: m[k]['name'] if k in m else k
    return {'when': last['when'], 'added': sorted(map(name, now - before)), 'removed': sorted(map(name, before - now))}
