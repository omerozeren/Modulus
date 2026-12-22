"""v0.5 puanlama ekranları: vize ve devam durumu, konuk jüri, final (kendi grubum), bağımsız görevler, gizlilik,
öğrenci geçişi ve taslak güvenliği (kabul testleri).
"""
import json
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_mock import CRIT, L, Mock, levels, tok  # noqa: E402

from modulus import db as dbm  # noqa: E402
from modulus import demo as demo_mod  # noqa: E402
from modulus import jury, rules, service  # noqa: E402
from modulus.web import create_app, fmt_score  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)
        self.cid = self.m.cid
        self.ayse, self.burak = self.m.uid("Ayşe Kaya"), self.m.uid("Burak Çelik")  # Grup A: iki ortak yürütücü
        self.cem = self.m.uid("Cem Doğan")  # Grup B
        self.ga = self.m.d.execute("select id from groups where course_id=? and code='A'", (self.cid,)).fetchone()[0]

    def post(self, c, url, data, **kw):
        return self.m.post(c, url, data, page="/", **kw)

    def invite(self, c, name):
        self.post(c, f"/studyo/{self.cid}/konuk-davet", {"act": "add", "name": name})
        return self.m.d.execute("select id from jury_guests where name=?", (name,)).fetchone()[0]

    def version(self, eid, gid):
        r = self.m.d.execute("select version from guest_entries where enrollment_id=? and guest_id=?", (eid, gid)).fetchone()
        return str(r[0]) if r else "0"

    def guests(self, c, eid, spec, act="confirm"):
        data = {"act": act}
        for gid, lv in spec.items():
            data[f"g{gid}_v"] = self.version(eid, gid)
            if lv == "katilmadi":
                data[f"g{gid}_st"] = "katilmadi"
            else:
                data.update({f"g{gid}_k{i}": str(v) for i, v in enumerate(lv)})
        return self.post(c, f"/studyo/{self.cid}/konuk/{eid}", data)

    def lock(self, c, eid, lv, follow_redirects=False, **extra):
        rid = self.m.reviews(eid)["Ekip"]["id"]
        return self.post(c, f"/studyo/{self.cid}/puanla/{rid}", {**{f"k{i}": str(v) for i, v in enumerate(lv)}, **extra},
                         follow_redirects=follow_redirects)

    def draft(self, c, rid, data, gid=0, base=""):
        t = tok(c.get("/parola").text)
        return c.post(f"/studyo/{self.cid}/taslak", data={"csrf": t, "rid": rid, "gid": gid, "data": json.dumps(data),
                                                          "base": base})


# ============================================================================ 1. vize ve devam durumu
class VizeAndAttendance(Base):
    def test_missed_first_vize_stays_in_final_and_waits_for_grade(self):
        m, c = self.m, self.m.client(self.ayse)
        e1, e2 = [e["id"] for e in m.enrollments("A")[:2]]
        page = c.get(f"/studyo/{self.cid}/vize").text
        for k in ("Vize ortalaması", "Devam durumu", "Değerlendirmede", "Dönem devamsızı 0", "Vizeye katılmadı"):
            self.assertIn(k, page)
        t = tok(page)
        r = c.post(f"/studyo/{self.cid}/vize", data={"csrf": t, f"m1_{e1}": "1", f"pm1_{e1}": "1", f"om1_{e1}": "0",
                                                      f"v2_{e1}": "80", f"ov2_{e1}": ""}, follow_redirects=True)
        self.assertIn("1 vize katılım işareti kaydedildi", r.text)
        row = m.d.execute("select vize1, vize2, vize1_absent, absent from enrollments where id=?", (e1,)).fetchone()
        self.assertEqual(tuple(row), (None, 80.0, 1, 0))  # 0 puan üretilmez, dönem devamsızı sayılmaz
        it = m.item(e1)
        self.assertIsNone(it["vize"])  # tek not ortalama gibi kullanılmaz
        self.assertIn("Not bekleniyor", r.text)
        self.assertIn(e1, [x["eid"] for x in jury.team_rows(m.d, m.course(), self.ga, self.ayse)])  # finalde kalır
        # Mazeret / telafi sonrası not girilir ve işaret kaldırılabilir
        t = tok(r.text)
        c.post(f"/studyo/{self.cid}/vize", data={"csrf": t, f"v1_{e1}": "70", f"ov1_{e1}": "", f"pm1_{e1}": "1",
                                                  f"om1_{e1}": "1"})
        self.assertEqual(tuple(m.d.execute("select vize1, vize1_absent from enrollments where id=?", (e1,)).fetchone()),
                         (70.0, 0))
        self.assertEqual(m.item(e1)["vize"], 75.0)

    def test_term_absence_updates_lists_and_tasks_and_undo_restores(self):
        m, c = self.m, self.m.client(self.ayse)
        e = m.enrollments("A")[0]["id"]
        m.d.execute("update enrollments set vize1=60, vize2=70 where id=?", (e,))
        m.d.commit()
        m.score(e, levels(3), levels(2), None)  # ekip ve bir bağımsız görüş kilitli, biri bekliyor
        ext2 = m.reviews(e)["Dış 2"]
        self.assertIsNotNone(ext2["user_id"])
        e2 = m.enrollments("A")[1]["id"]
        t = tok(c.get(f"/studyo/{self.cid}/vize").text)
        # Aynı gönderimde kaydedilmemiş vize girişi de kaydedilir (devam değişirken girişler kaybolmaz)
        r = c.post(f"/studyo/{self.cid}/vize", data={"csrf": t, f"v1_{e2}": "55", f"ov1_{e2}": "", "devam": f"{e}:1"},
                   follow_redirects=True)
        self.assertIn("dönem devamsızı işaretlendi", r.text)
        self.assertIn("Dönem devamsızı 1", r.text)
        self.assertEqual(m.d.execute("select vize1 from enrollments where id=?", (e2,)).fetchone()[0], 55.0)
        self.assertEqual(m.d.execute("select count(*) from enrollments where absent=1").fetchone()[0], 1)  # tek alan
        self.assertNotIn(e, [x["eid"] for x in jury.team_rows(m.d, m.course(), self.ga, self.ayse)])
        self.assertIsNone(m.reviews(e)["Dış 2"]["user_id"])  # bekleyen görev serbest kaldı
        self.assertEqual(m.item(e)["status"], "Devamsız")
        self.assertNotIn(f"final?e={e}\"", c.get(f"/studyo/{self.cid}/final").text)
        # Geri alınınca notlar geri gelir, eksik görev yeniden atanır
        t = tok(r.text)
        r = c.post(f"/studyo/{self.cid}/vize", data={"csrf": t, "devam": f"{e}:0"}, follow_redirects=True)
        self.assertIn("yeniden değerlendirmede", r.text)
        rv = m.reviews(e)
        self.assertEqual((rv["Ekip"]["score"], rv["Dış 1"]["score"]), (75.0, 50.0))
        self.assertIsNotNone(rv["Dış 2"]["user_id"])
        self.assertEqual(m.item(e)["vize"], 65.0)
        # Başka grubun öğrencisi işaretlenemez
        eb = m.enrollments("B")[0]["id"]
        self.assertEqual(c.post(f"/studyo/{self.cid}/vize", data={"csrf": t, "devam": f"{eb}:1"}).status_code, 404)

    def test_co_teachers_rows_do_not_overwrite_and_closed_is_read_only(self):
        m = self.m
        a, b = m.client(self.ayse), m.client(self.burak)
        e1, e2 = [e["id"] for e in m.enrollments("A")[:2]]
        ta, tb = tok(a.get(f"/studyo/{self.cid}/vize").text), tok(b.get(f"/studyo/{self.cid}/vize").text)
        # İkisi aynı ekranı açtı; Ayşe 1. satıra, Burak 2. satıra yazar. Gönderimlerde öteki satır eski değerle gelir.
        a.post(f"/studyo/{self.cid}/vize", data={"csrf": ta, f"v1_{e1}": "50", f"ov1_{e1}": "", f"v1_{e2}": "",
                                                  f"ov1_{e2}": "", f"pm1_{e1}": "1", f"om1_{e1}": "0"})
        b.post(f"/studyo/{self.cid}/vize", data={"csrf": tb, f"v1_{e1}": "", f"ov1_{e1}": "", f"v1_{e2}": "90",
                                                  f"ov1_{e2}": "", f"pm2_{e2}": "1", f"om2_{e2}": "0", f"m2_{e2}": "1"})
        rows = {r[0]: tuple(r[1:]) for r in m.d.execute("select id, vize1, vize2_absent from enrollments where id in (?,?)",
                                                         (e1, e2))}
        self.assertEqual(rows, {e1: (50.0, 0), e2: (90.0, 1)})
        m.d.execute("update courses set closed=1 where id=?", (self.cid,))
        m.d.commit()
        page = a.get(f"/studyo/{self.cid}/vize").text
        self.assertNotIn("Dönem devamsızı işaretle", page)
        self.assertIn('name="v1_%d" type="number" min="0" max="100" step="0.1" inputmode="decimal" value="50" '
                      'style="width:96px" disabled' % e1, page)
        r = a.post(f"/studyo/{self.cid}/vize", data={"csrf": ta, "devam": f"{e1}:1"}, follow_redirects=True)
        self.assertIn("kapatıldı", r.text)
        self.assertEqual(m.d.execute("select absent from enrollments where id=?", (e1,)).fetchone()[0], 0)


# ============================================================================ 3-4. konuk jüri ve final
class GuestAndFinal(Base):
    def test_example_75_8_with_two_guests(self):
        """Belgedeki örnek: yürütücü 70, Konuk 1 77,5, Konuk 2 80 → fiziksel jüri notu 75,8 (nihai final değil)."""
        m, c = self.m, self.m.client(self.cem)
        g1, g2 = self.invite(c, "Konuk Bir"), self.invite(c, "Konuk İki")
        e = m.enrollments("B")[0]["id"]
        own, k1, k2 = [3, 3, 2, 3, 3, 3, 3], [4, 3, 3, 3, 3, 3, 3], [3, 3, 3, 4, 3, 3, 3]
        self.assertEqual([rules.score(x, CRIT["weights"]) for x in (own, k1, k2)], [70.0, 77.5, 80.0])
        self.assertEqual(self.guests(c, e, {g1: k1, g2: k2}).status_code, 302)
        page = c.get(f"/studyo/{self.cid}/final?e={e}").text
        self.assertIn("Konuk · Konuk Bir", page)
        self.assertIn('data-fixed-score="77.5"', page)
        self.assertIn('data-fixed-score="80.0"', page)
        self.assertNotIn(f'name="g{g1}_k0"', page)  # konuk puanları ikinci kez girilmez
        self.assertIn("nihai final notu değildir", page)
        self.assertIn("3</span> üye", page)
        r = self.lock(c, e, own, follow_redirects=True)
        self.assertIn("Fiziksel jüri notu kilitlendi: 75.8 puan", r.text)
        rv = m.reviews(e)["Ekip"]
        self.assertAlmostEqual(rv["score"], (70 + 77.5 + 80) / 3)  # ara yuvarlama yok
        self.assertEqual(fmt_score(rv["score"]), "75.8")
        # Final = FJ × 0,5 + B1 × 0,25 + B2 × 0,25 (ara yuvarlama yok)
        m.score(e, None, levels(2), levels(4))
        self.assertEqual(m.item(e)["final"], rules.r1(rv["score"] * 0.5 + 50 * 0.25 + 100 * 0.25))

    def test_no_guest_one_guest_and_not_participating(self):
        m, c = self.m, self.m.client(self.cem)
        e1, e2, e3 = [e["id"] for e in m.enrollments("B")[:3]]
        # Konuksuz: yalnız yürütücü sütunu
        page = c.get(f"/studyo/{self.cid}/final?e={e1}").text
        self.assertIn("puan vermiş konuk yok", page)
        self.lock(c, e1, levels(3))
        self.assertEqual(m.reviews(e1)["Ekip"]["score"], 75.0)
        z = self.invite(c, "Zeynep Konuk")
        # Tek konuk
        self.guests(c, e2, {z: levels(4)})
        self.lock(c, e2, levels(2))
        self.assertEqual(m.reviews(e2)["Ekip"]["score"], 75.0)
        # Bu projeye katılmadı: ortalamaya girmez, Final ekranında belirtilir
        self.guests(c, e3, {z: "katilmadi"})
        self.assertIn("Bu projeye katılmadı (ortalamaya girmez): Zeynep Konuk", c.get(f"/studyo/{self.cid}/final?e={e3}").text)
        self.lock(c, e3, levels(2))
        self.assertEqual(m.reviews(e3)["Ekip"]["score"], 50.0)
        self.assertEqual([p["guest_id"] for p in m.item(e3)["panel"]], [0])
        # Kilit sonrası konuk ekranı salt okunur
        page = c.get(f"/studyo/{self.cid}/konuk?e={e2}").text
        self.assertIn("fiziksel jürisi kilitli", page)
        self.assertNotIn("Onayla ve sonraki öğrenciye geç</button>", page)

    def test_guest_screen_hides_leader_and_independent_scores(self):
        m, c = self.m, self.m.client(self.cem)
        z = self.invite(c, "Zeynep Konuk")
        e = m.enrollments("B")[0]["id"]
        rid = m.reviews(e)["Ekip"]["id"]
        self.assertEqual(self.draft(c, rid, {"k": {"0": "1", "1": "1"}, "note": "YURUTUCU-TASLAK"}).status_code, 200)
        m.score(e, None, levels(0), None)
        page = c.get(f"/studyo/{self.cid}/konuk?e={e}").text
        self.assertNotIn("YURUTUCU-TASLAK", page)
        self.assertNotIn('name="k0"', page)  # yürütücü sütunu yok
        self.assertNotIn("data-total", page)  # fiziksel jüri ortalaması yok
        self.assertNotIn("Bağımsız jüri 1", page)
        self.assertIn(f'name="g{z}_k0"', page)
        # Yürütücü puanı olmadan konuk notları onaylanır; fiziksel jüri kilitlenmez
        self.guests(c, e, {z: levels(4)})
        self.assertEqual(m.d.execute("select status from guest_entries").fetchone()[0], "puan")
        self.assertIsNone(m.reviews(e)["Ekip"]["locked_at"])

    def test_next_previous_and_list_navigation(self):
        m, c = self.m, self.m.client(self.cem)
        z = self.invite(c, "Zeynep Konuk")
        es = [e["id"] for e in m.enrollments("B")]
        r = self.guests(c, es[0], {z: levels(3)})
        self.assertTrue(r.headers["Location"].endswith(f"/konuk?e={es[1]}"))  # onayla ve sonraki
        r = self.guests(c, es[0], {z: [3] * (L - 1)})  # onay başarısız: öğrenci değişmez
        self.assertEqual(r.status_code, 422)
        r = self.guests(c, es[-1], {z: levels(3)})
        self.assertTrue(r.headers["Location"].endswith("/konuk"))  # son öğrenciden sonra liste
        r = self.guests(c, es[1], {z: levels(3)}, act="confirm_final")
        self.assertTrue(r.headers["Location"].endswith(f"/final?e={es[1]}"))
        page = c.get(f"/studyo/{self.cid}/final?e={es[1]}").text
        for k in ("← Önceki öğrenci", "Taslak kaydet", "Onayla ve sonraki öğrenciye geç", "Öğrenci listesine dön",
                  f"2/{len(es)}", "Konuk jüri ekranı"):
            self.assertIn(k, page)
        r = self.lock(c, es[1], levels(3))
        self.assertTrue(r.headers["Location"].endswith(f"/final?e={es[2]}"))
        # Liste: numara araması ve durum süzgeci
        num = m.enrollments("B")[1]["number"]
        lst = c.get(f"/studyo/{self.cid}/final?q={num}").text
        self.assertEqual(lst.count(f"/studyo/{self.cid}/final?e="), 1)
        lst = c.get(f"/studyo/{self.cid}/final?durum=Tamamlandı").text
        self.assertIn(f"final?e={es[1]}\"", lst)
        self.assertNotIn(f"final?e={es[0]}\"", lst)


# ============================================================================ 5. gizlilik
class Privacy(Base):
    def test_independent_scores_never_reach_teacher_screens(self):
        m = self.m
        e = m.enrollments("B")[0]["id"]
        rv = m.reviews(e)
        raters = [rv["Dış 1"]["user_id"], rv["Dış 2"]["user_id"]]
        names = [m.d.execute("select name from users where id=?", (u,)).fetchone()[0] for u in raters]
        m.score(e, levels(3), [0, 1, 0, 1, 0, 1, 0], [1, 1, 1, 1, 1, 1, 1])
        m.d.execute("update reviews set note='GIZLI-BAGIMSIZ-GEREKCE' where enrollment_id=? and role like 'D%'", (e,))
        m.d.commit()
        c = m.client(self.cem)
        urls = ["/", f"/studyo/{self.cid}/vize", f"/studyo/{self.cid}/konuk", f"/studyo/{self.cid}/konuk?e={e}",
                f"/studyo/{self.cid}/final", f"/studyo/{self.cid}/final?e={e}", f"/studyo/{self.cid}/bagimsiz",
                f"/studyo/{self.cid}/sonuclar", f"/studyo/{self.cid}/dosyalar"]
        for url in urls:
            with self.subTest(url=url):
                html = c.get(url, follow_redirects=True).text
                self.assertNotIn("GIZLI-BAGIMSIZ-GEREKCE", html)
                for n in names:
                    self.assertNotIn(n, html)
                self.assertNotIn("Bağımsız jüri 1", html)
        # İndirmeler ve rapor sayfaları yürütücüye kapalı
        for url in (f"/studyo/{self.cid}/csv", f"/studyo/{self.cid}/miak.zip", f"/studyo/{self.cid}", "/ogrenci"):
            self.assertEqual(c.get(url).status_code, 403)
        # Taslak yanıtı yalnızca kayıt durumunu içerir
        rid = m.reviews(m.enrollments("B")[1]["id"])["Ekip"]["id"]
        j = self.draft(c, rid, {"k": {"0": "2"}}).get_json()
        self.assertEqual(set(j), {"ok", "ts"})
        # Başkasının bağımsız görevine ya da başka grubun görüşüne taslak yazılamaz
        self.assertEqual(self.draft(c, rv["Dış 1"]["id"], {"k": {"0": "2"}}).status_code, 403)
        ea = m.enrollments("A")[0]["id"]
        self.assertEqual(self.draft(c, m.reviews(ea)["Ekip"]["id"], {"k": {"0": "2"}}).status_code, 403)

    def test_independent_task_shows_only_own_opinion(self):
        m = self.m
        r = m.d.execute("select r.id, r.user_id, r.enrollment_id from reviews r join enrollments e on "
                        "e.id=r.enrollment_id where r.role='Dış 1' and e.course_id=? limit 1", (self.cid,)).fetchone()
        e = r["enrollment_id"]
        m.score(e, levels(4), None, [0, 0, 1, 1, 0, 0, 0])
        m.d.execute("update reviews set note='DIGER-GEREKCE' where enrollment_id=? and role='Dış 2'", (e,))
        m.d.commit()
        c = m.client(r["user_id"])
        page = c.get(f"/studyo/{self.cid}/bagimsiz?r={r['id']}").text
        self.assertEqual(page.count("data-score "), 1)  # tek öğrenci, tek puan sütunu
        self.assertNotIn("DIGER-GEREKCE", page)
        self.assertNotIn("100", page.split("<form")[1].split("</form>")[0])  # fiziksel jüri notu (100) yok
        st = m.d.execute("select s.name from students s join enrollments e on e.student_id=s.id where e.id=?", (e,)).fetchone()[0]
        own_group = jury.team_rows(m.d, m.course(), m.d.execute("select group_id from enrollments where id=?", (e,)).fetchone()[0], r["user_id"])
        if not own_group:
            self.assertNotIn(st, page)  # ad soyad yalnızca yetkili grupta


# ============================================================================ 2. tek form · demo Stüdyo III
class OneFormAtATime(unittest.TestCase):
    def test_studio_iii_demo_30_students_and_independent_tasks(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name)
        app = create_app(data, demo=True)
        demo_mod.seed(app.config["DB"], data)
        d = dbm.connect(app.config["DB"])
        self.addCleanup(d.close)
        uid = d.execute("select id from users where name='Hoca 1'").fetchone()[0]
        cid = d.execute("select id from courses where studio='III'").fetchone()[0]
        c = app.test_client()
        c.post("/giris", data={"csrf": tok(c.get("/giris").text), "uid": uid, "mode": "yurutucu"})
        team = jury.team_rows(d, d.execute("select * from courses where id=?", (cid,)).fetchone(),
                              dbm.teacher_group(d, cid, uid)["id"], uid)
        ext = jury.ext_rows(d, cid, uid)
        self.assertEqual(len(team) + d.execute("select count(*) from enrollments where group_id=? and absent=1",
                                               (dbm.teacher_group(d, cid, uid)["id"],)).fetchone()[0], 30)
        self.assertGreaterEqual(len(ext), 10)
        for url in (f"/studyo/{cid}/final", f"/studyo/{cid}/konuk", f"/studyo/{cid}/bagimsiz"):
            self.assertEqual(c.get(url).text.count("data-score "), 0)  # liste: form yok
        open_team = team[0]
        if open_team["locked_at"]:  # demo verisinde kilitliyse açık bir görev oluştur
            d.execute("update reviews set locked_at=null where id=?", (open_team["rid"],))
            d.commit()
        open_ext = ext[0]
        if open_ext["locked_at"]:
            d.execute("update reviews set locked_at=null where id=?", (open_ext["rid"],))
            d.commit()
        # ekip=1: bekleyen konuk kaydı olsa da doğrudan yürütücü formu (v0.10'da öntanımlı akış önce konuk formudur)
        for url in (f"/studyo/{cid}/final?e={open_team['eid']}&ekip=1", f"/studyo/{cid}/bagimsiz?r={open_ext['rid']}"):
            html = c.get(url).text
            self.assertEqual(html.count("data-score "), 1)  # aynı anda tek öğrencinin formu
            self.assertEqual(len(set(re.findall(r'name="k0" value="0"', html))), 1)
        ext = jury.ext_rows(d, cid, uid)
        html = c.get(f"/studyo/{cid}/bagimsiz").text
        self.assertIn(f"Bağımsız jüri · {sum(1 for x in ext if x['locked_at'])}/{len(ext)}", html)


# ============================================================================ 6. taslak güvenliği
class DraftSafety(Base):
    def test_draft_is_personal_on_the_same_device(self):
        """v0.5 denemesindeki hata: Hoca 1'in onaylanmamış seçimi aynı tarayıcıda Hoca 2'ye görünüyordu."""
        m = self.m
        e = m.enrollments("A")[0]["id"]
        rid = m.reviews(e)["Ekip"]["id"]
        device = m.app.test_client()  # aynı cihaz/tarayıcı: önce Ayşe, çıkış, sonra Burak
        device.post("/giris", data={"csrf": tok(device.get("/giris").text), "uid": self.ayse})
        self.assertEqual(self.draft(device, rid, {"k": {"0": "4", "1": "4"}, "note": "AYSE-TASLAK"}).get_json()["ok"], True)
        self.assertIn('name="k0" value="4" data-member', device.get(f"/studyo/{self.cid}/final?e={e}").text)
        device.post("/cikis", data={"csrf": tok(device.get("/parola").text)})
        device.post("/giris", data={"csrf": tok(device.get("/giris").text), "uid": self.burak})
        page = device.get(f"/studyo/{self.cid}/final?e={e}").text
        self.assertNotIn("AYSE-TASLAK", page)
        self.assertNotIn("checked", page.split("<form")[1])
        self.assertIn(f'data-uid="{self.burak}"', page)  # cihazdaki anahtar kullanıcıya göre ayrılır
        # Kaynak: tarayıcı anahtarı kullanıcı, stüdyo, görüş ve konuk içerir; eski ortak anahtarlar silinir
        js = (Path(__file__).resolve().parent.parent / "static" / "score.js").read_text(encoding="utf-8")
        self.assertIn("modulus:v2:u${uid}:c${cid}:r${rid}:g${gidOf(m)}", js)
        self.assertIn('!k.startsWith("modulus:v2:")', js)
        # Ayşe geri döndüğünde kaldığı yerden devam eder
        device.post("/cikis", data={"csrf": tok(device.get("/parola").text)})
        device.post("/giris", data={"csrf": tok(device.get("/giris").text), "uid": self.ayse})
        self.assertIn('value="AYSE-TASLAK"', device.get(f"/studyo/{self.cid}/final?e={e}").text)

    def test_locked_or_changed_record_is_not_overwritten_by_old_draft(self):
        m = self.m
        a, b = m.client(self.ayse), m.client(self.burak)
        e = m.enrollments("A")[0]["id"]
        rid = m.reviews(e)["Ekip"]["id"]
        z = self.invite(a, "Zeynep Konuk")
        # İki ortak yürütücü aynı konuk kaydını açtı (sürüm 0). Burak onaylar; Ayşe'nin eski ekranı ezemez.
        self.guests(b, e, {z: levels(4)})
        old = {"act": "confirm", f"g{z}_v": "0", **{f"g{z}_k{i}": "1" for i in range(L)}, f"g{z}_note": "eski"}
        r = self.post(a, f"/studyo/{self.cid}/konuk/{e}", old)
        self.assertEqual(r.status_code, 409)
        self.assertIn("başka bir yürütücü tarafından değiştirildi", r.text)
        self.assertEqual(json.loads(m.d.execute("select levels from guest_entries").fetchone()[0]), levels(4))
        self.assertEqual(self.draft(a, rid, {"k": {"0": "1"}}, gid=z, base="0").status_code, 409)  # eski sürüm
        self.assertEqual(self.draft(a, rid, {"k": {"0": "1"}}, gid=z, base="1").status_code, 200)
        # Final: konuk notu ekran açıldıktan sonra değiştiyse kilitlenmez
        seen = json.dumps({str(z): "1"})
        self.guests(b, e, {z: levels(3)})
        r = self.lock(a, e, levels(3), seen=seen)
        self.assertEqual(r.status_code, 409)
        self.assertIn("Konuk notları siz ekranı açtıktan sonra değişti", r.text)
        self.assertIsNone(m.reviews(e)["Ekip"]["locked_at"])
        # Burak kilitler; Ayşe'nin bekleyen (çevrimdışı) taslağı artık kabul edilmez
        self.lock(b, e, levels(2))
        self.assertIsNotNone(m.reviews(e)["Ekip"]["locked_at"])
        r = self.draft(a, rid, {"k": {"0": "4"}})
        self.assertEqual(r.status_code, 409)
        self.assertIn("kilitlendi", r.get_json()["msg"])
        self.assertIn("zaten kilitli", self.lock(a, e, levels(4), follow_redirects=True).text)
        self.assertEqual(m.reviews(e)["Ekip"]["score"], (50 + 75) / 2)
        self.assertIsNone(m.d.execute("select 1 from score_drafts where review_id=?", (rid,)).fetchone())

    def test_two_co_teachers_simultaneous_lock(self):
        m = self.m
        a, b = m.client(self.ayse), m.client(self.burak)
        e = m.enrollments("A")[1]["id"]
        ta, tb = tok(a.get(f"/studyo/{self.cid}/final?e={e}").text), tok(b.get(f"/studyo/{self.cid}/final?e={e}").text)
        rid = m.reviews(e)["Ekip"]["id"]
        a.post(f"/studyo/{self.cid}/puanla/{rid}", data={"csrf": ta, **{f"k{i}": "4" for i in range(L)}})
        r = b.post(f"/studyo/{self.cid}/puanla/{rid}", data={"csrf": tb, **{f"k{i}": "1" for i in range(L)}},
                   follow_redirects=True)
        self.assertIn("zaten kilitli", r.text)
        self.assertEqual(m.reviews(e)["Ekip"]["score"], 100.0)

    def test_draft_api_rules(self):
        m = self.m
        a = m.client(self.ayse)
        e = m.enrollments("A")[2]["id"]
        rid = m.reviews(e)["Ekip"]["id"]
        r = self.draft(a, rid, {"k": {"0": "9", "1": "3"}, "note": "x" * 900, "st": "katilmadi"})
        self.assertEqual(r.status_code, 200)
        dr = jury.drafts(m.d, self.ayse, rid)[0]["data"]
        self.assertEqual((dr["k"], len(dr["note"]), dr["st"]), ({"1": "3"}, 600, "katilmadi"))
        self.assertEqual(self.draft(a, rid, {}).status_code, 200)  # boş taslak silinir
        self.assertEqual(jury.drafts(m.d, self.ayse, rid), {})
        service.set_absent(m.d, m.course(), e, True, m.admin)
        m.d.commit()
        self.assertEqual(self.draft(a, rid, {"k": {"0": "1"}}).status_code, 409)
        m.d.execute("update courses set closed=1 where id=?", (self.cid,))
        m.d.commit()
        self.assertEqual(self.draft(a, rid, {"k": {"0": "1"}}).status_code, 409)


# ============================================================================ 7. eski dönemler ve geçiş
class Preservation(Base):
    def test_reopened_legacy_panel_keeps_guest_scores(self):
        """v0.5 öncesi kilitlenmiş fiziksel jüri: konuk kaydı (guest_entries) yok, döküm panel_scores'ta."""
        m, c = self.m, self.m.client(self.cem)
        z = self.invite(c, "Zeynep Konuk")
        y = self.invite(c, "Yeni Konuk")
        e = m.enrollments("B")[0]["id"]
        rid = m.reviews(e)["Ekip"]["id"]
        service.lock_panel(m.d, rid, CRIT, levels(2), {z: levels(4)}, "", self.cem)  # eski akış
        m.d.commit()
        before = m.reviews(e)["Ekip"]["score"]
        self.assertEqual(before, 75.0)
        page = c.get(f"/studyo/{self.cid}/final?e={e}").text
        self.assertIn("Fiziksel jüri notu (kilitli) · 2 üye", page)
        service.reopen_review(m.d, rid, "Yanlış ölçüt işaretlenmiş", m.admin)
        m.d.commit()
        ent = jury.entries(m.d, e)
        self.assertEqual((ent[z]["status"], json.loads(ent[z]["levels"])), ("puan", levels(4)))
        self.assertEqual(ent[y]["status"], "katilmadi")  # kilit anında puan vermemişti
        page = c.get(f"/studyo/{self.cid}/konuk?e={e}").text
        self.assertEqual(len(re.findall(rf'name="g{z}_k\d" value="4"[^>]* checked', page)), L)
        self.lock(c, e, levels(2))
        self.assertEqual(m.reviews(e)["Ekip"]["score"], 75.0)
        h = service.reopen_history(m.d, self.cid)[0]
        self.assertEqual((h["old_score"], h["new_score"]), (75.0, 75.0))

    def test_migration_from_earlier_v05_database(self):
        m = self.m
        e = m.enrollments("A")[0]["id"]
        m.score(e, levels(3), levels(2), levels(4))
        final = m.item(e)["final"]
        path = m.app.config["DB"]
        d = sqlite3.connect(path)
        d.executescript("drop table guest_entries; drop table score_drafts;"
                        "alter table enrollments drop column vize1_absent; alter table enrollments drop column vize2_absent;")
        d.commit()
        d.close()
        dbm.init(path)
        d = dbm.connect(path)
        self.addCleanup(d.close)
        cols = [r[1] for r in d.execute("pragma table_info(enrollments)")]
        self.assertIn("vize1_absent", cols)
        self.assertTrue(d.execute("select 1 from sqlite_master where name='score_drafts'").fetchone())
        c = d.execute("select * from courses where id=?", (self.cid,)).fetchone()
        it = next(x for x in service.course_results(d, c) if x["e"]["id"] == e)
        self.assertEqual(it["final"], final)

    def test_legacy_v1_period_unchanged(self):
        m = self.m
        cid, _ = service.create_course(m.d, term="2024 Güz", studio="II", crit=CRIT, pass_mark=50, diff_threshold=0,
                                       people="A;Eski Hoca <eski@mock.edu.tr>", students="2401;Eski Öğrenci;A",
                                       actor=m.admin, demo=True, calc="v1", distribute_now=False)
        m.d.commit()
        e = m.d.execute("select id from enrollments where course_id=?", (cid,)).fetchone()[0]
        uid = m.d.execute("select id from users where email='eski@mock.edu.tr'").fetchone()[0]
        c = m.client(uid)
        rid = m.reviews(e)["Ekip"]["id"]
        r = m.post(c, f"/studyo/{cid}/puanla/{rid}", {f"k{i}": "3" for i in range(L)}, page="/")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(m.reviews(e)["Ekip"]["score"], 75.0)
        self.assertEqual(m.d.execute("select calc from courses where id=?", (cid,)).fetchone()[0], "v1")
        self.assertIn("üç görüşün eşit ortalaması", c.get(f"/studyo/{cid}/sonuclar").text)


if __name__ == "__main__":
    unittest.main()
