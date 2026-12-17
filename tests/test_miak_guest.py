"""MiAK yeterlilik eşlemesi, konuk jüri, veritabanı geçişi. Mock veriler test_mock.py'deki Mock sınıfından gelir.

Çalıştırma:  python -m unittest discover tests -v
"""
import io
import json
import re
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mock import CRIT, L, Mock, levels, tok  # noqa: E402

from modulus import db as dbm  # noqa: E402
from modulus import miak, rules, service  # noqa: E402
from modulus.web import STUDIOS, create_app  # noqa: E402

# Bağlam→III.4, Konsept→I.4, İşlev→V.1, Mekân→I.4, Teknik→IV.2, Çevre→III.4, İfade→I.2
MAPPING = [["III.4"], ["I.4"], ["V.1"], ["I.4"], ["IV.2"], ["III.4"], ["I.2"]]


def map_course(m, mapping=MAPPING):
    crit = json.loads(m.course()["criteria"])
    crit["miak"] = mapping
    m.d.execute("update courses set criteria=? where id=?", (json.dumps(crit, ensure_ascii=False), m.cid))
    m.d.commit()


# ============================================================================ MiAK modülü
class MiakModule(unittest.TestCase):
    def test_outcome_catalogue(self):
        self.assertEqual(len(miak.OUTCOMES), 30)  # MiAK 2025, madde 2.4: 5 alanda 30 yeterlilik
        self.assertEqual(miak.OUTCOMES["I.4"]["name"], "Tasarlama")
        self.assertEqual(miak.OUTCOMES["IV.7"]["level"], miak.BECERI)
        self.assertEqual(miak.OUTCOMES["II.1"]["level"], miak.ANLAMA)
        self.assertEqual(miak.label("III.1"), "III.1 Sürdürülebilirlik")

    def test_validate_mapping(self):
        self.assertEqual(miak.validate_mapping([["i.4", "I.4", " "], "III.1, iv.7"], 3),
                         [["I.4"], ["III.1", "IV.7"], []])  # büyük/küçük harf, tekrar, metin, eksik ölçüt
        self.assertEqual(miak.validate_mapping(None, 2), [[], []])
        with self.assertRaises(ValueError):
            miak.validate_mapping([["VI.1"]], 1)
        # validate_criteria eşlemeyi korur ve doğrular
        self.assertEqual(rules.validate_criteria({**CRIT, "miak": MAPPING})["miak"], MAPPING)
        with self.assertRaises(ValueError):
            rules.validate_criteria({**CRIT, "miak": [["X.9"]]})

    def test_default_studio_mappings_respect_miak_limit(self):
        for key, p in STUDIOS.items():
            with self.subTest(studio=key):
                codes = miak.course_codes(p)
                self.assertTrue(1 <= len(codes) <= miak.MAX_PER_COURSE, codes)
                self.assertEqual(len(p["miak"]), len(p["labels"]))
                self.assertIsNone(miak.mapping_warning(p))

    def test_mapping_warning(self):
        self.assertIn("eşlenmedi", miak.mapping_warning({"miak": [[], []]}))
        six = {"miak": [["I.1"], ["I.2"], ["I.3"], ["I.4"], ["II.1"], ["II.2"]]}
        self.assertIn("en fazla 5", miak.mapping_warning(six))

    def test_roman_sort(self):
        self.assertEqual(sorted(["IV", "II", "VIII", "I", "V", "Özel"], key=miak._roman),
                         ["I", "II", "IV", "V", "VIII", "Özel"])


class MiakReport(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)
        map_course(self.m)

    def test_course_report_numbers(self):
        m = self.m
        enr = [e["id"] for e in m.enrollments()]
        # Öğrenci 1: her şey 3 → bütün yeterlilikler sağlanır
        m.score(enr[0], levels(3), levels(3), levels(3))
        # Öğrenci 2: Teknik (IV.2) ölçütünde 1, geri kalanı 3 → yalnız IV.2 sağlanmaz
        weak = [3, 3, 3, 3, 1, 3, 3]
        m.score(enr[1], weak, weak, weak)
        # Öğrenci 3: Bağlam 1, Çevre 2 → III.4 ortalaması 1.5 → sağlanmaz
        mix = [1, 3, 3, 3, 3, 2, 3]
        m.score(enr[2], mix, mix, mix)
        # Öğrenci 4: eksik görüş → rapora girmez; Öğrenci 5: devamsız → girmez
        m.score(enr[3], levels(0), None, None)
        m.score(enr[4], levels(0), levels(0), levels(0))
        m.d.execute("update enrollments set absent=1 where id=?", (enr[4],))
        m.d.commit()
        crit = json.loads(m.course()["criteria"])
        rep = miak.course_report(crit, m.results(), benchmark=60)
        self.assertEqual(list(rep), ["I.2", "I.4", "III.4", "IV.2", "V.1"])  # MiAK sırası
        self.assertEqual(rep["IV.2"], {"n": 3, "mean": round((3 + 1 + 3) / 3, 2), "pct": 66.7, "ok": True})
        self.assertEqual(rep["III.4"]["pct"], 66.7)
        self.assertEqual(rep["III.4"]["mean"], 2.5)  # (3 + 3 + (1+2)/2) / 3
        self.assertEqual(rep["I.4"], {"n": 3, "mean": 3.0, "pct": 100.0, "ok": True})
        self.assertFalse(miak.course_report(crit, m.results(), benchmark=80)["IV.2"]["ok"])

    def test_three_opinions_are_averaged(self):
        m = self.m
        e = m.enrollments()[0]["id"]
        m.score(e, levels(4), levels(1), levels(1))  # ortalama 2.0 → tam sınırda sağlanır
        crit = json.loads(m.course()["criteria"])
        self.assertEqual(miak.student_outcomes(crit, m.item(e))["I.4"], 2.0)
        self.assertEqual(miak.course_report(crit, m.results())["I.4"]["pct"], 100.0)

    def test_program_report_and_matrix(self):
        m = self.m
        for e in m.enrollments():
            m.score(e["id"], levels(2), levels(2), levels(2))
        cid2, _ = service.create_course(m.d, term="2028 Bahar", studio="IV", crit={**CRIT, "miak": [["I.1"]] * L},
                                        pass_mark=50, diff_threshold=0, people="A;Ayşe Kaya\nB;Cem Doğan\nC;Deniz Ekin",
                                        students="1;A\n2;B\n3;C", actor=m.admin, demo=True)
        m.d.commit()
        data = [(c, json.loads(c["criteria"]), service.course_results(m.d, c))
                for c in m.d.execute("select * from courses order by id")]
        rows = {r["code"]: r for r in miak.program_report(data)}
        self.assertEqual(len(rows), 30)
        self.assertEqual((rows["I.4"]["n"], rows["I.4"]["pct"], rows["I.4"]["studios"]), (16, 100.0, ["Stüdyo III"]))
        self.assertEqual((rows["I.1"]["n"], rows["I.1"]["studios"]), (0, ["Stüdyo IV"]))  # eşlenmiş ama not yok
        self.assertIsNone(rows["II.1"]["pct"])
        used, mrows = miak.matrix(data)
        self.assertEqual([n.split(" · ")[0] for n, _ in mrows], ["Stüdyo III", "Stüdyo IV"])
        self.assertEqual(used, ["I.1", "I.2", "I.4", "III.4", "IV.2", "V.1"])


# ============================================================================ veritabanı geçişi
class Migration(unittest.TestCase):
    def test_old_schema_users_table_is_rebuilt(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        path = Path(t.name) / "eski.db"
        d = sqlite3.connect(path)
        d.executescript("""
            create table users(id integer primary key, username text unique not null, name text not null,
              role text not null check(role in ('admin','teacher')), pw_hash text,
              version integer not null default 0, active integer not null default 1);
            create table courses(id integer primary key, term text not null, studio text not null,
              criteria text not null, pass_mark real not null default 50, diff_threshold real not null default 0,
              created_at text not null default current_timestamp, closed integer not null default 0,
              unique(term, studio));
            create table moderators(course_id integer not null references courses(id),
              user_id integer not null references users(id), primary key(course_id, user_id));
            insert into users(username,name,role,version) values('k','Koord','admin',3),('h','Hoca','teacher',0);
            insert into courses(term,studio,criteria) values('2024 Güz','II','{}');
            insert into moderators values(1,2);
        """)
        d.commit()
        d.close()
        dbm.init(path)
        d = dbm.connect(path)
        self.addCleanup(d.close)
        self.assertEqual([tuple(r) for r in d.execute("select id,username,role,version from users order by id")],
                         [(1, "k", "admin", 3), (2, "h", "teacher", 0)])
        d.execute("insert into users(username,name,role) values('konuk.x','X','guest')")  # artık izinli
        with self.assertRaises(sqlite3.IntegrityError):
            d.execute("insert into users(username,name,role) values('y','Y','root')")
        self.assertEqual(d.execute("select user_id from moderators").fetchone()[0], 2)  # ilişkiler korunur
        self.assertEqual(d.execute("pragma foreign_key_check").fetchall(), [])
        self.assertIn("vize_weight", [r[1] for r in d.execute("pragma table_info(courses)")])
        dbm.init(path)  # ikinci kez çalışmak zararsız


# ============================================================================ fiziksel jüri (yürütücü + konuk jüri)
class PhysicalJury(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self, demo=True)
        self.cem = self.m.uid("Cem Doğan")  # Grup B
        self.teacher = self.m.client(self.cem)
        self.page = f"/studyo/{self.m.cid}/puanla"

    def invite(self, c=None, name="Zeynep Konuk", inst="Serbest mimar"):
        return self.m.post(c or self.teacher, f"/studyo/{self.m.cid}/konuk-davet",
                           {"act": "add", "name": name, "institution": inst}, page=self.page, follow_redirects=True)

    def gid(self, name="Zeynep Konuk"):
        return self.m.d.execute("select id from jury_guests where name=?", (name,)).fetchone()[0]

    def submit(self, eid, own, guests=None, c=None, **extra):
        data = {f"k{i}": str(v) for i, v in enumerate(own or [])}
        for gid, lv in (guests or {}).items():
            data.update({f"g{gid}_k{i}": str(v) for i, v in enumerate(lv) if v is not None})
        rid = self.m.reviews(eid)["Ekip"]["id"]
        return self.m.post(c or self.teacher, f"/studyo/{self.m.cid}/puanla/{rid}", {**data, **extra},
                           page=self.page, follow_redirects=True)

    def test_panel_mean_is_physical_jury_score(self):
        m = self.m
        self.assertIn("Konuk jüri üyesi eklendi", self.invite().text)
        z = self.gid()
        e1, e2 = [e["id"] for e in m.enrollments("B")[:2]]
        # Yürütücü 50, Zeynep 100 → fiziksel jüri notu 75
        self.assertIn("Fiziksel jüri notu kilitlendi: 75 puan", self.submit(e1, levels(2), {z: levels(4)}).text)
        rv = m.reviews(e1)["Ekip"]
        self.assertEqual((rv["score"], json.loads(rv["levels"])), (75.0, [3.0] * L))
        rows = m.d.execute("select guest_id, score from panel_scores where enrollment_id=? order by guest_id", (e1,))
        self.assertEqual([tuple(r) for r in rows], [(0, 50.0), (z, 100.0)])
        # Konuk sayısı sınırsız: ikinci konuk sonradan eklenir, sonraki öğrencide üç üyenin ortalaması alınır
        self.invite(name="Ali Akademisyen", inst="Doç. Dr.")
        a = self.gid("Ali Akademisyen")
        self.assertIn("Ali Akademisyen", self.teacher.get(self.page).text)
        self.submit(e2, levels(1), {z: levels(3), a: levels(4)}, note="Kritik ölçütler zayıf")
        self.assertEqual(m.reviews(e2)["Ekip"]["score"], round((25 + 75 + 100) / 3, 1))
        # Final: fiziksel jüri + iki dış görüşün ortalaması
        m.score(e1, None, levels(3), levels(3))
        self.assertEqual(m.item(e1)["final"], 75.0)
        self.assertEqual([p["name"] for p in m.item(e1)["panel"]], ["Yürütücü", "Zeynep Konuk"])
        # Kilitli not tekrar girilemez
        self.assertIn("zaten kilitli", self.submit(e1, levels(4)).text)

    def test_guest_left_blank_is_not_counted_and_partial_row_rejected(self):
        m = self.m
        self.invite()
        z = self.gid()
        e = m.enrollments("B")[0]["id"]
        partial = [3] * (L - 1) + [None]
        self.assertIn("Zeynep Konuk için bütün ölçütleri", self.submit(e, levels(3), {z: partial}).text)
        self.assertIsNone(m.reviews(e)["Ekip"]["locked_at"])
        self.assertIn("Bütün ölçütleri işaretleyin", self.submit(e, [3] * (L - 1), {z: levels(3)}).text)
        self.submit(e, levels(3))  # konuk bu projeye not vermedi: yalnız yürütücü
        self.assertEqual(m.reviews(e)["Ekip"]["score"], 75.0)
        self.assertEqual(m.d.execute("select count(*) from panel_scores where guest_id=?", (z,)).fetchone()[0], 0)

    def test_note_required_when_any_member_gives_critical_low(self):
        m = self.m
        self.invite()
        z = self.gid()
        e = m.enrollments("B")[0]["id"]
        low = levels(3)
        low[CRIT["critical"][0]] = 1
        self.assertIn("Kritik bir ölçütte 0 veya 1 verildi", self.submit(e, levels(3), {z: low}).text)
        self.assertIsNone(m.reviews(e)["Ekip"]["locked_at"])
        self.submit(e, levels(3), {z: low}, note="Konuk: işlev yetersiz")
        self.assertEqual(m.reviews(e)["Ekip"]["note"], "Konuk: işlev yetersiz")

    def test_guests_belong_to_inviting_group_only(self):
        m = self.m
        self.invite()
        z = self.gid()
        b = m.d.execute("select id from groups where course_id=? and code='B'", (m.cid,)).fetchone()[0]
        row = m.d.execute("select * from jury_guests where id=?", (z,)).fetchone()
        self.assertEqual((row["group_id"], row["invited_by"], row["institution"]), (b, self.cem, "Serbest mimar"))
        self.assertIsNone(m.d.execute("select 1 from users where name='Zeynep Konuk'").fetchone())  # hesap açılmaz
        self.assertIn("zaten var", self.invite().text)
        self.assertIn("adını ve soyadını", self.invite(name=" ").text)
        for uid in (m.mod, m.outsider):  # grubu olmayan hoca konuk ekleyemez
            self.assertEqual(self.invite(c=m.client(uid)).status_code, 403)
        deniz = m.client(m.uid("Deniz Ekin"))
        r = m.post(deniz, f"/studyo/{m.cid}/konuk-davet", {"act": "toggle", "guest_id": z}, page=self.page)
        self.assertEqual(r.status_code, 404)
        self.assertNotIn("Zeynep Konuk", deniz.get(self.page).text)
        # Başka grubun hocası bu konuğun notunu kendi öğrencisine giremez: alan yok sayılır
        ec = m.enrollments("C")[0]["id"]
        self.submit(ec, levels(2), {z: levels(4)}, c=deniz)
        self.assertEqual(m.reviews(ec)["Ekip"]["score"], 50.0)
        self.assertEqual(m.d.execute("select count(*) from panel_scores where enrollment_id=?", (ec,)).fetchone()[0], 1)

    def test_toggle_and_closed_course(self):
        m = self.m
        self.invite()
        z = self.gid()
        e1, e2 = [e["id"] for e in m.enrollments("B")[:2]]
        self.submit(e1, levels(2), {z: levels(4)})
        m.post(self.teacher, f"/studyo/{m.cid}/konuk-davet", {"act": "toggle", "guest_id": z}, page=self.page)
        page = self.teacher.get(self.page).text
        self.assertIn("listeden çıkarıldı", page)
        self.assertNotIn(f'name="g{z}_k0"', page)
        self.submit(e2, levels(2), {z: levels(4)})  # pasif konuk sayılmaz
        self.assertEqual(m.reviews(e2)["Ekip"]["score"], 50.0)
        self.assertEqual(m.reviews(e1)["Ekip"]["score"], 75.0)  # önceki notu geçerli
        m.d.execute("update courses set closed=1 where id=?", (m.cid,))
        m.d.commit()
        self.assertIn("kapatıldı", self.invite(name="Geç Konuk").text)
        self.assertIsNone(m.d.execute("select 1 from jury_guests where name='Geç Konuk'").fetchone())

    def test_reports_show_panel_breakdown(self):
        m, cid = self.m, self.m.cid
        self.invite()
        z = self.gid()
        eb = m.enrollments("B")[0]["id"]
        self.submit(eb, levels(2), {z: levels(4)})
        m.score(eb, None, levels(3), levels(3))
        res = m.results()
        counts = service.level_counts(res, L)
        self.assertEqual(counts[0], [0, 0, 1, 2, 1])  # fiziksel jüride her üye ayrı sayılır
        rep = service.guest_report(m.d, m.course(), res)
        self.assertEqual((rep[0]["g"]["n_scores"], rep[0]["g"]["avg_score"], rep[0]["diff"]), (1, 100.0, 50.0))
        admin = m.client(m.admin)
        self.assertIn("2 üye", admin.get(f"/studyo/{cid}").text)
        self.assertIn("Zeynep Konuk 100", self.teacher.get(self.page).text)
        rows = admin.get(f"/studyo/{cid}/csv").data.decode("utf-8-sig").splitlines()
        self.assertEqual(rows[1].split(";")[7], "Fiziksel jüri")
        self.assertEqual(rows[1].split(";")[11], "Hakem")
        self.assertTrue(rows[1].endswith("Fiziksel jüri dökümü"))
        self.assertTrue(any(r.endswith("Yürütücü: 50 | Zeynep Konuk: 100") for r in rows))
        self.assertIn("İşlev;20;Evet;0;0;1;2;1", rows)
        z_ = zipfile.ZipFile(io.BytesIO(admin.get(f"/studyo/{cid}/miak.zip").data))
        kj = z_.read("Konuk_juri.csv").decode("utf-8-sig").splitlines()
        self.assertEqual(kj[1], "Zeynep Konuk;Serbest mimar;B;Cem Doğan;1;100.0;50.0")
        summary = z_.read("Ders_dosyasi_ozeti.txt").decode()
        self.assertIn("konuk jüri: Zeynep Konuk (Serbest mimar)", summary)
        self.assertIn("aritmetik ortalamasıdır", summary)
        mat = z_.read("Olcut_duzey_matrisi.csv").decode("utf-8-sig").splitlines()
        self.assertIn("Bağlam;10;Hayır;0;0;1;2;1", mat)

    def test_old_guest_accounts_are_disabled(self):
        m = self.m
        m.d.execute("insert into users(username,name,role) values('konuk.eski','Eski Konuk','guest')")
        m.d.commit()
        dbm.init(m.app.config["DB"])
        self.assertEqual(m.d.execute("select active from users where username='konuk.eski'").fetchone()[0], 0)


# ============================================================================ sistem yöneticisi ve koordinatörler
class Coordinators(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self, demo=True)
        self.admin = self.m.client(self.m.admin)
        self.deniz = self.m.uid("Deniz Ekin")  # Grup C hocası, Dış görüşleri var
        self.set_coord(III=str(self.deniz))
        self.c = self.m.client(self.deniz)

    def set_coord(self, **studios):
        data = {f"u_{k}": v for k, v in studios.items() if not k.startswith("new_")}
        data.update({k: v for k, v in studios.items() if k.startswith("new_")})
        return self.m.post(self.admin, "/koordinatorler", data, page="/koordinatorler", follow_redirects=True)

    def unlock_own(self):
        for r in self.m.d.execute("select r.id from reviews r join enrollments e on e.id=r.enrollment_id "
                                  "where r.user_id=? and r.role in ('Dış 1','Dış 2')", (self.deniz,)).fetchall():
            self.m.lock(r["id"], levels(3))

    def test_admin_page_lists_eight_studios(self):
        page = self.admin.get("/koordinatorler").text
        for s in ("I", "II", "III", "IV", "V", "VI", "VII", "VIII"):
            self.assertIn(f"<b>Stüdyo {s}</b>", page)
        self.assertEqual(service.coordinators(self.m.d)["III"]["id"], self.deniz)
        self.set_coord(III=str(self.deniz), new_IV="Yeni Koordinatör")
        iv = service.coordinators(self.m.d)["IV"]
        self.assertEqual((iv["name"], iv["role"]), ("Yeni Koordinatör", "teacher"))
        self.set_coord(IV="")  # III boş gönderilince atama kalkar
        self.assertEqual(set(service.coordinators(self.m.d)), set())
        self.assertEqual(self.c.get("/koordinatorler").status_code, 403)

    def test_coordinator_manages_only_own_studio(self):
        m = self.m
        other, _ = service.create_course(m.d, term="2027 Güz", studio="IV", crit=CRIT, pass_mark=50,
                                         diff_threshold=0, people=PEOPLE_IV, students=STUDENTS_IV, actor=m.admin,
                                         demo=True, seed=1)
        m.d.commit()
        self.unlock_own()
        self.assertEqual(self.c.get(f"/studyo/{m.cid}").status_code, 200)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/csv").status_code, 200)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/miak.zip").status_code, 200)
        self.assertIn("Koordinatörü olduğum stüdyolar", self.c.get("/").text)
        for url in (f"/studyo/{other}", f"/studyo/{other}/csv", f"/studyo/{other}/miak.zip",
                    "/hesaplar", "/yedek", "/kayitlar", "/miak", "/miak.csv", "/koordinatorler"):
            self.assertEqual(self.c.get(url).status_code, 403, url)
        # Ayar değiştirebilir, kapatabilir; kapanmış dönemi yalnızca sistem yöneticisi açar
        act = lambda c, data: m.post(c, f"/studyo/{m.cid}/islem", data, page=f"/studyo/{m.cid}")
        self.assertEqual(act(self.c, {"act": "close"}).status_code, 302)
        self.assertEqual(act(self.c, {"act": "reopen"}).status_code, 403)
        self.assertEqual(act(self.admin, {"act": "reopen"}).status_code, 302)
        # Yeni dönem yalnızca kendi stüdyosu için
        form = {"term": "2028 Bahar", "pass_mark": "50", "n": str(L), "topic": "T",
                "people": "A;X Hoca\nB;Y Hoca\nC;Z Hoca", "students": "1;A\n2;B\n3;C",
                **{f"label{i}": lab for i, lab in enumerate(CRIT["labels"])},
                **{f"w{i}": str(w) for i, w in enumerate(CRIT["weights"])}}
        self.assertEqual(m.post(self.c, "/yeni", {**form, "studio": "IV"}, page="/yeni").status_code, 403)
        m.post(self.c, "/yeni", {**form, "studio": "III"}, page="/yeni")
        self.assertIsNotNone(m.d.execute("select 1 from courses where term='2028 Bahar' and studio='III'").fetchone())
        # Öğrenci geçmişi: yalnızca yönettiği stüdyolar
        no = m.enrollments(cid=other)[0]["number"]
        self.assertNotIn("Stüdyo IV", self.c.get(f"/ogrenci?no={no}").text)
        # Koordinatör olmayan hoca yönetim sayfalarına giremez
        outsider = m.client(m.outsider)
        for url in (f"/studyo/{m.cid}", "/ogrenci", "/yeni"):
            self.assertEqual(outsider.get(url).status_code, 403, url)

    def test_blind_guard_until_own_reviews_locked(self):
        m = self.m
        e = m.enrollments("A")[0]["id"]
        m.score(e, levels(1), None, None)
        page = self.c.get(f"/studyo/{m.cid}").text
        self.assertIn("bağımsız görüş henüz kilitlenmedi", page)
        self.assertIn("gizli", page)
        self.assertNotIn("Excel için indir", page)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/csv").status_code, 302)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/miak.zip").status_code, 302)
        self.unlock_own()
        page = self.c.get(f"/studyo/{m.cid}").text
        self.assertNotIn("bağımsız görüş henüz kilitlenmedi", page)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/csv").status_code, 200)
        # Koordinatör hâlâ kendi grubunu puanlayabilir
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/puanla").status_code, 200)

    def test_coordinator_cannot_be_hakem_in_own_studio(self):
        m = self.m
        r = m.post(self.admin, f"/studyo/{m.cid}/islem", {"act": "mod_add", "user_id": self.deniz},
                   page=f"/studyo/{m.cid}", follow_redirects=True)
        self.assertIn("kendi stüdyosunda hakem olamaz", r.text)
        self.assertIsNone(m.d.execute("select 1 from moderators where user_id=?", (self.deniz,)).fetchone())
        # Önce hakem yapılıp sonra koordinatör atanırsa da hakem görevi gelmez
        m.d.execute("delete from studio_coordinators")
        m.d.execute("insert into moderators values(?,?)", (m.cid, self.deniz))
        m.d.execute("insert into studio_coordinators values('III', ?)", (self.deniz,))
        m.d.commit()
        e = m.enrollments("A")[0]["id"]
        m.score(e, levels(4), levels(1), levels(1))
        self.assertNotIn(self.deniz, service.eligible_moderators(m.d, m.cid, m.item(e)))

    def test_login_labels_and_first_setup(self):
        page = self.m.app.test_client().get("/giris").text
        self.assertIn("(sistem yöneticisi)", page)
        self.assertIn("(koordinatör: Stüdyo III)", page)
        self.assertIn("Koordinatörler", self.admin.get("/").text)
        self.assertNotIn('href="/koordinatorler"', self.c.get("/").text)


PEOPLE_IV = "A;Dört A\nB;Dört B\nC;Dört C"
STUDENTS_IV = "240001;Mock Öğrenci 1;A\n259001;Dörtlü Öğrenci;B\n259002;Dörtlü İki;C"
# ============================================================================ koordinatör ekranları
class MiakWeb(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)
        self.admin = self.m.client(self.m.admin)

    def act(self, data):
        return self.m.post(self.admin, f"/studyo/{self.m.cid}/islem", data, page=f"/studyo/{self.m.cid}",
                           follow_redirects=True)

    def test_mapping_editable_after_scoring_and_closing(self):
        m = self.m
        self.assertIn("henüz MiAK yeterliliklerine eşlenmedi", self.admin.get(f"/studyo/{m.cid}").text)
        m.score(m.enrollments()[0]["id"], levels(3), levels(3), levels(3))
        m.d.execute("update courses set closed=1 where id=?", (m.cid,))
        m.d.commit()
        form = {"act": "miak_map", **{f"miak{i}": codes for i, codes in enumerate(MAPPING)}}
        self.assertIn("eşlemesi kaydedildi", self.act(form).text)
        self.assertEqual(json.loads(m.course()["criteria"])["miak"], MAPPING)
        self.assertIn("adlı MiAK yeterliliği yok", self.act({"act": "miak_map", "miak0": "Z.1"}).text)
        too_many = {"act": "miak_map", **{f"miak{i}": [c] for i, c in enumerate(["I.1", "I.2", "I.3", "I.4", "II.1", "II.2"])}}
        self.assertIn("en fazla 5", self.act(too_many).text)
        page = self.admin.get(f"/studyo/{m.cid}").text
        self.assertIn("I.1</b> Eleştirel Düşünme", page)

    def test_criteria_edit_keeps_mapping(self):
        m = self.m
        map_course(m)
        form = {"act": "criteria", "topic": "Yeni", **{f"label{i}": f"Ö{i}" for i in range(L)},
                **{f"w{i}": str(w) for i, w in enumerate(CRIT["weights"])}}
        self.assertIn("Ölçütler kaydedildi", self.act(form).text)
        self.assertEqual(json.loads(m.course()["criteria"])["miak"], MAPPING)

    def test_new_course_gets_template_mapping(self):
        m = self.m
        p = STUDIOS["IV"]
        form = {"term": "2030 Güz", "studio": "IV", "pass_mark": "50", "n": str(L), "topic": p["topic"],
                "people": "A;X Hoca\nB;Y Hoca\nC;Z Hoca", "students": "1;A\n2;B\n3;C",
                **{f"label{i}": lab for i, lab in enumerate(p["labels"])},
                **{f"w{i}": str(w) for i, w in enumerate(p["weights"])}}
        m.post(self.admin, "/yeni", form, page="/yeni")
        c = m.d.execute("select criteria from courses where term='2030 Güz'").fetchone()[0]
        self.assertEqual(json.loads(c)["miak"], p["miak"])
        form.update(term="2031 Güz", label0="Değiştirilmiş")  # şablon değiştiyse eşleme boş gelir
        m.post(self.admin, "/yeni", form, page="/yeni")
        c = m.d.execute("select criteria from courses where term='2031 Güz'").fetchone()[0]
        self.assertEqual(json.loads(c)["miak"], [[]] * L)

    def test_program_report_page_and_csv(self):
        m = self.m
        map_course(m)
        for e in m.enrollments():
            m.score(e["id"], levels(2), levels(2), levels(1))  # ort. 1.67 → hiçbiri sağlamaz
        r = self.admin.get("/miak")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Tasarlama", r.text)
        self.assertIn("%0.0", r.text)
        self.assertIn("Ders–yeterlilik matrisi", r.text)
        self.assertIn("1–100", m.post(self.admin, "/miak", {"benchmark": "150"}, page="/miak", follow_redirects=True).text)
        m.post(self.admin, "/miak", {"benchmark": "70"}, page="/miak")
        self.assertEqual(m.d.execute("select value from meta where key='miak_benchmark'").fetchone()[0], "70.0")
        csv_text = self.admin.get("/miak.csv?donem=2027 Güz").data.decode("utf-8-sig")
        self.assertIn("%70'i düzey 2", csv_text)
        self.assertIn("I.4;Mimarlık - Tasarım / Yaratıcı Düşünme;Tasarlama;Beceri;Stüdyo III;16;1.67;0.0;altında",
                      csv_text)
        self.assertIn("Stüdyo III · Mock konut;X;X;X;X;X", csv_text)
        self.assertEqual(self.m.client(self.m.uid("Cem Doğan")).get("/miak").status_code, 403)

    def test_downloads_work_with_turkish_term_names(self):
        """Önceden '2025–2026 Bahar' gibi dönem adları gerçek sunucuda (waitress) 500 hatası veriyordu."""
        m = self.m
        m.d.execute("update courses set term='2025–2026 Bahar Şubesi' where id=?", (m.cid,))
        m.d.commit()
        for url in (f"/studyo/{m.cid}/csv", "/miak.csv?donem=2025–2026 Bahar Şubesi"):
            r = self.admin.get(url)
            self.assertEqual(r.status_code, 200)
            r.headers["Content-Disposition"].encode("latin-1")  # waitress başlıkları latin-1 ile yazar
        self.admin.get(f"/studyo/{m.cid}/miak.zip").headers["Content-Disposition"].encode("latin-1")


if __name__ == "__main__":
    unittest.main()
