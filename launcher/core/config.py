"""Paths and preferences, kept in %APPDATA%\\Daemon\\settings.json."""
import json
import os
import pathlib
import re
import winreg

_ROAMING = pathlib.Path(os.environ.get('APPDATA') or pathlib.Path.home())
APP_DIR = _ROAMING / 'Daemon'
if not APP_DIR.exists() and (_ROAMING / 'NightCityLauncher').is_dir():
    (_ROAMING / 'NightCityLauncher').rename(APP_DIR)  # moved from the old name
SETTINGS = APP_DIR / 'settings.json'
DEFAULTS = {
    'game_dir': '',
    'data_dir': '',
    'seven_zip': '',
    'close_on_play': True,
    'intro': True,
    'background': 'official',
    'body': '',
    'last_good_launch': '',
}


def _steam_libraries():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as k:
            steam = pathlib.Path(winreg.QueryValueEx(k, 'SteamPath')[0])
    except OSError:
        return []
    libs = [steam]
    vdf = steam / 'steamapps' / 'libraryfolders.vdf'
    if vdf.exists():
        libs += [pathlib.Path(p.replace('\\\\', '\\')) for p in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(errors='replace'))]
    return libs


def guess_game_dir():
    candidates = [lib / 'steamapps' / 'common' / 'Cyberpunk 2077' for lib in _steam_libraries()]
    candidates += [pathlib.Path(r'C:\Program Files (x86)\GOG Galaxy\Games\Cyberpunk 2077'),
                   pathlib.Path(r'C:\GOG Games\Cyberpunk 2077')]
    for c in candidates:
        if (c / 'bin' / 'x64' / 'Cyberpunk2077.exe').exists():
            return str(c)
    return ''


def guess_seven_zip():
    for p in (r'C:\Program Files\7-Zip\7z.exe', r'C:\Program Files (x86)\7-Zip\7z.exe'):
        if os.path.exists(p):
            return p
    return ''


def load():
    s = dict(DEFAULTS)
    if SETTINGS.exists():
        try:
            s.update(json.loads(SETTINGS.read_text(encoding='utf-8')))
        except ValueError:
            pass
    if not s['game_dir']:
        s['game_dir'] = guess_game_dir()
    if not s['seven_zip']:
        s['seven_zip'] = guess_seven_zip()
    if not s['data_dir']:
        s['data_dir'] = str(pathlib.Path.home() / 'Documents' / 'Daemon')
    return s


def save(s):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, indent=1), encoding='utf-8')


def ready(s):
    """Plain-language problems that stop Daemon from managing mods."""
    out = []
    if not (pathlib.Path(s['game_dir']) / 'bin' / 'x64' / 'Cyberpunk2077.exe').exists():
        out.append('Game folder not found. Set it in Settings.')
    if not s['seven_zip'] or not os.path.exists(s['seven_zip']):
        out.append('7-Zip is not installed, so .7z and .rar mods cannot be unpacked. Get it from 7-zip.org.')
    return out
