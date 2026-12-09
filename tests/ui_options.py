"""Opens the install-options wizard on a real FOMOD archive, clicks through it and cancels.
Run: python -m tests.ui_options <archive> [screenshot.png]"""
import json, os, subprocess, sys, threading, time
sys.stdout.reconfigure(line_buffering=True)
import webview
from launcher import app

ARCHIVE = sys.argv[1]
SHOT = sys.argv[2] if len(sys.argv) > 2 else ''


def js(w, code):
    return w.evaluate_js(code)


def drive(a):
    w = a.main
    for _ in range(40):
        if js(w, "!document.getElementById('boot') && typeof bg !== 'undefined'"):
            break
        time.sleep(0.5)
    time.sleep(1)
    js(w, "window.__errs=[];window.addEventListener('error',e=>__errs.push(e.message+' @'+e.lineno));")
    js(w, "api.set_setting('body','EBB')")
    time.sleep(0.5)
    js(w, f"chooseOptions({{path: {json.dumps(ARCHIVE)}}}).then(r => window.__done = r)")
    time.sleep(4)
    state = lambda: json.loads(js(w, """JSON.stringify({
        step: (document.querySelector('#modal-box .kicker')||{}).textContent,
        page: (document.querySelector('#modal-box p')||{}).textContent,
        picked: [...document.querySelectorAll('#modal-box .opt.on b')].map(b=>b.textContent),
        options: document.querySelectorAll('#modal-box .opt').length,
        images: [...document.querySelectorAll('#modal-box .opt img')].filter(i=>i.naturalWidth>0).length,
        errs: __errs})"""))
    s1 = state(); print('page 1', s1)
    js(w, "document.querySelector('#modal-box [data-a=next]').click()"); time.sleep(0.8)
    js(w, "[...document.querySelectorAll('#modal-box .opt')].find(b=>b.querySelector('b').textContent==='Blue').click()"); time.sleep(1)
    s2 = state(); print('page 2', s2)
    if SHOT:
        subprocess.run(['powershell', '-NoProfile', '-File', os.path.join(os.environ['TEMP'], 'shot.ps1'), SHOT,
                        str(a.main.native.Handle.ToInt64())])
    js(w, "document.querySelector('#modal-box [data-a=back]').click()"); time.sleep(0.6)
    s3 = state(); print('back', s3)
    js(w, "document.querySelector('#modal-box [data-a=cancel]').click()"); time.sleep(1)
    left = [p for p in app.cp.W.iterdir() if p.is_dir() and p.name.startswith('x')]
    print('modal open', js(w, "document.querySelector('#modal').classList.contains('on')"), 'temp dirs left', len(left))
    ok = (s1['picked'] == ['EBB'] and s2['picked'] == ['Blue'] and s1['images'] > 0 and not s2['errs']
          and s3['picked'] == ['EBB'] and not left)
    print('RESULT', 'PASS' if ok else 'FAIL')
    os._exit(0)


if __name__ == '__main__':
    a = app.App()
    threading.Timer(60, lambda: (print('TIMEOUT'), os._exit(1))).start()
    webview.start(drive, a, gui='edgechromium', private_mode=False, storage_path=str(app.config.APP_DIR / 'webview'))
