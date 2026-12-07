"""Opens the real Daemon window, visits every page and reports JavaScript errors. Run: python -m tests.ui_smoke"""
import json, os, sys, threading, time
sys.stdout.reconfigure(line_buffering=True)
import webview
from launcher import app

ERR = '''window.__errs=[];window.addEventListener('error',e=>__errs.push(e.message+' @'+e.lineno));
window.addEventListener('unhandledrejection',e=>__errs.push('promise: '+(e.reason&&e.reason.message||e.reason)));'''

def drive(a):
    w = a.main
    time.sleep(2)
    w.evaluate_js(ERR)
    for _ in range(40):  # wait until startup (boot animation, first page) has finished
        if w.evaluate_js("!document.getElementById('boot') && typeof bg !== 'undefined'"):
            break
        time.sleep(0.5)
    time.sleep(1)
    ok = True
    for p in ['home', 'library', 'profiles', 'getmods', 'updates', 'health', 'saves', 'settings', 'home']:
        w.evaluate_js(f"setPage('{p}')")
        time.sleep(1.5)
        info = w.evaluate_js(f"JSON.stringify({{on: document.querySelector('#p-{p}').classList.contains('on'), "
                             f"which: [...document.querySelectorAll('.page.on')].map(x=>x.id).join(), len: document.querySelector('#p-{p}').innerText.length, errs: __errs}})")
        info = json.loads(info)
        print(p, info)
        ok &= info['on'] and not info['errs']
    w.evaluate_js("setPage('library')"); time.sleep(1.5)
    w.evaluate_js("document.querySelector('.card').click()"); time.sleep(0.8)
    print('drawer', w.evaluate_js("document.querySelector('#drawer').classList.contains('on') + ' ' + document.querySelector('#drawer h2').textContent"))
    print('boot gone', w.evaluate_js("!document.getElementById('boot')"))
    print('errors', w.evaluate_js("JSON.stringify(__errs)"))
    print('RESULT', 'PASS' if ok else 'FAIL')
    os._exit(0)

if __name__ == '__main__':
    webview.settings['ALLOW_DOWNLOADS'] = True
    a = app.App()
    threading.Timer(60, lambda: (print('TIMEOUT'), os._exit(1))).start()
    webview.start(drive, a, gui='edgechromium', private_mode=False, storage_path=str(app.config.APP_DIR / 'webview'))
