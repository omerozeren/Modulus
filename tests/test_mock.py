"""Mock verilerle kapsamlı testler.

Çalıştırma:  python -m unittest discover tests -v

Her test geçici bir klasörde, tamamen uydurma (kurgusal) bir stüdyo kurar:
  4 grup (A: 2 hoca, B/C/D: 1'er hoca), 16 öğrenci, 1 hakem ve stüdyoya bağlı olmayan 1 hoca.
"""
import csv
import io
import json
import re
import sys
import tempfile
import unittest
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor"))
sys.path.insert(0, str(ROOT))

from werkzeug.security import generate_password_hash  # noqa: E402

from modulus import db as dbm  # noqa: E402
from modulus import demo as demo_mod  # noqa: E402
from modulus import files as fs  # noqa: E402
from modulus import rules, service  # noqa: E402
from modulus.web import create_app  # noqa: E402

# ---------------------------------------------------------------------------- mock veri
CRIT = {"topic": "Mock konut", "labels": ["Bağlam", "Konsept", "İşlev", "Mekân", "Teknik", "Çevre", "İfade"],
        "weights": [10, 15, 20, 20, 15, 10, 10], "critical": [2, 3], "desc": [""] * 7}
# Hocalar kimlikleriyle (e-posta) yazılır: aynı kişi başka bir dönemde de aynı hesaba bağlanır.
EMAIL = {"Ayşe Kaya": "ayse.kaya", "Burak Çelik": "burak.celik", "Cem Doğan": "cem.dogan", "Deniz Ekin": "deniz.ekin",
         "Ece Fırat": "ece.firat"}
P = {n: f"{n} <{e}@mock.edu.tr>" for n, e in EMAIL.items()}
PEOPLE = (f"A;{P['Ayşe Kaya']}, {P['Burak Çelik']}\nB;{P['Cem Doğan']}\nC;{P['Deniz Ekin']}\n"
          f"D;{P['Ece Fırat']}")
GROUP_OF = {"Ayşe Kaya": "A", "Burak Çelik": "A", "Cem Doğan": "B", "Deniz Ekin": "C", "Ece Fırat": "D"}
STUDENTS = "\n".join(f"24{i:04d};Mock Öğrenci {i};{'ABCD'[i % 4]}" for i in range(1, 17))
ADMIN_PW = "mock-koordinator-parolasi"
FAST_HASH = "pbkdf2:sha256:1000"  # testler hızlı olsun diye; uygulama 600000 tur kullanır
L = len(CRIT["labels"])


def tok(html: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


class Mock:
    """Geçici klasörde uygulama + mock veritabanı. Temizlik unittest'in addCleanup sırasıyla yapılır."""

    def __init__(self, tc: unittest.TestCase, demo: bool = True):
        self.tc = tc
        self.demo = demo
        tmp = tempfile.TemporaryDirectory()
        tc.addCleanup(tmp.cleanup)  # en son çalışır (LIFO)
        self.dir = Path(tmp.name)
        self.app = create_app(self.dir, demo=demo)
        self.d = dbm.connect(self.app.config["DB"])
        tc.addCleanup(self.d.close)
        self.d.execute("insert into users(username,name,role,pw_hash) values('koord','Mock Koordinatör','admin',?)",
                       (generate_password_hash(ADMIN_PW, method=FAST_HASH),))
        self.admin = self.uid("Mock Koordinatör")
        self.cid, _ = service.create_course(
            self.d, term="2027 Güz", studio="III", crit=CRIT, pass_mark=50, diff_threshold=0,
            people=PEOPLE, students=STUDENTS, actor=self.admin, demo=True, seed=4)
        self.mod = service.ensure_teacher(self.d, "Mod Hoca", True)[0]
        self.outsider = service.ensure_teacher(self.d, "Yabancı Hoca", True)[0]
        self.d.execute("insert into moderators values(?,?)", (self.cid, self.mod))
        self.d.commit()

    # --- veri yardımcıları
    def uid(self, name):
        return self.d.execute("select id from users where name=?", (name,)).fetchone()[0]

    def course(self, cid=None):
        return self.d.execute("select * from courses where id=?", (cid or self.cid,)).fetchone()

    def enrollments(self, group=None, cid=None):
        sql = ("select e.*, g.code, s.number from enrollments e join groups g on g.id=e.group_id "
               "join students s on s.id=e.student_id where e.course_id=?")
        args = [cid or self.cid]
        if group:
            sql += " and g.code=?"
            args.append(group)
        return self.d.execute(sql + " order by e.id", args).fetchall()

    def reviews(self, eid):
        return {r["role"]: r for r in self.d.execute("select * from reviews where enrollment_id=?", (eid,))}

    def lock(self, rid, levels, uid=None):
        r = self.d.execute("select r.*, e.group_id from reviews r join enrollments e on e.id=r.enrollment_id "
                           "where r.id=?", (rid,)).fetchone()
        uid = uid or r["user_id"] or self.d.execute(
            "select user_id from group_teachers where group_id=? order by user_id", (r["group_id"],)).fetchone()[0]
        self.d.execute("update reviews set levels=?, score=?, user_id=?, locked_at=datetime('now') where id=?",
                       (json.dumps(levels), rules.score(levels, CRIT["weights"]), uid, rid))
        self.d.commit()

    def score(self, eid, team, ext1, ext2):
        rv = self.reviews(eid)
        for role, lv in (("Ekip", team), ("Dış 1", ext1), ("Dış 2", ext2)):
            if lv is not None:
                self.lock(rv[role]["id"], lv)

    def results(self):
        return service.course_results(self.d, self.course())

    def item(self, eid):
        return next(x for x in self.results() if x["e"]["id"] == eid)

    # --- web yardımcıları
    def client(self, who=None, password=None, mode=None):
        c = self.app.test_client()
        if who is not None:
            t = tok(c.get("/giris").text)
            extra = {"mode": mode} if mode else {}
            if self.demo:
                r = c.post("/giris", data={"csrf": t, "uid": who, **extra})
            else:
                u = self.d.execute("select username from users where id=?", (who,)).fetchone()[0]
                r = c.post("/giris", data={"csrf": t, "username": u, "password": password, **extra})
            self.tc.assertEqual(r.status_code, 302, "giriş başarısız")
        return c

    def post(self, c, url, data=None, page=None, **kw):
        """Önce sayfadan CSRF jetonunu alır, sonra gönderir."""
        t = tok(c.get(page or "/parola", follow_redirects=True).text)
        return c.post(url, data={"csrf": t, **(data or {})}, **kw)


def levels(v):
    return [v] * L


# ============================================================================ kurallar: uç durumlar
class RulesEdgeCases(unittest.TestCase):
    def test_validate_criteria(self):
        ok = rules.validate_criteria({**CRIT, "desc": ["x"], "critical": ["3", 3, 2]})
        self.assertEqual(ok["critical"], [2, 3])  # tekrar eden/str değerler normalize edilir
        self.assertEqual(ok["desc"], ["x"] + [""] * 6)  # eksik açıklamalar doldurulur
        bad = [
            {**CRIT, "labels": ["A", "B"], "weights": [50, 50]},  # 3'ten az ölçüt
            {**CRIT, "labels": ["A"] * 7},  # tekrarlı ad
            {**CRIT, "labels": ["A", "", "C", "D", "E", "F", "G"]},  # boş ad
            {**CRIT, "weights": [10, 15, 20, 20, 15, 10, 9]},  # toplam 99
            {**CRIT, "weights": [0, 25, 20, 20, 15, 10, 10]},  # ağırlık 0
            {**CRIT, "critical": [7]},  # geçersiz kritik
            {**CRIT, "weights": [10, 15, 20]},  # sayı uyuşmazlığı
        ]
        for c in bad:
            with self.subTest(c=c), self.assertRaises(ValueError):
                rules.validate_criteria(c)

    def test_score_and_needs_note(self):
        self.assertEqual(rules.score([4, 0, 4, 0, 4, 0, 4], CRIT["weights"]), 55.0)
        with self.assertRaises(ValueError):
            rules.score([1, 2], CRIT["weights"])
        self.assertTrue(rules.needs_note([4, 4, 1, 4, 4, 4, 4], CRIT["critical"]))
        self.assertFalse(rules.needs_note([0, 0, 2, 2, 0, 0, 0], CRIT["critical"]))

    def test_safe_url(self):
        self.assertEqual(rules.safe_url("  "), "")
        self.assertEqual(rules.safe_url(" https://ornek.edu/p?id=1 "), "https://ornek.edu/p?id=1")
        for u in ("javascript:alert(1)", "ftp://x.y", "https://a b.c", 'https://x.y/"onload', "https://x/" + "a" * 500):
            with self.subTest(u=u[:30]), self.assertRaises(ValueError):
                rules.safe_url(u)

    def test_parse_people(self):
        self.assertEqual(rules.parse_people("A\tX,  Y  Z\n\nB\tW\nC\tV"),
                         [("A", ["X", "Y Z"]), ("B", ["W"]), ("C", ["V"])])
        self.assertEqual(rules.parse_people("A;X"), [("A", ["X"])])  # v0.5: tek grup, tek yürütücü olabilir
        for txt in ("A;X\na;Y\nB;Z",  # aynı grup (büyük/küçük harf)
                    "A;X\nB;x\nC;Y",  # aynı hoca iki grupta
                    "",  # hiç grup yok
                    "A;X;Y\nB;Z\nC;W",  # fazla sütun
                    "A; , \nB;Z\nC;W"):  # boş hoca listesi
            with self.subTest(txt=txt), self.assertRaises(ValueError):
                rules.parse_people(txt)

    def test_parse_students(self):
        st = rules.parse_students("Öğrenci No;Ad;Grup\n7\tZeynep\ta\n8;B", {"A", "B"})
        self.assertEqual(st, [("7", "Zeynep", "A", ""), ("8", "", "B", "")])
        for txt in ("1;Ali;A\n1;Veli;A",  # tekrar numara
                    "AB-1;Ali;A\nab-1;Veli;A",  # büyük/küçük harf duyarsız tekrar
                    "12 34;Ali;A",  # boşluklu numara
                    "1$;Ali;A",  # geçersiz karakter
                    "1;Ali;A;Fazla;Sütun",
                    "",
                    "x" * 33 + ";Ali;A"):  # 32 karakterden uzun
            with self.subTest(txt=txt[:20]), self.assertRaises(ValueError):
                rules.parse_students(txt, {"A"})
        long = rules.parse_students("1;" + "Ç" * 150 + ";A", {"A"})
        self.assertEqual(len(long[0][1]), 100)  # ad 100 karaktere kısaltılır

    def test_flags_diff_threshold_and_grades(self):
        ops = [{"score": 40.0, "levels": levels(2)}, {"score": 70.0, "levels": levels(3)},
               {"score": 70.0, "levels": levels(3)}]
        self.assertEqual(rules.flags(ops, [], CRIT["labels"], 30, diff_threshold=30), ["Görüşler arası fark 30 puan (eşik 30)"])
        self.assertEqual(rules.flags(ops, [], CRIT["labels"], 30, diff_threshold=31), [])
        self.assertEqual(rules.flags(ops[:2], [], CRIT["labels"], 50), [])  # 3 görüş yoksa uyarı yok
        self.assertIsNone(rules.vize(None, 50))
        self.assertEqual(rules.term_grade(None, 80, 40, 35), {"grade": None, "below_min": False})
        self.assertEqual(rules.term_grade(80, None, 40, 35), {"grade": None, "below_min": False})
        self.assertEqual(rules.term_grade(50, 50, 0, 0)["grade"], 50.0)
        self.assertEqual(rules.term_grade(100, 0, 100, 0)["grade"], 100.0)

    def test_assign_external_two_groups(self):
        with self.assertRaises(ValueError):
            rules.assign_external([(1, 1)], {1: [10]})  # tek grup
        with self.assertRaises(ValueError):
            rules.assign_external([(1, 1)], {1: [10], 2: [20]})  # diğer grupta tek hoca
        # İki grup: iki dış görüş de diğer gruptan, iki ayrı hocadan gelir; yük dengelenir.
        st = [(i, 1 + i % 2) for i in range(8)]
        res = rules.assign_external(st, {1: [10, 11], 2: [20, 21]}, seed=2)
        for sid, gid in st:
            self.assertEqual(set(res[sid]), {20, 21} if gid == 1 else {10, 11})
        # Üç grup varken farklı gruplardan çift tercih edilir.
        res = rules.assign_external([(1, 1), (2, 1)], {1: [10], 2: [20, 21], 3: [30]}, seed=4)
        for pair in res.values():
            self.assertIn(30, pair)
        # Rastgele tohum aynıysa atama aynıdır (tekrarlanabilirlik).
        st = [(i, 1 + i % 3) for i in range(12)]
        gt = {1: [10], 2: [20], 3: [30]}
        self.assertEqual(rules.assign_external(st, gt, seed=9), rules.assign_external(st, gt, seed=9))


class FileHelpers(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def test_store_and_clean_name(self):
        stored, name, size = fs.store(self.root, 3, "..\\..\\Pafta<1>.PDF", b"%PDF-1.4 mock")
        self.assertRegex(stored, r"^3/[0-9a-f]{32}\.pdf$")
        self.assertEqual(name, "Pafta1.PDF")
        self.assertEqual(size, 13)
        self.assertEqual((self.root / "dosyalar" / stored).read_bytes(), b"%PDF-1.4 mock")
        self.assertEqual(fs.clean_name("<>"), "dosya")
        self.assertEqual(len(fs.clean_name("a" * 300 + ".pdf")), 120)
        with self.assertRaises(ValueError):
            fs.store(self.root, 3, "virus.exe", b"MZ")
        with self.assertRaises(ValueError):
            fs.store(self.root, 3, "uzantisiz", b"x")
        with self.assertRaises(ValueError):
            fs.store(self.root, 3, "bos.pdf", b"")

    def test_path_of_blocks_traversal(self):
        with self.assertRaises(ValueError):
            fs.path_of(self.root, "../../secret.key")
        self.assertTrue(str(fs.path_of(self.root, "1/a.pdf")).endswith("a.pdf"))

    def test_human_size(self):
        self.assertEqual(fs.human_size(512), "512 B")
        self.assertEqual(fs.human_size(2048), "2.0 KB")
        self.assertEqual(fs.human_size(5 * 1024 ** 3), "5.0 GB")


# ============================================================================ servis katmanı
class ServiceWithMockData(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)

    def test_review_assignment_invariants(self):
        m = self.m
        enr = m.enrollments()
        self.assertEqual(len(enr), 16)
        tgroup = {m.uid(n): g for n, g in GROUP_OF.items()}
        ext_load = Counter()
        for e in enr:
            rv = m.reviews(e["id"])
            self.assertEqual(set(rv), {"Ekip", "Dış 1", "Dış 2"})
            self.assertIsNone(rv["Ekip"]["user_id"])
            a, b = rv["Dış 1"]["user_id"], rv["Dış 2"]["user_id"]
            self.assertNotEqual(tgroup[a], e["code"])
            self.assertNotEqual(tgroup[b], e["code"])
            self.assertNotEqual(tgroup[a], tgroup[b])
            ext_load.update([a, b])
        self.assertEqual(sum(ext_load.values()), 32)
        self.assertEqual(set(ext_load), set(tgroup))  # her hoca en az bir dış görüş alır

    def test_statuses_summary_and_term_grade(self):
        m = self.m
        e = [x["id"] for x in m.enrollments()]
        m.score(e[0], levels(3), levels(3), levels(3))  # 75 · Tamam
        m.score(e[1], levels(3), levels(1), levels(1))  # 75/25/25 → sınırın iki yanı
        m.score(e[2], levels(3), levels(3), None)  # eksik
        m.score(e[3], levels(3), levels(3), [3, 3, 1, 3, 3, 3, 3])  # geçiyor ama kritik ölçüt düşük
        m.d.execute("update enrollments set absent=1 where id=?", (e[4],))
        m.d.execute("update enrollments set vize1=60, vize2=70 where id=?", (e[0],))
        m.d.commit()
        r = {it["e"]["id"]: it for it in m.results()}
        self.assertEqual((r[e[0]]["status"], r[e[0]]["final"], r[e[0]]["vize"], r[e[0]]["term"]),
                         ("Tamam", 75.0, 65.0, 71.0))
        self.assertEqual(r[e[1]]["status"], "Hakemde")
        self.assertIn("Görüşler geçme sınırının iki yanında", r[e[1]]["flags"])
        self.assertEqual((r[e[2]]["status"], r[e[2]]["done"]), ("Eksik", 2))
        self.assertEqual(r[e[3]]["status"], "Hakemde")
        self.assertIn("İşlev: geçiyor ama 1 görüş kritik ölçütü yetersiz buldu", r[e[3]]["flags"])
        self.assertEqual(r[e[4]]["status"], "Devamsız")
        s = service.summary(list(r.values()), 50)
        self.assertEqual(s["count"], {"Eksik": 12, "Hakemde": 2, "Hakem kararı": 0, "Tamam": 1, "Devamsız": 1})
        self.assertEqual((s["n"], s["graded"], s["with_term"], s["passed"], s["avg"]), (16, 1, 1, 1, 75.0))

    def test_final_min_blocks_pass(self):
        m = self.m
        e = m.enrollments()[0]["id"]
        low = [0, 0, 2, 2, 0, 0, 0]  # kritik ölçütler asgari, diğerleri kanıt yok → final 20
        m.score(e, low, low, low)
        m.d.execute("update enrollments set vize1=100, vize2=100 where id=?", (e,))
        m.d.execute("update courses set pass_mark=50, vize_weight=60, final_min=35 where id=?", (m.cid,))
        m.d.commit()
        it = m.item(e)
        self.assertEqual((it["status"], it["final"]), ("Tamam", 20.0))
        self.assertEqual(it["term"], 68.0)  # ortalama geçer...
        self.assertTrue(it["below_min"])  # ...ama final barajının altında
        self.assertEqual(service.summary(m.results(), 50)["passed"], 0)

    def test_manual_flag_decision_and_changed(self):
        m = self.m
        e = m.enrollments()[0]["id"]
        m.score(e, levels(3), levels(3), levels(3))
        m.d.execute("update enrollments set manual_flag=1 where id=?", (e,))
        m.d.commit()
        it = m.item(e)
        self.assertEqual((it["status"], it["flags"]), ("Hakemde", ["Koordinatör incelemeye aldı"]))
        m.d.execute("insert into decisions(enrollment_id,user_id,final,reason) values(?,?,?,?)",
                    (e, m.mod, 80, "mock gerekçe"))
        m.d.commit()
        it = m.item(e)
        self.assertEqual((it["status"], it["final"]), ("Hakem kararı", 80))
        self.assertEqual(service.summary(m.results(), 50)["changed"], 1)

    def test_eligible_moderators(self):
        m = self.m
        ayse = m.uid("Ayşe Kaya")
        m.d.execute("insert into moderators values(?,?)", (m.cid, ayse))
        m.d.commit()
        for it in m.results():
            elig = service.eligible_moderators(m.d, m.cid, it)
            raters = {r["user_id"] for r in it["ops"].values() if r["user_id"]}
            self.assertIn(m.mod, elig)
            if it["e"]["group_code"] == "A" or ayse in raters:
                self.assertNotIn(ayse, elig)
            else:
                self.assertIn(ayse, elig)

    def test_rater_report_with_biased_team(self):
        m = self.m
        for e in m.enrollments():
            m.score(e["id"], levels(4), levels(2), levels(2))  # ekip 100, dış görüşler 50
        rep = rules.rater_report(service.rater_rows(m.results()))
        self.assertEqual({g: v["dev"] for g, v in rep["groups"].items()}, {"A": 50, "B": 50, "C": 50, "D": 50})
        self.assertEqual({g: v["n"] for g, v in rep["groups"].items()}, {"A": 4, "B": 4, "C": 4, "D": 4})

    def test_add_student(self):
        m = self.m
        eid = service.add_student(m.d, m.course(), "249999", "Geç Kayıt", " b ", m.admin, "https://ornek.edu/p")
        e = m.d.execute("select e.*, g.code from enrollments e join groups g on g.id=e.group_id where e.id=?",
                        (eid,)).fetchone()
        self.assertEqual((e["code"], e["label"], e["project_url"]), ("B", "Öğrenci 17", "https://ornek.edu/p"))
        rv = m.reviews(eid)
        tgroup = {m.uid(n): g for n, g in GROUP_OF.items()}
        a, b = rv["Dış 1"]["user_id"], rv["Dış 2"]["user_id"]
        self.assertTrue(tgroup[a] != "B" and tgroup[b] != "B" and tgroup[a] != tgroup[b])
        with self.assertRaises(ValueError):
            service.add_student(m.d, m.course(), "249999", "", "C", m.admin)  # zaten kayıtlı
        with self.assertRaises(ValueError):
            service.add_student(m.d, m.course(), "249998", "X", "Z", m.admin)  # grup yok
        with self.assertRaises(ValueError):
            service.add_student(m.d, m.course(), "249997", "X", "A", m.admin, "javascript:x")

    def test_student_history_across_courses(self):
        m = self.m
        m.score(m.enrollments()[0]["id"], levels(3), levels(3), levels(3))
        service.create_course(m.d, term="2028 Bahar", studio="IV", crit=CRIT, pass_mark=50, diff_threshold=0,
                              people=PEOPLE, students="240001;;A\n240002;B\n240003;Yeni Ad;C", actor=m.admin,
                              demo=True, seed=1)
        m.d.commit()
        st, hist = service.student_history(m.d, "240001")
        self.assertEqual(st["name"], "Mock Öğrenci 1")  # boş ad eski adı silmez
        self.assertEqual([h["course"]["studio"] for h in hist], ["III", "IV"])
        self.assertEqual(hist[0]["item"]["status"], "Tamam")
        self.assertEqual(hist[0]["per"], [3.0] * L)
        self.assertEqual(hist[1]["per"], [None] * L)
        # v0.5: numara kimliktir; var olan kaydın adı sessizce başka bir adla değiştirilmez (eski sonuçlar başka
        # bir kişiye bağlanmasın). Boş ad ise tamamlanır.
        self.assertEqual(service.student_history(m.d, "240003")[0]["name"], "Mock Öğrenci 3")
        self.assertEqual(service.student_history(m.d, "yok"), (None, []))
        # Ekip hocası kendi adıyla yeniden kullanılır, yeni hesap açılmaz
        self.assertEqual(m.d.execute("select count(*) from users where name='Cem Doğan'").fetchone()[0], 1)

    def test_create_course_validation(self):
        m = self.m
        base = dict(term="2029 Güz", studio="V", crit=CRIT, pass_mark=50, diff_threshold=0, people=PEOPLE,
                    students=STUDENTS, actor=m.admin, demo=True)
        for over in ({"term": "  "}, {"pass_mark": 0}, {"pass_mark": 100}, {"term": "2027 Güz", "studio": "III"},
                     {"students": "1;Ali;Q"}, {"people": "A;X\nB;Y"}, {"crit": {**CRIT, "weights": [1] * 7}},
                     {"submission_url": "javascript:x"}):
            with self.subTest(over=str(over)[:40]), self.assertRaises(ValueError):
                service.create_course(m.d, **{**base, **over})
            m.d.rollback()
        self.assertEqual(m.d.execute("select count(*) from courses").fetchone()[0], 1)

    def test_units_and_miak_selection(self):
        m = self.m
        service.set_units(m.d, m.cid, "a + b", m.admin)
        self.assertEqual(set(service.units(m.d, m.cid)), {"A+B", "C", "D"})
        for bad in ("A", "A,Z", "A,B\nB,C"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                service.set_units(m.d, m.cid, bad, m.admin)
        # Her öğrenciye farklı not: grup içinde sıralama belirgin olsun
        for k, e in enumerate(m.enrollments()):
            lv = levels(k % 5)
            m.score(e["id"], lv, lv, lv)
        sel = service.miak_selection(m.d, m.course())
        self.assertEqual(set(sel), {"A+B", "C", "D"})
        results = m.results()
        for unit, picks in sel.items():
            with self.subTest(unit=unit):
                levels_seen = [lv for p in picks for lv in p["levels"]]
                self.assertEqual(sorted(levels_seen), sorted(service.MIAK_LEVELS))  # her düzey tam bir kez
                self.assertLessEqual(len(picks), 3)  # MiAK: birim başına üç proje (Yüksek, Orta, Sınırda geçer)
                self.assertTrue(all(p["item"]["final"] >= 50 for p in picks))  # hepsi geçen projelerden
                vals = [p["item"]["final"] for p in picks]
                self.assertEqual(vals, sorted(vals, reverse=True))
                self.assertEqual(len({p["item"]["e"]["id"] for p in picks}), len(picks))  # aynı proje iki kez yok
                border = next(p["item"] for p in picks if "Sınırda geçer" in p["levels"])
                self.assertGreaterEqual(border["final"], 50)
                unit_finals = [it["final"] for it in results if it["final"] is not None
                               and (it["e"]["group_code"] in unit.split("+"))]
                self.assertEqual(border["final"], min(f for f in unit_finals if f >= 50))
        service.set_units(m.d, m.cid, "", m.admin)  # birimleri sıfırla
        self.assertEqual(set(service.units(m.d, m.cid)), {"A", "B", "C", "D"})

    def test_miak_single_candidate(self):
        m = self.m
        e = m.enrollments("D")[0]["id"]
        m.score(e, levels(2), levels(2), levels(2))
        sel = service.miak_selection(m.d, m.course())
        self.assertEqual(len(sel["D"]), 1)  # tek proje bütün düzeyleri temsil eder
        self.assertEqual(sel["D"][0]["levels"], list(service.MIAK_LEVELS))
        self.assertEqual(sel["A"], [])

    def test_three_picks_among_passing_projects(self):
        # MiAK seçimi hesap kuralından bağımsızdır; düşük düzeyli projeler hakeme takılmasın diye v1 dönemiyle sınanır.
        def legacy(mm):
            mm.d.execute("update courses set calc='v1' where id=?", (mm.cid,))
            mm.d.commit()
            return mm
        m = legacy(self.m)
        for e, lv in zip(m.enrollments("D"), (1, 2, 3, 4)):  # finaller 25, 50, 75, 100
            m.score(e["id"], levels(lv), levels(lv), levels(lv))
        picks = service.miak_selection(m.d, m.course())["D"]
        got = [(p["level"], p["item"]["final"]) for p in picks]
        # 25 kalan proje seçilmez; geçenler (50, 75, 100) arasından üç düzey
        self.assertEqual(got, [("Yüksek", 100.0), ("Orta", 75.0), ("Sınırda geçer", 50.0)])
        self.assertEqual(service.MIAK_LEVELS, ("Yüksek", "Orta", "Sınırda geçer"))
        # İki geçen varsa ortanca sınırda geçenle aynı projedir
        m3 = legacy(Mock(self))
        for e, lv in zip(m3.enrollments("D"), (1, 2, 4, 0)):
            m3.score(e["id"], levels(lv), levels(lv), levels(lv))
        got = [(p["level"], p["item"]["final"]) for p in service.miak_selection(m3.d, m3.course())["D"]]
        self.assertEqual(got, [("Yüksek", 100.0), ("Orta / Sınırda geçer", 50.0)])
        # Hiç geçen yoksa yalnızca Yüksek ve Orta seçilir
        m2 = legacy(Mock(self))
        for e, lv in zip(m2.enrollments("D"), (1, 0, 1, 0)):
            m2.score(e["id"], levels(lv), levels(lv), levels(lv))
        got = [p["levels"] for p in service.miak_selection(m2.d, m2.course())["D"]]
        self.assertEqual(got, [["Yüksek"], ["Orta"]])
        # Dönem notu varsa final barajı da hesaba katılır: final 25 → baraj altı → geçmez
        e0 = m.enrollments("D")[0]["id"]
        m.d.execute("update enrollments set vize1=100, vize2=100 where id=?", (e0,))
        m.d.commit()
        it = m.item(e0)
        self.assertFalse(service.passes(it, 50))


# ============================================================================ web (deneme kipi)
class WebWithMockData(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self, demo=True)
        self.admin = self.m.client(self.m.admin)

    def test_anonymous_and_security_headers(self):
        c = self.m.app.test_client()
        r = c.get("/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/giris?next=/", r.headers["Location"])
        r = c.get("/saglik")
        self.assertEqual(r.json, {"durum": "çalışıyor"})
        for h, v in {"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}.items():
            self.assertEqual(r.headers[h], v)
        self.assertEqual(c.post("/cikis").status_code, 400)  # CSRF jetonu yok
        self.assertEqual(c.post("/cikis", data={"csrf": "sahte"}).status_code, 400)

    def test_login_redirect_is_not_open(self):
        c = self.m.app.test_client()
        t = tok(c.get("/giris").text)
        r = c.post("/giris?next=//kotu.example/x", data={"csrf": t, "uid": self.m.admin})
        self.assertEqual(r.headers["Location"], "/")
        c = self.m.app.test_client()
        t = tok(c.get("/giris").text)
        r = c.post("/giris?next=/ogrenci", data={"csrf": t, "uid": self.m.admin})
        self.assertEqual(r.headers["Location"], "/ogrenci")

    def test_permission_matrix(self):
        m, cid = self.m, self.m.cid
        teacher = m.client(m.uid("Cem Doğan"))
        outsider = m.client(m.outsider)
        mod = m.client(m.mod)
        admin_only = ["/yeni", "/hesaplar", "/yedek", "/kayitlar", "/ogrenci", f"/studyo/{cid}",
                      f"/studyo/{cid}/csv", f"/studyo/{cid}/miak.zip"]
        for url in admin_only:
            with self.subTest(url=url):
                self.assertEqual(teacher.get(url).status_code, 403)
                self.assertEqual(self.admin.get(url).status_code, 200)
        expect = {  # url: (hoca, yabancı, hakem, koordinatör)
            f"/studyo/{cid}/puanla": (302, 403, 403, 403),  # v0.5: Final ya da Bağımsız görevlerim'e yönlendirir
            f"/studyo/{cid}/konuk": (200, 403, 403, 403),
            f"/studyo/{cid}/final": (200, 403, 403, 403),
            f"/studyo/{cid}/bagimsiz": (200, 403, 403, 403),
            f"/studyo/{cid}/sonuclar": (200, 403, 403, 403),
            f"/studyo/{cid}/vize": (200, 403, 403, 403),
            f"/studyo/{cid}/dosyalar": (200, 403, 403, 200),  # Hakem yalnız kör teslimi açar.
            f"/studyo/{cid}/hakem": (403, 403, 200, 403),
        }
        for url, codes in expect.items():
            got = tuple(c.get(url).status_code for c in (teacher, outsider, mod, self.admin))
            self.assertEqual(got, codes, url)
        self.assertEqual(self.admin.get("/studyo/999").status_code, 404)
        self.assertEqual(teacher.get("/studyo/999/puanla", follow_redirects=True).status_code, 404)
        # Hoca ana sayfasında kendi stüdyosunu ve bekleyen işini görür
        home = teacher.get("/").text
        self.assertIn("Stüdyo III", home)
        self.assertNotIn("Stüdyo III", outsider.get("/").text)

    def test_scoring_through_web(self):
        m, cid = self.m, self.m.cid
        cem = m.uid("Cem Doğan")
        c = m.client(cem)
        page = f"/studyo/{cid}/puanla"
        team_e = m.enrollments("B")[0]["id"]
        team_rid = m.reviews(team_e)["Ekip"]["id"]
        ext_rid = m.d.execute("select id from reviews where user_id=? limit 1", (cem,)).fetchone()[0]
        other_rid = m.d.execute("select r.id from reviews r join enrollments e on e.id=r.enrollment_id "
                                "join groups g on g.id=e.group_id where r.role='Ekip' and g.code='A'").fetchone()[0]

        def send(rid, lv, note="", **extra):
            data = {f"k{i}": str(v) for i, v in enumerate(lv)} if lv else {}
            data.update(note=note, **extra)
            return m.post(c, f"/studyo/{cid}/puanla/{rid}", data, page=page, follow_redirects=True)

        self.assertEqual(send(other_rid, levels(3)).status_code, 403)  # başka grubun ekip görüşü
        self.assertEqual(send(999999, levels(3)).status_code, 404)
        self.assertIn("Yürütücü ekip notu: eksik ölçüt", send(team_rid, [3] * (L - 1)).text)
        self.assertIn("Yürütücü ekip notu: eksik ölçüt", send(team_rid, [3] * (L - 1) + [7]).text)
        self.assertIn("kısa gerekçe yazın", send(team_rid, levels(1)).text)
        self.assertIsNone(m.reviews(team_e)["Ekip"]["locked_at"])
        self.assertIn("Fiziksel jüri notu kilitlendi: 25 puan", send(team_rid, levels(1), note="Mock gerekçe").text)
        row = m.reviews(team_e)["Ekip"]
        self.assertEqual((row["score"], row["user_id"], row["note"]), (25.0, cem, "Mock gerekçe"))
        self.assertIn("zaten kilitli", send(team_rid, levels(4)).text)
        self.assertEqual(m.reviews(team_e)["Ekip"]["score"], 25.0)  # kilitli görüş değişmez
        self.assertIn("Görüş kilitlendi", send(ext_rid, levels(4)).text)
        # Devam: kendi grubundaki öğrenciyi devamsız işaretler, başka grubunkine dokunamaz
        e2 = m.enrollments("B")[1]["id"]
        m.post(c, f"/studyo/{cid}/devam", {"eid": e2, "value": "1"}, page=page)
        self.assertEqual(m.d.execute("select absent from enrollments where id=?", (e2,)).fetchone()[0], 1)
        self.assertIn("devamsızı işaretli", send(m.reviews(e2)["Ekip"]["id"], levels(3)).text)
        ea = m.enrollments("A")[0]["id"]
        m.post(c, f"/studyo/{cid}/devam", {"eid": ea, "value": "1"}, page=page)
        self.assertEqual(m.d.execute("select absent from enrollments where id=?", (ea,)).fetchone()[0], 0)
        log = m.d.execute("select count(*) from audit where action='görüş kilitlendi'").fetchone()[0]
        self.assertEqual(log, 2)

    def test_vize_entry(self):
        m, cid = self.m, self.m.cid
        c = m.client(m.uid("Deniz Ekin"))
        e1, e2 = [e["id"] for e in m.enrollments("C")[:2]]
        r = m.post(c, f"/studyo/{cid}/vize", {f"v1_{e1}": "55,5", f"v2_{e1}": "64.5", f"v1_{e2}": "abc",
                                              f"v2_{e2}": "-1"}, page=f"/studyo/{cid}/vize", follow_redirects=True)
        self.assertEqual(r.status_code, 409)  # hatalı alan varken sayfa girilen değerlerle yeniden gösterilir
        self.assertIn("2 vize notu kaydedildi", r.text)
        self.assertIn("kaydedilmedi: abc, -1", r.text)
        self.assertIn('value="abc"', r.text)  # hatalı giriş kaybolmaz
        self.assertEqual(tuple(m.d.execute("select vize1, vize2 from enrollments where id=?", (e1,)).fetchone()),
                         (55.5, 64.5))
        self.assertEqual(m.item(e1)["vize"], 60.0)
        # Boşaltılan alan notu siler (ekranda görülen eski değer o-alanında gelir)
        m.post(c, f"/studyo/{cid}/vize", {f"v1_{e1}": "55,5", f"ov1_{e1}": "55.5", f"v2_{e1}": "", f"ov2_{e1}": "64.5"},
               page=f"/studyo/{cid}/vize")
        self.assertIsNone(m.d.execute("select vize2 from enrollments where id=?", (e1,)).fetchone()[0])

    def test_moderation_flow(self):
        m, cid = self.m, self.m.cid
        e = m.enrollments("C")[0]["id"]
        m.score(e, levels(3), levels(1), levels(1))
        self.assertEqual(m.item(e)["status"], "Hakemde")
        c = m.client(m.mod)
        page = f"/studyo/{cid}/hakem"
        url = f"{page}/{e}"
        self.assertIn(f'id="p{e}"', c.get(page).text)

        def send(data):
            return m.post(c, url, data, page=page, follow_redirects=True)

        self.assertEqual(send({"act": "decide", "final": "50", "reason": "x"}).status_code, 403)  # kör görüş yok
        self.assertIn("Bütün ölçütleri", send({"act": "blind", "k0": "2"}).text)
        send({"act": "blind", **{f"k{i}": "2" for i in range(L)}, "note": "kör"})
        self.assertEqual(m.reviews(e)["Moderatör"]["score"], 50.0)
        self.assertEqual(send({"act": "blind", **{f"k{i}": "4" for i in range(L)}}).status_code, 403)
        self.assertIn("Görüşler geçme sınırının iki yanında", c.get(page).text)  # körden sonra gerekçe görünür
        self.assertIn("Gerekçe yazmanız gerekiyor", send({"act": "decide", "final": "50", "reason": " "}).text)
        self.assertIn("0–100 arasında", send({"act": "decide", "final": "150", "reason": "x"}).text)
        self.assertIn("0–100 arasında", send({"act": "decide", "final": "elli", "reason": "x"}).text)
        self.assertEqual(send({"act": "bilinmeyen"}).status_code, 400)
        self.assertIn("Karar kaydedildi", send({"act": "decide", "final": "52,5", "reason": "Mock karar"}).text)
        it = m.item(e)
        self.assertEqual((it["status"], it["final"], it["decision"]["reason"]), ("Hakem kararı", 52.5, "Mock karar"))
        self.assertEqual(send({"act": "decide", "final": "60", "reason": "x"}).status_code, 404)  # karar bir kez
        # Tamam durumundaki proje moderasyona gönderilemez
        e_ok = m.enrollments("C")[1]["id"]
        m.score(e_ok, levels(3), levels(3), levels(3))
        r = m.post(c, f"{page}/{e_ok}", {"act": "blind", **{f"k{i}": "2" for i in range(L)}}, page=page)
        self.assertEqual(r.status_code, 404)

    def test_moderator_conflict_of_interest(self):
        m, cid = self.m, self.m.cid
        deniz = m.uid("Deniz Ekin")
        m.d.execute("insert into moderators values(?,?)", (cid, deniz))
        m.d.commit()
        e = m.enrollments("C")[0]["id"]  # Deniz'in kendi grubu
        m.score(e, levels(3), levels(1), levels(1))
        c = m.client(deniz)
        page = f"/studyo/{cid}/hakem"
        self.assertNotIn(f'id="p{e}"', c.get(page).text)
        r = m.post(c, f"{page}/{e}", {"act": "blind", **{f"k{i}": "2" for i in range(L)}}, page=page)
        self.assertEqual(r.status_code, 403)

    def test_admin_course_actions(self):
        m, cid = self.m, self.m.cid
        page = f"/studyo/{cid}"

        def act(data):
            return m.post(self.admin, f"/studyo/{cid}/islem", data, page=page, follow_redirects=True)

        self.assertIn("Geçme sınırı 1–99", act({"act": "settings", "pass_mark": "150"}).text)
        self.assertIn("Geçme sınırı 1–99", act({"act": "settings", "pass_mark": "abc"}).text)
        self.assertIn("Bağlantı geçersiz", act({"act": "settings", "pass_mark": "50", "submission_url": "x"}).text)
        act({"act": "settings", "pass_mark": "60", "diff": "15", "vize_weight": "30", "final_min": "40",
             "submission_url": "https://classroom.example/c"})
        c = m.course()
        self.assertEqual((c["pass_mark"], c["diff_threshold"], c["vize_weight"], c["final_min"], c["submission_url"]),
                         (60, 15, 30, 40, "https://classroom.example/c"))
        crit_form = {"act": "criteria", "topic": "Yeni konu", **{f"label{i}": f"Ö{i}" for i in range(L)},
                     **{f"w{i}": str(w) for i, w in enumerate(CRIT["weights"])}, "crit0": "1"}
        self.assertIn("toplamı 100", act({**crit_form, "w0": "1"}).text)
        self.assertIn("Ölçütler kaydedildi", act(crit_form).text)
        self.assertEqual(json.loads(m.course()["criteria"])["critical"], [0])
        e = m.enrollments()[0]["id"]
        m.score(e, levels(3), None, None)
        crit_form["revision"] = m.d.execute("select id from miak_current where course_id=?", (cid,)).fetchone()[0]
        self.assertIn("değiştirilemez", act(crit_form).text)
        act({"act": "mod_add", "user_id": m.outsider})
        self.assertTrue(m.d.execute("select 1 from moderators where user_id=?", (m.outsider,)).fetchone())
        act({"act": "mod_remove", "user_id": m.outsider})
        self.assertFalse(m.d.execute("select 1 from moderators where user_id=?", (m.outsider,)).fetchone())
        self.assertIn("Bağlantı geçersiz", act({"act": "link", "eid": e, "url": "javascript:alert(1)"}).text)
        act({"act": "link", "eid": e, "url": "https://drive.example/p1"})
        self.assertIn("gerekçe yazın", act({"act": "flag", "eid": e}).text)  # v0.5: gerekçesiz gönderilmez
        act({"act": "flag", "eid": e, "reason": "Pafta eksik teslim edildi"})
        self.assertEqual(m.d.execute("select manual_reason from enrollments where id=?", (e,)).fetchone()[0],
                         "Pafta eksik teslim edildi")
        act({"act": "absent", "eid": e, "value": "1"})
        row = m.d.execute("select project_url, manual_flag, absent from enrollments where id=?", (e,)).fetchone()
        self.assertEqual(tuple(row), ("https://drive.example/p1", 1, 1))
        self.assertIn("grup yok", act({"act": "add_student", "number": "251", "group": "Z"}).text)
        self.assertIn("Öğrenci eklendi", act({"act": "add_student", "number": "251", "name": "Yeni", "group": "c"}).text)
        self.assertIn("Ortak yürüyen gruplar kaydedildi", act({"act": "units", "units": "C,D"}).text)
        self.assertIn("grubu iki ortak birimde", act({"act": "units", "units": "A,B\nB,C"}).text)
        self.assertEqual(act({"act": "bilinmeyen"}).status_code, 400)
        # Puanlama başladıktan sonra akademik kurallar kilitli; yalnızca teslim bağlantısı değişir
        self.assertIn("kilitli", act({"act": "settings", "pass_mark": "55", "submission_url": "https://x.example/y"}).text)
        self.assertEqual((m.course()["pass_mark"], m.course()["submission_url"]), (60, "https://x.example/y"))
        # Eksik varken kapatılamaz (tek liste) → kapalı dönemde değişiklik yok → yeniden aç
        r = act({"act": "close"})
        self.assertEqual(r.status_code, 409)
        self.assertIn("vize notu eksik", r.text)
        m.d.execute("update courses set closed=1 where id=?", (cid,))
        m.d.commit()
        self.assertIn("kapatıldı; değişiklik yapılamaz", act({"act": "settings", "pass_mark": "55"}).text)
        self.assertIn("Dönem yeniden açıldı", act({"act": "reopen"}).text)
        self.assertEqual(m.course()["closed"], 0)
        # Durum filtresi
        r = self.admin.get(f"{page}?durum=Devamsız")
        self.assertEqual(r.status_code, 200)
        self.assertIn(m.enrollments()[0]["number"], r.text)

    def test_new_course_validation_in_web(self):
        m = self.m
        form = {"term": "2030 Güz", "studio": "IV", "pass_mark": "50", "n": str(L), "topic": "Web mock",
                "people": "", "students": "1;Ali;A",
                **{f"label{i}": f"K{i}" for i in range(L)}, **{f"w{i}": str(w) for i, w in enumerate(CRIT["weights"])}}
        r = m.post(self.admin, "/yeni", form, page="/yeni")
        self.assertIn("En az bir grup", r.text)
        self.assertEqual(m.d.execute("select count(*) from courses").fetchone()[0], 1)  # hiçbir şey yazılmadı
        # v0.5: tek grup ve tek yürütücü kurulabilir; bağımsız jüri dağıtımı kurulumdan ayrıdır
        form["people"] = "A;Hoca X <x@mock.edu.tr>"
        r = m.post(self.admin, "/yeni", form, page="/yeni")
        self.assertEqual(r.status_code, 302)  # deneme kipinde parola üretilmez, doğrudan dağıtım bölümüne gider
        self.assertIn("#dagitim", r.headers["Location"])
        self.assertEqual(m.d.execute("select count(*) from courses").fetchone()[0], 2)
        page = self.admin.get(r.headers["Location"].split("#")[0]).text
        self.assertIn("2 görev atanamıyor", page)  # havuz boş: eksik sayısı ve nedeni gösterilir

    def test_csv_export_escapes_formulas(self):
        m, cid = self.m, self.m.cid
        service.add_student(m.d, m.course(), "777", "=HYPERLINK(1)", "A", m.admin)
        m.d.commit()
        for e in m.enrollments():
            m.score(e["id"], levels(3), levels(3), levels(2))
        r = self.admin.get(f"/studyo/{cid}/csv")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["Content-Disposition"])
        text = r.data.decode("utf-8")
        self.assertTrue(text.startswith("\ufeff"))
        rows = list(csv.reader(io.StringIO(text[1:]), delimiter=";"))
        self.assertEqual(rows[1][0], "Numara")
        data = {row[0]: row for row in rows[2:] if row and row[0].isdigit()}
        self.assertEqual(len(data), 17)
        self.assertEqual(data["777"][1], "'=HYPERLINK(1)")
        self.assertEqual(data["777"][12], "68.8")  # v0.5: 75×0,50 + 75×0,25 + 50×0,25 = 68,75 → 68,8
        self.assertEqual(data["777"][14], "Tamam")
        matrix = [row for row in rows if row and row[0] in CRIT["labels"]]
        self.assertEqual(len(matrix), L)
        self.assertEqual([int(x) for x in matrix[0][3:]], [0, 0, 17, 34, 0])

    def test_student_search_and_audit_and_backup(self):
        m = self.m
        r = self.admin.get("/ogrenci?no=240001")
        self.assertIn("Mock Öğrenci 1", r.text)
        r = self.admin.get("/ogrenci?no=Öğrenci 1")
        self.assertIn("240010", r.text)  # kısmi arama: 1, 10..16
        r = self.admin.get("/ogrenci?no=bulunamaz")
        self.assertEqual(r.status_code, 200)
        r = self.admin.get("/yedek")
        self.assertEqual(r.data[:16], b"SQLite format 3\x00")
        self.assertIn("yedek indirildi", self.admin.get("/kayitlar").text)

    def test_files_flow(self):
        m, cid = self.m, self.m.cid
        cem = m.client(m.uid("Cem Doğan"))
        deniz = m.client(m.uid("Deniz Ekin"))
        outsider = m.client(m.outsider)
        page = f"/studyo/{cid}/dosyalar"

        def up(c, unit, name, data=b"%PDF-1.4 mock", cat="kaynak", **extra):
            return m.post(c, page, {"unit": unit, "category": cat, "title": "Mock",
                                    "file": (io.BytesIO(data), name), **extra}, page=page,
                          content_type="multipart/form-data", follow_redirects=True)

        self.assertIn("kabul edilmiyor", up(cem, "B", "virus.exe").text)
        self.assertIn("Dosya boş", up(cem, "B", "bos.pdf", b"").text)
        self.assertIn("1 dosya yüklendi", up(cem, "B", "program.pdf").text)
        self.assertEqual(up(cem, "A", "x.pdf").status_code, 403)  # başka birim
        self.assertEqual(up(cem, "B", "x.pdf", cat="gizli").status_code, 403)
        ea = m.enrollments("A")[0]["id"]
        self.assertEqual(up(cem, "B", "x.pdf", cat="miak", eid=str(ea)).status_code, 403)  # başka birimin öğrencisi
        eb = m.enrollments("B")[0]["id"]
        self.assertIn("1 dosya yüklendi", up(cem, "B", "pafta.png", b"\x89PNG", cat="miak", eid=str(eb)).text)
        f = m.d.execute("select * from files where filename='program.pdf'").fetchone()
        r = cem.get(f"/dosya/{f['id']}")
        self.assertEqual((r.status_code, r.mimetype), (200, "application/pdf"))
        self.assertIn("inline", r.headers["Content-Disposition"])
        self.assertIn("default-src 'none'", r.headers["Content-Security-Policy"])
        r.close()
        r = cem.get(f"/dosya/{f['id']}?indir=1")
        self.assertIn("attachment", r.headers["Content-Disposition"])
        r.close()
        self.assertEqual(outsider.get(f"/dosya/{f['id']}").status_code, 403)
        r = deniz.get(f"/dosya/{f['id']}")
        self.assertEqual(r.status_code, 200)  # aynı stüdyonun hocası görebilir
        r.close()
        self.assertEqual(m.post(deniz, f"/dosya/{f['id']}/sil", page=page).status_code, 403)
        path = fs.path_of(m.dir, f["stored"])
        self.assertTrue(path.exists())
        r = m.post(self.admin, f"/dosya/{f['id']}/sil", page=page, follow_redirects=True)
        self.assertIn("Dosya silindi", r.text)
        self.assertFalse(path.exists())
        self.assertIsNone(m.d.execute("select 1 from files where id=?", (f["id"],)).fetchone())
        self.assertEqual(cem.get(f"/dosya/{f['id']}").status_code, 404)
        # Kapalı dönemde yükleme yapılamaz
        m.d.execute("update courses set closed=1 where id=?", (cid,))
        m.d.commit()
        self.assertIn("kapatıldı", up(cem, "B", "gec.pdf").text)
        self.assertIsNone(m.d.execute("select 1 from files where filename='gec.pdf'").fetchone())

    def test_miak_zip(self):
        m, cid = self.m, self.m.cid
        for k, e in enumerate(m.enrollments()):
            lv = levels(k % 5)
            m.score(e["id"], lv, lv, lv)
        top = service.miak_selection(m.d, m.course())["A"][0]["item"]["e"]
        stored, name, size = fs.store(m.dir, cid, "pafta.pdf", b"%PDF mock")
        m.d.execute("insert into files(course_id,unit,group_id,enrollment_id,category,filename,stored,size) "
                    "values(?,?,?,?,?,?,?,?)", (cid, "A", top["group_id"], top["id"], "miak", name, stored, size))
        m.d.commit()
        r = self.admin.get(f"/studyo/{cid}/miak.zip")
        self.assertEqual(r.mimetype, "application/zip")
        z = zipfile.ZipFile(io.BytesIO(r.data))
        names = z.namelist()
        self.assertIn("MiAK_ornek_projeler.csv", names)
        self.assertIn("Olcut_duzey_matrisi.csv", names)
        self.assertIn("Grup A/Final/İyi/pafta.pdf", names)  # v0.8 klasör yapısı
        lines = z.read("MiAK_ornek_projeler.csv").decode("utf-8-sig").splitlines()
        n_picks = sum(len(p) for p in service.miak_selection(m.d, m.course()).values())
        self.assertEqual(len(lines), 1 + n_picks)
        for name in ("MiAK_yeterlilik_raporu.csv", "Konuk_juri.csv", "Ders_dosyasi_ozeti.txt"):
            self.assertIn(name, names)
        self.assertFalse(any(" / " in n for n in names))  # birleşik düzey adı klasör ayırıcısı üretmez
        readme = z.read("BENIOKU.txt").decode()
        self.assertIn("Eksik dosyalar:", readme)
        self.assertIn("Sınırda geçer", readme)
        summary = z.read("Ders_dosyasi_ozeti.txt").decode()
        self.assertIn("Bağlam · ağırlık %10", summary)
        self.assertIn("Hakemler: Mod Hoca", summary)


# ============================================================================ web (gerçek kip: parola)
class AuthWithMockData(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self, demo=False)
        self.cem = self.m.uid("Cem Doğan")
        self.m.d.execute("update users set pw_hash=? where id=?",
                         (generate_password_hash("cem-mock-parola", method=FAST_HASH), self.cem))
        self.m.d.commit()

    def test_setup_page_closed_after_admin_exists(self):
        c = self.m.app.test_client()
        self.assertIn("/giris", c.get("/ilk-kurulum").headers["Location"])

    def test_login_rate_limit(self):
        c = self.m.app.test_client()
        t = tok(c.get("/giris").text)
        for _ in range(10):
            r = c.post("/giris", data={"csrf": t, "username": "koord", "password": "yanlis"})
            self.assertIn("hatalı", r.text)
        r = c.post("/giris", data={"csrf": t, "username": "koord", "password": ADMIN_PW})
        self.assertIn("Çok sayıda hatalı deneme", r.text)
        self.assertNotIn("Location", r.headers)

    def test_username_case_insensitive_and_inactive(self):
        m = self.m
        c = m.app.test_client()
        t = tok(c.get("/giris").text)
        self.assertEqual(c.post("/giris", data={"csrf": t, "username": " KOORD ", "password": ADMIN_PW}).status_code, 302)
        # Kapatılan hesap giriş yapamaz, açık oturumu da düşer
        teacher = m.client(self.cem, "cem-mock-parola")
        admin = m.client(m.admin, ADMIN_PW)
        m.post(admin, "/hesaplar", {"act": "toggle", "user_id": self.cem}, page="/hesaplar")
        self.assertEqual(teacher.get("/").status_code, 302)
        c = m.app.test_client()
        t = tok(c.get("/giris").text)
        r = c.post("/giris", data={"csrf": t, "username": "cem.dogan", "password": "cem-mock-parola"})
        self.assertIn("hatalı", r.text)

    def test_password_change_logs_out_other_sessions(self):
        m = self.m
        a1 = m.client(m.admin, ADMIN_PW)
        a2 = m.client(m.admin, ADMIN_PW)
        self.assertIn("Mevcut parola hatalı",
                      m.post(a1, "/parola", {"old": "yanlis", "new": "x" * 12, "again": "x" * 12}).text)
        self.assertIn("en az 10 karakter",
                      m.post(a1, "/parola", {"old": ADMIN_PW, "new": "kisa", "again": "kisa"}).text)
        self.assertIn("en az 10 karakter",
                      m.post(a1, "/parola", {"old": ADMIN_PW, "new": "x" * 12, "again": "y" * 12}).text)
        r = m.post(a1, "/parola", {"old": ADMIN_PW, "new": "yeni-mock-parola", "again": "yeni-mock-parola"},
                   follow_redirects=True)
        self.assertIn("Parolanız değişti", r.text)
        self.assertEqual(a1.get("/").status_code, 200)  # değiştiren oturum açık kalır
        self.assertEqual(a2.get("/").status_code, 302)  # diğer oturum düşer
        m.client(m.admin, "yeni-mock-parola")

    def test_admin_password_reset_for_teacher(self):
        m = self.m
        teacher = m.client(self.cem, "cem-mock-parola")
        admin = m.client(m.admin, ADMIN_PW)
        r = m.post(admin, "/hesaplar", {"act": "reset", "user_id": self.cem}, page="/hesaplar")
        new_pw = re.findall(r"<td><code>([^<]+)</code></td>", r.text)[1]
        self.assertEqual(teacher.get("/").status_code, 302)  # eski oturum geçersiz
        m.client(self.cem, new_pw)
        self.assertEqual(m.post(admin, "/hesaplar", {"act": "reset", "user_id": m.admin},
                                page="/hesaplar").status_code, 404)  # koordinatör buradan sıfırlanamaz

    def test_new_course_shows_generated_credentials_once(self):
        m = self.m
        admin = m.client(m.admin, ADMIN_PW)
        form = {"term": "2030 Güz", "studio": "IV", "pass_mark": "50", "n": str(L), "topic": "Web mock",
                "people": f"A;Yeni Hoca Bir <bir@mock.edu.tr>\nB;Yeni Hoca İki <iki@mock.edu.tr>\nC;{P['Cem Doğan']}", "students": "1;A\n2;B\n3;C",
                **{f"label{i}": f"K{i}" for i in range(L)}, **{f"w{i}": str(w) for i, w in enumerate(CRIT["weights"])}}
        r = m.post(admin, "/yeni", form, page="/yeni")
        creds = re.findall(r"<code>([^<]+)</code></td><td><code>([^<]+)</code>", r.text)
        self.assertEqual([u for u, _ in creds], ["bir", "iki"])  # Cem e-postasıyla mevcut hesaba bağlanır
        c = m.client(m.uid("Yeni Hoca İki"), creds[1][1])
        self.assertEqual(c.get("/studyo/2/puanla", follow_redirects=True).status_code, 200)


# ============================================================================ deneme kipi örnek verisi
class DemoSeed(unittest.TestCase):
    def test_seed_is_complete_and_idempotent(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = Path(t.name)
        app = create_app(root, demo=True)
        db = app.config["DB"]
        demo_mod.seed(db, root)
        demo_mod.seed(db, root)  # ikinci kez çalıştırmak veriyi çoğaltmaz
        self.assertTrue(demo_mod.is_current(db))
        self.assertFalse(demo_mod.is_current(root / "yok.db"))
        d = dbm.connect(db)
        self.addCleanup(d.close)
        self.assertEqual(d.execute("select count(*) from users where role='admin'").fetchone()[0], 1)
        # v0.5 demo: sekiz stüdyo; II ve III aynı 80 öğrenciyle, diğer altı stüdyo farklı yapılarla (90 öğrenci)
        self.assertEqual([r[0] for r in d.execute("select studio from courses order by id")],
                         ["II", "III", "I", "IV", "V", "VI", "VII", "VIII"])
        self.assertEqual(d.execute("select count(*) from enrollments").fetchone()[0], 250)
        self.assertEqual(d.execute("select count(*) from students").fetchone()[0], 170)
        self.assertEqual(dict(d.execute("select studio, calc from courses where studio in ('II','III')")),
                         {"II": "v1", "III": "v2"})  # eski dönem kendi kuralıyla korunur
        self.assertIsNotNone(service.general_coordinator(d))
        self.assertEqual(d.execute("select count(*) from studio_coordinators").fetchone()[0], 8)
        self.assertEqual(d.execute("select count(*) from groups g join courses c on c.id=g.course_id "
                                   "where c.studio='I'").fetchone()[0], 1)  # tek gruplu örnek
        for f in d.execute("select stored from files"):
            self.assertTrue(fs.path_of(root, f[0]).exists())
        statuses = Counter()
        for course in d.execute("select * from courses"):
            for it in service.course_results(d, course):
                statuses[it["status"]] += 1
                self.assertTrue(it["final"] is None or 0 <= it["final"] <= 100)
        self.assertGreater(statuses["Hakem kararı"], 0)
        self.assertGreater(statuses["Tamam"], 0)
        self.assertGreater(statuses["Eksik"], 0)  # ikinci dönem %82 dolu
        # Her rol için tüm sayfalar hatasız açılır
        users = d.execute("select id, role from users").fetchall()
        for u in users:
            c = app.test_client()
            t_ = tok(c.get("/giris").text)
            c.post("/giris", data={"csrf": t_, "uid": u["id"]})
            ids = range(1, 9)
            urls = ["/"] + ([f"/studyo/{i}" for i in ids] + ["/ogrenci?no=23010001", "/hesaplar", "/kayitlar", "/genel"]
                            if u["role"] == "admin" else [f"/studyo/{i}/{p}" for i in ids
                                                          for p in ("puanla", "vize", "dosyalar", "hakem")])
            for url in urls:
                code = c.get(url, follow_redirects=True).status_code
                self.assertIn(code, (200, 403), f"{u['id']} {url}")


if __name__ == "__main__":
    unittest.main()
