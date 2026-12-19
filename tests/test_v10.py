"""MODULUS v0.10: giriş ve görevler, yürütücünün dört sekmesi, koordinatör sekmeleri, vize tutarlılığı, kör proje
kodları ve önceki dönemden kopyalama.

Bütün testler geçici klasörlerde ve kurgusal verilerle çalışır; girişler gerçek parola akışıyla yapılır. Hiçbir sergi
internette yayımlanmaz: yayımlama adımları yalnızca Flask test istemcisinde (yerel) denenir.
"""
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from test_mock import ROOT, L, levels, tok
from test_v09 import JPG, V09, email, pdf_pages

from modulus import analysis, evidence, rules, service
from modulus import db as dbm
from modulus import showcase as sc
from modulus import submissions as subm


class V10(V09):
    def setUp(self):
        super().setUp()
        # III koordinatörü aynı zamanda C grubunun yürütücüsü. Bağımsız işleri
        # sadece bu görevi sınayan senaryolarda aşağıda açıkça atıyoruz.
        deniz = self.account("Deniz Ekin", "koordinator", "III")
        self.m.d.execute("update reviews set user_id=null where user_id=? and role in ('Dış 1','Dış 2')",
                         (deniz,))
        self.m.d.commit()

    def login(self, uid):
        """Rol seçmeden giriş (v0.10). Dönüş: (istemci, giriş yanıtı)."""
        from werkzeug.security import generate_password_hash
        from test_v08 import FAST_HASH
        pw = f"pw-{uid}-uzun"
        self.m.d.execute("update users set pw_hash=?, must_change=0 where id=?",
                         (generate_password_hash(pw, method=FAST_HASH), uid))
        self.m.d.commit()
        c = self.m.app.test_client()
        u = self.m.d.execute("select username from users where id=?", (uid,)).fetchone()[0]
        page = c.get("/", follow_redirects=True)
        r = c.post(page.request.full_path, data={"csrf": tok(page.text), "mode": "personel", "username": u,
                                   "password": pw})
        self.assertEqual(r.status_code, 302, r.text[-500:])
        return c, r

    def vize_post(self, c, fields, cid=None):
        cid = cid or self.cid
        return self.m.post(c, f"/studyo/{cid}/vize", fields, page=f"/studyo/{cid}/vize")

    def result(self, eid, cid=None):
        c = self.m.d.execute("select * from courses where id=?", (cid or self.cid,)).fetchone()
        return next(it for it in service.course_results(self.m.d, c) if it["e"]["id"] == eid)


# ============================================================================ 4a: vize tutarlılığı
class VizeConsistency(V10):
    def setUp(self):
        super().setUp()
        self.cem = self.staff(self.m.uid("Cem Doğan"), "yurutucu")
        self.e1, self.e2 = self.B[0]["id"], self.B[1]["id"]

    def row(self, eid):
        return self.m.d.execute("select vize1, vize2, vize1_absent, vize2_absent from enrollments where id=?",
                                (eid,)).fetchone()

    def test_v09_bug_reproduced_80_with_absent_is_not_saved(self):
        """v0.9: 80 + 'Vizeye katılmadı' birlikte kaydediliyor, vize2 = 60 ile ortalama 70 çıkıyordu; MiAK ise kaydı
        dışlıyordu. v0.10: ikisi birlikte geçerli kaydedilmez, 2. vize yine kaydedilir, eski kayıt silinmez."""
        e = self.e1
        r = self.vize_post(self.cem, {f"v1_{e}": "80", f"ov1_{e}": "", f"m1_{e}": "1", f"pm1_{e}": "1", f"om1_{e}": "0",
                                      f"v2_{e}": "60", f"ov2_{e}": ""})
        self.assertEqual(r.status_code, 409)
        self.assertIn("birlikte", r.text)
        row = self.row(e)
        self.assertEqual((row["vize1"], row["vize1_absent"], row["vize2"]), (None, 0, 60))
        it = self.result(e)
        self.assertIsNone(it["vize"])                       # 70 üretilmez
        # Önceden kaydedilmiş puan, çakışan işaretle sessizce silinmez.
        self.vize_post(self.cem, {f"v1_{e}": "80", f"ov1_{e}": ""})
        r = self.vize_post(self.cem, {f"v1_{e}": "80", f"ov1_{e}": "80", f"m1_{e}": "1", f"pm1_{e}": "1",
                                      f"om1_{e}": "0"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual((self.row(e)["vize1"], self.row(e)["vize1_absent"]), (80, 0))
        self.assertEqual(self.result(e)["vize"], 70)        # geçerli kayıt: 80 ve 60
        # Sıradan not girişinde ek tıklama yok: yalnızca puan alanı gönderilir.
        r = self.vize_post(self.cem, {f"v1_{self.e2}": "55", f"ov1_{self.e2}": ""})
        self.assertEqual(r.status_code, 302)
        self.assertEqual((self.row(self.e2)["vize1"], self.row(self.e2)["vize1_absent"]), (55, 0))

    def test_historic_conflict_shown_not_changed_and_excluded_everywhere(self):
        m, e = self.m, self.e1
        m.d.execute("update enrollments set vize1=80, vize1_absent=1, vize2=60 where id=?", (e,))
        m.d.commit()
        it = self.result(e)
        self.assertEqual(it["exams"][0]["code"], "celiskili")
        self.assertIsNone(it["vize"])
        c = m.course()
        issues = service.close_issues(m.d, c, service.course_results(m.d, c))
        self.assertTrue(any("1. vize notu eksik (çelişkili kayıt" in x for x in issues), issues)
        cands = [x["e"]["id"] for x in evidence.candidates(service.course_results(m.d, c), "vize1")]
        self.assertNotIn(e, cands)
        # Yetkili kullanıcıya öğrenci ve sınav bazında gösterilir; kayıt kendiliğinden değişmez.
        coord = self.staff(m.uid("Deniz Ekin"), "coord:III")
        page = coord.get(f"/studyo/{self.cid}?sekme=genel").text
        self.assertIn("Çelişkili vize kayıtları (1)", page)
        self.assertIn(f"{self.B[0]['number']}) · Grup B · 1. vize", page)
        self.assertIn("Çelişkili kayıt", self.cem.get(f"/studyo/{self.cid}/vize").text)
        self.assertEqual(tuple(self.row(e)), (80, 60, 1, 0))
        # CSV de geçerli değeri ya da durum metnini yazar, 80'i geçerli not gibi göstermez.
        csv = coord.get(f"/studyo/{self.cid}/csv").get_data(as_text=True)
        line = next(ln for ln in csv.splitlines() if self.B[0]["number"] in ln)
        self.assertNotIn(";80;", line)
        # Yürütücü çözünce (durumu "Katıldı" yapınca) geçerli olur.
        r = self.vize_post(self.cem, {f"m1_{e}": "0", f"pm1_{e}": "1", f"om1_{e}": "1"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.result(e)["vize"], 70)

    def test_excuse_makeup_and_absent_reasons_in_average_close_and_miak(self):
        m = self.m
        e1, e2, e3 = self.e1, self.e2, self.B[2]["id"]
        m.d.execute("update enrollments set vize2=60 where id in (?,?,?)", (e1, e2, e3))
        m.d.execute("update enrollments set vize1_absent=2 where id=?", (e1,))      # mazeretli
        m.d.execute("update enrollments set vize1_absent=1 where id=?", (e2,))      # katılmadı, puan boş
        m.d.execute("update enrollments set vize1_absent=3 where id=?", (e3,))      # telafiye katıldı, not yok
        m.d.commit()
        c = m.course()
        res = service.course_results(m.d, c)
        issues = " | ".join(service.close_issues(m.d, c, res))
        self.assertIn("1. vize notu eksik (mazeretli, telafi sınavı bekleniyor)", issues)
        self.assertIn("1. vize notu eksik (vizeye katılmadı; not için bölüm kararı", issues)
        self.assertIn("1. vize notu eksik (telafiye katıldı, telafi notu girilmedi)", issues)
        for eid in (e1, e2, e3):
            self.assertIsNone(self.result(eid)["vize"])     # otomatik sıfır yok
        self.assertEqual(m.d.execute("select absent from enrollments where id=?", (e2,)).fetchone()[0], 0)
        # Telafi notu girilince geçerli kayıt: ortalama, MiAK adayı ve kapanış aynı değeri kullanır.
        r = self.vize_post(self.cem, {f"v1_{e3}": "70", f"ov1_{e3}": ""})
        self.assertEqual(r.status_code, 302)
        it = self.result(e3)
        self.assertEqual((it["exams"][0]["code"], it["vize"]), ("telafi", 65))
        res = service.course_results(m.d, c)
        self.assertIn(e3, [x["e"]["id"] for x in evidence.candidates(res, "vize1")])
        self.assertNotIn(e1, [x["e"]["id"] for x in evidence.candidates(res, "vize1")])
        self.assertFalse(any(self.B[2]["number"] in x and "vize" in x for x in service.close_issues(m.d, c, res)))
        page = self.staff(m.uid("Deniz Ekin"), "coord:III").get(f"/studyo/{self.cid}?sekme=genel").text
        self.assertIn("Mazeretli, telafi bekleniyor (1)", page)

    def test_concurrent_edit_validates_score_and_state_together(self):
        m, e = self.m, self.e1
        ayse = self.staff(m.uid("Cem Doğan"), "yurutucu")
        page_a = ayse.get(f"/studyo/{self.cid}/vize").text          # A ekranı açtı (puan boş, Katıldı)
        self.vize_post(self.cem, {f"v1_{e}": "70", f"ov1_{e}": ""})   # B puanı girdi
        # A, ekranındaki eski görünümle "Vizeye katılmadı" işaretler: sonuç 70 + katılmadı olurdu → reddedilir.
        r = ayse.post(f"/studyo/{self.cid}/vize", data={"csrf": tok(page_a), f"v1_{e}": "", f"ov1_{e}": "",
                                                       f"m1_{e}": "1", f"pm1_{e}": "1", f"om1_{e}": "0"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual((self.row(e)["vize1"], self.row(e)["vize1_absent"]), (70, 0))

    def test_attended_without_score_and_stale_makeup(self):
        e = self.e1
        f = {f"v1_{e}": "", f"ov1_{e}": "", f"m1_{e}": "4", f"pm1_{e}": "1", f"om1_{e}": "0"}
        self.assertEqual(self.result(e)["exams"][0]["code"], "girilmedi")
        self.assertEqual(self.vize_post(self.cem, f).status_code, 302)
        self.assertEqual(self.result(e)["exams"][0]["code"], "puan_bekliyor")
        self.assertIsNone(self.row(e)["vize1"])
        # Bir öğretim üyesi telafi kaydettiyse eski formdaki sıradan not telafiye dönüşmemeli.
        self.vize_post(self.cem, {**f, f"om1_{e}": "4", f"m1_{e}": "3"})
        stale = {**f, f"om1_{e}": "4", f"v1_{e}": "75"}
        self.assertEqual(self.vize_post(self.cem, stale).status_code, 409)
        self.assertEqual(self.result(e)["exams"][0]["code"], "telafi_bekliyor")
        self.assertIsNone(self.row(e)["vize1"])
        self.assertEqual(self.vize_post(self.cem, {**f, f"om1_{e}": "3", f"m1_{e}": "987"}).status_code, 409)
        self.assertEqual(self.row(e)["vize1_absent"], 3)


# ============================================================================ 4b: kör proje kodları
class BlindCodes(V10):
    def test_codes_random_stable_unique_and_identity_hidden(self):
        m = self.m
        rows = m.d.execute("select id, blind_code from enrollments where course_id=?", (self.cid,)).fetchall()
        codes = [r["blind_code"] for r in rows]
        self.assertTrue(all(re.fullmatch(r"K-\d{3}", x) for x in codes), codes)
        self.assertEqual(len(set(codes)), len(codes))
        dbm.init(m.app.config["DB"])                                   # yeniden açılış kodları değiştirmez
        self.assertEqual(codes, [r[0] for r in m.d.execute(
            "select blind_code from enrollments where course_id=? order by id", (self.cid,))])
        # Yeni öğrenci de kod alır; kod numaradan türetilmez.
        eid = service.add_student(m.d, m.course(), "2199991", "Yeni Kişi", "B", actor=m.admin)
        m.d.commit()
        code = m.d.execute("select blind_code from enrollments where id=?", (eid,)).fetchone()[0]
        self.assertRegex(code, r"K-\d{3}")
        self.assertNotIn(code, codes)

    def test_independent_list_search_form_and_file_are_anonymous(self):
        m = self.m
        self.open_all()
        r = m.d.execute("select r.id rid, r.user_id, e.id eid, e.blind_code, s.number, e.label, g.code gcode, "
                        "e.group_id from reviews r join enrollments e on e.id=r.enrollment_id join students s on "
                        "s.id=e.student_id join groups g on g.id=e.group_id where r.role='Dış 1' and r.user_id is not "
                        "null and e.course_id=? order by e.id limit 1", (self.cid,)).fetchone()
        st = self.ready(r["number"])
        m.d.execute("update enrollments set project_url=? where id=?",
                    (f"https://example.org/kimlik/{r['number']}", r["eid"]))
        m.d.commit()
        self.up(st, r["eid"], "final", pdf_pages(2, "kurgu"))
        teachers = [x[0] for x in m.d.execute("select u.name from group_teachers gt join users u on u.id=gt.user_id "
                                              "where gt.group_id=?", (r["group_id"],))]
        j = self.staff(r["user_id"], "yurutucu")
        lst = j.get(f"/studyo/{self.cid}/bagimsiz").text
        form = j.get(f"/studyo/{self.cid}/bagimsiz?r={r['rid']}").text
        for html in (lst, form):
            self.assertIn(r["blind_code"], html)
            for e in m.enrollments():
                self.assertNotIn(e["number"], html)
                self.assertNotIn(f">{e['label']}<", html)
            self.assertNotIn("Mock Öğrenci", html)
            for t in teachers:
                self.assertNotIn(t, html)
            self.assertNotIn("Grup " + r["gcode"] + "<", html)
            self.assertNotIn("data-number=\"2", html)
        self.assertIn('placeholder="Proje koduyla ara', lst)
        # Arama: kodla ve yalnızca rakamla
        digits = r["blind_code"][2:]
        for q in (r["blind_code"], digits, digits.lstrip("0") or digits):
            hit = j.get(f"/studyo/{self.cid}/bagimsiz?q={q}").text
            self.assertIn(f"r={r['rid']}\"", hit, q)
        self.assertNotIn(f"r={r['rid']}\"", j.get(f"/studyo/{self.cid}/bagimsiz?q={r['number']}").text)
        self.assertNotIn(r["number"], j.get(f"/studyo/{self.cid}/bagimsiz?q={r['number']}").text)
        # Dosya adı kodla; numara, ad ya da grup taşımaz.
        f = j.get(f"/teslim/{r['eid']}/final?indir=1")
        self.assertEqual(f.status_code, 200)
        cd = f.headers["Content-Disposition"]
        self.assertIn(r["blind_code"], cd)
        self.assertNotIn(r["number"], cd)
        f.close()
        # Yetkili yönetim ve kendi grubu ekranları numarayı görmeye devam eder.
        coord = self.staff(m.uid("Deniz Ekin"), "coord:III")
        self.assertIn(r["number"], coord.get(f"/studyo/{self.cid}?sekme=degerlendirme").text)

    def test_referee_screen_shows_code_and_blind_first(self):
        m = self.m
        mod = m.uid("Mod Hoca")
        for e in m.enrollments():
            m.score(e["id"], levels(4), levels(1), levels(4))          # büyük fark → hakem
        c = m.course()
        m.d.execute("update courses set diff_threshold=20 where id=?", (self.cid,))
        m.d.execute("insert or ignore into moderators values(?,?)", (self.cid, mod))
        m.d.commit()
        service.assign_moderators(m.d, m.course())
        m.d.commit()
        h = self.staff(mod, "hakem")
        page = h.get(f"/studyo/{self.cid}/hakem").text
        items = service.moderation_items(m.d, m.course(), mod)
        self.assertTrue(items)
        for it in items:
            self.assertIn(f"Proje {it['e']['blind_code']}", page)
            self.assertNotIn(it["e"]["number"], page)
            self.assertNotIn(f"<h3>{it['e']['label']}</h3>", page)
        self.assertIn("Kör görüşümü kilitle", page)                    # önce kör görüş, sonra gerekçeli karar
        self.assertNotIn("Nihai not", page)
        row = items[0]["e"]
        self.open_all()
        self.up(self.ready(row["number"]), row["id"], "final", pdf_pages(2))
        m.d.execute("update enrollments set project_url=? where id=?",
                    (f"https://example.org/{row['number']}", row["id"]))
        m.d.commit()
        path = f"/studyo/{self.cid}/hakem"
        by_code = h.get(path + "?q=" + row["blind_code"]).text
        self.assertEqual(by_code.count("<h3>Proje "), 1)
        self.assertNotIn(row["number"], by_code)
        self.assertNotIn("<h3>Proje ", h.get(path + "?q=" + row["number"]).text)
        self.assertEqual(h.get(f"/studyo/{self.cid}/dosyalar").status_code, 403)
        with h.get(f"/teslim/{row['id']}/final?indir=1") as response:
            self.assertIn(row["blind_code"] + "_Final.pdf", response.headers["Content-Disposition"])
        blind = {"act": "blind", **{f"k{i}": "3" for i in range(L)}}
        after = m.post(h, path + "/" + str(row["id"]), blind, page=path, follow_redirects=True)
        self.assertIn("Nihai not", after.text)
        self.assertNotIn(row["number"], after.text)

    def test_student_warned_pdf_not_cleaned(self):
        self.open_all()
        st = self.ready(self.B[0]["number"])
        self.assertIn("PDF içindeki kimlik bilgileri otomatik gizlenmez", st.get("/teslimlerim").text)


# ============================================================================ 1: giriş ve Görevlerim
class LoginAndTasks(V10):
    def test_login_offers_only_staff_and_student(self):
        page = self.m.app.test_client().get("/giris").text
        self.assertEqual(re.findall(r'name="mode" value="(\w+)"', page), ["personel", "ogrenci"])
        self.assertNotIn("<select id=\"mode\"", page)

    def test_students_can_login_when_no_teacher_is_active(self):
        self.m.d.execute("update users set active=0 where role='teacher'")
        self.m.d.commit()
        page = self.m.app.test_client().get("/giris").text
        self.assertIn('value="ogrenci"', page)
        self.assertEqual(self.ready(self.B[0]["number"]).get("/teslimlerim").status_code, 200)

    def test_single_task_opens_directly(self):
        uid = self.m.uid("Ece Fırat")
        self.m.d.execute("update reviews set user_id=null where user_id=? and role in ('Dış 1','Dış 2')", (uid,))
        self.m.d.commit()
        c, r = self.login(uid)
        self.assertEqual(c.get("/gorevlerim").text.count('name="key"'), 1)
        self.assertIn(f"/studyo/{self.cid}/grubum", r.headers["Location"])
        self.assertEqual(c.get(r.headers["Location"], follow_redirects=True).status_code, 200)

    def test_multi_task_teacher_sees_separate_progress_lines_and_switches_without_logout(self):
        m = self.m
        d = m.d
        deniz = m.uid("Deniz Ekin")                                     # Stüdyo III koordinatörü + Grup C
        # Bağımsız jüri görevi ver (başka grup projeleri)
        rids = [x[0] for x in d.execute("select r.id from reviews r join enrollments e on e.id=r.enrollment_id "
                                        "join groups g on g.id=e.group_id where g.code='A' and r.role='Dış 1'")]
        d.executemany("update reviews set user_id=? where id=?", [(deniz, x) for x in rids])
        d.commit()
        c, r = self.login(deniz)
        self.assertTrue(r.headers["Location"].endswith("/gorevlerim"))
        page = c.get("/gorevlerim").text
        n_c = len(m.enrollments("C"))
        self.assertIn("Stüdyo III koordinatörlüğü", page)
        self.assertIn("Grup C yürütücülüğü", page)
        self.assertIn(f"<span>Grubum</span> <b>0/{n_c}</b>", page)
        self.assertIn(f"<span>Bağımsız jüri</span> <b>0/{len(rids)}</b>", page)
        self.assertNotIn("görüş bekliyor", page)
        self.assertIn('href="/gorevlerim"', page)                       # üst menü
        # Görev açılır, sonra başka göreve çıkış yapmadan geçilir; görev sunucuda doğrulanır.
        r = m.post(c, "/gorev", {"key": f"ext:{self.cid}"}, page="/gorevlerim")
        self.assertIn(f"/studyo/{self.cid}/bagimsiz?r=", r.headers["Location"])
        self.assertEqual(c.get(f"/studyo/{self.cid}/grubum").status_code, 403)
        self.assertEqual(c.get(f"/studyo/{self.cid}/vize").status_code, 403)
        self.assertEqual(c.get(f"/studyo/{self.cid}/teslimler.zip").status_code, 403)
        self.assertEqual(m.post(c, "/gorev", {"key": "grup:99999"}, page="/gorevlerim").status_code, 403)
        # Yetkiler taşınmaz: bağımsız jüri görevindeyken koordinatör işlemi yapılamaz.
        r = m.post(c, f"/studyo/{self.cid}/islem", {"act": "settings", "pass_mark": "60"}, page="/gorevlerim")
        self.assertEqual(r.status_code, 403)
        r = m.post(c, "/gorev", {"key": f"coord:III:{self.cid}"}, page="/gorevlerim")
        self.assertTrue(r.headers["Location"].endswith(f"/studyo/{self.cid}"))
        self.assertEqual(c.get(f"/studyo/{self.cid}?sekme=ayarlar").status_code, 200)
        # Koordinatör + bağımsız jüri: kendi görüşleri kilitlenmeden puanlar gizli kalır.
        self.assertIn("gizli", c.get(f"/studyo/{self.cid}?sekme=degerlendirme").text)
        r = m.post(c, "/gorev", {"key": f"grup:{self.cid}"}, page="/gorevlerim")
        self.assertIn(f"/studyo/{self.cid}/grubum", r.headers["Location"])
        self.assertEqual(c.get(f"/studyo/{self.cid}/grubum").status_code, 200)
        self.assertEqual(c.get(f"/studyo/{self.cid}/bagimsiz").status_code, 403)
        self.assertEqual(m.post(c, f"/studyo/{self.cid}/taslak", {"rid": rids[0], "data": "{}"},
                                page="/gorevlerim").status_code, 403)

    def test_account_table_adds_role_and_checks_both_identifiers(self):
        m, admin = self.m, self.admin()
        uid = m.uid("Cem Doğan")
        m.d.execute("update users set staff_no='P-10' where id=?", (uid,))
        m.d.commit()
        before = tuple(m.d.execute("select * from users where id=?", (uid,)).fetchone())
        data = {"act": "create", "kind": "koordinator", "studio": "IV"}
        row = {"name": "Cem Doğan", "email": email("Cem Doğan"), "staff_no": "P-10"}
        def send(row, **extra):
            return m.post(admin, "/hesaplar", {**data, "rows": json.dumps([row]), **extra}, page="/hesaplar")
        self.assertEqual(send({**row, "staff_no": "P-11"}).status_code, 422)
        self.assertEqual(send({**row, "email": "other@example.org"}).status_code, 422)
        self.assertEqual(send(row, dry="1").get_json()["results"][0]["status"], "tamam")
        self.assertNotIn("IV", service.coordinators(m.d))
        self.assertEqual(send(row).status_code, 200)
        self.assertEqual(service.coordinators(m.d)["IV"]["id"], uid)
        self.assertEqual(before, tuple(m.d.execute("select * from users where id=?", (uid,)).fetchone()))

    def test_account_task_added_to_existing_identity_without_password_reset(self):
        m = self.m
        cem = m.uid("Cem Doğan")
        before = m.d.execute("select pw_hash, version from users where id=?", (cem,)).fetchone()
        uid, username, pw = service.create_account(m.d, "Cem Doğan", "koordinator", m.admin, False, studio="V",
                                                   email=email("Cem Doğan"))
        m.d.commit()
        self.assertEqual((uid, pw), (cem, None))
        self.assertEqual(tuple(before), tuple(m.d.execute("select pw_hash, version from users where id=?",
                                                          (cem,)).fetchone()))
        self.assertIn("coord:V", service.login_modes(m.d, m.d.execute("select * from users where id=?",
                                                                       (cem,)).fetchone()))
        self.assertEqual(m.d.execute("select count(*) from users where lower(name)='cem doğan'").fetchone()[0], 1)
        # Çelişkili kimlik otomatik bağlanmaz; ad soyadla birleştirme yapılmaz.
        m.d.execute("update users set staff_no='P-77' where id=?", (m.uid("Ece Fırat"),))
        m.d.commit()
        with self.assertRaisesRegex(ValueError, "Çelişkili kimlik"):
            service.create_account(m.d, "Cem Doğan", "koordinator", m.admin, False, studio="V",
                                   email=email("Cem Doğan"), staff_no="P-77")
        m.d.rollback()
        with self.assertRaisesRegex(ValueError, "adında hesap var"):
            service.resolve_teacher(m.d, "Cem Doğan", False, m.admin)
        m.d.rollback()


# ============================================================================ 2: yürütücü sekmeleri
class TeacherTabs(V10):
    def setUp(self):
        super().setUp()
        self.cem = self.staff(self.m.uid("Cem Doğan"), "yurutucu")

    def test_four_tabs_group_page_has_roster_and_submissions_vize_has_none(self):
        g = self.cem.get(f"/studyo/{self.cid}/grubum").text
        for tab in ("Grubum", "Vize", "Final · ", "Sonuçlar"):
            self.assertIn(tab, g)
        self.assertNotIn(">Konuk jüri<", g)
        self.assertNotIn('class="sheet"', g)  # v0.11 merkezi liste
        self.assertIn("Teslim etmeyen", g)
        self.assertIn("Dönem devamsızı işaretle", g)
        self.assertIn("dosyalarını indir (ZIP)", g)
        v = self.cem.get(f"/studyo/{self.cid}/vize").text
        self.assertNotIn('class="sheet"', v)
        self.assertNotIn("Vize örneklerini yükle", v)
        self.assertIn("1. Vize", v)

    def test_row_menu_absent_and_remove_with_delete_protection(self):
        m = self.m
        page = f"/studyo/{self.cid}/grubum"
        e = self.B[3]
        r = m.post(self.cem, f"/studyo/{self.cid}/teslimler", {"act": "absent", "eid": e["id"], "val": "1"},
                   page=page)
        self.assertTrue(r.headers["Location"].startswith(page))
        self.assertEqual(m.d.execute("select absent from enrollments where id=?", (e["id"],)).fetchone()[0], 1)
        m.post(self.cem, f"/studyo/{self.cid}/teslimler", {"act": "absent", "eid": e["id"], "val": "0"}, page=page)
        # v0.11 yürütücü iki kaydı da silemez.
        m.d.execute("update enrollments set vize1_absent=2 where id=?", (self.B[0]["id"],))
        m.d.commit()
        r = m.post(self.cem, f"/studyo/{self.cid}/teslimler", {"act": "remove", "eid": self.B[0]["id"]}, page=page,
                   follow_redirects=True)
        self.assertEqual(r.status_code,403)
        self.assertIsNotNone(m.d.execute("select 1 from enrollments where id=?", (self.B[0]["id"],)).fetchone())
        r = m.post(self.cem, f"/studyo/{self.cid}/teslimler", {"act": "remove", "eid": e["id"]}, page=page)
        self.assertEqual(r.status_code,403)
        self.assertIsNotNone(m.d.execute("select 1 from enrollments where id=?", (e["id"],)).fetchone())
        # Başka grubun kaydı bu sayfadan değiştirilemez.
        other = m.enrollments("C")[0]["id"]
        self.assertEqual(m.post(self.cem, f"/studyo/{self.cid}/teslimler", {"act": "absent", "eid": other,
                                                                             "val": "1"}, page=page).status_code, 404)

    def guest(self, eid, z, act, lv=None, absent=False):
        data = {"act": act, f"g{z}_v": "0"}
        if absent:
            data[f"g{z}_st"] = "katilmadi"
        else:
            data.update({f"g{z}_k{i}": str(v) for i, v in enumerate(lv)})
        return self.m.post(self.cem, f"/studyo/{self.cid}/konuk/{eid}", data, page=f"/studyo/{self.cid}/konuk?e={eid}")

    def lock_team(self, eid, lv):
        rid = self.m.reviews(eid)["Ekip"]["id"]
        return self.m.post(self.cem, f"/studyo/{self.cid}/puanla/{rid}", {f"k{i}": str(v) for i, v in enumerate(lv)},
                           page=f"/studyo/{self.cid}/final?e={eid}&ekip=1")

    def test_guest_then_team_then_next_guest_flow_and_calculation(self):
        m = self.m
        es = [e["id"] for e in self.B]
        m.post(self.cem, f"/studyo/{self.cid}/konuk-davet", {"act": "add", "name": "Zeynep Konuk"},
               page=f"/studyo/{self.cid}/konuk")
        z = m.d.execute("select id from jury_guests").fetchone()[0]
        self.assertIn("+ Konuk ekle", self.cem.get(f"/studyo/{self.cid}/final").text)
        # 1. öğrenci: önce konuk formu
        r = self.cem.get(f"/studyo/{self.cid}/final?e={es[0]}")
        self.assertTrue(r.headers["Location"].endswith(f"/konuk?e={es[0]}"))
        g = self.cem.get(f"/studyo/{self.cid}/konuk?e={es[0]}").text
        self.assertIn("Onayla ve yürütücüye geç", g)
        self.assertNotIn("data-total", g)                              # konuk girişinde ekip puanı yok
        r = self.guest(es[0], z, "confirm_final", levels(4))           # konuk 100
        self.assertTrue(r.headers["Location"].endswith(f"/final?e={es[0]}"))
        f = self.cem.get(f"/studyo/{self.cid}/final?e={es[0]}")
        self.assertEqual(f.status_code, 200)                           # aynı öğrencinin ekip formu
        self.assertIn("data-fixed-score", f.text)                     # onaylı konuk puanı salt okunur
        r = self.lock_team(es[0], levels(2))                           # ekip 50
        self.assertTrue(r.headers["Location"].endswith(f"/final?e={es[1]}"))
        self.assertEqual(m.d.execute("select score from reviews where id=?",
                                     (m.reviews(es[0])["Ekip"]["id"],)).fetchone()[0], 75)   # 50 ve 100 → 75
        # 2. öğrenci: konuk kaydı bekliyor → yine önce konuk formu; konuk katılmadı → ekip tek oy
        r = self.cem.get(f"/studyo/{self.cid}/final?e={es[1]}")
        self.assertTrue(r.headers["Location"].endswith(f"/konuk?e={es[1]}"))
        r = self.guest(es[1], z, "confirm_final", absent=True)
        self.assertTrue(r.headers["Location"].endswith(f"/final?e={es[1]}"))
        self.lock_team(es[1], levels(3))
        self.assertEqual(m.d.execute("select score from reviews where id=?",
                                     (m.reviews(es[1])["Ekip"]["id"],)).fetchone()[0], 75)
        # Toplu konuk girişi korunur: onayla ve sonraki öğrencinin konuk formu
        r = self.guest(es[2], z, "confirm", levels(3))
        self.assertTrue(r.headers["Location"].endswith(f"/konuk?e={es[3]}"))
        # Konuk kaydı tamam olan öğrencide doğrudan ekip formu açılır.
        self.assertEqual(self.cem.get(f"/studyo/{self.cid}/final?e={es[2]}").status_code, 200)

    def test_group_without_guests_opens_team_form(self):
        e = self.B[0]["id"]
        self.assertEqual(self.cem.get(f"/studyo/{self.cid}/final?e={e}").status_code, 200)

    def test_results_tab_hides_individual_independent_scores(self):
        m = self.m
        for e in m.enrollments("B"):
            m.score(e["id"], levels(3), levels(1), levels(4))
        page = self.cem.get(f"/studyo/{self.cid}/sonuclar").text
        self.assertIn("Sonuçlar", page)
        self.assertNotIn(">25<", page)                                  # bağımsız jüri 1 (düzey 1 → 25)
        self.assertNotIn("Bağımsız jüri 1", page)


# ============================================================================ 3: koordinatör sekmeleri
class CoordinatorTabs(V10):
    def test_remaining_links_select_only_relevant_projects(self):
        m, c = self.m, self.admin()
        path = f"/studyo/{self.cid}"
        x, y, z = self.B[:3]
        m.d.execute("update enrollments set vize1=50 where id=?", (x["id"],))
        m.d.execute("update enrollments set absent=1 where id=?", (z["id"],))
        m.d.commit()
        m.score(x["id"], levels(3), None, None)
        m.score(y["id"], None, levels(2), levels(3))
        overview = c.get(path).text
        for key, show, hide in (("vize1", y, x), ("ekip", y, x), ("bagimsiz", x, y)):
            self.assertIn(f"durum={key}#liste", overview)
            body = c.get(path + "?durum=" + key).text.split('id="liste"')[1]
            self.assertIn(show["number"], body)
            self.assertNotIn(hide["number"], body)
            self.assertNotIn(z["number"], body)

    def test_one_project_satisfies_multiple_levels(self):
        m, e = self.m, self.B[0]
        m.d.execute("update enrollments set vize1=70 where id=?", (e["id"],))
        m.d.commit()
        admin = self.admin()
        page = f"/studyo/{self.cid}?sekme=miak"
        html = admin.get(page).text
        self.assertIn("0/1 geçerli örnek hazır", html)
        self.assertIn(f"/dosyalar#vize1-{e['group_id']}", html)
        self.assertNotIn("0/2 geçerli örnek hazır", html)
        self.open_all()
        self.up(self.ready(e["number"]), e["id"], "vize1", pdf_pages(2))
        self.assertIn("1/1 geçerli örnek hazır", admin.get(page).text)
    def test_each_tab_opens_only_its_content(self):
        m = self.m
        for e in m.enrollments():
            m.score(e["id"], levels(3), levels(3), levels(3))
        c = self.staff(m.uid("Deniz Ekin"), "coord:III")
        pages = {t: c.get(f"/studyo/{self.cid}?sekme={t}").text for t in
                 ("genel", "gruplar", "degerlendirme", "miak", "ayarlar")}
        self.assertIn("İlerleme", pages["genel"])
        self.assertIn("Kapanışı kontrol et", pages["genel"])
        self.assertNotIn('id="liste"', pages["genel"])
        self.assertIn("Ortak yürüyen gruplar", pages["gruplar"])
        self.assertIn("Ayşe Kaya, Burak Çelik", pages["gruplar"])      # ortak yürütücü
        self.assertIn('id="liste"', pages["degerlendirme"])
        self.assertIn("Bağımsız jüri dağıtımı", pages["degerlendirme"])
        self.assertIn("Değerlendirme analizi", pages["degerlendirme"])
        self.assertIn("MİAK özeti", pages["miak"])
        self.assertIn("MİAK arşivini indir", pages["miak"])
        self.assertIn("Dönem kapanışı", pages["ayarlar"])
        self.assertNotIn("Bağımsız jüri dağıtımı", pages["ayarlar"])
        full = c.get(f"/studyo/{self.cid}").text
        self.assertIn("İlerleme", full)                                 # öntanımlı sekme: Genel bakış
        # Kayıttan sonra aynı sekmeye dönülür.
        r = m.post(c, f"/studyo/{self.cid}/islem", {"act": "settings", "back": "ayar", "pass_mark": "50",
                                                    "diff_threshold": "0", "vize_weight": "40", "final_min": "35"},
                   page=f"/studyo/{self.cid}?sekme=ayarlar")
        self.assertIn("sekme=ayarlar", r.headers["Location"])
        # "Atandı" ve "puanlandı" ayrı satırlardır; toplam öğrenci eksik iş gibi gösterilmez.
        self.assertIn("Bağımsız jüri · atandı", pages["genel"])
        self.assertIn("Bağımsız jüri · puanlandı", pages["genel"])

    def test_miak_tab_blocked_download_shows_reason_and_link(self):
        m = self.m
        deniz = m.uid("Deniz Ekin")
        rid = m.d.execute("select r.id from reviews r join enrollments e on e.id=r.enrollment_id join groups g on "
                          "g.id=e.group_id where g.code='A' and r.role='Dış 1'").fetchone()[0]
        m.d.execute("update reviews set user_id=?, locked_at=null where id=?", (deniz, rid))
        m.d.commit()
        c = self.staff(deniz, "coord:III")
        page = c.get(f"/studyo/{self.cid}?sekme=miak").text
        self.assertIn("İndirme kapalı", page)
        self.assertIn('action="/gorev"', page)
        self.assertIn(f'value="ext:{self.cid}"', page)
        response = m.post(c, "/gorev", {"key": f"ext:{self.cid}"}, page="/gorevlerim", follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Kör değerlendirme", response.text)
        self.assertNotIn("MİAK arşivini indir (ZIP)</a>", page)

    def test_scale_80_students_8_groups_teacher_with_10_own_and_20_independent(self):
        m = self.m
        groups = {chr(65 + i): [f"Hoca {i + 1}"] for i in range(8)}
        groups["B"] = ["Hoca 2", "Hoca 9"]                             # ortak yürütülen grup
        students = [(f"5{i:05d}", f"Kurgu Öğrenci {i}", chr(65 + i // 10)) for i in range(80)]
        cid = self.course("2028 Güz", "IV", groups, students)
        h1 = m.uid("Hoca 1")
        # Kurulumun otomatik dağıtımının üzerine 20 görev daha eklemeyelim.
        m.d.execute("update reviews set user_id=null where user_id=? and role in ('Dış 1','Dış 2') and "
                    "enrollment_id in (select id from enrollments where course_id=?)", (h1, cid))
        rids = [x[0] for x in m.d.execute(
            "select r.id from reviews r join enrollments e on e.id=r.enrollment_id join groups g on g.id=e.group_id "
            "where e.course_id=? and g.code in ('C','D') and r.role='Dış 1' order by r.id", (cid,))][:20]
        m.d.executemany("update reviews set user_id=? where id=?", [(h1, x) for x in rids])
        m.d.commit()
        c, r = self.login(h1)
        page = c.get("/gorevlerim").text
        self.assertIn("<span>Grubum</span> <b>0/10</b>", page)
        n_ext = len([x for x in m.d.execute("select 1 from reviews r join enrollments e on e.id=r.enrollment_id "
                                            "where e.course_id=? and r.user_id=? and r.role in ('Dış 1','Dış 2')",
                                            (cid, h1))])
        self.assertEqual(n_ext, 20)
        self.assertIn("<span>Bağımsız jüri</span> <b>0/20</b>", page)
        # Ortak yürütücülerin ikisi de aynı grubu görür.
        c9, _ = self.login(m.uid("Hoca 9"))
        self.assertEqual(m.post(c9, "/gorev", {"key": f"grup:{cid}"}, page="/gorevlerim").status_code, 302)
        self.assertEqual(c9.get(f"/studyo/{cid}/grubum").status_code, 200)
        # Koordinatör sayfası artık tek uzun sayfa değil: Genel bakış, öğrenci tablosunu içermez.
        coord = self.staff(self.account("Koor Dört", "koordinator", "IV"), "coord:IV")
        genel = coord.get(f"/studyo/{cid}?sekme=genel").text
        deg = coord.get(f"/studyo/{cid}?sekme=degerlendirme").text
        self.assertNotIn("Kurgu Öğrenci 5<", genel)
        self.assertIn("Kurgu Öğrenci 5<", deg)
        self.assertLess(len(genel), len(deg) / 3)

    def test_single_group_studio(self):
        m = self.m
        cid = self.course("2028 Güz", "V", {"A": ["Tek Hoca", "Ortak Hoca"]},
                          [(f"6{i:05d}", f"Tek Grup {i}", "A") for i in range(6)])
        coord = self.staff(self.account("Koor Beş", "koordinator", "V"), "coord:V")
        self.assertIn("Tek gruplu stüdyo", coord.get(f"/studyo/{cid}?sekme=gruplar").text)
        c, r = self.login(m.uid("Tek Hoca"))
        self.assertIn("/grubum", r.headers["Location"])                 # tek görev doğrudan açılır


# ============================================================================ 5: önceki dönemden kopyalama
class CopyFromPreviousTerm(V10):
    def setUp(self):
        super().setUp()
        m = self.m
        for e in m.enrollments():
            m.score(e["id"], levels(3), levels(3), levels(3))
        m.d.execute("update enrollments set vize1=70, vize2=80")
        m.d.execute("update groups set unit='AB' where course_id=? and code in ('A','B')", (self.cid,))
        m.d.execute("insert into miak_dossier(course_id, fields) values(?,?)",
                    (self.cid, json.dumps({"plan": "Haftalık plan metni", "feedback": "dönem geri bildirimi"})))
        m.d.execute("insert into jury_guests(course_id, group_id, name) select ?, id, 'Konuk' from groups where "
                    "course_id=? limit 1", (self.cid, self.cid))
        m.d.commit()
        self.coord = self.admin()  # gruplar dahil tam kopya yalnız yöneticiye açık

    def copy(self, term, parts=None, source=None):
        parts = service.COPY_DEFAULT if parts is None else parts
        return self.m.post(self.coord, "/yeni/kopya", {"source": str(source or self.cid), "term": term,
                                                       **{f"p_{k}": "1" for k in parts}}, page="/yeni/kopya")

    def test_copy_structure_without_any_student_data_and_old_term_unchanged(self):
        m = self.m
        old = self.snapshot(("courses", "groups", "group_teachers", "enrollments", "reviews", "decisions",
                             "panel_scores", "jury_guests", "miak_dossier", "miak_history"))
        self.assertIn("Önceki dönemden kopyala", self.coord.get("/yeni").text)
        r = self.copy("2028 Güz")
        self.assertEqual(r.status_code, 200, r.text[-800:])
        self.assertIn("Yapılacak işler", r.text)
        self.assertIn("Karne ve Dönem Planlama",r.text)
        new = m.d.execute("select * from courses where term='2028 Güz' and studio='III'").fetchone()
        crit_new, crit_old = json.loads(new["criteria"]), json.loads(m.course()["criteria"])
        for k in ("labels", "weights", "critical", "desc", "rubric", "evidence", "miak", "minimum"):
            self.assertEqual(crit_new.get(k), crit_old.get(k), k)
        self.assertEqual(crit_new["topic"], "")                         # proje konusu isteğe bağlı, öntanımlı değil
        self.assertEqual([(g["code"], g["unit"]) for g in m.d.execute(
            "select code, unit from groups where course_id=? order by id", (new["id"],))],
            [(g["code"], g["unit"]) for g in m.d.execute("select code, unit from groups where course_id=? "
                                                         "order by id", (self.cid,))])
        self.assertEqual(m.d.execute("select count(*) from group_teachers gt join groups g on g.id=gt.group_id "
                                     "where g.course_id=?", (new["id"],)).fetchone()[0],
                         m.d.execute("select count(*) from group_teachers gt join groups g on g.id=gt.group_id "
                                     "where g.course_id=?", (self.cid,)).fetchone()[0])
        for t in ("enrollments", "deadlines", "jury_guests", "external_raters", "moderators", "miak_history",
                  "files", "improvement_notes"):
            self.assertEqual(m.d.execute(f"select count(*) from {t} where course_id=?", (new["id"],)).fetchone()[0],
                             0, t)
        self.assertEqual(m.d.execute("select count(*) from miak_choices mc join groups g on g.id=mc.group_id "
                                     "where g.course_id=?", (new["id"],)).fetchone()[0], 0)
        self.assertEqual(new["closed"], 0)
        fields = json.loads(m.d.execute("select fields from miak_dossier where course_id=?",
                                        (new["id"],)).fetchone()[0])
        self.assertEqual(fields, {"plan": "Haftalık plan metni"})       # geri bildirim döneme aittir
        # MiAK eşlemesi taslak: onay geçmişi yok.
        page = self.coord.get(f"/studyo/{new['id']}?sekme=miak").text
        self.assertIn("Taslak", page)
        # Eski dönem değişmedi; yeni dönemde yapılan düzenleme eskisini etkilemez.
        m.d.execute("update courses set criteria=json_set(criteria, '$.minimum', 'yeni') where id=?", (new["id"],))
        m.d.commit()
        self.assertEqual(old, {k: v for k, v in self.snapshot(tuple(old)).items() if k}
                         | {"courses": [r for r in self.snapshot(("courses",))["courses"] if r[0] != new["id"]],
                            "groups": [r for r in self.snapshot(("groups",))["groups"] if r[1] != new["id"]],
                            "group_teachers": [r for r in self.snapshot(("group_teachers",))["group_teachers"]
                                               if r[0] in {g[0] for g in old["groups"]}],
                            "miak_dossier": [r for r in self.snapshot(("miak_dossier",))["miak_dossier"]
                                             if r[0] != new["id"]]})

    def test_unticked_headings_duplicates_permissions_and_passive_accounts(self):
        m = self.m
        m.d.execute("update users set active=0 where id=?", (m.uid("Ece Fırat"),))
        m.d.commit()
        r = self.copy("2028 Bahar", parts=["gruplar", "hocalar", "konu"])
        self.assertEqual(r.status_code, 200, r.text[-800:])
        self.assertIn("Ece Fırat hesabı pasif", r.text)
        self.assertEqual(m.d.execute("select active from users where id=?", (m.uid("Ece Fırat"),)).fetchone()[0], 0)
        new = m.d.execute("select * from courses where term='2028 Bahar'").fetchone()
        crit = json.loads(new["criteria"])
        self.assertEqual(crit["topic"], json.loads(m.course()["criteria"])["topic"])
        self.assertEqual((new["pass_mark"], new["vize_weight"]), (50, 40))     # kurallar öntanımlı
        self.assertFalse(any(crit["miak"]))                                     # MiAK seçilmedi
        # Aynı stüdyo ve dönem ikinci kez kurulamaz.
        r = self.copy("2028 Bahar")
        self.assertEqual(r.status_code, 422)
        self.assertIn("zaten var", r.text)
        self.assertEqual(self.copy("2028   BAHAR").status_code, 422)
        response = m.post(self.coord, "/yeni/kopya", {"source": self.cid, "term": "2029 Bahar",
                          "p_olcutler": "1", "new_groups": "Y, Z"}, page="/yeni/kopya")
        self.assertEqual(response.status_code, 200)
        new_groups = m.d.execute("select g.code, g.unit, gt.user_id from groups g join courses c on c.id=g.course_id "
                                 "left join group_teachers gt on gt.group_id=g.id where c.term='2029 Bahar' "
                                 "order by g.code")
        self.assertEqual(list(map(tuple, new_groups)), [("Y", "", None), ("Z", "", None)])
        # Grup yapısı olmadan kopyalanmaz.
        self.assertEqual(self.copy("2029 Güz", parts=["olcutler"]).status_code, 422)
        # Yetkisiz stüdyo kaynağı seçilemez.
        other = self.course("2027 Güz", "VI", {"A": ["Altı Hoca"]}, [("7000001", "Altı Öğrenci", "A")])
        self.coord = self.staff(m.uid("Deniz Ekin"), "coord:III")
        self.assertEqual(self.copy("2028 Güz", source=other,parts=["olcutler"]).status_code, 403)
        self.assertEqual(self.copy("2028 Güz").status_code,403)
        self.assertEqual(self.copy("2028 Güz",parts=["olcutler"]).status_code,200)


# ============================================================================ v0.9 yeniden sınama
class V09Regression(V10):
    def test_six_evaluations_signed_diff_and_gap(self):
        """Bir proje 75/75/75, beş proje 75/50/75: işaretli fark +10,4; bağımsız jüriler arası fark ortalaması 20,8.
        Tamamlanmamış proje hesaba girmez."""
        m = self.m
        students = [(f"8{i:05d}", f"Altı Proje {i}", "A") for i in range(7)]
        cid = self.course("2028 Güz", "II", {"A": ["Ana Hoca"], "B": ["Dış Bir"], "C": ["Dış İki"]}, students)
        eids = [r[0] for r in m.d.execute("select id from enrollments where course_id=? order by id", (cid,))]
        first, incomplete = eids[0], eids[6]

        def fn(r, role):
            if r["id"] == incomplete and role == "Dış 2":
                return None
            if role == "Dış 1" and r["id"] != first:
                return levels(2)
            return levels(3)
        self.lock_course(cid, fn)
        course = m.d.execute("select * from courses where id=?", (cid,)).fetchone()
        rows = analysis.project_rows(m.d, course)
        grp = {x["group"]: x for x in analysis.group_table(rows, analysis.limits(m.d), 1, False)}["A"]
        self.assertEqual(grp["n"], 6)
        self.assertAlmostEqual(grp["diff"], 5 * 12.5 / 6)
        self.assertAlmostEqual(grp["ext_gap"], 5 * 25 / 6)
        coord = self.staff(self.account("Koor İki", "koordinator", "II"), "coord:II")
        page = coord.get("/analiz?tum=1").text
        self.assertIn('class="n">+10,4<', page)
        self.assertIn('class="n">20,8<', page)
        self.assertEqual(coord.get(f"/ogrenci/{students[0][0]}/gelisim").status_code, 200)
        r = coord.get("/analiz.pdf?tum=1")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data.startswith(b"%PDF"))

    def test_two_page_pdf_once_to_miak_zip_bulletin_and_local_exhibition(self):
        m = self.m
        for e in m.enrollments():
            m.score(e["id"], levels(3), levels(3), levels(3))
        m.d.execute("update enrollments set vize1=70, vize2=70")
        m.d.commit()
        self.open_all()
        target = self.B[0]
        m.score(target["id"], levels(4), levels(4), levels(4))         # en yüksek: MiAK "İyi" örneği
        st = self.ready(target["number"])
        doc = pdf_pages(2, "kurgu proje")
        r = self.up(st, target["id"], "final", doc)
        self.assertEqual(r.status_code, 200, r.text)
        adm = self.admin()
        with adm.get(f"/studyo/{self.cid}/miak.zip") as response:
            z = zipfile.ZipFile(io.BytesIO(response.data))
        name = f"Grup B/Final/İyi/2027_Guz_STD3_B_{target['number']}_Final.pdf"
        self.assertIn(name, z.namelist())
        self.assertEqual(z.read(name), doc)
        cem = self.staff(m.uid("Cem Doğan"), "yurutucu")
        page = f"/studyo/{self.cid}/sonuclar"
        for kind in ("sergi", "bulten"):
            m.post(cem, f"/sergi-secimi/{target['id']}/{kind}", {"next": page}, page=page,
                   headers={"X-Requested-With": "fetch"})
        sha = subm.for_enrollments(m.d, [target["id"]])[target["id"]]["final"]["sha256"]
        for p, (big, small) in ((1, ("yatay_b", "yatay_k")), (2, ("dikey_b", "dikey_k"))):
            for size, key in (("b", big), ("k", small)):
                r = m.post(cem, f"/onizleme/{target['id']}/sayfa", {"sha": sha, "page": str(p), "size": size,
                                                                    "file": (io.BytesIO(JPG[key]), "s.jpg")},
                           page=page, headers={"X-Requested-With": "fetch"})
                self.assertEqual(r.status_code, 200, r.text)
        r = m.post(cem, f"/onizleme/{target['id']}/bitti", {"sha": sha, "pages": "2"}, page=page,
                   headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.status_code, 200, r.text)
        with adm.get("/bulten/bulten.zip") as response, zipfile.ZipFile(io.BytesIO(response.data)) as bulletin:
            names = bulletin.namelist()
            originals = [n for n in names if n.startswith("Stüdyo III/PDF dosyaları/")]
            self.assertEqual([bulletin.read(n) for n in originals], [doc])
        self.assertEqual(sum(1 for n in names if n.startswith("Stüdyo III/Pafta görselleri/")), 2)
        self.assertEqual(sum(1 for n in names if n.startswith("Stüdyo III/PDF dosyaları/")), 1)
        # Sergi: taslak → yerel önizleme → yerel yayın → yayından kaldırma (yalnızca test istemcisinde).
        key = dbm.term_key("2027 Güz")
        anon = m.app.test_client()
        self.assertIn("yayımlanmış sergi bulunmuyor", anon.get("/sergi").text)
        self.assertIn("Taslak önizleme", adm.get(f"/sergi?onizleme={key}").text)
        r = m.post(adm, "/sergi-yonetimi", {"act": "publish", "term": key, "checked": "1"}, page="/sergi-yonetimi",
                   follow_redirects=True)
        self.assertIn("Sergi yayında: 1 proje", r.text)
        self.assertNotIn(target["number"], anon.get("/sergi").text)
        m.post(adm, "/sergi-yonetimi", {"act": "unpublish", "term": key}, page="/sergi-yonetimi")
        self.assertIn("yayımlanmış sergi bulunmuyor", anon.get("/sergi").text)
        # Dosya bir kez yüklendi: depoda tek final PDF'i.
        self.assertEqual(len([p for p in self.files_on_disk() if p.read_bytes() == doc]), 1)


# ============================================================================ v0.9 → v0.10 yükseltme
class DemoStorage(unittest.TestCase):
    def test_demo_does_not_inherit_external_storage_or_backup(self):
        import os
        from unittest.mock import patch
        from modulus.web import create_app

        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            external = base / "external"
            with patch.dict(os.environ, MODULUS_STORAGE=str(external), MODULUS_YEDEK=str(base / "backup")):
                app = create_app(base / "demo", demo=True)
                self.assertEqual(app.config["STORAGE"].root, base / "demo" / "teslimler")
                self.assertIsNone(app.config["BACKUP_DIR"])
                self.assertFalse(external.exists())
                pilot = create_app(base / "pilot", pilot=True)
                self.assertEqual(pilot.config["STORAGE"].root, external)
                self.assertEqual(pilot.config["BACKUP_DIR"], str(base / "backup"))


class MigrationFromV09(unittest.TestCase):
    """Teslim edilen MODULUS_v0.9.zip ile yedekli bir kopyada örnek veri oluşturulur, v0.10 ile açılır: öğrenciler,
    notlar, teslimler, görevler ve yayın kayıtları korunur; yalnızca kör kod sütunu eklenir."""
    ZIP = Path.home() / "Desktop" / "MODULUS_v0.9.zip"

    def test_v09_database_upgrades_losslessly(self):
        if not self.ZIP.exists():
            self.skipTest(f"{self.ZIP} bulunamadı")
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        with zipfile.ZipFile(self.ZIP) as z:
            z.extractall(tmp / "v09")
        src = tmp / "v09" / "Modulus"
        shutil.copy(ROOT / "modulus" / "demo.py", src / "modulus" / "demo.py")
        data = tmp / "veri"
        script = f"""
import io, sys
sys.path[:0] = [r"{src / 'vendor'}", r"{src}"]
from pathlib import Path
from modulus.web import create_app
from modulus import demo, submissions as subm, db as dbm, showcase as sc
app = create_app(Path(r"{data}"), demo=True)
demo.seed(app.config["DB"], Path(r"{data}"))
d = dbm.connect(app.config["DB"])
store = app.config["STORAGE"]
for e in d.execute("select * from enrollments where absent=0 order by id limit 12").fetchall():
    saved = store.save_pdf(io.BytesIO(b"%PDF-1.4\\n% v09 " + str(e["id"]).encode() + b"\\n%%EOF\\n"),
                           f"{{e['course_id']}}/{{e['id']}}", "final", 10**7)
    subm.record(d, e, "final", saved, "eski final.pdf", False)
    sc.toggle(d, e["id"], "sergi", 1, True)
d.commit()
# Eski uygulamanın kendi vize formuyla çelişkiyi üret.
from modulus import service, evidence
import re
e = d.execute("select * from enrollments order by id limit 1").fetchone()
uid = d.execute("select user_id from group_teachers where group_id=?", (e["group_id"],)).fetchone()[0]
client = app.test_client()
token = lambda url: re.search('name="csrf" value="([^"]+)"', client.get(url).text).group(1)
assert client.post("/giris", data=dict(csrf=token("/giris"), uid=uid, mode="yurutucu")).status_code == 302
url = f"/studyo/{{e['course_id']}}/vize"
i = e["id"]
resp = client.post(url, data={{"csrf": token(url), f"v1_{{i}}": "80", f"ov1_{{i}}": e["vize1"] or "",
    f"v2_{{i}}": "60", f"ov2_{{i}}": e["vize2"] or "", f"m1_{{i}}": 1, f"pm1_{{i}}": 1, f"om1_{{i}}": 0}})
assert resp.status_code == 302, resp.status_code
course = d.execute("select * from courses where id=?", (e["course_id"],)).fetchone()
it = next(x for x in service.course_results(d, course) if x["e"]["id"] == i)
assert it["vize"] == 70 and not list(evidence.candidates([it], "vize1"))
print("v09 conflict reproduced")
print("OK", d.execute("select count(*) from submissions").fetchone()[0],
      d.execute("select count(*) from showcase where exhibit=1").fetchone()[0])
"""
        backup = tmp / "yedek"
        r = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", script], capture_output=True, text=True,
                           encoding="utf-8", cwd=tmp)
        self.assertIn("OK 12 12", r.stdout, r.stderr[-3000:])
        self.assertIn("v09 conflict reproduced", r.stdout)
        shutil.copytree(data, backup)                                   # yedekli kopya: yükseltme kopyada yapılır
        dbp = data / "modulus.db"
        old = dbm.connect(dbp)
        tables = [t[0] for t in old.execute("select name from sqlite_master where type='table' "
                                            "and name not like 'sqlite_%' order by name")]
        snap = {t: sorted(map(tuple, old.execute(f"select * from {t}"))) for t in tables}
        old.close()
        files = {p.relative_to(data): p.read_bytes() for p in data.rglob("*.pdf")}
        from modulus.web import create_app
        for _ in range(2):
            app = create_app(data, demo=True)
        d = dbm.connect(dbp)
        self.addCleanup(d.close)
        for t in tables:
            width = len(snap[t][0]) if snap[t] else None
            self.assertEqual(snap[t], sorted(tuple(r)[:width] for r in d.execute(f"select * from {t}")), t)
        self.assertEqual(files, {p.relative_to(data): p.read_bytes() for p in data.rglob("*.pdf")})
        codes = d.execute("select course_id, blind_code from enrollments").fetchall()
        self.assertEqual(d.execute("pragma integrity_check").fetchone()[0], "ok")
        self.assertFalse(d.execute("pragma foreign_key_check").fetchall())
        self.assertEqual(self._counts(d), self._counts_before(snap))
        self.assertTrue(all(c["blind_code"] for c in codes))
        self.assertEqual(len(codes), len({(c[0], c[1]) for c in codes}))
        self.assertEqual(d.execute("select count(*) from showcase where exhibit=1").fetchone()[0], 12)
        # Eski çelişkili kayıt kendiliğinden değişmez.
        self.assertEqual(tuple(d.execute("select vize1, vize1_absent from enrollments where id=(select min(id) "
                                         "from enrollments)").fetchone()), (80, 1))
        # Yedek kopya dokunulmadan kalır.
        bk = dbm.connect(backup / "modulus.db")
        self.addCleanup(bk.close)
        self.assertNotIn("blind_code", {r[1] for r in bk.execute("pragma table_info(enrollments)")})
        c = app.test_client()
        admin = d.execute("select id from users where username='yonetici'").fetchone()[0]
        t = tok(c.get("/giris").text)
        self.assertEqual(c.post("/giris", data={"csrf": t, "uid": admin}).status_code, 302)
        cid = d.execute("select min(id) from courses").fetchone()[0]
        for url in ("/", f"/studyo/{cid}", f"/studyo/{cid}?sekme=miak", f"/studyo/{cid}?sekme=degerlendirme",
                    "/sergi-yonetimi?tum=1", "/analiz?tum=1"):
            self.assertEqual(c.get(url).status_code, 200, url)
        self.assertIn("yayımlanmış sergi bulunmuyor", app.test_client().get("/sergi").text)

    @staticmethod
    def _counts(d):
        return {t: d.execute(f"select count(*) from {t}").fetchone()[0] for t in
                ("students", "enrollments", "reviews", "submissions", "showcase")}

    @staticmethod
    def _counts_before(snapshot):
        return {t: len(snapshot[t]) for t in ("students", "enrollments", "reviews", "submissions", "showcase")}


if __name__ == "__main__":
    unittest.main()
