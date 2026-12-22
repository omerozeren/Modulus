"""Testler: python -m unittest discover tests"""
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor"))
sys.path.insert(0, str(ROOT))

from modulus import rules, service  # noqa: E402
from modulus.web import create_app  # noqa: E402

CRIT = {"topic": "T", "labels": ["A", "B", "C", "D", "E", "F", "G"], "weights": [10, 15, 20, 20, 15, 10, 10],
        "critical": [2, 3], "desc": [""] * 7}


def op(levels):
    return {"levels": levels, "score": rules.score(levels, CRIT["weights"])}


class Rules(unittest.TestCase):
    def test_score(self):
        self.assertEqual(rules.score([4] * 7, CRIT["weights"]), 100)
        self.assertEqual(rules.score([0] * 7, CRIT["weights"]), 0)
        self.assertEqual(rules.score([2] * 7, CRIT["weights"]), 50)
        with self.assertRaises(ValueError):
            rules.score([5] * 7, CRIT["weights"])

    def test_mean_and_ok(self):
        r = rules.project_result([op([3] * 7), op([3] * 7), op([2] * 7 if False else [3] * 7)], None,
                                 CRIT["critical"], CRIT["labels"], 50)
        self.assertEqual((r["status"], r["final"]), ("Tamam", 75))

    def test_lenient_teacher_does_not_decide(self):
        # Bir hoca 75, ikisi 35-40 veriyor: ortalama 50'nin altında ve görüşler sınırın iki yanında.
        ops = [op([3] * 7), op([1, 2, 1, 2, 1, 2, 1]), op([2, 1, 2, 1, 2, 1, 1])]
        r = rules.project_result(ops, None, CRIT["critical"], CRIT["labels"], 50)
        self.assertEqual(r["status"], "Hakemde")
        self.assertIn("Görüşler geçme sınırının iki yanında", r["flags"])

    def test_critical_only_when_passing(self):
        hi = [3, 3, 3, 3, 3, 3, 3]
        lowcrit = [3, 3, 1, 3, 3, 3, 3]
        r = rules.project_result([op(hi), op(hi), op(lowcrit)], None, CRIT["critical"], CRIT["labels"], 50)
        self.assertEqual(r["status"], "Hakemde")
        lo = [1] * 7
        r = rules.project_result([op(lo), op(lo), op([1, 1, 2, 1, 1, 1, 1])], None, CRIT["critical"], CRIT["labels"], 50,
                                 calc="v1")
        self.assertEqual(r["status"], "Tamam")  # v1 (eski dönem): hepsi kalıyor, kritik ayrılık sonucu değiştirmez
        r = rules.project_result([op(lo), op(lo), op([1, 1, 2, 1, 1, 1, 1])], None, CRIT["critical"], CRIT["labels"], 50)
        self.assertEqual(r["status"], "Hakemde")  # v2: üç görüş de kritik ölçütü <2 buldu → hakem (otomatik kaldı yok)
        self.assertEqual([f for f in r["flags"] if "kritik" in f], [f"{CRIT['labels'][3]}: üç görüş de kritik ölçütü yetersiz buldu"])

    def test_flag_uses_term_grade_when_vize_known(self):
        # Görüşler 40 ve 60: yalnız finale bakılsa sınırın iki yanında; ama vize 90 iken dönem notu her durumda geçer.
        a, b = op([2, 2, 1, 1, 2, 1, 1]), op([3, 3, 2, 2, 3, 3, 2])
        self.assertTrue(rules.flags([a, a, b], [], CRIT["labels"], 50))
        self.assertFalse(rules.flags([a, a, b], [], CRIT["labels"], 50, vize_score=90, vize_weight=40, final_min=0))
        # Final barajı: görüşlerden biri 35 altı, diğeri üstü
        lo = op([1] * 7)
        fl = rules.flags([lo, a, a], [], CRIT["labels"], 50, vize_score=90, vize_weight=40, final_min=35)
        self.assertIn("Görüşlerden biri final barajının altında", fl)

    def test_decision_overrides(self):
        ops = [op([3] * 7), op([1] * 7), op([2] * 7)]
        r = rules.project_result(ops, {"final": 48}, CRIT["critical"], CRIT["labels"], 50)
        self.assertEqual((r["status"], r["final"]), ("Hakem kararı", 48))

    def test_incomplete(self):
        r = rules.project_result([op([3] * 7), {"score": None, "levels": None}, op([3] * 7)], None,
                                 CRIT["critical"], CRIT["labels"], 50)
        self.assertEqual(r["status"], "Eksik")

    def test_assignment(self):
        groups = {1: [10, 11, 12], 2: [20, 21], 3: [30], 4: [40], 5: [50]}
        students = [(i, g) for i, g in enumerate([1] * 30 + [2] * 20 + [3] * 10 + [4] * 10 + [5] * 10)]
        tg = {t: g for g, ts in groups.items() for t in ts}
        res = rules.assign_external(students, groups, seed=3)
        for sid, gid in students:
            a, b = res[sid]
            self.assertNotEqual(tg[a], gid)
            self.assertNotEqual(tg[b], gid)
            self.assertNotEqual(tg[a], tg[b])
        from collections import Counter
        load = Counter(t for p in res.values() for t in p)
        # Dış görüşlerin farklı gruplardan gelmesi kuralı nedeniyle 3 hocalı grubun üst sınırı 16-17'dir.
        self.assertLessEqual(max(load.values()), 22)
        eq = {i: [i * 10] for i in range(1, 9)}
        st = [(k, g) for k, g in enumerate([g for g in eq for _ in range(10)])]
        load = Counter(t for p in rules.assign_external(st, eq, seed=1).values() for t in p)
        self.assertEqual(set(load.values()), {20})

    def test_parse(self):
        plan = rules.parse_people("A;X, Y\nB;Z\nC;W")
        self.assertEqual(plan[0], ("A", ["X", "Y"]))
        with self.assertRaises(ValueError):
            rules.parse_people("A;X\nB;X\nC;Y")
        st = rules.parse_students("Numara;Ad;Grup\n1;Ali;a\n2;b\n3;Can;C;https://x.y/z", {"A", "B", "C"})
        self.assertEqual(st, [("1", "Ali", "A", ""), ("2", "", "B", ""), ("3", "Can", "C", "https://x.y/z")])
        with self.assertRaises(ValueError):
            rules.parse_students("1;Ali;Q", {"A"})
        with self.assertRaises(ValueError):
            rules.parse_students("1;Ali;A;javascript:alert(1)", {"A"})

    def test_vize_and_term(self):
        self.assertIsNone(rules.vize(60, None))
        self.assertEqual(rules.vize(60, 71), 65.5)
        self.assertEqual(rules.term_grade(100, 35, 40, 35), {"grade": 61.0, "below_min": False})
        self.assertTrue(rules.term_grade(100, 30, 40, 35)["below_min"])

    def test_rater_report(self):
        rows = [{"group": "A", "team": 80, "ext": [60, 60], "raters": [(1, 80), (2, 60), (3, 60)]}]
        rep = rules.rater_report(rows)
        self.assertEqual(rep["groups"]["A"]["dev"], 20)
        self.assertEqual(rep["raters"][1]["dev"], 20)


class Web(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)  # önce açılan bağlantılar kapanır, en son klasör silinir
        self.app = create_app(Path(self.tmp.name), demo=False)
        self.c = self.app.test_client()

    def tok(self, html):
        return re.search(r'name="csrf" value="([^"]+)"', html).group(1)

    def test_full_flow(self):
        c = self.c
        r = c.get("/", follow_redirects=True)
        self.assertIn("Sistem yöneticisi hesabını oluşturun", r.text)
        t = self.tok(r.text)
        # v0.5: ilk yönetici yalnızca sunucudaki tek kullanımlık kurulum koduyla oluşturulur
        self.assertIn("Kurulum kodu", r.text)
        code_file = Path(self.tmp.name) / "KURULUM_KODU.txt"
        code = code_file.read_text(encoding="utf-8").split()[-1]
        self.assertEqual(code, self.app.config["SETUP_CODE"])
        good = {"csrf": t, "name": "Koord", "username": "koord", "password": "cok-gizli-parola",
                "again": "cok-gizli-parola"}
        r = c.post("/ilk-kurulum", data={**good, "code": "YANLIS-KOD"}, follow_redirects=True)
        self.assertIn("Kurulum kodu hatalı", r.text)
        self.assertTrue(code_file.exists())
        r = c.post("/ilk-kurulum", data={**good, "code": code, "password": "kisa", "again": "kisa"},
                   follow_redirects=True)
        self.assertIn("en az 12 karakterlik", r.text)
        c.post("/ilk-kurulum", data={**good, "code": code.lower()})
        self.assertFalse((Path(self.tmp.name) / "KURULUM_KODU.txt").exists())
        # İkinci kişi artık sistem yöneticisi olamaz
        c2 = self.app.test_client()
        t2 = self.tok(c2.get("/giris").text)
        r = c2.post("/ilk-kurulum", data={"csrf": t2, "name": "Başka", "username": "baska", "code": code,
                                          "password": "cok-gizli-parola", "again": "cok-gizli-parola"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.app.test_client().get("/ilk-kurulum").status_code, 302)
        t = self.tok(c.get("/giris").text)
        r = c.post("/giris", data={"csrf": t, "username": "koord", "password": "yanlis"}, follow_redirects=True)
        self.assertIn("hatalı", r.text)
        c.post("/giris", data={"csrf": t, "username": "koord", "password": "cok-gizli-parola"})
        t = self.tok(c.get("/yeni").text)
        form = {"csrf": t, "term": "2027 Bahar", "studio": "III", "pass_mark": "50", "diff": "0", "n": "7",
                "topic": "Konut", "people": "A;Ayşe Yılmaz\nB;Ali Demir\nC;Can Ak",
                "students": "\n".join(f"{i};Öğrenci {i};{'ABC'[i % 3]}" for i in range(1, 10))}
        for i in range(7):
            form[f"label{i}"] = f"K{i}"
            form[f"w{i}"] = str([10, 15, 20, 20, 15, 10, 10][i])
        form["crit2"] = "1"
        r = c.post("/yeni", data=form)
        self.assertIn("yalnızca bir kez", r.text)
        creds = re.findall(r"<code>([^<]+)</code></td><td><code>([^<]+)</code>", r.text)
        self.assertEqual(len(creds), 3)
        # Aynı dönem-stüdyo ikinci kez kurulamaz
        r = c.post("/yeni", data=form)
        self.assertIn("zaten var", r.text)
        d = sqlite3.connect(Path(self.tmp.name) / "modulus.db")
        self.addCleanup(d.close)
        self.assertEqual(d.execute("select count(*) from reviews").fetchone()[0], 27)
        # Bir hoca girişi
        h = self.app.test_client()
        t = self.tok(h.get("/giris").text)
        h.post("/giris", data={"csrf": t, "username": creds[0][0], "password": creds[0][1]})
        r = h.get("/studyo/1/puanla", follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(h.get("/studyo/1").status_code, 403)
        # Vize: yürütücü kendi grubuna girer
        r = h.get("/studyo/1/vize")
        t = self.tok(r.text)
        eids = re.findall(r'name="v1_(\d+)"', r.text)
        self.assertTrue(eids)
        r = h.post("/studyo/1/vize", data={"csrf": t, f"v1_{eids[0]}": "60", f"v2_{eids[0]}": "71,5",
                                           f"v1_{eids[-1]}": "150"}, follow_redirects=True)
        self.assertIn("2 vize notu kaydedildi", r.text)  # yalnızca değişen alanlar sayılır
        self.assertIn("kaydedilmedi: 150", r.text)
        self.assertEqual(d.execute("select vize1, vize2 from enrollments where id=?", (eids[0],)).fetchone(), (60.0, 71.5))
        # Başka grubun öğrencisine vize girilemez
        other = d.execute("select e.id from enrollments e join groups g on g.id=e.group_id "
                          "where g.code!='A' limit 1").fetchone()[0]
        h.post("/studyo/1/vize", data={"csrf": t, f"v1_{other}": "10", f"v2_{other}": "10"})
        self.assertEqual(d.execute("select vize1 from enrollments where id=?", (other,)).fetchone()[0], None)
        # Koordinatör: geç öğrenci ekleme, dönemi kapatma, yedek
        t = self.tok(c.get("/studyo/1").text)
        r = c.post("/studyo/1/islem", data={"csrf": t, "act": "add_student", "number": "99", "name": "Geç Gelen",
                                            "group": "B"}, follow_redirects=True)
        self.assertIn("Öğrenci eklendi", r.text)
        self.assertEqual(d.execute("select count(*) from reviews").fetchone()[0], 30)
        r = c.post("/studyo/1/islem", data={"csrf": t, "act": "close"}, follow_redirects=True)
        self.assertEqual(r.status_code, 409)  # v0.5: eksik görüş/vize varken kapanmaz
        self.assertIn("kilitlenmemiş görüş", r.text)
        d.execute("update courses set closed=1 where id=1")
        d.commit()
        page = h.get("/studyo/1/puanla", follow_redirects=True).text
        self.assertFalse(re.findall(r'/studyo/1/puanla/(\d+)', page))  # kapalı dönemde form yok
        t = self.tok(page)
        any_rid = d.execute("select id from reviews where role='Ekip' limit 1").fetchone()[0]
        r = h.post(f"/studyo/1/puanla/{any_rid}", data={"csrf": t, **{f"k{i}": "3" for i in range(7)}},
                   follow_redirects=True)
        self.assertIn("kapatıldı", r.text)
        self.assertEqual(c.get("/yedek").status_code, 200)
        self.assertEqual(h.get("/yedek").status_code, 403)
        self.assertIn("vize notları", c.get("/kayitlar").text)

    def test_units_files_miak(self):
        import io
        from modulus import service
        from modulus.demo import seed
        tmp = Path(self.tmp.name) / "demo"
        app = create_app(tmp, demo=True)
        seed(app.config["DB"], tmp)
        d = sqlite3.connect(tmp / "modulus.db")
        self.addCleanup(d.close)
        d.row_factory = sqlite3.Row
        course = d.execute("select * from courses where id=1").fetchone()
        self.assertIn("D+E", service.units(d, 1))
        sel = service.miak_selection(d, course)
        for unit, picks in sel.items():
            self.assertLessEqual(len(picks), 3)
            vals = [p["item"]["term"] if p["item"]["term"] is not None else p["item"]["final"] for p in picks]
            self.assertEqual(vals, sorted(vals, reverse=True))  # Yüksek ≥ Orta ≥ Sınırda geçer
        with self.assertRaises(ValueError):
            service.set_units(d, 1, "A,Z", 1)
        with self.assertRaises(ValueError):
            service.set_units(d, 1, "A,B\nB,C", 1)
        c = app.test_client()
        t = self.tok(c.get("/giris").text)
        uid = d.execute("select id from users where name='Hoca 1'").fetchone()[0]
        c.post("/giris", data={"csrf": t, "uid": uid})
        t = self.tok(c.get("/studyo/2/dosyalar").text)
        r = c.post("/studyo/2/dosyalar", data={"csrf": t, "unit": "A", "category": "kaynak",
                                                "file": (io.BytesIO(b"%PDF-1.4"), "../../etc/x.pdf")},
                   content_type="multipart/form-data", follow_redirects=True)
        self.assertIn("1 dosya yüklendi", r.text)
        row = d.execute("select * from files where filename like '%x.pdf'").fetchone()
        self.assertNotIn("..", row["stored"])
        self.assertNotIn("/", row["filename"])
        r = c.post("/studyo/2/dosyalar", data={"csrf": t, "unit": "B", "category": "kaynak",
                                                "file": (io.BytesIO(b"x"), "a.pdf")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(c.get("/studyo/2/miak.zip").status_code, 403)


if __name__ == "__main__":
    unittest.main()
