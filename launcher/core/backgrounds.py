"""Background pictures: the player's own Cyberpunk screenshots, then official Steam screenshots cached on first use.

Nothing is bundled: official screenshots are downloaded from Steam's public store API when the app runs.
"""
import base64
import hashlib
import json
import os
import pathlib
import random
import threading
import urllib.request
import winreg

from . import config

STEAM_APP = '1091500'
CACHE = config.APP_DIR / 'backgrounds'
MAX_OWN = 24
MAX_OFFICIAL = 12
_fetching = threading.Lock()
_shrinking = threading.Lock()


def _pictures_dirs():
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders') as k:
            out.append(pathlib.Path(winreg.QueryValueEx(k, 'My Pictures')[0]))
    except OSError:
        pass
    home = pathlib.Path.home()
    out += [home / 'Pictures', home / 'OneDrive' / 'Pictures']
    return list(dict.fromkeys(out))


def _steam_dir():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as k:
            return pathlib.Path(winreg.QueryValueEx(k, 'SteamPath')[0])
    except OSError:
        return None


def own():
    """Photo-mode shots (Pictures\\Cyberpunk 2077) and Steam screenshots of the game, newest first."""
    files = []
    for d in _pictures_dirs():
        folder = d / 'Cyberpunk 2077'
        if folder.is_dir():
            files += [p for p in folder.iterdir() if p.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp')]
    steam = _steam_dir()
    if steam and (steam / 'userdata').is_dir():
        files += list((steam / 'userdata').glob(f'*/760/remote/{STEAM_APP}/screenshots/*.jpg'))
    files = [p for p in dict.fromkeys(files) if p.is_file() and p.stat().st_size > 50_000]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files[:MAX_OWN]


def official():
    """Cached official screenshots. Starts a download in the background when the cache is empty."""
    have = sorted(CACHE.glob('*.jpg')) if CACHE.is_dir() else []
    if not have:
        threading.Thread(target=fetch_official, daemon=True).start()
    return have


def fetch_official():
    if not _fetching.acquire(blocking=False):
        return
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        url = f'https://store.steampowered.com/api/appdetails?appids={STEAM_APP}&filters=screenshots'
        req = urllib.request.Request(url, headers={'User-Agent': 'Daemon/1.0'})
        data = json.load(urllib.request.urlopen(req, timeout=20))
        shots = data[STEAM_APP]['data']['screenshots'][:MAX_OFFICIAL]
        for i, s in enumerate(shots):
            src = s['path_full'].split('?')[0]
            if not src.startswith('https://') or not src.endswith('.jpg'):
                continue
            dest = CACHE / f'steam_{i:02d}.jpg'
            if dest.exists():
                continue
            tmp = dest.with_suffix('.part')
            with urllib.request.urlopen(urllib.request.Request(src, headers={'User-Agent': 'Daemon/1.0'}), timeout=30) as r:
                tmp.write_bytes(r.read())
            os.replace(tmp, dest)
    except Exception:
        pass
    finally:
        _fetching.release()


def _shrink(src, dest, width=1920):
    """Re-encode a screenshot as a smaller JPEG with .NET's System.Drawing (pywebview already loads .NET)."""
    import clr
    clr.AddReference('System.Drawing')
    from System import Int64
    from System.Drawing import Bitmap, Graphics, Image
    from System.Drawing.Drawing2D import InterpolationMode
    from System.Drawing.Imaging import Encoder, EncoderParameter, EncoderParameters, ImageCodecInfo
    img = Image.FromFile(str(src))
    try:
        scale = min(1.0, width / img.Width)
        w, h = int(img.Width * scale), int(img.Height * scale)
        bmp = Bitmap(w, h)
        g = Graphics.FromImage(bmp)
        g.InterpolationMode = InterpolationMode.HighQualityBicubic
        g.DrawImage(img, 0, 0, w, h)
        g.Dispose()
        codec = next(c for c in ImageCodecInfo.GetImageEncoders() if c.MimeType == 'image/jpeg')
        params = EncoderParameters(1)
        params.Param[0] = EncoderParameter(Encoder.Quality, Int64(82))
        tmp = dest.with_suffix('.part')
        bmp.Save(str(tmp), codec, params)
        bmp.Dispose()
        os.replace(tmp, dest)
    finally:
        img.Dispose()


def _own_cached():
    """Small JPEG copies of the player's shots in CACHE/own; makes missing ones in the background."""
    folder = CACHE / 'own'
    pairs = [(p, folder / (hashlib.sha1(f'{p}|{p.stat().st_mtime}'.encode()).hexdigest()[:16] + '.jpg')) for p in own()]
    missing = [(s, d) for s, d in pairs if not d.exists()]
    if missing and _shrinking.acquire(blocking=False):
        def run():
            try:
                folder.mkdir(parents=True, exist_ok=True)
                for s, d in missing:
                    try:
                        _shrink(s, d)
                    except Exception:
                        pass
            finally:
                _shrinking.release()
        threading.Thread(target=run, daemon=True).start()
    return [d for _, d in pairs if d.exists()]


def listing(source):
    """Picture names for the page. source: auto (own shots and official), own, official, off."""
    if source == 'off':
        return []
    pics = []
    if source in ('auto', 'own'):
        pics = _own_cached()
    if source in ('auto', 'official'):
        pics += official()
    random.shuffle(pics)
    return [p.relative_to(CACHE).as_posix() for p in pics]


def data_url(name):
    """One cached picture as a data: URL (the page is served over http, so it cannot read files directly)."""
    p = (CACHE / name).resolve()
    if CACHE.resolve() not in p.parents or p.suffix != '.jpg' or not p.is_file():
        return ''
    return 'data:image/jpeg;base64,' + base64.b64encode(p.read_bytes()).decode()
