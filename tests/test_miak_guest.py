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
from test_mock import CRIT, L, P, Mock, levels, tok  # noqa: E402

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
        self.assertEqual(m.item(e)["status"], "Hakemde")
        self.assertEqual(miak.student_outcomes(crit, m.item(e)), {})
        self.assertEqual(miak.course_report(crit, m.results())["I.4"]["n"], 0)
        m.d.execute("insert into decisions(enrollment_id,user_id,final,reason) values(?,?,65,'Test')", (e, m.mod))
        m.d.commit()
        self.assertEqual(miak.student_outcomes(crit, m.item(e))["I.4"], 2.0)
        self.assertEqual(miak.course_report(crit, m.results())["I.4"]["pct"], 100.0)

    def test_program_report_and_matrix(self):
        m = self.m
        for e in m.enrollments():
            m.score(e["id"], levels(2), levels(2), levels(2))
        cid2, _ = service.create_course(m.d, term="2028 Bahar", studio="IV", crit={**CRIT, "miak": [["I.1"]] * L},
                                        pass_mark=50, diff_threshold=0, people=f"A;{P['Ayşe Kaya']}\nB;{P['Cem Doğan']}\nC;{P['Deniz Ekin']}",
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
    """v0.5: konuk notları Konuk jüri ekranında öğrenci bazında onaylanır; Final ekranında yürütücü onayıyla
    yürütücü ve konuk notları birlikte kilitlenir. Her etkin konuk ya puan alır ya "Bu projeye katılmadı" olur."""
    def setUp(self):
        self.m = Mock(self, demo=True)
        self.cem = self.m.uid("Cem Doğan")  # Grup B
        self.teacher = self.m.client(self.cem)
        self.page = f"/studyo/{self.m.cid}/konuk"

    def invite(self, c=None, name="Zeynep Konuk", inst="Serbest mimar"):
        return self.m.post(c or self.teacher, f"/studyo/{self.m.cid}/konuk-davet",
                           {"act": "add", "name": name, "institution": inst}, page="/", follow_redirects=True)

    def gid(self, name="Zeynep Konuk"):
        return self.m.d.execute("select id from jury_guests where name=?", (name,)).fetchone()[0]

    def version(self, eid, gid):
        r = self.m.d.execute("select version from guest_entries where enrollment_id=? and guest_id=?", (eid, gid)).fetchone()
        return str(r[0]) if r else "0"

    def guest_form(self, eid, guests, absent_rest=True, notes=None, c=None):
        """Konuk jüri ekranında "Onayla". guests: {konuk: düzeyler | 'katilmadi'}; diğer etkin konuklar katılmadı."""
        m = self.m
        grp = m.d.execute("select group_id from enrollments where id=?", (eid,)).fetchone()[0]
        data = {"act": "confirm"}
        active = [r[0] for r in m.d.execute("select id from jury_guests where group_id=? and active=1", (grp,))]
        for gid in set(active) | set(guests):
            data[f"g{gid}_v"] = self.version(eid, gid)
            lv = guests.get(gid, "katilmadi" if absent_rest else None)
            if lv == "katilmadi":
                data[f"g{gid}_st"] = "katilmadi"
            elif lv:
                data.update({f"g{gid}_k{i}": str(v) for i, v in enumerate(lv) if v is not None})
            if notes and gid in notes:
                data[f"g{gid}_note"] = notes[gid]
        return m.post(c or self.teacher, f"/studyo/{m.cid}/konuk/{eid}", data, page="/", follow_redirects=True)

    def lock(self, eid, own, c=None, **extra):
        rid = self.m.reviews(eid)["Ekip"]["id"]
        data = {f"k{i}": str(v) for i, v in enumerate(own or []) if v is not None}
        return self.m.post(c or self.teacher, f"/studyo/{self.m.cid}/puanla/{rid}", {**data, **extra},
                           page="/", follow_redirects=True)

    def submit(self, eid, own, guests=None, c=None, notes=None, **extra):
        if guests is not None:
            self.guest_form(eid, guests, notes=notes, c=c)
        return self.lock(eid, own, c=c, **extra)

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
        self.assertIn("Ali Akademisyen", self.teacher.get(f"{self.page}?e={e2}").text)
        self.submit(e2, levels(1), {z: levels(3), a: levels(4)}, note="Kritik ölçütler zayıf")
        # v0.5: yürütücü ekip ve her konuk eşit ağırlıklı: (25 + 75 + 100) / 3; ara yuvarlama yapılmaz
        self.assertAlmostEqual(m.reviews(e2)["Ekip"]["score"], (25 + 75 + 100) / 3)
        self.assertEqual(json.loads(m.reviews(e2)["Ekip"]["levels"]), [(1 + 3 + 4) / 3] * L)
        # Final: fiziksel jüri + iki dış görüşün ortalaması
        m.score(e1, None, levels(3), levels(3))
        self.assertEqual(m.item(e1)["final"], 75.0)
        self.assertEqual([p["name"] for p in m.item(e1)["panel"]], ["Yürütücü", "Zeynep Konuk"])
        # Kilitli not tekrar girilemez; konuk kaydı da değiştirilemez
        self.assertIn("zaten kilitli", self.lock(e1, levels(4)).text)
        self.assertIn("kilitli", self.guest_form(e1, {z: levels(0)}).text)
        self.assertEqual(m.d.execute("select score from panel_scores where enrollment_id=? and guest_id=?", (e1, z)).fetchone()[0], 100.0)

    def test_guest_not_participating_partial_and_missing(self):
        m = self.m
        self.invite()
        z = self.gid()
        e = m.enrollments("B")[0]["id"]
        partial = [3] * (L - 1) + [None]
        r = self.guest_form(e, {z: partial})
        self.assertIn("Zeynep Konuk: eksik ölçüt", r.text)
        self.assertEqual(r.history[0].status_code if r.history else 422, 422)
        self.assertEqual(len(re.findall(rf'name="g{z}_k\d" value="3"[^>]* checked', r.text)), L - 1)  # seçimler korundu
        self.assertIsNone(m.d.execute("select 1 from guest_entries").fetchone())
        # Konuk kaydı yokken fiziksel jüri kilitlenmez; bekleyen konuk adıyla belirtilir
        r = self.lock(e, levels(3))
        self.assertIn("Konuk kaydı bekleniyor: Zeynep Konuk", r.text)
        self.assertIsNone(m.reviews(e)["Ekip"]["locked_at"])
        self.assertIn("Yürütücü ekip notu: eksik ölçüt", self.lock(e, [3] * (L - 1)).text)
        self.guest_form(e, {z: "katilmadi"})  # bu projeye katılmadı: ortalamaya girmez
        self.lock(e, levels(3))
        self.assertEqual(m.reviews(e)["Ekip"]["score"], 75.0)
        self.assertEqual(m.d.execute("select count(*) from panel_scores where guest_id=?", (z,)).fetchone()[0], 0)

    def test_note_required_when_any_member_gives_critical_low(self):
        m = self.m
        self.invite()
        z = self.gid()
        e = m.enrollments("B")[0]["id"]
        low = levels(3)
        low[CRIT["critical"][0]] = 1
        self.assertIn("kısa gerekçe yazın", self.guest_form(e, {z: low}).text)
        self.assertIsNone(m.d.execute("select 1 from guest_entries").fetchone())
        self.guest_form(e, {z: low}, notes={z: "işlev yetersiz"})
        self.assertIn("gerekçe", self.lock(e, low).text)  # yürütücünün kendi kritik düşük notu da gerekçe ister
        self.assertIsNone(m.reviews(e)["Ekip"]["locked_at"])
        self.lock(e, levels(3), note="Ekip: genel olarak iyi")
        self.assertEqual(m.reviews(e)["Ekip"]["note"], "Ekip: genel olarak iyi | Konuk Zeynep Konuk: işlev yetersiz")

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
        r = m.post(deniz, f"/studyo/{m.cid}/konuk-davet", {"act": "toggle", "guest_id": z}, page="/")
        self.assertEqual(r.status_code, 404)
        self.assertNotIn("Zeynep Konuk", deniz.get(self.page).text)
        # Başka grubun hocası bu konuğun notunu kendi öğrencisine giremez: alan yok sayılır
        ec = m.enrollments("C")[0]["id"]
        self.submit(ec, levels(2), {z: levels(4)}, c=deniz)
        self.assertEqual(m.reviews(ec)["Ekip"]["score"], 50.0)
        self.assertEqual(m.d.execute("select count(*) from panel_scores where enrollment_id=?", (ec,)).fetchone()[0], 1)
        self.assertEqual(deniz.get(f"{self.page}?e={m.enrollments('B')[0]['id']}").status_code, 404)

    def test_toggle_and_closed_course(self):
        m = self.m
        self.invite()
        z = self.gid()
        e1, e2 = [e["id"] for e in m.enrollments("B")[:2]]
        self.submit(e1, levels(2), {z: levels(4)})
        m.post(self.teacher, f"/studyo/{m.cid}/konuk-davet", {"act": "toggle", "guest_id": z}, page="/")
        self.assertIn("listeden çıkarıldı", self.teacher.get(self.page).text)
        self.assertNotIn(f'name="g{z}_k0"', self.teacher.get(f"{self.page}?e={e2}").text)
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
        self.assertIn("2 üye", admin.get(f"/studyo/{cid}?sekme=degerlendirme").text)
        self.assertIn("Zeynep Konuk 100", self.teacher.get(f"/studyo/{cid}/sonuclar").text)
        rows = admin.get(f"/studyo/{cid}/csv").data.decode("utf-8-sig").splitlines()
        self.assertEqual(rows[1].split(";")[7], "Fiziksel jüri")
        self.assertEqual(rows[1].split(";")[11], "Hakem kör görüşü")
        self.assertTrue(rows[1].endswith("Fiziksel jüri dökümü"))
        self.assertTrue(any(r.endswith("Yürütücü: 50 | Zeynep Konuk: 100") for r in rows))
        self.assertIn("İşlev;20;Evet;0;0;1;2;1", rows)
        z_ = zipfile.ZipFile(io.BytesIO(admin.get(f"/studyo/{cid}/miak.zip").data))
        kj = z_.read("Konuk_juri.csv").decode("utf-8-sig").splitlines()
        self.assertEqual(kj[1], "Zeynep Konuk;Serbest mimar;B;Cem Doğan;1;100.0;50.0")
        summary = z_.read("Ders_dosyasi_ozeti.txt").decode()
        self.assertIn("konuk jüri: Zeynep Konuk (Serbest mimar)", summary)
        self.assertIn("eşit aritmetik ortalaması", summary)  # v0.5: fiziksel jüri = ekip + konuklar, eşit
        self.assertIn("STÜDYONUN ASGARİ YETERLİLİĞİ", summary)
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
        self.set_coord(III=str(self.deniz), new_IV="Yeni Koordinatör <yeni.koord@mock.edu.tr>")
        iv = service.coordinators(self.m.d)["IV"]
        self.assertEqual((iv["name"], iv["role"]), ("Yeni Koordinatör", "teacher"))
        self.set_coord(IV="")  # III boş gönderilince atama kalkar
        self.assertEqual(set(service.coordinators(self.m.d)), set())
        self.assertEqual(self.c.get("/koordinatorler").status_code, 403)

    def test_coordinator_manages_only_own_studio(self):
        m = self.m
        other, _ = service.create_course(m.d, term="2028 Bahar", studio="IV", crit=CRIT, pass_mark=50,
                                         diff_threshold=0, people=PEOPLE_IV, students=STUDENTS_IV, actor=m.admin,
                                         demo=True, seed=1)
        m.d.commit()
        self.unlock_own()
        self.assertEqual(self.c.get(f"/studyo/{m.cid}").status_code, 200)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/csv").status_code, 200)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/miak.zip").status_code, 200)
        self.assertIn("Stüdyo III koordinatörlüğü", self.c.get("/").text)
        self.assertEqual(self.c.get("/hesaplar").status_code, 200)  # yürütücü/hakem hesabı açabilir
        for url in (f"/studyo/{other}", f"/studyo/{other}/csv", f"/studyo/{other}/miak.zip",
                    "/yedek", "/kayitlar", "/miak", "/miak.csv", "/koordinatorler"):
            self.assertEqual(self.c.get(url).status_code, 403, url)
        # Eksik varken dönem kapanmaz (tek liste gösterilir); kapanmış dönemi yalnızca sistem yöneticisi açar
        act = lambda c, data: m.post(c, f"/studyo/{m.cid}/islem", data, page=f"/studyo/{m.cid}")
        r = act(self.c, {"act": "close"})
        self.assertEqual(r.status_code, 409)
        self.assertIn("henüz kapatılamaz", r.text)
        m.d.execute("update courses set closed=1 where id=?", (m.cid,))
        m.d.commit()
        self.assertEqual(act(self.c, {"act": "reopen"}).status_code, 403)
        self.assertEqual(act(self.admin, {"act": "reopen"}).status_code, 302)
        # Yeni dönem yalnızca kendi stüdyosu için
        form = {"term": "2028 Bahar", "pass_mark": "50", "n": str(L), "topic": "T",
                "people": "A;X Hoca\nB;Y Hoca\nC;Z Hoca", "students": "1;A\n2;B\n3;C",
                **{f"label{i}": lab for i, lab in enumerate(CRIT["labels"])},
                **{f"w{i}": str(w) for i, w in enumerate(CRIT["weights"])}}
        self.assertEqual(m.post(self.c, "/yeni", {**form, "studio": "IV"}, page="/yeni").status_code, 403)
        self.assertEqual(m.post(self.c, "/yeni", {**form,"studio":"III"},page="/yeni").status_code,403)
        form.pop("people")
        form.pop("students")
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
        self.assertIn("bağımsız jüri görevi henüz kilitlenmedi", page)
        self.assertIn("gizli", page)
        self.assertNotIn("Excel için indir", page)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/csv").status_code, 302)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/miak.zip").status_code, 302)
        self.unlock_own()
        page = self.c.get(f"/studyo/{m.cid}").text
        self.assertNotIn("bağımsız jüri görevi henüz kilitlenmedi", page)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/csv").status_code, 200)
        # Koordinatör kendi grubunu yürütücü girişiyle puanlar; koordinatör girişinde puanlama sayfası kapalı
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/puanla", follow_redirects=True).status_code, 403)
        m.post(self.c, "/giris-turu", {"mode": "yurutucu"})
        self.assertEqual(self.c.get(f"/studyo/{m.cid}/puanla", follow_redirects=True).status_code, 200)
        self.assertEqual(self.c.get(f"/studyo/{m.cid}").status_code, 403)  # yürütücü girişinde yönetim yok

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
        last = miak.current(self.m.d, self.m.cid)
        data = {"revision": last["id"] if last else 0, **data}
        return self.m.post(self.admin, f"/studyo/{self.m.cid}/islem", data, page=f"/studyo/{self.m.cid}",
                           follow_redirects=True)

    def test_unapproved_mapping_editable_after_scoring_and_closing(self):
        m = self.m
        self.assertIn("henüz MiAK yeterliliklerine eşlenmedi", self.admin.get(f"/studyo/{m.cid}?sekme=miak").text)
        m.score(m.enrollments()[0]["id"], levels(3), levels(3), levels(3))
        m.d.execute("update courses set closed=1 where id=?", (m.cid,))
        m.d.commit()
        form = {"act": "miak_map", **{f"miak{i}": codes for i, codes in enumerate(MAPPING)}}
        self.assertIn("eşlemesi kaydedildi", self.act(form).text)
        self.assertEqual(json.loads(m.course()["criteria"])["miak"], MAPPING)
        self.assertIn("adlı MiAK yeterliliği yok", self.act({"act": "miak_map", "miak0": "Z.1"}).text)
        too_many = {"act": "miak_map", **{f"miak{i}": [c] for i, c in enumerate(["I.1", "I.2", "I.3", "I.4", "II.1", "II.2"])}}
        self.assertIn("en fazla 5", self.act(too_many).text)
        page = self.admin.get(f"/studyo/{m.cid}?sekme=miak").text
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
                "people": "A;X Hoca <x@mock.edu.tr>\nB;Y Hoca <y@mock.edu.tr>\nC;Z Hoca <z@mock.edu.tr>",
                "students": "1;A\n2;B\n3;C",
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
        service.set_general_coordinator(m.d, m.outsider, m.admin)
        m.d.commit()
        self.act({"act": "miak_submit", **{f"miak{i}": codes for i, codes in enumerate(MAPPING)}})
        reviewer = m.client(m.outsider, mode="genel")
        self.assertEqual(m.post(reviewer, f"/miak/onay/{m.cid}", {"act": "approve", "reason": "Kurul 1",
                         "revision": miak.current(m.d, m.cid)["id"]}).status_code, 302)
        for e in m.enrollments():
            m.score(e["id"], levels(2), levels(2), levels(1))  # ort. 1.67 → hiçbiri sağlamaz
            m.d.execute("insert into decisions(enrollment_id,user_id,final,reason) values(?,?,44,'Test')",
                        (e["id"], m.mod))
        m.d.commit()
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


# ============================================================================ giriş türleri ve hesap açma
class LoginTypesAndAccounts(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self, demo=True)
        self.admin = self.m.client(self.m.admin)
        self.deniz = self.m.uid("Deniz Ekin")  # Grup C hocası
        self.m.d.execute("insert into studio_coordinators values('III', ?)", (self.deniz,))
        self.m.d.commit()

    def login(self, uid, mode):
        c = self.m.app.test_client()
        t = tok(c.get("/giris").text)
        return c, c.post("/giris", data={"csrf": t, "uid": uid, "mode": mode}, follow_redirects=True)

    def create(self, c, name, kind, studio=None, email=None):
        # Kimlik e-postadır; testlerde addan türetilir (aynı ad → aynı e-posta → "zaten bir hesap var").
        email = email if email is not None else service.slug(name) + "@mock.edu.tr"
        data = {"act": "create", "name": name, "kind": kind, "email": email, **({"studio": studio} if studio else {})}
        return self.m.post(c, "/hesaplar", data, page="/hesaplar", follow_redirects=True)

    def test_login_page_offers_all_login_types(self):
        # v0.10: giriş ekranında yalnızca "Akademik personel" ve "Öğrenci"; kimlik doğrulamadan önce rol seçilmez.
        page = self.m.app.test_client().get("/giris").text
        self.assertIn('value="personel"', page)
        self.assertIn('value="ogrenci"', page)
        for label in ("Yönetici girişi", "Stüdyo II koordinatör girişi", "Yürütücü girişi", "Hakem girişi"):
            self.assertNotIn(label, page)

    def test_login_type_must_match_account(self):
        m = self.m
        self.assertEqual(service.login_modes(m.d, m.d.execute("select * from users where id=?", (self.deniz,)).fetchone()),
                         ["coord:III", "yurutucu"])
        for uid, mode in ((m.admin, "hakem"), (self.deniz, "coord:IV"), (self.deniz, "hakem"),
                          (self.deniz, "admin"), (m.mod, "coord:III")):
            c, r = self.login(uid, mode)
            self.assertIn("yapılamaz", r.text, (uid, mode))
            self.assertEqual(c.get("/").status_code, 302)  # giriş yapılmadı
        c, r = self.login(self.deniz, "coord:III")
        self.assertIn("Stüdyo III koordinatörlüğü", r.text)
        self.assertEqual(c.get(f"/studyo/{m.cid}").status_code, 200)
        c, r = self.login(self.deniz, "yurutucu")
        self.assertIn("Jüri görevlerim", r.text)
        self.assertEqual(c.get(f"/studyo/{m.cid}").status_code, 403)
        self.assertEqual(c.get(f"/studyo/{m.cid}/puanla", follow_redirects=True).status_code, 200)
        c, r = self.login(m.mod, "hakem")
        self.assertIn("Hakem görevlerim", r.text)
        self.assertEqual(c.get(f"/studyo/{m.cid}/hakem").status_code, 200)
        c, r = self.login(m.admin, "admin")
        self.assertEqual(c.get("/koordinatorler").status_code, 200)

    def test_switch_login_type_without_password(self):
        m = self.m
        c, _ = self.login(self.deniz, "coord:III")
        self.assertEqual(m.post(c, "/giris-turu", {"mode": "hakem"}).status_code, 403)  # yetkisi yok
        r = m.post(c, "/giris-turu", {"mode": "yurutucu"}, follow_redirects=True)
        self.assertIn("Yürütücü olarak devam ediyorsunuz", r.text)
        # Koordinatörlüğü kalkarsa koordinatör girişi de düşer
        m.post(c, "/giris-turu", {"mode": "coord:III"})
        m.d.execute("delete from studio_coordinators")
        m.d.commit()
        self.assertIn("Jüri görevlerim", c.get("/").text)

    def test_admin_creates_coordinator_yurutucu_and_hakem(self):
        m = self.m
        self.assertIn("Stüdyo IV koordinatörü hesabı açıldı", self.create(self.admin, "Yeni Koord", "koordinator", "IV").text)
        k = m.d.execute("select * from users where name='Yeni Koord'").fetchone()
        self.assertEqual(service.coordinators(m.d)["IV"]["id"], k["id"])
        self.assertEqual(service.login_modes(m.d, k), ["coord:IV", "yurutucu"])
        self.create(self.admin, "Yeni Yürütücü", "yurutucu")
        self.create(self.admin, "Dış Hakem", "hakem")
        h = m.d.execute("select * from users where name='Dış Hakem'").fetchone()
        self.assertEqual((h["kind"], h["created_by"]), ("hakem", m.admin))
        self.assertEqual(service.login_modes(m.d, h), ["hakem"])  # yalnızca hakem girişi
        self.assertIn("zaten bir hesap var", self.create(self.admin, "Dış Hakem", "yurutucu").text)
        # Hakem hesabı stüdyoya hakem olarak atanabilir ve hakem girişiyle görevini görür
        self.assertIn("(hakem hesabı)", self.admin.get(f"/studyo/{m.cid}?sekme=degerlendirme").text)
        m.post(self.admin, f"/studyo/{m.cid}/islem", {"act": "mod_add", "user_id": h["id"]}, page=f"/studyo/{m.cid}")
        c, r = self.login(h["id"], "hakem")
        self.assertIn(f"/studyo/{m.cid}/hakem", r.text)
        self.assertIn("yapılamaz", self.login(h["id"], "yurutucu")[1].text)

    def test_coordinator_creates_only_yurutucu_and_hakem(self):
        m = self.m
        c, _ = self.login(self.deniz, "coord:III")
        self.assertEqual(self.create(c, "Kaçak Koord", "koordinator", "III").status_code, 403)
        self.assertIsNone(m.d.execute("select 1 from users where name='Kaçak Koord'").fetchone())
        self.create(c, "Koord Açtı Yürütücü", "yurutucu")
        self.create(c, "Koord Açtı Hakem", "hakem")
        rows = {r["name"]: r for r in m.d.execute("select * from users where created_by=?", (self.deniz,))}
        self.assertEqual({k: v["kind"] for k, v in rows.items()},
                         {"Koord Açtı Yürütücü": "yurutucu", "Koord Açtı Hakem": "hakem"})
        # v0.5: hesap kapatma ve parola sıfırlama yalnızca sistem yöneticisinde (kendi açtığı hesapta bile)
        own, other = rows["Koord Açtı Hakem"]["id"], m.uid("Cem Doğan")
        for act in ("toggle", "reset", "identity"):
            for uid in (own, other):
                self.assertEqual(m.post(c, "/hesaplar", {"act": act, "user_id": uid}, page="/hesaplar").status_code,
                                 403, act)
        self.assertEqual(m.d.execute("select active from users where id=?", (own,)).fetchone()[0], 1)
        m.post(self.admin, "/hesaplar", {"act": "toggle", "user_id": own}, page="/hesaplar")
        self.assertEqual(m.d.execute("select active from users where id=?", (own,)).fetchone()[0], 0)
        # Yürütücü girişinde hesap sayfası yok
        y, _ = self.login(self.deniz, "yurutucu")
        self.assertEqual(y.get("/hesaplar").status_code, 403)


# ============================================================================ iki gruplu stüdyo ve düzey açıklamaları
class TwoGroupsAndRubric(unittest.TestCase):
    def test_two_group_course(self):
        m = Mock(self, demo=True)
        cid, _ = service.create_course(m.d, term="2028 Güz", studio="II", crit=CRIT, pass_mark=50, diff_threshold=0,
                                       people="A;İki A1, İki A2\nB;İki B1, İki B2",
                                       students="\n".join(f"28{i:03d};Ö {i};{'AB'[i % 2]}" for i in range(8)),
                                       actor=m.admin, demo=True, seed=3)
        tgroup = {r["user_id"]: r["code"] for r in m.d.execute(
            "select gt.user_id, g.code from group_teachers gt join groups g on g.id=gt.group_id where g.course_id=?", (cid,))}
        for e in m.enrollments(cid=cid):
            rv = m.reviews(e["id"])
            ext = {rv["Dış 1"]["user_id"], rv["Dış 2"]["user_id"]}
            self.assertEqual(len(ext), 2)
            self.assertEqual({tgroup[u] for u in ext}, {"B" if e["code"] == "A" else "A"})
        # Sonradan eklenen öğrenci de diğer gruptan iki görüş alır
        eid = service.add_student(m.d, m.course(cid), "28999", "Geç", "A", m.admin)
        rv = m.reviews(eid)
        self.assertEqual({tgroup[rv["Dış 1"]["user_id"]], tgroup[rv["Dış 2"]["user_id"]]}, {"B"})

    def test_all_studios_have_minimum_and_rubric(self):
        for k, v in STUDIOS.items():
            self.assertGreater(len(v["minimum"]), 40, k)
            self.assertEqual(len(v["rubric"]), len(v["labels"]), k)
            for i, r in enumerate(v["rubric"]):
                self.assertEqual(len(r), 5, (k, i))
                self.assertTrue(all(len(t) > 10 for t in r), (k, i))
                self.assertEqual(r[2], v["desc"][i], (k, i))  # düzey 2 = asgari yeterlilik
            rules.validate_criteria(v)

    def test_rubric_shown_and_stored(self):
        m = Mock(self, demo=True)
        cem = m.client(m.uid("Cem Doğan"))
        page = cem.get(f"/studyo/{m.cid}/final?e={m.enrollments('B')[0]['id']}").text
        self.assertIn("<summary>Düzeyler</summary>", page)  # eski dönem: şablondan (ölçüt adları aynı)
        self.assertIn(STUDIOS["III"]["rubric"][0][4], page)
        self.assertIn(STUDIOS["III"]["minimum"], page)
        admin = m.client(m.admin)
        form = {"term": "2029 Güz", "studio": "I", "pass_mark": "50", "n": "7", "topic": "T",
                "minimum": "Kendi asgari yeterlilik metnimiz.",
                "people": "A;R1, R2\nB;R3, R4", "students": "1;A\n2;B",
                **{f"label{i}": lab for i, lab in enumerate(STUDIOS["I"]["labels"])},
                **{f"w{i}": str(w) for i, w in enumerate(STUDIOS["I"]["weights"])}}
        form["label6"] = "Sunum"  # adı değişen ölçüt açıklamasız kalır
        self.assertEqual(m.post(admin, "/yeni", form, page="/yeni").status_code, 302)
        crit = json.loads(m.d.execute("select criteria from courses where term='2029 Güz'").fetchone()[0])
        self.assertEqual(crit["minimum"], "Kendi asgari yeterlilik metnimiz.")
        self.assertEqual(crit["rubric"][:6], STUDIOS["I"]["rubric"][:6])
        self.assertEqual(crit["rubric"][6], [])
        with self.assertRaises(ValueError):
            rules.validate_criteria({**CRIT, "rubric": [["a", "b"]]})
