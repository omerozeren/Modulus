"""Mükerrer hesap önleme ve birleştirme: benzer ad uyarısı, kullanıcı adıyla bağlama, yönetici birleştirmesi,
boş ana sayfa uyarısı ve giriş kaydı. Senaryo: koordinatör var olan 'testuser' hesabı yerine 'Dr.Testuser Ölçüm Örnek'
yazınca ikinci hesap açılıyor ve hoca kendi hesabıyla stüdyosunu göremiyordu.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "vendor"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_mock import CRIT, Mock, levels  # noqa: E402

from modulus import service  # noqa: E402

STUDENTS_IV = "\n".join(f"27{i:03d};Dört Öğrenci {i};{'12'[i % 2]}" for i in range(6))


class Base(unittest.TestCase):
    def setUp(self):
        self.m = Mock(self)
        d = self.m.d
        self.testuser = service._insert_user(d, "testuser", "", "", "yurutucu", self.m.admin, True)[0]
        self.kemal = service._insert_user(d, "Kemal Usta", "kemal.usta@example.org", "", "yurutucu", self.m.admin, True)[0]
        d.commit()

    def course_iv(self, second):
        """Stüdyo IV: 1. grupta Kemal Usta, 2. grupta 'second' (ad, e-posta/kullanıcı adı)."""
        rows = [{"group": "1", "name": "Kemal Usta", "email": "kemal.usta@example.org"},
                {"group": "2", "name": second[0], "email": second[1]}]
        cid, _ = service.create_course(self.m.d, term="2027 Güz", studio="IV", crit=CRIT, pass_mark=50,
                                       diff_threshold=0, people="", students=STUDENTS_IV, actor=self.m.admin,
                                       demo=True, people_rows=rows, seed=2)
        self.m.d.commit()
        return cid

    def dup_course(self):
        """Eski sürümde oluşan durum: ikinci hesap açılmış ve 2. grupla bağımsız görevler ona bağlanmış."""
        dup = service._insert_user(self.m.d, "Dr.Testuser Ölçüm Örnek", "", "", "yurutucu", self.m.admin, True)[0]
        cid = self.course_iv(("Dr.Testuser Ölçüm Örnek", "dr.testuser.olcum.ornek"))
        return dup, cid

    def gid(self, cid, code):
        return self.m.d.execute("select id from groups where course_id=? and code=?", (cid, code)).fetchone()[0]

    def count(self, sql, *a):
        return self.m.d.execute(sql, a).fetchone()[0]


class Similarity(unittest.TestCase):
    def test_titles_case_and_turkish_letters_are_ignored(self):
        t = service.name_tokens
        self.assertEqual(t("Dr.Testuser Ölçüm Örnek"), ("testuser", "olcum", "ornek"))
        self.assertEqual(t("Prof. Dr. Deneme ÇELİK"), ("deneme", "celik"))
        self.assertTrue(service._similar(t("testuser"), t("Dr.Testuser Ölçüm Örnek")))
        self.assertTrue(service._similar(t("dçelik"), t("Prof.Dr.Deneme Çelik")))  # baş harf + soyadı
        self.assertTrue(service._similar(t("Testuser Örnek"), t("Dr. Testuser Ölçüm Örnek")))
        self.assertFalse(service._similar(t("Ayşe Kaya"), t("Ayşe Demir")))  # aynı ad, farklı soyadı
        self.assertFalse(service._similar(t("Dört A"), t("Dört B")))
        self.assertFalse(service._similar(t("Hoca 1"), t("Hoca 2")))


class Prevention(Base):
    def test_setup_stops_on_similar_name_without_email(self):
        n = self.count("select count(*) from users")
        with self.assertRaises(ValueError) as ex:
            self.course_iv(("Dr.Testuser Ölçüm Örnek", ""))
        self.m.d.rollback()
        self.assertIn("testuser", str(ex.exception))
        self.assertIn("kullanıcı adını", str(ex.exception))
        self.assertEqual(self.count("select count(*) from users"), n)  # ikinci hesap açılmadı
        self.assertIsNone(self.m.d.execute("select 1 from courses where studio='IV'").fetchone())

    def test_username_in_email_column_links_existing_account(self):
        cid = self.course_iv(("Dr.Testuser Ölçüm Örnek", "testuser"))
        self.assertEqual(self.count("select gt.user_id from group_teachers gt where gt.group_id=?",
                                    self.gid(cid, "2")), self.testuser)
        self.assertEqual(self.count("select count(*) from users where name='Dr.Testuser Ölçüm Örnek'"), 0)
        self.assertIn("yurutucu", service.login_modes(self.m.d, self.m.d.execute(
            "select * from users where id=?", (self.testuser,)).fetchone()))

    def test_unknown_username_is_an_error_not_a_new_account(self):
        with self.assertRaises(ValueError) as ex:
            self.course_iv(("Biri", "yok.boyle.biri"))
        self.m.d.rollback()
        self.assertIn("kullanıcı adında hesap yok", str(ex.exception))

    def test_email_gives_distinct_identity_even_with_similar_name(self):
        cid = self.course_iv(("Testuser Kara", "testuser.kara@example.org"))  # farklı kişi: e-postasıyla açılır
        uid = self.count("select user_id from group_teachers where group_id=?", self.gid(cid, "2"))
        self.assertNotEqual(uid, self.testuser)

    def test_group_teacher_sheet_marks_similar_row_and_saves_nothing(self):
        cid = self.course_iv(("Ece Yeni", "ece.yeni@example.org"))
        c = self.m.client(self.m.admin)
        n = self.count("select count(*) from users")
        url = f"/studyo/{cid}/islem"
        r = self.m.post(c, url, {"act": "gt_sheet", "group_id": self.gid(cid, "2"), "dry": "1",
                                 "rows": '[{"name": "Dr. Testuser Ölçüm Örnek", "email": ""}]'}, page=f"/studyo/{cid}")
        self.assertEqual(r.status_code, 200, r.text[:300])
        res = r.get_json()["results"][0]
        self.assertEqual(res["status"], "hata")
        self.assertIn("testuser", res["msg"])
        self.assertEqual(self.count("select count(*) from users"), n)

    def test_accounts_sheet_warns_on_similar_name(self):
        rows, _ = service.create_accounts_bulk(self.m.d, [{"name": "Testuser Örnek", "email": "eornek@example.org"}],
                                               "yurutucu", self.m.admin, True, dry=True)
        self.assertEqual(rows[0]["status"], "uyari")
        self.assertIn("testuser", rows[0]["msg"])


class Merge(Base):
    def test_duplicate_case_merges_into_login_account(self):
        dup, cid = self.dup_course()
        g2 = self.gid(cid, "2")
        tasks = self.count("select count(*) from reviews where user_id=?", dup)
        self.assertGreater(tasks, 0)
        # Ön izleme hiçbir şey değiştirmez
        res = service.merge_accounts(self.m.d, self.testuser, dup, self.m.admin, dry=True)
        self.assertEqual(res["moved"]["groups"], 1)
        self.assertEqual(res["moved"]["reviews"], tasks)
        self.assertEqual(self.count("select user_id from group_teachers where group_id=?", g2), dup)
        self.assertEqual(self.count("select active from users where id=?", dup), 1)
        service.merge_accounts(self.m.d, self.testuser, dup, self.m.admin)
        self.m.d.commit()
        self.assertEqual(self.count("select user_id from group_teachers where group_id=?", g2), self.testuser)
        self.assertEqual(self.count("select count(*) from reviews where user_id=?", self.testuser), tasks)
        self.assertEqual(self.count("select count(*) from reviews where user_id=?", dup), 0)
        self.assertEqual(self.count("select active from users where id=?", dup), 0)  # silinmez, kapanır
        self.assertEqual(self.count("select count(*) from audit where action='hesaplar birleştirildi'"), 1)
        # Hoca kendi hesabıyla stüdyosunu görür; kapanan hesapla girilemez
        home = self.m.client(self.testuser, mode="yurutucu").get("/").text
        self.assertIn("Stüdyo IV", home)
        self.assertNotIn("Hesabınıza bağlı stüdyo", home)

    def test_coordinator_role_and_drafts_move(self):
        dup, cid = self.dup_course()
        self.m.d.execute("insert or replace into studio_coordinators values('V', ?)", (dup,))
        rid = self.count("select id from reviews where user_id=? limit 1", dup)
        self.m.d.execute("insert into score_drafts(user_id, review_id, guest_id, data) values(?,?,0,'{}')", (dup, rid))
        service.merge_accounts(self.m.d, self.testuser, dup, self.m.admin)
        self.assertEqual(service.coordinated_studios(self.m.d, self.testuser), {"V"})
        self.assertEqual(self.count("select user_id from score_drafts where review_id=?", rid), self.testuser)

    def test_scores_and_locks_unchanged(self):
        dup, cid = self.dup_course()
        rid = self.count("select id from reviews where user_id=? limit 1", dup)
        self.m.lock(rid, levels(3))
        before = self.m.d.execute("select levels, score, locked_at from reviews where id=?", (rid,)).fetchone()
        service.merge_accounts(self.m.d, self.testuser, dup, self.m.admin)
        after = self.m.d.execute("select levels, score, locked_at, user_id from reviews where id=?", (rid,)).fetchone()
        self.assertEqual(tuple(before), tuple(after)[:3])
        self.assertEqual(after["user_id"], self.testuser)

    def test_two_groups_in_same_studio_blocks_merge(self):
        cid = self.course_iv(("Ayşe Yeni", "ayse.yeni@example.org"))
        ayse = self.count("select user_id from group_teachers where group_id=?", self.gid(cid, "2"))
        with self.assertRaises(ValueError) as ex:
            service.merge_accounts(self.m.d, self.kemal, ayse, self.m.admin)
        self.assertIn("ayrı gruplarda", str(ex.exception))
        self.assertEqual(self.count("select active from users where id=?", ayse), 1)
        self.assertEqual(self.count("select user_id from group_teachers where group_id=?", self.gid(cid, "2")), ayse)

    def test_locked_task_falling_into_own_unit_blocks_merge(self):
        dup, cid = self.dup_course()
        # dup'un 1. grup öğrencisindeki görevi kilitli; asıl hesap (Kemal) 1. grubun yürütücüsü → kendi birimi
        rid = self.count("select r.id from reviews r join enrollments e on e.id=r.enrollment_id where r.user_id=? "
                         "and e.group_id=? limit 1", dup, self.gid(cid, "1"))
        self.m.lock(rid, levels(2))
        self.m.d.execute("delete from group_teachers where user_id=?", (dup,))  # aynı stüdyoda iki grup engeli olmasın
        self.m.d.execute("insert into group_teachers values(?,?)", (self.gid(cid, "2"), self.testuser))
        with self.assertRaises(ValueError) as ex:
            service.merge_accounts(self.m.d, self.kemal, dup, self.m.admin)
        self.assertIn("kendi birimine", str(ex.exception))
        self.assertEqual(self.count("select user_id from reviews where id=?", rid), dup)

    def test_same_account_or_non_teacher_refused(self):
        with self.assertRaises(ValueError):
            service.merge_accounts(self.m.d, self.testuser, self.testuser, self.m.admin)
        with self.assertRaises(ValueError):
            service.merge_accounts(self.m.d, self.testuser, self.m.admin, self.m.admin)


class Web(Base):
    def test_admin_sees_duplicates_previews_then_merges(self):
        dup, cid = self.dup_course()
        c = self.m.client(self.m.admin)
        page = c.get("/hesaplar").text
        self.assertIn("Olası mükerrer hesaplar", page)
        self.assertIn("dr.testuser.olcum.ornek", page)
        r = self.m.post(c, "/hesaplar", {"act": "merge", "keep": self.testuser, "drop": dup}, page="/hesaplar")
        self.assertIn("Ön izleme", r.text)
        self.assertEqual(self.count("select active from users where id=?", dup), 1)
        r = self.m.post(c, "/hesaplar", {"act": "merge", "keep": self.testuser, "drop": dup, "confirm": "1"},
                        page="/hesaplar", follow_redirects=True)
        self.assertIn("birleştirildi", r.text)
        self.assertEqual(self.count("select active from users where id=?", dup), 0)
        self.assertEqual(self.count("select user_id from group_teachers where group_id=?", self.gid(cid, "2")),
                         self.testuser)

    def test_only_admin_can_merge(self):
        dup, cid = self.dup_course()
        self.m.d.execute("insert or replace into studio_coordinators values('IV', ?)", (self.kemal,))
        self.m.d.commit()
        c = self.m.client(self.kemal, mode="coord:IV")
        r = self.m.post(c, "/hesaplar", {"act": "merge", "keep": self.testuser, "drop": dup, "confirm": "1"},
                        page="/hesaplar")
        self.assertEqual(r.status_code, 403)
        self.assertNotIn("Olası mükerrer", c.get("/hesaplar").text)
        self.assertEqual(self.count("select active from users where id=?", dup), 1)

    def test_conflict_shown_and_nothing_changed(self):
        cid = self.course_iv(("Ayşe Yeni", "ayse.yeni@example.org"))
        ayse = self.count("select user_id from group_teachers where group_id=?", self.gid(cid, "2"))
        c = self.m.client(self.m.admin)
        r = self.m.post(c, "/hesaplar", {"act": "merge", "keep": self.kemal, "drop": ayse, "confirm": "1"},
                        page="/hesaplar")
        self.assertEqual(r.status_code, 422)
        self.assertIn("Birleştirme yapılamadı", r.text)
        self.assertEqual(self.count("select active from users where id=?", ayse), 1)

    def test_empty_home_explains_and_shows_username(self):
        home = self.m.client(self.testuser, mode="yurutucu").get("/").text
        self.assertIn("Hesabınıza bağlı stüdyo", home)
        self.assertIn("testuser", home)

    def test_login_recorded_and_unused_account_flagged(self):
        dup, cid = self.dup_course()
        self.m.client(self.kemal, mode="yurutucu")
        self.assertIsNotNone(self.count("select last_login from users where id=?", self.kemal))
        self.assertIsNone(self.count("select last_login from users where id=?", dup))
        page = self.m.client(self.m.admin).get(f"/studyo/{cid}?sekme=gruplar").text
        self.assertIn("dr.testuser.olcum.ornek", page)
        self.assertIn("giriş yok", page)

    def test_setup_page_offers_existing_accounts(self):
        self.m.d.execute("insert or replace into studio_coordinators values('IV', ?)", (self.kemal,))
        self.m.d.commit()
        page = self.m.client(self.kemal, mode="coord:IV").get("/yeni").text
        self.assertNotIn("data-people=", page)
        self.assertIn("Karne Koordinatörü",page)
        self.assertIn("data-people=",self.m.client(self.m.admin).get("/yeni").text)


if __name__ == "__main__":
    unittest.main()
