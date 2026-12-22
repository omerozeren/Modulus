"""Yürütücüsüz dağıtım, sonradan yürütücü eşleştirme ve Karne içinden yürütücü hesabı açma."""
import unittest

import test_v11 as prior
from modulus import balance, karne as k


def pupil(i, group, past=()):
    return dict(prior.pupil(i, past=past), group=group)


class Matching(unittest.TestCase):
    def test_teams_move_away_from_former_teachers(self):
        a, b, c = (k.group(x, k.DEFAULTS, [i]) for x, i in (("A", 1), ("B", 2), ("C", 3)))
        rows = [pupil(i, "A", (1,)) for i in range(3)] + [pupil(10+i, "B", (2,)) for i in range(3)] + \
               [pupil(20+i, "C", (3,)) for i in range(3)]
        moves = balance.match_teachers(rows, [a, b, c])
        self.assertEqual(len(moves), 3)
        for g in (a, b, c):
            self.assertFalse(any(balance.overlap(r, g) for r in rows if r["group"] == g["code"]))

    def test_ties_keep_current_places(self):
        groups = [k.group(x, k.DEFAULTS, [i]) for i, x in enumerate("ABC")]
        rows = [pupil(i, "ABC"[i % 3]) for i in range(9)]
        self.assertEqual(balance.match_teachers(rows, groups), [])
        self.assertEqual([g["teachers"] for g in groups], [[0], [1], [2]])

    def test_joint_teams_swap_only_with_same_size(self):
        joint, one, other = k.group("A", k.DEFAULTS, [1, 2]), k.group("B", k.DEFAULTS, [3]), k.group("C", k.DEFAULTS, [4])
        rows = [pupil(i, "A", (1, 2)) for i in range(4)] + [pupil(10+i, "B", (3,)) for i in range(4)]
        balance.match_teachers(rows, [joint, one, other])
        self.assertEqual(joint["teachers"], [1, 2])
        self.assertEqual((one["teachers"], other["teachers"]), ([4], [3]))
        self.assertEqual((joint["max"], one["max"]), (24, 12))


class StaffLater(unittest.TestCase):
    setUp = prior.Flow.setUp
    post = prior.Flow.post
    import_data = prior.Flow.import_data

    def start(self, n=24):
        self.import_data(text="Öğrenci numarası\tAd soyad\n"+"\n".join(f"00{i:04}\tÖğrenci {i}" for i in range(n)))
        self.post("create", term="2028 Bahar")
        self.pid = self.d.execute("select id from karne_plans").fetchone()[0]

    def test_distribute_without_staff_then_match_and_publish(self):
        self.start()
        self.post("distribute", low=10, target=11, high=12, g_I_0_seen=1, g_I_1_seen=1)
        p = k.get(self.d, self.pid)
        self.assertEqual([g["teachers"] for g in p["groups"]["I"]], [[], []])
        self.assertFalse(k.summary(p)["I"]["unplaced"])
        self.assertIn("yürütücü bekliyor", self.c.get(f"/karne?tab=dagitim&plan={self.pid}").text)
        self.assertIn("yürütücüsüz dağıtıldı", self.c.get(f"/karne?tab=dagitim&plan={self.pid}&studio=I").text)
        r = self.post("publish", 422)
        self.assertIn("Yürütücüsüz grup kesinleştirilemez", r.text)
        self.assertFalse(self.d.execute("select 1 from courses where studio='I' and term='2028 Bahar'").fetchone())
        # Yürütücüler sonradan belli oldu, ama ilk seçim her öğrenciyi eski hocasıyla buluşturuyor.
        for r in p["rows"]:
            if r["studio"] == "I":
                r["past"] = [self.us[0] if r["group"] == "A" else self.us[1]]
        k.save(self.d, p, self.actor, "test geçmişi")
        self.d.commit()
        placed = {r["sid"]: r["group"] for r in k.active(p, "I")}
        self.post("configure", low=10, target=11, high=12, g_I_0_seen=1, g_I_0=self.us[0], g_I_1_seen=1,
                  g_I_1=self.us[1])
        p = k.get(self.d, self.pid)
        self.assertEqual({r["sid"]: r["group"] for r in k.active(p, "I")}, placed)
        self.assertEqual(k.summary(p)["I"]["overlaps"], 24)
        page = self.c.get(f"/karne?tab=dagitim&plan={self.pid}&studio=I").text
        self.assertIn("Önerilen yürütücü eşleşmesi", page)
        self.assertIn("<b>24</b> → <b>0</b>", page)
        self.assertEqual(k.get(self.d, self.pid)["groups"]["I"][0]["teachers"], [self.us[0]])
        self.post("match", 422, path="/karne?tab=dagitim")
        self.post("match", studio="I", path="/karne?tab=dagitim&studio=I")
        p = k.get(self.d, self.pid)
        self.assertEqual([g["teachers"] for g in p["groups"]["I"]], [[self.us[1]], [self.us[0]]])
        self.assertEqual({r["sid"]: r["group"] for r in k.active(p, "I")}, placed)
        self.assertEqual(k.summary(p)["I"]["overlaps"], 0)
        self.assertNotIn("Önerilen eşleşmeyi uygula",
                         self.c.get(f"/karne?tab=dagitim&plan={self.pid}&studio=I").text)
        self.post("publish")
        teachers = self.d.execute("select g.code,gt.user_id from group_teachers gt join groups g on g.id=gt.group_id "
                                  "join courses c on c.id=g.course_id where c.term='2028 Bahar' order by g.code").fetchall()
        self.assertEqual([tuple(x) for x in teachers], [("A", self.us[1]), ("B", self.us[0])])

    def test_coordinator_opens_staff_accounts(self):
        self.start()
        count = lambda: self.d.execute("select count(*) from users where role='teacher'").fetchone()[0]
        before = count()
        text = "Ad soyad\tE-posta\tPersonel no\nAyşe Yılmaz\tayse.yilmaz@uni.edu.tr\t\nMehmet Kaya\t\tP1234"
        r = self.post("accounts", 200, people=text, step="preview")
        self.assertIn("Açılacak", r.text)
        self.assertIn("Hesapları aç", r.text)
        self.assertEqual(count(), before)
        self.post("accounts", people=text, step="create")
        self.assertEqual(count(), before+2)
        self.assertTrue(self.d.execute("select 1 from users where email='ayse.yilmaz@uni.edu.tr' and active=1 "
                                       "and role='teacher'").fetchone())
        self.assertIn("Ayşe Yılmaz", self.c.get(f"/karne?tab=plan&plan={self.pid}&studio=I").text)
        r = self.post("accounts", 200, people=text, step="preview")
        self.assertIn("Hesabı zaten var", r.text)
        bad = "Ad soyad\tE-posta\nYeni Kişi\t\nBaşka Kişi\tbaska@uni.edu.tr"
        r = self.post("accounts", 422, people=bad, step="create")
        self.assertIn("Hatalı satırları düzeltip", r.text)
        self.assertEqual(count(), before+2)


class SideMenu(unittest.TestCase):
    setUp = prior.Flow.setUp

    def menu(self, text):
        self.assertIn('id="side-menu"', text)
        self.assertNotIn('id="admin-menu"', text)
        return text.split('id="side-menu"')[1].split("</nav>")[0]

    def test_karne_commission(self):
        side = self.menu(self.c.get("/gorevlerim").text)
        for name in ("Karne", "Görevlerim", "Parola"):
            self.assertIn(f'title="{name}"', side)
        for name in ("Stüdyolar", "Hesaplar", "Raporlar", "Ayarlar"):
            self.assertNotIn(f'title="{name}"', side)
        self.assertIn('aria-current="page"', self.menu(self.c.get("/karne").text).split('title="Karne"')[1][:80])

    def test_student(self):
        from test_mock import tok
        number = self.d.execute("select number from students where active=1 order by id").fetchone()[0]
        c = self.m.app.test_client()
        c.post("/giris", data={"csrf": tok(c.get("/giris").text), "mode": "ogrenci", "username": number,
                               "password": "x"})
        side = self.menu(c.get("/teslimlerim", follow_redirects=True).text)
        for name in ("Teslimlerim", "Geçmiş stüdyolarım", "Şifre değiştir"):
            self.assertIn(f'title="{name}"', side)
        self.assertNotIn('title="Görevlerim"', side)


if __name__ == "__main__":
    unittest.main()
