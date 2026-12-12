"""Queue logic for Daemon: read a list of Nexus links, resolve files and requirements, keep mods.csv in step."""
import csv
import datetime
import json
import re
import sys
import urllib.request

from . import installer as cp
from . import manager as core

GQL = 'https://api.nexusmods.com/v2/graphql'
MOD_Q = '''query($m:ID!,$g:ID!){ mod(modId:$m,gameId:$g){ name author pictureUrl
  modRequirements{ nexusRequirements{ nodes{ modId modName notes } } } }
  modFiles(modId:$m,gameId:$g){ fileId name version category sizeInBytes } }'''
COLL_Q = '''query($s:String!){ collection(slug:$s, domainName:"cyberpunk2077"){ name
  latestPublishedRevision{ modFiles{ fileId optional file{ modId name version sizeInBytes } } } } }'''
# Frameworks installed from GitHub, by their Nexus mod id.
FRAMEWORK_IDS = {str(v[1]) for v in core.FRAMEWORKS.values() if v[1]} | {'13378'}
_cache = {}


def gql(query, variables):
    body = json.dumps({'query': query, 'variables': variables}).encode()
    req = urllib.request.Request(GQL, body, {'Content-Type': 'application/json', 'User-Agent': 'Daemon/1.0'})
    with urllib.request.urlopen(req, timeout=40) as r:
        d = json.load(r)
    if d.get('errors'):
        raise RuntimeError(d['errors'][0].get('message', 'Nexus error'))
    return d['data']


def lookup(mid):
    mid = str(mid)
    if mid not in _cache:
        d = gql(MOD_Q, {'m': mid, 'g': '3333'})
        if not d.get('mod'):
            raise RuntimeError('mod not found')
        _cache[mid] = d
    return _cache[mid]


def load_meta():
    return cp.load(cp.W / 'queue_meta.json')


def save_meta(m):
    cp.save(cp.W / 'queue_meta.json', m)


def parse(text):
    """[(kind, id, file_id)] for every Cyberpunk Nexus mod or collection link, plus notes for the rest."""
    found, notes, seen = [], [], set()
    for m in re.finditer(r'nexusmods\.com/(?:games/)?([\w-]+)/(mods|collections)/(\w+)([^\s"\'<>)\]]*)', text):
        game, kind, ident, rest = m.groups()
        if game != 'cyberpunk2077':
            notes.append(f'Skipped a {game} link: only Cyberpunk 2077 mods are installed.')
            continue
        fid = re.search(r'file_id=(\d+)', rest)
        key = (kind, ident, fid[1] if fid else None)
        if key not in seen:
            seen.add(key)
            found.append(key)
    for line in text.splitlines():
        line = line.strip()
        if re.fullmatch(r'\d{1,6}', line) and ('mods', line, None) not in seen:
            seen.add(('mods', line, None))
            found.append(('mods', line, None))
    return found, notes


def pick_file(d, want=None):
    files = d['modFiles']
    if want:
        return next((f for f in files if str(f['fileId']) == str(want)), None), None
    main = sorted((f for f in files if f['category'] == 'MAIN'), key=lambda f: f['fileId'])
    note = None
    if len(main) > 1:
        note = f'{len(main)} main files; picked the newest, "{main[-1]["name"]}". Paste a link with file_id= to choose another.'
    return (main[-1] if main else None), note


def add(text, group='', with_requirements=True, with_optional=False):
    """Queue everything in text. Returns a list of plain-language notes."""
    group = group.strip() or f'Added {datetime.date.today():%b %d}'
    rows = cp.rows()
    have_mod = {r['mod_id'] for r in rows} | FRAMEWORK_IDS
    have_pair = {(r['mod_id'], r['file_id']) for r in rows}
    taken = {r['name'] for r in rows}   # install names; a second file of one mod needs its own
    meta = load_meta()
    found, notes = parse(text)
    new_rows = []
    if not found and not notes:
        return ['No Nexus links found. Paste mod or collection links, one per line.']

    def queue(mid, f, name, note=None, reason=None):
        mid, fid = str(mid), str(f['fileId'])
        if (mid, fid) in have_pair:
            return
        label = re.sub(r'[\r\n,]+', ' ', name).strip()
        if label in taken:
            label = re.sub(r'[\r\n,]+', ' ', f'{name} - {f["name"]}').strip()
        taken.add(label)
        new_rows.append([group, label, mid, fid])
        have_pair.add((mid, fid))
        have_mod.add(mid)
        meta[fid] = {'name': label, 'file': f['name'], 'version': f.get('version', ''), 'mod_id': mid,
                     'size': int(f.get('sizeInBytes') or 0), 'group': group, 'note': note or '',
                     'reason': reason or '', 'added': datetime.datetime.now().isoformat(timespec='seconds')}

    def add_mod(mid, want=None, reason=None, depth=0):
        mid = str(mid)
        try:
            d = lookup(mid)
        except Exception as e:
            notes.append(f'Mod {mid}: could not read it from Nexus ({e}).')
            return
        name = d['mod']['name']
        if mid in have_mod and not want:
            if depth == 0:
                notes.append(f'{name}: already in your list.')
            return
        if with_requirements and depth < 3:
            for r in d['mod']['modRequirements']['nexusRequirements']['nodes']:
                optional = 'optional' in (r.get('notes') or '').lower()
                if str(r['modId']) not in have_mod and (with_optional or not optional):
                    add_mod(r['modId'], reason=f'needed by {name}', depth=depth + 1)
        f, note = pick_file(d, want)
        if not f:
            notes.append(f'{name}: no downloadable main file.')
            return
        if note:
            notes.append(f'{name}: {note}')
        queue(mid, f, name, note, reason)

    for kind, ident, fid in found:
        if kind == 'mods':
            add_mod(ident, fid)
            continue
        try:
            c = gql(COLL_Q, {'s': ident})['collection']
        except Exception as e:
            notes.append(f'Collection {ident}: could not read it ({e}).')
            continue
        files = (c.get('latestPublishedRevision') or {}).get('modFiles') or []
        took = 0
        for cf in files:
            if cf['optional'] and not with_optional:
                continue
            mid = str(cf['file']['modId'])
            if mid in have_mod:
                continue
            f = {'fileId': cf['fileId'], 'name': cf['file']['name'], 'version': cf['file']['version'],
                 'sizeInBytes': cf['file']['sizeInBytes']}
            queue(mid, f, cf['file']['name'], reason=f'from collection {c["name"]}')
            took += 1
        notes.append(f'Collection "{c["name"]}": queued {took} of {len(files)} files '
                     '(the rest are optional or already in your list).')

    if new_rows:
        with open(cp.W / 'mods.csv', 'a', newline='', encoding='utf-8') as fh:
            csv.writer(fh).writerows(new_rows)
        save_meta(meta)
        size = sum(meta[r[3]]['size'] for r in new_rows) / 1e6
        notes.insert(0, f'Queued {len(new_rows)} file(s), about {size:,.0f} MB.')
    elif found:
        notes.insert(0, 'Nothing new to queue.')
    return notes


def queue_view():
    """Every row that is queued, or was handled by this app, with its status."""
    st = cp.load(cp.W / 'state.json')
    meta = load_meta()
    out = []
    for r in cp.rows():
        s = cp.status_of(st, r)
        m = meta.get(r['file_id'])
        if s == 'pending' or (m and not m.get('hidden')):
            m = m or {}
            out.append({'fid': r['file_id'], 'mid': r['mod_id'], 'name': r['name'], 'group': r['group'],
                        'file': m.get('file', ''), 'size': m.get('size', 0), 'status': s,
                        'reason': m.get('reason', ''), 'note': m.get('note', ''), 'msg': m.get('msg', '')})
    return out


def set_msg(fid, msg, **extra):
    meta = load_meta()
    meta.setdefault(fid, {})['msg'] = msg
    meta[fid].update(extra)
    save_meta(meta)


def retry(fid):
    st = cp.load(cp.W / 'state.json')
    if st.get(fid) != 'installed':
        st.pop(fid, None)
        cp.save(cp.W / 'state.json', st)
        set_msg(fid, '')


def drop(fid):
    """Take a not-installed file off the list entirely."""
    st = cp.load(cp.W / 'state.json')
    if st.get(fid) == 'installed':
        return False
    path = cp.W / 'mods.csv'
    with open(path, newline='', encoding='utf-8') as f:
        rows = list(csv.reader(f))
    with open(path, 'w', newline='', encoding='utf-8') as f:
        csv.writer(f).writerows([r for i, r in enumerate(rows) if i == 0 or r[3] != fid])
    st.pop(fid, None)
    cp.save(cp.W / 'state.json', st)
    meta = load_meta()
    meta.pop(fid, None)
    save_meta(meta)
    return True


def clear_finished():
    st = cp.load(cp.W / 'state.json')
    meta = load_meta()
    for fid, m in meta.items():
        if st.get(fid) == 'installed':
            m['hidden'] = True
    save_meta(meta)


def queue_updates(entries):
    """Queue the newest main file for each (library key, entry). The old files are removed when it installs."""
    rows = cp.rows()
    have_pair = {(r['mod_id'], r['file_id']) for r in rows}
    meta = load_meta()
    new_rows, notes = [], []
    for key, e in entries:
        mid = str(e.get('mod_id') or '')
        if not mid:
            continue
        try:
            d = lookup(mid)
        except Exception as ex:
            notes.append(f'{e["name"]}: could not read it from Nexus ({ex}).')
            continue
        f, _ = pick_file(d)
        if not f or str(f['fileId']) == str(e.get('file_id')):
            notes.append(f'{e["name"]}: no newer main file.')
            continue
        fid = str(f['fileId'])
        if (mid, fid) in have_pair:
            continue
        new_rows.append([e.get('group') or 'Updates', key, mid, fid])
        have_pair.add((mid, fid))
        meta[fid] = {'name': key, 'file': f['name'], 'version': f.get('version', ''), 'mod_id': mid,
                     'size': int(f.get('sizeInBytes') or 0), 'group': e.get('group', ''), 'replaces': key,
                     'reason': f'update from {e.get("version") or "older version"}',
                     'added': datetime.datetime.now().isoformat(timespec='seconds')}
    if new_rows:
        with open(cp.W / 'mods.csv', 'a', newline='', encoding='utf-8') as fh:
            csv.writer(fh).writerows(new_rows)
        save_meta(meta)
        notes.insert(0, f'Queued {len(new_rows)} update(s). Open Get Mods and press Start.')
    elif not notes:
        notes.append('Nothing to update.')
    return notes
