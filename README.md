# Daemon

*Upload a daemon, take over your game.*

A fast, good-looking mod launcher for **Cyberpunk 2077** on Windows. Play, switch mod loadouts, install from Nexus, and keep your saves safe, all from one window.

Built with Python + [pywebview](https://pywebview.flowrl.com/) on Microsoft Edge WebView2 (already part of Windows 11), so it stays light: about 26 MB on disk and one small process.

## Features

- **Play**: launch through Steam (or directly for GOG) after a short logo intro you can skip or turn off. Closes itself on Play to free memory, if you want.
- **Library**: every installed mod as a card with its Nexus thumbnail. Turn mods on or off without deleting them, search, filter by group, see which mods overwrite each other's files, uninstall cleanly (replaced files are restored).
- **Profiles**: save the mods that are on as a loadout and switch between loadouts in one click. A built-in *Vanilla* profile turns everything off.
- **Get mods**: paste Nexus mod or collection links (or open a list file). They are queued with their required mods first. Press Start, click *Slow download* on each page that opens, and Daemon downloads, installs and checks every file for you.
- **Install options**: mods with a FOMOD installer (body type, colour and so on) open a picture-by-picture options screen instead of failing. Your body type from Settings is picked for you.
- **Updates**: checks Nexus for newer files of the mods you have and queues the updates.
- **Health**: reads the last game start's logs (RED4ext, ArchiveXL, TweakXL, Codeware, redscript), checks that all script mods compile, and shows which mods changed since you last played.
- **Saves**: zip backups of your save folder (newest 8 kept) and one-click restore. Restoring backs up your current saves first.
- **Backgrounds**: official Cyberpunk 2077 screenshots from the Steam store fade slowly behind the app (optionally mixed with your own Steam screenshots). They are downloaded and cached on your PC when the app runs; none ship in this repo.
- **Controller friendly**: d-pad or left stick moves a focus ring, A selects, B goes back, X turns the selected mod on or off, LB/RB switch pages, Menu plays, View toggles fullscreen, right stick scrolls. Arrow keys, Enter and Backspace do the same on a keyboard.
- No console windows pop up while it works.

> Daemon never clicks Nexus download buttons for you and does not get around Nexus Premium. Free accounts click *Slow download* once per file; everything after that click is automatic.

## Install

Download the latest release, unzip it anywhere and run `Daemon.exe`. On first start it finds your game through Steam or GOG and asks you to confirm the folders.

Requirements: Windows 10 or 11 with the WebView2 runtime (built into Windows 11). [7-Zip](https://www.7-zip.org/) is needed for `.7z` and `.rar` archives; `.zip` works without it.

## Run from source

```powershell
python -m pip install -r requirements.txt
python -m launcher
```

## Build the exe

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

The result is `dist\Daemon\Daemon.exe`.

## Where things are kept

| What | Where |
| --- | --- |
| Settings and the embedded browser profile (your Nexus sign-in) | `%APPDATA%\Daemon` |
| Downloaded archives, file backups, mod list, save backups | the data folder you choose (default `Documents\Daemon`) |

## Project layout

```
launcher/
  app.py          window, background jobs, Nexus download handling, API for the page
  core/           installer, mod manager, Nexus queue, profiles, saves, settings
  ui/             index.html, app.css, app.js, gamepad.js, fonts (Rajdhani, Orbitron; SIL OFL)
tests/ui_smoke.py opens the real window, visits every page, reports JavaScript errors
tools/make_icon.py draws assets/icon.ico
```

## License

MIT. Fonts are under the SIL Open Font License (see `launcher/ui/fonts`).

Not affiliated with CD PROJEKT RED or Nexus Mods. Cyberpunk 2077 is a trademark of CD PROJEKT S.A.
