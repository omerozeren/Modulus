"""v0.9 uçtan uca tarayıcı testi (elle çalıştırılır: python -X utf8 tests/tarayici_v09.py ÇIKTI_KLASÖRÜ; Chrome gerekir): gerçek sunucu (waitress) + headless Chrome (DevTools protokolü).
Önizleme görsellerinin tarayıcıda pdf.js ile üretilmesi, yayımlama ve kamuya açık sergi görüntüleyicisi."""
import base64, io, json, os, random, socket, sqlite3, struct, subprocess, sys, tempfile, threading, time, urllib.request
from pathlib import Path

R = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
OUT.mkdir(parents=True, exist_ok=True)
sys.path[:0] = [str(R / "vendor"), str(R)]
from modulus.web import create_app
from modulus import demo, db as dbm, pdfdoc, showcase as sc, submissions as subm, service


# ------------------------------------------------------------------ küçük WebSocket / CDP istemcisi
from browser_cdp import CDP


# ------------------------------------------------------------------ veri
tmp = Path(tempfile.mkdtemp())
app = create_app(tmp, demo=True)
demo.seed(app.config["DB"], tmp)
d = dbm.connect(app.config["DB"])
store = app.config["STORAGE"]


def make_pdf(title, pages):
    doc = pdfdoc.Doc(size=pdfdoc.A4_LANDSCAPE, title=title)
    rnd = random.Random(title)
    for i, size in enumerate(pages, 1):
        p = doc.page(size)
        w, h = size
        p.rect(0, 0, w, h, fill="#FFFFFF")
        for _ in range(14):
            x, y = rnd.uniform(0, w * .8), rnd.uniform(0, h * .7)
            p.rect(x, y, rnd.uniform(30, w * .3), rnd.uniform(30, h * .3),
                   fill=rnd.choice(["#16181D", "#B8430E", "#1E3A8A", "#D5D1C6", "#E4E9F6", "#1F6B45"]))
        p.line(40, 60, w - 40, 60, lw=2)
        p.text(40, h - 70, f"{title}", size=34, bold=True)
        p.text(40, 30, f"Pafta {i}/{len(pages)}", size=14)
    return doc.bytes()


A3L, A3P, A1L = (1190.55, 841.89), (841.89, 1190.55), (2383.94, 1683.78)
# Tek yürütücülü bir grup: STD II · C (Hoca 6)
grp = d.execute("select g.id, g.course_id from groups g join courses c on c.id=g.course_id "
                "where c.studio='II' and g.code='C'").fetchone()
teacher = d.execute("select user_id from group_teachers where group_id=?", (grp["id"],)).fetchone()[0]
ens = d.execute("select e.*, s.number from enrollments e join students s on s.id=e.student_id "
                "where e.group_id=? and e.absent=0 order by e.id limit 3", (grp["id"],)).fetchall()
pdfs = [make_pdf("Kıyıda konut", [A1L, A3L, A3P]), make_pdf("Avlulu yapı", [A3P, A3P]),
        b"%PDF-1.4\n% bozuk dosya: nesne yok\n" + b"0" * 4000 + b"\n%%EOF\n"]
for e, data in zip(ens, pdfs):
    saved = store.save_pdf(io.BytesIO(data), f"{e['course_id']}/{e['id']}", "final", 50 * 1024 * 1024)
    subm.record(d, e, "final", saved, "final.pdf", False)
    sc.toggle(d, e["id"], "sergi", teacher)
    sc.toggle(d, e["id"], "bulten", teacher)
d.commit()
cid = grp["course_id"]
print("kayıtlar", [e["id"] for e in ens], "ders", cid)

# ------------------------------------------------------------------ sunucu + Chrome
from waitress import create_server
srv = create_server(app, host="127.0.0.1", port=0, threads=4)
port = srv.effective_port
threading.Thread(target=srv.run, daemon=True).start()
base = f"http://127.0.0.1:{port}"
prof = tempfile.mkdtemp()
chrome = subprocess.Popen([os.environ.get("CHROME", r"C:/Program Files/Google/Chrome/Application/chrome.exe"), "--headless=new", "--disable-gpu",
                           "--remote-debugging-port=9339", f"--user-data-dir={prof}", "--no-first-run", "about:blank"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(50):
        try:
            tabs = json.loads(urllib.request.urlopen("http://127.0.0.1:9339/json").read())
            page = next(t for t in tabs if t["type"] == "page")
            break
        except Exception:
            time.sleep(0.2)
    c = CDP(page["webSocketDebuggerUrl"])
    c.send("Page.enable"); c.send("Runtime.enable")
    c.go(base + "/giris", 0.2)
    ok = c.js(f"""(async () => {{
        const csrf = document.querySelector('input[name=csrf]').value;
        const r = await fetch('/giris', {{method: 'POST', body: new URLSearchParams({{csrf, uid: '{teacher}', mode: 'yurutucu'}})}});
        return r.status; }})()""")
    print("giriş", ok)
    t0 = time.time()
    c.go(f"{base}/studyo/{cid}/sonuclar", 0.5)
    # önizleme kuyruğu sayfa açıkken çalışır; durum veritabanından izlenir
    ro = sqlite3.connect(app.config["DB"])
    for _ in range(240):
        st = ro.execute(f"select enrollment_id, status, pages, warning, error from preview_state "
                        f"where enrollment_id in ({','.join(str(e['id']) for e in ens)})").fetchall()
        if len(st) == 3:
            break
        time.sleep(0.5)
    print("önizleme süresi", round(time.time() - t0, 1), "s")
    for s in st:
        print("  ", s)
    time.sleep(2.5)  # sayfa kendini yeniler
    c.shot(OUT / "1_sonuclar.png", 1300, 900, full=True)
    nprev = ro.execute("select size, count(*), sum(bytes), max(width), max(height) from previews group by size").fetchall()
    print("görseller", nprev)
    # kapak sayfasını değiştir (ilk proje: 2. sayfa)
    c.js(f"""(async () => {{ const sel = document.querySelector('.sc[data-eid="{ens[0]['id']}"] .sc-page');
        sel.value = '2'; sel.dispatchEvent(new Event('change', {{bubbles: true}})); await new Promise(r => setTimeout(r, 700)); }})()""")
    print("kapak", ro.execute("select cover from showcase where enrollment_id=?", (ens[0]["id"],)).fetchone())
    # tek tık geri al / yeniden ekle (JSON yolu)
    lab = c.js(f"""(async () => {{ const b = document.querySelector('.sc[data-eid="{ens[1]['id']}"] .sc-btn');
        b.click(); await new Promise(r => setTimeout(r, 700)); const t1 = b.textContent;
        b.click(); await new Promise(r => setTimeout(r, 700)); return [t1, b.textContent]; }})()""")
    print("tek tık", lab)

    # yönetici olarak: yayımla (sunucudaki işlev; arayüz testi test_v09'da)
    admin = ro.execute("select id from users where username='yonetici'").fetchone()[0]
    c.go(base + "/giris", 0.2)
    print("yönetici giriş", c.js(f"""(async () => {{ const csrf = document.querySelector('input[name=csrf]').value;
        const r = await fetch('/giris', {{method: 'POST', body: new URLSearchParams({{csrf, uid: '{admin}', mode: 'admin'}})}});
        return r.status; }})()"""))
    c.go(base + "/sergi-yonetimi?tum=1", 0.8)
    c.shot(OUT / "2_yonetim.png", 1300, 900, full=True)
    key = dbm.term_key(d.execute("select term from courses where id=?", (cid,)).fetchone()[0])
    res = c.js(f"""(async () => {{ const f = [...document.querySelectorAll('form.sg-publish')].find(x => x.term.value === '{key}');
        f.querySelector('[name=checked]').checked = true; f.submit(); }})()""", await_promise=False)
    time.sleep(1.5)
    print("yayın", ro.execute("select term_key, status from exhibitions").fetchall(),
          ro.execute("select enrollment_id, cover, pages from exhibition_items").fetchall())
    c.shot(OUT / "3_yonetim_yayinda.png", 1300, 900, full=False)
    c.js("""(async () => { const csrf = document.querySelector('input[name=csrf]').value;
        await fetch('/cikis', {method: 'POST', body: new URLSearchParams({csrf})}); })()""")
    # kamuya açık sergi (giriş yok)
    c.go(base + "/sergi", 1.5)
    html = c.js("document.documentElement.outerHTML")
    print("kamu sayfası: numara sızıntısı", any(e["number"] in html for e in ens), "/teslim" in html, "submission" in html)
    c.shot(OUT / "4_sergi.png", 1300, 900)
    c.js("document.querySelector('.sx-img').click()", await_promise=False)
    time.sleep(1.5)
    c.shot(OUT / "5_lightbox.png", 1300, 900)
    c.js("document.querySelector('[data-act=info]').click(); document.querySelector('[data-act=next-page]').click()", False)
    time.sleep(1.2)
    c.shot(OUT / "6_lightbox_kunye.png", 1300, 900)
    print("sayaç", c.js("document.getElementById('sx-count').textContent"))
    c.js("document.querySelector('[data-act=zoom]').click()", False)
    time.sleep(0.8)
    c.shot(OUT / "7_zoom.png", 1300, 900)
    c.js("document.querySelector('[data-act=close]').click()", False)
    c.go(base + "/sergi", 1.2)
    c.shot(OUT / "8_sergi_mobil.png", 390, 844)
    print("konsol hataları", [e for e in c.events if e.get("method") == "Runtime.exceptionThrown"][:3])
    # Katalog ve bülten paketi (aynı veritabanı, test istemcisi)
    import re, shutil, zipfile
    tc = app.test_client()
    t = re.search(r'name="csrf" value="([^"]+)"', tc.get("/giris").text).group(1)
    tc.post("/giris", data={"csrf": t, "uid": admin, "mode": "admin"})
    r = tc.get("/bulten/katalog.pdf?tum=1"); print("katalog", r.status_code, len(r.data), r.headers.get("X-Modulus-Uyari"))
    (OUT / "katalog.pdf").write_bytes(r.data)
    r = tc.get("/bulten/bulten.zip?tum=1"); data = b"".join(r.response) if not r.data else r.data
    (OUT / "bulten.zip").write_bytes(data)
    print("zip", r.status_code, zipfile.ZipFile(io.BytesIO(data)).namelist())
    shutil.copytree(store.root / "onizleme", OUT / "onizleme", dirs_exist_ok=True)
finally:
    chrome.kill()
    srv.close()
print(OUT)
