"""MODULUS v0.9: değerlendirme tutarlılığı analizi, öğrenci akademik gelişim haritası, dijital sergi ve bülten.

Bütün testler geçici klasörlerde ve kurgusal verilerle çalışır; girişler gerçek parola akışıyla yapılır (deneme kipi
kapalı). Önizleme görselleri (tests/veri09/*.jpg) Chrome'da pdf.js ile gerçek bir PDF'ten üretilmiş JPEG'lerdir.
"""
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from test_mock import CRIT, EMAIL, ROOT, L, levels, tok
from test_v08 import Base, pdf

from modulus import analysis, development, miak, rules, service
from modulus import db as dbm
from modulus import pdfdoc
from modulus import showcase as sc
from modulus import submissions as subm
from modulus import xlsx

FIX = Path(__file__).with_name("veri09")
JPG = {k: (FIX / f"{k}.jpg").read_bytes() for k in ("yatay_b", "yatay_k", "dikey_b", "dikey_k")}
TPL = json.loads((ROOT / "modulus" / "studios.json").read_text(encoding="utf-8"))


def tpl(studio: str, critical=()) -> dict:
    t = TPL[studio]
    out = {k: t[k] for k in ("topic", "labels", "weights", "desc", "miak")}
    out["critical"] = list(critical)
    return out


def email(name: str) -> str:
    """Mock verisindeki hocalar aynı kimlikle (e-posta) yeniden kullanılır; yeni adlar için test adresi."""
    if name in EMAIL:
        return f"{EMAIL[name]}@mock.edu.tr"
    return re.sub(r"[^a-z0-9]+", ".", subm._ascii(name).lower()).strip(".") + "@test.edu.tr"


def pdf_pages(n: int, text: str = "") -> bytes:
    doc = pdfdoc.Doc(size=pdfdoc.A4_LANDSCAPE)
    for i in range(n):
        p = doc.page()
        p.text(40, 500, f"Pafta {i + 1} {text}", size=24)
    return doc.bytes()


class V09(Base):
    """test_v08.Base + çok stüdyolu veri yardımcıları."""

    def course(self, term, studio, groups, students, crit=None):
        """groups: {kod: [hoca adları]}, students: [(numara, ad, grup)]."""
        people = "\n".join(f"{g};" + ", ".join(f"{n} <{email(n)}>" for n in names) for g, names in groups.items())
        rows = "\n".join(f"{no};{name};{g}" for no, name, g in students)
        cid, _ = service.create_course(self.m.d, term=term, studio=studio, crit=crit or tpl(studio), pass_mark=50,
                                       diff_threshold=0, people=people, students=rows, actor=self.m.admin,
                                       demo=True, seed=3)
        self.m.d.commit()
        return cid

    def lock_course(self, cid, fn):
        """Bütün ana görüşleri kilitler. fn(enrollment satırı, rol) -> düzeyler (None: kilitleme)."""
        d = self.m.d
        course = d.execute("select * from courses where id=?", (cid,)).fetchone()
        w = dbm.criteria(course)["weights"]
        rows = d.execute("select r.id as review_id, r.role, r.user_id, e.*, s.number, g.code from reviews r "
                         "join enrollments e on e.id=r.enrollment_id join students s on s.id=e.student_id "
                         "join groups g on g.id=e.group_id where e.course_id=? and r.role in ('Ekip','Dış 1','Dış 2')",
                         (cid,)).fetchall()
        anyone = d.execute("select user_id from group_teachers gt join groups g on g.id=gt.group_id "
                           "where g.course_id=? order by user_id", (cid,)).fetchone()[0]
        for r in rows:
            lv = fn(r, r["role"])
            if lv is None:
                continue
            uid = r["user_id"] or (d.execute("select user_id from group_teachers where group_id=? order by user_id",
                                             (r["group_id"],)).fetchone()[0] if r["role"] == "Ekip" else anyone)
            d.execute("update reviews set levels=?, score=?, user_id=?, locked_at=datetime('now') where id=?",
                      (json.dumps(lv), rules.score(lv, w), uid, r[0]))
        d.commit()

    def uid(self, name):
        return self.m.uid(name)

    def account(self, name, kind, studio=None):
        uid, _, _ = service.create_account(self.m.d, name, kind, self.m.admin, True, studio=studio, email=email(name))
        self.m.d.commit()
        return uid

    def snapshot(self, tables=("reviews", "decisions", "panel_scores", "enrollments", "submissions")):
        return {t: [tuple(r) for r in self.m.d.execute(f"select * from {t} order by 1")] for t in tables}


# ============================================================================ 1: değerlendirme tutarlılığı analizi
class Analysis(V09):
    def setUp(self):
        super().setUp()
        m = self.m
        # Grup B çok başarılı (herkes 4), grup D zayıf (herkes 1): başarı düzeyi farklı, değerlendirme tutarlı.
        # Grup C'nin fiziksel jürisi bağımsız jürilerden belirgin yüksek. Grup A ortak yürütülür (Ayşe + Burak).
        plan = {"A": (levels(3), levels(3), levels(2)), "B": (levels(4), levels(4), levels(4)),
                "C": (levels(4), levels(2), levels(2)), "D": (levels(1), levels(1), levels(1))}
        for e in m.enrollments():
            m.score(e["id"], *plan[e["code"]])

    def tables(self, need=None):
        rows = analysis.project_rows(self.m.d, self.m.course())
        lim, need = analysis.limits(self.m.d), need or analysis.min_n(self.m.d)
        return rows, analysis.group_table(rows, lim, need, False), analysis.teacher_table(rows, lim, need)

    def test_same_projects_compared_group_level_not_misread(self):
        rows, groups, _ = self.tables()
        g = {x["group"]: x for x in groups}
        # B ve D'nin notları çok farklı, ama aynı projelerde fiziksel ve bağımsız jüri aynı → fark 0.
        self.assertEqual(g["B"]["physical"], 100)
        self.assertEqual(g["D"]["physical"], 25)
        self.assertEqual(g["B"]["diff"], 0)
        self.assertEqual(g["D"]["diff"], 0)
        self.assertEqual(g["C"]["diff"], 50)       # 100 − mean(50, 50)
        self.assertEqual(g["A"]["diff"], 75 - (75 + 50) / 2)
        self.assertEqual(g["A"]["ext_gap"], 25)    # iki bağımsız jüri arasındaki mutlak fark
        self.assertEqual({x["n"] for x in groups}, {4})
        # Grup başına 4 proje < 5: renk verilmez, "Yetersiz veri".
        self.assertEqual({x["color"] for x in groups}, {"yetersiz"})

    def test_color_limits_and_min_n_are_admin_settings(self):
        analysis.save_settings(self.m.d, 5, 10, 15, 3, self.m.admin)
        _, groups, _ = self.tables()
        g = {x["group"]: x["color"] for x in groups}
        self.assertEqual(g, {"A": "turuncu", "B": "yesil", "C": "kirmizi", "D": "yesil"})   # A: |12,5|, C: |50|
        analysis.save_settings(self.m.d, 20, 40, 60, 3, self.m.admin)
        _, groups, _ = self.tables()
        self.assertEqual({x["group"]: x["color"] for x in groups}, {"A": "yesil", "B": "yesil", "C": "turuncu",
                                                                 "D": "yesil"})
        with self.assertRaises(ValueError):
            analysis.save_settings(self.m.d, 10, 5, 15, 3, self.m.admin)
        self.m.d.commit()
        self.assertEqual(analysis.color(5, 5), "yesil")
        self.assertEqual(analysis.color(-5.01, 5), "sari")
        self.assertEqual(analysis.color(10.01, 5), "turuncu")
        self.assertEqual(analysis.color(15.01, 5), "kirmizi")
        self.assertEqual(analysis.color(0, 4), "yetersiz")
        # Web: yönetici kaydeder, koordinatör kaydedemez.
        a = self.admin()
        r = self.m.post(a, "/analiz", {"a": "4", "b": "8", "c": "12", "n": "6"}, page="/analiz", follow_redirects=True)
        self.assertIn("Renk sınırları kaydedildi", r.text)
        self.assertEqual(analysis.limits(self.m.d), (4.0, 8.0, 12.0))

    def test_joint_group_guest_jury_and_individual_teacher(self):
        m = self.m
        a = m.enrollments("A")[0]
        # Konuk jürili fiziksel jüri: yürütücü ekibin kendi notu (guest 0) panel ortalamasından ayrıdır.
        m.d.execute("insert into panel_scores(enrollment_id,guest_id,levels,score) values(?,0,?,?)",
                    (a["id"], json.dumps(levels(4)), 100))
        m.d.execute("insert into panel_scores(enrollment_id,guest_id,levels,score) values(?,1,?,?)",
                    (a["id"], json.dumps(levels(2)), 50))
        m.d.commit()
        rows, groups, teachers = self.tables()
        row = next(r for r in rows if r["course_id"] == self.cid and r["group"] == "A" and r["own"] == 100)
        self.assertEqual(row["physical"], 75)      # kilitli fiziksel jüri notu değişmez
        self.assertEqual(row["guests"], 1)
        t = {x["label"]: x for x in teachers}
        self.assertIn("Ayşe Kaya · Burak Çelik", t)
        self.assertTrue(t["Ayşe Kaya · Burak Çelik"]["joint"])
        self.assertFalse(t["Cem Doğan"]["joint"])
        self.assertTrue({x["group"]: x for x in groups}["A"]["joint"])
        # Ekip satırı tek bir yürütücüye bölünmez: Ayşe ya da Burak adına ayrı satır yok.
        self.assertNotIn("Ayşe Kaya", t)
        page = self.admin().get(f"/analiz?tum=1").text
        self.assertIn("ortak değerlendirme", page)

    def test_missing_independent_and_referred_projects(self):
        m = self.m
        b = m.enrollments("B")
        rv = m.reviews(b[0]["id"])
        m.d.execute("update reviews set locked_at=null where id=?", (rv["Dış 2"]["id"],))
        m.d.commit()
        rows, groups, _ = self.tables()
        g = {x["group"]: x for x in groups}
        self.assertEqual(g["B"]["n"], 3)
        self.assertEqual(g["B"]["missing_ext"], 1)
        self.assertEqual(sum(1 for r in rows if not r["comparable"]), 1)
        # Hakeme giden proje sayılır; hakem kararı ve ağırlıklı not karşılaştırmayı değiştirmez.
        c0 = m.enrollments("C")[0]["id"]
        before = next(r for r in rows if r["comparable"] and r["group"] == "C")["diff"]
        st = analysis.stats(rows)
        self.assertEqual(st["referred"], sum(1 for r in rows if r["comparable"] and r["referred"]))
        m.d.execute("insert or replace into decisions(enrollment_id,user_id,final,reason) values(?,?,?,?)",
                    (c0, m.mod, 25, "hakem kararı"))
        m.d.commit()
        self.assertEqual(m.item(c0)["status"], "Hakem kararı")
        rows2, _, _ = self.tables()
        after = next(r for r in rows2 if r["comparable"] and r["group"] == "C")["diff"]
        self.assertEqual(before, after)              # hakem kararı (25) karşılaştırmaya girmez
        self.assertTrue(next(r for r in rows2 if r["comparable"] and r["group"] == "C")["referred"])

    def test_web_permissions_and_blind_confidentiality(self):
        m = self.m
        cid5 = self.course("2027 Güz", "V", {"A": ["Vural Hoca"], "B": ["Vesile Hoca"], "C": ["Veli Hoca"]},
                           [(f"5500{i:02d}", f"Beş {i}", "ABC"[i % 3]) for i in range(9)], tpl("V"))
        self.lock_course(cid5, lambda e, role: levels(3))
        coord = self.account("Koor Üç", "koordinator", "III")
        genel = self.account("Genel Koor", "genel")
        hakem = self.account("Hakem Kişi", "hakem")
        for c, code in ((self.admin(), 200), (self.staff(genel, "genel"), 200), (self.staff(coord, "coord:III"), 200)):
            self.assertEqual(c.get("/analiz?tum=1").status_code, code)
        page = self.staff(coord, "coord:III").get("/analiz?tum=1").text
        self.assertIn("STD III", page.replace("Stüdyo III", "STD III"))
        self.assertNotIn("Vural Hoca", page)       # başka stüdyonun verisi görünmez
        self.assertIn("Vural Hoca", self.admin().get("/analiz?tum=1").text)
        for c in (self.staff(m.uid("Cem Doğan"), "yurutucu"), self.staff(hakem, "hakem")):
            for url in ("/analiz", "/analiz.xlsx", "/analiz.pdf"):
                self.assertEqual(c.get(url).status_code, 403, url)
        self.assertEqual(m.app.test_client().get("/analiz").status_code, 302)
        st = self.ready(m.enrollments()[0]["number"])
        r = st.get("/analiz")
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("/analiz", r.location)
        # Kör değerlendirme: koordinatörün bu stüdyoda kilitlemediği bağımsız görüşü varsa stüdyo analizde yer almaz.
        rv = m.reviews(m.enrollments("B")[0]["id"])["Dış 1"]
        m.d.execute("update reviews set user_id=?, locked_at=null where id=?", (coord, rv["id"]))
        m.d.commit()
        page = self.staff(coord, "coord:III").get("/analiz?tum=1").text
        self.assertIn("kör değerlendirme gizliliği", page)
        self.assertNotIn("Cem Doğan", page)

    def test_exports_and_no_side_effects(self):
        before = self.snapshot()
        a = self.admin()
        r = a.get("/analiz.xlsx?tum=1")
        self.assertEqual(r.status_code, 200)
        sheets = zipfile.ZipFile(io.BytesIO(r.data)).namelist()
        self.assertGreaterEqual(sum(1 for n in sheets if n.startswith("xl/worksheets/sheet")), 5)
        self.assertTrue(any("Karşılaştırılabilir proje" in str(x) for x in xlsx.read_xlsx(r.data)))
        p = a.get("/analiz.pdf?tum=1")
        self.assertEqual(p.status_code, 200)
        self.assertTrue(p.data.startswith(b"%PDF") and p.data.rstrip().endswith(b"%%EOF"))
        html = a.get("/analiz?tum=1").text
        for word in ("sıralama", "1.", "en iyi", "en kötü"):
            self.assertNotIn(f"<td>{word}", html)
        self.assertIn("performans sınıflandırması değildir", html)
        self.assertEqual(before, self.snapshot())  # analiz hiçbir notu ya da kararı değiştirmez

    def test_trend_across_terms(self):
        cid2 = self.course("2028 Bahar", "III", {"A": ["Ayşe Kaya"], "B": ["Cem Doğan"], "C": ["Deniz Ekin"]},
                           [(f"7700{i:02d}", f"Yedi {i}", "ABC"[i % 3]) for i in range(9)], tpl("III"))
        self.lock_course(cid2, lambda e, role: levels(4) if role == "Ekip" else levels(3))
        rows = analysis.project_rows(self.m.d, self.m.course()) + \
            analysis.project_rows(self.m.d, self.m.course(cid2))
        tr = analysis.trend(rows)
        self.assertEqual([t["term"] for t in tr], ["2027 Güz", "2028 Bahar"])
        self.assertEqual(tr[1]["diff"], 25)
        # Yürütücü filtresi o kişinin (ya da ekibin) dönemler boyunca eğilimini verir.
        cem = self.uid("Cem Doğan")
        page = self.admin().get(f"/analiz?tum=1&hoca={cem}").text
        self.assertIn("2028 Bahar", page)
        self.assertIn("<svg", page)


# ============================================================================ 2: öğrenci akademik gelişim haritası
class Development(V09):
    NO = "2199999"

    def setUp(self):
        super().setUp()
        # Bir öğrenci sekiz stüdyoyu dönem dönem alır; Stüdyo III'ü iki kez alır (tekrar). Her stüdyoda üç grup.
        terms = ["2023 Güz", "2024 Bahar", "2024 Güz", "2025 Bahar", "2025 Güz", "2026 Bahar", "2026 Güz",
                 "2027 Bahar", "2027 Güz"]
        studios = ["I", "II", "III", "III", "IV", "V", "VI", "VII", "VIII"]
        self.value = {}
        self.cids = []
        for k, (term, st) in enumerate(zip(terms, studios)):
            groups = {"A": [f"Hoca {st}{k} A"], "B": [f"Hoca {st}{k} B"], "C": [f"Hoca {st}{k} C"]}
            students = [(self.NO, "Gelişim Öğrencisi", "A")] + [(f"21{k:02d}{i:03d}", f"Diğer {k}-{i}", "ABC"[i % 3])
                                                                  for i in range(1, 6)]
            cid = self.course(term, st, groups, students, tpl(st))
            v = [1, 2, 2, 3, 3, 3, 4, 4, 4][k]   # ilk III denemesi 2, tekrarı 3
            self.value[cid] = v
            self.lock_course(cid, lambda e, role, v=v: levels(v) if e["number"] == self.NO else levels(3))
            self.cids.append(cid)

    def test_matrix_eight_studios_repeat_and_bands(self):
        data = development.build(self.m.d, self.NO)
        self.assertEqual(data["cols"], development.STUDIO_COLUMNS)
        self.assertEqual(len(data["entries"]), 9)
        self.assertEqual(data["repeated"], {"III": 2})
        self.assertEqual(len(data["completed"]), 9)
        codes = {r["code"]: r for r in data["rows"]}
        self.assertTrue(codes)
        for r in data["rows"]:
            for cell in r["cells"]:
                if cell["value"] is None:
                    self.assertEqual(cell["band"], "g0")   # değerlendirilmemiş: gri, sıfır değil
                    self.assertTrue(cell["why"])
        # Tekrar: iki kayıt da korunur, renk son denemeye göredir.
        r = next(r for r in data["rows"] if any(c["studio"] == "III" and len(c["attempts"]) == 2 for c in r["cells"]))
        cell = next(c for c in r["cells"] if c["studio"] == "III")
        self.assertEqual([a["value"] for a in cell["attempts"]], [2, 3])
        self.assertEqual(cell["band"], "g4")
        self.assertEqual([development.band(x) for x in (0, 1.99, 2, 2.49, 2.5, 2.99, 3, 4, None)],
                         ["g1", "g1", "g2", "g2", "g3", "g3", "g4", "g4", "g0"])
        # Asgari düzeyin altı: STD I (1,0) bütün ölçütler.
        self.assertTrue(all(b["value"] == 1 for b in data["below"]))
        self.assertEqual(len(data["below"]), len(TPL["I"]["labels"]))
        # Seçilen yeterlilik için kronolojik seri
        xs, vs = development.series(data, data["codes"][0])
        self.assertEqual(len(xs), len(vs))

    def test_only_same_competency_criteria_combined(self):
        m = self.m
        cid = self.cids[-1]   # VIII
        crit = TPL["VIII"]
        lv = [i % 5 for i in range(len(crit["labels"]))]
        self.lock_course(cid, lambda e, role: lv if e["number"] == self.NO else levels(3))
        data = development.build(m.d, self.NO)
        en = next(x for x in data["entries"] if x["course"]["id"] == cid)
        for code, idx in en["mapped"].items():
            self.assertAlmostEqual(en["outcomes"][code], sum(lv[i] for i in idx) / len(idx))
            self.assertEqual(sorted(idx), [i for i, cs in enumerate(crit["miak"]) if code in cs])

    def test_unfinalized_term_is_not_zero(self):
        m = self.m
        cid = self.cids[-1]
        eid = m.d.execute("select e.id from enrollments e join students s on s.id=e.student_id "
                          "where s.number=? and e.course_id=?", (self.NO, cid)).fetchone()[0]
        m.d.execute("update reviews set locked_at=null where enrollment_id=? and role='Dış 2'", (eid,))
        m.d.commit()
        data = development.build(m.d, self.NO)
        col = development.STUDIO_COLUMNS.index("VIII")
        for r in data["rows"]:
            cell = r["cells"][col]
            if cell["attempts"]:
                self.assertIsNone(cell["value"])
                self.assertEqual(cell["band"], "g0")
                self.assertEqual(cell["why"], "Not kesinleşmedi")

    def test_permissions(self):
        m = self.m
        url = f"/ogrenci/{self.NO}/gelisim"
        genel = self.account("Genel Koor", "genel")
        c3 = self.account("Koor Üç", "koordinator", "III")
        c4 = self.account("Koor Dört", "koordinator", "IV")
        hakem = self.account("Hakem Kişi", "hakem")
        self.assertEqual(self.admin().get(url).status_code, 200)
        self.assertEqual(self.staff(genel, "genel").get(url).status_code, 200)
        self.assertEqual(self.staff(c3, "coord:III").get(url).status_code, 200)
        self.assertEqual(self.staff(c4, "coord:IV").get(url).status_code, 200)   # öğrenci IV'ü almış
        # Koordinatör başka stüdyoların yalnızca yeterlilik ortalamalarını görür; notlar ve dosyalar gizlidir.
        data = development.build(m.d, self.NO, True, {"IV"})
        hidden = [en for en in data["entries"] if en["hidden"]]
        self.assertEqual(len(hidden), 8)
        self.assertTrue(all(en["final"] is None and not en["subs"] and not en["ops"] for en in hidden))
        self.assertTrue(all(en["outcomes"] for en in hidden))
        page = self.staff(c4, "coord:IV").get(url).text
        self.assertIn("yalnızca yeterlilik ortalamaları", page)
        c_other = self.account("Koor Dokuz", "koordinator", "III")
        m.d.execute("delete from studio_coordinators where user_id=?", (c_other,))
        m.d.execute("insert into studio_coordinators values('IX', ?)", (c_other,))
        m.d.commit()
        self.assertEqual(self.staff(c_other, "coord:IX").get(url).status_code, 403)
        self.assertEqual(self.staff(hakem, "hakem").get(url).status_code, 403)
        # Kendi öğrencisi (not kesinleşmiş): görür, ama bağımsız jürilerin tek tek düzeylerini görmez.
        own = self.uid("Hoca VIII8 A")
        r = self.staff(own, "yurutucu").get(url)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("Bağımsız 1", r.text)
        self.assertIn("Bağımsız 1", self.admin().get(url).text)
        # Başka grubun hocası (öğrencisi değil): göremez.
        self.assertEqual(self.staff(self.uid("Hoca VIII8 B"), "yurutucu").get(url).status_code, 403)
        # Öğrenci kendi gelişim puanlarını göremez; anonim kullanıcı girişe yönlenir.
        st = self.ready(self.NO)
        r = st.get(url)
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("gelisim", r.location)
        self.assertNotIn("Akademik gelişim", st.get("/teslimlerim", follow_redirects=True).text)
        self.assertEqual(m.app.test_client().get(url).status_code, 302)
        self.assertEqual(self.admin().get(url + ".pdf").data[:4], b"%PDF")

    def test_bias_guard_for_pending_evaluators(self):
        m = self.m
        url = f"/ogrenci/{self.NO}/gelisim"
        cid = self.cids[-1]
        eid = m.d.execute("select e.id from enrollments e join students s on s.id=e.student_id "
                          "where s.number=? and e.course_id=?", (self.NO, cid)).fetchone()[0]
        rv = m.reviews(eid)
        # 1) Bağımsız jüri görüşünü kilitlemediyse (koordinatör olsa bile) harita ve geçmiş kapalıdır.
        c8 = self.account("Koor Sekiz", "koordinator", "VIII")
        m.d.execute("update reviews set user_id=?, locked_at=null where id=?", (c8, rv["Dış 1"]["id"]))
        m.d.commit()
        coord = self.staff(c8, "coord:VIII")
        r = coord.get(url)
        self.assertEqual(r.status_code, 403)
        self.assertIn("değerlendirmeniz kesinleşince", r.text)
        page = coord.get(f"/ogrenci?no={self.NO}").text
        self.assertIn("Ön yargı oluşmaması", page)
        self.assertNotIn("Final", page.split("Ön yargı")[1][:400])
        # 2) Hakem: karar vermeden önce göremez.
        m.d.execute("update reviews set locked_at=datetime('now') where id=?", (rv["Dış 1"]["id"],))
        if "Moderatör" not in rv:
            m.d.execute("insert into reviews(enrollment_id,role,user_id) values(?, 'Moderatör', ?)", (eid, m.mod))
        else:
            m.d.execute("update reviews set user_id=? where id=?", (m.mod, rv["Moderatör"]["id"]))
        m.d.execute("insert or replace into studio_coordinators values('VIII', ?)", (m.mod,))
        m.d.commit()
        self.assertEqual(self.staff(m.mod, "coord:VIII").get(url).status_code, 403)
        # 3) Yürütücü: kendi grubundaki öğrencinin notu kesinleşmeden açılmaz.
        own = self.uid("Hoca VIII8 A")
        m.d.execute("update reviews set locked_at=null where id=?", (rv["Dış 2"]["id"],))
        m.d.commit()
        r = self.staff(own, "yurutucu").get(url)
        self.assertEqual(r.status_code, 403)
        self.assertIn("kesinleştikten sonra", r.text)


# ============================================================================ 3: dijital sergi ve bülten
class Showcase(V09):
    def setUp(self):
        super().setUp()
        m = self.m
        for e in m.enrollments():
            m.score(e["id"], levels(3), levels(3), levels(3))
        self.open_all()
        self.B = m.enrollments("B")
        self.cem = self.staff(m.uid("Cem Doğan"), "yurutucu")
        self.page = f"/studyo/{self.cid}/sonuclar"

    def final(self, eid, data):
        e = subm.enrollment_info(self.m.d, eid)
        saved = self.store.save_pdf(io.BytesIO(data), f"{e['course_id']}/{eid}", "final", 50 * 1024 * 1024)
        subm.record(self.m.d, e, "final", saved, "final.pdf", False)
        self.m.d.commit()
        return saved["sha256"]

    def toggle(self, c, eid, kind, json_=True):
        kw = {"headers": {"X-Requested-With": "fetch"}} if json_ else {"follow_redirects": True}
        return self.m.post(c, f"/sergi-secimi/{eid}/{kind}", {"next": self.page}, page=self.page, **kw)

    def upload(self, c, eid, sha, page, size, data):
        return self.m.post(c, f"/onizleme/{eid}/sayfa", {"sha": sha, "page": str(page), "size": size,
                                                         "file": (io.BytesIO(data), "s.jpg")},
                           page=self.page, headers={"X-Requested-With": "fetch"})

    def make_previews(self, c, eid, sha, pages=2):
        for p in range(1, pages + 1):
            big, small = (JPG["yatay_b"], JPG["yatay_k"]) if p % 2 else (JPG["dikey_b"], JPG["dikey_k"])
            self.assertEqual(self.upload(c, eid, sha, p, "b", big).status_code, 200)
            self.assertEqual(self.upload(c, eid, sha, p, "k", small).status_code, 200)
        r = self.m.post(c, f"/onizleme/{eid}/bitti", {"sha": sha, "pages": str(pages)}, page=self.page,
                        headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.status_code, 200, r.text)
        return r.get_json()

    def test_one_click_toggle_no_duplicates_and_undo(self):
        m, eid = self.m, self.B[0]["id"]
        page = self.cem.get(self.page).text
        self.assertIn("Sergiye gönder", page)
        self.assertIn("Bültene gönder", page)
        r = self.toggle(self.cem, eid, "sergi")
        self.assertEqual(r.get_json()["label"], "Sergiye gönderildi ✓")
        self.assertTrue(r.get_json()["on"])
        self.assertIn("Sergiye gönderildi ✓", self.cem.get(self.page).text)
        r = self.toggle(self.cem, eid, "bulten", json_=False)     # betiksiz form yolu
        self.assertIn("Bültene gönderildi ✓", r.text)
        self.assertEqual(m.d.execute("select count(*) from showcase where enrollment_id=?", (eid,)).fetchone()[0], 1)
        row = sc.row(m.d, eid)
        self.assertEqual((row["exhibit"], row["bulletin"]), (1, 1))
        r = self.toggle(self.cem, eid, "sergi")                   # ikinci tık geri alır, bülten etkilenmez
        self.assertFalse(r.get_json()["on"])
        self.assertEqual(r.get_json()["label"], "Sergiye gönder")
        row = sc.row(m.d, eid)
        self.assertEqual((row["exhibit"], row["bulletin"]), (0, 1))
        self.assertEqual(m.d.execute("select count(*) from showcase").fetchone()[0], 1)
        # Öğrenci onayı ya da ek bilgi istenmez; kayıt günlüğe yazılır.
        self.assertTrue(m.d.execute("select 1 from audit where action like 'sergi seçimi%'").fetchone())

    def test_selection_permissions(self):
        m = self.m
        other = m.enrollments("C")[0]["id"]
        self.assertEqual(self.toggle(self.cem, other, "sergi").status_code, 403)   # başka grubun öğrencisi
        hakem = self.account("Hakem Kişi", "hakem")
        self.assertEqual(self.toggle(self.staff(hakem, "hakem"), other, "sergi").status_code, 403)
        c3 = self.account("Koor Üç", "koordinator", "III")
        c5 = self.account("Koor Beş", "koordinator", "V")
        self.assertEqual(self.toggle(self.staff(c3, "coord:III"), other, "sergi").status_code, 200)
        self.assertEqual(self.toggle(self.staff(c5, "coord:V"), other, "bulten").status_code, 403)
        self.assertEqual(self.toggle(self.staff(self.account("Genel Koor", "genel"), "genel"), other,
                                     "bulten").status_code, 200)
        self.assertEqual(self.toggle(self.admin(), other, "bulten").status_code, 200)  # geri alır
        # Dönem devamsızı seçilemez.
        m.d.execute("update enrollments set absent=1 where id=?", (self.B[1]["id"],))
        m.d.commit()
        self.assertEqual(self.toggle(self.cem, self.B[1]["id"], "sergi").status_code, 409)
        # Öğrenci ve anonim kullanıcı seçim yapamaz.
        self.assertIn(m.app.test_client().post(f"/sergi-secimi/{other}/sergi").status_code, (302, 400, 403))
        st = self.ready(self.B[0]["number"])
        r = st.post(f"/sergi-secimi/{self.B[0]['id']}/sergi", data={"csrf": tok(st.get("/teslimlerim").text)})
        self.assertIn(r.status_code, (302, 403))
        self.assertIsNone(sc.row(m.d, self.B[0]["id"]))

    def test_multi_page_previews_validation_and_cover(self):
        m, eid = self.m, self.B[0]["id"]
        sha = self.final(eid, pdf_pages(3))
        self.toggle(self.cem, eid, "sergi")
        st = self.cem.get(f"/onizleme/{eid}/durum").get_json()
        self.assertEqual((st["state"], st["sha"]), ("gerekli", sha))
        self.assertTrue(st["pdf"].endswith("/final") or "final" in st["pdf"])
        # Doğrulama: yanlış özet, JPEG olmayan dosya, çözünürlük sınırı, sayfa sınırı, eksik sayfa.
        self.assertEqual(self.upload(self.cem, eid, "0" * 64, 1, "b", JPG["yatay_b"]).status_code, 422)
        self.assertEqual(self.upload(self.cem, eid, sha, 1, "b", b"%PDF-1.4 sahte").status_code, 422)
        self.assertEqual(self.upload(self.cem, eid, sha, 1, "k", JPG["yatay_b"]).status_code, 422)  # 2400 px > 1000
        self.assertEqual(self.upload(self.cem, eid, sha, sc.MAX_PAGES + 1, "k", JPG["yatay_k"]).status_code, 422)
        self.assertEqual(self.upload(self.cem, eid, sha, 1, "x", JPG["yatay_k"]).status_code, 422)
        other = m.enrollments("C")[0]["id"]
        self.assertEqual(self.upload(self.cem, other, sha, 1, "k", JPG["yatay_k"]).status_code, 403)
        self.upload(self.cem, eid, sha, 1, "b", JPG["yatay_b"])
        r = m.post(self.cem, f"/onizleme/{eid}/bitti", {"sha": sha, "pages": "3"}, page=self.page,
                   headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.status_code, 422)                       # eksik görseller
        info = self.make_previews(self.cem, eid, sha, 3)
        self.assertEqual((info["state"], info["pages"]), ("hazir", 3))
        # Oran korunur: yatay ve dikey görseller kendi ölçüleriyle saklanır.
        dims = {(r["page"], r["size"]): (r["width"], r["height"]) for r in
                m.d.execute("select * from previews where enrollment_id=?", (eid,))}
        self.assertEqual(dims[(1, "b")], pdfdoc.jpeg_info(JPG["yatay_b"])[:2])
        self.assertEqual(dims[(2, "b")], pdfdoc.jpeg_info(JPG["dikey_b"])[:2])
        self.assertGreater(dims[(1, "b")][0], dims[(1, "b")][1])
        self.assertLess(dims[(2, "b")][0], dims[(2, "b")][1])
        # Personel görseli: yetkili hoca açar, önbelleğe alınmaz; anonim kullanıcı açamaz.
        r = self.cem.get(f"/onizleme/{eid}/2-b.jpg")
        self.addCleanup(r.close)
        self.assertEqual((r.status_code, r.data), (200, JPG["dikey_b"]))
        self.assertIn("no-store", r.headers["Cache-Control"])
        self.assertEqual(m.app.test_client().get(f"/onizleme/{eid}/2-b.jpg").status_code, 302)
        # Kapak sayfası seçimi; olmayan sayfa reddedilir.
        r = m.post(self.cem, f"/sergi-secimi/{eid}/kapak", {"page": "2"}, page=self.page,
                   headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(sc.row(m.d, eid)["cover"], 2)
        r = m.post(self.cem, f"/sergi-secimi/{eid}/kapak", {"page": "9"}, page=self.page,
                   headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.status_code, 422)
        # Görseller bir kez üretilir: durum hazırken sayfa yeniden açılınca yeniden üretim istenmez.
        self.assertEqual(self.cem.get(f"/onizleme/{eid}/durum").get_json()["state"], "hazir")
        self.assertNotIn('data-state="gerekli"', self.cem.get(self.page).text)
        # Öğrenci final PDF'ini değiştirirse önizleme yeniden gerekir (eski özet geçersiz).
        self.final(eid, pdf_pages(2, "yeni"))
        self.assertEqual(self.cem.get(f"/onizleme/{eid}/durum").get_json()["state"], "gerekli")

    def test_preview_failure_does_not_break_anything(self):
        m, eid = self.m, self.B[0]["id"]
        sha = self.final(eid, b"%PDF-1.4\n% bozuk\n%%EOF\n")
        self.toggle(self.cem, eid, "sergi")
        r = m.post(self.cem, f"/onizleme/{eid}/bitti", {"sha": sha, "pages": "0", "error": "Invalid PDF structure."},
                   page=self.page, headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(sc.preview_info(m.d, eid)["state"], "hata")
        page = self.cem.get(self.page)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Önizleme oluşturulamadı", page.text)
        a = self.admin()
        adm = a.get("/sergi-yonetimi")
        self.assertEqual(adm.status_code, 200)
        self.assertIn("PDF önizlemesi oluşturulamadı", adm.text)
        # Yayımlanacak proje yoksa yayın reddedilir; sistem çalışmaya devam eder.
        key = dbm.term_key("2027 Güz")
        r = m.post(a, "/sergi-yonetimi", {"act": "publish", "term": key, "checked": "1"}, page="/sergi-yonetimi",
                   follow_redirects=True)
        self.assertIn("Yayımlanabilecek proje yok", r.text)
        self.assertEqual(a.get(f"/studyo/{self.cid}").status_code, 200)

    def publish_ready(self):
        """İki proje sergiye ve bültene, önizlemeleri hazır; bir proje bültende ama final PDF'i yok."""
        m = self.m
        for i, eid in enumerate((self.B[0]["id"], self.B[1]["id"])):
            sha = self.final(eid, pdf_pages(2, f"proje {i}"))
            self.toggle(self.cem, eid, "sergi")
            self.toggle(self.cem, eid, "bulten")
            self.make_previews(self.cem, eid, sha, 2)
        self.toggle(self.cem, self.B[2]["id"], "bulten")
        return dbm.term_key("2027 Güz")

    def test_publish_flow_public_page_and_unpublish(self):
        m = self.m
        anon = m.app.test_client()
        # Kurulumda hiçbir şey kamuya açık değildir.
        r = anon.get("/sergi")
        self.assertEqual(r.status_code, 200)
        self.assertIn("yayımlanmış sergi bulunmuyor", r.text)
        key = self.publish_ready()
        self.assertNotIn("Mock Öğrenci", anon.get("/sergi").text)     # sergiye göndermek yayımlamak değildir
        tokens = [sc.row(m.d, e["id"])["token"] for e in self.B[:2]]
        self.assertEqual(anon.get(f"/sergi/g/{tokens[0]}/1-k.jpg").status_code, 404)
        # Taslak önizleme yalnızca yönetici / genel koordinatör içindir.
        self.assertEqual(anon.get(f"/sergi?onizleme={key}").status_code, 404)
        self.assertEqual(self.cem.get(f"/sergi?onizleme={key}").status_code, 404)
        a = self.admin()
        self.assertIn("Taslak önizleme", a.get(f"/sergi?onizleme={key}").text)
        # Yayımlama: onay kutusu zorunlu; koordinatör ve yürütücü yayımlayamaz.
        c3 = self.staff(self.account("Koor Üç", "koordinator", "III"), "coord:III")
        for c in (self.cem, c3):
            r = m.post(c, "/sergi-yonetimi", {"act": "publish", "term": key, "checked": "1"}, page="/sergi-yonetimi"
                       if c is c3 else self.page)
            self.assertEqual(r.status_code, 403)
        self.assertNotIn("Sergiyi yayımla</button>", c3.get("/sergi-yonetimi").text)
        r = m.post(a, "/sergi-yonetimi", {"act": "publish", "term": key}, page="/sergi-yonetimi", follow_redirects=True)
        self.assertIn("kişisel bilgi kontrolünü onaylayın", r.text)
        r = m.post(a, "/sergi-yonetimi", {"act": "publish", "term": key, "checked": "1"}, page="/sergi-yonetimi",
                   follow_redirects=True)
        self.assertIn("Sergi yayında: 2 proje", r.text)
        pub = anon.get("/sergi")
        html = pub.text
        self.assertIn("Mock Öğrenci", html)
        self.assertIn("Mock konut", html)          # proje konusu
        self.assertIn("Cem Doğan", html)           # yürütücü
        self.assertIn("default-src 'self'", pub.headers["Content-Security-Policy"])
        self.assertNotIn("<style", html)
        self.assertNotIn("style=", html)
        self.assertNotIn("<script>", html)                         # satır içi betik yok (yalnızca JSON veri)
        # Kişisel/akademik veri sızmaz: numara, not, jüri, hakem, orijinal PDF bağlantısı yok.
        for e in m.enrollments():
            self.assertNotIn(e["number"], html)
        for word in ("Final", "jüri", "Hakem", "/teslim", ".pdf", "Dış 1", "Dönem notu", "Fiziksel"):
            self.assertNotIn(word, html, word)
        img = anon.get(f"/sergi/g/{tokens[0]}/1-k.jpg")
        self.addCleanup(img.close)
        self.assertEqual((img.status_code, img.data), (200, JPG["yatay_k"]))
        self.assertIn("public", img.headers["Cache-Control"])
        self.assertEqual(anon.get(f"/sergi/g/{tokens[0]}/3-k.jpg").status_code, 404)
        self.assertEqual(anon.get("/sergi/g/yok-boyle-bir-anahtar/1-k.jpg").status_code, 404)

        # Seçimden çıkarılan proje yayından hemen kalkar; güncelleme yeni seçkiyi yansıtır.
        self.toggle(self.cem, self.B[1]["id"], "sergi")
        self.assertEqual(anon.get(f"/sergi/g/{tokens[1]}/1-k.jpg").status_code, 404)
        self.assertEqual(html.count('class="sx-card"'), 2)
        self.assertEqual(anon.get("/sergi").text.count('class="sx-card"'), 1)
        # Arşiv, bağlantı ve QR kod
        adm = a.get("/sergi-yonetimi?tum=1").text
        self.assertIn("Yayımlanmış sergiler arşivi", adm)
        self.assertIn("Bağlantıyı kopyala", adm)
        q = a.get(f"/sergi-yonetimi/qr.png?donem={key}")
        self.assertEqual((q.status_code, q.data[:8]), (200, b"\x89PNG\r\n\x1a\n"))
        self.assertIn(b"<svg", a.get(f"/sergi-yonetimi/qr.svg?donem={key}").data)
        self.assertEqual(c3.get(f"/sergi-yonetimi/qr.png?donem={key}").status_code, 403)
        # Yayından kaldırma: kamu sayfası ve görseller kapanır, seçki korunur.
        r = m.post(a, "/sergi-yonetimi", {"act": "unpublish", "term": key}, page="/sergi-yonetimi",
                   follow_redirects=True)
        self.assertIn("yayından kaldırıldı", r.text)
        self.assertIn("yayımlanmış sergi bulunmuyor", anon.get("/sergi").text)
        self.assertEqual(anon.get(f"/sergi/g/{tokens[0]}/1-k.jpg").status_code, 404)
        self.assertEqual(sc.row(m.d, self.B[0]["id"])["exhibit"], 1)
        # Öğrenci de kamu sergisini görebilir ama yönetim ekranını göremez.
        st = self.ready(self.B[0]["number"])
        self.assertEqual(st.get("/sergi").status_code, 200)
        self.assertEqual(st.get("/sergi-yonetimi").status_code, 302)

    def test_bulletin_zip_catalog_and_kunye(self):
        m = self.m
        key = self.publish_ready()
        before_pdfs = sorted(p.name for p in self.store.root.rglob("*.pdf"))
        a = self.admin()
        page = a.get("/sergi-yonetimi?tab=bulten").text
        self.assertIn("Bülten havuzu", page)
        self.assertIn("final PDF yüklenmemiş", page)
        x = a.get("/bulten/kunyeler.xlsx")
        self.assertEqual(x.status_code, 200)
        rows = xlsx.read_xlsx(x.data)
        self.assertEqual(rows[0][:4], ["Öğrenci adı soyadı", "Akademik yıl", "Dönem", "Stüdyo"])
        self.assertNotIn("Öğrenci no", rows[0])
        self.assertEqual(len(rows), 4)                               # başlık + 3 proje
        z = a.get("/bulten/bulten.zip")
        data = z.get_data()
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        self.assertIn("Tüm proje künyeleri.xlsx", names)
        self.assertIn("Dönem kataloğu.pdf", names)
        self.assertIn("UYARILAR.txt", names)
        for folder in ("Proje künyeleri", "Pafta görselleri", "PDF dosyaları"):
            self.assertTrue(any(n.startswith(f"Stüdyo III/{folder}/") for n in names), folder)
        self.assertEqual(sum(1 for n in names if n.startswith("Stüdyo III/Pafta görselleri/")), 4)
        self.assertEqual(sum(1 for n in names if n.startswith("Stüdyo III/PDF dosyaları/")), 2)
        zf = zipfile.ZipFile(io.BytesIO(data))
        self.assertIn("final PDF yüklenmemiş", zf.read("UYARILAR.txt").decode("utf-8"))
        cat = zf.read("Dönem kataloğu.pdf")
        self.assertTrue(cat.startswith(b"%PDF") and cat.rstrip().endswith(b"%%EOF"))
        # Kişisel veri yok: künyelerde öğrenci numarası ve not bulunmaz.
        kun = zf.read("Tüm proje künyeleri.xlsx")
        sheet = zipfile.ZipFile(io.BytesIO(kun)).read("xl/sharedStrings.xml").decode("utf-8") \
            if "xl/sharedStrings.xml" in zipfile.ZipFile(io.BytesIO(kun)).namelist() else \
            zipfile.ZipFile(io.BytesIO(kun)).read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn("Mock konut", sheet)
        self.assertIn("Cem Doğan", sheet)
        for e in m.enrollments():
            self.assertNotIn(e["number"], sheet)
        # Katalog: A4 yatay; sayfa sırası; eksik dosya kullanıcıya bildirilir.
        r = a.get("/bulten/katalog.pdf")
        self.addCleanup(r.close)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["X-Modulus-Uyari"], "1")
        self.assertIn(b"/MediaBox [0 0 842 595]", r.data)
        pages = len(re.findall(rb"/Type /Page\b", r.data))
        # kapak, dönem, içindekiler, stüdyo kapağı, 3 proje (2 projede 2 pafta sayfası), künyeler, yürütücüler
        self.assertEqual(pages, 1 + 1 + 1 + 1 + (2 + 2 + 1) + 1 + 1)
        self.assertEqual(r.data.count(b"/Subtype /Image"), 4)
        for what, n in (("gorseller", 4), ("pdfler", 2)):
            names = zipfile.ZipFile(io.BytesIO(a.get(f"/bulten/{what}.zip").get_data())).namelist()
            self.assertEqual(sum(1 for x in names if x.endswith(".jpg" if what == "gorseller" else ".pdf")), n)
        # Orijinal PDF kopyalanmaz: depolamadaki PDF sayısı değişmez, geçici katalog dosyası kalmaz.
        self.assertEqual(before_pdfs, sorted(p.name for p in self.store.root.rglob("*.pdf")))
        # Bülten sırası (↑↓)
        b0, b1 = self.B[0]["id"], self.B[1]["id"]
        order = [x["eid"] for x in sc.selected(m.d, [self.cid], "bulten")]
        m.post(a, "/sergi-yonetimi", {"act": "move", "eid": str(order[1]), "dir": "up"}, page="/sergi-yonetimi")
        self.assertEqual([x["eid"] for x in sc.selected(m.d, [self.cid], "bulten")][:2], [order[1], order[0]])
        # Yetki: yürütücü bülten dışa aktaramaz; başka stüdyonun koordinatörü bu stüdyonun projesini görmez.
        self.assertEqual(self.cem.get("/bulten/bulten.zip").status_code, 403)
        c5 = self.staff(self.account("Koor Beş", "koordinator", "V"), "coord:V")
        self.assertNotIn("Mock Öğrenci", c5.get("/sergi-yonetimi?tab=bulten&tum=1").text)
        r = c5.get("/bulten/bulten.zip?tum=1")
        self.assertEqual(r.status_code, 302)
        c3 = self.staff(self.account("Koor Üç", "koordinator", "III"), "coord:III")
        with c3.get("/bulten/katalog.pdf") as catalog:
            self.assertEqual(catalog.status_code, 200)
        st = self.ready(self.B[0]["number"])
        self.assertEqual(st.get("/bulten/kunyeler.xlsx").status_code, 302)


# ============================================================================ 4: ölçek (400 öğrenci, 8 stüdyo)
class Scale(V09):
    def test_400_students_8_studios_one_term(self):
        m = self.m
        t0 = time.perf_counter()
        cids = []
        for k, st in enumerate(["I", "II", "IV", "V", "VI", "VII", "VIII", "III"]):
            groups = {g: [f"Hoca {st}-{g}"] for g in "ABCDE"}
            if st == "II":
                groups["A"] = ["Hoca II-A", "Hoca II-A2"]   # ortak yürütülen grup
            students = [(f"30{k}{i:04d}", f"Öğrenci {st}-{i}", "ABCDE"[i % 5]) for i in range(50)]
            term = "2028 Güz"
            cid = self.course(term, st, groups, students, tpl(st))
            bias = {"A": 0, "B": 1, "C": 0, "D": -1, "E": 0}
            self.lock_course(cid, lambda e, role, b=bias: levels(max(0, min(4, 2 + (b[e["code"]] if role == "Ekip"
                                                                                       else 0)))))
            cids.append(cid)
        setup = time.perf_counter() - t0
        n = m.d.execute("select count(*) from enrollments e join courses c on c.id=e.course_id "
                        "where c.term='2028 Güz'").fetchone()[0]
        self.assertEqual(n, 400)
        rows = [r for cid in cids for r in analysis.project_rows(m.d, m.course(cid))]
        self.assertEqual(sum(1 for r in rows if r["comparable"]), 400)
        groups = analysis.group_table(rows, analysis.DEFAULT_LIMITS, 5, True)
        self.assertEqual(len(groups), 40)
        self.assertEqual({round(g["diff"]) for g in groups}, {-25, 0, 25})   # B gevşek (+1 düzey), D sert (−1)
        a = self.admin()
        timings = {}
        for url in ("/analiz?yil=2028–2029&donem=Güz", "/analiz?tum=1", "/analiz.xlsx?tum=1", "/analiz.pdf?tum=1"):
            t = time.perf_counter()
            r = a.get(url)
            timings[url] = time.perf_counter() - t
            self.assertEqual(r.status_code, 200, url)
        page = a.get("/analiz?yil=2028–2029&donem=Güz").text
        self.assertIn("Karşılaştırılabilir proje</div><div class=\"n\">400<", page)
        # 80 projeyi seç, önizle ve yayımla
        eids = [r[0] for r in m.d.execute("select e.id from enrollments e join courses c on c.id=e.course_id "
                                          "where c.term='2028 Güz' order by e.id")][::5]
        t = time.perf_counter()
        for eid in eids:
            e = subm.enrollment_info(m.d, eid)
            saved = self.store.save_pdf(io.BytesIO(pdf(f"p{eid}")), f"{e['course_id']}/{eid}", "final", 10 ** 8)
            subm.record(m.d, e, "final", saved, "f.pdf", False)
            sc.toggle(m.d, eid, "sergi", m.admin)
            sc.toggle(m.d, eid, "bulten", m.admin)
            for size, img in (("b", JPG["yatay_b"]), ("k", JPG["yatay_k"])):
                sc.save_preview(m.d, self.store, eid, saved["sha256"], 1, size, img)
            sc.finish_preview(m.d, eid, saved["sha256"], 1, "", m.admin)
        m.d.commit()
        timings["80 önizleme kaydı"] = time.perf_counter() - t
        key = dbm.term_key("2028 Güz")
        for url in ("/sergi-yonetimi?tum=1", "/sergi-yonetimi?tab=bulten&tum=1"):
            t = time.perf_counter()
            self.assertEqual(a.get(url).status_code, 200)
            timings[url] = time.perf_counter() - t
        r = m.post(a, "/sergi-yonetimi", {"act": "publish", "term": key, "checked": "1"}, page="/sergi-yonetimi",
                   follow_redirects=True)
        self.assertIn("Sergi yayında: 80 proje", r.text)
        t = time.perf_counter()
        pub = m.app.test_client().get("/sergi")
        timings["/sergi (80 proje)"] = time.perf_counter() - t
        self.assertEqual(pub.text.count('class="sx-card"'), 80)
        self.assertEqual(pub.text.count('loading="lazy"'), 80)
        t = time.perf_counter()
        r = a.get("/bulten/katalog.pdf?tum=1")
        self.addCleanup(r.close)
        timings["katalog (80 proje)"] = time.perf_counter() - t
        self.assertEqual(r.status_code, 200)
        t = time.perf_counter()
        z = a.get("/bulten/bulten.zip?tum=1").get_data()
        timings["bülten ZIP (80 proje)"] = time.perf_counter() - t
        self.assertEqual(sum(1 for x in zipfile.ZipFile(io.BytesIO(z)).namelist() if x.endswith(".pdf")), 81)
        no = m.d.execute("select number from students where number like '301%' limit 1").fetchone()[0]
        t = time.perf_counter()
        self.assertEqual(a.get(f"/ogrenci/{no}/gelisim").status_code, 200)
        timings["gelişim haritası"] = time.perf_counter() - t
        print(f"\n  [ölçek] kurulum {setup:.1f} sn; " + "; ".join(f"{k}: {v:.2f} sn" for k, v in timings.items()))
        for k, v in timings.items():
            self.assertLess(v, 15, k)


# ============================================================================ 5: v0.8 kayıtlarının korunması
class MigrationFromV08(unittest.TestCase):
    """Teslim edilen MODULUS_v0.8.zip ile veri oluşturulur, v0.9 ile açılır; v0.8 tablolarındaki her satır aynen
    korunmalı, dosyalar değişmemeli, v0.9 tabloları eklenmeli ve sayfalar çalışmalıdır."""
    ZIP = Path.home() / "Desktop" / "MODULUS_v0.8.zip"

    def test_v08_database_and_files_upgrade_losslessly(self):
        if not self.ZIP.exists():
            self.skipTest(f"{self.ZIP} bulunamadı")
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        with zipfile.ZipFile(self.ZIP) as z:
            z.extractall(tmp / "v08")
        src = tmp / "v08" / "Modulus"
        shutil.copy(ROOT / "modulus" / "demo.py", src / "modulus" / "demo.py")   # v0.8 ile aynı örnek veri üreticisi
        data = tmp / "veri"
        script = f"""
import io, sys
sys.path[:0] = [r"{src / 'vendor'}", r"{src}"]
from pathlib import Path
from modulus.web import create_app
from modulus import demo, submissions as subm, db as dbm
app = create_app(Path(r"{data}"), demo=True)
demo.seed(app.config["DB"], Path(r"{data}"))
d = dbm.connect(app.config["DB"])
store = app.config["STORAGE"]
for e in d.execute("select * from enrollments where absent=0 order by id limit 12").fetchall():
    saved = store.save_pdf(io.BytesIO(b"%PDF-1.4\\n% v08 " + str(e["id"]).encode() + b"\\n%%EOF\\n"),
                           f"{{e['course_id']}}/{{e['id']}}", "final", 10**7)
    subm.record(d, e, "final", saved, "eski final.pdf", False)
d.commit()
print("OK", d.execute("select count(*) from submissions").fetchone()[0])
"""
        r = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", script], capture_output=True, text=True,
                           encoding="utf-8", cwd=tmp)
        self.assertIn("OK 12", r.stdout, r.stderr[-3000:])
        dbp = data / "modulus.db"
        old = dbm.connect(dbp)
        tables = [t[0] for t in old.execute("select name from sqlite_master where type='table' "
                                            "and name not like 'sqlite_%' order by name")]
        snap = {t: sorted(map(tuple, old.execute(f"select * from {t}"))) for t in tables}
        old.close()
        files = {p.relative_to(data): p.read_bytes() for p in data.rglob("*.pdf")}
        self.assertTrue(files)
        # v0.9 ile aç (iki kez: ikinci açılış da hiçbir şeyi değiştirmez)
        from modulus.web import create_app
        for _ in range(2):
            app = create_app(data, demo=True)
        d = dbm.connect(dbp)
        self.addCleanup(d.close)
        for t in tables:
            # v0.10 sonraki sürümlerde eklenen sütunlar (ör. enrollments.blind_code) dışında her şey aynı kalır.
            width = len(snap[t][0]) if snap[t] else None
            self.assertEqual(snap[t], sorted(tuple(r)[:width] for r in d.execute(f"select * from {t}")), t)
        for t in ("showcase", "previews", "preview_state", "exhibitions", "exhibition_items"):
            self.assertEqual(d.execute(f"select count(*) from {t}").fetchone()[0], 0, t)
        self.assertEqual(files, {p.relative_to(data): p.read_bytes() for p in data.rglob("*.pdf")})
        # Sayfalar ve yeni modüller eski veriyle çalışır; kurulumdan sonra hiçbir şey kamuya açık değildir.
        c = app.test_client()
        admin = d.execute("select id from users where username='yonetici'").fetchone()[0]
        t = tok(c.get("/giris").text)
        self.assertEqual(c.post("/giris", data={"csrf": t, "uid": admin, "mode": "admin"}).status_code, 302)
        no = d.execute("select s.number from students s join enrollments e on e.student_id=s.id limit 1").fetchone()[0]
        for url in ("/", "/analiz?tum=1", "/sergi-yonetimi?tum=1", f"/ogrenci?no={no}", f"/ogrenci/{no}/gelisim",
                    "/analiz.xlsx?tum=1"):
            self.assertEqual(c.get(url).status_code, 200, url)
        self.assertIn("yayımlanmış sergi bulunmuyor", app.test_client().get("/sergi").text)
        self.assertEqual(snap["submissions"], sorted(map(tuple, d.execute("select * from submissions"))))


if __name__ == "__main__":
    unittest.main()
