"""FOMOD installers: the option pages some mods use to ask for body type, colour and so on.

read() turns fomod/ModuleConfig.xml into plain data, view() evaluates which pages and options apply for
the choices made so far, and plan() lists the files to install for the final choices.
Choices are {"<step>.<group>": [plugin indexes]} using the indexes view() hands out.
"""
import base64
import pathlib
import re
import xml.etree.ElementTree as ET

ORDER_KEY = {'Ascending': lambda n: n.lower(), 'Descending': lambda n: n.lower()}
SINGLE = ('SelectExactlyOne', 'SelectAtMostOne')


class NeedsOptions(ValueError):
    """Raised when an archive has a FOMOD installer and no choices were given."""


def find(root):
    """ModuleConfig.xml inside an extracted archive, or None."""
    for p in pathlib.Path(root).rglob('*'):
        if p.is_file() and p.name.lower() == 'moduleconfig.xml' and p.parent.name.lower() == 'fomod':
            return p
    return None


def _parse_xml(path):
    raw = path.read_bytes()
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        # Some files claim one encoding and use another; try the common ones.
        for enc in ('utf-8-sig', 'utf-16', 'cp1252'):
            try:
                text = raw.decode(enc)
                return ET.fromstring(re.sub(r'^<\?xml[^>]*\?>', '', text.lstrip('﻿').lstrip()))
            except (UnicodeDecodeError, ET.ParseError):
                continue
        raise


def _strip_ns(el):
    for e in el.iter():
        if isinstance(e.tag, str) and '}' in e.tag:
            e.tag = e.tag.split('}', 1)[1]
    return el


def _deps(el):
    """A <dependencies> element (or None) as {'op', 'items'}; items are flags, files or nested groups."""
    if el is None:
        return None
    items = []
    for c in el:
        if c.tag == 'flagDependency':
            items.append(('flag', c.get('flag', ''), c.get('value', '')))
        elif c.tag == 'fileDependency':
            items.append(('file', c.get('file', ''), c.get('state', 'Active')))
        elif c.tag == 'dependencies':
            items.append(('group', _deps(c)))
        # gameDependency / fommDependency / foseDependency: assume satisfied
    return {'op': el.get('operator', 'And'), 'items': items}


def _files(el):
    out = []
    if el is None:
        return out
    for c in el:
        if c.tag in ('file', 'folder'):
            src = (c.get('source') or '').replace('\\', '/').strip('/')
            dest = c.get('destination')
            dest = src if dest is None and c.tag == 'file' else (dest or '')
            out.append({'kind': c.tag, 'source': src, 'dest': dest.replace('\\', '/').strip('/'),
                        'priority': int(c.get('priority') or 0)})
    return out


def _type(plugin):
    td = plugin.find('typeDescriptor')
    if td is None:
        return {'default': 'Optional', 'patterns': []}
    simple = td.find('type')
    if simple is not None:
        return {'default': simple.get('name', 'Optional'), 'patterns': []}
    dt = td.find('dependencyType')
    if dt is None:
        return {'default': 'Optional', 'patterns': []}
    default = (dt.find('defaultType').get('name') if dt.find('defaultType') is not None else 'Optional')
    pats = [{'deps': _deps(p.find('dependencies')), 'type': p.find('type').get('name', 'Optional')}
            for p in dt.findall('patterns/pattern') if p.find('type') is not None]
    return {'default': default, 'patterns': pats}


def read(xml_path):
    """Parse a ModuleConfig.xml. Paths in the result are relative to the folder holding fomod/."""
    root = _strip_ns(_parse_xml(xml_path))
    info = {'name': (root.findtext('moduleName') or '').strip(),
            'image': ((root.find('moduleImage').get('path') or '') if root.find('moduleImage') is not None else ''),
            'required': _files(root.find('requiredInstallFiles')), 'steps': [], 'conditional': []}
    for step in root.findall('installSteps/installStep'):
        s = {'name': step.get('name', ''), 'visible': _deps(step.find('visible/dependencies')) if step.find('visible') is not None else None,
             'groups': []}
        for g in step.findall('optionalFileGroups/group'):
            grp = {'name': g.get('name', ''), 'type': g.get('type', 'SelectAny'), 'plugins': []}
            for p in g.findall('plugins/plugin'):
                grp['plugins'].append({
                    'name': p.get('name', ''),
                    'desc': (p.findtext('description') or '').strip(),
                    'image': ((p.find('image').get('path') or '') if p.find('image') is not None else '').replace('\\', '/'),
                    'files': _files(p.find('files')),
                    'flags': [(f.get('name', ''), (f.text or '').strip()) for f in p.findall('conditionFlags/flag')],
                    'type': _type(p),
                })
            order = g.find('plugins').get('order') if g.find('plugins') is not None else None
            if order in ORDER_KEY:
                grp['plugins'].sort(key=lambda x: ORDER_KEY[order](x['name']), reverse=order == 'Descending')
            s['groups'].append(grp)
        info['steps'].append(s)
    order = root.find('installSteps').get('order') if root.find('installSteps') is not None else None
    if order in ORDER_KEY:
        info['steps'].sort(key=lambda x: ORDER_KEY[order](x['name']), reverse=order == 'Descending')
    for p in root.findall('conditionalFileInstalls/patterns/pattern'):
        info['conditional'].append({'deps': _deps(p.find('dependencies')), 'files': _files(p.find('files'))})
    return info


def _ok(deps, flags, game_dir):
    if not deps:
        return True
    results = []
    for it in deps['items']:
        if it[0] == 'flag':
            results.append(flags.get(it[1], '') == it[2])
        elif it[0] == 'file':
            exists = bool(game_dir) and (pathlib.Path(game_dir) / it[1]).exists()
            results.append(exists if it[2] in ('Active', 'Inactive') else not exists)
        else:
            results.append(_ok(it[1], flags, game_dir))
    if not results:
        return True
    return any(results) if deps['op'] == 'Or' else all(results)


def _plugin_type(p, flags, game_dir):
    for pat in p['type']['patterns']:
        if _ok(pat['deps'], flags, game_dir):
            return pat['type']
    return p['type']['default']


BODY_WORDS = {'EBB': ['EBB'], 'EBBP': ['EBBP', 'EBB PUSH', 'PUSH UP', 'PUSHUP'], 'EBBRB': ['EBBRB', 'EBB RB', 'EBB+RB'],
              'Angel': ['ANGEL'], 'Solo': ['SOLO'], 'EVE': ['EVE'], 'Lush': ['LUSH'], 'Vanilla': ['VANILLA'],
              'VTK Big': ['VTK BIG', 'BIG'], 'VTK Small': ['VTK SMALL', 'VTKSMALL', 'SMALL']}


def _body_match(name, body):
    words = BODY_WORDS.get(body) or ([body.upper()] if body else [])
    up = name.upper()
    return any(re.search(rf'(?<![A-Z0-9]){re.escape(w)}(?![A-Z0-9])', up) for w in words)


def _defaults(group, types, body):
    usable = [i for i, t in enumerate(types) if t != 'NotUsable']
    req = [i for i, t in enumerate(types) if t == 'Required']
    rec = [i for i, t in enumerate(types) if t == 'Recommended']
    body_hits = [i for i in usable if _body_match(group['plugins'][i]['name'], body)] if body else []
    kind = group['type']
    if kind == 'SelectAll':
        return list(range(len(types)))
    if kind in SINGLE:
        for pick in (req, body_hits, rec):
            if pick:
                return pick[:1]
        return usable[:1] if kind == 'SelectExactlyOne' else []
    if kind == 'SelectAtLeastOne':
        chosen = sorted(set(req + rec + body_hits[:1]))
        return chosen or usable[:1]
    return sorted(set(req + rec))  # SelectAny


def view(info, choices, body='', game_dir=None):
    """Visible pages for these choices, with each option's state, and choices completed with defaults."""
    choices = dict(choices or {})
    flags, pages = {}, []
    for si, step in enumerate(info['steps']):
        if not _ok(step['visible'], flags, game_dir):
            continue
        page = {'index': si, 'name': step['name'], 'groups': []}
        for gi, g in enumerate(step['groups']):
            key = f'{si}.{gi}'
            types = [_plugin_type(p, flags, game_dir) for p in g['plugins']]
            picked = [i for i in choices.get(key, []) if 0 <= i < len(types) and types[i] != 'NotUsable']
            if key not in choices:
                picked = _defaults(g, types, body)
            picked = sorted(set(picked) | {i for i, t in enumerate(types) if t == 'Required'})
            if g['type'] in SINGLE and len(picked) > 1:
                picked = picked[-1:]
            if g['type'] == 'SelectAll':
                picked = list(range(len(types)))
            choices[key] = picked
            for i in picked:
                flags.update(dict(g['plugins'][i]['flags']))
            page['groups'].append({'key': key, 'name': g['name'], 'type': g['type'], 'picked': picked,
                                   'options': [{'name': p['name'], 'desc': p['desc'], 'image': p['image'], 'type': types[i],
                                                'body': bool(body) and _body_match(p['name'], body)}
                                               for i, p in enumerate(g['plugins'])]})
        pages.append(page)
    return {'name': info['name'], 'pages': pages, 'choices': choices, 'flags': flags}


def plan(base, info, choices, game_dir=None):
    """[(source file, path relative to the game root)] for the chosen options, later priority winning."""
    v = view(info, choices, game_dir=game_dir)
    entries = list(info['required'])
    for page in v['pages']:
        step = info['steps'][page['index']]
        for gi, g in enumerate(step['groups']):
            for i in v['choices'].get(f'{page["index"]}.{gi}', []):
                entries += g['plugins'][i]['files']
    for c in info['conditional']:
        if _ok(c['deps'], v['flags'], game_dir):
            entries += c['files']
    base = pathlib.Path(base)
    lookup = {str(p.relative_to(base)).replace('\\', '/').lower(): p for p in base.rglob('*')}
    out = {}
    for e in sorted(entries, key=lambda x: x['priority']):
        src = lookup.get(e['source'].lower()) if e['source'] else base
        if src is None:
            raise ValueError(f'option file missing from the archive: {e["source"]}')
        if e['kind'] == 'file' and src.is_file():
            out[e['dest'].lower()] = (src, pathlib.PurePath(e['dest']))
        else:
            for f in src.rglob('*'):
                if f.is_file() and 'fomod' not in [x.lower() for x in f.relative_to(base).parts[:1]]:
                    rel = pathlib.PurePath(e['dest']) / f.relative_to(src)
                    out[str(rel).lower()] = (f, rel)
    if not out:
        raise ValueError('the chosen options install no files')
    return list(out.values())


def image_data(base, rel):
    """An option picture as a data: URL (small images only)."""
    if not rel:
        return ''
    base = pathlib.Path(base)
    want = rel.replace('\\', '/').lower()
    p = next((x for x in base.rglob('*') if x.is_file() and str(x.relative_to(base)).replace('\\', '/').lower() == want), None)
    if not p or p.stat().st_size > 3_000_000:
        return ''
    mime = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif',
            '.webp': 'image/webp', '.bmp': 'image/bmp'}.get(p.suffix.lower())
    return f'data:{mime};base64,' + base64.b64encode(p.read_bytes()).decode() if mime else ''
