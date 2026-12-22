"""MODULUS v0.8: öğrenci girişi, dijital proje teslimi ve otomatik MiAK arşivi.

Bütün testler geçici klasörlerde ve kurgusal verilerle çalışır. Parola testleri gerçek giriş akışını kullanır
(deneme kipi kapalı). Hızlı çalışsın diye parola özetleri düşük turla üretilir.
"""
import http.client
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path

from test_mock import CRIT, FAST_HASH, ROOT, Mock, levels, tok

from werkzeug.security import generate_password_hash

from modulus import db as dbm
from modulus import evidence, service
from modulus import storage as stg
from modulus import submissions as subm

PDF = b"%PDF-1.4\n" + b"0" * 2048 + b"\n%%EOF\n"


def pdf(tag: str, size: int = 0) -> bytes:
    return b"%PDF-1.4\n% " + tag.encode() + b"\n" + b"0" * size + b"\n%%EOF\n"


class Base(unittest.TestCase):
    def setUp(self):
        old = (subm.OWN_HASH, subm.TEMP_HASH)
        subm.OWN_HASH = subm.TEMP_HASH = FAST_HASH
        self.addCleanup(lambda: setattr(subm, "OWN_HASH", old[0]) or setattr(subm, "TEMP_HASH", old[1]))
        self.m = m = Mock(self, demo=False)
        self.store = m.app.config["STORAGE"]
        self.cid = m.cid
        self.B = m.enrollments("B")  # Cem Doğan'ın grubu: 240001, 240005, 240009, 240013

    # --- yardımcılar
    def staff(self, uid, mode=None):
        pw = f"pw-{uid}-uzun"
        self.m.d.execute("update users set pw_hash=?, must_change=0 where id=?",
                         (generate_password_hash(pw, method=FAST_HASH), uid))
        self.m.d.commit()
        return self.m.client(uid, pw, mode)

    def admin(self):
        from test_mock import ADMIN_PW
        return self.m.client(self.m.admin, ADMIN_PW, "admin")

    def student_login(self, number, pw):
        c = self.m.app.test_client()
        r = c.post("/giris", data={"csrf": tok(c.get("/giris").text), "mode": "ogrenci", "username": number,
                                   "password": pw})
        return c, r

    def ready(self, number, pw="kendi-sifrem-1"):
        """Kendi şifresini belirlemiş öğrenci olarak giriş."""
        st = self.m.d.execute("select * from students where number=?", (number,)).fetchone()
        subm.set_own_password(self.m.d, st, pw, pw)
        self.m.d.commit()
        c, r = self.student_login(number, pw)
        self.assertEqual(r.status_code, 302, r.text)
        return c

    def open_all(self, cid=None, days=7):
        now = stg.now()
        for k in subm.KINDS:
            self.m.d.execute("insert or replace into deadlines(course_id,kind,opens_at,due_at) values(?,?,?,?)",
                             (cid or self.cid, k, (now - timedelta(days=1)).strftime("%Y-%m-%d"),
                              (now + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")))
        self.m.d.commit()

    def up(self, c, eid, kind, data=PDF, name="Final paftam.pdf"):
        t = tok(c.get("/teslimlerim").text)
        with c.post(f"/teslimlerim/{eid}/{kind}", data={"csrf": t, "file": (io.BytesIO(data), name)},
                    headers={"X-Requested-With": "fetch"}) as response, response.request.input_stream:
            # Yönlendirme izlenmediğinde test istemcisi büyük isteklerin geçici dosyasını açık bırakır.
            response.get_data()
            return response

    def sub(self, eid, kind):
        return self.m.d.execute("select * from submissions where enrollment_id=? and kind=?", (eid, kind)).fetchone()

    def files_on_disk(self):
        root = self.store.root
        return sorted(p for p in root.rglob("*.pdf")) if root.exists() else []


# ============================================================================ 1–2: hesap, ilk giriş, şifre
class StudentAccounts(Base):
    def test_excel_roster_creates_account_and_first_login_by_name(self):
        m = self.m
        cem = self.staff(m.uid("Cem Doğan"), "yurutucu")
        # 0099001 başka bir dönemden kayıtlı öğrenci; listede adı farklı yazılmış.
        m.d.execute("insert into students(number,name) values('0099001','Eski Kayıtlı Ad')")
        m.d.commit()
        rows = [{"number": "0012345", "name": "Şule İnce"}, {"number": "0099001", "name": "Başka Ad"}]
        r = m.post(cem, f"/studyo/{self.cid}/liste", {"act": "sheet", "rows": json.dumps(rows)},
                   page=f"/studyo/{self.cid}/vize", follow_redirects=True)
        self.assertEqual(r.status_code,403)
        results = service.apply_group_roster(m.d,m.course(),self.B[0]["group_id"],rows,m.admin)
        m.d.commit()
        # Baştaki sıfırlar korunur; ikinci hesap açılmaz, kayıtlı ad korunur ve kullanıcı uyarılır.
        self.assertEqual(m.d.execute("select count(*) from students where number='0012345'").fetchone()[0], 1)
        self.assertEqual(m.d.execute("select count(*) from students where number='12345'").fetchone()[0], 0)
        self.assertIn("kayıtlı adı korunur",results[1]["msg"])
        self.assertEqual(m.d.execute("select name from students where number='0099001'").fetchone()[0],
                         "Eski Kayıtlı Ad")
        self.assertEqual(m.d.execute("select count(*) from students where number='0099001'").fetchone()[0], 1)
        # Ad soyad ilk şifredir: Türkçe karakterli, karaktersiz ve büyük harfle.
        for typed in ("Şule İnce", "sule ince", "ŞULE İNCE", "şuleince"):
            c, resp = self.student_login("0012345", typed)
            self.assertEqual(resp.status_code, 302, typed)
        c, resp = self.student_login("0012345", "Şule")
        self.assertIn("şifre hatalı", resp.text)
        self.assertIn("adınız ve soyadınızdır", resp.text)
        # Numara başındaki sıfır olmadan giriş yapılamaz (numara kimliktir).
        self.assertIn("hatalı", self.student_login("12345", "Şule İnce")[1].text)

    def test_first_login_forces_own_password(self):
        m = self.m
        c, r = self.student_login("240001", "Mock Öğrenci 1")
        self.assertEqual(r.status_code, 302)
        r = c.get("/teslimlerim")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/parola", r.location)
        page = c.get("/parola").text
        self.assertIn("Şifrenizi belirleyin", page)
        bad = c.post("/parola", data={"csrf": tok(page), "old": "Mock Öğrenci 1", "new": "mockogrenci1",
                                      "again": "mockogrenci1"}, follow_redirects=True)
        self.assertIn("adınız ya da öğrenci numaranız olamaz", bad.text)
        ok = c.post("/parola", data={"csrf": tok(page), "old": "Mock Öğrenci 1", "new": "yeni-sifre-77",
                                     "again": "yeni-sifre-77"}, follow_redirects=True)
        self.assertIn("Şifreniz kaydedildi", ok.text)
        self.assertIn("Teslimlerim", ok.text)
        st = m.d.execute("select * from students where number='240001'").fetchone()
        self.assertEqual(st["must_change"], 0)
        self.assertTrue(st["pw_hash"].startswith("pbkdf2"))
        self.assertNotIn("yeni-sifre-77", st["pw_hash"])
        self.assertIn("hatalı", self.student_login("240001", "Mock Öğrenci 1")[1].text)  # ad artık geçmez
        self.assertEqual(self.student_login("240001", "yeni-sifre-77")[1].status_code, 302)

    def test_secure_mode_temp_passwords_and_existing_password_untouched(self):
        m = self.m
        subm.save_settings(m.d, "gecici", 100, m.admin)
        m.d.commit()
        self.ready("240005", "eski-sifre-55")
        before = m.d.execute("select pw_hash from students where number='240005'").fetchone()[0]
        cem = self.staff(m.uid("Cem Doğan"), "yurutucu")
        r = m.post(self.admin(),f"/studyo/{self.cid}/islem",
                   {"act":"add_student","number":"250099","name":"Ada Yeni","group":"B"},page=f"/studyo/{self.cid}")
        self.assertIn("Öğrenci geçici şifreleri", r.text)
        temp = re.search(r"<code>250099</code></td><td><code>([a-z0-9-]+)</code>", r.text).group(1)
        self.assertIn("hatalı", self.student_login("250099", "Ada Yeni")[1].text)  # güvenli kipte ad geçmez
        c, resp = self.student_login("250099", temp)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/parola", c.get("/teslimlerim").location)
        # Aynı öğrenci başka bir dönemde yeniden eklenince şifresi değişmez.
        cid2, _ = service.create_course(m.d, term="2028 Bahar", studio="IV", crit=CRIT, pass_mark=50,
                                        diff_threshold=0, people="X;Zeki Yalın <zeki.yalin@mock.edu.tr>",
                                        students="240005;Mock Öğrenci 5;X", actor=m.admin, demo=True)
        self.assertEqual(subm.auto_issue(m.d, ["240005"], m.admin), [])
        m.d.commit()
        self.assertEqual(m.d.execute("select pw_hash from students where number='240005'").fetchone()[0], before)
        # Yürütücü kendi öğrencisi için geçici şifre üretebilir; listedeki herkes kendi şifresini belirlemişse uyarır.
        r = m.post(cem, f"/studyo/{self.cid}/teslimler", {"act": "temp_one", "eid": self.B[0]["id"]},
                   page=f"/studyo/{self.cid}/teslimler")
        self.assertIn("<code>240001</code>", r.text)
        # Başka grubun öğrencisi için yapamaz.
        other = m.enrollments("C")[0]["id"]
        self.assertEqual(m.post(cem, f"/studyo/{self.cid}/teslimler", {"act": "temp_one", "eid": other},
                                page=f"/studyo/{self.cid}/teslimler").status_code, 404)

    def test_admin_deactivates_and_no_self_registration(self):
        m = self.m
        c = self.ready("240009")
        self.assertEqual(c.get("/teslimlerim").status_code, 200)
        adm = self.admin()
        sid = m.d.execute("select id from students where number='240009'").fetchone()[0]
        r = m.post(adm, "/ogrenci-hesaplari", {"act": "toggle", "sid": sid}, page="/ogrenci-hesaplari",
                   follow_redirects=True)
        self.assertIn("kapatıldı", r.text)
        self.assertIn("/giris", c.get("/teslimlerim").location)  # açık oturum da kapanır
        self.assertIn("kapatılmış", self.student_login("240009", "kendi-sifrem-1")[1].text)
        # Dosyalar ve kayıtlar korunur; serbest kayıt sayfası yoktur.
        self.assertIsNotNone(m.d.execute("select 1 from enrollments where student_id=?", (sid,)).fetchone())
        for url in ("/kayit", "/ogrenci-kayit", "/register"):
            self.assertEqual(m.app.test_client().get(url).status_code, 404)

    def test_student_cannot_open_staff_pages_or_grades(self):
        m = self.m
        m.score(self.B[0]["id"], levels(3), levels(3), levels(3))
        c = self.ready("240001")
        for url in ("/", f"/studyo/{self.cid}", f"/studyo/{self.cid}/final", f"/studyo/{self.cid}/dosyalar",
                    f"/studyo/{self.cid}/miak.zip", "/miak", "/ogrenci?no=240001", f"/studyo/{self.cid}/teslimler"):
            r = c.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/teslimlerim", r.location, url)
        page = c.get("/teslimlerim").text
        # Rastgele kurulum ve oturum anahtarlarında da "75" bulunabilir. Sadece bu iki niteliği çıkar.
        instance = m.app.jinja_env.globals["instance_id"]
        with c.session_transaction() as session:
            token = session["csrf"]
        page = page.replace(f'data-instance="{instance}"', '').replace(f'name="csrf" value="{token}"', '')
        for word in ("Final notu", "Fiziksel jüri", "MiAK", "Mock Öğrenci 5", "75"):
            self.assertNotIn(word, page)
        self.assertIn("Geçmiş stüdyolarım", page)


# ============================================================================ 3–4: kalıcı hesap, dönem geçişi
class TermTransitions(Base):
    def test_next_term_new_teacher_same_account_and_repeat_studio(self):
        m = self.m
        c = self.ready("240001", "kalici-sifre-1")
        self.open_all()
        self.assertEqual(self.up(c, self.B[0]["id"], "final", pdf("eski")).status_code, 200)
        sid = m.d.execute("select id from students where number='240001'").fetchone()[0]
        m.d.execute("update courses set closed=1 where id=?", (self.cid,))
        m.d.commit()
        # Sonraki dönem: başka stüdyo, başka yürütücü. Aynı numara mevcut hesaba bağlanır.
        cid2, _ = service.create_course(m.d, term="2028 Bahar", studio="IV", crit=CRIT, pass_mark=50,
                                        diff_threshold=0, people="K;Hoca Beş <hoca.bes@mock.edu.tr>",
                                        students="240001;Mock Öğrenci 1;K", actor=m.admin, demo=True)
        # Aynı stüdyoyu tekrar: yine yeni bir kayıt, eski kayıt üzerine yazılmaz.
        cid3, _ = service.create_course(m.d, term="2028 Güz", studio="III", crit=CRIT, pass_mark=50,
                                        diff_threshold=0, people="T;Hoca Yedi <hoca.yedi@mock.edu.tr>",
                                        students="240001;Mock Öğrenci 1;T", actor=m.admin, demo=True)
        m.d.commit()
        self.assertEqual(m.d.execute("select count(*) from students where number='240001'").fetchone()[0], 1)
        enr = m.d.execute("select id, course_id from enrollments where student_id=? order by id", (sid,)).fetchall()
        self.assertEqual([e["course_id"] for e in enr], [self.cid, cid2, cid3])
        # Aynı şifreyle giriş; iki açık dönem, her biri dört boş teslim alanı; eski dosya geçmişte.
        c, r = self.student_login("240001", "kalici-sifre-1")
        self.assertEqual(r.status_code, 302)
        page = c.get("/teslimlerim").text
        self.assertIn("2028 Bahar", page)
        self.assertIn("Hoca Beş", page)
        self.assertEqual(page.count("Teslimlerim – 0/4 tamamlandı"), 2)
        past = c.get("/teslimlerim/gecmis").text
        self.assertIn("2027 Güz", past)
        self.assertIn("Cem Doğan", past)
        r = c.get(f"/teslim/{self.B[0]['id']}/final")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"eski", r.data)
        r.close()
        # Yeni dönemde yükleme eski kaydı değiştirmez.
        self.open_all(cid3)
        new_eid = enr[2]["id"]
        self.assertEqual(self.up(c, new_eid, "final", pdf("yeni")).status_code, 200)
        self.assertIn(b"eski", self.store.open_path(self.sub(self.B[0]["id"], "final")["stored"]).read_bytes())
        self.assertIn(b"yeni", self.store.open_path(self.sub(new_eid, "final")["stored"]).read_bytes())
        # Aynı dönemde tek proje kuralı korunur.
        with self.assertRaises(ValueError):
            service.create_course(m.d, term="2028 Güz", studio="V", crit=CRIT, pass_mark=50, diff_threshold=0,
                                  people="Z;Hoca Üç <hoca.uc@mock.edu.tr>", students="240001;Mock Öğrenci 1;Z",
                                  actor=m.admin, demo=True)
        m.d.rollback()

    def test_without_active_enrollment_only_history(self):
        m = self.m
        c = self.ready("240013")
        self.open_all()
        self.up(c, self.B[3]["id"], "vize1")
        m.d.execute("update courses set closed=1")
        m.d.commit()
        page = c.get("/teslimlerim").text
        self.assertIn("aktif stüdyo kaydınız yok", page)
        self.assertNotIn("PDF yükle", page)
        self.assertEqual(self.up(c, self.B[3]["id"], "vize1", pdf("geç")).status_code, 409)
        detail = c.get(f"/teslimlerim/gecmis/{self.B[3]['id']}").text
        self.assertIn("Görüntüle", detail)
        self.assertNotIn("Dosyayı değiştir", detail)
        self.assertIn("değiştiremez ya da silemezsiniz", c.get("/teslimlerim/gecmis").text)


# ============================================================================ 5–7: teslim, süre, kapanış
class Uploads(Base):
    def test_four_pdfs_replace_and_failures_keep_previous(self):
        m = self.m
        c = self.ready("240001")
        eid = self.B[0]["id"]
        self.open_all()
        for kind in subm.KINDS:
            r = self.up(c, eid, kind, pdf(kind))
            self.assertEqual(r.status_code, 200, r.text)
            self.assertTrue(r.json["ok"])
            self.assertIn("teslim edildi", r.json["msg"])
        self.assertEqual(len(self.files_on_disk()), 4)
        page = c.get("/teslimlerim").text
        self.assertIn("Teslimlerim – 4/4 tamamlandı", page)
        self.assertRegex(page, r"Teslim edildi · \d\d\.\d\d\.\d{4} \d\d:\d\d · [\d,]+ K?B")
        first = self.sub(eid, "final")
        # Başarısız yüklemeler: PDF olmayan, yarım kalmış (sonu kesik) ve boş dosya. Önceki dosya korunur.
        for bad, why in ((b"PK\x03\x04 zip", "PDF değil"), (b"%PDF-1.4 kesik", "eksik ya da bozuk"),
                         (b"", "boş")):
            r = self.up(c, eid, "final", bad, "x.pdf")
            self.assertFalse(r.json["ok"])
            self.assertIn(why, r.json["msg"])
        self.assertEqual(self.sub(eid, "final")["stored"], first["stored"])
        self.assertTrue(self.store.exists(first["stored"]))
        self.assertEqual(len(self.files_on_disk()), 4)
        self.assertFalse(list((self.store.root / ".gecici").glob("*")))  # yarım dosya kalmaz
        # Değiştirme: yeni dosya kaydedildikten sonra eski dosya silinir.
        r = self.up(c, eid, "final", pdf("final-2"))
        new = self.sub(eid, "final")
        self.assertEqual(new["version"], 2)
        self.assertNotEqual(new["stored"], first["stored"])
        self.assertFalse(self.store.exists(first["stored"]))
        self.assertEqual(len(self.files_on_disk()), 4)
        # Fiziksel ad rastgele ve kimliksiz; indirme adı sistemce üretilir.
        self.assertNotIn("240001", new["stored"])
        self.assertRegex(new["stored"], r"^\d+/\d+/final-[0-9a-f]{24}\.pdf$")
        r = c.get(f"/teslim/{eid}/final?indir=1")
        self.assertIn("2027_Guz_STD3_B_240001_Final.pdf", r.headers["Content-Disposition"])
        self.assertIn(b"final-2", r.data)
        r.close()
        log = [x["action"] for x in m.d.execute("select action from submission_log where enrollment_id=? and "
                                                 "kind='final' order by id", (eid,))]
        self.assertEqual(log, ["yüklendi", "reddedildi", "reddedildi", "reddedildi", "değiştirildi"])
        # Pafta dosyasının veritabanında tutulmadığı: yalnızca yol ve özet.
        self.assertEqual(len(new["sha256"]), 64)
        self.assertNotIn("BLOB", " ".join(r[0] for r in m.d.execute("select sql from sqlite_master where name='submissions'")))

    def test_deadline_closes_extension_and_coordinator_extends(self):
        m = self.m
        c = self.ready("240005")
        eid = self.B[1]["id"]
        self.assertEqual(self.up(c, eid, "vize1").status_code, 409)  # tarih belirlenmedi
        adm = self.admin()
        now = stg.now()
        past = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
        form = {"act": "deadlines", "open_vize1": (now - timedelta(days=3)).strftime("%Y-%m-%d"), "due_vize1": past}
        r = m.post(adm, f"/studyo/{self.cid}/teslimler", form, page=f"/studyo/{self.cid}/teslimler",
                   follow_redirects=True)
        self.assertIn("Teslim tarihleri kaydedildi", r.text)
        r = self.up(c, eid, "vize1")
        self.assertEqual(r.status_code, 409)
        self.assertIn("Süre doldu", r.json["msg"])
        self.assertIn("Süre doldu", c.get("/teslimlerim").text)
        # Yürütücü gerekçeyle bireysel ek süre verir; gerekçesiz olmaz.
        cem = self.staff(m.uid("Cem Doğan"), "yurutucu")
        later = (now + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        page = f"/studyo/{self.cid}/teslimler"
        r = m.post(cem, page, {"act": "extension", "eid": eid, "kind": "vize1", "due": later, "reason": ""},
                   page=page, follow_redirects=True)
        self.assertIn("gerekçe", r.text)
        m.post(cem, page, {"act": "extension", "eid": eid, "kind": "vize1", "due": later, "reason": "Sağlık raporu"},
               page=page)
        self.assertEqual(self.up(c, eid, "vize1").status_code, 200)
        self.assertEqual(self.sub(eid, "vize1")["late"], 1)
        # Diğer öğrenci için süre hâlâ dolmuş.
        other = self.ready("240009")
        self.assertEqual(self.up(other, self.B[2]["id"], "vize1").status_code, 409)
        # Koordinatör stüdyonun süresini uzatır: kayda "süre uzatıldı" olarak geçer.
        form["due_vize1"] = later
        m.post(adm, page, form, page=page)
        self.assertEqual(self.up(other, self.B[2]["id"], "vize1").status_code, 200)
        actions = [r[0] for r in m.d.execute("select action from audit order by id")]
        for a in ("teslim tarihi", "bireysel ek süre", "süre uzatıldı"):
            self.assertIn(a, actions)
        # Teslim etmeme devamsızlık ya da not üretmez.
        e = m.d.execute("select absent, vize1, vize2 from enrollments where id=?", (self.B[3]["id"],)).fetchone()
        self.assertEqual(tuple(e), (0, None, None))
        # Yürütücü stüdyonun tarihlerini değiştiremez.
        self.assertEqual(m.post(cem, page, {"act": "deadlines", "due_final": later}, page=page).status_code, 403)
        # Açılış tarihi gelmemiş teslim.
        m.d.execute("update deadlines set opens_at=? where kind='vize1'", ((now + timedelta(days=2)).strftime("%Y-%m-%d"),))
        m.d.commit()
        self.assertIn("tarihinde açılır", self.up(other, self.B[2]["id"], "vize1").json["msg"])

    def test_closed_term_keeps_files_and_locks(self):
        m = self.m
        c = self.ready("240001")
        self.open_all()
        eid = self.B[0]["id"]
        self.up(c, eid, "final", pdf("kalici"))
        stored = self.sub(eid, "final")["stored"]
        m.d.execute("update courses set closed=1")
        m.d.commit()
        self.assertEqual(self.up(c, eid, "final", pdf("yeni")).status_code, 409)
        self.assertTrue(self.store.exists(stored))
        r = c.get(f"/teslim/{eid}/final")
        self.assertIn(b"kalici", r.data)
        r.close()
        adm = self.admin()
        page = f"/studyo/{self.cid}/teslimler"
        r = m.post(adm, page, {"act": "deadlines", "due_final": "2030-01-01T10:00"}, page=page, follow_redirects=True)
        self.assertIn("kapandı", r.text)
        cem = self.staff(m.uid("Cem Doğan"), "yurutucu")
        r = m.post(cem, page, {"act": "extension", "eid": eid, "kind": "final", "due": "2030-01-01T10:00",
                               "reason": "deneme deneme"}, page=page, follow_redirects=True)
        self.assertIn("kapandı", r.text)
        # Teslimi olan öğrenci listeden çıkarılamaz (dosya kaybolmasın).
        m.d.execute("update courses set closed=0")
        m.d.commit()
        with self.assertRaises(ValueError):
            service.remove_enrollment(m.d, m.course(), eid, None, m.admin)

    def test_size_limit_configurable(self):
        m = self.m
        c = self.ready("240001")
        self.open_all()
        subm.save_settings(m.d, "ad", 1, m.admin)
        m.d.commit()
        r = self.up(c, self.B[0]["id"], "final", pdf("buyuk", 1024 * 1024 + 10))
        self.assertEqual(r.status_code, 413)
        self.assertIn("1 MB", r.json["msg"])
        self.assertIsNone(self.sub(self.B[0]["id"], "final"))
        subm.save_settings(m.d, "ad", 3, m.admin)
        m.d.commit()
        self.assertEqual(self.up(c, self.B[0]["id"], "final", pdf("buyuk", 2 * 1024 * 1024)).status_code, 200)
        with self.assertRaises(ValueError):
            subm.save_settings(m.d, "ad", 0, m.admin)


# ============================================================================ 8–9: yetki ve jüri ekranları
class Access(Base):
    def setUp(self):
        super().setUp()
        self.open_all()
        self.c1 = self.ready("240001")
        self.eid = self.B[0]["id"]
        for kind in ("vize1", "final", "surec"):
            self.up(self.c1, self.eid, kind, pdf(kind))

    def test_students_cannot_reach_each_other(self):
        other = self.ready("240005")
        for kind in subm.KINDS:
            self.assertEqual(other.get(f"/teslim/{self.eid}/{kind}").status_code, 404)
        self.assertEqual(self.up(other, self.eid, "final", pdf("saldiri")).status_code, 404)
        self.assertIn(b"final", self.store.open_path(self.sub(self.eid, "final")["stored"]).read_bytes())
        self.assertEqual(self.m.app.test_client().get(f"/teslim/{self.eid}/final").status_code, 302)
        self.assertEqual(self.c1.get(f"/teslim/{self.eid}/bilinmeyen").status_code, 404)
        # Fiziksel dosya statik adresle açılamaz.
        stored = self.sub(self.eid, "final")["stored"]
        for url in (f"/static/../teslimler/{stored}", f"/teslimler/{stored}", f"/dosyalar/{stored}"):
            self.assertIn(self.c1.get(url).status_code, (302, 404))

    def test_staff_scope_blind_and_referee(self):
        m = self.m
        cem = self.staff(m.uid("Cem Doğan"), "yurutucu")
        for kind in ("vize1", "final", "surec"):
            r = cem.get(f"/teslim/{self.eid}/{kind}")
            self.assertEqual(r.status_code, 200)
            self.assertIn("240001", r.headers["Content-Disposition"])
            self.assertEqual(r.headers["X-Frame-Options"], "SAMEORIGIN")
            r.close()
        # Başka grubun yürütücüsü (bağımsız görevi yoksa) erişemez.
        rv = m.reviews(self.eid)
        ext_uid = rv["Dış 1"]["user_id"]
        stranger = next(u for u in (m.uid("Deniz Ekin"), m.uid("Ece Fırat"), m.uid("Ayşe Kaya"), m.uid("Burak Çelik"))
                        if u not in (rv["Dış 1"]["user_id"], rv["Dış 2"]["user_id"]))
        self.assertEqual(self.staff(stranger, "yurutucu").get(f"/teslim/{self.eid}/final").status_code, 403)
        # Bağımsız değerlendirici: yalnızca final ve süreç, kimliksiz dosya adıyla.
        ext = self.staff(ext_uid, "yurutucu")
        r = ext.get(f"/teslim/{self.eid}/final")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Final.pdf", r.headers["Content-Disposition"])
        self.assertNotIn("240001", r.headers["Content-Disposition"])
        self.assertNotIn("Mock", r.headers["Content-Disposition"])
        r.close()
        self.assertEqual(ext.get(f"/teslim/{self.eid}/vize1").status_code, 403)
        # Hakem yalnızca kendisine atanmış projede.
        hakem = self.staff(m.mod, "hakem")
        self.assertEqual(hakem.get(f"/teslim/{self.eid}/final").status_code, 403)
        m.d.execute("insert into reviews(enrollment_id,role,user_id) values(?,'Moderatör',?)", (self.eid, m.mod))
        m.d.commit()
        r = hakem.get(f"/teslim/{self.eid}/surec")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("240001", r.headers["Content-Disposition"])
        r.close()
        self.assertEqual(hakem.get(f"/teslim/{self.eid}/vize1").status_code, 403)
        # Koordinatör, genel koordinatör ve yönetici.
        with self.admin().get(f"/teslim/{self.eid}/vize1") as response:
            self.assertEqual(response.status_code, 200)

    def test_jury_screens_show_file_buttons(self):
        m = self.m
        cem = self.staff(m.uid("Cem Doğan"), "yurutucu")
        page = cem.get(f"/studyo/{self.cid}/final?e={self.eid}").text
        self.assertIn(f"/teslim/{self.eid}/final", page)
        self.assertIn("Yan yana göster", page)
        self.assertIn('aria-disabled="true" title="Yüklenmedi">2. Vize', page)  # yüklenmeyen pasif
        self.assertIn(f'data-primary="/teslim/{self.eid}/final"', page)       # finalde final öncelikli
        self.assertIn(f"/teslim/{self.eid}/vize1", cem.get(f"/studyo/{self.cid}/vize").text)
        self.assertIn(f"/teslim/{self.eid}/final", cem.get(f"/studyo/{self.cid}/konuk?e={self.eid}").text)
        # Bağımsız görev ekranı: yalnızca final ve süreç.
        rid = m.reviews(self.eid)["Dış 1"]["id"]
        ext = self.staff(m.reviews(self.eid)["Dış 1"]["user_id"], "yurutucu")
        page = ext.get(f"/studyo/{self.cid}/bagimsiz?r={rid}").text
        self.assertIn(f"/teslim/{self.eid}/final", page)
        self.assertNotIn(f"/teslim/{self.eid}/vize1", page)
        self.assertNotIn("1. Vize</a>", page)
        # Teslim takip ekranı ve özet.
        page = cem.get(f"/studyo/{self.cid}/teslimler?tur=final").text
        self.assertRegex(page, r"Toplam öğrenci</div><div class=\"n\">4")
        self.assertRegex(page, r"Teslim eden · Final</div><div class=\"n\">1")
        missing = cem.get(f"/studyo/{self.cid}/teslimler?tur=final&eksik=1").text
        self.assertNotIn("<td>240001</td>", missing)
        self.assertIn("<td>240005</td>", missing)
        self.assertNotIn("240002", cem.get(f"/studyo/{self.cid}/teslimler").text)  # başka grup görünmez
        # Toplu ZIP: yalnızca kendi grubu.
        r = cem.get(f"/studyo/{self.cid}/teslimler.zip")
        z = zipfile.ZipFile(io.BytesIO(r.data))
        names = z.namelist()
        self.assertIn("Grup B/Final/2027_Guz_STD3_B_240001_Final.pdf", names)
        self.assertEqual(len([n for n in names if n.endswith(".pdf")]), 3)
        self.assertIn("Teslim_listesi.csv", names)
        r.close()


# ============================================================================ 10–13: MiAK
class MiakAuto(Base):
    def setUp(self):
        super().setUp()
        m = self.m
        self.open_all()
        self.nums = [e["number"] for e in self.B]
        for e, v1, v2 in zip(self.B, (50, 90, 80, 70), (95, 50, 85, 70)):
            m.d.execute("update enrollments set vize1=?, vize2=? where id=?", (v1, v2, e["id"]))
        for e, lv in zip(self.B, (4, 2, 3, 3)):
            m.score(e["id"], levels(lv), levels(lv), levels(lv))
        m.d.commit()
        for e in self.B:
            c = self.ready(e["number"])
            for kind in subm.KINDS:
                self.assertEqual(self.up(c, e["id"], kind, pdf(f"{kind}-{e['number']}")).status_code, 200)

    def data(self):
        return evidence.inspect(self.m.d, self.m.dir, self.m.course(), store=self.store)

    def section(self, exam, data=None):
        return next(s for s in (data or self.data())["sections"]["B"] if s["exam"] == exam)

    def picks(self, exam, data=None):
        return {s["key"]: s["pick"]["e"]["number"] if s["pick"] else None for s in self.section(exam, data)["slots"]}

    def test_auto_samples_reference_student_pdfs(self):
        n = self.nums
        self.assertEqual(self.picks("vize1"), {"high": n[1], "middle": n[3], "pass": n[0]})
        self.assertEqual(self.picks("vize2"), {"high": n[0], "middle": n[3], "pass": n[1]})
        for exam in ("vize1", "vize2", "final"):
            for slot in self.section(exam)["slots"]:
                self.assertEqual(slot["problem"], "", (exam, slot["key"]))
                f = slot["files"][0]
                self.assertEqual(f["source"], "teslim")
                self.assertTrue(f["available"])
                self.assertIn(slot["pick"]["e"]["number"], f["filename"])
        self.assertNotIn("Dosya bekleniyor", " ".join(self.data()["missing"]))
        # İkinci fiziksel kopya oluşmaz: diskte yalnızca 16 öğrenci dosyası var.
        self.assertEqual(len(self.files_on_disk()), 16)
        self.assertEqual(self.m.d.execute("select count(*) from files").fetchone()[0], 0)
        cem = self.staff(self.m.uid("Cem Doğan"), "yurutucu")
        page = cem.get(f"/studyo/{self.cid}/dosyalar").text
        self.assertIn("Öğrenci teslimi", page)
        self.assertIn(f"/teslim/{self.B[1]['id']}/vize1", page)

    def test_grade_change_updates_samples(self):
        m, n = self.m, self.nums
        m.d.execute("update enrollments set vize1=99 where id=?", (self.B[0]["id"],))
        m.d.commit()
        self.assertEqual(self.picks("vize1")["high"], n[0])
        files = self.section("vize1")["slots"][0]["files"]
        self.assertIn(f"vize1-{n[0]}".encode(), Path(files[0]["path"]).read_bytes())
        # Sınava katılmayan öğrenci seçilmez.
        m.d.execute("update enrollments set vize1_absent=1 where id=?", (self.B[0]["id"],))
        m.d.commit()
        self.assertNotIn(n[0], self.picks("vize1").values())

    def test_process_files_follow_final_selection(self):
        m = self.m
        data = self.data()
        final, surec = self.section("final", data), self.section("surec", data)
        for fs_, ss in zip(final["slots"], surec["slots"]):
            self.assertEqual(fs_["pick"]["e"]["id"] if fs_["pick"] else None,
                             ss["pick"]["e"]["id"] if ss["pick"] else None)
            if ss["pick"]:
                self.assertEqual(ss["files"][0]["kind"], "surec")
                self.assertIn(f"surec-{ss['pick']['e']['number']}".encode(), Path(ss["files"][0]["path"]).read_bytes())
        # Final seçimi elle değişince süreç dosyası da değişir.
        target = self.B[2]
        m.d.execute("insert into miak_choices values(?,?,?,?,?)", (target["group_id"], "final", "high", target["id"],
                                                                  "Jüri kararı"))
        m.d.commit()
        self.assertEqual(self.picks("surec")["high"], target["number"])
        # Süreç dosyası eksikse uyarılır.
        m.d.execute("delete from submissions where enrollment_id=? and kind='surec'", (target["id"],))
        m.d.commit()
        self.assertIn("B · Süreç dosyası · İyi · Dosya bekleniyor", self.data()["missing"])

    def test_miak_zip_structure_complete_without_duplicates(self):
        m = self.m
        # Eski sürümde elle yüklenmiş dosya kaybolmaz ve arşive girer.
        from modulus import files as fs
        stored, name, size = fs.store(m.dir, self.cid, "eski_pafta.pdf", b"%PDF eski")
        m.d.execute("insert into files(course_id,unit,group_id,enrollment_id,category,filename,stored,size,exam) "
                    "values(?,?,?,?,?,?,?,?,?)", (self.cid, "B", self.B[0]["group_id"], self.B[0]["id"], "miak",
                                                  name, stored, size, "final"))
        m.d.commit()
        r = self.admin().get(f"/studyo/{self.cid}/miak.zip")
        z = zipfile.ZipFile(io.BytesIO(r.data))
        names = set(z.namelist())
        for exam in ("1. Vize", "2. Vize", "Final", "Süreç dosyaları"):
            for level in ("İyi", "Orta", "Sınırda geçer"):
                self.assertIn(f"Grup B/{exam}/{level}/", names)
        n = self.nums
        self.assertIn(f"Grup B/1. Vize/İyi/2027_Guz_STD3_B_{n[1]}_Vize1.pdf", names)
        self.assertIn(f"Grup B/1. Vize/Sınırda geçer/2027_Guz_STD3_B_{n[0]}_Vize1.pdf", names)
        self.assertEqual(z.read(f"Grup B/1. Vize/İyi/2027_Guz_STD3_B_{n[1]}_Vize1.pdf"), pdf(f"vize1-{n[1]}"))
        top = self.picks("final")["high"]
        self.assertIn(f"Grup B/Final/İyi/2027_Guz_STD3_B_{top}_Final.pdf", names)
        self.assertIn(f"Grup B/Süreç dosyaları/İyi/2027_Guz_STD3_B_{top}_Surec.pdf", names)
        # Aynı öğrencinin iki düzeyi: dosya bir kez, diğer düzeyde açıklama.
        pdfs = [x for x in names if x.endswith(".pdf") and x.startswith("Grup B/")]
        self.assertEqual(len(pdfs), len(set(z.getinfo(x).CRC for x in pdfs)) + sum(
            1 for x in pdfs if x.endswith("eski_pafta.pdf")) - (1 if any(x.endswith("eski_pafta.pdf") for x in pdfs) else 0))
        dup = [x for x in names if x.endswith("AYNI_OGRENCI.txt")]
        for x in dup:
            level = x.split("/")[2]
            self.assertFalse(any(p.startswith(x.rsplit("/", 1)[0] + "/") and p.endswith(".pdf") for p in pdfs), level)
        self.assertTrue(any(x.endswith("eski_pafta.pdf") for x in names))
        # Mevcut MiAK belgeleri korunur.
        for doc in ("EK3_Ders_dosyasi.pdf", "MiAK_ornek_projeler.csv", "MiAK_sinav_kanitlari.csv",
                    "Olcut_duzey_matrisi.csv", "MiAK_yeterlilik_raporu.csv", "MiAK_karar_gecmisi.csv",
                    "MiAK_iyilestirme.csv", "Konuk_juri.csv", "Ders_dosyasi_ozeti.txt", "BENIOKU.txt"):
            self.assertIn(doc, names)
        self.assertIn("Süreç dosyası", z.read("MiAK_sinav_kanitlari.csv").decode("utf-8-sig"))
        r.close()
        self.assertEqual(len(self.files_on_disk()), 16)  # arşiv için kopya üretilmedi

    def test_missing_pdf_warning_in_zip(self):
        m = self.m
        top = self.section("final")["slots"][0]["pick"]["e"]
        stored = self.sub(top["id"], "final")["stored"]
        self.store.delete(stored)
        data = self.data()
        self.assertEqual(self.section("final", data)["slots"][0]["problem"], "Dosya eksik")
        r = self.admin().get(f"/studyo/{self.cid}/miak.zip")
        z = zipfile.ZipFile(io.BytesIO(r.data))
        self.assertIn("Grup B/Final/İyi/EKSIK.txt", z.namelist())
        self.assertIn("Dosya bulunamadı", z.read("BENIOKU.txt").decode())
        r.close()


# ============================================================================ 12: depolama ve yedek
class StorageAdmin(Base):
    def test_storage_summary_and_file_backup(self):
        m = self.m
        self.open_all()
        c = self.ready("240001")
        self.up(c, self.B[0]["id"], "final", pdf("yedek"))
        adm = self.admin()
        home = adm.get("/").text
        self.assertIn("Depolama özeti", home)
        page = adm.get("/ogrenci-hesaplari").text
        self.assertIn("Veritabanı yedeği projeleri içermez", page)
        self.assertIn("Toplam dosya", page)
        self.assertIn("Boş alan", page)
        r = adm.get("/dosya-yedegi.zip")
        z = zipfile.ZipFile(io.BytesIO(r.data))
        stored = self.sub(self.B[0]["id"], "final")["stored"]
        self.assertEqual(z.read(f"teslimler/{stored}"), pdf("yedek"))
        self.assertIn("Veritabanını İÇERMEZ", z.read("BENIOKU.txt").decode())
        self.assertIn("2027_Guz_STD3_B_240001_Final.pdf", z.read("Dosya_listesi.csv").decode("utf-8-sig"))
        r.close()
        # Veritabanı yedeği PDF içermez.
        r = adm.get("/yedek")
        self.assertNotIn(b"%PDF-1.4\n% yedek", r.data)
        r.close()
        # Komut satırından artımlı yedek: ikinci çalıştırmada değişmeyen dosya atlanır.
        out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out, True)
        self.assertEqual(stg.copy_tree_incremental(self.store.root, out / "teslimler"), (1, 0))
        self.assertEqual(stg.copy_tree_incremental(self.store.root, out / "teslimler"), (0, 1))
        # Yalnızca yönetici.
        cem = self.staff(m.uid("Cem Doğan"), "yurutucu")
        self.assertEqual(cem.get("/dosya-yedegi.zip").status_code, 403)
        self.assertEqual(cem.get("/ogrenci-hesaplari").status_code, 403)

    def test_configurable_storage_root(self):
        from modulus.web import create_app
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        app = create_app(tmp / "veri", demo=True, storage=tmp / "nas")
        self.assertEqual(app.config["STORAGE"].root, tmp / "nas")
        saved = app.config["STORAGE"].save_pdf(io.BytesIO(PDF), "1/2", "final", 10 * 1024 * 1024)
        self.assertTrue((tmp / "nas" / saved["key"]).is_file())
        with self.assertRaises(stg.StorageError):
            app.config["STORAGE"].open_path("../../veri/modulus.db")


# ============================================================================ 14: v0.7 verisinin aktarımı
class MigrationFromV07(unittest.TestCase):
    def test_v07_database_upgrades_without_loss(self):
        try:
            src = subprocess.run(["git", "-C", str(ROOT), "show", "70f9dcf:modulus/db.py"], capture_output=True,
                                 check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("v0.7 kaynak kodu (git) bulunamadı")
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "db07.py").write_bytes(src)
        spec = importlib.util.spec_from_file_location("db07", tmp / "db07.py")
        db07 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(db07)
        path = tmp / "modulus.db"
        db07.init(path)
        d = db07.connect(path)
        self.assertNotIn("pw_hash", {r[1] for r in d.execute("pragma table_info(students)")})
        d.execute("insert into users(username,name,role) values('admin','Yönetici','admin')")
        d.execute("insert into courses(term,studio,criteria) values('2026 Güz','III',?)", (json.dumps(CRIT),))
        d.execute("insert into groups(course_id,code) values(1,'A')")
        d.execute("insert into students(number,name) values('0012','Eski Öğrenci')")
        d.execute("insert into enrollments(course_id,student_id,group_id,label,vize1) values(1,1,1,'Öğrenci 1',77)")
        d.execute("insert into files(course_id,unit,group_id,enrollment_id,category,filename,stored,size) "
                  "values(1,'A',1,1,'miak','eski.pdf','1/x.pdf',5)")
        d.commit()
        before = {t: d.execute(f"select count(*) from {t}").fetchone()[0]
                  for t in ("users", "courses", "groups", "students", "enrollments", "files")}
        d.close()
        dbm.init(path)
        d = dbm.connect(path)
        self.addCleanup(d.close)
        after = {t: d.execute(f"select count(*) from {t}").fetchone()[0] for t in before}
        self.assertEqual(before, after)
        st = d.execute("select * from students where number='0012'").fetchone()
        self.assertEqual((st["name"], st["active"], st["must_change"], st["pw_hash"]), ("Eski Öğrenci", 1, 1, None))
        self.assertEqual(d.execute("select vize1 from enrollments").fetchone()[0], 77)
        for t in ("submissions", "deadlines", "extensions", "submission_log"):
            self.assertIsNotNone(d.execute("select 1 from sqlite_master where name=?", (t,)).fetchone())
        self.assertEqual(d.execute("select count(*) from ogrenci_gelisimi").fetchone()[0], 1)
        dbm.init(path)  # ikinci açılış da veriyi değiştirmez
        self.assertEqual(after, {t: d.execute(f"select count(*) from {t}").fetchone()[0] for t in before})


# ============================================================================ 15: eş zamanlı ve büyük yüklemeler
class ConcurrentAndLarge(Base):
    def test_parallel_uploads_and_same_slot_race(self):
        m = self.m
        self.open_all()
        clients = []
        for e in m.enrollments():
            clients.append((self.ready(e["number"]), e["id"]))
        results, errors, msgs = [], [], []

        def run(c, eid, kind, tag):
            try:
                r = self.up(c, eid, kind, pdf(tag, 200_000))
                results.append(r.status_code)
                if r.status_code != 200:
                    msgs.append(r.get_data(as_text=True)[:300])
            except Exception as ex:  # pragma: no cover
                errors.append(ex)
        threads = [threading.Thread(target=run, args=(c, eid, "final", f"p{eid}")) for c, eid in clients]
        # Aynı öğrenci dört ayrı oturumdan (ör. telefon ve bilgisayar) aynı teslimi eş zamanlı değiştirir.
        # Her iş parçacığının kendi istemcisi var: test istemcisinin çerez kabı iş parçacıkları arasında paylaşılamaz.
        e0 = clients[0][1]
        number0 = m.enrollments()[0]["number"]
        racers = [self.student_login(number0, "kendi-sifrem-1")[0] for _ in range(4)]
        threads += [threading.Thread(target=run, args=(c, e0, "surec", f"yarış{i}")) for i, c in enumerate(racers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertFalse(errors)
        self.assertEqual(results.count(200), len(threads), (results, msgs))
        self.assertEqual(m.d.execute("select count(*) from submissions where kind='final'").fetchone()[0], 16)
        self.assertEqual(m.d.execute("select count(*) from submissions where kind='surec'").fetchone()[0], 1)
        self.assertEqual(m.d.execute("select version from submissions where kind='surec'").fetchone()[0], 4)
        # Diskte yetim dosya kalmaz: her güncel kayıt için tek dosya.
        self.assertEqual(len(self.files_on_disk()), 17)
        for s in m.d.execute("select * from submissions"):
            self.assertTrue(self.store.exists(s["stored"], s["size"]))

    def test_real_server_streams_large_pdf_with_low_memory(self):
        """Waitress üzerinden gerçek HTTP: 80 MB PDF diskten parça parça gönderilir; sunucu belleği düşük kalır.
        Aynı anda 8 öğrenci 4 MB'lık dosyalarını yükler."""
        from waitress.server import create_server
        m = self.m
        self.open_all()
        subm.save_settings(m.d, "ad", 100, m.admin)
        m.d.commit()
        server = create_server(m.app, host="127.0.0.1", port=0, threads=8)
        port = server.effective_port
        th = threading.Thread(target=server.run, daemon=True)
        th.start()
        self.addCleanup(server.close)
        big = Path(tempfile.mkdtemp()) / "buyuk.pdf"
        self.addCleanup(shutil.rmtree, big.parent, True)
        with open(big, "wb") as f:
            f.write(b"%PDF-1.7\n")
            block = b"0" * (1024 * 1024)
            for _ in range(80):
                f.write(block)
            f.write(b"\n%%EOF\n")

        def session(number):
            m.d.execute("update students set pw_hash=?, must_change=0 where number=?",
                        (generate_password_hash("uzun-sifre-99", method=FAST_HASH), number))
            m.d.commit()
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            self.addCleanup(conn.close)
            conn.request("GET", "/giris")
            r = conn.getresponse()
            cookie = r.getheader("Set-Cookie").split(";")[0]
            csrf = re.search(r'name="csrf" value="([^"]+)"', r.read().decode()).group(1)
            body = f"csrf={csrf}&mode=ogrenci&username={number}&password=uzun-sifre-99"
            conn.request("POST", "/giris", body, {"Content-Type": "application/x-www-form-urlencoded", "Cookie": cookie})
            r = conn.getresponse()
            r.read()
            cookie = r.getheader("Set-Cookie").split(";")[0]
            conn.request("GET", "/teslimlerim", headers={"Cookie": cookie})
            r = conn.getresponse()
            csrf = re.search(r'name="csrf" value="([^"]+)"', r.read().decode()).group(1)
            return conn, cookie, csrf

        def send(conn, cookie, csrf, eid, kind, path=None, data=None):
            boundary = "----modulus" + "x" * 16
            head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"csrf\"\r\n\r\n{csrf}\r\n"
                    f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"pafta.pdf\"\r\n"
                    f"Content-Type: application/pdf\r\n\r\n").encode()
            tail = f"\r\n--{boundary}--\r\n".encode()
            size = path.stat().st_size if path else len(data)

            def body():
                yield head
                if path:
                    with open(path, "rb") as f:
                        while chunk := f.read(1024 * 1024):
                            yield chunk
                else:
                    yield data
                yield tail
            conn.request("POST", f"/teslimlerim/{eid}/{kind}", body(), {
                "Content-Type": f"multipart/form-data; boundary={boundary}", "Cookie": cookie,
                "X-Requested-With": "fetch", "Content-Length": str(len(head) + size + len(tail))})
            r = conn.getresponse()
            return r.status, json.loads(r.read() or b"{}")

        # Büyük dosya, bellek ölçümüyle.
        conn, cookie, csrf = session("240001")
        tracemalloc.start()
        t0 = time.time()
        status, res = send(conn, cookie, csrf, self.B[0]["id"], "final", path=big)
        elapsed = time.time() - t0
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self.assertEqual(status, 200, res)
        self.assertLess(peak, 24 * 1024 * 1024, f"tepe bellek {peak / 1024 / 1024:.1f} MB")
        s = self.sub(self.B[0]["id"], "final")
        self.assertEqual(s["size"], big.stat().st_size)
        ConcurrentAndLarge.measure = {"large_mb": round(s["size"] / 1024 / 1024, 1), "seconds": round(elapsed, 2),
                                      "peak_mb": round(peak / 1024 / 1024, 1)}
        # Sınırı aşan dosya gövde okunmadan reddedilir.
        subm.save_settings(m.d, "ad", 50, m.admin)
        m.d.commit()
        conn2, cookie2, csrf2 = session("240005")
        status, res = send(conn2, cookie2, csrf2, self.B[1]["id"], "final", path=big)
        self.assertEqual(status, 413)
        self.assertIsNone(self.sub(self.B[1]["id"], "final"))
        subm.save_settings(m.d, "ad", 100, m.admin)
        m.d.commit()
        # Eş zamanlı 8 öğrenci.
        sessions = [(session(e["number"]), e["id"]) for e in m.enrollments()[:8]]
        out = []
        payload = pdf("eszamanli", 4 * 1024 * 1024)
        t0 = time.time()
        ths = [threading.Thread(target=lambda s=s, eid=eid: out.append(send(*s, eid, "vize2", data=payload)[0]))
               for s, eid in sessions]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        ConcurrentAndLarge.measure["parallel_seconds"] = round(time.time() - t0, 2)
        self.assertEqual(out, [200] * 8)
        self.assertEqual(m.d.execute("select count(*) from submissions where kind='vize2'").fetchone()[0], 8)

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "measure", None):
            print(f"\n[v0.8 ölçüm] {cls.measure}", file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
