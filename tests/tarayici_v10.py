"""Yerel Chrome kabul testi. python -X utf8 tests/tarayici_v10.py [çıktı klasörü]"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

from browser_cdp import CDP
from test_v10 import V10
from waitress import create_server


def check(out):
    out.mkdir(exist_ok=True, parents=True)
    case = V10()
    try:
        case.setUp()
        m = case.m
        groups = {chr(65+i): [f"Deneme Hoca {i}"] for i in range(8)}
        students = [(f"7{i:05d}", f"Deneme Öğrenci {i}", chr(65+i//10)) for i in range(80)]
        cid = case.course("2028 Güz", "IV", groups, students)
        uid = case.account("Deneme Hoca 0", "koordinator", "IV")
        case.login(uid)  # parola oluştur
        username = m.d.execute("select username from users where id=?", (uid,)).fetchone()[0]
        srv = create_server(m.app, host="127.0.0.1", port=0, threads=4)
        case.addCleanup(srv.close)
        threading.Thread(target=srv.run, daemon=True).start()
        base = f"http://127.0.0.1:{srv.effective_port}"
        profile = m.dir / "chrome"
        browser = subprocess.Popen([
            os.environ.get("CHROME", "C:/Program Files/Google/Chrome/Application/chrome.exe"),
            "--headless=new", "--disable-gpu", "--disable-background-networking", "--no-first-run",
            "--remote-debugging-port=0", f"--user-data-dir={profile}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        case.addCleanup(browser.wait, 10)
        case.addCleanup(browser.kill)
        port_file = profile / "DevToolsActivePort"
        for _ in range(120):
            if port_file.exists():
                break
            time.sleep(0.1)
        port = port_file.read_text().splitlines()[0]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5) as r:
            tab = next(t for t in json.load(r) if t["type"] == "page")
        c = CDP(tab["webSocketDebuggerUrl"])
        case.addCleanup(c.s.close)
        c.s.settimeout(15)
        c.send("Page.enable")
        c.send("Runtime.enable")
        c.send("Emulation.setDeviceMetricsOverride", width=1366, height=800, deviceScaleFactor=1, mobile=False)

        def wait_for(selector):
            for _ in range(80):
                time.sleep(.1)
                if c.js(f"!!document.querySelector({json.dumps(selector)})"):
                    return
            raise AssertionError((selector, c.js("document.body.innerText.slice(0,400)")))

        def shot(name):
            c.shot(out / (name + ".png"), 1366, 800)
            dims = c.js("[document.documentElement.scrollWidth,document.documentElement.scrollHeight]")
            print(name, dims, flush=True)
            assert dims[0] <= 1366, dims

        c.go(base + "/", .2)
        shot("giris")
        c.js(f"document.querySelector('#username').value={json.dumps(username)};"
             f"document.querySelector('#password').value='pw-{uid}-uzun';document.querySelector('form').requestSubmit()")
        wait_for(".tasklist")
        shot("gorevler")
        tasks = c.js("document.querySelector('.tasklist').innerText")
        assert "Grubum 0/10" in tasks and "Bağımsız jüri 0/20" in tasks, tasks
        print(tasks, flush=True)
        c.js(f"""document.querySelector('[value="coord:IV:{cid}"]').form.requestSubmit()""")
        wait_for("#kapanis, .kpi")
        shot("genel")
        assert c.js("document.body.innerText.includes('İlerleme') && !document.getElementById('liste')")
        for tab in ("gruplar", "degerlendirme", "miak", "ayarlar"):
            c.go(f"{base}/studyo/{cid}?sekme={tab}", .2)
            assert c.js("!!document.querySelector('.tabs [aria-current]')")
            shot(tab)
        c.go(base + "/gorevlerim", .2)
        c.js(f"""document.querySelector('[value="grup:{cid}"]').form.requestSubmit()""")
        wait_for(".tabs")
        for tab in ("grubum", "vize"):
            c.go(f"{base}/studyo/{cid}/{tab}", .2)
            shot(tab)
        result = c.js("""(()=>{
          const f=document.querySelector('#vizeform'), n=f.querySelector('[type=number]'), s=f.querySelector('.vstate');
          const old=s.selectedOptions[0].text;
          n.value=80; n.dispatchEvent(new Event('input',{bubbles:true}));
          const attended=s.selectedOptions[0].text;
          s.value='1';window.alert=()=>{};
          const blocked=!f.dispatchEvent(new Event('submit',{cancelable:true}));
          s.value='3';f.dispatchEvent(new Event('submit',{cancelable:true}));
          return [old,attended,blocked,n.value];
        })()""")
        assert result == ["Henüz girilmedi", "Katıldı", True, "80"], result
        print("vize", result)
        errors = [e for e in c.events if e.get("method") == "Runtime.exceptionThrown"]
        assert not errors, errors
        c.send("Browser.close")
        browser.wait(timeout=10)
    finally:
        case.doCleanups()


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp()))
