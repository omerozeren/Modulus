"""Yerel Chrome kabul testi. python -X utf8 tests/tarayici_v11.py [çıktı klasörü]"""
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
        uid = m.uid("Cem Doğan")
        m.d.execute("insert or replace into meta values('karne_coordinator',?)",(str(uid),))
        m.d.commit()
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
        c.js("""document.querySelector('[value="karne"]').form.requestSubmit()""")
        wait_for("#k-kind")
        shot("ogrenciler")
        text = "Öğrenci numarası\tAd soyad\n" + "\n".join(f"001{i:03}\tÖrnek Öğrenci {i}" for i in range(22))
        c.js(f"""let field=document.querySelector('textarea[name=text]');field.value={json.dumps(text)};field.form.requestSubmit()""")
        wait_for("input[name=data]")
        shot("onizleme")
        c.js("document.querySelector('input[name=data]').form.requestSubmit()")
        wait_for("#k-kind")
        c.go(base+"/karne?tab=plan",.3)
        c.js("""let term=document.querySelector('[name=term]'); term.value='2028 Bahar';term.form.requestSubmit()""")
        wait_for("#planning")
        shot("plan")
        c.js("""let groups=document.querySelectorAll('#planning .k-staff');
            groups[0].querySelectorAll('input[type=checkbox]')[0].click();
            groups[1].querySelectorAll('input[type=checkbox]')[1].click();
            document.querySelector('button[value=distribute]').click()""")
        wait_for("input[value=publish]")
        shot("dagitim")
        assert c.js("document.querySelectorAll('#k-assigned tbody tr').length")==22
        c.js("document.querySelector('input[value=publish]').form.requestSubmit()")
        wait_for("input[value=add],a[href*='group=A']")
        shot("kesin")
        assert c.js("document.body.innerText.includes('Kesin liste')")
        assert m.d.execute("select count(*) from enrollments where course_id<>?",(m.cid,)).fetchone()[0]==22
        errors = [e for e in c.events if e.get("method") == "Runtime.exceptionThrown"]
        assert not errors, errors
        c.send("Browser.close")
        browser.wait(timeout=10)
    finally:
        case.doCleanups()


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp()))
