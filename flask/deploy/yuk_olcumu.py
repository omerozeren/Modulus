"""MODULUS yük ölçümü: sunucuda (ör. Raspberry Pi) istek başına süreyi ölçer.

Kullanım:  python3 deploy/yuk_olcumu.py [dönem sayısı, varsayılan 8]
Geçici bir klasörde, her dönem 3 stüdyo × 80 öğrenci olacak şekilde puanlanmış örnek veri kurar.
Gerçek verilere dokunmaz.
"""
import argparse
import hashlib
import json
import random
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor"))
sys.path.insert(0, str(ROOT))
from modulus import db as dbm, rules, service  # noqa: E402
from modulus.demo import PEOPLE, STUDIOS  # noqa: E402
from modulus.web import create_app  # noqa: E402

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("terms", nargs="?", type=int, default=8)
parser.add_argument("--active-terms", type=int, help="Son kaç dönem açık kalsın? Varsayılan tüm dönemler.")
args = parser.parse_args()
N_TERMS = args.terms
active_terms = N_TERMS if args.active_terms is None else args.active_terms
if not 1 <= active_terms <= N_TERMS:
    parser.error("Açık dönem sayısı 1 ile toplam dönem sayısı arasında olmalıdır.")
N_ST = 80
tmp = Path(tempfile.mkdtemp(prefix="modulus_olcum_"))
try:
    app = create_app(tmp, demo=True)
    d = dbm.connect(app.config["DB"])
    d.execute("insert into users(username,name,role) values('k','Koordinatör','admin')")
    rng = random.Random(1)
    t0 = time.perf_counter()
    for t in range(N_TERMS):
        for k, s in enumerate(list(STUDIOS)[:3]):
            p = STUDIOS[s]
            roster = "\n".join(f"{t:02d}{k}{i:03d};Ö {i};{'ABCDE'[i % 5]}" for i in range(N_ST))
            cid, _ = service.create_course(d, term=f"Dönem {t}", studio=s, crit={x: p[x] for x in p}, pass_mark=50,
                                           diff_threshold=0, people=PEOPLE, students=roster, actor=1, demo=True, seed=t)
            if t < N_TERMS - active_terms:
                d.execute("update courses set closed=1 where id=?", (cid,))
            for r in d.execute("select r.id, r.user_id, e.group_id from reviews r join enrollments e "
                               "on e.id=r.enrollment_id where e.course_id=?", (cid,)).fetchall():
                lv = [rng.randint(0, 4) for _ in p["labels"]]
                uid = r["user_id"] or d.execute("select user_id from group_teachers where group_id=?",
                                                (r["group_id"],)).fetchone()[0]
                d.execute("update reviews set levels=?, score=?, user_id=?, locked_at=datetime('now') where id=?",
                          (json.dumps(lv), rules.score(lv, p["weights"]), uid, r["id"]))
    d.commit()
    last = d.execute("select max(id) from courses").fetchone()[0]
    print(f"Veri: {last} stüdyo, {last * N_ST} kayıt, {last * N_ST * 3} görüş (kurulum {time.perf_counter() - t0:.0f} sn)")
    print(f"Açık dönem: {active_terms}/{N_TERMS}")
    teacher = d.execute("select id from users where name='Hoca 4'").fetchone()[0]

    def client(uid):
        c = app.test_client()
        tok = re.search(r'name="csrf" value="([^"]+)"', c.get("/giris").text).group(1)
        c.post("/giris", data={"csrf": tok, "uid": uid})
        return c

    def timeit(c, url, n=5):
        c.get(url)
        s = time.perf_counter()
        for _ in range(n):
            assert c.get(url).status_code == 200, url
        return (time.perf_counter() - s) / n * 1000

    admin, hoca = client(1), client(teacher)
    for who, c, url in [("koord", admin, "/"), ("koord", admin, f"/studyo/{last}"), ("koord", admin, "/miak"),
                        ("koord", admin, f"/studyo/{last}/miak.zip"), ("hoca", hoca, "/"),
                        ("hoca", hoca, f"/studyo/{last}/grubum"), ("hoca", hoca, f"/studyo/{last}/dosyalar")]:
        print(f"{who:6} {url:28} {timeit(c, url):8.1f} ms")
    s = time.perf_counter()
    hashlib.pbkdf2_hmac("sha256", b"parola", b"tuz12345", 600000)
    print(f"giriş parola kontrolü           {(time.perf_counter() - s) * 1000:8.0f} ms")

    rows = [r[0] for r in d.execute("select r.id from reviews r join enrollments e on e.id=r.enrollment_id "
                                    "join courses c on c.id=e.course_id where c.closed=0 and r.locked_at is not null limit 400")]
    d.execute("update reviews set locked_at=null where id in (%s)" % ",".join(map(str, rows)))
    d.commit()
    lat, errs = [], []

    def worker(chunk):
        for rid in chunk:
            c = dbm.connect(app.config["DB"])
            s = time.perf_counter()
            try:
                c.execute("update reviews set locked_at=current_timestamp where id=? and locked_at is null", (rid,))
                c.execute("insert into audit(user_id,action,detail) values(1,'x','y')")
                c.commit()
            except Exception as ex:  # noqa: BLE001
                errs.append(ex)
            lat.append(time.perf_counter() - s)
            c.close()

    ths = [threading.Thread(target=worker, args=(rows[i::8],)) for i in range(8)]
    s = time.perf_counter()
    for th in ths:
        th.start()
    for th in ths:
        th.join()
    el = time.perf_counter() - s
    lat.sort()
    print(f"8 iş parçacığından yazma: {len(rows) / el:.0f} görüş/sn, p95 {lat[int(len(lat) * .95)] * 1000:.1f} ms, "
          f"hata {len(errs)}")
    d.close()
finally:
    shutil.rmtree(tmp, ignore_errors=True)
