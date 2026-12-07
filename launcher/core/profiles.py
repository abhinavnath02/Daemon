"""Profiles: named sets of enabled mods. Switching only moves files, nothing is downloaded again."""
import datetime

from . import installer as cp
from . import manager

BUILT_IN = 'Vanilla'


def _path():
    return cp.W / 'profiles.json'


def all_profiles():
    p = cp.load(_path())
    p.pop(BUILT_IN, None)
    return p


def current_keys():
    return sorted(k for k, e in manager.load().items() if e.get('enabled', True))


def listing():
    """[{name, count, active}] with Vanilla first."""
    now = set(current_keys())
    out = [{'name': BUILT_IN, 'count': 0, 'active': not now, 'builtin': True}]
    for name, p in sorted(all_profiles().items()):
        out.append({'name': name, 'count': len(p['mods']), 'active': set(p['mods']) == now,
                    'saved': p.get('saved', ''), 'builtin': False})
    return out


def save_current(name):
    name = name.strip()
    if not name or name == BUILT_IN:
        return 'Pick another name.'
    p = cp.load(_path())
    p[name] = {'mods': current_keys(), 'saved': datetime.datetime.now().isoformat(timespec='minutes')}
    cp.save(_path(), p)
    return ''


def delete(name):
    p = cp.load(_path())
    p.pop(name, None)
    cp.save(_path(), p)


def apply(name, progress=lambda done, total, text: None):
    """Enable exactly the profile's mods. Frameworks go on first and off last."""
    manager.require_stopped()
    want = set() if name == BUILT_IN else set(all_profiles()[name]['mods'])
    m = manager.load()
    is_fw = lambda k: m[k].get('group') == 'Framework'
    off = sorted((k for k, e in m.items() if e.get('enabled', True) and k not in want), key=is_fw)
    on = sorted((k for k, e in m.items() if not e.get('enabled', True) and k in want), key=lambda k: not is_fw(k))
    total, done, failed = len(off) + len(on), 0, []
    for k, state in [(k, False) for k in off] + [(k, True) for k in on]:
        progress(done, total, m[k]['name'])
        try:
            manager.set_enabled(k, state)
        except Exception as e:
            failed.append(f'{m[k]["name"]}: {e}')
        done += 1
    progress(total, total, '')
    missing = sorted(want - set(m))
    return {'enabled': len(on), 'disabled': len(off), 'failed': failed, 'missing': missing}
