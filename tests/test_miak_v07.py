"""MiAK 2026, yalnızca geçici veritabanları ve kurmaca projeler."""
import io
import unittest
import zipfile

from test_mock import Mock, levels
from modulus import db, evidence, miak, service, xlsx


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.m = m = Mock(self)
        self.admin = m.client(m.admin)
        self.teacher = m.client(m.uid("Cem Doğan"))
        self.url = f"/studyo/{m.cid}"
        self.files = self.url + "/dosyalar"
        self.a, self.b, self.c, self.d = m.enrollments("B")
        for row, first, second in zip(m.enrollments("B"), (50, 90, 80, 70), (95, 50, 85, 70)):
            m.d.execute("update enrollments set vize1=?,vize2=? where id=?", (first, second, row["id"]))
        m.d.commit()

    def upload(self, exam, name="pafta.pdf", **kw):
        return self.m.post(self.teacher, self.files, dict(unit="B", category="miak", exam=exam, eid=self.a["id"],
                           file=(io.BytesIO(b"%PDF " + exam.encode()), name), **kw), follow_redirects=True)

    def data(self):
        return evidence.inspect(self.m.d, self.m.dir, self.m.course())

    def test_independent_exams_before_final_and_archive(self):
        first, second, final, surec = self.data()["sections"]["B"]
        self.assertEqual(surec["exam"], "surec")  # v0.8: süreç dosyası finali izler
        self.assertEqual(first["slots"][2]["pick"]["e"]["id"], self.a["id"])
        self.assertEqual(second["slots"][0]["pick"]["e"]["id"], self.a["id"])
        self.assertIsNone(final["slots"][0]["pick"])
        for exam in ("vize1", "vize2"):
            self.assertIn("1 dosya yüklendi", self.upload(exam).text)
        self.assertEqual(self.upload("vize3").status_code, 400)
        r = self.admin.get(self.url + "/miak.zip")
        z = zipfile.ZipFile(io.BytesIO(r.data))
        index = z.read("MiAK_sinav_kanitlari.csv").decode()
        self.assertIn("B;1. Vize;Sınırda geçer", index)
        self.assertIn("B;2. Vize;İyi", index)
        for exam in ("vize1", "vize2"):
            folder = {"vize1": "1. Vize", "vize2": "2. Vize"}[exam]  # v0.8 klasör yapısı
            key = next(k for k in z.namelist() if k.startswith(f"Grup B/{folder}/") and k.endswith("pafta.pdf"))
            self.assertEqual(z.read(key), b"%PDF " + exam.encode())
        self.assertIn("Not bekleniyor", z.read("BENIOKU.txt").decode())
        self.assertTrue(z.read("EK3_Ders_dosyasi.pdf").startswith(b"%PDF"))
        r.close()

    def test_absent_no_pass_and_changed_grades(self):
        self.upload("vize1")
        m = self.m
        m.d.execute("update enrollments set vize1_absent=1 where id=?", (self.a["id"],))
        m.d.execute("update enrollments set vize1=25")
        m.d.commit()
        data = self.data()
        self.assertEqual(data["sections"]["B"][0]["slots"][2]["problem"], "Geçen yok")
        self.assertEqual(data["extra"]["B"][0]["filename"], "pafta.pdf")
        self.assertIn("seçki dışındaki", self.teacher.get(self.files).text)

    def test_shared_unit_separate_selection(self):
        m = self.m
        m.d.execute("update groups set unit='A+B' where code in ('A','B')")
        m.d.commit()
        sections = self.data()["sections"]["A+B"]
        self.assertEqual([r["graded"] for r in sections], [0, 0, 0, 0, 4, 4, 0, 0])  # v0.8: + süreç dosyası

    def test_choice_authorization_and_revert(self):
        m = self.m
        fields = dict(gid=self.a["group_id"], exam="vize1", slot="pass", reason="Telafi", eid=self.c["id"])
        post = lambda: m.post(self.teacher, self.url + "/ornek", fields)
        self.assertEqual(post().status_code, 302)
        self.assertIn("Telafi", self.teacher.get(self.files).text)
        fields["eid"] = m.enrollments("A")[0]["id"]
        self.assertEqual(post().status_code, 403)
        fields["act"] = "auto"
        self.assertEqual(post().status_code, 302)
        self.assertIsNone(m.d.execute("select 1 from miak_choices").fetchone())
        m.d.execute("update courses set closed=1")
        m.d.commit()
        self.upload("vize1")
        self.assertIsNone(m.d.execute("select 1 from files").fetchone())

    def test_dossier_permissions_and_statistics(self):
        m = self.m
        path = self.url + "/ders-dosyasi"
        self.assertEqual(m.post(self.teacher, path, dict(plan="Plan")).status_code, 403)
        self.assertEqual(self.teacher.get(self.url+"/ders.pdf").status_code, 403)
        self.assertEqual(self.teacher.get("/miak/ziyaret").status_code, 403)
        self.assertEqual(m.post(self.admin, path, dict(plan="Çizim çalışması")).status_code, 302)
        self.assertIn("Çizim çalışması", self.admin.get(self.files).text)
        self.assertEqual(self.admin.get(self.url + "/ders.pdf").mimetype, "application/pdf")
        r = evidence.statistics(m.d, m.cid)[0]
        self.assertEqual((r["students"], r["teachers"]), (4, 2))

    def test_approved_card_visit_and_partial_mapping(self):
        m = self.m
        m.score(self.a["id"], levels(3), levels(3), levels(3))
        service.set_general_coordinator(m.d, m.outsider, m.admin)
        m.d.commit()
        self.assertIn("uygun onaylı stüdyo bulunamadı", self.admin.get("/miak/ziyaret").text)
        m.post(self.admin, self.url+"/islem", dict(act="miak_submit", revision=0, partial="1", miak0="I.2"))
        last = miak.current(m.d, m.cid)
        genel = m.client(m.outsider, mode="genel")
        m.post(genel, f"/miak/onay/{m.cid}", dict(act="approve", revision=last["id"], reason="Uygun"))
        self.assertEqual(miak.current(m.d, m.cid)["action"], "approve")
        self.assertIn("1 dosya yüklendi", self.upload("vize1", code="I.2", title="Pafta 3").text)
        self.assertIn("Pafta 3", genel.get("/miak/ziyaret?kod=I.2").text)
        self.assertNotIn("Pafta 3", genel.get("/miak/ziyaret?kod=I.1").text)
        self.assertIn("I.2 İletişim", self.admin.get("/ogrenci?no="+self.a["number"]).text)
        self.assertIn("İletişim", self.admin.get("/miak").text)
        m.post(genel, self.url+"/islem", dict(act="note", code="I.2", note="Çizim", owner="Ali", proof="Pafta 1"))
        self.assertIn("Pafta 1", genel.get("/miak").text)

    def test_curriculum_batch_validation(self):
        m = self.m
        file = self.admin.get("/miak/sablon.xlsx").data
        rows = xlsx.read_xlsx(file)
        self.assertEqual(rows[0], evidence.COLUMNS)
        bad = xlsx.make_xlsx(rows+[["2026 Güz","MIM202","Maliyet","Zorunlu","X.1","Sınav"]])
        post = lambda c,b: m.post(c, "/miak/dersler", {"file": (io.BytesIO(b), "ders.xlsx")})
        self.assertEqual(post(self.teacher,file).status_code,403)
        post(self.admin,bad)
        self.assertEqual(evidence.curriculum(m.d,""), [])
        post(self.admin,file)
        self.assertIn("MIM201", self.admin.get("/miak").text)
        self.assertIn("IV.5", self.admin.get("/miak.csv").text)
        self.assertNotIn("MIM201", self.admin.get("/miak?donem=Yok").text)

    def test_legacy_files_and_missing_physical_data(self):
        m = self.m
        self.upload("vize2")
        db.init(m.app.config["DB"])
        row = m.d.execute("select * from files").fetchone()
        (m.dir/"dosyalar"/row["stored"]).unlink()
        self.assertTrue(any("2. Vize · İyi · Dosya" in s for s in self.data()["missing"]))

    def test_v06_migration_preserves_files(self):
        m = self.m
        self.upload("final")
        m.d.execute("alter table files drop column exam")
        m.d.execute("alter table files drop column evidence_code")
        m.d.commit()
        db.init(m.app.config["DB"])
        db.init(m.app.config["DB"])
        row = m.d.execute("select * from files").fetchone()
        self.assertEqual((row["exam"], row["evidence_code"]), ("final", ""))
        self.assertEqual((m.dir/"dosyalar"/row["stored"]).read_bytes(), b"%PDF final")
        self.assertEqual(m.d.execute("pragma foreign_key_check").fetchall(), [])

    def test_student_count_and_distinct_projects(self):
        m = self.m
        m.score(self.a["id"], levels(3), levels(3), levels(3))
        item = m.item(self.a["id"])
        data = [(dict(studio=studio), dict(miak=[["I.4"]]), [item]) for studio in ("III", "IV")]
        r = next(row for row in miak.program_report(data) if row["code"]=="I.4")
        self.assertEqual((r["n"],r["unique"]),(2,1))

    def test_duplicate_filenames_and_unit_resources(self):
        self.upload("vize1")
        self.upload("vize1")
        for cat in ("kaynak", "surec"):
            self.m.post(self.teacher, self.files, dict(unit="B", category=cat,
                        file=(io.BytesIO(b"data"), "belge.pdf")))
        response = self.admin.get(self.url+"/miak.zip")
        z = zipfile.ZipFile(io.BytesIO(response.data))
        self.assertEqual(len(z.namelist()), len(set(z.namelist())))
        self.assertEqual(len([k for k in z.namelist() if k.endswith("pafta.pdf")]),2)
        self.assertIn("Belgeler/B/kaynak/belge.pdf", z.namelist())
        self.assertIn("Belgeler/B/surec/belge.pdf", z.namelist())
        self.assertIsNone(z.testzip())
        response.close()
